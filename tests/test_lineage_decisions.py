"""An owner's signed decision about a lineage gap (R-099): what may be signed, by whom, and whether it counts today. What a decision
changes in the results is in test_lineage_decided.py. Every
test signs in a temporary copy, as made-up people, into a ledger of its own (tests/fake_decisions.py)."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import yaml

from tests import fake_lineage as fl
from tests.fake_decisions import (ANALYST, BECAUSE, OWNER, PAT, PEOPLE_AND_PAT, PLANNED, PRODUCT, SALES, WHO, answers, list_staging, plan, put, ready, sign, why,
                                  wish)
from tests.support import HAS_MANIFEST, ROOT, ScanProject, demo_copy

import scan_lineage
import sign as sign_command
from countersign_core import dbt_state, ledger, lineage_decision as ld, lineage_rules as lr, lineage_signing as ls, scan_store, settings
from countersign_core import service_scan, settings_edit, signing, snapshots
from countersign_core.identity import GitIdentity
from countersign_core.ledger_store import ledger_store

PRICES = "lineagegap:wh:contoso-stores-cloud:mart.price_list"
DOORS = "lineagegap:wh:contoso-stores-cloud:raw.door_counts"
CUSTOMER = "lineagegap:wh:contoso-sales-dw:dbo.customer"
SCORECARD = "lineageexception:pbi:contoso-supply:table:Supplier Scorecard"
GOOD = "Copied from the other table by a nightly job"


def local(year: int, month: int, day: int, hour: int = 12, minute: int = 0) -> dt.datetime:
    """A moment by this computer's clock."""
    return dt.datetime(year, month, day, hour, minute).astimezone()


@unittest.skipUnless(HAS_MANIFEST, "needs the dbt manifest (dbt parse)")
class Decisions(unittest.TestCase):
    """One copy for the class; what a test changes is put back before the next."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.project = ready(Path(cls._tmp.name) / "demo")
        cls._kept = {p: p.read_bytes() for folder in ("governance", "fixtures/warehouse", "fixtures/lineage/contoso")
                     for p in (cls.project.root / folder).rglob("*") if p.is_file()}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        for path in (self.project.root / "governance").rglob("*"):
            if path.is_file() and path not in self._kept:
                path.unlink()
        for path, data in self._kept.items():
            if not path.exists() or path.read_bytes() != data:
                path.write_bytes(data)

    # ---- helpers
    def entries(self) -> list[dict]:
        return ledger.entries(ledger_store(self.project))

    def fact(self, item: str, now=None) -> ld.Fact:
        return next(f for f in ls.facts(self.project, now).found if f.item == item)

    def refused(self, asked, expected: str, /, who: str = OWNER, now=None, **changes) -> str:
        found = plan(self.project, asked, who, now, **changes)
        said = why(found)
        self.assertFalse(found.ok, "it could be signed")
        self.assertIn(expected, said)
        with self.assertRaises(ledger.LedgerError):
            signing.commit(found)
        self.assertEqual(self.entries(), [])
        return said

    def withdraw(self, item: str, who: str = OWNER, reason: str = "The job was switched off for good") -> dict:
        return signing.revoke(self.project, item, who, reason, identity=WHO[who])


class Signing(Decisions):
    def test_the_planted_decisions_can_be_signed(self):
        for name, item, kind in (("price-list", PRICES, ld.LINK), ("door-counts", DOORS, ld.LOAD)):
            entry = sign(self.project, name)
            self.assertEqual((entry["item"], entry["kind"], entry["section"], entry["schema"]), (item, kind, "metadata", 3))
            self.assertFalse({"rule", "expires_on", "reason", "tests_passed"} & set(entry))
        entry = sign(self.project, "scorecard")
        self.assertEqual((entry["item"], entry["kind"], entry["section"], entry["rule"]), (SCORECARD, ld.EXCEPTION, "waivers", ld.RULE))
        self.assertEqual(entry["expires_on"], (dt.date.today() + dt.timedelta(days=90)).isoformat())
        self.assertEqual({f.state for f in ls.facts(self.project).found}, {ld.IN_USE})
        self.assertTrue(signing.verify(self.project).ledger_ok)

    def test_a_definition_holds_no_label_date_or_message(self):
        entry = sign(self.project, "price-list")
        definition = snapshots.read_snapshot(self.project, entry["fingerprint"])
        self.assertEqual(set(definition), {"kind", "item", "gap", "recorded_source", "filled_from", "note"})
        self.assertEqual(definition["filled_from"], ["dbt:source.contoso_stores.raw.pos_sales"])
        self.assertEqual(definition["gap"], {"key": PRICES.removeprefix(ld.GAP_PREFIX), "kind": "warehouse table", "stops": "table"})

    def test_a_gap_can_be_named_by_its_label_its_node_or_its_item(self):
        for place in ("MART.PRICE_LIST", "mart.price_list", "MART.PRICE_LIST in Stores cloud", PRICES, PRICES.removeprefix(ld.GAP_PREFIX)):
            with self.subTest(place=place):
                self.assertEqual(plan(self.project, "price-list", place=place).checks[0].item.id, PRICES)

    def test_a_source_can_be_named_with_its_database_and_quotes(self):
        for typed in ("raw.pos_sales", "STORES.RAW.POS_SALES", '"RAW"."POS_SALES"', "[RAW].[POS_SALES]"):
            with self.subTest(typed=typed):
                self.assertTrue(plan(self.project, "price-list", sources=[typed]).ok)

    def test_an_explanation_replaces_a_link_to_the_same_gap(self):
        sign(self.project, "price-list")
        found = plan(self.project, "door-counts", place="MART.PRICE_LIST")
        self.assertIn("it replaces the link", " ".join(found.checks[0].decision.notes))
        signing.commit(found)
        fact, = ls.facts(self.project).found
        self.assertEqual((fact.kind, fact.times), (ld.LOAD, 2))

    def test_what_changed_between_the_plan_and_the_write_stops_it(self):
        changes = {"the setting": lambda: put(self.project, "lineage.decisions.enabled", False),
                   "the team": lambda: put(self.project, "lineage.decisions.teams", {})}
        for name, change in changes.items():
            with self.subTest(name):
                self.setUp()
                found = plan(self.project, "price-list")
                self.assertTrue(found.ok)
                change()
                with self.assertRaises(ledger.LedgerConflict):
                    signing.commit(found)
                self.assertEqual(self.entries(), [])

    def test_a_plan_made_before_midnight_is_not_written_after_it(self):
        found = plan(self.project, "scorecard", now=local(2026, 12, 26, 23, 59))
        found.now = local(2026, 12, 27, 0, 0)
        with self.assertRaises(ledger.LedgerConflict):
            signing.commit(found)

    def test_an_unlisted_or_unconfirmed_signer_signs_nothing(self):
        found = signing.plan_decision(self.project, wish("price-list"), OWNER, identity=GitIdentity("Someone", "else@contoso.example"))
        self.assertFalse(found.ok)
        with self.assertRaises(ledger.LedgerError):
            signing.commit(found)
        self.assertEqual(self.entries(), [])


class Refusals(Decisions):
    def test_the_planted_refusals(self):
        saved = service_scan.run_scan(service_scan.FixtureScanner(self.project.root / service_scan.FIXTURE_DIR),
                                      {o: True for o in service_scan.OPTIONS}, {f: True for f in service_scan.WORKSPACE_FILTERS})
        path = scan_store.save(self.project, saved)
        self.addCleanup(path.unlink)
        rows = lr.run(self.project).scan_rows
        team = next(r.owner for r in rows if r.subject == "Finance / Budget Model / CostCentre")
        put(self.project, "lineage.decisions.teams", {**PLANNED["teams"], team: [OWNER]})
        for entry in PLANNED["refused"]:
            with self.subTest(entry["place"]):
                self.refused(entry, entry["because"])

    def test_a_table_that_passes_or_could_not_be_checked_is_not_accepted(self):
        self.refused("scorecard", "it passes", place="Contoso Supply / Shipments")
        self.refused("scorecard", "couldn't be checked", place="Contoso Supply / Old Stock")

    def test_a_personal_location_can_be_accepted_and_nothing_personal_is_kept(self):
        entry = sign(self.project, "scorecard", place="Contoso Stores / Staff Uploads")
        definition = snapshots.read_snapshot(self.project, entry["fingerprint"])
        self.assertTrue(definition["table"]["personal_location"])
        self.assertIsNone(definition["table"]["query"])

    def test_what_a_place_is(self):
        self.refused("door-counts", "a system records what fills it", place="RAW.TARGETS")
        self.refused("door-counts", "no table's chain reaches", place="RAW.NO_SUCH_TABLE")
        self.refused("door-counts", "name the place where its chain stops", place="Contoso Stores / Footfall")

    def test_a_links_sources(self):
        for sources, words in (([], "pick 1 to 10"), (["RAW.POS_SALES"] * 11, "pick 1 to 10"), (["RAW.NOPE"], "no table called"),
                               (["MART.PRICE_LIST"], "filled from itself"), (["RAW.POS_SALES", "raw.pos_sales"], "picked twice")):
            with self.subTest(sources=sources[:2]):
                self.refused("price-list", words, sources=sources)
        self.refused("customer", "not a table or view", sources=["dbo.usp_LoadCustomer"])

    def test_a_web_address_can_be_explained_and_not_linked(self):
        self.refused("price-list", "explain how it's loaded instead", place="scores.contoso.example")
        self.assertTrue(plan(self.project, "door-counts", place="scores.contoso.example").ok)

    def test_text(self):
        long = "x" * 301
        for text, words in (("too short", "10 to 300"), (long, "10 to 300"), (" leading space here", "10 to 300"), ("two lines\nof text", "on one line"),
                            ("carriage\rreturn text", "on one line"), ("Ask planted.person@contoso.example about it", "names a person"),
                            ("Loaded by Contoso Analyst every month", "names a person"), ("Loaded by contoso-analyst every month", "names a person"),
                            (r"Copied from C:\Users\planted\Desktop daily", "names a person")):
            with self.subTest(text=text[:20]):
                for name in ("price-list", "door-counts", "scorecard"):
                    said = self.refused(name, words, words=text)
                    self.assertNotIn(text.strip(), said)
        self.refused("door-counts", "the kind of source names a person", source_kind="Contoso Owner's file")
        self.refused("door-counts", "the team names a person", team="Contoso Owner")

    def test_an_exceptions_last_day(self):
        today = dt.date.today()
        for until, words in (("", "must be a date"), ("next year", "must be a date"), ("20270326", "must be a date"),
                             (today.isoformat(), "from tomorrow"), ((today + dt.timedelta(days=91)).isoformat(), "from tomorrow")):
            with self.subTest(until=until):
                self.refused("scorecard", words, days=None, until=until)
        self.assertTrue(plan(self.project, "scorecard", days=1).ok)

    def test_a_model_that_is_not_public(self):
        put(self.project, "model_source.folders", [{"folder": SALES, "sensitivity": "public", "lowered_because": BECAUSE}])
        put(self.project, "lineage.extra_folders", ["fixtures/lineage/contoso/Contoso Supply.SemanticModel",
                                                      "fixtures/lineage/contoso/Contoso Stores.SemanticModel"])
        self.refused("price-list", "Contoso Stores, which isn't public")
        self.refused("scorecard", "Contoso Supply, which isn't public")
        answers(self.project, list_staging)
        self.refused("customer", "Contoso Supply, which isn't public")          # one of the two models that reach it is

    def test_made_up_data_and_made_up_people_stop_outside_a_test_run(self):
        self.project.signers.write_text(yaml.safe_dump(PEOPLE_AND_PAT), encoding="utf-8")
        put(self.project, "lineage.decisions.teams", {"Stores team": ["pat-real", OWNER]})
        dbt_state.allow_stand_ins_in_tests(False)
        self.addCleanup(dbt_state.allow_stand_ins_in_tests)
        self.refused("price-list", ls.MADE_UP_SIGNER)
        found = signing.plan_decision(self.project, wish("price-list"), "pat-real", identity=PAT)
        self.assertIn(ls.MADE_UP_DATA, why(found))

    def test_the_warehouse_could_not_be_read(self):
        path = next(p for p in (self.project.root / "fixtures/warehouse").rglob("*.json") if "POS_SALES" in p.read_text(encoding="utf-8"))
        path.write_text("{", encoding="utf-8")
        found = plan(self.project, "price-list")
        self.assertFalse(found.ok)
        self.assertEqual(self.entries(), [])


class WhoDecides(Decisions):
    def test_switched_off(self):
        put(self.project, "lineage.decisions.enabled", False)
        self.refused("price-list", "switched off")

    def test_a_role_that_may_not(self):
        self.refused("scorecard", "Business Analyst may not sign an exception", who=ANALYST)
        self.assertTrue(plan(self.project, "price-list", ANALYST).ok)
        put(self.project, "lineage.decisions.roles.link", [])
        self.refused("price-list", "may not sign a link")

    def test_a_team_with_nobody_listed_or_not_you(self):
        self.refused("price-list", "you aren't listed for it", who=PRODUCT)
        put(self.project, "lineage.decisions.teams", {})
        self.refused("price-list", "it belongs to Stores team, and no signer is listed for it")

    def test_no_owner(self):
        put(self.project, "lineage.owners", [])
        self.refused("price-list", "no owner is set, so nobody may decide")

    def test_the_models_owner_may_decide_too(self):
        put(self.project, "lineage.decisions.teams", {})
        folders = yaml.safe_load(self.project.settings.read_text(encoding="utf-8"))["model_source"]["folders"]
        put(self.project, "model_source.folders", [{**f, "owner": PRODUCT} for f in folders])
        self.assertTrue(plan(self.project, "price-list", PRODUCT).ok)
        self.assertTrue(plan(self.project, "scorecard", PRODUCT).ok)
        self.refused("price-list", "no signer is listed", who=ANALYST)

    def test_a_gap_two_teams_reach(self):
        answers(self.project, list_staging)
        put(self.project, "lineage.decisions.teams", {"Sales team": [ANALYST], "Supply team": [OWNER], "Stores team": [PRODUCT]})
        for who in (ANALYST, OWNER):
            shown = " ".join(plan(self.project, "customer", who).checks[0].decision.shown)
            self.assertIn("Contoso Sales / Customers", shown)
            self.assertIn("Contoso Supply / Sales Customers: broken chain now. Owner: Supply team", shown)
        self.refused("customer", "you aren't listed", who=PRODUCT)

    def test_an_owner_named_for_the_warehouse_table_is_the_only_one(self):
        answers(self.project, list_staging)
        owners = yaml.safe_load(self.project.settings.read_text(encoding="utf-8"))["lineage"]["owners"]
        put(self.project, "lineage.owners", [{"match": "wh:contoso-sales-dw:dbo.*", "owner": "Warehouse team"}, *owners])
        put(self.project, "lineage.decisions.teams", {**PLANNED["teams"], "Warehouse team": [PRODUCT]})
        self.refused("customer", "it belongs to Warehouse team", who=OWNER)
        self.assertTrue(plan(self.project, "customer", PRODUCT).ok)

    def test_withdrawing(self):
        sign(self.project, "price-list", ANALYST)
        with self.assertRaises(ledger.LedgerError) as caught:
            self.withdraw(PRICES, PRODUCT)
        self.assertIn("lineage.decisions.teams", str(caught.exception))
        entry = self.withdraw(PRICES, OWNER)                           # listed for the team, didn't sign it
        self.assertEqual((entry["action"], entry["section"], entry["kind"]), ("revoke", "metadata", ld.LINK))
        self.assertEqual(ls.facts(self.project).found, ())
        with self.assertRaises(ledger.LedgerError):
            self.withdraw(PRICES, OWNER)

    def test_the_person_who_signed_may_always_withdraw(self):
        sign(self.project, "price-list", ANALYST)
        put(self.project, "lineage.decisions.teams", {})
        put(self.project, "lineage.decisions.roles.link", [])
        put(self.project, "lineage.decisions.enabled", False)
        self.assertEqual(self.withdraw(PRICES, ANALYST)["signer"], ANALYST)

    def test_withdrawing_when_the_signer_is_gone_and_so_is_the_place(self):
        sign(self.project, "door-counts", ANALYST)
        people = {k: v for k, v in PLANNED["signers"].items() if k != ANALYST}
        put(self.project, "lineage.decisions.teams", {"Stores team": [OWNER]})
        self.project.signers.write_text(yaml.safe_dump({"signers": people}), encoding="utf-8")
        put(self.project, "model_source.folders", [SALES])
        self.assertEqual(self.fact(DOORS).state, ld.NEEDS_REVIEW)
        with self.assertRaises(ledger.LedgerError):
            self.withdraw(DOORS, PRODUCT)
        self.assertEqual(self.withdraw(DOORS, OWNER)["signer"], OWNER)

    def test_a_reason_for_withdrawing_follows_the_same_rules(self):
        sign(self.project, "scorecard")
        for reason in ("short", "two lines\nof reason", "Contoso Analyst asked for it", "ask planted@contoso.example first"):
            with self.subTest(reason=reason):
                with self.assertRaises(ledger.LedgerError) as caught:
                    self.withdraw(SCORECARD, OWNER, reason)
                self.assertNotIn(reason, str(caught.exception))
        entry = self.withdraw(SCORECARD)
        self.assertEqual((entry["section"], entry["rule"]), ("waivers", ld.RULE))
        self.assertNotIn("expires_on", entry)
        self.assertTrue(signing.verify(self.project).ledger_ok)


class States(Decisions):
    def test_the_last_day_and_the_day_after(self):
        """By this computer's date, the same clock as signed_on: through 23:59, then ended at midnight."""
        signed = local(2026, 12, 26, 23, 30)
        entry = sign(self.project, "scorecard", now=signed)
        self.assertEqual((entry["signed_on"], entry["expires_on"]), ("2026-12-26", "2027-03-26"))
        for now, state in ((local(2027, 3, 25, 23, 59), ld.IN_USE), (local(2027, 3, 26, 0, 0), ld.IN_USE), (local(2027, 3, 26, 23, 59), ld.IN_USE),
                           (local(2027, 3, 27, 0, 0), ld.ENDED), (local(2027, 3, 27, 0, 1), ld.ENDED)):
            with self.subTest(now=now):
                fact = self.fact(SCORECARD, now)
                self.assertEqual(fact.state, state, fact.reasons)

    def test_the_same_clock_for_both_dates(self):
        self.assertEqual(ls.this_day(), dt.date.today())
        entry = sign(self.project, "scorecard", days=1)
        self.assertEqual(entry["signed_on"], dt.date.today().isoformat())

    def test_ends_soon(self):
        sign(self.project, "scorecard", days=14)
        self.assertTrue(self.fact(SCORECARD).ends_soon)
        sign(self.project, "scorecard", days=15)
        fact = self.fact(SCORECARD)
        self.assertEqual((fact.ends_soon, fact.times), (False, 2))
        self.assertIn("0 end in the next 14 days", ls.facts(self.project).lines()[0])

    def test_the_yearly_reminder_and_signing_again(self):
        now = dt.datetime.now().astimezone()
        for name, item in (("price-list", PRICES), ("door-counts", DOORS)):
            with self.subTest(name):
                sign(self.project, name, now=now - dt.timedelta(days=365))
                fact = self.fact(item)
                self.assertEqual((fact.state, fact.confirm), (ld.IN_USE, True))          # it still counts
                found = plan(self.project, name)
                self.assertIn("signing again says they are still true", " ".join(found.checks[0].decision.notes))
                signing.commit(found)
                fact = self.fact(item)
                self.assertEqual((fact.confirm, fact.times), (False, 2))
                self.assertIn("already signed", " ".join(plan(self.project, name).skipped))          # the same day: nothing to add
        self.assertIn("0 to confirm", ls.facts(self.project).lines()[0])

    def test_the_reminder_comes_on_its_day(self):
        now = dt.datetime.now().astimezone()
        sign(self.project, "price-list", now=now - dt.timedelta(days=364))
        self.assertFalse(self.fact(PRICES).confirm)
        put(self.project, "lineage.decisions.confirm_after_days", 364)
        self.assertTrue(self.fact(PRICES).confirm)

    def test_a_link_whose_source_is_gone(self):
        answers(self.project, list_staging)
        sign(self.project, "customer")
        self.assertEqual(self.fact(CUSTOMER).state, ld.IN_USE)
        answers(self.project, lambda db: db["objects"]["rows"].pop())
        fact = self.fact(CUSTOMER)
        self.assertEqual(fact.state, ld.NEEDS_REVIEW)
        self.assertIn("no longer in the warehouse", fact.reasons[0])

    def test_a_recorded_source_wins_and_a_declared_one_is_a_note(self):
        sign(self.project, "price-list")
        declared = yaml.safe_load(self.project.settings.read_text(encoding="utf-8"))["lineage"]["declared_sources"]
        put(self.project, "lineage.declared_sources", [*declared, {
            "id": "prices", "label": "Prices", "kind": "database", "owner": "Stores team",
            "matches": [{"warehouse": "contoso-stores-cloud", "schema": "MART", "table": "PRICE_LIST"}]}])
        fact = self.fact(PRICES)
        self.assertEqual((fact.state, fact.notes), (ld.IN_USE, ("settings declare it too",)))

    def test_an_exception_whose_table_changed(self):
        sign(self.project, "scorecard")
        folder = self.project.root / "fixtures/lineage/contoso/Contoso Supply.SemanticModel/definition/tables"
        path = next(p for p in folder.glob("*.tmdl") if "Supplier Scorecard" in p.read_text(encoding="utf-8"))
        before = path.read_text(encoding="utf-8")
        path.write_text(before.replace("scores.contoso.example", "scores2.contoso.example"), encoding="utf-8")
        fact = self.fact(SCORECARD)
        self.assertEqual(fact.state, ld.NEEDS_REVIEW)
        self.assertIn("its query changed", fact.reasons)
        self.assertIn("its chain stops somewhere else", fact.reasons)

    def test_an_exception_no_longer_needed(self):
        sign(self.project, "scorecard")
        declared = yaml.safe_load(self.project.settings.read_text(encoding="utf-8"))["lineage"]["declared_sources"]
        put(self.project, "lineage.declared_sources", [*declared, {
            "id": "scores", "label": "Scores", "kind": "web feed", "owner": "Supply team", "matches": [{"host": "scores.contoso.example"}]}])
        self.assertEqual(self.fact(SCORECARD).state, ld.NOT_NEEDED)
        code, said = Commands.run_sign(self, "verify", "--strict-ledger")          # to look at, never a failure
        self.assertEqual(code, 0, said)
        self.assertIn("Ledger intact. 1 item(s) need attention", said)

    def test_a_model_that_can_not_be_read(self):
        sign(self.project, "scorecard")
        folder = self.project.root / "fixtures/lineage/contoso/Contoso Supply.SemanticModel"
        pbism = folder / "definition.pbism"
        pbism.unlink()
        self.assertEqual(self.fact(SCORECARD).state, ld.CANT_CHECK)

    def test_a_warehouse_that_can_not_be_read(self):
        sign(self.project, "price-list")
        path = next(p for p in (self.project.root / "fixtures/warehouse").rglob("*.json") if "POS_SALES" in p.read_text(encoding="utf-8"))
        path.write_text("{", encoding="utf-8")
        self.assertEqual(self.fact(PRICES).state, ld.CANT_CHECK)

    def test_none_counts_when_the_ledger_is_broken_or_decisions_are_off(self):
        sign(self.project, "price-list")
        sign(self.project, "scorecard")
        path = self.project.root / "governance" / "signoffs.jsonl"
        good = path.read_bytes()
        path.write_bytes(good.replace(b"contoso-owner", b"contoso-other", 1))
        found = ls.facts(self.project)
        self.assertEqual((found.found, found.ignored), ((), 2))
        self.assertIn("2 signed, none counts", found.lines()[0])
        path.write_bytes(good)
        put(self.project, "lineage.decisions.enabled", False)
        self.assertEqual(ls.facts(self.project).ignored, 2)

    def test_an_altered_definition_never_counts(self):
        entry = sign(self.project, "price-list")
        path = snapshots.snapshot_path(self.project, entry["fingerprint"])
        path.write_text(path.read_text(encoding="utf-8").replace("till prices", "other prices"), encoding="utf-8")
        self.assertEqual(self.fact(PRICES).state, ld.NEEDS_REVIEW)
        path.unlink()
        self.assertEqual(self.fact(PRICES).state, ld.NEEDS_REVIEW)

    def test_verify_compares_an_exceptions_reason_with_what_was_signed(self):
        entry = sign(self.project, "scorecard")
        path = self.project.root / "governance" / "signoffs.jsonl"
        raws, _ = ledger.chained_lines(ledger.GENESIS, [{k: v for k, v in entry.items() if k != "prev"} | {"reason": "Another reason entirely"}])
        path.write_bytes((raws[0] + "\n").encode("utf-8"))
        found = signing.verify(self.project)
        self.assertEqual((found.chain_problems, found.snapshots.ok), ([], True))
        self.assertIn("isn't what was signed", " ".join(found.entry_problems))
        self.assertFalse(found.ledger_ok)
        self.assertEqual(self.fact(SCORECARD).state, ld.NEEDS_REVIEW)


class Loops(ScanProject):
    """raw.good has no load record: a gap in a dbt source, and dbo.Good is built from it."""

    def setUp(self):
        super().setUp()
        self.project.signers.write_text(yaml.safe_dump({"signers": PLANNED["signers"]}), encoding="utf-8")
        nodes = [*fl.GOOD_NODES, fl.dbt_node("model.p.free", "dbo", "Free"), fl.dbt_node("source.p.raw.other", "raw", "other"),
                 fl.dbt_node("model.p.also", "dbo", "Also", "source.p.raw.other")]
        fl.set_up(self.project, settings_edit.set_value, {"T": fl.db("Good"), "U": fl.db("Also")}, nodes=nodes, loads=[],
                  owners=[{"match": "pbi:test", "owner": "Test team"}])
        put(self.project, "model_source.folders", [{"folder": "models/Test.SemanticModel", "sensitivity": "public",
                                                    "lowered_because": BECAUSE}])
        put(self.project, "lineage.decisions.enabled", True)
        for kind in ld.SETTING.values():
            put(self.project, f"lineage.decisions.roles.{kind}", ["Business Owner"])
        put(self.project, "lineage.decisions.teams", {"Test team": [OWNER]})

    def test_a_source_built_from_the_gap_itself(self):
        found = plan(self.project, ls.Wish(ld.LINK, "raw.good", ("dbo.Good",), GOOD), OWNER)
        self.assertIn("round in a loop", why(found))
        self.assertTrue(plan(self.project, ls.Wish(ld.LINK, "raw.good", ("dbo.Free",), GOOD), OWNER).ok)

    def test_two_links_that_meet(self):
        sign(self.project, ls.Wish(ld.LINK, "raw.other", ("dbo.Good",), GOOD))          # dbo.Good is built from raw.good
        found = plan(self.project, ls.Wish(ld.LOAD, "raw.good", (), GOOD, "file upload", "Test team"), OWNER)
        self.assertTrue(found.ok, why(found))
        found = plan(self.project, ls.Wish(ld.LINK, "raw.good", ("dbo.Also",), GOOD), OWNER)
        self.assertIn("round in a loop", why(found))

    def test_a_dbt_model_with_no_inputs_is_not_a_gap_to_fill(self):
        fl.write_model(self.project.root, "Test", {"T": fl.db("Free")})
        found = plan(self.project, ls.Wish(ld.LINK, "dbo.Free", ("dbo.Good",), GOOD), OWNER)
        self.assertFalse(found.ok)


class Settings(ScanProject):
    def problems(self, key: str, value) -> str:
        put(self.project, key, value)
        return "; ".join(settings.settings_problems(self.project.settings, self.project))

    def test_the_block_is_checked(self):
        self.assertEqual(settings.settings_problems(self.project.settings, self.project), [])
        for key, bad in (("enabled", "yes"), ("roles.link", ["Boss"]), ("roles.exception", "Business Owner"), ("teams", []),
                         ("teams", {"Sales team": []}), ("teams", {"Sales team": ["nobody-listed"]}), ("teams", {"Sales team": "x"}),
                         ("exception_max_days", 0), ("exception_max_days", 366), ("confirm_after_days", 29), ("confirm_after_days", 1096),
                         ("due_soon_days", 61), ("on_certified", "allow")):
            with self.subTest(key=key, bad=bad):
                before = self.project.settings.read_bytes()
                self.assertIn(f"lineage.decisions.{key}", self.problems(f"lineage.decisions.{key}", bad))
                self.project.settings.write_bytes(before)

    def test_a_role_must_be_one_that_may_sign(self):
        put(self.project, "signing.bulk.enabled", False)
        put(self.project, "lineage.decisions.enabled", True)
        put(self.project, "signing.allowed_roles", ["Business Owner"])
        for kind in ("load", "exception"):
            put(self.project, f"lineage.decisions.roles.{kind}", ["Business Owner"])
        self.assertEqual(self.problems("lineage.decisions.roles.link", ["Business Analyst"]),
                         "lineage.decisions.roles.link: take out Business Analyst, or add it to signing.allowed_roles")

    def test_the_roles_do_not_matter_while_decisions_are_off(self):
        """One signing role, and all three still listed under decisions and bulk sign-off, as the template has them."""
        for key in ("signing.bulk.enabled", "lineage.decisions.enabled"):
            put(self.project, key, False)
        for kind in ("link", "load", "exception"):
            put(self.project, f"lineage.decisions.roles.{kind}", ["Business Analyst", "Business Owner"])
        put(self.project, "signing.bulk.roles", ["Business Analyst"])
        self.assertEqual(self.problems("signing.allowed_roles", ["Business Owner"]), "")
        self.assertIn("lineage.decisions.roles.link", self.problems("lineage.decisions.roles.link", ["Boss"]))      # still a mistake

    def test_the_template_cut_to_one_role_loads(self):
        self.project.settings.write_bytes((ROOT / "governance" / "templates" / "organization.yml").read_bytes())
        before = settings.settings_problems(self.project.settings, self.project)
        put(self.project, "signing.allowed_roles", ["Business Owner"])
        self.assertEqual(settings.settings_problems(self.project.settings, self.project), before)
        self.assertNotIn("allowed_roles", "; ".join(before))

    def test_a_team_never_names_a_person(self):
        signer, person = next(iter(yaml.safe_load(self.project.signers.read_text(encoding="utf-8"))["signers"].items()))
        said = self.problems("lineage.decisions.teams", {person["name"]: [signer]})
        self.assertIn("names a person", said)
        self.assertNotIn(person["name"], said)

    def test_the_template_and_every_key(self):
        text = yaml.safe_load((ROOT / "governance" / "templates" / "organization.yml").read_text(encoding="utf-8"))
        block = text["lineage"]["decisions"]
        self.assertEqual((block["enabled"], block["teams"], block["exception_max_days"], block["confirm_after_days"]), (False, {}, 90, 365))
        for key in block:
            with self.subTest(key=key):
                before = self.project.settings.read_bytes()
                settings_edit.remove_key(self.project.settings, f"lineage.decisions.{key}")
                self.assertIn(f"lineage.decisions.{key}: missing", settings.settings_problems(self.project.settings, self.project))
                self.project.settings.write_bytes(before)


class SecondOrganization(unittest.TestCase):
    def test_contoso_coffee_has_rules_of_its_own(self):
        block = yaml.safe_load((ROOT / "fixtures/lineage/second_org/governance/organization.yml").read_text(encoding="utf-8"))
        block = block["lineage"]["decisions"]
        self.assertEqual((block["exception_max_days"], block["roles"]["exception"]), (30, ["Product Owner"]))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"CI": "true"}):
            project = ready(Path(tmp) / "coffee")
            for key in ("exception_max_days", "confirm_after_days", "due_soon_days", "roles.exception"):
                value = block["roles"]["exception"] if key == "roles.exception" else block[key]
                put(project, f"lineage.decisions.{key}", value)
            put(project, "lineage.decisions.teams", {"Supply team": [OWNER, PRODUCT]})
            self.assertIn("may not sign an exception", why(plan(project, "scorecard", days=30)))
            self.assertIn("at most 30 days from today", why(plan(project, "scorecard", PRODUCT, days=45)))
            self.assertTrue(plan(project, "scorecard", PRODUCT, days=30).ok)


class Commands(Decisions):
    def run_sign(self, *args: str, who: str = OWNER) -> tuple[int, str]:
        from countersign_core import identity, project as project_module
        out = io.StringIO()
        env = {project_module.ROOT_VARIABLE: str(self.project.root)}
        with mock.patch.dict(os.environ, env), mock.patch("sys.argv", ["sign.py", *args]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out), mock.patch.object(identity.GitSigners, "current", lambda _: WHO[who]):
            try:
                sign_command.main()
            except SystemExit as e:
                return e.code or 0, out.getvalue()
        return 0, out.getvalue()

    def test_every_kind_from_the_command_line(self):
        until = (dt.date.today() + dt.timedelta(days=30)).isoformat()
        for args in (("--gap", "MART.PRICE_LIST", "--from", "RAW.POS_SALES", "--note", GOOD),
                     ("--gap", "RAW.DOOR_COUNTS", "--loaded-by", GOOD, "--kind-of-source", "file upload", "--team", "Stores team"),
                     ("--exception", "Contoso Supply / Supplier Scorecard", "--reason", GOOD, "--until", until)):
            with self.subTest(args[0]):
                code, said = self.run_sign("sign", *args, "--signer", OWNER, "--dry-run")
                self.assertEqual(code, 0, said)
                self.assertIn("Dry run: nothing written.", said)
                self.assertNotIn("tests passed", said)
                before = len(self.entries())
                code, said = self.run_sign("sign", *args, "--signer", OWNER, "--yes")
                self.assertEqual((code, len(self.entries())), (0, before + 1), said)
        code, said = self.run_sign("status", "--kind", "lineage")
        self.assertEqual(code, 0, said)
        self.assertEqual(said.count("IN USE"), 3)
        self.assertIn("3 in use", said)
        code, said = self.run_sign("verify", "--strict-ledger")
        self.assertEqual(code, 0, said)
        self.assertIn("Decisions: 3 in use", said)
        self.assertIn("Ledger intact.\n", said)
        code, said = self.run_sign("revoke", PRICES, "--signer", OWNER, "--reason", "The nightly job was switched off")
        self.assertEqual(code, 0, said)

    def test_arguments_that_do_not_go_together(self):
        for args in (("--gap", "x"), ("--gap", "x", "--from", "y"), ("--gap", "x", "--note", "y"), ("--gap", "x", "--loaded-by", "y"),
                     ("--gap", "x", "--from", "y", "--note", "z", "--team", "t"), ("--exception", "x", "--reason", "y"),
                     ("--exception", "x", "--gap", "y", "--reason", "z", "--until", "2027-01-01"), ("--note", "x", "metric:a"),
                     ("--gap", "x", "--from", "y", "--note", "z", "--batch")):
            with self.subTest(args=args):
                self.assertEqual(self.run_sign("sign", *args, "--signer", OWNER)[0], 2)
        self.assertEqual(self.entries(), [])

    def test_the_lineage_command_never_says_who_signed(self):
        sign(self.project, "price-list")
        sign(self.project, "scorecard")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(scan_lineage.decisions(self.project), 0)
        said = out.getvalue()
        self.assertIn("Signed by a Business Owner", said)
        self.assertIn("2 in use", said)
        for person in PLANNED["signers"].values():
            self.assertNotIn(person["name"], said)
            self.assertNotIn(person["email"], said)
        self.assertNotIn(OWNER, said)


class RealSigners(unittest.TestCase):
    def test_the_made_up_people_are_not_listed_so_they_sign_nothing(self):
        """The real project's own signers and settings, in a copy: signing is never tried on the real project."""
        listed = yaml.safe_load((ROOT / "governance" / "signers.yml").read_text(encoding="utf-8"))["signers"]
        self.assertFalse(set(listed) & set(PLANNED["signers"]))
        with tempfile.TemporaryDirectory() as tmp:
            project = demo_copy(Path(tmp) / "demo")
            before = (project.root / "governance" / "signoffs.jsonl").read_bytes()
            found = signing.plan_decision(project, wish("price-list"), OWNER, identity=WHO[OWNER])
            self.assertIn("who is signing isn't confirmed", why(found))
            with self.assertRaises(ledger.LedgerError):
                signing.commit(found)
            self.assertEqual((project.root / "governance" / "signoffs.jsonl").read_bytes(), before)
            self.assertEqual(ls.facts(project).lines(), ["Decisions: none signed"])


class Buttons(Decisions):
    """What a screen's buttons say (web app, commit 3) is what signing says: both ask the same checks."""

    def acting(self, who: str = OWNER):
        return mock.patch("countersign_core.identity.GitSigners.current", return_value=WHO[who])

    def test_a_button_and_a_signature_never_disagree(self):
        state, until = ls.load(self.project), (dt.date.today() + dt.timedelta(days=5)).isoformat()
        compared = {True: 0, False: 0}
        for who in (OWNER, ANALYST, PRODUCT):
            with self.acting(who):
                shown = {k: ls.actions(state, k) for k in state.rows}
            for key, (nobody, actions) in shown.items():
                self.assertEqual((nobody, [a.kind for a in actions]), ("", list(ld.KINDS)))
                for a in actions:
                    self.assertEqual(a.allowed, not a.why_not())
                    for c in a.choices if a.kind != ld.LINK else ():
                        asked = ls.Wish(a.kind, c.label, words=GOOD, source_kind="file upload", team="Stores team", until=until)
                        if a.kind == ld.LOAD and ls._find_gap(state, c.label)[0] is None:
                            continue                     # a typed name can fit several places; a button is about one
                        found = ls.to_sign(state, asked, state.people[who])
                        said = [*found.problems, *found.not_checked]
                        compared[not c.no] += 1
                        with self.subTest(who=who, table=state.rows[key].subject, kind=a.kind):
                            if c.no:
                                self.assertEqual(said, [c.no])
                            elif a.kind == ld.EXCEPTION:
                                self.assertEqual(said, [])
        self.assertGreater(min(compared.values()), 5, compared)

    def test_what_is_signed_can_be_withdrawn_or_signed_again_by_who_may(self):
        sign(self.project, "price-list")
        state = ls.load(self.project)
        fact, = state.report.decisions.found
        with self.acting():
            self.assertEqual(ls.about_decision(state, fact), ("", None))
            self.assertEqual(ls.about_decision(state, replace(fact, confirm=True)), ("", ""))
        with self.acting(PRODUCT):
            self.assertIn("only the person who signed it", ls.about_decision(state, fact)[0])
            self.assertFalse(ls.may_withdraw(self.project, ls.latest_entries(self.project)[PRICES], PRODUCT))
        with mock.patch("countersign_core.identity.GitSigners.current", return_value=GitIdentity("Somebody Else", "else@contoso.example")):
            nobody, actions = ls.actions(state, state.report.rows[0].key)
            self.assertTrue(nobody)
            self.assertEqual({a.no for a in actions}, {nobody})
        self.withdraw(PRICES)
        with self.acting():
            self.assertIn("withdrawn since", ls.about_decision(state, fact)[0])
        taken_back, = ls.withdrawn(ls.load(self.project))
        self.assertEqual((taken_back.item, taken_back.state, taken_back.words), (PRICES, ld.WITHDRAWN, "The job was switched off for good"))
        self.assertNotIn(OWNER, str(taken_back))

    def test_asking_writes_nothing_and_a_missing_model_allows_nothing(self):
        state = ls.load(self.project)
        with self.acting():
            for key in state.rows:
                ls.actions(state, key)
            self.assertEqual(self.entries(), [])
            _, actions = ls.actions(state, None)
        self.assertFalse(any(a.allowed for a in actions))


# The classes above share Decisions' set-up; it has no test of its own.
del Decisions


if __name__ == "__main__":
    unittest.main()
