"""Keycloak for the practice copy (docs/plans/platform.md, sections 8.1, 8.3 and 8.5): made-up people who really sign in, on this computer only.

    PracticePeople(home, port_taken)
        check()              raises NotStarted, with one line that says what to do, before anything is started
        running(ready)       Keycloak in Docker for as long as this lasts. ready() says whether it answers yet
        said()               the people and this run's passwords, for the window it was started from and nowhere else

The people, their roles and the app are in fixtures/sign_in/counterscribe-practice-realm.json, with a ${NAME} where each password goes. Every password is new at each
start. It reaches the container through this process's own environment by name, so it is in no command, no file here and no message. The container has a name
of its own, is removed at the end, and is the only one this ever stops. It never downloads an image.

Reaches no network: whoever starts it says how to ask whether a port is taken and whether Keycloak answers (scripts/web_app/oidc_client.py).
"""

from __future__ import annotations

import collections
import contextlib
import ctypes
import json
import os
import secrets
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from .ledger import ROLES
from .settings import ADMIN, VIEWER

IMAGE = "quay.io/keycloak/keycloak:26.8.4@sha256:d6fa62cdbf02f731d58ecc23d26dc90d3696a7bd839d6452189ad19b454bb165"
REALM = "counterscribe-practice"
REALM_FILE = Path(__file__).resolve().parents[2] / "fixtures" / "sign_in" / f"{REALM}-realm.json"
PORT = 8180
AT = f"http://localhost:{PORT}"                          # by name: a passkey needs one
LABEL = "counterscribe.practice=keycloak"
MEMORY = "1g"
FREE_MB = 3 * 1024
WAIT_SECONDS = 240
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"              # none that look alike


class NotStarted(RuntimeError):
    """Keycloak isn't there. The text says what to do, and holds no password."""


def _password() -> str:
    return "-".join("".join(secrets.choice(LETTERS) for _ in range(5)) for _ in range(4))


def free_mb() -> int | None:
    """Memory that programs can still take, or None when this computer can't say."""
    if os.name == "nt":
        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in "total free page_total page_free virtual_total virtual_free more".split()]
        status = Status(length=ctypes.sizeof(Status))
        return status.free // 2**20 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None
    with contextlib.suppress(OSError, ValueError, IndexError):
        line = next((x for x in Path("/proc/meminfo").read_text(encoding="ascii").splitlines() if x.startswith("MemAvailable:")), "")
        return int(line.split()[1]) // 1024
    return None


class PracticePeople:
    def __init__(self, home: str, port_taken: Callable[[str], bool], run: Callable = subprocess.run, start: Callable = subprocess.Popen,
                 free: Callable[[], int | None] = free_mb):
        self._port_taken, self._run, self._start, self._free = port_taken, run, start, free
        realm = json.loads(REALM_FILE.read_text(encoding="utf-8"))
        client, = realm["clients"]
        self.issuer, self.client_id = f"{AT}/realms/{REALM}", client["clientId"]
        # the others in the list only open models (practice.ACCESS): they are no role here, and nobody gets in with one alone
        self.roles = {r["name"]: r["description"] for r in realm["roles"]["client"][self.client_id] if r["description"] in (*ROLES, VIEWER, ADMIN)}
        self.links = {u["id"]: f"contoso-{u['username']}" for u in realm["users"]
                      if any(self.roles.get(r) in ROLES for r in u["clientRoles"].get(self.client_id, []))}     # the made-up signers of a practice copy
        self._people = [(f"{u['firstName']} {u['lastName']}", u["username"], u["credentials"][0]["value"][2:-1]) for u in realm["users"]]
        self.secret = secrets.token_urlsafe(32)
        self._given = {"CS_CLIENT_SECRET": self.secret, "CS_HOME": home, "KC_BOOTSTRAP_ADMIN_USERNAME": "practice-admin",
                       "KC_BOOTSTRAP_ADMIN_PASSWORD": secrets.token_urlsafe(32), **{name: _password() for _, _, name in self._people}}
        self.container = f"counterscribe-practice-{secrets.token_hex(4)}"

    def said(self) -> str:
        """Never the admin's password: nobody needs it."""
        rows = [f"  {name:<18} username {user:<9} password {self._given[password]}" for name, user, password in self._people]
        return "\n".join(["Made-up people. These passwords work for this run only, and are shown only here:", *rows])

    # ---- before anything starts

    def _docker(self, *args: str) -> str | None:
        """What it said, or None when it failed."""
        try:
            done = self._run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        except FileNotFoundError:
            raise NotStarted("Docker isn't on this computer, and -People needs it. Without -People, practice works as before.") from None
        except subprocess.TimeoutExpired:
            raise NotStarted("Docker doesn't answer. Restart Docker Desktop, then try again.") from None
        return done.stdout if done.returncode == 0 else None

    def check(self) -> None:
        running = self._docker("ps", "--format", "{{.Names}} {{.Image}}")
        if running is None:
            raise NotStarted("Docker isn't running. Open Docker Desktop, wait until it says it is running, then try again.")
        if "openmetadata" in running.lower():
            raise NotStarted("OpenMetadata is running, and both don't fit in memory. Run docker compose stop in OpenMetadata's folder, then try again.")
        older = (self._docker("ps", "-a", "--filter", f"label={LABEL}", "--format", "{{.Names}}") or "").split()
        if older:
            raise NotStarted(f"A practice Keycloak from an earlier start is still there. If no other window uses it, run docker rm -f {' '.join(older)}, then try again.")
        free = self._free()
        if free is None:
            raise NotStarted("This computer doesn't say how much memory is free, so nothing was started.")
        if free < FREE_MB:
            raise NotStarted(f"Only {free / 1024:.1f} GB of memory is free, and this needs {FREE_MB // 1024}. Close some programs, then try again.")
        if self._port_taken(AT):
            raise NotStarted(f"Another program uses port {PORT}. Stop it, then try again.")
        if self._docker("image", "inspect", IMAGE, "--format", "{{.Id}}") is None:
            raise NotStarted(f"The Keycloak image isn't on this computer. Run docker pull {IMAGE}, then try again.")

    # ---- while it runs

    def _command(self) -> list[str]:
        """No value of a password: Docker takes each from this process's environment by its name."""
        return ["docker", "run", "--rm", "--pull=never", "--name", self.container, "--label", LABEL, "--memory", MEMORY, "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--publish", f"127.0.0.1:{PORT}:8080",
                "--mount", f"type=bind,source={REALM_FILE},target=/opt/keycloak/data/import/{REALM_FILE.name},readonly",
                *(part for name in self._given for part in ("--env", name)), "--env", "JAVA_OPTS_KC_HEAP=-XX:MaxRAMPercentage=50 -XX:InitialRAMPercentage=30",
                IMAGE, "start-dev", "--import-realm", f"--hostname={AT}"]

    @contextlib.contextmanager
    def running(self, ready: Callable[[], bool], sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> Iterator[None]:
        last: collections.deque[str] = collections.deque(maxlen=200)
        process = None
        try:
            process = self._start(self._command(), env={**os.environ, **self._given}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
            threading.Thread(target=lambda: last.extend(process.stdout), daemon=True).start()          # kept in memory only, and read so it never fills up
            until = clock() + WAIT_SECONDS
            while not ready():
                if process.poll() is not None:
                    sleep(1)
                    raise NotStarted("Keycloak stopped while it was starting. " + self._why(last))
                if clock() > until:
                    raise NotStarted(f"Keycloak didn't answer within {WAIT_SECONDS // 60} minutes. " + self._why(last))
                sleep(2)
            yield
        finally:
            if process is not None:
                self._remove(process)

    def _why(self, last) -> str:
        """The last thing it complained about, with every password taken out."""
        lines = [line.strip() for line in list(last)]
        line = next((x for x in reversed(lines) if "ERROR" in x or "error" in x.lower()), lines[-1] if lines else "It said nothing.")
        for value in sorted(self._given.values(), key=len, reverse=True):
            line = line.replace(value, "[hidden]")
        return line[:300]

    def _remove(self, process) -> None:
        """This run's own container, by its name. A second Ctrl+C can't stop this halfway."""
        main = threading.current_thread() is threading.main_thread()
        before = signal.signal(signal.SIGINT, signal.SIG_IGN) if main else None
        try:
            with contextlib.suppress(NotStarted):
                self._docker("rm", "--force", self.container)
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(30)
            try:
                left = self._docker("ps", "-a", "--filter", f"name=^{self.container}$", "--format", "{{.Names}}")
            except NotStarted:
                left = None
            print("Keycloak is stopped and removed." if left is not None and not left.strip() else
                  f"Keycloak may still be there. Run docker rm -f {self.container}", flush=True)
        finally:
            if main:
                signal.signal(signal.SIGINT, before)
