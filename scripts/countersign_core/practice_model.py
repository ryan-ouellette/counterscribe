"""FEC Practice: the Power BI model in a practice copy that needs descriptions (docs/plans/demo_screens.md, question 2).

    changed(files, ending)      the committed FEC model as FEC Practice: ten descriptions, every metric ending and every link annotation taken out, and a name,
                                an ID and a data folder of its own. Nothing else differs
    problems(project)           what of the real model is still in it, or what is missing. Empty: it is as it has to be
    made_earlier(project, now)  saves the drafts that AI made before this demo (for the real FEC model in December 2026), each marked as made earlier and for which
                                model. Only when somebody asks for them because AI can't be used (description_asking.py)
    earlier_left(project)       how many of those that would still save
    EARLIER                     the field of a draft file that says so

The model comes from the last commit. What is made up for practice (OWN: a small dbt manifest without people, and the drafts) is part of this program and comes from
beside it, as the program itself does. tests/fake_practice.py makes both from the real project, and a test compares them with it.

The demo is honest about a draft made earlier: its text, date, AI and sources are those of the log (governance/draft_log.jsonl). Only the model in the item's name is
another one, and the file says so. An item that isn't the one the draft was made for any more shows a draft that is out of date.

A person's side of Counterscribe: no script that reaches AI may load this.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from . import model_drafting as md
from .metric_ending import EndingRule
from .model_pieces import model_items
from .pbip_model import LINK_ANNOTATION, Column, Measure
from .project import Project

REAL = "powerbi/FEC.SemanticModel"                       # as it was last committed
FOLDER = "powerbi/FEC Practice.SemanticModel"
NAME, KEY = "FEC Practice", "fec-practice"
LOGICAL_ID = "fec00000-0000-4000-8000-000000000001"      # made up, so Power BI never takes it for the real one
DATA_FOLDER = r"C:\Practice\data\powerbi"                # there is no data in a practice copy
OWN = "fixtures/practice"
MANIFEST, DRAFTS = f"{OWN}/fec_manifest.json", f"{OWN}/drafts.json"
KINDS = {"dbt": "dbt description", "ref": "reference document", "pbi": "description in the same model"}
EARLIER = "made_earlier"
IE, COMMITTEES = "Independent Expenditures", "Committees"
GAPS = ((IE, "measure", "Total Independent Expenditures"), (IE, "measure", "Candidates Targeted"), (IE, "measure", "Share of Spending Opposing"),
        (IE, "column", "support_oppose"), (IE, "column", "amount"), (IE, "column", "purpose"), (IE, "column", "payee_name"), (IE, "column", "transaction_id"),
        (COMMITTEES, "column", "interest_group"), (COMMITTEES, "column", "party_code"))

_ITEM = re.compile(r"^\t(measure|column) (?:'((?:[^']|'')+)'|([^\s=]+))")
_ANNOTATION = re.compile(rf"^\t+annotation {LINK_ANNOTATION}\b")


def key_of(gap: tuple[str, str, str], model: str = KEY) -> str:
    return f"pbi:{model}:{gap[1]}:{gap[0]}:{gap[2]}"


def changed(files: dict[str, bytes], ending: EndingRule) -> dict[str, bytes]:
    """files: every file of the real model by its path in the model's folder."""
    found = {}
    for rel, data in files.items():
        text = data.decode("utf-8")
        if rel.endswith(".tmdl"):
            text = _tables(text, Path(rel).stem, ending)
        if rel == "definition/expressions.tmdl":
            text, times = re.subn(r'(?m)^(expression DataFolder = )"[^"]*"', lambda m: f'{m[1]}"{DATA_FOLDER}"', text)
            if times != 1:
                raise ValueError("the FEC model has no DataFolder parameter")
        if rel == ".platform":
            said = json.loads(text)
            said["metadata"]["displayName"], said["config"]["logicalId"] = NAME, LOGICAL_ID
            text = json.dumps(said, indent=2)
        found[rel] = text.encode("utf-8")
    return found


def _tables(text: str, table: str, ending: EndingRule) -> str:
    gaps, out, words = {(kind, name) for t, kind, name in GAPS if t == table}, [], []
    for line in text.splitlines(keepends=True):
        if line.lstrip("\t").startswith("///"):
            words.append(line)
            continue
        item = _ITEM.match(line)
        if words and not (item and (item[1], (item[2] or item[3]).replace("''", "'")) in gaps):
            out += _body(words, ending)
        words = []
        if _ANNOTATION.match(line):
            if out and not out[-1].strip():              # the blank line before it goes with it
                out.pop()
            continue
        out.append(line)
    return "".join(out)


def _body(words: list[str], ending: EndingRule) -> list[str]:
    """A description's lines without its metric ending and the blank line before that."""
    said = [w.lstrip("\t").removeprefix("///").strip() for w in words]
    body, cut = ending.split("\n".join(said))
    return words if cut is None else words[:len((body or "").split("\n"))]


def problems(project: Project) -> list[str]:
    """Looked at once the copy is made, by reading the model as every screen does."""
    runs, why = md.load_models(project, drafting=False)
    run = next((r for r in runs if r.key == KEY), None)
    if run is None or run.context is None:
        return [why or (run.refused if run else None) or f"there is no {NAME}"]
    found, missing = [], set()
    for _, item in model_items(run.context.model):
        if isinstance(item, Measure) and (item.metric_link is not None or item.link_problem):
            found.append(f"{item.key} has a metric link")
        if isinstance(item, Measure) and item.ending is not None:
            found.append(f"{item.key} has a metric ending")
        if isinstance(item, (Column, Measure)) and not item.hidden and not item.description:
            missing.add(item.key)
    if missing != {key_of(g) for g in GAPS}:
        found.append("the items without a description aren't the ten that were taken out")
    if re.search(r"\bMET-0\d{3}\b", "".join(p.read_text(encoding="utf-8") for p in (project.root / FOLDER).rglob("*.tmdl"))):
        found.append("it names a metric of the real catalog")
    return found


# ---------------------------------------------------------------- the drafts made earlier

def _renamed(eid: str) -> str:
    return eid.replace("pbi:fec:", f"pbi:{KEY}:", 1)


def _to_save(project: Project) -> tuple[md.Context, list[tuple[dict, md.Target]]]:
    """Each one once: not for an item that has a description or a draft, nor again after somebody rejected it."""
    runs, why = md.load_models(project, KEY_FOLDER, drafting=False)
    if not runs or runs[0].context is None:
        raise ValueError(why or (runs[0].refused if runs else None) or f"there is no {NAME}")
    ctx = runs[0].context
    targets = {item.key: md.Target(table, item) for table, item in model_items(ctx.model)}
    lines = project.draft_log.read_text(encoding="utf-8").splitlines() if project.draft_log.exists() else []
    before = {e.get("item") for e in map(json.loads, filter(str.strip, lines)) if e.get("event") == "drafted" and EARLIER in e}
    found = [(d, targets[_renamed(d["item"])]) for d in json.loads((project.root / DRAFTS).read_text(encoding="utf-8"))["drafts"]]
    return ctx, [(d, t) for d, t in found if t.key not in before and not t.item.description and not md.draft_path(project, KEY, t.key).exists()]


def earlier_left(project: Project) -> int:
    return len(_to_save(project)[1])


def made_earlier(project: Project, now: dt.datetime | None = None) -> int:
    """How many were saved. An item that has a draft keeps it."""
    now = now or dt.datetime.now()
    ctx, found = _to_save(project)
    for draft, target in found:                          # the log of December has no time zone: read as UTC, so the day is the same on every computer
        at, made_for = dt.datetime.fromisoformat(draft["at"]), NAME if draft["item"].startswith(f"pbi:{KEY}:") else "FEC"
        at = at if at.tzinfo else at.replace(tzinfo=dt.timezone.utc)
        evidence = [{**e, "id": _renamed(e["id"])} for e in draft["evidence"]]
        errors, warnings = md.check_text(ctx, target, draft["description"], [e["excerpt"] for e in evidence])
        outcome = md.Outcome(target.key, True, basis=draft["basis"], description=draft["description"], cited=[e["id"] for e in evidence], problems=errors, warnings=warnings)
        earlier = {"for_model": made_for, "for_item": draft["item"], "offered": [_renamed(e) for e in draft["offered"]], "loaded_at": now.isoformat(timespec="seconds")}
        outcome.draft_file = md.save_draft(ctx, target, outcome, evidence, draft["drafted_by"], draft["model"], "not known", at, more={EARLIER: earlier})
        md.log_outcome(ctx, outcome, set(earlier["offered"]), draft["drafted_by"], draft["model"], at, more={EARLIER: {"for_model": made_for, "for_item": draft["item"]}})
    return len(found)


KEY_FOLDER = f"{NAME}.SemanticModel"
