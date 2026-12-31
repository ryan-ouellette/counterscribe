"""Moving a ledger from its file into PostgreSQL, and back (docs/plans/platform.md, section 3.5).

    source(project)            the ledger in a file with all that belongs to it, once all of it verifies. Read only: nothing here opens the file for writing
    copy(found, conn)          into tables that hold nothing, in one transaction, which is compared before it is saved
    compare(found, conn)       as many entries, the same newest hash, every definition and proof under the hash of its bytes, and the same file byte for byte
    export(conn, path)         the ledger as a file again. Never over one
    goes_back(old, new)        whether that file is the old one with lines at its end at most, which is what sign.py check-append asks
    rehearse(project, conn)    all of it, one after the other, on a throwaway database

Everything is one transaction, so a move that is stopped leaves the tables as empty as they were: there is no half copy that could be taken for a finished one.
No setting is changed here. This repo's ledger stays the file.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import audit_trail, ledger, postgres_tables, proofs, snapshots
from .kept import DEFINITIONS, FOLDERS, NAME, PROOFS, write_through
from .ledger_store import LEDGER_FILE, append_only_problems, in_database
from .project import Project

TABLES = ("ledger", "signed_definitions", "proofs", "audit")
_COUNT = "SELECT " + ", ".join(f"(SELECT count(*) FROM counterscribe.{t})" for t in TABLES)
WHO = "rehearsal"                                        # nobody. Only ever in a throwaway database


class MoveError(RuntimeError):
    """It wasn't moved. The text says why, and never what the ledger holds."""


@dataclass(frozen=True)
class Source:
    data: bytes                                          # the file as it is
    raws: tuple[str, ...]
    head: str
    definitions: dict[str, bytes]
    proofs: dict[str, bytes]
    trail: tuple[str, ...]

    @property
    def file_hash(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


def _lines(data: bytes) -> list[ledger.Line]:
    return [ledger.parse_line(n, raw) for n, raw in enumerate(data.decode("utf-8").split("\n")[:-1], start=1)]


def _as_file(raws) -> bytes:
    return "".join(raw + "\n" for raw in raws).encode("utf-8")


def source(project: Project) -> Source:
    if in_database(project):
        raise MoveError("this ledger is in a database already")
    try:
        data = (project.root / LEDGER_FILE).read_bytes()  # first: whatever an entry points at was there before it
        lines, trail = _lines(data), audit_trail.everything(project)
        kept, there = proofs.verify(project), snapshots.verify_snapshots(project)
        files = {what: {p.stem: p.read_bytes() for p in sorted((project.root / FOLDERS[what]).glob("*.json")) if NAME.fullmatch(p.stem)} for what in (DEFINITIONS, PROOFS)}
    except (OSError, UnicodeDecodeError) as e:
        raise MoveError(f"the ledger can't be read ({e.__class__.__name__})") from None
    wrong = [*ledger.lines_problems(lines), *(["the file has an empty line, another kind of line break or no end"] if _as_file(x.raw for x in lines) != data or b"\r" in data else []),
             *(["the audit trail has a line that can't be read"] if any(not audit_trail.readable(x) for x in trail) else []),
             *(f"definition altered: {x}" for x in there.altered), *(f"definition missing: {x}" for x in there.missing),
             *(f"proof missing: {x}" for x in kept.missing), *(f"proof wrong: {x}" for x in kept.wrong)]
    if wrong or not lines:
        raise MoveError("the ledger doesn't verify, so nothing was moved: " + "; ".join(wrong or ["it is empty"]))
    return Source(data, tuple(x.raw for x in lines), ledger.head_of(lines), files[DEFINITIONS], files[PROOFS], tuple(trail))


def copy(found: Source, conn) -> None:
    """conn: the administrator's, outside a transaction. The tables have to be this version's, and empty."""
    with conn.transaction():
        if wrong := postgres_tables.differences(conn):
            raise MoveError("the database isn't as this version expects, so nothing was moved: " + "; ".join(wrong))
        conn.execute("LOCK TABLE " + ", ".join(f"counterscribe.{t}" for t in TABLES) + " IN EXCLUSIVE MODE")      # nobody else writes until this is done
        if any(conn.execute(_COUNT).fetchone()):
            raise MoveError("that database isn't empty, and a move never adds to what is there. Name a new one")
        conn.execute("SET LOCAL ROLE cs_owner")
        with conn.cursor() as c:
            c.executemany("INSERT INTO counterscribe.signed_definitions (name, body) VALUES (%s, %s)", list(found.definitions.items()))
            c.executemany("INSERT INTO counterscribe.proofs (name, body) VALUES (%s, %s)", list(found.proofs.items()))
            for seq, raw in enumerate(found.raws, start=1):
                _add(c, seq, raw)
            c.executemany("INSERT INTO counterscribe.audit (at, what, line) VALUES (%s, %s, %s)", [audit_trail.columns(x) for x in found.trail])
        compare(found, conn)                             # before it is saved: one that differs never exists


def _add(conn, seq: int, raw: str) -> None:
    conn.execute("INSERT INTO counterscribe.ledger (seq, raw, hash, prev) VALUES (%s, %s, %s, %s)", (seq, raw, ledger.line_hash(raw), ledger.parse_line(seq, raw).entry["prev"]))


def _read(conn) -> bytes:
    return _as_file(raw for raw, in conn.execute("SELECT raw FROM counterscribe.ledger ORDER BY seq"))


def compare(found: Source, conn) -> None:
    """Raises MoveError with everything that isn't the same."""
    data = _read(conn)
    lines, wrong = _lines(data), []
    if len(lines) != len(found.raws):
        wrong.append(f"{len(lines)} entries, and {len(found.raws)} in the file")
    if ledger.head_of(lines) != found.head or conn.execute("SELECT hash FROM counterscribe.ledger ORDER BY seq DESC LIMIT 1").fetchone() != (found.head,):
        wrong.append("another newest hash")
    if hashlib.sha256(data).hexdigest() != found.file_hash:
        wrong.append("the exported file would have another hash")
    for what, table, wanted in (("definitions", "signed_definitions", found.definitions), ("proofs", "proofs", found.proofs)):
        there = {name: bytes(body) for name, body in conn.execute(f"SELECT name, body FROM counterscribe.{table}")}
        if there != wanted or any(hashlib.sha256(body).hexdigest() != name for name, body in there.items()):
            wrong.append(f"the {what} aren't the same")
    if tuple(x for x, in conn.execute("SELECT line FROM counterscribe.audit ORDER BY id")) != found.trail:
        wrong.append("the audit trail isn't the same")
    if wrong:
        raise MoveError("the copy isn't the same as the file: " + "; ".join(wrong))


def export(conn, path: Path) -> bytes:
    if path.exists():
        raise MoveError("there is a file of that name already, and an export never writes over one")
    data = _read(conn)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_through(path, data)
    return data


def goes_back(old: bytes, new: bytes) -> int:
    """How many lines the new file has more. Raises MoveError when it isn't the old one with lines at its end, or doesn't verify."""
    if not new.startswith(old):
        raise MoveError("the export isn't the old file with lines at its end, so it can't take its place")
    if wrong := ledger.lines_problems(_lines(new)):
        raise MoveError("the export doesn't verify: " + "; ".join(wrong))
    return new[len(old):].count(b"\n")


# ---------------------------------------------------------------- the rehearsal

def _made_up(found: Source) -> str:
    """One more line, by nobody, about nothing. It only ever goes into the throwaway database, to see what an export with a new entry looks like."""
    today = dt.date.today().isoformat()
    entry = {"schema": 3, "section": ledger.METADATA, "item": "metric:made-up-for-the-rehearsal", "kind": "metric", "action": "sign", "fingerprint": "sha256:" + "0" * 64, "signer": WHO,
             "signer_role": ledger.ROLES[0], "git_name": WHO, "git_email": WHO, "method": "sign", "signed_on": today, "signed_at": f"{today}T00:00:00", "rubric_version": 1, "rubric_hash": "sha256:" + "0" * 64}
    if wrong := ledger.new_entry_problems([entry], _lines(found.data)):
        raise MoveError("not checked: the way back with a new entry, because one can't be made up for this ledger: " + "; ".join(wrong))
    return ledger.chained_lines(found.head, [entry])[0][0]


def _check_append(root: Path, old: bytes, new: bytes) -> str:
    """What sign.py check-append says when the export takes the committed file's place, in a git folder of its own."""
    path = root / LEDGER_FILE
    path.parent.mkdir(parents=True)
    path.write_bytes(old)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for asked in (("init", "--quiet"), ("add", LEDGER_FILE), ("commit", "--quiet", "--no-verify", "-m", WHO)):
        done = subprocess.run(["git", "-c", f"user.name={WHO}", "-c", f"user.email={WHO}", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *asked], cwd=root, env=env, capture_output=True,
                              timeout=60)
        if done.returncode:
            raise MoveError(f"not checked: check-append, because git {asked[0]} failed in the throwaway folder")
    path.write_bytes(new)
    said = append_only_problems(Project(root))
    if not said.ok:
        raise MoveError("check-append refuses the export: " + "; ".join(said.problems))
    return said.working_file


def rehearse(project: Project, conn) -> list[str]:
    """Every step on this throwaway database, and what each showed. conn: the administrator's. Raises MoveError at the first that doesn't hold."""
    found = source(project)
    out = [f"1. The file verifies: {len(found.raws)} entries, {len(found.definitions)} definitions, {len(found.proofs)} proofs, {len(found.trail)} lines of the audit trail",
           f"   newest hash {found.head}", f"   file hash   sha256:{found.file_hash}"]
    copy(found, conn)
    out.append("2. Copied into an empty database, in one transaction")
    compare(found, conn)
    out.append(f"3. Compared: {len(found.raws)} entries, the same newest hash, and every definition is under the hash of its bytes")
    try:
        copy(found, conn)
    except MoveError:
        out.append("   a second copy into the same database is refused")
    else:
        raise MoveError("a database that isn't empty was written to")
    with tempfile.TemporaryDirectory(prefix="counterscribe-move-", ignore_cleanup_errors=True) as tmp:
        back = export(conn, Path(tmp) / "same.jsonl")
        if hashlib.sha256(back).hexdigest() != found.file_hash or (Path(tmp) / "same.jsonl").read_bytes() != found.data:
            raise MoveError("the exported file isn't the same")
        out.append(f"4. Exported again: the same file, byte for byte (sha256:{found.file_hash})")
        with conn.transaction():
            _add(conn, len(found.raws) + 1, _made_up(found))
        new = export(conn, Path(tmp) / "more.jsonl")
        more = goes_back(found.data, new)
        said = _check_append(Path(tmp) / "back", found.data, new)
        out.append(f"5. Went back: with {more} made-up entry signed meanwhile, the export is the old file and {more} line at its end")
        out.append(f"   it verifies, and check-append accepts it in place of the file ({said})")
    if source(project) != found:
        raise MoveError("the ledger changed while this ran. Nothing here writes to it, so somebody signed: run it again")
    out.append("The real ledger file is as it was, and no setting was changed.")
    return out
