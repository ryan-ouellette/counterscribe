"""Signed descriptions, from the ledger into the model file, on a screen (docs/plans/demo_screens.md, questions 6, 7 and 9). A person's side: no AI may load it.

    to_publish(project, again)     what would be written: every text now and after, what is left out and why, and what stops it now. Writes nothing
    write(project, seen)           writes exactly what was shown, or nothing
    to_put_back(project)           the same for undoing the last publish: what each text goes back to. Writes nothing
    put_back(project, seen)        puts the files back as they were, byte for byte, or does nothing. No signature changes
    was_done(project, seen)        look in the files, for whoever never heard the answer

THE LIMIT. Only the model FEC Practice, in its own folder, in a practice copy that this process made (_not_there). That is asked when it is shown, again when it is
written, and once more right before each file is replaced. Only its owner, in a role that signs, who may sign for it (why_not). The writer itself is the one
apply_model.py uses (model_writeback.py), and it writes only text that somebody signed and that still holds. Here it is stricter: when anything isn't as it was
shown, nothing at all is written.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from . import access, description_review, description_screens as screens, ledger, model_writeback, practice, practice_model
from .identity import acting
from .lineage_review import NotHere, NotSeen
from .model_drafting import ModelRun
from .model_files import is_link
from .model_write_log import last_written, read_log
from .model_writeback import WRITTEN, Kept, Plan, Reason, WritebackError
from .pbi_items import text_sha
from .project import DEFAULT_ROOT, Project

READS_ONLY = "Publishing is only shown on this screen. In this project, the owner of a model writes what is signed with apply_model.py."
NO_ROLE = "None of your roles can publish descriptions."
NOT_OWNER = "Only the owner of this model publishes its descriptions."
NO_MODEL = "There is no model here that you can publish to."
# why it can't be done now, by the writer's own codes. Any other code is NOT_NOW, with the writer's words folded away
STOPS = {
    "desktop_running": "Power BI Desktop is running. Close it, then press Check again.",
    "desktop_unknown": "This computer couldn't say whether Power BI Desktop is running. Make sure that it is closed, then press Check again.",
    "off": "Writing to models is switched off in the settings (model_writeback.enabled).",
    "ledger_changed": "Nothing was published. Somebody signed or withdrew something since you looked.",
    "file_changed": "Nothing was published. The model changed since you looked.",
}
NOTHING_PUBLISHED, NOTHING_BACK = "Nothing was published.", "Nothing was put back."
NOT_NOW = "The model can't be written to now."
LEFT_OUT = {
    "edited": "Changed since it was signed. Sign it again.",
    "changed": "The model holds other words, and nobody signed them here. They are left alone.",
    "older_rubric": "Signed under older rules. Sign it again.",
    "fails_rules": "Its text doesn't pass today's checks. Change it, then sign it again.",
    "not_checked": "Its signature couldn't be checked.",
    "file": "Its file can't be written to.",
}
TAKEN_OUT = "taken_out"                                  # written once, and not in the model any more: only when asked for
PUT_BACK_ALREADY = "This was put back already. Nothing was changed."
CHANGED_SINCE = "Somebody changed the model file since it was published, so it can't be put back from here. Nothing was changed."
DAMAGED = "The saved copy of the model can't be read, so it can't be put back from here."
NOTHING_TO_PUT_BACK = "Nothing was published from here that can be put back."


@dataclass(frozen=True)
class Line:
    """One description: what the model says, and what it would say."""
    key: str                                             # never shown
    id: str
    name: str
    table: str
    kind: str
    model: str
    now: str
    after: str


@dataclass(frozen=True)
class LeftOut:
    id: str                                              # empty when it can't be opened
    name: str
    why: str


@dataclass(frozen=True)
class Last:
    """The last publish that stands."""
    at: str
    count: int
    why_not: str                                         # why it can't be put back, or nothing


@dataclass
class Look:
    model: str = ""
    lines: list[Line] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)
    cant: str = ""                                       # why this person can't do it at all
    stop: str = ""                                       # what is in the way now, for anybody
    details: str = ""
    taken_out: int = 0                                   # how many were published before and taken out since: they wait until they are asked for
    last: Last | None = None
    waiting: int = 0                                     # signed and not in a model yet, for the menu
    plan: Plan | None = None                             # only when it can be written

    @property
    def signer(self) -> str:
        return self.plan.run_by if self.plan else ""


class NotDone(RuntimeError):
    """Nothing was written. code: one of the writer's, or "already"."""

    def __init__(self, code: str, words: str, details: str = ""):
        super().__init__(words)
        self.code, self.words, self.details = code, words, details


@dataclass(frozen=True)
class Done:
    count: int                                           # descriptions written
    of: int
    holds: bool                                          # read back from the files: each one says what was shown


# ---------------------------------------------------------------- where, and who

def _not_there(project: Project, folder: Path | None) -> Reason | None:
    """Whether this is anything but FEC Practice's own folder in a practice copy of this process. No part of the way may be a link, so nothing leads out of the copy."""
    root = project.root.resolve()
    here = root / practice_model.FOLDER
    way = [root.joinpath(*PurePosixPath(practice_model.FOLDER).parts[:n]) for n in (1, 2)]
    if practice.made_here(project) and root != DEFAULT_ROOT.resolve() and folder is not None and folder.resolve() == here == here.resolve() and not any(is_link(p) for p in way):
        return None
    return Reason("not_there", "only the model inside a practice copy can be written to from a screen")


def _run(state: screens.State) -> ModelRun | None:
    return next((r for r in state.runs if r.key == practice_model.KEY), None)


def why_not(state: screens.State, run: ModelRun) -> str:
    """Why this person can't publish to this model at all, or nothing."""
    project = state.project
    if not description_review.signs_here(project) or run.key != practice_model.KEY:
        return READS_ONLY
    with description_review.in_a_signing_role(project) as has_one:
        who = acting(project)
    if not has_one or who.signer is None:
        return NO_ROLE
    if why := access.may_sign(state.who, access.Place((access.Model(run.key, run.name),), True)):
        return why
    return "" if run.owner == who.signer.id else NOT_OWNER


def _line(state: screens.State, key: str, now: str | None, after: str | None) -> Line:
    run, target = state.models.items[key]
    return Line(key, screens.item_id(key), target.item.name, target.table.name, target.kind, _name(run), now or "", after or "")


def _name(run: ModelRun) -> str:
    return run.name.removesuffix(".SemanticModel")


def _waits(state: screens.State, again: bool) -> list[str]:
    """Signed, not in the model yet, and this person may see it. What was published once and taken out since waits only when somebody asks for it again, as for the writer."""
    log = [] if again else read_log(state.project)[0]
    return [k for r in state.runs for k in screens._keys(state, r) if screens.group_of(state, k) == screens.WAITING and not screens._hidden(*state.models.items[k])
            and not last_written(log, k, text_sha(state.statuses[k].definition["description"]))]


def waiting(state: screens.State, again: bool = False) -> int:
    """How many are on the list, for the menu."""
    return len(_waits(state, again))


def _only_shown(state: screens.State, again: bool) -> list[Line]:
    """For whoever can't publish: what waits, from the signatures alone."""
    return [_line(state, k, state.models.items[k][1].item.description, state.statuses[k].definition["description"]) for k in _waits(state, again)]


# ---------------------------------------------------------------- what would be written

def _ready(project: Project) -> tuple[screens.State, ModelRun]:
    """Raises NotSeen and NotHere. For the calls that write."""
    state = screens.load(project)
    run = _run(state)
    if run is None:
        raise NotSeen()
    if why := why_not(state, run):
        raise NotHere(why)
    return state, run


def _stopped(look: Look, plan: Plan) -> bool:
    plan.refuses = lambda folder: _not_there(plan.project, folder)
    stops = [*plan.stops, *filter(None, [plan.refuses(plan.folder)])]
    if not stops and any(e.links or e.ending_changes for e in plan.edits):
        stops = [Reason("not_only_texts", "something other than a description would change")]
    if stops:
        look.stop, look.details = _words(stops)
    return bool(stops)


def _words(stops: list[Reason] | tuple[Reason, ...]) -> tuple[str, str]:
    known = next((STOPS[r.code] for r in stops if r.code in STOPS), "")
    return (known, "") if known else (NOT_NOW, "; ".join(r.text for r in stops))


def to_publish(project: Project, again: bool = False) -> Look:
    """again: with the ones that were published before and taken out since. Raises SettingsError and LedgerDown."""
    state = screens.load(project)
    practised = practice.made_here(project)
    run = _run(state) if practised else next(iter(state.runs), None)
    if run is None:
        return Look(cant=state.said["no_models"] or NO_MODEL)
    look = Look(_name(run), cant=why_not(state, run), waiting=waiting(state, again))
    if look.cant:
        look.lines = _only_shown(state, again)
        return look
    with description_review.in_a_signing_role(project):
        try:
            plan = model_writeback.plan_write(project, run.key)
            out = [o.item for o in plan.left_out if o.code == TAKEN_OUT]
            if again and out:
                plan = model_writeback.plan_write(project, run.key, include=tuple(out))
        except WritebackError as e:
            look.stop, look.details = NOT_NOW, str(e)
            return look
        look.last = _last(project)
    _stopped(look, plan)
    look.taken_out = 0 if again else len(out)
    look.lines = [_line(state, e.key, e.old_body, e.new_body) for e in _in_order(state, run, plan)] or (_only_shown(state, again) if look.stop else [])
    look.left_out = [LeftOut(screens.item_id(o.item) if o.item in state.models.items else "", state.models.items[o.item][1].item.name if o.item in state.models.items
                             else screens.NOT_SHOWN, LEFT_OUT[o.code]) for o in plan.left_out if o.code in LEFT_OUT]
    look.plan = plan if not look.stop and plan.count else None
    return look


def _in_order(state: screens.State, run: ModelRun, plan: Plan) -> list:
    """As the list of descriptions has them."""
    place = {k: n for n, k in enumerate(screens._keys(state, run))}
    return sorted(plan.edits, key=lambda e: place.get(e.key, len(place)))


# ---------------------------------------------------------------- what can be put back

def _stands(project: Project) -> Kept | None:
    """The last publish that wasn't put back. Raises WritebackError."""
    kept = model_writeback.history(project, practice_model.KEY)
    undone = {k.undoes for k in kept}
    return next((k for k in reversed(kept) if k.made_for == WRITTEN and k.backup_id not in undone), None)


def _last(project: Project) -> Last | None:
    try:
        found = _stands(project)
    except WritebackError:
        return Last("", 0, DAMAGED)
    return found and Last(found.at, found.count, "" if _as_published(project, found) else CHANGED_SINCE)


def _held(project: Project, file: str) -> bytes | None:
    try:
        return model_writeback.read_model_bytes(project.root / practice_model.FOLDER, file, 1 << 30)
    except (OSError, model_writeback.ModelFileRefused):
        return None


def _as_published(project: Project, kept: Kept) -> bool:
    """Whether every file holds what was published, apart from one that the publish never got to."""
    held = {file: _held(project, file) for file in kept.files}
    return all(held[f] is not None and (held[f] == before or model_writeback._sha(held[f]) == after) for f, (before, after) in kept.files.items())


def to_put_back(project: Project) -> Look:
    """Raises NotSeen, NotHere, SettingsError and LedgerDown."""
    state, run = _ready(project)
    look = Look(_name(run), last=_last(project), waiting=waiting(state))
    if look.last is None or look.last.why_not:
        look.stop = look.last.why_not if look.last else NOTHING_TO_PUT_BACK
        return look
    kept = _stands(project)
    with description_review.in_a_signing_role(project):
        try:
            plan = model_writeback.plan_undo(project, kept.backup_id)
        except WritebackError as e:
            look.stop, look.details = NOT_NOW, str(e)
            return look
    if _stopped(look, plan):
        return look
    written = {f for f, (before, _) in kept.files.items() if _held(project, f) != before}
    if {f.file for f in plan.files} != written or any(f.after != kept.files[f.file][0] for f in plan.files):
        look.stop = CHANGED_SINCE                        # it would come out as anything but the very file that was there
        return look
    look.lines = [_line(state, e.key, e.old_body, e.new_body) for e in _in_order(state, run, plan)]
    look.plan = plan
    return look


# ---------------------------------------------------------------- what writes

def write(project: Project, seen: Look) -> Done:
    """All of what was shown, or NotDone. Done.count is smaller than Done.of only when a file couldn't be replaced after another one was."""
    _ready(project)
    with description_review.in_a_signing_role(project):
        try:
            return _done(project, seen, model_writeback.write_plan(_may(seen), seen.plan.count, whole=True))
        except WritebackError as e:
            raise _not_done(e) from None


def put_back(project: Project, seen: Look) -> Done:
    """The same the other way. What was put back already, or changed since, is left alone."""
    _ready(project)
    with description_review.in_a_signing_role(project):
        try:
            if seen.plan.undoes in {k.undoes for k in model_writeback.history(project, practice_model.KEY)}:
                raise NotDone("already", PUT_BACK_ALREADY)
            found = _done(project, seen, model_writeback.write_plan(_may(seen), seen.plan.count, whole=True))
        except WritebackError as e:
            raise _not_done(e, CHANGED_SINCE) from None
    return found


def _may(seen: Look) -> Plan:
    if seen.plan is None or _not_there(seen.plan.project, seen.plan.folder):
        raise NotHere(READS_ONLY)
    return seen.plan


def _not_done(e: WritebackError, changed: str = "") -> NotDone:
    code = next((r.code for r in e.reasons if r.code in STOPS), e.reasons[0].code if e.reasons else "")
    words, details = _words(e.reasons)
    return NotDone(code, changed if changed and code == "file_changed" else words.replace(NOTHING_PUBLISHED, NOTHING_BACK) if changed else words, details or ("" if e.reasons else str(e)))


def _done(project: Project, seen: Look, found: model_writeback.Outcome) -> Done:
    if not found.written:
        code = found.refused_files[0][1].code if found.refused_files else ""
        raise NotDone(code, STOPS.get(code, "The model file is in use by another program, so nothing was written. Close that program, then look again."))
    return Done(found.count, seen.plan.count, not found.notes and found.count == seen.plan.count and was_done(project, seen) == "done")


def was_done(project: Project, seen: Look) -> str:
    """done, not done, or not known: what each file holds now, compared with what was shown."""
    held = [(_held(project, f.file), f) for f in seen.plan.files]
    return "done" if all(h == f.after for h, f in held) else "not done" if all(h == f.before for h, f in held) else "not known"
