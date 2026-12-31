"""Rehearse moving a ledger from its file into PostgreSQL and back, on a copy (docs/web_app.md, "Moving a ledger").

    python scripts/move_ledger.py rehearse                  this project's ledger
    python scripts/move_ledger.py rehearse --in FOLDER      another project's

It starts a throwaway PostgreSQL in Docker, copies the ledger into it, compares, exports, goes back, and removes the database again, also when it fails or is stopped. The
ledger file is opened for reading only, and no setting is changed. There is no command that moves a real ledger: this repo's stays the file.

Exit code 1 when any step doesn't hold or couldn't be done.
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from countersign_core import practice_database  # noqa: E402
from countersign_core.project import Project  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("does", choices=("rehearse",))
    parser.add_argument("--in", dest="where", type=Path)
    args = parser.parse_args(argv)
    project = Project(args.where) if args.where else Project()
    print("Rehearsing on a throwaway database.", flush=True)
    code = 0
    try:
        print("\n".join(practice_database.rehearse(project.root)))
    except practice_database.NotStarted as e:
        print(f"It doesn't hold: {e}")
        code = 1
    if practice_database.started.last:
        print(practice_database.started.last)
    return code


if __name__ == "__main__":
    sys.exit(main())
