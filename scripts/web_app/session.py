"""What the web app is serving: which project, who is signing, and the newest reading of its lineage (docs/plans/web_app.md, section 2).

Holds no rule about lineage or signing: it calls the core and keeps the answer. The real project is only ever read here. banner is what
main.py hands over when it made a practice copy itself. lacking says what the real project's sign-in settings still miss: then one page shows it,
and every other request is refused. sign_in is there when people sign in to use it (sign_in.py): then every request is one
person's, or nobody's, and each signature needs a proof that this person signed in again for that very decision (docs/plans/platform.md, section 2.2).
What each person may see comes from access.py, asked again at every request: everybody shares one run of the lineage rules, and each screen is made
from what _seen leaves of it for whoever is asking.
Signing needs more than that: the core is asked, each time, where this is (lineage_signing.signs_where): a folder this process made, or the real project with
people who sign in at a service elsewhere. The one goes with the banner and the other without, and no setting, file or request can claim either.

    review(form)               a filled-in form checked: the problems beside their fields, or the confirm step with a one-time token
    sign(token, tick, name)    signs what that token stands for, when everything is still as it was shown
    withdraw(token, tick, name)
                               the same, for taking a decision back. These two are the only things in this file that write
    prove(token, tick, name, opened)
                               where people sign in: the same checks, and then the sign-in page's address, to sign in again for this decision. Writes nothing
    waiting(which)             what was typed and how the proof went, for the page they come back to
    look(token)                whether that was written, for a page that never heard the answer
    again(table, decision)     a signed decision as a filled-in form, to sign again or change
    trail(asked)               a page of the audit trail, for an Admin. None for anybody else, who is then answered as if there were no such address
    descriptions               the same for descriptions of Power BI items (descriptions.py)
    looked_for(ids)            somebody asked for something that isn't there for them: recorded, when it is there for others
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import secrets
import sys
import threading
from contextvars import ContextVar
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, fields, is_dataclass, replace

from countersign_core import access, ai_drafts, audit_trail, description_screens, lineage_review, lineage_screens, lineage_seen, lineage_signing, lineage_view, web_identity
from countersign_core.lineage_decision import EXCEPTION, KINDS, LINK, LOAD, WITHDRAWN, Fact, about
from countersign_core.model_files import staged_or_tracked_data_files
from countersign_core.project import Project
from countersign_core.settings import ADMIN, VIEWER_ZONE, MissingSettings, SettingsError, UnreadableSettings, load_setting
from asking import Asking
from descriptions import IDS, Descriptions
from publishing import Publishing
from reviews import MINUTES, NotUsable, Review, Reviews
from sign_in import LATE, PROVED, SignIn, Waiting, cookie, cookies

READS_ONLY = "People don't sign in to it yet, and signing on this screen needs that. Use sign.py."
NOT_NOW = "Nothing can be signed here now: the sign-in settings were changed. Stop the app and start it again: it then says what is missing."
NOT_SET_UP = "Signing in to this project isn't set up yet"
NO_TIME = "The sign-in service didn't say when you signed in, so nothing can be signed. Its admin has to add auth_time to the ID token."
CANT_SIGN = "Your role can look, but it can't sign."
SIGN_IN_FIRST = "Sign in first"
ABOUT = "/api/session"                                  # what the page asks first: the one refusal that says whose session it is
NO_ACCESS = {"problem": "You don't have access. Ask your administrator.", "why": "no access"}
DONE = {False: "signed", True: "withdrawn"}
WITHDRAW = "withdraw"                                    # the kind of a form that takes a decision back
_SID: ContextVar[str] = ContextVar("session_number", default="")                   # the session this request came with
NOT_THERE = lineage_screens.NO_TABLE
WHY = {"used": "used", "old": "expired", "not confirmed": "not_confirmed", "busy": "busy", "down": "down", "refused": "refused", "changed": "changed", "not proved": "not_proved",
       "proof too old": "late", "no trail": "no_trail", "clocks": "clocks"}  # how the audit trail says why nothing was written
NOT_SIGNED_NOW = "That decision isn't signed any more. Read again to see what is."


def _flat(value):
    """Plain values that say the same whenever they hold the same: a set in one order."""
    if is_dataclass(value):
        return [_flat(getattr(value, f.name)) for f in fields(value)]
    if isinstance(value, dict):
        return sorted([repr(k), _flat(v)] for k, v in value.items())
    if isinstance(value, (set, frozenset)):
        return sorted(map(repr, value))
    return [_flat(v) for v in value] if isinstance(value, (list, tuple)) else repr(value)


class OnlyRead(RuntimeError):
    """This project is only read here."""


@dataclass(frozen=True)
class Form:
    """What the browser sent. IDs are the short ones it was given: which table, which place, which tables to link, which decision to withdraw."""
    table: str
    kind: str
    place: str = ""
    sources: tuple[str, ...] = ()
    words: str = ""
    source_kind: str = ""
    team: str = ""
    until: str = ""
    decision: str = ""
    role: str = ""                                       # the one they picked, when several of theirs may decide this


class CantRead(RuntimeError):
    """Lineage couldn't be worked out. The text says why, in words for a person. details: for whoever fixes it, and safe to show."""

    def __init__(self, words: str, details: str = ""):
        super().__init__(words)
        self.details = details


@dataclass(frozen=True)
class Reading:
    """One run of the lineage rules, as one person may see it. Every list a screen shows comes from the same one, so its numbers agree."""
    id: str
    at: str
    view: lineage_view.View
    state: lineage_signing.State                         # what the core needs to say which decisions are allowed
    facts: list[Fact]                                    # what is signed now
    withdrawn: list[Fact]

    @property
    def access(self) -> dict:
        """What every screen says about it. Never how much is left out."""
        sight = self.state.sight
        return {"only_yours": "" if sight.full else access.ONLY_YOURS, "no_models": "" if sight.full or sight.seen else access.NO_MODELS}


@dataclass
class Run:
    """One run, with everything in it. It never leaves this module: Session._seen makes a Reading of it for each person."""
    id: str
    at: str
    state: lineage_signing.State
    moves: str = ""                                      # what the ledger was at, where others can sign as well (lineage_review.moves)
    seen: dict[access.Asking, Reading] = field(default_factory=dict)
    ids: frozenset[str] | None = None                    # of everything a screen can ask for, worked out when somebody asks for something they may not see


class Session:
    def __init__(self, project: Project, banner: str = "", sign_in: SignIn | None = None, lacking: Iterable[str] = (), ai: ai_drafts.Link | None = None):
        """ai: the program that asks AI, only for a practice copy."""
        self.project, self.banner, self.sign_in, self.lacking = project, banner, sign_in, list(lacking)
        self.cookies = cookies(bool(banner))
        self.open: frozenset[str] = frozenset()          # what anybody may ask for: the page itself and signing out. main.py says which
        self.signed_out: frozenset[str] = frozenset()    # and what somebody who isn't signed in needs as well, to do so
        self._lock = threading.Lock()                    # requests run side by side: one works it out, the others wait for it
        self._newest: Run | None = None
        self._shown_as: dict[access.Asking, tuple[str, str, str]] = {}       # what somebody who can't see everything was shown last: its hash, ID and time
        self._signing = threading.Lock()                 # one signature or withdrawal at a time, from the last check until it is written
        self._reviews = Reviews()
        self.descriptions, self.publishing, self.asking = Descriptions(self), Publishing(self), Asking(self, ai)

    def only_read(self) -> bool:
        return not self._where_it_says() or self.sign_in is not None and not self.sign_in.can_prove(_SID.get())

    def _where_it_says(self) -> bool:
        """Whether something can be signed here, and what the screens say about it (a banner, or none) is what the core says."""
        where = lineage_signing.signs_where(self.project)
        return not self.lacking and (where == lineage_signing.PRACTICE and bool(self.banner) or where == lineage_signing.REAL and not self.banner and self.sign_in is not None)

    def signs_here(self) -> bool:
        """Whether anything may be sent here at all, asked before it is known whose request it is."""
        with contextlib.nullcontext() if self.sign_in is None else web_identity.during(None):
            return self._where_it_says()

    def off(self) -> str:
        """Why nothing can be signed, where that is so."""
        if not self.only_read():
            return ""
        return READS_ONLY if self.sign_in is None else NO_TIME if self._where_it_says() else NOT_NOW

    @contextlib.contextmanager
    def during(self, path: str, headers: list[tuple[bytes, bytes]]) -> Iterator[tuple[int, dict] | None]:
        """One request, as its own person's. Gives the answer it is refused with, or None. The only place that says who a request is from, and
        whether they get in. Every address is refused unless it is listed, so a new one is closed until somebody has a role."""
        if self.lacking:
            yield None if path in self.open or path == ABOUT else (503, {"problem": NOT_SET_UP})
            return
        sid = cookie(headers, self.cookies.session)
        person, _ = self.sign_in.who(sid)
        with web_identity.during(person):
            _SID.set(sid if person else "")              # each request runs in a context of its own
            if web_identity.may_enter(person) or path in self.open or (person is None and path in self.signed_out):
                yield None
            else:
                yield (401, {"problem": SIGN_IN_FIRST}) if person is None else (403, {**NO_ACCESS, "name": person.name} if path == ABOUT else NO_ACCESS)

    def _time_zone(self) -> str:
        """What the pages show times in. A bad value is said and never replaced: somebody would read the wrong hour. A file that can't be read at all is said by
        every screen that needs it."""
        try:
            return load_setting(self.project, "display.time_zone")
        except (MissingSettings, UnreadableSettings):
            return VIEWER_ZONE
        except SettingsError as e:
            raise CantRead(str(e)) from None

    def about(self, sid: str = "") -> dict:
        """The top of every screen. Worked out for each request, never once at the start."""
        if self.lacking:
            return {"practice": False, "banner": "", "time_zone": VIEWER_ZONE, "reads_only": "", "signer": {"name": "", "role": "", "problem": NOT_SET_UP}, "lacking": self.lacking}
        said = {"practice": bool(self.banner), "banner": self.banner, "time_zone": self._time_zone(), "reads_only": "" if self.sign_in else self.off(),
                "signer": lineage_screens.who(self.project)}
        if self.sign_in is None:
            return said
        person = web_identity.current()
        state = self.sign_in.who(sid)[1]
        return {**said, "sign_in": {"state": state, "name": person.name if person else "", "roles": list(person.roles) if person else [], "off": self.off() if person else "",
                                    **({"trail": True} if self._reads_trail() else {})}}

    # ---- the audit trail

    def _reads_trail(self) -> bool:
        person = web_identity.current() if self.sign_in else None
        return person is not None and ADMIN in person.roles

    def trail(self, asked: dict[str, str]) -> dict | None:
        """asked: exactly what the address said, looked at only for an Admin. Raises NotAFilter and TrailUnread."""
        if not self._reads_trail():
            return None
        return {**audit_trail.page(self.project, *(asked.get(k, "") for k in ("kind", "first", "last", "start"))), "waiting": self.sign_in.trail.waiting()}

    def looked_for(self, ids: Iterable[str], hidden: bool = False) -> None:
        """Counted, never which. hidden: it is known already that it is there. Asked after the answer was sent, so how long that took says nothing."""
        if self.sign_in is None or web_identity.current() is None:
            return
        ids = tuple(ids)
        if hidden or not self._everything().isdisjoint(ids) or not description_screens.every_id(self.project).isdisjoint(ids):
            self.sign_in.trail.count(audit_trail.NOT_SEEN, web_identity.current().signer)

    def _everything(self) -> frozenset[str]:
        with self._lock:
            run = self._newest
            if run is None:
                return frozenset()
            if run.ids is None:
                run.ids = lineage_screens.every_id(lineage_view.build(run.state.report, most=sys.maxsize), run.state.report.decisions.found)
            return run.ids

    def reading(self, again: bool = False) -> Reading:
        """The newest reading. again: work it out now. When that fails there is none, so an old one is never shown as if it were current. With a database, it is
        asked each time whether somebody signed since, and when it doesn't answer, nothing is shown."""
        who = self._asking()
        with self._lock:
            newer = bool(self._newest and self._newest.moves) and lineage_review.moves(self.project) != self._newest.moves
            if again or newer or self._newest is None:
                self._newest = None
                self._newest = self._read()
            return self._seen(self._newest, who, again)

    def _asking(self) -> access.Asking:
        """Raises CantRead when the settings that say who sees what can't be read: then nobody sees anything."""
        try:
            return access.asking(self.project)
        except SettingsError:
            raise CantRead(access.CANT_TELL) from None

    def _seen(self, run: Run, who: access.Asking, again: bool) -> Reading:
        """The run as this person may see it. Its number and time are the run's own, except for somebody who can't see everything: theirs stay as they were
        while what they see stays the same, so nobody can tell from them that something hidden changed."""
        if who in run.seen and not again:
            return run.seen[who]
        state = lineage_signing.seen_by(run.state, who)
        report = lineage_seen.limited(state.report, state.sight)
        # nothing set up is not an error: the screen says so, and what the core said about it is its note
        if state.report.problem and load_setting(self.project, "model_source.folders"):
            raise CantRead(report.problem)
        view = lineage_view.build(report, most=sys.maxsize)
        if state.report.problem:
            view = replace(view, notes=[*view.notes, report.problem])
        now = Reading(run.id, run.at, view, state, lineage_signing.decided(state), lineage_signing.withdrawn(state))
        if not state.sight.full:
            what = hashlib.sha256(json.dumps([_flat(replace(view, checked_at="")), _flat(now.facts), _flat(now.withdrawn)]).encode()).hexdigest()
            last = self._shown_as.get(who)
            if last and last[0] == what and not again:
                now = replace(now, id=last[1], at=last[2])
            elif not last or last[0] != what:
                now = replace(now, id=secrets.token_hex(6))
            self._shown_as[who] = (what, now.id, now.at)
        run.seen[who] = now
        return now

    # ---- what the screens show, with what the core allows

    def table(self, now: Reading, which: str) -> dict:
        _, t = lineage_screens.find_table(now.view, which)
        nobody, actions = lineage_signing.actions(now.state, t.row.key)
        by_kind = {a.kind: a for a in actions}
        shown = [(k, self._why_not(nobody, by_kind[k].why_not()), [(c.key, c.label) for c in by_kind[k].open]) for k in KINDS]
        return lineage_screens.a_table(now.view, which, nobody, shown, lambda f: self._asked(now, f, nobody), [c.label for c in by_kind[LOAD].open],
                                       None if self.only_read() or nobody else self._offered(now, t.row.key),
                                       {k: lineage_signing.roles_to_decide(now.state, k) for k in KINDS})

    def _offered(self, now: Reading, key: str | None) -> lineage_screens.Offered:
        first, last = lineage_signing.days_to_accept(now.state)
        return lineage_screens.Offered(lineage_signing.SOURCE_KINDS, lineage_signing.teams_to_name(now.state, key or ""), first.isoformat(), last.isoformat())

    def sources(self, now: Reading, which: str, place: str, text: str) -> dict:
        _, t = lineage_screens.find_table(now.view, which)
        found, note = lineage_signing.tables_to_link(now.state, self._place(now, t.row.key, LINK, place), text)
        return lineage_screens.sources(found, note)

    def _place(self, now: Reading, key: str | None, kind: str, place: str) -> str:
        """The place an ID stands for, among the ones this table lets somebody decide about now."""
        for action in lineage_signing.actions(now.state, key)[1]:
            for c in action.open if action.kind == kind else ():
                if lineage_screens.place_id(c.key) == place:
                    return c.key
        raise lineage_screens.Gone("Nothing can be decided about that place now. Open the table again to see why.")

    def decisions(self, now: Reading) -> dict:
        nobody, _ = lineage_signing.actions(now.state, None)
        facts = now.state.report.decisions
        facts = replace(facts, found=tuple(now.facts), ignored=facts.ignored if now.state.sight.full else 0)
        return lineage_screens.decisions(now.view, facts, now.withdrawn, nobody,
                                         lambda f: self._asked(now, f, nobody))

    def _why_not(self, nobody: str, refused: list[str]) -> list[str]:
        """The core's reason comes first, on the real project too: sign.py would refuse the same."""
        if nobody:
            return []                                    # why this person can't is said once, above
        return [f"Not available: {why}" for why in refused] or ([self.off()] if self.only_read() else [])

    def _asked(self, now: Reading, fact: Fact, nobody: str) -> lineage_screens.Asked:
        tables = lineage_signing.tables_of(now.state, fact.item)
        if fact.state == WITHDRAWN:
            return lineage_screens.Asked([], None, tables)
        withdraw, again = lineage_signing.about_decision(now.state, fact)
        return lineage_screens.Asked(self._why_not(nobody, [withdraw] if withdraw else []),
                                     None if again is None else self._why_not(nobody, [again] if again else []), tables, not nobody and not self.only_read(),
                                     lineage_signing.roles_to_withdraw(now.state, fact.item))

    def _decision(self, now: Reading, which: str) -> Fact:
        for f in now.facts:
            if lineage_screens.decision_id(f.item) == which:
                return f
        raise lineage_screens.Gone(NOT_SIGNED_NOW)

    def again(self, which: str, decision: str) -> dict:
        self._practice_only()
        now = self.reading()
        lineage_screens.find_table(now.view, which)
        signed = self._decision(now, decision)
        old = lineage_signing.old_answers(self._from_core(lambda: lineage_signing.load(self.project)), signed.item)       # as it is now, not as it was read
        if old is None:
            raise lineage_screens.Gone(NOT_SIGNED_NOW)
        return lineage_screens.again(signed, old.wish.place, vars(old.wish), old.sources, old.wrong)

    # ---- from a form to a signature

    def review(self, form: Form) -> dict:
        try:
            return self._review(form)
        except lineage_screens.Gone as e:
            e.asked = (form.table, form.decision, form.place)
            raise

    def _review(self, form: Form) -> dict:
        self._practice_only()
        now = self.reading()
        if form.kind == WITHDRAW:
            return self._review_withdrawal(now, form)
        _, t = lineage_screens.find_table(now.view, form.table)
        if form.kind not in KINDS:
            raise lineage_screens.Gone("That isn't something an owner can decide.")
        if form.kind == EXCEPTION:
            place, sources, known = t.row.key or "", (), []
        else:
            place = self._place(now, t.row.key, form.kind, form.place)
            # one that was signed before may be gone since: the core says so beside its field
            known = [*lineage_signing.tables_to_link(now.state, place)[0], *lineage_signing.signed_sources(now.state, place)] if form.sources else []
            keys = {lineage_screens.place_id(key): key for key, _ in known}
            if form.kind == LINK and set(form.sources) - set(keys):
                raise lineage_screens.Gone("A table that was picked isn't in the warehouse any more. Pick again.")
            sources = tuple(keys[s] for s in form.sources) if form.kind == LINK else ()
        wish = lineage_signing.Wish(form.kind, place, sources, form.words, form.source_kind if form.kind == LOAD else "",
                                    form.team if form.kind == LOAD else "", form.until if form.kind == EXCEPTION else "")
        names = {lineage_screens.place_id(key): name for key, name in known} if form.kind == LINK else {}
        return self._shown(self._check(wish, form.role), t.row.table, form=form, picked=[{"id": s, "name": names[s]} for s in form.sources if s in names])

    def _review_withdrawal(self, now: Reading, form: Form) -> dict:
        """The name to type is the table's whose page it is, or the first table the decision is about. With no table left, the place's own."""
        signed = self._decision(now, form.decision)
        first = next(iter(lineage_signing.tables_of(now.state, signed.item)), None)
        name = lineage_screens.find_table(now.view, form.table)[1].row.table if form.table else now.state.rows[first].table if first else signed.label
        return self._shown(self._check(lineage_signing.Withdrawal(signed.item, form.words), form.role), name, "table" if form.table or first else "place", form)

    def _check(self, wish: lineage_signing.Wish | lineage_signing.Withdrawal, role: str) -> lineage_review.Checked:
        return self._from_core(lambda: lineage_review.check(self.project, wish, role))

    def _from_core(self, ask: Callable):
        try:
            return ask()
        except lineage_review.NotSeen:                   # gone, or not theirs to see any more: the same words as for a table that isn't there
            gone = lineage_screens.Gone(NOT_THERE)
            gone.hidden = True
            raise gone from None
        except SettingsError as e:
            raise CantRead(e.words if isinstance(e, UnreadableSettings) else str(e), getattr(e, "details", "")) from None

    def sid(self) -> str:
        """The session this request came with."""
        return _SID.get()

    def _whose(self) -> tuple[str, ...]:
        person = web_identity.current() if self.sign_in else None
        return (person.issuer, person.subject) if person else ()

    def _shown(self, found: lineage_review.Checked, name: str, names: str = "table", form: Form | None = None, picked: list | None = None,
               kept: dict | None = None) -> dict:
        """The problems, or the confirm step, and every signed decision as it is now, because the page around the form may be older. Only what can be
        written gets a token."""
        state = self._from_core(lambda: lineage_signing.load(self.project))          # as this person may see it
        name = lineage_screens.clean(name).strip()       # as the page shows it, so it can be typed
        kept = kept or {**vars(form), "sources": picked or []}                      # what was typed, so nothing is lost on the way to the sign-in page
        token = "" if found.problems else self._reviews.add(found, name, names, kept, self._whose())
        return {**lineage_screens.confirm(found, name, token, MINUTES, names, self.sign_in is not None, not self.banner),
                "decisions": lineage_screens.as_they_are([*lineage_signing.decided(state), *lineage_signing.withdrawn(state)])}

    def prove(self, token: str, checked: bool, name: str, opened: str) -> tuple[dict, str]:
        """(the answer, the trip cookie's number). The check can still be used after this. opened: which form was open on the page, for the way back."""
        self._practice_only()
        if self.sign_in is None:
            raise lineage_screens.Gone("Nobody signs in here.")
        with self._signing:
            try:
                review = self._reviews.peek(token, self._whose())
            except NotUsable as e:
                return {"result": e.why}, ""
            if checked is not True or name.strip() != review.name:
                return {"result": "not confirmed"}, ""
            try:                                         # before anybody types a password for something that can't be signed any more
                seen = self._from_core(lambda: lineage_review.still(self.project, review.seen))
            except lineage_review.Changed as e:
                self._reviews.look(token, self._whose())
                return self._changed(e, review), ""
        page = f"#/table/{review.kept['table']}" if review.kept["table"] else "#/decisions"
        to, trip, which = self.sign_in.prove(_SID.get(), Waiting(token, seen.stands_for, {**review.kept, "open": opened}, page, self._reviews.left(review)))
        return {"result": "prove", "to": to, "which": which}, trip

    def waiting(self, which: str) -> dict:
        """The page asks this when somebody comes back from the sign-in page. Once it was signed, or for anybody else's session, there is nothing."""
        found = self.sign_in.waiting(_SID.get(), which) if self.sign_in else None
        if found is None or not found.kept or IDS in found.kept:             # the last: descriptions wait on a page of their own
            raise lineage_screens.Gone("Nothing is waiting here.")
        with contextlib.suppress(NotUsable):
            review = self._reviews.peek(found.token, self._whose())
            if not self._still_theirs(review):
                raise lineage_screens.Gone("Nothing is waiting here.")
            confirm = lineage_screens.confirm(review.seen, review.name, found.token if found.state == PROVED else "", MINUTES, review.names, True, not self.banner)["confirm"]
            return lineage_screens.came_back(found.state, found.claims, found.kept, confirm)
        if found.kept.get("table"):                      # what was typed can name a table that isn't theirs to see any more
            lineage_screens.find_table(self.reading().view, found.kept["table"])
        return lineage_screens.came_back(LATE if found.state == PROVED else found.state, found.claims, found.kept, None)

    def _still_theirs(self, review: Review) -> bool:
        """Whether this person may still see what they were about to decide. Their access can be taken away while they are on the sign-in page."""
        return self.reading().state.sight.node(about(review.seen.writes[1]))

    def _changed(self, e: lineage_review.Changed, review: Review) -> dict:
        return {"result": "changed", "changed": lineage_screens.plain(e.said), "review": self._shown(e.now, review.name, review.names, kept=review.kept)}

    def sign(self, token: str, checked: bool, name: str) -> dict:
        return self._write(token, checked, name, False, lambda seen, proof: lineage_review.sign(self.project, seen, proof))

    def withdraw(self, token: str, checked: bool, name: str) -> dict:
        return self._write(token, checked, name, True, lambda seen, proof: lineage_review.withdraw(self.project, seen, proof))

    def _write(self, token: str, checked: bool, name: str, withdraws: bool, how: Callable) -> dict:
        self._practice_only()
        found = self._written(token, checked, name, withdraws, how)
        if self.sign_in and found["result"] in WHY:      # what was written has its own line, saved with it
            self.sign_in.trail.count(audit_trail.NOT_WITHDRAWN if withdraws else audit_trail.NOT_SIGNED, web_identity.current().signer, WHY[found["result"]])
        return found

    def _clock_is_there(self, token: str) -> bool:
        """Before anything is locked or checked, so every check comes after the wait, and nobody else waits with them: this computer's clock may be a few seconds
        behind the sign-in service's (clocks.py). No: meanwhile they aren't who they were when this request came in."""
        if self.sign_in is None or not self.sign_in.wait_for_the_clock(_SID.get(), token):
            return True
        return self.sign_in.who(_SID.get())[0] == web_identity.current()

    def _written(self, token: str, checked: bool, name: str, withdraws: bool, how: Callable) -> dict:
        if not self._clock_is_there(token):
            return {"result": "not proved"}
        with self._signing:
            proof = None
            if self.sign_in:                             # first, so a check is still good when only the proof is missing
                proof, why = self.sign_in.take_proof(_SID.get(), token)
                if proof is None:
                    return {"result": "proof too old" if why == LATE else "not proved"}
            try:
                review = self._reviews.take(token, self._whose())
            except NotUsable as e:
                return {"result": e.why}
            if review.seen.withdraws != withdraws:       # a check for the one never does the other
                return {"result": "used"}
            if checked is not True or name.strip() != review.name:
                return {"result": "not confirmed"}
            try:
                self._from_core(lambda: how(review.seen, proof))
            except lineage_review.Changed as e:
                return self._changed(e, review)
            except lineage_review.NotWritten as e:
                return {"result": e.result}
            finally:
                self._forget()
        return {"result": DONE[withdraws], **({"decision": lineage_screens.decision_id(review.seen.writes[1])} if self.sign_in else {})}

    def look(self, token: str) -> dict:
        """Waits for one that is still being written, and ends the token: after "not signed" or "not withdrawn", a late request writes nothing."""
        self._practice_only()
        with self._signing:
            review = self._reviews.look(token, self._whose())
            if review is None:
                return {"result": "unknown"}
            written, done = lineage_review.was_written(self.project, review.seen), DONE[review.seen.withdraws]
            self._forget()
        return {"result": done if written else f"not {done}"}

    def _practice_only(self) -> None:
        if self.only_read():
            raise OnlyRead(self.off())
        if self.sign_in and not web_identity.current().signing:
            raise OnlyRead(CANT_SIGN)

    def _forget(self) -> None:
        """The next screen works lineage out again, so none shows what was true before a signature."""
        with self._lock:
            self._newest = None

    def _read(self) -> Run:
        found, _ = staged_or_tracked_data_files(self.project.root)
        if found:
            raise CantRead("a Power BI data file is tracked or staged in git. Run python scripts/scan_lineage.py: it says which, and what to do")
        try:
            moves = lineage_review.moves(self.project)   # first: what is signed after this only makes the next one read again
            state = lineage_signing.load(self.project)
        except UnreadableSettings as e:
            raise CantRead(e.words, e.details) from None
        except SettingsError as e:
            raise CantRead(str(e)) from None
        return Run(secrets.token_hex(6), dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), state, moves)
