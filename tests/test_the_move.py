"""Moving a ledger from its file into PostgreSQL and back (platform plan, commit 6): the same bytes, everything it refuses, and a move that is stopped halfway."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import psycopg

from tests import test_proofs
from tests.database import database
from tests.support import ROOT

import move_ledger  # noqa: E402  (scripts)

from countersign_core import audit_trail, ledger, ledger_move, postgres_tables, practice_database, proofs
from countersign_core.ledger_move import MoveError
from countersign_core.ledger_store import LEDGER_FILE
from countersign_core.project import Project


class Stopped(BaseException):
    """The program ends here, as if somebody pulled the plug: nothing may catch it."""


class Moving(unittest.TestCase):
    """A practice copy where a made-up person signed two decisions, with their proofs, and an empty database for each test."""
    person, proof, check, write, sign = (getattr(test_proofs.Saving, n) for n in ("person", "proof", "check", "write", "sign"))
    there_roles = test_proofs.Saving.there_roles

    @classmethod
    def setUpClass(cls):
        cls.server = database()
        test_proofs.Saving.setUpClass.__func__(cls)
        shutil.rmtree(cls.project.root / proofs.FOLDER, ignore_errors=True)
        maker = cls("test_every_byte_comes_back")
        for name in ("door-counts", "price-list"):
            maker.sign(name)
        cls.found = ledger_move.source(cls.project)

    def setUp(self):
        self.access = self.server.fresh()
        self.conn = self.enterContext(contextlib.closing(self.server.admin(self.access.database)))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))

    def rows(self) -> tuple:
        with contextlib.closing(self.server.admin(self.access.database)) as conn:
            return conn.execute(ledger_move._COUNT).fetchone()

    def copied(self) -> Project:
        """The project's files somewhere else, for a test that breaks them."""
        shutil.copytree(self.project.root, self.folder / "project", ignore=shutil.ignore_patterns(".git"))
        return Project(self.folder / "project")

    def test_every_byte_comes_back(self):
        before = (self.project.root / LEDGER_FILE).read_bytes()
        ledger_move.copy(self.found, self.conn)
        self.assertEqual(self.rows(), (2, 2, 2, len(self.found.trail)))
        ledger_move.compare(self.found, self.conn)
        self.assertEqual(ledger_move.export(self.conn, self.folder / "out.jsonl"), before)
        self.assertEqual((self.folder / "out.jsonl").read_bytes(), before)
        self.assertEqual((self.project.root / LEDGER_FILE).read_bytes(), before)
        self.assertEqual(postgres_tables.differences(self.conn), [])

    def test_the_real_ledger_is_only_read(self):
        """Every way to open its file is watched: none of them writes."""
        opened, real = [], io.open

        def watching(file, mode="r", *args, **more):
            if str(file).endswith("signoffs.jsonl") and str(file).startswith(str(ROOT)):
                opened.append(mode)
            return real(file, mode, *args, **more)
        before = [(p, p.read_bytes()) for p in (ROOT / LEDGER_FILE, ROOT / "governance/organization.yml")]
        with mock.patch("builtins.open", watching), mock.patch("io.open", watching):
            said = ledger_move.rehearse(Project(ROOT), self.conn)
        self.assertTrue(opened)
        self.assertEqual({m for m in opened if set(m) & set("wax+")}, set())
        self.assertEqual([(p, p.read_bytes()) for p, _ in before], before)
        count = len(before[0][1].splitlines())
        self.assertIn(f"3. Compared: {count} entries", "\n".join(said))
        self.assertEqual(self.rows()[0], count + 1)                        # with the made-up one, in the throwaway database only

    def test_only_into_empty_tables(self):
        adds = {"ledger": "INSERT INTO counterscribe.ledger (seq, raw, hash, prev) VALUES (1, %s, %s, %s)", "proofs": "INSERT INTO counterscribe.proofs (name, body) VALUES (%s, %s)",
                "signed_definitions": "INSERT INTO counterscribe.signed_definitions (name, body) VALUES (%s, %s)", "audit": "INSERT INTO counterscribe.audit (at, what, line) VALUES (%s, %s, %s)"}
        one = next(iter(self.found.proofs.items()))
        values = {"ledger": (self.found.raws[0], ledger.line_hash(self.found.raws[0]), ledger.GENESIS), "proofs": one, "signed_definitions": one, "audit": audit_trail.columns(self.found.trail[0])}
        for table, command in adds.items():
            access = self.server.fresh()
            with self.subTest(table), contextlib.closing(self.server.admin(access.database)) as conn:
                conn.execute(command, values[table])
                before = conn.execute(ledger_move._COUNT).fetchone()
                with self.assertRaisesRegex(MoveError, "isn't empty, and a move never adds"):
                    ledger_move.copy(self.found, conn)
                self.assertEqual(conn.execute(ledger_move._COUNT).fetchone(), before)

    def test_only_into_this_version_s_tables(self):
        self.conn.execute("GRANT UPDATE ON counterscribe.ledger TO cs_app")
        with self.assertRaisesRegex(MoveError, "rights of cs_app on table ledger"):
            ledger_move.copy(self.found, self.conn)
        self.assertEqual(self.rows(), (0, 0, 0, 0))

    def test_a_ledger_that_doesn_t_verify(self):
        project = self.copied()
        path = project.root / LEDGER_FILE
        good = path.read_bytes()
        lines = good.splitlines(keepends=True)
        for what, data, words in (("a changed letter", good.replace(b"Business Owner", b"Product Owner", 1), "chain broken"), ("a line less", lines[1], "chain broken"),
                                  ("cut off", good[:-30], "empty line|no end"), ("other line breaks", good.replace(b"\n", b"\r\n"), "line break"),
                                  ("an empty line", good + b"\n", "."), ("nothing in it", b"", "it is empty")):
            with self.subTest(what):
                path.write_bytes(data)
                with self.assertRaisesRegex(MoveError, words) as no:
                    ledger_move.source(project)
                self.assertNotRegex(str(no.exception), "Contoso|@|eyJ")
        path.write_bytes(good)
        ledger_move.source(project)

    def test_a_missing_or_changed_proof_or_definition(self):
        for folder, words in ((proofs.FOLDER, "proof"), ("governance/signed", "definition")):
            for what, change in (("missing", Path.unlink), ("changed", lambda p: p.write_bytes(p.read_bytes() + b" "))):
                with self.subTest(folder, what=what):
                    shutil.rmtree(self.folder / "project", ignore_errors=True)
                    project = self.copied()
                    change(next((project.root / folder).glob("*.json")))
                    with self.assertRaisesRegex(MoveError, words):
                        ledger_move.source(project)

    def test_a_copy_that_differs_is_never_saved(self):
        """Something between the file and the tables gets one thing wrong. Each is found before anything is saved."""
        real = ledger_move._add
        for what, wrong, words in (("a line less", lambda c, seq, raw: seq == 2 or real(c, seq, raw), "1 entries, and 2 in the file; another newest hash; the exported file"),
                                   ("another text", lambda c, seq, raw: real(c, seq, raw if seq == 1 else ledger.chained_lines(ledger.line_hash(self.found.raws[0]), [{"item": "x"}])[0][0]),
                                    "another newest hash")):
            with self.subTest(what), mock.patch.object(ledger_move, "_add", wrong), self.assertRaisesRegex(MoveError, words):
                ledger_move.copy(self.found, self.conn)
            self.assertEqual(self.rows(), (0, 0, 0, 0))

    def test_what_compare_finds_afterwards(self):
        ledger_move.copy(self.found, self.conn)
        for table, column in (("proofs", "body"), ("signed_definitions", "body"), ("ledger", "raw")):
            copy = self.server.clone(self.access)
            with self.subTest(table), contextlib.closing(self.server.admin(copy.database)) as conn:
                conn.execute(f"ALTER TABLE counterscribe.{table} DISABLE TRIGGER USER")
                if table != "ledger":
                    conn.execute(f"ALTER TABLE counterscribe.{table} DROP CONSTRAINT {table.removeprefix('signed_')}_match")
                conn.execute(f"UPDATE counterscribe.{table} SET {column} = {column} || ' '")
                with self.assertRaisesRegex(MoveError, "isn't the same as the file"):
                    ledger_move.compare(self.found, conn)

    def test_stopped_halfway(self):
        """Killed after the first entry, or cut off by the server: the tables are empty, the file is untouched, and the next move works."""
        before, real = (self.project.root / LEDGER_FILE).read_bytes(), ledger_move._add

        def killed(c, seq, raw):
            real(c, seq, raw)
            self.assertEqual(self.rows()[0], 0)                            # nobody sees half of it
            raise Stopped

        def cut_off(c, seq, raw):
            real(c, seq, raw)
            with contextlib.closing(self.server.admin("postgres")) as other:
                other.execute("SELECT pg_terminate_backend(%s)", [conn.info.backend_pid])
        for how, kind in ((killed, Stopped), (cut_off, psycopg.Error)):
            conn = self.enterContext(contextlib.closing(self.server.admin(self.access.database)))
            with self.subTest(kind.__name__), mock.patch.object(ledger_move, "_add", how), self.assertRaises(kind):
                ledger_move.copy(self.found, conn)
            self.assertEqual(self.rows(), (0, 0, 0, 0))
            self.assertEqual((self.project.root / LEDGER_FILE).read_bytes(), before)
        ledger_move.copy(self.found, self.conn)
        self.assertEqual(self.rows(), (2, 2, 2, len(self.found.trail)))

    def test_somebody_who_signs_there_meanwhile_waits(self):
        """The tables are locked until it is saved, so nothing gets in between."""
        real, done = ledger_move._add, []

        def other() -> None:
            with contextlib.closing(self.server.sign_in(self.access.database, "cs_app")) as conn, contextlib.suppress(psycopg.Error):
                conn.execute("SET lock_timeout = '200ms'")
                conn.execute("INSERT INTO counterscribe.audit (at, what, line) VALUES (%s, %s, %s)", audit_trail.columns(self.found.trail[0]))
                done.append("in between")

        def slowly(c, seq, raw):
            real(c, seq, raw)
            if seq == 1:
                thread = threading.Thread(target=other)
                thread.start()
                thread.join(10)
        with mock.patch.object(ledger_move, "_add", slowly):
            ledger_move.copy(self.found, self.conn)
        self.assertEqual((done, self.rows()), ([], (2, 2, 2, len(self.found.trail))))

    def test_an_export_never_writes_over_a_file(self):
        ledger_move.copy(self.found, self.conn)
        mine = self.folder / "mine.jsonl"
        mine.write_text("mine")
        with self.assertRaisesRegex(MoveError, "never writes over one"):
            ledger_move.export(self.conn, mine)
        self.assertEqual(mine.read_text(), "mine")

    def test_what_may_take_the_file_s_place(self):
        old = self.found.data
        more = old + ledger_move._as_file([ledger.chained_lines(self.found.head, [{**ledger.parse_line(1, self.found.raws[0]).entry, "item": "x"}])[0][0]])
        self.assertEqual(ledger_move.goes_back(old, old), 0)
        for wrong in (old[:-40], b"\n" + old, old.replace(b"Owner", b"0wner", 1)):
            with self.assertRaisesRegex(MoveError, "lines at its end"):
                ledger_move.goes_back(old, wrong)
        with self.assertRaisesRegex(MoveError, "doesn't verify"):          # the same proof behind two entries
            ledger_move.goes_back(old, more)

    def test_a_ledger_in_a_database_already(self):
        with mock.patch.object(ledger_move, "in_database", return_value=True), self.assertRaisesRegex(MoveError, "in a database already"):
            ledger_move.source(self.project)

    @unittest.skipIf(os.environ.get("COUNTERSIGN_TEST_DATABASE_PORT"), "GitHub Actions starts the database itself")
    def test_the_command(self):
        root = self.folder / "empty"
        (root / "governance").mkdir(parents=True)
        (root / "governance/organization.yml").write_text("adapters:\n  ledger_store: jsonl\n")
        for where, code, words in ((ROOT, 0, "check-append accepts it"), (root, 1, "It doesn't hold: the ledger can't be read")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(move_ledger.main(["rehearse", "--in", str(where)]), code, out.getvalue())
            self.assertRegex(out.getvalue(), words)
            self.assertIn("The database is stopped and removed.", out.getvalue())
        with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
            move_ledger.main(["move"])                                     # there is no such command
        self.assertTrue(callable(practice_database.rehearse))


if __name__ == "__main__":
    unittest.main()
