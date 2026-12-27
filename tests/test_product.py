"""The product's name: one place for it, files that can't read Python agree with it, and the old name only where it was kept on purpose
(docs/plans/counterscribe_rename.md)."""

from __future__ import annotations

import ast
import re
import subprocess
import unittest

from tests.support import ROOT

from countersign_core import lineage_rules, warehouse as wh
from countersign_core.product import MOTTO, NAME

OLD = re.compile("countersign", re.IGNORECASE)
# The old name kept on purpose, wherever it stands: the package, environment variables and Snowflake objects, the model annotation, the
# folder, the repo's address until the owner renames it, and names that exist outside the repo.
KEPT = re.compile(r"countersign_core|COUNTERSIGN|Countersign_MetricLink|Development(?:\\\\|\\|/)Countersign|"
                  r"github\.com/ryan-ouellette/countersign|cd countersign\b|countersign[-_](?:reader|writer|scanners?|catalog-reader|catalog-writer)\b|"
                  r"Countersign (?:Reader|Writer|read only|metric writer|scanners)\b|(?:Lets|for) Countersign(?:'s bot)?(?: read the catalog)?`|"
                  # inside labels, never shown as the product's name: what the AI log, settings, tools and temporary files match on
                  r"[\"']countersign[\"']|\| countersign \||(?:people|people,|people or|filled_by:) countersign\b|countersign \(personal research\)|"
                  r"countersign[_-]stand[_-]in|countersign-staged|countersign-part|countersign_governed|fields_countersign_fills|countersign\)|"
                  r"[\"']countersign_(?:safety|model|checks|hook|drafting|lines|endings)_[\"']|test_\w*countersign\w*")
# Whole files: reports that each run writes again, dated history, evidence, made-up answers, the owner's settings (their comments change later) and what records the rename.
KEPT_FILES = re.compile(r"docs/plans/(?!web_app\.md)|docs/setup/snowflake_trial_setup\.sql|reference/|fixtures/.*\.json$|governance/signed/|"
                        r"governance/.*\.jsonl$|governance/ai_(?:safety_report\.json|exposure_report\.md)$|governance/organization\.yml$|tests/test_product\.py$")
RENAME_NOTES = {"CLAUDE.md": 1, "docs/plans/web_app.md": 1, "scripts/countersign_core/warehouse.py": 1}      # lines that tell of the old name


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
    return [f for f in out.split("\0") if f]


class Product(unittest.TestCase):
    def test_files_that_cant_read_python_agree(self):
        for name in ("README.md", "CLAUDE.md"):
            lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
            self.assertTrue(re.match(rf"# {NAME}\b", lines[0]), name)
            self.assertEqual(lines[2], f"**{MOTTO}**", name)
        for name in ("setup.ps1", "run_app.ps1"):
            self.assertIn(NAME, (ROOT / name).read_text(encoding="utf-8"))

    def test_scripts_take_the_name_from_one_place(self):
        found = []
        for path in sorted((ROOT / "scripts").rglob("*.py")):
            if path.name in ("product.py", "check_ai_safety.py"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                    and isinstance(n.body[0], ast.Expr)}
            found += [f"{path.name}:{n.lineno}" for n in ast.walk(tree)
                      if isinstance(n, ast.Constant) and isinstance(n.value, str) and NAME in n.value and id(n) not in docs]
        self.assertEqual(found, [], "use product.NAME")

    def test_the_old_name_only_where_it_was_kept(self):
        found: dict[str, list[int]] = {}
        for name in tracked():
            if KEPT_FILES.match(name) or not (ROOT / name).is_file():
                continue
            for number, line in enumerate((ROOT / name).read_bytes().decode("utf-8", "replace").splitlines(), 1):
                if OLD.search(KEPT.sub("", line)):
                    found.setdefault(name, []).append(number)
        self.assertEqual({k: v for k, v in found.items() if len(v) != RENAME_NOTES.get(k, 0)}, {})
        self.assertTrue(OLD.search(KEPT.sub("", "Countersign lineage")), "the pattern lets the name itself through")


class SavedBefore(unittest.TestCase):
    def test_a_warehouse_read_saved_before_the_rename_counts_the_same(self):
        old = "object of a kind Countersign doesn't know"
        read = wh.WarehouseRead("snowflake", ["DW"], "2026-01-02T00:00:00Z", {}, {wh.Name("DW", "S", "X"): wh.OTHER},
                                {wh.Name("DW", "S", "V"): [wh.Source(None, None, "x", problem=f"it reads an {wh.OTHER}")]},
                                how=wh.EXPORTED, history_days=5)
        saved = read.as_dict()
        saved["objects"][0][-1], saved["reads"][0]["sources"][0]["problem"] = old, f"it reads an {old}"
        again = wh.WarehouseRead.from_dict(saved)
        self.assertEqual((again.counts()["others"], again.as_dict()), (1, read.as_dict()))

    def test_the_counted_words_follow_the_name(self):
        words = [said for start, said in lineage_rules._REASON_WORDS if start in wh.OTHER]
        self.assertEqual(words, ["a kind of object nobody knows"])


if __name__ == "__main__":
    unittest.main()
