"""The audit trail in a real browser (platform plan, commit 5): as an Admin, as everybody else, and what the page says when the trail can't be written.
The people and the sign-in service are made up. SHOTS: a folder for pictures, set by whoever wants them, and otherwise none."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from playwright.sync_api import expect

from tests import test_proof_screens as proving
from tests.test_trail import cant_be_written
from tests.test_web_screens import LAPTOP, NARROW

from countersign_core import audit_trail as at, practice, settings_edit

SHOTS: Path | None = None
CANT = "The audit trail can't be written"


class TrailScreens(proving.SignInBrowser):
    where, decide, fill, go_on, tick, leave, prove, ready, signed = (getattr(proving.ProofScreens, n) for n in
                                                                     ("where", "decide", "fill", "go_on", "tick", "leave", "prove", "ready", "signed"))
    start_again = proving.ProofScreens.start_again

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ledger = cls.copy.project.root / "governance/signoffs.jsonl"
        cls.before = cls.ledger.read_bytes()
        settings_edit.set_value(cls.copy.project.settings, "access.models", practice.ACCESS)        # who sees what in a real practice copy, and not everybody everything

    def setUp(self):
        super().setUp()
        self.addCleanup(self.start_again)

    def shot(self, page, name: str) -> None:
        if SHOTS:
            page.screenshot(path=SHOTS / f"{name}.png", full_page=True)

    def rows(self, page):
        return page.get_by_role("table", name="Audit trail").locator("tbody").get_by_role("row")

    def test_as_admin_with_a_filter_and_in_a_narrow_window(self):
        owner = self.ready()
        self.prove(owner)
        expect(owner.get_by_role("status").filter(has_text="Signed.")).to_be_visible()
        for _ in range(3):
            self.app.ask("/auth/callback?code=x&state=y", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"})
        page = self.signed_in("Contoso Admin", LAPTOP, "/#/")
        expect(page.get_by_role("navigation").get_by_role("link", name="Decisions")).to_have_text("Decisions (0)")      # an Admin sees no model, so no decision
        page.get_by_role("navigation").get_by_role("link", name="Audit trail").click()
        expect(page.get_by_role("heading", level=1, name="Audit trail")).to_be_focused()
        expect(self.rows(page).first).to_contain_text("Signed in")
        signed = self.rows(page).filter(has_text="Signed a decision").first
        expect(signed).to_contain_text("contoso-owner")
        expect(signed.locator("code")).to_have_text(re.compile("^[0-9a-f]{12}$"))
        expect(page.locator("main")).not_to_contain_text("Contoso Owner")
        expect(page.locator("main")).to_contain_text("being counted")
        self.accessible(page)
        self.shot(page, "1-audit-trail-as-admin")
        page.get_by_label("Show").select_option(label="Proofs")
        expect(self.rows(page)).to_have_count(1)
        expect(self.rows(page)).to_contain_text("Proved who they are, for a decision")
        page.get_by_label("From").fill("2026-01-01")
        expect(self.rows(page)).to_have_count(1)
        self.accessible(page)
        self.shot(page, "2-audit-trail-with-a-filter")
        page.get_by_label("To", exact=True).fill("2025-01-01")
        expect(page.get_by_role("alert")).to_have_text("The first day is after the last one.")
        page.get_by_label("From").fill("")
        expect(page.get_by_role("status").filter(has_text="No line matches.")).to_be_visible()
        page.get_by_label("To", exact=True).fill("")
        page.get_by_label("Show").select_option("")
        page.set_viewport_size(NARROW)
        expect(self.rows(page).first).to_contain_text("Signed in")
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), NARROW["width"])
        self.accessible(page)
        self.shot(page, "3-audit-trail-narrow")

    def test_fifty_at_a_time(self):
        at.add(self.copy.project, [at.line(at.SIGNED_OUT, "contoso-owner") for _ in range(120)])
        page = self.signed_in("Contoso Admin", LAPTOP, "/#/trail")
        expect(self.rows(page)).to_have_count(50)
        older, newer = (page.get_by_role("button", name=n) for n in ("Older", "Newer"))
        expect(newer).to_have_attribute("aria-disabled", "true")
        older.click()
        expect(page.get_by_text(re.compile("^51 to 100 of "))).to_be_visible()
        newer.click()
        expect(page.get_by_text(re.compile("^1 to 50 of "))).to_be_visible()

    def test_times_and_days_are_where_the_person_looking_is(self):
        """Eight in the evening in UTC is the next morning in Tokyo, and the days somebody picks are theirs as well."""
        at.add(self.copy.project, [at.line(at.PROVED, "contoso-owner", at="2026-11-28T20:00:00+00:00")])
        self.zone = "Asia/Tokyo"
        page = self.signed_in("Contoso Admin", LAPTOP, "/#/trail")
        for day, many in (("2026-11-29", 1), ("2026-11-28", 0)):
            page.get_by_label("To", exact=True).fill(day)
            page.get_by_label("From").fill(day)
            expect(page.get_by_role("status").filter(has_text="1 line" if many else "No line matches.")).to_be_visible()
            expect(self.rows(page)).to_have_count(many)
            if many:
                expect(self.rows(page)).to_contain_text("29 Nov 2026 at 5:00 AM")
        expect(page.locator("main")).not_to_contain_text("UTC")

    def what_is_there(self, page) -> dict:
        """Everything a person or a program could tell two addresses apart by, once the page has loaded."""
        page.get_by_role("table").first.wait_for()
        page.wait_for_load_state("networkidle")
        return {"title": page.title(), "header": page.locator("header").first.inner_html(), "page": re.sub(r"\d+:\d\d [AP]M", "TIME", page.locator("main").inner_html()),
                "focus": page.evaluate("document.activeElement.outerHTML.slice(0, 200)")}

    def test_somebody_else_gets_what_a_made_up_address_gives(self):
        """Opened, typed while signed in, and signed in at: the same page, menu, title, focus, address and calls as an address that doesn't exist."""
        for who in ("Contoso Owner", "Contoso Viewer"):
            settings_edit.set_value(self.copy.project.settings, "access.models", [{"match": "*", "see": ["cs-owners", "cs-viewers"], "sign": ["cs-owners"]}])
            self.addCleanup(settings_edit.set_value, self.copy.project.settings, "access.models", practice.ACCESS)
            found = {}
            for address in ("#/trail", "#/made-up"):
                page = self.signed_in(who, LAPTOP, f"/{address}")
                first = {**self.what_is_there(page), "address": page.url}
                page.goto(f"{self.app.url}/#/map")
                page.locator(".frame svg.lin").wait_for()
                calls = []
                page.on("request", lambda r, calls=calls: calls.append(r.url))
                page.evaluate("to => { window.location.hash = to }", address)
                typed = self.what_is_there(page)
                page.reload()
                again = self.what_is_there(page)
                found[address] = first, typed, again, sorted(c.replace(address, "") for c in calls)       # which of two answers comes first is chance
            with self.subTest(who):
                self.assertEqual(found["#/trail"], found["#/made-up"])
                self.assertFalse([c for c in found["#/trail"][3] if "trail" in c])
        page = self.signed_in("Contoso Owner", LAPTOP, "/#/trail")
        expect(page.get_by_role("navigation").get_by_role("link", name="Coverage")).to_have_attribute("aria-current", "page")
        expect(page.get_by_role("navigation").get_by_role("link", name="Audit trail")).to_have_count(0)
        self.what_is_there(page)
        self.shot(page, "4-its-address-as-somebody-who-is-no-admin")

    def test_when_it_can_t_be_written(self):
        page = self.ready()
        with cant_be_written(self.copy.project):
            self.prove(page)
            expect(self.decide(page).get_by_role("alert")).to_contain_text(CANT)
            expect(self.decide(page).get_by_role("alert")).to_contain_text("Nothing was signed.")
            self.assertEqual(self.signed(), 0)
            self.accessible(page)
            self.shot(page, "5-signing-refused-without-the-trail")
            page.get_by_role("navigation").get_by_role("link", name="Map").click()
            page.locator(".frame svg.lin").wait_for()                       # reading still works
            other = self.signed_out(LAPTOP)
            self.choose(other, "Contoso Analyst")
            expect(other.locator("main")).to_contain_text(CANT)
            expect(other.locator("nav")).to_have_count(0)
            self.accessible(other)
            self.shot(other, "6-signing-in-refused-without-the-trail")


if __name__ == "__main__":
    unittest.main()
