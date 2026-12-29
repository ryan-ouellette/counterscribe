"""Made-up warehouse answers for the lineage tests and safety checks (lineage step L2). Nothing here connects to anything."""

from __future__ import annotations

import json
from pathlib import Path

from tests import fake_lineage as fl
from tests import support  # noqa: F401  puts scripts/ on the path

from countersign_core.warehouse_sql import SNOWFLAKE, SQLSERVER  # noqa: E402

READ = {"from": "recorded", "recorded": "records/warehouse", "address": None, "databases": ["DW"], "secret": None, "max_rows": 1000,
        "max_procedures": 50, "max_age_hours": 24}
WAREHOUSE = {**fl.WAREHOUSE, "reader": "sqlserver", "read": READ}
AT = "2026-01-02T00:00:00Z"
PLANTED = ("planted-code-5521", "planted-literal-5522", "planted-message-5523", "planted.person")


def rows(part: str, found: list[list], planted: bool = False) -> dict:
    """An answer with exactly the columns the statement asks for; planted: and three more that nobody asked for."""
    columns = list(SQLSERVER[part].columns)
    if planted:
        columns = ["definition", *columns, "query_text", "modified_by"]
        found = [[PLANTED[0], *r, PLANTED[1], PLANTED[3]] for r in found]
    return {"columns": columns, "rows": found}


def dep(view: str, target: str, server=None, caller=False, ambiguous=False, found=1) -> list:
    """dbo.View reads [database.]schema.name; ".name" has no schema."""
    schema, name = view.split(".")
    parts = target.split(".")
    database = parts.pop(0) if len(parts) == 3 else None
    return [schema, name, server, database, parts[0] or None, parts[1], caller, ambiguous, found]


def database(tables=(), views: dict[str, list] | None = None, procedures: dict[str, list[str] | dict] | None = None,
             synonyms: dict[str, str] | None = None, others=(), planted: bool = False) -> dict:
    """views: {"dbo.V": ["dbo.T", or a row from dep()]}. procedures: {"dbo.p": the tables its code changes, or a whole answer}."""
    views, procedures, synonyms = views or {}, procedures or {}, synonyms or {}
    objects = [[*n.split("."), "U"] for n in tables] + [[*n.split("."), "V"] for n in views] + \
        [[*n.split("."), "P"] for n in procedures] + [[*n.split("."), "SN"] for n in synonyms] + [list(o) for o in others]
    builders = {}
    for name, changed in procedures.items():
        schema, own = name.split(".")
        builders[f"[{schema}].[{own}]"] = changed if isinstance(changed, dict) else rows("possible_builders", [
            [t.split(".")[0] if t.count(".") == 2 else None, t.split(".")[-2] or None, t.split(".")[-1], False, True] for t in changed],
            planted)
    return {"objects": rows("objects", objects, planted),
            "dependencies": rows("dependencies", [r if isinstance(r, list) else dep(v, r) for v, found in views.items() for r in found],
                                 planted),
            "synonyms": rows("synonyms", [[*n.split("."), base] for n, base in synonyms.items()], planted),
            "possible_builders": builders}


def write(root: Path, databases: dict[str, dict], folder: str = "records/warehouse", read_at: str = AT, reader: str = "sqlserver") -> None:
    fl.write(root / folder / "answers.json", json.dumps({"reader": reader, "read_at": read_at, "databases": databases}))


# ---------------------------------------------------------------- Snowflake

SNOW_SERVER = "acme.snowflake.example"
SNOW_READ = {"from": "recorded", "recorded": "records/warehouse", "address": None, "databases": ["DW", "SHARED"], "secret": None,
             "through": "views", "warehouse": None, "role": None, "history_days": 90, "max_rows": 1000, "max_age_hours": 24}
SNOW = {**fl.WAREHOUSE, "reader": "snowflake", "sources": [{"type": "Snowflake", "server": SNOW_SERVER}], "read": SNOW_READ}
SNOW_AT = "2026-06-01T00:00:00Z"
IN_WINDOW, BEFORE, JUST_NOW = "2026-04-01T00:00:00Z", "2025-01-01T00:00:00Z", "2026-05-31T12:00:00Z"
USER = "planted.person (User stage)"
# How a real account's history of loads writes a user's own stage and a named one: with an ID, never a name. Made-up IDs.
USER_PATH, STAGE_ID, OTHER_ID = "users/123456789/", "stages/0a1b2c3d-1111-2222-3333-444455556666/", "stages/0a1b2c3d-1111-2222-3333-444455557777/"


def sf(item: str, schema: str = "dbo", database: str = "DW") -> str:
    return (f'Snowflake.Databases("{SNOW_SERVER}", "WH"){{[Name="{database}",Kind="Database"]}}[Data]{{[Name="{schema}",Kind="Schema"]}}[Data]'
            f'{{[Name="{item}",Kind="Table"]}}[Data]')


def snow_rows(part: str, found: list[list], planted: bool = False) -> dict:
    columns = list(SNOWFLAKE[part].columns)
    if planted:
        columns = ["query_text", *columns, "first_error_message", "user_name"]
        found = [[PLANTED[0], *r, PLANTED[2], PLANTED[3]] for r in found]
    return {"columns": columns, "rows": found}


def full(name: str) -> list[str]:
    """dbo.T is DW.dbo.T."""
    parts = name.split(".")
    return parts if len(parts) == 3 else ["DW", *parts]


def account(tables=(), views: dict[str, list[str]] | None = None, writes=(), loads=(), dynamic: dict[str, list[str]] | None = None,
            others=(), dates: dict[str, tuple[str, str]] | None = None, shares=("SHARED",), planted: bool = False) -> dict:
    """views, dynamic: {"dbo.V": what it reads}. writes: (target, source or None[, source domain]). loads: (table, stage).
    dates: {table: (created, last altered)}, both inside the history unless given. others: (name, kind)."""
    views, dynamic, dates = views or {}, dynamic or {}, dates or {}
    listed = [(n, "BASE TABLE", "NO") for n in tables] + [(n, "VIEW", "NO") for n in views] + \
        [(n, "BASE TABLE", "YES") for n in dynamic] + [(n, kind, "NO") for n, kind in others]
    reads = [[*full(v), "DYNAMIC TABLE" if v in dynamic else "VIEW", *full(s), "TABLE"] for v, found in {**views, **dynamic}.items() for s in found]
    lines = []
    for target, source, *domain in writes:
        named = source if source is None or domain and domain[0] == "Stage" else ".".join(full(source))
        lines.append([".".join(full(target)), "Table", named, (domain or ["Table"])[0] if source else None, 3, IN_WINDOW])
    return {"objects": snow_rows("objects", [[*full(n), kind, dyn, *dates.get(n, (IN_WINDOW, IN_WINDOW))] for n, kind, dyn in listed], planted),
            "databases": snow_rows("databases", [["DW", "STANDARD"], *([s, "IMPORTED DATABASE"] for s in shares)], planted),
            "dependencies": snow_rows("dependencies", reads, planted), "writes": snow_rows("writes", lines, planted),
            "loads": snow_rows("loads", [[*full(t), stage, 2, IN_WINDOW] for t, stage in loads], planted)}


def names_written(sql: str, target: dict, source: dict) -> tuple[str | None, str | None]:
    return line_written(sql, target, source)[::2]


def line_written(sql: str, target: dict, source: dict) -> tuple[str | None, ...]:
    """What a writes statement really gives as (target_name, target_domain, source_name, source_domain) for one line of ACCESS_HISTORY:
    its own expressions, run in DuckDB. target, source: the fields Snowflake's lists hold. A list becomes text as Snowflake writes it."""
    import re
    import duckdb
    import sqlglot
    from sqlglot import exp
    asked = ("target_name", "target_domain", "source_name", "source_domain")
    flat = sqlglot.parse_one(re.sub(r"\b([mb])\.value:(\w+)::varchar", r"\1_\2", sql), read="snowflake")
    found = {a.alias: a.this.sql("duckdb") for a in flat.find_all(exp.Alias)
             if a.alias in asked and any(c.name.startswith(("m_", "b_")) for c in a.find_all(exp.Column))}
    fields = ("objectName", "objectDomain", "stageKind", "location", "locations")
    row = ", ".join(f"?::varchar AS {side}_{f}" for side in "mb" for f in fields)
    with duckdb.connect() as db:
        return db.execute(f"SELECT {', '.join(found[a] for a in asked)} FROM (SELECT {row})",
                          [json.dumps(v, separators=(",", ":")) if isinstance(v, list) else v
                           for held in (target, source) for v in map(held.get, fields)]).fetchone()


def stage_loaded(sql: str, location: str) -> str:
    """What a loads statement really gives as the stage of one line of COPY_HISTORY: its own expression, run in DuckDB."""
    import duckdb
    import sqlglot
    from sqlglot import exp
    found = [a.this.sql("duckdb") for a in sqlglot.parse_one(sql, read="snowflake").find_all(exp.Alias)
             if a.alias == "stage" and any(c.name == "stage_location" for c in a.find_all(exp.Column))]
    assert len(found) == 1, "one expression makes the stage"
    with duckdb.connect() as db:
        return db.execute(f"SELECT {found[0]} FROM (SELECT ?::varchar AS stage_location)", [location]).fetchone()[0]


def write_account(root: Path, answers: dict, folder: str = "records/warehouse", read_at: str = SNOW_AT) -> None:
    fl.write(root / folder / "answers.json", json.dumps({"reader": "snowflake", "read_at": read_at, "account": answers}))


# ---------------------------------------------------------------- files an admin exported

def saved_by_admin(entry: dict) -> dict:
    """The same warehouse, read through saved reads."""
    return {**entry, "read": {**entry["read"], "from": "saved", "recorded": None}}


def exported(entry: dict, answers: dict, at: str) -> dict[tuple[str, str], list[list[str]]]:
    """What running the printed SQL would give: {(part, database): the header and every row, as text}. at: the warehouse's clock."""
    from countersign_core.warehouse_sql import exports_for
    held = answers.items() if entry["reader"] == "sqlserver" else [("", answers)]
    out = {}
    for database_name, parts in held:
        for part, export in exports_for(entry).items():
            given = parts[part]
            columns, wanted = given["columns"], export.columns[4:]
            found = [[r[columns.index(c)] for c in wanted] for r in given["rows"]]
            about = [export.asked, database_name, at, str(len(found))]
            empty = [0 if c in ("is_caller_dependent", "is_ambiguous", "found", "writes", "files") else None for c in wanted]
            out[part, database_name] = [list(export.columns), *(
                [*about, *("" if v is None else str(int(v)) if isinstance(v, (bool, int)) else v for v in r)]
                for r in found[:entry["read"]["max_rows"] + 1] or [empty])]
    return out


def save_export(folder: Path, files: dict[tuple[str, str], list[list[str]]], tool: str = "powershell") -> None:
    """powershell: every value quoted, a byte order mark. ssms: quotes only where they are needed. snowflake: column names in capitals."""
    import csv
    folder.mkdir(parents=True, exist_ok=True)
    for (part, database_name), lines in files.items():
        with open(folder / f"{database_name}-{part}.csv", "w", encoding="utf-8-sig" if tool == "powershell" else "utf-8", newline="") as f:
            out = csv.writer(f, quoting=csv.QUOTE_ALL if tool == "powershell" else csv.QUOTE_MINIMAL,
                             lineterminator="\n" if tool == "snowflake" else "\r\n")
            out.writerows([[c.upper() for c in lines[0]], *lines[1:]] if tool == "snowflake" else lines)
