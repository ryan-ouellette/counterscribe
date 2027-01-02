"""Two clocks: nothing is signed before the person proved who they are, by this computer's clock and the sign-in service's (countersign_core/clocks.py). For one
description, a list, a lineage decision and Withdraw, in a file here and in PostgreSQL in test_clocks_database.py. The clock is pretended: no test really waits."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import threading
import unittest
from unittest import mock

from tests.fake_ai import with_drafts
from tests.test_batch_proof import GAP, Signing
from tests.test_practice import not_a_test_run
from tests.web_server import serving

from countersign_core import clocks, ledger, ledger_store, lineage_decision as ld, practice, proofs, signing

AGREE = "This computer's clock and the sign-in service's clock don't agree. Ask your administrator to check the clock, then try again."
START = 1_800_000_000


class Pretend:
    """A computer's clock that only moves when somebody waits for it. meanwhile: what happens during the first wait."""

    def __init__(self, at: float, meanwhile=None):
        self.at, self.meanwhile, self.waits = float(at), meanwhile, []

    def wall(self) -> float:
        return self.at

    def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        happens, self.meanwhile = self.meanwhile, None
        if happens:
            happens()
        self.at += seconds

    @contextlib.contextmanager
    def here(self):
        with mock.patch.object(clocks, "_wall", self.wall), mock.patch.object(clocks, "_sleep", self.sleep):
            yield self


class TheWait(unittest.TestCase):
    def wait(self, behind: float, clock: Pretend | None = None) -> Pretend:
        clock = clock or Pretend(START - behind)
        with clock.here():
            self.assertEqual(clocks.wait_until(proofs.moment(START)), bool(clock.waits))
        return clock

    def test_five_seconds_at_most(self):
        for behind, waits in ((-3600, []), (-1, []), (0, []), (0.4, [0.4]), (3, [3]), (5, [5]), (5.1, []), (6, []), (28, []), (3600, [])):
            with self.subTest(behind):
                self.assertEqual([round(w, 3) for w in self.wait(behind).waits], waits)

    def test_a_wait_that_ends_a_little_early(self):
        clock = Pretend(START - 5)
        clock.sleep = lambda s: (clock.waits.append(s), setattr(clock, "at", clock.at + s - (0.02 if len(clock.waits) == 1 else 0)))
        self.wait(5, clock)
        self.assertEqual(len(clock.waits), 2)
        self.assertGreaterEqual(clock.at, START)

    def test_a_clock_that_stands_still_or_is_put_back_never_makes_it_longer(self):
        for moves in (0, -2):
            clock = Pretend(START - 2)
            clock.sleep = lambda s, clock=clock, moves=moves: (clock.waits.append(s), setattr(clock, "at", clock.at + moves))
            self.wait(2, clock)
            self.assertLessEqual(sum(clock.waits), clocks.WAIT_SECONDS + 0.1)

    def test_what_is_no_time(self):
        with Pretend(START).here() as clock:
            self.assertFalse(clocks.wait_until(""))
        self.assertEqual(clock.waits, [])

    def test_the_order(self):
        early, late = proofs.moment(START), proofs.moment(START + 1)
        self.assertEqual([clocks.in_order({"proved_at": p, "signed_at": s}) for p, s in ((early, early), (early, late), (late, early), (early, ""), (None, late))],
                         [True, True, False, False, False])


class Rule:
    """What holds wherever the ledger is. With Signing."""
    HOW = ("one", "several", "a lineage decision", "withdraw")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.app = cls.enterClassContext(serving(cls.project, practice.BANNER, None, lambda home: cls.there.sign_in(cls.copy, home, say=lambda _: None)))

    def setUp(self):
        super().setUp()
        self.app.session._forget()
        sign_in = self.app.session.sign_in
        address, trip = sign_in.start("#/", "")
        self.me = {"Cookie": f"{self.app.session.cookies.session}={sign_in.come_back(self.there.visit(address, 'owner'), trip).sid}"}

    def get(self, path: str) -> dict:
        status, _, body = self.app.ask(path, headers=self.me)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def post(self, path: str, body: dict) -> dict:
        status, found = self.app.post(path, body, self.me)
        self.assertEqual(status, 200, found)
        return found

    def postcodes(self) -> str:
        model = next(m for m in self.get("/api/lineage/models")["items"] if m["name"] == "Contoso Stores")
        return next(r["id"] for r in self.get(f"/api/lineage/tables?model={model['id']}")["items"] if r["table"] == "Postcodes")

    def reviewed(self, how: str) -> tuple[str, str, dict]:
        """(the address to prove at, the one that writes, what both are sent): up to the moment before the sign-in page."""
        if how in ("one", "several"):
            names = ["amount"] if how == "one" else ["interest_group", "support_oppose", "amount"]
            was = [self.get(f"/api/descriptions/items/{GAP[n]}")["was"] for n in names]
            found = self.post("/api/descriptions/reviews", {"items": [GAP[n] for n in names], "was": was, "ticked": [], "together": how == "several"})
            return "/api/descriptions/prove", "/api/descriptions/sign", {"token": found["confirm"]["token"], "checked": True}
        table = self.postcodes()
        place = self.get(f"/api/lineage/tables/{table}")
        if how == "withdraw":
            form = {"table": table, "kind": "withdraw", "decision": place["signed"][0]["id"], "words": "The team loads them another way now"}
        else:
            form = {"table": table, "kind": ld.LOAD, "place": next(a for a in place["actions"] if a["kind"] == ld.LOAD)["places"][0]["id"],
                    "words": "The stores send these files every week", "source_kind": "file upload", "team": "Stores team"}
        confirm = self.post("/api/lineage/reviews", form)["confirm"]
        return "/api/lineage/prove", f"/api/lineage/{'withdraw' if how == 'withdraw' else 'sign'}", {"token": confirm["token"], "checked": True, "name": confirm["name"]}

    def proved(self, how: str) -> tuple[str, dict, int]:
        """(the address that writes, what it is sent, when the service says they signed in)"""
        prove, write, body = self.reviewed(how)
        status, headers, said = self.app.ask(prove, "POST", {"Origin": self.app.url, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json", **self.me}, body=json.dumps(body))
        found = json.loads(said)
        self.assertEqual((status, found.get("result")), (200, "prove"), found)
        back = self.app.session.sign_in.come_back(self.there.visit(found["to"], "owner"), headers["set-cookie"].split(";")[0].split("=", 1)[1]).to
        self.assertTrue(back.startswith(f"#/back/{found['which']}/"))
        return write, body, self.there.times["owner"]

    def ready(self, how: str) -> tuple[str, dict, int]:
        self.start_again()
        if how == "withdraw":
            write, body, _ = self.proved("a lineage decision")
            self.assertEqual(self.post(write, body)["result"], "signed")
        return self.proved(how)

    def entries(self) -> list[dict]:
        return ledger.entries(ledger_store.ledger_store(self.project))

    def done(self, how: str) -> str:
        return "withdrawn" if how == "withdraw" else "signed"

    def each(self, behinds):
        """Every way to sign, and then Withdraw of what was just signed, with this computer's clock that many seconds behind."""
        for behind in behinds:
            self.start_again()
            for how in self.HOW:
                if how == "several":                     # the one before signed one of these already
                    self.start_again()
                with self.subTest(how=how, behind=behind):
                    yield how, behind, *self.proved(how)

    def test_zero_three_and_five_are_written_with_both_times_as_they_are(self):
        for how, behind, write, body, proved in self.each((0, 3, 5)):
            had = len(self.entries())
            with Pretend(proved - behind).here() as clock:
                self.assertEqual(self.post(write, body)["result"], self.done(how))
            self.assertEqual(clock.waits, [behind] if behind else [])
            new = self.entries()[had:]
            self.assertEqual(len(new), 3 if how == "several" else 1)
            self.assertEqual({(e["proved_at"], e["signed_at"]) for e in new}, {(proofs.moment(proved), proofs.moment(proved))})
            if how == "withdraw":
                self.assertEqual(self.verify()[0], 0)

    def test_six_and_twenty_eight_write_nothing(self):
        for how, behind, write, body, proved in self.each((6, 28)):
            with Pretend(proved - behind).here() as clock, self.nothing_changes():
                self.assertEqual(self.post(write, body), {"result": "clocks"})
                self.assertEqual(self.post(write, body)["result"], "not proved")         # that proof is used up: nothing is signed later by itself
            self.assertEqual(clock.waits, [])
            self.assertIn(("withdraw_refused" if how == "withdraw" else "sign_refused", "contoso-owner", "clocks"), self.app.session.sign_in.trail._held)
            if how == "a lineage decision":              # so there is something to withdraw
                write, body, _ = self.proved(how)
                self.assertEqual(self.post(write, body)["result"], "signed")

    def test_a_clock_that_is_ahead_never_waits(self):
        write, body, proved = self.ready("one")
        with Pretend(proved + 20).here() as clock:
            self.assertEqual(self.post(write, body)["result"], "signed")
        entry, = self.entries()
        self.assertEqual((clock.waits, entry["proved_at"], entry["signed_at"]), ([], proofs.moment(proved), proofs.moment(proved + 20)))

    def meanwhile(self, how: str, happens, wanted: str) -> Pretend:
        """Something happens while it waits. What comes of it."""
        write, body, proved = self.ready(how)
        went = []
        with Pretend(proved - 4, lambda: went.append(happens())).here() as clock:
            self.assertEqual(self.post(write, body)["result"], wanted)
        self.assertEqual((len(went), clock.waits), (1, [4]))
        return clock

    def test_somebody_else_signs_while_it_waits(self):
        """So nothing is held: not the ledger's lock, not a transaction, and not the service's own turn. In a thread of its own, as another person is."""
        for how in self.HOW:
            with self.subTest(how):
                other = []

                def sign_another():
                    seen = self.one("Share of Spending Opposing")
                    at = self.there.times["owner"] - 1                     # an earlier sign-in, and a clock that has passed it
                    proof = self.proof(seen.stands_for, claims={"auth_time": at - 10})
                    free = self.app.session._signing.acquire(timeout=1)
                    if free:
                        self.app.session._signing.release()
                    other.extend([free, len(self.write(seen, proof))])

                def happens():
                    thread = threading.Thread(target=sign_another)
                    thread.start()
                    thread.join(20)
                # for the one who withdraws, their own last signature is later than that, so the other one is refused for a reason of its own
                if how == "withdraw":
                    self.meanwhile(how, lambda: other.extend([self.app.session._signing.acquire(timeout=1), self.app.session._signing.release()]), "withdrawn")
                    self.assertEqual(other[0], True)
                    continue
                self.meanwhile(how, happens, "signed")
                self.assertEqual(other, [True, 1])
                self.assertEqual(len(self.entries()), 4 if how == "several" else 2)
                self.assertEqual(self.verify()[0], 0)

    def test_a_draft_that_changed_while_it_waits(self):
        for how in ("one", "several"):
            with self.subTest(how):
                self.meanwhile(how, lambda: self.edit("amount", "Made up words"), "changed")
                self.assertEqual(self.everything(), ([], {}, {}))
                for path, text in self.drafts.items():
                    path.write_bytes(text)

    def test_a_proof_that_ran_out_while_it_waits(self):
        sign_in = self.app.session.sign_in
        for how in ("several", "a lineage decision", "withdraw"):
            with self.subTest(how):
                real, late = sign_in._clock, [0]
                with mock.patch.object(sign_in, "_clock", lambda: real() + late[0]):
                    self.meanwhile(how, lambda: late.__setitem__(0, 61), "proof too old")
                self.assertEqual(len(self.entries()), int(how == "withdraw"))

    def test_signed_out_while_it_waits(self):
        self.meanwhile("one", lambda: self.app.session.sign_in._over(self.me["Cookie"].split("=")[1]), "not proved")
        self.assertEqual(self.everything(), ([], {}, {}))

    def test_where_it_is_written_nothing_waits(self):
        """The core refuses by itself, whoever asks it, and never waits: no other program can write then."""
        for names in (None, ["interest_group", "support_oppose"]):
            self.start_again()
            seen = self.check(names) if names else self.one()
            proof = self.proof(seen.stands_for)
            with Pretend(self.there.times["owner"] - 1).here() as clock, self.nothing_changes(), self.person():
                with self.assertRaises(clocks.ClocksDiffer) as no:
                    signing.commit(seen.plan, proof)
                self.assertEqual((str(no.exception), clock.waits), (f"Nothing was signed. {AGREE}", []))

    def wrong_way_round(self, how: str) -> None:
        """An entry with the times in the wrong order, as an app without this rule would have written it."""
        write, body, proved = self.ready(how)
        with Pretend(proved - 20).here(), mock.patch.object(clocks, "in_order", return_value=True):
            self.assertEqual(self.post(write, body)["result"], self.done(how))

    def test_verify_names_what_is_the_wrong_way_round(self):
        for how in self.HOW:
            with self.subTest(how):
                self.wrong_way_round(how)
                found = signing.verify(self.project)
                new = [(i, e["item"]) for i, e in enumerate(self.entries(), start=1)][-3 if how == "several" else -1:]
                self.assertEqual(found.proofs.wrong, [f"line {i}, {item}: it says that it was signed before the person signed in for it" for i, item in new])
                self.assertEqual((found.ledger_ok, found.chain_problems), (False, []))
                self.assertEqual(found.proofs.checked, int(how == "withdraw"))
                self.assertEqual(self.verify()[0], 1)


class InAFile(Rule, Signing):
    def test_verify_says_it(self):
        self.wrong_way_round("one")
        code, said = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("line 1, " + self.entries()[0]["item"], said)
        self.assertIn("it says that it was signed before the person signed in for it", said)
        at = self.project.root / proofs.FOLDER
        for file in at.glob("*"):
            file.unlink()
        found = proofs.verify(self.project)                                # also where proofs never are: the entry says it itself
        self.assertEqual((len(found.wrong), found.missing), (1, []))


class WithoutASignIn(unittest.TestCase):
    """Entries signed with git have one clock. They are judged as before, whatever that clock said."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())

    def test_the_real_ledger(self):
        from countersign_core.project import Project
        from tests.support import ROOT
        with mock.patch.object(clocks, "in_order", side_effect=AssertionError("asked about an entry without a sign-in")):
            self.assertEqual([proofs.why_not(Project(ROOT), e) for e in ledger.entries(ledger_store.ledger_store(Project(ROOT)))[:114]], [""] * 114)

    def test_a_signature_with_git(self):
        from countersign_core.project import Project
        from tests import fake_decisions as fd
        from tests.support import ROOT
        with with_drafts(Project(ROOT)) as copy:
            for days in (0, -400):                                         # also with a clock that was put back
                at = dt.datetime.now(dt.timezone.utc).timestamp() + days * 86400
                with Pretend(at).here() as clock:
                    plan = signing.plan_decision(copy.project, fd.wish("door-counts" if not days else "price-list"), "contoso-owner")
                    entry, = signing.commit(plan)
                self.assertEqual((entry["signed_at"], clock.waits, "proved_at" in entry), (proofs.moment(int(at)), [], False))
            self.assertTrue(signing.verify(copy.project).ledger_ok)


del Signing                                                  # so its own class doesn't run here

if __name__ == "__main__":
    unittest.main()
