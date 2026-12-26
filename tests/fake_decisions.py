"""The demo project in a temporary folder, ready for decisions about its lineage gaps (R-099): the Contoso models public, the made-up
people and their teams from fixtures/lineage/contoso/decisions.json, and a ledger of its own. The real ledger is never opened for
writing: Project below is always the copy."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import yaml

from tests.support import ROOT, demo_copy

from countersign_core import lineage_signing as ls, settings_edit
from countersign_core.identity import GitIdentity
from countersign_core.signing import commit, plan_decision

PLANNED = json.loads((ROOT / "fixtures" / "lineage" / "contoso" / "decisions.json").read_text(encoding="utf-8"))
OWNER, ANALYST, PRODUCT = "contoso-owner", "contoso-analyst", "contoso-product"
WHO = {k: GitIdentity(v["name"], v["email"]) for k, v in PLANNED["signers"].items()}
PAT = GitIdentity("Pat Real", "@".join(("pat", "contoso.test")))          # not a made-up address: joined here, so it is written nowhere
PEOPLE_AND_PAT = {"signers": {**PLANNED["signers"], "pat-real": {"name": PAT.name, "email": PAT.email, "role": "Business Owner"}}}
NAMES_A_PERSON = ("Ask planted.person@contoso.example about it", "Loaded by Contoso Analyst every month", "Loaded by contoso-analyst every month",
                  r"Copied from C:\Users\planted\Desktop every day", "Kept at contoso-my.sharepoint.com/personal/planted_person every day")
A_PERSONS_TABLE = "planted_person@contoso.example"
SALES = "fixtures/powerbi_model/contoso/Contoso Sales.SemanticModel"
LINEAGE = "fixtures/lineage/contoso/"
SALES_ANSWERS = "fixtures/warehouse/contoso/sales/answers.json"
BECAUSE = "Made up, for the tests"


def ready(root: Path, level: str = "public") -> "Project":  # noqa: F821
    project = demo_copy(root)
    (root / "governance" / "signoffs.jsonl").unlink()                   # an empty ledger, as a practice copy has
    project.signers.write_text(yaml.safe_dump({"signers": PLANNED["signers"]}), encoding="utf-8")
    entries = [{"folder": f, "sensitivity": level, "lowered_because": BECAUSE}
               for f in (SALES, LINEAGE + "Contoso Supply.SemanticModel", LINEAGE + "Contoso Stores.SemanticModel")]
    put(project, "model_source.folders", entries)
    put(project, "lineage.extra_folders", [])
    put(project, "lineage.report_folders", [])
    put(project, "lineage.owners", [*yaml.safe_load(project.settings.read_text(encoding="utf-8"))["lineage"]["owners"], *PLANNED["owners"]])
    put(project, "lineage.decisions.teams", PLANNED["teams"])
    return project


def put(project, key: str, value) -> None:
    settings_edit.set_value(project.settings, key, value)


def wish(name_or_entry, now: dt.datetime | None = None, **changes) -> ls.Wish:
    """One of the planted decisions, as typed. days: how long an exception runs, from today."""
    entry = name_or_entry if isinstance(name_or_entry, dict) else next(
        e for e in [*PLANNED["accepted"], PLANNED["goes_stale"]] if e["id"] == name_or_entry)
    entry = {**entry, **changes}
    until = (ls.this_day(now) + dt.timedelta(days=entry["days"])).isoformat() if entry.get("days") is not None else entry.get("until", "")
    return ls.Wish(entry["kind"], entry["place"], tuple(entry.get("sources", ())), entry["words"], entry.get("source_kind", ""),
                   entry.get("team", ""), until)


def plan(project, asked, who: str = OWNER, now: dt.datetime | None = None, **changes):
    asked = asked if isinstance(asked, ls.Wish) else wish(asked, now, **changes)
    return plan_decision(project, asked, who, identity=WHO[who], now=now)


def why(found) -> str:
    """Everything a plan says is wrong, in one line."""
    return "; ".join([*found.problems, *(p for c in found.checks for p in (*c.problems, *c.not_checked))])


def sign(project, asked, who: str = OWNER, now: dt.datetime | None = None, **changes) -> dict:
    found = plan(project, asked, who, now, **changes)
    if not found.ok:
        raise AssertionError(why(found))
    entry, = commit(found)
    return entry


def answers(project, change) -> None:
    """Change the made-up answers of the Sales warehouse in the copy."""
    path = project.root / SALES_ANSWERS
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data["databases"]["SalesDW"])
    path.write_text(json.dumps(data), encoding="utf-8")


def list_staging(database: dict) -> None:
    """As the warehouse was when dbo.Customer was linked: staging.stg_customers was still there."""
    database["objects"]["rows"].append(["staging", "stg_customers", "U"] + [None] * (len(database["objects"]["columns"]) - 3))
