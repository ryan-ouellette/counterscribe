"""What Snowflake says about itself (lineage step L2, commit 2): its answers, how its history joins the graph, dbt beside the
warehouse, the settings and the command. Made-up, recorded answers only: nothing here connects to anything."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import fake_lineage as fl
from tests import fake_warehouse as fw
from tests import test_lineage
from tests.support import ScanProject
from tests.test_lineage import Lineage

import scan_warehouse
from countersign_core.project import Project
from countersign_core.settings import load_setting
from countersign_core import (lineage_graph as lg, lineage_rules as lr, lineage_view as lv, rules, settings_edit, warehouse as wh,
                              warehouse_snowflake as sn, warehouse_sql, warehouse_store as store)


def nobody(_: str) -> bool:
    return False


def parsed(answers: dict, databases=("DW", "SHARED"), max_rows=1000, person=nobody) -> wh.WarehouseRead:
    return sn.parse(answers, list(databases), fw.SNOW_AT, max_rows, 90, person)


T = wh.Name("DW", "dbo", "T")


class Answers(unittest.TestCase):
    """warehouse_snowflake.parse."""

    def test_the_kinds(self):
        read = parsed(fw.account(["dbo.T"], {"dbo.V": ["dbo.T"]}, dynamic={"dbo.D": ["dbo.T"]}, others=[
            ("dbo.M", "MATERIALIZED VIEW"), ("dbo.E", "EXTERNAL TABLE"), ("dbo.X", "EVENT TABLE")]))
        self.assertEqual({n.name: k for n, k in read.objects.items()}, {
            "T": wh.TABLE, "V": wh.VIEW, "D": wh.DYNAMIC, "M": wh.VIEW, "E": wh.EXTERNAL, "X": wh.OTHER})
        self.assertTrue(read.complete)

    def test_a_part_that_is_missing_refused_or_in_an_unknown_form(self):
        good = fw.account(["dbo.T"], {"dbo.V": ["dbo.T"]}, [("dbo.T", "dbo.S")], [("dbo.T", "DW.dbo.FILES")])
        for part in warehouse_sql.SNOWFLAKE:
            rows = good[part]["rows"]
            for answer, words in ((None, "no answer"), ({"error": 3001, "message": fw.PLANTED[2]}, "error 3001"),
                                  ({"columns": ["x"], "rows": []}, "doesn't know"), ([], "doesn't know"),
                                  ({**good[part], "rows": [[None] * len(rows[0])]}, "doesn't know")):
                if part == "writes" and isinstance(answer, dict) and answer.get("rows"):
                    continue                                             # a write that names no table: its own test below
                read = parsed({**good, part: answer})
                self.assertEqual(read.part("DW", part).state, wh.MISSING, (part, words))
                self.assertIn(words, read.part("DW", part).why)
                self.assertNotIn(fw.PLANTED[2], json.dumps(read.as_dict()))
                self.assertFalse(read.complete)

    def test_a_cut_off_history_gives_nothing(self):
        read = parsed(fw.account(["dbo.T"], writes=[("dbo.T", f"dbo.S{i}") for i in range(1001)]))
        self.assertEqual(read.part("DW", "writes").state, wh.PARTIAL)
        lines, problems = read.filled_by(T)
        self.assertEqual((lines, len(problems)), ([], 1))

    def test_counts_that_come_as_text(self):
        answers = fw.account(["dbo.T"], writes=[("dbo.T", None)])
        answers["writes"]["rows"][0][4] = "14"
        self.assertEqual(parsed(answers).filled_by(T)[0][0].times, 14)

    def test_a_quoted_name_with_a_dot(self):
        read = parsed(fw.account(["dbo.T"], writes=[("dbo.T", 'DW."my.schema"."a ""b"""', "Table")]) | {})
        self.assertEqual(read.filled_by(T)[0][0].source.problem, "it reads an object without its database or schema")  # split by the helper
        answers = fw.account(["dbo.T"], writes=[("dbo.T", "dbo.S")])
        answers["writes"]["rows"][0][2] = 'DW."my.schema"."a ""b"""'
        source = parsed(answers).filled_by(T)[0][0].source
        self.assertEqual((source.schema, source.name), ("my.schema", 'a "b"'))

    def test_dbts_temporary_tables_are_their_model(self):
        read = parsed(fw.account(["dbo.T"], writes=[("dbo.T", "dbo.T__dbt_tmp"), ("dbo.T__dbt_tmp", "dbo.S"), ("dbo.T__DBT_BACKUP", "dbo.T")]))
        self.assertEqual(set(read.filled), {T})
        self.assertEqual({w.source.name for w in read.filled_by(T)[0] if not read.itself(w.source, T)}, {"S"})

    def test_a_write_that_names_no_table_is_counted(self):
        answers = fw.account(["dbo.T"], writes=[("dbo.T", None)])
        answers["writes"]["rows"][0][0] = None
        read = parsed(answers)
        self.assertEqual((read.unplaced, read.filled), (1, {}))
        self.assertIn("1 line of the history names no table", read.unexplained(T, False)[0])

    def test_files_written_out_and_other_databases_fill_no_table(self):
        answers = fw.account(["dbo.T"], writes=[("OTHER.dbo.T", "dbo.S"), ("dbo.X", "dbo.T")])
        answers["writes"]["rows"][1][1] = "Stage"
        self.assertEqual(parsed(answers).filled, {})

    def test_a_users_own_stage_is_masked_on_both_sides_of_a_write(self):
        entry = fw.saved_by_admin({**fw.SNOW, "name": "test-dw"})
        table, mask = {"objectName": "DW.dbo.T"}, warehouse_sql.USER_STAGE
        for sql in (warehouse_sql.SNOWFLAKE_VIEWS["WRITES"], warehouse_sql.SNOWFLAKE_ACCOUNT["writes"].text,
                    warehouse_sql.exports_for(entry)["writes"].text):
            for own in ({"objectName": fw.USER}, {"objectName": "planted.person", "stageKind": "User"}, {"objectName": fw.USER.upper()}):
                self.assertEqual(fw.names_written(sql, own, table), (mask, "DW.dbo.T"), "written to")
                self.assertEqual(fw.names_written(sql, table, own), ("DW.dbo.T", mask), "read from")
                self.assertEqual(fw.names_written(sql, own, own), (mask, mask))
            named = {"objectName": "DW.dbo.FILES", "stageKind": "Internal Named"}
            self.assertEqual(fw.names_written(sql, named, named), ("DW.dbo.FILES",) * 2, "any other stage keeps its name")
            self.assertEqual(fw.names_written(sql, table, {}), ("DW.dbo.T", None))

    def writes_sql(self):
        entry = fw.saved_by_admin({**fw.SNOW, "name": "test-dw"})
        return (warehouse_sql.SNOWFLAKE_VIEWS["WRITES"], warehouse_sql.SNOWFLAKE_ACCOUNT["writes"].text, warehouse_sql.exports_for(entry)["writes"].text)

    def test_a_target_that_is_an_address_becomes_one_word(self):
        source = {"objectName": "DW.dbo.S", "objectDomain": "Table"}
        for sql in self.writes_sql():
            for at in ("s3://b.example/planted/x.csv", "file:///planted/x.csv", fw.USER_PATH + "planted.csv", fw.STAGE_ID):
                for held in ({"location": at}, {"locations": [at]}, {"locations": at}, {"locations": [at, at]}):
                    self.assertEqual(fw.line_written(sql, held, source), (None, warehouse_sql.ADDRESS, "DW.dbo.S", "Table"), held)
            for held in ({}, {"locations": []}, {"location": ""}):
                self.assertEqual(fw.line_written(sql, held, source)[:2], (None, None), "blank: it could be a table")
            self.assertEqual(fw.line_written(sql, {"objectDomain": "Table", "locations": ["s3://b.example/x"]}, source)[1], "Table")
            self.assertEqual(fw.line_written(sql, {**source, "locations": ["s3://b.example/x"]}, source)[:2], ("DW.dbo.S", "Table"))

    def test_a_source_address_gives_only_what_a_stages_path_may(self):
        target = {"objectName": "DW.dbo.T", "objectDomain": "Table"}
        own, word, both = warehouse_sql.USER_STAGE, warehouse_sql.ADDRESS, fw.STAGE_ID + "planted/x.csv"
        for sql in self.writes_sql():
            for at, want in ((fw.USER_PATH + "planted.csv", own), (fw.USER_PATH.upper(), own), ("@~/planted.csv", own), (fw.USER, own),
                             (both, fw.STAGE_ID), ("s3://b.example/planted/x.csv", None), ("file:///planted", None), ("planted", None),
                             ("stages/planted/x", None)):
                for held in ({"location": at}, {"locations": [at]}, {"locations": at}):
                    self.assertEqual(fw.line_written(sql, target, held), ("DW.dbo.T", "Table", want, word), held)
            for several, want in (([fw.STAGE_ID, fw.USER_PATH], own), ([fw.STAGE_ID, fw.OTHER_ID], None), (["s3://b.example/planted", fw.STAGE_ID], None)):
                self.assertEqual(fw.line_written(sql, target, {"locations": several})[2:], (want, word), several)

    def test_a_written_address_holds_nothing_back_and_a_blank_line_does(self):
        def read(*rows, **options):
            answers = fw.account(["dbo.T", "dbo.U"], {"dbo.V": ["dbo.T"]}, **options)
            answers["writes"]["rows"] = [[name, kind, "DW.dbo.S", "Table", 12, last] for name, kind, last in rows]
            return parsed(answers)
        both = {T: 1, wh.Name("DW", "dbo", "U"): 1}
        for kind, unplaced, held in ((warehouse_sql.ADDRESS, 0, {}), ("Stage", 0, {}), (None, 1, both), ("Table", 1, both), ("Something new", 1, both),
                                     ("TRUNCATED", 1, both), ("View", 1, {}), ("Dynamic table", 1, {}), ("Procedure", 1, {})):
            got = read((None, kind, fw.IN_WINDOW))
            self.assertEqual((got.unplaced, got.held, got.filled), (unplaced, held, {}), kind)
        for name, held in (("T", {T: 1}), ("dbo.t", {T: 1}), ("dbo.T__dbt_tmp", {T: 1}), ("dbo", both), ("DW.dbo", both), ("DW", both), ("else.T", {}),
                           ("Q", {}), ("TRUNCATED", both), ("dbo.TRUNCATED", both), ("a.b.c.d", both), ("[x", both)):
            self.assertEqual(read((name, "Table", fw.IN_WINDOW)).held, held, name)
        for last, held in (("2026-03-29T23:59:59Z", {}), ("2026-03-30T00:00:00Z", {T: 1}), ("2026-05-31T00:00:00Z", {T: 1}), (None, {T: 1})):
            self.assertEqual(read(("T", "Table", last)).held, held, f"{last}: T was made on 2026-04-01")
        self.assertEqual(read(("T", "Table", fw.BEFORE), dates={"dbo.T": (None, fw.IN_WINDOW)}).held, {T: 1}, "no date of its own")
        self.assertEqual(read(("T", "Table", fw.JUST_NOW), dates={"dbo.T": (fw.IN_WINDOW, fw.IN_WINDOW)}).held, {T: 1},
                         "a write after its last change still holds it: Snowflake's views lag each other")
        again = read(("T", "Table", fw.IN_WINDOW), (None, None, fw.IN_WINDOW))
        self.assertEqual((again.held[T], wh.WarehouseRead.from_dict(json.loads(json.dumps(again.as_dict()))).held), (2, again.held))

    def test_a_masked_target_fills_no_table_whatever_its_kind(self):
        for domain in ("Stage", None, "Something new"):
            answers = fw.account(["dbo.T"], writes=[("dbo.X", "dbo.T")])
            answers["writes"]["rows"][0][:2] = [warehouse_sql.USER_STAGE, domain]
            read = parsed(answers)
            self.assertEqual((read.filled, read.unplaced), ({}, 0), domain)

    def test_a_users_own_stage_is_masked_in_the_loads(self):
        entry = fw.saved_by_admin({**fw.SNOW, "name": "test-dw"})
        for sql in (warehouse_sql.SNOWFLAKE_VIEWS["LOADS"], warehouse_sql.SNOWFLAKE_ACCOUNT["loads"].text,
                    warehouse_sql.exports_for(entry)["loads"].text):
            for own in (fw.USER_PATH, fw.USER_PATH.upper(), fw.USER, "@~/x.csv"):
                self.assertEqual(fw.stage_loaded(sql, own), warehouse_sql.USER_STAGE, own)
            for other in (fw.STAGE_ID, "DW.dbo.FILES", "DW.dbo.USERS/x/", "s3://b.example/users/"):
                self.assertEqual(fw.stage_loaded(sql, other), other)

    def test_a_stage_in_both_histories_is_one_stage(self):
        both = {"writes": [("dbo.T", "DW.dbo.FILES", "Stage"), ("dbo.S", fw.USER, "Stage")],
                "loads": [("dbo.T", fw.STAGE_ID), ("dbo.S", fw.USER_PATH)]}
        read = parsed(fw.account(["dbo.T", "dbo.S"], **both))
        self.assertEqual((read.counts()["stages"], read.counts()["tables_loaded"]), (2, 2))
        self.assertEqual([w.stage.label for w in read.filled_by(T)[0]], ["dbo.FILES"])
        read = parsed(fw.account(["dbo.T"], writes=both["writes"][:1], loads=[("dbo.T", fw.STAGE_ID), ("dbo.T", fw.OTHER_ID)]))
        self.assertEqual((read.counts()["stages"], len(read.filled_by(T)[0])), (3, 3), "two IDs and one name: nothing says which is which")
        read = parsed(fw.account(["dbo.T"], writes=[("dbo.T", "s3://b.example/in/", "Stage")], loads=[("dbo.T", fw.STAGE_ID)]))
        self.assertEqual([w.stage is None for w in read.filled_by(T)[0]], [False, True], "an outside address isn't the stage inside")
        read = parsed({**fw.account(["dbo.T"], **both), "writes": {"error": 3001}})
        self.assertTrue(read.filled_by(T)[0][0].stage.nameless)

    def test_the_saved_form_comes_back_the_same(self):
        read = parsed(fw.account(["dbo.T"], {"dbo.V": ["dbo.T"]}, [("dbo.T", "dbo.S"), ("dbo.T", None), ("dbo.T", "USER$X.p.t"),
                                                                   ("dbo.T", fw.USER, "Stage"), ("dbo.T", "dbo.f", "Function")],
                                 [("dbo.T", "s3://b.example/in/x.csv"), ("dbo.T", "DW.dbo.%T")]))
        again = wh.WarehouseRead.from_dict(json.loads(json.dumps(read.as_dict())))
        self.assertEqual(again.as_dict(), read.as_dict())
        self.assertEqual((again.filled, again.reads, again.window), (read.filled, read.reads, read.window))

    def test_the_window(self):
        self.assertEqual(parsed(fw.account()).window_line(), "history from 2026-03-03 to 2026-05-31 21:00 UTC")


class Stages(unittest.TestCase):
    def stage(self, text: str, person=nobody):
        return sn.stage_of(text, "DW", person)

    def test_a_named_stage_loses_its_path(self):
        for text in ("DW.dbo.FILES", "@DW.dbo.FILES/2026/jane/x.csv", 'DW."dbo".FILES/'):
            self.assertEqual(self.stage(text), wh.Stage("dbo.FILES", "dbo.FILES"), text)
        self.assertEqual(self.stage("ELSE.dbo.FILES").label, "ELSE.dbo.FILES")
        self.assertEqual(self.stage('DW.dbo."a/b"').label, "dbo.a/b")

    def test_an_outside_address_shows_its_scheme_and_host(self):
        one, other = self.stage("s3://b.example/in/x.csv"), self.stage("s3://b.example/out/")
        self.assertEqual((one.label, other.label), ("s3://b.example",) * 2)
        self.assertNotEqual(one.key, other.key)
        self.assertEqual(one, self.stage("s3://b.example/in/"), "a file's name plays no part")
        self.assertNotIn("in", one.key.split("#")[0].split("//")[1].replace("b.example", ""))
        self.assertEqual(self.stage("https://name:pass@b.example/x?sig=1").label, "https://b.example")

    def test_a_persons_own_is_only_that(self):
        for text in (warehouse_sql.USER_STAGE, fw.USER, fw.USER_PATH, "USERS/1/jane/x.csv", "~", "@~/x.csv", "DW.dbo.~jane"):
            self.assertEqual(self.stage(text), wh.Stage(personal=True), text)
        self.assertEqual(self.stage("s3://b.example/jane/x.csv", lambda t: "jane" in t), wh.Stage(personal=True))

    def test_a_tables_own_stage_and_what_isnt_a_name(self):
        self.assertTrue(self.stage("DW.dbo.%T").of_table)
        for text in ("", "a.b.c.d", "s3://", "[x", "FILES", "dbo.FILES", "tables/123/", "stages/", "stages/abc/", "something/new/"):
            self.assertIsNone(self.stage(text), text)

    def test_a_named_stage_by_its_id(self):
        one = self.stage(fw.STAGE_ID)
        self.assertEqual((one.nameless, one.personal, one.label), (True, False, sn.NAMELESS_STAGE))
        self.assertEqual(one, self.stage(fw.STAGE_ID.upper() + "jane/x.csv"))
        self.assertNotEqual(one.key, self.stage(fw.OTHER_ID).key)
        self.assertNotIn("0a1b2c3d", one.key)


class History(Lineage):
    """The account's history in the graph."""

    def snow(self, answers: dict, tables: dict[str, str] | None = None, read: dict | None = None, warehouse: dict | None = None, **options):
        fw.write_account(self.project.root, answers)
        self.set_up(tables or {"T": fw.sf("T")}, warehouses=[{**fw.SNOW, "read": {**fw.SNOW_READ, **(read or {})}, **(warehouse or {})}],
                    **{"loads": [], "nodes": [], **options})
        return self.rows()

    def one_of(self, *args, item: str = "T", **kinds):
        options = {k: kinds.pop(k) for k in ("declared_sources", "loads_log", "nodes") if k in kinds}
        if "loads_log" in options:
            options["loads"] = options.pop("loads_log")
        return self.snow(fw.account(*args, **kinds), {"T": fw.sf(item)}, **options)["T"]

    STAGE = [("dbo.S", "DW.dbo.FILES")]

    def mine(self, **match):
        return [{"id": "d", "label": "Legacy", "kind": "any", "owner": "Some team", "matches": [{"warehouse": "test-dw", **match}]}]

    def test_a_write_from_a_table_loaded_from_a_stage(self):
        row = self.one_of(["dbo.T", "dbo.S"], writes=[("dbo.T", "dbo.S")], loads=self.STAGE)
        self.assertRow(row, lg.TRACED, rules.PASSED)
        self.assertIn("Snowflake recorded a load from the stage dbo.FILES", row.notes)

    def test_a_view_and_a_dynamic_table(self):
        row = self.one_of(["dbo.S"], {"dbo.T": ["dbo.D"]}, dynamic={"dbo.D": ["dbo.S"]}, loads=self.STAGE)
        self.assertRow(row, lg.TRACED, rules.PASSED)
        kinds = {n.kind for n in lr.run(self.project).built.graph.nodes.values()}
        self.assertLessEqual({"warehouse view", "warehouse dynamic table", "warehouse table", "stage"}, kinds)

    def test_two_sources_one_of_them_bad(self):
        row = self.one_of(["dbo.T", "dbo.S", "dbo.BAD"], writes=[("dbo.T", "dbo.S"), ("dbo.T", "dbo.BAD")], loads=self.STAGE)
        self.assertRow(row, lg.PARTLY, rules.FAILED, "dbo.BAD in Test warehouse; nothing wrote or loaded it")

    def test_a_table_that_reads_itself_isnt_a_loop_and_two_tables_are(self):
        row = self.one_of(["dbo.T", "dbo.S"], writes=[("dbo.T", "dbo.T"), ("dbo.T", "dbo.S")], loads=self.STAGE)
        self.assertRow(row, lg.TRACED, rules.PASSED)
        self.assertRow(self.one_of(["dbo.T", "dbo.S"], writes=[("dbo.T", "dbo.S"), ("dbo.S", "dbo.T")]), lg.COULDNT, rules.NOT_CHECKED, "loop")
        self.assertRow(self.one_of(["dbo.T"], writes=[("dbo.T", "dbo.T")]), lg.BROKEN, rules.FAILED, "written 3 times")

    def test_a_view_on_a_table_that_differs_only_in_case(self):
        rows = self.snow(fw.account(["dbo.ORDERS"], {"dbo.Orders": ["dbo.ORDERS"]}, loads=[("dbo.ORDERS", "DW.dbo.FILES")]),
                         {"T": fw.sf("Orders"), "U": fw.sf("ORDERS"), "V": fw.sf("orders")})
        self.assertEqual([rows[t].lineage for t in "TUV"], [lg.TRACED, lg.TRACED, lg.COULDNT])

    def test_written_and_nothing_says_from_where(self):
        self.assertRow(self.one_of(["dbo.T"], writes=[("dbo.T", None)]), lg.BROKEN, rules.FAILED,
                       "it was written 3 times, and nothing says from where (history from 2026-03-03")

    def test_a_write_with_no_source_beside_a_good_one_is_said(self):
        """A delete or an update by hand looks the same, so it changes no status."""
        row = self.one_of(["dbo.T", "dbo.S"], writes=[("dbo.T", "dbo.S"), ("dbo.T", None)], loads=self.STAGE)
        self.assertRow(row, lg.TRACED, rules.PASSED)
        self.assertEqual(row.remarks, ["dbo.T in Test warehouse was also written 3 times, and nothing says from where"])

    def test_nothing_wrote_it(self):
        row = self.one_of(["dbo.T"])
        self.assertRow(row, lg.BROKEN, rules.FAILED, "nothing wrote or loaded it")
        self.assertEqual(row.builders, [], "possible builders are SQL Server's")

    def test_a_short_window_never_breaks_a_table(self):
        for dates, words in (((fw.BEFORE, fw.BEFORE), "last changed before the history"), ((fw.BEFORE, fw.IN_WINDOW), "made before the history"),
                             ((fw.IN_WINDOW, fw.JUST_NOW), "2 days before the read"), ((None, None), "doesn't say when it was made")):
            self.assertRow(self.one_of(["dbo.T"], dates={"dbo.T": dates}), lg.COULDNT, rules.NOT_CHECKED, words)
        self.assertRow(self.one_of(["dbo.T"], writes=[("dbo.T", None)], dates={"dbo.T": (fw.JUST_NOW, fw.JUST_NOW)}), lg.COULDNT,
                       rules.NOT_CHECKED, "2 days before the read")
        self.assertRow(self.one_of(["dbo.T"], writes=[("dbo.T", None)], dates={"dbo.T": (fw.BEFORE, fw.JUST_NOW)}), lg.BROKEN, rules.FAILED)

    def test_the_history_that_wasnt_read(self):
        good = fw.account(["dbo.T", "dbo.S"], writes=[("dbo.T", "dbo.S")], loads=self.STAGE)
        tables = {"T": fw.sf("T"), "S": fw.sf("S")}
        rows = self.snow({**good, "writes": {"error": 3001}}, tables)
        self.assertRow(rows["T"], lg.COULDNT, rules.NOT_CHECKED, "the history of writes was not read")
        self.assertRow(rows["S"], lg.TRACED, rules.PASSED)              # a load is evidence on its own, as in the Standard edition
        self.assertIn("What else filled dbo.S in Test warehouse isn't known", rows["S"].remarks[0])
        rows = self.snow({**good, "loads": {"error": 3001}}, tables)
        self.assertEqual([rows[t].lineage for t in "TS"], [lg.COULDNT] * 2)
        rows = self.snow({**good, "databases": {"error": 3001}}, tables)
        self.assertEqual([rows[t].lineage for t in "TS"], [lg.TRACED] * 2)
        self.assertRow(self.snow({**fw.account(["dbo.T"]), "databases": {"error": 3001}})["T"], lg.COULDNT, rules.NOT_CHECKED, "are shares")

    def test_a_declared_table(self):
        self.assertRow(self.one_of(["dbo.T"], declared_sources=self.mine(table="T")), lg.DECLARED, rules.PASSED)
        broken = {**fw.account(["dbo.T"]), "writes": {"error": 3001}}
        self.assertRow(self.snow(broken, declared_sources=self.mine(table="T"))["T"], lg.COULDNT, rules.NOT_CHECKED)
        row = self.one_of(["dbo.T", "dbo.BAD"], writes=[("dbo.T", "dbo.BAD")], declared_sources=self.mine(table="T"))
        self.assertRow(row, lg.BROKEN, rules.FAILED, "dbo.BAD")

    def test_a_declared_stage_shows_behind_it(self):
        row = self.one_of(["dbo.S"], loads=self.STAGE, item="S", declared_sources=self.mine(stage="DBO.FILES"))
        self.assertRow(row, lg.TRACED, rules.PASSED)
        self.assertEqual(row.owner, "Some team")

    def test_a_tables_own_stage(self):
        own = [("dbo.T", "DW.dbo.%T")]
        self.assertRow(self.one_of(["dbo.T"], loads=own), lg.COULDNT, rules.NOT_CHECKED, "a table's own stage")
        self.assertRow(self.one_of(["dbo.T"], loads=own, declared_sources=self.mine(stage="dbo.%T")), lg.DECLARED, rules.PASSED)

    def test_the_history_of_loads_on_its_own(self):
        """With no history of writes, only a load can say where a table came from: its own forms must be known."""
        for stage, status, words in ((fw.USER_PATH, lg.BROKEN, "a personal location"), ("something/new/", lg.COULDNT, "can't read"),
                                     (fw.STAGE_ID, lg.TRACED, "Snowflake recorded a load from a named stage")):
            answers = fw.account(["dbo.T"], loads=[("dbo.T", stage)])
            for given in (answers, {**answers, "writes": {"error": 3001}}):
                row = self.snow(given)["T"]
                self.assertEqual(row.lineage, status, stage)
                self.assertIn(words, json.dumps(row.as_dict()))
                self.assertEqual(row.personal, stage == fw.USER_PATH)

    def test_an_address_as_a_source(self):
        """It goes by the rules of a stage's path, and is never good because it is an address."""
        for name, status, words in ((warehouse_sql.USER_STAGE, lg.BROKEN, "a personal location"), (fw.USER_PATH, lg.BROKEN, "a personal location"),
                                    (fw.STAGE_ID, lg.TRACED, "a named stage"), (None, lg.COULDNT, "a storage address"),
                                    ("something/new/", lg.COULDNT, "a storage address"), ("DW.dbo.FILES", lg.COULDNT, "a storage address"),
                                    ("s3://planted.example/in/", lg.COULDNT, "a storage address")):
            answers = fw.account(["dbo.T"], writes=[("dbo.T", "dbo.S")])
            answers["writes"]["rows"][0][2:4] = [name, warehouse_sql.ADDRESS]
            for given in (answers, {**answers, "loads": {"error": 3001}}):
                row = self.snow(given)["T"]
                self.assertEqual(row.lineage, status, name)
                self.assertIn(words, json.dumps(row.as_dict()))
                self.assertNotIn("planted", json.dumps(lr.run(self.project).as_dict()))
        self.assertRow(self.one_of(["dbo.T"], writes=[("dbo.T", "s3://b.example/in/", "Stage")]), lg.COULDNT, rules.NOT_CHECKED, "a storage address")

    def test_a_line_that_names_no_table_holds_back_only_what_it_could_be(self):
        answers = fw.account(["dbo.T", "dbo.U"], writes=[("dbo.X", "dbo.S")])
        for name, kind, want in ((None, warehouse_sql.ADDRESS, (lg.BROKEN, lg.BROKEN)), (None, None, (lg.COULDNT, lg.COULDNT)),
                                 ("dbo.T", "Table", (lg.COULDNT, lg.BROKEN))):
            answers["writes"]["rows"][0][:2] = [name, kind]
            rows = self.snow(answers, {"T": fw.sf("T"), "U": fw.sf("U")})
            self.assertEqual((rows["T"].lineage, rows["U"].lineage), want, (name, kind))

    def test_a_users_own_stage_or_database_is_a_personal_location(self):
        for answers in ({"loads": [("dbo.T", warehouse_sql.USER_STAGE)]}, {"loads": [("dbo.T", fw.USER_PATH)]}, {"writes": [("dbo.T", fw.USER, "Stage")]},
                        {"writes": [("dbo.T", "USER$PLANTED.public.t")]}):
            row = self.one_of(["dbo.T"], **answers)
            self.assertRow(row, lg.BROKEN, rules.FAILED, "a personal location")
            self.assertTrue(row.personal)
            self.assertNotIn("planted", json.dumps(lr.run(self.project).as_dict()).lower())

    def test_a_share(self):
        row = self.one_of(item="X", others=[])
        self.assertRow(row, lg.COULDNT, rules.NOT_CHECKED, "doesn't list it")
        shared = {"T": fw.sf("T", database="SHARED")}
        row = self.snow(fw.account(["SHARED.dbo.T"], writes=[("SHARED.dbo.T", None)]), shared)["T"]
        self.assertRow(row, lg.COULDNT, rules.NOT_CHECKED, "shared from another account")
        self.assertIn("database: <the shared database>", row.todo[0])
        self.assertRow(self.snow(fw.account(), shared, declared_sources=self.mine(database="SHARED"))["T"], lg.DECLARED, rules.PASSED)
        row = self.snow(fw.account(views={"dbo.T": ["SHARED.dbo.X"]}), declared_sources=self.mine(database="SHARED"))["T"]
        self.assertRow(row, lg.DECLARED, rules.PASSED)

    def test_a_database_nobody_reads(self):
        self.assertRow(self.one_of(views={"dbo.T": ["ELSE.dbo.X"]}), lg.COULDNT, rules.NOT_CHECKED, "isn't one this reader reads")

    def test_kinds_that_cant_be_followed(self):
        for writes, words in (([("dbo.T", "dbo.f", "Function")], "it uses a function"), ([("dbo.T", "dbo.x", "Gadget")], "a kind Counterscribe")):
            self.assertRow(self.one_of(["dbo.T"], writes=writes), lg.COULDNT, rules.NOT_CHECKED, words)
        for kind, words in (("EXTERNAL TABLE", "it's an external table"), ("EVENT TABLE", "it's an object of a kind")):
            self.assertRow(self.one_of(others=[("dbo.T", kind)]), lg.COULDNT, rules.NOT_CHECKED, words)
        self.assertRow(self.one_of(others=[("dbo.T", "EXTERNAL TABLE")], declared_sources=self.mine(table="T")), lg.DECLARED, rules.PASSED)

    def test_a_load_record_and_the_history_are_two_branches(self):
        log = [{"table": "DW.dbo.T", "file": "t.csv", "at": "2026-01-01"}]
        self.assertRow(self.one_of(["dbo.T"], loads_log=log), lg.TRACED, rules.PASSED)
        self.assertRow(self.one_of(["dbo.T", "dbo.BAD"], writes=[("dbo.T", "dbo.BAD")], loads_log=log), lg.PARTLY, rules.FAILED, "dbo.BAD")

    def test_the_view_says_what_was_looked_at(self):
        self.one_of(["dbo.T", "dbo.S"], writes=[("dbo.T", "dbo.S")], loads=self.STAGE)
        view = lv.build(lr.run(self.project))
        self.assertEqual([name for name, _ in view.sources], ["dbo.FILES in Test warehouse (stage)", "dbo.S in Test warehouse (warehouse table)"])
        self.one_of(["dbo.T"], writes=[("dbo.T", None)])
        answers = {q: a for q, a, _ in lv.build(lr.run(self.project)).models[0].tables[0].asked[0][1]}
        self.assertEqual(answers["A view?"], "No")

    def test_fixed_words_only_for_a_scans_counts(self):
        words = {w for part, w in lr._REASON_WORDS}
        for answers in (fw.account(["dbo.T"], dates={"dbo.T": (fw.BEFORE, fw.BEFORE)}), fw.account(["dbo.T"], writes=[("dbo.T", "dbo.f", "Function")])):
            reason = self.snow(answers)["T"].reasons[0]
            self.assertIn(next(w for part, w in lr._REASON_WORDS if part in reason), words)


class BesideDbt(History):
    """dbt says what should build a table, the warehouse what did (section 5.2 of the plan). Runs History's helpers only."""

    NODES = [fl.dbt_node("model.p.t", "dbo", "T", "model.p.stg"), fl.dbt_node("model.p.stg", "dbo", "STG", "source.p.raw.s"),
             fl.dbt_node("source.p.raw.s", "dbo", "S")]
    HISTORY = [("dbo.T", "dbo.STG"), ("dbo.STG", "dbo.S")]

    def dbt(self, extra=(), tables=(), history=None, nodes=None, views=None, loads=(), **options):
        answers = fw.account(["dbo.T", "dbo.STG", "dbo.S", *tables], views, [*(self.HISTORY if history is None else history), *extra],
                             [*self.STAGE, *loads])
        return self.snow(answers, nodes=self.NODES if nodes is None else nodes, **options)["T"]

    def test_both_name_the_same_sources(self):
        row = self.dbt()
        self.assertRow(row, lg.TRACED, rules.PASSED)
        self.assertEqual(row.remarks, [])

    def test_the_warehouse_adds_a_branch(self):
        row = self.dbt([("dbo.T", "dbo.FIX")], ["dbo.FIX"])
        self.assertRow(row, lg.PARTLY, rules.FAILED, "dbo.FIX")
        self.assertEqual(row.remarks, ["dbo.T in Test warehouse is also filled outside dbt, from dbo.FIX in Test warehouse (3 times, the last "
                                       "on 2026-04-01)"])

    def test_a_table_behind_a_view_dbt_reads_is_no_new_branch(self):
        """Snowflake's history names the table under a view: it is behind the dbt model already."""
        nodes = [fl.dbt_node("model.p.t", "dbo", "T", "source.p.raw.v"), fl.dbt_node("source.p.raw.v", "dbo", "V")]
        row = self.dbt(history=[("dbo.T", "dbo.S")], nodes=nodes, views={"dbo.V": ["dbo.S"]})
        self.assertRow(row, lg.TRACED, rules.PASSED)
        self.assertEqual(row.remarks, [])

    def test_a_source_the_history_doesnt_show_stays(self):
        row = self.dbt(history=[("dbo.STG", "dbo.S")])
        self.assertRow(row, lg.TRACED, rules.PASSED)
        self.assertIn("dbt builds dbo.T in Test warehouse from dbo.STG, which wasn't seen in the history from", row.remarks[0])

    def test_a_model_the_warehouse_doesnt_list(self):
        nodes = self.NODES + [fl.dbt_node("model.p.u", "dbo", "U", "model.p.t")]
        fw.write_account(self.project.root, fw.account(["dbo.T", "dbo.STG", "dbo.S"], writes=self.HISTORY, loads=self.STAGE))
        self.set_up({"T": fw.sf("U")}, warehouses=[fw.SNOW], nodes=nodes, loads=[])
        row = self.rows()["T"]
        self.assertRow(row, lg.TRACED, rules.PASSED)
        self.assertIn("The warehouse doesn't list dbo.U", row.remarks[0])

    def test_a_personal_stage_and_a_seed(self):
        row = self.dbt([("dbo.T", fw.USER, "Stage")])
        self.assertRow(row, lg.PARTLY, rules.FAILED, "a personal location")
        nodes = [fl.dbt_node("seed.p.t", "dbo", "T")]
        self.assertRow(self.dbt(history=[], nodes=nodes, loads=[("dbo.T", "DW.dbo.%T")]), lg.TRACED, rules.PASSED)
        self.assertRow(self.dbt(history=[("dbo.T", "dbo.FIX")], tables=["dbo.FIX"], nodes=nodes), lg.PARTLY, rules.FAILED, "dbo.FIX")

    def test_a_function_in_a_models_own_sql_is_said_and_changes_nothing(self):
        row = self.dbt([("dbo.T", "dbo.f", "Function")])
        self.assertRow(row, lg.TRACED, rules.PASSED)
        self.assertIn("it uses a function", row.remarks[0])

    def test_a_history_that_wasnt_read_changes_nothing(self):
        answers = fw.account(["dbo.T", "dbo.STG", "dbo.S", "dbo.FIX"], writes=[*self.HISTORY, ("dbo.T", "dbo.FIX")], loads=self.STAGE)
        self.assertRow(self.snow({**answers, "writes": {"error": 1}}, nodes=self.NODES)["T"], lg.TRACED, rules.PASSED)
        answers = {"objects": {"error": 1}}
        self.assertRow(self.snow(answers, nodes=self.NODES)["T"], lg.COULDNT, rules.NOT_CHECKED)     # its dbt source can't be followed

    def test_the_same_graph_whatever_the_order(self):
        extra = [("dbo.T", "dbo.FIX"), ("dbo.STG", "dbo.FIX"), ("dbo.FIX", "dbo.G")]
        self.dbt(extra, ["dbo.FIX", "dbo.G"])
        one = lr.run(self.project).built.graph.as_dict()
        self.dbt(extra[::-1], ["dbo.G", "dbo.FIX"], nodes=self.NODES[::-1])
        self.assertEqual(one, lr.run(self.project).built.graph.as_dict())
        self.assertIn({"from": "wh:test-dw:dbo.fix", "to": "dbt:model.p.t", "kind": "writes", "evidence": lg.BY_RECORD, "reader": "Snowflake"},
                      one["edges"], "judged before any branch is added, so both dbt items get theirs")


for _name in [n for n in dir(History) if n.startswith("test_") and n not in vars(BesideDbt)]:
    setattr(BesideDbt, _name, None)                                      # History's own tests run once


class SnowflakeSettings(ScanProject):
    refused = test_lineage.Settings.refused

    def test_the_read_block(self):
        for change, words in (({"through": "query_history"}, "read.through"), ({"role": "A B"}, "read.role"), ({"warehouse": "x;y"}, "read.warehouse"),
                              ({"history_days": 0}, "from 1 to 365"), ({"history_days": 366}, "from 1 to 365"), ({"max_procedures": 5}, "doesn't know"),
                              ({"address": "*.snowflakecomputing.com"}, "exact host"), ({"secret": "eyJ-made-up"}, "never the secret")):
            said = self.refused("warehouses", [{**fw.SNOW, "read": {**fw.SNOW_READ, **change}}], words)
            self.assertNotIn("eyJ-made-up", said)

    def test_a_reader_needs_its_own_keys(self):
        self.refused("warehouses", [{**fw.SNOW, "read": fw.READ}], "missing history_days, role, through, warehouse")

    def test_a_role_named_after_a_signer_is_refused(self):
        import yaml
        listed = yaml.safe_load(self.project.signers.read_text(encoding="utf-8"))["signers"]
        name = next(iter(listed)).replace("-", "_")
        if name in listed:
            self.refused("warehouses", [{**fw.SNOW, "read": {**fw.SNOW_READ, "role": name}}], "read.role: names a person")


class SnowflakeCommand(Lineage):
    def command(self, *args):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"COUNTERSIGN_ROOT": str(self.project.root)}), mock.patch("sys.argv", ["x", *args]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), self.assertRaises(SystemExit) as e:
            scan_warehouse.main()
        return e.exception.code, out.getvalue()

    def set_through(self, through: str):
        fw.write_account(self.project.root, fw.account(["dbo.T"], loads=[("dbo.T", fw.USER)], planted=True))
        self.set_up({"T": fw.sf("T")}, warehouses=[{**fw.SNOW, "read": {**fw.SNOW_READ, "through": through}}])

    def test_read_prints_counts_and_never_a_table_or_a_stage(self):
        self.set_through("views")
        code, out = self.command("--read")
        self.assertEqual(code, 0)
        self.assertIn("history from 2026-03-03 to 2026-05-31 21:00 UTC): 2 databases, of which 1 share, complete", out)
        self.assertIn("1 table loaded from 1 stage", out)
        self.assertNotIn("dbo", out)
        saved = json.dumps(store.load(self.project, store.runs(self.project)[0]))
        for word in fw.PLANTED:
            self.assertNotIn(word, saved + out)

    def test_the_dry_run_and_the_setup(self):
        for through, there, not_there in (("views", "FROM COUNTERSIGN.LINEAGE.WRITES", "ACCOUNT_USAGE."), ("account_usage", "ACCOUNT_USAGE.ACCESS_HISTORY", "LINEAGE.WRITES")):
            self.set_through(through)
            code, out = self.command("--dry-run")
            self.assertEqual(code, 0)
            self.assertIn(there, out)
            self.assertNotIn(not_there, out)
            self.assertIn("90 days of history", out)
        code, out = self.command("--setup-sql")
        self.assertEqual((code, out.count("CREATE SECURE VIEW"), out.count("GRANT SELECT ON VIEW")), (0, 5, 5))
        self.assertIn("change it to views", out)

    def test_an_old_saved_read_isnt_used(self):
        self.set_up({"T": fw.sf("T")}, warehouses=[{**fw.SNOW, "read": {**fw.SNOW_READ, "from": "saved", "recorded": None}}], loads=[], nodes=[])
        read = parsed(fw.account(["dbo.T"], loads=[("dbo.T", "DW.dbo.FILES")]))
        for hours, lineage in ((25, lg.COULDNT), (1, lg.TRACED)):
            record = store.record_of("test-dw", read, stand_in=False)
            record["read"]["read_at"] = store.now_text(dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours))
            store.save(self.project, record)
            self.assertEqual(self.rows()["T"].lineage, lineage)

    def test_the_second_organization_turns_it_on_from_settings_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "coffee"
            shutil.copytree(test_lineage.SECOND_ORG, root)
            project = Project(root)
            entry, = load_setting(project, "lineage.warehouses")
            table = "ROASTERY.SHOPS.LOYALTY_CARDS"
            before = {r.table: r.lineage for r in lr.run(project).rows}
            answers = fw.account([table, "ROASTERY.SHOPS.CUPS_SOLD"], loads=[(table, "ROASTERY.SHOPS.TILL_FILES")])
            answers["databases"] = fw.snow_rows("databases", [["ROASTERY", "STANDARD"]])
            fw.write_account(root, answers)
            settings_edit.set_value(project.settings, "lineage.warehouses", [
                {**entry, "reader": "snowflake", "read": {**fw.SNOW_READ, "databases": ["ROASTERY"]}}])
            after = {r.table: r.lineage for r in lr.run(project).rows}
        self.assertEqual((before["Loyalty Cards"], after), (lg.BROKEN, {**before, "Loyalty Cards": lg.TRACED}))


if __name__ == "__main__":
    unittest.main()
