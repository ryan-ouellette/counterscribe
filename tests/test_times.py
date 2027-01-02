"""What time the screens show (display.time_zone): everybody's own, or one zone for the whole organization. In a real browser, on planted lines of the audit trail,
because the browser is what knows when clocks change. Nothing here is compared with today."""

from __future__ import annotations

import re
import unittest
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect

from tests.test_sign_in_screens import SignInBrowser
from tests.test_web_screens import LAPTOP, Browser
from tests.support import ROOT

from countersign_core import audit_trail as at, settings_edit

ZONE = "display.time_zone"
NEW_YORK, TOKYO = "America/New_York", "Asia/Tokyo"
SHOWN = {                                                # one zone for everybody: how New York reads each
    "2026-11-29T03:12:00+00:00": "28 Nov 2026 at 10:12 PM EST",                      # the day before the one in UTC
    "2026-03-08T06:59:00+00:00": "8 Mar 2026 at 1:59 AM EST",                        # a minute before the clocks go forward: 2 o'clock never comes
    "2026-03-08T07:00:00+00:00": "8 Mar 2026 at 3:00 AM EDT",
    "2026-11-01T05:30:00+00:00": "1 Nov 2026 at 1:30 AM EDT",                        # the clocks go back: half past one comes twice, and only the zone tells them apart
    "2026-11-01T06:30:00+00:00": "1 Nov 2026 at 1:30 AM EST",
}


class OneZoneForEverybody(SignInBrowser):
    def setUp(self):
        super().setUp()
        settings = self.copy.project.settings
        before = settings.read_bytes()
        self.addCleanup(settings.write_bytes, before)
        self.zone = TOKYO                                                                # where the person looking is: it must not matter

    def trail(self, zone: str):
        settings_edit.set_value(self.copy.project.settings, ZONE, zone)
        page = self.signed_in("Contoso Admin", LAPTOP, "/#/trail")
        page.get_by_role("table", name="Audit trail").wait_for()
        return page

    def times(self, page):
        return page.get_by_role("table", name="Audit trail").locator("tbody tr").locator("td").first

    def days(self, page, first: str, last: str) -> tuple[str, str]:
        """What is asked of the service when somebody picks these days."""
        page.get_by_label("From").fill(first)
        with page.expect_request(lambda r: "/api/trail" in r.url and "last=20" in r.url) as asked:
            page.get_by_label("To", exact=True).fill(last)
        found = parse_qs(urlparse(asked.value.url).query)
        return found["first"][0], found["last"][0]

    def test_every_time_has_its_day_and_its_zone(self):
        at.add(self.copy.project, [at.line(at.SIGNED_OUT, "contoso-owner", at=x) for x in SHOWN])
        page = self.trail(NEW_YORK)
        page.get_by_label("From").fill("2026-03-01")
        page.get_by_label("To", exact=True).fill("2026-11-30")
        for said in SHOWN.values():
            with self.subTest(said):
                expect(page.get_by_role("cell", name=said, exact=True)).to_have_count(1)

    def test_a_day_that_somebody_picks_is_a_day_there(self):
        for zone, day, first, last in (
                (NEW_YORK, "2026-07-01", "2026-07-01T04:00:00", "2026-07-02T04:00:00"),
                (NEW_YORK, "2026-03-08", "2026-03-08T05:00:00", "2026-03-09T04:00:00"),             # 23 hours long
                (NEW_YORK, "2026-11-01", "2026-11-01T04:00:00", "2026-11-02T05:00:00"),             # and 25
                ("America/Santiago", "2026-09-06", "2026-09-06T04:00:00", "2026-09-07T03:00:00"),   # the clocks go forward at midnight: this day begins at one
                ("Asia/Kolkata", "2026-07-01", "2026-06-30T18:30:00", "2026-07-01T18:30:00"),
                ("UTC", "2026-07-01", "2026-07-01T00:00:00", "2026-07-02T00:00:00"),
                ("local", "2026-07-01", "2026-06-30T15:00:00", "2026-07-01T15:00:00")):             # as the browser has it: Tokyo
            with self.subTest(zone=zone, day=day):
                self.assertEqual(self.days(self.trail(zone), day, day), (f"{first}+00:00", f"{last}+00:00"))

    def test_without_one_it_is_where_the_person_looking_is(self):
        at.add(self.copy.project, [at.line(at.PROVED, "contoso-owner", at="2026-11-28T20:00:00+00:00")])
        page = self.trail("local")
        page.get_by_label("Show").select_option(label="Proofs")
        expect(page.get_by_role("cell", name="29 Nov 2026 at 5:00 AM GMT+9", exact=True)).to_have_count(1)


class OnTheOtherScreens(Browser):
    zone = TOKYO

    def setUp(self):
        super().setUp()
        settings = self.copy.project.settings
        before = settings.read_bytes()
        self.addCleanup(settings.write_bytes, before)

    def test_a_decision_has_its_zone_and_an_ordinary_time_has_none(self):
        for zone, beside in ((NEW_YORK, "E[SD]T"), ("local", r"GMT\+9")):
            settings_edit.set_value(self.copy.project.settings, ZONE, zone)
            page = self.page(url=f"{self.app.url}/#/decisions", ready=False)
            with self.subTest(zone):
                expect(page.get_by_text(re.compile(rf"^Signed by a Business Owner on \d+ \w{{3}} 20\d\d at \d+:\d\d [AP]M {beside}\.")).first).to_be_visible()
                expect(page.get_by_text(re.compile(r"^Read today at \d+:\d\d [AP]M Read again$"))).to_be_visible()

    def test_a_zone_that_isn_t_one_is_said_and_never_guessed(self):
        settings = self.copy.project.settings
        settings.write_text(settings.read_text(encoding="utf-8").replace("time_zone: local", "time_zone: America/New_Yrok"), encoding="utf-8")
        page = self.page(ready=False)
        expect(page.get_by_role("alert")).to_contain_text("display.time_zone")
        expect(page.get_by_role("alert")).to_contain_text("did you mean America/New_York?")
        expect(page.locator("nav")).to_have_count(0)


class OnePlace(unittest.TestCase):
    def test_only_one_file_of_the_pages_shows_a_time(self):
        """Any other would show its own zone, and two screens would disagree."""
        asks = re.compile(r"toLocale\w+|Intl\.|\.get(?:UTC)?(?:Hours|Minutes|Date|Day|Month|FullYear)\b|toDateString|toTimeString|getTimezoneOffset")
        found = {p.name for p in (ROOT / "web/src").glob("*.ts*") if asks.search(p.read_text(encoding="utf-8"))}
        self.assertEqual(found, {"times.ts"})


if __name__ == "__main__":
    unittest.main()
