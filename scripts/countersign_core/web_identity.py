"""Who a screen's request is from, when people sign in to the web app (N-001; docs/plans/platform.md, section 2.5).

    Person                     somebody who signed in: what the sign-in service said about them, and their signer ID here
    may_enter(person)          whether they get into the app at all: only with a role that this organization's settings know
    during(person)             the one request that is theirs. None: a request from nobody. Only scripts/web_app/session.py calls it
    asked()                    whether this is such a request at all. A command (sign.py) never is, so it keeps asking git
    current()                  the person of this request, or None
    using(role)                for as long as it lasts, they act in this one of their roles. Only session.py and lineage_signing.py call it
    chosen()                   that role, or nothing
    find(project, ...)         the signer ID a person was given, or None
    signer_for(project, ...)   the same, and a new random one for somebody who isn't known yet
    link(project, ...)         give a person a signer ID that exists already. Never worked out from a name or an address
    link_instead(project, ...) the same for somebody who was given a new, random one before that was done. Only for one that never signed (sign_in_link.py asks)
    others(project, ...)       how many other people at that service have this signer ID

A person is known by the sign-in service (issuer) and the ID it gave them (subject). The list is governance/private/people.jsonl, which git ignores:
issuer, subject, signer ID and date, a line each, and never a name. The name lives in memory only, for "Signing as" on the person's own screen.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import secrets
import threading
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from .ledger import ROLES
from .project import Project

PEOPLE = "governance/private/people.jsonl"
FIELDS = {"issuer", "subject", "signer", "added"}
RANDOM = re.compile(r"p-[0-9a-f]{8}")                    # what somebody who isn't linked gets


@dataclass(frozen=True)
class Person:
    issuer: str
    subject: str = field(repr=False)
    name: str = field(repr=False)
    roles: tuple[str, ...] = ()                          # the ones this organization's settings know, in their order. Any other gives nothing
    signer: str = ""                                     # empty while no role that signs was ever given
    given: tuple[str, ...] = field(default=(), repr=False)                        # every group and role the service named, as it names them: for access.py only

    @property
    def signing(self) -> tuple[str, ...]:
        return tuple(r for r in self.roles if r in ROLES)


class PeopleError(RuntimeError):
    """The list of people can't be used. Never says who."""


def may_enter(person: Person | None) -> bool:
    return person is not None and bool(person.roles)


_OUTSIDE = object()                                      # not a request of a web app that people sign in to
_NOW: ContextVar[object] = ContextVar("signed_in_person", default=_OUTSIDE)
_ROLE: ContextVar[str] = ContextVar("role_they_act_in", default="")
_adding = threading.Lock()


@contextlib.contextmanager
def during(person: Person | None) -> Iterator[None]:
    token = _NOW.set(person)
    try:
        yield
    finally:
        _NOW.reset(token)


def asked() -> bool:
    return _NOW.get() is not _OUTSIDE


def current() -> Person | None:
    now = _NOW.get()
    return now if isinstance(now, Person) else None


@contextlib.contextmanager
def using(role: str) -> Iterator[None]:
    """It gives nothing: a role the person doesn't have makes them no signer at all."""
    token = _ROLE.set(role)
    try:
        yield
    finally:
        _ROLE.reset(token)


def chosen() -> str:
    return _ROLE.get()


# ---------------------------------------------------------------- the list

def _path(project: Project) -> Path:
    return project.root / PEOPLE


def _known(project: Project) -> dict[tuple[str, str], str]:
    path, found = _path(project), {}
    if not path.exists():
        return found
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            entry = json.loads(line)
            if set(entry) != FIELDS or not all(isinstance(v, str) and v for v in entry.values()):
                raise ValueError
        except (ValueError, TypeError):
            raise PeopleError(f"{PEOPLE}, line {number}, can't be read") from None
        key = entry["issuer"], entry["subject"]
        if key in found:
            raise PeopleError(f"{PEOPLE}, line {number}, lists somebody a second time")
        found[key] = entry["signer"]
    return found


def _add(project: Project, issuer: str, subject: str, signer: str) -> None:
    path = _path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"issuer": issuer, "subject": subject, "signer": signer, "added": dt.date.today().isoformat()})
    with path.open("ab") as f:
        f.write(line.encode("utf-8") + b"\n")


def find(project: Project, issuer: str, subject: str) -> str | None:
    return _known(project).get((issuer, subject))


def signer_for(project: Project, issuer: str, subject: str) -> str:
    with _adding:
        known = _known(project)
        if (issuer, subject) in known:
            return known[issuer, subject]
        signer = f"p-{secrets.token_hex(4)}"
        while signer in known.values():
            signer = f"p-{secrets.token_hex(4)}"
        _add(project, issuer, subject, signer)
        return signer


def others(project: Project, issuer: str, subject: str, signer: str) -> int:
    return sum(1 for (where, who), given in _known(project).items() if where == issuer and who != subject and given == signer)


def link_instead(project: Project, issuer: str, subject: str, old: str, signer: str) -> None:
    """One line of the list rewritten, and every other line as it was. The new file takes the old one's place in one step."""
    with _adding:
        if _known(project).get((issuer, subject)) != old or not RANDOM.fullmatch(old):
            raise PeopleError("the list of people changed, or that signer ID wasn't a random one")
        path, out = _path(project), []
        for line in path.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            if (entry["issuer"], entry["subject"]) == (issuer, subject):
                line = json.dumps({**entry, "signer": signer, "added": dt.date.today().isoformat()})
            out.append(line + "\n")
        new = path.with_name(path.name + ".new")
        with new.open("wb") as f:
            f.write("".join(out).encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(new, path)


def link(project: Project, issuer: str, subject: str, signer: str) -> None:
    with _adding:
        if (issuer, subject) in _known(project):
            raise PeopleError("that person already has a signer ID")
        _add(project, issuer, subject, signer)
