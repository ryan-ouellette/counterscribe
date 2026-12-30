"""Where what a ledger entry points at is kept: the signed definitions and the proofs (docs/plans/platform.md, sections 3.1 and 3.4).

    kept(project, DEFINITIONS)        the place for one of the two, beside the ledger: picked by the same setting, adapters.ledger_store
    place.read(name)                  the exact bytes, or None when there are none
    place.add(name, data)             keep them. The same bytes under the same name again is fine; other bytes are refused, and nothing is changed
    place.names()                     every name there is
    place.shown(name)                 where it is, for messages

A name is the SHA-256 of the bytes, without "sha256:". Whether they still match it is for snapshots.py and proofs.py to say, from what is read here, so every
place shares their rules. There is no way to change or delete one.

jsonl: files, governance/signed/ (in git) and governance/private/proofs/ (never in git). Each is on disk before the next step of a signature.
postgres: two tables of the ledger's database (postgres_store.py), in the same transaction as the entry that needs them.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from . import ledger
from .ledger_store import LedgerStoreError
from .project import Project
from .settings import load_setting

DEFINITIONS, PROOFS = "definitions", "proofs"
FOLDERS = {DEFINITIONS: "governance/signed", PROOFS: "governance/private/proofs"}
NAME = re.compile(r"[0-9a-f]{64}")


class KeptError(ledger.LedgerError):
    """It couldn't be kept as it is. Nothing is signed with it."""


class Kept(Protocol):
    def shown(self, name: str) -> str: ...

    def read(self, name: str) -> bytes | None: ...

    def add(self, name: str, data: bytes) -> None: ...

    def names(self) -> list[str]: ...


def write_through(path: Path, data: bytes) -> None:
    """Write a file and wait until it is on disk, so what comes after it never gets there first."""
    with path.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


class KeptFiles:
    """One file for each, named by its hash."""

    def __init__(self, root: Path, folder: str):
        self._folder, self._label = root / folder, folder

    def shown(self, name: str) -> str:
        return f"{self._label}/{name}.json"

    def read(self, name: str) -> bytes | None:
        path = self._path(name)
        return path.read_bytes() if path.exists() else None

    def add(self, name: str, data: bytes) -> None:
        path, there = self._path(name), self.read(name)
        if there is not None:
            if there != data:
                raise KeptError(f"{self.shown(name)} exists but does not match its name; it has been altered")
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        write_through(tmp, data)
        tmp.replace(path)
        if path.read_bytes() != data:
            path.unlink()
            raise KeptError(f"{self.shown(name)} did not read back correctly, so it was removed")

    def names(self) -> list[str]:
        return sorted(p.stem for p in self._folder.glob("*.json")) if self._folder.is_dir() else []

    def _path(self, name: str) -> Path:
        if not NAME.fullmatch(name):
            raise KeptError("not the name of anything that is kept")
        return self._folder / f"{name}.json"


def _in_database(project: Project, what: str) -> Kept:
    from .postgres_store import KeptInDatabase
    return KeptInDatabase(project, what)


PLACES: dict[str, Callable[[Project, str], Kept]] = {"jsonl": lambda project, what: KeptFiles(project.root, FOLDERS[what]), "postgres": _in_database}


def kept(project: Project, what: str) -> Kept:
    """Raises SettingsError or LedgerStoreError, as ledger_store does. Nothing falls back to files."""
    name = load_setting(project, "adapters.ledger_store")
    if name not in PLACES:
        raise LedgerStoreError(f"adapters.ledger_store is {name!r}, and nothing of that name keeps the signed {what} (built: {', '.join(PLACES)})")
    return PLACES[name](project, what)
