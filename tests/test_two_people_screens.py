"""Two people and one database, in a real browser (platform plan, commit 3): the same table, different tables, a lock nobody gets, and a database that stops while a
page is open. The people and the sign-in service are made up. SHOTS: a folder for pictures, set by whoever wants them, and otherwise none."""

from __future__ import annotations

import contextlib
import datetime as dt
import re
import unittest
from pathlib import Path
from unittest import mock

import psycopg
from playwright.sync_api import expect, sync_playwright

from tests import test_proof_screens as proving
from tests.fake_ai import with_drafts
from tests.database import Relay, database
from tests.fake_oidc import FakeOidc
from tests.support import ROOT
from tests.test_practice import not_a_test_run
from tests.test_proof_screens import PROVE, WORDS
from tests.test_web_screens import LAPTOP, NARROW, open_browser
from tests.web_server import serving

from countersign_core import ledger, ledger_store, postgres_store, practice
from countersign_core.project import Project

SHOTS: Path | None = None
DOWN = "The ledger's database doesn't answer, so nobody can say what is signed now."


class DatabaseScreens(proving.SignInBrowser):
    where, decide, fill, go_on, tick, leave, prove = (getattr(proving.ProofScreens, n) for n in ("where", "decide", "fill", "go_on", "tick", "leave", "prove"))

    @classmethod
    def setUpClass(cls):
        cls.server = database()
        cls.enterClassContext(not_a_test_run())
        cls.first = cls.server.fresh()
        cls.copy = cls.enterClassContext(with_drafts(Project(ROOT), examples=True, database=cls.first))
        cls.there = cls.enterClassContext(FakeOidc())
        cls.app = cls.enterClassContext(serving(cls.copy.project, practice.BANNER, None, lambda home: cls.there.sign_in(cls.copy, home, clock=lambda: cls.now)))
        cls.browser = open_browser(cls.enterClassContext(sync_playwright()))
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        """Each test starts from the same four examples, in a database of its own."""
        super().setUp()
        self.access = self.server.clone(self.first)
        self.line = self.enterContext(contextlib.closing(Relay(self.access.port)))
        postgres_store.let_go(self.copy.project)
        postgres_store.hold(self.copy.project, postgres_store.Access(self.line.port, self.access.database, self.access.password))
        self.app.session._forget()

    def shot(self, page, name: str) -> None:
        if SHOTS:
            page.screenshot(path=SHOTS / f"{name}.png", full_page=True)

    def ready(self, who: str, table: str = "Postcodes", size=LAPTOP):
        page = self.signed_in(who, size, self.where(table))
        self.fill(page)
        self.go_on(page)
        self.tick(page, table)
        return page

    def is_signed(self, page) -> None:
        """It says so, and the page around it shows the new status."""
        expect(page.get_by_role("status").filter(has_text=re.compile("Signed.* is now: "))).to_be_visible()

    def accepting(self):
        """The owner, about to accept Staff Uploads as an exception."""
        page = self.signed_in("Contoso Owner", LAPTOP, self.where("Staff Uploads"))
        self.decide(page).get_by_role("button", name=proving.ACCEPT).click()
        page.get_by_label("Reason").fill("The stores send this by hand until the new system starts")
        page.get_by_label("Accept until").fill((dt.date.today() + dt.timedelta(30)).isoformat())
        self.go_on(page)
        self.tick(page, "Staff Uploads")
        return page

    def entries(self) -> list[dict]:
        return ledger.entries(ledger_store.ledger_store(self.copy.project))[4:]

    def test_two_people_at_the_same_table(self):
        """Both are at the sign-in page when one of them comes back first."""
        owner, analyst = self.ready("Contoso Owner"), self.ready("Contoso Analyst")
        self.leave(analyst)
        self.prove(owner)
        self.is_signed(owner)
        self.shot(owner, "1-same-table-first-person-signed")
        analyst.get_by_role("link", name="Contoso Analyst", exact=True).click()
        analyst.wait_for_url(f"{self.app.url}/#/**")
        said = self.decide(analyst)
        expect(said.get_by_role("alert").first).to_have_text("Someone signed this decision in the meantime. Nothing was signed for you. Its status was Couldn't check "
                                                             "when you checked, and is now Declared source (by an owner).")
        self.accessible(analyst)
        self.shot(analyst, "2-same-table-second-person-is-told")
        self.assertEqual([e["signer"] for e in self.entries()], ["contoso-owner"])

    def test_somebody_signed_before_the_sign_in_page(self):
        """It is said at once, and nobody proves anything for nothing."""
        owner, analyst = self.ready("Contoso Owner"), self.ready("Contoso Analyst")
        self.prove(owner)
        self.is_signed(owner)
        analyst.get_by_role("button", name=PROVE).click()
        expect(self.decide(analyst)).to_contain_text("Someone signed this decision in the meantime. Nothing was signed for you.")
        self.assertEqual(len(self.entries()), 1)

    def test_two_people_at_different_tables(self):
        owner, analyst = self.accepting(), self.ready("Contoso Analyst", size=NARROW)
        self.prove(owner)
        self.is_signed(owner)
        self.prove(analyst, "Contoso Analyst")                                 # checked before the owner signed, and that changes nothing here
        self.is_signed(analyst)
        self.shot(owner, "3-different-tables-owner")
        self.shot(analyst, "4-different-tables-analyst-narrow")
        self.assertEqual([e["signer"] for e in self.entries()], ["contoso-owner", "contoso-analyst"])

    def test_the_other_person_sees_it_without_asking_for_a_new_reading(self):
        owner, analyst = self.ready("Contoso Owner"), self.signed_in("Contoso Analyst", LAPTOP, self.where("Postcodes"))
        expect(analyst.get_by_text(WORDS)).to_have_count(0)
        self.prove(owner)
        self.is_signed(owner)
        analyst.goto(self.app.url + "/#/decisions")
        expect(analyst.get_by_text(WORDS).first).to_be_visible()

    def test_somebody_never_lets_go_of_the_lock(self):
        page = self.ready("Contoso Owner")
        with contextlib.closing(self.server.sign_in(self.access.database, autocommit=False)) as other:
            other.execute("SELECT pg_advisory_xact_lock(%s)", (postgres_store.LOCK,))
            self.prove(page)
            expect(self.decide(page)).to_contain_text("Couldn't save. Nothing was signed. Another program was writing to the ledger. Try again in a moment.")
            self.accessible(page)
            self.shot(page, "5-the-lock-was-taken")
        self.assertEqual(self.entries(), [])
        page.get_by_role("button", name="Check again").click()
        expect(page.get_by_role("heading", name=re.compile("^You are about to "))).to_be_visible()

    def test_the_database_stops_while_a_page_is_open(self):
        page = self.ready("Contoso Owner")
        self.leave(page)
        self.line.cut()
        page.get_by_role("link", name="Contoso Owner", exact=True).click()
        page.wait_for_url(f"{self.app.url}/#/**")
        expect(page.get_by_role("alert").first).to_contain_text(DOWN)
        self.accessible(page)
        self.shot(page, "6-the-database-stopped-on-the-way")
        for where, name in (("/#/decisions", "7-decisions-without-a-database"), ("/", "8-coverage-without-a-database-narrow")):
            page.set_viewport_size(NARROW if "narrow" in name else LAPTOP)
            page.goto(self.app.url + where)
            page.reload()
            expect(page.get_by_role("alert").first).to_contain_text(DOWN)
            for never in ("No decisions", "Signed by", "in use"):
                expect(page.locator("main")).not_to_contain_text(never)
            self.shot(page, name)
        self.line.mend()
        self.assertEqual(self.entries(), [])
        page.reload()
        expect(page.get_by_role("table").first).to_be_visible()

    def test_it_stops_at_the_very_last_step(self):
        """Saved, but the answer never comes back. The page asks what came of it, and never sends it again."""
        page, real, sent = self.ready("Contoso Owner"), psycopg.Connection.commit, []
        page.on("request", lambda r: sent.append(r.url) if r.url.endswith("/api/lineage/sign") else None)

        def commit(conn):
            signs = conn.execute("SELECT count(*) FROM counterscribe.ledger").fetchone()[0] > 4        # and not a line of the audit trail alone
            real(conn)
            if not signs:
                return
            self.line.cut()
            raise psycopg.OperationalError("cut off")
        with mock.patch.object(psycopg.Connection, "commit", commit):
            self.prove(page)
            expect(page.get_by_role("heading", name="We don't know if this was signed.")).to_be_visible()
            expect(self.decide(page)).to_contain_text(DOWN)
            expect(self.decide(page)).to_contain_text("Then look again. Nothing is sent a second time.")
            self.accessible(page)
            self.shot(page, "9-was-it-signed")
        self.line.mend()
        page.get_by_role("button", name="Look again").click()
        self.is_signed(page)
        self.shot(page, "10-it-was-signed")
        self.assertEqual((len(self.entries()), len(sent)), (1, 1))


if __name__ == "__main__":
    unittest.main()
