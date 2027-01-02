"""Proving who you are at a signature, in a real browser (platform plan, commit 2): the way there and back, what comes back with it, and what the page
says when nothing was signed. The people and the sign-in service are made up. SHOTS: a folder for pictures, set by whoever wants them, and otherwise none."""

from __future__ import annotations

import dataclasses
import datetime as dt
import re
import shutil
import unittest
from pathlib import Path
from unittest import mock

from playwright.sync_api import expect

from tests.fake_oidc import PEOPLE
from tests.test_clocks import AGREE
from tests.test_sign_in_screens import SignInBrowser
from tests.test_web_screens import LAPTOP, NARROW

from countersign_core import practice, proofs, signing

SHOTS: Path | None = None
EXPLAIN, ACCEPT = "Explain how it's loaded", "Accept as an exception"
WORDS = "The stores send these files every week"
PROVE, TAKE = "Prove it's me and sign", "Prove it's me and withdraw"


class ProofScreens(SignInBrowser):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ledger = cls.copy.project.root / "governance/signoffs.jsonl"
        cls.before = cls.ledger.read_bytes()

    def setUp(self):
        super().setUp()
        self.addCleanup(self.start_again)

    def start_again(self) -> None:
        self.ledger.write_bytes(self.before)
        shutil.rmtree(self.copy.project.root / proofs.FOLDER, ignore_errors=True)
        self.app.session._forget()
        self.there.people.update(PEOPLE)
        self.there.claims, self.there.ignores = lambda c: c, False

    # ---- helpers

    def shot(self, page, name: str) -> None:
        if SHOTS:
            page.screenshot(path=SHOTS / f"{name}.png", full_page=True)

    def where(self, table: str) -> str:
        from countersign_core import lineage_screens
        view = self.app.session.reading().view
        model = next(m for m in lineage_screens.models(view)["items"] if m["name"] == "Contoso Stores")
        return "/#/table/" + next(r["id"] for r in lineage_screens.tables(view, model["id"])["items"] if r["table"] == table)

    def decide(self, page):
        return page.locator("section.card").filter(has=page.get_by_role("heading", level=2, name="Decide", exact=True))

    def fill(self, page) -> None:
        self.decide(page).get_by_role("button", name=EXPLAIN).click()
        page.get_by_label("How it's loaded").fill(WORDS)
        page.get_by_label("Kind of source").fill("file upload")
        page.get_by_label("Team").select_option("Stores team")

    def go_on(self, page) -> None:
        page.get_by_role("button", name="Continue").click()
        expect(page.get_by_role("heading", name=re.compile("^You are about to "))).to_be_focused()

    def tick(self, page, name: str = "Postcodes") -> None:
        page.get_by_label("I have checked this").check()
        page.get_by_label("Type the table's name").fill(name)

    def ready(self, who: str = "Contoso Owner", size=LAPTOP):
        page = self.signed_in(who, size, self.where("Postcodes"))
        self.fill(page)
        self.go_on(page)
        self.tick(page)
        return page

    def leave(self, page, button: str = PROVE) -> None:
        page.get_by_role("button", name=button).click()
        page.wait_for_url(f"{self.there.issuer}/**")

    def prove(self, page, who: str = "Contoso Owner", button: str = PROVE) -> None:
        self.leave(page, button)
        page.get_by_role("link", name=who, exact=True).click()
        page.wait_for_url(f"{self.app.url}/#/**")

    def signed(self) -> int:
        return len(self.ledger.read_bytes()[len(self.before):].splitlines())

    def the_form_is_back(self, page, words: str, look: str = "notice") -> None:
        """The message has the form under it, with everything that was typed, and the address says nothing."""
        expect(self.decide(page).get_by_role("alert")).to_contain_text(words)
        expect(self.decide(page).get_by_role("alert")).to_contain_text("Nothing was signed.")
        expect(self.decide(page).get_by_role("alert")).to_have_class(look)                       # the red bar is for a refusal only
        self.assertEqual([page.get_by_label("How it's loaded").input_value(), page.get_by_label("Kind of source").input_value(), page.get_by_label("Team").input_value()],
                         [WORDS, "file upload", "Stores team"])
        self.assertRegex(page.url, r"/#/table/[^/]+$")
        self.assertEqual(self.signed(), 0)

    # ---- signing and withdrawing

    def test_prove_and_sign_and_take_it_back(self):
        page = self.ready()
        expect(self.decide(page)).to_contain_text("Next you sign in again, to prove that it's you who signs the explanation for Postcodes.")
        expect(page.get_by_role("button", name=PROVE)).to_have_accessible_description(re.compile("the explanation for Postcodes.*10 minutes, the time on the sign-in page included"))
        self.accessible(page)
        self.shot(page, "1-prove-its-me-and-sign")
        self.prove(page)
        result = page.get_by_role("status").filter(has_text="Signed.")
        expect(result).to_contain_text("Postcodes is now: Declared source, by an owner.")
        expect(result).to_contain_text("The explanation for ")
        expect(result).to_be_focused()
        self.assertEqual(self.signed(), 1)
        self.assertRegex(page.url, r"/#/table/[^/]+$")
        self.accessible(page)
        self.shot(page, "3-signed-with-a-way-back")
        page.reload()                                                      # nothing is sent a second time
        page.get_by_role("heading", level=1, name="Postcodes").wait_for()
        self.assertEqual(self.signed(), 1)
        card = page.locator(".said").first
        card.get_by_role("button", name="Withdraw").click()
        card.get_by_label("Reason").fill("The team loads them another way now")
        self.go_on(page)
        self.tick(page)
        self.accessible(page)
        self.prove(page, button=TAKE)
        expect(page.get_by_role("status").filter(has_text="Withdrawn.")).to_be_visible()
        self.assertEqual(self.signed(), 2)
        self.assertTrue(signing.verify(self.copy.project).proofs.ok)

    def test_the_button_right_after_signing_withdraws_that_one(self):
        page = self.ready()
        self.prove(page)
        page.get_by_role("button", name="Withdraw what you just signed").click()
        expect(page.get_by_role("heading", name=re.compile("^Withdraw the explanation for "))).to_be_focused()
        expect(page.get_by_label("Reason")).to_be_visible()

    def test_withdrawing_on_decisions(self):
        page = self.signed_in(where="/#/decisions")
        card = page.locator(".said").filter(has=page.get_by_role("button", name=re.compile("^Withdraw"))).filter(has_text="Footfall").first
        card.get_by_role("button", name=re.compile("^Withdraw")).click()
        page.get_by_label("Reason").fill("The team loads them another way now")
        self.go_on(page)
        page.get_by_label("I have checked this").check()
        name = page.locator("label b").inner_text()
        page.get_by_label(re.compile("^Type the .* name to withdraw")).fill(name)
        self.prove(page, "Cancel", TAKE)
        expect(page.get_by_role("alert")).to_contain_text("You came back without signing in. Nothing was withdrawn.")
        expect(page.get_by_role("alert")).to_have_class("told")
        self.assertEqual(page.get_by_label("Reason").input_value(), "The team loads them another way now")
        self.go_on(page)
        page.get_by_label("I have checked this").check()
        page.get_by_label(re.compile("^Type the .* name to withdraw")).fill(name)
        self.prove(page, button=TAKE)
        expect(page.get_by_role("status").filter(has_text="Withdrawn.")).to_be_visible()
        self.assertEqual(self.signed(), 1)

    def test_two_roles(self):
        self.there.people["analyst"] = dataclasses.replace(PEOPLE["analyst"], roles=("cs-analysts", "cs-product"))
        page = self.signed_in("Contoso Analyst", where=self.where("Postcodes"))
        expect(page.locator(".signer")).to_contain_text("Contoso Analyst, Business Analyst or Product Owner")
        self.fill(page)
        roles = page.get_by_role("radiogroup", name="Sign as")
        self.assertEqual([r.is_checked() for r in roles.get_by_role("radio").all()], [False, False])
        page.get_by_role("button", name="Continue").click()
        expect(page.get_by_role("heading", name="There is 1 problem")).to_be_focused()
        self.accessible(page)
        self.shot(page, "2-which-role")
        page.get_by_role("button", name=re.compile("^Sign as:")).click()
        expect(page.get_by_label("Business Analyst")).to_be_focused()
        page.get_by_label("Product Owner").check()
        self.go_on(page)
        expect(self.decide(page)).to_contain_text("Signing as Contoso Analyst, Product Owner.")
        self.tick(page)
        self.prove(page, "Cancel")
        expect(page.get_by_label("Product Owner")).to_be_checked()        # the choice comes back too
        self.go_on(page)
        self.tick(page)
        self.prove(page, "Contoso Analyst")
        expect(page.get_by_role("status").filter(has_text="Signed.")).to_be_visible()
        self.assertIn(b'"signer_role": "Product Owner"', self.ledger.read_bytes()[len(self.before):].replace(b'":"', b'": "'))

    def test_a_viewer_has_no_button(self):
        page = self.signed_in("Contoso Viewer", where=self.where("Postcodes"))
        self.decide(page).wait_for()
        self.assertEqual(page.get_by_role("button", name=re.compile("Prove")).count(), 0)
        self.assertEqual(self.decide(page).locator("button:not([aria-disabled=true])").count(), 0)

    # ---- when nothing is signed

    def test_cancelled(self):
        page = self.ready()
        self.prove(page, "Cancel")
        self.the_form_is_back(page, "You came back without signing in.", "told")
        self.accessible(page)
        self.shot(page, "4-cancelled-with-the-form-still-filled-in")
        self.assertEqual(page.evaluate("() => [localStorage.length, sessionStorage.length]"), [0, 0])
        self.go_on(page)
        self.tick(page)
        self.prove(page)
        expect(page.get_by_role("status").filter(has_text="Signed.")).to_be_visible()

    def test_the_clocks_don_t_agree(self):
        """Said, and everything typed is still there: for a decision, and for Withdraw."""
        page = self.ready()
        with self.there.computer_behind(28):
            self.prove(page)
            expect(page.get_by_text(f"Nothing was signed. {AGREE}", exact=True)).to_be_visible()
        page.get_by_role("button", name="Back to the form").click()
        self.assertEqual([page.get_by_label("How it's loaded").input_value(), page.get_by_label("Kind of source").input_value()], [WORDS, "file upload"])
        self.assertEqual(self.signed(), 0)
        self.go_on(page)
        self.tick(page)
        self.prove(page)
        page.get_by_role("button", name="Withdraw what you just signed").click()
        page.get_by_label("Reason").fill("The team loads them another way now")
        self.go_on(page)
        self.tick(page)
        with self.there.computer_behind(28):
            self.prove(page, button=TAKE)
            expect(page.get_by_text(f"Nothing was withdrawn. {AGREE}", exact=True)).to_be_visible()
        self.accessible(page)
        page.get_by_role("button", name="Back to the form").click()
        expect(page.get_by_label("Reason")).to_have_value("The team loads them another way now")
        self.assertEqual(self.signed(), 1)

    def test_the_back_button(self):
        page = self.ready()
        self.leave(page)
        self.assertNotIn("Postcodes", page.url)
        page.go_back()
        self.the_form_is_back(page, "You came back without signing in.", "told")

    def test_a_different_person(self):
        page = self.ready()
        self.prove(page, "Contoso Analyst")
        self.the_form_is_back(page, "A different person signed in on the way.")
        self.assertNotIn("Contoso Analyst", page.locator("body").inner_text())
        self.accessible(page)
        self.shot(page, "5-a-different-person")

    def test_an_old_sign_in(self):
        page = self.ready()
        self.there.ignores = True
        self.prove(page)
        self.the_form_is_back(page, "The sign-in service used your earlier sign-in and didn't ask you again.")
        self.shot(page, "6-an-old-sign-in-refused")

    def test_a_name_in_the_proof(self):
        page = self.ready()
        self.there.claims = lambda c: {**c, "email": "owner@contoso.example"}
        self.prove(page)
        self.the_form_is_back(page, "Your sign-in service adds email to the proof.")
        expect(self.decide(page).get_by_role("alert")).to_contain_text("Token configuration")
        self.assertNotIn("owner@", page.content())

    def test_the_role_went(self):
        page = self.ready()
        self.there.people["owner"] = dataclasses.replace(PEOPLE["owner"], roles=("cs-viewers",))
        self.prove(page)
        expect(self.decide(page).get_by_role("alert")).to_have_text("The role you chose is no longer yours. Nothing was signed.")
        expect(page.locator(".signer")).to_contain_text("Signed in as: Contoso Owner, Viewer")
        self.assertEqual(self.signed(), 0)

    def test_the_time_ran_out_on_the_sign_in_page(self):
        page = self.ready()
        self.leave(page)
        type(self).now += 601
        page.get_by_role("link", name="Contoso Owner", exact=True).click()
        expect(page.get_by_role("heading", name=re.compile("^The time for this check ran out while you were on the sign-in page. Nothing was signed."))).to_be_focused()
        page.get_by_role("button", name="Check again").click()
        expect(page.get_by_role("heading", name="You are about to sign an explanation")).to_be_focused()
        self.assertEqual(self.signed(), 0)

    def test_the_facts_changed_on_the_way(self):
        page = self.ready()
        self.leave(page)
        kept = list(self.app.session._reviews._kept.values())[-1]                                       # the check this page is about
        same = dataclasses.replace(kept.seen.wish, words="Uploaded by hand from the counters every day")       # the same table, in other words
        with mock.patch.object(practice, "has_people", return_value=False):
            signing.commit(signing.plan_decision(self.copy.project, same, "contoso-owner"))
        page.get_by_role("link", name="Contoso Owner", exact=True).click()
        expect(self.decide(page).get_by_role("alert")).to_have_text(re.compile("^Someone signed this decision in the meantime. Nothing was signed for you."))
        expect(page.get_by_role("button", name=PROVE)).to_have_attribute("aria-disabled", "true")          # to be read, ticked and proved again
        self.accessible(page)
        self.shot(page, "7-the-facts-changed-in-the-meantime")
        self.assertEqual(self.signed(), 1)                                 # only the other one

    def test_a_second_window(self):
        context = self.browser.new_context(viewport=LAPTOP, locale="en-US")                 # two windows of one browser, so one session
        self.addCleanup(context.close)
        page, other = context.new_page(), context.new_page()
        for one in (page, other):
            one.set_default_timeout(20_000)
            one.goto(self.app.url + self.where("Postcodes"))
            if one is page:
                self.choose(one, "Contoso Owner")
            self.fill(one)
            self.go_on(one)
            self.tick(one)
        self.leave(page)
        self.leave(other)
        page.get_by_role("link", name="Contoso Owner", exact=True).click()
        self.the_form_is_back(page, "You went to the sign-in page again from another window")
        other.get_by_role("link", name="Contoso Owner", exact=True).click()
        expect(other.get_by_role("status").filter(has_text="Signed.")).to_be_visible()
        self.assertEqual(self.signed(), 1)

    def test_the_service_stopped(self):
        page = self.ready()
        with mock.patch.object(self.there, "configuration", {}):
            page.get_by_role("button", name=PROVE).click()
            expect(page.get_by_role("heading", name="The sign-in service can't be reached. Nothing was signed. You can still read everything here and sign out.")).to_be_focused()
        self.assertEqual(self.signed(), 0)

    def test_a_narrow_window(self):
        page = self.ready(size=NARROW)
        self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), NARROW["width"])
        self.accessible(page)
        self.shot(page, "8-narrow-window")
        self.prove(page, "Cancel")
        self.the_form_is_back(page, "You came back without signing in.", "told")
        self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), NARROW["width"])


if __name__ == "__main__":
    unittest.main()
