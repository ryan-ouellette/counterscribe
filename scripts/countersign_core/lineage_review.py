"""One decision about a lineage gap, from a form on a screen to a signature (R-099; docs/plans/web_app.md, sections 4 and 6.4).

    check(project, wish)      what sign.py would sign or refuse for this, and what it would change: now, and after. Writes nothing
    sign(project, seen)       work it out again. Signed when all of it is as it was shown; otherwise Changed, and nothing is written
    was_signed(project, seen) look in the ledger, for whoever never heard the answer

Both go through signing.plan_decision and signing.commit, as sign.py does, so a screen can't sign what a command refuses. The signer is whoever
the identity source says is at this computer: there is no name to pass in. Whether a screen may sign at all in this project is
lineage_signing.signs_on_a_screen, which sign asks too.

"After" is the same lineage rules run again with the decision among the signed ones, in memory only.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import ledger, lineage_decision as ld, lineage_rules, lineage_signing as ls, signing
from .ledger_store import LedgerBusy, ledger_store
from .lineage_rules import Row
from .project import Project

SIGNED_ALREADY = "The same words are signed already, so there is nothing to sign"


@dataclass(frozen=True)
class Change:
    """One Power BI table, as it is and as it would be. Two that are equal say the same thing."""
    table: str
    now: tuple[str, str]                             # its status, and what a decision adds to it
    after: tuple[str, str]


@dataclass
class Checked:
    wish: ls.Wish
    plan: signing.SignPlan
    problems: list[tuple[str, str]] = field(default_factory=list)       # (the field of Wish it is about or "", why it can't be signed)
    changes: list[Change] = field(default_factory=list)
    signer: tuple[str, str, str] = ("", "", "")      # ID, name and role

    def same_as(self, other: "Checked") -> bool:
        """Whether a person who read the one has read the other: the decision, who signs, the ledger and what it changes."""
        return (self.wish, self.plan.ready, self.plan.ledger_head, self.signer, self.changes, self.problems) == \
            (other.wish, other.plan.ready, other.plan.ledger_head, other.signer, other.changes, other.problems)


class Changed(RuntimeError):
    """Something isn't as it was shown, so nothing was signed. now: the same decision, checked again."""

    def __init__(self, now: Checked):
        super().__init__("the facts changed since they were shown")
        self.now = now


class NotHere(RuntimeError):
    """This project isn't a practice copy that this process made, so no screen signs in it."""


class NotWritten(RuntimeError):
    """The ledger refused, and nothing was signed. busy: another program was writing, so trying again may work."""

    def __init__(self, busy: bool):
        super().__init__("the ledger refused it")        # its own words can name an item, so they stay out
        self.busy = busy


def check(project: Project, wish: ls.Wish) -> Checked:
    """Raises SettingsError on a broken setting."""
    plan = signing.plan_decision(project, wish, None)
    who = plan.acting.signer
    found = Checked(wish, plan, signer=(who.id, who.name, who.role) if who is not None else ("", "", ""))
    if not plan.ok:
        found.problems = _problems(plan)
        return found
    state = ls.load(project)
    found.changes = _changes(state, _with(project, state, plan), set(ls.tables_of(state, plan.ready.item.id)))
    return found


def _problems(plan: signing.SignPlan) -> list[tuple[str, str]]:
    """What stops it, each beside its field. An item's ID is never in them: it can hold a name that is masked everywhere else."""
    ready = plan.ready
    whole = [p for p in plan.problems if not p.startswith(f"{ready.key}: ") and not ready.already]
    return [*(("", p) for p in whole), *((ready.beside.get(p, ""), p) for p in ready.problems), *(("", f"not checked: {p}") for p in ready.not_checked),
            *([("", SIGNED_ALREADY)] if ready.already else [])]


def _with(project: Project, state: ls.State, plan: signing.SignPlan) -> lineage_rules.LineageReport:
    """Today's lineage as it would be with this decision signed."""
    item, signed = plan.ready.item, ls.signatures(project)
    before = next((s.times for s in signed.found if s.item == item.id), 0)
    new = ld.Signed(item.id, item.kind, item.definition, "", plan.signer_role, state.today.isoformat(), before + 1)
    return lineage_rules.run(project, decisions=ld.Signatures(found=(*(s for s in signed.found if s.item != item.id), new)))


def _changes(state: ls.State, after: lineage_rules.LineageReport, about: set[str]) -> list[Change]:
    """The tables the decision is about, and every other one that would say something else."""
    def said(row: Row) -> tuple[str, str]:
        return row.lineage, row.mark
    then = {r.key: r for r in after.rows + after.scan_rows if r.key}
    return [Change(row.subject, said(row), said(then[key])) for key, row in state.rows.items()
            if key in then and (key in about or said(row) != said(then[key]))]


def sign(project: Project, seen: Checked) -> dict:
    """The new ledger entry. Raises Changed when anything isn't as it was shown, and NotWritten when the ledger refuses: nothing is written then."""
    if not ls.signs_on_a_screen(project):
        raise NotHere("signing on a screen works in a practice copy only")
    now = check(project, seen.wish)
    if now.problems or not now.same_as(seen):
        raise Changed(now)
    try:
        entry, = signing.commit(now.plan)                # which looks at the ledger and the facts once more
    except ledger.LedgerConflict:
        raise Changed(check(project, seen.wish)) from None
    except ledger.LedgerError as e:
        raise NotWritten(isinstance(e, LedgerBusy)) from None
    return entry


def was_signed(project: Project, seen: Checked) -> bool:
    """Whether this very decision was written after it was shown."""
    since = seen.plan.ledger_head == ledger.GENESIS
    for line in ledger_store(project).read_lines():
        if since and line.entry and (line.entry.get("action"), line.entry.get("item"), line.entry.get("fingerprint")) == \
                ("sign", seen.plan.ready.item.id, seen.plan.ready.item.fingerprint):
            return True
        since = since or ledger.line_hash(line.raw) == seen.plan.ledger_head
    return False
