"""Signing in with OpenID Connect (N-001; docs/plans/platform.md, sections 2.1 and 2.2): the "authorization code" flow with PKCE.

    Client(provider)
        reachable()                     whether the service answers with a published configuration that can be used
        trouble()                       why it isn't reachable, in fixed words, or ""
        begin(back_to)                  (where to send the browser, the Trip to keep until it returns)
        finish(code, trip, back_to)     the code swapped for an ID token, and the token checked: a SignedIn, or Refused, or NotReachable
        begin_proof(back_to, nonce)     the same as begin, asking for a new sign-in and for no name: the proof behind one signature (countersign_core/proofs.py)
        finish_proof(code, trip, back_to)
                                        (the SignedIn, the token, the service's public key). Whether it is new enough, and whose, is asked in sign_in.py
        token(code, trip, back_to)      (claims, token, key) once the token's own checks hold, for scripts/check_sign_in.py: nothing is said yet about when, or who
        person(claims)                  the SignedIn those claims give, or Refused
        published()                     every key the service publishes now
        sign_out(back_to)               where to send the browser to end the service's own session, or "" when it has no such page
    port_taken(issuer)                  whether something listens at that address already
    leads_here(address)                 whether an address leads back to this computer
    trusted()                           which certificates a service's own is checked against: this computer's, without the expired ones on Windows

The one file of the web app that may reach the network, and only the host in sign_in.issuer. The service's other addresses are read from what it
publishes there, and each must be on that same host: a configuration that points anywhere else is refused before anything is sent. No redirect
is followed, no proxy is used, every call has a timeout and every answer a size cap. Offline mode and CI allow this computer only. For the real project
(Provider.away) it is the other way round: before every call the host is looked up, and one that leads back to this computer is refused.

Every https call checks the service's certificate and that it is for that very host. Nothing switches that off: no setting, no second try.

An ID token is believed only when every check below holds. Asking for something is never enough. A refusal is one of REASONS: fixed words, never
anything from the token, the code, the secret or the service's answer. PyJWT does the cryptography.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import secrets
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import warnings
from dataclasses import dataclass, field
from datetime import datetime, timezone

import jwt
from cryptography import x509
from cryptography.utils import CryptographyDeprecationWarning

from countersign_core import proofs, runtime
from countersign_core.settings import SIGN_IN_LOCAL

ALGORITHMS = {"RS256": "RSA", "PS256": "RSA", "ES256": "EC"}         # each with the kind of key it needs. Never "none", and never a shared secret
CONFIGURATION = "/.well-known/openid-configuration"
SCOPE = "openid profile"                                             # profile: the name, for "Signing as"
PROOF_SCOPE = "openid"                                               # a proof is kept, so no name is asked for
ASK = {"max_age": {"max_age": "0"}, "prompt_login": {"prompt": "login"}, "both": {"max_age": "0", "prompt": "login"}}      # sign_in.fresh.ask
TIMEOUT_SECONDS = 10
MOST_BYTES = 1024 * 1024
MOST_CODE = 8192
NEEDED = ["iss", "sub", "aud", "exp", "iat", "nonce"]
_WINDOWS = sys.platform == "win32"

warnings.filterwarnings("ignore", category=CryptographyDeprecationWarning)      # about the form of old certificates in this computer's store, which nobody here can change

REASONS = {
    "answer": "the sign-in service gave no usable answer",
    "code": "the sign-in service didn't accept the one-time code",
    "form": "the token couldn't be read",
    "algorithm": "the token is signed in a way that isn't accepted",
    "key": "the token names a key that the service doesn't publish",
    "signature": "the token's signature is wrong",
    "issuer": "the token is from another service",
    "audience": "the token is for another app",
    "expired": "the token's time had run out. Is this computer's clock right?",
    "order": "the token says that the person signed in after it was made",
    "early": "the token's time is still to come. Is this computer's clock right?",
    "ahead": "the token says that the person signed in later than it is now. Is this computer's clock right?",
    "nonce": "the token belongs to another sign-in",
    "missing": "the token lacks something it must have",
}


class Refused(RuntimeError):
    """Nobody is signed in. reason: one of REASONS."""

    def __init__(self, reason: str):
        super().__init__(REASONS[reason])
        self.reason = reason


class NotReachable(RuntimeError):
    """The sign-in service doesn't answer, or its configuration can't be used. The text is fixed words."""


@dataclass(frozen=True)
class Provider:
    """What sign_in in organization.yml says, and the secret."""
    issuer: str
    client_id: str
    secret: str = field(repr=False)
    subject_claim: str = "sub"
    roles_claim: str = "roles"
    clock_difference: int = 30
    ask: str = "max_age"                                             # one of ASK
    context: str = ""                                                # the name of a stronger sign-in, when the organization has one
    early: int = 0                                                   # how many seconds before the sign-in it may date its tokens (early_token_seconds)
    away: bool = False                                               # it may not run on this computer
    longest: int = 0                                                 # how old a sign-in may be that opens a session, in seconds. 0: isn't asked for


@dataclass(frozen=True)
class Trip:
    """What must come back unchanged."""
    state: str = field(repr=False)
    nonce: str = field(repr=False)
    verifier: str = field(repr=False)


@dataclass(frozen=True)
class SignedIn:
    subject: str = field(repr=False)
    name: str = field(repr=False)
    roles: tuple[str, ...] = field(repr=False)                       # as the service names them
    at: int | None = None                                            # when they really signed in, by the service's clock (auth_time)
    contexts: tuple[str, ...] = ()                                   # how strongly, in the service's words (acr, or acrs at Entra)


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def _random() -> str:
    return secrets.token_urlsafe(32)


def _place(address: str) -> tuple[str, str | None, int | None]:
    """(scheme, host, port) of an address, with the port written out."""
    parts = urllib.parse.urlsplit(address)
    return parts.scheme, parts.hostname, parts.port or {"https": 443, "http": 80}.get(parts.scheme)


def port_taken(issuer: str) -> bool:
    _, host, port = _place(issuer)
    if host not in SIGN_IN_LOCAL:
        raise ValueError("only for an address on this computer")
    with socket.socket() as s:
        s.settimeout(2)
        return s.connect_ex((SIGN_IN_LOCAL[1], port)) == 0


def leads_here(address: str) -> bool:
    """Raises OSError when the name can't be looked up. A machine inside this one, or a tunnel, has an address of its own: that can't be told from here."""
    _, host, port = _place(address)
    for family, _, _, _, place in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        number = ipaddress.ip_address(place[0].partition("%")[0])
        number = getattr(number, "ipv4_mapped", None) or number
        if number.is_loopback or number.is_unspecified:
            return True
        with socket.socket(family, socket.SOCK_DGRAM) as s:            # only an address of this computer itself can be taken. Nothing is sent
            try:
                s.bind((place[0], 0, *place[2:]))
                return True
            except OSError:
                pass
    return False


def _expired(certificate: bytes) -> bool:
    try:
        return x509.load_der_x509_certificate(certificate).not_valid_after_utc < datetime.now(timezone.utc)
    except ValueError:                                   # can't be read here: left to OpenSSL, as Python does
        return False


def trusted() -> ssl.SSLContext:
    """For checking a service's certificate. On Windows, Python loads the certificates of this computer's stores, expired ones too. When one of those has the same name
    as a valid one that the service sends, OpenSSL takes the one from the store, and a good service is refused. So here the expired ones are left out. Nothing else
    differs: the same two stores, the same rule for what each certificate may be used for, and the service's own certificate and its host are always checked."""
    if not _WINDOWS:
        return ssl.create_default_context()
    context, found = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), bytearray()
    context.verify_mode, context.check_hostname = ssl.CERT_REQUIRED, True
    for store in ("ROOT", "CA"):
        try:
            for data, kind, uses in ssl.enum_certificates(store):
                if kind == "x509_asn" and (uses is True or ssl.Purpose.SERVER_AUTH.oid in uses) and not _expired(data):
                    found += data
        except PermissionError:                          # then nothing in it is trusted
            continue
    if found:
        context.load_verify_locations(cadata=bytes(found))
    return context


class _Checked(urllib.request.HTTPSHandler):
    def https_open(self, request):                       # worked out for each call, as Python does: the app stays open for days
        return self.do_open(http.client.HTTPSConnection, request, context=trusted())


class Client:
    def __init__(self, provider: Provider):
        self.provider = provider
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirects(), _Checked())
        self._lock = threading.Lock()
        self._published: dict | None = None
        self._keys: dict[str, dict] | None = None

    # ---- the one place bytes leave

    def _send(self, address: str, form: dict[str, str] | None = None, headers: dict[str, str] | None = None) -> tuple[int, dict]:
        """(status, the JSON it answered). A form is posted; otherwise it is a GET."""
        ours = _place(self.provider.issuer)
        if _place(address) != ours or ours[0] not in ("https", "http") or (ours[0] == "http" and ours[1] not in SIGN_IN_LOCAL):
            raise NotReachable("the sign-in service names an address on another host, so nothing was sent")
        if runtime.offline() and ours[1] not in SIGN_IN_LOCAL:
            raise NotReachable("offline mode is on, so the sign-in service isn't asked")
        if self.provider.away:
            try:
                here = ours[0] != "https" or leads_here(address)
            except (OSError, ValueError):
                raise NotReachable("the sign-in service's name can't be looked up") from None
            if here:
                raise NotReachable("the sign-in service runs on this computer, so it doesn't count for the real project")
        sent = {"Accept": "application/json", **(headers or {})}
        if ours[1] in SIGN_IN_LOCAL:                     # by number: Windows takes seconds to find that nothing listens under the name's other number
            parts = urllib.parse.urlsplit(address)
            sent["Host"] = parts.netloc
            address = parts._replace(netloc=f"{SIGN_IN_LOCAL[1]}:{ours[2]}").geturl()
        body = urllib.parse.urlencode(form).encode("ascii") if form is not None else None
        try:
            with self._opener.open(urllib.request.Request(address, data=body, headers=sent), timeout=TIMEOUT_SECONDS) as answer:
                status, data = answer.status, answer.read(MOST_BYTES + 1)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, {}                        # what it says about an error is never kept
        except (OSError, ValueError) as e:               # URLError is an OSError
            if isinstance(getattr(e, "reason", None), ssl.SSLCertVerificationError):
                raise NotReachable("the sign-in service's certificate couldn't be checked, so nothing was sent") from None
            raise NotReachable("the sign-in service doesn't answer") from None
        except Exception:                                # a half answer (http.client's own errors)
            raise NotReachable("the sign-in service doesn't answer") from None
        try:
            found = json.loads(data) if len(data) <= MOST_BYTES else None
        except (ValueError, RecursionError):
            found = None
        return status, found if isinstance(found, dict) else {}

    # ---- what the service publishes

    def _configuration(self, now: bool = False) -> dict:
        """now: ask again. Before the browser is sent anywhere, so nobody lands on the page of a service that has stopped."""
        with self._lock:
            if self._published is not None and not now:
                return self._published
        status, found = self._send(self.provider.issuer.rstrip("/") + CONFIGURATION)
        if status != 200 or found.get("issuer") != self.provider.issuer:
            raise NotReachable("the sign-in service publishes no configuration for this address")
        needed = ("authorization_endpoint", "token_endpoint", "jwks_uri")
        given = [found.get(name) for name in needed] + ([found["end_session_endpoint"]] if found.get("end_session_endpoint") else [])
        try:
            same = all(isinstance(a, str) and _place(a) == _place(self.provider.issuer) and not urllib.parse.urlsplit(a).fragment for a in given)
        except ValueError:
            same = False
        if not same:
            raise NotReachable("the sign-in service names an address that is missing or on another host, so it isn't used")
        with self._lock:
            self._published = found
        return found

    def reachable(self) -> bool:
        return not self.trouble()

    def trouble(self) -> str:
        try:
            self._configuration()
            return ""
        except NotReachable as e:
            return str(e)

    def published(self) -> list[dict]:
        status, found = self._send(self._configuration()["jwks_uri"])
        if status != 200 or not isinstance(found.get("keys"), list):
            raise NotReachable("the sign-in service doesn't publish its keys")
        return [k for k in found["keys"] if isinstance(k, dict) and isinstance(k.get("kid"), str) and k.get("use", "sig") == "sig"]

    def _key(self, kid: str) -> dict:
        """A key the service publishes. The list is read again when it doesn't have this one, because services change their keys."""
        for again in (False, True):
            with self._lock:
                known = self._keys
            if known is None or again:
                known = {k["kid"]: k for k in self.published()}
                with self._lock:
                    self._keys = known
            if kid in known:
                return known[kid]
        raise Refused("key")

    # ---- the way there and back

    def begin(self, back_to: str) -> tuple[str, Trip]:
        """Asks how old the sign-in is, where the service is asked by age: without that, many leave out when it was, and then nothing could be signed."""
        age = {"max_age": str(self.provider.longest)} if self.provider.longest and "max_age" in ASK[self.provider.ask] else {}
        return self._begin(back_to, _random(), scope=SCOPE, **age)

    def begin_proof(self, back_to: str, nonce: str) -> tuple[str, Trip]:
        more, context = dict(ASK[self.provider.ask]), self.provider.context
        if context:                                      # Keycloak and Okta read the first, Entra the second
            more |= {"acr_values": context, "claims": json.dumps({"id_token": {"acrs": {"essential": True, "value": context}}}, separators=(",", ":"))}
        return self._begin(back_to, nonce, scope=PROOF_SCOPE, **more)

    def _begin(self, back_to: str, nonce: str, **more: str) -> tuple[str, Trip]:
        trip = Trip(_random(), nonce, _random())
        challenge = base64.urlsafe_b64encode(hashlib.sha256(trip.verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        return self._address("authorization_endpoint", response_type="code", client_id=self.provider.client_id, redirect_uri=back_to,
                             state=trip.state, nonce=trip.nonce, code_challenge=challenge, code_challenge_method="S256", **more), trip

    def sign_out(self, back_to: str) -> str:
        """No token goes along (it would be in the address), so the service may ask the person to confirm."""
        if not self._configuration(now=True).get("end_session_endpoint"):
            return ""
        return self._address("end_session_endpoint", client_id=self.provider.client_id, post_logout_redirect_uri=back_to)

    def _address(self, which: str, **values: str) -> str:
        address = self._configuration(now=True)[which]
        return address + ("&" if "?" in address else "?") + urllib.parse.urlencode(values)

    def finish(self, code: str, trip: Trip, back_to: str) -> SignedIn:
        return self.person(self.token(code, trip, back_to)[0])

    def finish_proof(self, code: str, trip: Trip, back_to: str) -> tuple[SignedIn, str, dict]:
        claims, token, key = self.token(code, trip, back_to)
        return self.person(claims), token, key

    def token(self, code: str, trip: Trip, back_to: str) -> tuple[dict, str, dict]:
        token = self._token(code, trip, back_to)
        claims, key = self._checked(token, trip.nonce)
        return claims, token, key

    def _token(self, code: str, trip: Trip, back_to: str) -> str:
        if not 1 <= len(code) <= MOST_CODE:
            raise Refused("code")
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": back_to, "code_verifier": trip.verifier}
        headers = {}
        if "client_secret_basic" in (self._configuration().get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]):
            pair = ":".join(urllib.parse.quote_plus(t) for t in (self.provider.client_id, self.provider.secret))
            headers["Authorization"] = "Basic " + base64.b64encode(pair.encode("ascii")).decode("ascii")
        else:
            form |= {"client_id": self.provider.client_id, "client_secret": self.provider.secret}
        status, answer = self._send(self._configuration()["token_endpoint"], form, headers)
        if status >= 500:
            raise NotReachable("the sign-in service has a problem of its own")
        if status != 200:
            raise Refused("code")
        if not isinstance(answer.get("id_token"), str):
            raise Refused("answer")
        return answer["id_token"]

    # ---- the ID token

    def _checked(self, token: str, nonce: str) -> tuple[dict, dict]:
        """The token's claims and the key it is signed with, when every check holds."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise Refused("form") from None
        algorithm, kid = header.get("alg"), header.get("kid")
        if algorithm not in ALGORITHMS:
            raise Refused("algorithm")
        if not isinstance(kid, str):
            raise Refused("key")
        key = self._key(kid)
        if key.get("kty") != ALGORITHMS[algorithm] or key.get("alg", algorithm) != algorithm:
            raise Refused("algorithm")
        try:
            claims = jwt.decode(token, jwt.PyJWK(key, algorithm).key, algorithms=[algorithm], audience=self.provider.client_id, issuer=self.provider.issuer,
                                leeway=self.provider.clock_difference, options={"require": NEEDED})
        except jwt.InvalidSignatureError:
            raise Refused("signature") from None
        except jwt.MissingRequiredClaimError:
            raise Refused("missing") from None
        except jwt.ExpiredSignatureError:
            raise Refused("expired") from None
        except jwt.ImmatureSignatureError:
            raise Refused("early") from None
        except jwt.InvalidIssuerError:
            raise Refused("issuer") from None
        except jwt.InvalidAudienceError:
            raise Refused("audience") from None
        except (jwt.PyJWTError, ValueError, TypeError):
            raise Refused("form") from None
        others = isinstance(claims["aud"], list) and set(claims["aud"]) != {self.provider.client_id}
        if (others or "azp" in claims) and claims.get("azp") != self.provider.client_id:
            raise Refused("audience")                    # for several apps, and this isn't the one it was given to
        if not isinstance(claims["nonce"], str) or not hmac.compare_digest(claims["nonce"].encode(), nonce.encode()):
            raise Refused("nonce")
        return claims, key

    def person(self, claims: dict) -> SignedIn:
        subject, name, roles = claims.get(self.provider.subject_claim), claims.get("name"), claims.get(self.provider.roles_claim, [])
        if not isinstance(subject, str) or not 1 <= len(subject) <= 255:
            raise Refused("missing")
        roles = [roles] if isinstance(roles, str) else roles
        if not isinstance(roles, list) or not all(isinstance(r, str) for r in roles):
            raise Refused("form")
        shown = "".join(c for c in name if c.isprintable()).strip()[:100] if isinstance(name, str) else ""
        at, strong = claims.get("auth_time"), [claims.get("acr"), *(claims["acrs"] if isinstance(claims.get("acrs"), list) else [claims.get("acrs")])]
        if at is not None and (not isinstance(at, int) or isinstance(at, bool) or at <= 0):
            raise Refused("form")
        if at is not None and proofs.made_too_early(at, claims["iat"], self.provider.early):
            raise Refused("order")
        if at is not None and at > time.time() + self.provider.clock_difference:       # its own check: with an allowance, a token's iat says nothing about it
            raise Refused("ahead")
        return SignedIn(subject, shown, tuple(roles), at, tuple(s for s in strong if isinstance(s, str)))


__all__ = ["Client", "NotReachable", "Provider", "REASONS", "Refused", "SignedIn", "Trip", "port_taken", "trusted"]
