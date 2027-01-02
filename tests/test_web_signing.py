"""Signing a decision through the web app's service (web app, commit 4), on practice copies of the tests' own: what is checked, what is written,
and everything that stops it."""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
import unittest
from unittest import mock

from tests import fake_decisions as fd
from tests.fake_ai import with_drafts
from tests.fake_decisions import put
from tests.support import ROOT
from tests.test_practice import not_a_test_run
from tests.web_server import changed, serving

from countersign_core import ledger, lineage_decision as ld, lineage_review, lineage_screens, lineage_signing, practice, signing
from countersign_core.identity import GitIdentity
from countersign_core.ledger_store import ledger_store
from countersign_core.project import Project
import reviews  # in scripts/web_app, which web_server puts on the path
from session import OnlyRead

PAGES = {"index.html": b"<p>page</p>"}
REVIEWS, LOOK, SIGN = "/api/lineage/reviews", "/api/lineage/reviews/look", "/api/lineage/sign"
WORDS = "The nightly job loads new customers here"
OLD_LINK = "it replaces the link signed on"


class Service(unittest.TestCase):
    """One practice copy with the examples. Every test starts from the same ledger. The tests of withdrawing use it too."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.copy = cls.enterClassContext(with_drafts(Project(ROOT), examples=True))
        cls.project = cls.copy.project
        cls.app = cls.enterClassContext(serving(cls.project, practice.BANNER, PAGES))
        cls.ledger = cls.project.root / "governance" / "signoffs.jsonl"
        cls.before = cls.ledger.read_bytes()
        cls.ids = {(m["name"], r["table"]): r["id"] for m in cls.app.json("/api/lineage/models")["items"]
                   for r in cls.app.json("/api/lineage/tables", model=m["id"])["items"]}
        cls.places = {k: {a["kind"]: a["places"][0]["id"] for a in cls.app.json(f"/api/lineage/tables/{i}")["actions"] if a["ready"]}
                      for k, i in cls.ids.items() if k in (("Contoso Sales", "Customers"), ("Contoso Stores", "Staff Uploads"), ("Contoso Stores", "Postcodes"))}

    def setUp(self):
        self.addCleanup(self.app.session._forget)
        self.addCleanup(self.ledger.write_bytes, self.before)

    # ---- helpers

    def form(self, kind: str = ld.LOAD, model: str = "Contoso Sales", table: str = "Customers", **changes) -> dict:
        given = {"table": self.ids[model, table], "kind": kind, "place": self.places[model, table].get(kind, ""), "words": WORDS}
        if kind == ld.LOAD:
            given |= {"source_kind": "scheduled job", "team": "Sales team"}
        elif kind == ld.LINK:
            given |= {"sources": [self.source("landing.orders")]}
        else:
            given |= {"until": (dt.date.today() + dt.timedelta(30)).isoformat()}
        return {**given, **changes}

    def source(self, name: str) -> str:
        found = self.app.json(f"/api/lineage/tables/{self.ids['Contoso Sales', 'Customers']}/sources",
                              place=self.places["Contoso Sales", "Customers"][ld.LINK], text=name)["items"]
        return next(s["id"] for s in found if s["name"].startswith(f"{name} in "))

    def staff(self, **changes) -> dict:
        return self.form(ld.EXCEPTION, "Contoso Stores", "Staff Uploads", **changes)

    def review(self, form: dict) -> dict:
        status, answer = self.app.post(REVIEWS, form)
        self.assertEqual(status, 200, answer)
        return answer

    def confirm(self, form: dict) -> dict:
        answer = self.review(form)
        self.assertEqual(answer["problems"], [])
        return answer["confirm"]

    def press(self, confirm: dict, **changes) -> dict:
        status, answer = self.app.post(SIGN, {"token": confirm["token"], "checked": True, "name": confirm["name"], **changes})
        self.assertEqual(status, 200, answer)
        return answer

    def added(self) -> list[dict]:
        text = self.ledger.read_bytes()
        self.assertTrue(text.startswith(self.before), "an earlier entry changed")
        return [json.loads(line) for line in text[len(self.before):].splitlines()]

    def nothing_was_written(self) -> None:
        self.assertEqual(self.ledger.read_bytes(), self.before)

    def table(self, model: str, name: str) -> dict:
        return self.app.json(f"/api/lineage/tables/{self.ids[model, name]}")


class Signing(Service):
    # ---- each kind, from the form to every screen

    def test_an_explanation_is_checked_signed_and_seen_everywhere(self):
        c = self.confirm(self.form())
        self.nothing_was_written()
        self.assertEqual((c["kind"], c["name"], c["signer"]), ("explanation", "Customers", {"name": "Contoso Owner", "role": "Business Owner"}))
        self.assertIn(WORDS, c["signs"][0])
        self.assertTrue(c["notes"][0].startswith(OLD_LINK))
        broken, passed = {"status": "Broken chain", "mark": ""}, {"status": "Declared source", "mark": "by an owner"}
        self.assertEqual(c["changes"], [{"table": t, "now": broken, "after": passed} for t in ("Contoso Sales / Customers", "Contoso Supply / Sales Customers")])
        self.assertEqual(self.press(c), {"result": "signed"})
        entry, = self.added()
        self.assertEqual((entry["action"], entry["kind"], entry["signer"], entry["signer_role"], entry["schema"]), ("sign", ld.LOAD, fd.OWNER, "Business Owner", 3))
        self.assertEqual(ledger.lines_problems(ledger_store(self.project).read_lines()), [])
        for model, name in (("Contoso Sales", "Customers"), ("Contoso Supply", "Sales Customers")):            # as the confirm step said
            page = self.table(model, name)
            self.assertEqual({"status": page["status"], "mark": page["decision"]}, passed)
        listed = self.app.json("/api/lineage/tables", model=self.app.model("Contoso Sales")["id"], text="customers")["items"][0]
        self.assertEqual((listed["status"], listed["decision"]), ("Declared source", "by an owner"))
        self.assertEqual([(g["name"], len(g["items"])) for g in self.app.json("/api/lineage/decisions")["groups"]], [("In use", 4)])

    def test_a_link(self):
        c = self.confirm(self.form(ld.LINK))
        self.assertIn("is filled from landing.orders in Sales warehouse", c["signs"][0])
        self.assertEqual(self.press(c), {"result": "signed"})
        self.assertEqual([e["kind"] for e in self.added()], [ld.LINK])
        self.assertEqual(self.table("Contoso Sales", "Customers")["decision"], "by an owner")

    def test_an_exception_leaves_the_table_failed(self):
        c = self.confirm(self.staff())
        change, = c["changes"]
        self.assertEqual((change["now"], change["after"]["status"]), ({"status": "Broken chain", "mark": ""}, "Broken chain"))
        self.assertRegex(change["after"]["mark"], r"^accepted until \d")
        self.assertEqual(self.press(c), {"result": "signed"})
        entry, = self.added()
        self.assertEqual((entry["section"], entry["expires_on"]), ("waivers", self.staff()["until"]))
        page = self.table("Contoso Stores", "Staff Uploads")
        self.assertEqual((page["attention"], page["decision"]), (True, change["after"]["mark"]))

    # ---- the same answers as the command

    def test_a_screen_signs_what_the_command_signs(self):
        self.assertEqual(self.press(self.confirm(self.staff())), {"result": "signed"})
        by_screen, = self.added()
        self.ledger.write_bytes(self.before)
        wish = lineage_signing.Wish(ld.EXCEPTION, next(k for k, r in lineage_signing.load(self.project).rows.items() if r.subject == "Contoso Stores / Staff Uploads"),
                                    words=WORDS, until=self.staff()["until"])
        by_command, = signing.commit(signing.plan_decision(self.project, wish, fd.OWNER))
        self.assertEqual({k: v for k, v in by_screen.items() if k != "signed_at"}, {k: v for k, v in by_command.items() if k != "signed_at"})

    def test_what_the_command_refuses_is_refused_beside_its_field(self):
        state = lineage_signing.load(self.project)
        node = next(c.key for a in lineage_signing.actions(state, next(k for k, r in state.rows.items() if r.subject == "Contoso Sales / Customers"))[1]
                    for c in a.open if a.kind == ld.LOAD)
        for changes, fields in ((dict(words="short"), ["words"]), (dict(words="Ask planted.person@contoso.example about it"), ["words"]),
                                (dict(words="", source_kind="", team=""), ["words", "source_kind", "team"]), (dict(team="Nobody's team"), None)):
            with self.subTest(changes):
                form = self.form(**changes)
                answer = self.review(form)
                plan = signing.plan_decision(self.project, lineage_signing.Wish(ld.LOAD, node, (), form["words"], form["source_kind"], form["team"]), fd.OWNER)
                self.assertEqual([p["words"] for p in answer["problems"]], plan.ready.problems)
                self.assertEqual(answer["confirm"] is None, bool(plan.ready.problems))
                if fields:
                    self.assertEqual([p["field"] for p in answer["problems"]], fields)
        self.assertNotIn("planted", json.dumps(self.review(self.form(words="Ask planted.person@contoso.example about it"))))
        self.nothing_was_written()

    def test_every_problem_of_a_form_comes_at_once(self):
        answer = self.review(self.form(ld.LINK, sources=[], words=""))
        self.assertEqual([p["field"] for p in answer["problems"]], ["sources", "words"])
        for until in ("", "2030-01-01", dt.date.today().isoformat(), "tomorrow"):
            self.assertEqual([p["field"] for p in self.review(self.staff(until=until))["problems"]], ["until"])

    def test_dates_are_written_as_people_read_them_and_a_person_s_words_are_left_alone(self):
        words = "Loaded by hand until 2027-02-01, on the old system"
        soon = (dt.date.today() + dt.timedelta(30)).isoformat()
        c = self.confirm(self.staff(words=words))
        self.assertIn(f"until {ld.day_words(soon)}:", c["signs"][0])
        self.assertIn(words, c["signs"][1])
        self.press(c)
        note, = self.confirm(self.form())["notes"]
        self.assertEqual(note, f"{OLD_LINK} {ld.day_words(dt.date.today().isoformat())}")
        said = self.review(self.staff(until="2030-01-01"))["problems"][0]["words"]
        last = ld.day_words((dt.date.today() + dt.timedelta(90)).isoformat())
        self.assertEqual(said, f"the end date must be from tomorrow to {last}, at most 90 days from today")
        seen, left = [self.app.json(f"/api/lineage/tables/{i}") for i in self.ids.values()], []
        maps = self.app.json("/api/lineage/map")["choices"]
        seen += [self.app.json("/api/lineage/map", which=m["id"]) for m in maps] + [self.app.json("/api/lineage/models"), self.app.json("/api/lineage/decisions")]

        def look(value, key=""):
            for k, v in value.items() if isinstance(value, dict) else ((key, v) for v in value) if isinstance(value, list) else ():
                look(v, k)
            if isinstance(value, str) and re.search(r"\d{4}-\d\d-\d\d", value) and key not in ("read_at", "first_day", "last_day", "signed_at"):
                left.append(value)
        look(seen)
        self.assertEqual(set(left), {words})

    def test_a_name_that_holds_a_date_stays_as_it_is(self):
        for name in ("orders_2026-11-30.csv", "Budget 2026-11-30", "Budget (2026-11-30)", "2026-11-30"):
            self.assertEqual(lineage_screens.plain(name), name)
        self.assertEqual(lineage_screens.plain(["from 2026-09-21 to 2026-12-20 06:00 UTC", "2026-12-20 06:00 UTC)", "2026-12-20)"]),
                         ["from 21 Sep 2026 to 20 Dec 2026 06:00 UTC", "20 Dec 2026 06:00 UTC)", "20 Dec 2026)"])

    def test_the_same_words_twice_is_nothing_to_sign(self):
        self.press(self.confirm(self.staff()))
        self.assertEqual(self.review(self.staff())["problems"], [{"field": "", "words": lineage_review.SIGNED_ALREADY}])

    # ---- picking tables for a link

    def test_the_tables_to_pick_from(self):
        path = f"/api/lineage/tables/{self.ids['Contoso Sales', 'Customers']}/sources"
        place = self.places["Contoso Sales", "Customers"][ld.LINK]
        every = self.app.json(path, place=place)
        names = [s["name"] for s in every["items"]]
        self.assertEqual((every["total"], every["note"]), (len(names), ""))
        self.assertNotIn("dbo.Customer in Sales warehouse", names)                      # never itself
        self.assertEqual(names, sorted(names, key=str.casefold))
        self.assertEqual([s["name"] for s in self.app.json(path, place=place, text=" ORDERS landing ")["items"]], ["landing.orders in Sales warehouse"])
        self.assertEqual(self.app.json(path, place=place, text="nothing has this")["total"], 0)
        self.assertEqual(self.app.ask(path, place="0123456789ab")[0], 404)

    # ---- everything that stops a signature

    def test_without_the_tick_or_the_name_nothing_is_signed(self):
        for wrong in (dict(checked=False), dict(name="customers"), dict(name=""), dict(name="Customers2")):
            with self.subTest(wrong):
                c = self.confirm(self.form())
                self.assertEqual(self.press(c, **wrong), {"result": "not confirmed"})
                self.assertEqual(self.press(c), {"result": "used"})                     # and that check is spent
        for wrong in (dict(checked="true"), dict(checked=1), dict(name=None), dict(token=5)):
            c = self.confirm(self.form())
            self.assertEqual(self.app.post(SIGN, {"token": c["token"], "checked": True, "name": c["name"], **wrong})[0], 400)
        self.nothing_was_written()

    def test_a_check_works_once_and_a_made_up_one_never(self):
        c = self.confirm(self.staff())
        self.assertEqual(self.press({**c, "token": "made-up"}), {"result": "used"})
        self.assertEqual(self.press(c), {"result": "signed"})
        self.assertEqual(self.press(c), {"result": "used"})
        self.assertEqual(len(self.added()), 1)

    def test_an_old_check_signs_nothing(self):
        kept = self.app.session._reviews
        c, now = self.confirm(self.staff()), kept._clock()
        with mock.patch.object(kept, "_clock", lambda: now + reviews.MINUTES * 60 + 1):
            self.assertEqual(self.press(c), {"result": "old"})
        self.nothing_was_written()

    def test_two_presses_at_once_sign_once(self):
        c, said = self.confirm(self.staff()), []
        presses = [threading.Thread(target=lambda: said.append(self.press(c)["result"])) for _ in range(4)]
        for p in presses:
            p.start()
        for p in presses:
            p.join()
        self.assertEqual(sorted(said), ["signed", "used", "used", "used"])
        self.assertEqual(len(self.added()), 1)

    def test_a_signature_on_another_table_doesn_t_cancel_this_one(self):
        c = self.confirm(self.staff())
        self.assertEqual(self.press(self.confirm(self.form())), {"result": "signed"})   # the ledger moved
        self.assertEqual(self.press(c), {"result": "signed"})
        self.assertEqual([e["kind"] for e in self.added()], [ld.LOAD, ld.EXCEPTION])
        self.assertEqual(ledger.lines_problems(ledger_store(self.project).read_lines()), [])

    def test_the_same_decision_signed_meanwhile_stops_it_and_is_shown_again(self):
        c, other = self.confirm(self.staff()), self.confirm(self.staff(words="Another reason, for now at least"))
        self.assertEqual(self.press(other), {"result": "signed"})
        answer = self.press(c)
        self.assertEqual((answer["result"], answer["review"]["problems"], len(self.added())), ("changed", [], 1))
        self.assertEqual(answer["changed"][:2], ["Someone signed this decision in the meantime.", "Nothing was signed for you."])
        again = answer["review"]["confirm"]
        self.assertNotEqual(again["token"], c["token"])
        self.assertEqual(self.press(again), {"result": "signed"})

    def test_a_signature_that_changes_this_table_s_result_stops_it(self):
        c = self.confirm(self.form(ld.LINK))                                             # Customers, whose chain an explanation would end as well
        kept = self.confirm(self.form(ld.EXCEPTION, place=""))
        self.assertEqual(self.press(self.confirm(self.form())), {"result": "signed"})
        answer = self.press(kept)                                                        # another decision, about the same table
        self.assertEqual((answer["result"], answer["review"]["confirm"]), ("changed", None))
        self.assertEqual((answer["changed"][0], answer["changed"][-1]), ("Nothing was signed, because the facts changed.", "Someone signed something else in the meantime."))
        self.assertIn("Someone signed this decision in the meantime.", self.press(c)["changed"])
        self.assertEqual(len(self.added()), 1)

    def test_one_written_between_the_last_check_and_the_lock(self):
        """The new entry follows it when it is about something else, and isn't written when it is about the same."""
        real, until = signing.commit, (dt.date.today() + dt.timedelta(20)).isoformat()
        same = lineage_signing.Wish(ld.EXCEPTION, "Contoso Stores / Staff Uploads", words="Another person signed this just before", until=until)
        for other, want in ((fd.wish("door-counts", words="Another person signed this just before"), "signed"), (same, "changed")):
            with self.subTest(other.kind):
                self.ledger.write_bytes(self.before)
                self.app.session._forget()
                c = self.confirm(self.staff())

                def later(plan, *args):
                    fd.sign(self.project, other)
                    return real(plan, *args)
                with mock.patch.object(signing, "commit", side_effect=later):
                    self.assertEqual(self.press(c)["result"], want)
                self.assertEqual(len(self.added()), 2 if want == "signed" else 1)
                self.assertEqual(ledger.lines_problems(ledger_store(self.project).read_lines()), [])

    def test_facts_that_no_longer_allow_it_are_said(self):
        c = self.confirm(self.staff())
        with changed(self.project.settings, self.project.settings.read_text(encoding="utf-8")):
            put(self.project, "lineage.decisions.exception_max_days", 5)
            answer = self.press(c)
        self.assertEqual((answer["result"], answer["review"]["confirm"]), ("changed", None))
        self.assertEqual(answer["changed"], ["Nothing was signed, because the facts changed.", "It can't be signed as it is any more. The reason is below."])
        self.assertEqual([p["field"] for p in answer["review"]["problems"]], ["until"])
        self.nothing_was_written()

    def test_another_person_at_the_computer_signs_nothing(self):
        c = self.confirm(self.staff())
        for who in (fd.WHO[fd.PRODUCT], GitIdentity("Somebody Else", "else@contoso.example")):
            with mock.patch("countersign_core.identity.GitSigners.current", return_value=who):
                answer = self.press(c)
            self.assertIn(answer["result"], ("changed", "used"))
            self.nothing_was_written()

    def test_a_ledger_that_refuses(self):
        for error, want in ((lineage_review.LedgerBusy("planted"), "busy"), (ledger.LedgerError("planted"), "refused")):
            with mock.patch.object(signing, "commit", side_effect=error):
                self.assertEqual(self.press(self.confirm(self.staff())), {"result": want})
        self.nothing_was_written()

    # ---- after an answer that never came

    def test_looking_says_whether_it_was_signed(self):
        c = self.confirm(self.staff())
        with mock.patch.object(self.app.session, "_forget", side_effect=[ValueError("after the write"), None]):
            self.assertEqual(self.app.post(SIGN, {"token": c["token"], "checked": True, "name": c["name"]})[0], 500)
            self.assertEqual(self.app.post(LOOK, {"token": c["token"]}), (200, {"result": "signed"}))
        self.assertEqual(len(self.added()), 1)

    def test_looking_ends_the_check_so_a_late_request_signs_nothing(self):
        c = self.confirm(self.staff())
        self.assertEqual(self.app.post(LOOK, {"token": c["token"]}), (200, {"result": "not signed"}))
        self.assertEqual(self.press(c), {"result": "used"})
        self.nothing_was_written()
        self.assertEqual(self.app.post(LOOK, {"token": "made-up"}), (200, {"result": "unknown"}))

    def test_the_same_decision_signed_before_the_check_isn_t_this_one(self):
        self.press(self.confirm(self.staff()))
        self.press(self.confirm(self.staff(words="Another reason, for now at least")))
        c = self.confirm(self.staff())                                                   # the first words again
        self.assertEqual(self.app.post(LOOK, {"token": c["token"]})[1], {"result": "not signed"})

    def test_the_same_words_signed_by_somebody_else_aren_t_this_one(self):
        c = self.confirm(self.form(ld.LOAD, "Contoso Stores", "Postcodes", team="Stores team"))
        seen = self.app.session._reviews._kept[c["token"]].seen
        entry = fd.sign(self.project, seen.wish, fd.ANALYST)
        self.assertEqual((entry["item"], entry["fingerprint"]), seen.writes[1:])
        self.assertEqual(self.app.post(LOOK, {"token": c["token"]}), (200, {"result": "not signed"}))

    # ---- who may ask

    def test_the_real_project_refuses_all_of_it(self):
        with serving(self.project, pages=PAGES) as app:
            for path, body in ((REVIEWS, self.staff()), (LOOK, {"token": "x"}), (SIGN, {"token": "x", "checked": True, "name": "x"}), (SIGN, "planted")):
                status, answer = app.post(path, body)
                self.assertEqual((status, list(answer)), (403, ["problem"]))
            for call in (lambda: app.session.sign("x", True, "x"), lambda: app.session.look("x"), lambda: app.session.review(None)):     # and without the guard
                self.assertRaises(OnlyRead, call)
        with mock.patch.object(practice, "made_here", return_value=False):              # a banner alone is not enough
            self.assertEqual(self.app.post(REVIEWS, self.staff())[0], 403)
        self.nothing_was_written()

    def test_only_this_app_s_own_pages_can_ask(self):
        for want, headers in ((403, {"Origin": None}), (403, {"Origin": "http://attacker.example"}), (403, {"Origin": "null"}), (403, {"Sec-Fetch-Site": "none"}),
                              (403, {"Sec-Fetch-Site": "same-site"}), (415, {"Content-Type": "text/plain"}), (415, {"Content-Type": None}),
                              (415, {"Content-Type": "application/x-www-form-urlencoded"})):
            for path in (REVIEWS, LOOK, SIGN):
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(self.app.post(path, {"token": "planted"}, headers)[0], want)
        self.assertEqual(self.app.post(REVIEWS, self.staff(words="x" * 30_000))[0], 413)
        for method in ("GET", "PUT", "DELETE", "OPTIONS"):
            self.assertIn(self.app.ask(SIGN, method)[0], (404, 405))
        self.nothing_was_written()

    def test_what_can_t_be_read_is_refused_and_never_repeated(self):
        for want, form in ((400, "planted"), (400, {}), (400, self.staff(words="planted" * 400)), (404, {**self.staff(), "kind": "planted"}), (404, {**self.staff(), "table": "planted"}),
                           (404, self.form(place="planted")), (404, self.form(ld.LINK, sources=["planted"]))):
            status, answer = self.app.post(REVIEWS, form)
            self.assertEqual((status, list(answer)), (want, ["problem"]))
            self.assertNotIn("planted", json.dumps(answer))


class Tokens(unittest.TestCase):
    def test_old_ones_are_forgotten_so_memory_never_fills(self):
        kept = reviews.Reviews(lambda: 0.0)
        tokens = [kept.add(None, str(i)) for i in range(reviews.MOST + 1)]
        self.assertEqual((len(kept._kept), len(set(tokens))), (reviews.MOST, reviews.MOST + 1))
        self.assertRaises(reviews.NotUsable, kept.take, tokens[0])
        self.assertEqual(kept.take(tokens[-1]).name, str(reviews.MOST))


if __name__ == "__main__":
    unittest.main()
