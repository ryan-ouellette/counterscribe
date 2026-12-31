"""Starting and removing the practice copy's database (platform plan, commit 3), and the check in the app's own window. Docker is made up in the first class. The
second starts one container for real, with the tests' label, and shows that it goes away with the program that asked for it."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from tests.database import Relay, database
from tests.support import ROOT
from tests.test_practice import not_a_test_run

sys.path.insert(0, str(ROOT / "scripts" / "web_app"))
import main as web_main  # noqa: E402

import practice_database as starter  # noqa: E402

from countersign_core import ledger, ledger_store, lineage_review, postgres_store, practice, practice_database
from countersign_core.practice_people import NotStarted
from countersign_core.project import Project


class Starting(unittest.TestCase):
    """The starter, with a made-up Docker: what it asks for, and what it says when it can't start."""

    def run_it(self, docker, *options: str, taken: bool = False, ready=None) -> tuple[int, dict]:
        self.asked, out = [], io.StringIO()

        def made_up(*args, env=None):
            self.asked.append((args, env))
            found = docker(args)
            return "" if found is None and args[0] != "ps" else found
        with mock.patch.object(starter, "docker", made_up), mock.patch.object(starter.postgres_store, "port_taken", return_value=taken), \
                mock.patch.object(starter, "make_ready", ready or (lambda *_: None)), mock.patch.object(starter, "take_away") as self.taken_away, \
                mock.patch.object(starter.signal, "signal"), mock.patch("sys.stdin", io.StringIO("")), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()) as self.last:
            code = starter.main(list(options))
        return code, json.loads(out.getvalue())

    def test_what_is_wrong_is_said_before_anything_starts(self):
        for what, docker, taken, wanted in (("not running", lambda a: None, False, "Docker isn't running"),
                                            ("one is left", lambda a: "counterscribe-practice-db-old" if "-a" in a else "x", False, "docker rm -f -v counterscribe-practice-db-old"),
                                            ("the port", lambda a: "" if "-a" in a else "x", True, "Another program uses port 5433.*Stop that program")):
            with self.subTest(what):
                code, said = self.run_it(docker, taken=taken)
                self.assertEqual((code, list(said)), (1, ["problem"]))
                self.assertRegex(said["problem"], wanted)
                self.assertFalse([a for a, _ in self.asked if a[0] in ("run", "rm", "pull")])

    def test_an_image_that_isn_t_there_is_never_downloaded(self):
        with mock.patch.object(starter, "docker", lambda *a, **_: None if a[0] == "image" else "x"), self.assertRaisesRegex(starter.NotStarted, "docker pull postgres:18.7-alpine@sha256:"):
            starter.check(False)

    def test_no_password_is_in_the_command_and_the_app_gets_its_own_two_only(self):
        given = {}
        code, said = self.run_it(lambda a: "127.0.0.1:5433" if a[0] == "port" else "" if "-a" in a else "x", ready=lambda port, admin, passwords, _: given.update(admin=admin, **passwords))
        self.assertEqual((code, set(said), set(given)), (0, {"port", "database", "container", "password", "trail"}, {"admin", "cs_app", "cs_trail", "cs_backup"}))
        self.assertEqual(said["trail"], given["cs_trail"])
        self.assertNotIn(given["cs_backup"], json.dumps(said))
        self.assertEqual((said["password"], said["port"]), (given["cs_app"], 5433))
        self.assertNotIn(given["admin"], json.dumps(said))
        run, env = next((a, e) for a, e in self.asked if a[0] == "run")
        self.assertEqual(env["POSTGRES_PASSWORD"], given["admin"])
        for value in given.values():
            self.assertNotIn(value, " ".join(p for a, _ in self.asked for p in a) + self.last.getvalue())
        for part in ("--pull=never", "127.0.0.1:5433:5432", "no-new-privileges", "--rm", "256m", "log_statement=none"):
            self.assertIn(part, run)
        self.taken_away.assert_called_once_with(5433, given["admin"])
        self.assertEqual(self.asked[-2][0], ("rm", "--force", "--volumes", said["container"]))

    def test_a_start_that_fails_halfway_still_removes_it(self):
        def ready(*_):
            raise starter.NotStarted("The database didn't answer within 90 seconds.")
        code, said = self.run_it(lambda a: "127.0.0.1:5433" if a[0] == "port" else "" if "-a" in a else "x", ready=ready)
        self.assertEqual((code, said), (1, {"problem": "The database didn't answer within 90 seconds."}))
        self.assertEqual(self.asked[-2][0][0], "rm")

    def test_the_app_says_what_the_starter_said(self):
        with mock.patch.object(practice_database, "STARTER", ROOT / "tests" / "no_such_file.py"), self.assertRaisesRegex(NotStarted, "stopped before it said why"), practice_database.running():
            pass


class ForReal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = database()

    @unittest.skipIf(os.environ.get("COUNTERSIGN_TEST_DATABASE_PORT"), "GitHub Actions starts the database itself")
    def test_it_goes_away_with_the_program_that_was_killed(self):
        code = ("import sys, time; sys.path.insert(0, 'scripts')\nfrom countersign_core.practice_database import started\n"
                "with started('--tests') as said:\n    print(said['container'], flush=True); time.sleep(60)")
        with subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True) as p:
            name = p.stdout.readline().strip()
            self.assertIn(name, starter.docker("ps", "--format", "{{.Names}}"))
            p.kill()
        until = time.monotonic() + 40
        while name in starter.docker("ps", "-a", "--format", "{{.Names}}") and time.monotonic() < until:
            time.sleep(0.5)
        self.assertNotIn(name, starter.docker("ps", "-a", "--format", "{{.Names}}"))

    def test_the_administrator_can_t_get_in_any_more(self):
        """What take_away does, as somebody else who is a superuser: the tests need the real one again afterwards."""
        with contextlib.closing(self.server.admin("postgres")) as admin:
            admin.execute("CREATE ROLE made_up_admin SUPERUSER LOGIN PASSWORD 'made-up'")
            self.addCleanup(self._drop)
            with mock.patch.object(starter, "ADMIN", "made_up_admin"), mock.patch.object(starter, "NAME", "postgres"):
                access = postgres_store.Access(self.server.port, "postgres", "made-up", "made_up_admin")
                postgres_store.connect(access).close()
                real = postgres_store.connect

                class Told:
                    def __init__(self, conn): self.conn = conn
                    def execute(self, text): self.conn.execute(text.replace("ROLE postgres", "ROLE made_up_admin"))
                    def close(self): self.conn.close()
                with mock.patch.object(starter.postgres_store, "connect", lambda a: Told(real(a))):
                    starter.take_away(self.server.port, "made-up")
                with self.assertRaises(ledger_store.LedgerDown):
                    postgres_store.connect(access)

    def _drop(self) -> None:
        with contextlib.closing(self.server.admin("postgres")) as admin:
            admin.execute("DROP ROLE made_up_admin")

    def test_a_practice_copy_with_its_examples_in_the_database(self):
        access = self.server.fresh()
        with not_a_test_run(), contextlib.closing(Relay(access.port)) as line:
            through = postgres_store.Access(line.port, access.database, access.password)
            with practice.make(Project(ROOT), examples=True, database=through) as copy:
                self.assertFalse((copy.project.root / "governance/signoffs.jsonl").exists())
                self.assertEqual(len(ledger.entries(ledger_store.ledger_store(copy.project))), 4)
                for path in copy.project.root.rglob("*"):                    # the password is in no file of the copy
                    if path.is_file() and path.stat().st_size < 2**20:
                        self.assertNotIn(access.password.encode(), path.read_bytes(), path)
                said = "\n".join(lineage_review.verified(copy.project))
                self.assertRegex(said, r"PostgreSQL on this computer \(port \d+\), 4 entries\n  Chain: intact\n  Definitions: 4, and each matches its name\n  Proofs: 0,")
                self.press_enter(copy.project, "Chain: intact")
                line.cut()
                self.press_enter(copy.project, "Not checked: The ledger's database doesn't answer")
            with self.assertRaises(Exception):
                ledger_store.ledger_store(copy.project)

    def press_enter(self, project, wanted: str) -> None:
        presses, out = [web_main.ENTER], io.StringIO()
        with contextlib.redirect_stdout(out), web_main.answering_keys({web_main.ENTER: lambda: web_main.checked(project)}, lambda: presses.pop() if presses else ""):
            until = time.monotonic() + 30
            while wanted not in out.getvalue() and time.monotonic() < until:
                time.sleep(0.1)
        self.assertIn(wanted, out.getvalue())


if __name__ == "__main__":
    unittest.main()
