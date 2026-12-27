"""What each lineage screen of the web app shows, as plain data (docs/plans/web_app.md, section 2.2). No HTML, no color, no web library.

    models(view)                 the models to pick from, each with its counts: Coverage's first line
    tables(view, ...)            the tables of one model, filtered by status and text: Coverage's list
    who(project)                 who is signing on this computer (name and role), or why nobody can: the top of every screen

Every answer is made from a lineage view (lineage_view.build), so a screen says what the lineage page and scan_lineage.py say. Lists have
items, total and next from the start, so paging later changes no screen. An ID is a short hash, so an address never holds a name.

The lists read nothing themselves: no file, no ledger, nothing from the AI side. Decisions reach them inside the view, already judged, and never
with who signed.
"""

from __future__ import annotations

import hashlib
from typing import Any

from .identity import acting
from .lineage_decision import WORDS
from .lineage_graph import NO_SOURCE, STATUSES
from .lineage_view import ModelView, TableView, View
from .project import Project

ALL, ATTENTION, ACCEPTED = "all", "attention", "accepted"
FILTERS = (ALL, ATTENTION, *STATUSES, ACCEPTED)
MOST = 200                                               # tables in one answer; the rest is asked for with next


class Gone(LookupError):
    """What was asked for isn't there (any more)."""


def who(project: Project) -> dict[str, str]:
    """Asked again for every request, never kept: the identity source decides (countersign_core/identity.py)."""
    found = acting(project)
    if found.ok:
        return {"name": found.signer.name, "role": found.signer.role, "problem": ""}
    return {"name": "", "role": "", "problem": "; ".join(found.problems) or "no signer was found"}


def short_id(*parts: object) -> str:
    return hashlib.sha256("\n".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12]


def model_id(m: ModelView) -> str:
    return short_id("model", m.scanned, m.tables[0].row.model_key if m.tables else m.name)


def _listed(items: list, start: int, most: int) -> dict[str, Any]:
    end = start + most
    return {"items": items[start:end], "total": len(items), "next": end if end < len(items) else None}


def models(view: View) -> dict[str, Any]:
    """Model files and scanned models, each marked, because their tables are never counted together."""
    items = [{"id": model_id(m), "name": m.name, "scanned": m.scanned, "tables": len(m.tables), "attention": m.attention, "accepted": m.accepted,
              "by_owner": m.by_owner, "counts": [{"status": s, "tables": m.count(s)} for s in STATUSES]} for m in view.models]
    return {**_listed(items, 0, max(len(items), 1)), "scan": view.scan, "notes": list(view.notes)}


def stops_at(t: TableView) -> list[str]:
    """The last known place on each branch that ends badly. Never where a personal location is."""
    if t.row.personal:
        return ["a personal location"]
    found = [way[1][0] if len(way) > 1 else way[0][0] for way in t.branches if way[0][2] in ("broken", "unknown")]
    return list(dict.fromkeys(found))


def table(m: ModelView, t: TableView) -> dict[str, Any]:
    r = t.row
    bad = r.status != "passed"
    return {"id": short_id("table", m.scanned, r.model_key, r.key or r.table), "table": r.table, "status": r.lineage, "attention": bad,
            "stops_at": stops_at(t) if bad else [], "comes_from": "" if bad or r.lineage == NO_SOURCE else t.traced_to, "reason": t.detail, "owner": r.owner,
            "personal": r.personal, "decision": r.mark, "not_counted": [f"signed {WORDS[f.kind]}: {f.state}" for f in r.decisions if not f.counts]}


def _wanted(row: dict[str, Any], accepted: bool, status: str) -> bool:
    return status == ALL or (row["attention"] if status == ATTENTION else accepted if status == ACCEPTED else row["status"] == status)


def tables(view: View, model: str, status: str = ALL, text: str = "", start: int = 0, most: int = MOST) -> dict[str, Any]:
    """One model's tables. The text is looked for in what the row shows. Raises Gone when the model isn't there."""
    m = next((m for m in view.models if model_id(m) == model), None)
    if m is None or status not in FILTERS:
        raise Gone
    words = text.casefold().split()
    rows = []
    for t in m.tables:
        row = table(m, t)
        shown = " ".join([row["table"], row["status"], *row["stops_at"], row["comes_from"], row["reason"], row["owner"], row["decision"],
                          *row["not_counted"]]).casefold()
        if _wanted(row, bool(t.row.accepted_until), status) and all(w in shown for w in words):
            rows.append(row)
    return _listed(rows, start, most)
