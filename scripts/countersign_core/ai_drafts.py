"""Asking AI for drafts, seen from the app: a program of its own does it (scripts/practice_drafter.py), and this only sends it a request and gets an answer
(docs/plans/demo_screens.md, question 1).

    with running(project) as ai:     that program, for as long as this lasts
        ai.ask(do="progress")        which AI, whether it may be used now, and how far the newest request is
        ai.ask(do="what", items=[...])               exactly what would be sent for these. Nothing is sent
        ai.ask(do="draft", items=[...])              drafts for these, one table after the other
        ai.ask(do="change", item=..., was=..., wish=...)     another wording for one draft, as a person asked for it in their own words
        ai.ask(do="stop")            after the request that is on its way
    words(said, name)                what a screen says about it, in words for a person

Nothing else can be asked, and wrong() is what the program itself refuses with: no provider, no setting, no file and no other model. The program ends as soon as this one
ends or closes its end, however that happens. It holds the key of the AI, and this one never does. What a person typed is kept in one place only: the gateway's own log of
what was sent to AI, on this computer and never in git.

Nothing here reaches AI, the ledger or a model.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import queue
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .project import Project

STARTER = Path(__file__).resolve().parents[1] / "practice_drafter.py"
MODEL, FOLDER = "fec-practice", "FEC Practice.SemanticModel"              # the only model it drafts for
ANSWER_SECONDS = 60                                      # asking AI takes longer, but that is never waited for here
MOST_ITEMS, MOST_WISH = 50, 300
NAMES = {"gemini": "Gemini", "claude": "Claude", "ollama": "Ollama"}
ASKS = {"progress": {}, "stop": {}, "what": {"items": list}, "draft": {"items": list}, "change": {"item": str, "was": str, "wish": str}}

# how a request ended
DONE, STOPPED, BUSY, LIMIT, UNREACHABLE, NOT_ALLOWED, NO_KEY, OFF, LARGEST, HELD_BACK, BAD_ANSWER, NOT_NOW, BROKE = (
    "done", "stopped", "busy", "limit", "unreachable", "not_allowed", "no_key", "off", "largest", "held_back", "bad_answer", "not_now", "broke")
WITHOUT = (BUSY, LIMIT, UNREACHABLE, NOT_ALLOWED, NO_KEY, OFF, BROKE)      # AI can't be used: then drafts made earlier can be shown
WORKING, WAITING, ENDED = "working", "waiting", "ended"


class Stopped(RuntimeError):
    """The program isn't there any more, or doesn't answer."""


def name_of(provider: str) -> str:
    return NAMES.get(provider, "AI")


def sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def wrong(asked: Any) -> str:
    """Why a request isn't one of the five, or nothing. Never repeats what was sent."""
    if not isinstance(asked, dict) or not isinstance(asked.get("do"), str) or asked["do"] not in ASKS:
        return "that can't be asked"
    fields = ASKS[asked["do"]]
    if set(asked) != {"do", *fields} or any(not isinstance(asked[f], kind) for f, kind in fields.items()):
        return "that isn't how it is asked"
    items = asked.get("items", [asked["item"]] if "item" in asked else [])
    if "items" in asked and not 1 <= len(items) <= MOST_ITEMS or len(set(map(str, items))) != len(items):
        return f"between 1 and {MOST_ITEMS} items, each once"
    if any(not isinstance(i, str) or not i.startswith(f"pbi:{MODEL}:") for i in items):
        return "only items of the practice model"
    if "wish" in asked and not 1 <= len(asked["wish"].strip()) <= MOST_WISH:
        return f"between 1 and {MOST_WISH} characters"
    return ""


# ---------------------------------------------------------------- the program

class Link:
    """The program, started when it is first needed, and again after it stopped by itself."""

    def __init__(self, project: Project):
        self.project, self._one, self._process, self._said = project, threading.Lock(), None, queue.Queue()
        self.over = False                                # the app is ending: nothing starts it again

    def _start(self) -> None:
        # without a window of its own: Ctrl+C in this one is for the app, which then closes its end
        self._said = queue.Queue()
        self._process = subprocess.Popen([sys.executable, str(STARTER), "--project", str(self.project.root)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                         encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), start_new_session=True)
        threading.Thread(target=self._listen, args=(self._process, self._said), daemon=True).start()

    @staticmethod
    def _listen(process: subprocess.Popen, said: queue.Queue) -> None:
        with contextlib.suppress(ValueError, OSError):
            for line in process.stdout:
                said.put(line)
        said.put("")                                     # it ended

    def ask(self, **asked: Any) -> dict[str, Any]:
        """Raises Stopped. Then the next request starts it again."""
        if no := wrong(asked):
            return {"problem": no}
        with self._one:
            if self.over:
                raise Stopped()
            if self._process is None:
                self._start()
            try:
                self._process.stdin.write(json.dumps(asked) + "\n")
                self._process.stdin.flush()
                return json.loads(self._said.get(timeout=ANSWER_SECONDS))
            except (OSError, ValueError, queue.Empty):
                self._end()
                raise Stopped() from None

    def _end(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        with contextlib.suppress(OSError, ValueError):
            process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        with contextlib.suppress(OSError, ValueError):
            process.stdout.close()

    def end(self) -> None:
        self.over = True
        with self._one:
            self._end()


@contextlib.contextmanager
def running(project: Project) -> Iterator[Link]:
    link = Link(project)
    try:
        yield link
    finally:
        link.end()


# ---------------------------------------------------------------- what a screen says

def _items(n: int) -> str:
    return f"{n} item{'' if n == 1 else 's'}"


def _kept(said: dict[str, Any]) -> str:
    """What is there, and what isn't."""
    saved, left = said["saved"], said["left"]
    if not saved:
        return "Nothing was drafted."
    return f"{saved} draft{' is' if saved == 1 else 's are'} saved" + (f", {_items(left)} {'is' if left == 1 else 'are'} left." if left else ".")


CANT = {NOT_ALLOWED: "{ai} isn't an allowed AI provider here. An administrator can change that in the settings.",
        NO_KEY: "{ai} doesn't accept this app's key, or there is none. An administrator can put that right.",
        OFF: "AI is switched off on this computer."}
ENDS = {BUSY: "{ai} is still busy.", LIMIT: "{ai}'s limit is reached, so this stopped.", UNREACHABLE: "{ai} can't be reached.", BROKE: "Drafting stopped unexpectedly.",
        STOPPED: "Stopped, as you asked.", LARGEST: "That was as much as one request may ask."}
# another wording for one draft: nothing of it is saved by itself
CHANGE_ENDS = {BUSY: "{ai} is still busy. Nothing changed. Try again in a few minutes.", LIMIT: "{ai}'s limit is reached. Nothing changed.",
               UNREACHABLE: "{ai} can't be reached. Nothing changed.", BROKE: "That stopped unexpectedly. Nothing changed. Ask again.", STOPPED: "Stopped, as you asked. Nothing changed.",
               NOT_NOW: "The draft, or what it is based on, changed since you opened it. Nothing was sent. Open the item again."}


def cant(code: str, name: str) -> str:
    """Why AI can't be asked at all now, or nothing."""
    return CANT[code].format(ai=name) if code in CANT else ""


def when(again: Any, name: str) -> str:
    """When another try makes sense after a limit, and that it is the AI that says so. again: "tomorrow", seconds, or None when it didn't say."""
    if again == "tomorrow":
        return f"{name} says that today's limit is used up. Try again tomorrow."
    if not isinstance(again, int):
        return f"{name} doesn't say when to try again. Wait a minute and try once more. If it says the same, try tomorrow."
    minutes = max(1, -(-again // 60))
    if minutes < 60:
        return f"{name} says to try again in {'a minute' if minutes == 1 else f'{minutes} minutes'}."
    return f"{name} says to try again in about {'an hour' if minutes < 90 else f'{round(minutes / 60)} hours'}."


def words(said: dict[str, Any], name: str) -> str:
    """said: the newest request, as the program tells it. Its own words (why an answer wasn't used) are in "why"."""
    change = said["kind"] == "change"
    if said["state"] == WAITING:
        return f"{name} is busy. Trying again in {said['wait']} seconds."
    if said["state"] == WORKING:
        if change:
            return f"Asking {name} for another wording."
        if not said["of"]:
            return f"Getting ready to ask {name}."
        return f"Asking {name} about {said['table']}: {_items(said['now'])}." + (f" {said['at']} of {said['of']} tables." if said["of"] > 1 else "")
    how = said["how"]
    if how in CANT:
        return cant(how, name) + (" Nothing changed." if change else f" {_kept(said)}")
    if change:
        return said["why"] or CHANGE_ENDS.get(how, "").format(ai=name) + (f" {when(said.get('again'), name)}" if how == LIMIT else "")
    if how == DONE:
        if not said["saved"]:
            return f"{name} made no draft."
        return f"{name} made {said['saved']} draft{'' if said['saved'] == 1 else 's'}. Read {'it' if said['saved'] == 1 else 'them'} before you sign."
    return f"{ENDS[how].format(ai=name)} " + ("What was saved is still here." if how == BROKE else _kept(said)) + (f" {when(said.get('again'), name)}" if how == LIMIT else "")


__all__ = ["Link", "Stopped", "cant", "name_of", "running", "words", "wrong"]
