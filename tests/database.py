"""PostgreSQL for the tests: one container for the whole run of a test process, and a new, empty database for each test that needs one.

    database()              starts it the first time. Without Docker, the test says "not checked" and why; where the tests must have it, it fails
    server.fresh()          an Access to a new database with empty tables, as cs_app
    server.sign_in(role)    a plain connection as any role, to send what our own code never would
    server.for_backup(a)    the same database, as cs_backup
    server.still_open()     which programs still hold a connection

The container is removed by the program that started it (scripts/practice_database.py) as soon as this process ends, also when it is killed.

COUNTERSIGN_DATABASE_TESTS   must: the full pipeline and CI, where not checked is a failure. off: run_pipeline.ps1 -NoDatabase
COUNTERSIGN_TEST_DATABASE_PORT and _PASSWORD   CI's own container, for the workflow only
COUNTERSIGN_LARGE_DATABASE_TEST                20 writers, for the workflow only"""

from __future__ import annotations

import atexit
import contextlib
import itertools
import os
import secrets
import time
import unittest

import psycopg

from tests import support as _  # noqa: F401  (puts scripts on the path)

from countersign_core import postgres_store, postgres_tables
from countersign_core.practice_database import started
from countersign_core.practice_people import NotStarted
from countersign_core.project import Project

MADE = "counterscribe"
OPTIONS = "-c lock_timeout=20s -c statement_timeout=30s"
LARGE = os.environ.get("COUNTERSIGN_LARGE_DATABASE_TEST") == "1"


class Server:
    def __init__(self, port: int, admin: str, passwords: dict[str, str]):
        self.port, self.passwords, self._admin, self._numbers = port, passwords, admin, itertools.count(1)

    def fresh(self) -> postgres_store.Access:
        name = f"made_{os.getpid()}_{next(self._numbers)}"
        with contextlib.closing(self.admin("postgres")) as conn:
            conn.execute(f"CREATE DATABASE {name} TEMPLATE {MADE} OWNER cs_owner")
            for right in postgres_tables.RIGHTS_ON_DATABASE:
                conn.execute(right.format(name))
        return postgres_store.Access(self.port, name, self.passwords["cs_app"], trail=self.passwords["cs_trail"])

    def clone(self, access: postgres_store.Access) -> postgres_store.Access:
        """Everything that is in it, in a database of its own. Ends whatever is connected to the first."""
        name = f"copy_{os.getpid()}_{next(self._numbers)}"
        with contextlib.closing(self.admin("postgres")) as conn:
            conn.execute("SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = %s", (access.database,))
            conn.execute(f"CREATE DATABASE {name} TEMPLATE {access.database} OWNER cs_owner")
            for right in postgres_tables.RIGHTS_ON_DATABASE:
                conn.execute(right.format(name))
        return postgres_store.Access(self.port, name, access.password, trail=access.trail)

    def sign_in(self, database: str, role: str = "cs_app", autocommit: bool = True) -> psycopg.Connection:
        password = self._admin if role == "postgres" else self.passwords[role]
        return psycopg.connect(host="127.0.0.1", port=self.port, dbname=database, user=role, password=password, autocommit=autocommit, connect_timeout=5, options=OPTIONS,
                               application_name="the tests themselves")

    @property
    def container(self) -> str:
        from countersign_core import backups
        return backups.container_at(self.port)

    def for_backup(self, access: postgres_store.Access) -> postgres_store.Access:
        return postgres_store.Access(self.port, access.database, self.passwords["cs_backup"], "cs_backup")

    def admin(self, database: str) -> psycopg.Connection:
        return self.sign_in(database, "postgres")

    def still_open(self, seconds: float = 20) -> list[str]:
        """Which programs still hold a connection besides the one that asks, as PostgreSQL knows them: every database, every role, ours and the app's. One
        that was just closed is still there for a moment, longer on a busy computer, so this waits until none is left, and names what is open after that."""
        with contextlib.closing(self.admin("postgres")) as conn:
            end = time.monotonic() + seconds
            while True:
                found = conn.execute("SELECT application_name, usename, datname, state FROM pg_stat_activity WHERE backend_type = 'client backend' "
                                     "AND pid <> pg_backend_pid() ORDER BY backend_start").fetchall()
                if not found or time.monotonic() > end:
                    return [f"{program or 'a program without a name'}, as {role} in {name} ({state})" for program, role, name, state in found]
                time.sleep(0.05)


_server: Server | None = None
_why_not = ""


def database() -> Server:
    global _server, _why_not
    want = os.environ.get("COUNTERSIGN_DATABASE_TESTS", "")
    if want == "off":
        raise unittest.SkipTest("not checked: the database tests are switched off (run_pipeline.ps1 -NoDatabase)")
    if _server is None and not _why_not:
        try:
            _server = _start()
        except NotStarted as e:
            _why_not = str(e)
    if _server is None:
        if want == "must":
            raise AssertionError(f"not checked, and here the database tests must run: {_why_not}")
        raise unittest.SkipTest(f"not checked: {_why_not}")
    return _server


def _start() -> Server:
    if port := os.environ.get("COUNTERSIGN_TEST_DATABASE_PORT"):
        return _made_ready(int(port), os.environ["COUNTERSIGN_TEST_DATABASE_PASSWORD"])
    whole = started("--tests")
    said = whole.__enter__()
    atexit.register(whole.__exit__, None, None, None)
    return Server(said["port"], said["admin"], said["passwords"])


def _made_ready(port: int, admin: str) -> Server:
    """CI's container starts empty."""
    import practice_database
    passwords = {role: secrets.token_urlsafe(32) for role in postgres_tables.ROLES}
    practice_database.make_ready(port, admin, passwords)
    return Server(port, admin, passwords)


@contextlib.contextmanager
def held(project: Project, access: postgres_store.Access):
    """This practice copy's ledger is in that database for as long as this lasts, and in its file again afterwards."""
    from countersign_core import settings_edit
    postgres_store.hold(project, access)
    settings_edit.set_value(project.settings, "adapters.ledger_store", "postgres")
    try:
        yield
    finally:
        settings_edit.set_value(project.settings, "adapters.ledger_store", "jsonl")
        postgres_store.let_go(project)


class Relay:
    """Between the app and the database, so a test can cut the line, or make it hang, while the database goes on for everybody else."""

    def __init__(self, port: int):
        import socket
        import threading
        self._to, self._pairs, self.up, self.hangs = port, [], True, False
        self._listens = socket.create_server(("127.0.0.1", 0))
        self.port = self._listens.getsockname()[1]
        threading.Thread(target=self._take, daemon=True).start()

    def _take(self) -> None:
        import socket
        import threading
        with contextlib.suppress(OSError):
            while True:
                app, _ = self._listens.accept()
                if not self.up:
                    app.close()
                    continue
                there = socket.create_connection(("127.0.0.1", self._to))
                self._pairs.append((app, there))
                for one, other in ((app, there), (there, app)):
                    threading.Thread(target=self._carry, args=(one, other), daemon=True).start()

    def _carry(self, one, other) -> None:
        import socket
        import time
        with contextlib.suppress(OSError):
            while data := one.recv(65536):
                while self.hangs:
                    time.sleep(0.02)
                other.sendall(data)
        for s in (one, other):                           # on Linux, closing one that another thread still reads from tells the other side nothing: the
            with contextlib.suppress(OSError):           # database would keep the connection, and its lock. So say goodbye first
                s.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                s.close()

    def cut(self) -> None:
        import socket
        self.up = False
        for s in (s for pair in self._pairs for s in pair):
            with contextlib.suppress(OSError):
                s.shutdown(socket.SHUT_RDWR)
        self._pairs.clear()

    def mend(self) -> None:
        self.up = True

    def close(self) -> None:
        self.hangs = False
        self.cut()
        self._listens.close()
