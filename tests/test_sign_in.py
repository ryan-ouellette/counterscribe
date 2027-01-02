"""Signing in to the web app (platform plan, commit 1): every way a token can be wrong, the way to the sign-in page and back, sessions, and what
somebody may do once they are in. Against the made-up service in fake_oidc.py: no Keycloak, no Docker, and nothing leaves this computer."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlencode, urlsplit

import jwt

from tests.fake_ai import with_drafts
from tests.fake_oidc import EC_KEY, KEY, LINKS, OTHER_KEY, PEOPLE, SECRET, FakeOidc, Someone, oidc_client, published
from tests.support import ROOT
from tests.test_practice import not_a_test_run
from tests.web_server import Served, service, serving

import guard  # noqa: E402  (scripts/web_app)
import sign_in  # noqa: E402
from oidc_client import Client, NotReachable, Refused  # noqa: E402
from session import CANT_SIGN, NO_ACCESS, NO_TIME  # noqa: E402

from countersign_core import description_screens, identity, lineage_screens, practice, practice_model, proofs, runtime, web_identity
from countersign_core.project import Project

BACK_TO = "http://127.0.0.1:1/auth/callback"
PAGES = {"index.html": b"<p>page</p>"}


class Made(unittest.TestCase):
    def setUp(self):
        self.there = self.enterContext(FakeOidc())
        self.client = Client(self.there.provider())

    def arrive(self, who: str = "owner", client: Client | None = None):
        """Sign in the whole way, and give what the app then believes."""
        client = client or self.client
        address, trip = client.begin(BACK_TO)
        return client.finish(dict(self.there.visit(address, who))["code"], trip, BACK_TO)

    def refused(self, reason: str, **how) -> None:
        with self.assertRaises(Refused) as e:
            self.arrive(**how)
        self.assertEqual(e.exception.reason, reason)
        self.assertEqual(str(e.exception), oidc_client.REASONS[reason])


class Tokens(Made):
    """One test for each way a token can be wrong. The first proves that the same token, left alone, is believed."""

    def test_a_right_token_says_who_and_which_roles(self):
        found = self.arrive()
        self.assertEqual((found.subject, found.name, found.roles), ("made-up-1", "Contoso Owner", ("cs-owners",)))

    def test_signature_of_another_key(self):
        self.there.token = lambda c: self.there.signed(c, OTHER_KEY)
        self.refused("signature")

    def test_claims_changed_after_signing(self):
        def changed(claims):
            head, _, signature = self.there.signed(claims).split(".")
            return ".".join((head, jwt.encode({**claims, "sub": "made-up-2"}, "x" * 32).split(".")[1], signature))
        self.there.token = changed
        self.refused("signature")

    def test_algorithm_none(self):
        self.there.token = lambda c: jwt.encode(c, None, algorithm="none", headers={"kid": "k1"})
        self.refused("algorithm")

    def test_algorithm_none_spelled_another_way(self):
        def spelled(claims):
            _, body, _ = jwt.encode(claims, None, algorithm="none").split(".")
            return f"{jwt.utils.base64url_encode(json.dumps({'alg': 'nOnE', 'kid': 'k1'}).encode()).decode()}.{body}."
        self.there.token = spelled
        self.refused("algorithm")

    def test_algorithm_with_a_shared_secret(self):
        self.there.token = lambda c: jwt.encode(c, SECRET * 2, algorithm="HS256", headers={"kid": "k1"})
        self.refused("algorithm")

    def test_algorithm_that_is_real_but_not_listed(self):
        self.there.token = lambda c: self.there.signed(c, algorithm="RS384")
        self.refused("algorithm")

    def test_algorithm_that_is_not_the_key_s(self):
        self.there.token = lambda c: self.there.signed(c, algorithm="PS256")
        self.refused("algorithm")

    def test_algorithm_of_another_kind_of_key(self):
        self.there.token = lambda c: self.there.signed(c, EC_KEY, "ES256")
        self.refused("algorithm")

    def test_key_the_service_does_not_publish(self):
        self.there.token = lambda c: self.there.signed(c, OTHER_KEY, kid="k2")
        self.refused("key")

    def test_key_published_for_something_else(self):
        self.there.keys = [{**self.there.keys[0], "use": "enc"}]
        self.refused("key")

    def test_no_key_named(self):
        self.there.token = lambda c: self.there.signed(c, kid=None)
        self.refused("key")

    def test_a_key_the_token_brings_itself_is_never_used(self):
        own = published(OTHER_KEY, "k2", "RS256")
        self.there.token = lambda c: jwt.encode(c, OTHER_KEY, algorithm="RS256", headers={"kid": "k2", "jwk": own, "jku": f"{self.there.issuer}/other"})
        self.refused("key")
        self.assertNotIn("/other", " ".join(path for _, path, _, _ in self.there.asked))

    def test_issuer(self):
        for other in ("https://somebody.example/realms/made-up", self.there.issuer + "/", self.there.issuer.replace("localhost", "127.0.0.1")):
            with self.subTest(other):
                self.there.claims = lambda c, other=other: {**c, "iss": other}
                self.refused("issuer")

    def test_audience(self):
        self.there.claims = lambda c: {**c, "aud": "another-app", "azp": "another-app"}
        self.refused("audience")

    def test_audience_of_several_apps(self):
        for change in ({"azp": "another-app"}, {"azp": None}):
            with self.subTest(change):
                self.there.claims = lambda c, change=change: {k: v for k, v in {**c, "aud": ["counterscribe", "another-app"], **change}.items() if v}
                self.refused("audience")
        self.there.claims = lambda c: {**c, "aud": ["counterscribe", "another-app"]}
        self.assertEqual(self.arrive().subject, "made-up-1")           # given to this app: azp says so

    def test_given_to_another_app(self):
        self.there.claims = lambda c: {**c, "azp": "another-app"}
        self.refused("audience")

    def test_expiry(self):
        self.there.claims = lambda c: {**c, "iat": int(time.time()) - 400, "exp": int(time.time()) - 60}
        self.refused("expired")

    def test_expiry_within_the_allowed_difference(self):
        self.there.claims = lambda c: {**c, "exp": int(time.time()) - 5}
        self.assertEqual(self.arrive().subject, "made-up-1")

    def test_time_that_is_still_to_come(self):
        for claim in ("iat", "nbf"):
            with self.subTest(claim):
                self.there.claims = lambda c, claim=claim: {**c, claim: int(time.time()) + 120}
                self.refused("early")

    def test_nonce_of_another_sign_in(self):
        self.there.claims = lambda c: {**c, "nonce": "another"}
        self.refused("nonce")

    def test_nonce_that_is_no_text(self):
        self.there.claims = lambda c: {**c, "nonce": 1}
        self.refused("nonce")

    def test_a_missing_claim(self):
        for claim in oidc_client.NEEDED:
            with self.subTest(claim):
                self.there.claims = lambda c, claim=claim: {k: v for k, v in c.items() if k != claim}
                self.refused("missing")

    def test_an_empty_or_endless_subject(self):
        for subject in ("", "x" * 256):
            with self.subTest(len(subject)):
                self.there.claims = lambda c, subject=subject: {**c, "sub": subject}
                self.refused("missing")

    def test_a_subject_that_is_no_text(self):
        self.there.claims = lambda c: {**c, "sub": 7}
        with self.assertRaises(Refused):
            self.arrive()

    def test_roles_that_are_no_list_of_texts(self):
        for roles in ({"cs-owners": True}, [1], [["cs-owners"]], 5):
            with self.subTest(roles):
                self.there.claims = lambda c, roles=roles: {**c, "roles": roles}
                self.refused("form")

    def test_no_token_at_all(self):
        for text in ("", "x", "a.b.c", "é.b.c"):
            with self.subTest(text):
                self.there.token = lambda c, text=text: text
                self.refused("form")

    def test_a_name_is_shown_as_plain_short_text(self):
        self.there.claims = lambda c: {**c, "name": "Contoso\n\u202eOwner" + "x" * 300}
        name = self.arrive().name
        self.assertTrue(name.startswith("ContosoOwner"))
        self.assertEqual(len(name), 100)

    def test_a_name_that_is_missing_is_empty(self):
        self.there.claims = lambda c: {k: v for k, v in c.items() if k != "name"}
        self.assertEqual(self.arrive().name, "")

    def test_an_elliptic_curve_key_works_too(self):
        self.there.keys = [published(EC_KEY, "k1", "ES256")]
        self.there.token = lambda c: self.there.signed(c, EC_KEY, "ES256")
        self.assertEqual(self.arrive().subject, "made-up-1")

    def test_a_new_key_is_found_without_a_restart(self):
        self.arrive()
        self.there.keys = [published(OTHER_KEY, "k2", "RS256")]
        self.there.token = lambda c: self.there.signed(c, OTHER_KEY, kid="k2")
        self.assertEqual(self.arrive().subject, "made-up-1")


class Swapping(Made):
    """The one-time code, and what the service publishes."""

    def test_a_code_works_once(self):
        address, trip = self.client.begin(BACK_TO)
        code = dict(self.there.visit(address))["code"]
        self.client.finish(code, trip, BACK_TO)
        with self.assertRaises(Refused) as e:
            self.client.finish(code, trip, BACK_TO)
        self.assertEqual(e.exception.reason, "code")

    def test_a_code_needs_the_secret_of_the_trip_it_belongs_to(self):
        address, _ = self.client.begin(BACK_TO)
        _, other = self.client.begin(BACK_TO)
        with self.assertRaises(Refused):
            self.client.finish(dict(self.there.visit(address))["code"], other, BACK_TO)

    def test_an_empty_or_endless_code_is_never_sent(self):
        _, trip = self.client.begin(BACK_TO)
        for code in ("", "x" * 9000):
            with self.assertRaises(Refused):
                self.client.finish(code, trip, BACK_TO)
        self.assertNotIn("POST", [method for method, *_ in self.there.asked])

    def test_the_app_s_secret_is_never_in_an_address(self):
        self.arrive()
        self.assertNotIn(SECRET, json.dumps([path for _, path, _, _ in self.there.asked]))
        self.assertNotIn(SECRET, json.dumps([form for *_, form in self.there.asked]))            # in its own header

    def test_the_secret_goes_in_the_form_where_the_service_wants_that(self):
        self.there.configuration["token_endpoint_auth_methods_supported"] = ["client_secret_post"]
        self.assertEqual(self.arrive().subject, "made-up-1")

    def test_an_answer_that_can_t_be_used(self):
        for answer in ((200, b"{}"), (200, b"not json"), (200, b"[1]"), (200, b'{"id_token": 5}'), (200, b" " * (oidc_client.MOST_BYTES + 1))):
            with self.subTest(answer[1][:10]):
                self.there.answer = answer
                self.refused("answer")

    def test_a_service_in_trouble_is_not_reachable(self):
        self.there.answer = (503, b"made-up words")
        with self.assertRaises(NotReachable) as e:
            self.arrive()
        self.assertNotIn("made-up words", str(e.exception))

    def test_an_address_on_another_host_is_refused_before_anything_is_sent(self):
        for name in ("authorization_endpoint", "token_endpoint", "jwks_uri", "end_session_endpoint"):
            for other in ("https://somebody.example/x", self.there.issuer.replace("localhost", "127.0.0.1"), f"https://localhost:{self.there.port}/x", "http://localhost:1/x"):
                with self.subTest(name, other=other), mock.patch.dict(self.there.configuration, {name: other}):
                    before = len(self.there.asked)
                    with self.assertRaises(NotReachable):
                        Client(self.there.provider()).begin(BACK_TO)
                    self.assertEqual([path.endswith("openid-configuration") for _, path, _, _ in self.there.asked[before:]], [True])

    def test_an_address_that_is_missing(self):
        del self.there.configuration["token_endpoint"]
        with self.assertRaises(NotReachable):
            self.client.begin(BACK_TO)

    def test_a_configuration_for_another_issuer(self):
        self.there.configuration["issuer"] = "https://somebody.example"
        self.assertFalse(self.client.reachable())

    def test_a_redirect_is_not_followed(self):
        opened = self.client._opener
        self.assertIsNone(next(h for h in opened.handlers if isinstance(h, oidc_client._NoRedirects)).redirect_request())
        self.assertEqual([type(h).__name__ for h in opened.handlers].count("HTTPRedirectHandler"), 0)

    def test_no_proxy_is_used(self):
        with mock.patch.dict("os.environ", {"HTTP_PROXY": "http://127.0.0.1:1", "http_proxy": "http://127.0.0.1:1"}):
            self.assertTrue(Client(self.there.provider()).reachable())

    def test_plain_http_is_for_this_computer_only(self):
        with mock.patch("urllib.request.OpenerDirector.open") as opened, self.assertRaises(NotReachable):
            Client(oidc_client.Provider("http://somebody.example", "a", "b")).begin(BACK_TO)
        opened.assert_not_called()

    def test_offline_reaches_this_computer_only(self):
        with mock.patch.object(runtime, "offline", return_value=True), mock.patch("urllib.request.OpenerDirector.open") as opened, self.assertRaises(NotReachable):
            Client(oidc_client.Provider("https://somebody.example", "a", "b")).begin(BACK_TO)
        opened.assert_not_called()

    def test_a_service_that_stopped_is_noticed_before_the_browser_goes(self):
        self.client.begin(BACK_TO)
        self.there.stop()
        with self.assertRaises(NotReachable):
            self.client.begin(BACK_TO)
        self.assertFalse(oidc_client.port_taken(self.there.issuer))

    def test_a_port_in_use_is_noticed(self):
        self.assertTrue(oidc_client.port_taken(self.there.issuer))
        with self.assertRaises(ValueError):
            oidc_client.port_taken("https://somebody.example")

    def test_nothing_secret_is_in_what_python_would_print(self):
        address, trip = self.client.begin(BACK_TO)
        asked = dict(parse_qsl(urlsplit(address).query))
        printed = repr((trip, self.there.provider(), self.arrive()))
        for value in (SECRET, asked["nonce"], asked["state"], trip.verifier, "Contoso", "made-up-1", "cs-owners"):
            self.assertNotIn(value, printed)

    def test_the_sign_in_page_is_asked_for_the_right_things(self):
        first, second = (dict(parse_qsl(urlsplit(self.client.begin(BACK_TO)[0]).query)) for _ in range(2))
        self.assertEqual((first["response_type"], first["client_id"], first["redirect_uri"], first["scope"], first["code_challenge_method"]),
                         ("code", "counterscribe", BACK_TO, "openid profile", "S256"))
        for name in ("state", "nonce", "code_challenge"):
            self.assertGreaterEqual(len(first[name]), 43)
            self.assertNotEqual(first[name], second[name])


class People(unittest.TestCase):
    """One practice copy that people sign in to."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.copy = cls.enterClassContext(with_drafts(Project(ROOT), examples=True))
        cls.project = cls.copy.project

    def setUp(self):
        self.there = self.enterContext(FakeOidc())
        practice._PEOPLE.discard(self.project.root.resolve())            # each test has a service of its own, so the list starts again
        shutil.rmtree(self.project.root / "governance/private", ignore_errors=True)
        self.now, self.said = 1000.0, []


class Trips(People):
    """The way there and back, and sessions, without a browser."""

    def setUp(self):
        super().setUp()
        self.app = self.there.sign_in(self.copy, "http://127.0.0.1:1", say=self.said.append, clock=lambda: self.now)

    def go(self, who: str = "owner", back: str = "#/", sid: str = "") -> sign_in.Return:
        address, trip = self.app.start(back, sid)
        return self.app.come_back(self.there.visit(address, who), trip)

    def not_in(self, found: sign_in.Return, word: str, place: str = "/") -> None:
        self.assertEqual((found.to, found.sid), (f"#/sign-in/{word}{place}", ""))

    def test_there_and_back(self):
        found = self.go(back="#/table/ab12")
        self.assertEqual(found.to, "#/table/ab12")
        person, state = self.app.who(found.sid)
        self.assertEqual((person.name, person.roles, person.signer, state), ("Contoso Owner", ("Business Owner",), "contoso-owner", sign_in.IN))

    def test_a_place_that_is_not_the_app_s_is_never_returned_to(self):
        for place in ("https://somebody.example", "//somebody.example", "#/table/x\"><script>", "#//somebody.example", "/api/session", "", "#/table/" + "a" * 60, "#/\n"):
            with self.subTest(place):
                self.assertEqual(self.go(back=place).to, "#/")

    def test_state_that_is_wrong_or_missing(self):
        for state in ("another", None, "é"):
            with self.subTest(state):
                address, trip = self.app.start("#/map")
                given = {k: v for k, v in {**dict(self.there.visit(address)), "state": state}.items() if v is not None}
                self.not_in(self.app.come_back(list(given.items()), trip), "again")

    def test_a_wrong_state_doesn_t_use_up_the_trip(self):
        address, trip = self.app.start("#/")
        self.app.come_back([("code", "x"), ("state", "another")], trip)
        self.assertTrue(self.app.come_back(self.there.visit(address), trip).sid)

    def test_no_trip_cookie(self):
        address, _ = self.app.start("#/")
        self.not_in(self.app.come_back(self.there.visit(address), ""), "again")

    def test_a_trip_works_once(self):
        address, trip = self.app.start("#/")
        given = self.there.visit(address)
        self.assertTrue(self.app.come_back(given, trip).sid)
        self.not_in(self.app.come_back(given, trip), "again")

    def test_another_person_s_trip(self):
        mine, my_trip = self.app.start("#/")
        theirs, their_trip = self.app.start("#/")
        self.not_in(self.app.come_back(self.there.visit(mine), their_trip), "again")
        self.not_in(self.app.come_back(self.there.visit(theirs, "analyst"), my_trip), "again")

    def test_a_trip_that_took_too_long(self):
        address, trip = self.app.start("#/map")
        given = self.there.visit(address)
        self.now += sign_in.TRIP_MINUTES * 60 + 1
        self.not_in(self.app.come_back(given, trip), "again", "/map")

    def test_a_second_trip_of_a_session_replaces_the_first(self):
        sid = self.go().sid
        first, trip = self.app.start("#/", sid)
        second, other = self.app.start("#/", sid)
        self.not_in(self.app.come_back(self.there.visit(first), trip), "again")
        self.assertTrue(self.app.come_back(self.there.visit(second), other).sid)

    def test_something_sent_twice(self):
        address, trip = self.app.start("#/")
        given = self.there.visit(address)
        self.not_in(self.app.come_back([*given, ("code", "another")], trip), "again")

    def test_what_the_service_says_when_nobody_signed_in(self):
        for error, word in (("access_denied", "cancelled"), ("server_error", "unreachable"), ("temporarily_unavailable", "unreachable"), ("made up", "refused")):
            with self.subTest(error):
                address, trip = self.app.start("#/table/ab12")
                state = dict(self.there.visit(address))["state"]
                self.not_in(self.app.come_back([("error", error), ("error_description", "made-up words"), ("state", state)], trip), word, "/table/ab12")
        self.assertNotIn("made", "".join(self.said))

    def test_an_answer_from_another_service(self):
        address, trip = self.app.start("#/")
        given = {**dict(self.there.visit(address)), "iss": "https://somebody.example"}
        self.not_in(self.app.come_back(list(given.items()), trip), "refused")
        self.assertNotIn("POST", [method for method, *_ in self.there.asked])           # its code goes nowhere

    def test_a_token_that_is_refused_signs_nobody_in(self):
        self.there.claims = lambda c: {**c, "aud": "another-app"}
        self.not_in(self.go(), "refused")
        self.assertEqual(self.said, [f"Nobody was signed in: {oidc_client.REASONS['audience']}."])

    def test_a_service_that_stops_on_the_way(self):
        address, trip = self.app.start("#/map")
        given = self.there.visit(address)
        self.there.stop()
        self.not_in(self.app.come_back(given, trip), "unreachable", "/map")

    def test_an_error_inside_shows_only_its_kind(self):
        with mock.patch.object(self.app.client, "finish", side_effect=KeyError("made-up-code")):
            self.not_in(self.go(), "refused")
        self.assertIn("KeyError", self.said[0])
        self.assertNotIn("made-up-code", self.said[0])

    def test_a_new_number_at_each_sign_in(self):
        first = self.go().sid
        second = self.go(sid=first).sid
        self.assertNotEqual(first, second)
        self.assertEqual(self.app.who(first), (None, sign_in.ENDED))
        self.assertGreaterEqual(len(second), 43)

    def test_a_session_ends_after_its_hours_whatever_happens(self):
        sid = self.go().sid
        for _ in range(8 * 4 - 1):
            self.now += 15 * 60
            self.assertEqual(self.app.who(sid)[1], sign_in.IN)
        self.now += 15 * 60
        self.assertEqual(self.app.who(sid), (None, sign_in.ENDED))

    def test_a_session_ends_when_nothing_is_done(self):
        sid = self.go().sid
        self.now += 30 * 60
        self.assertEqual(self.app.who(sid), (None, sign_in.ENDED))
        self.now -= 30 * 60
        self.assertEqual(self.app.who(sid), (None, sign_in.ENDED))

    def test_nobody_and_a_number_that_was_never_given(self):
        self.assertEqual(self.app.who(""), (None, sign_in.OUT))
        self.assertEqual(self.app.who("made-up"), (None, sign_in.ENDED))

    def test_signing_out_ends_the_session_and_its_trip(self):
        sid = self.go().sid
        address, trip = self.app.start("#/", sid)
        to = self.app.end(sid)
        self.assertEqual(urlsplit(to).path, "/realms/made-up/logout")
        self.assertEqual(dict(parse_qsl(urlsplit(to).query)), {"client_id": "counterscribe", "post_logout_redirect_uri": "http://127.0.0.1:1/"})
        self.assertEqual(self.app.who(sid)[1], sign_in.ENDED)
        self.not_in(self.app.come_back(self.there.visit(address), trip), "again")

    def test_signing_out_works_when_the_service_is_gone(self):
        sid = self.go().sid
        self.there.stop()
        self.assertEqual(self.app.end(sid), "")
        self.assertEqual(self.app.who(sid)[1], sign_in.ENDED)

    def test_only_so_many_are_kept(self):
        with mock.patch.object(sign_in, "MOST", 3):
            sids = [self.go().sid for _ in range(5)]
            for _ in range(5):
                self.app.start("#/")
        self.assertEqual([self.app.who(s)[1] for s in sids], [sign_in.ENDED] * 2 + [sign_in.IN] * 3)
        self.assertEqual(len(self.app._away), 3)

    def test_two_cookies_with_one_name_count_as_none(self):
        self.assertEqual(sign_in.cookie([(b"cookie", b"a=1; counterscribe_session=x; b=2")], sign_in.SESSION), "x")
        for sent in ([(b"cookie", b"counterscribe_session=x; counterscribe_session=y")], [(b"cookie", b"counterscribe_session=x"), (b"Cookie", b"counterscribe_session=y")]):
            self.assertEqual(sign_in.cookie(sent, sign_in.SESSION), "")

    # ---- the list of people

    def test_a_person_keeps_their_signer_id(self):
        self.there.people["new"] = Someone("made-up-9", "Contoso Newcomer", ("cs-analysts",))
        first, again = (self.app.who(self.go("new").sid)[0].signer for _ in range(2))
        self.assertRegex(first, r"^p-[0-9a-f]{8}$")
        self.assertEqual(first, again)

    def test_the_list_holds_no_name(self):
        for who in PEOPLE:
            self.go(who)
        text = (self.project.root / web_identity.PEOPLE).read_text(encoding="utf-8")
        for p in PEOPLE.values():
            self.assertNotIn(p.name, text)
        self.assertEqual({tuple(json.loads(line)) for line in text.splitlines()}, {("issuer", "subject", "signer", "added")})

    def test_only_a_role_that_signs_gives_a_signer_id(self):
        for who, roles in (("visitor", ()), ("stranger", ()), ("viewer", ("Viewer",)), ("admin", ("Admin",)), ("mixed", ("Viewer",))):
            with self.subTest(who):
                person = self.app.who(self.go(who).sid)[0]
                self.assertEqual((person.roles, person.signing, person.signer), (roles, (), ""))
        self.assertEqual(len((self.project.root / web_identity.PEOPLE).read_text().splitlines()), len(LINKS))

    def test_the_window_says_that_somebody_has_no_access_and_never_who(self):
        self.go("visitor"), self.go("stranger")
        self.assertEqual(len(self.said), 2)
        self.assertIn("no role here", self.said[0])
        self.assertIn("sign_in.roles", self.said[1])
        self.assertNotRegex(" ".join(self.said), r"Contoso|made-up|cs-")

    def test_an_admin_who_also_signs_signs_as_the_other_role(self):
        self.there.people["two"] = Someone("made-up-1", "Contoso Owner", ("cs-admins", "cs-owners"))
        person = self.app.who(self.go("two").sid)[0]
        with web_identity.during(person):
            self.assertEqual(identity.acting(self.project).signer.role, "Business Owner")
        self.assertEqual(set(person.roles), {"Admin", "Business Owner"})

    def test_a_list_that_can_t_be_read_signs_nobody_in(self):
        path = self.project.root / web_identity.PEOPLE
        line = path.read_text().splitlines()[0]
        for text in ("not json\n", '{"issuer": "a"}\n', f"{line}\n{line}\n"):
            with self.subTest(text[:20]):
                path.write_text(text)
                self.not_in(self.go(), "refused")
        self.assertNotIn("made-up-1", " ".join(self.said))


class Asks(People):
    """The service's own addresses, with the browser's part played by hand. The tests of proofs use it too."""

    def setUp(self):
        super().setUp()
        self.app: Served = self.enterContext(serving(self.project, practice.BANNER, PAGES,
                                                     lambda home: self.there.sign_in(self.copy, home, say=self.said.append, clock=lambda: self.now)))

    NAVIGATES = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}

    def enter(self, who: str = "owner", back: str = "#/") -> tuple[str, bytes, list]:
        """(the session cookie, the page that came back, every header)"""
        status, headers, body = self.app.ask("/auth/in", "POST", self.own(), body=json.dumps({"back": back}))
        self.assertEqual(status, 200, body)
        trip = headers["set-cookie"].split(";")[0]
        given = self.there.visit(json.loads(body)["to"], who)
        call = self.app.ask("/auth/callback?" + urlencode(given), headers={**self.NAVIGATES, "Cookie": trip})
        self.assertEqual(call[0], 200)
        found = re.search(r"counterscribe_session=[\w-]+", call[1]["set-cookie"])
        return found[0] if found else "", call[2], call[1]

    def own(self, **more) -> dict:
        return {"Origin": self.app.url, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json", **more}

    def get(self, path: str, cookie: str = "") -> tuple[int, dict]:
        status, _, body = self.app.ask(path, headers={"Cookie": cookie} if cookie else {})
        return status, json.loads(body)


class Requests(Asks):
    def test_signed_out_there_is_nothing_but_the_pages(self):
        for path in ("/api/lineage/models", "/api/lineage/map", "/api/lineage/decisions", "/api/lineage/tables?model=x", "/api/lineage/tables/x", "/api/nothing"):
            with self.subTest(path):
                self.assertEqual(self.get(path), (401, {"problem": "Sign in first"}))
        status, said = self.get("/api/session")
        self.assertEqual((status, said["sign_in"]), (200, {"state": "out", "name": "", "roles": [], "off": ""}))
        self.assertEqual(said["signer"], {"name": "", "role": "", "problem": "nobody is signed in"})
        self.assertEqual(self.app.ask("/")[0], 200)

    def test_signed_in(self):
        cookie, _, _ = self.enter()
        _, said = self.get("/api/session", cookie)
        self.assertEqual((said["signer"], said["sign_in"]["state"], said["reads_only"]), ({"name": "Contoso Owner", "role": "Business Owner", "problem": ""}, "in", ""))
        self.assertEqual(self.get("/api/lineage/models", cookie)[0], 200)

    def test_two_people_at_once_are_told_apart(self):
        owner, analyst = self.enter("owner")[0], self.enter("analyst")[0]
        for _ in range(3):
            self.assertEqual([self.get("/api/session", c)[1]["signer"]["name"] for c in (owner, analyst, "")], ["Contoso Owner", "Contoso Analyst", ""])

    def test_whoever_git_names_is_never_the_signer(self):
        """Not for nobody, and not for somebody without a role."""
        for cookie in ("", "counterscribe_session=made-up", self.enter("viewer")[0]):
            self.assertEqual(self.get("/api/session", cookie)[1]["signer"]["name"], "")

    def test_a_command_still_asks_git(self):
        self.enter()
        self.assertEqual(identity.identity_source(self.project).name, identity.GIT_SOURCE)
        with web_identity.during(None):
            self.assertEqual(identity.identity_source(self.project).name, identity.WEB_SOURCE)

    def test_who_can_t_sign_is_told_why(self):
        for who, words in (("viewer", "Viewer is a role that can't sign"), ("admin", "Admin is a role that can't sign")):
            with self.subTest(who):
                said = self.get("/api/session", self.enter(who)[0])[1]
                self.assertIn(words, said["signer"]["problem"])
                self.assertEqual(said["sign_in"]["name"], PEOPLE[who].name)
                self.assertNotIn("cs-", json.dumps(said))

    def test_the_cookies(self):
        _, _, headers = self.enter()
        said = headers["set-cookie"]
        self.assertRegex(said, r"^counterscribe_session=[\w-]{43}; HttpOnly; Path=/; SameSite=strict$")
        status, headers, _ = self.app.ask("/auth/in", "POST", self.own(), body="{}")
        self.assertRegex(headers["set-cookie"], r"^counterscribe_trip=[\w-]{43}; HttpOnly; Max-Age=600; Path=/auth/callback; SameSite=lax$")

    def test_the_page_that_comes_back(self):
        cookie, page, headers = self.enter(back="#/table/ab12")
        self.assertIn(b'data-to="#/table/ab12"', page)
        for value in (cookie.split("=")[1], *self.there.tokens, "Contoso Owner", "made-up-code", SECRET):
            self.assertNotIn(value, page.decode())
        self.assertIn("script-src 'self'", headers["content-security-policy"])
        self.assertEqual((headers["cache-control"], headers["referrer-policy"]), ("no-store", "no-referrer"))
        self.assertNotIn(b"<script>", page)
        self.assertEqual(self.app.ask("/auth/back.js")[2], b"location.replace('/' + document.documentElement.dataset.to)\n")

    def test_the_way_back_is_a_page_a_browser_opens_and_nothing_else(self):
        for change in ({"Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}, {"Sec-Fetch-Dest": "iframe"}, {"Sec-Fetch-Mode": "cors"}, {"Origin": "http://localhost:1"}):
            with self.subTest(change):
                self.assertEqual(self.app.ask("/auth/callback", headers={**self.NAVIGATES, **change})[0], 403)
        self.assertEqual(self.app.ask("/auth/callback", "POST", self.own(), body="{}")[0], 405)
        self.assertEqual(self.app.ask("/auth/callback", host=f"localhost:{self.app.port}")[0], 421)

    def test_no_other_address_opens_from_another_site(self):
        for path in ("/api/session", "/auth/in", "/auth/back.js", "/index.html", "/auth/callback/"):
            self.assertEqual(self.app.ask(path, headers=self.NAVIGATES)[0], 403, path)

    def test_another_site_can_t_sign_anybody_in_or_out(self):
        cookie, _, _ = self.enter()
        for path in guard.SIGN_POSTS:
            for change in ({"Origin": self.there.issuer}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}):
                with self.subTest(path, change=change):
                    self.assertEqual(self.app.ask(path, "POST", self.own(Cookie=cookie, **change), body="{}")[0], 403)
            self.assertEqual(self.app.ask(path, "POST", self.own(**{"Content-Type": "text/plain"}), body="{}")[0], 415)
        self.assertEqual(self.get("/api/session", cookie)[1]["sign_in"]["state"], "in")

    def test_signing_out(self):
        cookie, _, _ = self.enter()
        status, headers, body = self.app.ask("/auth/out", "POST", self.own(Cookie=cookie), body="{}")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["to"].startswith(self.there.issuer + "/logout?"))
        self.assertRegex(headers["set-cookie"], r'^counterscribe_session=""; .*Max-Age=0')
        self.assertEqual(self.get("/api/lineage/models", cookie)[0], 401)
        self.assertEqual(self.get("/api/session", cookie)[1]["sign_in"]["state"], "ended")
        self.assertEqual(self.get("/api/session")[1]["sign_in"]["state"], "out")

    def test_a_session_that_ended(self):
        cookie, _, _ = self.enter()
        self.now += 31 * 60
        self.assertEqual(self.get("/api/lineage/models", cookie)[0], 401)
        self.assertEqual(self.get("/api/session", cookie)[1]["sign_in"]["state"], "ended")

    def test_a_service_that_can_t_be_reached(self):
        self.there.stop()
        status, _, body = self.app.ask("/auth/in", "POST", self.own(), body="{}")
        self.assertEqual((status, json.loads(body)), (503, {"problem": "The sign-in service can't be reached", "why": "unreachable"}))

    # ---- no access without a role

    # every address of the service, with one to ask for. A new one must be added here, or the test below fails
    ADDRESSES = {("GET", "/api/session"): "/api/session", ("POST", "/auth/in"): "/auth/in", ("GET", "/auth/callback"): "/auth/callback",
                 ("GET", "/auth/back.js"): "/auth/back.js", ("POST", "/auth/out"): "/auth/out", ("GET", "/api/lineage/models"): "/api/lineage/models",
                 ("GET", "/api/lineage/tables"): "/api/lineage/tables?model=MODEL", ("GET", "/api/lineage/tables/{which}"): "/api/lineage/tables/TABLE",
                 ("GET", "/api/lineage/tables/{which}/sources"): "/api/lineage/tables/TABLE/sources?place=x",
                 ("GET", "/api/lineage/tables/{which}/again"): "/api/lineage/tables/TABLE/again?decision=x", ("GET", "/api/lineage/map"): "/api/lineage/map",
                 ("GET", "/api/lineage/decisions"): "/api/lineage/decisions", ("GET", "/api/trail"): "/api/trail", ("POST", "/api/lineage/reviews"): "/api/lineage/reviews",
                 ("POST", "/api/lineage/prove"): "/api/lineage/prove", ("GET", "/api/lineage/waiting"): "/api/lineage/waiting?which=x",
                 ("POST", "/api/lineage/reviews/look"): "/api/lineage/reviews/look", ("POST", "/api/lineage/sign"): "/api/lineage/sign",
                 ("POST", "/api/lineage/withdraw"): "/api/lineage/withdraw", ("GET", "/{path:path}"): "/",
                 ("GET", "/api/descriptions"): "/api/descriptions?model=TEXTS", ("GET", "/api/descriptions/items/{which}"): "/api/descriptions/items/ITEM",
                 ("GET", "/api/descriptions/together"): "/api/descriptions/together?model=TEXTS", ("GET", "/api/descriptions/waiting"): "/api/descriptions/waiting?which=x",
                 ("GET", "/api/descriptions/publish"): "/api/descriptions/publish?again=false", ("GET", "/api/descriptions/publish/undo"): "/api/descriptions/publish/undo?", ("GET", guard.AI): guard.AI,
                 **{("POST", p): p for p in guard.POSTS if p.startswith("/api/descriptions/")}}
    REVIEW, DRAFT = {"items": ["x"], "was": ["x"], "ticked": [], "together": False}, {"which": "x", "text": "x", "reason": "x", "was": "x"}       # about descriptions
    AI = {guard.AI_WHAT: {"items": ["x"]}, guard.AI_ASK: {"items": ["x"]}, guard.AI_CHANGE: {"which": "x", "was": "x", "wish": "x"}, guard.AI_KEEP: {"token": "x", "new": True}}
    OPEN = {"/auth/callback", "/auth/back.js", "/auth/out", "/"}         # the page itself, the way back to it, and signing out

    def everywhere(self, cookie: str) -> dict[str, tuple[int, str]]:
        """What each address answers. Signing out comes last, because it ends the session."""
        routes = {(method, r.path) for r in self.app.app.app.routes for method in r.methods - {"HEAD"}}
        self.assertEqual(routes, set(self.ADDRESSES), "an address that this test doesn't ask for")
        view = self.app.session.reading().view
        model, found = view.models[0], {}
        ids = {"MODEL": lineage_screens.models(view)["items"][0]["id"], "TABLE": lineage_screens.table_id(model.scanned, model.tables[0].row),
               "TEXTS": description_screens.model_id(practice_model.KEY), "ITEM": description_screens.item_id(practice_model.key_of(practice_model.GAPS[0]))}
        for (method, _), path in sorted(self.ADDRESSES.items(), key=lambda a: a[1] == "/auth/out"):
            for word, value in ids.items():
                path = path.replace(word, value)
            headers = self.own(Cookie=cookie) if method == "POST" else {"Cookie": cookie}
            status, _, body = self.app.ask(path, method, headers, body="{}" if method == "POST" else None)
            found[path] = status, body.decode()
        for path in ("/api/nothing", "/nothing", "/docs", "/openapi.json", "/index.html/", "/AUTH/OUT", "//api/lineage/models", "/api/lineage/models/"):
            found[path] = self.app.ask(path, headers={"Cookie": cookie})[0], self.app.ask(path, headers={"Cookie": cookie})[2].decode()
        return found

    def names(self) -> set[str]:
        """Every model and table there is."""
        view = self.app.session.reading().view
        return {m.name for m in view.models} | {t.row.table for m in view.models for t in m.tables} | {practice_model.NAME} | {g[2] for g in practice_model.GAPS if " " in g[2]}

    def test_without_a_known_role_every_address_is_refused(self):
        names = self.names()
        self.assertGreater(len(names), 15)
        for who in ("visitor", "stranger"):
            found = self.everywhere(self.enter(who)[0])
            for path, (status, body) in found.items():
                with self.subTest(who, path=path):
                    if path in self.OPEN:
                        self.assertEqual(status, 200)
                    elif "/auth/out" not in path and status != 401:                                  # asked after signing out: nobody any more
                        own = {"name": PEOPLE[who].name} if path == "/api/session" else {}               # their own name, on the page itself only
                        self.assertEqual((status, json.loads(body)), (403, {**NO_ACCESS, **own}))
                    others = [p.name for p in PEOPLE.values() if path != "/api/session" or p is not PEOPLE[who]]
                    self.assertFalse([n for n in (*names, *others, practice.BANNER) if n in body])

    def test_when_a_session_ends_the_next_request_gets_nothing(self):
        names = self.names()
        cookie = self.enter()[0]
        self.assertEqual(self.get("/api/lineage/models", cookie)[0], 200)
        self.now += 31 * 60
        for path, (status, body) in self.everywhere(cookie).items():
            with self.subTest(path):
                if path not in self.OPEN and path not in ("/api/session", "/auth/in"):
                    self.assertIn(status, (401, 403))
                self.assertFalse([n for n in (*names, "Contoso Owner") if n in body])

    def test_an_unknown_role_beside_a_known_one_gives_nothing_extra(self):
        """Not even when it is called what a role is called here."""
        mixed, viewer = (self.enter(who)[0] for who in ("mixed", "viewer"))
        a, b = (self.get("/api/session", c)[1] for c in (mixed, viewer))
        self.assertEqual(a["sign_in"].pop("name"), "Contoso Mixed")
        self.assertEqual(b["sign_in"].pop("name"), "Contoso Viewer")
        self.assertEqual(a, b)
        self.assertEqual(a["sign_in"]["roles"], ["Viewer"])
        self.assertEqual([self.get("/api/lineage/models", c)[1]["items"] for c in (mixed, viewer)][0], self.get("/api/lineage/models", viewer)[1]["items"])

    def test_a_viewer_and_an_admin_read_and_never_sign(self):
        for who, role in (("viewer", "Viewer"), ("admin", "Admin")):
            cookie = self.enter(who)[0]
            self.assertEqual(self.get("/api/session", cookie)[1]["sign_in"]["roles"], [role])
            self.assertEqual(self.get("/api/lineage/models", cookie)[0], 200)
            body = json.dumps({"token": "x", "checked": True, "name": "x", "table": "x", "kind": "withdraw"})
            for path in guard.POSTS:
                fits = json.dumps(self.REVIEW) if path == "/api/descriptions/reviews" else json.dumps(self.DRAFT) if path in (guard.EDIT, guard.REJECT, guard.WRITE) else json.dumps(self.AI[path]) if path in self.AI else body
                sent = fits if path.endswith(("sign", "withdraw", "prove")) else json.dumps({"token": "x"}) if path.endswith("look") else fits
                self.assertEqual(self.app.ask(path, "POST", self.own(Cookie=cookie), body=sent)[0], 403, path)

    def test_without_a_role_that_signs_nothing_works_whatever_the_browser_sends(self):
        ledger = (self.project.root / "governance/signoffs.jsonl").read_bytes()
        for who in ("", "viewer", "admin", "mixed", "visitor", "stranger"):
            cookie = self.enter(who)[0] if who else ""
            for path in guard.POSTS:
                for body in ({"token": "x", "checked": True, "name": "x"}, {"table": "x", "kind": "withdraw"}, {"token": "x"}, self.REVIEW, self.DRAFT):
                    status, _, _ = self.app.ask(path, "POST", self.own(Cookie=cookie), body=json.dumps(body))
                    self.assertIn(status, (401,) if not who else (400, 403), path)
        self.assertEqual((self.project.root / "governance/signoffs.jsonl").read_bytes(), ledger)
        self.assertFalse([path for _, path, _, _ in self.there.asked if "max_age" in path])

    def test_nothing_can_be_signed_past_the_guard_either(self):
        with web_identity.during(web_identity.Person(self.there.issuer, "made-up-1", "Contoso Owner", ("Business Owner",), "contoso-owner")):
            for call in (lambda: self.app.session.sign("x", True, "x"), lambda: self.app.session.withdraw("x", True, "x"), lambda: self.app.session.look("x"),
                         lambda: self.app.session.prove("x", True, "x", "")):            # no session number: this isn't a request that came with one
                with self.assertRaises(service.OnlyRead):
                    call()
            acting = identity.acting(self.project)
            self.assertTrue(acting.ok)
            with self.assertRaises(identity.IdentityError):
                acting.entry_fields()

    def test_every_button_says_why(self):
        """For somebody who can't sign, and for somebody whose sign-in the service gave no time for."""
        for who in ("viewer", "owner"):
            if who == "owner":
                self.there.claims = lambda c: {k: v for k, v in c.items() if k != "auth_time"}
            cookie = self.enter(who)[0]
            words = CANT_SIGN if who == "viewer" else NO_TIME
            self.assertEqual(self.app.ask(guard.PROVE, "POST", self.own(Cookie=cookie), body=json.dumps({"token": "x", "checked": True, "name": "x"}))[2].decode(),
                             json.dumps({"problem": words}, ensure_ascii=False, separators=(",", ":")))
            models = self.get("/api/lineage/models", cookie)[1]["items"]
            seen = 0
            for m in models:
                for row in self.get(f"/api/lineage/tables?model={m['id']}", cookie)[1]["items"]:
                    page = self.get(f"/api/lineage/tables/{row['id']}", cookie)[1]
                    self.assertIsNone(page["form"])
                    for a in page["actions"]:
                        self.assertFalse(a["ready"])
                        self.assertTrue(who == "viewer" or a["why_not"][-1] == NO_TIME or a["why_not"][0].startswith("Not available"), a)
                        seen += 1
            for g in self.get("/api/lineage/decisions", cookie)[1]["groups"]:
                for d in g["items"]:
                    for why in (d["withdraw"], d["again"]):
                        if why is not None:
                            self.assertTrue(who == "viewer" or why, d)
                            seen += 1
                    self.assertFalse(d["here"])
            self.assertGreater(seen, 20)

    def test_no_token_code_secret_or_name_in_anything_said_or_written(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            cookie, page, _ = self.enter()
            answers = [self.app.ask(p, headers={"Cookie": cookie})[2].decode() for p in ("/api/lineage/models", "/api/lineage/map", "/api/lineage/decisions")]
            self.there.claims = lambda c: {**c, "aud": "x"}
            self.enter()
            self.there.answer = (400, b"made-up words")
            self.enter()
        files = [p.read_text(encoding="utf-8", errors="replace") for p in (self.project.root / "governance").rglob("*") if p.is_file()]
        everything = "\n".join([out.getvalue(), page.decode(), *answers, *self.said])
        self.assertEqual(len(self.said), 2)
        for value in (*self.there.tokens, "made-up-code", "made-up-access-token", SECRET, cookie.split("=")[1], "made-up words"):
            self.assertNotIn(value, everything)
            self.assertFalse([1 for text in files if value in text])
        self.assertNotIn("Contoso Owner", everything)
        self.assertNotIn(self.there.issuer, "\n".join([out.getvalue(), *self.said]))


class Without(unittest.TestCase):
    """Where nobody signs in, nothing changed."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.copy = cls.enterClassContext(with_drafts(Project(ROOT)))
        cls.app = cls.enterClassContext(serving(cls.copy.project, practice.BANNER, PAGES))

    def test_the_sign_in_addresses_don_t_exist(self):
        self.assertEqual([self.app.ask(p)[0] for p in ("/auth/callback", "/auth/back.js")], [404, 404])
        self.assertEqual([self.app.post(p, {})[0] for p in guard.SIGN_POSTS], [405, 405])
        self.assertEqual(self.app.ask("/auth/callback", headers=Requests.NAVIGATES)[0], 403)

    def test_a_cookie_means_nothing(self):
        said = json.loads(self.app.ask("/api/session", headers={"Cookie": "counterscribe_session=x"})[2])
        self.assertEqual((said["signer"]["name"], "sign_in" in said), ("Contoso Owner", False))

    def test_the_copy_reads_no_sign_in_service_from_the_project(self):
        text = self.copy.project.settings.read_text(encoding="utf-8")
        self.assertIn("web_identity: none", text)
        self.assertIn("issuer: null", text)


class NeverCommitted(unittest.TestCase):
    """Who signed in stays out of git."""

    def test_git_ignores_the_list(self):
        done = subprocess.run(["git", "check-ignore", "-q", web_identity.PEOPLE], cwd=ROOT, timeout=60)
        self.assertEqual(done.returncode, 0)

    def test_the_hook_refuses_it_even_when_somebody_adds_it(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}

        def git(*args, **more):
            return subprocess.run(["git", *args], cwd=folder, env=env, capture_output=True, text=True, timeout=60, **more)
        git("init", "-q")
        (folder / "hooks").mkdir()
        shutil.copy2(ROOT / ".githooks/pre-commit", folder / "hooks/pre-commit")
        os.chmod(folder / "hooks/pre-commit", 0o755)
        git("config", "core.hooksPath", "hooks")
        for path, code in (("a.txt", 0), (web_identity.PEOPLE, 1), (f"{proofs.FOLDER}/{'a' * 64}.json", 1)):
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text("made up", encoding="utf-8")
            git("add", "-f", path)
            done = git("hook", "run", "pre-commit")
            self.assertEqual(done.returncode, code, done.stderr)
            git("rm", "-q", "--cached", path)                             # so the next one is refused for itself
        self.assertIn("who signed in", done.stdout + done.stderr)


class RealProject(unittest.TestCase):
    """What the start makes of the real project's settings. The rest is in test_real_sign_in.py."""

    def people(self, text: str) -> bool:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "governance").mkdir()
        (folder / "governance/organization.yml").write_text(text, encoding="utf-8")
        return service.people_sign_in_here(Project(folder))

    def test_only_the_word_none_means_that_nobody_signs_in(self):
        text = (ROOT / "governance/organization.yml").read_text(encoding="utf-8")
        self.assertFalse(self.people(text))
        for other in ("  web_identity: sso", "  web_identity: SSO", "  # web_identity: none"):          # and anything it can't be sure about counts as yes
            with self.subTest(other):
                self.assertTrue(self.people(text.replace("  web_identity: none", other)))

    def test_people_goes_with_practice(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            service.main(["--people"])

    def test_a_folder_this_process_didn_t_make_gets_no_people(self):
        with self.assertRaises(practice.PracticeError):
            practice.people_sign_in(practice.Copy(Project(ROOT), "x"), "http://localhost:1", "a", {}, {})


if __name__ == "__main__":
    unittest.main()
