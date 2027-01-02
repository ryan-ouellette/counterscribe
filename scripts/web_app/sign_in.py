"""People signing in to the web app: who is signed in, and the way to the sign-in page and back (docs/plans/platform.md, section 2.7).

    SignIn(project, client, settings, home)
        start(back, sid)             (the sign-in page's address, the trip cookie's number)
        come_back(given, trip)       where to go now, and the new session's number, or none with why not
        end(sid)                     signs out here, and gives the address that ends the service's own session
        who(sid)                     (the person or None, IN, OUT or ENDED)
        can_prove(sid)               whether the service said when they signed in. Without that, nothing can be signed in this session

And proving it again for one decision (section 2.2):

        prove(sid, Waiting(...))     (the sign-in page's address, the trip cookie's number, the ID of what waits)
        waiting(sid, which)          what waits, for the session it belongs to: what was typed, and how the proof went (one of the words below)
        take_proof(sid, token)       the proof for that check, once, within PROOF_SECONDS. Otherwise why not

Coming back from it signs nothing: it marks the proof as good for that session and that decision, or keeps why not. The page then asks to sign as usual.

Everything is in this process's memory and gone when it stops. The browser holds two random numbers and nothing else:

    SESSION   which session is this browser's. The real project's have names of their own (REAL_), so none of them works in the other. SameSite=Strict, so no other site's page can use it
    TRIP      which trip to the sign-in page this is. SameSite=Lax, because the way back starts at another site; sent to BACK only, for 10 minutes

What happens here goes in the audit trail (audit_trail.py). A session is only opened, and a proof only counts, once its line is written: when it can't be, nobody gets in and
nothing is signed. A refusal is one fixed word there, and many of the same are counted together.

The way back never gets the session cookie, so everything it needs is in the trip. A trip works once. It says nothing about the session it came from.
"""

from __future__ import annotations

import hmac
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import NamedTuple

from countersign_core import audit_trail, clocks, proofs, web_identity
from countersign_core.audit_trail import NoTrail, Trail
from countersign_core.project import Project
from countersign_core.settings import ADMIN
from oidc_client import Client, NotReachable, Refused, SignedIn, Trip

SESSION, TRIP = "counterscribe_session", "counterscribe_trip"                                 # a practice copy's cookies
REAL_SESSION, REAL_TRIP = "counterscribe_real_session", "counterscribe_real_trip"             # the real project's. A browser sends a cookie to every port of this address
IN, OUT, ENDED = "in", "out", "ended"
CANCELLED, UNREACHABLE, NOT_BELIEVED, AGAIN, UNRECORDED = "cancelled", "unreachable", "refused", "again", "no-trail"       # why nobody is signed in: a word in the address
# how a proof went, next to the first three above: words for the page, which has a sentence for each (web/src/proving.ts)
AWAY, PROVED, DONE, REPLACED, TOO_LONG, LATE = "away", "proved", "done", "replaced", "too long", "late"
DIFFERENT, NO_TIME, OLD, PERSONAL, WEAKER, ROLE_GONE, NO_TRAIL = "different person", "no time", "old sign-in", "personal", "weaker", "role gone", "no trail"
TRIP_MINUTES = 10
PROOF_SECONDS = 60
MOST = 200                                               # sessions, and trips: the oldest go first, so memory never fills up
TRAIL = "#/trail"
PLACE = re.compile(r"#/(?:(?:map|table|descriptions|together)/[0-9a-f]{1,40}|map|decisions|descriptions|publish|trail)?")                           # the app's own screens, and nothing else


class Cookies(NamedTuple):
    session: str
    trip: str


def cookies(practice: bool) -> Cookies:
    return Cookies(SESSION, TRIP) if practice else Cookies(REAL_SESSION, REAL_TRIP)


@dataclass
class Open:
    person: web_identity.Person
    made: float
    used: float
    timed: bool = True                                   # whether the service said when they signed in


@dataclass
class Waiting:
    """A decision on its way to being proved. All of it stays here: the browser gets it only by asking with its session."""
    token: str = field(repr=False)                       # the one-time check it belongs to (reviews.py)
    stands_for: proofs.Said = field(repr=False)          # exactly what is being signed: one entry's fields, or a whole list's
    kept: dict = field(repr=False)                       # what was typed, for the page
    place: str                                           # the page it started from
    seconds: float                                       # how long the check is still good for
    state: str = AWAY
    claims: list[str] = field(default_factory=list)      # the names of claims a proof may not have
    sid: str = field(default="", repr=False)
    until: float = 0
    part: str = field(default="", repr=False)
    sent: int = 0                                        # when they were sent away, by this computer's clock
    knows: str = field(default="", repr=False)           # the state its trip went out with
    proof: proofs.Proof | None = field(default=None, repr=False)


@dataclass
class Away:
    trip: Trip
    back: str
    made: float
    sid: str = field(repr=False)                         # the session it started from, or ""
    proves: str = ""                                     # the ID of what waits for it, when it is for a proof


@dataclass(frozen=True)
class Return:
    to: str                                              # a place in the app, after the #
    sid: str = field(default="", repr=False)


def cookie(headers: list[tuple[bytes, bytes]], name: str) -> str:
    """One cookie by name. Other programs on this computer can set cookies for the same address, so two with one name count as none."""
    found = [value for k, v in headers if k.lower() == b"cookie" for part in v.decode("latin-1").split(";")
             for key, _, value in [part.strip().partition("=")] if key == name]
    return found[0] if len(found) == 1 else ""


class SignIn:
    def __init__(self, project: Project, client: Client, settings: dict, home: str, say: Callable[[str], None] = lambda _: None,
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time):
        self.trail = Trail(project)
        self.project, self.client, self.home, self.callback = project, client, home, f"{home}/auth/callback"
        self._roles, self._limits = dict(settings["roles"]), dict(settings["session"])
        self._say, self._clock, self._wall = say, clock, wall            # say: this program's own window. Fixed words only
        self._lock = threading.Lock()
        self._open: dict[str, Open] = {}
        self._away: dict[str, Away] = {}
        self._waiting: dict[str, Waiting] = {}
        self._seen: dict[tuple[str, str], int] = {}      # (issuer, subject) -> the latest sign-in of theirs we know of. Kept after a session ends

    # ---- sessions

    def who(self, sid: str) -> tuple[web_identity.Person | None, str]:
        if not sid:
            return None, OUT
        with self._lock:
            found, now = self._open.get(sid), self._clock()
            if found is None:
                return None, ENDED                       # one of an earlier start, or over
            if now - found.made >= self._limits["hours"] * 3600 or now - found.used >= self._limits["idle_minutes"] * 60:
                self._over(sid)
                return None, ENDED
            found.used = now
            return found.person, IN

    def _over(self, sid: str) -> None:
        self._open.pop(sid, None)
        self._waiting = {k: w for k, w in self._waiting.items() if not sid or w.sid != sid}

    def can_prove(self, sid: str) -> bool:
        with self._lock:
            return sid in self._open and self._open[sid].timed

    def end(self, sid: str) -> str:
        with self._lock:
            opened = self._open.get(sid)
            self._over(sid)
            self._away = {k: a for k, a in self._away.items() if not sid or a.sid != sid}
        if opened:                                       # whoever wants out gets out, recorded or not
            self.trail.now_or_later(audit_trail.SIGNED_OUT, opened.person.signer)
        try:
            return self.client.sign_out(f"{self.home}/")
        except NotReachable:
            return ""

    # ---- the way there and back

    def start(self, back: str, sid: str = "") -> tuple[str, str]:
        address, trip = self.client.begin(self.callback)
        with self._lock:
            return address, self._leave(Away(trip, back if PLACE.fullmatch(back) else "#/", self._clock(), sid))

    def _leave(self, away: Away) -> str:
        """One trip at a time for a session: a second one takes the place of the first, and the first then says so."""
        for w in self._waiting.values():
            if away.sid and w.sid == away.sid and w.state == AWAY:
                w.state = REPLACED
        self._away = {k: a for k, a in self._away.items() if not away.sid or a.sid != away.sid}
        number = secrets.token_urlsafe(32)
        self._away[number] = away
        _keep_newest(self._away)
        return number

    def come_back(self, given: list[tuple[str, str]], number: str) -> Return:
        """given: what the address holds. Nothing from it is ever repeated."""
        one = {k: v for k, v in given}
        if len(one) != len(given):                       # something twice: which one would count?
            return self._not_in(AGAIN, "#/")
        with self._lock:
            away = self._away.get(number)
            if away is None or not hmac.compare_digest(away.trip.state.encode(), one.get("state", "").encode("utf-8", "replace")):
                away = None
            else:
                del self._away[number]
            lost = next((k for k, w in self._waiting.items() if hmac.compare_digest(w.knows.encode(), one.get("state", "").encode("utf-8", "replace"))), "")
        if away is not None and away.proves:
            return self._proved(one, away)
        if away is None and lost:                        # its own page says what became of it
            return self._back_to(lost)
        if away is None or self._clock() - away.made > TRIP_MINUTES * 60:
            return self._not_in(AGAIN, away.back if away else "#/", "it was used, too old, or another one was started since")
        if "error" in one:
            why = {"access_denied": CANCELLED, "temporarily_unavailable": UNREACHABLE, "server_error": UNREACHABLE}.get(one["error"], NOT_BELIEVED)
            return self._not_in(why, away.back, "the sign-in service sent the person back without signing in")
        if one.get("iss", self.client.provider.issuer) != self.client.provider.issuer:
            return self._not_in(NOT_BELIEVED, away.back, "the answer is from another service")
        try:
            found = self.client.finish(one.get("code", ""), away.trip, self.callback)
            self._know(found)
            person = self._person(found)
        except NotReachable as e:
            return self._not_in(UNREACHABLE, away.back, str(e))
        except Refused as e:
            return self._not_in(NOT_BELIEVED, away.back, str(e))
        except (web_identity.PeopleError, OSError):
            return self._not_in(NOT_BELIEVED, away.back, f"{web_identity.PEOPLE} can't be read or written")
        except Exception as e:                           # never its words: they could repeat something
            return self._not_in(NOT_BELIEVED, away.back, f"something went wrong inside the app ({e.__class__.__name__})")
        try:
            if person.roles:
                self.trail.must(audit_trail.SIGNED_IN, person.signer)
            else:                                        # they see one page, which says that they have no access
                self.trail.count(audit_trail.NOT_IN, why="no_role")
        except NoTrail:
            self._say("Nobody was signed in: the audit trail can't be written.")
            return Return(f"#/sign-in/{UNRECORDED}{away.back[1:]}")
        sid = secrets.token_urlsafe(32)                  # always a new one
        with self._lock:
            self._over(away.sid)
            self._open[sid] = Open(person, self._clock(), self._clock(), found.at is not None)
            _keep_newest(self._open)
        return Return(away.back if away.back != TRAIL or ADMIN in person.roles else "#/", sid)      # for anybody else, as any address that doesn't exist

    def still_away(self, number: str) -> bool:
        """Whether this trip can still come back. Two windows share one cookie, so the older one coming back must not take it from the newer."""
        with self._lock:
            return number in self._away

    def _not_in(self, why: str, back: str, said: str = "") -> Return:
        if said:
            self._say(f"Nobody was signed in: {said}.")
        self.trail.count(audit_trail.NOT_IN, why=why)
        return Return(f"#/sign-in/{why}{back[1:]}")

    def _person(self, found: SignedIn) -> web_identity.Person:
        issuer, roles = self.client.provider.issuer, self._known_roles(found)
        if not roles:
            self._say("Somebody signed in who has no access: " + ("none of their roles is listed in sign_in.roles." if found.roles else "the sign-in service gives them no role here."))
        person = web_identity.Person(issuer, found.subject, found.name, roles, given=found.roles)
        signer = web_identity.find(self.project, issuer, found.subject) or ""
        if person.signing and not signer:
            signer = web_identity.signer_for(self.project, issuer, found.subject)
            self.trail.now_or_later(audit_trail.LINKED, signer)
        return replace(person, signer=signer)


    def _known_roles(self, found: SignedIn) -> tuple[str, ...]:
        known = {self._roles[r] for r in found.roles if r in self._roles}
        return tuple(dict.fromkeys(r for r in self._roles.values() if r in known))

    def _know(self, found: SignedIn) -> int:
        """Remember this sign-in, and give the latest one that was known before it."""
        who = (self.client.provider.issuer, found.subject)
        with self._lock:
            before = self._seen.pop(who, 0)
            self._seen[who] = max(before, found.at or 0)
            _keep_newest(self._seen, 10)
        return before

    # ---- proving it again, for one decision

    def prove(self, sid: str, waiting: Waiting) -> tuple[str, str, str]:
        waiting.part, waiting.sent = secrets.token_urlsafe(32), int(self._wall())
        address, trip = self.client.begin_proof(self.callback, proofs.nonce(waiting.stands_for, waiting.part))
        which = secrets.token_hex(8)
        with self._lock:
            waiting.sid, waiting.until, waiting.knows = sid, self._clock() + waiting.seconds, trip.state
            number = self._leave(Away(trip, waiting.place, self._clock(), sid, which))
            self._waiting[which] = waiting
            _keep_newest(self._waiting)
        return address, number, which

    def waiting(self, sid: str, which: str) -> Waiting | None:
        with self._lock:
            found = self._waiting.get(which)
            if found is None or not sid or found.sid != sid:
                return None
            self._too_old(found)
            return found

    def take_proof(self, sid: str, token: str) -> tuple[proofs.Proof | None, str]:
        with self._lock:
            found = next((w for w in self._waiting.values() if sid and w.sid == sid and w.token == token and w.state in (PROVED, LATE)), None)
            if found is None:
                return None, AWAY
            self._too_old(found)
            if found.state == LATE:
                return None, LATE
            proof, found.state, found.proof, found.kept = found.proof, DONE, None, {}
            return proof, ""

    def wait_for_the_clock(self, sid: str, token: str) -> bool:
        """Whether there was something to wait for. It holds nothing while it waits, and the proof isn't used yet: take_proof asks afterwards whether it still is good."""
        with self._lock:
            proof = next((w.proof for w in self._waiting.values() if sid and w.sid == sid and w.token == token and w.state == PROVED), None)
        return proof is not None and clocks.wait_until(proof.fields()["proved_at"])

    def _too_old(self, w: Waiting) -> None:
        if self._clock() > w.until and w.state in (AWAY, PROVED):
            w.state, w.proof = LATE if w.state == PROVED else TOO_LONG, None

    def _back_to(self, which: str) -> Return:
        with self._lock:
            found = self._waiting.get(which)
        return Return(f"#/back/{which}{found.place[1:]}" if found else "#/")

    def _proved(self, one: dict[str, str], away: Away) -> Return:
        """The way back from the sign-in page for a proof. It signs nothing."""
        with self._lock:
            w, opened = self._waiting.get(away.proves), self._open.get(away.sid)
        if w is None or opened is None:                  # the session is over, and what waited went with it
            return Return(away.back)
        try:
            state, said = self._judged(one, away, w, opened)
        except NotReachable as e:
            state, said = UNREACHABLE, str(e)
        except Refused as e:
            state, said = NOT_BELIEVED, str(e)
        except Exception as e:                           # never its words: they could repeat something
            state, said = NOT_BELIEVED, f"something went wrong inside the app ({e.__class__.__name__})"
        who = proofs.signer_of(w.stands_for)[0]
        if state == PROVED:
            try:
                self.trail.must(audit_trail.PROVED, who)
            except NoTrail:
                state, said = NO_TRAIL, "the audit trail can't be written"
        else:
            self.trail.count(audit_trail.NOT_PROVED, who, state.replace(" ", "_").replace("-", "_"))
        with self._lock:
            if w.state == AWAY:                          # not replaced in the meantime
                w.state = state
                if state == PROVED:
                    w.until = min(w.until, self._clock() + PROOF_SECONDS)
            if w.state != PROVED:
                w.proof = None
        if said:
            self._say(f"Nothing was signed: {said}.")
        return self._back_to(away.proves)

    def _judged(self, one: dict[str, str], away: Away, w: Waiting, opened: Open) -> tuple[str, str]:
        """(how it went, a line for this program's own window). Each check of section 2.2, after the token's own in oidc_client.py. Asking for a new sign-in is
        never enough: what the token says is."""
        if self._clock() > w.until or self._clock() - away.made > TRIP_MINUTES * 60:
            return TOO_LONG, "the check ran out while the person was on the sign-in page"
        if "error" in one:
            why = {"access_denied": CANCELLED, "temporarily_unavailable": UNREACHABLE, "server_error": UNREACHABLE}.get(one["error"], NOT_BELIEVED)
            return why, "the sign-in service sent the person back without signing in"
        issuer = self.client.provider.issuer
        if one.get("iss", issuer) != issuer:
            return NOT_BELIEVED, "the answer is from another service"
        found, token, key = self.client.finish_proof(one.get("code", ""), away.trip, self.callback)
        before = self._know(found)                       # whatever comes of it, this sign-in is never a new one again
        if found.subject != opened.person.subject:
            return DIFFERENT, "somebody else signed in"
        if found.at is None:
            return NO_TIME, "the sign-in service didn't say when the person signed in"
        if found.at < w.sent - self.client.provider.clock_difference or found.at <= before \
                or proofs.moment(found.at) <= proofs.last(self.project, proofs.signer_of(w.stands_for)[0]):
            return OLD, "the sign-in service used an earlier sign-in and didn't ask again"
        w.claims = proofs.personal(token)
        if w.claims:
            return PERSONAL, f"the sign-in service adds {', '.join(w.claims)} to the proof"
        if self.client.provider.context and self.client.provider.context not in found.contexts:
            return WEAKER, "the sign-in wasn't as strong as sign_in.fresh.context asks"
        roles = self._known_roles(found)
        with self._lock:
            opened.person = replace(opened.person, roles=roles, given=found.roles)       # what they may see and do here follows what the service says now
        if proofs.signer_of(w.stands_for)[1] not in roles:
            return ROLE_GONE, "the person doesn't have that role any more"
        w.proof = proofs.Proof(token, key, w.part, self.client.provider.subject_claim, self.client.provider.early)
        return PROVED, ""


def _keep_newest(kept: dict, times: int = 1) -> None:
    while len(kept) > times * MOST:
        kept.pop(next(iter(kept)))
