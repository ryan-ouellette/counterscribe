"""The practice copy's database, seen from the app: starts the program that makes it (scripts/practice_database.py) and gets the password of cs_app, and no other.

    with running() as access:        PostgreSQL in Docker for as long as this lasts. NotStarted, with what to do, when it can't be had
        practice.make(..., database=access)

That program removes the container as soon as this one ends or closes its end, however that happens.
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

from .postgres_store import Access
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
        yield said
    finally:
        try:
            _, last = process.communicate(timeout=STOP_SECONDS)
        except subprocess.TimeoutExpired:
            last = "The database may still be there. Run docker ps to see it."
        started.last = last.strip()


@contextlib.contextmanager
def running() -> Iterator[Access]:
    try:
        with started() as said:
            yield Access(said["port"], said["database"], said["password"])
    finally:
        print(started.last, flush=True) if started.last else None


started.last = ""
