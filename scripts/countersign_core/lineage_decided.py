"""Uses what owners signed about lineage gaps (R-099): whether each decision still counts today, and what one that counts changes.

    Places(...)            the graph with what a decision needs to know about it: the tables of each warehouse, names, loops
    stop_at(...)           what a place looks like without any decision: a gap, recorded, declared in settings, personal
    Decided(...)           judges the links and explanations, uses the ones that count in the graph, and judges the exceptions once
                           every table has its row

What fills a table, in this order: what a system recorded, a signed decision in use, a declared source in settings, or else a gap.
An owner's word never gives Traced. A decision that needs review, has ended or can't be checked fills nothing. When a link or an
explanation can't be checked, the gap it is about can't be either: couldn't check, not broken. An exception never changes a status.
No decision changes who owns a table, so signing one never gives anybody a say they didn't have.

The decisions come in as plain values (lineage_decision.Signatures), looked up by the caller. Nothing here reads the ledger, a file or
a setting, and nothing takes a decision's word for what the graph shows: every fact it was signed on is looked at again.

"Today" is this computer's date, the same clock as signed_on: an exception counts through the end of its last day.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from . import lineage_decision as ld, rules
from .fingerprint import fingerprint
from .lineage_graph import BROKEN_END, BY_OWNER, DECLARED_END, RECORDED, SAID, UNKNOWN_END, End, Graph, Node, Trace, trace
from .lineage_readers import PBI_TABLE, Built, Warehouse
from .lineage_service import SCAN_TABLE
from .warehouse import PRESENT, Name
from .warehouse_sql import OBJECTS

DECLARABLE = ("table", "file", "web", "share", "reader")          # what lineage.declared_sources could declare too (lineage_graph.End.gap)
UNREAD = ("read", "decision")                        # gaps that only mean that something couldn't be looked up now


def this_day(now: dt.datetime | None = None) -> dt.date:
    """This computer's date, as signed_on has it. now: tests only; without a zone it is this computer's time."""
    return dt.date.today() if now is None else now.astimezone().date()


@dataclass(frozen=True)
class Stop:
    """What a place looks like today, before any decision."""
    gap: str | None = None                           # one of DECLARABLE: a person can speak for it
    personal: bool = False
    recorded: bool = False                           # a system says what fills it
    declared: bool = False                           # settings declare it
    why: str = ""                                    # neither: why it can't be told


def stop_at(graph: Graph, node: Node) -> Stop:
    node, above = graph.before.get(node.key) or (node, graph.upstream(node.key))
    ups = [graph.nodes[u] for u in above]
    sources = [u for u in ups if u.kind != "declared source"]
    if node.personal or any(u.personal for u in sources):
        return Stop(personal=True)
    bad = [e for e in node.ends if e.state in (BROKEN_END, UNKNOWN_END)]
    if sources or any(e.state == RECORDED for e in node.ends):
        return Stop(recorded=True, why=bad[0].reason if bad else "")
    gaps = {e.gap for e in bad}
    if node.kind in (PBI_TABLE, SCAN_TABLE) or node.kind.startswith("dbt") and node.kind != "dbt source":
        return Stop(why="that isn't where a source is missing")
    if len(gaps) == 1 and gaps <= set(DECLARABLE):
        return Stop(gap=gaps.pop())
    if bad:
        return Stop(why=bad[0].reason)
    return Stop(declared=bool(ups))


def stops(graph: Graph, key: str, max_hops: int) -> list[dict[str, str]]:
    """Every place a table's chain stops badly, and how."""
    found = {(r.node.key, r.end.state, r.end.gap) for r in trace(graph, key, max_hops).ends if r.end.state in (BROKEN_END, UNKNOWN_END)}
    return [dict(zip(("key", "state", "gap"), s)) for s in sorted(found)]


def unread(ends: list[dict[str, str]]) -> bool:
    return any(e["gap"] in UNREAD for e in ends)


class Places:
    def __init__(self, built: Built):
        self.built, self.graph, self.builder = built, built.graph, built.builder
        self.warehouses: dict[str, Warehouse] = {wh.name: wh for wh in self.builder.warehouses}
        self.tables: dict[str, dict[str, Name | None]] = {wh.name: self._listed(wh) for wh in self.builder.warehouses}     # -> node -> object

    def _listed(self, wh: Warehouse) -> dict[str, Name]:
        names = list(wh.read.objects) if wh.read is not None else [Name("", schema, name) for schema, name in {**wh.relations, **wh.loads}] \
            if wh.reader == "none" else []
        return {self.builder.node_key(wh, name): name for name in names}

    def behind(self, key: str, more: dict[str, list[str]] | None = None) -> set[str]:
        """Every node behind one, itself included. more: links people signed, which the graph may not hold."""
        seen, waiting = {key}, [key]
        while waiting:
            one = waiting.pop()
            for up in [*self.graph.upstream(one), *(more or {}).get(one, ())]:
                if up not in seen:
                    seen.add(up)
                    waiting.append(up)
        return seen

    def warehouse_of(self, key: str) -> Warehouse | None:
        """The configured warehouse a node is in."""
        for name in sorted(self.warehouses, key=len, reverse=True):
            wh = self.warehouses[name]
            if key.startswith((f"wh:{name}:", f"stage:{name}:", f"file:{name}:")) or key in self.tables[name] \
                    or key.startswith("dbt:") and any(self.builder._dbt_key(wh, uid) == key for uid in wh.nodes):
                return wh
        return None

    def label(self, key: str) -> str:
        """A name to show for a node, also for one that is gone."""
        node = self.graph.nodes.get(key)
        if node is not None:
            return node.label
        wh = self.warehouse_of(key)
        name = self.tables[wh.name].get(key) if wh is not None else None
        if name is not None:
            return self.builder.safe(f"{name.schema}.{name.name}")
        return self.builder.safe(key.split(":", 2)[2] if key.startswith(("wh:", "file:", "web:")) and key.count(":") >= 2
                                 else key.partition(":")[2])

    def follow(self, wh: Warehouse, key: str) -> None:
        """Put a table that no chain reaches yet in the graph, with everything behind it."""
        name = self.tables[wh.name].get(key)
        if key not in self.graph.nodes and name is not None:
            self.builder.relation(wh, name.schema, name.name, database=name.database or None)

    def makes_loop(self, wh: Warehouse, gap: str, sources: list[str], signed: dict[str, list[str]]) -> bool:
        waiting, seen = list(sources), set()
        while waiting:                                # follow what is behind the tables picked, which no chain may reach yet
            key = waiting.pop()
            if key in seen:
                continue
            seen.add(key)
            self.follow(wh, key)
            for one in self.behind(key, signed) if key in self.graph.nodes else {key, *signed.get(key, ())}:
                if one == gap:
                    return True
                waiting.append(one)
        return False


def query_of(built: Built, model_key: str, key: str, personal: bool) -> str | None:
    """A fingerprint of a table's own query; None for one with a personal location, or when there is no query to see."""
    if personal or built.graph.nodes[key].personal:
        return None
    for _, model in built.models:
        for t in model.tables if model.key == model_key else ():
            if built.keys.get((model.key, t.name)) == key:
                return fingerprint({"queries": list(t.m_fingerprints), "formulas": list(t.expressions)})
    return built.graph.nodes[key].fingerprint         # a scanned table: its node's is of its query


def exception_now(built: Built, row, ends: list[dict[str, str]], reason: str, until: str) -> dict:
    """What an exception for this row (lineage_rules.Row) would say today."""
    return ld.exception_definition(row.key, row.lineage, query_of(built, row.model_key, row.key, row.personal), row.personal, ends, reason, until)


class Decided:
    """roots: the node of every Power BI table that has a row. Uses the links and explanations at once; tables() is called when the rows
    are there."""

    def __init__(self, built: Built, roots: list[str], signed: ld.Signatures, settings: dict, max_hops: int, today: dt.date):
        self.signed, self.settings, self.max_hops, self.today = signed, settings, max_hops, today
        self.built, self.graph = built, built.graph
        self.facts = ld.Facts(signed.problem, signed.ignored, soon_days=settings["due_soon_days"])
        self.said: dict[str, str] = {}               # a gap in use -> what the owner said, for a table's notes
        self.before: dict[str, Trace] = {}           # a table -> its trace without any decision: it says who owns it
        self.places: Places | None = None
        self._judged: dict[str, tuple[str, list[str], list[str]]] = {}        # item -> state, reasons, notes
        if signed.problem or not signed.found:
            return
        self.places = Places(built)
        gaps = [s for s in signed.found if s.kind in ld.GAP_KINDS and s.definition is not None]
        if gaps:
            self.before = {key: trace(self.graph, key, max_hops) for key in roots}
            self._use(gaps, roots)

    # ---- links and explanations
    def _use(self, gaps: list[ld.Signed], roots: list[str]) -> None:
        links = {ld.about(s.item): s.definition["filled_from"] for s in gaps if s.kind == ld.LINK}
        for gap, sources in links.items():
            wh = self.places.warehouse_of(gap)
            for key in sources if wh is not None else ():
                self.places.follow(wh, key)
        self.built.builder.settle()                  # dbt and the warehouse, compared for what was just added too
        left = list(gaps)
        while True:                                  # a link can lead to a gap that someone else spoke for
            reached = set().union(*(self.places.behind(k) for k in roots)) if roots else set()
            self._judged.update({s.item: self._gap_state(s, reached, links) for s in left})
            now = [s for s in left if self._judged[s.item][0] == ld.IN_USE]
            if not now:
                break
            for s in now:
                self._fill(s)
            left = [s for s in left if s not in now]
        for s in left:
            state, reasons, _ = self._judged[s.item]
            key = ld.about(s.item)
            if state == ld.CANT_CHECK and key in reached and stop_at(self.graph, self.graph.nodes[key]).gap:
                self.graph.doubt(key, End(UNKNOWN_END, f"what an owner signed about {self.graph.nodes[key].label} can't be checked now: "
                                                       f"{'; '.join(reasons)}", "decision"))

    def _fill(self, s: ld.Signed) -> None:
        """Put what the owner said in the gap's place."""
        key = ld.about(s.item)
        label = self.graph.nodes[key].label
        self.graph.speak(key)
        if s.kind == ld.LINK:
            for source in s.definition["filled_from"]:
                self.graph.link(source, key, "fills", BY_OWNER, "decision")
            self.said[key] = f"an owner said {label} is filled from {', '.join(self.places.label(k) for k in s.definition['filled_from'])}"
        else:
            self.said[key] = f"an owner said how {label} is loaded: {s.definition['source_kind']} ({s.definition['team']})"
            said = self.graph.add(Node(f"said:{key}", SAID, s.definition["source_kind"], (End(DECLARED_END, self.said[key]),)))
            self.graph.link(said, key, "explains", BY_OWNER, "decision")

    def _gap_state(self, s: ld.Signed, reached: set[str], links: dict[str, list[str]]) -> tuple[str, list[str], list[str]]:
        key, notes = ld.about(s.item), []
        node, wh = self.graph.nodes.get(key), self.places.warehouse_of(key)
        if node is None or key not in reached:
            if wh is not None and wh.reader != "none" and (wh.read is None or not wh.read.complete):
                return ld.CANT_CHECK, [f"{wh.label} couldn't be read in full"], notes
            return ld.NEEDS_REVIEW, ["no table's chain reaches it any more"], notes
        stop = stop_at(self.graph, node)
        if stop.personal:
            return ld.NEEDS_REVIEW, ["it is a personal location now, which nobody can speak for"], notes
        if stop.recorded:
            return ld.NEEDS_REVIEW, ["a system now records what fills it, and that is used instead"], notes
        if stop.declared:
            teams = sorted({self.graph.nodes[u].owner for u in self.graph.upstream(key)} - {None, s.definition.get("team")})
            notes.append("settings declare it too" + (f", for another team: {', '.join(teams)}" if teams and s.kind == ld.LOAD else ""))
        elif stop.gap is None:
            return ld.CANT_CHECK, [stop.why], notes
        elif stop.gap != s.definition["gap"]["stops"] or node.kind != s.definition["gap"]["kind"]:
            return ld.NEEDS_REVIEW, ["what is missing there has changed"], notes
        if s.kind == ld.LINK:
            return *self._sources_state(wh, key, s.definition["filled_from"], links), notes
        return ld.IN_USE, [], notes

    def _sources_state(self, wh: Warehouse | None, gap: str, sources: list[str], links: dict[str, list[str]]) -> tuple[str, list[str]]:
        if wh is None:
            return ld.NEEDS_REVIEW, ["its warehouse isn't in settings any more"]
        gone = [k for k in sources if k not in self.places.tables[wh.name]]
        if gone and wh.reader != "none" and (wh.read is None or any(wh.read.part(d, OBJECTS).state != PRESENT for d in wh.databases)):
            return ld.CANT_CHECK, [f"the list of tables in {wh.label} wasn't read in full"]
        if gone:
            return ld.NEEDS_REVIEW, [f"{self.places.label(k)} is no longer in the warehouse" for k in gone]
        if self.places.makes_loop(wh, gap, sources, {k: v for k, v in links.items() if k != gap}):
            return ld.CANT_CHECK, ["its sources refer to each other in a loop"]
        return ld.IN_USE, []

    # ---- exceptions, and what each table shows
    def tables(self, rows: list, some_unread: bool, scan_unread: bool) -> None:
        """rows: every lineage_rules.Row, of files and scan. some_unread: a model couldn't be read, so a table that isn't among them may
        still be there. scan_unread: the same for the scanned models."""
        if self.places is None:
            return
        by_key = {r.key: r for r in rows if r.key}
        found = [self._fact(s, by_key, some_unread or scan_unread and ld.about(s.item).startswith("svc:")) for s in self.signed.found]
        found.sort(key=lambda f: (ld.STATES.index(f.state), not f.confirm, f.label, f.item))
        self.facts = ld.Facts(None, 0, tuple(found), self.settings["due_soon_days"])
        about: dict[str, list[ld.Fact]] = {}
        for f in found:
            about.setdefault(ld.about(f.item), []).append(f)
        for key, row in by_key.items():
            behind = self.places.behind(key)
            row.decisions = [f for f in found if ld.about(f.item) in behind]
            until = [f.expires_on for f in about.get(key, ()) if f.kind == ld.EXCEPTION and f.counts]
            row.accepted_until = until[0] if until and row.status == rules.FAILED else ""

    def _fact(self, s: ld.Signed, rows: dict, some_unread: bool) -> ld.Fact:
        key, d = ld.about(s.item), s.definition
        base = dict(item=s.item, kind=s.kind, label=rows[key].subject if key in rows else self.places.label(key),
                    signer_role=s.signer_role, signed_on=s.signed_on, signed_at=s.signed_at, times=s.times)
        if d is None:
            return ld.Fact(**base, state=ld.NEEDS_REVIEW, reasons=(s.why,))
        if s.kind == ld.EXCEPTION:
            state, reasons = self._exception_state(rows.get(key), d, key, some_unread)
            left = (dt.date.fromisoformat(d["expires_on"]) - self.today).days
            return ld.Fact(**base, state=state, reasons=tuple(reasons), words=d["reason"], expires_on=d["expires_on"],
                           ends_soon=state == ld.IN_USE and left <= self.settings["due_soon_days"])
        state, reasons, notes = self._judged[s.item]
        base |= dict(state=state, reasons=tuple(reasons), notes=tuple(notes), confirm=state == ld.IN_USE and (
            self.today - dt.date.fromisoformat(s.signed_on)).days >= self.settings["confirm_after_days"])
        if s.kind == ld.LINK:
            return ld.Fact(**base, words=d["note"], sources=tuple(self.places.label(k) for k in d["filled_from"]))
        return ld.Fact(**base, words=d["loaded_by"], source_kind=d["source_kind"], team=d["team"])

    def _exception_state(self, row, signed: dict, key: str, some_unread: bool) -> tuple[str, list[str]]:
        if self.today > dt.date.fromisoformat(signed["expires_on"]):
            return ld.ENDED, [f"its last day was {signed['expires_on']}"]
        if row is None:
            return (ld.CANT_CHECK, ["its model couldn't be read"]) if some_unread else (ld.NEEDS_REVIEW, ["the table isn't there any more"])
        if row.status == rules.PASSED:
            return ld.NOT_NEEDED, ["the table passes now: the exception can be withdrawn"]
        ends = stops(self.graph, key, self.max_hops)
        if row.status == rules.NOT_CHECKED or unread(ends):
            return ld.CANT_CHECK, ["the table's chain couldn't be read in full"]
        now, then = exception_now(self.built, row, ends, signed["reason"], signed["expires_on"])["table"], signed["table"]
        if now == then:
            return ld.IN_USE, []
        return ld.NEEDS_REVIEW, [words for part, words in (
            ("query", "its query changed"), ("stops_at", "its chain stops somewhere else"),
            ("lineage", f"its status was {then['lineage'].lower()} and is {now['lineage'].lower()}"),
            ("personal_location", "whether it uses a personal location changed")) if now[part] != then[part]]
