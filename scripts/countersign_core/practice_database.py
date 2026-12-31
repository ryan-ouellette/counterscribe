"""The practice copy's database, seen from the app: starts the program that makes it (scripts/practice_database.py) and gets the passwords of cs_app and cs_trail, and no other.

    with running() as database:      PostgreSQL in Docker for as long as this lasts. NotStarted, with what to do, when it can't be had
        practice.make(..., database=database.access)
        database.back_up(project, into)       a backup, made by that program: this one has no password for it
    running(restore=folder)          the same, with what a backup holds in it
    attempt(folder, anchors)         restores a backup in a database that is thrown away again, and gives what that showed

That program removes the container as soon as this one ends or closes its end, however that happens.
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from .backups import BackupError
from .postgres_store import Access
from .project import Project
from .practice_people import NotStarted

STARTER = Path(__file__).resolve().parents[1] / "practice_database.py"
STOP_SECONDS = 60


@contextlib.contextmanager
def started(*options: str) -> Iterator[dict]:
    """What the starter says. Everything in it stays in this process's memory."""
    # without a window of its own: closing this one, or Ctrl+C in it, then doesn't stop the starter before it has removed the container
    process = subprocess.Popen([sys.executable, str(STARTER), *options], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), start_new_session=True)
    try:
        try:
            said = json.loads(process.stdout.readline())
        except json.JSONDecodeError:
            raise NotStarted("The program that starts the database stopped before it said why.") from None
        if "problem" in said:
            raise NotStarted(said["problem"])
        said["ask"] = lambda wanted: _asked(process, wanted)
        yield said
    finally:
        try:
            _, last = process.communicate(timeout=STOP_SECONDS)
        except subprocess.TimeoutExpired:
            last = "The database may still be there. Run docker ps to see it."
        started.last = last.strip()


def _asked(process: subprocess.Popen, wanted: dict) -> dict:
    with _ONE:
        try:
            process.stdin.write(json.dumps(wanted) + "\n")
            process.stdin.flush()
            return json.loads(process.stdout.readline())
        except (OSError, ValueError):
            raise BackupError("no backup was made: the program that has the database stopped") from None


_ONE = threading.Lock()


@dataclass(frozen=True)
class Database:
    access: Access
    _ask: object = field(repr=False)

    def back_up(self, project: Project, into: Path) -> dict:
        """Where it is, how many entries and how many proofs. Raises BackupError."""
        said = self._ask({"backup": str(into), "project": str(project.root)})
        if "problem" in said:
            raise BackupError(said["problem"])
        return said


@contextlib.contextmanager
def running(restore: Path | None = None) -> Iterator[Database]:
    started.last = ""
    try:
        with started(*(("--restore", str(restore)) if restore else ())) as said:
            yield Database(Access(said["port"], said["database"], said["password"], trail=said["trail"]), said["ask"])
    finally:
        print(started.last, flush=True) if started.last else None


def rehearse(root: Path) -> list[str]:
    """What each step of moving that project's ledger showed, on a database that is removed again. Raises NotStarted with what doesn't hold."""
    with started("--move", str(root)) as said:
        return said["rehearsed"]


def attempt(folder: Path, anchors: Path | None = None, older: bool = False) -> dict:
    """{"restored": what it showed, "older": ...}. Raises NotStarted with why not."""
    with started("--try", str(folder), *(("--anchors", str(anchors)) if anchors else ()), *(("--older",) if older else ())) as said:
        return {k: said[k] for k in ("restored", "older")}


started.last = ""
