"""Who may ask AI about a description in the practice copy, and about which ones (docs/plans/demo_screens.md, question 1). A person's side: AI is asked by a program of its
own (ai_drafts.py), which gets only what these functions let through.

    off(project)                 why whoever is asking can't ask AI here, or nothing. Reads no model, so a page can ask it every second
    to_ask(state)                the items that AI may draft: no description, and no draft that somebody can use
    picked(state, ids)           the same for the ones somebody picked. An item that has one by now is left out
    draft_to_change(state, id, was)      the draft that somebody wants in other words, and the hash of its text
    earlier_left(project), earlier(project)      the drafts made earlier: how many could still be shown, and showing them

The limit is that of description_review.py: FEC Practice in a practice copy that this process made, by somebody who may sign for it. Reads, apart from earlier().
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from . import access, description_review as review, description_screens as screens, model_drafting as md, practice_model
from .drafts import DraftError
from .identity import roles_to_sign_in
from .pbi_review import DraftChanged, mark
from .project import Project

MODEL = practice_model.KEY
ONLY_AI = "A person wrote this, so there is nothing for AI to change"


@dataclass(frozen=True)
class Item:
    key: str                                             # never shown
    id: str
    name: str
    table: str
    kind: str


def off(project: Project) -> str:
    if why := review.why_not_here(project, practice_model.KEY):
        return why
    if not roles_to_sign_in(project):
        return f"{review.NO_ROLE}."
    return access.may_sign(access.asking(project), access.Place((access.Model(practice_model.KEY, practice_model.KEY_FOLDER),), True))


def _item(run: md.ModelRun, target: md.Target) -> Item:
    return Item(target.key, screens.item_id(target.key), target.item.name, target.table.name, target.kind)


def to_ask(state: screens.State) -> list[Item]:
    """In the model's order. Nothing when this person may not ask."""
    if off(state.project):
        return []
    return [_item(run, t) for key, (run, t) in state.models.items.items()
            if run.key == practice_model.KEY and key in screens._keys(state, run) and not screens._hidden(run, t) and screens.group_of(state, key) == screens.NEEDS
            and md.needs_draft(md.item_state(run.context, t.item), False)]


def picked(state: screens.State, ids: Collection[str]) -> list[Item]:
    """Raises NotSeen for one that isn't there or isn't theirs, NotHere outside the limit, and DraftError in words when there is nothing to ask for."""
    for which in ids:
        review._about(state.project, state, which)
    if why := off(state.project):
        raise DraftError(why)
    found = [x for x in to_ask(state) if x.id in ids]
    if not found:
        raise DraftError("None of these needs a draft now")
    return found


def draft_to_change(state: screens.State, which: str, was: str) -> tuple[Item, str]:
    """was: the mark of the draft as their page shows it. Raises like picked(), and DraftChanged."""
    key = review._about(state.project, state, which)
    run, target = state.models.items[key]
    if why := review.cant(state, run):
        raise DraftError(why)
    check = screens.draft_of(state, key)[1]
    if check is None or check.saved is None:
        raise DraftError("It has no draft now")
    if mark(check.saved) != was:
        raise DraftChanged("it changed since it was read")
    if check.saved.get("basis") == md.WRITTEN:
        raise DraftError(ONLY_AI)
    return _item(run, target), md._sha(md._one_line(str(check.saved.get("description") or "")))


def earlier_left(project: Project) -> int:
    return 0 if off(project) else practice_model.earlier_left(project)


def earlier(project: Project) -> int:
    """How many were saved, each marked as made earlier."""
    if why := off(project):
        raise DraftError(why)
    return practice_model.made_earlier(project)


__all__ = ["DraftChanged", "DraftError", "Item", "draft_to_change", "earlier", "earlier_left", "off", "picked", "to_ask"]
