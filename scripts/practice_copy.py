"""Make a practice copy: a throwaway project with made-up data, to look at and practice on without touching the real one (R-099).

Usage (from the project root):
    python scripts/practice_copy.py                    make the copy, draw its lineage page, and wait. Enter deletes the copy
    python scripts/practice_copy.py --with-examples    the same, with four made-up decisions already signed as the made-up Contoso Owner

The copy is a new folder outside this project each time. It has the Contoso models only, an empty ledger, its own git identity and no
remote. Nothing in it comes from this project's ledger, scans, .env or uncommitted changes, and nothing in it can reach them
(docs/plans/web_app.md, section 5). There is no option to use another folder, on purpose.

Exit code 1 when the copy can't be made.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from countersign_core import lineage_draw, lineage_rules, lineage_signing, lineage_store, lineage_view, practice  # noqa: E402
from countersign_core.project import DEFAULT_ROOT, Project  # noqa: E402


def draw(copy: practice.Copy) -> Path:
    """The copy's lineage page, with the practice banner on it."""
    report = lineage_rules.run(copy.project, decisions=lineage_signing.signatures(copy.project))
    if report.problem:
        raise practice.PracticeError(f"lineage couldn't be worked out: {report.problem}")
    return lineage_store.save_view(copy.project, lineage_draw.page(lineage_view.build(report), banner=practice.BANNER))


def main(argv: list[str] | None = None, wait=input) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--with-examples", action="store_true", help="start with four made-up decisions already signed")
    args = parser.parse_args(argv)
    copy = None
    print("Making the practice copy" + (" and signing its made-up examples. This takes about half a minute" if args.with_examples else ""), flush=True)
    try:
        with practice.make(Project(DEFAULT_ROOT), examples=args.with_examples) as copy:
            page = draw(copy)
            print(practice.BANNER)
            print(f"Made from commit {copy.commit[:7]}. Signs as Contoso Owner, Business Owner (made up). Decisions signed: {len(copy.signed)}")
            print(f"Open this page in a browser:\n  {page}")
            try:
                wait("Press Enter to delete the practice copy. ")
            except (EOFError, KeyboardInterrupt):
                print()
    except practice.PracticeError as e:
        print(f"No practice copy: {e}")
        return 1
    print("The practice copy is deleted." if not copy.left_behind else
          f"A program still holds a file, so this folder is still there. Nothing in it can sign any more; delete it when you like:\n  {copy.project.root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
