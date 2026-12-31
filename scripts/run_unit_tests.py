"""Run every unit test in two processes side by side, for run_pipeline.ps1: the two groups that CI has a job each for (countersign_core/ci_rules.py).

    python scripts/run_unit_tests.py             both groups. Exit code 0 only when both passed

- Never more than two. Each group is python -m unittest, as CI runs it, one test after another, and says its own result and number of tests.
- When a group fails, the other is stopped and the failing one's whole output is shown.
- Each group has a folder for temporary files of its own, removed at the end, also when it was stopped. The tests take free ports, and the database
  tests are all in the second group, with a container of their own.
- Nothing is left running. Each group reads from a pipe that this program holds open, and ends itself when it closes: when the other group failed, after Ctrl+C, and when
  this program was killed. Its database container goes with it (scripts/practice_database.py).
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ONE_GROUP = "--one-group"                                # this file, as the program that runs one group
STOP_SECONDS = 30                                        # for a test to clean up. After that the group ends as it is
SAY_EVERY = 300
RAN = re.compile(r"^Ran (\d+) tests? in .*$", re.MULTILINE)


# ---------------------------------------------------------------- one group

def _interrupted_once(*_) -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)         # the second one would stop the cleaning up
    raise KeyboardInterrupt


def _watch(line: int) -> None:
    with contextlib.suppress(OSError):
        os.read(line, 1)                                 # nothing is ever sent: this returns when the other end is closed
    if os.name == "nt":
        signal.raise_signal(signal.SIGINT)               # also wakes a test that is waiting
    else:
        signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
    time.sleep(STOP_SECONDS)
    os._exit(3)


def one_group(pattern: str) -> None:
    line = os.dup(0)                                     # kept from the programs that tests start: on Windows they would wait for the one reading it
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    signal.signal(signal.SIGINT, _interrupted_once)
    threading.Thread(target=_watch, args=(line,), daemon=True).start()
    sys.path[0] = os.getcwd()                            # as python -m unittest has it
    import unittest
    unittest.main(module=None, argv=["python -m unittest", "discover", "-s", "tests", "-t", ".", "-p", pattern])


# ---------------------------------------------------------------- both

class Group:
    def __init__(self, name: str, pattern: str, folder: Path, root: Path):
        self.name, self.folder, self.log, self.began = name, folder / name[0], folder / f"{name[0]}.log", time.monotonic()
        self.folder.mkdir()
        temp = {key: str(self.folder) for key in ("TEMP", "TMP", "TMPDIR")}
        with open(self.log, "wb") as out:
            self.process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), ONE_GROUP, pattern], cwd=root, stdin=subprocess.PIPE, stdout=out,
                                            stderr=subprocess.STDOUT, env={**os.environ, **temp})

    def text(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

    def result(self) -> tuple[bool, str]:
        """Whether it passed, and in words. No tests at all is a failure, though unittest says OK to that."""
        text, code = self.text(), self.process.returncode
        ran = RAN.findall(text)
        minutes = f"{(time.monotonic() - self.began) / 60:.1f} minutes"
        passed = code == 0 and bool(ran) and int(ran[-1]) > 0
        return passed, f"unit tests {self.name}: {'passed' if passed else 'FAILED'}, {f'{int(ran[-1]):,} tests' if ran else 'it stopped before the end'}, {minutes} ({text.strip().splitlines()[-1] if ran else f'exit code {code}'})"

    def stop(self) -> None:
        self.process.stdin.close()

    def ended(self) -> None:
        try:
            self.process.wait(STOP_SECONDS + 15)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def _containers() -> set[str]:
    """The test databases there are now. None is a good answer too when there is no Docker: then there can't be one."""
    try:
        done = subprocess.run(["docker", "ps", "--all", "--filter", "label=counterscribe.tests=database", "--format", "{{.Names}}"], capture_output=True, text=True, timeout=30,
                              stdin=subprocess.DEVNULL)
        return set(done.stdout.split()) if done.returncode == 0 else set()
    except (OSError, subprocess.SubprocessError):
        return set()


def _still_there(before: set[str]) -> set[str]:
    """A database that a group started goes away by itself a few seconds after the group."""
    until = time.monotonic() + 60
    while (left := _containers() - before) and time.monotonic() < until:
        time.sleep(1)
    return left


def _remove(folder: Path) -> None:
    for _ in range(10):                                  # Windows lets go of a file a moment after the program that had it
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(1)
    print(f"Some temporary files couldn't be removed: {folder}", flush=True)


def both(groups: dict[str, str], root: Path = ROOT) -> int:
    before, folder, running, failed, said = _containers(), Path(tempfile.mkdtemp(prefix="cs-")), [], False, time.monotonic()
    try:
        for name, pattern in groups.items():
            running.append(Group(name, pattern, folder, root))
        print(f"{len(running)} groups side by side: " + ", ".join(groups), flush=True)
        while running and not failed:
            time.sleep(0.2)
            for group in [g for g in running if g.process.poll() is not None]:
                running.remove(group)
                group.stop()
                passed, words = group.result()
                if not passed:
                    failed = True
                    print(group.text(), flush=True)
                print(words, flush=True)
            if running and time.monotonic() - said > SAY_EVERY:
                said = time.monotonic()
                print("still running: " + ", ".join(f"{g.name} ({(said - g.began) / 60:.0f} minutes)" for g in running), flush=True)
    except KeyboardInterrupt:
        failed = True
        print("Stopped.", flush=True)
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        for group in running:
            group.stop()
        for group in running:
            group.ended()
            print(f"unit tests {group.name}: stopped before the end", flush=True)
        if left := _still_there(before):
            print(f"A test database is still there. Run docker rm -f -v {' '.join(sorted(left))}", flush=True)
            failed = True
        _remove(folder)
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    if argv[:1] == [ONE_GROUP] and len(argv) == 2:
        one_group(argv[1])
        return 0
    if argv:
        print(__doc__)
        return 2
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.path.insert(0, str(ROOT / "scripts"))
    from countersign_core import ci_rules
    return both(ci_rules.GROUPS)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
