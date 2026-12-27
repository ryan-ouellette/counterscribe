"""What a signed decision about a lineage gap changes (R-099, commit 2): results, owners, counts, downstream, what the commands print and
the marks in the view. Signed in a temporary copy, as made-up people, into a ledger of its own (tests/fake_decisions.py)."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tests.fake_decisions import PLANNED, answers, list_staging, plan, put, ready, sign, why, wish
from tests.support import HAS_MANIFEST, ROOT

import scan_catalog
import scan_lineage
import scan_service
import scan_warehouse
from countersign_core import (lineage_decided as decided, lineage_decision as ld, lineage_draw, lineage_graph as lg, lineage_outside as lo,
                              lineage_rules as lr, lineage_signing as ls, lineage_store, lineage_usage as lu, lineage_view as lv, rules, status)

EXPECTED = json.loads((ROOT / "fixtures" / "lineage" / "contoso" / "expected_decided.json").read_text(encoding="utf-8"))
PRICES, DOORS = "Contoso Stores / Price List", "Contoso Stores / Footfall"
SCORES, SUPPLY_CUSTOMERS = "Contoso Supply / Supplier Scorecard", "Contoso Supply / Sales Customers"
STORES_ANSWERS = "fixtures/warehouse/contoso/stores/answers.json"


def plant(project) -> None:
    """The three decisions of section 8 and the one whose source is gone since."""
    answers(project, list_staging)
    sign(project, "customer")
    answers(project, lambda db: db["objects"]["rows"].pop())
    for name in ("price-list", "door-counts", "scorecard"):
        sign(project, name)


def scans(project) -> None:
    """The made-up service scan, captures and catalog read, saved in the copy."""
    with mock.patch.dict(os.environ, {"COUNTERSIGN_ROOT": str(project.root)}), contextlib.redirect_stdout(io.StringIO()):
        for args in (["--if-configured"], ["--tenant", "--if-configured"], ["--activity", "--if-configured"]):
            scan_service.main(args)
        with mock.patch("sys.argv", ["scan_catalog.py", "--read", "--if-configured"]), contextlib.suppress(SystemExit):
            scan_catalog.main()


def run(project, now: dt.datetime | None = None) -> lr.LineageReport:
    return lr.run(project, now, decisions=ls.signatures(project))


def printed(command, *args, **kw) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        command(*args, **kw)
    return out.getvalue()


def checks(project, where: str | None = None) -> str:
    return printed(scan_lineage.run, project, True, where, False, False)


def by_name(report) -> dict[str, lr.Row]:
    return {r.subject: r for r in report.rows + report.scan_rows}


@unittest.skipUnless(HAS_MANIFEST, "needs the dbt manifest (dbt parse)")
class Section8(unittest.TestCase):
    """The plan's table, row by row. One copy, only read by the tests."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.project = ready(Path(cls._tmp.name) / "demo")
        put(cls.project, "lineage.report_folders", ["fixtures/lineage/contoso/Supply Overview.Report"])
        warehouses = yaml.safe_load(cls.project.settings.read_text(encoding="utf-8"))["lineage"]["warehouses"]
        put(cls.project, "lineage.warehouses", [w for w in warehouses if "local" not in w["name"] and not w["name"].endswith("-trial")])
        scans(cls.project)
        cls.none = run(cls.project)
        cls.not_asked = lr.run(cls.project)
        plant(cls.project)
        cls.report = run(cls.project)
        cls.until = (dt.date.today() + dt.timedelta(days=90)).isoformat()
        cls.view = lv.build(cls.report)
        cls.page = lineage_draw.page(cls.view)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def filled(self, text: str) -> str:
        return text.replace("UNTIL", ld.day_words(self.until))

    # ---- results
    def test_each_row_the_decisions_touch(self):
        rows = by_name(self.report)
        for name, want in EXPECTED["tables"].items():
            with self.subTest(name):
                row = rows[name]
                self.assertEqual((row.lineage, row.status, row.mark), (want["lineage"], want["status"], self.filled(want["mark"])))
                self.assertEqual([f"{f.kind.removeprefix('lineage_')}: {f.state}" for f in row.decisions], want["decisions"])

    def test_every_other_row_is_as_it_was(self):
        before, after = by_name(self.none), by_name(self.report)
        self.assertEqual(set(before), set(after))
        for name in set(after) - set(EXPECTED["tables"]):
            with self.subTest(name):
                self.assertEqual((after[name].as_dict(), after[name].todo), (before[name].as_dict(), before[name].todo))

    def test_the_counts(self):
        """The FEC model isn't in this copy, as its three tables are Traced and nobody can decide about them."""
        fec = 3
        for rows, want, extra in ((self.report.rows, EXPECTED["counts"]["files"], fec), (self.report.scan_rows, EXPECTED["counts"]["scan"], 0)):
            c = self.report.counts(rows)
            self.assertEqual((len(rows) + extra, c["passed"] + extra, c["failed"], c["not checked"]),
                             (want["tables"], want["passed"], want["failed"], want["not_checked"]))
            self.assertEqual((sum(r.by_owner for r in rows), sum(bool(r.accepted_until) for r in rows)), (want["by_owner"], want["accepted"]))
        states = [f.state for f in self.report.decisions.found]
        self.assertEqual({s: states.count(s) for s in states}, EXPECTED["counts"]["decisions"])

    def test_the_line_people_read(self):
        self.assertIn(self.filled("16 passed (2 declared by an owner), 5 failed (1 accepted until UNTIL), 5 not checked"), self.report.rollup_line())
        self.assertNotIn("(", self.report.rollup_line(scan=True))
        self.assertEqual(self.report.decisions.counts_line(),
                         "Decisions: 3 in use, 1 needs review, 0 to confirm, 0 end in the next 14 days")

    def test_no_decision_changes_who_owns_a_table(self):
        before, after = by_name(self.none), by_name(self.report)
        self.assertEqual({k: r.owner for k, r in after.items()}, {k: r.owner for k, r in before.items()})

    def test_nothing_signed_reads_as_it_always_did(self):
        """Only the line about decisions tells "none signed" from "nobody looked"."""
        a, b = self.none, self.not_asked
        self.assertEqual([(r.as_dict(), r.todo) for r in a.rows + a.scan_rows], [(r.as_dict(), r.todo) for r in b.rows + b.scan_rows])
        self.assertEqual(a.rollup_line(), b.rollup_line())
        self.assertFalse({"by_owner", "accepted_until", "decisions"} & set().union(*(r.as_dict() for r in a.rows + a.scan_rows)))
        self.assertEqual(a.decisions.lines(), ["Decisions: none signed"])
        self.assertIn("not checked", b.decisions.lines()[0])

    # ---- to-do cards
    def test_what_a_decision_asks_for(self):
        rows = by_name(self.report)
        self.assertIn("Look again at the link signed on", rows[SUPPLY_CUSTOMERS].todo[0])
        self.assertIn("no longer in the warehouse", rows[SUPPLY_CUSTOMERS].todo[0])
        self.assertFalse([c for c in rows[SCORES].todo if c.startswith(lr.EXCEPTION)], "it asks for what was already signed")
        self.assertTrue([c for c in by_name(self.none)[SCORES].todo if c.startswith(lr.EXCEPTION)])
        self.assertEqual((rows[PRICES].todo, rows[DOORS].todo), ([], []))

    def test_a_personal_location_is_only_offered_an_exception(self):
        personal = [r for r in self.none.rows if r.personal and all(e.gap == "personal" for e in r.ends if e.state == lg.BROKEN_END)]
        self.assertTrue(personal)
        for row in personal:
            card, = [c for c in row.todo if c.startswith(lr.EXCEPTION)]
            self.assertNotIn(lr.OR_SAY, card)

    # ---- downstream
    def test_what_uses_an_accepted_table(self):
        usage = self.report.usage["pbi:contoso-supply"]
        found = {u.name: u.risk_words for u in usage.built + usage.declared}
        for name, want in EXPECTED["downstream"].items():
            with self.subTest(name):
                self.assertEqual(found[name], self.filled(want))
        self.assertIn("(0 at risk, 0 possibly, 4 accepted)", usage.line())

    def test_the_other_models_use_is_as_it_was(self):
        for key, usage in self.report.usage.items():
            if key != "pbi:contoso-supply":
                with self.subTest(key):
                    self.assertNotIn(lu.ACCEPTED, {u.risk for u in usage.built + usage.declared})
                    self.assertEqual(usage.line(), self.none.usage[key].line())

    # ---- tables built outside dbt
    def test_a_table_an_owner_spoke_for_is_still_built_outside_dbt(self):
        before, after = ({c.label: c for c in lo.count(r.built, r.scanned)} for r in (self.none, self.report))
        self.assertEqual({k: c.kinds for k, c in after.items()}, {k: c.kinds for k, c in before.items()})
        said = "\n".join(after["Stores cloud"].lines(names=False))
        self.assertIn("2 declared by an owner", said)
        self.assertNotIn("by an owner", "\n".join(line for c in before.values() for line in c.lines(names=False)))

    # ---- what is saved and printed
    def test_the_saved_graph_names_nobody_and_repeats_no_text(self):
        text = json.dumps(self.report.content())
        for entry in [*PLANNED["accepted"], PLANNED["goes_stale"]]:
            self.assertNotIn(entry["words"], text)
        self.nobody(text)

    def nobody(self, text: str) -> None:
        for signer, person in PLANNED["signers"].items():
            for one in (signer, person["name"], person["email"]):
                self.assertNotIn(one, text)

    def test_the_commands(self):
        said = checks(self.project, None)
        self.assertIn("3 in use, 1 needs review", said)
        self.assertIn(self.report.rollup_line(), said)
        one = checks(self.project, "Contoso Supply")
        self.assertIn(self.filled("Decision, in use: exception: Contoso Supply / Supplier Scorecard, accepted until UNTIL"), one)
        self.assertIn("Decision, needs review: link: dbo.Customer", one)
        self.nobody(said + one)

    def test_the_count_only_commands_give_numbers_and_no_name(self):
        for said in (printed(scan_lineage.scan_counts, self.project, None), printed(scan_warehouse.counts, self.project, None)):
            self.assertIn("Decisions: 3 in use, 1 needs review", said)
            for name in ("PRICE_LIST", "Scorecard", "DOOR_COUNTS", "Customer", "Stores team"):
                self.assertNotIn(name, said)
            self.nobody(said)

    def test_the_status_screen_counts_them(self):
        section = status._lineage(self.project)
        self.assertEqual((section.decisions, section.rollup_line), (self.report.decisions.counts_line(), self.report.rollup_line()))

    # ---- the view
    def test_the_page_marks_and_explains_them(self):
        for text in ("by an owner", self.filled("accepted until UNTIL"), "signed link: needs review", "What an owner decided", "What owners decided",
                     "3 in use, 1 needs review", "Signed by a Business Owner on", "a source somebody declared, 2 by an owner",
                     "1 of them accepted until a date"):
            with self.subTest(text):
                self.assertIn(text, self.page)

    def test_the_page_names_no_signer_and_signs_nothing(self):
        self.nobody(self.page)
        self.assertNotRegex(self.page, r"<form[^>]*(action|method)=")
        for button in re.findall(r"<button[^>]*>(.*?)</button>", self.page, re.S):
            self.assertNotRegex(button.lower(), r"\b(sign|withdraw|accept|confirm)\b")
        self.assertIn("Nothing on this page signs, accepts or changes anything", self.page)

    def picture(self, model: str, table: str | None = None) -> lv.Picture:
        m = next(m for m in self.view.models if m.name.startswith(model))
        return m.picture if table is None else next(t for t in m.tables if t.row.table == table).picture

    def test_lines_and_boxes_in_the_pictures(self):
        p = self.picture("Contoso Stores")
        self.assertEqual(sum(look == lv.DOTTED for look in p.lines.values()), 2)
        self.assertEqual(sum(b.mark == lg.BY_OWNER for b in p.boxes.values()), 2)
        p = self.picture("Contoso Supply")
        self.assertNotIn(lv.DOTTED, p.lines.values())
        gap, = [b for b in p.boxes.values() if b.look == "broken" and b.mark]
        self.assertEqual(gap.mark, self.filled("accepted until UNTIL"))

    def test_an_accepted_tables_users_have_their_own_look(self):
        p = self.picture("Contoso Supply", "Supplier Scorecard")
        users = [b.look for k, b in p.boxes.items() if k in p.down]
        self.assertIn("accepted", users)
        self.assertNotIn("risk", users)

    def test_accepted_and_at_risk_differ_by_shape_icon_and_words(self):
        p = self.picture("Contoso Supply", "Supplier Scorecard")
        for box in (b for k, b in p.boxes.items() if k in p.down):
            self.assertEqual(box.mark, self.filled("accepted until UNTIL"))
        accepted = lineage_draw.picture(p)
        none = lv.build(self.none)
        table = next(t for m in none.models if m.name.startswith("Contoso Supply") for t in m.tables if t.row.table == "Supplier Scorecard")
        risk = lineage_draw.picture(table.picture)
        for look, svg, other, corners in (("accepted", accepted, "risk", 2), ("risk", risk, "accepted", 1)):
            with self.subTest(look):
                groups = re.findall(rf'<g class="{look}".*?</g>', svg, re.S)
                self.assertTrue(groups)
                self.assertNotIn(f'<g class="{other}"', svg)
                for g in groups:
                    self.assertEqual(g.count("<rect"), corners)
                    self.assertIn(lineage_draw.RISK_ICONS[look], g)
                    self.assertEqual('rx="0"' in g, look == "risk")
        self.assertIn("at risk: ", risk)
        self.assertNotIn("until", risk)
        self.assertNotIn("accepted", lineage_draw.DECIDED_CSS, "the committed picture would change")

    def test_a_group_shows_the_worst_or_the_first_date(self):
        graph, rows = lg.Graph(), {}
        for key, until in (("a", "2027-03-26"), ("b", "2027-02-01")):
            graph.add(lg.Node(key, "Power BI table", f"M / {key}"))
            rows[key] = lr.Row("M", "m", key, key, lg.BROKEN, rules.FAILED, accepted_until=until)
        for i in range(lv.MAX_USERS + 3):
            graph.add(lg.Node(f"x{i:02}", "measure", f"M / x{i:02}"))
            for key in ("a", "b"):
                graph.link(key, f"x{i:02}", "uses", lg.BY_QUERY, "test")

        def group() -> lv.Box:
            p = lv.Picture("", zero={"a"})
            maker = lv._Maker(graph, rows, {})
            maker.add(p, "a")
            maker.users(p, ["a"])
            return p.boxes["more:measure"]
        self.assertEqual((group().look, group().mark), ("accepted", "accepted until 1 Feb 2027"))
        rows["b"].accepted_until = ""
        self.assertEqual((group().look, group().mark), ("risk", ""))

    def test_an_accepted_tables_cards_start_with_the_date_and_settings_come_last(self):
        row = next(r for r in self.report.rows if r.subject == SCORES)
        self.assertTrue(row.todo[0].startswith(self.filled("Accepted until UNTIL, by a Business Owner")), row.todo[0])
        self.assertEqual(row.todo[1], lr.FOR_GOOD + "its owner signs how scores.contoso.example is loaded")
        self.assertFalse([c for c in row.todo if "organization.yml" in c])
        self.assertEqual(len(row.in_settings), 1)
        self.assertIn("lineage.declared_sources", row.in_settings[0])
        self.assertFalse([r.subject for r in self.report.rows if r.in_settings and not r.accepted_until])
        self.assertIn("<summary>Settings that would also do it</summary>", self.page)

    def test_what_built_explains_the_place_that_has_the_gap(self):
        table = next(t for m in self.view.models for t in m.tables if t.row.subject == SCORES)
        (name, answers), = table.asked
        self.assertEqual(name, "scores.contoso.example")
        self.assertEqual([a for _, a, _ in answers], ["Not checked", "No", "No", "Yes"])
        self.assertIn(self.filled("UNTIL"), answers[-1][2])
        never = next(t for m in lv.build(self.not_asked).models for t in m.tables if t.row.subject == SCORES)
        self.assertEqual([a for _, a, _ in never.asked[0][1]], ["Not checked", "No", "Not checked", "Not checked"], "nobody looked up what was signed")

    def test_a_picture_with_no_decision_draws_as_it_always_did(self):
        for key in ("contoso-stores", "contoso-supply"):
            with self.subTest(key):
                svg = [lineage_draw.story(lv.committed(r, key)) for r in (self.none, self.not_asked, self.report)]
                self.assertEqual(svg[0], svg[1])
                self.assertNotIn("dotted", svg[0])
                self.assertNotIn("by an owner", svg[0])
                self.assertNotEqual(svg[2], svg[0])


@unittest.skipUnless(HAS_MANIFEST, "needs the dbt manifest (dbt parse)")
class Changing(unittest.TestCase):
    """What a test changes is put back before the next."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.project = ready(Path(cls._tmp.name) / "demo")
        cls._kept = {p: p.read_bytes() for folder in ("governance", "fixtures/warehouse", "fixtures/lineage/contoso", "fixtures/powerbi_model/contoso")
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
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)

    def row(self, name: str, now=None) -> lr.Row:
        return by_name(run(self.project, now))[name]

    def declare(self, *more: dict) -> None:
        old = yaml.safe_load(self.project.settings.read_text(encoding="utf-8"))["lineage"]["declared_sources"]
        put(self.project, "lineage.declared_sources", [*old, *more])

    def declare_prices(self) -> None:
        self.declare({"id": "prices", "label": "Prices", "kind": "database", "owner": "Finance team",
                      "matches": [{"warehouse": "contoso-stores-cloud", "schema": "MART", "table": "PRICE_LIST"}]})


class Results(Changing):
    def test_a_source_that_only_settings_declare_is_not_an_owners_word(self):
        self.declare_prices()
        row = self.row(PRICES)
        self.assertEqual((row.lineage, row.by_owner, row.decisions), (lg.DECLARED, False, []))

    def test_a_declared_source_added_later_is_a_note_and_the_owners_word_is_used(self):
        sign(self.project, "price-list")
        self.declare_prices()
        row = self.row(PRICES)
        self.assertEqual((row.lineage, row.by_owner, row.decisions[0].notes), (lg.DECLARED, True, ("settings declare it too",)))
        self.assertNotIn("Prices", " ".join(row.notes))

    def test_withdrawing_gives_the_gap_back(self):
        from countersign_core import signing
        from tests.fake_decisions import OWNER, WHO
        before = self.row(PRICES)
        entry = sign(self.project, "price-list")
        self.assertEqual(self.row(PRICES).status, rules.PASSED)
        signing.revoke(self.project, entry["item"], OWNER, "The job was switched off for good", identity=WHO[OWNER])
        after = self.row(PRICES)
        self.assertEqual((after.as_dict(), after.todo), (before.as_dict(), before.todo))

    def test_a_link_can_lead_to_a_gap_someone_else_spoke_for(self):
        """MART.PRICE_LIST from RAW.DOOR_COUNTS, which only an explanation accounts for."""
        sign(self.project, "price-list", sources=["RAW.DOOR_COUNTS"])
        half = self.row(PRICES)
        self.assertEqual((half.status, half.by_owner), (rules.FAILED, False))         # the link only moves the gap
        sign(self.project, "door-counts")
        row = self.row(PRICES)
        self.assertEqual((row.lineage, row.status, row.by_owner), (lg.DECLARED, rules.PASSED, True))
        self.assertEqual({f.kind for f in row.decisions}, {ld.LINK, ld.LOAD})

    def test_an_exception_for_one_table_leaves_the_others_that_reach_the_gap(self):
        sign(self.project, "scorecard", place="Contoso Supply / Sales Customers")
        rows = by_name(run(self.project))
        self.assertTrue(rows[SUPPLY_CUSTOMERS].accepted_until)
        self.assertEqual((rows["Contoso Sales / Customers"].accepted_until, rows["Contoso Sales / Customers"].decisions), ("", []))

    def test_an_exception_whose_gap_was_filled_is_no_longer_needed(self):
        sign(self.project, "scorecard", place=PRICES)
        self.assertTrue(self.row(PRICES).accepted_until)
        sign(self.project, "price-list")
        row = self.row(PRICES)
        self.assertEqual((row.status, row.accepted_until, row.by_owner), (rules.PASSED, "", True))
        self.assertIn(ld.NOT_NEEDED, {f.state for f in row.decisions})
        self.assertTrue([c for c in row.todo if c.startswith("Withdraw the exception")])

    def test_the_last_day_and_the_day_after(self):
        entry = sign(self.project, "scorecard")
        last = dt.date.fromisoformat(entry["expires_on"])
        end = dt.datetime(last.year, last.month, last.day, 23, 59).astimezone()
        self.assertEqual(self.row(SCORES, end).accepted_until, entry["expires_on"])
        row = self.row(SCORES, end + dt.timedelta(minutes=1))
        self.assertEqual((row.accepted_until, row.status, row.decisions[0].state), ("", rules.FAILED, ld.ENDED))
        self.assertTrue([c for c in row.todo if "has ended" in c])
        self.assertTrue([c for c in row.todo if c.startswith(lr.EXCEPTION)])

    def test_the_yearly_question_does_not_stop_it_counting(self):
        now = dt.datetime.now().astimezone()
        sign(self.project, "price-list", now=now - dt.timedelta(days=365))
        report = run(self.project)
        row = by_name(report)[PRICES]
        self.assertEqual((row.status, row.by_owner), (rules.PASSED, True))
        self.assertTrue([c for c in row.todo if ld.CONFIRM in c])
        self.assertIn("1 to confirm", report.decisions.counts_line())
        self.assertIn(ld.CONFIRM, lineage_draw.page(lv.build(report)))

    def test_an_exception_that_ends_soon_is_pointed_out(self):
        sign(self.project, "scorecard", days=3)
        report = run(self.project)
        self.assertIn("1 ends in the next 14 days", report.decisions.counts_line())
        self.assertIn("it ends soon", by_name(report)[SCORES].decisions[0].remarks())

    def test_the_status_says_who_said_it_in_every_line(self):
        sign(self.project, "door-counts")
        row = self.row(DOORS)
        self.assertIn("declared source (by an owner)", row.line())
        self.assertTrue([n for n in row.notes if n.startswith("an owner said how RAW.DOOR_COUNTS")])


class CannotCheck(Changing):
    def unread(self) -> None:
        (self.project.root / STORES_ANSWERS).write_text("{", encoding="utf-8")

    def test_a_warehouse_that_could_not_be_read(self):
        sign(self.project, "price-list")
        self.unread()
        report = run(self.project)
        row = by_name(report)[PRICES]
        self.assertEqual((row.status, row.by_owner), (rules.NOT_CHECKED, False))
        self.assertEqual(report.decisions.found[0].state, ld.CANT_CHECK)

    def test_a_link_that_cannot_be_checked_makes_its_gap_couldnt_check(self):
        """The gap is as sure as before, but what an owner said about it isn't: not broken, and not declared."""
        sign(self.project, "price-list")
        with mock.patch.object(decided.Places, "makes_loop", lambda *_: True):
            report = run(self.project)
        row = by_name(report)[PRICES]
        self.assertEqual((row.lineage, row.status, row.by_owner), (lg.COULDNT, rules.NOT_CHECKED, False))
        self.assertIn("can't be checked now", " ".join(row.reasons))
        self.assertIn("loop", report.decisions.found[0].reasons[0])

    def test_an_exception_whose_model_could_not_be_read(self):
        sign(self.project, "scorecard")
        (self.project.root / "fixtures/lineage/contoso/Contoso Supply.SemanticModel/definition.pbism").unlink()
        report = run(self.project)
        self.assertEqual(report.decisions.found[0].state, ld.CANT_CHECK)
        self.assertNotIn("accepted", report.rollup_line())

    def test_a_broken_ledger_counts_for_nothing_and_every_page_says_so(self):
        plant(self.project)
        path = self.project.root / "governance" / "signoffs.jsonl"
        path.write_bytes(path.read_bytes().replace(b"contoso-owner", b"contoso-other", 1))
        report = run(self.project)
        self.assertEqual((report.decisions.found, report.decisions.ignored), ((), 4))
        self.assertFalse([r for r in report.rows if r.mark])
        self.assertIn("4 signed, none counts", lineage_draw.page(lv.build(report)))
        self.assertIn("4 signed, none counts", checks(self.project, None))
        self.assertIn("4 signed, none counts", printed(scan_warehouse.counts, self.project, None))
        self.assertIn("4 signed, none counts", status._lineage(self.project).decisions)

    def test_switched_off(self):
        plant(self.project)
        put(self.project, "lineage.decisions.enabled", False)
        report = run(self.project)
        self.assertEqual((report.decisions.ignored, [r for r in report.rows if r.mark]), (4, []))

    def test_an_altered_or_missing_definition(self):
        from countersign_core import snapshots
        entry = sign(self.project, "price-list")
        path = snapshots.snapshot_path(self.project, entry["fingerprint"])
        path.unlink()
        row = self.row(PRICES)
        self.assertEqual((row.status, row.by_owner, row.decisions[0].state), (rules.FAILED, False, ld.NEEDS_REVIEW))

    def test_nobody_looked(self):
        sign(self.project, "price-list")
        report = lr.run(self.project)
        self.assertEqual(by_name(report)[PRICES].status, rules.FAILED)
        self.assertIn("weren't looked up", report.decisions.counts_line())
        self.assertIn("looked up", lineage_draw.page(lv.build(report)))


class SigningAgain(Changing):
    def test_a_gap_already_spoken_for_can_be_signed_again(self):
        """The gap is looked at as it is without the decision, or nobody could renew one."""
        now = dt.datetime.now().astimezone()
        sign(self.project, "price-list", now=now - dt.timedelta(days=40))
        found = plan(self.project, "price-list")
        self.assertTrue(found.ok, why(found))

    def test_a_table_that_passes_on_an_owners_word_cannot_be_accepted(self):
        sign(self.project, "price-list")
        found = plan(self.project, "scorecard", place=PRICES)
        self.assertFalse(found.ok)

    def test_a_decision_gives_nobody_a_say_they_did_not_have(self):
        """An explanation names another team; that team still can't decide for the table."""
        teams = {t: s for t, s in PLANNED["teams"].items()}
        before = {r.key: r.owner for r in run(self.project).rows}
        sign(self.project, "door-counts", team=next(t for t in teams if t != "Stores team"))
        self.assertEqual({r.key: r.owner for r in run(self.project).rows}, before)


class Risk(unittest.TestCase):
    tables = lu.Tables({}, {"a": "A", "b": "B", "c": "C", "good": "Good"}, {"a", "b", "c"}, {"a": "2027-03-26", "b": "2027-02-01"})

    def test_every_failed_table_accepted_shows_the_earliest_day(self):
        risk = self.tables.risk(["A", "b", "good"])
        self.assertEqual((risk.risk, risk.until, risk.note), (lu.ACCEPTED, "2027-02-01", "uses A, B"))

    def test_one_that_nobody_accepted_keeps_it_at_risk(self):
        self.assertEqual(self.tables.risk(["a", "c"]).risk, lu.AT_RISK)
        self.assertEqual(self.tables.risk(None).risk, lu.POSSIBLY)

    def test_no_failed_table_is_no_known_risk(self):
        self.assertEqual(self.tables.risk(["good"]), lu.Risk(lu.NO_RISK))

    def test_a_table_that_could_not_be_read_is_never_accepted(self):
        accepted = {"a": "2027-03-26"}
        self.assertEqual(lu.Tables({}, {"a": "A"}, {"a"}, accepted).risk(None), lu.Risk(lu.ACCEPTED, "", "2027-03-26"))
        self.assertEqual(lu.Tables({}, {"a": "A"}, {"a"}, accepted, True).risk(None).risk, lu.POSSIBLY)

    def test_what_could_not_be_worked_out(self):
        accepted = self.tables.risk(["a"])
        self.assertEqual(self.tables.unsure(accepted, "a formula")[:2], (lu.POSSIBLY, "couldn't check: a formula"))
        self.assertEqual(self.tables.unsure(self.tables.risk(["c"]), "a formula").risk, lu.AT_RISK)

    def test_the_order_puts_accepted_between_at_risk_and_none(self):
        self.assertEqual(lu.RISKS, (lu.AT_RISK, lu.POSSIBLY, lu.ACCEPTED, lu.NO_RISK))


class Words(unittest.TestCase):
    def rows(self, *marks) -> list[lr.Row]:
        out = []
        for by_owner, until in marks:
            row = lr.Row("M", "pbi:m", "T", "pbi:m:table:t", lg.DECLARED if by_owner else lg.BROKEN, rules.PASSED if by_owner else rules.FAILED)
            row.by_owner, row.accepted_until = by_owner, until
            out.append(row)
        return out

    def test_the_words_behind_a_count(self):
        self.assertEqual(lr.decided_words(self.rows((False, ""))), ("", ""))
        self.assertEqual(lr.decided_words(self.rows((True, ""), (False, "2027-03-26"))),
                         (" (1 declared by an owner)", " (1 accepted until 26 Mar 2027)"))
        self.assertEqual(lr.decided_words(self.rows((False, "2027-03-26"), (False, "2027-02-01")))[1], " (2 accepted until 1 Feb 2027 at the earliest)")

    def test_none_signed_is_still_a_line_of_numbers(self):
        self.assertEqual(ld.Facts().counts_line(), "Decisions: 0 in use, 0 needs review, 0 to confirm, 0 end in the next 14 days")
        self.assertEqual(ld.Facts("why").counts_line(), "Decisions: not checked: why")

    def test_an_owners_word_never_gives_traced(self):
        end = lg.End(lg.RECORDED, "a load record")
        self.assertEqual(lg.status_of([end], False), lg.TRACED)
        self.assertEqual(lg.status_of([end], False, True), lg.DECLARED)
        self.assertEqual(lg.status_of([lg.End(lg.BROKEN_END, "x", "table")], False, True), lg.BROKEN)


del Changing


if __name__ == "__main__":
    unittest.main()
