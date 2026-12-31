"""Lineage as one person may see it (N-001; docs/plans/platform.md, section 4.1): what they can't see is taken out before anything is counted, listed or drawn.

    look(report, who)          what somebody may see of a lineage run: Sight
    limited(report, sight)     the same run without the rest: LineageReport, for lineage_view.build. What a screen shows is made from this one

access.py says which models somebody may see. This says what that means for everything else:

    a model's own tables, measures and columns    seen with the model, and never without it
    what feeds a table (warehouse tables, files)  seen when a table they may see leads to it, without passing through one they can't
    what uses a model (reports, apps, metrics)    seen when it uses a model they may see
    anything hidden in between, or beside it      one box, "Something you don't have access to", with nothing behind it and never how many

A table whose chain passes through something hidden keeps its true status, because that is about a table they may see. The words that explain it are left
out where they come from the hidden part. A signed decision is seen when its place is. The words a person typed are shown only to somebody who sees every
table that the decision is about, and never when they name something hidden (Sight.typed). They can't be understood by a program, only compared with the
names it knows: a hidden thing that somebody described in other words is not found.

Somebody who may see every model gets the run as it is. Reads nothing itself, and the graph and the ledger behind it are never changed.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from types import SimpleNamespace

from . import access, lineage_decision as ld
from .access import Asking, Model, Place
from .lineage_graph import BROKEN_END, BY_QUERY, BY_RECORD, HIDDEN as KIND, UNKNOWN_END, Graph, Node
from .lineage_rules import NO_OWNER, LineageReport, Row, _accepted_cards, cards, decision_cards

WORDS = "Something you don't have access to"
REASON = "part of where it comes from is something you don't have access to"
CARD = "Part of this table's chain is something you don't have access to. Ask somebody who can see all of it, or your administrator."
NOT_SHOWN = "(Not shown: these words may be about something you don't have access to.)"
UNREAD = "Some things couldn't be read in full. Ask your administrator which."
OWNER = "Not shown"
_SCANNED = re.compile(r"svc:(?:table|column|measure):([^:]+):")
_QUERY = re.compile(r"query:(svc:model:[^:]+|[^:]+):")
MODEL = "Power BI model"
DOWN = ("report", "report page", "dashboard", "app", "catalog metric", "declared consumer")          # what belongs to no model, and is seen through one


@dataclass(frozen=True)
class Sight:
    who: Asking
    full: bool                                           # every model there is: nothing is left out
    models: dict[str, Model] = field(default_factory=dict)                         # every one there is, by its key
    seen: frozenset[str] = frozenset()                   # the keys of the ones they may see
    nodes: frozenset[str] = frozenset()                  # what of the graph they may see
    part: frozenset[str] = frozenset()                   # the ones among those that something hidden leads to, however far back
    above: frozenset[str] = frozenset()                  # the ones it leads to directly
    below: frozenset[str] = frozenset()                  # the ones it uses directly
    names: re.Pattern | None = None                      # the names of what is hidden, as the app writes them
    words: re.Pattern | None = None                      # the same, and shorter ones, as a person might type them
    rows: dict[str, str] = field(default_factory=dict)   # a Power BI table's node -> its model's key
    reached: dict[str, frozenset[str]] = field(default_factory=dict)               # a node -> every table that something in it reaches, hidden or not

    def node(self, key: str) -> bool:
        return self.full or key in self.nodes

    def row(self, row: Row) -> bool:
        return self.full or row.model_key in self.seen

    def place(self, key: str, role: Callable[[], str | None] = lambda: None, team: Callable[[], str | None] = lambda: None) -> Place:
        """What a decision about this node is about: the table itself, or every table that it reaches."""
        tables = {key} if key in self.rows else self.reached.get(key, frozenset())
        models = tuple(self.models[m] for m in sorted({self.rows[t] for t in tables}))
        whole = self.full or key in self.nodes and key not in self.part and bool(tables) and tables <= self.nodes
        return Place(models, whole, role, team)

    def whole(self, key: str) -> bool:
        return self.place(key).whole

    def said(self, text: str) -> str:
        """A line of the app's own, or a sentence in its place."""
        return text if self.full or self.names is None or not self.names.search(text) else f"{REASON[0].upper()}{REASON[1:]}"

    def names_hidden(self, typed: str) -> bool:
        return not self.full and self.words is not None and bool(self.words.search(typed))

    def typed(self, key: str, text: str) -> str:
        """What a person typed about this place."""
        return text if self.full or not text or self.whole(key) and not self.names_hidden(text) else NOT_SHOWN

    def offers(self, key: str) -> bool:
        """Whether a warehouse table can be picked for a link: one they see, or one that no table of any model reaches yet, so it is no model's."""
        return self.full or key in self.nodes or not self.reached.get(key)


# ---------------------------------------------------------------- what somebody may see

def models_of(report: LineageReport) -> dict[str, Model]:
    """Every model there is, also one that couldn't be read."""
    found = {r.model_key: Model(r.model_key, r.model) for r in report.rows + report.scan_rows}
    for name, m in report.built.models if report.built else ():
        found.setdefault(m.key, Model(m.key, name))
    for m in report.scanned.models if report.scanned else ():
        found.setdefault(m.key, Model(m.key, m.label))
    return found


def _model_of(key: str, models: dict[str, Model], tables: dict[str, str]) -> str | None:
    """Which model a node belongs to: "" for one that isn't among them, None when it belongs to none."""
    if key in tables:
        return tables[key]
    if m := _QUERY.match(key):                           # a query on another model is that model's
        return m[1] if m[1] in models else ""
    if m := _SCANNED.match(key):
        return f"svc:model:{m[1]}" if f"svc:model:{m[1]}" in models else ""
    if key.startswith("svc:model:"):
        return key if key in models else ""
    if key.startswith("pbi:"):
        name = key.split(":")[1]
        return name if name in models else ""
    return None


def look(report: LineageReport, who: Asking) -> Sight:
    models = models_of(report)
    seen = frozenset(k for k, m in models.items() if access.may_see(who, m))
    rows = {r.key: r.model_key for r in report.rows + report.scan_rows if r.key}
    graph = report.built.graph if report.built else Graph()
    up: dict[str, list[str]] = {}
    out: dict[str, list[str]] = {}
    for e in sorted(graph.edges):
        up.setdefault(e.target, []).append(e.source)
        out.setdefault(e.source, []).append(e.target)
    if who.everything or models and len(seen) == len(models):
        return Sight(who, True, models, seen, rows=rows, reached=_reached(rows, up))
    tables = {**(report.built.keys if report.built else {})}
    owned = {node: key for (key, _), node in tables.items()} | rows
    whose = {k: _model_of(k, models, owned) for k in graph.nodes}
    hidden = {k for k, m in whose.items() if m is not None and m not in seen}
    nodes = {k for k, m in whose.items() if m is not None and m in seen}
    above, below = set(), set()
    waiting = sorted(nodes)                              # what uses it: down first, because a report may use a hidden model too
    while waiting:
        here = waiting.pop()
        for t in out.get(here, ()):
            if t in hidden:
                if graph.nodes[here].kind != MODEL:
                    below.add(here)
            elif whose[t] is None and t not in nodes and graph.nodes[t].kind in DOWN:
                nodes.add(t)
                waiting.append(t)
    waiting = sorted(nodes)
    while waiting:                                       # what feeds it
        here = waiting.pop()
        for s in up.get(here, ()):
            if s in hidden:
                if graph.nodes[here].kind != MODEL:
                    above.add(here)
            elif s not in nodes and whose[s] is None and graph.nodes[s].kind not in DOWN:
                nodes.add(s)
                waiting.append(s)
    part, waiting = set(above), sorted(above)
    while waiting:
        for t in out.get(waiting.pop(), ()):
            if t in nodes and t not in part:
                part.add(t)
                waiting.append(t)
    names, words = _names(graph, nodes, models, seen)
    return Sight(who, False, models, seen, frozenset(nodes), frozenset(part), frozenset(above), frozenset(below), names, words, rows, _reached(rows, up))


def _reached(rows: dict[str, str], up: dict[str, list[str]]) -> dict[str, frozenset[str]]:
    found: dict[str, set[str]] = {}
    for table in rows:
        behind, waiting = {table}, [table]
        while waiting:
            for s in up.get(waiting.pop(), ()):
                if s not in behind:
                    behind.add(s)
                    waiting.append(s)
        for k in behind:
            found.setdefault(k, set()).add(table)
    return {k: frozenset(v) for k, v in found.items()}


def _names(graph: Graph, nodes: set[str], models: dict[str, Model], seen: Iterable[str]) -> tuple[re.Pattern | None, re.Pattern | None]:
    """(what the app calls the hidden things, the same with the shorter names somebody might type). A name that something they do see has as well is no
    secret. A short name that is one ordinary word ("Orders") can't be told apart from the word, so it isn't looked for."""
    def called(keys: Iterable[str]) -> tuple[set[str], set[str]]:
        full, short = set(), set()
        for k in keys:
            n = graph.nodes[k]
            if n.personal or n.kind in ("personal location", "measure", "calculated column"):
                short |= {n.label} if n.kind in ("measure", "calculated column") else set()
                continue
            label = n.label.removeprefix("the model ")
            full.add(label)
            short |= {label.partition(" in ")[0], label.rpartition(" / ")[2]}
        return full, short
    shown, briefly = called(nodes)
    full, short = called(set(graph.nodes) - nodes)
    for key, m in models.items():
        (shown if key in seen else full).update({m.name, *([m.key] if not m.key.startswith("svc:") else [])})
        (briefly if key in seen else short).add(m.name.rpartition(" / ")[2])
    full -= shown
    short = {s for s in short - briefly - shown if len(s) > 3 and re.search(r"\w[\W_]+\w|\d", s)}
    return _any(full), _any(full | short)


def _any(names: set[str]) -> re.Pattern | None:
    found = sorted((n for n in names if n.strip()), key=lambda n: (-len(n), n))
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(n) for n in found) + r")(?!\w)", re.I) if found else None


# ---------------------------------------------------------------- the run without the rest

def fact(f: ld.Fact, sight: Sight) -> ld.Fact | None:
    """One signed decision as this person may read it, or None."""
    key = ld.about(f.item)
    if sight.full:
        return f
    if not sight.node(key):
        return None
    whole = sight.whole(key)
    words, kind, team = (sight.typed(key, text) for text in (f.words, f.source_kind, f.team))
    return replace(f, words=words, sources=tuple(dict.fromkeys(WORDS if not whole or sight.names_hidden(s) else s for s in f.sources)),
                   source_kind="" if kind == NOT_SHOWN else kind, team="" if team == NOT_SHOWN else team,
                   reasons=tuple(map(sight.said, f.reasons)), notes=tuple(map(sight.said, f.notes)))


def all_shown(f: ld.Fact, sight: Sight) -> bool:
    """Whether nothing of a signed decision is left out: only then can this person take it back or replace it."""
    return sight.whole(ld.about(f.item)) and fact(f, sight) == f


def _graph(graph: Graph, sight: Sight) -> Graph:
    """A box for something hidden is a node of its own that says nothing. One for each thing it leads to, and one for all that a model's own things lead to, so
    nobody can count what is behind them."""
    out = Graph()
    out.nodes = {k: replace(n, ends=tuple(replace(e, reason=sight.said(e.reason)) for e in n.ends)) for k, n in graph.nodes.items() if k in sight.nodes}
    for e in graph.edges:
        if e.source in sight.nodes and e.target in sight.nodes:
            out.link(e.source, e.target, e.kind, e.evidence, e.reader)
    out.spoken = graph.spoken & sight.nodes
    for k in sorted(sight.above):
        out.link(out.add(Node(f"{KIND}:above:{k}", KIND, WORDS)), k, "reads", BY_RECORD, KIND)
    for k in sorted(sight.below):
        out.link(k, out.add(Node(f"{KIND}:below", KIND, WORDS)), "used by", BY_QUERY, KIND)
    return out


def _owner(row: Row, report: LineageReport, sight: Sight) -> str:
    """The team of a declared source behind something hidden isn't said."""
    behind = [n for k, n in report.built.graph.nodes.items() if n.kind == "declared source" and n.owner and row.key in sight.reached.get(k, ())]
    shown, not_shown = {n.owner for n in behind if sight.node(n.key)}, {n.owner for n in behind if not sight.node(n.key)}
    left = [team for team in row.owner.split(", ") if team not in not_shown - shown]
    return ", ".join(left) or OWNER


def _row(row: Row, facts: dict[str, ld.Fact], report: LineageReport, sight: Sight, possible: dict) -> Row:
    new = copy.copy(row)
    new.decisions = [facts[f.item] for f in row.decisions if f.item in facts]
    new.reached = tuple(replace(r, end=replace(r.end, reason=sight.said(r.end.reason))) for r in row.reached if sight.node(r.node.key))
    new.ends = tuple(r.end for r in new.reached)
    if row.key is None or row.key not in sight.part:
        for name in ("reasons", "notes", "sources", "builders", "remarks", "todo", "in_settings"):
            setattr(new, name, list(dict.fromkeys(map(sight.said, getattr(row, name)))))
        return new
    # part of its chain is hidden: what is left is what the rest of it says
    new.hidden = True
    own = {r.end.reason for r in new.reached}
    new.reasons = [r for r in row.reasons if r in own]
    new.notes = [n for n in row.notes if n in own]
    (new.reasons if row.status != "passed" else new.notes).append(REASON)
    new.sources, new.remarks = [], []
    new.owner = _owner(row, report, sight)
    new.builders = [possible[r.node.key].line for r in new.reached if r.node.key in possible and r.end.state == BROKEN_END]
    new.personal = row.personal and any(r.node.personal for r in new.reached)
    new.by_owner = row.by_owner and any(f.counts and f.kind in ld.GAP_KINDS for f in new.decisions)
    new.todo, new.in_settings = cards(tuple(r for r in new.reached if r.end.state in (BROKEN_END, UNKNOWN_END)), NO_OWNER if row.owner == NO_OWNER else new.owner, possible), []
    if row.accepted_until:
        _accepted_cards(new)
    else:
        new.todo = decision_cards(new) + new.todo
    if row.status != "passed":
        new.todo.append(CARD)
    return new


def _usage(usage, sight: Sight):
    """What uses a model they see. One line stands for every other model that does and that they can't see."""
    names = {m.name for k, m in sight.models.items() if k in sight.seen}
    built = [replace(u, note=sight.said(u.note)) for u in usage.built if u.kind != "model" or u.name in names]
    more = [f"{WORDS} uses this model too"] if len(built) < len(usage.built) else []
    return replace(usage, built=built, not_listed=[*map(sight.said, usage.not_listed), *more], notes=list(map(sight.said, usage.notes)))


def limited(report: LineageReport, sight: Sight) -> LineageReport:
    if sight.full:
        return report
    facts = {f.item: seen for f in report.decisions.found if (seen := fact(f, sight)) is not None}
    decisions = replace(report.decisions, ignored=0, found=tuple(facts.values()))
    notes = [UNREAD] if report.notes and sight.seen else []
    if report.built is None:
        return replace(report, notes=notes, rows=[], scan_rows=[], models=[], usage={}, decisions=decisions, problem=report.problem and UNREAD)
    builder = report.built.builder
    possible = {k: replace(p, line=sight.said(p.line)) for k, p in builder.possible.items() if k in sight.nodes}
    looked = {k: [tuple(sight.said(part) for part in answer) for answer in answers] for k, answers in builder.looked.items() if k in sight.nodes}
    built = replace(report.built, graph=_graph(report.built.graph, sight), models=[], entries={}, problems={}, notes=[], inputs={}, reads={}, keys={},
                    builder=SimpleNamespace(possible=possible, looked=looked))
    keep = {k if k.startswith("svc:") else f"pbi:{k}" for k in sight.seen}
    return replace(report, built=built, decisions=decisions, notes=notes, models=[],
                   rows=[_row(r, facts, report, sight, possible) for r in report.rows if sight.row(r)],
                   scan_rows=[_row(r, facts, report, sight, possible) for r in report.scan_rows if sight.row(r)],
                   usage={k: _usage(u, sight) for k, u in report.usage.items() if k in keep}, whole=False)
