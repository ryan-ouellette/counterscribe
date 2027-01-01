"""Signing on the screens in a real browser (web app, commit 4), on a practice copy of the tests' own: the three forms, the confirm step, Sign, and
what the page says when it isn't signed or when nobody can tell."""

from __future__ import annotations

import datetime as dt
import json
import re
import unittest
from unittest import mock

from playwright.sync_api import expect

from tests.fake_decisions import put
from tests.test_web_screens import HOLD, LAPTOP, NARROW, ZOOMED, Browser
from tests.web_server import changed, serving

from countersign_core import signing
from countersign_core.ledger import LedgerError
from countersign_core.lineage_decision import day_words
from countersign_core.lineage_draw import PALETTE
from countersign_core.lineage_screens import DECIDE
import reviews  # in scripts/web_app, which web_server puts on the path

LINK, EXPLAIN, ACCEPT = "Add the missing link", "Explain how it's loaded", "Accept as an exception"
REASON = "The stores send this by hand until the new system starts"
SIGN = "/api/lineage/sign"
rgb = lambda name: "rgb({}, {}, {})".format(*bytes.fromhex(PALETTE[name][1:]))
OFF, READY = (rgb("page"), "dashed"), (rgb("brand"), "solid")                             # how a button that can't be used looks, and Sign when it can


class Signer(Browser):
    """Every test starts from the same ledger. The tests of withdrawing use it too."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ledger = cls.copy.project.root / "governance" / "signoffs.jsonl"
        cls.before = cls.ledger.read_bytes()

    def setUp(self):
        super().setUp()
        self.addCleanup(self.app.session._forget)
        self.addCleanup(self.ledger.write_bytes, self.before)

    # ---- helpers. Each one waits for what its last click brings up

    def decide(self, page):
        return page.locator("section.card").filter(has=page.get_by_role("heading", level=2, name="Decide", exact=True))

    def staff(self, page=None, **options):
        page = page or self.page(**options)
        self.open_table(page, "Contoso Stores", "Staff Uploads")
        return page

    def open_form(self, page, name: str):
        self.decide(page).get_by_role("button", name=name).click()
        expect(self.decide(page).get_by_role("heading", level=3, name=name)).to_be_focused()
        return self.decide(page)

    def fill_exception(self, page, words: str = REASON, days: int = 30):
        form = self.open_form(page, ACCEPT)
        form.get_by_label("Reason").fill(words)
        form.get_by_label("Accept until").fill((dt.date.today() + dt.timedelta(days)).isoformat())
        return form

    def go_on(self, page) -> None:
        self.decide(page).get_by_role("button", name="Continue").click()
        expect(page.get_by_role("heading", name=re.compile("^You are about to sign an? "))).to_be_focused()

    def confirm(self, page, name: str = "Staff Uploads") -> None:
        page.get_by_label("I have checked this, and I am signing it.").check()
        page.get_by_label("Type the table's name to sign").fill(name)
        expect(page.get_by_role("button", name="Sign", exact=True)).to_have_attribute("aria-disabled", "false")

    def sign(self, page) -> None:
        page.get_by_role("button", name="Sign", exact=True).click()

    def ready_to_sign(self, **options):
        page = self.staff(**options)
        self.fill_exception(page)
        self.go_on(page)
        self.confirm(page)
        return page

    def look(self, button) -> tuple[str, str]:
        return tuple(button.evaluate("b => { const s = getComputedStyle(b); return [s.backgroundColor, s.borderTopStyle] }"))

    def signed(self) -> int:
        return len(self.ledger.read_bytes()[len(self.before):].splitlines())

    def sent(self) -> int:
        return sum(u.endswith(SIGN) for u in self.asked)


class SignScreens(Signer):
    # ---- from a form to every screen

    def test_an_explanation_with_the_keyboard_alone(self):
        page = self.page()
        self.open_table(page, "Contoso Sales", "Customers")
        self.decide(page).get_by_role("button", name=EXPLAIN).focus()
        page.keyboard.press("Enter")
        expect(self.decide(page).get_by_role("heading", level=3, name=EXPLAIN)).to_be_focused()
        for text in ("A nightly job loads new customers", "scheduled job", "Sales team"):
            page.keyboard.press("Tab")
            page.keyboard.type(text)
        page.keyboard.press("Tab")
        expect(page.get_by_role("button", name="Continue")).to_be_focused()
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", name="You are about to sign an explanation")).to_be_focused()
        expect(self.decide(page)).to_contain_text("How dbo.Customer in Sales warehouse is loaded, in the owner's words: \"A nightly job loads new customers\"")
        expect(self.decide(page)).to_contain_text("team: Sales team")
        page.keyboard.press("Tab")
        page.keyboard.press("Space")
        page.keyboard.press("Tab")
        page.keyboard.type("Customers")
        page.keyboard.press("Tab")
        expect(page.get_by_role("button", name="Sign", exact=True)).to_be_focused()
        page.keyboard.press("Enter")
        result = page.get_by_role("status").filter(has_text="Signed.")
        expect(result).to_be_focused()
        expect(result).to_have_text("Signed. Customers is now: Declared source, by an owner.")
        self.assertEqual(self.signed(), 1)

    def test_a_link_is_signed_and_seen_on_every_screen(self):
        page = self.page()
        self.open_table(page, "Contoso Sales", "Customers")
        form = self.open_form(page, LINK)
        expect(form.locator(".choices li").first).to_be_visible()
        form.get_by_label("Find a table").fill("landing.orders")
        expect(form.locator(".choices li")).to_have_count(1)
        form.get_by_label("landing.orders in Sales warehouse").check()
        expect(form.get_by_role("list", name="Picked")).to_contain_text("landing.orders in Sales warehouse")
        form.get_by_label("Note").fill("The nightly job copies new customers from the orders")
        self.accessible(page)
        self.go_on(page)
        rows = self.decide(page).get_by_role("table").get_by_role("row")
        expect(rows).to_have_text(["What changesNowAfter", "Contoso Sales / CustomersBroken chainDeclared sourceBy an owner",
                                   "Contoso Supply / Sales CustomersBroken chainDeclared sourceBy an owner"])
        expect(self.decide(page)).to_contain_text("Signing as Contoso Owner, Business Owner.")
        self.confirm(page, "Customers")
        self.sign(page)
        expect(page.get_by_role("status").filter(has_text="Customers is now: Declared source, by an owner.")).to_be_focused()
        expect(page.locator(".facts")).to_contain_text("Declared source")
        self.accessible(page)
        page.locator("nav").get_by_role("link", name="Coverage").click()
        row = page.get_by_role("row").filter(has=page.get_by_role("rowheader", name="Customers", exact=True))
        expect(row).to_contain_text("Declared source")
        expect(row).to_contain_text("By an owner")
        self.show_map(page, "Contoso Sales")
        expect(page.get_by_role("link", name=re.compile("^Customers, Declared source"))).to_have_count(1)
        self.go(page, "Decisions")
        expect(page.get_by_role("heading", level=2)).to_have_text(["In use (4)"])
        self.assertEqual((self.signed(), self.trouble), (1, []))

    def test_an_exception_keeps_the_table_failed(self):
        page = self.ready_to_sign()
        self.accessible(page)
        self.sign(page)
        expect(page.get_by_role("status").filter(has_text=re.compile("Staff Uploads is now: Broken chain, accepted until "))).to_be_focused()
        self.accessible(page)
        self.assertEqual(self.signed(), 1)
        page.get_by_role("button", name="Read again").click()                            # the message goes, and the result stays
        expect(page.locator(".facts")).to_contain_text("Accepted until")
        expect(page.get_by_text("Signed.", exact=True)).to_have_count(0)

    def test_to_do_points_to_decide_and_has_no_buttons_of_its_own(self):
        page = self.staff()
        todo = page.locator("section.card").filter(has=page.get_by_role("heading", level=2, name="To do"))
        expect(todo).not_to_contain_text("docs/lineage_decisions.md")
        expect(todo.locator(".problem").first).to_have_text(DECIDE)
        expect(todo.get_by_role("button")).to_have_count(0)
        expect(page.get_by_role("button", name=ACCEPT)).to_have_count(1)

    # ---- the form

    def test_problems_are_beside_their_fields_and_take_the_keyboard_there(self):
        page = self.staff()
        form = self.fill_exception(page, "short", 400)
        form.get_by_role("button", name="Continue").click()
        expect(form.get_by_role("heading", name="There are 2 problems")).to_be_focused()
        self.accessible(page)
        reason = form.get_by_label("Reason")
        expect(reason).to_have_attribute("aria-invalid", "true")
        expect(reason).to_have_accessible_description(re.compile("must be 10 to 300 characters"))
        expect(form.get_by_label("Accept until")).to_have_accessible_description(re.compile("must be from tomorrow to"))
        form.get_by_role("button", name=re.compile("^Reason:")).click()
        expect(reason).to_be_focused()
        self.assertEqual(reason.input_value(), "short")                                  # nothing typed is lost
        reason.fill(f"  {REASON}  ")                                                     # spaces at the ends aren't a person's mistake
        form.get_by_label("Accept until").fill((dt.date.today() + dt.timedelta(5)).isoformat())
        self.go_on(page)

    def test_correcting_a_field_takes_its_problem_away_and_leaves_the_others(self):
        page = self.staff(size=NARROW)
        form = self.fill_exception(page, "short", 400)
        form.get_by_role("button", name="Continue").click()
        expect(form.get_by_role("heading", name="There are 2 problems")).to_be_focused()
        last = day_words((dt.date.today() + dt.timedelta(90)).isoformat())
        said = f"the end date must be from tomorrow to {last}, at most 90 days from today"
        expect(form.locator(".notice li")).to_have_text([re.compile("^Reason: "), f"Accept until: {said}"])
        expect(form).to_contain_text(f"to {last}. It ends at")                            # the hint writes the date the same way
        self.assertEqual(form.locator(".notice li").first.evaluate("e => [getComputedStyle(e).alignItems, getComputedStyle(e, '::before').content]"),
                         ["baseline", '"\u2022"'])                                          # each bullet is beside the first row of its problem
        reason, until = form.get_by_label("Reason"), form.get_by_label("Accept until")
        reason.press("End")
        reason.press_sequentially(" one")
        expect(form.get_by_role("heading", name="There is 1 problem")).to_be_visible()
        expect(reason).to_be_focused()                                                   # typing goes on where it was
        expect(reason).to_have_value("short one")
        expect(reason).not_to_have_attribute("aria-invalid", "true")
        expect(form.locator(".notice li")).to_have_text([f"Accept until: {said}"])
        expect(until).to_have_accessible_description(re.compile("must be from tomorrow to"))
        until.fill((dt.date.today() + dt.timedelta(5)).isoformat())
        expect(form.locator(".notice, .wrong")).to_have_count(0)
        form.get_by_role("button", name="Continue").click()                              # and the service still judges what is there now
        expect(form.get_by_role("heading", name="There is 1 problem")).to_be_focused()

    def test_nothing_written_is_lost_by_reading_again_or_looking_at_another_form(self):
        page = self.page()
        self.open_table(page, "Contoso Sales", "Customers")
        self.fill_exception(page)
        self.open_form(page, EXPLAIN).get_by_label("How it's loaded").fill("A nightly job loads it")
        page.get_by_role("button", name="Read again").click()
        expect(page.get_by_role("heading", level=1)).to_be_focused()
        expect(self.decide(page).get_by_label("How it's loaded")).to_have_value("A nightly job loads it")
        expect(page.get_by_role("heading", level=1)).to_be_focused()                     # the form came back without taking the keyboard's place
        self.open_form(page, ACCEPT)
        expect(self.decide(page).get_by_label("Reason")).to_have_value(REASON)
        self.decide(page).get_by_role("button", name="Cancel").click()
        expect(self.decide(page).get_by_role("button", name=ACCEPT)).to_be_focused()
        self.open_form(page, ACCEPT)
        expect(self.decide(page).get_by_label("Reason")).to_have_value("")               # cancelled on purpose

    def test_a_form_that_can_t_be_checked_says_so_and_keeps_its_text(self):
        page = self.staff()
        form = self.fill_exception(page)
        page.route("**/api/lineage/reviews", lambda route: route.abort())
        form.get_by_role("button", name="Continue").click()
        expect(form.get_by_role("alert")).to_contain_text("It couldn't be checked. The app isn't answering.")
        expect(form.get_by_label("Reason")).to_have_value(REASON)

    def test_at_most_ten_tables_can_be_picked(self):
        page = self.page()
        self.open_table(page, "Contoso Sales", "Customers")
        form = self.open_form(page, LINK)
        boxes = form.locator(".choices input")
        expect(boxes.nth(10)).to_be_visible()
        for i in range(10):
            boxes.nth(i).check()
        expect(form.get_by_role("list", name="Picked").get_by_role("listitem")).to_have_count(10)
        expect(boxes.nth(10)).to_be_disabled()
        form.get_by_role("list", name="Picked").get_by_role("button").first.click()
        expect(form.get_by_label("Find a table")).to_be_focused()
        expect(boxes.nth(10)).to_be_enabled()

    # ---- the confirm step

    def test_sign_waits_for_the_tick_and_the_name_and_says_so(self):
        page = self.staff()
        self.fill_exception(page)
        self.go_on(page)
        sign = page.get_by_role("button", name="Sign", exact=True)
        expect(sign).to_have_accessible_description("To sign: tick the box, and type Staff Uploads.")
        self.accessible(page)
        for size in (LAPTOP, NARROW, ZOOMED):                                             # it looks it at every width, with the mouse on it or away
            page.set_viewport_size(size)
            for x_y in (None, {"x": 5, "y": 5}):
                page.mouse.move(0, 0) if x_y is None else sign.hover(force=True, position=x_y)
                self.assertEqual(self.look(sign), OFF, (size["width"], x_y))
        page.set_viewport_size(LAPTOP)
        name = page.get_by_label("Type the table's name to sign")
        name.fill("staff uploads")
        expect(sign).to_have_accessible_description("To sign: tick the box, and type Staff Uploads.")
        name.press("Enter")
        sign.click(force=True)                                                            # force: the test's own click would wait for a button that is ready
        page.get_by_label("I have checked this").check()
        expect(sign).to_have_accessible_description("To sign: type Staff Uploads.")
        sign.click(force=True)
        expect(sign).to_have_attribute("aria-disabled", "true")
        self.assertEqual((self.sent(), self.signed()), (0, 0))
        name.fill("Staff Uploads")
        expect(sign).to_have_attribute("aria-disabled", "false")
        page.mouse.move(0, 0)
        self.assertEqual(self.look(sign), READY)

    def test_cancel_goes_back_to_the_form_with_its_text(self):
        page = self.ready_to_sign()
        page.get_by_role("button", name="Cancel").click()
        expect(self.decide(page).get_by_role("heading", level=3, name=ACCEPT)).to_be_focused()
        expect(self.decide(page).get_by_label("Reason")).to_have_value(REASON)
        self.assertEqual((self.sent(), self.signed()), (0, 0))

    def test_the_confirm_step_in_a_narrow_window_and_at_400_percent(self):
        for size in (NARROW, ZOOMED):
            with self.subTest(size["width"]):
                page = self.staff(size=size)
                self.fill_exception(page)
                self.accessible(page)
                self.go_on(page)
                self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), size["width"])
                self.accessible(page)

    # ---- when it isn't signed

    def test_changed_facts_are_shown_again_and_need_a_new_tick(self):
        page, other = self.ready_to_sign(), self.staff()                                      # two windows on the same table
        self.fill_exception(other, "The uploads move to a shared place in the spring")
        self.go_on(other)
        self.confirm(other)
        self.sign(other)
        expect(other.get_by_role("status").filter(has_text="Signed. Staff Uploads is now")).to_be_focused()
        self.sign(page)
        expect(page.get_by_role("alert")).to_have_text(re.compile("^Someone signed this decision in the meantime. Nothing was signed for you."))
        expect(page.get_by_role("heading", name="You are about to sign an exception")).to_be_focused()
        expect(page.get_by_label("I have checked this")).not_to_be_checked()
        expect(page.get_by_label("Type the table's name to sign")).to_have_value("")
        self.accessible(page)
        self.assertEqual(self.signed(), 1)
        self.confirm(page)
        self.sign(page)
        expect(page.get_by_role("status").filter(has_text="Signed. Staff Uploads is now")).to_be_focused()
        self.assertEqual(self.signed(), 2)

    def test_facts_that_no_longer_allow_it_go_back_to_the_form(self):
        page, settings = self.ready_to_sign(), self.copy.project.settings
        with changed(settings, settings.read_text(encoding="utf-8")):
            put(self.copy.project, "lineage.decisions.exception_max_days", 5)
            self.sign(page)
            expect(page.get_by_role("heading", name="There is 1 problem")).to_be_focused()
            expect(page.get_by_role("alert")).to_have_text("Nothing was signed, because the facts changed. It can't be signed as it is any more. The reason is below.")
            expect(self.decide(page).get_by_label("Reason")).to_have_value(REASON)
        self.assertEqual(self.signed(), 0)

    def test_an_old_check_can_be_made_again(self):
        page, kept = self.ready_to_sign(), self.app.session._reviews
        later = kept._clock() + reviews.MINUTES * 60 + 60
        with mock.patch.object(kept, "_clock", lambda: later):
            self.sign(page)
            expect(page.get_by_role("heading", name="This check is more than 10 minutes old. Nothing was signed.")).to_be_focused()
            self.accessible(page)
        page.get_by_role("button", name="Check again").click()
        expect(page.get_by_role("heading", name="You are about to sign an exception")).to_be_focused()
        self.assertEqual(self.signed(), 0)

    def test_a_ledger_that_refuses_is_said_in_plain_words(self):
        page = self.ready_to_sign()
        with mock.patch.object(signing, "commit", side_effect=LedgerError("planted")):
            self.sign(page)
            expect(page.get_by_role("heading", name="Nothing was signed. The ledger refused it.")).to_be_focused()
        expect(page.locator("main")).not_to_contain_text("planted")

    # ---- when the answer never comes. It is forced: the browser holds the answer until the test lets it go or fail

    def lost(self, page) -> None:
        self.holding(page, SIGN)
        self.sign(page)
        self.held(page, 1)

    def test_a_lost_answer_is_looked_up_and_never_sent_again(self):
        page = self.ready_to_sign(script=HOLD)
        self.lost(page)
        expect(page.get_by_role("button", name="Signing…")).to_have_attribute("aria-disabled", "true")
        page.get_by_role("button", name="Signing…").click(force=True)                              # a second press does nothing
        page.evaluate("window.held[0].fail()")
        expect(page.get_by_role("status").filter(has_text="Signed. Staff Uploads is now")).to_be_focused()
        self.assertEqual((self.sent(), self.signed()), (1, 1))

    def test_when_it_can_t_be_looked_up_the_page_says_that_nobody_knows(self):
        page = self.ready_to_sign(script=HOLD)
        self.lost(page)
        page.route("**/api/lineage/reviews/look", lambda route: route.abort())
        page.evaluate("window.held[0].fail()")
        expect(page.get_by_role("heading", name="We don't know if this was signed.")).to_be_focused()
        expect(self.decide(page)).to_contain_text("The app isn't answering.")
        expect(self.decide(page).get_by_text("Signed.", exact=True)).to_have_count(0)
        expect(page.get_by_role("link", name="Open Decisions")).to_be_visible()
        self.accessible(page)
        page.unroute("**/api/lineage/reviews/look")
        page.get_by_role("button", name="Look again").click()
        expect(page.get_by_role("status").filter(has_text="Signed. Staff Uploads is now")).to_be_focused()
        self.assertEqual((self.sent(), self.signed()), (1, 1))

    def test_a_request_that_never_arrived_can_be_checked_again(self):
        page = self.ready_to_sign()
        page.route(f"**{SIGN}", lambda route: route.abort())
        self.sign(page)
        expect(page.get_by_role("heading", name="It wasn't signed. Nothing was written.")).to_be_focused()
        self.accessible(page)
        page.get_by_role("button", name="Check again").click()
        expect(page.get_by_role("heading", name="You are about to sign an exception")).to_be_focused()
        self.assertEqual((self.sent(), self.signed()), (1, 0))

    def test_a_new_status_that_can_t_be_worked_out_doesn_t_hide_that_it_was_signed(self):
        page = self.ready_to_sign()
        page.route("**/api/lineage/tables/*", lambda route: route.fulfill(status=503, content_type="application/json", body=json.dumps({"problem": "made up"})))
        self.sign(page)
        expect(page.get_by_role("status").filter(has_text="Signed. Its new status couldn't be worked out.")).to_be_visible()
        expect(page.get_by_role("alert")).to_contain_text("Lineage couldn't be worked out")
        self.assertEqual(self.signed(), 1)

    # ---- the real project

    def test_the_real_project_offers_no_form(self):
        with serving(self.copy.project) as app:
            page = self.page(url=app.url)
            self.open_table(page, "Contoso Sales", "Customers")
            for name in (LINK, EXPLAIN, ACCEPT):
                button = page.get_by_role("button", name=name)
                expect(button).to_have_count(1)
                expect(button).to_have_accessible_description(re.compile("People don.t sign in to it yet"))
                button.click(force=True)
            expect(self.decide(page).get_by_role("heading", level=3)).to_have_count(0)
            expect(page.get_by_role("textbox")).to_have_count(0)
        self.assertEqual([u for u in self.asked if "reviews" in u or u.endswith(SIGN)], [])


if __name__ == "__main__":
    unittest.main()
