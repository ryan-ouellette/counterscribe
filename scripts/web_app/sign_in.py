"""People signing in to the web app: who is signed in, and the way to the sign-in page and back (docs/plans/platform.md, section 2.7).

    SignIn(project, client, settings, home)
        start(back, sid)             (the sign-in page's address, the trip cookie's number)
        come_back(given, trip)       where to go now, and the new session's number, or none with why not
        end(sid)                     signs out here, and gives the address that ends the service's own session
        who(sid)                     (the person or None, IN, OUT or ENDED)

Everything is in this process's memory and gone when it stops. The browser holds two random numbers and nothing else:

    SESSION   which session is this browser's. SameSite=Strict, so no other site's page can use it
    TRIP      which trip to the sign-in page this is. SameSite=Lax, because the way back starts at another site; sent to BACK only, for 10 minutes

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

from countersign_core import web_identity
from countersign_core.project import Project
from oidc_client import Client, NotReachable, Refused, SignedIn, Trip

SESSION, TRIP = "counterscribe_session", "counterscribe_trip"
IN, OUT, ENDED = "in", "out", "ended"
CANCELLED, UNREACHABLE, NOT_BELIEVED, AGAIN = "cancelled", "unreachable", "refused", "again"       # why nobody is signed in: a word in the address
TRIP_MINUTES = 10
MOST = 200                                               # sessions, and trips: the oldest go first, so memory never fills up
PLACE = re.compile(r"#/(?:(?:map|table)/[0-9a-f]{1,40}|map|decisions)?")                           # the app's own screens, and nothing else


@dataclass
class Open:
    person: web_identity.Person
    made: float
    used: float


@dataclass
class Away:
    trip: Trip
    back: str
    made: float
    sid: str = field(repr=False)                         # the session it started from, or ""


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
                 clock: Callable[[], float] = time.monotonic):
        self.project, self.client, self.home, self.callback = project, client, home, f"{home}/auth/callback"
        self._roles, self._limits = dict(settings["roles"]), dict(settings["session"])
        self._say, self._clock = say, clock              # say: this program's own window. Fixed words only
        self._lock = threading.Lock()
        self._open: dict[str, Open] = {}
        self._away: dict[str, Away] = {}

    # ---- sessions

    def who(self, sid: str) -> tuple[web_identity.Person | None, str]:
        if not sid:
            return None, OUT
        with self._lock:
            found, now = self._open.get(sid), self._clock()
            if found is None:
                return None, ENDED                       # one of an earlier start, or over
            if now - found.made >= self._limits["hours"] * 3600 or now - found.used >= self._limits["idle_minutes"] * 60:
                del self._open[sid]
                return None, ENDED
            found.used = now
            return found.person, IN

    def end(self, sid: str) -> str:
        with self._lock:
            self._open.pop(sid, None)
            self._away = {k: a for k, a in self._away.items() if not sid or a.sid != sid}
        try:
            return self.client.sign_out(f"{self.home}/")
        except NotReachable:
            return ""

    # ---- the way there and back

    def start(self, back: str, sid: str = "") -> tuple[str, str]:
        address, trip = self.client.begin(self.callback)
        number = secrets.token_urlsafe(32)
        with self._lock:
            self._away = {k: a for k, a in self._away.items() if not sid or a.sid != sid}           # one at a time for a session
            self._away[number] = Away(trip, back if PLACE.fullmatch(back) else "#/", self._clock(), sid)
            _keep_newest(self._away)
        return address, number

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
        if away is None or self._clock() - away.made > TRIP_MINUTES * 60:
            return self._not_in(AGAIN, away.back if away else "#/", "it was used, too old, or another one was started since")
        if "error" in one:
            why = {"access_denied": CANCELLED, "temporarily_unavailable": UNREACHABLE, "server_error": UNREACHABLE}.get(one["error"], NOT_BELIEVED)
            return self._not_in(why, away.back, "the sign-in service sent the person back without signing in")
        if one.get("iss", self.client.provider.issuer) != self.client.provider.issuer:
            return self._not_in(NOT_BELIEVED, away.back, "the answer is from another service")
        try:
            person = self._person(self.client.finish(one.get("code", ""), away.trip, self.callback))
        except NotReachable as e:
            return self._not_in(UNREACHABLE, away.back, str(e))
        except Refused as e:
            return self._not_in(NOT_BELIEVED, away.back, str(e))
        except (web_identity.PeopleError, OSError):
            return self._not_in(NOT_BELIEVED, away.back, f"{web_identity.PEOPLE} can't be read or written")
        except Exception as e:                           # never its words: they could repeat something
            return self._not_in(NOT_BELIEVED, away.back, f"something went wrong inside the app ({e.__class__.__name__})")
        sid = secrets.token_urlsafe(32)                  # always a new one
        with self._lock:
            self._open.pop(away.sid, None)
            self._open[sid] = Open(person, self._clock(), self._clock())
            _keep_newest(self._open)
        return Return(away.back, sid)

    def _not_in(self, why: str, back: str, said: str = "") -> Return:
        if said:
            self._say(f"Nobody was signed in: {said}.")
        return Return(f"#/sign-in/{why}{back[1:]}")

    def _person(self, found: SignedIn) -> web_identity.Person:
        issuer = self.client.provider.issuer
        known = {self._roles[r] for r in found.roles if r in self._roles}
        roles = tuple(dict.fromkeys(r for r in self._roles.values() if r in known))
        if not roles:
            self._say("Somebody signed in who has no access: " + ("none of their roles is listed in sign_in.roles." if found.roles else "the sign-in service gives them no role here."))
        person = web_identity.Person(issuer, found.subject, found.name, roles)
        find = web_identity.signer_for if person.signing else web_identity.find
        return replace(person, signer=find(self.project, issuer, found.subject) or "")


def _keep_newest(kept: dict) -> None:
    while len(kept) > MOST:
        kept.pop(next(iter(kept)))
