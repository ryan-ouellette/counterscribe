"""The outside anchor (docs/plans/platform.md, section 3.4): how long the ledger was at some moment, its newest hash, and the keys its proofs were made with.

    plan(project)          the next line for governance/ledger_anchors.jsonl, or AnchorError with why not. Writes nothing
    write(project, said)   adds it. The owner then commits and pushes the file: only a copy that somebody else has proves anything
    check(project, ...)    whether the ledger still has every anchored hash at its number, with how many entries no anchor covers yet

The chain can't show that lines were cut off at its end, or that somebody with every right wrote all of it anew. A line here can, for the entries up to it, as long
as the line itself comes from somewhere that person can't change. It says nothing about later entries, who signed, or the exact time.
A line holds a number, a hash, key fingerprints and a date: no name, no item and no service.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import ledger, proofs, snapshots
from .ledger_store import ledger_store
from .project import Project

FILE = "governance/ledger_anchors.jsonl"
FIELDS = {"entries", "head", "keys", "date"}
HASH = re.compile(r"sha256:[0-9a-f]{64}")


class AnchorError(RuntimeError):
    """No anchor was written. The text says why."""


@dataclass
class AnchorReport:
    count: int = 0                                       # how many anchors there are
    entries: int = 0                                     # what the newest one covers
    date: str = ""
    after: int = 0                                       # entries no anchor covers
    problems: list[str] = field(default_factory=list)    # something anchored was changed, or the file itself is wrong
    short: list[str] = field(default_factory=list)       # the ledger ends before an anchor: cut off, or an old backup
    keys_checked: bool = True

    @property
    def ok(self) -> bool:
        return not self.problems and not self.short


def _fits(said: object) -> bool:
    if not isinstance(said, dict) or set(said) != FIELDS or not isinstance(said["entries"], int) or isinstance(said["entries"], bool) or said["entries"] < 1:
        return False
    try:
        dt.date.fromisoformat(said["date"])
    except (TypeError, ValueError):
        return False
    return isinstance(said["head"], str) and HASH.fullmatch(said["head"]) is not None and isinstance(said["keys"], list) \
        and all(isinstance(k, str) and HASH.fullmatch(k) for k in said["keys"])


def read(path: Path) -> tuple[list[dict], list[str]]:
    """(the anchors, what is wrong with the file)"""
    if not path.exists():
        return [], []
    found, wrong = [], []
    for number, text in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        try:
            said = json.loads(text)
        except ValueError:
            said = None
        if not _fits(said):
            wrong.append(f"{FILE}, line {number}, isn't an anchor")
        elif found and said["entries"] <= found[-1]["entries"]:
            wrong.append(f"{FILE}, line {number}, covers no more than the line before it")
        else:
            found.append(said)
    return found, wrong


def _keys(report: proofs.ProofReport, entries: int) -> list[str]:
    return sorted({key for number, key in report.by_line if number <= entries})


def check(project: Project, anchors: Path | None = None, kept: proofs.ProofReport | None = None) -> AnchorReport:
    """anchors: the file to go by, when it isn't the project's own, as for a restored backup. kept: proofs.verify's answer, when it is there already."""
    found, wrong = read(anchors or project.root / FILE)
    lines = ledger_store(project).read_lines()
    out = AnchorReport(len(found), problems=wrong, after=len(lines))
    if not found:
        return out
    kept = kept or proofs.verify(project)
    out.entries, out.date, out.after = found[-1]["entries"], found[-1]["date"], max(0, len(lines) - found[-1]["entries"])
    for said in found:
        n = said["entries"]
        if n > len(lines):
            out.short.append(f"the anchor of {said['date']} knows {n} entries, and the ledger has {len(lines)}")
        elif ledger.line_hash(lines[n - 1].raw) != said["head"]:
            out.problems.append(f"entry {n} isn't the one that was anchored on {said['date']}: something up to there was changed")
        elif ledger.chain_problems(lines[:n]):           # its own hash only speaks for the lines before it when they lead up to it
            out.problems.append(f"an entry before {n} was changed since it was anchored on {said['date']}: the chain up to there is broken")
        elif kept.missing or kept.wrong or kept.elsewhere:
            out.keys_checked = False                     # which keys they were made with can't be known now, and that is said elsewhere
        elif _keys(kept, n) != sorted(said["keys"]):
            out.problems.append(f"the proofs up to entry {n} were made with other keys than on {said['date']}")
    return out


def words(found: AnchorReport) -> list[str]:
    """For verify."""
    later = f"{found.after} {'entry' if found.after == 1 else 'entries'}"
    if not found.ok:
        return ["  Anchor: DOESN'T MATCH", *(f"    - {p}" for p in (*found.problems, *found.short))]
    if not found.count:
        return [f"  Anchor: none yet, so nothing would show that lines were cut off at the end. Not covered: {later}"] if found.after else []
    return [f"  Anchor: entries 1 to {found.entries} are as they were anchored on {found.date}",
            *([] if found.keys_checked else ["    not checked: the keys of the proofs, because not every proof is here"]),
            f"    not covered yet: {later} signed after it" if found.after else "    every entry is covered"]


def plan(project: Project) -> dict:
    lines = ledger_store(project).read_lines()
    if not lines:
        raise AnchorError("the ledger is empty, so there is nothing to anchor")
    kept, there = proofs.verify(project), snapshots.verify_snapshots(project)
    if ledger.lines_problems(lines) or not kept.ok or not there.ok:
        raise AnchorError("the ledger, a definition or a proof has a problem, and an anchor would hide it. Run python scripts/sign.py verify first")
    now = check(project, kept=kept)
    if not now.ok:
        raise AnchorError("the ledger doesn't match an earlier anchor. Run python scripts/sign.py verify first")
    if now.count and not now.after:
        raise AnchorError(f"nothing was signed since the anchor of {now.date}, so there is nothing new to anchor")
    return {"entries": len(lines), "head": ledger.head_of(lines), "keys": _keys(kept, len(lines)), "date": dt.date.today().isoformat()}


def write(project: Project, said: dict) -> None:
    if plan(project) != said:
        raise AnchorError("the ledger changed since this was shown. Look again")
    path = project.root / FILE
    with path.open("ab") as f:
        f.write(json.dumps(said, separators=(",", ":")).encode("ascii") + b"\n")
        f.flush()
        os.fsync(f.fileno())
