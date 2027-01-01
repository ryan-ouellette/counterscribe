"""The real project's screens in a browser (platform plan, commit 7): signing with a proof, the page that says what is missing, and the sign-in service being down.
The project, the people and the service are made up (real_project.py). SHOTS: a folder for pictures, set by whoever wants them, and otherwise none."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from unittest import mock

from playwright.sync_api import expect, sync_playwright

from tests.real_project import real_project, served
from tests import test_proof_screens as practice_copy
from tests.test_web_screens import NARROW, Browser, open_browser
from tests.web_server import serving

from countersign_core import practice, proofs, signing

SHOTS: Path | None = None
LACKS = ["sign_in.issuer: is empty. It is the sign-in service's address, exactly as the service publishes it",
         "sign_in.roles: is empty, so nobody would get in. It says which role or group of the service gives which role here",
         "COUNTERSIGN_OIDC_SECRET: is missing or empty in .env. It is the secret that the sign-in service gives this app. Type it there yourself"]


class RealScreens(Browser):
    """What it shares with the practice copy's tests is used by name, so none of those runs twice."""
    where, decide, fill, go_on, tick, leave, prove, signed, signed_out, choose, signed_in, ready = (
        getattr(practice_copy.ProofScreens, n) for n in ("where", "decide", "fill", "go_on", "tick", "leave", "prove", "signed", "signed_out", "choose", "signed_in", "ready"))

    @classmethod
    def setUpClass(cls):
        cls.project, cls.there = cls.enterClassContext(real_project())
        cls.app = cls.enterClassContext(served(cls.project))
        cls.browser = open_browser(cls.enterClassContext(sync_playwright()))
        cls.addClassCleanup(cls.browser.close)
        cls.ledger, cls.before = cls.project.root / "governance/signoffs.jsonl", b""

    def setUp(self):
        super().setUp()
        self.addCleanup(self.start_again)

    def start_again(self) -> None:
        self.ledger.write_bytes(b"")
        shutil.rmtree(self.project.root / proofs.FOLDER, ignore_errors=True)
        self.app.session._forget()

    def page(self, *args, **more):
        opened = self.browser.new_page

        def carried(**how):
            page = opened(**how)
            self.there.carry(page)
            return page
        with mock.patch.object(self.browser, "new_page", carried):
            return super().page(*args, **more)

    def shot(self, page, name: str) -> None:
        if SHOTS:
            page.screenshot(path=SHOTS / f"{name}.png", full_page=True)

    def test_signing_for_real(self):
        page = self.ready()
        expect(self.decide(page)).to_contain_text("This goes into the real ledger, for good. It can be withdrawn later, but never taken out.")
        self.assertNotIn(practice.BANNER, page.locator("body").inner_text())
        expect(page.locator(".banner")).to_have_count(0)
        self.accessible(page)
        self.shot(page, "1-the-confirm-step-on-a-real-project")
        self.prove(page)
        expect(page.get_by_role("status").filter(has_text="Signed.")).to_be_visible()
        self.accessible(page)
        self.shot(page, "2-signed")
        self.assertEqual(self.signed(), 1)
        self.assertTrue(signing.verify(self.project).proofs.ok)
        self.assertEqual({c["name"] for c in page.context.cookies()}, {"counterscribe_real_session"})

    def test_the_confirm_step_in_a_narrow_window(self):
        page = self.ready(size=NARROW)
        self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), NARROW["width"])
        self.accessible(page)
        self.shot(page, "3-the-confirm-step-in-a-narrow-window")

    def test_the_service_is_down(self):
        page = self.ready()
        with mock.patch.object(self.there, "configuration", {}):
            page.get_by_role("button", name=practice_copy.PROVE).click()
            expect(page.get_by_role("heading", name=re.compile("^The sign-in service can't be reached. Nothing was signed."))).to_be_focused()
            self.accessible(page)
            self.shot(page, "5-the-service-is-down-at-the-proof")
            page.locator("nav").get_by_role("link", name="Decisions").click()                      # everything can still be read
            page.get_by_role("heading", level=1, name="Decisions").wait_for()
            page.get_by_role("button", name="Sign out").click()
            page.get_by_role("heading", level=1, name="Sign in").wait_for()
            page.get_by_role("button", name=re.compile("^Sign in|^Go to")).click()
            expect(page.get_by_role("alert")).to_contain_text("The sign-in service can't be reached.")
            self.shot(page, "6-the-service-is-down-at-the-start")
        self.assertEqual(self.signed(), 0)

    def test_what_is_missing(self):
        with serving(self.project, lacking=LACKS) as app:
            for size, name in ((None, "4-settings-are-missing"), (NARROW, "4b-settings-are-missing-narrow")):
                page = self.page(*([size] if size else []), url=app.url + "/#/decisions", ready=False)
                page.get_by_role("heading", level=1, name="Signing in isn't set up yet.").wait_for()
                expect(page.locator(".lacking li")).to_have_count(3)
                expect(page.locator("nav, .signer, button")).to_have_count(0)
                self.accessible(page)
                self.shot(page, name)
