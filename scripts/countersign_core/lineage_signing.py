"""A person's side of a lineage gap (R-099): the tables that fill it, how it is loaded, or that a failed table is accepted until a date.

    load(project)          today's lineage, with what a decision needs to know about it
    to_sign(...)           one decision checked, and what the person reads before confirming; signing.plan_decision and commit write it
    decisions(...)         every signed decision and whether it counts today
    facts(...)             the same as plain values, for whoever shows them (lineage_decision.Facts)
    may_withdraw(...)      the person who signed, or anyone who may decide for that team today

Lineage and AI code never load this module: it reads the ledger. No decision changes a lineage result yet (R-099, commit 2).

A decision is signed only when all of this holds, checked in this order: decisions are switched on; the person's role may make this kind;
the place is one a person can speak for (never a personal location, never a query that couldn't be read); they may decide for its team;
the table can be read in full right now; and every model that reaches it is public and real. Signed text is kept in git, so a model that
isn't public can't have one. Made-up data is accepted in a test run in a temporary project only (pbi_links.stand_in_accepted).

"Today" is this computer's date, the same clock as signed_on: an exception counts through the end of its last day.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from . import ledger, lineage_decision as ld, lineage_rules, model_levels, pbi_links, rules, scan_store, snapshots
from .fingerprint import fingerprint
from .identity import IdentityError, Signer, identity_source
from .items import Item
from .ledger_store import ledger_store
from .lineage_graph import BROKEN_END, RECORDED, UNKNOWN_END, Node, trace
from .lineage_readers import PBI_TABLE, Warehouse
from .lineage_rules import NO_OWNER, LineageReport, Row
from .lineage_service import SCAN_TABLE
from .pbip_model import models_from_settings
from .project import Project
from .repo_addresses import is_reserved
from .service_rules import endorsement_of, level_of, load_rulebook
from .service_scan import IdentityPatterns, identity_patterns_for
from .settings import SettingsError, load_setting
from .warehouse import COUNTED, DYNAMIC, MADE_UP, PERSONAL_DATABASE, PRESENT, SYNONYM, VIEW, Name
from .warehouse_sql import OBJECTS

DECLARABLE = ("table", "file", "web", "share", "reader")          # what lineage.declared_sources could declare too (lineage_graph.End.gap)
PICKABLE = (*COUNTED, DYNAMIC, VIEW, SYNONYM)
PERSONAL = ("this is a personal location. Move the file to a shared place, or accept it as an exception: a personal location can't be "
            "linked or explained")
MADE_UP_DATA = "this data is made up, so nothing about it goes in a real ledger (test runs in a temporary project may sign it)"
MADE_UP_SIGNER = "this signer is made up (an example address), and signs only in tests and practice copies, never here"
NO_EFFECT = "it is recorded only: no decision changes a lineage result yet"
SAMPLE = 6                                           # affected tables listed before "and n more"


@dataclass(frozen=True)
class Wish:
    """What the person asked to sign, as they typed it."""
    kind: str                                        # one of ld.KINDS
    place: str                                       # the gap's name, or "Model / Table" for an exception
    sources: tuple[str, ...] = ()
    words: str = ""                                  # the note, the explanation or the reason
    source_kind: str = ""
    team: str = ""
    until: str = ""


@dataclass
class ToSign:
    """One decision, checked. Two of these are equal when the person would see and sign the same thing."""
    key: str                                         # the item, or what was typed when it isn't known
    today: dt.date
    label: str = ""
    item: Item | None = None
    status: str = ledger.UNSIGNED
    already: bool = False
    problems: list[str] = field(default_factory=list)
    not_checked: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    shown: list[str] = field(default_factory=list)


@dataclass
class Decision:
    fact: ld.Fact
    entry: dict
    definition: dict | None


@dataclass
class State:
    project: Project
    report: LineageReport
    today: dt.date
    settings: dict                                   # lineage.decisions
    owners: list[dict]                               # lineage.owners
    people: dict[str, Signer]
    patterns: IdentityPatterns
    problem: str | None = None                       # lineage couldn't be worked out at all
    rows: dict[str, Row] = field(default_factory=dict)                   # a Power BI table's node -> its row
    ends: dict[str, list[dict[str, str]]] = field(default_factory=dict)  # the same -> every place its chain stops
    reached_by: dict[str, list[Row]] = field(default_factory=dict)       # a node -> the tables that reach it
    warehouses: dict[str, Warehouse] = field(default_factory=dict)
    tables: dict[str, dict[str, Name | None]] = field(default_factory=dict)      # warehouse -> node -> the object there

    @property
    def graph(self):
        return self.report.built.graph

    @property
    def safe(self):
        return self.report.built.builder.safe


def this_day(now: dt.datetime | None = None) -> dt.date:
    """This computer's date, as signed_on has it. now: tests only; without a zone it is this computer's time."""
    return dt.date.today() if now is None else now.astimezone().date()


# ---------------------------------------------------------------- today's lineage

def load(project: Project, now: dt.datetime | None = None) -> State:
    """Raises SettingsError on a broken setting. Reads files on disk only."""
    block = load_setting(project, "lineage")
    report = lineage_rules.run(project, now.astimezone(dt.timezone.utc) if now else None)
    state = State(project, report, this_day(now), block["decisions"], block["owners"], _people(project), identity_patterns_for(project))
    if report.built is None:
        state.problem = report.problem or "lineage couldn't be worked out"
        return state
    builder = report.built.builder
    for row in report.rows + report.scan_rows:
        if row.key is None:
            continue
        state.rows[row.key] = row
        stops = {(r.node.key, r.end.state, r.end.gap) for r in trace(state.graph, row.key, block["max_hops"]).ends
                 if r.end.state in (BROKEN_END, UNKNOWN_END)}
        state.ends[row.key] = [dict(zip(("key", "state", "gap"), s)) for s in sorted(stops)]
        for node in _behind(state, row.key):
            state.reached_by.setdefault(node, []).append(row)
    for wh in builder.warehouses:
        state.warehouses[wh.name] = wh
        tables: dict[str, Name | None] = {}
        for name in wh.read.objects if wh.read is not None else ():
            tables[builder.node_key(wh, name)] = name
        if wh.reader == "none":
            for schema, name in {**wh.relations, **wh.loads}:
                tables[builder.node_key(wh, Name("", schema, name))] = Name("", schema, name)
        state.tables[wh.name] = tables
    return state


def _people(project: Project) -> dict[str, Signer]:
    try:
        return identity_source(project).people()
    except (IdentityError, OSError, ValueError):
        return {}                                     # a broken signers.yml stops signing, with its own message


def _behind(state: State, key: str, more: dict[str, list[str]] | None = None) -> set[str]:
    """Every node behind one, itself included. more: links people signed, which the graph doesn't hold."""
    seen, waiting = {key}, [key]
    while waiting:
        one = waiting.pop()
        for up in [*state.graph.upstream(one), *(more or {}).get(one, ())]:
            if up not in seen:
                seen.add(up)
                waiting.append(up)
    return seen


def warehouse_of(state: State, key: str) -> Warehouse | None:
    """The configured warehouse a node is in."""
    for name in sorted(state.warehouses, key=len, reverse=True):
        wh = state.warehouses[name]
        if key.startswith((f"wh:{name}:", f"stage:{name}:", f"file:{name}:")) or key in state.tables[name] \
                or key.startswith("dbt:") and any(state.report.built.builder._dbt_key(wh, uid) == key for uid in wh.nodes):
            return wh
    return None


def _label(state: State, key: str) -> str:
    """A name to show for a node, also for one that is gone."""
    node = state.graph.nodes.get(key)
    if node is not None:
        return node.label
    wh = warehouse_of(state, key)
    name = state.tables[wh.name].get(key) if wh is not None else None
    if name is not None:
        return state.safe(f"{name.schema}.{name.name}")
    return state.safe(key.split(":", 2)[2] if key.startswith(("wh:", "file:", "web:")) and key.count(":") >= 2 else key.partition(":")[2])


@dataclass(frozen=True)
class Stop:
    """What a place looks like today."""
    gap: str | None = None                           # one of DECLARABLE: a person can speak for it
    personal: bool = False
    recorded: bool = False                           # a system says what fills it
    declared: bool = False                           # settings declare it
    why: str = ""                                    # neither: why it can't be told


def stop_at(state: State, node: Node) -> Stop:
    ups = [state.graph.nodes[u] for u in state.graph.upstream(node.key)]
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


# ---------------------------------------------------------------- who may decide

def _teams(state: State, key: str, rows: list[Row]) -> list[str]:
    """Who speaks for a place. A Power BI table: its owner. A gap: the team lineage.owners names for it, and only that one, or the
    owner of any table that reaches it."""
    if key in state.rows:
        return [state.rows[key].owner]
    named = lineage_rules.named_owner(key, state.owners)
    return [named] if named else sorted({r.owner for r in rows})


def _listed(state: State, team: str) -> set[str]:
    """The signers settings list for an owner. Two declared sources can give a table two teams, shown with a comma between."""
    teams = state.settings["teams"]
    return {s for name in {team, *team.split(", ")} for s in teams.get(name, ())}


def _speaks_for(state: State, signer: str, key: str, rows: list[Row]) -> bool:
    if any(signer in _listed(state, team) for team in _teams(state, key, rows)):
        return True
    if key not in state.rows and lineage_rules.named_owner(key, state.owners):
        return False                                 # a warehouse table with an owner of its own: only that team
    entries = state.report.built.entries
    return any((entries.get(r.model_key) or {}).get("owner") == signer for r in rows)


def _role_problem(state: State, kind: str, role: str | None) -> str | None:
    allowed = state.settings["roles"][ld.SETTING[kind]]
    return None if role in allowed else (f"the role {role or '(none)'} may not sign {'an' if kind != ld.LINK else 'a'} {ld.WORDS[kind]} "
                                         f"(lineage.decisions.roles.{ld.SETTING[kind]})")


def _team_problem(state: State, signer: str, key: str, rows: list[Row]) -> str | None:
    if _speaks_for(state, signer, key, rows):
        return None
    teams = _teams(state, key, rows)
    if teams == [NO_OWNER]:
        return "no owner is set, so nobody may decide: add a line under lineage.owners, and its signers under lineage.decisions.teams"
    empty = not any(_listed(state, t) for t in teams)
    return f"it belongs to {' or '.join(teams)}, and " + ("no signer is listed for it" if empty else "you aren't listed for it") \
        + " (lineage.decisions.teams)"


def may_withdraw(project: Project, entry: dict, signer: str, now: dt.datetime | None = None) -> bool:
    """The person who signed, or anyone who may make this kind of decision for that team today. When the place is gone, what is
    left says who: the team lineage.owners names for it, the team in the explanation, or the owner of the table's model."""
    if entry.get("signer") == signer:
        return True
    try:
        state = load(project, now)
    except SettingsError:
        return False
    person = state.people.get(signer)
    if state.problem or person is None or _role_problem(state, entry["kind"], person.role):
        return False
    key = ld.about(entry["item"])
    rows = [state.rows[key]] if key in state.rows else state.reached_by.get(key, [])
    if rows:
        return _speaks_for(state, signer, key, rows)
    definition, _ = _signed_text(project, entry)
    teams = [lineage_rules.named_owner(key, state.owners) or (definition or {}).get("team") or ""]
    model = (state.report.built.entries.get(key.split(":")[1]) or {}).get("owner") if entry["kind"] == ld.EXCEPTION else None
    return signer == model or any(signer in _listed(state, t) for t in teams)


# ---------------------------------------------------------------- the text a person types

def reason_problems(project: Project, text: str) -> list[str]:
    """The reason for withdrawing a decision: the same rules."""
    return _text_problems(identity_patterns_for(project), _people(project), "the reason", text, ld.TEXT_CHARS)


def text_problems(state: State, what: str, text: str, chars: tuple[int, int] = ld.TEXT_CHARS) -> list[str]:
    return _text_problems(state.patterns, state.people, what, text, chars)


def _text_problems(patterns: IdentityPatterns, listed: dict[str, Signer], what: str, text: str, chars: tuple[int, int]) -> list[str]:
    """One line, no person in it. A message never repeats the text."""
    low, high = chars
    if any(ord(c) < 32 or c in "\x7f\x85\u2028\u2029" for c in text):
        return [f"{what} must be on one line"]
    if text != text.strip() or not low <= len(text) <= high:
        return [f"{what} must be {low} to {high} characters, with no space at either end"]
    people = [p for s in listed.values() for p in (s.id, s.name, s.email) if p]
    if patterns.found_in(text) or "@" in text and re.search(r"\S@\S", text) \
            or any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", text, re.I) for p in people):
        return [f"{what} names a person. Name a team or role instead"]
    return []


# ---------------------------------------------------------------- finding what a name means

def _same(typed: str, *names: str) -> bool:
    return typed.strip().casefold() in {n.casefold() for n in names if n}


def _ambiguous(typed: list[str]) -> str:
    return f"{len(typed)} places have that name: {'; '.join(sorted(typed))}. Use the text after the arrow"


def _find_gap(state: State, typed: str) -> tuple[Node | None, str | None]:
    """The place a typed name means, or why there is none."""
    found = []
    for key in sorted(state.reached_by):
        node = state.graph.nodes[key]
        if key not in state.rows and _same(typed, key, ld.GAP_PREFIX + key, node.label, node.label.partition(" in ")[0]):
            found.append(node)
    if len(found) > 1:                                # the same name as something recorded: the gap is the one that was meant
        found = [n for n in found if stop_at(state, n).gap or stop_at(state, n).personal] or found
    if len(found) > 1:
        return None, _ambiguous([f"{n.label} -> {n.key}" for n in found])
    if found:
        return found[0], None
    row = next((r for r in state.rows.values() if _same(typed, r.subject, r.key or "")), None)
    if row is not None and row.personal:
        return None, PERSONAL
    if row is not None:
        stops = [_label(state, e["key"]) for e in state.ends[row.key]]
        return None, "name the place where its chain stops, not the Power BI table" + (f": {'; '.join(stops)}" if stops else "")
    return None, "no table's chain reaches a place with that name (python scripts/scan_lineage.py --checks lists where each one stops)"


def _find_table(state: State, typed: str) -> tuple[Row | None, str | None]:
    found = [r for r in state.rows.values() if _same(typed, r.subject, r.key or "", ld.EXCEPTION_PREFIX + (r.key or ""))]
    if len(found) > 1:
        return None, _ambiguous([f"{r.subject} -> {r.key}" for r in found])
    return (found[0], None) if found else (None, "no table is called that: write it as \"Model / Table\"")


def _find_source(state: State, wh: Warehouse, typed: str) -> tuple[str | None, str | None, bool]:
    """(the node of a table picked in a link, why not, whether that is only because the warehouse couldn't be read)."""
    shown = state.safe(typed)
    if wh.reader != "none" and wh.read is None:
        return None, f"{wh.label} couldn't be read: {wh.read_problem}", True
    parts = [p.strip().strip('"`[]').casefold() for p in typed.split(".")]
    tables = state.tables[wh.name]
    found = [k for k, n in tables.items() if typed.strip().casefold() == k.casefold()
             or n is not None and parts in ([n.schema.casefold(), n.name.casefold()], list(n.low))]
    if len(found) > 1:
        return None, _ambiguous([f"{_label(state, k)} -> {k}" for k in found]), False
    if not found:
        unread = [d for d in wh.databases if wh.read.part(d, OBJECTS).state != PRESENT] if wh.read is not None else []
        if unread:
            return None, f"the list of tables in {wh.label} wasn't read in full", True
        return None, f"{wh.label} has no table called {shown}", False
    name = tables[found[0]]
    if state.patterns.found_in(name.name) or state.patterns.found_in(name.schema) \
            or wh.read is not None and wh.read.origin(name.database) == PERSONAL_DATABASE:
        return None, "a table picked is a personal location, so it can't be linked", False
    if wh.read is not None and wh.read.objects[name] not in PICKABLE:
        return None, f"{shown} is a {wh.read.objects[name]}, not a table or view", False
    return found[0], None, False


def _links_signed(project: Project, but: str) -> dict[str, list[str]]:
    """What the links signed before say: a gap -> the nodes that fill it. but: the item being signed."""
    out = {}
    for item, entry in latest_entries(project).items():
        if item != but and entry["action"] == "sign" and entry["kind"] == ld.LINK:
            definition, _ = _signed_text(project, entry)
            if definition is not None:
                out[ld.about(item)] = definition["filled_from"]
    return out


def _makes_loop(state: State, wh: Warehouse, gap: str, sources: list[str], signed: dict[str, list[str]]) -> bool:
    builder = state.report.built.builder
    waiting, seen = list(sources), set()
    while waiting:                                    # follow what is behind the tables picked, which no chain may reach yet
        key = waiting.pop()
        if key in seen:
            continue
        seen.add(key)
        name = state.tables[wh.name].get(key)
        if key not in state.graph.nodes and name is not None:
            builder.relation(wh, name.schema, name.name, database=name.database or None)
        for behind in _behind(state, key, signed) if key in state.graph.nodes else {key, *signed.get(key, ())}:
            if behind == gap:
                return True
            waiting.append(behind)
    return False


# ---------------------------------------------------------------- may it be signed at all

def _is_made_up(state: State, rows: list[Row]) -> bool:
    fixtures = (state.project.root / "fixtures").resolve()
    folders = {m.key: m.folder.resolve() for _, m in state.report.built.models}
    if any(r.key in state.rows and (r.model_key in folders and folders[r.model_key].is_relative_to(fixtures)
                                    or r.model_key not in folders and state.report.scanned and state.report.scanned.stand_in) for r in rows):
        return True
    names = {w["name"]: w for w in load_setting(state.project, "lineage.warehouses")}
    for key in {k for r in rows for k in _behind(state, r.key)}:
        wh = warehouse_of(state, key)
        if wh is None:
            continue
        entry = names[wh.name]
        files = [entry["dbt_manifest"], *(r["file"] for r in entry["load_records"]), *entry["export_records"]]
        if wh.reader != "none" and (entry["read"]["from"] == "recorded" or wh.read is not None and wh.read.how == MADE_UP) \
                or any(f and (state.project.root / f).resolve().is_relative_to(fixtures) for f in files):
            return True
    return False


def _scanned(state: State, rows: list[Row]) -> dict[str, dict]:
    """The scan's own record of each scanned model among the rows."""
    wanted = {r.model_key.rpartition(":")[2] for r in rows if r.model_key.startswith("svc:model:")}
    if not wanted:
        return {}
    saved = scan_store.load(state.project, state.report.scanned.run_id)
    return {f"svc:model:{str(d.get('id')).lower()}": d for w in (saved.get("result") or {}).get("workspaces") or []
            for d in w.get("datasets") or [] if str(d.get("id")).lower() in wanted}


def _content_problem(state: State, rows: list[Row], scanned: dict[str, dict]) -> str | None:
    """Why signed text about these tables can't be kept in git."""
    built = state.report.built
    public = model_levels.public_keys(state.project, models_from_settings(state.project), [m for _, m in built.models])
    if any(r.model_key.startswith("svc:model:") for r in rows):
        book = load_rulebook(state.project)
        public |= {k for k, d in scanned.items() if level_of(d, book)[0] == "public"}
    private = sorted({r.model for r in rows if r.model_key not in public})
    if private:
        more = f" and {len(private) - 3} more" if len(private) > 3 else ""
        return (f"it is used by {', '.join(private[:3])}{more}, which {'is' if len(private) == 1 else 'are'}n't public: signed text is kept in "
                "git, so only decisions about public models can be signed for now")
    return MADE_UP_DATA if _is_made_up(state, rows) and not pbi_links.stand_in_accepted(state.project) else None


# ---------------------------------------------------------------- one decision

def to_sign(state: State, wish: Wish, signer: Signer | None) -> ToSign:
    """One decision, checked. Writes nothing. The first rule that fails is the one shown."""
    result = ToSign("that place" if state.patterns.found_in(wish.place) else wish.place, state.today)
    if not state.settings["enabled"]:
        result.problems.append("decisions about lineage are switched off (lineage.decisions.enabled in organization.yml)")
    elif state.problem:
        result.not_checked.append(state.problem)
    elif signer is None:
        result.problems.append("who is signing isn't confirmed")
    elif is_reserved(signer.email.rpartition("@")[2]) and not pbi_links.stand_in_accepted(state.project):
        result.problems.append(MADE_UP_SIGNER)
    elif role := _role_problem(state, wish.kind, signer.role):
        result.problems.append(role)
    elif wish.kind == ld.EXCEPTION:
        _exception(state, wish, signer, result)
    else:
        _gap(state, wish, signer, result)
    if result.item is not None:
        _beside_the_last(state, result)
    return result


def _gap(state: State, wish: Wish, signer: Signer, result: ToSign) -> None:
    node, why = _find_gap(state, wish.place)
    if node is None:
        result.problems.append(why)
        return
    result.key, result.label = ld.GAP_PREFIX + node.key, node.label
    stop, rows = stop_at(state, node), state.reached_by[node.key]
    if stop.personal:
        result.problems.append(PERSONAL)
    elif stop.recorded or stop.declared:
        result.problems.append("nothing is missing there: " + ("a system records what fills it" if stop.recorded else "settings declare it"))
    elif stop.gap is None:
        result.not_checked.append(f"it can't be read in full now: {stop.why}")
    elif team := _team_problem(state, signer.id, node.key, rows):
        result.problems.append(team)
    elif content := _content_problem(state, rows, _scanned(state, rows)):
        result.problems.append(content)
    if result.problems or result.not_checked:
        return
    if wish.kind == ld.LINK:
        definition = _link(state, wish, node, stop.gap, result)
    else:
        result.problems += text_problems(state, "the explanation", wish.words) + text_problems(state, "the kind of source", wish.source_kind, (3, 60)) \
            + text_problems(state, "the team", wish.team, (2, 60))
        definition = ld.load_definition(node.key, node.kind, stop.gap, wish.words, wish.source_kind, wish.team)
        result.shown += [f"{node.label} is loaded by a person's word: \"{wish.words}\"", f"kind of source: {wish.source_kind}; team: {wish.team}"]
    if result.problems or result.not_checked or definition is None:
        result.shown = []
        return
    for r in rows[:SAMPLE]:
        result.shown.append(f"reached by {r.subject}: {r.lineage.lower()} now. Owner: {r.owner}")
    if len(rows) > SAMPLE:
        result.shown.append(f"and by {len(rows) - SAMPLE} more")
    result.item = Item(result.key, wish.kind, node.label, None, None, definition, [])


def _link(state: State, wish: Wish, node: Node, gap: str, result: ToSign) -> dict | None:
    wh = warehouse_of(state, node.key)
    if gap != "table" or wh is None:
        result.problems.append("only a table in a warehouse Countersign reads can be linked to other tables: explain how it's loaded instead")
        return None
    if not 1 <= len(wish.sources) <= ld.MAX_SOURCES:
        result.problems.append(f"pick 1 to {ld.MAX_SOURCES} tables it is filled from")
        return None
    sources = []
    for typed in wish.sources:
        key, why, unread = _find_source(state, wh, typed)
        if key is None:
            (result.not_checked if unread else result.problems).append(why)
        elif key == node.key:
            result.problems.append("a table can't be filled from itself")
        elif key in sources:
            result.problems.append(f"{_label(state, key)} is picked twice")
        else:
            sources.append(key)
    result.problems += text_problems(state, "the note", wish.words)
    if result.problems or result.not_checked:
        return None
    if _makes_loop(state, wh, node.key, sources, _links_signed(state.project, result.key)):
        result.problems.append("a table picked is itself built from this one, so the link would go round in a loop")
        return None
    result.shown += [f"{node.label} is filled from {', '.join(_label(state, k) for k in sources)}", f"note: \"{wish.words}\""]
    return ld.link_definition(node.key, node.kind, gap, sources, wish.words)


def _exception(state: State, wish: Wish, signer: Signer, result: ToSign) -> None:
    row, why = _find_table(state, wish.place)
    if row is None:
        result.problems.append(why)
        return
    result.key, result.label = ld.EXCEPTION_PREFIX + row.key, row.subject
    scanned = {}
    if team := _team_problem(state, signer.id, row.key, [row]):
        result.problems.append(team)
    elif row.status == rules.PASSED:
        result.problems.append("it passes, so there is nothing to accept")
    elif row.status == rules.NOT_CHECKED:
        result.problems.append("it couldn't be checked: only a table that failed can be accepted")
    elif _unread(state, row):
        result.not_checked.append("part of its chain couldn't be read now, so nobody can say what would be accepted")
    else:
        scanned = _scanned(state, [row])
        if any(endorsement_of(d) not in ("none", "promoted") for d in scanned.values()):
            result.problems.append("the model is certified: an exception on certified content needs a second approver, which isn't built yet "
                                   "(lineage.decisions.on_certified)")
        elif content := _content_problem(state, [row], scanned):
            result.problems.append(content)
    if not result.problems and not result.not_checked:
        result.problems += text_problems(state, "the reason", wish.words) + _until_problems(state, wish.until)
    if result.problems or result.not_checked:
        return
    result.shown += [f"accept {row.subject} until {wish.until}: {row.lineage.lower()}, and it still counts as failed",
                     f"reason: \"{wish.words}\"", "it ends at the end of that day, by this computer's date: the same clock as the signing date"]
    result.shown += [f"its chain stops at {_label(state, e['key'])}" for e in state.ends[row.key]]
    result.item = Item(result.key, ld.EXCEPTION, row.subject, None, None, _exception_now(state, row, wish.words, wish.until), [])


def _unread(state: State, row: Row) -> bool:
    return any(e["gap"] == "read" for e in state.ends[row.key])


def _until_problems(state: State, until: str) -> list[str]:
    try:
        last = dt.date.fromisoformat(until)
    except ValueError:
        last = None
    if last is None or last.isoformat() != until:
        return ["the end date must be a date such as 2027-03-26"]
    longest = state.settings["exception_max_days"]
    if not 1 <= (last - state.today).days <= longest:
        return [f"the end date must be from tomorrow to {(state.today + dt.timedelta(days=longest)).isoformat()} "
                f"(lineage.decisions.exception_max_days: {longest})"]
    return []


def _query(state: State, row: Row) -> str | None:
    """A fingerprint of a table's own query; None for one with a personal location, or when there is no query to see."""
    if row.personal or state.graph.nodes[row.key].personal:
        return None
    for _, model in state.report.built.models:
        for t in model.tables if model.key == row.model_key else ():
            if state.report.built.keys.get((model.key, t.name)) == row.key:
                return fingerprint({"queries": list(t.m_fingerprints), "formulas": list(t.expressions)})
    return state.graph.nodes[row.key].fingerprint     # a scanned table: its node's is of its query


def _exception_now(state: State, row: Row, reason: str, until: str) -> dict:
    return ld.exception_definition(row.key, row.lineage, _query(state, row), row.personal, state.ends[row.key], reason, until)


def _beside_the_last(state: State, result: ToSign) -> None:
    """What was signed for this item before."""
    last = latest_entries(state.project).get(result.key)
    if last is None:
        return
    if last["action"] == "revoke":
        result.status = ledger.REVOKED
        return
    same = last["fingerprint"] == result.item.fingerprint
    result.status = ledger.SIGNED if same else ledger.EDITED
    if same and (result.item.kind == ld.EXCEPTION or last["signed_on"] >= state.today.isoformat()):
        result.already = True
    elif same:
        result.notes.append(f"the same words were signed on {last['signed_on']}: signing again says they are still true")
    else:
        result.notes.append(f"it replaces the {ld.WORDS[last['kind']]} signed on {last['signed_on']}")


# ---------------------------------------------------------------- what is signed, and whether it counts today

def latest_entries(project: Project) -> dict[str, dict]:
    """The latest entry of every decision, both sections."""
    found = ledger.entries(ledger_store(project))
    gaps, exceptions = ledger.latest_by_item(found), ledger.latest_by_item(found, ledger.WAIVERS)
    return {k: e for k, e in {**{k: e for k, e in gaps.items() if k.startswith(ld.GAP_PREFIX)}, **exceptions}.items() if ld.is_decision(k)}


def _signed_text(project: Project, entry: dict) -> tuple[dict | None, str | None]:
    """(the signed definition, why it can't be used)."""
    try:
        definition = snapshots.read_snapshot(project, entry["fingerprint"])
    except snapshots.SnapshotError:
        return None, "its stored definition was altered"
    if definition is None:
        return None, "its stored definition is missing"
    if definition.get("kind") != entry["kind"] or definition.get("item") != entry["item"] \
            or entry["kind"] == ld.EXCEPTION and any(definition.get(f) != entry.get(f) for f in ("rule", "reason", "expires_on")):
        return None, "its stored definition doesn't say what its ledger entry says"
    return definition, None


def entry_problems(project: Project) -> list[str]:
    """Every exception in the ledger whose reason, rule or last day isn't what the signed definition holds. A missing or altered
    definition is reported by the snapshot check."""
    out = []
    for line in ledger_store(project).read_lines():
        e = line.entry
        if e and ledger.section_of(e) == ledger.WAIVERS and e.get("action") == "sign":
            try:
                definition = snapshots.read_snapshot(project, e.get("fingerprint"))
            except snapshots.SnapshotError:
                continue
            if definition is not None and any(definition.get(f) != e.get(f) for f in ("item", "rule", "reason", "expires_on")):
                out.append(f"line {line.number}: the exception's item, rule, reason or end date isn't what was signed")
    return out


def _why_none_counts(project: Project) -> str | None:
    store = ledger_store(project)
    if ledger.verify_chain(store) or ledger.verify_entries(store):
        return "the sign-off ledger has a problem (python scripts/sign.py verify)"
    return None if load_setting(project, "lineage.decisions.enabled") else "decisions are switched off (lineage.decisions.enabled)"


def decisions(project: Project, now: dt.datetime | None = None, state: State | None = None) -> tuple[str | None, int, list[Decision]]:
    """(why none counts, how many that leaves out, every signed decision as it stands today). Raises SettingsError on a broken
    setting. Lineage is worked out only when something is signed."""
    signed = {k: e for k, e in latest_entries(project).items() if e["action"] == "sign"}
    problem = _why_none_counts(project)
    if problem or not signed:
        return problem, len(signed), []
    state = state or load(project, now)
    if state.problem:
        return state.problem, len(signed), []
    times: dict[str, int] = {}
    for e in ledger.entries(ledger_store(project)):
        if e.get("action") == "sign" and ld.is_decision(e["item"]):
            times[e["item"]] = times.get(e["item"], 0) + 1
    found = [_judged(state, item, entry, times[item]) for item, entry in signed.items()]
    return None, 0, sorted(found, key=lambda d: (ld.STATES.index(d.fact.state), not d.fact.confirm, d.fact.label, d.fact.item))


def facts(project: Project, now: dt.datetime | None = None) -> ld.Facts:
    problem, ignored, found = decisions(project, now)
    return ld.Facts(problem, ignored, tuple(d.fact for d in found))


def _judged(state: State, item: str, entry: dict, times: int) -> Decision:
    key, definition, why = ld.about(item), *_signed_text(state.project, entry)
    base = dict(item=item, kind=entry["kind"], label=state.rows[key].subject if key in state.rows else _label(state, key),
                signer_role=entry["signer_role"], signed_on=entry["signed_on"], times=times)
    if definition is None:
        return Decision(ld.Fact(**base, state=ld.NEEDS_REVIEW, reasons=(why,)), entry, None)
    notes: list[str] = []
    if entry["kind"] == ld.EXCEPTION:
        verdict, reasons = _exception_state(state, key, definition)
        left = (dt.date.fromisoformat(definition["expires_on"]) - state.today).days
        base |= dict(words=definition["reason"], expires_on=definition["expires_on"],
                     ends_soon=verdict == ld.IN_USE and left <= state.settings["due_soon_days"])
    else:
        verdict, reasons = _gap_state(state, key, definition, notes)
        age = (state.today - dt.date.fromisoformat(entry["signed_on"])).days
        base |= dict(confirm=verdict == ld.IN_USE and age >= state.settings["confirm_after_days"])
        if entry["kind"] == ld.LINK:
            base |= dict(words=definition["note"], sources=tuple(_label(state, k) for k in definition["filled_from"]))
        else:
            base |= dict(words=definition["loaded_by"], source_kind=definition["source_kind"], team=definition["team"])
    return Decision(ld.Fact(**base, state=verdict, reasons=tuple(reasons), notes=tuple(notes)), entry, definition)


def _gap_state(state: State, key: str, signed: dict, notes: list[str]) -> tuple[str, list[str]]:
    node = state.graph.nodes.get(key)
    wh = warehouse_of(state, key)
    if node is None or key not in state.reached_by:
        if wh is not None and wh.reader != "none" and (wh.read is None or not wh.read.complete):
            return ld.CANT_CHECK, [f"{wh.label} couldn't be read in full"]
        return ld.NEEDS_REVIEW, ["no table's chain reaches it any more"]
    stop = stop_at(state, node)
    if stop.personal:
        return ld.NEEDS_REVIEW, ["it is a personal location now, which nobody can speak for"]
    if stop.recorded:
        return ld.NEEDS_REVIEW, ["a system now records what fills it, and that is used instead"]
    if stop.declared:
        notes.append("settings declare it too")
    elif stop.gap is None:
        return ld.CANT_CHECK, [stop.why]
    elif stop.gap != signed["gap"]["stops"] or node.kind != signed["gap"]["kind"]:
        return ld.NEEDS_REVIEW, ["what is missing there has changed"]
    if signed["kind"] == ld.LINK:
        return _sources_state(state, wh, key, signed["filled_from"])
    return ld.IN_USE, []


def _sources_state(state: State, wh: Warehouse | None, gap: str, sources: list[str]) -> tuple[str, list[str]]:
    if wh is None:
        return ld.NEEDS_REVIEW, ["its warehouse isn't in settings any more"]
    gone = [k for k in sources if k not in state.tables[wh.name]]
    if gone and wh.reader != "none" and (wh.read is None or any(wh.read.part(d, OBJECTS).state != PRESENT for d in wh.databases)):
        return ld.CANT_CHECK, [f"the list of tables in {wh.label} wasn't read in full"]
    if gone:
        return ld.NEEDS_REVIEW, [f"{_label(state, k)} is no longer in the warehouse" for k in gone]
    if _makes_loop(state, wh, gap, sources, _links_signed(state.project, ld.GAP_PREFIX + gap)):
        return ld.CANT_CHECK, ["its sources refer to each other in a loop"]
    return ld.IN_USE, []


def _exception_state(state: State, key: str, signed: dict) -> tuple[str, list[str]]:
    if state.today > dt.date.fromisoformat(signed["expires_on"]):
        return ld.ENDED, [f"its last day was {signed['expires_on']}"]
    row = state.rows.get(key)
    if row is None:
        unread = any(r.key is None for r in state.report.rows + state.report.scan_rows) or key.startswith("svc:") and (
            state.report.scanned is None or state.report.scanned.problem)
        return (ld.CANT_CHECK, ["its model couldn't be read"]) if unread else (ld.NEEDS_REVIEW, ["the table isn't there any more"])
    if row.status == rules.PASSED:
        return ld.NOT_NEEDED, ["the table passes now: the exception can be withdrawn"]
    if row.status == rules.NOT_CHECKED or _unread(state, row):
        return ld.CANT_CHECK, ["the table's chain couldn't be read in full"]
    now = _exception_now(state, row, signed["reason"], signed["expires_on"])["table"]
    then = signed["table"]
    if now == then:
        return ld.IN_USE, []
    reasons = [words for part, words in (("query", "its query changed"), ("stops_at", "its chain stops somewhere else"),
                                         ("lineage", f"its status was {then['lineage'].lower()} and is {now['lineage'].lower()}"),
                                         ("personal_location", "whether it uses a personal location changed")) if now[part] != then[part]]
    return ld.NEEDS_REVIEW, reasons
