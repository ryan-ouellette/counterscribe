"""Asking AI, on the service's side (docs/plans/demo_screens.md, question 1): from a request to one question for the drafter program, and back to words for a page.

    state()                    whether AI can be asked now, and how far this person's request is. Somebody else's is only "another request"
    what(ids)                  exactly what would be sent for these. Nothing is sent
    ask(ids)                   drafts for these. Saved as they come, and nothing is signed
    change(which, was, wish)   another wording for one draft. It is only shown, until they keep it
    keep(token, new)           keep the new wording, or the one that was there. A token is for one person, one draft and one answer
    stop()                     after the request that is on its way
    earlier()                  show the drafts made earlier. Only when AI can't be used

It reaches no AI and holds no key: countersign_core/ai_drafts.py starts the program that does, and nothing but items, a wish and "stop" goes there. What a person
typed is passed on and not kept: not here, not in a file and not in the audit trail. One request runs at a time. Who may ask, and about what, is in description_asking.py.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from countersign_core import ai_drafts, audit_trail, description_asking, web_identity
from countersign_core.lineage_screens import Exact, plain
from reviews import NotUsable, Reviews

if TYPE_CHECKING:
    from session import Session

ANOTHER = "AI is working on another request."
YOURS = "AI is still working on your last request."
NOT_RUNNING = "AI can't be asked at the moment. Look again in a minute."
ON_IT = "AI is working on this one. Wait for it, or stop it first."
GONE = {"used": "This wording was already used, or it isn't yours. Nothing changed.", "old": "This wording is too old by now. Nothing changed. Ask again."}
NO_TRAIL = "The audit trail can't be written, so nothing was asked. Try again in a moment, or tell an administrator."
AGAIN = 1.0                                              # seconds between two looks, while it works


@dataclass
class Job:
    whose: tuple[str, ...]
    signer: str
    kind: str
    items: dict[str, description_asking.Item]
    said: dict[str, Any]                                 # the newest the program said about it
    which: str = ""                                      # of a change: the item, and the mark of its draft
    was: str = ""
    token: str = ""
    over: bool = False
    proposal: dict[str, Any] | None = field(default=None, repr=False)


class Asking:
    def __init__(self, session: "Session", ai: ai_drafts.Link | None):
        self._session, self._ai, self._lock, self._job, self._answers = session, ai, threading.Lock(), None, Reviews()
        self._provider = ""

    # ---- what the program says

    def _look(self) -> str:
        """Why AI can't be asked at all now, or nothing. Brings the job up to date. Under the lock."""
        try:
            return self._heard(self._ai.ask(do="progress"))
        except ai_drafts.Stopped:
            working = self._job is not None and not self._job.over
            if working:
                self._ended({**self._job.said, "state": ai_drafts.ENDED, "how": ai_drafts.BROKE, "why": ""})
            return "" if working else NOT_RUNNING

    def _heard(self, found: dict[str, Any]) -> str:
        self._provider = found["provider"]
        if self._job is not None and not self._job.over:
            said = found["job"] or {**self._job.said, "state": ai_drafts.ENDED, "how": ai_drafts.BROKE, "why": ""}       # it was started again, and knows nothing of it
            if said["state"] == ai_drafts.ENDED:
                self._ended(said)
            else:
                self._job.said = said
        return ai_drafts.cant(found["cant"], self._name())

    def _ended(self, said: dict[str, Any]) -> None:
        job = self._job
        job.said, job.over, job.proposal = said, True, said.get("proposal")
        if job.proposal:
            job.token = self._answers.add(job.proposal, "", whose=job.whose)
        self._line(audit_trail.ASKED_ENDED, job.signer, said["how"], said["saved"])

    def _name(self) -> str:
        return ai_drafts.name_of(self._provider)

    def _watching(self, job: Job) -> None:
        """Until it ended, whether a page is open or not: the audit trail has to say how."""
        wait = threading.Event()
        while not job.over and job is self._job and not self._ai.over:
            wait.wait(AGAIN)
            with self._lock, contextlib.suppress(OSError):
                if not job.over and not self._ai.over:
                    self._look()

    def _line(self, what: str, who: str, why: str = "", count: int = 0, must: bool = False) -> None:
        with contextlib.nullcontext() if must else contextlib.suppress(audit_trail.NoTrail):
            if self._session.sign_in:
                self._session.sign_in.trail.must(what, who, why, count=count)
            else:
                audit_trail.add(self._session.project, [audit_trail.line(what, "", why, count=count)])

    def _signer(self) -> str:
        return web_identity.current().signer if self._session.sign_in else ""

    # ---- what a page gets

    def _off(self) -> str:
        return self._session.off() or self._session.descriptions._core(lambda: description_asking.off(self._session.project))

    def state(self) -> dict[str, Any]:
        """off: why this person can't ask here at all. cant: why nobody can at the moment. job: theirs, in full."""
        if self._ai is None or (off := self._off()):
            return {"off": self._off() if self._ai is None else off, "cant": "", "name": "", "busy": "", "job": None, "earlier": 0}
        with self._lock:
            cant = self._look()
            job, name = self._job, self._name()
            mine = job is not None and job.whose == self._session._whose()
            without = bool(cant) or mine and job.over and job.said["how"] in ai_drafts.WITHOUT
            found = {"off": "", "cant": cant, "name": name, "busy": ANOTHER if job and not job.over and not mine else "", "job": self._shown(job, name) if mine else None}
        return plain({**found, "earlier": self._session.descriptions._core(lambda: description_asking.earlier_left(self._session.project)) if without else 0})

    def _shown(self, job: Job, name: str) -> dict[str, Any]:
        said, names = job.said, job.items
        new = job.proposal
        return {"kind": job.kind, "which": job.which, "working": not job.over, "stopping": bool(said.get("stopping")) and not job.over, "how": said["how"], "words": Exact(ai_drafts.words(said, name)),
                "saved": said["saved"], "left": [names[k].id for k in said["todo"] if k in names] if job.over and job.kind == "draft" else [],
                "not_drafted": [{"id": names[x["item"]].id, "name": Exact(names[x["item"]].name), "why": Exact(x["why"])} for x in said["not_drafted"] if x["item"] in names],
                "answer": None if not new or not job.token else {
                    "token": job.token, "text": Exact(new["text"]), "was": Exact(new["was"]), "problems": [Exact(p) for p in new["problems"]], "warnings": [Exact(w) for w in new["warnings"]],
                    "from_person": [Exact(w) for w in new["from_person"]], "from_nobody": [Exact(w) for w in new["from_nobody"]], "sent": Exact(new["sent"])}}

    def busy_with(self, which: str) -> str:
        """Why this item can't be changed by hand now, or nothing."""
        job = self._job
        return ON_IT if job is not None and not job.over and which in [x.id for x in job.items.values()] else ""

    # ---- what a person asks for

    def what(self, ids: list[str]) -> dict[str, Any]:
        self._session._practice_only()
        try:
            items = self._picked(ids)
            found = self._ai.ask(do="what", items=[x.key for x in items])
        except description_asking.DraftError as e:
            return {"problem_words": str(e), "requests": [], "held_back": []}
        except ai_drafts.Stopped:
            found = {"problem": ""}
        if "problem" in found:
            return {"problem_words": NOT_RUNNING, "requests": [], "held_back": []}
        return plain({"problem_words": "", "requests": [{"table": Exact(r["table"]), "items": r["items"], "text": Exact(r["text"])} for r in found["requests"]], "held_back": found["held_back"]})

    def _picked(self, ids: list[str]) -> list[description_asking.Item]:
        core = self._session.descriptions
        state = core._state()
        return core._core(lambda: description_asking.picked(state, ids), *ids)

    def ask(self, ids: list[str]) -> dict[str, Any]:
        self._session._practice_only()
        try:
            items = self._picked(ids)
        except description_asking.DraftError as e:
            return self._refused(str(e))
        return self._start(audit_trail.ASKED, items, {"do": "draft", "items": [x.key for x in items]})

    def change(self, which: str, was: str, wish: str) -> dict[str, Any]:
        self._session._practice_only()
        if not wish.strip():
            return self._refused("Say what should be different")
        if len(wish.strip()) > ai_drafts.MOST_WISH:
            return self._refused(f"That is longer than {ai_drafts.MOST_WISH} characters")
        core = self._session.descriptions
        state = core._state()
        try:
            item, text = core._core(lambda: description_asking.draft_to_change(state, which, was), which)
        except description_asking.DraftChanged:
            return self._refused("Somebody changed this draft since you opened it. Nothing was sent. Open the item again")
        except description_asking.DraftError as e:
            return self._refused(str(e))
        return self._start(audit_trail.ASKED_CHANGE, [item], {"do": "change", "item": item.key, "was": text, "wish": wish}, which, was)

    def _refused(self, words: str) -> dict[str, Any]:
        return {"result": "not asked", "words": words.rstrip(".") + "."}

    def _start(self, line: str, items: list[description_asking.Item], asked: dict[str, Any], which: str = "", was: str = "") -> dict[str, Any]:
        whose = self._session._whose()
        with self._lock:
            cant = self._look()
            if self._job is not None and not self._job.over:
                return self._refused(YOURS if self._job.whose == whose else ANOTHER)
            if cant:
                return self._refused(cant)
            try:
                self._line(line, self._signer(), count=len(items), must=True)
            except audit_trail.NoTrail:
                return self._refused(NO_TRAIL)
            try:
                found = self._ai.ask(**asked)
            except ai_drafts.Stopped:
                found = {"problem": ""}
            if "problem" in found:
                self._line(audit_trail.ASKED_ENDED, self._signer(), ai_drafts.BROKE)
                return self._refused(NOT_RUNNING)
            self._job = Job(whose, self._signer(), asked["do"], {x.key: x for x in items}, found["job"], which, was)
            self._heard(found)
            threading.Thread(target=self._watching, args=(self._job,), daemon=True).start()
        return {"result": "asked", "state": self.state()}

    def stop(self) -> dict[str, Any]:
        """Only their own."""
        self._session._practice_only()
        with self._lock, contextlib.suppress(ai_drafts.Stopped):
            if self._job is not None and not self._job.over and self._job.whose == self._session._whose():
                self._heard(self._ai.ask(do="stop"))
        return self.state()

    def keep(self, token: str, new: bool) -> dict[str, Any]:
        """One of the two wordings. The other one is forgotten."""
        self._session._practice_only()
        with self._lock:
            try:
                answer = self._answers.take(token, self._session._whose()).seen
            except NotUsable as e:
                return {"result": "not saved", "words": GONE[e.why]}
            job = self._job
            if job is None or job.token != token:
                return {"result": "not saved", "words": GONE["used"]}
            job.token = ""
            if not new:
                self._job = None
        if not new:
            return {"result": "rejected", "item": self._session.descriptions.item(job.which)}
        if answer["problems"]:
            return {"result": "not saved", "words": "This wording can't be kept: " + "; ".join(answer["problems"]) + "."}
        by = {"by": answer["by"], "model": answer["model"], "at": _now(), "from_person": answer["from_person"], "from_nobody": answer["from_nobody"]}
        done = self._session.descriptions.keep(job.which, answer["text"], job.was, by)
        with self._lock:
            self._job = None if self._job is job else self._job
        return done

    def earlier(self) -> dict[str, Any]:
        """Only when AI can't be used: nobody should take them for an answer of today."""
        self._session._practice_only()
        if not self.state()["earlier"]:
            return {"count": 0}
        with self._session._signing:
            count = self._session.descriptions._core(lambda: description_asking.earlier(self._session.project))
        if count:
            self._line(audit_trail.LOADED, self._signer(), count=count)
        return {"count": count}


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
