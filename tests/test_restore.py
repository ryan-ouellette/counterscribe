"""Backups, restoring them and the anchor (platform plan, commit 5), for a ledger in files and one in PostgreSQL, and what each role may do with the audit trail.
CI runs this on every push, so every push does a whole backup and restore of made-up data."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import psycopg

from tests import test_proofs, test_postgres_store as store_tests
from tests.fake_ai import with_drafts
from tests.database import held
from tests.fake_oidc import OTHER_KEY, published
from tests.support import ROOT

import ledger_care  # noqa: E402  (scripts)
import practice_database as starter  # noqa: E402


from countersign_core import anchors, audit_trail, backups, ledger_store, lineage_review, postgres_store, postgres_tables, practice, practice_database, proofs
from countersign_core.backups import BackupError, TooOld
from countersign_core.project import Project


def everything(root: Path) -> dict[str, bytes]:
    """The ledger and all that belongs to it, by name, without the trail: a restore adds a line to that."""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file() and p.name not in ("trail.jsonl", "trail.lock")}


def again(folder: Path, **more) -> None:
    """Write backup.json as if the files had been like this from the start: somebody who knows how it is made."""
    said = json.loads((folder / backups.SAYS).read_text())
    said["files"] = {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file() and p.name != backups.SAYS}
    (folder / backups.SAYS).write_text(json.dumps({**said, **more}))


class Kept(unittest.TestCase):
    """What both stores share. Signing is test_proofs.Saving's, with made-up people."""
    person, proof, check, write, sign, verify = (getattr(test_proofs.Saving, n) for n in ("person", "proof", "check", "write", "sign", "verify"))
    there_roles = test_proofs.Saving.there_roles

    def folder(self) -> Path:
        return Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))

    def anchor(self) -> dict:
        said = anchors.plan(self.project)
        anchors.write(self.project, said)
        self.addCleanup((self.project.root / anchors.FILE).unlink, missing_ok=True)
        return said


class InFiles(Kept):
    setUpClass = classmethod(test_proofs.Saving.setUpClass.__func__)

    def setUp(self):
        test_proofs.Saving.start_again(self)
        shutil.rmtree(self.project.root / "governance/signed", ignore_errors=True)
        (self.project.root / anchors.FILE).unlink(missing_ok=True)
        (self.project.root / audit_trail.FILE).unlink(missing_ok=True)
        self.into = self.folder()

    def two(self) -> backups.Backup:
        self.sign("door-counts")
        self.sign("price-list")
        return backups.from_files(self.project, self.into)

    def no(self, words: str, folder: Path, against: Path | None = None, kind: type = BackupError) -> None:
        target = self.folder() / "new"
        with self.assertRaisesRegex(kind, words) as e:
            backups.restore_files(folder, target, against)
        self.assertEqual(list(target.parent.iterdir()), [])                # nothing is left of it
        self.assertNotRegex(str(e.exception), r"Contoso|@|eyJ")

    def test_a_backup_and_a_restore_hold_the_same(self):
        made = self.two()
        self.assertEqual(made.counts, {"entries": 2, "definitions": 2, "proofs": 2, "trail": 2, "people": len((self.project.root / "governance/private/people.jsonl").read_text().splitlines())})
        target = self.folder() / "new"
        found = backups.restore_files(made.folder, target)
        there, here = everything(target), everything(self.project.root)
        self.assertEqual(there, {k: here[k] for k in there})
        self.assertEqual(sorted(there), sorted(k for k in here if k.startswith(("governance/signed/", "governance/private/", "governance/signoffs"))))
        trail = (target / audit_trail.FILE).read_text().splitlines()
        self.assertEqual((trail[:2], json.loads(trail[2])["what"]), ((self.project.root / audit_trail.FILE).read_text().splitlines()[:2], audit_trail.RESTORED))
        self.assertIn("  Proofs: 2, and every entry that needs one has it", backups.words(found))

    def test_a_damaged_backup_restores_nothing(self):
        made = self.two().folder
        for what, break_it, words in (
                ("one letter", lambda f: (f / "ledger.jsonl").write_bytes((f / "ledger.jsonl").read_bytes().replace(b"Business", b"Busyness", 1)), "ledger.jsonl is damaged"),
                ("cut off in the middle", lambda f: (f / "ledger.jsonl").write_bytes((f / "ledger.jsonl").read_bytes()[:700]), "ledger.jsonl is damaged"),
                ("a proof is gone", lambda f: next((f / "proofs").iterdir()).unlink(), "is missing from the backup"),
                ("a proof is gone and the list was changed too", lambda f: (next((f / "proofs").iterdir()).unlink(), again(f, proofs=1)), "proof missing"),
                ("a definition is gone and the list was changed too", lambda f: (next((f / "signed").iterdir()).unlink(), again(f, definitions=1)), "definition missing"),
                ("the last line is gone and the list was changed too", lambda f: ((f / "ledger.jsonl").write_bytes((f / "ledger.jsonl").read_bytes().splitlines(True)[0]), again(f, entries=1)),
                 "newest entry isn't the one"),
                ("one letter, with the list changed too", lambda f: ((f / "ledger.jsonl").write_bytes((f / "ledger.jsonl").read_bytes().replace(b"Business", b"Busyness", 1)), again(f)), "it doesn't hold"),
                ("another file", lambda f: (f / "notes.txt").write_text("x"), "1 file in that folder isn't part of the backup"),
                ("a file with a way out", lambda f: again(f, files={"../../x": "0", "ledger.jsonl": "0"}), "isn't as this version writes it"),
                ("the list is cut off", lambda f: (f / backups.SAYS).write_bytes((f / backups.SAYS).read_bytes()[:50]), "no finished backup"),
                ("a newer version", lambda f: again(f, format=2), "newer version")):
            with self.subTest(what):
                copy = self.folder() / "backup"
                shutil.copytree(made, copy)
                break_it(copy)
                if what == "a file with a way out":
                    said = json.loads((copy / backups.SAYS).read_text())
                    (copy / backups.SAYS).write_text(json.dumps({**said, "files": {"../../x": "0", "ledger.jsonl": "0"}}))
                self.no(words, copy)

    def test_it_never_writes_over_anything(self):
        made = self.two().folder
        full = self.folder()
        (full / "mine.txt").write_text("mine")
        for target in (full, full / "mine.txt"):
            with self.assertRaisesRegex(BackupError, "never writes over anything"):
                backups.restore_files(made, target)
        self.assertEqual([p.read_text() for p in full.iterdir()], ["mine"])
        empty = self.folder()
        backups.restore_files(made, empty)
        with self.assertRaisesRegex(BackupError, "never writes over anything"):
            backups.restore_files(made, empty)

    def test_an_old_backup_is_caught_by_the_anchor(self):
        self.sign("door-counts")
        old = backups.from_files(self.project, self.into).folder
        self.sign("price-list")
        self.anchor()
        mine = self.project.root / anchors.FILE
        self.no("older than your last anchor.*knows 2 entries, and the ledger has 1", old, mine, TooOld)
        self.assertTrue(backups.restore_files(old, self.folder() / "new", mine, older=True).older)       # only when somebody says so
        new = backups.from_files(self.project, self.into).folder
        self.assertEqual(backups.restore_files(new, self.folder() / "new", mine).anchor.after, 0)

    def test_a_ledger_that_was_written_anew_is_caught_by_the_anchor(self):
        """As many entries, a chain that holds, and every proof: only the anchor knows better."""
        self.sign("door-counts")
        self.anchor()
        test_proofs.Saving.start_again(self)
        self.sign("price-list")
        self.no("entry 1 isn't the one that was anchored", backups.from_files(self.project, self.into).folder, self.project.root / anchors.FILE)
        code, said = self.verify()
        self.assertEqual(code, 1)
        self.assertRegex(said, "Anchor: DOESN'T MATCH\n    - entry 1 isn't the one that was anchored")

    def test_it_is_one_moment_while_somebody_signs(self):
        """Somebody signs when the ledger is copied and the proofs aren't yet: they wait, and are in the next backup."""
        self.sign("door-counts")
        seen = self.check("price-list")
        proof, done, real = self.proof(seen), [], backups.write_through

        def meanwhile() -> None:
            done.append(self.write(seen, proof))
        signer = threading.Thread(target=meanwhile)

        def slowly(path, data):
            real(path, data)
            if path.name == "ledger.jsonl":
                signer.start()
                signer.join(0.7)
        with mock.patch.object(backups, "write_through", slowly):
            made = backups.from_files(self.project, self.into)
        signer.join(30)
        self.assertEqual((made.counts["entries"], made.counts["proofs"], made.counts["definitions"], len(done)), (1, 1, 1, 1))
        backups.restore_files(made.folder, self.folder() / "new")
        self.assertEqual(backups.from_files(self.project, self.into).counts["entries"], 2)

    def test_a_backup_that_was_stopped_never_looks_finished(self):
        self.sign("door-counts")
        with mock.patch.object(Path, "rename", side_effect=OSError("disk")), self.assertRaisesRegex(BackupError, "no backup was made"):
            backups.from_files(self.project, self.into)
        self.assertEqual((backups.known(self.into), list(self.into.iterdir())), ([], []))
        (self.into / ".unfinished-1").mkdir()                              # the program was killed
        (self.into / ".unfinished-1" / backups.SAYS).write_text("{}")
        self.assertEqual(backups.known(self.into), [])

    # ---- the anchor

    def test_the_anchor_says_what_it_covers_and_what_not(self):
        with self.assertRaisesRegex(anchors.AnchorError, "empty"):
            anchors.plan(self.project)
        self.sign("door-counts")
        self.assertRegex(self.verify()[1], "Anchor: none yet.*Not covered: 1 entry")
        said = self.anchor()
        self.assertEqual((set(said), said["entries"], len(said["keys"])), (anchors.FIELDS, 1, 1))
        text = (self.project.root / anchors.FILE).read_text()
        self.assertNotRegex(text, r"[Cc]ontoso|localhost|http|lineagegap")
        self.assertIn("every entry is covered", self.verify()[1])
        with self.assertRaisesRegex(anchors.AnchorError, "nothing was signed since"):
            anchors.plan(self.project)
        self.sign("price-list")
        code, words = self.verify()
        self.assertEqual(code, 0, words)
        self.assertRegex(words, r"Anchor: entries 1 to 1 are as they were anchored on .*\n    not covered yet: 1 entry signed after it")
        with self.assertRaisesRegex(anchors.AnchorError, "changed since this was shown"):
            anchors.write(self.project, said)

    def test_a_changed_line_before_the_anchored_one(self):
        """The newest anchored entry is untouched, so only the chain up to it shows it. The anchor never says that all is well then."""
        self.sign("door-counts")
        self.sign("price-list")
        self.anchor()
        self.ledger.write_bytes(self.ledger.read_bytes().replace(b"Business Owner", b"Product Owner", 1))
        self.assertRegex(" ".join(anchors.check(self.project).problems), "an entry before 2 was changed since it was anchored")
        code, said = self.verify()
        self.assertEqual(code, 1)
        self.assertNotIn("are as they were anchored", said)

    def test_another_key_than_the_anchored_one_is_found(self):
        """Somebody makes a key of their own and new proofs with it. The key says nothing by itself, and the anchor does."""
        self.sign("door-counts")
        self.anchor()
        path = self.project.root / anchors.FILE
        other = proofs.key_print(published(OTHER_KEY, "k1", "RS256")) if callable(getattr(proofs, "key_print", None)) else "sha256:" + "0" * 64
        path.write_text(json.dumps({**json.loads(path.read_text()), "keys": [other]}) + "\n")
        self.assertRegex(" ".join(anchors.check(self.project).problems), "made with other keys")

    def test_an_anchor_never_hides_a_problem(self):
        entry = self.sign("door-counts")
        test_proofs.Saving.file_of(self, entry).unlink()
        with self.assertRaisesRegex(anchors.AnchorError, "sign.py verify first"):
            anchors.plan(self.project)
        for line in ('{"entries": 0}', "x", json.dumps({"entries": 1, "head": "sha256:" + "a" * 64, "keys": ["Contoso"], "date": "2026-01-01"})):
            (self.project.root / anchors.FILE).write_text(line + "\n")
            self.assertRegex(" ".join(anchors.check(self.project).problems), "line 1, isn't an anchor")

    # ---- the owner's command

    def care(self, *asked: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            return ledger_care.main(list(asked), self.project), out.getvalue()

    def test_the_owner_s_command(self):
        self.addCleanup(shutil.rmtree, self.project.root / "backups", True)
        self.assertRegex(self.care("list")[1], "No backups")
        self.assertRegex(self.care("check")[1], "Not done: there is no backup")
        self.sign("door-counts")
        code, said = self.care("anchor")
        self.assertRegex(said, "Nothing was written")
        self.assertFalse((self.project.root / anchors.FILE).exists())
        self.assertRegex(self.care("anchor", "--write")[1], "Commit and push that file")
        code, said = self.care("backup")
        self.assertEqual(code, 0, said)
        self.assertRegex(said, "1 entries, 1 definitions, 1 proofs(.|\n)*Keep a copy somewhere else")
        self.assertRegex(self.care("list")[1], "never checked")
        code, said = self.care("check")
        self.assertEqual(code, 0, said)
        self.assertRegex(said, "every entry is covered\nIt can be restored. This is the first time")
        self.assertRegex(self.care("check")[1], "The last time this was checked: 20")
        self.assertRegex(self.care("list")[1], "restored for a check at")
        name = next(iter(backups.known(self.project.root / backups.FOLDER)))
        self.assertEqual(self.care("restore", str(name), "--into", str(self.folder() / "new"))[0], 0)
        self.assertEqual(self.care("restore", str(name), "--into", str(self.project.root))[0], 1)
        self.assertRegex(self.care("trail")[1], r"0 of them older than 365 days")
        self.assertEqual([json.loads(x)["what"] for x in audit_trail.everything(self.project)], [audit_trail.SIGNING, audit_trail.ANCHORED, audit_trail.BACKED_UP, audit_trail.RESTORED])

    def test_git_never_takes_a_backup(self):
        root = self.folder()
        run = lambda *a: subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull})        # noqa: E731
        run("init", "-q")
        for key, value in (("user.name", "Made Up"), ("user.email", "made-up@contoso.example"), ("core.hooksPath", str(ROOT / ".githooks"))):
            run("config", key, value)
        for path in ("backups/ledger/x/people.jsonl", "Backups/y.json"):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text("x")
            run("add", "-f", path)
            done = run("commit", "-m", "x")
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("inside backups", done.stdout + done.stderr)
            run("rm", "-r", "-q", "--cached", ".")
        self.assertEqual(subprocess.run(["git", "check-ignore", "-q", "backups/ledger/x"], cwd=ROOT).returncode, 0)


class InTheDatabase(Kept):
    as_role, entries, count = (getattr(store_tests.Decisions, n) for n in ("as_role", "entries", "count"))
    setUpClass = classmethod(store_tests.Decisions.setUpClass.__func__)

    def setUp(self):
        self.access = self.server.fresh()
        self.enterContext(held(self.project, self.access))
        self.into = self.folder()
        (self.project.root / anchors.FILE).unlink(missing_ok=True)

    def back_up(self) -> backups.Backup:
        return backups.from_database(self.server.container, self.server.for_backup(self.access), self.project.root, self.into, practice=True)

    def restore(self, made: Path, name: str = "", **more) -> tuple[backups.Restored, str]:
        name = name or f"{self.access.database}_again"
        return backups.restore_database(made, self.server.container, self.server.admin, name, **more), name

    def names(self) -> set[str]:
        with contextlib.closing(self.server.admin("postgres")) as conn:
            return {n for n, in conn.execute("SELECT datname FROM pg_database")}

    def test_lose_it_restore_it_and_sign_on(self):
        for name in ("door-counts", "price-list"):
            self.sign(name)
        self.anchor()
        before = [x.raw for x in ledger_store.ledger_store(self.project).read_lines()]
        made = self.back_up()
        self.assertEqual((made.store, made.practice, made.counts["entries"], made.counts["proofs"], made.counts["trail"]), ("database", True, 2, 2, 2))
        self.assertEqual((made.folder / backups.LEDGER).read_text(encoding="utf-8").splitlines(), before)
        found, name = self.restore(made.folder, against=self.project.root / anchors.FILE)
        self.assertEqual((found.anchor.entries, found.anchor.after), (2, 0))
        postgres_store.let_go(self.project)
        with contextlib.closing(self.server.admin("postgres")) as conn:
            postgres_tables.drop_database(conn, self.access.database)       # lost
        self.access = postgres_store.Access(self.access.port, name, self.access.password, trail=self.access.trail)
        with mock.patch.object(store_tests.practice, "made_here", return_value=True):
            postgres_store.hold(self.project, self.access)
        self.assertEqual([x.raw for x in ledger_store.ledger_store(self.project).read_lines()], before)
        self.sign("scorecard")                                              # the triggers and the rights are the same, or this would be refused
        self.assertEqual(self.count(), (3, 3, 3))
        self.assertEqual(self.verify()[0], 0)
        self.assertEqual(len(audit_trail.everything(self.project)), 3)

    def test_the_recovery_drill(self):
        """What docs/web_app.md asks a person to do: sign, anchor, back up, lose the practice copy, start with the backup, see the signature, and sign on."""
        first = self.sign("door-counts")
        self.anchor()
        shutil.copy(self.project.root / anchors.FILE, self.into / "kept.jsonl")
        made = self.back_up()
        with contextlib.closing(self.server.admin("postgres")) as conn:
            postgres_tables.drop_database(conn, self.access.database)
        _, name = self.restore(made.folder)
        there = postgres_store.Access(self.access.port, name, self.access.password, trail=self.access.trail)
        with with_drafts(Project(ROOT), database=there) as copy:
            practice.take_back(copy, made.folder)
            app = self.there.sign_in(copy, "http://127.0.0.1:1", say=lambda _: None)
            said = "\n".join(lineage_review.verified(copy.project))
            self.assertRegex(said, "Chain: intact(.|\n)*Proofs: 1, each checked(.|\n)*every entry is covered")
            address, trip = app.start("#/", "")
            person, _ = app.who(app.come_back(self.there.visit(address, "owner"), trip).sid)
            self.assertEqual(person.signer, "contoso-owner")                # known from the backup, or linked again
            with mock.patch.object(self, "project", copy.project, create=True):
                self.assertEqual([e["item"] for e in self.entries()], [first["item"]])
                self.sign("price-list")
                self.assertEqual(len(self.entries()), 2)
            self.assertIn("not covered yet: 1 entry", "\n".join(lineage_review.verified(copy.project)))
            self.assertEqual([x["what"] for x in audit_trail.page(copy.project, "care")["items"]][0], "Restored a backup")
            self.assertEqual(audit_trail.page(copy.project, "decisions")["total"], 2)

    def test_a_restore_that_doesn_t_hold_leaves_no_database(self):
        self.sign()
        made = self.back_up().folder
        before = self.names()
        for what, break_it, words in (
                ("cut off", lambda f: (f / backups.DUMP).write_bytes((f / backups.DUMP).read_bytes()[:-3000]), "database.dump is damaged"),
                ("cut off, with the list changed too", lambda f: ((f / backups.DUMP).write_bytes((f / backups.DUMP).read_bytes()[:-3000]), again(f)), "pg_restore failed"),
                ("another ledger beside it", lambda f: ((f / backups.LEDGER).write_bytes(b""), again(f)), "don't hold the same entries"),
                ("a proof less", lambda f: again(f, proofs=2), "1 proofs, and 2 when the backup was made")):
            with self.subTest(what):
                copy = self.folder() / "backup"
                shutil.copytree(made, copy)
                break_it(copy)
                with self.assertRaisesRegex(BackupError, words) as e:
                    self.restore(copy, f"{self.access.database}_broken")
                self.assertNotRegex(str(e.exception), r"Contoso|@|eyJ|INSERT|COPY")
                self.assertEqual(self.names(), before)

    def test_only_into_an_empty_database(self):
        self.sign()
        made = self.back_up().folder
        for command in (None, "CREATE TABLE public.mine (x int)", "CREATE SCHEMA mine"):
            name = self.access.database
            if command:
                name = self.server.fresh().database + "_bare"
                with contextlib.closing(self.server.admin("postgres")) as conn:
                    postgres_tables.make_database(conn, name)
                with contextlib.closing(self.server.admin(name)) as conn:
                    conn.execute(command)
            with self.subTest(command), self.assertRaisesRegex(BackupError, "never writes over anything"):
                self.restore(made, name)
            self.assertIn(name, self.names())
        self.assertEqual(self.count(), (1, 1, 1))

    def test_an_old_backup_is_caught_by_the_anchor(self):
        self.sign("door-counts")
        old = self.back_up().folder
        self.sign("price-list")
        self.anchor()
        with self.assertRaisesRegex(TooOld, "knows 2 entries, and the ledger has 1"):
            self.restore(old, against=self.project.root / anchors.FILE)

    def test_it_is_one_moment_while_somebody_signs(self):
        """Somebody signs after the ledger was read and before pg_dump starts. The dump is of the same moment as the ledger beside it."""
        self.sign("door-counts")
        seen, real = self.check("price-list"), backups.tool

        def meanwhile(container, *command, **more):
            if command[0] == "pg_dump":
                self.write(seen, self.proof(seen))
            return real(container, *command, **more)
        with mock.patch.object(backups, "tool", meanwhile):
            made = self.back_up()
        self.assertEqual((self.count(), made.counts["entries"], made.counts["proofs"], made.counts["trail"]), ((2, 2, 2), 1, 1, 1))
        found, name = self.restore(made.folder)
        with contextlib.closing(self.server.admin(name)) as conn:
            self.assertEqual([conn.execute(f"SELECT count(*) FROM counterscribe.{t}").fetchone()[0] for t in ("ledger", "proofs", "signed_definitions", "audit")], [1, 1, 1, 1])

    def test_no_password_is_in_a_command_or_a_file(self):
        self.sign()
        asked, real = [], subprocess.run

        def looking(command, **more):
            asked.append(" ".join(map(str, command)) + str(more.get("env")))
            return real(command, **more)
        with mock.patch.object(backups.subprocess, "run", looking):
            made = self.back_up()
            self.restore(made.folder)
        self.assertGreater(len(asked), 2)
        secrets = [*self.server.passwords.values(), self.server._admin]
        kept_in = b"".join(p.read_bytes() for p in made.folder.rglob("*") if p.is_file())
        for secret in secrets:
            self.assertNotIn(secret, " ".join(asked))
            self.assertNotIn(secret.encode(), kept_in)

    def test_the_program_that_has_the_password_makes_it(self):
        self.sign()
        out = io.StringIO()
        with mock.patch.object(starter, "NAME", self.access.database), contextlib.redirect_stdout(out):
            starter.answer(json.dumps({"project": str(self.project.root), "backup": str(self.into)}), self.server.container, self.server.port, self.server.passwords["cs_backup"])
            starter.answer("not json", "x", 1, "x")
        made, wrong = map(json.loads, out.getvalue().splitlines())
        self.assertEqual((made["entries"], made["proofs"], backups.look(Path(made["made"])).practice), (1, 1, True))
        self.assertEqual(wrong, {"problem": "no backup was made (JSONDecodeError)"})

    @unittest.skipIf(os.environ.get("COUNTERSIGN_TEST_DATABASE_PORT"), "GitHub Actions starts the database itself")
    def test_a_check_restores_it_in_a_database_of_its_own(self):
        self.sign()
        made = self.back_up().folder
        said = practice_database.attempt(made)
        self.assertEqual(said["older"], False)
        self.assertIn("  Proofs: 1, and every entry that needs one has it", said["restored"])
        (made / backups.LEDGER).write_bytes(b"")
        with self.assertRaisesRegex(practice_database.NotStarted, "ledger.jsonl is damaged"):
            practice_database.attempt(made)

    # ---- the audit trail in the database

    def refused(self, conn, command: str, state: str) -> None:
        with self.subTest(command), self.assertRaises(psycopg.Error) as no:
            conn.execute(command)
        self.assertEqual(no.exception.sqlstate, state)

    def test_who_may_do_what_with_the_trail(self):
        self.sign()
        add = "INSERT INTO counterscribe.audit (at, what, line) VALUES ('x', 'y', '{\"at\": \"x\", \"what\": \"y\"}')"
        change = ("UPDATE counterscribe.audit SET what = 'x'", "DELETE FROM counterscribe.audit", "TRUNCATE counterscribe.audit", "DROP TABLE counterscribe.audit",
                  "ALTER TABLE counterscribe.audit DISABLE TRIGGER ALL")
        app = self.as_role("cs_app")
        app.execute(add)
        for command in ("SELECT * FROM counterscribe.audit", "SELECT last_value FROM counterscribe.audit_id_seq", "COPY counterscribe.audit TO STDOUT", add + " RETURNING line", *change):
            self.refused(app, command, "42501")
        for role in ("cs_trail", "cs_backup"):
            conn = self.as_role(role)
            self.assertEqual(conn.execute("SELECT count(*) FROM counterscribe.audit").fetchone(), (2,))
            for command in (add, *change):
                self.refused(conn, command, "42501")
        for command in ("SELECT * FROM counterscribe.ledger", "SELECT * FROM counterscribe.proofs"):
            self.refused(self.as_role("cs_trail"), command, "42501")
        self.refused(self.as_role("cs_backup"), "INSERT INTO counterscribe.signed_definitions (name, body) VALUES ('x', 'x')", "42501")
        self.refused(self.as_role("cs_read"), "SELECT * FROM counterscribe.audit", "42501")
        owner = self.as_role("cs_owner")
        self.refused(owner, change[0], "P0001")
        self.refused(owner, add.replace("'y',", "'another',", 1), "23514")
        self.assertEqual(postgres_tables.remove_old_lines(owner, "1"), 0)   # what no role of the app may, its owner does: old lines
        self.assertEqual(postgres_tables.remove_old_lines(owner, "y"), 2)

    def test_saved_together_or_not_at_all(self):
        seen = self.check()
        with contextlib.closing(self.server.admin(self.access.database)) as admin:
            admin.execute("REVOKE INSERT ON counterscribe.audit FROM cs_app")
            with self.assertRaises(lineage_review.NotWritten) as no:
                self.write(seen, self.proof(seen))
            self.assertTrue(no.exception.trail)
            self.assertEqual(self.count(), (0, 0, 0))
            with self.person():
                self.assertEqual([p[1] for p in lineage_review.check(self.project, store_tests.fd.wish("door-counts")).problems], [ledger_store.NO_TRAIL])
            admin.execute("GRANT INSERT ON counterscribe.audit TO cs_app")
            real = postgres_store._run

            def fails(conn, command, *values):
                if "INSERT INTO counterscribe.ledger" in command:
                    raise lineage_review.ledger.LedgerError("made up")
                return real(conn, command, *values)
            with mock.patch.object(postgres_store, "_run", fails), self.assertRaises(lineage_review.NotWritten):
                self.write(seen, self.proof(seen))
            self.assertEqual((self.count(), admin.execute("SELECT count(*) FROM counterscribe.audit").fetchone()), ((0, 0, 0), (0,)))
        self.write(seen, self.proof(seen))
        shown, = audit_trail.page(self.project)["items"]
        self.assertEqual((shown["what"], shown["who"], shown["entry"]), ("Signed a decision", "contoso-owner", ledger_store.ledger_store(self.project).head()[7:19]))
        self.assertEqual(audit_trail.page(self.project, "in")["total"], 0)
        self.assertEqual(audit_trail.page(self.project, "", shown["at"])["total"], 1)
        self.assertEqual(audit_trail.page(self.project, "", "", shown["at"])["total"], 0)


if __name__ == "__main__":
    unittest.main()
