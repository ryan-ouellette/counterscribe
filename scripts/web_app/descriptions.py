"""The Descriptions screens' side of the service (docs/plans/demo_screens.md, sections 5 and 8): from a request to one call to the core.

    listing(...)               the models this person may see, and the items of one
    item(which)                one item, what this person can do with it, and why not
    together(model)            the drafts of a model that could be signed with one sign-in
    edit(...), reject(...)     change a draft, or put it aside. Nothing anybody signed changes
    write(...), keep(...)      a person's own description without AI, and another wording that AI gave because they asked (asking.py)
    review(...)                exactly what would be signed: the problems, or the texts now and after with a one-time token
    prove(token, tick)         where people sign in: the same checks, and then the sign-in page's address, for exactly this list. Writes nothing
    sign(token, tick)          signs what that token stands for, all of it or nothing. The only thing in this file that signs
    waiting(which), look(token)    as for lineage decisions: how the proof went, and whether it was written

It holds no rule: what may be seen and how an item stands come from description_screens.py, and what may be changed or signed from description_review.py, which both
ask who is asking, and where, at every request. Between two requests only the one-time tokens are kept (reviews.py), and what waits for a proof (sign_in.py).
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Sequence

from countersign_core import audit_trail, description_asking, description_publish, description_review, description_screens, web_identity
from countersign_core.lineage_screens import Exact, Gone, plain
from countersign_core.settings import SettingsError, UnreadableSettings
from reviews import MINUTES, NotUsable, Review, Reviews
from sign_in import LATE, PROVED, Waiting

if TYPE_CHECKING:
    from session import Session

IDS = "items"                                            # what was typed on the way to the sign-in page has this only for descriptions
WHAT = ["Ask AI", "Write it myself", "Change the draft", "Reject it", "Sign it"]       # shown, and disabled with the reason
NOTHING_WAITS = "Nothing is waiting here."


def _line(x: description_review.Line) -> dict[str, Any]:
    return {"id": x.id, "name": x.name, "table": "" if x.kind == "table" else x.table, "kind": x.kind, "now": Exact(x.now), "after": Exact(x.after), "guess": x.guess, "edited": x.edited, "written": x.written,
            "look": [w for w in x.look if w != "a best guess"], "was": x.mark}


def _said(items: Sequence[description_review.Different], rest: Sequence[str] = (), *, together: bool, again: bool) -> dict[str, Any] | None:
    """What a page says when something changed, in pieces, so each name can lead to its item. again: the list can be read and signed right away."""
    if not items and not rest:
        return None
    since, out = f" since you opened this {'list' if together else 'page'}.", []
    for d in items:
        start, end, short, label = description_review.DIFFERENT[d.what]
        why = f" {d.why.rstrip(chr(46))}." if d.why else ""
        x = d.line
        out.append({"id": x.id, "name": x.name, "where": x.kind if x.kind == "table" else f"{x.kind} in {x.table}", "start": start, "end": f"{end}.{why}" if why else end + since,
                    "short": f"{short}.{why}" if why else f"{short}.", "label": label, "old": Exact(d.old)})
    last = f"Read {'it' if len(items) == 1 else 'them' if items else 'everything'} again, then sign." if again else "Look at the list again before you sign." if together else ""
    return {"items": out, "since": since.strip().rstrip("."), "rest": list(rest), "last": last}


class Descriptions:
    def __init__(self, session: "Session"):
        self._session, self._reviews = session, Reviews()

    def _core(self, ask: Callable, *ids: str) -> Any:
        """The core's answer, or its refusals as the service says them."""
        from session import CantRead, OnlyRead           # it loads this file
        try:
            return ask()
        except description_review.NotSeen:               # gone, or not theirs to see: the same words for both
            raise self._gone(ids) from None
        except description_review.NotHere as e:
            raise OnlyRead(str(e)) from None
        except SettingsError as e:
            raise CantRead(e.words if isinstance(e, UnreadableSettings) else str(e), getattr(e, "details", "")) from None

    @staticmethod
    def _gone(ids: tuple[str, ...]) -> Gone:
        gone = Gone(description_screens.NO_ITEM)
        gone.asked = ids                                 # for the audit trail, which is told only that something was asked for
        return gone

    def _state(self) -> description_screens.State:
        return self._core(lambda: description_screens.load(self._session.project))

    # ---- what the screens show

    def listing(self, model: str, show: str, kind: str, text: str, start: int) -> dict[str, Any]:
        state = self._state()
        found = description_screens.listing(state, model, show, kind, text, start)
        ask = None
        if found["model"] == description_screens.model_id(description_asking.MODEL) and not description_review.why_not_here(self._session.project, description_asking.MODEL):
            off = self._session.off() or self._core(lambda: description_asking.off(self._session.project))
            ask = {"off": off, "items": [] if off else [{"id": x.id, "name": Exact(x.name), "table": "" if x.kind == "table" else Exact(x.table), "kind": x.kind} for x in description_asking.to_ask(state)]}
        return {**found, "ask": plain(ask), "to_publish": description_publish.waiting(state), "together": found["model"] if description_review.signed_here(state, found["model"]) else ""}       # whether several of it can be signed at once here

    def item(self, which: str) -> dict[str, Any]:
        state = self._state()
        found, can, off = description_screens.item(state, which), description_review.can(state, which), self._session.off()
        here = not description_review.why_not_model(state, which)
        change, sign = (can.change, can.sign) if not here else (off or can.change, off or can.sign)
        return {**found, "to_publish": description_publish.waiting(state), "was": can.mark, "change": change, "sign": sign, "roles": list(can.roles), "proves": self._session.sign_in is not None,
                "cant": [] if here and not change else WHAT, "off": change,
                "ask": here and not change and which in [x.id for x in description_asking.to_ask(state)],
                "write": here and not change and found["group"] == description_screens.NEEDS and found["draft"] in (description_screens.NONE, description_screens.REJECTED),
                "change_by_ai": bool(here and not change and can.mark and found["drafted"] and not found["drafted"].get("written"))}

    def together(self, model: str) -> dict[str, Any]:
        found = self._core(lambda: description_review.candidates(self._session.project, model))
        return plain({"model": found.name, "model_id": model, "ready": [_line(x) for x in found.ready], "look": [_line(x) for x in found.look],
                      "left_out": [{"id": x.id, "name": x.name, "why": x.why} for x in found.left_out], "cant": self._session.off() or found.cant, "largest": found.largest,
                      "roles": found.roles if len(found.roles) > 1 else [], "proves": self._session.sign_in is not None})

    # ---- changing a draft

    def edit(self, which: str, text: str, was: str) -> dict[str, Any]:
        return self._changed(which, audit_trail.REWORDED, "saved", lambda: description_review.edit(self._session.project, which, text, was))

    def reject(self, which: str, reason: str, was: str) -> dict[str, Any]:
        return self._changed(which, audit_trail.PUT_ASIDE, "rejected", lambda: description_review.reject(self._session.project, which, reason, was))

    def write(self, which: str, text: str, was: str) -> dict[str, Any]:
        return self._changed(which, audit_trail.WROTE, "saved", lambda: description_review.write(self._session.project, which, text, was))

    def keep(self, which: str, text: str, was: str, by: dict) -> dict[str, Any]:
        return self._changed(which, audit_trail.REWORDED, "saved", lambda: description_review.keep(self._session.project, which, text, was, by))

    def _changed(self, which: str, what: str, done: str, how: Callable[[], None]) -> dict[str, Any]:
        self._session._practice_only()
        if working := self._session.asking.busy_with(which):
            return {"result": "not saved", "words": working}
        with self._session._signing:                     # one at a time, so nobody changes a draft between the last look at it and its signature
            try:
                self._core(how, which)
            except description_review.DraftChanged:
                return {"result": "changed", "words": description_review.NEW_DRAFT, "item": self.item(which)}
            except description_review.DraftError as e:
                return {"result": "not saved", "words": str(e)}
        self._recorded(what)
        return {"result": done, "item": self.item(which)}

    def _recorded(self, what: str) -> None:
        if self._session.sign_in:
            self._session.sign_in.trail.count(what, web_identity.current().signer)
        else:                                            # git: nobody signs in, and nothing is counted together
            with contextlib.suppress(audit_trail.NoTrail):
                audit_trail.add(self._session.project, [audit_trail.line(what)])

    # ---- from a list to signatures

    def review(self, items: list[str], was: list[str], ticked: list[str], together: bool, role: str) -> dict[str, Any]:
        self._session._practice_only()
        shown = list(zip(items, was)) if len(was) == len(items) else [(i, "") for i in items]
        found = self._core(lambda: description_review.check(self._session.project, items, ticked, together=together, role=role, was=shown), *items)
        return self._shown(found)

    def _shown(self, found: description_review.Checked) -> dict[str, Any]:
        """The problems, each with the item it is about, or what is about to be signed. Only what can be signed gets a token."""
        kept = {IDS: list(found.ids), "ticked": sorted(found.ticked), "together": found.together, "role": found.role}
        token = "" if found.problems else self._reviews.add(found, "", "", kept, self._session._whose())
        new = description_review.new_drafts(found)
        return plain({"problems": [{"field": where if where == "role" else "", "item": "" if where == "role" else where, "words": words} for where, words in found.problems
                                   if words != description_review.NEW_DRAFT],
                      "changed": _said(new, together=found.together, again=True), "confirm": None if found.problems else self._confirm(found, token)})

    def _confirm(self, found: description_review.Checked, token: str) -> dict[str, Any]:
        return {"token": token, "minutes": MINUTES, "items": [_line(x) for x in found.items], "signer": {"name": found.signer[1], "role": found.signer[2]},
                "proves": self._session.sign_in is not None}

    def prove(self, token: str, checked: bool) -> tuple[dict[str, Any], str]:
        """(the answer, the trip cookie's number). The check can still be used after this."""
        self._session._practice_only()
        if self._session.sign_in is None:
            raise Gone("Nobody signs in here.")
        with self._session._signing:
            try:
                review = self._reviews.peek(token, self._session._whose())
            except NotUsable as e:
                return {"result": e.why}, ""
            if checked is not True:
                return {"result": "not confirmed"}, ""
            try:                                         # before anybody types a password for something that can't be signed any more
                seen = self._core(lambda: description_review.still(self._session.project, review.seen))
            except description_review.Changed as e:
                self._reviews.look(token, self._session._whose())
                return self._another(e), ""
        page = f"#/together/{description_review.model_of(seen)}" if seen.together else f"#/descriptions/{seen.ids[0]}"
        to, trip, which = self._session.sign_in.prove(self._session.sid(), Waiting(token, seen.stands_for, review.kept, page, self._reviews.left(review)))
        return {"result": "prove", "to": to, "which": which}, trip

    def waiting(self, which: str) -> dict[str, Any]:
        found = self._session.sign_in.waiting(self._session.sid(), which) if self._session.sign_in else None
        if found is None or IDS not in found.kept or not self._core(lambda: description_review.still_there(self._session.project, found.kept[IDS])):
            raise Gone(NOTHING_WAITS)                    # their access can be taken away while they are on the sign-in page
        state, confirm = found.state, None
        try:
            confirm = self._confirm(self._reviews.peek(found.token, self._session._whose()).seen, found.token if state == PROVED else "")
        except NotUsable:
            state = LATE if state == PROVED else state
        return plain({"state": state, "claims": found.claims, "kept": found.kept, "confirm": confirm})

    def _another(self, e: description_review.Changed) -> dict[str, Any]:
        said = _said(e.items, e.rest, together=e.now.together, again=not e.now.problems)
        return {"result": "changed", "review": {**self._shown(e.now), "changed": plain(said)}}

    def sign(self, token: str, checked: bool) -> dict[str, Any]:
        from session import WHY
        self._session._practice_only()
        found = self._signed(token, checked)
        if self._session.sign_in and found["result"] in WHY:                # what was written has its own lines, saved with it
            self._session.sign_in.trail.count(audit_trail.NOT_SIGNED, web_identity.current().signer, WHY[found["result"]])
        return found

    def _signed(self, token: str, checked: bool) -> dict[str, Any]:
        session = self._session
        if not session._clock_is_there(token):
            return {"result": "not proved"}
        with session._signing:
            proof = None
            if session.sign_in:                          # first, so a check is still good when only the proof is missing
                proof, why = session.sign_in.take_proof(session.sid(), token)
                if proof is None:
                    return {"result": "proof too old" if why == LATE else "not proved"}
            try:
                review: Review = self._reviews.take(token, session._whose())
            except NotUsable as e:
                return {"result": e.why}
            if checked is not True:
                return {"result": "not confirmed"}
            try:
                written = self._core(lambda: description_review.sign(session.project, review.seen, proof))
            except description_review.Changed as e:
                return self._another(e)
            except description_review.NotWritten as e:
                return {"result": e.result}
        return {"result": "signed", "count": len(written)}

    def look(self, token: str) -> dict[str, Any]:
        """Waits for one that is still being written, and ends the token: after "not signed", a late request writes nothing."""
        self._session._practice_only()
        with self._session._signing:
            review = self._reviews.look(token, self._session._whose())
            if review is None:
                return {"result": "unknown"}
            return {"result": "signed" if description_review.was_written(self._session.project, review.seen) else "not signed"}
