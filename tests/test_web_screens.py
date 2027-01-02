"""The web app's screens in a real browser (web app, commits 2 and 3): the Edge or Chrome already on this computer, against a practice copy.

These fail, never skip, when neither browser is there: a test that didn't run would look like one that passed. axe-core (pinned in
web/package-lock.json) checks accessibility on every screen and state."""

from __future__ import annotations

import re
import time
import unittest
from pathlib import Path

from playwright.sync_api import Error, expect, sync_playwright

from tests.fake_ai import with_drafts
from tests.fake_decisions import put
from tests.support import ROOT
from tests.test_practice import not_a_test_run
from tests.waiting import each, settled
from tests.web_server import changed, serving

from countersign_core import practice, product
from countersign_core.project import Project

expect.set_options(timeout=20_000)                       # how long to wait for what a click brings up: a busy computer takes longer than the usual 5 seconds
BROWSERS = ("msedge", "chrome")
AXE = ROOT / "web" / "node_modules" / "axe-core" / "axe.min.js"
SHOTS: Path | None = None                             # a folder for pictures, set by whoever wants them
LAPTOP, NARROW, ZOOMED = {"width": 1366, "height": 768}, {"width": 390, "height": 844}, {"width": 320, "height": 640}    # 1280 at 400% is 320


def open_browser(playwright):
    said = []
    for channel in BROWSERS:
        try:
            return playwright.chromium.launch(channel=channel)
        except Error as e:
            said.append(f"{channel}: {str(e).splitlines()[0]}")
    raise AssertionError("Install Microsoft Edge or Google Chrome: these tests open the web app in one. " + "; ".join(said))


# The page's own fetch, with the body of the chosen answers held until the test lets it go or fail, or the page cancels it, as a slow computer
# would. alerts counts every error ever shown, however short.
HOLD = """
window.held = []; window.hold = ''; window.more = false; window.alerts = 0;
const real = window.fetch;
window.fetch = async (address, options = {}) => {
  const answer = await real(address, options), body = answer.json.bind(answer), text = String(address);
  const read = async () => {
    const found = await body();
    return window.more && text.includes('/tables?') && text.includes('start=0') ? { ...found, next: 8 } : found;
  };
  answer.json = !window.hold || !text.includes(window.hold) ? read : () => new Promise((yes, no) => {
    window.held.push({ go: () => read().then(yes, no), fail: () => no(new TypeError('made up')) });
    options.signal?.addEventListener('abort', () => no(new DOMException('stopped', 'AbortError')));
  });
  return answer;
};
new MutationObserver((all) => all.forEach((m) => m.addedNodes.forEach((n) => {
  if (n.nodeType === 1 && (n.matches('[role=alert]') || n.querySelector('[role=alert]'))) window.alerts += 1;
}))).observe(document, { childList: true, subtree: true });
"""


class Browser(unittest.TestCase):
    """One practice copy with the examples, served, and a browser. The tests of signing use it too."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.copy = cls.enterClassContext(with_drafts(Project(ROOT), examples=True))
        cls.app = cls.enterClassContext(serving(cls.copy.project, practice.BANNER))
        cls.browser = open_browser(cls.enterClassContext(sync_playwright()))
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.asked, self.trouble = [], []

    zone: str | None = None                             # where the person looking is. None: as this computer

    def page(self, size=LAPTOP, url: str = "", ready: bool = True, script: str = ""):
        page = self.browser.new_page(viewport=size, service_workers="block", locale="en-US", timezone_id=self.zone)
        self.addCleanup(page.close)
        page.set_default_timeout(20_000)
        page.add_init_script(path=AXE)
        if script:
            page.add_init_script(script)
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
        found = settled(page).evaluate("() => axe.run(document, {resultTypes: ['violations']})")
        self.assertGreater(len(found["passes"]), 5, "axe checked nothing")
        self.assertEqual([(v["id"], [n["html"][:120] for n in v["nodes"]][:3]) for v in found["violations"]], [])

    def focused(self, page) -> str:
        return page.evaluate("() => document.activeElement.textContent || document.activeElement.tagName")

    def go(self, page, name: str) -> None:
        page.locator("nav").get_by_role("link", name=name).click()
        page.get_by_role("heading", level=1, name=name).wait_for()

    def open_table(self, page, model: str, name: str) -> None:
        self.pick(page, model)
        page.get_by_role("link", name=name, exact=True).click()
        page.get_by_role("heading", level=1, name=name).wait_for()

    def show_map(self, page, name: str) -> None:
        self.go(page, "Map")
        page.locator(".filters select").select_option(label=name)
        page.get_by_role("heading", level=2).filter(has_text=name).wait_for()

    def holding(self, page, words: str) -> None:
        """Hold the body of every answer whose address has these words, from now on."""
        page.evaluate("(words) => { window.hold = words }", words)

    def held(self, page, count: int) -> None:
        page.wait_for_function("(count) => window.held.length === count", arg=count)


class Screens(Browser):
    def test_coverage(self):
        page = self.page()
        self.assertEqual(page.title(), f"Coverage | {product.NAME}")
        expect(page.get_by_text(practice.BANNER)).to_be_visible()
        expect(page.get_by_text(re.compile(r"Read today at [1-9]\d?:\d\d [AP]M"))).to_be_visible()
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
        expect(page.get_by_role("rowheader")).to_have_count(8)
        for status in each(page.locator(".status")):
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
                expect(page.get_by_role("rowheader")).to_have_count(8)
                self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), size["width"])
                self.accessible(page)

    def test_the_keyboard_reaches_everything_in_order(self):
        page = self.page()
        order = []
        for _ in range(9):
            page.keyboard.press("Tab")
            order.append(page.evaluate("() => { const e = document.activeElement; return e.labels?.[0]?.firstChild.textContent.trim() || e.textContent }"))
            self.assertNotEqual(page.evaluate("() => getComputedStyle(document.activeElement).outlineStyle"), "none")
        self.assertEqual(order, ["Skip to content", "Coverage", "Map", "Decisions (4)", "Models", "Publish", "Read again", "Model", "Status"])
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

    # ---- the other screens

    def test_coverage_to_a_table_and_back_keeps_what_was_asked(self):
        page = self.page()
        self.pick(page, "Contoso Stores")
        page.get_by_label("Status").select_option("attention")
        page.get_by_label("Find").fill("staff")
        expect(page.get_by_role("rowheader")).to_have_count(1)
        page.get_by_role("link", name="Staff Uploads").click()
        heading = page.get_by_role("heading", level=1, name="Staff Uploads")
        expect(heading).to_be_focused()
        self.assertEqual(page.title(), f"Table | {product.NAME}")
        self.assertRegex(page.url, r"#/table/[0-9a-f]{12}$")
        page.go_back()
        expect(page.get_by_role("rowheader")).to_have_count(1)
        self.assertEqual((page.get_by_label("Status").input_value(), page.get_by_label("Find").input_value()), ("attention", "staff"))
        expect(page.locator("#model")).to_contain_text("Contoso Stores")
        expect(page.get_by_role("heading", level=1)).to_be_focused()
        self.assertNotIn("staff", page.url.lower())

    # ---- a request replaced by a newer one. The timing is forced: the browser holds an answer whose body is still being read

    def shows_only_staff(self, page) -> None:
        expect(page.get_by_role("rowheader")).to_have_text(["Staff Uploads"])
        page.evaluate("() => new Promise((done) => setTimeout(done, 300))")          # time for anything late to land
        expect(page.get_by_role("rowheader")).to_have_text(["Staff Uploads"])
        expect(page.get_by_role("alert")).to_have_count(0)

    def test_a_filter_replaced_while_its_answer_is_read_is_no_error(self):
        page = self.page(script=HOLD)
        self.pick(page, "Contoso Stores")
        self.holding(page, "status=attention&text=&")
        page.get_by_label("Status").select_option("attention")
        self.held(page, 1)
        page.get_by_label("Find").fill("staff")
        self.shows_only_staff(page)
        self.assertEqual(page.evaluate("window.alerts"), 0)                          # not even for a moment

    def test_a_screen_replaced_while_its_answer_is_read_is_no_error(self):
        page = self.page(script=HOLD)
        self.go(page, "Map")
        picker = page.locator(".filters select")
        expect(picker).to_be_visible()
        first, second = (o.get_attribute("value") for o in picker.locator("option").all()[1:3])
        self.holding(page, f"which={first}")
        picker.select_option(first)
        self.held(page, 1)
        picker.select_option(second)
        expect(page.get_by_role("status").filter(has_text="Working out lineage")).to_have_count(0)
        expect(page.get_by_role("heading", level=2)).to_have_count(1)
        self.assertEqual((page.get_by_role("alert").count(), page.evaluate("window.alerts")), (0, 0))

    def test_a_replaced_request_that_ends_late_changes_nothing(self):
        """Cancelling is switched off here, so the replaced request really ends, after the newer answer is up."""
        for how in ("go", "fail"):
            with self.subTest(how):
                page = self.page(script=HOLD + "AbortController.prototype.abort = () => {};")
                self.pick(page, "Contoso Stores")
                self.holding(page, "status=attention&text=&")
                page.get_by_label("Status").select_option("attention")
                self.held(page, 1)
                page.get_by_label("Find").fill("staff")
                expect(page.get_by_role("rowheader")).to_have_text(["Staff Uploads"])
                page.evaluate(f"window.held[0].{how}()")
                self.shows_only_staff(page)
                self.go(page, "Map")
                picker = page.locator(".filters select")
                expect(picker).to_be_visible()
                first, second = (o.get_attribute("value") for o in picker.locator("option").all()[1:3])
                self.holding(page, f"which={first}")
                picker.select_option(first)
                self.held(page, 2)
                picker.select_option(second)
                heading = page.get_by_role("heading", level=2)
                expect(heading).to_have_count(1)
                shown = heading.inner_text()
                page.evaluate(f"window.held[1].{how}()")
                page.evaluate("() => new Promise((done) => setTimeout(done, 300))")
                expect(heading).to_have_text(shown)
                self.assertEqual(page.evaluate("window.alerts"), 0)

    def test_a_good_answer_clears_an_older_error(self):
        page = self.page(script=HOLD)
        self.pick(page, "Contoso Stores")
        self.holding(page, "status=attention")
        page.get_by_label("Status").select_option("attention")
        self.held(page, 1)
        page.evaluate("window.held[0].fail()")
        expect(page.get_by_role("alert")).to_have_count(1)
        page.get_by_label("Find").fill("staff")
        self.held(page, 2)
        page.evaluate("window.held[1].go()")
        self.shows_only_staff(page)
        self.go(page, "Map")
        picker = page.locator(".filters select")
        expect(picker).to_be_visible()
        self.holding(page, "/api/lineage/map")
        picker.select_option(index=2)
        self.held(page, 3)
        page.evaluate("window.held[2].fail()")
        expect(page.get_by_role("alert")).to_have_count(1)
        page.get_by_role("button", name="Try again").click()
        self.held(page, 4)
        page.evaluate("window.held[3].go()")
        expect(page.get_by_role("heading", level=2)).to_have_count(1)
        expect(page.get_by_role("alert")).to_have_count(0)

    # ---- old results never stay up under a new name

    def frames(self, page, then: str) -> list[str]:
        """What the page shows in the frames right after something changes it, before any answer can come."""
        return page.evaluate("""(then) => new Promise((done) => {
          new Function(then)()
          const seen = []
          const look = () => { seen.push(document.querySelector('main').innerText); if (seen.length < 5) requestAnimationFrame(look); else done(seen) }
          requestAnimationFrame(look)
        })""", then)

    CHOOSE = """const box = document.querySelector('%s'); const set = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set
        set.call(box, '%s'); box.dispatchEvent(new Event('change', { bubbles: true }))"""

    def test_another_model_or_status_takes_the_old_rows_down_at_once(self):
        page = self.page(script=HOLD)
        self.pick(page, "Contoso Stores")
        expect(page.get_by_role("rowheader")).to_have_count(8)
        self.holding(page, "/tables?")
        supply = self.app.model("Contoso Supply")["id"]
        for n, (box, value) in enumerate(((".filters label:nth-child(1) select", supply), (".filters label:nth-child(2) select", "attention")), 1):
            with self.subTest(box):
                for text in self.frames(page, self.CHOOSE % (box, value)):
                    self.assertIn("Listing the tables…", text)
                    self.assertNotIn("Staff Uploads", text)
                    self.assertNotIn("Supplier Scorecard", text)
                self.held(page, n)
                expect(page.get_by_role("table")).to_have_count(0)
                page.evaluate(f"window.held[{n - 1}].go()")
                expect(page.get_by_role("rowheader", name="Supplier Scorecard")).to_have_count(1)

    def test_typing_in_find_may_keep_the_rows_until_the_new_ones_come(self):
        page = self.page(script=HOLD)
        self.pick(page, "Contoso Stores")
        expect(page.get_by_role("rowheader")).to_have_count(8)
        self.holding(page, "text=staff")
        page.get_by_label("Find").fill("staff")
        self.held(page, 1)
        expect(page.get_by_role("rowheader")).to_have_count(8)
        page.evaluate("window.held[0].go()")
        self.shows_only_staff(page)

    def test_another_map_or_table_takes_the_old_one_down_at_once(self):
        page = self.page(script=HOLD)
        self.show_map(page, "Contoso Stores")
        self.holding(page, "/api/lineage/")
        supply = self.app.model("Contoso Supply")["id"]
        for text in self.frames(page, self.CHOOSE % (".filters select", supply))[1:]:       # the first frame may be before the address changed
            self.assertIn("Working out lineage…", text)
            self.assertNotIn("Zoom", text)
        self.assertEqual(page.locator(".picture").count(), 0)
        self.held(page, 1)
        page.evaluate("window.held[0].go()")
        page.locator(".picture").wait_for()
        ids = {r["table"]: r["id"] for r in self.app.json("/api/lineage/tables", model=self.app.model("Contoso Stores")["id"])["items"]}
        self.holding(page, "")
        page.evaluate("(to) => { location.hash = to }", f"#/table/{ids['Staff Uploads']}")
        page.get_by_role("heading", level=1, name="Staff Uploads").wait_for()
        self.holding(page, "/api/lineage/")
        for text in self.frames(page, f"location.hash = '#/table/{ids['Price List']}'")[1:]:
            self.assertIn("Working out lineage…", text)
            self.assertNotIn("Staff Uploads", text)

    def test_reading_the_decisions_again_takes_the_old_lists_down_at_once(self):
        page = self.page(script=HOLD)
        self.go(page, "Decisions")
        expect(page.get_by_role("heading", level=2)).to_have_count(2)
        self.holding(page, "/api/lineage/decisions")
        for text in self.frames(page, "[...document.querySelectorAll('button')].find((b) => b.textContent === 'Read again').click()"):
            self.assertIn("Working out lineage…", text)
            self.assertNotIn("Needs review", text)
        self.held(page, 1)
        page.evaluate("window.held[0].go()")
        expect(page.get_by_role("heading", level=2)).to_have_count(2)

    def test_show_more_never_lands_on_a_newer_list(self):
        for how in ("go", "fail"):
            with self.subTest(how):
                page = self.page(script=HOLD + "window.more = true;")                # every first page says there is more
                self.pick(page, "Contoso Stores")
                expect(page.get_by_role("rowheader")).to_have_count(8)                       # its own rows, not the last model's
                self.holding(page, "start=8")
                page.get_by_role("button", name="Show more").click()
                self.held(page, 1)
                page.get_by_label("Find").fill("staff")
                expect(page.get_by_role("rowheader")).to_have_count(1)
                page.evaluate(f"window.held[0].{how}()")
                self.shows_only_staff(page)

    def test_show_more_adds_the_rest(self):
        page = self.page(script=HOLD + "window.more = true;")
        self.pick(page, "Contoso Stores")
        expect(page.get_by_role("rowheader")).to_have_count(8)
        page.get_by_role("button", name="Show more").click()
        expect(page.get_by_role("button", name="Show more")).to_have_count(0)
        expect(page.get_by_role("rowheader")).to_have_count(8)

    def test_an_action_the_core_refuses_can_be_reached_says_why_and_does_nothing(self):
        page = self.page()
        self.open_table(page, "Contoso Stores", "Staff Uploads")
        for name, why in (("Add the missing link", "personal location"), ("Explain how it's loaded", "personal location")):
            button = page.get_by_role("button", name=name)
            expect(button).to_have_attribute("aria-disabled", "true")
            expect(button).to_have_accessible_description(re.compile(why))
            button.focus()
            expect(button).to_be_focused()
        before = len(self.asked)
        page.keyboard.press("Enter")
        self.assertEqual(len(self.asked), before)
        self.accessible(page)
        self.assertEqual(self.trouble, [])

    def test_every_kind_of_table_page_is_accessible(self):
        page = self.page()
        for model, name, said in (("Contoso Supply", "Supplier Scorecard", "Accepted until"), ("Contoso Stores", "Old Promotions", "nobody can say what would be accepted"),
                                  ("Marketing Sandbox / Marketing Model", "(the whole model)", "Couldn't check: ")):
            with self.subTest(name):
                self.open_table(page, model, name)
                expect(page.locator("main")).to_contain_text(said)
                self.accessible(page)
                expect(page.locator("button:not([aria-disabled])").filter(has_text=re.compile("Withdraw|Sign"))).to_have_count(1 if name == "Supplier Scorecard" else 0)
                self.go(page, "Coverage")
                page.get_by_role("table").wait_for()

    def test_times_in_a_sentence_are_where_the_person_looking_is(self):
        """History until 06:00 in UTC is until 1 in the morning in New York. Nothing on the page, in the picture or in what is read aloud stays in UTC."""
        self.zone = "America/New_York"
        page = self.page()
        self.open_table(page, "Contoso Stores", "Old Promotions")
        expect(page.locator("main")).to_contain_text("to 20 Dec 2026 at 1:00 AM")
        self.assertNotIn("UTC", page.locator("main").inner_html())
        if SHOTS:
            page.screenshot(path=SHOTS / "times-in-new-york.png", full_page=True)
        self.go(page, "Coverage")
        page.get_by_role("table").wait_for()
        self.pick(page, "Marketing Sandbox / Marketing Model")
        expect(page.get_by_text(re.compile(r"From the Service scan of \d+ \w{3} \d{4} at \d+:\d\d [AP]M"))).to_be_visible()
        self.assertNotIn("UTC", page.locator("main").inner_html())

    def test_a_table_that_is_gone(self):
        page = self.page(url=f"{self.app.url}/#/table/0123456789ab", ready=False)
        expect(page.get_by_role("alert")).to_contain_text("This table isn't in the model any more, or you don't have access to it.")
        self.accessible(page)
        page.get_by_role("link", name="Back to Coverage").click()
        page.get_by_role("table").wait_for()

    def test_the_map_as_a_picture_and_as_a_list_have_the_same_links(self):
        page = self.page()
        self.show_map(page, "Contoso Supply")
        drawn = [a.get_attribute("href") for a in page.locator(".lin a").all()]
        self.assertGreater(len(drawn), 7)
        expect(page.get_by_role("link", name=re.compile("^Supplier Scorecard, Partly traced"))).to_have_count(1)
        self.accessible(page)
        page.get_by_role("button", name="List").click()
        self.assertEqual([a.get_attribute("href") for a in page.locator(".columns a").all()], drawn)
        expect(page.locator(".columns")).to_contain_text("Fed by:")
        self.accessible(page)
        page.get_by_role("link", name="Supplier Scorecard").click()
        expect(page.get_by_role("heading", level=1, name="Supplier Scorecard")).to_be_focused()

    def test_zoom_and_fit(self):
        page = self.page()
        self.show_map(page, "Contoso Supply")
        drawing, frame = page.locator(".frame svg"), page.locator(".frame")
        wide = drawing.bounding_box()["width"]
        page.get_by_role("button", name="Zoom in").click()
        page.wait_for_function("w => document.querySelector('.frame svg').getBoundingClientRect().width > w", arg=wide)
        page.get_by_role("button", name="Fit").click()
        page.wait_for_function("() => document.querySelector('.frame svg').getBoundingClientRect().width <= document.querySelector('.frame').clientWidth")
        self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), LAPTOP["width"])
        frame.focus()
        expect(frame).to_be_focused()

    def test_picking_another_map_leaves_the_keyboard_on_the_picker(self):
        page = self.page()
        self.go(page, "Map")
        picker = page.locator(".filters select")
        picker.wait_for()
        picker.focus()
        picker.select_option(label="Contoso Stores")
        page.get_by_role("heading", level=2).filter(has_text="Contoso Stores").wait_for()
        expect(picker).to_be_focused()

    def test_a_model_that_couldn_t_be_read_shows_a_question_mark_and_why(self):
        page = self.page()
        self.show_map(page, "Marketing Sandbox / Marketing Model")
        expect(page.locator(".unread")).to_contain_text("Couldn't check: ")
        self.assertTrue(page.locator(".unread svg path").get_attribute("d"))
        self.accessible(page)

    def test_the_decisions(self):
        page = self.page()
        self.go(page, "Decisions")
        expect(page.get_by_role("heading", level=2)).to_have_text(["Needs review (1)", "In use (3)"])
        expect(page.locator("nav")).to_contain_text("Decisions (4)")
        expect(page.get_by_text("What owners signed about a gap. The ones that need a look come first. Signers' names are never shown.")).to_be_visible()
        expect(page.get_by_role("button", name=re.compile("^Withdraw the (link|explanation|exception) for "))).to_have_count(4)
        expect(page.get_by_role("button", name=re.compile("^Sign again the link for "))).to_have_count(1)
        expect(page.locator("main [aria-disabled]")).to_have_count(0)
        self.assertNotIn("Contoso Owner", page.locator("main").inner_text())
        self.accessible(page)
        page.get_by_role("link", name="Open Price List").click()
        page.get_by_role("heading", level=1, name="Price List").wait_for()

    def test_no_decision_yet(self):
        kept = {p: p.read_bytes() for p in [self.copy.project.root / "governance" / "signoffs.jsonl"]}
        with changed(next(iter(kept)), ""):
            page = self.page()
            self.go(page, "Decisions")
            expect(page.get_by_text("No decisions yet. Open a table that needs attention on Coverage.")).to_be_visible()
            self.accessible(page)

    def test_the_new_screens_in_a_narrow_window_and_at_400_percent(self):
        for size in (NARROW, ZOOMED):
            page = self.page(size)
            self.open_table(page, "Contoso Supply", "Supplier Scorecard")
            for name in ("", "Map", "Decisions"):
                with self.subTest(width=size["width"], screen=name or "Table"):
                    if name:
                        self.go(page, name)
                    if name == "Decisions":
                        expect(page.get_by_role("heading", level=2)).to_have_count(2)
                    else:
                        expect(page.get_by_role("button", name="List")).to_have_attribute("aria-pressed", "true")
                    self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), size["width"])
                    self.accessible(page)

    def test_the_real_project_gives_the_core_s_reason_or_its_own(self):
        with serving(self.copy.project) as app:
            page = self.page(url=app.url)
            self.open_table(page, "Contoso Stores", "Staff Uploads")
            for name, why in (("Add the missing link", "personal location"), ("Explain how it's loaded", "personal location"), ("Accept as an exception", "People don't sign in to it yet")):
                expect(page.get_by_role("button", name=name)).to_have_accessible_description(re.compile(why))
            self.accessible(page)

    def test_the_settings_error_folds_its_details(self):
        page = self.page()
        with changed(self.copy.project.settings, "lineage: [\n"):
            page.get_by_role("button", name="Read again").click()
            expect(page.get_by_role("alert")).to_contain_text("governance/organization.yml can't be read. Look at line 2. Nothing that uses it will start until it is fixed.")
            details = page.get_by_text("expected the node content")
            expect(details).to_be_hidden()
            page.get_by_text("Technical details").click()
            expect(details).to_be_visible()


if __name__ == "__main__":
    unittest.main()
