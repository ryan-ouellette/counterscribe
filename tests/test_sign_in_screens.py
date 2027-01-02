"""Signing in, in a real browser (platform plan, commit 1). The app is on 127.0.0.1 and the made-up service on localhost, which a browser treats as two
sites, so these also prove which cookie is sent when. Like the other screen tests, they fail when there is no Edge or Chrome."""

from __future__ import annotations

import re
import time
import unittest
from unittest import mock

from playwright.sync_api import expect, sync_playwright

from tests.fake_ai import with_drafts
from tests.fake_oidc import SECRET, FakeOidc
from tests.support import ROOT
from tests.test_practice import not_a_test_run
from tests.test_web_screens import LAPTOP, NARROW, ZOOMED, Browser, open_browser
from tests.waiting import each
from tests.web_server import serving

from session import NO_TIME  # noqa: E402  (scripts/web_app)
from sign_in import SESSION, TRIP  # noqa: E402

from countersign_core import practice
from countersign_core.project import Project

GO = "Go to the sign-in page"


class SignInBrowser(Browser):
    """One practice copy that people sign in to, served, with a made-up service. now: what the app's session clock says, in seconds."""
    now = 0.0

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.copy = cls.enterClassContext(with_drafts(Project(ROOT), examples=True))
        cls.there = cls.enterClassContext(FakeOidc())
        cls.app = cls.enterClassContext(serving(cls.copy.project, practice.BANNER, None, lambda home: cls.there.sign_in(cls.copy, home, clock=lambda: cls.now)))
        cls.browser = open_browser(cls.enterClassContext(sync_playwright()))
        cls.addClassCleanup(cls.browser.close)

    def signed_out(self, size=LAPTOP, where: str = ""):
        page = self.page(size, self.app.url + where, ready=False)
        page.get_by_role("heading", level=1, name="Sign in").wait_for()
        return page

    def choose(self, page, name: str) -> None:
        """Press the app's button, and then a person's on the service's own page."""
        page.get_by_role("button", name=GO).click()
        page.wait_for_url(f"{self.there.issuer}/**")
        page.get_by_role("link", name=name, exact=True).click()
        page.wait_for_url(f"{self.app.url}/#/**")

    def signed_in(self, name: str = "Contoso Owner", size=LAPTOP, where: str = ""):
        page = self.signed_out(size, where)
        self.choose(page, name)
        page.get_by_role("table").first.wait_for() if not where else page.get_by_role("button", name="Sign out").wait_for()
        return page

    def a_table(self) -> str:
        """The address of a table with every kind of button."""
        view = self.app.session.reading().view
        from countersign_core import lineage_screens
        model = next(m for m in lineage_screens.models(view)["items"] if m["name"] == "Contoso Supply")
        return "/#/table/" + next(r["id"] for r in lineage_screens.tables(view, model["id"])["items"] if r["table"] == "Supplier Scorecard")


class SignInScreens(SignInBrowser):
    def test_sign_in_and_out(self):
        page = self.signed_out()
        expect(page.get_by_text("You are signed out.")).to_be_visible()
        expect(page.locator("nav")).to_have_count(0)
        self.accessible(page)
        self.choose(page, "Contoso Owner")
        expect(page.locator(".signer")).to_contain_text("Signing as: Contoso Owner, Business Owner")
        expect(page.get_by_role("table")).to_be_visible()
        expect(page.locator(".reads-only")).to_have_count(0)                # they can sign, so nothing says they can't
        self.accessible(page)
        page.get_by_role("button", name="Sign out").click()
        page.get_by_role("link", name="Log out").click()                 # the service asks first, because no token is in the address
        expect(page.get_by_text("You are signed out.")).to_be_visible()
        self.assertEqual([c["name"] for c in page.context.cookies()], [])
        self.assertEqual(self.trouble, [])

    def test_which_cookie_goes_where(self):
        """The way back brings the trip and never the session, and the visit after it brings the session."""
        page = self.signed_in()
        first = {c["name"]: c for c in page.context.cookies()}
        self.assertEqual((set(first), first[SESSION]["sameSite"], first[SESSION]["httpOnly"]), ({SESSION}, "Strict", True))
        type(self).now += 31 * 60                                         # the session ends, and the browser still has its cookie
        page.get_by_role("button", name="Read again").click()
        page.get_by_role("heading", level=1, name="Sign in").wait_for()
        self.assertIn(SESSION, [c["name"] for c in page.context.cookies()])
        sent = []
        page.on("request", lambda r: sent.append(r))
        self.choose(page, "Contoso Owner")
        page.get_by_role("button", name="Sign out").wait_for()
        cookies = [(r.url.removeprefix(self.app.url).split("?")[0], r.all_headers().get("cookie", "")) for r in sent if r.url.startswith(self.app.url)]
        back, = [c for path, c in cookies if path == "/auth/callback"]
        self.assertIn(TRIP, back)
        self.assertNotIn(SESSION, back)
        for wanted in ("/", "/api/session"):
            last = [c for path, c in cookies if path == wanted][-1]
            self.assertIn(SESSION, last, wanted)
            self.assertNotIn(TRIP, last, wanted)
        self.assertNotEqual(first[SESSION]["value"], next(c["value"] for c in page.context.cookies() if c["name"] == SESSION))

    def test_you_come_back_to_the_page_you_wanted(self):
        where = self.a_table()
        page = self.signed_in(where=where)
        self.assertEqual(page.url, self.app.url + where)
        expect(page.get_by_role("heading", level=1, name="Supplier Scorecard")).to_be_visible()

    def test_nothing_secret_is_left_in_the_browser(self):
        page = self.signed_in()
        self.assertEqual(page.evaluate("() => [localStorage.length, sessionStorage.length, document.cookie]"), [0, 0, ""])
        page.go_back()
        page.wait_for_url(f"{self.there.issuer}/**")                       # the page with the code took no place in the history
        page.go_forward()
        page.get_by_role("button", name="Sign out").wait_for()
        text = page.content() + page.url
        for value in (*self.there.tokens, "made-up-code", "state=", SECRET):
            self.assertNotIn(value, text)

    def test_without_a_time_in_the_first_sign_in_every_button_is_off_and_says_why(self):
        for size in (LAPTOP, NARROW):
            with mock.patch.object(self.there, "claims", lambda c: {k: v for k, v in c.items() if k != "auth_time"}):
                page = self.signed_in(size=size, where=self.a_table())
            expect(page.locator(".reads-only")).to_have_text(NO_TIME)
            decide = page.locator("section.card", has=page.get_by_role("heading", name="Decide", exact=True))
            decide.wait_for()
            buttons = page.locator("main button[aria-disabled=true]")
            self.assertGreaterEqual(buttons.count(), 4)
            for b in each(buttons):
                expect(b).to_have_accessible_description(re.compile(re.escape(NO_TIME) + "|Not available"))
            self.assertEqual(page.locator("main button:not([aria-disabled=true])", has_text="ign").count(), 0)
            self.accessible(page)
            self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), size["width"])

    def test_a_viewer_and_an_admin_look_and_can_t_sign(self):
        for role in ("Viewer", "Admin"):
            page = self.signed_in(f"Contoso {role}", where=self.a_table())
            expect(page.locator(".signer")).to_contain_text(f"Signed in as: Contoso {role}, {role}")
            expect(page.locator("header")).to_contain_text(f"You can look, but you can't sign: {role} is a role that can't sign.")
            expect(page.locator(".reads-only")).to_have_text(f"You can look, but you can't sign: {role} is a role that can't sign.")      # and nothing else
            expect(page.locator("main")).to_contain_text(f"You can't sign: {role} is a role that can't sign")
            self.assertNotIn("Signing as", page.locator("body").inner_text())
            self.accessible(page)

    def test_no_access(self):
        """The same page with no role and with one that isn't set up, and nothing about lineage was ever asked for."""
        where = self.a_table()
        for name in ("Contoso Visitor", "Contoso Stranger"):
            page = self.signed_out(where=where)
            self.asked.clear()
            self.choose(page, name)
            expect(page.get_by_role("heading", level=1, name="You don't have access.")).to_be_visible()
            expect(page.locator("main")).to_contain_text("Ask your administrator.")
            self.assertEqual(page.get_by_role("button").all_inner_texts(), ["Sign out"])
            self.assertEqual(page.get_by_role("link").count(), 0)
            expect(page.locator("main")).to_contain_text(f"You are signed in as {name}.")
            self.assertNotRegex(page.content().replace(name, ""), "Contoso|cs-|Scorecard|Practice")
            self.assertFalse([u for u in self.asked if "/api/lineage" in u])
            self.accessible(page)
            page.get_by_role("button", name="Sign out").click()
            page.get_by_role("link", name="Log out").click()
            expect(page.get_by_text("You are signed out.")).to_be_visible()

    def test_cancelled(self):
        page = self.signed_out(where="/#/decisions")
        self.choose(page, "Cancel")
        expect(page.get_by_text("You came back without signing in.")).to_be_visible()
        self.assertEqual(page.url, f"{self.app.url}/#/sign-in/cancelled/decisions")
        self.accessible(page)
        self.choose(page, "Contoso Owner")
        expect(page.get_by_role("heading", level=1, name="Decisions")).to_be_visible()
        self.assertEqual(page.url, f"{self.app.url}/#/decisions")

    def test_the_back_button_on_the_sign_in_page_counts_as_cancelled(self):
        page = self.signed_out(where="/#/map")
        page.get_by_role("button", name=GO).click()
        page.wait_for_url(f"{self.there.issuer}/**")
        page.go_back()
        expect(page.get_by_text("You came back without signing in.")).to_be_visible()
        self.choose(page, "Contoso Owner")
        self.assertEqual(page.url, f"{self.app.url}/#/map")

    def test_the_session_ended_while_the_page_was_open(self):
        page = self.signed_in()
        page.locator("nav").get_by_role("link", name="Decisions").click()
        page.get_by_role("heading", level=1, name="Decisions").wait_for()
        type(self).now += 31 * 60
        page.locator("nav").get_by_role("link", name="Map").click()
        expect(page.get_by_text("Your session has ended.")).to_be_visible()
        expect(page.get_by_role("heading", level=1, name="Sign in")).to_be_focused()
        expect(page.locator("nav")).to_have_count(0)
        self.accessible(page)
        self.choose(page, "Contoso Owner")
        self.assertEqual(page.url, f"{self.app.url}/#/map")

    def test_signed_out_in_another_tab(self):
        context = self.browser.new_context(viewport=LAPTOP)
        page = context.new_page()
        page.goto(self.app.url)
        self.choose(page, "Contoso Owner")
        page.get_by_role("table").wait_for()
        other = context.new_page()
        self.addCleanup(context.close)
        other.goto(self.app.url)
        other.get_by_role("button", name="Sign out").click()
        other.get_by_role("link", name="Log out").wait_for()
        page.get_by_role("button", name="Read again").click()
        expect(page.get_by_text("You are signed out.")).to_be_visible()

    def test_the_service_can_t_be_reached(self):
        page = self.signed_out()
        with mock.patch.object(self.there, "configuration", {}):
            page.get_by_role("button", name=GO).click()
            expect(page.get_by_role("alert")).to_contain_text("The sign-in service can't be reached.")
            self.assertEqual(page.url.rstrip("/"), self.app.url)
            self.accessible(page)
        self.choose(page, "Contoso Owner")                                # once it answers again
        page.get_by_role("button", name="Sign out").wait_for()

    def test_an_answer_that_is_not_believed(self):
        page = self.signed_out()
        with mock.patch.object(self.there, "claims", lambda c: {**c, "aud": "another-app", "azp": "another-app"}):
            self.choose(page, "Contoso Owner")
        expect(page.get_by_text("couldn't be trusted, so nobody was signed in.")).to_be_visible()
        self.assertEqual([c["name"] for c in page.context.cookies()], [])

    def test_an_answer_used_twice(self):
        page = self.signed_out()
        used = []
        page.on("request", lambda r: used.append(r.url) if "/auth/callback" in r.url else None)
        self.choose(page, "Contoso Owner")
        page.get_by_role("button", name="Sign out").wait_for()
        other = self.page(url=used[0], ready=False)                       # in another browser, which has no trip
        expect(other.get_by_text("That sign-in was already used, took too long, or was replaced by a newer one.")).to_be_visible()
        self.assertNotIn("code=", other.url)

    def test_the_sign_in_page_fits_a_narrow_window(self):
        for size in (NARROW, ZOOMED):
            page = self.signed_out(size)
            self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), size["width"])
            self.choose(page, "Contoso Viewer")
            page.get_by_role("button", name="Sign out").wait_for()
            self.assertLessEqual(page.evaluate("() => document.documentElement.scrollWidth"), size["width"])

    def test_with_the_keyboard_alone(self):
        page = self.signed_out()
        page.keyboard.press("Tab")
        expect(page.get_by_role("button", name=GO)).to_be_focused()
        page.keyboard.press("Enter")
        page.wait_for_url(f"{self.there.issuer}/**")

    def test_a_session_is_not_kept_awake_by_looking(self):
        """An open page asks nothing by itself, so it can't hold a session open."""
        page = self.signed_in()
        page.get_by_role("table").wait_for()
        self.asked.clear()
        time.sleep(1)
        self.assertEqual(self.asked, [])




if __name__ == "__main__":
    unittest.main()
