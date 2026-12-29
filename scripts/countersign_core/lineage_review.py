"""One decision about a lineage gap, from a form on a screen to the ledger (R-099; docs/plans/web_app.md, sections 4 and 6.4).

    check(project, wish)      what would be signed (lineage_signing.Wish) or withdrawn (Withdrawal), or why not, and what it would change: now, and
                              after. Writes nothing
    sign(project, seen)       work it out again. Signed when all of it is as it was shown; otherwise Changed, and nothing is written
    withdraw(project, seen)   the same, for taking a signed decision back
    was_written(project, seen)
                              look in the ledger, for whoever never heard the answer

Signing goes through signing.plan_decision and signing.commit, and withdrawing through signing.revoke, as sign.py does, so a screen can't do what a
command refuses. The signer is whoever the identity source says is at this computer: there is no name to pass in. Whether a screen may write at all
in this project is lineage_signing.signs_on_a_screen, which both ask too.

"After" is the same lineage rules run again with the decision among the signed ones, or left out of them, in memory only.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from . import ledger, lineage_decision as ld, lineage_rules, lineage_signing as ls, signing
from .identity import acting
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
    key: str                                         # its node: never shown


@dataclass
class Checked:
    wish: ls.Wish | ls.Withdrawal
    ready: ls.ToSign | ls.ToWithdraw
    ledger_head: str
    problems: list[tuple[str, str]] = field(default_factory=list)       # (the field of the wish it is about or "", why it can't be done)
    changes: list[Change] = field(default_factory=list)
    signer: tuple[str, str, str] = ("", "", "")      # ID, name and role
    plan: signing.SignPlan | None = None             # for signing only

    @property
    def withdraws(self) -> bool:
        return isinstance(self.wish, ls.Withdrawal)

    @property
    def kind(self) -> str:
        return self.ready.kind if self.withdraws else self.wish.kind

    @property
    def writes(self) -> tuple[str, str, str]:
        """What its ledger entry says: the action, the item and the fingerprint."""
        if self.withdraws:
            return "revoke", self.ready.item, self.ready.fingerprint
        return "sign", self.ready.item.id, self.ready.item.fingerprint

    def same_as(self, other: "Checked") -> bool:
        """Whether a person who read the one has read the other: the decision, who signs, the ledger and what it changes."""
        return (self.wish, self.ready, self.ledger_head, self.signer, self.changes, self.problems) == \
            (other.wish, other.ready, other.ledger_head, other.signer, other.changes, other.problems)


class Changed(RuntimeError):
    """Something isn't as it was shown, so nothing was written. now: the same decision, checked again. said: what is different, in plain words."""

    def __init__(self, now: Checked, said: list[str]):
        super().__init__("the facts changed since they were shown")
        self.now, self.said = now, said


class NotHere(RuntimeError):
    """This project isn't a practice copy that this process made, so no screen writes in it."""


class NotWritten(RuntimeError):
    """The ledger refused, and nothing was written. busy: another program was writing, so trying again may work."""

    def __init__(self, busy: bool):
        super().__init__("the ledger refused it")        # its own words can name an item, so they stay out
        self.busy = busy


# ---------------------------------------------------------------- what it would do

def check(project: Project, wish: ls.Wish | ls.Withdrawal) -> Checked:
    """Raises SettingsError on a broken setting."""
    return _check_withdrawal(project, wish) if isinstance(wish, ls.Withdrawal) else _check_signing(project, wish)


def _signer(who) -> tuple[str, str, str]:
    return (who.id, who.name, who.role) if who is not None else ("", "", "")


def _check_signing(project: Project, wish: ls.Wish) -> Checked:
    plan = signing.plan_decision(project, wish, None)
    found = Checked(wish, plan.ready, plan.ledger_head, signer=_signer(plan.acting.signer), plan=plan)
    if not plan.ok:
        found.problems = _problems(plan)
        return found
    state, item, signed = ls.load(project), plan.ready.item, ls.signatures(project)
    before = next((s.times for s in signed.found if s.item == item.id), 0)
    new = ld.Signed(item.id, item.kind, item.definition, "", plan.signer_role, state.today.isoformat(), before + 1)
    found.changes = _changes(project, state, signed, item.id, new)
    return found


def _check_withdrawal(project: Project, wish: ls.Withdrawal) -> Checked:
    head = ledger_store(project).head()
    who, state = acting(project), ls.load(project)
    ready = ls.to_withdraw(state, wish, who.signer if who.ok else None)
    found = Checked(wish, ready, head, list(ready.problems), signer=_signer(who.signer))
    if not found.problems:
        found.changes = _changes(project, state, ls.signatures(project), wish.item)
    return found


def _problems(plan: signing.SignPlan) -> list[tuple[str, str]]:
    """What stops it, each beside its field. An item's ID is never in them: it can hold a name that is masked everywhere else."""
    ready = plan.ready
    whole = [p for p in plan.problems if not p.startswith(f"{ready.key}: ") and not ready.already]
    return [*(("", p) for p in whole), *((ready.beside.get(p, ""), p) for p in ready.problems), *(("", f"not checked: {p}") for p in ready.not_checked),
            *([("", SIGNED_ALREADY)] if ready.already else [])]


def _said(row: Row) -> tuple[str, str]:
    return row.lineage, row.mark


def _changes(project: Project, state: ls.State, signed: ld.Signatures, item: str, new: ld.Signed | None = None) -> list[Change]:
    """The tables the decision is about, and every other one that would say something else, with new in the place of what is signed for this item now."""
    others = tuple(s for s in signed.found if s.item != item)
    after = lineage_rules.run(project, decisions=ld.Signatures(found=(*others, *([new] if new else []))))
    then, about = {r.key: r for r in after.rows + after.scan_rows if r.key}, set(ls.tables_of(state, item))
    return [Change(row.subject, _said(row), _said(then[key]), key) for key, row in state.rows.items()
            if key in then and (key in about or _said(row) != _said(then[key]))]


# ---------------------------------------------------------------- what is different since it was shown

def _since(project: Project, head: str) -> list[dict]:
    """The entries written after this one."""
    out, after = [], head == ledger.GENESIS
    for line in ledger_store(project).read_lines():
        if after and line.entry:
            out.append(line.entry)
        after = after or ledger.line_hash(line.raw) == head
    return out


def _what_changed(project: Project, seen: Checked, now: Checked) -> list[str]:
    """In plain words, for the person who read seen. Never who signed, or an item's ID. Never empty."""
    state = ls.load(project)
    one, out = len(seen.changes) == 1, []

    def words(said: tuple[str, str]) -> str:
        return f"{said[0]} ({said[1]})" if said[1] else said[0]
    standing, after = {k: _said(r) for k, r in state.rows.items()}, {c.key: c.after for c in now.changes}
    for c in seen.changes:
        its, it = ("Its", "It") if one else (f"{c.table}: its", f"{c.table}: it")
        if c.key not in standing:
            out.append(f"{it} isn't in the model any more, or the model couldn't be read.")
        elif standing[c.key] != c.now:
            out.append(f"{its} status was {words(c.now)} when you checked, and is now {words(standing[c.key])}.")
        elif c.key in after and after[c.key] != c.after:
            out.append(f"{its} status would have become {words(c.after)}, and would now become {words(after[c.key])}.")
    known = {c.key for c in seen.changes}
    out += [f"It would now change {c.table} too." for c in now.changes if c.key not in known]
    item = seen.writes[1]
    for e in _since(project, seen.ledger_head):
        withdrew = e.get("action") == "revoke"
        if e.get("item") == item:
            out.append("Someone withdrew this decision in the meantime." if withdrew else "Someone signed this decision in the meantime.")
        else:
            out.append(f"Someone {'withdrew' if withdrew else 'signed'} something else in the meantime.")
    if now.signer != seen.signer:
        out.append("The person or the role that signs on this computer is another one now.")
    if now.ready.today != seen.ready.today:
        out.append(f"The date changed: it is now {ld.day_words(now.ready.today.isoformat())}.")
    if not out and now.problems:
        out.append(f"It can't be {'withdrawn' if seen.withdraws else 'signed'} as it is any more. The reason is below.")
    if not out:
        out.append("What it rests on changed. Read again what is below.")
    return list(dict.fromkeys(out))


# ---------------------------------------------------------------- the two that write

def _write(project: Project, seen: Checked, how: Callable[[Checked], dict]) -> dict:
    """The new ledger entry. Raises Changed when anything isn't as it was shown, and NotWritten when the ledger refuses: nothing is written then."""
    if not ls.signs_on_a_screen(project):
        raise NotHere("signing on a screen works in a practice copy only")

    def changed(now: Checked) -> Changed:
        return Changed(now, _what_changed(project, seen, now))
    now = check(project, seen.wish)
    if now.problems or not now.same_as(seen):
        raise changed(now)
    try:
        return how(now)
    except ledger.LedgerConflict:
        raise changed(check(project, seen.wish)) from None
    except ledger.LedgerError as e:
        raise NotWritten(isinstance(e, LedgerBusy)) from None


def sign(project: Project, seen: Checked) -> dict:
    return _write(project, seen, lambda now: signing.commit(now.plan)[0])           # which looks at the ledger and the facts once more


def withdraw(project: Project, seen: Checked) -> dict:
    return _write(project, seen, lambda now: signing.revoke(project, now.wish.item, now.signer[0], now.wish.words, seen=now.ledger_head))


def was_written(project: Project, seen: Checked) -> bool:
    """Whether this very decision was signed or withdrawn after it was shown."""
    return any((e.get("action"), e.get("item"), e.get("fingerprint")) == seen.writes for e in _since(project, seen.ledger_head))
