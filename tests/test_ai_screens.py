"""Asking AI in a real browser (demo screens, commit 4), with a stand-in model: drafts while they come, every way it can go wrong, another wording beside the old one, and writing
it oneself. Everything is made up and in a throwaway practice copy. SHOTS as in test_description_sign_screens."""

from __future__ import annotations

import re
import shutil
import threading
import unittest
from unittest import mock

from playwright.sync_api import expect

from tests import fake_ai, test_description_sign_screens as signing
from tests.fake_ai import Held, Reword, raises
from tests.fake_drafter import StandIn
from tests.test_batch_proof import GAP
from tests.test_description_sign_screens import ONE
from tests.test_web_screens import LAPTOP, NARROW
from tests.waiting import each, fits, until

from ai_gateway import RateLimited, Unavailable, Unreachable  # noqa: E402

from countersign_core import practice, practice_model as pm
import asking  # noqa: E402  (scripts/web_app)


class AskScreens(signing.SignTexts):
    made = staticmethod(practice.make)                   # without one draft, as a person gets it

    for _name in [n for n in dir(signing.SignTexts) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    def setUp(self):
        self.enterContext(mock.patch.object(asking, "AGAIN", 0.1))
        self.ai = self.enterContext(fake_ai.here(self.project))
        for field, value in (("_ai", self.ai), ("_job", None)):
            self.enterContext(mock.patch.object(self.app.session.asking, field, value))
        super().setUp()

    def start_again(self):
        self.ai.work.stop.set()
        self.ai.finish()
        until(self.gone)
        super().start_again()

    def gone(self) -> bool:
        """No draft is left. Windows keeps a file that an open page is reading at that moment."""
        folder = self.project.drafts_dir / "powerbi"
        shutil.rmtree(folder, ignore_errors=True)
        return not folder.exists()

    def list(self, who: str = "Contoso Owner", size=LAPTOP):
        page = self.signed_in(who, size, "/#/descriptions")
        page.get_by_role("table", name="Items of FEC Practice").wait_for()
        return page

    def press(self, page, name: str) -> None:
        page.get_by_role("button", name=name, exact=True).click()

    def says(self, page, words) -> None:
        expect(page.get_by_role("status").filter(has_text=words).first).to_be_visible()

    def shots(self, page, name: str) -> None:
        self.accessible(page)
        self.shot(page, name)

    def test_drafts_come_while_somebody_reads(self):
        for size, name in ((LAPTOP, "ai-at-work"), (NARROW, "ai-at-work-narrow")):
            with self.subTest(name):
                self.ai.responder = held = Held(2)
                page = self.list(size=size)
                self.press(page, "See exactly what is sent")
                self.says(page, "This is every word that would go to Gemini. Nothing has been sent.")
                self.press(page, "Ask AI for 10 drafts")
                self.assertTrue(held.there.wait(30))
                self.says(page, re.compile(r"Asking Gemini about .+: \d items?\. 2 of 2 tables\."))
                expect(page.get_by_text(re.compile(r"\d drafts saved so far\."))).to_be_visible()
                each(page.get_by_role("table").locator("tbody tr").filter(has_text=re.compile("Best guess|Draft ready")))
                fits(page)
                self.shots(page, name)
                held.go_on.set()
                self.says(page, "Gemini made 10 drafts. Read them before you sign.")
                expect(page.get_by_role("table").locator("tbody tr").filter(has_text=re.compile("Best guess|Draft ready"))).to_have_count(10)
                expect(page.get_by_text("Made earlier")).to_have_count(0)
                self.start_again()
                self.app.session.asking._job = None

    def test_busy_and_it_goes_on(self):
        self.ai.wait_for = go_on = threading.Event()
        tries = []

        def busy_once(*args):
            tries.append(1)
            if len(tries) == 1:
                raise Unavailable("HTTP 503")
            return StandIn()(*args)
        self.ai.responder = busy_once
        page = self.list()
        self.press(page, "Ask AI for 10 drafts")
        self.says(page, "Gemini is busy. Trying again in 15 seconds.")
        self.shots(page, "ai-busy")
        go_on.set()
        self.says(page, "Gemini made 10 drafts.")

    def test_the_limit_and_the_rest(self):
        self.ai.responder = StandIn(limit_at=2, again=34)
        page = self.list()
        self.press(page, "Ask AI for 10 drafts")
        self.says(page, re.compile(r"^Gemini's limit is reached, so this stopped\. 2 drafts are saved, 8 items are left\. Gemini says to try again in a minute\.$"))
        rest = page.get_by_role("button", name="Ask for the rest")
        expect(rest).to_be_visible()
        self.shots(page, "ai-limit-reached")
        self.ai.responder = StandIn()
        rest.click()
        expect(page.get_by_role("table").locator("tbody tr").filter(has_text=re.compile("Best guess|Draft ready"))).to_have_count(10)

    def test_no_internet_and_drafts_made_earlier(self):
        self.ai.responder = raises(Unreachable("no way"))
        for size, name in ((LAPTOP, "no-internet"), (NARROW, "no-internet-narrow")):
            page = self.list(size=size)
            expect(page.get_by_role("button", name="Show drafts made earlier")).to_have_count(0 if size == LAPTOP else 1)
            self.press(page, "Ask AI for 10 drafts") if size == LAPTOP else None
            self.says(page, "Gemini can't be reached. Nothing was drafted.")
            expect(page.get_by_role("button", name="Show drafts made earlier")).to_be_visible()
            fits(page)
            self.shots(page, name)
        self.press(page, "Show drafts made earlier")
        expect(page.get_by_text(re.compile(r"8 drafts here were made earlier: Gemini, .* 2026\. Not asked now\."))).to_be_visible()
        expect(page.get_by_role("table").locator("tbody tr").filter(has_text="Made earlier: Gemini")).to_have_count(8)
        self.shots(page, "drafts-made-earlier-narrow")
        page = self.item("amount")
        expect(page.get_by_text(re.compile(r"Made earlier: Gemini, \d+ Dec 2026\. Not asked now\."))).to_be_visible()

    def with_one(self, name: str = "amount", **more):
        pm.made_earlier(self.project)
        return self.item(name, **more)

    def wish(self, page, words: str) -> None:
        self.press(page, "Ask AI to change it…")
        page.get_by_label("What should be different?").fill(words)
        self.press(page, "Ask for a new wording")

    def test_both_wordings_side_by_side(self):
        self.ai.responder = Reword("The dollar amount that lawyers check for this one expenditure.")
        page = self.with_one()
        self.wish(page, "Shorter, and say that lawyers check it")
        expect(page.get_by_role("heading", name="Which wording do you keep?")).to_be_focused()
        expect(page.get_by_text("From you, not from a source:")).to_be_visible()
        self.shots(page, "ask-for-a-change")
        page.set_viewport_size(NARROW)
        fits(page)
        self.shots(page, "ask-for-a-change-narrow")
        page.set_viewport_size(LAPTOP)
        self.press(page, "Keep the new wording")
        self.says(page, "The new wording is kept. Nothing is signed yet.")
        expect(page.get_by_text("because a person asked for it.")).to_be_visible()
        expect(page.get_by_text("These words come from that person, and not from a source: lawyers, check.")).to_be_visible()

    def test_an_instruction_held_back_stays_on_the_page(self):
        self.ai.responder = reword = Reword()
        page = self.with_one()
        self.wish(page, "Ask made.up@contoso.example what it means")
        self.says(page, "Nothing was sent. What you typed seems to name a person")
        expect(page.get_by_label("What should be different?")).to_have_value("Ask made.up@contoso.example what it means")
        self.assertEqual(reword.prompts, [])
        self.shots(page, "an-instruction-held-back")

    def test_write_it_myself_and_sign_it(self):
        page = self.item("party_code")
        expect(page.get_by_role("button", name="Ask AI", exact=True)).to_be_visible()
        self.press(page, "Write it myself")
        box = page.get_by_label("Your description")
        expect(box).to_be_focused()
        box.fill("The party that the candidate belongs to, as a short code from the filing.")
        self.shots(page, "writing-it-myself")
        self.press(page, "Save my description")
        expect(page.get_by_role("heading", name="Written by a person")).to_be_visible()
        expect(page.get_by_text("A person wrote this, without AI. It cites no source.")).to_be_visible()
        self.shots(page, "written-by-a-person")
        self.press(page, "Sign it")
        self.press(page, "Continue")
        self.prove(page, ONE)
        expect(page.get_by_text("A person wrote it, without AI.")).to_be_visible()
        self.assertEqual(self.entries()[-1]["note"], "written by a person, no AI and no source")

    def test_after_a_rejection_there_are_two_ways_on(self):
        page = self.with_one("purpose")
        self.press(page, "Reject…")
        page.get_by_label("Why it isn't right").fill("It doesn't say who wrote these words: the group that spent the money")
        self.press(page, "Reject this draft")
        expect(page.get_by_role("heading", name="The last draft was rejected")).to_be_visible()
        expect(page.get_by_text("Reason: It doesn't say who wrote these words")).to_be_visible()
        expect(page.get_by_role("button", name="Ask AI", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Write it myself")).to_be_visible()
        self.shots(page, "after-a-rejection")
        self.press(page, "Ask AI")
        self.says(page, "Gemini made 1 draft. Read it before you sign.")
        expect(page.get_by_role("button", name="Sign it")).to_be_visible()

    def test_somebody_else_hears_only_that_it_is_busy(self):
        self.ai.responder = held = Held(1)
        first = self.list()
        self.press(first, "Ask AI for 10 drafts")
        self.assertTrue(held.there.wait(30))
        other = self.list("Contoso Analyst")
        expect(other.get_by_text("AI is working on another request.")).to_be_visible()
        expect(other.get_by_role("button", name=re.compile("^Ask AI|^Stop"))).to_have_count(0)
        expect(other.locator("main")).not_to_contain_text("Gemini")
        held.go_on.set()
        expect(other.get_by_text("AI is working on another request.")).to_have_count(0)


if __name__ == "__main__":
    unittest.main()
