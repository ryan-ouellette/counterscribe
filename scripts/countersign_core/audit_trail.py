"""The audit trail (N-006; docs/plans/platform.md, section 5): what happened around the decisions, a line each, added and never changed.

    line(what, who, why, ...)       one finished line, or TrailError: nothing but the words in WORDS, a signer ID, hashes, times and counts gets in
    add(project, lines)             write them. Raises NoTrail when that can't be done: then nobody signs in, and nothing is signed
    Trail(project)                  the web app's: must(...) writes now or raises; count(...) puts many of the same thing together, and never raises
    page(project, ...)              what the Admin's screen shows, in plain words
    report(project, hashes)         for verify: lines, what was started and never finished, and lines that can't be read
    remove_old(project, days)       the owner's command, for a trail in a file. In a database only its owner can (postgres_tables.remove_old_lines)

A line never holds a name, an address, a token, what somebody typed, a model or a table. Not by care alone: line() has nowhere to put them, and refuses
every value that isn't one it knows. A refusal is one of the fixed words here, never the message a person saw.

With the file ledger the trail is governance/private/trail.jsonl, which git ignores. With the database it is a table that the app's role adds to and can't read.
Before a ledger entry comes its line, with the hash the entry will have (signing.py): in the database both are saved together, with a file the line is on disk first.
So a line whose entry isn't in the ledger is one that was started and never finished. The trail isn't chained. If the two disagree, the ledger is right.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from . import ledger
from .ledger_store import LedgerDown, NoTrail, in_database, ledger_store, only_writer
from .project import Project

FILE = "governance/private/trail.jsonl"
LOCK = "governance/private/trail.lock"
NOBODY = "nobody"

_ON_THE_WAY = ("cancelled", "unreachable", "refused")
SIGNED_IN, NOT_IN, SIGNED_OUT = "signed_in", "sign_in_refused", "signed_out"
PROVED, NOT_PROVED = "proof_accepted", "proof_refused"
SIGNING, WITHDRAWING, NOT_SIGNED, NOT_WITHDRAWN = "signing", "withdrawing", "sign_refused", "withdraw_refused"
NOT_SEEN, LINKED, ANCHORED, BACKED_UP, RESTORED, EXPORTED, REMOVED, SETTINGS = (
    "not_theirs", "person_linked", "anchor_written", "backed_up", "restored", "exported", "old_lines_removed", "settings_changed")
LOADED, REWORDED, PUT_ASIDE, WROTE = "earlier_drafts_loaded", "draft_changed", "draft_rejected", "description_written"
ASKED, ASKED_ENDED, ASKED_CHANGE = "ai_asked", "ai_ended", "ai_asked_change"                            # never what was asked for, nor what anybody typed
PUBLISHING, PUBLISHED, NOT_PUBLISHED = "publishing_started", "published", "publish_refused"            # started is written before the model is touched
UNDOING, PUT_BACK, NOT_PUT_BACK = "putting_back_started", "put_back", "putting_back_refused"
_NOT_IN_THE_MODEL = {"changed": "the model or the signatures had changed", "desktop": "Power BI Desktop was running, or that couldn't be told", "in_use": "the file was in use",
                     "used": "the look was used or unknown", "expired": "the look was too old", "in_part": "it stopped in the middle", "refused": "the model couldn't be written to"}
_ASKING_ENDED = {"done": "it finished", "stopped": "a person stopped it", "busy": "the AI was busy", "limit": "the AI's limit was reached", "unreachable": "the AI couldn't be reached",
                 "not_allowed": "that AI isn't allowed here", "no_key": "the AI didn't accept the key", "off": "AI is switched off", "largest": "it was as much as one request may ask",
                 "held_back": "something was held back", "bad_answer": "the answer couldn't be used", "not_now": "the draft had changed", "broke": "it stopped unexpectedly"}
_NOT_WRITTEN = {"changed": "the facts had changed", "busy": "another program was writing", "down": "the database didn't answer", "refused": "the ledger refused it",
                "used": "the check was used or unknown", "expired": "the check was too old", "not_confirmed": "it wasn't confirmed", "not_proved": "there was no proof",
                "late": "the proof was too old", "no_trail": "this trail couldn't be written", "clocks": "this computer's clock and the sign-in service's don't agree"}
_NOT_IN = {"cancelled": "they came back without signing in", "unreachable": "the sign-in service couldn't be reached", "refused": "the answer couldn't be trusted",
           "again": "it was used, too old or replaced", "no_role": "they have no role here"}
_NOT_PROVED = {**{k: _NOT_IN[k] for k in _ON_THE_WAY}, "different_person": "somebody else signed in", "no_time": "the service didn't say when they signed in",
               "old_sign_in": "the service used an earlier sign-in", "personal": "the proof would hold personal details", "weaker": "the sign-in wasn't strong enough",
               "role_gone": "the chosen role is gone", "too_long": "it took too long"}
# every word a line may use, what it says on the screen, and the reasons that go with it
WORDS: dict[str, tuple[str, dict[str, str]]] = {
    SIGNED_IN: ("Signed in", {}), NOT_IN: ("Refused to sign somebody in", _NOT_IN), SIGNED_OUT: ("Signed out", {}),
    PROVED: ("Proved who they are, for a decision", {}), NOT_PROVED: ("Refused a proof", _NOT_PROVED),
    SIGNING: ("Signed a decision", {}), WITHDRAWING: ("Withdrew a decision", {}),
    NOT_SIGNED: ("Refused to sign", _NOT_WRITTEN), NOT_WITHDRAWN: ("Refused to withdraw", _NOT_WRITTEN),
    NOT_SEEN: ("Asked for something they may not see", {}),
    LINKED: ("Gave a person a signer ID", {}), ANCHORED: ("Wrote an anchor", {}), BACKED_UP: ("Made a backup", {}), RESTORED: ("Restored a backup", {}),
    EXPORTED: ("Exported the ledger", {}), REMOVED: ("Removed old lines of this trail", {}), SETTINGS: ("Started with other settings than the last time", {}),
    LOADED: ("Loaded drafts that were made earlier", {}), REWORDED: ("Changed a draft", {}), PUT_ASIDE: ("Rejected a draft", {}), WROTE: ("Wrote a description without AI", {}),
    ASKED: ("Asked AI for drafts", {}), ASKED_CHANGE: ("Asked AI to change a draft", {}), ASKED_ENDED: ("AI ended", _ASKING_ENDED),
    PUBLISHING: ("Started to publish descriptions to a model", {}), PUBLISHED: ("Published descriptions to a model", {}), NOT_PUBLISHED: ("Didn't publish to a model", _NOT_IN_THE_MODEL),
    UNDOING: ("Started to put a model back", {}), PUT_BACK: ("Put a model back as it was before it was published to", {}), NOT_PUT_BACK: ("Didn't put a model back", _NOT_IN_THE_MODEL),
}
STARTED = {SIGNING: "Started to sign a decision, and never finished", WITHDRAWING: "Started to withdraw a decision, and never finished"}
KINDS = {"in": ("Signing in and out", (SIGNED_IN, NOT_IN, SIGNED_OUT)), "proofs": ("Proofs", (PROVED, NOT_PROVED)),
         "decisions": ("Decisions", (SIGNING, WITHDRAWING, NOT_SIGNED, NOT_WITHDRAWN)), "drafts": ("Drafts of descriptions", (ASKED, ASKED_CHANGE, ASKED_ENDED, LOADED, WROTE, REWORDED, PUT_ASIDE)),
         "models": ("Publishing to a model", (PUBLISHING, PUBLISHED, NOT_PUBLISHED, UNDOING, PUT_BACK, NOT_PUT_BACK)), "hidden": ("Asked for something hidden", (NOT_SEEN,)),
         "care": ("Settings, people, backups and anchors", (SETTINGS, LINKED, ANCHORED, BACKED_UP, RESTORED, EXPORTED, REMOVED))}

WHO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
HASH = re.compile(r"sha256:[0-9a-f]{64}")
AT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00")
FIELDS = ("at", "what", "who", "why", "entry", "settings", "count", "since")
PAGE = 50
TOGETHER_SECONDS = 10 * 60


class TrailError(ledger.LedgerError):
    """That isn't something the trail may hold. Never repeats it."""


class TrailUnread(RuntimeError):
    """It can't be read now."""


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def problem(said: object) -> str:
    """Which field isn't as it must be, or nothing."""
    if not isinstance(said, dict) or not set(said) <= set(FIELDS) or not {"at", "what", "who"} <= set(said):
        return "its fields"
    if not isinstance(said["what"], str) or said["what"] not in WORDS:
        return "what happened"
    reasons = WORDS[said["what"]][1]
    count = said.get("count", 1)
    checks = {"at": _fits(AT, said["at"]), "who": _fits(WHO, said["who"]), "why": (said["why"] in reasons if isinstance(said.get("why"), str) else "why" not in said and not reasons),
              "entry": _fits(HASH, said["entry"]) if "entry" in said else True, "settings": _fits(HASH, said["settings"]) if "settings" in said else True,
              "count": isinstance(count, int) and not isinstance(count, bool) and 1 <= count < 10**9, "since": _fits(AT, said["since"]) if "since" in said else True}
    return next((k for k, fine in checks.items() if not fine), "")


def _fits(form: re.Pattern, value: object) -> bool:
    return isinstance(value, str) and form.fullmatch(value) is not None


def line(what: str, who: str = "", why: str = "", at: str = "", **more) -> str:
    """more: entry, settings, count or since."""
    said = {"at": at or now(), "what": what, "who": who or NOBODY, **({"why": why} if why else {}), **{k: v for k, v in more.items() if v}}
    if wrong := problem(said):
        raise TrailError(f"the trail can't hold this: {wrong} isn't of a kind it knows")
    return json.dumps(said, separators=(",", ":"), ensure_ascii=True)


# ---------------------------------------------------------------- in a file

@contextlib.contextmanager
def _alone(project: Project):
    """One writer at a time. The lock is a file of its own, so the trail itself can be replaced when old lines are removed."""
    path = project.root / LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as f, only_writer(f):
        yield project.root / FILE


def _cut_off(path: Path) -> bool:
    """Whether the last line was never finished: the program stopped in the middle of it."""
    if not path.exists() or not path.stat().st_size:
        return False
    with path.open("rb") as f:
        f.seek(-1, os.SEEK_END)
        return f.read(1) != b"\n"


def readable(one: str) -> bool:
    return _read(one) is not None


def columns(one: str) -> tuple[str, str, str]:
    """A line as the database keeps it: when, what and the line itself."""
    said = json.loads(one)
    return said["at"], said["what"], one


def add(project: Project, lines: list[str]) -> None:
    for one in lines:
        if problem(json.loads(one)):
            raise TrailError("the trail can't hold this")
    if in_database(project):
        from . import postgres_store
        postgres_store.add_audit(project, [columns(one) for one in lines])
        return
    try:
        with _alone(project) as path:
            start = b"\n" if _cut_off(path) else b""
            with path.open("ab") as f:
                f.write(start + b"".join(one.encode("ascii") + b"\n" for one in lines))
                f.flush()
                os.fsync(f.fileno())
    except (OSError, ledger.LedgerError):
        raise NoTrail() from None


def _lines(project: Project) -> list[str]:
    """A file's, oldest first."""
    path = project.root / FILE
    try:
        return [x for x in path.read_text(encoding="utf-8", errors="replace").split("\n") if x.strip()] if path.exists() else []
    except OSError:
        raise TrailUnread("The audit trail can't be read now.") from None


def _read(one: str) -> dict | None:
    try:
        said = json.loads(one)
    except ValueError:
        return None
    return None if problem(said) else said


def remove_old(project: Project, days: int, who: str = "", write: bool = False) -> tuple[int, int]:
    """(how many lines are older than that, how many stay). A line that can't be read stays. Never the app's to call."""
    if in_database(project):
        raise TrailUnread("This trail is in a database, and only the database's owner can remove lines from it.")
    before = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).isoformat(timespec="seconds")
    with _alone(project) as path:
        there = _lines(project)
        stay = [x for x in there if (said := _read(x)) is None or said["at"] >= before]
        gone = len(there) - len(stay)
        if write and gone:
            new = path.with_suffix(".new")
            with new.open("wb") as f:
                f.write("".join(x + "\n" for x in [*stay, line(REMOVED, who, count=gone)]).encode("utf-8"))
                f.flush()
                os.fsync(f.fileno())
            new.replace(path)
    return gone, len(stay)


# ---------------------------------------------------------------- reading it

def _found(project: Project, kinds: tuple[str, ...], first: str, last: str, start: int, most: int) -> tuple[int, list[str], int]:
    """(how many fit, this page of them with the newest first, how many lines can't be read at all)"""
    if in_database(project):
        from . import postgres_store
        try:
            return (*postgres_store.read_audit(project, list(kinds), first, last, start, most), 0)
        except ledger.LedgerError:
            raise TrailUnread("The audit trail can't be read now.") from None
    fit, bad = [], 0
    for one in reversed(_lines(project)):
        if (said := _read(one)) is None:
            bad += 1
        elif said["what"] in kinds and first <= said["at"] < (last or "9999"):
            fit.append(one)
    return len(fit), fit[start:start + most], bad


def everything(project: Project) -> list[str]:
    """Every line as it is kept, oldest first."""
    return _found(project, tuple(WORDS), "", "", 0, 10**9)[1][::-1] if in_database(project) else _lines(project)


class NotAFilter(ValueError):
    """Not a kind, a time or a place in the list."""


def page(project: Project, kind: str = "", first: str = "", last: str = "", start: str = "") -> dict:
    """One page for the screen. Every word on it is from here: a line is only ever looked up in WORDS. first and last: lines from the one until just before the
    other, both in UTC. The page works them out, since a day begins at another time for each person looking."""
    if kind and kind not in KINDS or any(t and not _time(t) for t in (first, last)) or start and not re.fullmatch(r"\d{1,9}", start):
        raise NotAFilter
    at = int(start or 0)
    total, lines, bad = _found(project, KINDS[kind][1] if kind else tuple(WORDS), first, last, at, PAGE)
    said = [s for s in map(_read, lines) if s]
    written = {ledger.line_hash(x.raw) for x in ledger_store(project).read_lines()} if any(s["what"] in STARTED for s in said) else set()
    return {"items": [_shown(s, written) for s in said], "total": total, "start": at, "most": PAGE, "unreadable": bad + len(lines) - len(said),
            "kinds": [{"id": k, "name": name} for k, (name, _) in KINDS.items()]}


def _time(text: str) -> bool:
    try:
        return AT.fullmatch(text) is not None and bool(dt.datetime.fromisoformat(text))
    except ValueError:
        return False


def _shown(said: dict, written: set[str]) -> dict:
    words, reasons = WORDS[said["what"]]
    entry = said.get("entry", "")
    if said["what"] in STARTED and entry not in written:
        words = STARTED[said["what"]]
    return {"at": said["at"], "what": words, "why": reasons.get(said.get("why", ""), ""), "who": "" if said["who"] == NOBODY else said["who"],
            "entry": entry.removeprefix("sha256:")[:12], "count": said.get("count", 1), "since": said.get("since", "")}


@dataclass
class TrailReport:
    lines: int = 0
    unfinished: int = 0                                  # a signature that was stopped halfway: harmless
    unreadable: int = 0
    unread: str = ""                                     # why it couldn't be looked at


def report(project: Project, hashes: Iterable[str]) -> TrailReport:
    try:
        lines = everything(project)
    except TrailUnread as e:
        return TrailReport(unread=str(e))
    said, there = [_read(x) for x in lines], set(hashes)
    return TrailReport(len(lines), sum(1 for s in said if s and s["what"] in STARTED and s.get("entry") not in there), said.count(None))


def words(found: TrailReport) -> list[str]:
    """For verify."""
    if found.unread:
        return [f"  Audit trail: not checked. {found.unread}"]
    return [f"  Audit trail: {found.lines} lines"] * bool(found.lines) \
        + [f"    {found.unfinished} started and never finished: a signature that was stopped before it was written. Not a problem"] * bool(found.unfinished) \
        + [f"    {found.unreadable} can't be read"] * bool(found.unreadable)


# ---------------------------------------------------------------- the web app's side

@dataclass
class _Many:
    began: float
    since: str
    last: str = ""
    count: int = 0


@dataclass
class Trail:
    """Many refusals of one kind are one line now, and one more with how many followed, at most every ten minutes. So nobody can fill it up. What is still
    being counted is lost when the program is killed, never when it is stopped."""
    project: Project
    clock: Callable[[], float] = time.monotonic
    _held: dict[tuple[str, str, str], _Many] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def must(self, what: str, who: str = "", why: str = "", **more) -> None:
        """Written when this returns. Raises NoTrail."""
        try:
            add(self.project, [line(what, who, why, **more)])
        except LedgerDown:
            raise NoTrail() from None

    def now_or_later(self, what: str, who: str = "") -> None:
        """A line of its own when that can be, and never raises: for what happens whether it is recorded or not."""
        try:
            self.must(what, who)
        except ledger.LedgerError:
            self.count(what, who)

    def count(self, what: str, who: str = "", why: str = "") -> None:
        key, at = (what, who, why), now()
        line(what, who, why)                             # a word that isn't one is a mistake in the program: said at once, not kept quiet
        with self._lock:
            self._write_due()
            held = self._held.get(key)
            if held is None:
                self._held[key] = held = _Many(self.clock(), at)
                with contextlib.suppress(ledger.LedgerError):
                    self.must(what, who, why, at=at)
                    return
            held.last, held.count = at, held.count + 1

    def waiting(self) -> int:
        """How many are counted and not written yet."""
        with self._lock:
            self._write_due()
            return sum(h.count for h in self._held.values())

    def close(self) -> None:
        with self._lock:
            self._write_due(everything=True)

    def _write_due(self, everything: bool = False) -> None:
        for key, held in list(self._held.items()):
            if not everything and self.clock() - held.began < TOGETHER_SECONDS:
                continue
            if held.count:
                try:
                    self.must(*key, at=held.last, count=held.count, since=held.since)
                except ledger.LedgerError:
                    continue                             # it can't be written now: kept, and tried again
            del self._held[key]

    def started(self) -> None:
        """The settings' fingerprint, when it isn't the one of the last start."""
        settings = "sha256:" + hashlib.sha256(self.project.settings.read_bytes()).hexdigest()
        found = _found(self.project, (SETTINGS,), "", "", 0, 1)[1]
        if not found or (_read(found[0]) or {}).get("settings") != settings:
            self.must(SETTINGS, settings=settings)
