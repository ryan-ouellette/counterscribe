"""Backups of the ledger with everything that belongs to it, and restoring one (docs/plans/platform.md, section 3.7).

    from_files(project, into)               a ledger in a file: ledger, definitions, proofs, people, audit trail and anchors
    from_database(container, access, ...)   a ledger in PostgreSQL: pg_dump, and the ledger as plain lines, people and anchors beside it
    look(folder)                            what a backup says it holds, once every file is there and unchanged. BackupError otherwise
    restore_files(folder, target, anchors)  into a new or empty folder
    restore_database(folder, ...)           into a new or empty database
    known(into), checked(into, name)        the finished backups, and when each was last restored for a check

One moment: with a file, nobody can sign while it is copied. With a database, everything is read from one snapshot, pg_dump included. People are read last, so everybody
the ledger knows is among them.

A backup is made in a folder of another name, which gets its real one at the very end, so a stopped backup never looks like a finished one. A restore works the same way.
It never writes over anything. What it made is only kept when all of it holds: every file's hash, the chain, the definitions, every entry's proof, the number of entries, and the
anchor of whoever restores it, which shows a backup that is too old.

It is as private as the ledger's own place: it holds proofs and people. It only ever goes to the git-ignored backups/ledger/, and nothing here copies it anywhere else.
No password is in a command, a file or a message. pg_dump and pg_restore run inside the database's own container, over its own socket, which asks for none.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import re
import secrets
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import anchors, audit_trail, ledger, postgres_tables, proofs, snapshots
from .kept import DEFINITIONS, FOLDERS, NAME, PROOFS, write_through
from .ledger_store import LEDGER_FILE, ledger_store, nobody_signs
from .product import NAME as PRODUCT
from .project import Project
from .web_identity import PEOPLE

FOLDER = "backups/ledger"
SAYS, CHECKED = "backup.json", "checked.json"
FORMAT = 1                                               # goes up when an older version couldn't read it any more
FILE, DATABASE = "file", "database"
DUMP, LEDGER = "database.dump", "ledger.jsonl"
PLACES = {LEDGER: LEDGER_FILE, "people.jsonl": PEOPLE, "ledger_anchors.jsonl": anchors.FILE, "trail.jsonl": audit_trail.FILE}       # name in a backup -> in a project
FOLDERS_IN = {"signed": FOLDERS[DEFINITIONS], "proofs": FOLDERS[PROOFS]}
ALLOWED = re.compile(r"(?:signed|proofs)/[0-9a-f]{64}\.json|" + "|".join(re.escape(n) for n in (*PLACES, DUMP)))
PRIVATE = "It holds proofs and people, so it is as private as the ledger's own place. Keep a copy somewhere else, such as an encrypted disk: this one is lost with this computer."
COUNTS = ("entries", "definitions", "proofs", "trail", "people")
TOOL_SECONDS = 300


class BackupError(RuntimeError):
    """It wasn't made, or can't be restored. The text says why, and never what a file holds."""


class TooOld(BackupError):
    """The anchor knows entries that this backup doesn't have."""


@dataclass(frozen=True)
class Backup:
    folder: Path
    store: str
    made_at: str
    practice: bool
    head: str
    counts: dict[str, int]
    files: dict[str, str]                                # name -> SHA-256


# ---------------------------------------------------------------- making one

def from_files(project: Project, into: Path, practice: bool = False) -> Backup:
    with _made(into, FILE, practice) as (part, said):
        with nobody_signs(project):
            for name, place in PLACES.items():
                data = _bytes(project.root / place)
                if name == "trail.jsonl":
                    data = data[:data.rfind(b"\n") + 1]  # somebody may be signing in: half a line stays out
                if data or name == LEDGER:
                    write_through(part / name, data)
            for name, place in FOLDERS_IN.items():
                for found in sorted((project.root / place).glob("*.json")) if (project.root / place).is_dir() else ():
                    if NAME.fullmatch(found.stem):
                        (part / name).mkdir(exist_ok=True)
                        write_through(part / name / found.name, found.read_bytes())
        said.update(_counted(part))
        said["head"] = _head(part / LEDGER)
    return look(said["folder"])


def from_database(container: str, access, root: Path, into: Path, practice: bool = False) -> Backup:
    """access: cs_backup's. root: the project the database belongs to, for the list of people and the anchors, which are files there too."""
    from .postgres_store import connect
    with _made(into, DATABASE, practice) as (part, said):
        with contextlib.closing(connect(access, autocommit=False)) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            moment = conn.execute("SELECT pg_export_snapshot()").fetchone()[0]
            lines = [raw for raw, in conn.execute("SELECT raw FROM counterscribe.ledger ORDER BY seq")]
            said["definitions"], said["proofs"], said["trail"] = conn.execute(
                "SELECT (SELECT count(*) FROM counterscribe.signed_definitions), (SELECT count(*) FROM counterscribe.proofs), (SELECT count(*) FROM counterscribe.audit)").fetchone()
            write_through(part / DUMP, tool(container, "pg_dump", "--username", access.user, "--dbname", access.database, "--no-password", "--format", "custom",
                                            "--schema", postgres_tables.SCHEMA, "--snapshot", moment))
        write_through(part / LEDGER, _as_lines(lines))
        for name in ("people.jsonl", "ledger_anchors.jsonl"):
            if data := _bytes(root / PLACES[name]):
                write_through(part / name, data)
        said["entries"], said["people"] = len(lines), _count(part / "people.jsonl")
        said["head"] = _head(part / LEDGER)
    return look(said["folder"])


def _bytes(path: Path) -> bytes:
    return path.read_bytes() if path.exists() else b""


def _head(path: Path) -> str:
    return ledger.head_of([ledger.parse_line(n, raw) for n, raw in enumerate(path.read_bytes().decode("utf-8").split("\n")[:-1], start=1)])


def _as_lines(raws: list[str]) -> bytes:
    return "".join(raw + "\n" for raw in raws).encode("utf-8")


def _count(path: Path) -> int:
    return sum(1 for x in _bytes(path).split(b"\n") if x.strip())


def _counted(part: Path) -> dict[str, int]:
    return {"entries": _count(part / LEDGER), "trail": _count(part / "trail.jsonl"), "people": _count(part / "people.jsonl"),
            "definitions": len(list((part / "signed").glob("*.json"))), "proofs": len(list((part / "proofs").glob("*.json")))}


@contextlib.contextmanager
def _made(into: Path, store: str, practice: bool):
    """A folder to fill, and what to say about it. It gets its name, and becomes a backup, once all of it is on disk."""
    into.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    part, said = into / f".unfinished-{secrets.token_hex(4)}", {}
    part.mkdir()
    try:
        yield part, said
        files = {p.relative_to(part).as_posix(): _hash(p) for p in sorted(part.rglob("*")) if p.is_file()}
        write_through(part / SAYS, json.dumps({"format": FORMAT, "store": store, "practice": practice, "made_at": now.isoformat(timespec="seconds"), "head": said["head"],
                                               **{c: said[c] for c in COUNTS}, "files": files}, indent=1).encode("ascii"))
        name = f"{now:%Y%m%dT%H%M%SZ}-{store}{'-practice' if practice else ''}"
        said["folder"] = into / (name if not (into / name).exists() else f"{name}-{secrets.token_hex(2)}")
        part.rename(said["folder"])
    except OSError as e:
        raise BackupError(f"no backup was made: a file couldn't be read or written ({e.__class__.__name__})") from None
    finally:
        shutil.rmtree(part, ignore_errors=True)


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------- PostgreSQL's own programs

def container_at(port: int) -> str:
    """The container that a port of this computer leads to: PostgreSQL's own programs are in there."""
    rows = [r.split(" ", 1) for r in _docker("ps", "--format", "{{.ID}} {{.Ports}}").decode("ascii", "replace").splitlines()]
    found = [r[0] for r in rows if len(r) == 2 and f":{port}->" in r[1]]        # Docker's own filter doesn't know a port that Docker picked
    if len(found) != 1:
        raise BackupError("the database's container can't be found")
    return found[0]


def tool(container: str, *command: str, data: bytes = b"") -> bytes:
    return _docker("exec", "--interactive", container, *command, data=data)


def _docker(*args: str, data: bytes = b"") -> bytes:
    """What it said, as bytes. When it fails, only which program: its own words can hold what is in the ledger."""
    what = next((a for a in args if a.startswith("pg_")), "Docker")
    try:
        done = subprocess.run(["docker", *args], input=data, capture_output=True, timeout=TOOL_SECONDS, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        raise BackupError(f"{what} didn't answer") from None
    if done.returncode:
        raise BackupError(f"{what} failed" + (", so the copy of the database is damaged or from a newer PostgreSQL" if what == "pg_restore" else ""))
    return done.stdout


# ---------------------------------------------------------------- looking at one

def look(folder: Path) -> Backup:
    try:
        said = json.loads((folder / SAYS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise BackupError(f"there is no finished backup in that folder: {SAYS} is missing or can't be read") from None
    if isinstance(said, dict) and isinstance(said.get("format"), int) and said["format"] > FORMAT:
        raise BackupError(f"this backup was made by a newer version of {PRODUCT}. Restore it with that version")
    if not (isinstance(said, dict) and said.get("format") == FORMAT and said.get("store") in (FILE, DATABASE) and isinstance(said.get("files"), dict)
            and all(isinstance(said.get(c), int) for c in COUNTS) and isinstance(said.get("head"), str) and isinstance(said.get("made_at"), str) and isinstance(said.get("practice"), bool)
            and all(isinstance(n, str) and ALLOWED.fullmatch(n) for n in said["files"]) and {LEDGER, *([DUMP] if said["store"] == DATABASE else [])} <= set(said["files"])):
        raise BackupError(f"{SAYS} isn't as this version writes it, so nothing was restored")
    there = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()} - {SAYS}
    if more := there - set(said["files"]):
        raise BackupError(f"{len(more)} file{'s' * (len(more) != 1)} in that folder {'are' if len(more) != 1 else 'is'}n't part of the backup, so nothing was restored")
    for name, wanted in said["files"].items():
        if name not in there:
            raise BackupError(f"{name} is missing from the backup, so nothing was restored")
        if _hash(folder / name) != wanted:
            raise BackupError(f"{name} is damaged or was changed since the backup was made, so nothing was restored")
    return Backup(folder, said["store"], said["made_at"], said["practice"], said["head"], {c: said[c] for c in COUNTS}, said["files"])


def known(into: Path) -> list[Path]:
    """Finished ones, the newest first."""
    return sorted((p.parent for p in into.glob(f"*/{SAYS}") if not p.parent.name.startswith(".")), key=lambda p: p.name, reverse=True) if into.is_dir() else []


def checked(into: Path, name: str = "") -> dict[str, str]:
    """backup -> when it was last restored for a check, with everything as it should be. name: one that was just now."""
    path = into / CHECKED
    try:
        found = {k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if isinstance(v, str)} if path.exists() else {}
    except (ValueError, AttributeError):
        found = {}
    if name:
        found[name] = audit_trail.now()
        new = path.with_suffix(".new")
        write_through(new, json.dumps(found, indent=1).encode("ascii"))
        new.replace(path)
    return found


# ---------------------------------------------------------------- restoring one

@dataclass
class Restored:
    backup: Backup
    anchor: anchors.AnchorReport
    older: bool = False                                  # it was asked for although the anchor knows more entries


def _lay_out(folder: Path, root: Path, names: list[str]) -> Project:
    """These files of a backup where a project has them, with the one setting that reading them needs."""
    (root / "governance").mkdir(parents=True)
    (root / "governance/organization.yml").write_text("adapters:\n  ledger_store: jsonl\n", encoding="utf-8", newline="\n")
    for name in names:
        first, _, rest = name.partition("/")
        place = root / (f"{FOLDERS_IN[first]}/{rest}" if rest else PLACES[name])
        place.parent.mkdir(parents=True, exist_ok=True)
        write_through(place, (folder / name).read_bytes())
    return Project(root)


def _hold(project: Project, backup: Backup, against: Path | None, older: bool) -> Restored:
    """Whether all of it holds, read back from where it was put. against: the anchors of whoever restores it."""
    lines, kept, there = ledger_store(project).read_lines(), proofs.verify(project), snapshots.verify_snapshots(project)
    wrong = [*ledger.lines_problems(lines), *(f"definition altered: {x}" for x in there.altered), *(f"definition missing: {x}" for x in there.missing),
             *(f"proof missing: {x}" for x in kept.missing), *(f"proof wrong: {x}" for x in kept.wrong)]
    now = {"entries": len(lines), "definitions": there.count, "proofs": kept.sign_ins + kept.unused, "trail": _count(project.root / audit_trail.FILE), "people": _count(project.root / PEOPLE)}
    wrong += [f"{now[c]} {c}, and {backup.counts[c]} when the backup was made" for c in COUNTS if now[c] != backup.counts[c]]
    if ledger.head_of(lines) != backup.head:
        wrong.append("its newest entry isn't the one it had when the backup was made")
    anchor = anchors.check(project, against, kept) if against else anchors.AnchorReport(after=len(lines))
    wrong += anchor.problems
    if wrong:
        raise BackupError("it doesn't hold, so nothing was kept of it: " + "; ".join(wrong))
    if anchor.short and not older:
        raise TooOld("it is older than your last anchor, so nothing was kept of it: " + "; ".join(anchor.short))
    return Restored(backup, anchor, bool(anchor.short))


def restore_files(folder: Path, target: Path, against: Path | None = None, older: bool = False) -> Restored:
    backup = look(folder)
    if backup.store != FILE:
        raise BackupError("this backup is of a database, and is restored into one")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise BackupError("that folder isn't empty, and a restore never writes over anything. Name a new one")
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.parent / f".unfinished-{secrets.token_hex(4)}"
    try:
        project = _lay_out(folder, part, list(backup.files))
        found = _hold(project, backup, against, older)
        audit_trail.add(project, [audit_trail.line(audit_trail.RESTORED, entry=backup.head if backup.counts["entries"] else "")])
        (part / audit_trail.LOCK).unlink()
        (part / "governance/organization.yml").unlink()
        if target.exists():
            target.rmdir()
        part.rename(target)
    except OSError as e:
        raise BackupError(f"nothing was restored: a file couldn't be read or written ({e.__class__.__name__})") from None
    finally:
        shutil.rmtree(part, ignore_errors=True)
    return found


def restore_database(folder: Path, container: str, admin: Callable[[str], object], database: str, against: Path | None = None, older: bool = False) -> Restored:
    """admin: opens a connection as the server's administrator to the database of that name. Everything in the copy runs as cs_owner, who may do nothing outside this
    one database. A database that this makes and that doesn't hold is removed again."""
    backup = look(folder)
    if backup.store != DATABASE:
        raise BackupError("this backup is of a ledger in a file, and is restored into a folder")
    with contextlib.closing(admin("postgres")) as conn:
        made = postgres_tables.make_database(conn, database)
    try:
        with contextlib.closing(admin(database)) as conn:
            if not postgres_tables.is_empty(conn):
                raise BackupError("that database isn't empty, and a restore never writes over anything. Name a new one")
            postgres_tables.hand_over(conn)
            tool(container, "pg_restore", "--username", postgres_tables.OWNER, "--dbname", database, "--no-password", "--single-transaction", "--exit-on-error",
                 data=(folder / DUMP).read_bytes())
            if wrong := postgres_tables.differences(conn):
                raise BackupError("the restored tables aren't as this version expects, so nothing was kept of it: " + "; ".join(wrong))
            with tempfile.TemporaryDirectory(prefix="counterscribe-restored-") as tmp:
                return _hold(_read_back(conn, folder, Path(tmp) / "project", backup), backup, against, older)
    except BaseException:
        if made:
            with contextlib.closing(admin("postgres")) as conn:
                postgres_tables.drop_database(conn, database)
        raise


def _read_back(conn, folder: Path, root: Path, backup: Backup) -> Project:
    """What the database holds now, as files, so the same rules look at it. The plain ledger beside the copy has to say the same."""
    project = _lay_out(folder, root, [n for n in ("people.jsonl", "ledger_anchors.jsonl") if n in backup.files])
    data = _as_lines([raw for raw, in conn.execute("SELECT raw FROM counterscribe.ledger ORDER BY seq")])
    if data != (folder / LEDGER).read_bytes():
        raise BackupError(f"the copy of the database and {LEDGER} don't hold the same entries, so nothing was kept of it")
    write_through(root / LEDGER_FILE, data)
    for what, command in ((DEFINITIONS, "SELECT name, body FROM counterscribe.signed_definitions"), (PROOFS, "SELECT name, body FROM counterscribe.proofs")):
        for name, body in conn.execute(command):
            path = root / FOLDERS[what] / f"{name}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(bytes(body))
    trail = _as_lines([x for x, in conn.execute("SELECT line FROM counterscribe.audit ORDER BY id")])
    (root / audit_trail.FILE).parent.mkdir(parents=True, exist_ok=True)
    (root / audit_trail.FILE).write_bytes(trail)
    return project


def words(found: Restored) -> list[str]:
    """What a restore showed, for a person."""
    b, c = found.backup, found.backup.counts
    return [f"  Backup made at {b.made_at}, every file unchanged since", f"  Chain: intact, {c['entries']} entries, the newest {b.head.removeprefix('sha256:')[:12]}",
            f"  Definitions: {c['definitions']}, and each matches its name", f"  Proofs: {c['proofs']}, and every entry that needs one has it",
            f"  People: {c['people']}. Audit trail: {c['trail']} lines",
            *(["  Anchor: OLDER THAN YOUR LAST ANCHOR. " + "; ".join(found.anchor.short) + ". You asked for it anyway"] if found.older else
              anchors.words(found.anchor) or ["  Anchor: none"])]
