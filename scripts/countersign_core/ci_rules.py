"""What the CI workflow must keep to now that its work is split over jobs (docs/ci.md). Text only: nothing here runs a check.

    safety_checks(path)              every check in check_ai_safety.py -> its group, read from the file, so none has to run
    problems(workflow, checks)       a safety check or group that no job runs, unit tests that aren't all run, and a job or step that may be
                                     skipped or may fail without failing the run

Asked by a safety check, which runs in one job, and by a unit test, which runs in the other: a job that goes away is missed by the one that stays.
"""

from __future__ import annotations

import ast
import shlex
from pathlib import Path

SAFETY = ["python", "scripts/check_ai_safety.py"]
TESTS = ["python", "-m", "unittest", "discover", "-s", "tests", "-t", "."]
LOOSE = ("if", "continue-on-error")                      # with either, a job or a step can be left out or fail, and the run still passes


def safety_checks(path: Path) -> dict[str, str]:
    found = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        for call in getattr(node, "decorator_list", ()):
            if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "check":
                group, name = (ast.literal_eval(a) for a in call.args[:2])
                found[name] = group
    return found


def _picked(words: list[str]) -> list[str] | None:
    """What --only names. Empty for every check, and None when the command is anything else: with more in it, a failure could be hidden."""
    rest = words[len(SAFETY):]
    if words[:len(SAFETY)] != SAFETY or len(rest) % 2 or any(option != "--only" for option in rest[::2]) or not all(text.strip() for text in rest[1::2]):
        return None
    return rest[1::2]


def problems(workflow: dict, checks: dict[str, str]) -> list[str]:
    out, ran, tests = [], set(), 0
    for name, job in (workflow.get("jobs") or {}).items():
        out += [f"job {name} has {key!r}, so it may be left out or fail unseen" for key in LOOSE if key in job]
        for step in job.get("steps") or []:
            out += [f"job {name}, step {step.get('name', '?')!r} has {key!r}, so it may be left out or fail unseen" for key in LOOSE if key in step]
            words = shlex.split(str(step.get("run", "")), comments=True)
            tests += words == TESTS
            picked = _picked(words)
            if picked is not None:
                ran |= {c for c in checks if not picked or any(text.casefold() in c.casefold() for text in picked)}
    left = [c for c in checks if c not in ran]
    for group in dict.fromkeys(checks.values()):
        of_it, missing = [c for c in checks if checks[c] == group], [c for c in left if checks[c] == group]
        if missing:
            out.append(f"no job runs the safety check group {group!r}" if len(missing) == len(of_it)
                       else f"no job runs {len(missing)} of the {len(of_it)} checks in the group {group!r}: {missing[0]}")
    if not checks:
        out.append("no safety check was found, so nothing was compared")
    if not tests:
        out.append(f"no job runs every unit test ({' '.join(TESTS)})")
    return out
