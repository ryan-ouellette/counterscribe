"""The Publish screen's side of the service (docs/plans/demo_screens.md, questions 6 and 7): from a request to one call to the core.

    look(again)            what would be written into the model, with a one-time token when it can be
    write(token)           writes exactly the list that token stands for, once, and nothing else. The only thing in this file that writes a signed text
    look_back()            what undoing the last publish would put back, with a token of its own
    put_back(token)        puts it back. No signature changes
    ended(token)           for whoever never heard the answer: what the files hold now

It holds no rule: description_publish.py says what may be written, by whom and where, at every request. Before a file is touched, the audit trail has its line.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from countersign_core import audit_trail, description_publish, web_identity
from countersign_core.lineage_screens import Exact, plain
from reviews import MINUTES, NotUsable, Reviews

if TYPE_CHECKING:
    from session import Session

# what the trail says about a refusal, by the writer's code. Any other is "refused"
WHY = {"desktop_running": "desktop", "desktop_unknown": "desktop", "file_changed": "changed", "ledger_changed": "changed", "already": "changed", "in_use": "in_use", "used": "used", "old": "expired"}
WORDS = {"used": "Nothing more was written. This list was already used, or it isn't yours.",
         "old": f"Nothing was written. This list was more than {MINUTES} minutes old.",
         "no trail": "The audit trail can't be written, so nothing was done. Try again in a moment, or tell an administrator."}


class Publishing:
    def __init__(self, session: "Session"):
        self._session, self._shown = session, Reviews()

    def _core(self, ask: Callable) -> Any:
        return self._session.descriptions._core(ask)

    def _said(self, found: description_publish.Look, **more: Any) -> dict[str, Any]:
        """A token only for what can be written now. It is for this person and this list."""
        token = self._shown.add(found, "", whose=self._session._whose()) if found.plan else ""
        return plain({"model": found.model, "token": token, "minutes": MINUTES, "to_publish": found.waiting, "cant": found.cant, "stop": found.stop, "details": found.details,
                      "items": [{"id": x.id, "name": x.name, "table": "" if x.kind == "table" else x.table, "kind": x.kind, "model": x.model, "now": Exact(x.now), "after": Exact(x.after)}
                                for x in found.lines],
                      "left_out": [{"id": x.id, "name": x.name, "why": x.why} for x in found.left_out], "taken_out": found.taken_out,
                      "last": {"at": Exact(found.last.at), "count": found.last.count, "why_not": found.last.why_not} if found.last else None, **more})

    def look(self, again: bool) -> dict[str, Any]:
        found = self._core(lambda: description_publish.to_publish(self._session.project, again))
        if found.plan and (off := self._session.off()):
            found.plan, found.cant = None, off
        return self._said(found)

    def look_back(self) -> dict[str, Any]:
        self._session._practice_only()
        return self._said(self._core(lambda: description_publish.to_put_back(self._session.project)))

    def write(self, token: str) -> dict[str, Any]:
        return self._done(token, False, (audit_trail.PUBLISHING, audit_trail.PUBLISHED, audit_trail.NOT_PUBLISHED),
                          lambda seen: description_publish.write(self._session.project, seen))

    def put_back(self, token: str) -> dict[str, Any]:
        return self._done(token, True, (audit_trail.UNDOING, audit_trail.PUT_BACK, audit_trail.NOT_PUT_BACK),
                          lambda seen: description_publish.put_back(self._session.project, seen))

    def _done(self, token: str, back: bool, words: tuple[str, str, str], how: Callable) -> dict[str, Any]:
        started, done, refused = words
        self._session._practice_only()
        with self._session._signing:                     # one at a time, and nobody signs in the middle of it
            try:
                seen = self._shown.take(token, self._session._whose()).seen
                if bool(seen.plan.undoes) is not back:   # a list to publish never undoes, and the other way round
                    raise NotUsable("used")
            except NotUsable as e:
                self._line(refused, WHY[e.why])
                return {"result": e.why, "words": WORDS[e.why]}
            try:
                self._line(started, count=seen.plan.count, must=True)
            except audit_trail.NoTrail:
                return {"result": "no trail", "words": WORDS["no trail"]}
            try:
                found = self._core(lambda: how(seen))
            except description_publish.NotDone as e:
                self._line(refused, WHY.get(e.code, "refused"))
                return plain({"result": "not done", "code": e.code, "words": e.words, "details": e.details})
            self._line(done, count=found.count)
            if found.count < found.of:
                self._line(refused, "in_part")
        return {"result": "done" if found.count == found.of else "in part", "count": found.count, "of": found.of, "holds": found.holds}

    def ended(self, token: str) -> dict[str, Any]:
        """Waits for one that is still being written, and ends the token, so a late request writes nothing after this."""
        self._session._practice_only()
        with self._session._signing:
            kept = self._shown.look(token, self._session._whose())
            return {"result": "unknown" if kept is None else self._core(lambda: description_publish.was_done(self._session.project, kept.seen))}

    def _line(self, what: str, why: str = "", count: int = 0, must: bool = False) -> None:
        person = web_identity.current() if self._session.sign_in else None
        with contextlib.nullcontext() if must else contextlib.suppress(audit_trail.NoTrail):
            if self._session.sign_in and not must and why:
                self._session.sign_in.trail.count(what, person.signer, why)
            elif self._session.sign_in:
                self._session.sign_in.trail.must(what, person.signer, why, count=count)
            else:
                audit_trail.add(self._session.project, [audit_trail.line(what, "", why, count=count)])
