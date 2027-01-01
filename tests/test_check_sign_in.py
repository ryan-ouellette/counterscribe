"""The two commands a person runs before people sign in to the real project (platform plan, commit 7): check_sign_in.py and link_sign_in.py. Here they run in a temporary
project, against the made-up service (fake_oidc.py). SAID: a folder for what the check prints, set by whoever wants it, and otherwise nothing is kept."""

from __future__ import annotations

import contextlib
import io
import socket
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from tests.fake_oidc import KEY, OTHER_KEY, PEOPLE, SECRET, oidc_client, published
from tests.real_project import people, real_project

import check_sign_in  # noqa: E402  (scripts)
import link_sign_in  # noqa: E402
import desk as desks  # noqa: E402  (scripts/web_app)
import guard  # noqa: E402
import set_up  # noqa: E402
import sign_in  # noqa: E402

from countersign_core import audit_trail, lineage_decision as ld, proofs, sign_in_check, web_identity
from tests.fake_decisions import put
from tests.web_server import changed

SAID: Path | None = None
DECISION = {"action": "sign", "item": "lineagegap:made-up", "fingerprint": "sha256:" + "a" * 64, "reason": "", "signer": "contoso-owner", "signer_role": "Business Owner",
            "expires_on": ""}


class AtTheDesk:
    """The person in the browser, without one."""

    def __init__(self, there, who: str = "owner"):
        self.there, self.who, self.home, self.callback, self.asked = there, who, "http://127.0.0.1:1", "http://127.0.0.1:1" + guard.BACK, []

    def wait_for(self, _title, address, _trip):
        self.asked.append(address)
        return self.there.visit(address, self.who)

    def done(self, _words):
        pass

    @contextlib.contextmanager
    def open(self):
        yield self


class Commands(unittest.TestCase):
    linked = True

    @classmethod
    def setUpClass(cls):
        cls.project, cls.there = cls.enterClassContext(real_project(link=cls.linked))
        cls.ledger = cls.project.root / "governance/signoffs.jsonl"

    def setUp(self):
        self.addCleanup(self.as_before)
        self.said = []

    def as_before(self) -> None:
        self.there.claims, self.there.ignores, self.there.keys = (lambda c: c), False, [published(KEY, "k1", "RS256")]
        self.there.token = self.there.signed
        self.there.people.update(PEOPLE)

    def client(self):
        return oidc_client.Client(set_up.provider(self.project, SECRET, away=True))

    def files(self) -> dict[str, bytes]:
        return {str(p): p.read_bytes() for p in (self.project.root / "governance").rglob("*") if p.is_file()}


class Check(Commands):
    def check(self, keep: str = "") -> tuple[bool, str]:
        self.said = []
        before = self.files()
        good = check_sign_in.check(self.project, self.client(), self.said.append, AtTheDesk(self.there).open)
        self.assertEqual(self.files(), before)                             # it writes nothing at all
        text = "\n".join(self.said)
        for hidden in ("made-up-1", "Contoso Owner", "cs-owners", "made-up-code", "made-up-access-token", *self.there.tokens):
            self.assertNotIn(hidden, text)
        if SAID and keep:
            (SAID / f"{keep}.txt").write_text(text + "\n", encoding="utf-8")
        return good, text

    def app_signs(self) -> bool:
        """Whether the app itself, asked in the same way, would accept a sign-in and then a proof."""
        app = people(self.project, "http://127.0.0.1:1", say=lambda _: None)
        self.addCleanup(app.trail.close)
        address, trip = app.start("#/")
        sid = app.come_back(self.there.visit(address), trip).sid
        if not sid or not app.can_prove(sid):
            return False
        address, trip, which = app.prove(sid, sign_in.Waiting("check", DECISION, {"kind": ld.LOAD}, "#/table/ab12", 600))
        app.come_back(self.there.visit(address), trip)
        found = app.waiting(sid, which)
        return found is not None and found.state == sign_in.PROVED

    def test_all_is_well(self):
        good, text = self.check("1-all-is-well")
        self.assertTrue(good, text)
        self.assertIn("Every row holds", text)
        self.assertNotIn("What to change", text)
        self.assertIn("aud, auth_time, azp, exp, iat, iss, nonce, roles, sub", text)

    def test_what_is_wrong_is_said_and_the_app_agrees(self):
        now = lambda: int(time.time())  # noqa: E731
        broken = {"2-auth_time-is-missing": (lambda c: {k: v for k, v in c.items() if k != "auth_time"}, "sign_in.fresh.ask is"),
                  "3-the-token-comes-early": (lambda c: {**c, "iat": c["auth_time"] - 40}, "early_token_seconds to 70"),
                  "far too early": (lambda c: {**c, "iat": c["auth_time"] - 700, "exp": c["auth_time"] + 300}, "can't be used"),
                  "ahead": (lambda c: {**c, "auth_time": now() + 300, "iat": now() + 20}, "this computer's clock"),
                  "a name": (lambda c: {**c, "https://contoso.example/email": "x"}, "Have the service stop sending that"),
                  "no role": (lambda c: {k: v for k, v in c.items() if k != "roles"}, "sign_in.roles_claim, letter for letter"),
                  "an unknown role": (lambda c: {**c, "roles": ["Somebody"]}, "sign_in.roles, letter for letter"),
                  "only looks": (lambda c: {**c, "roles": ["cs-viewers"]}, "one that signs")}
        for name, (claims, words) in broken.items():
            with self.subTest(name):
                self.there.claims = claims
                good, text = self.check(name if name[0].isdigit() else "")
                self.assertFalse(good, text)
                self.assertIn(words, text)
                self.assertFalse(self.app_signs())
        self.there.claims = lambda c: c
        self.assertTrue(self.app_signs())

    def test_the_suggested_allowance_is_enough(self):
        self.there.claims = lambda c: {**c, "iat": c["auth_time"] - 40}
        with changed(self.project.settings, self.project.settings.read_text(encoding="utf-8")):
            put(self.project, "sign_in.fresh.early_token_seconds", 70)
            good, text = self.check()
            self.assertTrue(good, text)
            self.assertTrue(self.app_signs())

    def test_an_old_sign_in_and_a_token_nobody_can_trust(self):
        self.there.ignores = True
        self.assertIn("it is the first sign-in again", self.check()[1])
        self.assertFalse(self.app_signs())
        self.there.ignores = False
        self.there.token = lambda c: self.there.signed(c, OTHER_KEY)
        good, text = self.check()
        self.assertFalse(good)
        self.assertIn("Nothing else can be said until this holds", text)

    def test_the_keys(self):
        row = lambda *sets: sign_in_check._key_row(sign_in_check.Keys(*map(frozenset, sets)))  # noqa: E731
        holds, unknown = sign_in_check.HOLDS, sign_in_check.UNKNOWN
        for found, how in ((row("ab", "", ""), holds), (row("ab", "a", ""), holds), (row("b", "a", "a"), holds), (row("b", "a", ""), unknown), (sign_in_check._key_row(None), unknown)):
            self.assertEqual(found.how, how)
        found = check_sign_in.keys(self.project, self.client())
        self.assertEqual(found.published, {proofs.key_print(self.there.keys[0])})

    def test_a_proof_from_the_check_never_fits_a_decision(self):
        number = proofs.nonce({k: "check_sign_in" for k in proofs.SAID}, "x")
        self.assertNotEqual(number, proofs.nonce(DECISION, "x"))
        self.assertNotIn("check_sign_in", ("sign", "revoke"))

    def test_only_a_person_and_only_when_it_is_set_up(self):
        for stdin, words in ((mock.Mock(isatty=lambda: False), "needs a person"), (mock.Mock(isatty=lambda: True), set_up.KEY)):
            out = io.StringIO()
            with mock.patch("sys.stdin", stdin), contextlib.redirect_stdout(out), mock.patch.object(check_sign_in, "Client") as client:
                self.assertEqual((check_sign_in.main([], self.project), link_sign_in.main(["contoso-owner"], self.project)), (1, 1))
            client.assert_not_called()
            self.assertIn(words, out.getvalue())


class TheDesk(Commands):
    def test_there_and_back_over_the_real_page(self):
        client, given = self.client(), []
        with mock.patch.object(desks.time, "sleep"), self.on_a_free_port() as desk:
            address, trip = client.begin(desk.callback)
            waiting = threading.Thread(target=lambda: given.extend(desk.wait_for("Made up", address, trip, 30)), daemon=True)
            waiting.start()
            page = urllib.request.urlopen(desk.home, timeout=10)
            cookie = page.headers["Set-Cookie"].partition(";")[0]
            self.assertIn("HttpOnly", page.headers["Set-Cookie"])
            self.assertIn("Go to the sign-in page", page.read().decode())
            for own, state in (("", trip.state), (cookie, "another")):     # another browser, and an answer that wasn't asked for
                self.come(desk, own, state)
                self.assertEqual(given, [])
            self.come(desk, cookie, trip.state)
            waiting.join(10)
            self.assertEqual(dict(given), {"code": "x", "state": trip.state})
            with self.assertRaises(desks.NobodyCame):
                desk.wait_for("Made up", address, trip, 0)

    def come(self, desk, cookie: str, state: str) -> None:
        urllib.request.urlopen(urllib.request.Request(f"{desk.callback}?code=x&state={state}", headers={"Cookie": cookie}), timeout=10).read()

    @contextlib.contextmanager
    def on_a_free_port(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]
        with desks.opened(port) as desk:
            with self.assertRaises(desks.Taken), desks.opened(port):       # and a second one says so
                pass
            yield desk


class Link(Commands):
    linked = False

    def link(self, signer: str = "contoso-owner", typed: str = "contoso-owner", who: str = "owner") -> tuple[bool, str]:
        self.said = []
        done = link_sign_in.link(self.project, self.client(), signer, self.said.append, lambda _: typed, AtTheDesk(self.there, who).open)
        return done, "\n".join(self.said)

    def known(self, who: str = "owner") -> str | None:
        return web_identity.find(self.project, self.there.issuer, PEOPLE[who].subject)

    def test_both_sides_and_then_the_link(self):
        done, text = self.link(typed="")
        self.assertEqual((done, self.known()), (False, None))
        for words in ("name there    Contoso Owner", self.there.issuer, "made-up-1", "signer ID     contoso-owner", "0 entries"):
            self.assertIn(words, text)
        self.assertIn("isn't in", self.link("somebody-else", "somebody-else")[1])
        self.assertIn("no role that signs", self.link(who="viewer")[1])
        self.assertEqual((self.known(), self.known("viewer")), (None, None))
        self.assertTrue(self.link()[0])
        self.assertEqual(self.known(), "contoso-owner")
        self.assertIn("person_linked", (self.project.root / audit_trail.FILE).read_text(encoding="utf-8"))
        self.assertIn("nothing to do", self.link()[1])
        self.assertNotIn("Contoso", (self.project.root / web_identity.PEOPLE).read_text(encoding="utf-8"))
        self.assertEqual(self.ledger.read_bytes(), b"")                    # nothing was signed

    def test_a_random_id_from_before_is_replaced_only_when_it_never_signed(self):
        for who in ("analyst", "product"):
            app = people(self.project, "http://127.0.0.1:1")
            self.addCleanup(app.trail.close)
            address, trip = app.start("#/")
            app.who(app.come_back(self.there.visit(address, who), trip).sid)
        random, other = self.known("analyst"), self.known("product")
        self.assertRegex(random, r"^p-[0-9a-f]{8}$")
        with mock.patch.object(link_sign_in.sign_in_link, "_entries", side_effect=lambda _p, signer: int(signer == random)):
            self.assertIn("can't change any more", self.link("contoso-analyst", "contoso-analyst", "analyst")[1])
        self.assertTrue(self.link("contoso-analyst", "contoso-analyst", "analyst")[0])
        self.assertEqual((self.known("analyst"), self.known("product")), ("contoso-analyst", other))


if __name__ == "__main__":
    unittest.main()
