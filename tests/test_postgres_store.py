"""The ledger in PostgreSQL (platform plan, commit 3): what the database itself refuses, two people at once, a program or a database that stops, and the same bytes
as the file. The forbidden commands go straight to PostgreSQL, past our code. Low load here: two processes with five connections each at the most."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import psycopg

from tests import database_writers as writers, fake_decisions as fd, test_proofs
from tests.fake_ai import with_drafts
from tests.database import LARGE, Relay, database, held
from tests.fake_oidc import FakeOidc
from tests.support import ROOT
from tests.test_practice import not_a_test_run

from countersign_core import kept, ledger, ledger_store, lineage_review, postgres_store, postgres_tables, practice, proofs, signing, snapshots
from countersign_core.ledger_store import JsonlLedgerStore, LedgerBusy, LedgerDown, LedgerUnsure
from countersign_core.postgres_store import Access
from countersign_core.project import Project
from countersign_core.settings import SettingsError, load_setting

TABLES = ("ledger", "signed_definitions", "proofs")
ADD = "INSERT INTO counterscribe.ledger (seq, raw, hash, prev) VALUES (%s, %s, %s, %s)"
ODD = {"quotes and SQL": "It's \"done\"'); DROP TABLE counterscribe.ledger; -- %s %(x)s {} \\ $$", "other languages": "Überprüft: données à jour, 売上高, Проверено, مُراجَع, 👩‍💼",
       "line breaks": "First line\nsecond line\r\nthird\ttab\u2028and more", "long": "Très long, " * 20_000, "what looks like a zero character": "a\\u0000b \\"}


def line(prev: str, item: str = "metric:x", **more) -> tuple[str, str, str]:
    raw = ledger.serialize({**writers.entry(item), "prev": prev, **more})
    return raw, ledger.line_hash(raw), prev


class Straight(unittest.TestCase):
    """Past our code, as each role."""

    @classmethod
    def setUpClass(cls):
        cls.server = database()

    def setUp(self):
        self.access = self.server.fresh()
        self.store, end = writers.store_in(self.access)
        self.addCleanup(end)
        ledger.append(self.store, [writers.entry("metric:a"), writers.entry("metric:b")], ledger.GENESIS)
        self.before = [x.raw for x in self.store.read_lines()]

    def as_role(self, role: str, **more) -> psycopg.Connection:
        return self.enterContext(contextlib.closing(self.server.sign_in(self.access.database, role, **more)))

    def refused(self, conn, command: str, *states: str) -> None:
        with self.subTest(command[:90]), self.assertRaises(psycopg.Error) as no:
            conn.execute(command)
        self.assertIn(no.exception.sqlstate, states, f"{command}: {no.exception}")

    def test_what_the_app_may_not_do(self):
        app, no = self.as_role("cs_app"), "42501"                             # insufficient_privilege: PostgreSQL's own no
        for t in TABLES:
            column = "raw" if t == "ledger" else "body"
            for command in (f"UPDATE counterscribe.{t} SET {column} = {column}", f"DELETE FROM counterscribe.{t}", f"TRUNCATE counterscribe.{t}", f"DROP TABLE counterscribe.{t}",
                            f"ALTER TABLE counterscribe.{t} DISABLE TRIGGER ALL", f"ALTER TABLE counterscribe.{t} ADD COLUMN extra text",
                            f"DROP TRIGGER never ON counterscribe.{t}", f"ALTER TABLE counterscribe.{t} OWNER TO cs_app", f"SELECT * FROM counterscribe.{t} FOR UPDATE",
                            f"CREATE INDEX ON counterscribe.{t} (written_at)"):
                self.refused(app, command, no)
        self.refused(app, "INSERT INTO counterscribe.signed_definitions (name, body) VALUES (encode(sha256('x'), 'hex'), 'x') ON CONFLICT (name) DO UPDATE SET body = 'y'", no)
        self.refused(app, "MERGE INTO counterscribe.ledger l USING (SELECT 1 AS seq) s ON l.seq = s.seq WHEN MATCHED THEN DELETE", no)
        self.refused(app, "CREATE OR REPLACE FUNCTION counterscribe.follows() RETURNS trigger LANGUAGE sql AS ''", no, "42P13")
        for command in ("CREATE TABLE counterscribe.more (x int)", "CREATE SCHEMA more", "CREATE TEMP TABLE more (x int)", "CREATE TABLE public.more (x int)", "SET ROLE cs_owner",
                        "SET SESSION AUTHORIZATION cs_owner", "SET session_replication_role = replica", "ALTER ROLE cs_app SUPERUSER", "CREATE ROLE more", "CREATE DATABASE more",
                        "COPY counterscribe.ledger TO PROGRAM 'cat'", "COPY counterscribe.ledger TO '/tmp/x'", "SELECT pg_read_file('/etc/passwd')",
                        "DROP SCHEMA counterscribe CASCADE", "SELECT rolpassword FROM pg_catalog.pg_authid"):
            self.refused(app, command, no)
        for t in TABLES:
            with contextlib.closing(self.server.sign_in(self.access.database, autocommit=False)) as inside:
                self.refused(inside, f"LOCK TABLE counterscribe.{t} IN ACCESS EXCLUSIVE MODE", no)
        app.execute("GRANT UPDATE ON counterscribe.ledger TO cs_app")                # a warning and nothing else, which is why the rights are read again below
        self.assertEqual(postgres_tables.differences(app), [])
        self.assertEqual([x.raw for x in self.store.read_lines()], self.before)

    def test_the_owner_is_stopped_too_until_they_take_the_trigger_off(self):
        for who in ("cs_owner", "postgres"):
            conn = self.as_role(who)
            for t in TABLES:
                for command in (f"UPDATE counterscribe.{t} SET written_at = now()", f"DELETE FROM counterscribe.{t}", f"TRUNCATE counterscribe.{t}"):
                    self.refused(conn, command, "P0001")
        self.assertEqual([x.raw for x in self.store.read_lines()], self.before)

    def test_what_reading_only_means(self):
        read = self.as_role("cs_read")
        self.assertEqual(read.execute("SELECT count(*) FROM counterscribe.ledger").fetchone(), (2,))
        self.assertEqual(read.execute("SELECT count(*) FROM counterscribe.signed_definitions").fetchone(), (0,))
        for command in ("SELECT * FROM counterscribe.proofs", "INSERT INTO counterscribe.ledger VALUES (3, '', '', '')", "DELETE FROM counterscribe.ledger", "SET ROLE cs_app"):
            self.refused(read, command, "42501")

    def test_only_a_line_that_follows_the_newest_one_gets_in(self):
        app, newest = self.as_role("cs_app"), ledger.line_hash(self.before[-1])
        raw, own, _ = line(newest)
        old = ledger.line_hash(self.before[0])
        broken = raw.replace(", ", ",\n", 1)
        for what, values in {"the same number": (2, raw, own, newest), "a number too far": (4, raw, own, newest), "after an earlier line": (3, *line(old)),
                             "after nothing": (3, *line(ledger.GENESIS)), "another hash": (3, raw, old, newest), "a prev beside another text": (3, line(old)[0], line(old)[1], newest),
                             "two lines": (3, broken, ledger.line_hash(broken), newest)}.items():
            with self.subTest(what), self.assertRaises(psycopg.errors.RaiseException):
                app.execute(ADD, values)
        for what, values, error in (("no JSON", (3, "x", ledger.line_hash("x"), newest), psycopg.errors.InvalidTextRepresentation),
                                    ("no hash", (3, raw, None, newest), psycopg.Error), ("a definition under another name", None, psycopg.errors.CheckViolation)):
            with self.subTest(what), self.assertRaises(error):
                app.execute(ADD, values) if values else app.execute("INSERT INTO counterscribe.signed_definitions (name, body) VALUES (%s, %s)", ("0" * 64, b"x"))
        app.execute(ADD, (3, raw, own, newest))
        self.assertEqual(ledger.verify_chain(self.store), [])

    def test_the_rights_are_the_ones_in_the_plan(self):
        found = postgres_tables.shape(self.as_role("cs_read"))
        self.assertEqual({k: v for k, v in found.items() if k.startswith(("rights of cs_app on table", "rights of cs_read on table"))},
                         {**{f"rights of cs_app on table {t}": "INSERT, SELECT" for t in TABLES}, "rights of cs_app on table audit": "INSERT", **{f"rights of cs_read on table {t}": "SELECT" for t in TABLES[:2]}})
        self.assertFalse([k for k in found if "everybody" in k])
        self.assertEqual(found, postgres_tables.EXPECTED)

    def test_anything_that_is_different_stops_signing_and_is_named(self):
        cases = {"DROP TRIGGER follows ON counterscribe.ledger": "trigger follows on ledger is missing",
                 "ALTER TABLE counterscribe.ledger DISABLE TRIGGER never": "trigger never on ledger: .*switched off",
                 "ALTER TABLE counterscribe.proofs ENABLE TRIGGER never": "trigger never on proofs: .*not always on",
                 "ALTER TABLE counterscribe.ledger DROP CONSTRAINT ledger_prev": "rule ledger_prev on ledger is missing",
                 "GRANT UPDATE ON counterscribe.ledger TO cs_app": "rights of cs_app on table ledger: INSERT, SELECT, UPDATE, instead of INSERT, SELECT",
                 "GRANT UPDATE (raw) ON counterscribe.ledger TO cs_app": "rights of cs_app on column ledger.raw: UPDATE, and there should be none",
                 "GRANT SELECT ON counterscribe.proofs TO PUBLIC": "rights of everybody on table proofs",
                 "GRANT SELECT ON counterscribe.proofs TO cs_read": "rights of cs_read on table proofs",
                 "CREATE TABLE counterscribe.more (x int)": "table more",
                 "ALTER TABLE counterscribe.ledger ADD COLUMN more text": "column ledger.more",
                 "ALTER TABLE counterscribe.ledger ENABLE ROW LEVEL SECURITY": "table ledger: .*hides rows",
                 "CREATE RULE quiet AS ON INSERT TO counterscribe.proofs DO INSTEAD NOTHING": "table proofs: .*rewrites commands",
                 "CREATE OR REPLACE FUNCTION counterscribe.never() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NULL; END'": "function never isn't this version's",
                 "ALTER TABLE counterscribe.ledger OWNER TO postgres": "table ledger: owned by postgres"}
        admin = self.as_role("postgres", autocommit=False)
        for command, wanted in cases.items():
            with self.subTest(command):
                admin.execute(command)
                self.assertRegex("; ".join(postgres_tables.differences(admin)), wanted)
                admin.rollback()
        admin.execute("GRANT UPDATE ON counterscribe.ledger TO cs_app")
        admin.commit()
        with self.assertRaisesRegex(ledger.LedgerError, "isn't as this version expects.*rights of cs_app on table ledger"):
            ledger.append(self.store, [writers.entry("metric:c")], self.store.head())
        self.assertEqual([x.raw for x in self.store.read_lines()], self.before)

    def test_a_right_of_another_role_that_the_app_gets_is_named(self):
        admin = self.as_role("postgres", autocommit=False)                    # rolled back: roles belong to the whole server
        admin.execute("GRANT pg_write_all_data TO cs_app")
        self.assertIn("role cs_app: has the rights of pg_write_all_data, instead of has no other role", postgres_tables.differences(admin))
        admin.rollback()

    def test_a_database_without_the_tables(self):
        admin = self.as_role("postgres", autocommit=False)
        admin.execute("DROP SCHEMA counterscribe CASCADE")
        self.assertEqual(postgres_tables.differences(admin), ["the ledger's tables aren't there"])


class Writers(unittest.TestCase):
    """What the ledger promises when several write, with made-up entries and no project."""

    @classmethod
    def setUpClass(cls):
        cls.server = database()

    def setUp(self):
        self.access = self.server.fresh()
        self.store, end = writers.store_in(self.access)
        self.addCleanup(end)

    def add(self, item: str) -> list[dict]:
        mine = [writers.entry(item)]
        return ledger.append(self.store, mine, self.store.head(), again=lambda: mine)

    def straight(self, item: str, conn) -> None:
        """Without the lock, as a program that isn't ours could."""
        seq, prev = conn.execute("SELECT seq, hash FROM counterscribe.ledger ORDER BY seq DESC LIMIT 1").fetchone() or (0, ledger.GENESIS)
        conn.execute(ADD, (seq + 1, *line(prev, item)))

    def items(self) -> list[str]:
        self.assertEqual(ledger.verify_chain(self.store), [])
        return [e["item"] for e in ledger.entries(self.store)]

    def other(self, **more) -> psycopg.Connection:
        return self.enterContext(contextlib.closing(self.server.sign_in(self.access.database, **more)))

    def test_many_at_once(self):
        self.assertEqual(writers.many(self.access, processes=2, writers=5, each=2), [])
        self.assertEqual(writers.problems(self.access, 20), [])

    @unittest.skipUnless(LARGE, "the large test runs in GitHub Actions only")
    def test_many_more_at_once(self):
        self.assertEqual(writers.many(self.access, processes=4, writers=5, each=10), [])
        self.assertEqual(writers.problems(self.access, 200), [])

    def test_one_that_skips_the_lock_before_and_after(self):
        other = self.other()
        self.straight("metric:1", other)
        self.add("metric:2")
        self.straight("metric:3", other)
        self.add("metric:4")
        self.assertEqual(self.items(), [f"metric:{i}" for i in range(1, 5)])

    def test_one_that_skips_the_lock_in_the_middle(self):
        """Theirs is saved after ours looked at the newest line: ours is refused, and nothing of it is saved."""
        other, real = self.other(), postgres_store._run
        self.add("metric:1")

        def run(conn, text, values=()):
            if text.startswith("INSERT"):
                self.straight("metric:theirs", other)
            return real(conn, text, values)
        with mock.patch.object(postgres_store, "_run", run), self.assertRaises(ledger.LedgerConflict):
            self.add("metric:ours")
        self.assertEqual(self.items(), ["metric:1", "metric:theirs"])
        self.add("metric:ours")
        self.assertEqual(len(self.items()), 3)

    def test_two_that_both_skip_the_lock(self):
        """Both read the same newest line. The second waits for the first, and is refused by the unique prev."""
        self.add("metric:1")
        one, two = self.other(autocommit=False), self.other(autocommit=False)
        self.straight("metric:one", one)
        said = []

        def second():
            try:
                self.straight("metric:two", two)
            except psycopg.Error as e:
                said.append(e.sqlstate)
        waits = threading.Thread(target=second)
        waits.start()
        time.sleep(0.5)
        self.assertEqual(said, [])                                              # it is waiting to see how the first one ends
        one.commit()
        waits.join(20)
        self.assertEqual((said, self.items()), (["23505"], ["metric:1", "metric:one"]))

    def test_somebody_who_never_lets_go_of_the_lock(self):
        self.add("metric:1")
        holder = self.other(autocommit=False)
        holder.execute("SELECT pg_advisory_xact_lock(%s)", (postgres_store.LOCK,))
        start = time.monotonic()
        with self.assertRaisesRegex(LedgerBusy, "Nothing was written"):
            self.add("metric:2")
        took = time.monotonic() - start
        self.assertTrue(4.5 < took < 8, f"it took {took:.1f} seconds")
        self.assertEqual(self.items(), ["metric:1"])                          # reading never waits for it
        holder.rollback()
        self.add("metric:2")
        self.assertEqual(self.items(), ["metric:1", "metric:2"])

    def test_a_program_that_stops_at_any_step(self):
        """A program of its own, which really ends there: its half-done signature goes with it, and the next writer waits for nobody."""
        self.add("metric:1")
        steps = {"with the lock": "pg_advisory", "with the newest line read": "SELECT seq, raw", "before the entry": "SELECT coalesce", "after the entry": "INSERT INTO counterscribe.ledger"}
        code = ("import json, os, sys; sys.path.insert(0, '.'); from tests import database_writers as w; from countersign_core import ledger, postgres_store as p\n"
                "g = json.loads(sys.stdin.readline()); real = p._run\n"
                "def run(conn, text, values=()):\n"
                "    found = real(conn, text, values)\n"
                "    if g['stop'] in text: os._exit(7)\n"
                "    return found\n"
                "store, _ = w.store_in(p.Access(g['port'], g['database'], g['password'])); head = store.head(); p._run = run\n"
                "ledger.append(store, [w.entry('metric:lost')], head)\n")
        told = {"port": self.access.port, "database": self.access.database, "password": self.access.password}
        running = {step: subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdin=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for step in steps}
        for n, (step, p) in enumerate(running.items(), start=2):                  # started together, because starting is what takes time
            with self.subTest(step):
                _, said = p.communicate(json.dumps({**told, "stop": steps[step]}) + "\n", timeout=60)
                self.assertEqual(p.returncode, 7, said)
                start = time.monotonic()
                self.add(f"metric:{n}")
                self.assertLess(time.monotonic() - start, 2)
        self.assertEqual(self.items(), [f"metric:{i}" for i in range(1, 6)])

    def test_the_database_cuts_a_writer_off(self):
        self.add("metric:1")
        admin, real = self.other(role="postgres"), postgres_store._run

        def run(conn, text, values=()):
            if text.startswith("INSERT"):
                admin.execute("SELECT pg_terminate_backend(%s)", (conn.info.backend_pid,))
            return real(conn, text, values)
        with mock.patch.object(postgres_store, "_run", run), self.assertRaises(LedgerDown) as down:
            self.add("metric:2")
        self.assertNotIsInstance(down.exception, LedgerUnsure)
        self.assertEqual(self.items(), ["metric:1"])
        self.add("metric:2")

    def test_a_reader_that_was_cut_off_while_it_was_idle_asks_once_more(self):
        self.add("metric:1")
        self.assertEqual(self.items(), ["metric:1"])
        self.other(role="postgres").execute("SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = %s AND usename = 'cs_app'", (self.access.database,))
        self.assertEqual(self.items(), ["metric:1"])

    def test_text_that_looks_like_something_else(self):
        for what, text in ODD.items():
            with self.subTest(what):
                written, = ledger.append(self.store, [writers.entry("metric:x", action="revoke", method="revoke", reason=text)], self.store.head())
                self.assertEqual((written["reason"], ledger.entries(self.store)[-1]["reason"]), (text, text))
        self.assertEqual(ledger.verify_chain(self.store), [])
        self.assertEqual(postgres_tables.differences(self.other()), [])

    def test_the_same_lines_as_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = JsonlLedgerStore(Path(tmp) / "signoffs.jsonl")
            for store in (file, self.store):
                for text in ODD.values():
                    ledger.append(store, [writers.entry("metric:x", action="revoke", method="revoke", reason=text), writers.entry("metric:y")], store.head())
            inside = "".join(raw + "\n" for raw, in self.other().execute("SELECT raw FROM counterscribe.ledger ORDER BY seq")).encode("utf-8")
            self.assertEqual(hashlib.sha256(inside).hexdigest(), hashlib.sha256(file.path.read_bytes()).hexdigest())
            self.assertEqual((self.store.read_lines(), self.store.head()), (file.read_lines(), file.head()))

    def test_the_same_refusals_as_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            stores = (JsonlLedgerStore(Path(tmp) / "signoffs.jsonl"), self.store)
            raw = line(ledger.GENESIS)[0]
            for what, lines, head in (("an old head", [raw], "sha256:" + "1" * 64), ("two lines", [raw + "\n"], ledger.GENESIS), ("a zero character", [line(ledger.GENESIS, reason=["a\0b"])[0]], ledger.GENESIS), ("no JSON", ["x"], ledger.GENESIS),
                                      ("another prev", [line("sha256:" + "1" * 64)[0]], ledger.GENESIS), ("no head", [raw], None)):
                said = []
                for store in stores:
                    with self.assertRaises(ledger.LedgerError) as no:
                        store.append(lines, head)
                    said.append((type(no.exception), str(no.exception)))
                with self.subTest(what):
                    self.assertEqual(said[0], said[1])
            self.assertEqual([s.read_lines() for s in stores], [[], []])


class Where(unittest.TestCase):
    """Who may have a ledger in a database, and which one. Needs no database."""

    def test_a_real_project_is_refused_in_plain_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = fd.ready(Path(tmp))
            fd.put(project, "adapters.ledger_store", "postgres")
            for ask in (ledger_store.ledger_store, lambda p: load_setting(p, "adapters.ledger_store"), lambda p: kept.kept(p, kept.PROOFS)):
                with self.assertRaisesRegex(SettingsError, "postgres isn't built for a real project yet; set it to jsonl"):
                    ask(project)
            with self.assertRaisesRegex(ledger_store.LedgerStoreError, "only a practice copy"):
                postgres_store.hold(project, Access(1, "x", "x"))

    def test_nothing_outside_can_point_it_somewhere_else(self):
        """An address in the environment is what PostgreSQL's own library would otherwise listen to."""
        self.assertEqual(postgres_store.HOST, "127.0.0.1")
        self.assertEqual({f for f in Access.__dataclass_fields__}, {"port", "database", "password", "user", "trail"})
        with contextlib.closing(Relay(1)) as nobody:
            nobody.up = False
            elsewhere = {"PGHOST": "attacker.example", "PGHOSTADDR": "192.0.2.1", "PGPORT": "1", "PGUSER": "x", "PGDATABASE": "x", "PGSSLMODE": "require", "PGPASSWORD": "x"}
            with mock.patch.dict(os.environ, elsewhere), mock.patch.object(psycopg.Connection, "_connect_attempt", side_effect=AssertionError) as tried, self.assertRaises(AssertionError):
                postgres_store.connect(Access(nobody.port, "made_up", "made-up"))
            self.assertRegex(tried.call_args.args[0], rf"(?s)(?=.*\bhost=127\.0\.0\.1\b)(?=.*hostaddr=127\.0\.0\.1\b)(?=.*port={nobody.port}\b)(?=.*user=cs_app\b)")
            with self.assertRaises(LedgerDown):
                postgres_store.connect(Access(nobody.port, "made_up", "made-up"))

    def test_a_password_is_never_shown(self):
        access = Access(1, "x", "made-up-password", trail="made-up-password")
        self.assertNotIn("made-up-password", repr(access) + str(access))
        with self.assertRaises(LedgerDown) as down:
            postgres_store.connect(access)
        self.assertNotIn("made-up-password", repr(down.exception) + str(down.exception.__context__ and ""))
        self.assertTrue(down.exception.__suppress_context__)


class Decisions(unittest.TestCase):
    """Real decisions with their proofs, in a practice copy, with made-up people and a made-up sign-in service."""
    person, proof, check, write, sign, verify = (getattr(test_proofs.Saving, n) for n in ("person", "proof", "check", "write", "sign", "verify"))
    there_roles = test_proofs.Saving.there_roles

    @classmethod
    def setUpClass(cls):
        cls.server = database()
        cls.enterClassContext(not_a_test_run())
        cls.there = cls.enterClassContext(FakeOidc())
        cls.copy = cls.enterClassContext(with_drafts(Project(ROOT)))
        cls.project = cls.copy.project
        cls.app = cls.there.sign_in(cls.copy, "http://127.0.0.1:1", say=lambda _: None)
        for who in ("owner", "analyst", "both"):
            address, trip = cls.app.start("#/", "")
            cls.app.come_back(cls.there.visit(address, who), trip)

    def setUp(self):
        self.access = self.server.fresh()
        self.line = self.enterContext(contextlib.closing(Relay(self.access.port)))
        self.enterContext(held(self.project, Access(self.line.port, self.access.database, self.access.password)))

    def as_role(self, role: str = "postgres") -> psycopg.Connection:
        return self.enterContext(contextlib.closing(self.server.sign_in(self.access.database, role)))

    def entries(self) -> list[dict]:
        return ledger.entries(ledger_store.ledger_store(self.project))

    def count(self) -> tuple[int, int, int]:
        with contextlib.closing(self.server.sign_in(self.access.database)) as conn:             # closed at once: a test may ask a hundred times
            return tuple(conn.execute(f"SELECT count(*) FROM counterscribe.{t}").fetchone()[0] for t in ("ledger", "proofs", "signed_definitions"))

    def test_signed_checked_and_nothing_in_a_file(self):
        for name in ("door-counts", "price-list", "scorecard"):
            self.sign(name)
        self.assertEqual(self.count(), (3, 3, 3))
        code, said = self.verify()
        self.assertEqual(code, 0, said)
        self.assertIn("PostgreSQL on this computer", said)
        self.assertEqual(signing.verify(self.project).proofs.checked, 3)
        for folder in ("governance/signoffs.jsonl", "governance/signed", proofs.FOLDER):
            self.assertFalse((self.project.root / folder).exists(), folder)

    def test_verify_goes_by_what_is_saved(self):
        """Somebody with every right takes the triggers off and changes something. Each is found, from the database alone."""
        self.sign("door-counts")
        self.sign("price-list")
        changes = {"a line": ("ledger", "UPDATE counterscribe.ledger SET raw = replace(raw, 'Business Owner', 'Product Owner') WHERE seq = 1", "chain broken"),
                   "the hash beside a line": ("ledger", "UPDATE counterscribe.ledger SET hash = 'sha256:x' WHERE seq = 2", "1 line of the ledger with a number or a hash"),
                   "a line removed": ("ledger", "DELETE FROM counterscribe.ledger WHERE seq = 1", "chain broken"),
                   "the last line removed": ("ledger", "DELETE FROM counterscribe.ledger WHERE seq = 2", None),
                   "a proof removed": ("proofs", "DELETE FROM counterscribe.proofs", "roof missing"),
                   "a proof changed": ("proofs", "UPDATE counterscribe.proofs SET body = body || ' '", "doesn't match"),
                   "a definition removed": ("signed_definitions", "DELETE FROM counterscribe.signed_definitions", "MISSING"),
                   "a definition changed": ("signed_definitions", "UPDATE counterscribe.signed_definitions SET body = body || ' '", "ALTERED")}
        for what, (table, command, wanted) in changes.items():
            with self.subTest(what):
                copy = self.server.clone(self.access)
                with contextlib.closing(self.server.admin(copy.database)) as admin:
                    admin.execute(f"ALTER TABLE counterscribe.{table} DISABLE TRIGGER USER")
                    if table != "ledger":
                        admin.execute(f"ALTER TABLE counterscribe.{table} DROP CONSTRAINT {table.removeprefix('signed_')}_match")
                    admin.execute(command)
                    admin.execute(f"ALTER TABLE counterscribe.{table} ENABLE ALWAYS TRIGGER never")
                    if table == "ledger":
                        admin.execute("ALTER TABLE counterscribe.ledger ENABLE ALWAYS TRIGGER follows")
                postgres_store.let_go(self.project)
                postgres_store.hold(self.project, copy)
                code, said = self.verify("--strict")
                if wanted is None:
                    self.assertEqual(code, 0, said)                          # the chain can't show its own end: the anchor of commit 5 does
                else:
                    self.assertEqual(code, 1, said)
                    self.assertIn(wanted, said)

    def test_the_same_decision_through_both_is_the_same_line(self):
        wish = fd.wish("door-counts", words=ODD["other languages"] + " It's \"done\"'); DROP TABLE x; --")
        seen = self.check(wish)
        proof = self.proof(seen)
        fixed = proof.fields()["proved_at"]
        with mock.patch.object(signing, "_now", return_value=fixed):
            self.write(seen, proof)
        conn = self.as_role("cs_app")
        raw, = conn.execute("SELECT raw FROM counterscribe.ledger").fetchone()
        inside = [bytes(b) for t in ("signed_definitions", "proofs") for b, in conn.execute(f"SELECT body FROM counterscribe.{t}")]
        with tempfile.TemporaryDirectory() as tmp:
            store = JsonlLedgerStore(Path(tmp) / "signoffs.jsonl")
            with mock.patch.dict(ledger_store.STORES, postgres=lambda _: store), mock.patch.object(ledger_store, "in_database", return_value=False), \
                    mock.patch.object(lineage_review, "problems_of_place", return_value=[]), \
                    mock.patch.dict(kept.PLACES, postgres=lambda _, what: kept.KeptFiles(Path(tmp), kept.FOLDERS[what])), mock.patch.object(signing, "_now", return_value=fixed):
                self.write(self.check(wish), proof)
            self.assertEqual(store.path.read_bytes(), raw.encode("utf-8") + b"\n")
            self.assertEqual([p.read_bytes() for f in ("governance/signed", proofs.FOLDER) for p in (Path(tmp) / f).glob("*.json")], inside)

    def test_a_connection_left_open_is_named(self):
        postgres_store.let_go(self.project)
        self.assertEqual(self.server.still_open(), [])
        with contextlib.closing(self.server.sign_in(self.access.database)), contextlib.closing(postgres_store.connect(self.access)):
            self.assertEqual(self.server.still_open(0.2), [f"{who}, as cs_app in {self.access.database} (idle)" for who in ("the tests themselves", "counterscribe")])
        self.assertEqual(self.server.still_open(), [])

    def test_two_people_at_the_same_table(self):
        """Both read it, and both press at once. Here a few times; in GitHub Actions a hundred. Afterwards no connection is left open, the app's included."""
        seen = {who: self.check("door-counts", who=who) for who in ("owner", "analyst")}
        postgres_store.let_go(self.project)                                 # the few the app keeps ready, so only what is left open by mistake is counted
        self.assertEqual(self.server.still_open(), [], "an earlier test left connections open")
        for n in range(100 if LARGE else 5):
            with self.subTest(n):
                self.fresh_one()
                proof = {who: self.proof(seen[who], who) for who in seen}
                found, start = {}, threading.Barrier(2)

                def press(who):
                    start.wait()
                    try:
                        found[who] = self.write(seen[who], proof[who], who)
                    except Exception as e:  # noqa: BLE001
                        found[who] = e
                both = [threading.Thread(target=press, args=(w,)) for w in seen]
                for t in both:
                    t.start()
                for t in both:
                    t.join(60)
                signed = [w for w, f in found.items() if isinstance(f, dict)]
                self.assertEqual((len(signed), len(self.entries())), (1, 1), found)
                other, = [f for f in found.values() if not isinstance(f, dict)]
                self.assertIsInstance(other, lineage_review.Changed)
                self.assertIn("Someone signed this decision in the meantime.", other.said)
                self.assertEqual(self.count(), (1, 1, 1))                   # and nothing of the one that lost
        postgres_store.let_go(self.project)
        self.assertEqual(self.server.still_open(), [], "connections were left open")

    def fresh_one(self) -> None:
        self.access = self.server.fresh()
        postgres_store.let_go(self.project)
        postgres_store.hold(self.project, self.access)

    def test_two_people_at_different_tables(self):
        seen = {"owner": self.check("price-list", who="owner"), "analyst": self.check("door-counts", who="analyst")}
        proof = {who: self.proof(seen[who], who) for who in seen}
        found, start = {}, threading.Barrier(2)

        def press(who):
            start.wait()
            found[who] = self.write(seen[who], proof[who], who)
        both = [threading.Thread(target=press, args=(w,)) for w in seen]
        for t in both:
            t.start()
        for t in both:
            t.join(60)
        self.assertEqual({w: e["signer"] for w, e in found.items()}, {"owner": "contoso-owner", "analyst": "contoso-analyst"})
        self.assertEqual((len(self.entries()), self.verify()[0]), (2, 0))

    def test_a_stop_between_the_steps_saves_nothing_at_all(self):
        """With files an unused proof stays behind. In one transaction nothing does."""
        def after(where, name):
            real = getattr(where, name)

            def stop(*args, **more):
                real(*args, **more)
                raise test_proofs.Stopped
            return mock.patch.object(where, name, stop)
        for step, stop in {"after the proof": after(proofs, "save"), "after the definition": after(snapshots, "write_snapshot"),
                           "after the entry": mock.patch.object(psycopg.Connection, "commit", side_effect=test_proofs.Stopped)}.items():
            with self.subTest(step):
                seen = self.check()
                with stop, self.assertRaises(test_proofs.Stopped):
                    self.write(seen, self.proof(seen))
                self.assertEqual(self.count(), (0, 0, 0))
        self.sign()
        self.assertEqual((self.count(), self.verify()[0]), ((1, 1, 1), 0))

    def test_no_answer_at_the_last_step(self):
        """The line is cut right before the commit reaches the database, or right after it did. Nobody knows which, and looking tells."""
        real = psycopg.Connection.commit
        for what, late in (("never arrived", False), ("arrived", True)):
            with self.subTest(what):
                seen = self.check()

                def commit(conn):
                    if late:
                        real(conn)
                    self.line.cut()
                    return real(conn) if not late else (_ for _ in ()).throw(psycopg.OperationalError("cut off"))
                with mock.patch.object(psycopg.Connection, "commit", commit), self.assertRaises(LedgerUnsure):
                    self.write(seen, self.proof(seen))
                with self.assertRaises(LedgerDown):
                    lineage_review.was_written(self.project, seen)          # and while it is down, neither answer is given
                self.line.mend()
                self.assertEqual(lineage_review.was_written(self.project, seen), late)
                self.assertEqual(len(self.entries()), int(late))

    def test_asking_waits_for_one_that_is_still_being_saved(self):
        seen = self.check()
        with contextlib.closing(self.server.sign_in(self.access.database, autocommit=False)) as slow:
            slow.execute("SELECT pg_advisory_xact_lock(%s)", (postgres_store.LOCK,))
            with self.assertRaises(LedgerBusy):
                lineage_review.was_written(self.project, seen)
        self.assertFalse(lineage_review.was_written(self.project, seen))

    def test_it_is_down_or_hangs(self):
        seen = self.check()
        proof = self.proof(seen)
        self.line.cut()
        with self.assertRaises(lineage_review.NotWritten) as no:
            self.write(seen, proof)
        self.assertEqual((no.exception.down, no.exception.busy), (True, False))
        for ask in (lambda: lineage_review.moves(self.project), self.entries, lambda: signing.verify(self.project), lambda: self.check()):
            self.assertRaises(LedgerDown, ask)                              # never an empty ledger
        self.line.mend()
        self.assertEqual(self.entries(), [])
        self.line.hangs = True
        start = time.monotonic()
        with mock.patch.object(postgres_store, "ANSWER_SECONDS", 1), self.assertRaises(LedgerDown):
            self.entries()
        self.assertLess(time.monotonic() - start, 10)
        self.line.hangs = False
        self.write(self.check(), proof)
        self.assertEqual(len(self.entries()), 1)

    def test_a_table_that_isn_t_ours_is_said_before_anybody_signs(self):
        self.as_role().execute("GRANT UPDATE ON counterscribe.ledger TO cs_app")
        with self.person():
            found = lineage_review.check(self.project, fd.wish("door-counts"))
        self.assertEqual([p for _, p in found.problems], ["Nothing can be signed in this database: rights of cs_app on table ledger: INSERT, SELECT, UPDATE, instead of INSERT, SELECT"])
        code, said = self.verify("--strict")
        self.assertEqual(code, 1)
        self.assertIn("the database isn't as this version expects: rights of cs_app", said)

    def test_a_proof_or_definition_is_only_kept_with_its_signature(self):
        data = b"made up"
        for what in (kept.PROOFS, kept.DEFINITIONS):
            with self.assertRaisesRegex(kept.KeptError, "together with the signature"):
                kept.kept(self.project, what).add(hashlib.sha256(data).hexdigest(), data)


class TheLine(unittest.TestCase):
    """The tests' own relay, without a database."""

    def test_the_database_always_hears_that_the_line_was_cut(self):
        """Also when one carrying thread closes both ends while the other still reads. Linux kept such a connection open, lock and all."""
        with socket.create_server(("127.0.0.1", 0)) as stands_in:
            line = Relay(stands_in.getsockname()[1])
            self.addCleanup(line.close)
            with socket.create_connection(("127.0.0.1", line.port)) as app:
                there, _ = stands_in.accept()
                with there:
                    for one, other in ((app, there), (there, app)):         # both threads are carrying
                        one.sendall(b"x")
                        self.assertEqual(other.recv(1), b"x")
                    app.close()                                             # without a goodbye to the database
                    there.settimeout(10)
                    try:
                        self.assertEqual(there.recv(1), b"")
                    except ConnectionError:
                        pass                                                # cut off: that is hearing it too


if __name__ == "__main__":
    unittest.main()
