"""Look after the ledger: back it up, check that a backup can be restored, anchor it, and remove old lines of the audit trail (docs/web_app.md, "Backups and anchors").

    python scripts/ledger_care.py backup                       one moment of the ledger with its definitions, proofs, people, audit trail and anchors, in backups/ledger/
    python scripts/ledger_care.py list                         the backups, and when each was last restored for a check
    python scripts/ledger_care.py check [FOLDER]               restore a backup (the newest) somewhere that is thrown away, check all of it, and remember that it worked
    python scripts/ledger_care.py restore FOLDER --into NEW    restore a backup of a ledger in a file into a new or empty folder. Never over anything
    python scripts/ledger_care.py anchor [--write]             show the next anchor, or add it to governance/ledger_anchors.jsonl for you to commit and push
    python scripts/ledger_care.py trail [--remove-old]         how much of the audit trail is older than retention.trail_days, or remove those lines

A person runs these. A backup holds proofs and people, so it only goes to the git-ignored backups/ledger/, and this never copies it anywhere else: that is yours to do.
A practice copy's database is backed up in the window it runs in (key b), because only that program has a password for it. check works for both kinds, and starts a throwaway
PostgreSQL in Docker for a database. A backup that is older than your last anchor is refused, unless you say --older.

Exit code 1 when something is wrong or couldn't be done.
"""

from __future__ import annotations

import argparse
import contextlib
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from countersign_core import anchors, audit_trail, backups, ledger  # noqa: E402
from countersign_core.identity import identity_source  # noqa: E402
from countersign_core.practice_people import NotStarted  # noqa: E402
from countersign_core.project import Project  # noqa: E402
from countersign_core.settings import SettingsError, load_setting  # noqa: E402


def me(project: Project) -> str:
    """The signer ID of whoever runs this, or nothing."""
    try:
        source = identity_source(project)
        found = source.signer_for(source.current())
    except Exception:                                    # not somebody who signs here: the trail then says so
        return ""
    return found.id if found else ""


def noted(project: Project, what: str, **more) -> None:
    try:
        audit_trail.add(project, [audit_trail.line(what, me(project), **more)])
    except ledger.LedgerError:
        print("  The audit trail can't be written, so this isn't in it.")


def own_anchors(project: Project, backup: backups.Backup) -> Path | None:
    """A practice copy is gone with its anchors, so nothing of this project says anything about its backup."""
    return None if backup.practice else project.root / anchors.FILE


def backup(project: Project, _: argparse.Namespace) -> int:
    made = backups.from_files(project, project.root / backups.FOLDER)
    noted(project, audit_trail.BACKED_UP)
    print(f"Backed up: {made.counts['entries']} entries, {made.counts['definitions']} definitions, {made.counts['proofs']} proofs, {made.counts['trail']} lines of the audit trail")
    print(f"  in {project.rel(made.folder)}\n  {backups.PRIVATE}\n  To see that it can be restored: python scripts/ledger_care.py check")
    return 0


def listed(project: Project, _: argparse.Namespace) -> int:
    into = project.root / backups.FOLDER
    tried = backups.checked(into)
    for folder in backups.known(into):
        print(f"  {folder.name}   " + (f"restored for a check at {tried[folder.name]}" if folder.name in tried else "never checked"))
    if not backups.known(into):
        print(f"No backups in {backups.FOLDER}.")
    return 0


def check(project: Project, args: argparse.Namespace) -> int:
    into = project.root / backups.FOLDER
    folder = args.folder or next(iter(backups.known(into)), None)
    if folder is None:
        raise backups.BackupError(f"there is no backup in {backups.FOLDER}")
    found = backups.look(folder)
    against = own_anchors(project, found)
    print(f"Restoring {folder.name} somewhere that is thrown away again.", flush=True)
    if found.store == backups.DATABASE:
        from countersign_core import practice_database
        said = practice_database.attempt(folder, against, args.older)["restored"]
    else:
        with tempfile.TemporaryDirectory(prefix="counterscribe-tried-") as tmp:
            said = backups.words(backups.restore_files(folder, Path(tmp) / "restored", against, args.older))
    print("\n".join(said))
    before = backups.checked(into).get(folder.name)
    backups.checked(into, folder.name)
    print("It can be restored." + (f" The last time this was checked: {before}." if before else " This is the first time it was checked."))
    return 0


def restore(project: Project, args: argparse.Namespace) -> int:
    found = backups.restore_files(args.folder, args.into, own_anchors(project, backups.look(args.folder)), args.older)
    noted(project, audit_trail.RESTORED, entry=found.backup.head if found.backup.counts["entries"] else "")
    print("\n".join([f"Restored into {args.into}", *backups.words(found), "  Nothing of this project was changed. Look at what is there before you copy any of it into place."]))
    return 0


def anchor(project: Project, args: argparse.Namespace) -> int:
    said = anchors.plan(project)
    print(f"Entries: {said['entries']}\nNewest: {said['head']}\nKeys of the sign-in services: {len(said['keys'])}" + "".join(f"\n  {k}" for k in said["keys"]))
    if not args.write:
        print(f"Nothing was written. Add --write to add this to {anchors.FILE}.")
        return 0
    anchors.write(project, said)
    noted(project, audit_trail.ANCHORED, entry=said["head"])
    print(f"Added to {anchors.FILE}. Commit and push that file: it only proves something once somebody else has it too. Entries signed after this aren't covered by it.")
    return 0


def trail(project: Project, args: argparse.Namespace) -> int:
    days = load_setting(project, "retention.trail_days")
    gone, stay = audit_trail.remove_old(project, days, me(project), args.remove_old)
    print(f"Audit trail: {gone + stay} lines, {gone} of them older than {days} days (retention.trail_days).")
    if gone:
        print(f"Removed {gone}, and wrote one line that says so." if args.remove_old else "Nothing was removed. Add --remove-old to remove them.")
    return 0


def main(argv: list[str] | None = None, project: Project | None = None) -> int:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    does = parser.add_subparsers(dest="does", required=True)
    for name, how in {"backup": backup, "list": listed, "check": check, "restore": restore, "anchor": anchor, "trail": trail}.items():
        does.add_parser(name).set_defaults(how=how)
    one = does.choices
    one["check"].add_argument("folder", nargs="?", type=Path)
    one["restore"].add_argument("folder", type=Path)
    one["restore"].add_argument("--into", type=Path, required=True)
    for name in ("check", "restore"):
        one[name].add_argument("--older", action="store_true", help="also when your last anchor knows more entries than it holds")
    one["anchor"].add_argument("--write", action="store_true")
    one["trail"].add_argument("--remove-old", action="store_true")
    args = parser.parse_args(argv)
    try:
        return args.how(project or Project(), args)
    except (backups.BackupError, anchors.AnchorError, audit_trail.TrailUnread, ledger.LedgerError, SettingsError, NotStarted) as e:
        print(f"Not done: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
