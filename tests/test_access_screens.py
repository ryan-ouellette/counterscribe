"""Who sees what, in a real browser (platform plan, commit 4): the same map as two people see it, a box without a name, a person without models, and a decision
that can't be made because part of it is hidden. The people and the sign-in service are made up. SHOTS: a folder for pictures, set by whoever wants them."""

from __future__ import annotations

import dataclasses
import unittest
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests import test_proof_screens as proving
from tests.fake_ai import with_drafts
from tests.fake_oidc import PEOPLE, FakeOidc
from tests.support import ROOT
from tests.test_practice import not_a_test_run
from tests.test_web_screens import LAPTOP, NARROW, open_browser
from tests.waiting import each
from tests.web_server import serving

from countersign_core import access, lineage_screens, lineage_seen, practice, settings_edit
from countersign_core.project import Project

SHOTS: Path | None = None
WIDE = {"width": 1600, "height": 900}
GROUPS = {"analyst": ("cs-analysts", "cs-product", "cs-stores"), "product": ("cs-product", "cs-supply")}


class AccessScreens(proving.SignInBrowser):
    shot = lambda self, page, name: SHOTS and page.screenshot(path=SHOTS / f"{name}.png", full_page=True)        # noqa: E731

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.copy = cls.enterClassContext(with_drafts(Project(ROOT), examples=True))
        cls.there = cls.enterClassContext(FakeOidc())
        cls.app = cls.enterClassContext(serving(cls.copy.project, practice.BANNER, None,
                                                lambda home: cls.there.sign_in(cls.copy, home, access=practice.ACCESS, clock=lambda: cls.now)))
        cls.browser = open_browser(cls.enterClassContext(sync_playwright()))
        cls.addClassCleanup(cls.browser.close)
        cls.there.people.update({who: dataclasses.replace(PEOPLE[who], roles=given) for who, given in GROUPS.items()})
        cls.addClassCleanup(cls.there.people.update, dict(PEOPLE))

    def setUp(self):
        super().setUp()
        self.addCleanup(settings_edit.set_value, self.copy.project.settings, "access.models", practice.ACCESS)

    def at(self, model: str, table: str) -> str:
        view = self.app.session.reading().view
        return "/#/table/" + next(lineage_screens.table_id(m.scanned, t.row) for m in view.models if m.name == model for t in m.tables if t.row.table == table)

    def test_the_same_map_as_the_owner_and_as_the_analyst(self):
        owner = self.signed_in("Contoso Owner", WIDE, "/#/map")
        owner.locator(".frame svg.lin").wait_for()
        choices = lambda page: page.locator(".filters select").locator("option").all_inner_texts()        # noqa: E731
        everything = choices(owner)
        which = next(o for o in owner.locator(".filters select").locator("option").all() if o.inner_text() == "Contoso Stores").get_attribute("value")
        owner.locator(".filters select").select_option(which)
        expect(owner.get_by_role("heading", level=2)).to_contain_text("Contoso Stores")
        expect(owner.get_by_text(access.ONLY_YOURS)).to_have_count(0)
        self.shot(owner, "1-map-as-owner")
        analyst = self.signed_in("Contoso Analyst", WIDE, "/#/map")
        analyst.locator(".frame svg.lin").wait_for()
        expect(analyst.get_by_text(access.ONLY_YOURS)).to_be_visible()
        self.assertLess(set(choices(analyst)), set(everything))
        self.assertFalse([c for c in choices(analyst) if "Supply" in c or "Sales Model" in c])
        self.accessible(analyst)
        self.shot(analyst, "2-the-same-map-as-analyst")
        analyst.goto(f"{self.app.url}/#/")
        expect(analyst.locator(".filters select").first.locator("option")).to_have_count(1)

    def test_the_same_map_with_and_without_something_hidden(self):
        """Contoso Supply reads one table of Contoso Sales. Somebody who can't see that model gets one box in place of it and all that is behind it."""
        behind = "dbo.Customer"
        for who, name, there in (("Contoso Owner", "8-supply-map-as-owner", 0), ("Contoso Product", "9-the-same-map-as-product-owner", 1)):
            page = self.signed_in(who, WIDE, "/#/map")
            page.locator(".filters select").select_option(label="Contoso Supply")
            expect(page.get_by_role("heading", level=2)).to_contain_text("Contoso Supply")
            expect(page.locator(".frame .closed")).to_have_count(there)
            self.assertEqual(behind in page.locator(".frame").text_content(), not there)
            page.locator(".frame").evaluate("e => e.scrollTo(0, e.scrollHeight)")                        # where that table is
            self.shot(page, name)

    def test_a_box_for_something_hidden_and_a_decision_that_rests_on_it(self):
        page = self.signed_in("Contoso Product", LAPTOP, self.at("Contoso Supply", "Sales Customers"))
        box = page.locator(".lin .closed")
        expect(box).to_have_count(1)
        expect(box).to_contain_text("you don't have")
        expect(page.locator(".frame svg.lin")).to_contain_text("NOT SHOWN")                              # and never "original source": it may not be one
        self.assertEqual(box.locator("xpath=ancestor-or-self::a").count(), 0)                            # it leads nowhere
        self.assertIn("2", box.locator("rect").first.evaluate("e => getComputedStyle(e).strokeDasharray"))
        expect(page.get_by_text(access.ONLY_YOURS)).to_be_visible()
        self.accessible(page)
        self.shot(page, "3-something-you-dont-have-access-to")
        decide = page.locator("section.card").filter(has=page.get_by_role("heading", level=2, name="Decide", exact=True))
        expect(decide).to_contain_text(access.PART_HIDDEN)
        for button in each(decide.get_by_role("button")):
            expect(button).to_have_attribute("aria-disabled", "true")
            expect(button).to_have_accessible_description(f"Not available: {access.PART_HIDDEN}")
        if SHOTS:
            decide.screenshot(path=SHOTS / "4-a-decision-that-cant-be-signed.png")
        narrow = self.signed_in("Contoso Product", NARROW, self.at("Contoso Supply", "Sales Customers"))
        expect(narrow.get_by_text(lineage_seen.WORDS).first).to_be_visible()
        self.assertLessEqual(narrow.evaluate("document.documentElement.scrollWidth"), NARROW["width"])
        self.accessible(narrow)
        self.shot(narrow, "7-narrow-something-hidden")

    def test_somebody_with_a_role_and_no_model(self):
        page = self.signed_in("Contoso Admin", LAPTOP, "/#/map")
        for where, name in (("", "Coverage"), ("map", "Map"), ("decisions", "Decisions")):
            page.goto(f"{self.app.url}/#/{where}")
            page.get_by_role("heading", level=1, name=name).wait_for()
            expect(page.get_by_text("You don't have access to any models yet. Ask your administrator.")).to_be_visible()
            expect(page.get_by_text("model_source.folders")).to_have_count(0)                            # nothing to set up is their job
            expect(page.locator("select, table, svg.lin")).to_have_count(0)
            self.accessible(page)
        page.goto(f"{self.app.url}/#/")
        page.get_by_role("heading", level=1, name="Coverage").wait_for()
        expect(page.get_by_text("You don't have access to any models yet.")).to_be_visible()
        self.shot(page, "5-a-person-without-models")

    def test_a_hidden_table_s_address(self):
        page = self.signed_in("Contoso Analyst", LAPTOP, self.at("Contoso Supply", "Supplier Scorecard"))
        expect(page.get_by_role("heading", name="This table isn't here")).to_be_visible()
        hidden, title = page.locator("main").inner_text(), page.title()
        self.assertNotIn("Scorecard", hidden + title)
        self.accessible(page)
        self.shot(page, "6-a-hidden-tables-address")
        page.goto(f"{self.app.url}/#/table/{'0' * 12}")
        page.reload()
        expect(page.get_by_role("heading", name="This table isn't here")).to_be_visible()
        self.assertEqual((page.locator("main").inner_text(), page.title()), (hidden, title))

    def test_access_that_is_taken_away_shows_at_the_next_click(self):
        page = self.signed_in("Contoso Analyst", LAPTOP, self.at("Contoso Stores", "Footfall"))
        page.get_by_role("heading", level=1, name="Footfall").wait_for()
        settings_edit.set_value(self.copy.project.settings, "access.models", [r for r in practice.ACCESS if "stores" not in r["match"]])
        page.get_by_role("button", name="Read again").click()
        expect(page.get_by_role("heading", name="This table isn't here")).to_be_visible()
        expect(page.locator("svg.lin")).to_have_count(0)
        page.get_by_role("link", name="Coverage", exact=True).click()
        expect(page.get_by_text(access.NO_MODELS)).to_be_visible()


if __name__ == "__main__":
    unittest.main()
