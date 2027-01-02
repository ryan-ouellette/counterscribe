"""The Descriptions screens in a real browser (demo screens, commit 1). SHOTS: a folder for pictures, set by whoever wants them, and otherwise none."""

from __future__ import annotations

import datetime as dt
import re
import unittest
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.support import ROOT
from tests.test_description_screens import AMOUNT, NO_DRAFT, PURPOSE, which
from tests.test_practice import not_a_test_run
from tests.test_web_screens import LAPTOP, NARROW, ZOOMED, Browser, open_browser
from tests.waiting import each, fits, settled
from tests.web_server import serving

from countersign_core import description_screens as ds, practice
from countersign_core.project import Project

SHOTS: Path | None = None


class Pages(Browser):
    def open(self, where: str = "", size=LAPTOP, heading: str = "Descriptions", app=None, **more):
        page = self.page(size, f"{(app or self.app).url}/#/descriptions{where}", ready=False, **more)
        page.get_by_role("heading", level=1, name=heading, exact=True).wait_for()
        return page

    def item(self, gap, size=LAPTOP):
        return self.open(f"/{which(gap)}", size, gap[2])

    def shot(self, page, name: str) -> None:
        if SHOTS:
            settled(page).screenshot(path=SHOTS / f"{name}.png", full_page=True)

    def fits(self, page) -> None:
        fits(page)


class DescriptionPages(Pages):
    def test_the_ten_and_a_best_guess_looks_like_one(self):
        page = self.open()
        rows = page.get_by_role("table").locator("tbody tr")
        expect(rows).to_have_count(10)
        expect(page.locator(".filters select").first).to_have_value(ds.model_id("fec-practice"))
        expect(page.get_by_role("region", name="FEC Practice in numbers").get_by_role("listitem")).to_have_text(
            ["10 · Needs a description", "37 · Has one, nobody signed it here", "0 · Signed and in the model"])
        expect(rows.filter(has_text="Best guess")).to_have_count(4)
        expect(rows.filter(has_text="Draft ready")).to_have_count(4)
        self.accessible(page)
        self.shot(page, "1-the-ten-that-need-a-description")
        self.assertEqual(self.trouble, [])

    def test_the_menu_and_the_way_back(self):
        page = self.page()
        page.locator("nav").get_by_role("link", name="Models").click()
        page.get_by_role("heading", level=1, name="Descriptions").wait_for()
        expect(page.get_by_role("heading", level=1)).to_be_focused()
        expect(page).to_have_title("Descriptions | Counterscribe")
        page.get_by_label("Kind").select_option("measure")
        expect(page.get_by_role("table").locator("tbody tr")).to_have_count(3)
        page.get_by_role("link", name="Share of Spending Opposing").click()
        page.get_by_role("heading", level=1, name="Share of Spending Opposing").wait_for()
        expect(page.locator("nav a[aria-current=page]")).to_have_text("Models")
        page.get_by_role("link", name="Back to the list").click()
        expect(page.get_by_role("table").locator("tbody tr")).to_have_count(3)        # as it was left
        expect(page).not_to_have_url(re.compile("Share"))

    def test_an_item_based_on_dbt(self):
        page = self.item(AMOUNT)
        expect(page.locator("main")).to_contain_text("Dollar amount of this expenditure.")
        expect(page.locator("main")).to_contain_text("This draft was made earlier, on 15 Dec 2026, for the model FEC.")
        expect(page.get_by_text("Best guess.")).to_have_count(0)
        page.get_by_text("What was sent to Gemini").click()
        expect(page.get_by_text("Never sent: data, queries, connections or people.")).to_be_visible()
        self.accessible(page)
        self.shot(page, "2-an-item-based-on-dbt")

    def test_times_are_where_the_person_looking_is(self):
        """A draft made late in the evening in UTC was made the next day in Tokyo."""
        at = dt.datetime.fromisoformat(ds.item(ds.load(self.copy.project), which(AMOUNT))["drafted"]["when"])
        for self.zone, hours in (("Asia/Tokyo", 9), ("America/New_York", -5)):
            there = at + dt.timedelta(hours=hours)
            page = self.item(AMOUNT)
            day = f"{there.day} Dec 2026"
            expect(page.locator("main")).to_contain_text(f"on {day} at {there.hour % 12 or 12}:{there:%M} {there:%p}.")
            expect(page.locator("main")).to_contain_text(f"This draft was made earlier, on {day}, for the model FEC.")

    def test_a_best_guess_in_a_narrow_window(self):
        for size, name in ((LAPTOP, "3-a-best-guess"), (NARROW, "3-a-best-guess-narrow"), (ZOOMED, "")):
            page = self.item(PURPOSE, size)
            expect(page.locator(".guess")).to_contain_text("Best guess. Nothing that was sent says what this holds. Read it with care.")
            self.fits(page)
            self.accessible(page)
            if name:
                self.shot(page, name)

    def test_the_list_in_a_narrow_window(self):
        page = self.open("", NARROW)
        page.get_by_role("table").wait_for()
        self.fits(page)
        self.accessible(page)
        self.shot(page, "1-the-ten-narrow")

    def test_no_draft_and_the_next_one(self):
        page = self.item(NO_DRAFT)
        expect(page.get_by_text("There is no draft for this yet.")).to_be_visible()
        page.get_by_role("link", name="Next to describe").click()
        expect(page.get_by_role("heading", level=1)).not_to_have_text(NO_DRAFT[2])
        expect(page).to_have_url(re.compile(r"#/descriptions/[0-9a-f]{12}$"))

    def test_what_can_t_be_done_says_why(self):
        page = self.open()
        page.get_by_role("combobox", name="Model").select_option(label="Contoso Sales")
        page.get_by_label("Show").select_option("all")
        page.get_by_role("table", name="Items of Contoso Sales").locator("tbody a").first.click()
        for button in each(page.locator(".blocked").get_by_role("button")):
            expect(button).to_have_attribute("aria-disabled", "true")
            expect(button).to_have_accessible_description(re.compile("only the descriptions of FEC Practice"))

    def test_nothing_matches_and_an_address_that_isn_t_there(self):
        page = self.open()
        page.get_by_label("Find").fill("nothing is called this")
        expect(page.get_by_text("Nothing matches.")).to_be_visible()
        page.get_by_role("button", name="Show all").click()
        expect(page.get_by_role("table").locator("tbody tr")).to_have_count(47)
        page = self.open(f"/{'0' * 12}", heading="This item isn't here")
        expect(page.get_by_text(ds.NO_ITEM)).to_be_visible()
        self.accessible(page)


class OnTheRealProject(Pages):
    """The same screens on this project: everything is signed, and nothing can be done here."""

    @classmethod
    def setUpClass(cls):
        cls.project = Project(ROOT)
        cls.app = cls.enterClassContext(serving(cls.project))
        cls.browser = open_browser(cls.enterClassContext(sync_playwright()))
        cls.addClassCleanup(cls.browser.close)

    def test_signed_and_only_read(self):
        ledger = ROOT / "governance/signoffs.jsonl"
        before = ledger.read_bytes()
        page = self.open()
        page.locator(".filters select").first.select_option(label="FEC")
        expect(page.get_by_text("Everything in this model has a description.")).to_be_visible()
        page.get_by_label("Show").select_option("signed")
        expect(page.get_by_role("status").filter(has_text="47 items shown")).to_be_visible()
        expect(page.get_by_text("Reading the models…")).to_have_count(0)
        expect(page.get_by_text("Listing the items…")).to_have_count(0)
        self.accessible(page)
        self.shot(page, "10-the-real-project-list")
        page.get_by_role("table").get_by_role("link", name="purpose", exact=True).click()
        page.get_by_role("heading", level=1, name="purpose", exact=True).wait_for()
        expect(page.get_by_text("Signed and in the model")).to_be_visible()
        buttons = page.locator(".blocked").get_by_role("button")
        for button in each(buttons):
            expect(button).to_have_attribute("aria-disabled", "true")
        expect(page.locator(".blocked")).to_contain_text("only read")
        does = re.compile("Save|Reject|Prove|Sign|Change")
        expect(page.get_by_role("button", name=does)).to_have_count(buttons.filter(has_text=does).count())           # none but the ones that say why they can't be used
        buttons.last.focus()
        sent = len(self.asked)
        page.keyboard.press("Enter")
        self.assertEqual(len(self.asked), sent)
        self.assertEqual([r for r in self.asked if "/api/" in r and "descriptions" not in r and "session" not in r], [])
        self.assertEqual(ledger.read_bytes(), before)
        self.accessible(page)
        self.shot(page, "10-the-real-project-item")


if __name__ == "__main__":
    unittest.main()
