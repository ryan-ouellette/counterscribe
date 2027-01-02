"""Power BI descriptions, from a draft on a screen to the ledger (docs/plans/demo_screens.md, questions 2, 3 and 8).

    candidates(project, model)           the drafts of one model that could be signed together: ready, or only when ticked by name, or left out and why
    check(project, ids, ticked, ...)     exactly what would be signed, each text now and after, or why not. Writes nothing
    still(project, seen)                 the same worked out again, or Changed when anything isn't as it was shown. Writes nothing
    sign(project, seen, proof)           signs all of it when all of it is as it was shown. Otherwise none of it: a refusal leaves everything as it was
    was_written(project, seen)           look in the ledger, for whoever never heard the answer
    edit(project, id, text, was)         a person's own words in a draft. was: the mark of the draft they read (pbi_review.mark)
    write(project, id, text, was)        a person's own description, where there is no draft: no AI, no source
    keep(project, id, text, was, by)     another wording that AI gave because this person asked for it. Until this, it was nowhere
    reject(project, id, reason, was)     put a draft aside, with why

THE LIMIT. All of this works in a practice copy that this process made, for the Power BI descriptions of FEC Practice, and for nothing else: not another model of the
copy, not a dbt item, a metric link, a filing review, a catalog entry or a new metric, and not the real project (signs_here, _about). Nobody can pass in who is
asking: the identity source says who signs, and access.py which models they may see and decide about.

One proof covers exactly one list, in its order (proofs.py). A list of one is not the same as a single signature. What needs a closer look (a best guess, a warning, a
conflict) is signed only when its box was ticked by name.

A person's side of Counterscribe: no script that reaches AI may load it.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field

from . import access, description_screens as screens, ledger, model_drafting as md, pbi_review, practice, practice_model, proofs, signing, web_identity
from .clocks import ClocksDiffer
from .drafts import DraftError
from .identity import CHOOSE_ROLE, acting, roles_to_sign_in
from .ledger_store import NO_TRAIL, LedgerBusy, LedgerDown, LedgerUnsure, NoTrail
from .lineage_review import NOT_THAT_ROLE, NotHere, NotSeen, NotWritten, _as_expected, _newest, _signer, _since
from .pbi_review import DraftChanged
from .project import Project
from .settings import load_setting

READS_ONLY = "Descriptions are only read on this screen. In this project they are signed with review_model.py and sign.py."
OTHER_MODEL = f"In a practice copy, only the descriptions of {practice_model.NAME} can be changed and signed."
OWNER_SIGNS = "Only the owner of this model signs its descriptions"
TICK = "It needs a closer look: tick it by name first"
GUESS = "It is a best guess. Tick that you checked it first"
SIGNED_ALREADY = "These words are signed already"
NEW_DRAFT = "Somebody changed this draft since you opened it. Here is the new one."
NO_ROLE = "None of your roles signs descriptions"
PICK = "Pick at least one description"
TWICE = "One of them is in the list twice"


@dataclass(frozen=True)
class Line:
    """One description, as it is in the model and as it would be signed."""
    key: str                                         # never shown
    id: str
    name: str
    table: str
    kind: str
    now: str
    after: str
    guess: bool = False
    edited: bool = False
    written: bool = False                            # by a person, without AI
    look: tuple[str, ...] = ()                       # why it needs a closer look
    ticked: bool = False
    fingerprint: str = ""
    mark: str = ""                                   # of its draft


@dataclass(frozen=True)
class LeftOut:
    id: str
    name: str
    why: str


@dataclass
class Checked:
    ids: tuple[str, ...]
    ticked: frozenset[str]
    together: bool
    items: list[Line]
    ledger_head: str
    newest: tuple[str, ...] = ()                     # the hash of the newest entry about each, or nothing
    problems: list[tuple[str, str]] = field(default_factory=list)       # (the item's ID, "role" or "", why it can't be done)
    signer: tuple[str, str, str] = ("", "", "")      # ID, name and role
    plan: signing.SignPlan | None = None
    role: str = ""

    @property
    def stands_for(self) -> proofs.Said:
        """What a proof covers: the fields of exactly the entries that would be written."""
        return proofs.stands_for([{"action": "sign", "item": x.key, "fingerprint": x.fingerprint, "signer": self.signer[0], "signer_role": self.signer[2],
                                   **({"batch_id": "", "batch_exception": x.ticked} if self.together else {})} for x in self.items])

    def same_as(self, other: "Checked") -> bool:
        return (self.ids, self.ticked, self.together, self.items, self.newest, self.signer, self.problems) == \
            (other.ids, other.ticked, other.together, other.items, other.newest, other.signer, other.problems)


# What can be different about one of them: the words around its name, the same after its name in a list, and what its old wording is called
DRAFT, MODEL, BASIS, SIGNED, WITHDRAWN, CANT = "draft", "model", "basis", "signed", "withdrawn", "can't"
DIFFERENT = {
    DRAFT: ("The draft for ", " changed", "its draft changed", "It said before"),
    MODEL: ("The model's own text for ", " changed", "the model's own text changed", "In the model before"),
    BASIS: ("The draft for ", ", or what it is based on, changed", "its draft, or what it is based on, changed", ""),
    SIGNED: ("", " was signed", "it was signed", ""),
    WITHDRAWN: ("The signature on ", " was withdrawn", "its signature was withdrawn", ""),
    CANT: ("", " can't be signed any more", "it can't be signed any more", ""),
}


@dataclass(frozen=True)
class Different:
    """One description that isn't as this person saw it. line: as they saw it."""
    line: Line
    what: str                                        # one of DIFFERENT
    why: str = ""                                    # only with CANT
    old: str = ""                                    # the wording they saw, where that is what changed


class Changed(RuntimeError):
    """Something isn't as it was shown, so nothing was written. now: the same list, checked again. items: which ones are different, and how.
    rest: what is different and isn't about one of them."""

    def __init__(self, now: Checked, items: Sequence[Different] = (), rest: Sequence[str] = ()):
        super().__init__("something changed since it was shown")
        self.now, self.items, self.rest = now, tuple(items), tuple(rest)


# ---------------------------------------------------------------- where, who and what

def signs_here(project: Project) -> bool:
    """A practice copy that this process made, and where people sign in to it, a request of somebody who did."""
    return practice.made_here(project) and (web_identity.asked() or not practice.has_people(project))


def why_not_here(project: Project, model_key: str) -> str:
    """Why nothing about this model can be changed or signed on a screen, or nothing."""
    if not signs_here(project):
        return READS_ONLY
    return "" if model_key == practice_model.KEY else OTHER_MODEL


def why_not_model(state: screens.State, which: str) -> str:
    """The same for the model of one item. Raises Gone."""
    return why_not_here(state.project, screens.find(state, which)[1].key)


def signed_here(state: screens.State, model: str) -> bool:
    """model: its ID. Whether its descriptions can be signed on a screen of this project at all."""
    return any(screens.model_id(r.key) == model and not why_not_here(state.project, r.key) for r in state.runs)


def model_of(seen: "Checked") -> str:
    """The ID of the model that a list is about. All of it is in one: the limit allows no other."""
    return screens.model_id(practice_model.KEY)


def _about(project: Project, state: screens.State, which: str) -> str:
    """The item behind an ID. Raises NotSeen for one that isn't there, or that this person may not see, and NotHere for one outside the limit."""
    try:
        key, run, _ = screens.find(state, which)
    except screens.Gone:
        raise NotSeen() from None
    if why := why_not_here(project, run.key):
        raise NotHere(why)
    return key


def roles(project: Project, together: bool) -> list[str]:
    """The roles of whoever is asking that sign one description, or several at once."""
    bulk = load_setting(project, "signing.bulk")
    return [r for r in roles_to_sign_in(project) if not together or bulk["enabled"] and r in bulk["roles"]]


@contextlib.contextmanager
def in_a_signing_role(project: Project) -> Iterator[bool]:
    """For what needs somebody who may sign, and records no role: whether they have one that does. With several, which one doesn't matter."""
    may = roles_to_sign_in(project)
    with web_identity.using(may[0] if may else ""):
        yield bool(may)


def cant(state: screens.State, run: md.ModelRun) -> str:
    """Why this person can't change a draft of this model, or nothing."""
    if why := why_not_here(state.project, run.key):
        return why
    if not roles_to_sign_in(state.project):
        return NO_ROLE
    return access.may_sign(state.who, access.Place((access.Model(run.key, run.name),), True))


def _plain(problem: str) -> str:
    """The core's words, without the commands that only a person at a terminal can use."""
    if problem.startswith("the owner is "):
        return OWNER_SIGNS
    if problem.startswith("it needs a closer look"):
        return TICK
    if problem.startswith("it is a best guess"):
        return GUESS
    if problem == "already signed":
        return SIGNED_ALREADY
    text = problem.split(" (scripts/")[0].split(": draft it first")[0]
    return text[:1].upper() + text[1:]


# ---------------------------------------------------------------- what would be signed

def check(project: Project, ids: Sequence[str], ticked: Collection[str] = (), *, together: bool, role: str = "", was: Iterable[tuple[str, str]] = ()) -> Checked:
    """ids: in the order they are shown. ticked: the ones whose own box was ticked. was: the drafts as the person's page showed them. Raises NotSeen, NotHere,
    SettingsError and LedgerDown."""
    state = screens.load(project)
    keys = [_about(project, state, which) for which in ids]
    may = roles(project, together) if web_identity.asked() else []
    use = role if role in may else may[0] if may else ""
    with web_identity.using(use):
        found = _check(project, state, ids, keys, ticked, together)
    found.role = use
    if role and role not in may:
        found.problems.append(("role", NOT_THAT_ROLE))
    elif not role and len(may) > 1:                  # never one of several by itself
        found.problems.append(("role", CHOOSE_ROLE))
    shown = dict(was)
    found.problems += [(x.id, NEW_DRAFT) for x in found.items if x.id in shown and shown[x.id] != x.mark]
    return found


def _check(project: Project, state: screens.State, ids: Sequence[str], keys: list[str], ticked: Collection[str], together: bool) -> Checked:
    by_key = dict(zip(keys, ids))
    plan = signing.plan_descriptions(project, keys, [k for k, which in by_key.items() if which in ticked], together=together)
    problems = [("", PICK)] if not keys else [("", TWICE)] if len(by_key) != len(keys) else []
    for run in {id(r): r for r in (state.models.items[k][0] for k in keys)}.values():
        if why := cant(state, run):
            problems.append(("", why))
    lines = [_line(state, c, by_key[c.item.id]) for c in plan.checks] if not problems else []
    found = Checked(tuple(ids), frozenset(ticked), together, lines, plan.ledger_head, tuple(_newest(project, k) for k in keys),
                    problems, _signer(plan.acting.signer if plan.acting else None), plan)
    if not problems and not plan.ok:
        found.problems = _problems(plan, by_key)
    found.problems += _as_expected(project)
    return found


def _line(state: screens.State, check: signing.ItemCheck, which: str) -> Line:
    _, target = state.models.items[check.item.id]
    said, saved = check.item.definition, check.pbi.saved
    return Line(check.item.id, which, target.item.name, target.table.name, target.kind, target.item.description or "", said["description"], said["basis"] == "best_guess",
                said["edited_by_person"], said["basis"] == md.WRITTEN, tuple(check.pbi.attention), check.exception, check.item.fingerprint, pbi_review.mark(saved))


def _problems(plan: signing.SignPlan, by_key: dict[str, str]) -> list[tuple[str, str]]:
    """Each beside the item it is about. A key is never in them."""
    out = []
    for p in plan.problems:
        key = next((k for k in by_key if p.startswith(f"{k}: ")), "")
        out.append((by_key.get(key, ""), _plain(p.removeprefix(f"{key}: ") if key else p)))
    for c in plan.checks:
        said = [_plain(p) for p in c.problems]
        out += [(by_key[c.item.id], p) for p in said if not (p == TICK and GUESS in said)] + [(by_key[c.item.id], f"Not checked: {n}") for n in c.not_checked]
    return list(dict.fromkeys(out))


@dataclass(frozen=True)
class Can:
    """What this person can do with one item here. Empty: nothing is against it."""
    change: str                                      # its draft: other words, or putting it aside
    sign: str
    mark: str                                        # of the draft, sent back with what they do
    roles: tuple[str, ...]                           # the ones to choose from, when they could sign in several


def can(state: screens.State, which: str) -> Can:
    """Raises Gone."""
    key, run, _ = screens.find(state, which)
    why, (how, check) = cant(state, run), screens.draft_of(state, key)
    may = roles_to_sign_in(state.project)
    with in_a_signing_role(state.project):
        who = acting(state.project).signer
    sign = why or (f"{OWNER_SIGNS}." if run.owner and (who is None or who.id != run.owner) else "") or ("It has no draft to sign." if check is None else "")
    if not sign and how == screens.WORK:
        sign = "This draft can't be signed yet. Its checks say why."
    return Can(why, sign, pbi_review.mark(check.saved) if check is not None and not why else "", tuple(may) if len(may) > 1 and not sign else ())


def still_there(project: Project, ids: Iterable[str]) -> bool:
    """Whether this person may still see every one of them."""
    state = screens.load(project)
    try:
        for which in ids:
            screens.find(state, which)
    except screens.Gone:
        return False
    return True


@dataclass
class Candidates:
    name: str
    ready: list[Line]                                # picked to begin with
    look: list[Line]                                 # only when ticked by name
    left_out: list[LeftOut]
    cant: str                                        # why this person signs none of them
    largest: int
    roles: list[str]


def candidates(project: Project, model: str) -> Candidates:
    """Every draft of one model that somebody could think of signing now. Raises Gone for a model that isn't there for them, and NotHere outside the limit."""
    state = screens.load(project)
    run = next((r for r in state.runs if screens.model_id(r.key) == model), None)
    if run is None:
        raise screens.Gone(screens.NO_MODEL)
    if why := why_not_here(project, run.key):
        raise NotHere(why)
    keys = [k for k in screens._keys(state, run) if not screens._hidden(*state.models.items[k])]
    how = {k: screens.draft_of(state, k)[0] for k in keys if screens.group_of(state, k) not in (screens.SIGNED, screens.WAITING)}
    drafted = [k for k, d in how.items() if d not in (screens.NONE, screens.REJECTED)]
    may = roles(project, True)
    out = Candidates(run.name.removesuffix(".SemanticModel"), [], [], [], cant(state, run), load_setting(project, "signing.bulk.max_items"), may)
    with web_identity.using(may[0] if may else ""):
        plan = signing.plan_descriptions(project, drafted, drafted, together=True)
    if not out.cant:
        out.cant = NO_ROLE if web_identity.asked() and not may else next((_plain(p) for p in plan.acting.problems), "") if plan.acting else ""
    if plan.acting and plan.acting.signer and run.owner != plan.acting.signer.id:
        out.cant = out.cant or OWNER_SIGNS + "."
    checks = {c.item.id: c for c in plan.checks}
    wrong = dict(_problems(plan, {k: k for k in drafted}))
    for key, draft in how.items():
        check, name = checks.get(key), state.models.items[key][1].item.name
        if check is not None and all(p.startswith("the owner is ") for p in check.problems) and not check.not_checked:
            (out.look if check.pbi.attention else out.ready).append(_line(state, check, screens.item_id(key)))
        elif draft == screens.REJECTED:
            out.left_out.append(LeftOut(screens.item_id(key), name, "its draft was rejected"))
        elif draft == screens.NONE:
            if screens.group_of(state, key) == screens.NEEDS:
                out.left_out.append(LeftOut(screens.item_id(key), name, "it has no draft"))
        else:
            out.left_out.append(LeftOut(screens.item_id(key), name, wrong.get(key, "it can't be signed yet")))
    return out


# ---------------------------------------------------------------- what is different since it was shown

def _what_changed(project: Project, seen: Checked, now: Checked) -> Changed:
    """Which item isn't as it was, and how. Only what this person was shown is ever named."""
    signed = {str(e.get("item")): e.get("action") for e in _since(project, seen.ledger_head)}
    there, wrong, items = {x.id: x for x in now.items}, {}, []
    for which, why in now.problems:
        wrong.setdefault(which, why)
    for x in seen.items:
        new = there.get(x.id)
        if x.key in signed:
            items.append(Different(x, WITHDRAWN if signed[x.key] == "revoke" else SIGNED))
        elif new is not None and new.after and new.after != x.after:
            items.append(Different(x, DRAFT, old=x.after))
        elif new is not None and new.now != x.now:
            items.append(Different(x, MODEL, old=x.now))
        elif x.id in wrong and (x.id, wrong[x.id]) not in seen.problems:
            items.append(Different(x, CANT, wrong[x.id]))
        elif new is not None and new != x:
            items.append(Different(x, BASIS))
    rest = ["The person or the role that signs is another one now."] if now.signer != seen.signer and now.items else []
    if not items and not rest:
        rest = [f"{why}." for which, why in now.problems if which in ("", "role")][:1] or ["Something changed since you opened this."]
    return Changed(now, items, rest)


def new_drafts(found: Checked) -> list[Different]:
    """The ones whose draft isn't the one on the person's page any more. What it said there, only that page knows."""
    return [Different(x, DRAFT) for x in found.items if (x.id, NEW_DRAFT) in found.problems]


# ---------------------------------------------------------------- what writes

def still(project: Project, seen: Checked) -> Checked:
    """Raises Changed when anything isn't as it was shown, and NoTrail. Writes nothing."""
    try:
        now = check(project, seen.ids, seen.ticked, together=seen.together, role=seen.role)
    except NotSeen:                                      # one of them is gone. None is named: they may not see it any more
        now = Checked(seen.ids, seen.ticked, seen.together, [], seen.ledger_head, problems=[("", "One of them isn't there any more")], signer=seen.signer, role=seen.role)
        raise Changed(now, rest=["One of them isn't there any more."]) from None
    if now.problems == [("", NO_TRAIL)]:
        raise NoTrail()
    if now.problems or not now.same_as(seen):
        raise _what_changed(project, seen, now)
    return now


def sign(project: Project, seen: Checked, proof: proofs.Proof | None = None) -> list[dict]:
    """The new ledger entries, one for each, in the order shown: all of them or none. Raises Changed and NotWritten: nothing is written then. LedgerUnsure: look."""
    if not signs_here(project) or any(not x.key.startswith(f"pbi:{practice_model.KEY}:") for x in seen.items):
        raise NotHere("nothing of this can be signed on a screen here")

    def again() -> signing.SignPlan:
        return still(project, seen).plan
    try:
        now = still(project, seen)
        with web_identity.using(seen.role):              # the role that was picked, for the last look at who is signing
            return signing.commit(now.plan, proof, again)
    except LedgerBusy:
        raise NotWritten(True) from None
    except LedgerUnsure:                                 # not NotWritten: it may be. Whoever asked has to look
        raise
    except LedgerDown:
        raise NotWritten(False, down=True) from None
    except NoTrail:
        raise NotWritten(False, trail=True) from None
    except ClocksDiffer:
        raise NotWritten(False, clock=True) from None
    except ledger.LedgerError as e:
        try:
            now = still(project, seen)
        except NoTrail:
            raise NotWritten(False, trail=True) from None
        if isinstance(e, ledger.LedgerConflict):
            raise _what_changed(project, seen, now) from None
        raise NotWritten(False) from None


def was_written(project: Project, seen: Checked) -> bool:
    """Whether exactly this was signed after it was shown, by the same person. Raises LedgerDown or LedgerBusy when that can't be known now."""
    from .ledger_store import settled
    settled(project)
    new = [(e.get("item"), e.get("fingerprint")) for e in _since(project, seen.ledger_head) if e.get("action") == "sign" and e.get("signer") == seen.signer[0]]
    return bool(seen.items) and all((x.key, x.fingerprint) in new for x in seen.items)


def _change(project: Project, which: str, how: Callable[[str], object], *, new: bool = False) -> None:
    """One change of a draft, by somebody who may sign for its model. Raises DraftError in plain words, and DraftChanged when it is another draft by now.
    new: there is none yet, and the item needs a description."""
    state = screens.load(project)
    key = _about(project, state, which)
    if why := cant(state, state.models.items[key][0]):
        raise DraftError(why)
    if new and screens.group_of(state, key) != screens.NEEDS:
        raise DraftError("It has a description by now")
    if not new and screens.draft_of(state, key)[1] is None:
        raise DraftError("It has no draft now")
    with web_identity.using(next(iter(roles_to_sign_in(project)), "")):          # it isn't a signature: any role that signs will do
        how(key)


def edit(project: Project, which: str, text: str, was: str) -> None:
    _change(project, which, lambda key: pbi_review.edit(project, key, text, was))


def write(project: Project, which: str, text: str, was: str) -> None:
    _change(project, which, lambda key: pbi_review.write(project, key, text, was), new=True)


def keep(project: Project, which: str, text: str, was: str, by: dict) -> None:
    _change(project, which, lambda key: pbi_review.reword(project, key, text, was, by))


def reject(project: Project, which: str, reason: str, was: str) -> None:
    try:
        _change(project, which, lambda key: pbi_review.reject_powerbi_draft(project, key, reason, was=was))
    except DraftChanged:
        raise
    except DraftError as e:                              # its words are for a terminal
        raise DraftError("That seems to name a person. Say why without naming anyone" if "a person inside it" in str(e) else "Say why it isn't right" if "Give a reason" in str(e)
                         else str(e)) from None


__all__ = ["Can", "Candidates", "Changed", "Checked", "DraftChanged", "DraftError", "LeftOut", "Line", "NotHere", "NotSeen", "NotWritten", "can", "candidates", "check", "edit", "keep", "model_of", "reject", "sign",
           "still", "still_there", "was_written", "why_not_model", "write"]
