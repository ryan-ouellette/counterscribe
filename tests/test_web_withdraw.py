"""Withdrawing a decision and signing it again through the web app's service (web app, commit 5), on practice copies of the tests' own."""

from __future__ import annotations

import datetime as dt
import json
import unittest
from unittest import mock

from tests import fake_decisions as fd
from tests.fake_decisions import put
from tests.test_web_signing import LOOK, PAGES, REVIEWS, SIGN, WORDS, Service
from tests.web_server import changed, serving

from countersign_core import ledger, lineage_decision as ld, lineage_review, lineage_signing, signing
from countersign_core.identity import GitIdentity
from countersign_core.ledger_store import ledger_store
from session import NOT_SIGNED_NOW, OnlyRead  # in scripts/web_app, which web_server puts on the path

WITHDRAW = "/api/lineage/withdraw"
WHY = "The job was switched off last month"
TILL = "The pricing job copies the till prices every night"
PRICES, CUSTOMERS = ("Contoso Stores", "Price List"), ("Contoso Sales", "Customers")
BROKEN, SAID = {"status": "Broken chain", "mark": ""}, {"status": "Declared source", "mark": "by an owner"}


class Decided(Service):
    def decision(self, model: str, name: str) -> dict:
        return self.table(model, name)["signed"][0]

    def taking(self, model: str = PRICES[0], name: str = PRICES[1], **changes) -> dict:
        return {"table": self.ids[model, name], "kind": "withdraw", "decision": self.decision(model, name)["id"], "words": WHY, **changes}

    def take(self, confirm: dict, **more) -> dict:
        status, answer = self.app.post(WITHDRAW, {"token": confirm["token"], "checked": True, "name": confirm["name"], **more})
        self.assertEqual(status, 200, answer)
        return answer

    def again(self, model: str, name: str) -> dict:
        return self.app.json(f"/api/lineage/tables/{self.ids[model, name]}/again", decision=self.decision(model, name)["id"])

    def item(self, words: str) -> str:
        return next(k for k in lineage_signing.latest_entries(self.project) if words in k.lower())


class Withdrawing(Decided):
    def test_a_link_is_taken_back_and_its_gap_is_open_again(self):
        c = self.confirm(self.taking())
        self.nothing_was_written()
        self.assertEqual((c["kind"], c["name"], c["names"], c["signer"]), ("link", "Price List", "table", {"name": "Contoso Owner", "role": "Business Owner"}))
        self.assertEqual(c["changes"], [{"table": "Contoso Stores / Price List", "now": SAID, "after": BROKEN}])
        today = ld.day_words(dt.date.today().isoformat())
        self.assertIn("is filled from", c["signs"][0])
        self.assertEqual(c["signs"][2:], [f"signed by a Business Owner on {today}", f'reason for withdrawing it: "{WHY}"'])
        self.assertEqual(self.take(c), {"result": "withdrawn"})
        entry, = self.added()
        self.assertEqual((entry["action"], entry["kind"], entry["signer"], entry["reason"], entry["section"]), ("revoke", ld.LINK, fd.OWNER, WHY, "metadata"))
        self.assertEqual(ledger.lines_problems(ledger_store(self.project).read_lines()), [])
        page = self.table(*PRICES)
        self.assertEqual(({"status": page["status"], "mark": page["decision"]}, page["signed"]), (BROKEN, []))
        self.assertEqual([(g["name"], len(g["items"])) for g in self.app.json("/api/lineage/decisions")["groups"]], [("Needs review", 1), ("In use", 2), ("Withdrawn", 1)])

    def test_an_exception_and_an_explanation(self):
        for table, kind, section, after in ((("Contoso Supply", "Supplier Scorecard"), "exception", "waivers", {"status": "Partly traced", "mark": ""}), (("Contoso Stores", "Footfall"), "explanation", "metadata", {"status": "Partly traced", "mark": ""})):
            with self.subTest(kind):
                c = self.confirm(self.taking(*table))
                self.assertEqual((c["kind"], c["changes"][0]["after"]), (kind, after))
                self.assertEqual(self.take(c), {"result": "withdrawn"})
                self.assertEqual(self.added()[-1]["section"], section)
                self.assertEqual(self.table(*table)["status"], after["status"])

    def test_one_that_counts_for_nothing_changes_no_status(self):
        c = self.confirm(self.taking(*CUSTOMERS))
        self.assertTrue(c["changes"])
        for change in c["changes"]:
            self.assertEqual(change["now"], change["after"])
        self.assertIn("it counts for nothing now", c["notes"][0])

    def test_from_the_decisions_screen_the_first_table_s_name_is_typed(self):
        c = self.confirm(self.taking(*CUSTOMERS, table=""))
        self.assertEqual((c["name"], c["names"]), ("Customers", "table"))
        self.assertEqual(self.take(c), {"result": "withdrawn"})

    def test_one_that_no_table_reaches_any_more_can_still_be_withdrawn(self):
        with mock.patch.object(lineage_signing, "tables_of", return_value=[]):
            c = self.confirm(self.taking(table=""))
            self.assertEqual((c["names"], c["changes"]), ("place", [{"table": "Contoso Stores / Price List", "now": SAID, "after": BROKEN}]))
            self.assertEqual(self.take(c), {"result": "withdrawn"})

    def test_a_screen_withdraws_what_the_command_withdraws(self):
        self.take(self.confirm(self.taking()))
        by_screen, = self.added()
        self.ledger.write_bytes(self.before)
        by_command = signing.revoke(self.project, by_screen["item"], fd.OWNER, WHY)
        self.assertEqual({k: v for k, v in by_screen.items() if k != "signed_at"}, {k: v for k, v in by_command.items() if k != "signed_at"})

    def test_the_reason_is_judged_as_the_command_judges_it(self):
        for words in ("", "short", "Ask planted.person@contoso.example about it", "Contoso Owner said so last week", "two\nlines are not one"):
            answer = self.review(self.taking(words=words))
            self.assertEqual([p["words"] for p in answer["problems"]], lineage_signing.reason_problems(self.project, words))
            self.assertEqual(({p["field"] for p in answer["problems"]}, answer["confirm"]), ({"words"}, None))
            self.assertNotIn("planted", json.dumps(answer))
        self.nothing_was_written()

    def test_dates_a_person_typed_stay_as_they_are(self):
        words = "Loaded another way since 2026-11-30, says the team"
        c = self.confirm(self.taking(words=words))
        self.assertIn(words, c["signs"][3])

    # ---- everything that stops it

    def test_without_the_tick_or_the_name_nothing_is_withdrawn(self):
        for wrong in (dict(checked=False), dict(name="price list"), dict(name="")):
            c = self.confirm(self.taking())
            self.assertEqual(self.take(c, **wrong), {"result": "not confirmed"})
            self.assertEqual(self.take(c), {"result": "used"})
        for wrong in (dict(checked="true"), dict(checked=1), dict(name=None)):
            c = self.confirm(self.taking())
            self.assertEqual(self.app.post(WITHDRAW, {"token": c["token"], "checked": True, "name": c["name"], **wrong})[0], 400)
        self.nothing_was_written()

    def test_a_check_for_the_one_never_does_the_other(self):
        c = self.confirm(self.taking())
        self.assertEqual(self.press(c), {"result": "used"})
        self.assertEqual(self.take(c), {"result": "used"})
        self.assertEqual(self.take(self.confirm(self.staff())), {"result": "used"})
        self.nothing_was_written()

    def test_another_person_can_t(self):
        found = self.taking()
        c = self.confirm(found)
        for who in (fd.WHO[fd.PRODUCT], GitIdentity("Somebody Else", "else@contoso.example")):
            with mock.patch("countersign_core.identity.GitSigners.current", return_value=who):
                self.assertIsNone(self.review(found)["confirm"])
                self.assertIn(self.take(c)["result"], ("changed", "used"))
        self.nothing_was_written()

    def test_a_ledger_that_refuses(self):
        for error, want in ((lineage_review.LedgerBusy("planted"), "busy"), (ledger.LedgerError("planted"), "refused")):
            with mock.patch.object(signing, "revoke", side_effect=error):
                self.assertEqual(self.take(self.confirm(self.taking())), {"result": want})
        self.nothing_was_written()

    def test_an_entry_written_at_the_last_moment(self):
        """About something else, it stops nothing. About the same decision, it does."""
        real, c = signing.revoke, self.confirm(self.taking())

        def later(first):
            def go(*args, **more):
                first()
                return real(*args, **more)
            return mock.patch.object(signing, "revoke", side_effect=go)
        with later(lambda: fd.sign(self.project, "door-counts", words="Another person signed this just before")):
            self.assertEqual(self.take(c), {"result": "withdrawn"})
        self.assertEqual([e["action"] for e in self.added()], ["sign", "revoke"])
        self.ledger.write_bytes(self.before)
        self.app.session._forget()
        c = self.confirm(self.taking())
        item = next(f.item for f in self.app.session.reading().state.report.decisions.found if "price_list" in f.item.casefold())
        with later(lambda: real(self.project, item, fd.OWNER, "Another person withdrew it just before")):
            answer = self.take(c)
        self.assertEqual(answer["result"], "changed")
        self.assertIn("Someone withdrew this decision in the meantime.", answer["changed"])
        self.assertEqual([e["action"] for e in self.added()], ["revoke"])

    def test_looking_says_whether_it_was_withdrawn(self):
        c = self.confirm(self.taking())
        with mock.patch.object(self.app.session, "_forget", side_effect=[ValueError("after the write"), None]):
            self.assertEqual(self.app.post(WITHDRAW, {"token": c["token"], "checked": True, "name": c["name"]})[0], 500)
            self.assertEqual(self.app.post(LOOK, {"token": c["token"]}), (200, {"result": "withdrawn"}))
        c = self.confirm(self.taking("Contoso Stores", "Footfall"))
        self.assertEqual(self.app.post(LOOK, {"token": c["token"]}), (200, {"result": "not withdrawn"}))
        self.assertEqual(self.take(c), {"result": "used"})
        self.assertEqual(len(self.added()), 1)

    def test_the_real_project_refuses_it(self):
        found = self.taking()
        with serving(self.project, pages=PAGES) as app:
            self.assertEqual(app.post(REVIEWS, found)[0], 403)
            self.assertEqual(app.post(WITHDRAW, {"token": "x", "checked": True, "name": "x"})[0], 403)
            self.assertRaises(OnlyRead, app.session.withdraw, "x", True, "x")
            self.assertRaises(OnlyRead, app.session.again, found["table"], found["decision"])
            self.assertEqual({d["here"] for g in app.json("/api/lineage/decisions")["groups"] for d in g["items"]}, {False})
        for want, headers in ((403, {"Origin": None}), (403, {"Origin": "http://attacker.example"}), (415, {"Content-Type": "text/plain"})):
            self.assertEqual(self.app.post(WITHDRAW, {"token": "planted"}, headers)[0], want)
        self.nothing_was_written()

    def test_one_that_isn_t_signed_now_is_gone(self):
        found = self.taking()
        self.take(self.confirm(found))
        for body in (found, {**found, "decision": "planted"}):
            self.assertEqual(self.app.post(REVIEWS, body), (404, {"problem": NOT_SIGNED_NOW}))
        self.assertEqual(self.app.ask(f"/api/lineage/tables/{found['table']}/again", decision=found["decision"])[0], 404)


class Changed(Decided):
    """What the page says when something is different at the last moment."""

    def said(self, confirm: dict, how=None) -> list[str]:
        answer = (how or self.press)(confirm)
        self.assertEqual((answer["result"], answer["changed"][0]), ("changed", f"Nothing was {'withdrawn' if how else 'signed'}, because the facts changed."))
        return answer["changed"][1:]

    def test_a_status_that_changed_is_named_before_and_after(self):
        c = self.confirm(self.staff())
        model = self.project.root / "fixtures/lineage/contoso/Contoso Stores.SemanticModel/definition.pbism"
        kept = model.read_bytes()
        self.addCleanup(model.write_bytes, kept)
        model.unlink()
        self.assertEqual(self.said(c), ["It isn't in the model any more, or the model couldn't be read."])
        model.write_bytes(kept)
        c = self.confirm(self.form(ld.LOAD))
        with changed(self.project.root / fd.SALES_ANSWERS, "{"):
            self.assertEqual(self.said(c), [f"Contoso S{n}: its status was Broken chain when you checked, and is now Couldn't check." for n in ("ales / Customers", "upply / Sales Customers")])
        c = self.confirm(self.taking())
        with changed(self.project.root / "fixtures/warehouse/contoso/stores/answers.json", "{"):
            self.assertEqual(self.said(c, self.take), ["Its status was Declared source (by an owner) when you checked, and is now Couldn't check."])
        self.nothing_was_written()

    def test_every_check_brings_each_decision_as_it_is_now(self):
        """The page around the form may be older, so its lines come from here."""
        def states(review: dict) -> dict[str, tuple]:
            return {d["about"]: (d["state"], d["counts"]) for d in review["decisions"]}
        listed = {d["about"]: (d["state"], d["counts"]) for g in self.app.json("/api/lineage/decisions")["groups"] for d in g["items"]}
        first = self.review(self.taking())
        self.assertEqual(states(first), listed)
        price = next(a for a in listed if "PRICE_LIST" in a)
        self.assertEqual(listed[price], (ld.IN_USE, True))
        with changed(self.project.root / "fixtures/warehouse/contoso/stores/answers.json", "{"):
            review = self.take(first["confirm"])["review"]
        self.assertEqual(states(review)[price], (ld.CANT_CHECK, False))
        self.assertNotIn("Contoso Owner", json.dumps(review["decisions"]))
        c = self.confirm(self.taking())
        self.take(self.confirm(self.taking()))
        self.assertEqual(states(self.take(c)["review"])[price][0], ld.WITHDRAWN)
        self.assertEqual(states(self.review(self.staff(words="short")))[price][0], ld.WITHDRAWN)             # with problems too

    def test_what_someone_else_did_to_the_same_decision(self):
        c = self.confirm(self.taking())
        self.assertEqual(self.take(self.confirm(self.taking())), {"result": "withdrawn"})
        self.assertEqual(self.take(c)["changed"], ["Someone withdrew this decision in the meantime.", "Nothing was withdrawn for you.",
                                                   "Its status was Declared source (by an owner) when you checked, and is now Broken chain."])

    def test_only_the_ledger_moved(self):
        c = self.confirm(self.staff())
        self.take(self.confirm(self.taking()))
        self.press(self.confirm(self.form(ld.LOAD)))
        self.assertEqual(self.press(c), {"result": "signed"})
        self.assertEqual([e["action"] for e in self.added()], ["revoke", "sign", "sign"])

    def test_the_date_and_the_signer(self):
        c, tomorrow = self.confirm(self.staff()), dt.date.today() + dt.timedelta(1)
        with mock.patch.object(lineage_signing, "this_day", return_value=tomorrow):
            self.assertEqual(self.said(c), [f"The date changed: it is now {ld.day_words(tomorrow.isoformat())}."])
        c = self.confirm(self.staff())
        with mock.patch("countersign_core.identity.GitSigners.current", return_value=fd.WHO[fd.ANALYST]):
            said = self.said(c)
        self.assertIn("The person or the role that signs on this computer is another one now.", said)
        self.assertNotIn("Contoso Analyst", json.dumps(said))


class SignAgain(Decided):
    def test_a_link_whose_table_is_gone_opens_with_that_answer_marked(self):
        old = self.again(*CUSTOMERS)
        self.assertEqual((old["kind"], old["words"]), (ld.LINK, "The nightly job copies the staging table into this one"))
        self.assertEqual([s["name"] for s in old["sources"]], ["staging.stg_customers"])
        wrong, = old["wrong"]
        self.assertEqual(wrong, {"field": "sources", "words": "Sales warehouse has no table called staging.stg_customers"})
        self.assertTrue(old["remarks"])
        self.assertNotIn("wh:", json.dumps(old))
        form = self.form(ld.LINK, words=old["words"], sources=[s["id"] for s in old["sources"]], place=old["place"])
        answer = self.review(form)
        self.assertEqual((answer["problems"], answer["confirm"]), ([wrong], None))          # sent as it was, it is refused beside the same field
        self.assertEqual(self.press(self.confirm({**form, "sources": [self.source("landing.orders")]})), {"result": "signed"})
        self.assertEqual(self.table(*CUSTOMERS)["decision"], "by an owner")

    def test_one_signed_a_year_ago_is_confirmed_as_it_was(self):
        fd.sign(self.project, "price-list", now=dt.datetime.now().astimezone() - dt.timedelta(365), words=TILL)
        self.app.session._forget()
        found = self.decision(*PRICES)
        self.assertEqual((found["counts"], found["again"], found["here"]), (True, [], True))
        old = self.again(*PRICES)
        self.assertEqual((old["words"], old["wrong"], old["remarks"]), (TILL, [], [ld.CONFIRM]))
        c = self.confirm({"table": self.ids[PRICES], "kind": old["kind"], "place": old["place"], "sources": [s["id"] for s in old["sources"]], "words": old["words"]})
        self.assertIn("signing again says they are still true", c["notes"][0])
        self.assertEqual(self.press(c), {"result": "signed"})
        self.assertIsNone(self.decision(*PRICES)["again"])

    def test_an_exception_that_ends_soon_asks_for_a_later_day(self):
        self.press(self.confirm(self.staff(until=(dt.date.today() + dt.timedelta(3)).isoformat())))
        old = self.again("Contoso Stores", "Staff Uploads")
        self.assertEqual((old["words"], [w["field"] for w in old["wrong"]], old["remarks"]), (WORDS, ["until"], ["it ends soon"]))
        self.assertEqual(old["until"], (dt.date.today() + dt.timedelta(3)).isoformat())

    def test_a_team_that_is_gone_is_asked_for_again(self):
        self.press(self.confirm(self.form(ld.LOAD)))
        with changed(self.project.settings, self.project.settings.read_text(encoding="utf-8")):
            put(self.project, "lineage.decisions.teams", {"Stores team": [fd.OWNER]})
            old = self.again(*CUSTOMERS)
        self.assertEqual((old["team"], old["source_kind"], [w["field"] for w in old["wrong"]]), ("", "scheduled job", ["team"]))

    def test_a_definition_that_can_t_be_used_opens_an_empty_form(self):
        with mock.patch.object(lineage_signing, "_signed_text", return_value=(None, "its stored definition is missing")):
            old = lineage_signing.old_answers(lineage_signing.load(self.project), self.item("price_list"))
        self.assertEqual((old.wish.words, old.sources, old.wrong), ("", (), ()))


if __name__ == "__main__":
    unittest.main()
