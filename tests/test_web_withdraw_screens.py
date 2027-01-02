"""Withdrawing and signing again on the screens in a real browser (web app, commit 5), on a practice copy of the tests' own."""

from __future__ import annotations

import datetime as dt
import re
import unittest
from unittest import mock

from playwright.sync_api import expect

from tests import fake_decisions as fd
from tests.test_web_screens import HOLD, NARROW, ZOOMED
from tests.test_web_sign_screens import ACCEPT, EXPLAIN, LINK, REASON, Signer
from tests.waiting import each
from tests.web_server import changed, serving

from countersign_core import signing
from countersign_core.ledger import LedgerError
from countersign_core.lineage_decision import CONFIRM
from countersign_core.lineage_screens import DECIDE

WITHDRAW = "/api/lineage/withdraw"
WHY = "The job was switched off last month"
CHANGE, AGAIN = "Change the link", "Sign this link again"
PRICES, CUSTOMERS = ("Contoso Stores", "Price List"), ("Contoso Sales", "Customers")


class WithdrawScreens(Signer):
    # ---- helpers. Each one waits for what its last click brings up

    def sent(self) -> int:
        return sum(u.endswith(WITHDRAW) for u in self.asked)

    def card(self, page, about: str):
        return page.locator(".said").filter(has=page.get_by_text(re.compile(f"^(Link|Explanation|Exception): .*{re.escape(about)}", re.I))).first

    def ask(self, card) -> None:
        card.get_by_role("button", name=re.compile("^Withdraw the ")).click()
        expect(card.get_by_role("heading", level=3, name=re.compile("^Withdraw the "))).to_be_focused()

    def reason(self, page, card, words: str = WHY) -> None:
        self.ask(card)
        card.get_by_label("Reason").fill(words)
        card.get_by_role("button", name="Continue").click()
        expect(page.get_by_role("heading", name=re.compile("^You are about to withdraw an? "))).to_be_focused()

    def agree(self, page, name: str) -> None:
        page.get_by_label("I have checked this, and I am withdrawing it.").check()
        page.get_by_label("Type the table's name to withdraw").fill(name)
        expect(self.button(page)).to_have_attribute("aria-disabled", "false")

    def button(self, page):
        return page.get_by_role("button", name="Withdraw", exact=True)

    def prices(self, page=None, **options):
        page = page or self.page(**options)
        self.open_table(page, *PRICES)
        return page, self.card(page, "PRICE_LIST")

    def ready(self, **options):
        page, card = self.prices(**options)
        self.reason(page, card)
        self.agree(page, "Price List")
        return page

    def result(self, page, words: str):
        found = page.get_by_role("status").filter(has_text=words)
        expect(found).to_be_focused()
        return found

    # ---- withdrawing

    def test_with_the_keyboard_alone(self):
        page, card = self.prices()
        card.get_by_role("button", name=re.compile("^Withdraw the ")).focus()
        page.keyboard.press("Enter")
        expect(card.get_by_role("heading", level=3, name=re.compile("^Withdraw the link for "))).to_be_focused()
        page.keyboard.press("Tab")
        page.keyboard.type(WHY)
        page.keyboard.press("Tab")
        expect(page.get_by_role("button", name="Continue")).to_be_focused()
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", name="You are about to withdraw a link")).to_be_focused()
        expect(card).to_contain_text(f'Reason for withdrawing it: "{WHY}"')
        expect(card).to_contain_text("Withdrawing as Contoso Owner, Business Owner.")
        page.keyboard.press("Tab")
        page.keyboard.press("Space")
        page.keyboard.press("Tab")
        page.keyboard.type("Price List")
        page.keyboard.press("Tab")
        expect(self.button(page)).to_be_focused()
        page.keyboard.press("Enter")
        expect(self.result(page, "Withdrawn.")).to_have_text("Withdrawn. Price List is now: Broken chain.")
        self.assertEqual(self.signed(), 1)

    def test_every_step_on_a_table_s_page_and_every_screen_after_it(self):
        page, card = self.prices()
        self.accessible(page)
        self.ask(card)
        self.accessible(page)
        card.get_by_label("Reason").fill("short")
        card.get_by_role("button", name="Continue").click()
        expect(card.get_by_role("heading", name="There is 1 problem")).to_be_focused()
        expect(card.get_by_label("Reason")).to_have_accessible_description(re.compile("must be 10 to 300 characters"))
        self.accessible(page)
        card.get_by_label("Reason").fill(WHY)
        expect(card.locator(".notice, .wrong")).to_have_count(0)
        card.get_by_role("button", name="Continue").click()
        expect(page.get_by_role("heading", name="You are about to withdraw a link")).to_be_focused()
        expect(card.get_by_role("table").get_by_role("row")).to_have_text(["What changesNowAfter", "Contoso Stores / Price ListDeclared sourceBy an ownerBroken chain"])
        expect(self.button(page)).to_have_accessible_description("To withdraw: tick the box, and type Price List.")
        self.accessible(page)
        self.button(page).click(force=True)                                               # force: the test's own click would wait for a button that is ready
        self.assertEqual((self.sent(), self.signed()), (0, 0))
        self.agree(page, "Price List")
        self.button(page).click()
        self.result(page, "Withdrawn. Price List is now: Broken chain.")
        expect(self.decide(page).get_by_role("button", name=LINK)).to_be_visible()        # there is a gap to fill again
        self.accessible(page)
        self.go(page, "Decisions")
        expect(page.get_by_role("heading", level=2)).to_have_text(["Needs review (1)", "In use (2)", "Withdrawn (1)"])
        self.assertEqual((self.signed(), self.trouble), (1, []))

    def test_on_decisions(self):
        page = self.page()
        self.go(page, "Decisions")
        card = self.card(page, "dbo.Customer")
        self.reason(page, card)
        expect(card).to_contain_text("No table's status changes.")                       # it counted for nothing already
        self.accessible(page)
        self.agree(page, "Customers")
        self.button(page).click()
        self.result(page, "Withdrawn. The link for dbo.Customer in Sales warehouse counts for nothing now.")
        expect(page.get_by_role("heading", level=2)).to_have_text(["In use (3)", "Withdrawn (1)"])
        expect(page.locator("nav")).to_contain_text("Decisions (3)")
        self.accessible(page)
        page.get_by_role("button", name="Read again").click()
        expect(page.get_by_role("heading", level=2)).to_have_text(["In use (3)", "Withdrawn (1)"])
        expect(page.get_by_text("counts for nothing now.")).to_have_count(0)

    def test_in_a_narrow_window_and_at_400_percent(self):
        for size in (NARROW, ZOOMED):
            with self.subTest(size["width"]):
                page, card = self.prices(size=size)
                self.ask(card)
                self.accessible(page)
                card.get_by_label("Reason").fill(WHY)
                card.get_by_role("button", name="Continue").click()
                expect(page.get_by_role("heading", name="You are about to withdraw a link")).to_be_focused()
                self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), size["width"])
                self.accessible(page)

    def test_cancel_goes_back_one_step_at_a_time(self):
        page = self.ready()
        card = self.card(page, "PRICE_LIST")
        page.get_by_role("button", name="Cancel").click()
        expect(card.get_by_role("heading", level=3, name=re.compile("^Withdraw the link for "))).to_be_focused()
        expect(card.get_by_label("Reason")).to_have_value(WHY)
        card.get_by_role("button", name="Cancel").click()
        expect(card.get_by_role("button", name=re.compile("^Withdraw the "))).to_be_focused()
        self.ask(card)
        expect(card.get_by_label("Reason")).to_have_value("")
        self.assertEqual((self.sent(), self.signed()), (0, 0))

    def test_one_form_is_open_at_a_time_and_nothing_written_is_lost(self):
        page, card = self.prices()
        self.ask(card)
        card.get_by_label("Reason").fill(WHY)
        self.open_form(page, EXPLAIN)
        expect(card.get_by_label("Reason")).to_have_count(0)
        self.ask(card)
        expect(self.decide(page).get_by_role("heading", level=3)).to_have_count(0)
        expect(card.get_by_label("Reason")).to_have_value(WHY)
        page.get_by_role("button", name="Read again").click()
        expect(card.get_by_label("Reason")).to_have_value(WHY)
        expect(page.get_by_role("heading", level=1)).to_be_focused()

    # ---- when it isn't withdrawn

    def test_the_facts_changed(self):
        page = self.ready()
        with changed(self.copy.project.root / "fixtures/warehouse/contoso/stores/answers.json", "{"):
            self.button(page).click()
            expect(page.get_by_role("alert")).to_have_text("Nothing was withdrawn, because the facts changed. Its status was Declared source (by an owner) when you checked, "
                                                           "and is now Couldn't check.")
            expect(page.get_by_role("heading", name="You are about to withdraw a link")).to_be_focused()      # it may still be taken back, with a new tick
            expect(page.get_by_label("I have checked this")).not_to_be_checked()
            card = self.card(page, "PRICE_LIST")                                             # and its own line says the same as the note below it
            expect(card.locator("p.muted").first).to_contain_text("Can't be checked now, so it counts for nothing.")
            expect(card).to_contain_text("it counts for nothing now")
            expect(card).not_to_contain_text("In use")
            self.accessible(page)
        self.assertEqual(self.signed(), 0)

    def test_the_decision_s_own_line_is_as_new_as_the_confirm_step(self):
        page = self.page()
        self.go(page, "Decisions")
        card = self.card(page, "PRICE_LIST")
        expect(card).to_contain_text("In use.")
        with changed(self.copy.project.root / "fixtures/warehouse/contoso/stores/answers.json", "{"):
            self.reason(page, card)                                                          # nothing was refused: the first check already knows
            expect(card.locator("p.muted").first).to_contain_text("Can't be checked now, so it counts for nothing.")
        page.get_by_role("button", name="Read again").click()
        expect(self.card(page, "PRICE_LIST")).to_contain_text("In use.")
        self.assertEqual(self.signed(), 0)

    def test_one_that_someone_else_withdrew_says_so_and_can_t_be_withdrawn_twice(self):
        page, other = self.ready(), self.ready()
        self.button(other).click()
        self.result(other, "Withdrawn. Price List is now: Broken chain.")
        self.button(page).click()
        expect(page.get_by_role("alert")).to_have_text(re.compile("^Someone withdrew this decision in the meantime. Nothing was withdrawn for you."))
        card = self.card(page, "PRICE_LIST")
        expect(card).to_contain_text("Withdrawn by a Business Owner on ")
        expect(card).not_to_contain_text("In use")
        expect(card.get_by_role("button", name=re.compile("^Withdraw the "))).to_have_count(0)
        self.assertEqual(self.signed(), 1)

    def test_a_ledger_that_refuses(self):
        page = self.ready()
        with mock.patch.object(signing, "revoke", side_effect=LedgerError("planted")):
            self.button(page).click()
            expect(page.get_by_role("heading", name="Nothing was withdrawn. The ledger refused it.")).to_be_focused()
        self.accessible(page)
        expect(page.locator("main")).not_to_contain_text("planted")
        page.get_by_role("button", name="Check again").click()
        expect(page.get_by_role("heading", name="You are about to withdraw a link")).to_be_focused()

    def test_a_lost_answer_is_looked_up_and_never_sent_again(self):
        page = self.ready(script=HOLD)
        self.holding(page, WITHDRAW)
        self.button(page).click()
        self.held(page, 1)
        page.route("**/api/lineage/reviews/look", lambda route: route.abort())
        page.evaluate("window.held[0].fail()")
        expect(page.get_by_role("heading", name="We don't know if this was withdrawn.")).to_be_focused()
        self.accessible(page)
        page.unroute("**/api/lineage/reviews/look")
        page.get_by_role("button", name="Look again").click()
        self.result(page, "Withdrawn. Price List is now: Broken chain.")
        self.assertEqual((self.sent(), self.signed()), (1, 1))

    # ---- signing again, and changing one in use

    def stale(self, page) -> None:
        form = self.decide(page)
        expect(form.get_by_role("heading", level=4, name="1 answer no longer fits")).to_be_focused()
        expect(form.get_by_role("heading", level=3)).to_have_text([AGAIN])
        expect(form).to_contain_text("These are the answers signed on ")
        expect(form.get_by_label("Note")).to_have_value("The nightly job copies the staging table into this one")
        expect(form.get_by_role("list", name="Picked")).to_contain_text("staging.stg_customers")
        expect(form.get_by_label("Find a table")).to_have_accessible_description(re.compile("has no table called staging.stg_customers"))

    def test_sign_again_from_decisions_marks_the_answer_that_no_longer_fits(self):
        page = self.page()
        self.go(page, "Decisions")
        self.card(page, "dbo.Customer").get_by_role("button", name=re.compile("^Sign again ")).click()
        expect(page.get_by_role("heading", level=1, name="Customers")).to_be_visible()
        self.stale(page)
        self.accessible(page)
        form = self.decide(page)
        form.get_by_label("Find a table").fill("landing.orders")
        expect(form.locator(".choices li")).to_have_count(1)
        form.get_by_label("landing.orders in Sales warehouse").check()
        expect(form.locator(".notice, .wrong")).to_have_count(0)
        form.get_by_role("button", name="Continue").click()                               # the old table is still picked
        expect(form.get_by_role("heading", name="There is 1 problem")).to_be_focused()
        form.get_by_role("button", name="Remove staging.stg_customers").click()
        expect(form.get_by_role("list", name="Picked").get_by_role("listitem")).to_have_count(1)
        self.go_on(page)
        self.confirm(page, "Customers")
        self.sign(page)
        self.result(page, "Signed. Customers is now: Declared source, by an owner.")
        self.assertEqual(self.signed(), 1)
        page.go_back()
        expect(page.get_by_role("heading", level=2)).to_have_text(["In use (4)"])
        page.go_forward()
        expect(self.decide(page).get_by_role("button", name=CHANGE)).to_be_visible()
        expect(self.decide(page).get_by_role("heading", level=3)).to_have_count(0)        # going back and forth opens no form

    def test_sign_again_on_the_table_s_page(self):
        page = self.page()
        self.open_table(page, *CUSTOMERS)
        self.card(page, "dbo.Customer").get_by_role("button", name=re.compile("^Sign again ")).click()
        self.stale(page)
        self.decide(page).get_by_label("Note").fill("A new note that somebody typed")
        self.decide(page).get_by_role("button", name=ACCEPT).click()
        expect(self.decide(page).get_by_role("heading", level=3, name=ACCEPT)).to_be_focused()
        self.card(page, "dbo.Customer").get_by_role("button", name=re.compile("^Sign again ")).click()
        expect(self.decide(page).get_by_role("heading", level=3, name=AGAIN)).to_be_focused()
        expect(self.decide(page).get_by_label("Note")).to_have_value("A new note that somebody typed")

    def test_every_kind_has_its_own_title_after_sign_again(self):
        fd.sign(self.copy.project, "door-counts", now=dt.datetime.now().astimezone() - dt.timedelta(365), words="The door counters send their counts each night")
        fd.sign(self.copy.project, "scorecard", days=3)
        for table, title in ((("Contoso Stores", "Footfall"), "Sign this explanation again"), (("Contoso Supply", "Supplier Scorecard"), "Sign this exception again")):
            with self.subTest(title):
                page = self.page()
                self.open_table(page, *table)
                page.get_by_role("button", name=re.compile("^Sign again ")).click()
                expect(self.decide(page).get_by_role("heading", level=3)).to_have_text([title])
                self.accessible(page)

    def test_a_yearly_confirm_is_two_steps(self):
        fd.sign(self.copy.project, "price-list", now=dt.datetime.now().astimezone() - dt.timedelta(365), words="The pricing job copies the till prices every night")
        page = self.page()
        self.go(page, "Decisions")
        expect(page.get_by_role("heading", level=2)).to_have_text(["Needs review (1)", "Please confirm (1)", "In use (3)"])
        section = page.locator("section.card").filter(has=page.get_by_role("heading", level=2, name="Please confirm"))
        self.ask(section)
        expect(page.get_by_role("heading", level=3)).to_have_count(1)                     # the same decision is under In use too, and opens there no form
        section.get_by_role("button", name="Cancel").click()
        section.get_by_role("button", name=re.compile("^Sign again ")).click()
        expect(self.decide(page).get_by_role("heading", level=3, name=AGAIN)).to_be_focused()
        expect(self.decide(page)).to_contain_text(CONFIRM[1:])
        self.accessible(page)
        self.go_on(page)
        expect(self.decide(page)).to_contain_text("signing again says they are still true")
        self.confirm(page, "Price List")
        self.sign(page)
        self.result(page, "Signed. Price List is now: Declared source, by an owner.")
        self.assertEqual(self.signed(), 2)

    def test_a_link_in_use_is_changed_and_the_confirm_step_says_what_it_replaces(self):
        page, _ = self.prices()
        self.open_form(page, CHANGE)
        form = self.decide(page)
        expect(form.get_by_role("heading", level=3)).to_have_text([CHANGE])
        expect(form.get_by_label("Note")).to_have_value(re.compile("^The pricing job copies"))
        expect(form.get_by_role("list", name="Picked").get_by_role("listitem")).to_have_count(1)
        form.get_by_label("Note").fill(REASON)
        self.go_on(page)
        expect(form).to_contain_text("it replaces the link signed on ")

    def test_what_can_t_be_opened_says_so(self):
        page = self.page()
        self.open_table(page, *CUSTOMERS)
        page.route("**/again?*", lambda route: route.abort())
        self.card(page, "dbo.Customer").get_by_role("button", name=re.compile("^Sign again ")).click()
        expect(page.get_by_role("alert")).to_contain_text("What was signed couldn't be opened. The app isn't answering.")
        self.accessible(page)

    # ---- To do

    def test_to_do_leads_with_the_decision_to_review_and_folds_the_settings(self):
        page = self.page()
        self.open_table(page, *CUSTOMERS)
        todo = page.locator("section.card").filter(has=page.get_by_role("heading", level=2, name="To do"))
        expect(todo.locator(".problem").first).to_contain_text("Look again at the link signed on ")
        expect(todo.locator(".problem").nth(1)).to_have_text(DECIDE)
        expect(todo.get_by_role("button")).to_have_count(0)
        expect(self.decide(page).get_by_role("button")).to_have_text([LINK, EXPLAIN, ACCEPT])
        settings = todo.get_by_text("lineage.declared_sources").first
        expect(settings).to_be_hidden()
        todo.get_by_text("Settings that would also do it").click()
        expect(settings).to_be_visible()
        self.accessible(page)

    # ---- the real project

    def test_the_real_project_withdraws_nothing(self):
        with serving(self.copy.project) as app:
            page = self.page(url=app.url)
            self.go(page, "Decisions")
            for button in each(page.get_by_role("button", name=re.compile("^(Withdraw|Sign again) "))):
                expect(button).to_have_accessible_description(re.compile("People don.t sign in to it yet"))
                button.click(force=True)
            expect(page.get_by_role("textbox")).to_have_count(0)
        self.assertEqual([u for u in self.asked if "reviews" in u or "again?" in u or u.endswith(WITHDRAW)], [])


if __name__ == "__main__":
    unittest.main()
