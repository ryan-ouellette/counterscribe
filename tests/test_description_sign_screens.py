"""Changing, rejecting and signing descriptions in a real browser (demo screens, commit 2), where people sign in again for each signature. Everything is made up and in a
throwaway practice copy. SHOTS: a folder for pictures, set by whoever wants them, and otherwise none."""

from __future__ import annotations

import json
import re
import shutil
import unittest
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.fake_ai import with_drafts
from tests.fake_oidc import PEOPLE, FakeOidc
from tests.support import ROOT
from tests.test_batch_proof import GAP, GUESSES, READY
from tests.test_clocks import AGREE
from tests.test_practice import not_a_test_run
from tests.test_sign_in_screens import SignInBrowser
from tests.test_web_screens import LAPTOP, NARROW, open_browser
from tests.waiting import each, fits, settled
from tests.web_server import serving

from countersign_core import description_review as dr, description_screens as ds, kept, practice, practice_model as pm
from countersign_core.project import Project

SHOTS: Path | None = None
MODEL = ds.model_id(pm.KEY)
WORDS = "How much money one reported expenditure spent, in US dollars."
OTHER = "Whether the spending was for the candidate or against them, as the filer said."
ONE, ALL = "Prove it's me and sign", "Prove it's me and sign all {}"


class SignTexts(SignInBrowser):
    made = staticmethod(with_drafts)                     # how its copy is made

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.copy = cls.enterClassContext(cls.made(Project(ROOT)))
        cls.project = cls.copy.project
        cls.there = cls.enterClassContext(FakeOidc())
        cls.app = cls.enterClassContext(serving(cls.project, practice.BANNER, None, lambda home: cls.there.sign_in(cls.copy, home, clock=lambda: cls.now, say=lambda _: None)))
        cls.browser = open_browser(cls.enterClassContext(sync_playwright()))
        cls.addClassCleanup(cls.browser.close)
        cls.ledger = cls.project.root / "governance/signoffs.jsonl"
        cls.ledger.touch()
        cls.project.draft_log.touch()
        cls.before = {p: p.read_bytes() for p in (cls.ledger, cls.project.draft_log, *(cls.project.drafts_dir / "powerbi").rglob("*.yml"))}

    def setUp(self):
        super().setUp()
        self.addCleanup(self.start_again)

    def start_again(self) -> None:
        for path, text in self.before.items():
            path.write_bytes(text)
        for folder in (*kept.FOLDERS.values(), f"drafts/powerbi/{pm.KEY}/rejected"):
            shutil.rmtree(self.project.root / folder, ignore_errors=True)
        self.app.session._forget()
        self.there.people.update(PEOPLE)
        self.there.claims, self.there.ignores = lambda c: c, False

    def shot(self, page, name: str) -> None:
        if SHOTS:
            settled(page).screenshot(path=SHOTS / f"{name}.png", full_page=True)

    def item(self, name: str, who: str = "Contoso Owner", size=LAPTOP):
        page = self.signed_in(who, size, f"/#/descriptions/{GAP[name]}")
        page.get_by_role("heading", level=1, name=name, exact=True).wait_for()
        return page

    def together(self, who: str = "Contoso Owner", size=LAPTOP):
        page = self.signed_in(who, size, f"/#/together/{MODEL}")
        page.get_by_role("heading", level=2, name=re.compile("Pick what you sign|Left out")).first.wait_for()
        return page

    def prove(self, page, button: str, who: str = "Contoso Owner") -> None:
        page.get_by_label("I have read").check()
        page.get_by_role("button", name=button, exact=True).click()
        page.wait_for_url(f"{self.there.issuer}/**")
        if who:
            page.get_by_role("link", name=who, exact=True).click()
            page.wait_for_url(f"{self.app.url}/#/**")

    def entries(self) -> list[dict]:
        return [json.loads(x) for x in self.ledger.read_text(encoding="utf-8").splitlines()]

    def somebody_edits(self, name: str, text: str | None = WORDS) -> None:
        """Another person, in another window. No text: they put the draft aside."""
        from countersign_core import web_identity
        p = PEOPLE["analyst"]
        signer = web_identity.find(self.project, self.there.issuer, p.subject) or "contoso-analyst"
        with web_identity.during(web_identity.Person(self.there.issuer, p.subject, p.name, ("Business Analyst",), signer, given=p.roles)):
            mark = dr.can(ds.load(self.project), GAP[name]).mark
            dr.edit(self.project, GAP[name], text, mark) if text else dr.reject(self.project, GAP[name], "It names another column.", mark)

    # ---- one item

    def test_other_words_beside_the_first_draft(self):
        page = self.item("amount")
        self.trouble.clear()                                               # the made-up sign-in page has no icon, and the browser says so once
        page.get_by_role("button", name="Change the wording").click()
        box = page.get_by_label("Your wording")
        expect(box).to_be_focused()
        expect(box).to_have_value(re.compile("Dollar amount"))
        box.fill("Ask made.up@contoso.example")
        page.get_by_role("button", name="Save my wording").click()
        expect(page.get_by_role("alert")).to_contain_text("seems to name a person")
        expect(box).to_have_value("Ask made.up@contoso.example")           # what was typed stays
        box.fill(WORDS)
        page.get_by_role("button", name="Save my wording").click()
        expect(page.get_by_text("Saved. Nothing is signed yet.")).to_be_visible()
        expect(page.get_by_text("A person changed the wording.")).to_be_visible()
        expect(page.locator("main")).to_contain_text("Gemini's first draft: “Dollar amount")
        self.accessible(page)
        self.shot(page, "4-an-edited-draft")
        self.assertEqual((self.entries(), self.trouble), ([], []))

    def test_rejected_with_why(self):
        page = self.item("purpose")
        page.get_by_role("button", name="Reject…").click()
        page.get_by_role("button", name="Reject this draft").click()
        expect(page.get_by_role("alert")).to_contain_text("Say why")
        page.get_by_label("Why it isn't right").fill("It doesn't say who wrote these words: the group that spent the money")
        page.get_by_role("button", name="Reject this draft").click()
        expect(page.get_by_role("heading", name="The last draft was rejected")).to_be_visible()
        expect(page.get_by_text("Reason: It doesn't say who wrote these words")).to_be_visible()
        expect(page.get_by_role("button", name="Sign it")).to_have_count(0)
        self.accessible(page)
        self.shot(page, "5-a-rejected-draft")

    def test_sign_one(self):
        page = self.item("amount")
        page.get_by_role("button", name="Sign it").click()
        page.get_by_role("button", name="Continue").click()
        expect(page.get_by_role("heading", name="You are about to sign this description")).to_be_focused()
        button = page.get_by_role("button", name=ONE, exact=True)
        expect(button).to_have_attribute("aria-disabled", "true")
        page.get_by_label("I have read").check()
        self.accessible(page)
        self.shot(page, "6-signing-one")
        self.prove(page, ONE)
        expect(page.get_by_role("status").filter(has_text="Signed.")).to_be_focused()
        expect(page.get_by_text("Signed, not in the model yet")).to_be_visible()
        expect(page.get_by_text(re.compile(r"^By the Business Owner on \d+ \w{3} 20\d\d at \d+:\d\d [AP]M [A-Z]{2,5}"))).to_be_visible()
        self.accessible(page)
        entries = self.entries()
        self.assertEqual((len(entries), entries[0]["item"], "batch_id" in entries[0]), (1, pm.key_of(next(g for g in pm.GAPS if g[2] == "amount")), False))
        expect(page).not_to_have_url(re.compile("back"))

    def test_a_best_guess_is_signed_only_when_it_was_ticked(self):
        page = self.item("purpose")
        page.get_by_role("button", name="Sign it").click()
        expect(page.get_by_role("button", name="Continue")).to_have_attribute("aria-disabled", "true")
        expect(page.get_by_text("Tick that you checked this best guess.")).to_be_visible()
        page.get_by_label("I checked this best guess").check()
        page.get_by_role("button", name="Continue").click()
        expect(page.locator(".step .guess")).to_contain_text("Best guess.")
        self.prove(page, ONE)
        expect(page.get_by_role("status").filter(has_text="Signed.")).to_be_visible()
        self.assertIn("best_guess", kept.kept(self.project, kept.DEFINITIONS).read(self.entries()[0]["fingerprint"].removeprefix("sha256:")).decode())

    def test_back_without_signing_in(self):
        page = self.item("purpose")
        page.get_by_role("button", name="Sign it").click()
        page.get_by_label("I checked this best guess").check()
        page.get_by_role("button", name="Continue").click()
        self.prove(page, ONE, "Cancel")
        expect(page.get_by_role("alert")).to_contain_text("You came back without signing in. Nothing was signed.")
        expect(page.get_by_label("I checked this best guess")).to_be_checked()
        self.assertEqual(self.entries(), [])

    def test_somebody_changed_it_while_it_was_open(self):
        page = self.item("amount")
        page.get_by_role("button", name="Change the wording").click()
        page.get_by_label("Your wording").fill("My own words for what this column holds.")
        self.somebody_edits("amount")
        page.get_by_role("button", name="Save my wording").click()
        expect(page.get_by_role("alert")).to_contain_text(dr.NEW_DRAFT)
        expect(page.locator("main")).to_contain_text(WORDS)
        expect(page.get_by_label("Your wording")).to_have_value("My own words for what this column holds.")

    def test_somebody_who_doesn_t_own_it_and_a_viewer(self):
        page = self.item("amount", "Contoso Analyst")
        expect(page.get_by_text("Only the owner of this model signs its descriptions.")).to_be_visible()
        expect(page.get_by_role("button", name="Sign it")).to_have_count(0)
        expect(page.get_by_role("button", name="Change the wording")).to_be_visible()
        page = self.item("amount", "Contoso Viewer")
        for button in each(page.locator(".blocked").get_by_role("button")):
            expect(button).to_have_attribute("aria-disabled", "true")
        expect(page.get_by_role("button", name="Change the wording")).to_have_count(0)

    # ---- the list

    def test_eight_with_one_sign_in(self):
        page = self.signed_in(where="/#/descriptions")
        page.get_by_role("link", name="Sign several at once").click()
        expect(page.get_by_role("heading", name="4 ready")).to_be_visible()
        expect(page.get_by_role("checkbox", checked=True)).to_have_count(4)
        expect(page.locator(".guess")).to_contain_text("Tick only the ones you checked yourself.")
        for name in GUESSES:
            page.get_by_role("checkbox", name=name).check()
        self.accessible(page)
        self.shot(page, "7a-picking-the-eight")
        page.get_by_role("button", name="Read all 8 and sign").click()
        expect(page.get_by_role("heading", name="You are about to sign 8 descriptions")).to_be_focused()
        expect(page.locator("ol.signing > li")).to_have_count(8)
        expect(page.locator("ol.signing .guess")).to_have_count(4)
        page.get_by_label("I have read all 8").check()
        self.accessible(page)
        self.shot(page, "7b-the-eight-before-the-proof")
        self.assertEqual(self.entries(), [])
        self.prove(page, ALL.format(8))
        expect(page.get_by_role("status").filter(has_text="8 descriptions signed.")).to_be_focused()
        self.accessible(page)
        self.shot(page, "8-the-eight-after-the-proof")
        entries = self.entries()
        self.assertEqual((len(entries), len({e["proof"] for e in entries}), len({e["batch_id"] for e in entries}), sum(bool(e.get("batch_exception")) for e in entries)), (8, 1, 1, 4))
        page.get_by_role("link", name="see them in the list").click()
        expect(page.get_by_text("8 · Signed, not in the model yet")).to_be_visible()

    def test_one_changed_on_the_way_and_none_is_signed(self):
        page = self.together()
        page.get_by_role("button", name="Read all 4 and sign").click()
        self.prove_while(page, lambda: self.somebody_edits("amount"))
        expect(page.get_by_role("alert")).to_have_text("Nothing was signed. The draft for amount (column in Independent Expenditures) changed since you opened this list. Read it again, then sign.")
        item = self.marked(page, "amount", "Dollar amount")
        expect(page.locator("ol.signing > li")).to_have_count(4)
        page.get_by_role("alert").get_by_role("link", name="amount").click()
        expect(item).to_be_focused()
        expect(item).to_be_in_viewport()
        expect(page).to_have_url(re.compile("#/together/"))
        expect(page.get_by_label("I have read all 4")).not_to_be_checked()   # they read it again, and prove it again
        self.accessible(page)
        self.shot(page, "9-refused-because-one-changed")
        self.assertEqual(self.entries(), [])

    def test_the_clocks_don_t_agree_and_the_picks_stay(self):
        page = self.together()
        page.get_by_role("checkbox", name="support_oppose").uncheck()
        page.get_by_role("checkbox", name="purpose").check()
        page.get_by_role("button", name="Read all 4 and sign").click()
        with self.there.computer_behind(28):
            self.prove(page, ALL.format(4))
            expect(page.get_by_text(f"Nothing was signed. {AGREE}", exact=True)).to_be_visible()
        self.accessible(page)
        self.shot(page, "13-the-clocks-don-t-agree")
        self.assertEqual(self.entries(), [])
        page.get_by_role("button", name="Back", exact=True).click()
        expect(page.get_by_role("checkbox", name="support_oppose")).not_to_be_checked()
        expect(page.get_by_role("checkbox", name="purpose")).to_be_checked()
        page.get_by_role("button", name="Read all 4 and sign").click()
        self.prove(page, ALL.format(4))                                    # the clock was put right
        expect(page.get_by_role("status").filter(has_text="Signed")).to_be_visible()
        self.assertEqual(len(self.entries()), 4)

    def marked(self, page, name: str, old: str, now: str = WORDS):
        """The item that changed: its label has an icon and a word, it has a border of its own, and both wordings are there."""
        item = page.locator(".changed").filter(has_text=name)
        expect(item).to_have_count(1)
        expect(item.get_by_text("Changed", exact=True)).to_be_visible()
        expect(item.locator(".status .icon").first).to_be_visible()
        self.assertGreater(item.evaluate("(e) => parseFloat(getComputedStyle(e).borderLeftWidth)"), 5)
        expect(item.locator(".before")).to_contain_text(old)
        expect(item).to_contain_text(now)
        return item

    def test_several_changed_on_the_way(self):
        for size in (LAPTOP, NARROW):
            self.start_again()
            page = self.together(size=size)
            page.get_by_role("button", name="Read all 4 and sign").click()
            self.prove_while(page, lambda: (self.somebody_edits("amount"), self.somebody_edits("support_oppose", OTHER)))
            alert = page.get_by_role("alert")
            expect(alert).to_contain_text("Nothing was signed. 2 descriptions changed since you opened this list:")
            expect(alert.get_by_role("listitem")).to_have_text([re.compile(r"^%s \(column in Independent Expenditures\): its draft changed\.$" % n) for n in ("support_oppose", "amount")])
            expect(alert).to_contain_text("Read them again, then sign.")
            self.marked(page, "amount", "Dollar amount")
            item = self.marked(page, "support_oppose", "", OTHER)
            expect(page.locator(".changed")).to_have_count(2)
            alert.get_by_role("link", name="support_oppose").click()
            expect(item).to_be_focused()
            fits(page)
            self.accessible(page)
            self.shot(page, "9b-refused-because-two-changed" + ("-narrow" if size == NARROW else ""))
        self.assertEqual(self.entries(), [])

    def test_changed_before_the_list_was_read(self):
        """Somebody saves other words while this person is still picking. What the draft said when they opened the list, only their page knows."""
        page = self.together()
        page.get_by_role("checkbox", name="purpose").check()
        self.somebody_edits("amount")
        self.somebody_edits("purpose", OTHER)
        page.get_by_role("button", name="Read all 5 and sign").click()
        expect(page.get_by_role("alert")).to_contain_text("2 descriptions changed since you opened this list:")
        self.marked(page, "amount", "Dollar amount")
        self.marked(page, "purpose", "", OTHER)
        expect(page.get_by_role("checkbox", name="purpose")).not_to_be_checked()       # they ticked other words
        self.accessible(page)
        self.shot(page, "9c-changed-while-picking")
        page.get_by_role("button", name="Read all 4 and sign").click()
        expect(page.get_by_role("heading", name="You are about to sign 4 descriptions")).to_be_focused()
        expect(page.locator(".changed")).to_have_count(0)

    def test_one_that_was_put_aside_on_the_way(self):
        """It isn't in the list any more, so its name leads to the line that says why."""
        page = self.together()
        page.get_by_role("button", name="Read all 4 and sign").click()
        self.prove_while(page, lambda: self.somebody_edits("amount", None))
        alert = page.get_by_role("alert").filter(has_text="Nothing was signed.")
        expect(alert).to_contain_text("amount (column in Independent Expenditures) can't be signed any more.")
        expect(alert).to_contain_text("Look at the list again before you sign.")
        alert.get_by_role("link", name="amount").click()
        item = page.locator("li.changed").filter(has_text="its draft was rejected")
        expect(item).to_be_focused()
        expect(item.get_by_text("Changed", exact=True)).to_be_visible()
        self.accessible(page)
        self.assertEqual(self.entries(), [])

    def test_the_one_item_changed_on_its_own_page(self):
        page = self.item("amount")
        page.get_by_role("button", name="Sign it").click()
        self.somebody_edits("amount")
        page.get_by_role("button", name="Continue").click()
        expect(page.get_by_role("alert")).to_contain_text("The draft for amount (column in Independent Expenditures) changed since you opened this page. Read it again, then sign.")
        self.marked(page, "", "Dollar amount")
        self.accessible(page)
        page.get_by_role("button", name="Continue").click()
        page.get_by_label("I have read this").check()
        page.get_by_role("button", name=ONE, exact=True).click()
        page.wait_for_url(f"{self.there.issuer}/**")
        self.somebody_edits("amount", OTHER)
        page.get_by_role("link", name="Contoso Owner", exact=True).click()
        page.wait_for_url(f"{self.app.url}/#/**")
        self.marked(page, "", WORDS, OTHER)
        self.assertEqual(self.entries(), [])

    def prove_while(self, page, happens) -> None:
        page.get_by_label("I have read").check()
        page.get_by_role("button", name=ALL.format(4), exact=True).click()
        page.wait_for_url(f"{self.there.issuer}/**")
        happens()
        page.get_by_role("link", name="Contoso Owner", exact=True).click()
        page.wait_for_url(f"{self.app.url}/#/**")

    def test_cancelled_the_picks_come_back(self):
        page = self.together()
        page.get_by_role("checkbox", name="support_oppose").uncheck()
        page.get_by_role("checkbox", name="purpose").check()
        page.get_by_role("button", name="Read all 4 and sign").click()
        self.prove(page, ALL.format(4), "Cancel")
        expect(page.get_by_role("alert")).to_contain_text("Nothing was signed.")
        expect(page.get_by_role("checkbox", name="support_oppose")).not_to_be_checked()
        expect(page.get_by_role("checkbox", name="purpose")).to_be_checked()
        self.assertEqual(self.entries(), [])

    def test_going_back_takes_the_check_down(self):
        page = self.together()
        page.get_by_role("button", name="Read all 4 and sign").click()
        page.get_by_role("button", name="Cancel").click()
        expect(page.locator("ol.signing")).to_have_count(0)
        for name in READY:
            page.get_by_role("checkbox", name=name).uncheck()
        expect(page.get_by_text("Pick at least one.")).to_be_visible()

    def test_a_different_person_signs_nothing(self):
        page = self.together()
        page.get_by_role("button", name="Read all 4 and sign").click()
        self.prove(page, ALL.format(4), "Contoso Analyst")
        expect(page.get_by_role("alert")).to_contain_text("A different person signed in on the way.")
        self.assertEqual(self.entries(), [])

    def test_a_narrow_window(self):
        page = self.together(size=NARROW)
        page.get_by_role("button", name="Read all 4 and sign").click()
        page.get_by_label("I have read all 4").check()
        fits(page)
        self.accessible(page)
        self.shot(page, "7c-signing-four-narrow")

    def test_somebody_who_can_t_sign_them(self):
        page = self.together("Contoso Analyst")
        expect(page.get_by_text("You can read these, but not sign them.")).to_be_visible()
        expect(page.get_by_role("button", name=re.compile("and sign"))).to_have_count(0)
        for box in each(page.get_by_role("checkbox")):
            expect(box).to_be_disabled()


if __name__ == "__main__":
    unittest.main()
