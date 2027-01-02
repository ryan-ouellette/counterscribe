"""The ledger, the signed definitions and the proofs in PostgreSQL (docs/plans/platform.md, section 3): the same two interfaces as the files, picked by
adapters.ledger_store: postgres. ledger.py keeps every rule, so both places hold the same bytes.

    hold(project, access)      from now on this project's ledger is in that database. Only for a practice copy this process made, and in its memory only
    let_go(project)            the end of that
    PostgresLedgerStore        read_lines, head, append, location
    KeptInDatabase             signed definitions and proofs: read, add, names, shown
    settled(project)           waits until nobody is in the middle of writing, so what is read next is how it ended
    add_audit(project, lines)  the audit trail's lines (audit_trail.py): in a signature's own transaction, or in one of their own
    read_audit(project, ...)   a page of them, as cs_trail: cs_app can add to the trail, and not read it
    differences(project)       what isn't as this version expects in the database's tables, triggers and rights

Reaches one address and nothing else: 127.0.0.1, on the port it was handed, as cs_app. No setting, file or environment variable can change the address or give the
password. A real project can't use this yet (settings.py says so).

A signature is one transaction. append() takes the ledger's lock (an advisory one, which ends with the transaction), and only then reads the newest line. What the
signature points at is added in the same transaction, because every read and add of this module finds it (_WRITING). So all of it is there or none. The lock is
only good manners. The unique prev and the trigger are what refuse a second line after the same one (postgres_tables.py).

Nothing here falls back to files, and nothing is tried twice, except a read on a connection that was idle. When the database stops answering:
LedgerDown, and nothing was written. LedgerUnsure when that happened at the very last step, so nobody knows: look again, never send again.
"""

from __future__ import annotations

import contextlib
import hashlib
import socket
import threading
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path

import psycopg
from psycopg import errors

from . import ledger, postgres_tables
from .kept import DEFINITIONS, NAME, PROOFS, KeptError
from .ledger import Line
from .ledger_store import LedgerBusy, LedgerDown, Lines, LedgerStoreError, LedgerUnsure, NoTrail, check_new
from .project import Project

HOST = "127.0.0.1"
LOCK = 0x636F756E746572                                  # the ledger's own number for its lock
LOCK_SECONDS = 5
ANSWER_SECONDS = 10                                      # for one statement: longer than the lock, so a refusal comes from the database
TABLE = {DEFINITIONS: "signed_definitions", PROOFS: "proofs"}
_MOST_IDLE = 3


@dataclass(frozen=True)
class Access:
    port: int
    database: str
    password: str = field(repr=False)
    user: str = postgres_tables.APP
    trail: str = field(default="", repr=False)           # the password of cs_trail, for whoever shows the audit trail. Without it, it can't be read


class _Connection(psycopg.Connection):
    """One that never waits for ever: a server that hangs is as good as gone."""

    def wait(self, gen, interval=0.1, timeout=None):
        return super().wait(gen, interval, ANSWER_SECONDS if timeout is None else timeout)


def connect(access: Access, autocommit: bool = True) -> psycopg.Connection:
    """The one place that opens a connection. Raises LedgerDown."""
    try:
        return _Connection.connect(host=HOST, hostaddr=HOST, port=access.port, dbname=access.database, user=access.user, password=access.password, autocommit=autocommit,
                                   connect_timeout=5, sslmode="disable", gssencmode="disable", application_name="counterscribe", passfile="",
                                   options=f"-c lock_timeout={LOCK_SECONDS}s -c statement_timeout={ANSWER_SECONDS - 2}s -c idle_in_transaction_session_timeout=60s "
                                           "-c client_encoding=UTF8 -c default_transaction_isolation=read\\ committed")
    except psycopg.Error:
        raise LedgerDown() from None                     # its own words can name the user


def port_taken(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(2)
        return s.connect_ex((HOST, port)) == 0


def _refused(e: psycopg.Error) -> ledger.LedgerError:
    """What the database's no means here. Its own words are never repeated: they can hold what was typed."""
    if isinstance(e, errors.LockNotAvailable):
        return LedgerBusy(f"Another program held the ledger for more than {LOCK_SECONDS} seconds. Nothing was written. Try again in a moment.")
    if isinstance(e, (errors.UniqueViolation, errors.RaiseException, errors.SerializationFailure, errors.DeadlockDetected)):
        return ledger.LedgerConflict("The ledger changed since this was planned (another entry was written). Plan again. Nothing was written.")
    if not e.sqlstate or e.sqlstate[:2] in ("08", "53", "57", "58"):
        return LedgerDown()
    return ledger.LedgerError(f"The database refused it ({e.sqlstate}). Nothing was written.")


def _run(conn: psycopg.Connection, text: str, values: tuple = ()) -> list[tuple]:
    try:
        found = conn.execute(text, values)
        return found.fetchall() if found.description else []
    except psycopg.Error as e:
        raise _refused(e) from None


class _Held:
    """The connections of one project. Each is used by one request at a time."""

    def __init__(self, access: Access):
        self.access, self._idle, self._lock = access, [], threading.Lock()

    def ask(self, text: str, values: tuple = ()) -> list[tuple]:
        with self._lock:
            conn = self._idle.pop() if self._idle else None
        if conn is not None:
            with contextlib.suppress(LedgerDown):        # it may have been cut off while it was idle: once more on a new one. Only ever a read
                return self._with(conn, text, values)
            self.close()
        return self._with(connect(self.access), text, values)

    def _with(self, conn: psycopg.Connection, text: str, values: tuple) -> list[tuple]:
        try:
            found = _run(conn, text, values)
        except BaseException:
            conn.close()
            raise
        with self._lock:
            if len(self._idle) < _MOST_IDLE:
                self._idle.append(conn)
                return found
        conn.close()
        return found

    def close(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
        for conn in idle:
            conn.close()


_HELD: dict[Path, _Held] = {}                            # in this process's memory, and nothing but hold() adds to it
_WRITING: ContextVar[tuple[Path, psycopg.Connection] | None] = ContextVar("the signature being written", default=None)


def hold(project: Project, access: Access) -> None:
    from . import practice
    if not practice.made_here(project):
        raise LedgerStoreError("only a practice copy that this program made can keep its ledger in a database")
    _HELD[project.root.resolve()] = _Held(access)


def let_go(project: Project) -> None:
    if held := _HELD.pop(project.root.resolve(), None):
        held.close()


def _held(project: Project) -> _Held:
    found = _HELD.get(project.root.resolve())
    if found is None:
        raise LedgerStoreError("adapters.ledger_store is postgres, and this program wasn't given a database for this project")
    return found


def _ask(project: Project, text: str, values: tuple = ()) -> list[tuple]:
    here = _WRITING.get()
    if here and here[0] == project.root.resolve():
        return _run(here[1], text, values)
    return _held(project).ask(text, values)


@contextlib.contextmanager
def _writing(project: Project) -> Iterator[psycopg.Connection]:
    """One transaction that holds the ledger's lock. All of it is saved at the end, or none."""
    conn = connect(_held(project).access, autocommit=False)
    with contextlib.closing(conn):                       # closing without a commit undoes it
        _run(conn, "SELECT pg_advisory_xact_lock(%s)", (LOCK,))
        token = _WRITING.set((project.root.resolve(), conn))
        try:
            yield conn
        finally:
            _WRITING.reset(token)
        try:
            conn.commit()
        except psycopg.Error as e:
            no = _refused(e)
            raise LedgerUnsure() if isinstance(no, LedgerDown) else no from None


def add_audit(project: Project, lines: list[tuple[str, str, str]]) -> None:
    """(when, what, the line). Raises LedgerDown when nothing answers, and NoTrail for every other no."""
    def write(conn: psycopg.Connection) -> None:
        for one in lines:
            _run(conn, "INSERT INTO counterscribe.audit (at, what, line) VALUES (%s, %s, %s)", one)
    here = _WRITING.get()
    try:
        if here and here[0] == project.root.resolve():
            return write(here[1])
        with contextlib.closing(connect(_held(project).access, autocommit=False)) as conn:        # never one that was idle: a line isn't sent twice
            write(conn)
            conn.commit()
    except psycopg.Error:
        raise NoTrail() from None
    except LedgerDown:
        raise
    except ledger.LedgerError:
        raise NoTrail() from None


def read_audit(project: Project, kinds: list[str], first: str, last: str, start: int, most: int) -> tuple[int, list[str]]:
    """(how many fit, the newest of them from start on). first and last: from the one until just before the other, in UTC, or nothing."""
    access = _held(project).access
    if not access.trail:
        raise LedgerStoreError("this program wasn't given the role that reads the audit trail")
    fit = (kinds, first, last or "9999")
    with contextlib.closing(connect(replace(access, user=postgres_tables.TRAIL, password=access.trail, trail=""))) as conn:
        total = _run(conn, "SELECT count(*) FROM counterscribe.audit WHERE what = ANY(%s) AND at >= %s AND at < %s", fit)[0][0]
        return total, [x for x, in _run(conn, "SELECT line FROM counterscribe.audit WHERE what = ANY(%s) AND at >= %s AND at < %s ORDER BY id DESC LIMIT %s OFFSET %s",
                                        (*fit, most, start))]


def settled(project: Project) -> None:
    with contextlib.closing(connect(_held(project).access)) as conn:
        _run(conn, "SELECT pg_advisory_xact_lock(%s)", (LOCK,))


def differences(project: Project) -> list[str]:
    here = _WRITING.get()
    if here and here[0] == project.root.resolve():
        return _different(here[1])
    with contextlib.closing(connect(_held(project).access)) as conn:
        return _different(conn)


def _different(conn: psycopg.Connection) -> list[str]:
    try:
        return postgres_tables.differences(conn)
    except psycopg.Error as e:
        no = _refused(e)
        if isinstance(no, LedgerDown):
            raise no from None
        return ["the ledger's tables can't be read"]     # a right is gone, or a column


class PostgresLedgerStore:
    name = "postgres"

    def __init__(self, project: Project):
        self._project = project
        _held(project)

    def location(self) -> str:
        return f"PostgreSQL on this computer (port {_held(self._project).access.port})"

    def read_lines(self) -> list[Line]:
        return [ledger.parse_line(seq, raw) for seq, raw in _ask(self._project, "SELECT seq, raw FROM counterscribe.ledger ORDER BY seq")]

    def head(self) -> str:
        """From the text, not from the column beside it."""
        newest = _ask(self._project, "SELECT raw FROM counterscribe.ledger ORDER BY seq DESC LIMIT 1")
        return ledger.line_hash(newest[0][0]) if newest else ledger.GENESIS

    def append(self, raws: Lines, expected_head: str | None) -> None:
        """As the file store's: the same refusals, and the same rules checked again under the lock."""
        if not callable(raws):
            if expected_head is None:
                raise ledger.LedgerError("Finished lines need the head they were made for. Nothing was written.")
            if not raws:
                return
        with _writing(self._project) as conn:
            if different := differences(self._project):
                if postgres_tables.only_the_trail(different):
                    raise NoTrail()
                raise ledger.LedgerError("The database isn't as this version expects, so nothing was written: " + "; ".join(different))
            if callable(raws):
                raws = raws(self.read_lines())
            self._check(raws, expected_head)
            next_one = _run(conn, "SELECT coalesce(max(seq), 0) + 1 FROM counterscribe.ledger")[0][0]
            for seq, raw in enumerate(raws, start=next_one):
                _run(conn, "INSERT INTO counterscribe.ledger (seq, raw, hash, prev) VALUES (%s, %s, %s, %s)",
                     (seq, raw, ledger.line_hash(raw), ledger.parse_line(seq, raw).entry["prev"]))

    def _check(self, raws: list[str], expected_head: str | None) -> None:
        check_new(self.read_lines(), raws, expected_head)


class KeptInDatabase:
    """The signed definitions, or the proofs. The database refuses one whose name isn't the hash of its bytes."""

    def __init__(self, project: Project, what: str):
        self._project, self._table = project, TABLE[what]
        _held(project)

    def shown(self, name: str) -> str:
        return f"{self._table}/{name}"

    def read(self, name: str) -> bytes | None:
        self._named(name)
        found = _ask(self._project, _READ[self._table], (name,))
        return bytes(found[0][0]) if found else None

    def add(self, name: str, data: bytes) -> None:
        self._named(name)
        here = _WRITING.get()
        if not here or here[0] != self._project.root.resolve():
            raise KeptError("it is only kept together with the signature that needs it")
        if hashlib.sha256(data).hexdigest() != name:
            raise KeptError("the name isn't the hash of what should be kept")
        _run(here[1], _ADD[self._table], (name, data))
        if self.read(name) != data:
            raise KeptError(f"{self.shown(name)} exists but does not match its name; it has been altered")

    def names(self) -> list[str]:
        return [name for name, in _ask(self._project, _NAMES[self._table])]

    def _named(self, name: str) -> None:
        if not NAME.fullmatch(name):
            raise KeptError("not the name of anything that is kept")


# written out for each table: no statement here is ever put together from parts
_READ = {"signed_definitions": "SELECT body FROM counterscribe.signed_definitions WHERE name = %s", "proofs": "SELECT body FROM counterscribe.proofs WHERE name = %s"}
_ADD = {"signed_definitions": "INSERT INTO counterscribe.signed_definitions (name, body) VALUES (%s, %s) ON CONFLICT (name) DO NOTHING",
        "proofs": "INSERT INTO counterscribe.proofs (name, body) VALUES (%s, %s) ON CONFLICT (name) DO NOTHING"}
_NAMES = {"signed_definitions": "SELECT name FROM counterscribe.signed_definitions ORDER BY name", "proofs": "SELECT name FROM counterscribe.proofs ORDER BY name"}
