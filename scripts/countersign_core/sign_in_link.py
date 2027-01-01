"""Giving somebody who signs in the signer ID they already have here (docs/plans/platform.md, section 2.5), for scripts/link_sign_in.py.

    plan(project, issuer, subject, roles, signer)    both sides, what would be written, and why it can't be, or a Plan with no problems. Writes nothing
    write(project, plan)                             the line in the list of people, when everything is still as it was shown

It never compares a name or an address: those can change hands. A person who runs the command says that the two are the same, and types the signer ID.
issuer and subject come from a token that the sign-in client fetched itself and checked in full.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import ledger, web_identity
from .identity import GitSigners
from .ledger_store import ledger_store
from .project import Project


class NotLinked(RuntimeError):
    """Nothing was written. The text says why, and never who."""


@dataclass(frozen=True)
class Plan:
    issuer: str
    subject: str = field(repr=False)
    roles: tuple[str, ...]                               # what the service gives them here
    signer: str
    role: str                                            # the signer's own, in signers.yml
    signed: int                                          # entries of the ledger with that signer ID
    before: str                                          # the signer ID they have now, or nothing
    others: int                                          # how many other people at the service have it as well
    problems: tuple[str, ...] = ()


def _entries(project: Project, signer: str) -> int:
    return sum(1 for e in ledger.entries(ledger_store(project)) if e.get("signer") == signer)


def plan(project: Project, issuer: str, subject: str, roles: tuple[str, ...], signer: str) -> Plan:
    known, before, problems = GitSigners(project), web_identity.find(project, issuer, subject) or "", []
    who = known.people().get(signer)
    if who is None:
        problems.append(f"that signer ID isn't in {known.where}")
    if not any(r in ledger.ROLES for r in roles):
        problems.append("the service gives that person no role that signs. Correct that first: scripts/check_sign_in.py says what is missing")
    if before == signer:
        problems.append("that person has this signer ID already, so there is nothing to do")
    elif before and not web_identity.RANDOM.fullmatch(before):
        problems.append(f"that person already has another signer ID ({before}), and it wasn't a new, random one")
    elif before and _entries(project, before):
        problems.append(f"that person already signed as {before}. Their signatures stay theirs, so the ID can't change any more")
    return Plan(issuer, subject, tuple(roles), signer, (who.role or "") if who else "", _entries(project, signer), before,
                web_identity.others(project, issuer, subject, signer), tuple(problems))


def write(project: Project, shown: Plan) -> None:
    if shown.problems or plan(project, shown.issuer, shown.subject, shown.roles, shown.signer) != shown:
        raise NotLinked("something changed since it was shown, so nothing was written. Start again")
    if shown.before:
        web_identity.link_instead(project, shown.issuer, shown.subject, shown.before, shown.signer)
    else:
        web_identity.link(project, shown.issuer, shown.subject, shown.signer)
