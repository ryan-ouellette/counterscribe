"""What each lineage screen of the web app shows, as plain data (docs/plans/web_app.md, section 2.2). No HTML, no color, no web library.

    models(view)                 the models to pick from, each with its counts: Coverage's first line
    tables(view, ...)            the tables of one model, filtered by status and text: Coverage's list
    a_map(view, id)              what a map can show, and one map: a model, a source, or something that uses a model
    a_table(view, id)            one table: its picture, why, what uses it, what to do and what was decided
    decisions(view, ...)         every signed decision, in groups, the ones to look at first
    sources(tables, note)        the tables to pick from for a link
    confirm(checked, ...)        a filled-in form: its problems, each beside its field, or what is about to be signed or withdrawn, now and after
    again(signed, ...)           a signed decision as a filled-in form, with the answers that no longer fit
    who(project)                 who is signing on this computer (name and role), or why nobody can: the top of every screen

Every answer is made from a lineage view (lineage_view.build), so a screen says what the lineage page and scan_lineage.py say. Lists have
items, total and next from the start, so paging later changes no screen. An ID is a short hash, so an address never holds a name.

The screens read nothing themselves: no file, no ledger, nothing from the AI side. Decisions reach them inside the view, already judged, and never
with who signed. What may be done about them comes from lineage_signing, as plain words, through whoever calls this (scripts/web_app/session.py).
Every text goes through lineage_scene.clean, and none is markup.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from . import web_identity
from .identity import acting, roles_to_sign_in
from .lineage_decision import (CANT_CHECK, ENDED, EXCEPTION, IN_USE, LINK, LOAD, NEEDS_REVIEW, NOT_NEEDED, WITHDRAWN, WORDS, Fact, Facts, about, day_words)
from .lineage_graph import NO_SOURCE, STATUSES
from .lineage_scene import Group, Icon, Line, Rect, Scene, Words, clean, columns, picture_scene
from .lineage_rules import SEE, decision_cards, in_settings
from .lineage_steps import beside, steps
from .lineage_view import Box, ModelView, Picture, TableView, View, plural, seen_words
from .product import NAME as PRODUCT
from .project import Project

if TYPE_CHECKING:                                        # a name for the reader only: nothing here loads what can sign
    from .lineage_review import Checked

ALL, ATTENTION, ACCEPTED = "all", "attention", "accepted"
FILTERS = (ALL, ATTENTION, *STATUSES, ACCEPTED)
MOST = 200                                               # tables in one answer; the rest is asked for with next
ACTIONS = {LINK: "Add the missing link", LOAD: "Explain how it's loaded", EXCEPTION: "Accept as an exception"}
CHANGES = {LINK: "Change the link", LOAD: "Change the explanation"}      # the same action, where one is signed and in use already
AGAIN = "Sign this {} again"                                 # the form's title after Sign again
DECIDE = "Choose what to do about this table, under Decide on this page."
CANT_ACCEPT = "This can't be accepted, because nobody can say what would be accepted."
FIRST_CHECK = " First make it possible to check: To do says how."
CAN_DO = " What you can do here: {}."
NO_STEP = f"There is no step for this one: {PRODUCT} has no way to read further here. It stays \"Couldn't check\", which never counts as passed."


class Gone(LookupError):
    """What was asked for isn't there (any more). The text says so, and never repeats what was asked."""

    def __init__(self, words: str = "That isn't here any more."):
        super().__init__(words)


class Exact(str):
    """A text shown as it is: a person's own words, or a date the browser works with."""


_DAY = r"\d{4}-(?:0[1-9]|1[0-2])-\d{2}"
# Only where a message says a date, so a name that holds one stays as it is. The last two are for a message cut into the lines of a picture
_SAID = re.compile(rf"(?:(?<![\w.-])(?P<word>after|as|before|export,|from|of|on|since|to|until) |(?<![\w.-])(?={_DAY} \d\d:\d\d UTC)|^(?={_DAY}\)))"
                   rf"(?P<day>{_DAY})(?![\w-])")


def with_days(text: str) -> str:
    """Every date a message says, as people read it: 26 Mar 2027. The commands and the ledger keep theirs."""
    return _SAID.sub(lambda m: f"{m['word']} {day_words(m['day'])}" if m["word"] else day_words(m["day"]), text)


def plain(value: Any) -> Any:
    """An answer with every text in it cleaned, and its dates as people read them."""
    if isinstance(value, str):
        return clean(value if isinstance(value, Exact) else with_days(value))
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    return [plain(v) for v in value] if isinstance(value, (list, tuple)) else value


def who(project: Project) -> dict[str, str]:
    """Asked again for every request, never kept: the identity source decides (countersign_core/identity.py)."""
    roles = roles_to_sign_in(project)
    if web_identity.asked() and len(roles) > 1:          # each form asks which one
        return {"name": web_identity.current().name, "role": " or ".join(roles), "problem": ""}
    found = acting(project)
    if found.ok:
        return {"name": found.signer.name, "role": found.signer.role, "problem": ""}
    return {"name": "", "role": "", "problem": "; ".join(found.problems) or "no signer was found"}


def short_id(*parts: object) -> str:
    return hashlib.sha256("\n".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12]


def table_id(scanned: bool, row: Any) -> str:
    return short_id("table", scanned, row.model_key, row.key or row.table)


NO_TABLE = "This table isn't in the model any more, or you don't have access to it."      # the same for both, so nobody can tell which


def model_id(m: ModelView) -> str:
    return short_id("model", m.scanned, m.tables[0].row.model_key if m.tables else m.name)


def place_id(key: str) -> str:
    """A place where a chain stops, or a table to pick for a link."""
    return short_id("place", key)


def every_id(view: View, signed: Iterable[Fact]) -> frozenset[str]:
    """The ID of every model, map, table and decision there is."""
    maps = [c["id"] for c in a_map(view)["choices"]]
    return frozenset([*maps, *(table_id(m.scanned, t.row) for m in view.models for t in m.tables), *(decision_id(f.item) for f in signed)])


def _listed(items: list, start: int, most: int) -> dict[str, Any]:
    end = start + most
    return {"items": items[start:end], "total": len(items), "next": end if end < len(items) else None}


def models(view: View) -> dict[str, Any]:
    """Model files and scanned models, each marked, because their tables are never counted together."""
    items = [{"id": model_id(m), "name": m.name, "scanned": m.scanned, "tables": len(m.tables), "attention": m.attention, "accepted": m.accepted,
              "by_owner": m.by_owner, "counts": [{"status": s, "tables": m.count(s)} for s in STATUSES]} for m in view.models]
    return plain({**_listed(items, 0, max(len(items), 1)), "scan": view.scan, "notes": list(view.notes)})


def stops_at(t: TableView) -> list[str]:
    """The last known place on each branch that ends badly. Never where a personal location is."""
    if t.row.personal:
        return ["A personal location"]
    found = [way[1][0] if len(way) > 1 else way[0][0] for way in t.branches if way[0][2] in ("broken", "unknown")]
    return list(dict.fromkeys(found))


def table(m: ModelView, t: TableView) -> dict[str, Any]:
    r = t.row
    bad = r.status != "passed"
    return {"id": table_id(m.scanned, r), "table": r.table, "status": r.lineage, "attention": bad,
            "stops_at": stops_at(t) if bad else [], "comes_from": "" if bad or r.lineage == NO_SOURCE else t.traced_to, "reason": t.detail, "owner": r.owner,
            "personal": r.personal, "decision": r.mark, "not_counted": [f"signed {WORDS[f.kind]}: {f.state}" for f in r.decisions if not f.counts]}


def _wanted(row: dict[str, Any], accepted: bool, status: str) -> bool:
    return status == ALL or (row["attention"] if status == ATTENTION else accepted if status == ACCEPTED else row["status"] == status)


def tables(view: View, model: str, status: str = ALL, text: str = "", start: int = 0, most: int = MOST) -> dict[str, Any]:
    """One model's tables. The text is looked for in what the row shows. Raises Gone when the model isn't there."""
    m = next((m for m in view.models if model_id(m) == model), None)
    if m is None or status not in FILTERS:
        raise Gone("That model isn't here any more.")
    words = text.casefold().split()
    rows = []
    for t in m.tables:
        row = plain(table(m, t))
        shown = " ".join([row["table"], row["status"], *row["stops_at"], row["comes_from"], row["reason"], row["owner"], row["decision"],
                          *row["not_counted"]]).casefold()
        if _wanted(row, bool(t.row.accepted_until), status) and all(w in shown for w in words):
            rows.append(row)
    return _listed(rows, start, most)


# ---------------------------------------------------------------- pictures

def _pages(view: View) -> dict[str, str]:
    """A page's name inside the view -> the table's ID here."""
    return {t.id: table_id(m.scanned, t.row) for m in view.models for t in m.tables}


def _said(b: Box) -> str:
    """Everything a box shows, in the order it is drawn, then the model it is in: what a link in the picture is called."""
    return ", ".join([" \u2192 ".join(b.lines), *([b.status] if b.status else []), *(["Native SQL"] if b.native else []), *([b.mark or "at risk"] if b.mark or b.look == "risk" else []), *([b.sub] if b.sub else [])])


def _drawn(part: Any, pages: dict[str, str], boxes: dict[str, Box]) -> dict[str, Any]:
    """One piece of a scene. A box's key never leaves: it can hold a name that is masked everywhere else."""
    if isinstance(part, Group):
        opens = pages.get(part.row, "")
        return {"is": "group", "look": part.look, "title": part.title, "opens": opens, "says": _said(boxes[part.key]) if opens else "",
                "parts": [_drawn(p, pages, boxes) for p in part.parts]}
    kind = {Words: "words", Rect: "rect", Icon: "icon", Line: "line"}[type(part)]
    return {"is": kind, **vars(part)}


def scene(s: Scene, pages: dict[str, str] | None = None, boxes: dict[str, Box] | None = None) -> dict[str, Any]:
    return {"title": s.title, "width": s.width, "height": s.height, "parts": [_drawn(p, pages or {}, boxes or {}) for p in s.parts]}


def _as_list(p: Picture, pages: dict[str, str]) -> list[dict[str, Any]]:
    """The same picture in words: every box in its column, with what feeds it."""
    feeds: dict[str, list[str]] = {}
    for a, b in sorted(p.lines):
        feeds.setdefault(b, []).append(" \u2192 ".join(p.boxes[a].lines))
    return [{"heading": heading, "boxes": [
        {"name": " \u2192 ".join(b.lines), "what": b.sub, "native": b.native, "status": b.status or "", "gap": b.look in ("broken", "none", "unknown") and not b.status,
         "risk": b.look if b.look in ("risk", "accepted") else "", "mark": b.mark or ("at risk" if b.look == "risk" else ""), "opens": pages.get(b.row or "", ""),
         "fed_by": feeds.get(k, [])} for k, b in ((k, p.boxes[k]) for k in keys)]} for heading, keys in columns(p)]


def _picture(p: Picture, pages: dict[str, str], but: str = "") -> dict[str, Any]:
    """but: the table whose own page this is, so its box opens nothing."""
    pages = {k: v for k, v in pages.items() if v != but}
    return {"scene": scene(picture_scene(p), pages, p.boxes), "columns": _as_list(p, pages), "empty": not p.lines}


GROUPS = {"file": "Model files", "scanned": "Scanned models (Service)", "source": "Sources", "consumer": "What uses the models"}


def a_map(view: View, which: str = "") -> dict[str, Any]:
    """which: one of the choices' IDs; empty for the first."""
    found: list[tuple[str, str, str, Picture | None, str]] = []
    for m in view.models:
        found.append((model_id(m), "scanned" if m.scanned else "file", m.name, m.whole, m.tables[0].detail if m.tables else ""))
    for group, items in (("source", view.sources), ("consumer", view.consumers)):
        for label, p in items:
            key = next(k for k, b in p.boxes.items() if b.look == "focus")
            found.append((short_id(group, key), group, label, p, ""))
    choices = [{"id": i, "group": GROUPS[g], "name": name} for i, g, name, _, _ in found]
    if not found:
        return {"choices": [], "id": "", "name": "", "picture": None, "unread": ""}
    chosen = next((f for f in found if f[0] == which), None) if which else found[0]
    if chosen is None:
        raise Gone("What this map showed isn't here any more.")
    i, _, name, p, why = chosen
    return plain({"choices": choices, "id": i, "name": name, "picture": _picture(p, _pages(view)) if p else None, "unread": "" if p else why})


# ---------------------------------------------------------------- one table

def _uses(m: ModelView, t: TableView) -> list[dict[str, Any]]:
    """What uses it: what is known, what only uses the model, what was declared and what was seen. Never added together."""
    def line(words: str, items: Iterable[str] = ()) -> dict[str, Any]:
        return {"words": words, "items": list(items)}
    usage, known = m.usage, sum(t.users.values())
    out = [line(f"Built on it: {known}" + (f" ({', '.join(plural(n, k) for k, n in t.users.items())})" if known else ""))]
    if t.empty:
        out.append(line(f"Built on the model: {sum(t.empty.values())} ({', '.join(plural(n, k) for k, n in sorted(t.empty.items()))}), no visuals yet"))
    if t.loose:
        out.append(line(f"Uses the model: {len(t.loose)}, which tables isn't known", t.loose))
    declared = usage.declared if usage else []
    out.append(line(f"Declared for the model: {len(declared)}", [f"{u.name} ({u.kind}, {u.note}). Owner: {u.owner}" for u in declared]))
    out.append(line(f"Seen using it: {seen_words(usage)}"))
    out += [line(f"Not in these lists: {x}") for x in (usage.not_listed if usage else [])]
    if usage and usage.seen_only:
        out.append(line(f"Not in these lists: reports in the activity log but not in the scan: {usage.seen_only}"))
    return out


def find_table(view: View, which: str) -> tuple[ModelView, TableView]:
    for m in view.models:
        for t in m.tables:
            if table_id(m.scanned, t.row) == which:
                return m, t
    raise Gone(NO_TABLE)


@dataclass(frozen=True)
class Asked:
    """What a person may do about one signed decision: why not, in words. again is None when nothing asks for signing it again."""
    withdraw: list[str]
    again: list[str] | None
    tables: list[str]                                    # the nodes of the tables it is about today
    here: bool = False                                   # whether what has no reason against it can be done on this screen
    roles: Collection[str] = ()                          # the ones this person could withdraw it in


@dataclass(frozen=True)
class Offered:
    """What the forms on a table's page offer. The core judges what is filled in, whatever this says."""
    source_kinds: Collection[str]
    teams: list[str]
    first_day: str                                       # an exception's last day is from this one
    last_day: str                                        # to this one


def _todo(cards: list[str], look: list[str], ready: list[str]) -> tuple[list[str], list[str]]:
    """(the cards, the ones only a change of settings does). look: what a signed decision asks for, such as one that needs review: it always comes
    first. When a decision can be made on this page, a line that points to Decide takes the place of the card that says to look up how, and the
    settings go apart. The buttons are in Decide only."""
    first, others = [c for c in cards if c in look], [c for c in cards if c not in look]
    if not ready or not any(SEE in c for c in others):
        return [*first, *others], []
    others = [c for c in others if SEE not in c]
    return [*first, DECIDE, *(c for c in others if not in_settings(c))], [c for c in others if in_settings(c)]


def _cant_accept(names: list[str], step: bool) -> str:
    """For a table that couldn't be checked. names: the buttons right below that can be used. To do is named only when there are none, because it
    points back here when there are."""
    can = " or ".join(n[:1].lower() + n[1:] for n in names)
    return CANT_ACCEPT + (CAN_DO.format(can) if can else FIRST_CHECK if step else "")


def _change(row: Any, kind: str, places: list[tuple[str, str]]) -> list[Fact]:
    """The decisions this action would replace: when every place it could be about has one of this kind that counts."""
    signed = {about(f.item): f for f in row.decisions if f.kind == kind and f.counts}
    return [signed[key] for key, _ in places] if places and all(key in signed for key, _ in places) else []


def a_table(view: View, which: str, nobody: str, actions: list[tuple[str, list[str], list[tuple[str, str]]]], asked: Callable[[Fact], Asked],
            explain: Collection[str] = (), offered: Offered | None = None, roles: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """nobody: why nobody can sign now. actions: (kind of decision, why it isn't available, the node and name of each place it could be about), in the
    order they are shown. explain: the places whose loading the core would let someone explain now. offered: None when nothing can be signed here. roles: the ones this person
    could sign each kind in."""
    m, t = find_table(view, which)
    r, pages = t.row, _pages(view)
    unchecked = r.status == "not checked"
    first = steps(r, explain) if unchecked else []
    ready = [kind for kind, why, places in actions if offered is not None and places and not why]
    todo, settings = _todo([*(first or [NO_STEP]), *beside(r)] if unchecked else r.todo, decision_cards(r), ready)
    change = {kind: _change(r, kind, places) if kind in CHANGES else [] for kind, _, places in actions}
    names = {kind: CHANGES[kind] if change[kind] else ACTIONS[kind] for kind, _, _ in actions}
    return plain({
        **table(m, t), "model": m.name, "model_id": model_id(m), "scanned": m.scanned,
        "picture": _picture(t.picture, pages, which) if t.picture else None, "unread": "" if t.picture else t.detail,
        "why": [*r.reasons, *r.notes], "sources": r.sources, "remarks": r.remarks, "matters": t.why, "uses": _uses(m, t) if r.key else [],
        "todo": todo, "in_settings": [*r.in_settings, *settings],
        "built": [{"name": name, "maybe": t.maybe.get(name, ""), "answers": [{"question": q, "answer": a, "why": w} for q, a, w in answers]} for name, answers in t.asked],
        "signed": [_decision(view, f, asked(f)) for f in r.decisions],
        "nobody": nobody, "cant_accept": _cant_accept([names[k] for k in ready], bool(first)) if unchecked else "",
        "form": {**vars(offered), "first_day": Exact(offered.first_day), "last_day": Exact(offered.last_day)} if offered is not None else None,
        # old: the decision whose answers the form starts with, when there is just one to change
        "actions": [{"kind": kind, "name": names[kind], "why_not": why, "ready": kind in ready,
                     "old": decision_id(change[kind][0].item) if kind in ready and len(change[kind]) == 1 else "",
                     "places": [{"id": place_id(key), "name": name} for key, name in places] if kind in ready else [],
                     "roles": _to_choose((roles or {}).get(kind, ()))} for kind, why, places in actions]})


def _to_choose(roles: Collection[str]) -> list[str]:
    """Only when there is something to choose: one role is used as it is."""
    return list(roles) if len(roles) > 1 else []


# ---------------------------------------------------------------- from a form to a signature

def sources(tables: list[tuple[str, str]], note: str) -> dict[str, Any]:
    return plain({**_listed([{"id": place_id(key), "name": name} for key, name in tables[:MOST]], 0, MOST), "total": len(tables), "note": note})


def decision_id(item: str) -> str:
    return short_id("decision", item)


def again(signed: Fact, place: str, answers: dict[str, str], sources: Iterable[tuple[str, str]], wrong: Iterable[tuple[str, str]]) -> dict[str, Any]:
    """What was signed, as the form it came from. place: the node or table it is about. answers: words, source_kind, team and until. sources: the
    node and name of each table a link names. wrong: beside which field, and why that answer no longer fits."""
    return plain({"id": decision_id(signed.item), "kind": signed.kind, "title": AGAIN.format(WORDS[signed.kind]), "place": place_id(place), "sources": [{"id": place_id(key), "name": name} for key, name in sources],
                  **{field: Exact(answers[field]) for field in ("words", "source_kind", "team", "until")},
                  "signed_on": day_words(signed.signed_on), "remarks": signed.remarks(), "wrong": [{"field": about_, "words": words} for about_, words in wrong]})


def _around(line: str, said: list[str]) -> str:
    """A line with its dates as people read them, except inside the words a person typed."""
    parts = re.split("(" + "|".join(re.escape(s) for s in said) + ")", line) if said else [line]
    return Exact("".join(p if p in said else with_days(p) for p in parts))


def came_back(state: str, claims: list[str], kept: dict[str, Any], confirm: dict[str, Any] | None) -> dict[str, Any]:
    """What somebody finds when they come back from the sign-in page. state: how the proof went. kept: what they typed, as they typed it. confirm: what they
    were about to sign, with a token only when it is proved."""
    return plain({"state": state, "claims": claims, "confirm": confirm, "kept": {k: Exact(v) if isinstance(v, str) else v for k, v in kept.items()}})


REAL_LEDGER = "This goes into the real ledger, for good. It can be withdrawn later, but never taken out."


def confirm(found: Checked, name: str, token: str, minutes: int, names: str = "table", proves: bool = False, real: bool = False) -> dict[str, Any]:
    """name: the name as the page shows it, which the person types. names: what it is the name of. token: empty when it can't be done.
    proves: whether they sign in again for it. real: whether it goes into the real ledger, and not a practice copy's."""
    if found.problems:
        return plain({"problems": [{"field": about, "words": words} for about, words in found.problems], "confirm": None})
    ready, (_, who_name, role) = found.ready, found.signer
    typed = sorted({w for w in (found.wish.words, ready.said if found.withdraws else "") if w}, key=len, reverse=True)
    signs = [_around(line, typed) for line in ready.signs]
    return plain({"problems": [], "confirm": {
        "token": token, "name": name, "names": names, "minutes": minutes, "kind": WORDS[found.kind], "signs": signs, "notes": ready.notes, "proves": proves, "real": REAL_LEDGER if real else "",
        "signer": {"name": who_name, "role": role},
        "changes": [{"table": c.table, **{when: dict(zip(("status", "mark"), said)) for when, said in (("now", c.now), ("after", c.after))}}
                    for c in found.changes]}})


# ---------------------------------------------------------------- decisions

def _said_of(f: Fact) -> dict[str, Any]:
    """One signed decision: what was said, by which role and when, and whether it counts. Never who signed."""
    kind = WORDS[f.kind]
    return {"id": decision_id(f.item), "kind": kind[0].upper() + kind[1:], "about": f.label, "filled_from": list(f.sources), "words": Exact(f.words),
            "source_kind": f.source_kind, "team": f.team, "state": f.state, "counts": f.counts, "role": f.signer_role, "signed_on": day_words(f.signed_on),
            "until": day_words(f.expires_on) if f.expires_on else "", "times": f.times, "remarks": f.remarks()}


def as_they_are(facts: Iterable[Fact]) -> list[dict[str, Any]]:
    """Every signed decision as it is at this moment, for a page that is open while a form on it is checked: its own lines may be older."""
    return plain([_said_of(f) for f in facts])


def _decision(view: View, f: Fact, asked: Asked) -> dict[str, Any]:
    """The same, with the tables it is about in this view and what may be done about it."""
    rows = {t.row.key: (m, t) for m in view.models for t in m.tables if t.row.key}
    return {**_said_of(f),
            "tables": [{"id": table_id(m.scanned, t.row), "name": t.row.table, "model": m.name} for m, t in (rows[k] for k in asked.tables if k in rows)],
            "withdraw": None if f.state == WITHDRAWN else asked.withdraw, "again": asked.again, "here": asked.here,
            "roles": _to_choose(asked.roles)}


# heading, what it means, and which decisions. One to confirm still counts, so it is also in use
DECISION_GROUPS: tuple[tuple[str, str, Callable[[Fact], bool]], ...] = (
    ("Needs review", "What was signed no longer fits the facts, so it counts for nothing.", lambda f: f.state == NEEDS_REVIEW),
    ("Ends soon", "Still in use, and nothing renews itself.", lambda f: f.state == IN_USE and f.ends_soon),
    ("Please confirm", "Signed long ago. It still counts, so it is also under In use.", lambda f: f.state == IN_USE and f.confirm),
    ("In use", "", lambda f: f.state == IN_USE and not f.ends_soon),
    ("Couldn't be checked", "Not in use until it can be checked.", lambda f: f.state == CANT_CHECK),
    ("Ended", "Past its last day, so it counts for nothing.", lambda f: f.state == ENDED),
    ("No longer needed", "Nothing is missing there now.", lambda f: f.state == NOT_NEEDED),
    ("Withdrawn", "", lambda f: f.state == WITHDRAWN),
)


def decisions(view: View, facts: Facts, withdrawn: list[Fact], nobody: str, asked: Callable[[Fact], Asked]) -> dict[str, Any]:
    found = [*facts.found, *withdrawn]
    shown = {f.item: _decision(view, f, asked(f)) for f in found}
    groups = [{"name": name, "means": means, "items": [shown[f.item] for f in found if belongs(f)]} for name, means, belongs in DECISION_GROUPS]
    problem = f"{facts.problem}. {plural(facts.ignored, 'signed decision')} can't be shown, and none counts" if facts.problem and facts.ignored else facts.problem or ""
    return plain({"groups": [g for g in groups if g["items"]], "nobody": nobody, "problem": problem})
