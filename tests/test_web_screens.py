"""The web app's screens in a real browser (web app, commit 2): the Edge or Chrome already on this computer, against a practice copy.

These fail, never skip, when neither browser is there: a test that didn't run would look like one that passed. axe-core (pinned in
web/package-lock.json) checks accessibility on every screen and state."""

from __future__ import annotations

import time
import unittest

from playwright.sync_api import Error, expect, sync_playwright

from tests.fake_decisions import put
from tests.support import ROOT
from tests.test_practice import not_a_test_run
from tests.web_server import changed, serving

from countersign_core import practice, product
from countersign_core.project import Project

BROWSERS = ("msedge", "chrome")
AXE = ROOT / "web" / "node_modules" / "axe-core" / "axe.min.js"
LAPTOP, NARROW, ZOOMED = {"width": 1366, "height": 768}, {"width": 390, "height": 844}, {"width": 320, "height": 640}    # 1280 at 400% is 320


def open_browser(playwright):
    said = []
    for channel in BROWSERS:
        try:
            return playwright.chromium.launch(channel=channel)
        except Error as e:
            said.append(f"{channel}: {str(e).splitlines()[0]}")
    raise AssertionError("Install Microsoft Edge or Google Chrome: these tests open the web app in one. " + "; ".join(said))


class Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.copy = cls.enterClassContext(practice.make(Project(ROOT), examples=True))
        cls.app = cls.enterClassContext(serving(cls.copy.project, practice.BANNER))
        cls.browser = open_browser(cls.enterClassContext(sync_playwright()))
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.asked, self.trouble = [], []

    def page(self, size=LAPTOP, url: str = "", ready: bool = True):
        page = self.browser.new_page(viewport=size, service_workers="block")
        self.addCleanup(page.close)
        page.set_default_timeout(20_000)
        page.add_init_script(path=AXE)
        page.on("request", lambda r: self.asked.append(r.url))
        page.on("console", lambda m: self.trouble.append(m.text) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: self.trouble.append(str(e)))
        page.goto(url or self.app.url)
        if ready:
            page.get_by_role("table").wait_for()
        return page

    def pick(self, page, name: str) -> None:
        box = page.get_by_label("Model")
        value = next(o.get_attribute("value") for o in box.locator("option").all() if o.inner_text().startswith(f"{name} ("))
        box.select_option(value)
        expect(page.get_by_role("heading", level=2)).to_contain_text(name)
        expect(page.get_by_role("table")).to_have_accessible_name(f"Tables of {name}")

    def accessible(self, page) -> None:
        found = page.evaluate("() => axe.run(document, {resultTypes: ['violations']})")
        self.assertGreater(len(found["passes"]), 5, "axe checked nothing")
        self.assertEqual([(v["id"], [n["html"][:120] for n in v["nodes"]][:3]) for v in found["violations"]], [])

    def focused(self, page) -> str:
        return page.evaluate("() => document.activeElement.textContent || document.activeElement.tagName")

    def test_coverage(self):
        page = self.page()
        self.assertEqual(page.title(), product.NAME)
        expect(page.get_by_text(practice.BANNER)).to_be_visible()
        expect(page.locator(".name")).to_have_text(product.NAME)
        expect(page.locator(".motto")).to_have_text(product.MOTTO)
        expect(page.locator(".signer")).to_have_text("Signing as: Contoso Owner, Business Owner")
        self.pick(page, "Contoso Stores")
        expect(page.get_by_role("heading", level=2)).to_have_text("Contoso Stores: 8 tables, 3 need attention")
        self.assertEqual(page.get_by_role("columnheader").all_inner_texts(), ["Table", "Status", "Stops at", "Owner", "Decision"])
        expect(page.get_by_role("rowheader")).to_have_count(8)
        self.accessible(page)
        self.assertEqual(self.trouble, [])
        self.assertEqual({u.split("/")[2] for u in self.asked}, {f"127.0.0.1:{self.app.port}"})

    def test_every_status_has_an_icon_and_its_words(self):
        page = self.page()
        self.pick(page, "Contoso Stores")
        for status in page.locator(".status").all():
            self.assertTrue(status.inner_text().strip(" 0123456789\n"))
            self.assertTrue(status.locator("svg path").get_attribute("d"))
        self.assertEqual(len({s.locator("svg path").get_attribute("d") for s in page.locator(".counts .status").all()}), 7)

    def test_a_row_that_couldn_t_be_checked_says_why(self):
        page = self.page()
        self.pick(page, "Contoso Stores")
        row = page.get_by_role("row").filter(has=page.get_by_role("rowheader", name="Postcodes"))
        expect(row).to_contain_text("Couldn't check: reached POSTCODE_SHARE")
        expect(row).to_contain_text("nobody declared it")

    def test_filters_and_no_match(self):
        page = self.page()
        self.pick(page, "Contoso Stores")
        page.get_by_label("Status").select_option("attention")
        expect(page.get_by_role("rowheader")).to_have_count(3)
        page.get_by_label("Find").fill("nothing has this")
        expect(page.get_by_text("No table matches.")).to_be_visible()
        expect(page.get_by_role("table")).to_have_count(0)
        self.accessible(page)
        page.get_by_role("button", name="Clear filters").click()
        expect(page.get_by_role("rowheader")).to_have_count(8)
        self.assertEqual(page.get_by_label("Status").input_value(), "all")
        expect(page.get_by_label("Find")).to_be_focused()

    def test_an_error_takes_the_old_results_down_and_trying_again_works(self):
        page = self.page()
        with changed(self.copy.project.settings, "lineage: [\n"):
            page.get_by_role("button", name="Read again").click()
            alert = page.get_by_role("alert")
            expect(alert).to_contain_text("Lineage couldn't be worked out")
            expect(alert).to_contain_text("organization.yml")
            expect(page.get_by_role("table")).to_have_count(0)
            expect(page.get_by_text("need attention")).to_have_count(0)
            self.accessible(page)
        page.get_by_role("button", name="Try again").click()
        page.get_by_role("table").wait_for()
        expect(page.get_by_role("heading", level=1)).to_be_focused()

    def test_loading_is_said_once_and_shows_no_old_numbers(self):
        page = self.page()
        page.route("**/api/lineage/models*", lambda route: (time.sleep(0.6), route.continue_()))
        page.get_by_role("button", name="Read again").click()
        waiting = page.get_by_role("status").filter(has_text="Working out lineage")
        expect(waiting).to_have_count(1)
        expect(page.get_by_role("heading", level=1)).to_have_text("Coverage")
        self.assertEqual(page.get_by_role("table").count(), 0)
        page.get_by_role("table").wait_for()
        expect(waiting).to_have_count(0)

    def test_no_model_set_up(self):
        settings = self.copy.project.settings
        with changed(settings, settings.read_text(encoding="utf-8")):
            for key, value in (("model_source.folders", []), ("lineage.extra_folders", []), ("adapters.service_scanner", "none")):
                put(self.copy.project, key, value)
            page = self.page(ready=False)
            expect(page.get_by_text("No models are set up for lineage. Add one under model_source.folders.")).to_be_visible()
            self.accessible(page)

    def test_the_app_stopped(self):
        page = self.page()
        page.route("**/api/**", lambda route: route.abort())
        page.get_by_role("button", name="Read again").click()
        expect(page.get_by_role("alert")).to_contain_text("The app isn't answering")

    def test_a_narrow_window_and_400_percent_zoom(self):
        for size in (NARROW, ZOOMED):
            with self.subTest(size["width"]):
                page = self.page(size)
                self.pick(page, "Contoso Stores")
                expect(page.locator(".motto")).to_be_hidden()
                expect(page.locator(".name")).to_be_visible()
                self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), size["width"])
                expect(page.get_by_role("rowheader")).to_have_count(8)
                self.accessible(page)

    def test_the_keyboard_reaches_everything_in_order(self):
        page = self.page()
        order = []
        for _ in range(6):
            page.keyboard.press("Tab")
            order.append(page.evaluate("() => { const e = document.activeElement; return e.labels?.[0]?.firstChild.textContent.trim() || e.textContent }"))
            self.assertNotEqual(page.evaluate("() => getComputedStyle(document.activeElement).outlineStyle"), "none")
        self.assertEqual(order, ["Skip to content", "Coverage", "Read again", "Model", "Status", "Find"])
        page.reload()
        page.get_by_role("table").wait_for()
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        self.assertEqual(page.evaluate("() => document.activeElement.id"), "content")

    def test_the_real_project_says_it_is_only_read(self):
        with serving(self.copy.project) as app:
            page = self.page(url=app.url)
            expect(page.get_by_text("it is only read here")).to_be_visible()
            expect(page.locator(".banner")).to_have_count(0)
            self.accessible(page)

    def test_no_screen_offers_to_sign(self):
        page = self.page()
        self.assertEqual([b for b in page.get_by_role("button").all_inner_texts() if b != "Read again"], [])


if __name__ == "__main__":
    unittest.main()
