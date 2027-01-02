"""Makes the two files behind FEC Practice (docs/plans/demo_screens.md, question 2), and says what they have to hold. tests/test_practice_model.py compares.

    python -m tests.fake_practice --write     after a change to the dbt project: make fixtures/practice/ again from the real project

fec_manifest.json   the dbt manifest, with only what drafting and lineage read: names, descriptions, levels and what is built from what. No owner, so no person
drafts.json         the drafts that Gemini made for the real FEC model on December 15 and 22, 2026, word for word from governance/draft_log.jsonl, with the sources
                    they cite. The log keeps which sources were cited and not their text. No source they cite changed since (git shows it), so the text is today's
"""

from __future__ import annotations

import json
import re
import sys

import yaml

from tests.support import REAL_TARGET, ROOT

from countersign_core import model_drafting as md, practice_model
from countersign_core.sensitivity import sensitivity_of

FOLDER = ROOT / practice_model.OWN
MARTS = ("dim_candidates", "dim_committees", "fct_independent_expenditures")
NOT_DRAFTED = {"Total Independent Expenditures", "Candidates Targeted"}


def real_manifest() -> dict:
    return json.loads((REAL_TARGET / "manifest.json").read_text(encoding="utf-8"))


def _tidy(text: str | None) -> str:
    return " ".join((text or "").split())


def _level(*found: str | None) -> dict:
    level = next((x for x in found if x), None)
    return {"config": {"meta": {"sensitivity": level}}} if level else {}


def small_manifest(real: dict) -> dict:
    """What a practice copy needs of it."""
    nodes, sources, waiting = {}, {}, [k for k, n in real["nodes"].items() if n["resource_type"] == "model" and n["name"] in MARTS]
    while waiting:
        uid = waiting.pop(0)
        if uid in nodes or uid in sources:
            continue
        node = real["nodes"].get(uid) or real["sources"][uid]
        above = (node.get("depends_on") or {}).get("nodes") or []
        waiting += above
        kept = {"resource_type": node["resource_type"], "schema": node["schema"], "name": node["name"], **({"identifier": node["identifier"]} if node.get("identifier") else {}),
                **_level(sensitivity_of(node)), **({"depends_on": {"nodes": above}} if above else {})}
        if node["name"] in MARTS:
            kept |= {"description": _tidy(node["description"]), "original_file_path": node["original_file_path"].replace("\\", "/"),
                     "columns": {name: {"name": c["name"], "description": _tidy(c["description"]), **_level(sensitivity_of(None, c))} for name, c in node["columns"].items()}}
        (sources if node["resource_type"] == "source" else nodes)[uid] = kept
    metrics = {uid: {"name": m["name"], "description": _tidy(m["description"]), "original_file_path": m["original_file_path"].replace("\\", "/"),
                     **_level(md._metric_level(real, uid))} for uid, m in real["metrics"].items()}
    return {"metadata": {"project_name": "fec_practice", "generated_at": "2026-12-15T00:00:00Z"}, "nodes": dict(sorted(nodes.items())), "sources": dict(sorted(sources.items())),
            "metrics": dict(sorted(metrics.items())), "semantic_models": {}}


def log_lines() -> list[dict]:
    lines = [json.loads(x) for x in (ROOT / "governance" / "draft_log.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    return [x for x in lines if x.get("source") == "power_bi" and x.get("model_key") == "fec"]


def _real_key(table: str, kind: str, name: str) -> str:
    return f"pbi:fec:{kind}:{table}:{name}"


def logged_drafts() -> dict[str, dict]:
    """The gaps of FEC Practice -> the real draft of each, as the log has it. The last one, where there are several."""
    wanted = {_real_key(*gap) for gap in practice_model.GAPS}
    return {x["item"]: x for x in log_lines() if x["event"] == "drafted" and x["item"] in wanted}


def used_for(item: str, at: str) -> dict[str, str]:
    """What the AI said it used each source for: in its own answer, which the log keeps word for word."""
    for x in log_lines():
        if x["event"] == "answer" and x["at"] == at:
            for one in yaml.safe_load(re.sub(r"^```\w*$", "", x["response"], flags=re.M)):
                if one["item"] == item:
                    return {e["id"]: e["used_for"] for e in one.get("evidence") or []}
    return {}


def drafts(ctx: md.Context) -> dict:
    """ctx: the real FEC model's, where the cited sources are read."""
    found = []
    for key, line in logged_drafts().items():
        why = used_for(key, line["at"])
        evidence = []
        for eid in line["evidence_cited"]:
            text, _, problem = md._source(ctx, eid)
            assert text and not problem, eid
            evidence.append({"id": eid, "used_for": why[eid], "kind": practice_model.KINDS[eid.split(":")[0]], "location": _location(ctx, eid), "excerpt": text})
        found.append({"item": key, "at": line["at"], "drafted_by": line["drafted_by"], "model": line["model"], "basis": line["basis"], "description": line["description"],
                      "evidence": evidence, "offered": line["evidence_released"]})
    return {"_note": "Real drafts of Power BI descriptions, made by AI for the real FEC model in December 2026 (governance/draft_log.jsonl). Nobody asked AI for FEC Practice.",
            "drafts": found}


def _location(ctx: md.Context, eid: str) -> str:
    kind, _, name = eid.partition(":")
    if kind == "ref":
        file, _, number = name.partition("#")
        return f"reference/{file}, passage {number}"
    if kind == "dbt":
        holder = next(n for n in [*ctx.manifest["metrics"].values(), *ctx.manifest["nodes"].values()] if n["name"] == name.removeprefix("metric.").split(".")[0])
        return holder["original_file_path"].replace("\\", "/")
    return "the FEC model"


def real_context() -> md.Context:
    from tests.support import Project
    runs, problem = md.load_models(Project(ROOT), "FEC", drafting=False)
    assert runs and not runs[0].refused, problem or runs[0].refused
    return runs[0].context


def text(what: dict) -> bytes:
    return (json.dumps(what, indent=1, ensure_ascii=False) + "\n").encode("utf-8")


if __name__ == "__main__" and "--write" in sys.argv:
    FOLDER.mkdir(parents=True, exist_ok=True)
    (FOLDER / "fec_manifest.json").write_bytes(text(small_manifest(real_manifest())))
    (FOLDER / "drafts.json").write_bytes(text(drafts(real_context())))
    print("written")
