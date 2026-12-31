"""Where the sign-off ledger is kept: one interface, LedgerStore, and its one implementation today.

Every read and append of the ledger goes through a store. The rules (the chain, entry formats, statuses)
live in ledger.py as plain functions every store shares, so signing, verify, the review app and the Status
screen are the same for both.

A store can read and append. It has no way to update, delete, rewrite, truncate or replace a line, not even
a private one (a safety check enforces this). Only people's decisions go in the ledger; rule results, scans
and findings never do (decision N11).

    store = ledger_store(project)     # picked by adapters.ledger_store in governance/organization.yml;
                                      # a missing or unknown value stops with the reason, never falls back
    store.location()                  # "governance/signoffs.jsonl", for messages and report.json
    store.read_lines()                # every stored line, oldest first, raw text kept (the chain hashes it)
    store.head()                      # hash of the newest line, or GENESIS: what an outside anchor records
    store.append(raws, expected_head) # finished lines from ledger.append, or what makes them from the ledger as it is once no other
                                      # program can write; refuses unless the head is still expected_head, and re-checks the chain
                                      # and entry rules first. expected_head None: what makes them looks at the head itself

jsonl: governance/signoffs.jsonl, committed to git, and the only one a real project can use. Git history is its anchor:
append_only_problems() checks that every committed version, and the working file, only added lines.

Two programs can write at the same moment: sign.py in a terminal and the web app. So append holds a lock (only_writer) from its last look
at the head until the new lines are on disk, and the second program then finds a newer head and is refused. The system gives the lock back
when a program stops, however it stops, so none is ever left behind.

postgres: a database (postgres_store.py), for a practice copy that people sign in to. Two more things can be asked of it, and a file has nothing to say about them:
settled(project), and problems_of_place(project).
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from . import ledger
from .ledger import Line
from .project import Project
from .settings import load_setting

if os.name == "nt":
    import msvcrt
else:
    import fcntl

LEDGER_FILE = "governance/signoffs.jsonl"
LOCK_WAIT_SECONDS = 10                                   # a write takes a moment, so a longer wait means that something is stuck
_LOCK_AT = 0x7FFFFFF0                                    # Windows locks a place in the file: one far past its end, so reading is never held up


class LedgerStoreError(ledger.LedgerError):
    """No usable ledger store: adapters.ledger_store names one that isn't built."""


class LedgerBusy(ledger.LedgerError):
    """Another program holds the ledger. Nothing was written."""


class LedgerDown(ledger.LedgerError):
    """The ledger's database doesn't answer. Nothing was written, and nothing is known about what is signed."""

    def __init__(self, words: str = "The ledger's database doesn't answer, so nobody can say what is signed now. Nothing was written."):
        super().__init__(words)


class LedgerUnsure(LedgerDown):
    """It stopped answering at the last step of a signature: it is written or it isn't. Look again, and never send it again."""

    def __init__(self):
        super().__init__("The ledger's database stopped answering while it was saving, so nobody can say whether this was signed. Look again before you do anything else.")


NO_TRAIL = "The audit trail can't be written, so nobody can sign in or sign now. What is signed already can still be read."


class NoTrail(ledger.LedgerError):
    """The audit trail can't be written (audit_trail.py). Nothing was signed, and nobody was let in."""

    def __init__(self):
        super().__init__(NO_TRAIL)


@contextlib.contextmanager
def only_writer(handle):
    """Hold the open ledger file as the only program that may append, or stop after LOCK_WAIT_SECONDS."""
    def take() -> None:
        if os.name == "nt":
            os.lseek(handle.fileno(), _LOCK_AT, os.SEEK_SET)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def give_back() -> None:
        if os.name == "nt":
            os.lseek(handle.fileno(), _LOCK_AT, os.SEEK_SET)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    until = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            take()
            break
        except OSError:
            if time.monotonic() > until:
                raise LedgerBusy("Another program is writing to the ledger. Nothing was written. Try again in a moment.") from None
            time.sleep(0.05)
    try:
        yield
    finally:
        give_back()


Lines = list[str] | Callable[[list[Line]], list[str]]


def _texts(raw: str) -> list[str]:
    """Every text in one line, or none when it isn't JSON, which is refused in words of its own."""
    def inside(value) -> list[str]:
        if isinstance(value, dict):
            value = [*value, *value.values()]
        return [value] if isinstance(value, str) else [t for v in value for t in inside(v)] if isinstance(value, list) else []
    try:
        return inside(json.loads(raw))
    except ValueError:
        return []


def check_new(lines: list[Line], raws: list[str], expected_head: str | None) -> None:
    """What every store asks of new lines, right before it adds them. Raises, or they may be added after these lines."""
    for i, raw in enumerate(raws, start=1):
        if not isinstance(raw, str) or "\n" in raw or "\r" in raw:
            raise ledger.LedgerError(f"New line {i} is not a single line of text. Nothing was written.")
    if expected_head is not None and ledger.head_of(lines) != expected_head:
        raise ledger.LedgerConflict("The ledger changed since this was planned (another entry was written). "
                                    "Plan again. Nothing was written.")
    if any("\0" in text for raw in raws for text in _texts(raw)):
        raise ledger.LedgerError("A new line has a zero character in it, which a database can't keep and nobody can read. Nothing was written.")
    last = lines[-1].number if lines else 0
    new = [ledger.parse_line(last + i, raw) for i, raw in enumerate(raws, start=1)]
    bad = [f"line {line.number}: {line.error}" for line in new if line.entry is None]
    problems = bad or (ledger.new_entry_problems([line.entry for line in new], lines)
                       + ledger.lines_problems(lines + new))
    if problems:
        raise ledger.LedgerError("Not appended, nothing was written: " + "; ".join(problems))


class LedgerStore(Protocol):
    name: str

    def location(self) -> str: ...

    def read_lines(self) -> list[Line]: ...

    def head(self) -> str: ...

    def append(self, raws: Lines, expected_head: str | None) -> None: ...


class JsonlLedgerStore:
    """governance/signoffs.jsonl: one JSON object per line, LF line endings (see .gitattributes)."""

    name = "jsonl"

    def __init__(self, path: Path, label: str | None = None):
        self.path = Path(path)
        self._label = label or self.path.as_posix()

    def location(self) -> str:
        return self._label

    def read_lines(self) -> list[Line]:
        if not self.path.exists():
            return []
        with open(self.path, "rb") as f:
            text = f.read().decode("utf-8")
        lines = []
        for number, raw in enumerate(text.split("\n"), start=1):
            raw = raw.rstrip("\r")       # git may check the file out with Windows line endings
            if raw.strip():
                lines.append(ledger.parse_line(number, raw))
        return lines

    def head(self) -> str:
        return ledger.head_of(self.read_lines())

    def append(self, raws: Lines, expected_head: str | None) -> None:
        """Add finished lines at the end of the file. Refuses, writing nothing, unless the head is still
        expected_head, every new line is one JSON object on one line, and the whole ledger with the new lines
        passes the chain and entry rules. All of that is checked again while no other program can write. Opens
        the file only in append mode and writes raw bytes, so the existing bytes are never rewritten and Windows
        never turns LF into CRLF.

        raws can be a function: it gets the ledger's lines while no other program can write, and gives the new ones. What it saves on the
        way is on disk before they are. Only then can expected_head be None: the function saw the newest line itself, and the chain rules still
        refuse a line that doesn't follow it."""
        if not callable(raws):
            if expected_head is None:
                raise ledger.LedgerError("Finished lines need the head they were made for. Nothing was written.")
            if not raws:
                return
            self._check(raws, expected_head)         # before the file is opened, so a refusal never makes an empty one
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "ab") as f, only_writer(f):
            if callable(raws):
                raws = raws(self.read_lines())
            self._check(raws, expected_head)         # another program may have written since
            start = b"\n" if self._needs_line_break() else b""
            f.write(start + b"".join(raw.encode("utf-8") + b"\n" for raw in raws))
            f.flush()
            os.fsync(f.fileno())

    def _check(self, raws: list[str], expected_head: str | None) -> None:
        check_new(self.read_lines(), raws, expected_head)

    def _needs_line_break(self) -> bool:
        """True when the file has text but no final line break, so the first new line starts on its own."""
        if not self.path.exists() or self.path.stat().st_size == 0:
            return False
        with open(self.path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            return f.read(1) != b"\n"


def _in_database(project: Project) -> LedgerStore:
    from .postgres_store import PostgresLedgerStore          # only here: a project with a file never loads the database driver
    return PostgresLedgerStore(project)


STORES = {"jsonl": lambda project: JsonlLedgerStore(project.root / LEDGER_FILE, LEDGER_FILE), "postgres": _in_database}


def ledger_store(project: Project | None = None) -> LedgerStore:
    """The ledger store organization.yml names (adapters.ledger_store). Reads only that one setting, so
    sign.py status and verify still work when another setting is broken; a missing file, missing key or
    unknown value raises SettingsError or LedgerStoreError, and nothing falls back to jsonl."""
    project = project or Project()
    name = load_setting(project, "adapters.ledger_store")
    if name not in STORES:
        raise LedgerStoreError(f"adapters.ledger_store is {name!r}, and no ledger store of that name is built "
                               f"(built: {', '.join(STORES)})")
    return STORES[name](project)


def in_database(project: Project) -> bool:
    return load_setting(project, "adapters.ledger_store") == "postgres"


def settled(project: Project) -> None:
    """Wait until no signature is half saved, so what is read next is how it ended. A file needs no wait: whoever asks
    is in the same program as the writer, which does one at a time."""
    if in_database(project):
        from . import postgres_store
        postgres_store.settled(project)


@contextlib.contextmanager
def nobody_signs(project: Project):
    """As long as this lasts, no program can add to a ledger in a file, so it can be copied with everything that belongs to it."""
    path = project.root / LEDGER_FILE
    if in_database(project):
        raise LedgerStoreError("this ledger is in a database, which has a way of its own to be copied")
    if not path.exists():
        yield
        return
    with open(path, "ab") as f, only_writer(f):
        yield


def problems_of_place(project: Project) -> list[str]:
    """What isn't as this version expects in the place itself: a database's tables, triggers and rights. A file has none of these."""
    if not in_database(project):
        return []
    from . import postgres_store
    return postgres_store.differences(project)


# ---------------------------------------------------------------- jsonl anchor: append-only across git history

@dataclass
class AppendOnlyResult:
    commits: int = 0                  # commits looked at
    changes: int = 0                  # commits that changed the ledger
    working_file: str = ""            # what the working-file check found, when it ran
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _git(project: Project, *args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    """git with every GIT_* variable removed, so no environment setting changes what it reads. Bytes out."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=project.root, capture_output=True, input=stdin, env=env, timeout=60)


def _is_append(old: bytes, new: bytes) -> bool:
    return (not old or old.endswith(b"\n")) and new.startswith(old)


def append_only_problems(project: Project, revs: list[str] | None = None, file: str = LEDGER_FILE) -> AppendOnlyResult:
    """Read only. For every commit reachable from HEAD (or from each rev) whose ledger differs from a parent's,
    the parent's ledger must be an exact byte-for-byte start of the commit's. Without revs, HEAD's ledger must
    also be an exact start of the working file, so an uncommitted edit to the newest line is caught. file: another one that may only grow (anchors.FILE)."""
    result = AppendOnlyResult()
    shallow = _git(project, "rev-parse", "--is-shallow-repository")
    if shallow.returncode != 0:
        result.problems.append("not a git repository, so the ledger's history can't be checked")
        return result
    if shallow.stdout.strip() == b"true":
        result.problems.append("history is incomplete (shallow clone); fetch the full history "
                               "(git fetch --unshallow, or fetch-depth: 0 in CI)")
        return result
    check_working = not revs
    has_head = _git(project, "rev-parse", "--verify", "--quiet", "HEAD^{commit}").returncode == 0
    revs = revs or (["HEAD"] if has_head else [])
    for rev in revs:
        if _git(project, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}").returncode != 0:
            result.problems.append(f"{rev} is not a commit in this repository")
    if result.problems:
        return result

    pairs = []
    if revs:
        listing = _git(project, "rev-list", "--parents", *revs, "--")
        if listing.returncode != 0:
            result.problems.append("git rev-list failed, so the ledger's history can't be checked")
            return result
        for line in listing.stdout.decode("ascii").splitlines():
            sha, *parents = line.split()
            result.commits += 1
            pairs += [(sha, parent) for parent in parents] or [(sha, None)]   # a root commit: from nothing
    commits = sorted({c for pair in pairs for c in pair if c} | ({"HEAD"} if has_head else set()))
    query = "".join(f"{c}:{file}\n" for c in commits).encode("ascii")
    found = _git(project, "cat-file", "--batch-check", stdin=query)
    blob_of: dict[str, str | None] = {}
    for commit, line in zip(commits, found.stdout.decode("utf-8").splitlines()):
        parts = line.split()
        blob_of[commit] = parts[0] if len(parts) == 3 and parts[1] == "blob" else None
    contents: dict[str, bytes] = {}

    def content(blob: str) -> bytes:
        if blob not in contents:
            contents[blob] = _git(project, "cat-file", "blob", blob).stdout
        return contents[blob]

    changed = set()
    for sha, parent in pairs:
        old, new = (blob_of.get(parent) if parent else None), blob_of.get(sha)
        if old == new:
            continue
        changed.add(sha)
        if new is None:
            result.problems.append(f"commit {sha[:12]}: removed {file}")
        elif old is not None and not _is_append(content(old), content(new)):
            result.problems.append(f"commit {sha[:12]}: changed or removed a line already in {file} "
                                   f"(as of its parent {(parent or '')[:12]}); the ledger may only grow")
    result.changes = len(changed)

    if check_working:
        working = project.root / file
        committed = content(blob_of["HEAD"]) if has_head and blob_of.get("HEAD") else None
        if committed is None:
            result.working_file = "not committed yet"
        elif not working.exists():
            result.problems.append(f"the working copy of {file} is missing, but HEAD has one")
        else:
            with open(working, "rb") as f:
                now = f.read()
            if _is_append(committed, now):
                added = now[len(committed):].count(b"\n")
                result.working_file = ("matches HEAD" if not added
                                       else f"HEAD plus {added} new line(s), not committed yet")
            else:
                result.problems.append(f"the working copy of {file} changed or removed a line that is "
                                       f"committed in HEAD; the ledger may only grow")
    return result
