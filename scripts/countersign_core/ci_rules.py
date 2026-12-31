"""What the CI workflow, and the full run on this computer, must keep to now that their work is split (docs/ci.md). Text only: nothing here runs a check.

    safety_checks(path)              every check in check_ai_safety.py -> its group, read from the file, so none has to run
    test_files(folder)               every file under tests/ that holds tests, whatever its name, and whether unittest would look in its folder
    problems(workflow, checks)       a safety check or group that no job runs, a test file that no job runs or that runs twice, and a job or step
                                     that may be skipped or may fail without failing the run
    pipeline_problems(script, workflow)   the same for run_pipeline.ps1: its two groups are CI's, every test file is in exactly one, and the step always runs

Asked by a safety check, which runs in one job, and by a unit test, which runs in another: a job that goes away is missed by one that stays.
"""

from __future__ import annotations

import ast
import re
import shlex
from collections import Counter
from fnmatch import fnmatchcase
from pathlib import Path

SAFETY = ["python", "scripts/check_ai_safety.py"]
TESTS = ["python", "-m", "unittest", "discover", "-s", "tests", "-t", "."]                    # and -p with a pattern, for a part of them
TESTS_FOLDER = Path(__file__).resolve().parents[2] / "tests"
GROUPS = {"a to m": "test_[a-m]*.py", "n to z": "test_[n-z]*.py"}               # what scripts/run_unit_tests.py runs side by side, for run_pipeline.ps1
RUNNER = "run_unit_tests.py"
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


def test_files(folder: Path) -> dict[str, bool]:
    """Each file that holds tests -> whether unittest looks in its folder. A file with tests in it counts under any name, so a misnamed one is found."""
    found = {}
    for path in sorted(folder.rglob("*.py")):
        classes = [n for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.ClassDef)]
        if path.name.startswith("test") or any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test") for c in classes for n in c.body):
            inside = path.relative_to(folder).parents
            found[path.relative_to(folder).as_posix()] = all((folder / p / "__init__.py").exists() for p in inside if p != Path("."))
    return found


def _pattern(words: list[str]) -> str | None:
    """The file names a unittest command runs, and None when the command is anything else."""
    if words == TESTS:
        return "test*.py"                                # unittest's own
    return words[-1] if words[:-1] == [*TESTS, "-p"] else None


def _named(files: list[str]) -> str:
    return f"{len(files)} test file{'s' * (len(files) != 1)}: {', '.join(files[:5])}{f' and {len(files) - 5} more' if len(files) > 5 else ''}"


def _wrong(files: dict[str, bool], times: Counter, none: str, twice: str) -> list[str]:
    left, more = [f for f in files if not times[f]], [f for f in files if times[f] > 1]
    return [f"{none} {_named(left)}"] * bool(left) + [f"{twice} {_named(more)}"] * bool(more)


def _in(pattern: str, files: dict[str, bool]) -> list[str]:
    return [f for f, looked_in in files.items() if looked_in and fnmatchcase(f.rsplit("/", 1)[-1], pattern)]


def _blocks_around(lines: list[str], step: str) -> list[str]:
    """The first word of each block that is open where that line is."""
    open_ = []
    for line in lines:
        if line == step:
            break
        for n, mark in enumerate(line):
            if mark == "{":
                open_.append((re.findall(r"[A-Za-z-]+", line[:n]) or ["?"])[0])
            elif mark == "}" and open_:
                open_.pop()
    return open_


def pipeline_problems(script: str, workflow: dict, files: dict[str, bool] | None = None, groups: dict[str, str] | None = None) -> list[str]:
    """script: the text of run_pipeline.ps1."""
    files, groups = test_files(TESTS_FOLDER) if files is None else files, GROUPS if groups is None else groups
    lines = [re.sub(r"(^|\s)#.*", "", line).strip() for line in re.sub(r"<#.*?#>", "", script, flags=re.S).splitlines()]
    steps = [line for line in lines if RUNNER in line or "unittest" in line]
    out = []
    if len(steps) != 1 or not re.fullmatch(r'Invoke-Step "[^"]*" \{ & \$venvPython scripts\\' + re.escape(RUNNER) + r" \}", steps[0]):
        out.append(f"run_pipeline.ps1 must run the unit tests in exactly one step, with {RUNNER} and nothing else in it")
    if len(steps) == 1 and (inside := _blocks_around(lines, steps[0])) != ["try"]:
        out.append(f"run_pipeline.ps1 may leave the unit tests out: their step is inside {' and '.join(inside) or 'nothing'}, not only the try that puts the variables back")
    if len(groups) != 2:
        out.append(f"the full run has {len(groups)} groups of unit tests, and it must be two")
    in_ci = {p for job in (workflow.get("jobs") or {}).values() for step in job.get("steps") or [] if (p := _pattern(shlex.split(str(step.get("run", "")), comments=True)))}
    if in_ci != set(groups.values()):
        out.append(f"the full run's groups are {sorted(groups.values())}, and CI's are {sorted(in_ci)}")
    if not files:
        out.append("no test file was found, so nothing was compared")
    return out + _wrong(files, Counter(f for p in groups.values() for f in _in(p, files)), "the full run leaves out", "the full run runs more than once")


def problems(workflow: dict, checks: dict[str, str], files: dict[str, bool] | None = None) -> list[str]:
    files = test_files(TESTS_FOLDER) if files is None else files
    out, ran, tests = [], set(), Counter()
    for name, job in (workflow.get("jobs") or {}).items():
        out += [f"job {name} has {key!r}, so it may be left out or fail unseen" for key in LOOSE if key in job]
        for step in job.get("steps") or []:
            out += [f"job {name}, step {step.get('name', '?')!r} has {key!r}, so it may be left out or fail unseen" for key in LOOSE if key in step]
            words = shlex.split(str(step.get("run", "")), comments=True)
            pattern = _pattern(words)
            if pattern is not None:
                tests.update(_in(pattern, files))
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
    if not files:
        out.append("no test file was found, so nothing was compared")
    return out + _wrong(files, tests, "no job runs", "CI runs more than once")
