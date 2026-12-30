"""Many writers at once, for the database tests and a safety check. Run as a program, it is one of the processes: what to do comes on its standard input, the
password included, and never on the command line."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from countersign_core import ledger, postgres_store, practice  # noqa: E402

BASE = {"kind": "metric", "action": "sign", "method": "sign", "signer": "made-up", "signer_role": ledger.ROLES[0], "git_name": "Made Up", "git_email": "made-up@contoso.example",
        "signed_on": "2026-12-30", "signed_at": "2026-12-30T12:00:00+00:00", "rubric_version": 1, "rubric_hash": "sha256:r", "schema": 3, "section": "metadata"}


_ONE = threading.Lock()


def entry(item: str, **more) -> dict:
    return {**BASE, "item": item, "fingerprint": f"sha256:{item}", **more}


def store_in(access: postgres_store.Access, name: str = "made-up-writers") -> tuple:
    """A store with no project behind it: for what the ledger alone promises."""
    project = SimpleNamespace(root=Path(name))
    with _ONE, mock.patch.object(practice, "made_here", return_value=True):        # one at a time: two threads would put each other's patch back
        postgres_store.hold(project, access)
    return postgres_store.PostgresLedgerStore(project), lambda: postgres_store.let_go(project)


def write(access: postgres_store.Access, who: str, writers: int, each: int) -> list[str]:
    """Every writer signs its own items, one after the other, each compared by decision. Gives what went wrong."""
    wrong = []

    def one(number: int) -> None:
        store, end = store_in(access, f"made-up-{who}-{number}")
        try:
            for i in range(each):
                mine = [entry(f"metric:{who}-{number}-{i}")]
                ledger.append(store, mine, store.head(), again=lambda mine=mine: mine)
        except Exception as e:                               # noqa: BLE001  (each is reported)
            wrong.append(f"{who}-{number}: {type(e).__name__}: {e}")
        finally:
            end()
    threads = [threading.Thread(target=one, args=(n,)) for n in range(writers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return wrong


def many(access: postgres_store.Access, processes: int, writers: int, each: int) -> list[str]:
    """This process and others beside it, all at once."""
    asked = {"port": access.port, "database": access.database, "password": access.password, "writers": writers, "each": each}
    others = []
    for n in range(1, processes):
        p = subprocess.Popen([sys.executable, __file__], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        p.stdin.write(json.dumps({**asked, "who": f"p{n}"}) + "\n")
        p.stdin.flush()
        others.append(p)
    for p in others:
        p.stdout.readline()                                  # it is ready
    for p in others:
        p.stdin.write("go\n")
        p.stdin.flush()
    wrong = write(access, "p0", writers, each)
    for p in others:
        said, _ = p.communicate(timeout=300)
        wrong += json.loads(said) if p.returncode == 0 else [f"a process ended with {p.returncode}"]
    return wrong


def problems(access: postgres_store.Access, expected: int) -> list[str]:
    """What is wrong with the ledger afterwards: lost, twice, or a broken chain."""
    store, end = store_in(access, "made-up-reader")
    try:
        lines = store.read_lines()
        items = [line.entry["item"] for line in lines]
        out = ledger.lines_problems(lines)
        if [line.number for line in lines] != list(range(1, len(lines) + 1)):
            out.append("a number is missing")
        if len(items) != expected or len(set(items)) != len(items):
            out.append(f"{len(items)} entries, {len(set(items))} different ones, and {expected} were signed")
        return out
    finally:
        end()


if __name__ == "__main__":
    given = json.loads(sys.stdin.readline())
    print("ready", flush=True)
    sys.stdin.readline()
    print(json.dumps(write(postgres_store.Access(given["port"], given["database"], given["password"]), given["who"], given["writers"], given["each"])))
