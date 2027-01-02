"""One decision about a lineage gap, from a form on a screen to the ledger (R-099; docs/plans/web_app.md, sections 4 and 6.4).

    check(project, wish, role)
                              what would be signed (lineage_signing.Wish) or withdrawn (Withdrawal), or why not, and what it would change: now, and
                              after. Writes nothing. role: the one picked, for whoever has several that may decide it
    still(project, seen)      the same worked out again, or Changed when it isn't as it was shown. Writes nothing
    sign(project, seen, proof)
                              work it out again. Signed when all of it is as it was shown; otherwise Changed, and nothing is written. proof: for
                              somebody who signed in, that they did so again for this very decision (proofs.py)
    withdraw(project, seen, proof)
                              the same, for taking a signed decision back
    was_written(project, seen)
                              look in the ledger, for whoever never heard the answer

What is compared is this decision, not the whole ledger: its own newest entry, its facts, who signs, and what it would change. Somebody else's signature on
another table doesn't cancel this one, unless it changes what the person was shown. When one was written since, all of it is worked out again while no
other program can write (signing.commit and revoke, again), and the new entry follows the newest.

Signing goes through signing.plan_decision and signing.commit, and withdrawing through signing.revoke, as sign.py does, so a screen can't do what a
command refuses. The signer is whoever the identity source says is asking: there is no name to pass in. Whether a screen may write at all
in this project is lineage_signing.signs_on_a_screen, which both ask too.

"After" is the same lineage rules run again with the decision among the signed ones, or left out of them, in memory only.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from . import access, anchors, audit_trail, ledger, lineage_decision as ld, lineage_rules, lineage_signing as ls, proofs, signing, web_identity
from .clocks import ClocksDiffer
from .identity import CHOOSE_ROLE, acting
from .ledger_store import NO_TRAIL, LedgerBusy, LedgerDown, LedgerUnsure, NoTrail, in_database, ledger_store, problems_of_place, settled
from .lineage_rules import Row
from .project import Project

NOT_THAT_ROLE = "You don't have that role now, or it may not make this decision. Choose again"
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
    newest: str = ""                                 # the hash of the newest entry about this item, or nothing
    problems: list[tuple[str, str]] = field(default_factory=list)       # (the field of the wish it is about or "", why it can't be done)
    changes: list[Change] = field(default_factory=list)
    signer: tuple[str, str, str] = ("", "", "")      # ID, name and role
    plan: signing.SignPlan | None = None             # for signing only
    role: str = ""                                   # the one that was picked, or the only one that may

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

    @property
    def stands_for(self) -> dict[str, str]:
        """The fields of its ledger entry that a proof covers (proofs.SAID): exactly what this person is about to sign."""
        action, item, fingerprint = self.writes
        definition = {} if self.withdraws else self.ready.item.definition if self.kind == ld.EXCEPTION else {}
        reason = self.wish.words.strip() if self.withdraws else definition.get("reason")
        return proofs.said({"action": action, "item": item, "fingerprint": fingerprint, "reason": reason, "signer": self.signer[0],
                            "signer_role": self.signer[2], "expires_on": definition.get("expires_on")})

    def same_as(self, other: "Checked") -> bool:
        """Whether a person who read the one has read the other: the decision, its newest entry, who signs and what it changes."""
        return (self.wish, self.ready, self.newest, self.signer, self.changes, self.problems) == \
            (other.wish, other.ready, other.newest, other.signer, other.changes, other.problems)


class Changed(RuntimeError):
    """Something isn't as it was shown, so nothing was written. now: the same decision, checked again. said: what is different, in plain words."""

    def __init__(self, now: Checked, said: list[str]):
        super().__init__("the facts changed since they were shown")
        self.now, self.said = now, said


class NotSeen(LookupError):
    """What this is about isn't there for whoever is asking: gone, or something they may not see. Nobody is told which."""

    def __init__(self):
        super().__init__("it isn't there")


class NotHere(RuntimeError):
    """This project isn't a practice copy that this process made, so no screen writes in it."""


class NotWritten(RuntimeError):
    """The ledger refused, and nothing was written. busy: another program was writing, so trying again may work. down: its database didn't answer.
    trail: the audit trail can't be written, and nothing is signed without it. clock: this computer's clock is too far behind the sign-in service's (clocks.py)."""

    def __init__(self, busy: bool, down: bool = False, trail: bool = False, clock: bool = False):
        super().__init__("the ledger refused it")        # its own words can name an item, so they stay out
        self.busy, self.down, self.trail, self.clock = busy, down, trail, clock

    @property
    def result(self) -> str:
        """What the service answers."""
        return "busy" if self.busy else "down" if self.down else "no trail" if self.trail else "clocks" if self.clock else "refused"


def moves(project: Project) -> str:
    """What to compare to see whether somebody signed since, where several programs may. Nothing for a file: it is read again when a person asks. Raises LedgerDown."""
    return ledger_store(project).head() if in_database(project) else ""


# ---------------------------------------------------------------- what it would do

def check(project: Project, wish: ls.Wish | ls.Withdrawal, role: str = "") -> Checked:
    """Raises SettingsError on a broken setting, and NotSeen when this person may not see what it is about, or not any more."""
    if web_identity.asked():
        sight = ls.load(project).sight
        if not sight.full and not sight.node(ld.about(wish.item) if isinstance(wish, ls.Withdrawal) else wish.place):
            raise NotSeen
    how = _check_withdrawal if isinstance(wish, ls.Withdrawal) else _check_signing
    may = roles(project, wish) if web_identity.asked() else []
    if not may:
        return how(project, wish)                    # git says who it is, or nobody may: the core says why
    use = role if role in may else may[0]
    with web_identity.using(use):
        found = how(project, wish)
    found.role = use
    if role and role not in may:
        found.problems.append(("role", NOT_THAT_ROLE))
    elif not role and len(may) > 1:                  # never one of several by itself
        found.problems.append(("role", CHOOSE_ROLE))
    return found


def verified(project: Project) -> list[str]:
    """What sign.py verify checks of the ledger, in a few lines and with no name, for the window that made a practice copy: no other program has the password
    of its database. Everything is read from the ledger again. Raises LedgerDown."""
    found = signing.verify(project)
    wrong = [*found.chain_problems, *found.entry_problems, *(f"definition altered: {x}" for x in found.snapshots.altered),
             *(f"definition missing: {x}" for x in found.snapshots.missing), *(f"proof missing: {x}" for x in found.proofs.missing), *(f"proof wrong: {x}" for x in found.proofs.wrong)]
    around = [*anchors.words(found.anchor), *audit_trail.words(found.trail)]
    lines = [f"Ledger: {ledger_store(project).location()}, {found.entry_count} entries"]
    if wrong:
        return [*lines, "  SOMETHING IS WRONG:", *(f"    - {w}" for w in wrong), *around]
    return [*lines, "  Chain: intact", f"  Definitions: {found.snapshots.count}, and each matches its name", f"  Proofs: {found.proofs.checked}, each checked against the key that was saved with it{proofs.together(found.proofs)}",
            *(f"    {n} from {service}, key {key}" for (service, key), n in sorted(found.proofs.keys.items())),
            *(["    not checked: whether this key really belongs to the sign-in service. Compare with what it publishes"] if found.proofs.keys else []), *around]


def _as_expected(project: Project) -> list[tuple[str, str]]:
    wrong = problems_of_place(project)
    if wrong and all("audit" in p for p in wrong):
        return [("", NO_TRAIL)]
    return [("", f"Nothing can be signed in this database: {p}") for p in wrong]


def roles(project: Project, wish: ls.Wish | ls.Withdrawal) -> list[str]:
    """The roles of whoever is asking that may do this."""
    state = ls.load(project)
    return ls.roles_to_withdraw(state, wish.item) if isinstance(wish, ls.Withdrawal) else ls.roles_to_decide(state, wish.kind)


def _signer(who) -> tuple[str, str, str]:
    return (who.id, who.name, who.role) if who is not None else ("", "", "")


def _check_signing(project: Project, wish: ls.Wish) -> Checked:
    plan = signing.plan_decision(project, wish, None)
    found = Checked(wish, plan.ready, plan.ledger_head, _newest(project, plan.ready.key), signer=_signer(plan.acting.signer), plan=plan)
    if not plan.ok:
        found.problems = _problems(plan) + _as_expected(project)
        return found
    if wrong := _as_expected(project):
        found.problems = wrong
        return found
    state, item, signed = ls.load(project), plan.ready.item, ls.signatures(project)
    before = next((s.times for s in signed.found if s.item == item.id), 0)
    new = ld.Signed(item.id, item.kind, item.definition, "", plan.signer_role, state.today.isoformat(), before + 1)
    found.changes = _changes(project, state, signed, item.id, new)
    return _only_seen(state, found)


def _check_withdrawal(project: Project, wish: ls.Withdrawal) -> Checked:
    head = ledger_store(project).head()
    who, state = acting(project), ls.load(project)
    ready = ls.to_withdraw(state, wish, who.signer if who.ok else None)
    found = Checked(wish, ready, head, _newest(project, wish.item), list(ready.problems) + _as_expected(project), signer=_signer(who.signer))
    if not found.problems:
        found.changes = _changes(project, state, ls.signatures(project), wish.item)
    return _only_seen(state, found)


def _only_seen(state: ls.State, found: Checked) -> Checked:
    """Nobody decides about something that would change a table they can't see. The place was looked at already; this looks at the answer."""
    if not all(state.sight.node(c.key) for c in found.changes):
        found.problems, found.changes = [("", access.PART_HIDDEN)], []
    return found


def _newest(project: Project, item: str) -> str:
    return next((ledger.line_hash(line.raw) for line in reversed(ledger_store(project).read_lines()) if line.entry and line.entry.get("item") == item), "")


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
    """In plain words, for the person who read seen: that nothing was written for them, and why. When somebody was first at this very decision,
    that is said before anything else. Never who signed, or an item's ID."""
    state = ls.load(project)
    one, out, first = len(seen.changes) == 1, [], []
    done = "withdrawn" if seen.withdraws else "signed"

    def words(said: tuple[str, str]) -> str:
        return f"{said[0]} ({said[1]})" if said[1] else said[0]
    standing, after = {k: _said(r) for k, r in state.rows.items()}, {c.key: c.after for c in now.changes}
    for c in (c for c in seen.changes if state.sight.node(c.key) or state.sight.full):
        its, it = ("Its", "It") if one else (f"{c.table}: its", f"{c.table}: it")
        if c.key not in standing:
            out.append(f"{it} isn't in the model any more, or the model couldn't be read.")
        elif standing[c.key] != c.now:
            out.append(f"{its} status was {words(c.now)} when you checked, and is now {words(standing[c.key])}.")
        elif c.key in after and after[c.key] != c.after:
            out.append(f"{its} status would have become {words(c.after)}, and would now become {words(after[c.key])}.")
    known = {c.key for c in seen.changes}
    out += [f"It would now change {c.table} too." for c in now.changes if c.key not in known]
    item, moved = seen.writes[1], bool(out)
    for e in _since(project, seen.ledger_head):
        withdrew = e.get("action") == "revoke"
        if e.get("item") == item:
            first.append(f"Someone {'withdrew' if withdrew else 'signed'} this decision in the meantime.")
        elif moved and state.sight.node(ld.about(str(e.get("item")))):      # it may be why. On its own it is no reason to stop anybody
            out.append(f"Someone {'withdrew' if withdrew else 'signed'} something else in the meantime.")
    if now.signer != seen.signer:
        out.append(f"The person or the role that signs{'' if web_identity.asked() else ' on this computer'} is another one now.")
    if now.ready.today != seen.ready.today:
        out.append(f"The date changed: it is now {ld.day_words(now.ready.today.isoformat())}.")
    if not (first or out) and now.problems:
        out.append(f"It can't be {done} as it is any more. The reason is below.")
    if not (first or out):
        out.append("What it rests on changed. Read again what is below.")
    lead = [*first, f"Nothing was {done} for you."] if first else [f"Nothing was {done}, because the facts changed."]
    return list(dict.fromkeys([*lead, *out]))


# ---------------------------------------------------------------- the two that write

def still(project: Project, seen: Checked) -> Checked:
    """The same decision worked out again. Raises Changed when anything isn't as it was shown, and NoTrail. Writes nothing."""
    now = check(project, seen.wish, seen.role)
    if now.problems == [("", NO_TRAIL)]:                 # nothing about the decision changed
        raise NoTrail()
    if now.problems or not now.same_as(seen):
        raise Changed(now, _what_changed(project, seen, now))
    return now


def _write(project: Project, seen: Checked, how: Callable[[Checked, Callable[[], Checked]], dict]) -> dict:
    """The new ledger entry. Raises Changed when anything isn't as it was shown, and NotWritten when the ledger refuses: nothing is written then.
    how: gets the decision as it is now, and what works it out once more if somebody writes before this does."""
    if not ls.signs_on_a_screen(project):
        raise NotHere("nothing can be signed on a screen of this project now")
    try:
        now = still(project, seen)
        with web_identity.using(seen.role):          # the role that was picked, for the last look at who is signing
            return how(now, lambda: still(project, seen))
    except LedgerBusy:
        raise NotWritten(True) from None
    except LedgerUnsure:                             # not NotWritten: it may be. Whoever asked has to look
        raise
    except LedgerDown:
        raise NotWritten(False, down=True) from None
    except NoTrail:
        raise NotWritten(False, trail=True) from None
    except ClocksDiffer:
        raise NotWritten(False, clock=True) from None
    except ledger.LedgerError as e:                  # refused because of what somebody else just did, or for a reason of its own
        now = check(project, seen.wish, seen.role)
        if isinstance(e, ledger.LedgerConflict) or not now.same_as(seen):
            raise Changed(now, _what_changed(project, seen, now)) from None
        raise NotWritten(False) from None


def sign(project: Project, seen: Checked, proof: proofs.Proof | None = None) -> dict:
    return _write(project, seen, lambda now, again: signing.commit(now.plan, proof, lambda: again().plan)[0])     # which looks at the facts once more


def withdraw(project: Project, seen: Checked, proof: proofs.Proof | None = None) -> dict:
    return _write(project, seen, lambda now, again: signing.revoke(project, now.wish.item, now.signer[0], now.wish.words, seen=now.ledger_head, proof=proof,
                                                                   again=again))


def was_written(project: Project, seen: Checked) -> bool:
    """Whether this very decision was signed or withdrawn after it was shown, by the same person: somebody else may have signed the same words.
    One that is still being saved is waited for. Raises LedgerDown or LedgerBusy when that can't be known now."""
    settled(project)
    return any((e.get("action"), e.get("item"), e.get("fingerprint"), e.get("signer")) == (*seen.writes, seen.signer[0])
               for e in _since(project, seen.ledger_head))
