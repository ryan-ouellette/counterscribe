"""Signing on the real project (platform plan, commit 7, section 6.2): what has to hold, one thing missing at a time, and that a practice copy and the real project never mix.
Everything is made up and in temporary projects (real_project.py)."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import shutil
import socket
import time
import unittest
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

from tests.fake_decisions import put, wish
from tests.fake_oidc import SECRET, oidc_client
from tests.real_project import ELSEWHERE, people, real_project, served
from tests.web_server import changed, service, serving

import guard  # noqa: E402  (scripts/web_app)
import session as sessions  # noqa: E402
import set_up  # noqa: E402
import sign_in  # noqa: E402

from countersign_core import lineage_review, lineage_signing as ls, proofs, real_sign_in, runtime, signing, web_identity
from countersign_core.ledger import LedgerError
from countersign_core.settings import load_setting

PAGES = {"index.html": b"<p>page</p>"}
HOME = "http://127.0.0.1:1"


class Real(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project, cls.there = cls.enterClassContext(real_project())
        cls.ledger = cls.project.root / "governance/signoffs.jsonl"

    def setUp(self):
        before = self.ledger.read_bytes()
        self.addCleanup(self.ledger.write_bytes, before)
        self.addCleanup(shutil.rmtree, self.project.root / proofs.FOLDER, True)
        self.app = people(self.project, HOME)
        self.addCleanup(self.app.trail.close)

    def enter(self, app=None, who: str = "owner") -> str:
        app = app or self.app
        address, trip = app.start("#/")
        return app.come_back(self.there.visit(address, who), trip).sid

    @contextlib.contextmanager
    def as_owner(self):
        person, _ = self.app.who(self.enter())
        with web_identity.during(person):
            yield person

    def check(self) -> lineage_review.Checked:
        seen = lineage_review.check(self.project, wish("door-counts"))
        self.assertEqual(seen.problems, [])
        return seen

    def prove(self, seen) -> proofs.Proof:
        part = "made-up-part"
        address, trip = self.app.client.begin_proof(HOME + guard.BACK, proofs.nonce(seen.stands_for, part))
        _, token, key = self.app.client.finish_proof(dict(self.there.visit(address))["code"], trip, HOME + guard.BACK)
        return proofs.Proof(token, key, part, "sub", self.app.client.provider.early)


class TheRule(Real):
    def test_it_signs_with_everything_there_and_verifies(self):
        with self.as_owner():
            self.assertEqual(ls.signs_where(self.project), ls.REAL)
            seen = self.check()
            entry = lineage_review.sign(self.project, seen, self.prove(seen))
        self.assertEqual((entry["schema"], entry["identity"]), (4, "sso"))
        stored = json.loads(next((self.project.root / proofs.FOLDER).glob("*.json")).read_text())
        self.assertEqual(stored["early"], 0)
        with changed(self.project.settings, self.project.settings.read_text(encoding="utf-8").replace(ELSEWHERE, "https://another.example")):
            self.assertTrue(signing.verify(self.project).proofs.ok)                                # a second service later changes nothing about it

    def test_no_single_setting_opens_it(self):
        with self.as_owner():
            for key, value in (("adapters.web_identity", "none"), ("sign_in.issuer", None), ("sign_in.issuer", "http://login.contoso.example/made-up"),
                               ("sign_in.issuer", "https://localhost/made-up"), ("sign_in.issuer", "https://203.0.113.7/made-up"), ("sign_in.roles", {})):
                with self.subTest(key=key, value=value):
                    text = self.project.settings.read_text(encoding="utf-8")
                    with changed(self.project.settings, text):
                        put(self.project, key, value)
                        self.assertEqual(ls.signs_where(self.project), "")
                        self.assertTrue(real_sign_in.why_not(self.project))
        self.assertEqual(ls.signs_where(self.project), "")                                         # and nothing outside a request of somebody who signed in

    def test_the_core_refuses_without_a_proof_or_with_one_for_something_else(self):
        with self.as_owner():
            seen = self.check()
            good = self.prove(seen)
            for wrong in (None, dataclasses.replace(good, part="another"), dataclasses.replace(good, early=300)):
                with self.subTest(wrong and (wrong.part, wrong.early)), self.assertRaises(Exception) as e:
                    lineage_review.sign(self.project, seen, wrong)
                self.assertNotIsInstance(e.exception, (AttributeError, TypeError))
            text = self.project.settings.read_text(encoding="utf-8")
            with changed(self.project.settings, text.replace(ELSEWHERE, "https://another.example")), self.assertRaises(Exception):
                lineage_review.sign(self.project, seen, good)
        self.assertEqual(self.ledger.read_bytes(), b"")

    def test_an_account_without_a_role_gets_nothing(self):
        with served(self.project, pages=PAGES) as app:
            cookie = {"Cookie": f"{sign_in.REAL_SESSION}={self.enter(app.session.sign_in, 'visitor')}"}
            for path in ("/api/session", "/api/lineage/models", "/api/lineage/decisions"):
                status, _, body = app.ask(path, headers=cookie)
                self.assertEqual((status, json.loads(body)["why"]), (403, "no access"))

    def test_a_signature_by_command_is_refused_when_only_signed_in_people_sign(self):
        plan = signing.plan_decision(self.project, wish("door-counts"), "contoso-owner")
        self.assertNotIn("require_sign_in", " ".join(plan.problems))
        with changed(self.project.settings, self.project.settings.read_text(encoding="utf-8")):
            put(self.project, "signing.require_sign_in", True)
            self.assertIn("signing.require_sign_in is true", " ".join(signing.plan_decision(self.project, wish("door-counts"), "contoso-owner").problems))
            with self.assertRaisesRegex(LedgerError, "require_sign_in"):
                signing._proof_holds(self.project, [{}], None)


class Early(Real):
    """A service that dates its tokens a little before the sign-in (early_token_seconds)."""

    def test_the_allowance_and_what_is_kept_of_it(self):
        self.there.claims = lambda c: {**c, "iat": c["auth_time"] - 40}
        self.addCleanup(setattr, self.there, "claims", lambda c: c)
        with self.assertRaises(oidc_client.Refused):
            address, trip = self.app.client.begin(HOME)
            self.app.client.finish(dict(self.there.visit(address))["code"], trip, HOME)
        with changed(self.project.settings, self.project.settings.read_text(encoding="utf-8")):
            put(self.project, "sign_in.fresh.early_token_seconds", 60)
            self.app = people(self.project, HOME)
            self.addCleanup(self.app.trail.close)
            with self.as_owner():
                seen = self.check()
                entry = lineage_review.sign(self.project, seen, self.prove(seen))
        self.assertEqual(load_setting(self.project, "sign_in.fresh.early_token_seconds"), 0)         # the setting is 0 again, and the proof says 60
        path = next((self.project.root / proofs.FOLDER).glob("*.json"))
        kept = proofs._read(path.read_bytes())
        self.assertEqual((kept.early, proofs.problems(self.project, entry, kept)), (60, []))
        for early in (None, 0, 39, 601):                         # as before this commit, too little, and more than is ever accepted
            with self.subTest(early):
                self.assertTrue(proofs.problems(self.project, {**entry, "proof": dataclasses.replace(kept, early=early).hash}, dataclasses.replace(kept, early=early)))

    def test_a_sign_in_ahead_of_our_clock_is_never_excused_by_it(self):
        self.app.client.provider = dataclasses.replace(self.app.client.provider, early=600)
        ahead = int(time.time()) + 300
        self.there.claims = lambda c: {**c, "auth_time": ahead}
        self.addCleanup(setattr, self.there, "claims", lambda c: c)
        address, trip = self.app.client.begin(HOME)
        with self.assertRaises(oidc_client.Refused) as e:
            self.app.client.finish(dict(self.there.visit(address))["code"], trip, HOME)
        self.assertEqual(e.exception.reason, "ahead")


class Elsewhere(Real):
    def test_a_name_that_leads_back_here_is_refused(self):
        mine = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))
        v6 = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 443, 0, 0))
        away = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.7", 443))
        for found, here in (([away], False), ([mine], True), ([away, mine], True), ([v6], True)):
            with self.subTest(len(found)), mock.patch.object(oidc_client.socket, "getaddrinfo", return_value=found):
                self.assertEqual(self.leads(), here)

    def leads(self) -> bool:
        with mock.patch.object(oidc_client, "leads_here", self.unpatched):
            return oidc_client.leads_here(ELSEWHERE)

    @classmethod
    def setUpClass(cls):
        cls.unpatched = staticmethod(oidc_client.leads_here)
        super().setUpClass()

    def test_nothing_is_sent_there(self):
        self.there.asked.clear()
        for says in (lambda _: True, mock.Mock(side_effect=OSError)):
            with mock.patch.object(oidc_client, "leads_here", says), self.assertRaises(oidc_client.NotReachable):
                people(self.project, HOME).client.begin(HOME)
        self.assertEqual(self.there.asked, [])


class Start(Real):
    """What is missing is said, and nothing falls back."""

    def test_each_missing_thing_is_named(self):
        self.assertEqual(set_up.lacks(self.project), [f"{set_up.KEY}: is missing or empty in .env. It is the secret that the sign-in service gives this app. Type it there yourself"])
        secret = self.project.root / ".env"
        self.addCleanup(secret.unlink, missing_ok=True)
        secret.write_text(f"OTHER=x\n{set_up.KEY}='{SECRET}'\n", encoding="utf-8")
        self.assertEqual((set_up.lacks(self.project), set_up.secret_of(self.project)), ([], SECRET))
        with changed(self.project.settings, self.project.settings.read_text(encoding="utf-8")):
            for key in ("sign_in.issuer", "sign_in.client_id"):
                put(self.project, key, None)
            said = " ".join(set_up.lacks(self.project))
        self.assertIn("sign_in.issuer", said)
        self.assertIn("sign_in.client_id", said)
        with mock.patch.object(runtime, "offline", return_value=True):
            self.assertEqual((set_up.secret_of(self.project), set_up.lacks(self.project)), ("", [set_up.OFFLINE]))

    def test_with_something_missing_only_that_page_is_served(self):
        with serving(self.project, pages=PAGES, lacking=["sign_in.issuer: is empty"]) as app:
            self.assertEqual(app.json("/api/session")["lacking"], ["sign_in.issuer: is empty"])
            self.assertEqual(app.ask("/")[0], 200)
            for path in ("/api/lineage/models", "/api/lineage/decisions", "/auth/callback"):
                self.assertIn(app.ask(path)[0], (404, 503), path)
            for path in (guard.SIGN_IN, guard.SIGN):
                self.assertNotEqual(app.post(path, {})[0], 200, path)
            self.assertFalse(app.session.signs_here())

    def start(self) -> tuple[mock.Mock, str]:
        out = io.StringIO()
        with mock.patch.object(service, "serve") as serve, contextlib.redirect_stdout(out):
            service.serve_this(self.project, PAGES)
        return serve, out.getvalue()

    def test_the_three_ways_it_starts(self):
        serve, said = self.start()                               # no secret
        self.assertTrue(serve.call_args.kwargs["lacking"])
        self.assertNotIn("sign_in", serve.call_args.kwargs)
        self.assertIn("isn't set up yet", said)
        with mock.patch.object(set_up, "read_secret", return_value=SECRET):
            serve, said = self.start()
            self.assertIn("the real ledger, for good", said)
            self.assertTrue(serve.call_args.kwargs["sign_in"].client.provider.away)
            self.assertNotIn(SECRET, said)
            with changed(self.project.settings, self.project.settings.read_text(encoding="utf-8")):
                put(self.project, "adapters.web_identity", "none")
                serve, said = self.start()
        self.assertEqual((serve.call_args.kwargs, "only read" in said, "so nobody signs in" in said), ({}, True, True))

    def test_the_service_is_down(self):
        with served(self.project, pages=PAGES) as app:
            cookie = {"Cookie": f"{sign_in.REAL_SESSION}={self.enter(app.session.sign_in)}"}
            with mock.patch.object(self.there, "configuration", {}):
                self.assertEqual(app.ask("/api/lineage/models", headers=cookie)[0], 200)
                self.assertEqual(app.post(guard.SIGN_IN, {"to": "#/"})[0], 503)
                self.assertEqual(app.post(guard.SIGN_OUT, {}, cookie)[0], 200)
            self.assertEqual(app.ask("/api/lineage/models", headers=cookie)[0], 401)


class Apart(Real):
    """A practice copy and the real project."""

    def test_ports_and_cookies(self):
        self.assertNotEqual(guard.PORT, guard.REAL_PORT)
        practice_names, real_names = sign_in.cookies(True), sign_in.cookies(False)
        self.assertFalse(set(practice_names) & set(real_names))
        with served(self.project, pages=PAGES) as app:
            sid = self.enter(app.session.sign_in)
            for name, status in ((practice_names.session, 401), (real_names.session, 200)):
                self.assertEqual(app.ask("/api/lineage/models", headers={"Cookie": f"{name}={sid}"})[0], status)

    def test_neither_passes_for_the_other(self):
        with self.as_owner():
            self.assertFalse(sessions.Session(self.project, "a banner", self.app)._where_it_says())
            self.assertTrue(sessions.Session(self.project, "", self.app)._where_it_says())
            self.assertFalse(sessions.Session(self.project, "")._where_it_says())
            self.assertFalse(sessions.Session(self.project, "", self.app, ["something"])._where_it_says())

    def test_the_first_sign_in_asks_how_old_it_is(self):
        """Some services say when somebody signed in only when they are asked by age."""
        hours = load_setting(self.project, "sign_in.session.hours")
        for ask, age in (("max_age", str(hours * 3600)), ("both", str(hours * 3600)), ("prompt_login", None)):
            client = oidc_client.Client(dataclasses.replace(self.app.client.provider, ask=ask))
            asked = dict(parse_qsl(urlsplit(client.begin(HOME)[0]).query))
            self.assertEqual((asked.get("max_age"), "prompt" in asked), (age, False))


if __name__ == "__main__":
    unittest.main()
