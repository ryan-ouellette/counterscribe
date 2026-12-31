"""PostgreSQL in Docker for a practice copy, or for tests: started, made ready and removed again by a program of its own (docs/plans/platform.md, 8.4 and 8.5).

    python scripts/practice_database.py            started by run_web.ps1 -Practice -People, through countersign_core/practice_database.py
    python scripts/practice_database.py --restore FOLDER    the same, with what a backup holds in place of empty tables
    python scripts/practice_database.py --try FOLDER [--anchors FILE]    restores a backup in a database that is thrown away, says how it went, and ends (ledger_care.py)
    python scripts/practice_database.py --tests    started by tests/database.py

It says one line, as JSON: {"problem": "what to do"}, or where the database is and the passwords of cs_app and cs_trail, for the program that started it. Then it answers one
request, {"backup": folder, "project": folder}, as often as it is asked, with {"made": folder} or {"problem": ...}, until that program ends or closes its end, however that happens, and removes the container. So nothing is left behind by a program that was stopped.

Why it is a program of its own: it makes the tables as their owner and the backups as cs_backup, and the app must never hold those passwords. The administrator's password is made here, works
until the tables are there, and is then taken away. Nobody gets one for cs_owner. With --tests, the tests also get the administrator's, to try what must be refused.
No password is in a command, a file, a log or a message: Docker takes the administrator's from this process's own environment by its name.

The container is on 127.0.0.1 only, has a name of its own, and is the only one this ever removes. It never downloads an image.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from countersign_core import backups, ledger_move, postgres_store, postgres_tables  # noqa: E402
from countersign_core.ledger_store import LedgerDown  # noqa: E402
from countersign_core.project import Project  # noqa: E402

IMAGE = "postgres:18.7-alpine@sha256:8b91ad9fee480dd9c050dd82285299bd6922db2a7cf19afb00fdb936ec561ce5"
PORT = 5433
NAME, ADMIN = "counterscribe", "postgres"
MEMORY = "256m"
WAIT_SECONDS = 90
LABEL, TESTS_LABEL = "counterscribe.practice=database", "counterscribe.tests=database"
SETTINGS = ("max_connections=30", "shared_buffers=32MB", "log_statement=none", "log_min_error_statement=panic", "log_parameter_max_length_on_error=0")


class NotStarted(RuntimeError):
    """The text says what to do, and holds no password."""


def docker(*args: str, env: dict | None = None) -> str | None:
    """What it said, or None when it failed."""
    try:
        done = subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=env, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise NotStarted("Docker isn't on this computer, and the database needs it.") from None
    except subprocess.TimeoutExpired:
        raise NotStarted("Docker doesn't answer. Restart Docker Desktop, then try again.") from None
    return done.stdout.strip() if done.returncode == 0 else None


def check(tests: bool) -> None:
    if docker("ps", "--quiet") is None:
        raise NotStarted("Docker isn't running. Open Docker Desktop, wait until it says it is running, then try again.")
    if docker("image", "inspect", IMAGE, "--format", "{{.Id}}") is None:
        raise NotStarted(f"The PostgreSQL image isn't on this computer. Run docker pull {IMAGE}, then try again.")
    if tests:
        return
    if older := (docker("ps", "-a", "--filter", f"label={LABEL}", "--format", "{{.Names}}") or "").split():
        raise NotStarted(f"A practice database from an earlier start is still there. If no other window uses it, run docker rm -f -v {' '.join(older)}, then try again.")
    if postgres_store.port_taken(PORT):
        raise NotStarted(f"Another program uses port {PORT}, which the practice database needs. Stop that program (docker ps shows whether it is a container), then try again.")


def command(container: str, tests: bool) -> list[str]:
    settings = (*SETTINGS, "fsync=off", "full_page_writes=off") if tests else SETTINGS
    return ["run", "--detach", "--rm", "--pull=never", "--name", container, "--label", TESTS_LABEL if tests else LABEL, "--memory", MEMORY, "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--user", "postgres", "--publish", f"127.0.0.1:{'' if tests else PORT}:5432",
            "--env", "POSTGRES_PASSWORD", "--env", f"POSTGRES_DB={NAME}", IMAGE, "postgres", *(part for s in settings for part in ("-c", s))]


def make_ready(port: int, admin: str, passwords: dict[str, str], restore: Callable[[], None] | None = None) -> None:
    """Waits until it answers, then makes the roles and the tables, or restores the tables from a backup."""
    access, until = postgres_store.Access(port, NAME, admin, ADMIN), time.monotonic() + WAIT_SECONDS
    while True:
        try:
            conn = postgres_store.connect(access)
            break
        except LedgerDown:
            if time.monotonic() > until:
                raise NotStarted(f"The database didn't answer within {WAIT_SECONDS} seconds.") from None
            time.sleep(0.3)
    with contextlib.closing(conn):
        postgres_tables.make_roles(conn, passwords)
        if restore:
            return restore()
        postgres_tables.make_tables(conn)
        if wrong := postgres_tables.differences(conn):
            raise NotStarted("The database's tables aren't as this version expects: " + "; ".join(wrong))


def take_away(port: int, admin: str) -> None:
    """From here on nobody can sign in to this database as its administrator."""
    with contextlib.closing(postgres_store.connect(postgres_store.Access(port, NAME, admin, ADMIN))) as conn:
        conn.execute("ALTER ROLE postgres PASSWORD NULL")


def remove(container: str) -> bool:
    with contextlib.suppress(NotStarted):
        docker("rm", "--force", "--volumes", container)
        return docker("ps", "-a", "--filter", f"name=^{container}$", "--format", "{{.Names}}") == ""
    return False


def say(**what) -> None:
    print(json.dumps(what), flush=True)


def answer(asked: str, container: str, port: int, password: str) -> None:
    """One backup, made here because the app has no password for it."""
    try:
        wanted = json.loads(asked)
        access = postgres_store.Access(port, NAME, password, postgres_tables.BACKUP)
        made = backups.from_database(container, access, Path(wanted["project"]), Path(wanted["backup"]), practice=True)
        say(made=str(made.folder), entries=made.counts["entries"], proofs=made.counts["proofs"])
    except backups.BackupError as e:
        say(problem=str(e))
    except Exception as e:                               # never its words: they could repeat what the ledger holds
        say(problem=f"no backup was made ({e.__class__.__name__})")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tests", action="store_true")
    parser.add_argument("--restore", type=Path)
    parser.add_argument("--try", dest="attempt", type=Path)
    parser.add_argument("--move", type=Path)
    parser.add_argument("--anchors", type=Path)
    parser.add_argument("--older", action="store_true")
    args = parser.parse_args(argv)
    tests, folder = args.tests, args.restore or args.attempt
    aside = tests or args.attempt is not None or args.move is not None            # beside whatever else runs: a port of Docker's choice
    signal.signal(signal.SIGINT, signal.SIG_IGN)         # Ctrl+C is for the app, which then closes its end
    admin, container = secrets.token_urlsafe(32), f"counterscribe-{'tests' if aside else 'practice'}-db-{secrets.token_hex(4)}"
    passwords = {role: secrets.token_urlsafe(32) for role in (postgres_tables.ROLES if tests else (postgres_tables.APP, postgres_tables.TRAIL, postgres_tables.BACKUP))}
    started = False
    try:
        if folder:
            backups.look(folder)                         # before anything is started
        check(aside)
        started = True                                   # also when it fails halfway: there may be a container then
        if docker(*command(container, aside), env={**os.environ, "POSTGRES_PASSWORD": admin}) is None:
            raise NotStarted("Docker couldn't start the database's container.")
        port = int((docker("port", container, "5432/tcp") or ":0").splitlines()[0].rsplit(":", 1)[1])
        if not port:
            raise NotStarted("The database's container stopped while it was starting.")
        found = []

        def restore() -> None:
            found.append(backups.restore_database(folder, container, lambda name: postgres_store.connect(postgres_store.Access(port, name, admin, ADMIN)), NAME,
                                                  args.anchors, args.older))
        make_ready(port, admin, passwords, restore if folder else None)
        if args.move:
            with contextlib.closing(postgres_store.connect(postgres_store.Access(port, NAME, admin, ADMIN))) as conn:
                say(rehearsed=ledger_move.rehearse(Project(args.move), conn))
            return 0
        if args.attempt:
            say(restored=backups.words(found[0]), older=found[0].older)
            return 0
        if not tests:
            take_away(port, admin)
        say(port=port, database=NAME, container=container, password=passwords[postgres_tables.APP], trail=passwords[postgres_tables.TRAIL],
            **({"admin": admin, "passwords": passwords} if tests else {}))
        del admin
        for asked in sys.stdin:                          # until the program that started this ends or closes its end
            answer(asked, container, port, passwords[postgres_tables.BACKUP])
        return 0
    except (NotStarted, LedgerDown, backups.BackupError, ledger_move.MoveError) as e:
        say(problem="The database stopped answering while it was starting." if isinstance(e, LedgerDown) else str(e))
        return 1
    finally:
        if started and not remove(container):
            print(f"The database may still be there. Run docker rm -f -v {container}", file=sys.stderr, flush=True)
        elif started:
            print("The database is stopped and removed.", file=sys.stderr, flush=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
