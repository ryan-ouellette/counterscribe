"""What the Descriptions screens of the web app show, as plain data (docs/plans/demo_screens.md, section 5). No HTML, no color, no web library.

    load(project)               the Power BI models this person may see, with the sign-off status of every item. The one way to what is below
    listing(state, ...)         the models to pick from, each with its counts, and the items of one: what has no good description
    item(state, id)             one item: what the model says now, the draft, what it is based on, what was sent, its checks, and what was signed
    every_id(project)           the ID of every item and model there is, for whoever asked for one they may not see

Who may see a model is for access.py to say, before anything is counted or named. What somebody may not see looks the same as what doesn't exist.

An ID is a short hash, so an address never holds a name. Nobody is named: a signature is shown with its role and day. A text with a person inside it isn't shown.
Formulas aren't shown either. Every text goes through lineage_screens.plain, and none is markup.

A person's side of Counterscribe: it reads the ledger, so no script that reaches AI may load it. It changes nothing.
"""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from . import access, ai_drafts, ledger, model_drafting as md, pbi_items as pi, pbi_review
from .lineage_screens import Exact, Gone, _listed, plain, short_id
from .lineage_view import plural
from .pbip_model import Table
from .practice_model import EARLIER, KEY as PRACTICE
from .project import Project

NO_ITEM = "This item isn't in a model any more, or you don't have access to it."           # the same for both, so nobody can tell which
NO_MODEL = "That model isn't here any more."
NOT_SHOWN = "(not shown: a person is inside it)"
MOST = 200

# the group an item is in: exactly one, so the counts add up
NEEDS, UNSIGNED, WAITING, SIGNED, LOOK = "needs", "unsigned", "waiting", "signed", "look"
GROUPS = {NEEDS: "Needs a description", UNSIGNED: "Has one, nobody signed it here", WAITING: "Signed, not in the model yet", SIGNED: "Signed and in the model",
          LOOK: "Needs a look"}
ALL, DRAFTED = "all", "drafted"
SHOWS = (NEEDS, DRAFTED, UNSIGNED, WAITING, SIGNED, LOOK, ALL)
KINDS = ("table", "column", "measure")
WHY_LOOK = {ledger.EDITED: "It was signed, and the item changed since", pi.CHANGED_IN_MODEL: "It was signed, and the model says something else now",
            pi.NOT_CHECKED: "It couldn't be checked"}

# how a draft stands
NONE, READY, GUESS, WRITTEN, WORK, REJECTED = "none", "ready", "guess", "written", "work", "rejected"
DRAFTS = {NONE: "No draft", READY: "Draft ready", GUESS: "Best guess", WRITTEN: "Written by a person", WORK: "Draft can't be signed yet", REJECTED: "Draft rejected"}

TYPES = {"string": "Text", "int64": "Whole number", "double": "Number", "decimal": "Number", "dateTime": "Date", "boolean": "Yes or no"}       # as somebody who never saw Power BI reads them
SOURCES = {"dbt": ("dbt", "description in dbt", "descriptions in dbt"), "ref": ("Reference document", "passage from the reference documents", "passages from the reference documents"),
           "pbi": ("Another item in this model", "description from this model", "descriptions from this model"),
           "catalog": ("Catalog", "definition from the catalog", "definitions from the catalog")}
NEVER_SENT = "Never sent: data, queries, connections or people."
CITED_NOTHING = "Nothing that was sent says what this holds. Read it with care."
PASSED = ["Long enough, and not just the name again", "No figure that isn't in its source", "No person in it"]
SAME_SOURCES = "Its sources still say the same"
NO_FIGURE_RULE = 1                                       # which of PASSED is only for a text of an AI
NO_SOURCE = "A person wrote this, without AI. It cites no source."


@dataclass
class State:
    project: Project
    who: access.Asking
    models: pi.Models
    runs: list[md.ModelRun]                              # only the ones this person may see
    statuses: dict[str, pi.PbiStatus]                    # of the items in those
    gone: int = 0                                        # signed, and in no model any more. Only for who sees everything: it could be about a model they may not see
    rejected: dict[str, dict] = field(default_factory=dict)        # item -> the draft log's line, when its newest draft was rejected
    drafted: dict[tuple[str, str], dict] = field(default_factory=dict)       # (item, when) -> the line the AI's own text and sources are in

    @property
    def said(self) -> dict[str, str]:
        """What every screen says about what is left out. Never how much."""
        return {"only_yours": "" if self.who.everything else access.ONLY_YOURS, "no_models": "" if self.who.everything or self.runs else access.NO_MODELS}


def _may_see(who: access.Asking, run: md.ModelRun) -> bool:
    return access.may_see(who, access.Model(run.key, run.name))


def load(project: Project) -> State:
    """Raises SettingsError on a broken setting, and LedgerDown. Worked out at every request: nothing old is ever shown as if it were current."""
    who, models = access.asking(project), pi.load(project)
    runs = [r for r in models.runs if _may_see(who, r)]
    mine = pi.Models(runs, models.problem if who.everything else None, {k: (r, t) for k, (r, t) in models.items.items() if any(r is run for run in runs)})
    found = pi.statuses(project, mine)
    there = {k: s for k, s in found.items() if k in mine.items}
    signed = [k for k, s in found.items() if k not in there and s.entry and s.entry.get("action") == "sign"]
    state = State(project, who, mine, runs, there, len(signed) if who.everything else 0)
    _read_log(state)
    return state


def _read_log(state: State) -> None:
    path = state.project.draft_log
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else ():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        key = entry.get("item") if isinstance(entry, dict) else None
        if key not in state.models.items:
            continue
        if entry.get("event") == "drafted":
            state.rejected.pop(key, None)
            state.drafted[key, str(entry.get("at"))] = entry
        elif entry.get("event") == "rejected":
            state.rejected[key] = entry


def model_id(key: str) -> str:
    return short_id("descriptions", key)


def item_id(key: str) -> str:
    return short_id("description", key)


def every_id(project: Project) -> frozenset[str]:
    models = pi.load(project)
    return frozenset([*(model_id(r.key) for r in models.runs), *(item_id(k) for k in models.items)])


# ---------------------------------------------------------------- the list

def group_of(state: State, key: str) -> str:
    run, target = state.models.items[key]
    status = state.statuses[key].status
    if status in (ledger.SIGNED, ledger.OLDER_RUBRIC):
        return SIGNED
    if status == pi.NOT_IN_MODEL:
        return WAITING
    if status in (ledger.EDITED, pi.CHANGED_IN_MODEL, pi.NOT_CHECKED):
        return LOOK
    return UNSIGNED if target.item.description else NEEDS


def draft_of(state: State, key: str) -> tuple[str, pi.DraftCheck | None]:
    run, target = state.models.items[key]
    if run.context is None or not md.draft_path(state.project, run.key, key).exists() or _used(state, key):
        return (REJECTED if key in state.rejected else NONE), None
    check = pi.check_draft(run.context, target)
    if not check.ok or check.cant_sign:
        return WORK, check
    return {"best_guess": GUESS, md.WRITTEN: WRITTEN}.get(check.saved["basis"], READY), check


def made_earlier(state: State, key: str) -> dict[str, str] | None:
    """Which AI made this draft earlier, and when, or None. From the log's own line as well as the file: a draft of today never says so, and one of then always does."""
    path = md.draft_path(state.project, state.models.items[key][0].key, key)
    saved = md.load_saved(path) if path.exists() else None
    if saved is None or not (saved.get(EARLIER) or state.drafted.get((key, str(saved.get("drafted_at"))), {}).get(EARLIER)):
        return None
    return {"by": ai_drafts.name_of(str(saved.get("drafted_by"))), "when": moment(saved.get("drafted_at"))}


def _used(state: State, key: str) -> bool:
    """Whether the saved draft is the text that was signed, or one from before. It stays on disk, and is nothing to review any more."""
    group = group_of(state, key)
    if group != WAITING:
        return group == SIGNED
    saved = md.load_saved(md.draft_path(state.project, state.models.items[key][0].key, key))
    return saved is not None and md._one_line(str(saved.get("description") or "")) == (state.statuses[key].definition or {}).get("description")


def _keys(state: State, run: md.ModelRun) -> list[str]:
    return [k for k, (r, _) in state.models.items.items() if r is run and pi.listed(state.models, state.statuses[k])]


def _hidden(run: md.ModelRun, target: md.Target) -> bool:
    return pi.person_inside(run.context, target)


def _row(state: State, key: str) -> dict[str, Any]:
    run, target = state.models.items[key]
    group, hidden = group_of(state, key), _hidden(run, target)
    draft = NONE if hidden else draft_of(state, key)[0]
    return {"id": "" if hidden else item_id(key), "name": NOT_SHOWN if hidden else target.item.name, "table": "" if hidden else target.table.name, "kind": target.kind,
            "group": group, "said": GROUPS[group], "why": WHY_LOOK.get(state.statuses[key].status, ""), "draft": draft, "draft_said": DRAFTS[draft] if group not in (WAITING, SIGNED) else "",
            "earlier": made_earlier(state, key) if draft in DRAFTED_AS else None}


DRAFTED_AS = (READY, GUESS, WRITTEN, WORK)                # something to review


def _fits(row: dict[str, Any], show: str, kind: str, words: list[str]) -> bool:
    text = " ".join(str(row[f]) for f in ("name", "table", "kind", "said", "draft_said")).casefold()
    return (show == ALL or (row["draft"] in DRAFTED_AS if show == DRAFTED else row["group"] == show)) and kind in (ALL, row["kind"]) and all(w in text for w in words)


def listing(state: State, model: str = "", show: str = NEEDS, kind: str = ALL, text: str = "", start: int = 0, most: int = MOST) -> dict[str, Any]:
    """model: one of the IDs; empty for the one with the most drafts to review, or else the most that is signed, or else the one to practice on. Raises Gone."""
    rows = {run.key: [_row(state, k) for k in _keys(state, run)] if run.context else [] for run in state.runs}
    models = [{"id": model_id(r.key), "name": r.name.removesuffix(".SemanticModel"), "total": len(rows[r.key]), "unread": r.refused or "",
               "counts": [{"group": g, "said": said, "items": n} for g, said in GROUPS.items()
                          if (n := Counter(row["group"] for row in rows[r.key])[g]) or g in (NEEDS, UNSIGNED, SIGNED)]} for r in state.runs]
    if show not in SHOWS or kind not in (ALL, *KINDS):
        raise Gone(NO_MODEL)
    if not model:
        first = {k: (sum(r["draft"] in DRAFTED_AS for r in found), sum(r["group"] == SIGNED for r in found), k == PRACTICE) for k, found in rows.items()}
        chosen = max(state.runs, key=lambda r: first[r.key], default=None)
    else:
        chosen = next((r for r in state.runs if model_id(r.key) == model), None)
        if chosen is None:
            raise Gone(NO_MODEL)
    words = text.casefold().split()
    shown = [row for row in rows[chosen.key] if _fits(row, show, kind, words)] if chosen else []
    return plain({**_listed(shown, start, most), "models": models, "model": model_id(chosen.key) if chosen else "", "problem": state.models.problem or "", "gone": state.gone, "made_earlier": [r["earlier"] for r in rows[chosen.key] if r["earlier"]] if chosen else [], "shows": list(SHOWS),
                  "read_at": Exact(dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")), **state.said})


# ---------------------------------------------------------------- one item

def find(state: State, which: str) -> tuple[str, md.ModelRun, md.Target]:
    for key, (run, target) in state.models.items.items():
        if item_id(key) == which:
            if _hidden(run, target) or key not in _keys(state, run):
                break
            return key, run, target
    raise Gone(NO_ITEM)


def moment(at: Any) -> str:
    """A time in UTC, for the page to show in the time zone of the person looking (times.ts). One without a zone is this computer's: so the draft log writes them.
    Nothing when it can't be read."""
    try:
        found = dt.datetime.fromisoformat(str(at or ""))
    except ValueError:
        return Exact("")
    return Exact(found.astimezone(dt.timezone.utc).isoformat(timespec="seconds"))


def _source(eid: str) -> tuple[str, str]:
    """(what kind of source, its name) as a person reads it. A document's place already says which passage."""
    kind, _, name = eid.partition(":")
    if kind == "pbi":
        name = " / ".join(eid.split(":")[3:])
    if kind == "ref":
        name = ""
    return SOURCES.get(kind, ("Source",))[0], name.removeprefix("metric.")


def _sent(target: md.Target, offered: Iterable[str]) -> list[str]:
    """What the AI was given to go by, counted by kind. Only what the log holds."""
    count = Counter(e.partition(":")[0] for e in offered)
    own = "Its name and its table" if not isinstance(target.item, Table) else "Its name"
    return [own, *(f"{n} {SOURCES[k][1 if n == 1 else 2]}" for k, n in count.items() if k in SOURCES)]


def _what_was_sent(state: State, run: md.ModelRun, saved: dict) -> str:
    """Word for word, when it is kept and is still what the draft says it was. Nothing otherwise."""
    try:
        path = md.sent_path(state.project, run.key, str(saved.get("sent_sha256")))
        text = path.read_bytes().decode("utf-8")
    except (ValueError, OSError):
        return ""
    return NOT_SHOWN if run.context.patterns.found_in(text) else text if md._sha(text) == saved["sent_sha256"] else ""


def _draft(state: State, key: str, run: md.ModelRun, target: md.Target) -> dict[str, Any] | None:
    how, check = draft_of(state, key)
    if check is None:
        return None
    saved, patterns = check.saved, run.context.patterns
    if saved is None:
        return {"how": WORK, "unread": check.problems[0]}

    def shown(text: Any) -> str:
        return NOT_SHOWN if patterns.found_in(str(text)) else md._one_line(str(text))
    logged = state.drafted.get((key, str(saved.get("drafted_at"))), {})
    earlier = next((e for e in (saved.get(EARLIER), logged.get(EARLIER)) if isinstance(e, dict)), {"for_model": PRACTICE} if made_earlier(state, key) else {})
    text, guess, written = md._one_line(str(saved.get("description") or "")), saved.get("basis") == "best_guess", saved.get("basis") == md.WRITTEN
    edited = not written and saved.get("drafted_text_sha256") != md._sha(text)
    by_ai = saved.get(pbi_review.BY_AI) if isinstance(saved.get(pbi_review.BY_AI), dict) else {}
    held = saved.get("held_back")
    wrong = [*check.problems, *(f"Not checked: {n}" for n in check.not_checked), *([check.cant_sign] if check.cant_sign else [])]
    return {"how": how, "unread": "", "text": Exact(shown(text)), "guess": guess, "edited": edited, "first": Exact(shown(logged["description"])) if edited and logged.get("description") else "",
            "written": NO_SOURCE if written else "",
            "reworded": {"by": ai_drafts.name_of(str(by_ai.get("by"))), "when": moment(by_ai.get("at")), "from_person": [Exact(shown(w)) for w in by_ai.get("from_person") or []]} if by_ai else None,
            "by": "" if written else ai_drafts.name_of(str(saved.get("drafted_by"))), "ai": "" if written else str(saved.get("drafted_model")), "when": moment(saved.get("drafted_at")),
            "earlier": shown(earlier.get("for_model")) if earlier else "",
            "sources": [{"kind": _source(e["id"])[0], "name": shown(_source(e["id"])[1]), "where": shown(e.get("location") or ""), "text": Exact(shown(e["excerpt"])), "used_for": shown(e["used_for"])}
                        for e in pi._evidence_list(saved) or []],
            "nothing_cited": CITED_NOTHING if guess else "", "sent": [] if written else _sent(target, logged.get("evidence_released") or []),
            "sent_text": Exact(_what_was_sent(state, run, saved)), "never_sent": NEVER_SENT,
            "not_known": "What was held back isn't known for a draft made earlier." if earlier else "Nothing was held back." if held == 0 else f"Held back by the rules: {plural(held, 'piece')}."
            if isinstance(held, int) else "",
            "conflicts": [shown(c) for c in saved.get("conflicts") or []],
            "checks": [{"ok": False, "words": w} for w in wrong] or [{"ok": True, "words": w} for w in [*(p for n, p in enumerate(PASSED) if not (written and n == NO_FIGURE_RULE)), *([] if guess or written else [SAME_SOURCES])]],
            "warnings": check.warnings}


def _signed(state: State, key: str, patterns: Any) -> dict[str, Any] | None:
    s = state.statuses[key]
    if s.entry is None or s.entry.get("action") != "sign":
        return None
    text = (s.definition or {}).get("description")
    return {"text": Exact(NOT_SHOWN if patterns.found_in(text) else text) if text else "", "role": s.entry.get("signer_role") or "", "at": moment(s.entry["signed_at"]),
            "guess": (s.definition or {}).get("basis") == "best_guess", "written": (s.definition or {}).get("basis") == md.WRITTEN, "why": s.reason}


def item(state: State, which: str) -> dict[str, Any]:
    """Raises Gone when it isn't there, or isn't theirs to see."""
    key, run, target = find(state, which)
    this, patterns, group = target.item, run.context.patterns, group_of(state, key)
    facts = [("Holds", TYPES.get(getattr(this, "data_type", None) or "")), ("Folder", getattr(this, "display_folder", None))]
    todo = [k for k in _keys(state, run) if group_of(state, k) == NEEDS and not _hidden(*state.models.items[k])]
    at = todo.index(key) if key in todo else -1
    after = [k for k in [*todo[at + 1:], *todo[:max(at, 0)]] if k != key]
    draft = draft_of(state, key)[0]
    gone = state.rejected.get(key) if draft == REJECTED else None
    return plain({
        "id": which, "draft": draft, "draft_said": DRAFTS[draft], "name": this.name, "table": "" if isinstance(this, Table) else target.table.name, "kind": target.kind, "model": run.name.removesuffix(".SemanticModel"),
        "model_id": model_id(run.key), "group": group, "said": GROUPS[group], "why": WHY_LOOK.get(state.statuses[key].status, ""),
        "facts": [f"{label}: {value}" for label, value in facts if value and not patterns.found_in(str(value))] + (["A helper measure, not a business metric"] if target.supporting else []),
        "now": Exact(this.description or ""), "signed": _signed(state, key, patterns), "drafted": _draft(state, key, run, target),
        "rejected": {"when": moment(gone.get("at")), "reason": Exact(gone.get("reason") or "")} if gone else None,
        "place": f"{at + 1} of {plural(len(todo), 'item')} to describe" if at >= 0 else "", "next": item_id(after[0]) if after else "", **state.said})
