"""Proving who you are at each signature (platform plan, commit 2): every check of a proof failing alone, what is saved and in which order, what verify
finds later, and the whole way over the service's own addresses. The people and the sign-in service are made up (tests/fake_oidc.py)."""

from __future__ import annotations

import argparse
import base64
import contextlib
import dataclasses
import datetime as dt
import hashlib
import io
import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

from tests import fake_decisions as fd, test_sign_in as ts
from tests.fake_ai import with_drafts
from tests.fake_oidc import OTHER_KEY, PEOPLE, SECRET, FakeOidc, Someone, published
from tests.support import ROOT
from tests.test_practice import not_a_test_run

import guard  # noqa: E402  (scripts/web_app)
import sign_in  # noqa: E402
import sign  # noqa: E402  (scripts)
from session import CANT_SIGN  # noqa: E402

from countersign_core import identity, kept, ledger, ledger_store, lineage_decision as ld, lineage_review, lineage_signing as ls, practice, proofs, signing, snapshots, web_identity
from countersign_core.project import Project

SAID = {"action": "sign", "item": "lineagegap:made-up", "fingerprint": "sha256:" + "a" * 64, "reason": "", "signer": "contoso-owner",
        "signer_role": "Business Owner", "expires_on": ""}
PERSONAL = {"name": "Contoso Owner", "email": "owner@contoso.example", "preferred_username": "owner", "upn": "owner@contoso.example",
            "https://contoso.example/claims/emailaddress": "x", "note": "owner@contoso.example", "more": {"given_name": "Contoso"}, "list": [{"family_name": "x"}]}


class Proving(ts.People):
    """From one page to the sign-in page and back, without a browser and without a ledger. Each test breaks one thing only."""

    def setUp(self):
        super().setUp()
        self.wall = 0.0
        self.app = self.there.sign_in(self.copy, "http://127.0.0.1:1", say=self.said.append, clock=lambda: self.now, wall=lambda: time.time() + self.wall)
        self.sid = self.enter()

    def enter(self, who: str = "owner") -> str:
        address, trip = self.app.start("#/", "")
        return self.app.come_back(self.there.visit(address, who), trip).sid

    def leave(self, sid: str = "", token: str = "check", place: str = "#/table/ab12", **said) -> tuple[str, str, str]:
        kept = {"kind": ld.LOAD, "words": "What was typed"}
        return self.app.prove(sid or self.sid, sign_in.Waiting(token, {**SAID, **said}, kept, place, 600))

    def prove(self, who: str = "owner", **more) -> str:
        """How it went."""
        address, trip, which = self.leave(**more)
        self.back = self.app.come_back(self.there.visit(address, who), trip)
        return self.app.waiting(self.sid, which).state

    def refused(self, state: str, who: str = "owner") -> None:
        self.assertEqual(self.prove(who), state)
        self.assertEqual(self.app.take_proof(self.sid, "check"), (None, sign_in.AWAY))
        self.assertFalse((self.project.root / proofs.FOLDER).exists())

    def claims(self, change) -> None:
        self.there.claims = change

    # ---- when everything holds

    def test_a_proof_works_once_and_for_its_own_check(self):
        self.assertEqual(self.prove(), sign_in.PROVED)
        self.assertRegex(self.back.to, r"^#/back/[0-9a-f]{16}/table/ab12$")
        self.assertEqual(self.back.sid, "")                                # the way back signs nobody in and nothing
        self.assertEqual(self.app.take_proof(self.sid, "another check"), (None, sign_in.AWAY))
        proof, why = self.app.take_proof(self.sid, "check")
        self.assertEqual((proof.claims()["nonce"], why), (proofs.nonce(SAID, proof.part), ""))
        self.assertEqual(self.app.take_proof(self.sid, "check"), (None, sign_in.AWAY))

    def test_what_the_sign_in_page_is_asked(self):
        for ask, wanted in (("max_age", {"max_age": "0"}), ("prompt_login", {"prompt": "login"}), ("both", {"max_age": "0", "prompt": "login"})):
            with self.subTest(ask), self.provider(ask=ask):
                address, _, _ = self.leave()
                asked = dict(parse_qsl(urlsplit(address).query))
                self.assertEqual({k: v for k, v in asked.items() if k in ("max_age", "prompt")}, wanted)
                self.assertEqual(asked["scope"], "openid")                 # never the name
                self.assertNotIn("made-up", address.replace(self.there.issuer, ""))                      # nor the decision, nor what was typed
                self.assertNotIn("typed", address)

    @contextlib.contextmanager
    def provider(self, **changes):
        before = self.app.client.provider
        self.app.client.provider = dataclasses.replace(before, **changes)
        try:
            yield
        finally:
            self.app.client.provider = before

    # ---- the token's own checks, asked again for a proof

    def test_another_key(self):
        self.there.token = lambda c: self.there.signed(c, OTHER_KEY)
        self.refused("refused")

    def test_another_issuer(self):
        self.claims(lambda c: {**c, "iss": "https://somebody.example"})
        self.refused("refused")

    def test_another_app(self):
        self.claims(lambda c: {**c, "aud": "another-app", "azp": "another-app"})
        self.refused("refused")

    def test_a_token_that_ran_out(self):
        self.claims(lambda c: {**c, "exp": int(time.time()) - 60})
        self.refused("refused")

    def test_a_token_for_another_decision(self):
        other = proofs.nonce({**SAID, "item": "lineagegap:another"}, "x")
        self.claims(lambda c: {**c, "nonce": other})
        self.refused("refused")

    # ---- when they signed in

    def test_no_time(self):
        self.claims(lambda c: {k: v for k, v in c.items() if k != "auth_time"})
        self.refused("no time")

    def test_a_service_that_ignores_what_we_ask(self):
        """The first sign-in was seconds ago, so within the 30 seconds that clocks may differ. It still isn't a new one."""
        self.there.ignores = True
        self.refused("old sign-in")

    def test_a_sign_in_that_another_window_already_used(self):
        self.enter()
        self.there.ignores = True
        self.refused("old sign-in")

    def test_a_sign_in_that_a_refused_proof_already_used(self):
        self.claims(lambda c: {**c, "email": "owner@contoso.example"})
        self.assertEqual(self.prove(), "personal")
        self.claims(lambda c: c)
        self.there.ignores = True
        self.refused("old sign-in")

    def test_a_sign_in_from_before_we_sent_them(self):
        """Later than any we knew of, and still from before: they signed in somewhere else in between."""
        self.wall = 120
        self.refused("old sign-in")

    def test_a_sign_in_not_later_than_their_last_signature(self):
        with mock.patch.object(proofs, "last", return_value=proofs.moment(int(time.time()) + 20)):
            self.refused("old sign-in")

    def test_a_sign_in_after_the_token_was_made(self):
        """One second is enough: both times come from the service's own clock."""
        self.claims(lambda c: {**c, "iat": c["auth_time"] - 1})
        self.refused("refused")
        self.assertIn("signed in after it was made", " ".join(self.said))
        self.claims(lambda c: {**c, "iat": c["auth_time"]})
        self.assertEqual(self.prove(), sign_in.PROVED)

    def test_a_time_that_is_still_to_come(self):
        self.claims(lambda c: {**c, "auth_time": int(time.time()) + 300, "iat": int(time.time()) + 300, "exp": int(time.time()) + 600})
        self.refused("refused")

    def test_a_first_sign_in_without_a_time_can_look_and_never_sign(self):
        self.assertTrue(self.app.can_prove(self.sid))
        self.claims(lambda c: {k: v for k, v in c.items() if k != "auth_time"})
        self.assertFalse(self.app.can_prove(self.enter()))

    # ---- who, and as what

    def test_a_different_person(self):
        self.refused("different person", "analyst")
        self.assertNotIn("Analyst", " ".join(self.said))
        self.assertEqual(self.app.who(self.sid)[0].name, "Contoso Owner")

    def test_a_role_that_was_taken_away_on_the_way(self):
        self.there.people["owner"] = dataclasses.replace(PEOPLE["owner"], roles=("cs-viewers",))
        self.refused("role gone")
        self.assertEqual(self.app.who(self.sid)[0].roles, ("Viewer",))     # and from now on they only look

    def test_the_other_role_doesn_t_do(self):
        self.there.people["owner"] = dataclasses.replace(PEOPLE["owner"], roles=("cs-product",))
        self.refused("role gone")

    def test_a_name_or_an_address_in_it(self):
        for name, value in PERSONAL.items():
            with self.subTest(name):
                self.claims(lambda c, name=name, value=value: {**c, name: value})
                with mock.patch.object(kept, "write_through", side_effect=AssertionError("written")):
                    self.refused("personal")
        said = " ".join(self.said)
        self.assertIn("preferred_username", said)
        self.assertNotRegex(said, "owner@|Contoso")

    def test_a_weaker_sign_in_than_asked_for(self):
        with self.provider(context="c1"):
            self.refused("weaker")
            asked = dict(parse_qsl(urlsplit(self.leave()[0]).query))
            self.assertEqual((asked["acr_values"], json.loads(asked["claims"])), ("c1", {"id_token": {"acrs": {"essential": True, "value": "c1"}}}))
            for has in ({"acr": "c1"}, {"acrs": ["c1", "c2"]}):
                self.claims(lambda c, has=has: {**c, **has})
                self.assertEqual(self.prove(), sign_in.PROVED)

    # ---- the way there and back

    def test_cancelled_and_not_reachable(self):
        for error, state in (("access_denied", "cancelled"), ("server_error", "unreachable"), ("made_up", "refused")):
            with self.subTest(error):
                address, trip, which = self.leave()
                asked = dict(self.there.visit(address))
                self.app.come_back([("error", error), ("state", asked["state"])], trip)
                self.assertEqual((self.app.waiting(self.sid, which).state, self.app.waiting(self.sid, which).kept["words"]), (state, "What was typed"))
        address, trip, which = self.leave()
        given = self.there.visit(address)
        self.there.stop()
        self.app.come_back(given, trip)
        self.assertEqual(self.app.waiting(self.sid, which).state, "unreachable")

    def test_half_way_it_is_only_away(self):
        _, _, which = self.leave()
        self.assertEqual(self.app.waiting(self.sid, which).state, sign_in.AWAY)
        self.assertEqual(self.app.take_proof(self.sid, "check"), (None, sign_in.AWAY))

    def test_a_second_window_takes_the_place_of_the_first(self):
        first, trip, one = self.leave(token="first")
        second, other, two = self.leave(token="second")
        back = self.app.come_back(self.there.visit(first), other)          # with the newer one's cookie, because a browser has one for both
        self.assertEqual(back.to, f"#/back/{one}/table/ab12")
        self.assertTrue(self.app.still_away(other))                        # so it keeps that cookie
        self.assertFalse(self.app.still_away(trip))
        self.assertEqual(self.app.waiting(self.sid, one).state, "replaced")
        self.app.come_back(self.there.visit(second), other)
        self.assertEqual(self.app.waiting(self.sid, two).state, sign_in.PROVED)
        self.assertIsNone(self.app.take_proof(self.sid, "first")[0])
        self.assertIsNotNone(self.app.take_proof(self.sid, "second")[0])

    def test_a_state_that_is_wrong_proves_nothing(self):
        address, trip, which = self.leave()
        self.app.come_back([("code", dict(self.there.visit(address))["code"]), ("state", "another")], trip)
        self.assertEqual(self.app.waiting(self.sid, which).state, sign_in.AWAY)

    def test_ten_minutes_with_the_sign_in_page_included(self):
        address, trip, which = self.leave()
        given = self.there.visit(address)
        self.now += 601
        self.app.come_back(given, trip)
        found = self.app.waiting(self.sid, which)
        self.assertEqual((found.state, found.kept["words"]), ("too long", "What was typed"))

    def test_a_proof_is_good_for_a_minute(self):
        self.assertEqual(self.prove(), sign_in.PROVED)
        self.now += sign_in.PROOF_SECONDS + 1
        self.assertEqual(self.app.take_proof(self.sid, "check"), (None, "late"))

    def test_the_minute_never_makes_the_check_last_longer(self):
        address, trip, which = self.leave()
        self.now += 590
        self.app.come_back(self.there.visit(address), trip)
        self.assertEqual(self.app.waiting(self.sid, which).state, sign_in.PROVED)
        self.now += 11
        self.assertEqual(self.app.take_proof(self.sid, "check"), (None, "late"))

    def test_another_session_sees_and_gets_nothing(self):
        address, trip, which = self.leave()
        self.app.come_back(self.there.visit(address), trip)
        for other in ("", "made-up", self.enter("analyst"), self.enter()):
            self.assertIsNone(self.app.waiting(other, which))
            self.assertEqual(self.app.take_proof(other, "check"), (None, sign_in.AWAY))

    def test_signing_out_ends_what_waits(self):
        address, trip, which = self.leave()
        given = self.there.visit(address)
        self.app.end(self.sid)
        self.assertEqual(self.app.come_back(given, trip).sid, "")
        self.assertIsNone(self.app.waiting(self.sid, which))

    def test_nothing_secret_is_in_what_python_would_print(self):
        self.prove()
        printed = repr(list(self.app._waiting.values()))
        for value in (*self.there.tokens, self.sid, "What was typed", "contoso-owner"):
            self.assertNotIn(value, printed)


class Stopped(BaseException):
    """The program ends here, as if somebody pulled the plug: nothing may catch it."""


class Saving(unittest.TestCase):
    """What a proof lets the core write, in a practice copy with an empty ledger, and what is found of it later."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.there = cls.enterClassContext(FakeOidc())
        cls.copy = cls.enterClassContext(with_drafts(Project(ROOT)))
        cls.project = cls.copy.project
        cls.app = cls.there.sign_in(cls.copy, "http://127.0.0.1:1", say=lambda _: None)
        for who in ("owner", "analyst", "both"):                           # so the list of people knows them
            address, trip = cls.app.start("#/", "")
            cls.app.come_back(cls.there.visit(address, who), trip)
        cls.ledger = cls.project.root / "governance/signoffs.jsonl"
        cls.before = b""

    def setUp(self):
        self.start_again()

    def start_again(self) -> None:
        self.ledger.write_bytes(self.before)
        shutil.rmtree(self.project.root / proofs.FOLDER, ignore_errors=True)

    def person(self, who: str = "owner"):
        p = PEOPLE[who]
        signer = web_identity.find(self.project, self.there.issuer, p.subject)
        return web_identity.during(web_identity.Person(self.there.issuer, p.subject, p.name, tuple(self.there_roles[r] for r in p.roles), signer, given=p.roles))

    there_roles = {"cs-owners": "Business Owner", "cs-analysts": "Business Analyst"}

    def check(self, name: str = "door-counts", role: str = "", who: str = "owner") -> lineage_review.Checked:
        with self.person(who):
            found = lineage_review.check(self.project, fd.wish(name) if isinstance(name, str) else name, role)
        self.assertEqual(found.problems, [])
        return found

    def proof(self, seen, who: str = "owner", claims=None, stands_for=None) -> proofs.Proof:
        said = self.there.claims_of(who, proofs.nonce(stands_for or seen.stands_for, "made-up-part"), "openid")
        return proofs.Proof(self.there.signed({**said, **(claims or {})}), self.there.keys[0], "made-up-part")

    def write(self, seen, proof, who: str = "owner") -> dict:
        with self.person(who):
            return (lineage_review.withdraw if seen.withdraws else lineage_review.sign)(self.project, seen, proof)

    def sign(self, name: str = "door-counts") -> dict:
        seen = self.check(name)
        return self.write(seen, self.proof(seen))

    def nothing_was_written(self) -> None:
        self.assertEqual(self.ledger.read_bytes(), self.before)

    def file_of(self, entry: dict) -> Path:
        return self.project.root / proofs.FOLDER / f"{entry['proof'].removeprefix('sha256:')}.json"

    def verify(self, *more: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch("sys.argv", ["sign.py", "verify", "--in", str(self.project.root), *more]), \
                self.assertRaises(SystemExit) as ended:
            sign.main()
        return ended.exception.code or 0, out.getvalue()

    # ---- what is written

    def test_an_entry_and_its_proof(self):
        for name in ("door-counts", "price-list", "scorecard"):
            entry = self.sign(name)
            with self.subTest(name):
                self.assertEqual((entry["schema"], entry["identity"], entry["signer"], entry["signer_role"]), (4, "sso", "contoso-owner", "Business Owner"))
                self.assertRegex(entry["proved_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
                stored = json.loads(self.file_of(entry).read_text())
                self.assertEqual(set(stored), {"token", "key", "part", "subject_claim"})
                self.assertEqual(set(stored["key"]), {"kty", "n", "e"})
                self.assertEqual(proofs.personal(stored["token"]), [])
                self.assertEqual("sha256:" + hashlib.sha256(self.file_of(entry).read_bytes()).hexdigest(), entry["proof"])
                self.assertEqual(proofs.why_not(self.project, entry), "")
        self.assertNotRegex(self.ledger.read_text(encoding="utf-8"), r"Contoso Owner|@")
        with mock.patch("socket.socket", side_effect=AssertionError("a network")):
            code, said = self.verify()
        self.assertEqual(code, 0, said)
        self.assertEqual(signing.verify(self.project).proofs.checked, 3)

    def test_a_withdrawal_has_its_own_proof(self):
        first = self.sign()
        with self.person():
            seen = lineage_review.check(self.project, ls.Withdrawal(first["item"], "The team counts them by itself now"))
        self.assertEqual(seen.problems, [])
        with self.assertRaises(lineage_review.NotWritten):                 # the one it was signed with never does
            self.write(seen, proofs._read(self.file_of(first).read_bytes()))
        entry = self.write(seen, self.proof(seen))
        self.assertEqual((entry["action"], entry["schema"]), ("revoke", 4))
        self.assertNotEqual(entry["proof"], first["proof"])
        self.assertEqual(self.verify()[0], 0)

    def test_the_role_that_was_chosen_is_the_one_that_is_kept(self):
        """And nobody chooses for them."""
        staff = fd.wish("door-counts")
        with self.person("both"):
            found = lineage_review.check(self.project, staff)
        self.assertIn(("role", identity.CHOOSE_ROLE), [tuple(p) for p in found.problems])

    # ---- what is refused, each for one reason

    def refuses(self, seen, proof, who: str = "owner") -> None:
        with self.assertRaises((lineage_review.NotWritten, lineage_review.Changed, ledger.LedgerError, identity.IdentityError)):
            self.write(seen, proof, who)
        self.nothing_was_written()
        self.assertFalse(list((self.project.root / proofs.FOLDER).glob("*")))

    def test_no_proof(self):
        self.refuses(self.check(), None)

    def test_a_proof_made_for_a_different_decision(self):
        self.refuses(self.check(), self.proof(self.check("price-list")))

    def test_a_proof_made_for_another_part_of_the_same_decision(self):
        seen = self.check()
        for change in ({"action": "revoke"}, {"signer_role": "Product Owner"}, {"fingerprint": "sha256:" + "0" * 64}, {"reason": "x"}, {"expires_on": "2030-01-01"}):
            with self.subTest(change):
                self.refuses(seen, self.proof(seen, stands_for={**seen.stands_for, **change}))

    def test_somebody_else_s_proof(self):
        seen = self.check()
        self.refuses(seen, self.proof(seen, "analyst"))

    def test_a_proof_with_a_name_in_it_is_never_on_disk(self):
        seen = self.check()
        for name, value in PERSONAL.items():
            with self.subTest(name), mock.patch.object(kept, "write_through", side_effect=AssertionError("written")):
                self.refuses(seen, self.proof(seen, claims={name: value}))

    def test_a_proof_signed_by_another_key(self):
        seen = self.check()
        good = self.proof(seen)
        self.refuses(seen, dataclasses.replace(good, token=self.there.signed(good.claims(), OTHER_KEY)))

    def test_a_proof_used_twice(self):
        seen = self.check()
        proof = self.proof(seen)
        self.write(seen, proof)
        after = self.ledger.read_bytes()
        with self.assertRaises((lineage_review.NotWritten, lineage_review.Changed)):
            self.write(seen, proof)
        self.assertEqual(self.ledger.read_bytes(), after)
        entry = json.loads(after.splitlines()[-1])
        problems = ledger.entry_problems([(1, entry), (2, entry)])
        self.assertTrue(any("proof" in p for p in problems), problems)

    def test_a_proof_that_isn_t_later_than_the_last_one(self):
        self.sign()
        after, seen = self.ledger.read_bytes(), self.check("price-list")
        last = int(dt.datetime.fromisoformat(proofs.last(self.project, "contoso-owner")).timestamp())
        for at in (last, last - 5):
            with self.assertRaises(lineage_review.NotWritten):
                self.write(seen, self.proof(seen, claims={"auth_time": at}))
        self.assertEqual(self.ledger.read_bytes(), after)

    def test_a_copied_folder_can_t_sign(self):
        """The permission is in this process's memory, for the folder it made."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            shutil.copytree(self.project.root, Path(folder) / "copy")
            other = Project(Path(folder) / "copy")
            with self.person():
                self.assertFalse(ls.signs_on_a_screen(other))
                seen = lineage_review.check(self.project, fd.wish("door-counts"))
                with self.assertRaises(lineage_review.NotHere):
                    lineage_review.sign(other, seen, self.proof(seen))
            self.assertEqual((other.root / "governance/signoffs.jsonl").read_bytes(), self.before)

    # ---- a stop at any point

    def test_a_stop_after_each_step_leaves_no_signature_without_its_proof(self):
        def after(where, name):
            real = getattr(where, name)

            def stop(*args, **more):
                real(*args, **more)
                raise Stopped
            return mock.patch.object(where, name, stop)

        def before(where, name):
            return mock.patch.object(where, name, side_effect=Stopped)
        steps = {"before the proof": (before(kept, "write_through"), 0, 0), "in the middle of the proof": (after(kept, "write_through"), 0, 0),
                 "after the proof": (after(proofs, "save"), 0, 1), "after the definition": (after(snapshots, "write_snapshot"), 0, 1),
                 "before the entry": (before(type(ledger_store.ledger_store(self.project)), "_check"), 0, 1)}
        for step, (stop, entries, saved) in steps.items():
            with self.subTest(step):
                self.start_again()
                seen = self.check()
                with stop, self.assertRaises(Stopped):
                    self.write(seen, self.proof(seen))
                self.assertEqual(len(self.ledger.read_bytes().splitlines()), entries)
                self.assertEqual(len(list((self.project.root / proofs.FOLDER).glob("*.json"))), saved)
                found = signing.verify(self.project).proofs
                self.assertEqual((found.ok, found.needed, found.unused), (True, 0, saved))
                self.assertEqual(self.verify()[0], 0)
                self.sign()                                                # and it can be signed afterwards
                self.assertEqual((self.verify()[0], signing.verify(self.project).proofs.checked), (0, 1))

    def test_a_stop_right_after_the_entry_leaves_all_of_it(self):
        store = type(ledger_store.ledger_store(self.project))
        real, seen = store.append, self.check()

        def stop(*args, **more):
            real(*args, **more)
            raise Stopped
        with mock.patch.object(store, "append", stop), self.assertRaises(Stopped):
            self.write(seen, self.proof(seen))
        self.assertEqual(signing.verify(self.project).proofs.checked, 1)
        self.assertEqual(self.verify()[0], 0)

    # ---- later

    def test_a_missing_proof(self):
        entry = self.sign()
        shutil.rmtree(self.project.root / proofs.FOLDER)
        code, said = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("roof missing", said)
        found = ls.facts(self.project)
        self.assertFalse(next(f for f in found.found if f.item == entry["item"]).counts)
        code, said = self.verify("--proofs-elsewhere")
        self.assertEqual(code, 0, said)
        self.assertIn("1 proof isn't kept in git", said)
        self.assertTrue(next(f for f in ls.facts(self.project, proofs_elsewhere=True).found if f.item == entry["item"]).counts)

    def test_a_proof_that_was_changed(self):
        entry = self.sign()
        path = self.file_of(entry)
        stored = json.loads(path.read_text())
        other = self.there.signed(json.loads(proofs._text(stored["token"])), OTHER_KEY)
        for change in ({"part": "another"}, {"token": other}, {"key": {**stored["key"], "e": "AQAC"}}, {"key": {}}, {"subject_claim": "aud"}, {"more": "x"}):
            with self.subTest(list(change)):
                path.write_text(json.dumps({**stored, **change}))
                self.assertFalse(next(f for f in ls.facts(self.project).found if f.item == entry["item"]).counts)
                for more in ((), ("--proofs-elsewhere",)):                 # that option never excuses a wrong one
                    code, said = self.verify(*more)
                    self.assertEqual(code, 1)
                    self.assertIn("doesn't match", said)

    def test_the_entry_fixes_every_part_of_the_proof(self):
        """Each change alone, in the fixed form and in the right place: only the hash can tell."""
        entry = self.sign()
        path = self.file_of(entry)
        before = proofs._read(path.read_bytes())
        # The same token written another way (its last character has bits that nobody reads), and the same key with a member that isn't kept
        token = before.token[:-1] + chr(ord(before.token[-1]) + 1)
        n = before.key["n"]
        changes = {"token": token, "key": {**before.key, "n": n + "="}, "part": before.part + " ", "subject_claim": "sub "}
        self.assertEqual(set(changes), proofs.KEPT_BEFORE)
        changes["early"] = 60                                              # the allowance: added, and changed
        for name, value in changes.items():
            with self.subTest(name):
                changed = dataclasses.replace(before, **{name: value})
                self.assertNotEqual(changed.hash, entry["proof"])
                self.assertEqual(proofs.problems(self.project, entry, changed), ["it is another proof"])
                path.write_bytes(changed.stored())
                self.assertEqual(proofs.why_not(self.project, entry), "its proof doesn't match: the file was changed")
                self.assertEqual(self.verify()[0], 1)
        for data in (before.stored() + b"\n", before.stored().replace(b'"kty"', b'"extra":"x","kty"')):
            path.write_bytes(data)                                         # and what the four parts don't show
            self.assertEqual(self.verify()[0], 1)
        path.write_bytes(before.stored())
        self.assertEqual(self.verify()[0], 0)

    def test_a_sign_in_behind_two_entries(self):
        """The same key written with a zero in front makes another file with another hash, so the ledger's own rule doesn't see it."""
        entry = self.sign()
        before = proofs._read(self.file_of(entry).read_bytes())
        n = b"\0" + base64.urlsafe_b64decode(before.key["n"] + "==")
        twin = dataclasses.replace(before, key={**before.key, "n": base64.urlsafe_b64encode(n).rstrip(b"=").decode()})
        proofs.save(self.project, twin)
        found = ledger_store.ledger_store(self.project)
        ledger.append(found, [{k: v for k, v in entry.items() if k != "prev"} | {"proof": twin.hash}], found.head(), lambda _: None)
        self.assertEqual(proofs.why_not(self.project, ledger.entries(found)[-1]), "")
        code, said = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("the sign-in of line 1 again", said)

    def test_verify_names_the_keys_and_what_it_didn_t_check(self):
        self.sign()
        self.sign("price-list")
        code, said = self.verify()
        self.assertEqual(code, 0, said)
        mine = proofs.Proof("", self.there.keys[0], "").key_print.removeprefix("sha256:")[:16]
        self.assertIn("Proofs: 2 checked, each against the key that was saved with it", said)
        self.assertIn(f"2 from {self.there.issuer}, key {mine}", said)
        self.assertIn("not checked: whether this key really belongs to the sign-in service", said)
        # Somebody who can write files makes an entry with a token and a key of their own. It holds, and only the list of keys shows it
        seen = self.check("scorecard")
        claims = self.there.claims_of("owner", proofs.nonce(seen.stands_for, "x"), "openid")
        self.write(seen, proofs.Proof(self.there.signed(claims, OTHER_KEY), published(OTHER_KEY, "k1", "RS256"), "x"))
        code, said = self.verify()
        self.assertEqual(code, 0, said)
        self.assertEqual(sorted(signing.verify(self.project).proofs.keys.values()), [1, 2])
        self.assertIn("not checked: whether these keys really belong", said)

    def test_a_kept_proof_from_after_its_token_was_made(self):
        seen = self.check()
        at = int(time.time())
        self.refuses(seen, self.proof(seen, claims={"auth_time": at, "iat": at - 1}))

    def test_a_command_stays_on_schema_3_until_somebody_signed_in(self):
        def by_command(name):
            with mock.patch.object(practice, "has_people", return_value=False):
                entry, = signing.commit(signing.plan_decision(self.project, fd.wish(name), "contoso-owner"))
            return entry
        first = by_command("price-list")
        self.assertEqual((first["schema"], [k for k in ("identity", "proved_at", "proof") if k in first]), (3, []))
        self.sign()
        after = by_command("scorecard")
        self.assertEqual((after["schema"], after["identity"], "proof" in after), (4, "git_signers", False))
        self.assertEqual(self.verify()[0], 0)

    def test_the_real_ledger_still_verifies_and_has_no_schema_4(self):
        lines = ledger_store.ledger_store(Project(ROOT)).read_lines()
        self.assertGreaterEqual(len(lines), 114)
        self.assertEqual({line.entry.get("schema", 1) for line in lines}, {1, 3})


class OverTheService(ts.Asks):
    """The calls a page makes, with sessions, checks and a real ledger."""

    def setUp(self):
        super().setUp()
        self.ledger = self.project.root / "governance/signoffs.jsonl"
        before = self.ledger.read_bytes()
        self.addCleanup(self.ledger.write_bytes, before)
        self.before = before

    def send(self, cookie: str, path: str, body: dict) -> tuple[int, dict]:
        status, headers, said = self.app.ask(path, "POST", self.own(Cookie=cookie), body=json.dumps(body))
        self.trip = headers.get("set-cookie", "").split(";")[0]
        return status, json.loads(said)

    def table(self, cookie: str, name: str) -> tuple[str, dict]:
        model = next(m for m in self.get("/api/lineage/models", cookie)[1]["items"] if m["name"] == "Contoso Stores")
        table = next(r for r in self.get(f"/api/lineage/tables?model={model['id']}", cookie)[1]["items"] if r["table"] == name)
        return table["id"], {a["kind"]: a for a in self.get(f"/api/lineage/tables/{table['id']}", cookie)[1]["actions"]}

    def review(self, cookie: str, kind: str = ld.LOAD, **more) -> dict:
        table, actions = self.table(cookie, "Postcodes" if kind == ld.LOAD else "Staff Uploads")
        form = {"table": table, "kind": kind, "place": actions[kind]["places"][0]["id"], "words": "The stores send these files every week",
                **({"source_kind": "file upload", "team": "Stores team"} if kind == ld.LOAD else {"until": (dt.date.today() + dt.timedelta(20)).isoformat()}), **more}
        status, found = self.send(cookie, "/api/lineage/reviews", form)
        self.assertEqual(status, 200, found)
        return found

    def go(self, cookie: str, confirm: dict, who: str = "owner") -> dict:
        """To the sign-in page and back, and then what waits."""
        status, found = self.send(cookie, guard.PROVE, {"token": confirm["token"], "checked": True, "name": confirm["name"]})
        self.assertEqual((status, found["result"]), (200, "prove"), found)
        given = "&".join(f"{k}={v}" for k, v in self.there.visit(found["to"], who))
        status, headers, page = self.app.ask("/auth/callback?" + given, headers={**self.NAVIGATES, "Cookie": self.trip})
        self.assertEqual(status, 200)
        self.assertNotIn("counterscribe_session=", headers["set-cookie"])
        self.assertIn(f'data-to="#/back/{found["which"]}/table/'.encode(), page)
        self.which = found["which"]
        return self.get(f"/api/lineage/waiting?which={self.which}", cookie)[1]

    def written(self) -> list[dict]:
        return [json.loads(line) for line in self.ledger.read_bytes()[len(self.before):].splitlines()]

    def test_from_a_form_to_the_ledger_and_back_again(self):
        cookie = self.enter()[0]
        confirm = self.review(cookie)["confirm"]
        self.assertTrue(confirm["proves"])
        body = {"token": confirm["token"], "checked": True, "name": confirm["name"]}
        self.assertEqual(self.send(cookie, guard.SIGN, body), (200, {"result": "not proved"}))           # and the check is still good
        found = self.go(cookie, confirm)
        self.assertEqual((found["state"], found["confirm"]["token"], found["kept"]["words"]), ("proved", confirm["token"], "The stores send these files every week"))
        self.assertEqual(self.written(), [])                               # coming back signs nothing
        other = self.enter()[0]
        self.assertEqual(self.send(other, guard.SIGN, body)[1]["result"], "not proved")                  # nor does another window of the same person
        self.assertEqual(self.get(f"/api/lineage/waiting?which={self.which}", other)[0], 404)
        self.assertEqual(self.send(cookie, guard.WITHDRAW, {**body, "name": "x"})[1]["result"], "used")
        self.assertEqual(self.written(), [])
        confirm = self.review(cookie)["confirm"]
        self.go(cookie, confirm)
        status, done = self.send(cookie, guard.SIGN, {**body, "token": confirm["token"]})
        self.assertEqual((status, done["result"]), (200, "signed"))
        entry, = self.written()
        self.assertEqual((entry["schema"], entry["signer"], entry["signer_role"]), (4, "contoso-owner", "Business Owner"))
        self.assertEqual(self.get(f"/api/lineage/waiting?which={self.which}", cookie)[0], 404)            # what was typed isn't kept any longer
        self.assertNotEqual(self.send(cookie, guard.SIGN, {**body, "token": confirm["token"]})[1]["result"], "signed")
        page = self.get(f"/api/lineage/tables/{self.table(cookie, 'Postcodes')[0]}", cookie)[1]
        self.assertIn(done["decision"], [d["id"] for d in page["signed"]])
        self.assertNotIn(confirm["name"].encode(), b"".join(p.read_bytes() for p in (self.project.root / proofs.FOLDER).glob("*")))

    def test_only_the_roles_that_may_are_offered_and_none_is_picked(self):
        self.there.people["analyst"] = dataclasses.replace(PEOPLE["analyst"], roles=("cs-analysts", "cs-product"))
        cookie = self.enter("analyst")[0]
        self.assertEqual(self.get("/api/session", cookie)[1]["signer"], {"name": "Contoso Analyst", "role": "Business Analyst or Product Owner", "problem": ""})
        both = ["Business Analyst", "Product Owner"]
        self.assertEqual([{k: a["roles"] for k, a in self.table(cookie, name)[1].items() if a["ready"]} for name in ("Footfall", "Staff Uploads")],
                         [{ld.LOAD: both, ld.LINK: both}, {ld.EXCEPTION: []}])
        found = self.review(cookie)
        self.assertEqual([p["field"] for p in found["problems"]], ["role"])
        for wrong in ("Business Owner", "Viewer", "made up"):
            self.assertEqual([p["field"] for p in self.review(cookie, role=wrong)["problems"]], ["role"])
        self.assertEqual(self.review(cookie, ld.EXCEPTION)["confirm"]["signer"]["role"], "Product Owner")         # the only one that may
        confirm = self.review(cookie, role="Product Owner")["confirm"]
        self.assertEqual(self.go(cookie, confirm, "analyst")["kept"]["role"], "Product Owner")
        self.assertEqual(self.send(cookie, guard.SIGN, {"token": confirm["token"], "checked": True, "name": confirm["name"]})[1]["result"], "signed")
        entry, = self.written()
        self.assertEqual((entry["signer"], entry["signer_role"]), ("contoso-analyst", "Product Owner"))

    def test_the_wrong_person_gets_nothing_and_what_was_typed_is_still_there(self):
        cookie = self.enter()[0]
        confirm = self.review(cookie)["confirm"]
        found = self.go(cookie, confirm, "analyst")
        self.assertEqual((found["state"], found["kept"]["words"], found["confirm"]["token"]), ("different person", "The stores send these files every week", ""))
        self.assertNotIn("Analyst", json.dumps(found).replace("Business Analyst", ""))
        self.assertEqual(self.send(cookie, guard.SIGN, {"token": confirm["token"], "checked": True, "name": confirm["name"]})[1]["result"], "not proved")
        self.assertEqual(self.written(), [])

    def test_a_role_taken_away_between_the_two_sign_ins(self):
        cookie = self.enter()[0]
        confirm = self.review(cookie)["confirm"]
        self.there.people["owner"] = dataclasses.replace(PEOPLE["owner"], roles=("cs-viewers",))
        self.assertEqual(self.go(cookie, confirm)["state"], "role gone")
        self.assertEqual(self.send(cookie, guard.SIGN, {"token": confirm["token"], "checked": True, "name": confirm["name"]}), (403, {"problem": CANT_SIGN}))
        self.assertEqual(self.written(), [])

    def test_facts_that_changed_before_and_after_the_sign_in_page(self):
        cookie = self.enter()[0]
        for when in ("before", "after"):
            with self.subTest(when):
                self.app.session._forget()
                confirm = self.review(cookie, words=f"The stores send these files every week, {when}")["confirm"]
                body = {"token": confirm["token"], "checked": True, "name": confirm["name"]}
                if when == "after":
                    self.go(cookie, confirm)
                at = self.ledger.read_bytes()
                place = self.app.session._reviews._kept[confirm["token"]].seen.wish.place
                same = ls.Wish(ld.LOAD, place, words=f"Uploaded by hand from the counters, {when}", source_kind="file upload", team="Stores team")
                with mock.patch.object(practice, "has_people", return_value=False):
                    signing.commit(signing.plan_decision(self.project, same, "contoso-owner"))
                asked = len(self.there.asked)
                found = self.send(cookie, guard.SIGN if when == "after" else guard.PROVE, body)[1]
                self.assertEqual((found["result"], self.trip), ("changed", ""))
                self.assertIn("Someone signed this decision in the meantime.", found["changed"])
                self.assertEqual(len(self.there.asked), asked)             # nobody was sent to type a password for it
                self.assertEqual(len(self.ledger.read_bytes().splitlines()), len(at.splitlines()) + 1)
                self.assertFalse(list((self.project.root / proofs.FOLDER).glob("*")))

    def test_somebody_else_s_check(self):
        """A check that one person was shown is worth nothing to another, however they got its number."""
        confirm = self.review(self.enter()[0])["confirm"]
        self.there.people["another"] = Someone("made-up-9", "Contoso Another", ("cs-owners",))
        found = self.send(self.enter("another")[0], guard.PROVE, {"token": confirm["token"], "checked": True, "name": confirm["name"]})
        self.assertEqual(found, (200, {"result": "used"}))

    def test_no_name_token_or_code_is_said_or_logged(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            cookie = self.enter()[0]
            confirm = self.review(cookie)["confirm"]
            found = self.go(cookie, confirm)
            self.there.claims = lambda c: {**c, "email": "owner@contoso.example"}
            personal = self.go(cookie, self.review(cookie)["confirm"])
        self.assertEqual((personal["state"], personal["claims"]), ("personal", ["email"]))
        everything = "\n".join([out.getvalue(), *self.said, json.dumps(found), json.dumps(personal)])
        for value in (*self.there.tokens, "made-up-code", SECRET, cookie.split("=")[1], "owner@contoso.example", "made-up-1"):
            self.assertNotIn(value, everything)
        self.assertNotIn("Contoso Owner", "\n".join([out.getvalue(), *self.said]))


if __name__ == "__main__":
    unittest.main()
