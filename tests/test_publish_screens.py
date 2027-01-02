"""The Publish screen in a real browser (demo screens, commit 3). Everything is made up and in a throwaway practice copy, and Power BI Desktop is open only where a test says so."""

from __future__ import annotations

import re
import shutil
import unittest
from unittest import mock

from playwright.sync_api import expect

from tests import test_description_sign_screens as signing
from tests.support import ROOT
from tests.test_batch_proof import GAP, READY
from tests.test_description_publish import files_of
from tests.test_description_sign_screens import ALL, ONE
from tests.test_web_screens import LAPTOP, NARROW, ZOOMED
from tests.waiting import each, fits, settled, until

from countersign_core import description_publish as dp, model_writeback as mw, practice_model as pm

FOUR = "4 descriptions"
CHANGED, AS_IT_IS = "Nothing was published. The model changed since you looked.", "This is the list as it is now. Read it, then publish."
HERE = "#/publish"


class PublishScreen(signing.SignTexts):
    """Four descriptions signed on the screen, as a person would."""

    # the tests of signing run in their own file
    for _name in [n for n in dir(signing.SignTexts) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.folder = cls.project.root / pm.FOLDER
        cls.at_first = files_of(cls.folder)
        cls.real = files_of(ROOT / "powerbi")

    def setUp(self):
        self.desktop = mw.CLOSED
        self.enterContext(mock.patch.object(mw, "desktop_state", lambda: self.desktop))
        super().setUp()

    def start_again(self):
        super().start_again()
        for name, held in self.at_first.items():
            (self.folder / name).write_bytes(held)
        shutil.rmtree(self.project.root / "backups", ignore_errors=True)
        self.project.model_writes_log.unlink(missing_ok=True)
        self.assertEqual(files_of(ROOT / "powerbi"), self.real)

    def signed(self, size=LAPTOP):
        """At Publish, with four signed descriptions waiting."""
        page = self.together(size=size)
        page.get_by_role("button", name="Read all 4 and sign").click()
        self.prove(page, ALL.format(4))
        page.get_by_role("link", name="Publish them").click()
        self.trouble.clear()                                               # the made-up sign-in page has no icon, and a new browser says so once
        expect(page.get_by_role("heading", level=2, name=f"{FOUR} will change in the model")).to_be_visible()
        return page

    def press(self, page, name: str = f"Publish {FOUR}") -> None:
        page.get_by_role("button", name=name, exact=True).click()

    def told(self, page, words: str):
        found = page.get_by_role("status").filter(has_text=words)
        expect(found).to_be_focused()
        return found

    def menu(self, page, count: int) -> None:
        expect(page.locator("nav").get_by_role("link", name=f"Publish ({count})", exact=True)).to_be_visible()

    def test_the_whole_way_and_back(self):
        page = self.signed()
        self.menu(page, 4)
        self.assertEqual({r.locator("b").first.inner_text() for r in each(page.locator("ol.signing > li"), 4)}, set(READY))
        expect(page.get_by_text("Only these descriptions change. No formula, name or data.")).to_be_visible()
        self.accessible(page)
        self.shot(page, "1-what-will-be-published")
        self.assertEqual(files_of(self.folder), self.at_first)
        ledger = self.ledger.read_bytes()
        self.press(page)
        self.told(page, f"{FOUR} published. Read back: the model file holds each signed text, word for word.")
        self.menu(page, 0)
        expect(page.get_by_role("heading", name="Nothing is waiting to be published")).to_be_visible()
        expect(page.get_by_text(re.compile(rf"^{FOUR}, on \d+ \w{{3}} 20\d\d at \d+:\d\d [AP]M\.$"))).to_be_visible()
        self.accessible(page)
        self.shot(page, "2-published")
        self.assertNotEqual(files_of(self.folder), self.at_first)
        page.get_by_role("button", name="Undo in the model…").click()
        expect(page.get_by_role("heading", name=f"You are about to take {FOUR} out again")).to_be_focused()
        self.accessible(page)
        self.shot(page, "3-before-undoing")
        self.press(page, "Undo in the model")
        self.told(page, f"{FOUR} put back. The model file is exactly as it was before. No signature changed.")
        self.menu(page, 0)                                                 # as the page says: nothing waits until somebody puts it on the list again
        expect(page.get_by_role("heading", name="Nothing is waiting to be published")).to_be_visible()
        self.assertEqual((files_of(self.folder), self.ledger.read_bytes()), (self.at_first, ledger))
        expect(page.get_by_role("heading", name="Published before, and taken out since")).to_be_visible()
        self.accessible(page)
        self.shot(page, "4-after-undoing")
        page.get_by_role("button", name="Put them on the list again").click()
        expect(page.get_by_role("button", name=f"Publish {FOUR}")).to_be_visible()
        self.menu(page, 4)
        self.assertEqual(self.trouble, [])

    def test_from_one_signed_item(self):
        page = self.item("amount")
        page.get_by_role("button", name="Sign it").click()
        page.get_by_role("button", name="Continue").click()
        self.prove(page, ONE)
        page.get_by_role("link", name="Publish it").click()
        self.press(page, "Publish 1 description")
        self.told(page, "1 description published.")
        page.goto(f"{self.app.url}/#/descriptions/{GAP['amount']}")
        expect(page.get_by_text("Signed and in the model")).to_be_visible()

    def test_desktop_is_open(self):
        page = self.signed()
        self.desktop = mw.RUNNING
        self.press(page)
        self.told(page, "Power BI Desktop is running. Close it, then press Check again.")
        expect(page.get_by_text("Power BI Desktop is running.")).to_have_count(1)          # said once, and not in the color of a success
        expect(page.locator(".card.signed")).to_have_count(0)
        expect(page.get_by_role("button", name=re.compile("^Publish"))).to_have_count(0)
        self.accessible(page)
        self.shot(page, "5-desktop-is-open")
        self.assertEqual(files_of(self.folder), self.at_first)
        self.desktop = mw.CLOSED
        page.get_by_role("button", name="Check again").click()
        self.press(page)
        self.told(page, f"{FOUR} published.")

    def test_the_file_changed_since(self):
        page = self.signed()
        path = self.table()
        path.write_bytes(path.read_bytes() + b"\n")
        now = files_of(self.folder)
        self.press(page)
        self.told(page, f"{CHANGED} {AS_IT_IS} No description on the list changed.")
        expect(page.locator("li.changed")).to_have_count(0)
        self.assertEqual(files_of(self.folder), now)
        expect(page.locator(".card.signed")).to_have_count(0)
        expect(page.get_by_role("button", name="Look again")).to_be_visible()
        self.accessible(page)
        self.press(page)                                                   # the list below is the new one
        self.told(page, f"{FOUR} published.")
        path.write_bytes(path.read_bytes() + b"\n")
        page.get_by_role("button", name="Look again").click()
        expect(page.get_by_text(dp.CHANGED_SINCE)).to_be_visible()
        expect(page.get_by_role("button", name="Undo in the model…")).to_have_count(0)

    def table(self):
        return next(p for p in (self.folder / "definition/tables").glob("*.tmdl") if b"support_oppose" in p.read_bytes())

    def test_what_is_not_on_the_list_any_more_is_named(self):
        """Somebody wrote a description of their own into the model: it stays, and the list as it is now is one shorter."""
        page = self.signed()
        path = self.table()
        text = path.read_bytes()
        at = text.index(b"\tcolumn support_oppose")
        path.write_bytes(text[:at] + b"\t/// Words that somebody typed in Power BI Desktop.\r\n" + text[at:])
        now = files_of(self.folder)
        self.press(page)
        self.told(page, f"{CHANGED} {AS_IT_IS} No longer on the list: support_oppose.")
        expect(page.get_by_text("The model holds other words, and nobody signed them here. They are left alone.")).to_be_visible()
        self.assertEqual(files_of(self.folder), now)
        self.accessible(page)
        self.shot(page, "6-the-file-changed-since")
        self.press(page, "Publish 3 descriptions")
        self.told(page, "3 descriptions published.")

    def test_what_is_new_on_the_list_is_marked(self):
        def sign(name):
            page = self.item(name)
            page.get_by_role("button", name="Sign it").click()
            page.get_by_role("button", name="Continue").click()
            self.prove(page, ONE)
            page.get_by_role("link", name="Publish it").wait_for()        # only then it is in the ledger
            return page
        page = sign("amount")
        page.get_by_role("link", name="Publish it").click()
        expect(page.get_by_role("button", name="Publish 1 description")).to_be_visible()
        sign("support_oppose")
        self.press(page, "Publish 1 description")
        self.told(page, f"Nothing was published. Somebody signed or withdrew something since you looked. {AS_IT_IS} What changed is marked.")
        expect(page.locator("li.changed")).to_have_count(1)
        expect(page.locator("li.changed")).to_contain_text("New on the list")
        expect(page.locator("li.changed")).to_contain_text("support_oppose")
        self.accessible(page)
        self.assertEqual(files_of(self.folder), self.at_first)
        self.press(page, "Publish 2 descriptions")
        self.told(page, "2 descriptions published.")
        expect(page.locator("li.changed")).to_have_count(0)

    def test_a_list_that_wasn_t_read_again_can_t_be_published(self):
        page = self.signed()
        path, held, sent = self.table(), [], []
        path.write_bytes(path.read_bytes() + b"\n")
        page.on("request", lambda r: sent.append(1) if r.method == "POST" and r.url.endswith("/api/descriptions/publish") else None)
        page.route(re.compile(r"/api/descriptions/publish\?|/api/descriptions/publish$"), lambda r: held.append(r) if r.request.method == "GET" else r.continue_())
        self.press(page)
        button = page.locator("button.main")
        for _ in range(200):
            if held:
                break
            page.wait_for_timeout(50)
        self.assertEqual(len(held), 1)
        expect(button).to_have_text("Working…")                            # it is being read: the old list is still there, and its button does nothing
        expect(button).to_have_attribute("aria-disabled", "true")
        button.evaluate("(b) => b.click()")
        held[0].abort()
        self.told(page, CHANGED)
        expect(page.get_by_text(AS_IT_IS)).to_have_count(0)
        expect(page.get_by_role("button", name=re.compile("^Publish"))).to_have_count(0)
        self.assertEqual(len(sent), 1)

    def test_two_windows_and_an_old_list(self):
        page = self.signed()
        token = page.evaluate("async () => (await (await fetch('/api/descriptions/publish')).json()).token")
        self.press(page)
        self.told(page, f"{FOUR} published.")
        now = files_of(self.folder)
        again = page.evaluate("""async (token) => (await (await fetch('/api/descriptions/publish', {method: 'POST', headers: {'content-type': 'application/json'},
                                 body: JSON.stringify({token})})).json())""", token)
        self.assertEqual((again["result"], files_of(self.folder)), ("not done", now))

    def test_an_answer_that_never_came(self):
        """The page says it doesn't know, sends nothing again, and looks in the model when asked."""
        for reached in (True, False):
            with self.subTest(reached=reached):
                self.start_again()
                page = self.signed()
                sent = []

                def lost(route):
                    sent.append(1)
                    if reached:
                        route.fetch()
                    route.abort()
                page.route(re.compile(r"/api/descriptions/publish$"), lambda r: lost(r) if r.request.method == "POST" else r.continue_())
                self.press(page)
                self.told(page, "We don't know if this was written.")
                self.accessible(page)
                page.get_by_role("button", name="Look in the model").click()
                self.told(page, "The descriptions published." if reached else "Nothing was written. The model is as it was.")
                self.assertEqual((len(sent), files_of(self.folder) != self.at_first), (1, reached))

    def test_pressed_twice_is_sent_once(self):
        page = self.signed()
        button = page.get_by_role("button", name=f"Publish {FOUR}", exact=True)
        button.evaluate("(b) => { b.click(); b.click(); b.click() }")
        self.told(page, f"{FOUR} published.")
        self.assertEqual(len([a for a in self.asked if a.endswith("/api/descriptions/publish")]), 3)      # a look, the press, and a look after it

    def test_somebody_who_can_t(self):
        self.signed()
        for who in ("Contoso Analyst", "Contoso Viewer"):
            page = self.signed_in(who, where=f"/{HERE}")
            expect(page.get_by_role("heading", level=1, name="Publish")).to_be_visible()
            settled(page)
            expect(page.get_by_text(re.compile("You can read this, but not publish it|There is no model here"))).to_be_visible()
            expect(page.get_by_role("button", name=re.compile("^(Publish|Undo)"))).to_have_count(0)
            self.accessible(page)

    def test_narrow_windows(self):
        page = self.signed(NARROW)
        fits(page)
        self.accessible(page)
        self.shot(page, "1-what-will-be-published-narrow")
        page.set_viewport_size(ZOOMED)
        fits(page)
        self.accessible(page)
        self.press(page)
        until(lambda: files_of(self.folder) != self.at_first)
        self.told(page, "published")
        fits(page)


if __name__ == "__main__":
    unittest.main()
