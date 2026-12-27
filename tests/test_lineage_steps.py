"""What To do says about a table that couldn't be checked (web app, commit 3): a real step for each reason, or plainly that there is none.
Each settings step tried here is one the reader then acts on."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from tests import fake_decisions as fd
from tests.support import ROOT

from countersign_core import lineage_rules, lineage_screens, lineage_steps as steps, lineage_view, rules
from countersign_core.lineage_graph import COULDNT, UNKNOWN_END, End, Node
from countersign_core.lineage_readers import PBI_TABLE
from countersign_core.lineage_rules import Reached, Row
from countersign_core.lineage_service import SCAN_TABLE


def row(reason: str, gap: str = "", kind: str = PBI_TABLE, label: str = "MART.T in Stores cloud", **more) -> Row:
    found = Row("M", "m", "T", "pbi:m:table:T", COULDNT, rules.NOT_CHECKED, [reason], **more)
    found.reached = (Reached(End(UNKNOWN_END, reason, gap), Node("k", kind, label)),)
    return found


def step(reason: str, gap: str = "", kind: str = PBI_TABLE) -> str:
    return "\n".join(steps.steps(row(reason, gap, kind), ()))


class Steps(unittest.TestCase):
    def test_every_reason_the_query_reader_gives_has_a_step(self):
        code = (ROOT / "scripts" / "countersign_core" / "m_source.py").read_text(encoding="utf-8")
        reasons = re.findall(r'(?:reason=(?:conn\.reason or |o\.reason or )?|_CantRead\(|reason = |return \[\], )f?"([^"]+)"', code)
        reasons = [r for r in reasons if r not in ("a generated list",)]
        self.assertGreater(len(reasons), 25)
        for reason in reasons:
            with self.subTest(reason):
                said = re.sub(r"\{[^}]*\}", "X", reason)
                if "it reads another model" in said:
                    self.assertTrue(step(f"it reads the model Y: {said}"))
                else:
                    self.assertTrue(step(said))

    def test_each_place_a_chain_stops_gets_its_own_step(self):
        for reason, gap, expected in (
                ("reached T; no reader for that warehouse", "reader", "Connect the warehouse"),
                ("reached T; it is shared from another account, which can't be seen, and nobody declared it", "share", "Say what the share is"),
                ("reached T; the list wasn't read", "read", "read its warehouse again"),
                ("it reads the model X, which isn't one of the model folders in settings", "model", "model_source.folders"),
                ("it reads the model X, a name more than one model folder has", "model", "Rename one"),
                ("it reads the model X, which isn't in the scan", "model", "Service scan read"),
                ("it reads the model X, which more than one scanned model could be", "model", "different names"),
                ("reached T; 2 dbt items build a table of that name: a, b", "", "its own schema or alias"),
                ("reached T; no usable dbt manifest: x. Run dbt parse", "", "run dbt parse"),
                ("reached T; load records: x has a line that isn't JSON", "", "Fix the load records"),
                ("the file x.csv; export records: no such file", "", "Fix the export records"),
                ("reached T, a view; the warehouse records nothing this view reads", "", "lineage.declared_sources"),
                ("reached T; it's an external table, and what one returns isn't recorded", "", "lineage.declared_sources"),
                ("reached T; it changed in the 2 days before the read, and a load can take that long to show", "", "2 days after"),
                ("more than 20 steps back (lineage.max_hops)", "", "Raise lineage.max_hops"),
                ("its sources refer to each other in a loop", "", "in the loop"),
                ("the query names the table T without its schema", "", "Write the schema"),
                ("what an owner signed about T can't be checked now: the list of tables in W wasn't read in full", "decision", "Read the warehouse again"),
                ("what an owner signed about T can't be checked now: its sources refer to each other in a loop", "decision", "Withdraw what was signed")):
            with self.subTest(reason):
                self.assertIn(expected, step(reason, gap))
        self.assertIn("scan it again", step("unknown function X", kind=SCAN_TABLE))

    def test_a_reason_with_no_step_has_none(self):
        for reason in ("nothing is known about where it comes from", "the scan gives no query for this table", "something nobody thought of",
                       "more than 100 steps back (lineage.max_hops)", "reached T; it was loaded from a stage whose name Counterscribe can't read"):
            with self.subTest(reason):
                self.assertEqual(step(reason), "")
        whole = Row("M", "m", "(the whole model)", None, COULDNT, rules.NOT_CHECKED, ["Microsoft couldn't read this model's schema (schemaRetrievalError)"])
        self.assertEqual(steps.steps(whole, ()), [])
        whole.reasons = ["the model couldn't be read: x"]
        self.assertIn("scan_model.py --read", steps.steps(whole, ())[0])

    def test_an_explanation_is_offered_only_where_the_core_allows_it(self):
        r = row("reached T; no reader for that warehouse", "reader")
        self.assertEqual(len(steps.steps(r, ())), 1)
        self.assertIn("can sign how T in W is loaded", steps.steps(r, ["T in W"])[1])

    def test_what_else_is_asked_is_no_step(self):
        r = row("something nobody thought of", todo=["Set an owner: add a line", "The link signed on X can't be checked now: y"])
        self.assertEqual((steps.steps(r, ()), steps.beside(r)), ([], ["Set an owner: add a line"]))


class Accepted(unittest.TestCase):
    """The step the example table is given, done in a temporary project: the table can then be checked."""

    def test_declaring_the_source_of_a_table_older_than_the_history(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            project = fd.ready(Path(tmp) / "demo")

            def old() -> Row:
                return next(r for r in lineage_rules.run(project).rows if r.table == "Old Promotions")
            before = old()
            said, = steps.steps(before, ())
            self.assertIn("matches: [{warehouse: <its name>, schema: <schema>, table: <table>}]", said)
            key = before.reached[0].node.key.split(":")
            schema, table = key[2].split(".")[-2:]
            fd.put(project, "lineage.declared_sources", [{"id": "old-promotions", "label": "Old promotions", "kind": "nightly load", "owner": "Stores team",
                                                         "matches": [{"warehouse": key[1], "schema": schema, "table": table}]}])
            self.assertEqual((before.status, old().status), (rules.NOT_CHECKED, rules.PASSED))


if __name__ == "__main__":
    unittest.main()
