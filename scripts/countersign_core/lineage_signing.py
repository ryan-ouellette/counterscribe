"""A person's side of a lineage gap (R-099): the tables that fill it, how it is loaded, or that a failed table is accepted until a date.

    load(project)          today's lineage, with what a decision needs to know about it
    to_sign(...)           one decision checked, and what the person reads before confirming; signing.plan_decision and commit write it
    signatures(...)        what is signed, as plain values, for lineage_rules.run: that works out whether each still counts
    decisions(...)         every signed decision, whether it counts today, and its ledger entry
    facts(...)             the same without the entry, for whoever shows them (lineage_decision.Facts)
    may_withdraw(...)      the person who signed, or anyone who may decide for that team today
    actions(...)           which decisions a table allows now, and why not: what a screen's buttons say. The same checks to_sign makes,
                           without the typed text, so a button and a signature can't disagree
    about_decision(...)    the same for a signed decision: withdrawing it, and signing it again
    to_withdraw(...)       one signed decision about to be taken back, checked, and what the person reads before confirming; signing.revoke writes it
    old_answers(...)       what was signed, as a form to fill in again, and which answer no longer fits
    withdrawn(...)         the decisions somebody took back
    tables_to_link(...), teams_to_name(...), days_to_accept(...)
                           what a form on a screen offers. to_sign judges what was filled in all the same
    seen_by(state, who)    the same for one person: State.sight says what of it they may see. load() works it out for whoever is asking (access.py)
    signs_on_a_screen(...) whether a screen may sign here: only in a practice copy that this same process made. Where people sign in to it, only somebody
                           who did, and each signature needs its own proof (signing.commit and revoke ask for it)
    roles_to_decide(...), roles_to_withdraw(...)
                           which of their roles whoever is asking could sign it in. With several, the person picks one, and nothing here does

Lineage and AI code never load this module: it reads the ledger. What a decision changes, and when it stops counting, is in
lineage_decided.py, which gets the signed text handed in.

A decision is signed only when all of this holds, checked in this order: decisions are switched on; the person's role may make this kind;
they may see all that it is about; the place is one a person can speak for (never a personal location, never a query that couldn't be read); they may
decide about its models and for its team; the table can be read in full right now; and every model that reaches it is public and real. Signed text is kept in git, so a model that
isn't public can't have one. Made-up data is accepted in two places only (_made_up_accepted): a test run in a temporary project, and a
practice copy that this same process made (practice.py).

A new decision is about lineage as it is with the ones that count, so a gap that only a link leads to can be answered too. Who may decide
never comes from a decision: they don't change who owns a table.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field, replace

from . import access, ledger, lineage_decision as ld, lineage_rules, lineage_seen, model_levels, pbi_links, practice, proofs, real_sign_in, rules, scan_store, snapshots, web_identity
from .identity import IdentityError, Signer, acting, identity_source, roles_to_sign_in
from .items import Item
from .ledger_store import ledger_store
from .lineage_decided import Places, exception_now, stop_at, stops, this_day, unread
from .lineage_graph import Node
from .lineage_readers import Warehouse
from .lineage_rules import NO_OWNER, LineageReport, Row
from .pbip_model import models_from_settings
from .product import NAME as PRODUCT
from .project import Project
from .repo_addresses import is_reserved
from .service_rules import endorsement_of, level_of, load_rulebook
from .service_scan import IdentityPatterns, identity_patterns_for
from .settings import SettingsError, load_setting
from .warehouse import COUNTED, DYNAMIC, MADE_UP, PERSONAL_DATABASE, PRESENT, SYNONYM, VIEW
from .warehouse_sql import OBJECTS

PICKABLE = (*COUNTED, DYNAMIC, VIEW, SYNONYM)
PERSONAL = ("this is a personal location. Move the file to a shared place, or accept it as an exception: a personal location can't be "
            "linked or explained")
MADE_UP_DATA = "this data is made up, so nothing about it goes in a real ledger (tests and practice copies may sign it)"
MADE_UP_SIGNER = "this signer is made up (an example address), and signs only in tests and practice copies, never here"
SOURCE_KINDS = ("file upload", "supplier file", "scheduled job", "shared file", "typed in by hand", "share from another company")   # offered, never required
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
    signs: list[str] = field(default_factory=list)   # the lines of shown that are the decision itself, not what is around it
    beside: dict[str, str] = field(default_factory=dict)     # a problem -> the field of Wish it is about, for a form

    def refuse(self, about: str, problems: list[str]) -> None:
        self.problems += problems
        self.beside |= dict.fromkeys(problems, about)


@dataclass(frozen=True)
class Withdrawal:
    """What the person asked to take back, and why."""
    item: str
    words: str = ""                                  # the reason


@dataclass
class ToWithdraw:
    """One withdrawal, checked. Two of these are equal when the person would see and withdraw the same thing."""
    item: str
    today: dt.date
    kind: str = ""
    fingerprint: str = ""
    said: str = ""                                   # the words that were signed
    signs: list[str] = field(default_factory=list)   # what is taken back, a line each
    notes: list[str] = field(default_factory=list)
    problems: list[tuple[str, str]] = field(default_factory=list)       # (the field of Withdrawal it is about or "", why not)


@dataclass(frozen=True)
class Old:
    """A signed decision as a filled-in form."""
    wish: Wish
    sources: tuple[tuple[str, str], ...] = ()        # the node and name of each table a link names, also one that is gone
    wrong: tuple[tuple[str, str], ...] = ()          # (the field of Wish, why its answer no longer fits)


@dataclass
class Decision:
    fact: ld.Fact
    entry: dict


@dataclass(frozen=True)
class No:
    """Why something can't be signed, in words that are safe to show."""
    words: str
    unread: bool = False                             # only because something couldn't be read now: not checked, not refused

    def add_to(self, result: ToSign) -> None:
        (result.not_checked if self.unread else result.problems).append(self.words)


@dataclass(frozen=True)
class Choice:
    """One place an action could be about."""
    label: str
    no: str = ""                                     # why not; empty when it is allowed
    key: str = ""                                    # its node: never shown


@dataclass(frozen=True)
class Action:
    kind: str                                        # one of ld.KINDS
    choices: tuple[Choice, ...] = ()
    no: str = ""                                     # why not, whatever the place

    @property
    def open(self) -> list[Choice]:
        """The places it could be signed about now."""
        return [c for c in self.choices if not c.no and not self.no]

    @property
    def allowed(self) -> bool:
        return bool(self.open)

    def why_not(self) -> list[str]:
        """Empty when it is allowed. With several places, each reason has its place."""
        if self.allowed:
            return []
        return [self.no] if self.no else [f"{c.label}: {c.no}" if len(self.choices) > 1 else c.no for c in self.choices]


@dataclass
class State:
    """report, rows, ends and reached_by hold everything there is, because a decision is judged on all of it. What may be shown is what sight lets through."""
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
    places: Places | None = None
    sight: lineage_seen.Sight = field(default_factory=lambda: lineage_seen.Sight(access.Asking(), False))      # nothing, until load() says what

    @property
    def graph(self):
        return self.report.built.graph

    @property
    def safe(self):
        return self.report.built.builder.safe


# ---------------------------------------------------------------- today's lineage

def load(project: Project, now: dt.datetime | None = None) -> State:
    """Raises SettingsError on a broken setting. Reads files on disk only."""
    who = access.asking(project)
    block = load_setting(project, "lineage")
    report = lineage_rules.run(project, now.astimezone(dt.timezone.utc) if now else None, decisions=signatures(project))
    state = State(project, report, this_day(now), block["decisions"], block["owners"], _people(project), identity_patterns_for(project))
    if report.built is None:
        state.problem = report.problem or "lineage couldn't be worked out"
        return seen_by(state, who)
    state.places = Places(report.built)
    for row in report.rows + report.scan_rows:
        if row.key is None:
            continue
        state.rows[row.key] = row
        state.ends[row.key] = stops(state.graph, row.key, block["max_hops"])
        for node in state.places.behind(row.key):
            state.reached_by.setdefault(node, []).append(row)
    return seen_by(state, who)


def seen_by(state: State, who: access.Asking) -> State:
    return replace(state, sight=lineage_seen.look(state.report, who))


def _people(project: Project) -> dict[str, Signer]:
    try:
        return identity_source(project).people()
    except (IdentityError, OSError, ValueError):
        return {}                                     # a broken signers.yml stops signing, with its own message


# ---------------------------------------------------------------- who may decide

def _teams(state: State, key: str, rows: list[Row]) -> list[str]:
    """Who speaks for a place. A Power BI table: its owner. A gap: the team lineage.owners names for it, and only that one, or the
    owner of any table that reaches it."""
    if key in state.rows:
        return [state.rows[key].owner]
    named = lineage_rules.named_owner(key, state.owners)
    return [named] if named else sorted({r.owner for r in rows})


def _listed(state: State, team: str) -> set[str]:
    """The signers and the groups that settings list for an owner. Two declared sources can give a table two teams, shown with a comma between."""
    teams = state.settings["teams"]
    return {s for name in {team, *team.split(", ")} for s in teams.get(name, ())}


def _on_the_list(state: State, signer: str, team: str) -> bool:
    """By their signer ID, or by a directory group that the sign-in service says they are in."""
    return any(signer == member or access.in_group(member, web_identity.current()) for member in _listed(state, team))


def _speaks_for(state: State, signer: str, key: str, rows: list[Row]) -> bool:
    if any(_on_the_list(state, signer, team) for team in _teams(state, key, rows)):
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


def _all_shown(state: State, key: str) -> bool:
    """Whether this person can see all that a decision about this place rests on and changes, and all that is signed about it now."""
    return state.sight.full or state.sight.whole(key) and all(lineage_seen.all_shown(f, state.sight) for f in state.report.decisions.found if ld.about(f.item) == key)


def _access_no(state: State, key: str, team=lambda: None) -> str:
    """Why this person may not decide about this place, from access.may_sign: seeing all of it, then its models, then its team."""
    return access.may_sign(state.sight.who, state.sight.place(key, team=team)) if _all_shown(state, key) else access.PART_HIDDEN


def roles_to_decide(state: State, kind: str) -> list[str]:
    return [r for r in roles_to_sign_in(state.project) if _role_problem(state, kind, r) is None]


def roles_to_withdraw(state: State, item: str) -> list[str]:
    """Whoever signed it takes it back in any role that signs. Anyone else in one that may make this kind of decision."""
    entry, roles = latest_entries(state.project).get(item), roles_to_sign_in(state.project)
    if entry is None or not roles:
        return []
    signer, _ = _signer_in(state, roles)
    return [r for r in roles if signer is not None and _may_withdraw(state, entry, signer.id, r)]


def may_withdraw(project: Project, entry: dict, signer: str, now: dt.datetime | None = None, role: str | None = None) -> bool:
    """role: the one they sign in, for somebody who signed in to the web app. Otherwise the one the organization lists for them.

    The person who signed, or anyone who may make this kind of decision for that team today. When the place is gone, what is
    left says who: the team lineage.owners names for it, the team in the explanation, or the owner of the table's model."""
    if entry.get("signer") == signer:
        return True
    try:
        state = load(project, now)
    except SettingsError:
        return False
    return _may_withdraw(state, entry, signer, role)


def _may_withdraw(state: State, entry: dict, signer: str, role: str | None = None) -> bool:
    if entry.get("signer") == signer:
        return True
    role = role or getattr(state.people.get(signer), "role", None)
    if state.problem or role is None or _role_problem(state, entry["kind"], role):
        return False
    key = ld.about(entry["item"])
    rows = [state.rows[key]] if key in state.rows else state.reached_by.get(key, [])
    if rows:
        return _speaks_for(state, signer, key, rows)
    definition, _ = _signed_text(state.project, entry)
    teams = [lineage_rules.named_owner(key, state.owners) or (definition or {}).get("team") or ""]
    model = (state.report.built.entries.get(key.split(":")[1]) or {}).get("owner") if entry["kind"] == ld.EXCEPTION else None
    return signer == model or any(_on_the_list(state, signer, t) for t in teams)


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
        found = [n for n in found if stop_at(state.graph, n).gap or stop_at(state.graph, n).personal] or found
    if len(found) > 1:
        return None, _ambiguous([f"{n.label} -> {n.key}" for n in found])
    if found:
        return found[0], None
    row = next((r for r in state.rows.values() if _same(typed, r.subject, r.key or "")), None)
    if row is not None and row.personal:
        return None, PERSONAL
    if row is not None:
        stops = [state.places.label(e["key"]) for e in state.ends[row.key]]
        return None, "name the place where its chain stops, not the Power BI table" + (f": {'; '.join(stops)}" if stops else "")
    return None, "no table's chain reaches a place with that name (python scripts/scan_lineage.py --checks lists where each one stops)"


def _find_table(state: State, typed: str) -> tuple[Row | None, str | None]:
    found = [r for r in state.rows.values() if _same(typed, r.subject, r.key or "", ld.EXCEPTION_PREFIX + (r.key or ""))]
    if len(found) > 1:
        return None, _ambiguous([f"{r.subject} -> {r.key}" for r in found])
    return (found[0], None) if found else (None, "no table is called that: write it as \"Model / Table\"")


def _find_source(state: State, wh: Warehouse, typed: str) -> tuple[str | None, str | None, bool]:
    """(the node of a table picked in a link, why not, whether that is only because the warehouse couldn't be read)."""
    shown = state.places.label(typed) if typed.startswith(f"wh:{wh.name}:") else state.safe(typed)       # a node's key is never shown
    if wh.reader != "none" and wh.read is None:
        return None, f"{wh.label} couldn't be read: {wh.read_problem}", True
    parts = [p.strip().strip('"`[]').casefold() for p in typed.split(".")]
    tables = state.places.tables[wh.name]
    found = [k for k, n in tables.items() if typed.strip().casefold() == k.casefold()
             or n is not None and parts in ([n.schema.casefold(), n.name.casefold()], list(n.low))]
    if len(found) > 1:
        return None, _ambiguous([f"{state.places.label(k)} -> {k}" for k in found]), False
    if not found:
        unread = [d for d in wh.databases if wh.read.part(d, OBJECTS).state != PRESENT] if wh.read is not None else []
        if unread:
            return None, f"the list of tables in {wh.label} wasn't read in full", True
        return None, f"{wh.label} has no table called {shown}", False
    no = _source_no(state, wh, found[0], shown)
    return (None, no, False) if no else (found[0], None, False)


def _source_no(state: State, wh: Warehouse, key: str, shown: str) -> str | None:
    """Why a table the warehouse has can't be picked for a link."""
    name = state.places.tables[wh.name][key]
    if state.patterns.found_in(name.name) or state.patterns.found_in(name.schema) \
            or wh.read is not None and wh.read.origin(name.database) == PERSONAL_DATABASE:
        return "a table picked is a personal location, so it can't be linked"
    if wh.read is not None and wh.read.objects[name] not in PICKABLE:
        return f"{shown} is a {wh.read.objects[name]}, not a table or view"
    return None


# ---------------------------------------------------------------- what a form on a screen offers

def tables_to_link(state: State, place: str, text: str = "") -> tuple[list[tuple[str, str]], str]:
    """(the node and name of each table that could fill this place, why the list may be short). text: words the name must have."""
    wh = state.places.warehouse_of(place)
    if wh is None:
        return [], ""
    if wh.reader != "none" and wh.read is None:
        return [], f"{wh.label} couldn't be read: {wh.read_problem}"
    words = text.casefold().split()
    named = ((key, state.places.label(key)) for key in state.places.tables[wh.name]
             if key != place and state.sight.offers(key) and _source_no(state, wh, key, "") is None)
    found = sorted(((key, name) for key, name in named if all(w in name.casefold() for w in words)), key=lambda f: (f[1].casefold(), f[0]))
    short = wh.read is not None and any(wh.read.part(d, OBJECTS).state != PRESENT for d in wh.databases)
    return found, f"The list of tables in {wh.label} wasn't read in full" if short else ""


def teams_to_name(state: State, key: str) -> list[str]:
    """The teams an explanation could name: the table's own first. Somebody who can't see everything gets the ones of the tables they do see."""
    row, teams = state.rows.get(key), state.settings["teams"]
    seen = [r for r in state.rows.values() if state.sight.row(r) and (state.sight.full or state.sight.whole(r.key))]
    known = {name for r in seen for name in (*r.owner.split(", "), *(f.team for f in r.decisions if _all_shown(state, ld.about(f.item))))}
    return list(dict.fromkeys([*([row.owner] if row and row.owner in teams and (state.sight.full or row.owner in known) else []),
                               *sorted(t for t in teams if state.sight.full or t in known)]))


def days_to_accept(state: State) -> tuple[dt.date, dt.date]:
    """The first and the last day an exception can be accepted until, by this computer's date."""
    return state.today + dt.timedelta(days=1), state.today + dt.timedelta(days=state.settings["exception_max_days"])


PRACTICE, REAL = "practice", "real"


def signs_where(project: Project) -> str:
    """Which kind of project a screen could sign in now: PRACTICE, REAL, or nothing. A screen can't tell a person from a program. So on a real project
    it only reads, unless this is a request of the web app that people sign in to, and everything that can be checked about the service holds."""
    if practice.made_here(project):
        return PRACTICE if web_identity.asked() or not practice.has_people(project) else ""
    return REAL if web_identity.asked() and not real_sign_in.why_not(project) else ""


def signs_on_a_screen(project: Project) -> bool:
    return bool(signs_where(project))


def why_not_this_proof(project: Project, proof: proofs.Proof) -> str:
    """Asked when something is signed, and never about an entry that is there already."""
    return real_sign_in.why_not_this(project, proof) or ("" if practice.made_here(project) else real_sign_in.why_not(project))


def _links_signed(project: Project, but: str) -> dict[str, list[str]]:
    """What the links signed before say: a gap -> the nodes that fill it. but: the item being signed."""
    out = {}
    for item, entry in latest_entries(project).items():
        if item != but and entry["action"] == "sign" and entry["kind"] == ld.LINK:
            definition, _ = _signed_text(project, entry)
            if definition is not None:
                out[ld.about(item)] = definition["filled_from"]
    return out


# ---------------------------------------------------------------- may it be signed at all

def _made_up_accepted(project: Project) -> bool:
    """Whether made-up data and a made-up signer may be used for a decision about a lineage gap. For nothing else: the made-up catalog and
    stand-in build results have their own rule, which a practice copy doesn't change."""
    return pbi_links.stand_in_accepted(project) or practice.made_here(project)


def _is_made_up(state: State, rows: list[Row]) -> bool:
    fixtures = (state.project.root / "fixtures").resolve()
    folders = {m.key: m.folder.resolve() for _, m in state.report.built.models}
    if any(r.key in state.rows and (r.model_key in folders and folders[r.model_key].is_relative_to(fixtures)
                                    or r.model_key not in folders and state.report.scanned and state.report.scanned.stand_in) for r in rows):
        return True
    names = {w["name"]: w for w in load_setting(state.project, "lineage.warehouses")}
    for key in {k for r in rows for k in state.places.behind(r.key)}:
        wh = state.places.warehouse_of(key)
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
    return MADE_UP_DATA if _is_made_up(state, rows) and not _made_up_accepted(state.project) else None


# ---------------------------------------------------------------- what stops a decision, before any text is typed

def _anyone_no(state: State, kind: str, signer: Signer | None) -> No | None:
    """What stops this person from making this kind of decision about anything."""
    if not state.settings["enabled"]:
        return No("decisions about lineage are switched off (lineage.decisions.enabled in organization.yml)")
    if state.problem:
        return No(state.problem, unread=True)
    if signer is None:
        return No("who is signing isn't confirmed")
    if is_reserved(signer.email.rpartition("@")[2]) and not _made_up_accepted(state.project):
        return No(MADE_UP_SIGNER)
    role = _role_problem(state, kind, signer.role)
    return No(role) if role else None


def _gap_no(state: State, node: Node, signer: Signer) -> No | None:
    """What stops a link or an explanation for this place."""
    stop, rows = stop_at(state.graph, node), state.reached_by[node.key]
    if not _all_shown(state, node.key):                  # before anything else is said about it
        return No(access.PART_HIDDEN)
    if stop.personal:
        return No(PERSONAL)
    if stop.recorded or stop.declared:
        return No("nothing is missing there: " + ("a system records what fills it" if stop.recorded else "settings declare it"))
    if stop.gap is None:
        return No(f"it can't be read in full now: {stop.why}", unread=True)
    said = _access_no(state, node.key, lambda: _team_problem(state, signer.id, node.key, rows)) or _content_problem(state, rows, _scanned(state, rows))
    return No(said) if said else None


def _link_no(state: State, node: Node) -> No | None:
    """What stops a link for a place that can be explained."""
    if stop_at(state.graph, node).gap != "table" or state.places.warehouse_of(node.key) is None:
        return No(f"only a table in a warehouse {PRODUCT} reads can be linked to other tables: explain how it's loaded instead")
    return None


def _exception_no(state: State, row: Row, signer: Signer) -> No | None:
    if no := _access_no(state, row.key, lambda: _team_problem(state, signer.id, row.key, [row])):
        return No(no)
    if row.status == rules.PASSED:
        return No("it passes, so there is nothing to accept")
    if row.status == rules.NOT_CHECKED:
        return No("it couldn't be checked: only a table that failed can be accepted")
    if unread(state.ends[row.key]):
        return No("part of its chain couldn't be read now, so nobody can say what would be accepted", unread=True)
    scanned = _scanned(state, [row])
    if any(endorsement_of(d) not in ("none", "promoted") for d in scanned.values()):
        return No("the model is certified: an exception on certified content needs a second approver, which isn't built yet "
                  "(lineage.decisions.on_certified)")
    content = _content_problem(state, [row], scanned)
    return No(content) if content else None


def _signer_now(state: State) -> tuple[Signer | None, str]:
    """(who is signing, why nobody is). Asked again each time, never kept."""
    who = acting(state.project)
    return (who.signer, "") if who.ok else (None, "; ".join(who.problems) or "no signer was found")


def _signer_in(state: State, roles: list[str]) -> tuple[Signer | None, str]:
    """The same, for somebody who signed in with several roles and hasn't picked one yet: judged in the first of these. For what a screen offers, never
    for what is signed."""
    roles = roles or roles_to_sign_in(state.project)
    if not web_identity.asked() or web_identity.chosen() or not roles:
        return _signer_now(state)
    with web_identity.using(roles[0]):
        return _signer_now(state)


def _place_no(state: State, kind: str, key: str, signer: Signer) -> str:
    node = state.graph.nodes.get(key)
    if node is None or key not in state.reached_by:
        return "no table's chain reaches it any more"
    no = _gap_no(state, node, signer) or (_link_no(state, node) if kind == ld.LINK else None)
    return no.words if no else ""


def actions(state: State, key: str | None) -> tuple[str, list[Action]]:
    """(why nobody can sign, the three decisions for one Power BI table). A link or an explanation is about each place where the table's
    chain stops, or where an owner's word already fills the gap. Writes nothing."""
    row, nobody = state.rows.get(key or ""), _signer_in(state, [])[1]
    out = []
    for kind in ld.KINDS:
        signer, _ = _signer_in(state, roles_to_decide(state, kind))
        if no := _anyone_no(state, kind, signer):
            out.append(Action(kind, no=nobody or no.words))
        elif row is None:
            out.append(Action(kind, no="its model couldn't be read, so nobody can say what is missing"))
        elif kind == ld.EXCEPTION:
            no = _exception_no(state, row, signer)
            out.append(Action(kind, (Choice(row.subject, no.words if no else "", row.key),)))
        else:
            out.append(_about_places(state, kind, row, signer))
    return nobody, out


def _about_places(state: State, kind: str, row: Row, signer: Signer) -> Action:
    places = [e["key"] for e in state.ends[row.key]] + [ld.about(f.item) for f in row.decisions if f.kind in ld.GAP_KINDS and f.counts]
    if not places:
        return Action(kind, no="nothing is missing: no branch of its chain stops")
    if set(places) == {row.key}:
        return Action(kind, no="its own query couldn't be followed, so no other place is missing a source")
    shown = [p for p in dict.fromkeys(places) if p != row.key and state.sight.node(p)]
    if not shown:                                    # every one of them is behind something this person can't see
        return Action(kind, no=access.PART_HIDDEN)
    return Action(kind, tuple(Choice(state.places.label(p), _place_no(state, kind, p, signer), p) for p in shown))


def _withdraw_no(state: State, entry: dict | None, signer: Signer | None, nobody: str) -> str:
    """Why this person can't withdraw what this entry signed. entry: the latest one for its item."""
    if signer is None:
        return nobody
    if entry is None or entry["action"] != "sign":
        return "it was withdrawn since this was read"
    if no := _access_no(state, ld.about(entry["item"])):
        return no
    return "" if _may_withdraw(state, entry, signer.id, signer.role) else "only the person who signed it, or a signer listed for its team, can (lineage.decisions.teams)"


def about_decision(state: State, fact: ld.Fact) -> tuple[str, str | None]:
    """(why this person can't withdraw it, why they can't sign it again): empty when they can, and None when nothing asks for signing it
    again. Writes nothing."""
    signer, nobody = _signer_in(state, roles_to_decide(state, fact.kind))
    withdraw = _withdraw_no(state, latest_entries(state.project).get(fact.item), signer, nobody)
    if not (fact.state in (ld.NEEDS_REVIEW, ld.ENDED) or fact.confirm or fact.ends_soon):
        return withdraw, None
    key = ld.about(fact.item)
    if no := _anyone_no(state, fact.kind, signer):
        return withdraw, nobody or no.words
    if fact.kind != ld.EXCEPTION:
        return withdraw, _place_no(state, fact.kind, key, signer)
    if key not in state.rows:
        return withdraw, "the table isn't there any more"
    no = _exception_no(state, state.rows[key], signer)
    return withdraw, no.words if no else ""


# ---------------------------------------------------------------- one decision

def to_sign(state: State, wish: Wish, signer: Signer | None) -> ToSign:
    """One decision, checked. Writes nothing. The first rule that fails is the one shown."""
    result = ToSign("that place" if state.patterns.found_in(wish.place) else wish.place, state.today)
    if no := _anyone_no(state, wish.kind, signer):
        no.add_to(result)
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
    rows = state.reached_by[node.key]
    if no := _gap_no(state, node, signer):
        no.add_to(result)
        return
    gap = stop_at(state.graph, node).gap
    if wish.kind == ld.LINK:
        definition = _link(state, wish, node, gap, result)
    else:
        result.refuse("words", text_problems(state, "the explanation", wish.words))
        result.refuse("source_kind", text_problems(state, "the kind of source", wish.source_kind, (3, 60)))
        result.refuse("team", text_problems(state, "the team", wish.team, (2, 60)))
        definition = ld.load_definition(node.key, node.kind, gap, wish.words, wish.source_kind, wish.team)
        result.shown += [f"How {node.label} is loaded, in the owner's words: \"{wish.words}\"", f"kind of source: {wish.source_kind}; team: {wish.team}"]
    if result.problems or result.not_checked or definition is None:
        result.shown = []
        return
    result.signs = list(result.shown)
    for r in rows[:SAMPLE]:
        result.shown.append(f"reached by {r.subject}: {r.lineage.lower()} now. Owner: {r.owner}")
    if len(rows) > SAMPLE:
        result.shown.append(f"and by {len(rows) - SAMPLE} more")
    result.item = Item(result.key, wish.kind, node.label, None, None, definition, [])


def _link(state: State, wish: Wish, node: Node, gap: str, result: ToSign) -> dict | None:
    if no := _link_no(state, node):
        no.add_to(result)
        return None
    wh = state.places.warehouse_of(node.key)
    if not 1 <= len(wish.sources) <= ld.MAX_SOURCES:
        result.refuse("sources", [f"pick 1 to {ld.MAX_SOURCES} tables it is filled from"])
    sources = []
    for typed in wish.sources[:ld.MAX_SOURCES]:
        key, why, unread = _find_source(state, wh, typed)
        if key is not None and not state.sight.offers(key):      # as if the warehouse didn't have it
            key, why, unread = None, f"{wh.label} has no table called that", False
        if key is None:
            result.not_checked += [why] if unread else []
            result.refuse("sources", [] if unread else [why])
        elif key == node.key:
            result.refuse("sources", ["a table can't be filled from itself"])
        elif key in sources:
            result.refuse("sources", [f"{state.places.label(key)} is picked twice"])
        else:
            sources.append(key)
    result.refuse("words", text_problems(state, "the note", wish.words))
    if result.problems or result.not_checked:
        return None
    if state.places.makes_loop(wh, node.key, sources, _links_signed(state.project, result.key)):
        result.refuse("sources", ["a table picked is itself built from this one, so the link would go round in a loop"])
        return None
    result.shown += [f"{node.label} is filled from {', '.join(state.places.label(k) for k in sources)}", f"note: \"{wish.words}\""]
    return ld.link_definition(node.key, node.kind, gap, sources, wish.words)


def _exception(state: State, wish: Wish, signer: Signer, result: ToSign) -> None:
    row, why = _find_table(state, wish.place)
    if row is None:
        result.problems.append(why)
        return
    result.key, result.label = ld.EXCEPTION_PREFIX + row.key, row.subject
    if no := _exception_no(state, row, signer):
        no.add_to(result)
    else:
        result.refuse("words", text_problems(state, "the reason", wish.words))
        result.refuse("until", _until_problems(state, wish.until))
    if result.problems or result.not_checked:
        return
    result.shown += [f"accept {row.subject} until {wish.until}: {row.lineage.lower()}, and it still counts as failed",
                     f"reason: \"{wish.words}\"", "it ends at the end of that day, by this computer's date: the same clock as the signing date"]
    result.signs = list(result.shown)
    result.shown += [f"its chain stops at {state.places.label(e['key'])}" for e in state.ends[row.key]]
    result.item = Item(result.key, ld.EXCEPTION, row.subject, None, None, exception_now(state.report.built, row, state.ends[row.key], wish.words, wish.until), [])


def _until_problems(state: State, until: str) -> list[str]:
    try:
        last = dt.date.fromisoformat(until)
    except ValueError:
        last = None
    if last is None or last.isoformat() != until:
        return ["the end date must be a date such as 2027-03-26"]
    first, latest = days_to_accept(state)
    if not first <= last <= latest:
        return [f"the end date must be from tomorrow to {latest.isoformat()}, at most {state.settings['exception_max_days']} days from today"]
    return []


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


# ---------------------------------------------------------------- taking one back, and signing one again

def to_withdraw(state: State, wish: Withdrawal, signer: Signer | None) -> ToWithdraw:
    """One withdrawal, checked. Writes nothing. signing.revoke asks the same again before it writes."""
    result = ToWithdraw(wish.item, state.today)
    entry = latest_entries(state.project).get(wish.item)
    fact = next((f for f in state.report.decisions.found if f.item == wish.item), None)
    no = _withdraw_no(state, entry, signer, "who is signing isn't confirmed")
    if not no and fact is None:                       # the ledger or the settings leave every decision out
        no = f"it can't be shown now: {state.problem or state.report.decisions.problem or 'it was withdrawn since this was read'}"
    if no:
        result.problems.append(("", no))
        return result
    result.problems += [("words", p) for p in text_problems(state, "the reason", wish.words)]
    result.kind, result.fingerprint, result.said = fact.kind, entry["fingerprint"], fact.words
    result.signs.append({ld.LINK: f"{fact.label} is filled from {', '.join(fact.sources)}" if fact.sources else f"The link for {fact.label}",
                         ld.LOAD: f"How {fact.label} is loaded: {fact.source_kind}; team: {fact.team}" if fact.source_kind else f"How {fact.label} is loaded",
                         ld.EXCEPTION: f"{fact.label} is accepted until {fact.expires_on}" if fact.expires_on else f"The exception for {fact.label}"}[fact.kind])
    if fact.words:
        result.signs.append(f"\"{fact.words}\"")
    result.signs += [f"signed by a {fact.signer_role or 'signer whose role was not recorded'} on {fact.signed_on}", f"reason for withdrawing it: \"{wish.words}\""]
    if not fact.counts:
        result.notes.append(f"it counts for nothing now ({fact.state}), so no status depends on it")
    return result


def signed_sources(state: State, place: str) -> list[tuple[str, str]]:
    """The node and name of each table that the link signed for this place names, also one the warehouse doesn't have any more."""
    return [(key, state.places.label(key)) for key in _links_signed(state.project, "").get(place, ()) if state.sight.offers(key)]


def old_answers(state: State, item: str) -> Old | None:
    """What was signed, as the form it came from, with every answer that to_sign wouldn't take today. None when it isn't signed now."""
    entry = latest_entries(state.project).get(item)
    if entry is None or entry["action"] != "sign":
        return None
    kind, key = entry["kind"], ld.about(item)
    d, _ = _signed_text(state.project, entry)
    if d is None:
        return Old(Wish(kind, key))                   # nothing to fill in: its stored text can't be used
    if not _all_shown(state, key):
        return Old(Wish(kind, key))
    wish = Wish(kind, key, tuple(d.get("filled_from", ())), d.get("note") or d.get("loaded_by") or d.get("reason") or "", d.get("source_kind", ""),
                d.get("team", ""), d.get("expires_on", ""))
    found = to_sign(state, wish, _signer_in(state, roles_to_decide(state, kind))[0])
    wrong = [(found.beside[p], p) for p in found.problems if p in found.beside]
    if kind == ld.LOAD and wish.team not in teams_to_name(state, key):
        wrong.append(("team", f"{wish.team} isn't a team in the settings any more. Choose another"))
        wish = replace(wish, team="")
    if kind == ld.EXCEPTION and found.already:        # the same words until the same day change nothing
        wrong.append(("until", "this is the day it ends now. Pick a later one"))
    return Old(wish, tuple((k, state.places.label(k)) for k in wish.sources), tuple(wrong))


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


def signatures(project: Project, proofs_elsewhere: bool = False) -> ld.Signatures:
    """What is signed about lineage gaps, as plain values for lineage_rules.run. Raises SettingsError on a broken setting. One whose proof is missing or doesn't
    match stops counting until it is back. proofs_elsewhere: only sign.py verify on a copy from git, where a missing one is not checked."""
    signed = {k: e for k, e in latest_entries(project).items() if e["action"] == "sign"}
    if problem := _why_none_counts(project):
        return ld.Signatures(problem, len(signed))
    times: dict[str, int] = {}
    for e in ledger.entries(ledger_store(project)) if signed else ():
        if e.get("action") == "sign" and ld.is_decision(e["item"]):
            times[e["item"]] = times.get(e["item"], 0) + 1
    found = []
    for item, e in sorted(signed.items()):
        definition, why = _signed_text(project, e)
        if not why and (no := proofs.why_not(project, e)) and not (proofs_elsewhere and no == proofs.MISSING):
            definition, why = None, no
        found.append(ld.Signed(item, e["kind"], definition, why or "", e["signer_role"], e["signed_on"], e["signed_at"], times[item]))
    return ld.Signatures(found=tuple(found))


def decisions(project: Project, now: dt.datetime | None = None) -> tuple[ld.Facts, list[Decision]]:
    """(the facts, each one beside its ledger entry). Raises SettingsError on a broken setting."""
    found = facts(project, now)
    entries = latest_entries(project) if found.found else {}
    return found, [Decision(f, entries[f.item]) for f in found.found]


def tables_of(state: State, item: str) -> list[str]:
    """The Power BI tables a decision is about today, as far as this person may see them: the table itself, or every table whose chain reaches the place."""
    key = ld.about(item)
    found = [key] if key in state.rows else sorted({r.key for r in state.reached_by.get(key, ())}, key=lambda k: state.rows[k].subject.lower())
    return [k for k in found if state.sight.node(k)]


def withdrawn(state: State) -> list[ld.Fact]:
    """The decisions whose latest entry takes them back, the newest first. words: the reason given."""
    def label(key: str) -> str:
        return state.rows[key].subject if key in state.rows else state.places.label(key) if state.places else "a place that isn't known now"
    found = [e for e in latest_entries(state.project).values() if e["action"] == "revoke"]
    facts = [ld.Fact(e["item"], e["kind"], label(ld.about(e["item"])), ld.WITHDRAWN, words=e.get("reason", ""), signer_role=e.get("signer_role", ""), signed_on=e["signed_on"], signed_at=e["signed_at"])
             for e in sorted(found, key=lambda e: (e["signed_on"], e["signed_at"]), reverse=True)]
    return [seen for f in facts if (seen := lineage_seen.fact(f, state.sight)) is not None]


def decided(state: State) -> list[ld.Fact]:
    """Every decision that is signed now, as this person may read it."""
    return [seen for f in state.report.decisions.found if (seen := lineage_seen.fact(f, state.sight)) is not None]


def facts(project: Project, now: dt.datetime | None = None, proofs_elsewhere: bool = False) -> ld.Facts:
    """Lineage is worked out only when something is signed."""
    signed = signatures(project, proofs_elsewhere)
    if signed.problem or not signed.found:
        return ld.Facts(signed.problem, signed.ignored)
    return lineage_rules.run(project, now.astimezone(dt.timezone.utc) if now else None, decisions=signed).decisions
