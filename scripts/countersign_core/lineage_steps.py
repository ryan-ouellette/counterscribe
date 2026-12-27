"""What to do about a table that couldn't be checked, for the web app's To do (docs/web_app.md). Text only, made from a row.

steps(row, explain)    what would let it be checked, one step for each place its chain stops; empty when there is none.
                       explain: the places whose loading the core would let someone explain now (lineage_signing.actions)
beside(row)            what else the row asks for, which doesn't let it be checked

Only a step that lineage_readers or lineage_signing would act on is given here: a declared source only where the reader looks for one, an
explanation only where the core allows it. A reason this file doesn't know has no step, and the screen says so. It never guesses.
"""

from __future__ import annotations

import re
from collections.abc import Collection

from .lineage_graph import UNKNOWN_END
from .lineage_rules import Reached, Row, cards
from .lineage_service import SCAN_TABLE
from .product import NAME as PRODUCT

SETTINGS = "governance/organization.yml"
READ_WAREHOUSE = "python scripts/scan_warehouse.py --read"
MOST_HOPS = 100                                          # the highest lineage.max_hops settings allow


def _declare(name: str, matches: str) -> str:
    return (f"Say what fills {name}: add it under lineage.declared_sources in {SETTINGS}:\n"
            "    - id: <short-name>\n      label: <what people call it>\n      kind: <for example nightly load>\n"
            f"      owner: <a team or role>\n      matches: [{matches}]")


def _table(name: str) -> str:
    return _declare(name, "{warehouse: <its name>, schema: <schema>, table: <table>}")


def _query(r: Reached) -> str:
    then = ". Then publish the model and scan it again" if r.node.kind == SCAN_TABLE else ""
    return f"Change the table's query so it reads a table, a view or a shared file directly: {PRODUCT} can't follow it as it is written{then}"


# The end's reason, and the step it asks for. The first that fits is used
_BY_REASON = (
    (r"names the table .* without its schema", lambda r: "Write the schema before the table's name in the query"),
    (r"matches more than one warehouse in settings", lambda r: f"Change sources under lineage.warehouses in {SETTINGS}, so only one warehouse matches this database"),
    (r"export records match the file", lambda r: "Keep one export record for this file, and take the others out"),
    (r"dbt items build a table of that name", lambda r: "Give each of these dbt items its own schema or alias, so only one builds this table. Then run dbt parse"),
    (r"the dbt manifest names .* but doesn't describe it", lambda r: "Make the dbt manifest again: run dbt parse"),
    (r"a table's own stage", lambda r: _declare("the stage", "{warehouse: <its name>, stage: '<the stage>'}")),
    (r"in another database, and settings give no exact server", lambda r: f"Give this warehouse its exact server under lineage.warehouses in {SETTINGS}"),
    (r"^reached .*; load records: ", lambda r: f"Fix the load records file that lineage.warehouses in {SETTINGS} names: Why says what is wrong with it"),
    (r"^reached .*; .*[Rr]un dbt parse", lambda r: "Make the dbt manifest again: run dbt parse"),
    (r"^the file .*; export records: ", lambda r: f"Fix the export records file that lineage.warehouses in {SETTINGS} names: Why says what is wrong with it"),
    (r"changed in the 2 days before the read", lambda r: f"Read the warehouse again 2 days after that change ({READ_WAREHOUSE})"),
    (r"it was last changed before the history|it was made before the history|of the history names? no|doesn't say when it was made or changed", lambda r: _table(r.node.label)),
    (r"^reached .*, a (?:view|materialized view|dynamic table|function|table function|synonym)\b.*; ", lambda r: _table(r.node.label)),
    (r"it's an external table", lambda r: _table(r.node.label)),
    (r"it's an? .*, and what one returns isn't recorded", lambda r: "Change the table's query so it reads a table or a view: what this returns isn't recorded"),
    (r"^it reads the model .*(?:which of its tables|is built from parts|are built from parts)", lambda r: "Change the query so it names one table of the other model"),
    (r"a name more than one model folder has", lambda r: "Rename one of the two model folders, so each has its own name"),
    (r"more than one scanned model could be", lambda r: "Give the two models in that workspace different names, then scan them again"),
    (r"which isn't in the scan", lambda r: "Let the Service scan read the other model's workspace, then scan again (python scripts/scan_service.py)"),
    (r"more than \d+ steps back", lambda r: "" if f"more than {MOST_HOPS} " in r.end.reason else f"Raise lineage.max_hops in {SETTINGS} (up to {MOST_HOPS})"),
    (r"^its sources refer to each other in a loop", lambda r: "Change one of the tables in the loop, so its data comes from outside the loop"),
    (r"^its formula names|^it has no formula", lambda r: "Fix the table's formula, so it names only tables, columns and measures the model has"),
    (r"can't be checked now: .*wasn't read in full", lambda r: f"Read the warehouse again ({READ_WAREHOUSE})"),
    (r"can't be checked now: .*refer to each other in a loop", lambda r: "Withdraw what was signed there, or change it: its sources refer to each other in a loop"),
    (r"^a stored procedure|^not a query|^no SQL statement|^unknown function|is built from parts|\(dynamic SQL\)|queries deep|refer to each other in a loop|isn't a query in this model|names no table"
     r"|no known source function|is handed to another function|can't be followed|isn't one .* knows|its SQL runs on|is read through"
     r"|the query's brackets don't match|refer to each other too many times|a step of the query|the query has a let|the query is nested too deeply|^the SQL\b", _query),
)
_MODEL = (
    (r"two model folders have this name", "Rename one of the two model folders, so each has its own name"),
    (r"of the model's files couldn't be read|^the model couldn't be read", "Run python scripts/scan_model.py --read: it says which file, and what is wrong with it. Fix that file"),
)
_NOT_THE_FOLDER = ("a name more than one model folder has", "more than one scanned model could be", "isn't in the scan")


def _one(r: Reached) -> list[str]:
    if r.end.gap and not any(words in r.end.reason for words in _NOT_THE_FOLDER) and (known := cards((r,), "somebody", {})):
        return known
    step = next((step(r) for reason, step in _BY_REASON if re.search(reason, r.end.reason)), "")
    return [step] if step else []


def steps(row: Row, explain: Collection[str]) -> list[str]:
    """One step a line, the settings' own lines below it."""
    if not row.reached:
        return [step for reason, step in _MODEL if any(re.search(reason, why) for why in row.reasons)][:1]
    out: list[str] = []
    for r in row.reached:
        if r.end.state == UNKNOWN_END:
            out += _one(r)
    out += [f"Or decide: someone who may decide for it can sign how {place} is loaded. See docs/lineage_decisions.md" for place in explain]
    return list(dict.fromkeys(out))


def beside(row: Row) -> list[str]:
    """What else the row asks for: a signed decision that needs a look, or an owner. None of it lets the table be checked."""
    about_the_gap = cards(row.reached, "somebody", {})
    return [c for c in row.todo if c not in about_the_gap and "can't be checked now" not in c]
