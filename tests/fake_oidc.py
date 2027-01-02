"""A made-up sign-in service (OpenID Connect) for tests: on localhost, on a free port, in a thread of the test's own process. Needs no Keycloak and no Docker.

The app is on 127.0.0.1 and this is on localhost, so a browser treats them as two sites, as it would with a real service.

    with FakeOidc() as service:
        service.issuer, service.client          what the app needs to know
        service.people                          username -> Someone. The sign-in page has a button for each, and one to cancel
        service.claims = lambda c: ...          change what the next tokens say
        service.token = lambda claims: "..."    make the whole token another way
        service.configuration, service.keys     change what is published
        service.ignores = True                  give the last sign-in again, whatever the app asks for
        service.asked                           every request it got: (method, path, headers, form)

    with FakeOidc(outside="https://login.contoso.example/made-up") as service:
        with service.reached_from_here(): ...   the same service under an https address elsewhere, as the real project needs. Nothing leaves this computer: what the app
                                                sends there is handed to the server here, and in a browser test the page's own requests are as well (carry)

It checks what a real one checks: the address to go back to, the app's secret, the one-time code and the PKCE secret."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import html
import json
import secrets
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from tests.web_server import service as _  # noqa: F401  (puts scripts/web_app on the path)

import oidc_client  # noqa: E402
from sign_in import SignIn  # noqa: E402

from countersign_core import clocks, practice, settings, settings_edit  # noqa: E402

ROLES = {"cs-viewers": "Viewer", "cs-admins": "Admin", "cs-owners": "Business Owner", "cs-analysts": "Business Analyst", "cs-product": "Product Owner"}
EVERYBODY = [{"match": "*", "see": list(ROLES), "sign": list(ROLES)}]
SECRET = "made-up-secret-of-the-app"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)              # once for all tests: making one takes a while
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)        # never published
EC_KEY = ec.generate_private_key(ec.SECP256R1())


ADDRESS = "owner@contoso.example"                          # made up: what a proof must never hold


@dataclass(frozen=True)
class Someone:
    subject: str
    name: str
    roles: tuple[str, ...] = ()


PEOPLE = {"owner": Someone("made-up-1", "Contoso Owner", ("cs-owners",)), "analyst": Someone("made-up-2", "Contoso Analyst", ("cs-analysts",)),
          "product": Someone("made-up-3", "Contoso Product", ("cs-product",)),
          "viewer": Someone("made-up-7", "Contoso Viewer", ("cs-viewers",)), "admin": Someone("made-up-8", "Contoso Admin", ("cs-admins",)),
          "mixed": Someone("made-up-10", "Contoso Mixed", ("cs-somebody-else", "cs-viewers", "Admin")),
          "visitor": Someone("made-up-4", "Contoso Visitor"), "stranger": Someone("made-up-5", "Contoso Stranger", ("cs-somebody-else",)),
          "both": Someone("made-up-6", "Contoso Both", ("cs-owners", "cs-analysts"))}
LINKS = {"made-up-1": "contoso-owner", "made-up-2": "contoso-analyst"}


def published(key, kid: str, algorithm: str) -> dict:
    kind = jwt.algorithms.ECAlgorithm if algorithm.startswith("ES") else jwt.algorithms.RSAAlgorithm
    return {**json.loads(kind.to_jwk(key.public_key())), "kid": kid, "use": "sig", "alg": algorithm}


@dataclass
class Code:
    who: str
    back: str
    nonce: str
    challenge: str
    scope: str


@dataclass
class FakeOidc:
    client: str = "counterscribe"
    people: dict[str, Someone] = field(default_factory=lambda: dict(PEOPLE))
    outside: str = ""

    def __enter__(self) -> FakeOidc:
        self.asked: list[tuple[str, str, dict, dict]] = []
        self.codes: dict[str, Code] = {}
        self.tokens: list[str] = []                      # every one it gave, to look for where none may be
        self.times: dict[str, int] = {}                  # when each person last really signed in
        self.ignores = False
        self.claims = lambda c: c
        self.token = self.signed
        self.answer: tuple[int, bytes] | None = None     # what the token address says instead
        self.keys = [published(KEY, "k1", "RS256")]
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.issuer = self.outside or f"http://localhost:{self.port}/realms/made-up"
        self.configuration = {"issuer": self.issuer, "authorization_endpoint": f"{self.issuer}/auth", "token_endpoint": f"{self.issuer}/token",
                              "jwks_uri": f"{self.issuer}/certs", "end_session_endpoint": f"{self.issuer}/logout",
                              "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"]}
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        # A sign-in here can be dated a little ahead, so no two are in one second. The app's own clock goes along, or a test would really wait for it
        self.along = mock.patch.object(clocks, "_wall", lambda: max(time.time(), *self.times.values(), 0))
        self.along.start()
        return self

    def __exit__(self, *_) -> None:
        self.along.stop()
        self.stop()

    def stop(self) -> None:
        if self.thread.is_alive():
            self.server.shutdown()
            self.thread.join(10)
            self.server.server_close()

    def computer_behind(self, seconds: float):
        """This computer's clock, that much behind every sign-in here, as if it stood still."""
        return mock.patch.object(clocks, "_wall", lambda: max(self.times.values()) - seconds)

    # ---- under an address elsewhere

    def here(self, address: str) -> str:
        parts = urllib.parse.urlsplit(address)
        return parts._replace(scheme="http", netloc=f"127.0.0.1:{self.port}").geturl()

    @contextlib.contextmanager
    def reached_from_here(self, leads_here=lambda _: False):
        """leads_here: what looking the name up says. No test looks one up."""
        there, opened = urllib.parse.urlsplit(self.issuer).netloc, urllib.request.OpenerDirector.open

        def through(opener, request, *args, **more):
            if isinstance(request, urllib.request.Request) and urllib.parse.urlsplit(request.full_url).netloc == there:
                request = urllib.request.Request(self.here(request.full_url), data=request.data, headers=dict(request.header_items()))
            return opened(opener, request, *args, **more)
        with mock.patch.object(urllib.request.OpenerDirector, "open", through), mock.patch.object(oidc_client, "leads_here", leads_here), \
                mock.patch.object(oidc_client.runtime, "offline", return_value=False):
            yield

    def carry(self, page) -> None:
        """The browser's side of it: this page's own visits to that address are answered from here too."""
        page.context.route(f"{self.issuer}/**", lambda route: route.fulfill(response=route.fetch(url=self.here(route.request.url), max_redirects=0)))

    # ---- tokens

    @staticmethod
    def signed(claims: dict, key=KEY, algorithm: str = "RS256", kid: str | None = "k1") -> str:
        return jwt.encode(claims, key, algorithm=algorithm, headers={"kid": kid} if kid is not None else {})

    def claims_of(self, who: str, nonce: str, scope: str = "openid profile") -> dict:
        someone, now = self.people[who], int(time.time())
        if not self.ignores or who not in self.times:    # no two sign-ins in one second, as with real people
            self.times[who] = max(now, max(self.times.values(), default=0) + 1)
        made = max(now, self.times[who])                 # nobody signs in after their token was made
        said = {"iss": self.issuer, "sub": someone.subject, "aud": self.client, "azp": self.client, "exp": made + 300, "iat": made, "auth_time": self.times[who],
                "nonce": nonce, **({"name": someone.name} if "profile" in scope.split() else {})}
        return {**said, "roles": list(someone.roles)} if someone.roles else said          # as Keycloak does: no role, no claim

    # ---- the app's side

    def provider(self, **more) -> oidc_client.Provider:
        return oidc_client.Provider(self.issuer, self.client, SECRET, **more)

    def sign_in(self, copy: practice.Copy, home: str, access: list[dict] = EVERYBODY, **more) -> SignIn:
        """People sign in to this practice copy, at this service. access: who sees what. Everybody with a role sees everything, unless a test is about that."""
        if not practice.has_people(copy.project):
            practice.people_sign_in(copy, self.issuer, self.client, ROLES, LINKS)
            settings_edit.set_value(copy.project.settings, "access.models", access)
        return SignIn(copy.project, oidc_client.Client(self.provider()), settings.load_settings(copy.project).get("sign_in"), home, **more)

    def visit(self, address: str, who: str = "owner") -> list[tuple[str, str]]:
        """What a browser would bring back after this person signed in there, without a browser."""
        asked = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query))
        return [("code", self._code(asked, who)), ("state", asked["state"]), ("iss", self.issuer)]

    def _code(self, asked: dict, who: str) -> str:
        code = f"made-up-code-{secrets.token_hex(12)}"
        self.codes[code] = Code(who, asked["redirect_uri"], asked["nonce"], asked["code_challenge"], asked["scope"])
        return code

    # ---- the service

    def _handler(outer):  # noqa: N805
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def say(self, status: int, body: bytes, kind: str = "application/json", **headers) -> None:
                self.send_response(status)
                for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), **headers}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def page(self, title: str, links: dict[str, str]) -> None:
                rows = "".join(f'<p><a href="{html.escape(to)}">{html.escape(name)}</a></p>' for name, to in links.items())
                self.say(200, f"<!doctype html><html lang=en><title>{title}</title><h1>{title}</h1>{rows}".encode(), "text/html; charset=utf-8")

            def do_GET(self):
                parts = urllib.parse.urlsplit(self.path)
                asked = dict(urllib.parse.parse_qsl(parts.query))
                outer.asked.append(("GET", self.path, dict(self.headers), {}))
                where = outer.issuer[:-len(urllib.parse.urlsplit(outer.issuer).path)] + parts.path
                if where == f"{outer.issuer}/.well-known/openid-configuration":
                    return self.say(200, json.dumps(outer.configuration).encode())
                if where == f"{outer.issuer}/certs":
                    return self.say(200, json.dumps({"keys": outer.keys}).encode())
                if where == f"{outer.issuer}/auth":
                    if (asked.get("client_id"), asked.get("response_type"), asked.get("code_challenge_method")) != (outer.client, "code", "S256"):
                        return self.say(400, b"{}")
                    back = lambda **v: f"{asked['redirect_uri']}?{urllib.parse.urlencode({**v, 'state': asked['state'], 'iss': outer.issuer})}"  # noqa: E731
                    return self.page("Made-up sign-in service", {**{p.name: back(code=outer._code(asked, who)) for who, p in outer.people.items()},
                                                                 "Cancel": back(error="access_denied")})
                if where == f"{outer.issuer}/logout":
                    return self.page("Do you want to log out?", {"Log out": asked["post_logout_redirect_uri"]})
                self.say(404, b"{}")

            def do_POST(self):
                form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
                outer.asked.append(("POST", self.path, dict(self.headers), form))
                if outer.answer is not None:
                    return self.say(*outer.answer)
                code = outer.codes.pop(form.get("code", ""), None)
                sent = self.headers.get("Authorization", "")
                known = base64.b64decode(sent[6:]).decode() if sent.startswith("Basic ") else f"{form.get('client_id')}:{form.get('client_secret')}"
                proof = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
                if code is None or known != f"{outer.client}:{SECRET}" or form.get("grant_type") != "authorization_code" \
                        or form.get("redirect_uri") != code.back or proof != code.challenge:
                    return self.say(400, b'{"error": "invalid_grant", "error_description": "made-up words of the service"}')
                token = outer.token(outer.claims(outer.claims_of(code.who, code.nonce, code.scope)))
                outer.tokens.append(token)
                self.say(200, json.dumps({"id_token": token, "access_token": "made-up-access-token", "token_type": "Bearer"}).encode())
        return Handler
