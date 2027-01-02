"""FEC Practice (demo screens, commit 1): the FEC model in a practice copy, and the drafts made earlier."""

from __future__ import annotations

import difflib
import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tests import fake_practice
from tests.fake_ai import with_drafts
from tests.support import HAS_MANIFEST, ROOT
from tests.test_practice import not_a_test_run

from countersign_core import model_drafting as md, pbi_items as pi, practice, practice_model as pm
from countersign_core.model_pieces import model_items
from countersign_core.project import Project

MODEL = ROOT / pm.REAL


def committed(rel: str) -> str:
    return subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=ROOT, capture_output=True, check=True, timeout=60).stdout.decode("utf-8").replace("\r\n", "\n")


class FecPractice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.project = cls.enterClassContext(with_drafts(Project(ROOT))).project
        cls.models = pi.load(cls.project)
        cls.fec = next(r for r in cls.models.runs if r.key == pm.KEY)
        cls.folder = cls.project.root / pm.FOLDER

    def test_only_the_planned_lines_differ_from_the_committed_model(self):
        """Line by line: descriptions of the ten, endings, annotations, the name, the ID and the data folder. Nothing is added."""
        real = subprocess.run(["git", "ls-tree", "-r", "--name-only", "HEAD", pm.REAL], cwd=ROOT, capture_output=True, text=True, check=True, timeout=60).stdout.splitlines()
        self.assertEqual(sorted(Path(r).relative_to(pm.REAL).as_posix() for r in real), sorted(p.relative_to(self.folder).as_posix() for p in self.folder.rglob("*") if p.is_file()))
        for rel in real:
            name = Path(rel).relative_to(pm.REAL).as_posix()
            before, after = committed(rel).splitlines(), (self.folder / name).read_text(encoding="utf-8").splitlines()
            lines = [x for x in difflib.ndiff(before, after) if x[0] in "+-"]
            with self.subTest(name):
                if name == ".platform":
                    self.assertEqual([x[2:].split(":")[0].strip() for x in lines], ['"displayName"'] * 2 + ['"logicalId"'] * 2)
                elif name == "definition/expressions.tmdl":
                    self.assertEqual(len(lines), 2)
                    self.assertTrue(all("expression DataFolder" in x for x in lines))
                else:
                    self.assertFalse([x for x in lines if x[0] == "+"])
                    self.assertFalse([x for x in lines if x[2:].strip() and not x[2:].strip().startswith(("///", "annotation Countersign_MetricLink = "))])

    def test_ten_items_have_no_description_and_the_others_keep_theirs(self):
        self.assertEqual(pm.problems(self.project), [])
        real = {i.key.replace("pbi:fec:", f"pbi:{pm.KEY}:"): i for _, i in model_items(fake_practice.real_context().model)}
        mine = {i.key: i for _, i in model_items(self.fec.context.model)}
        self.assertEqual(set(real), set(mine))
        empty = {k for k, i in mine.items() if not i.description and real[k].description}
        self.assertEqual(empty, {pm.key_of(g) for g in pm.GAPS})
        for key in set(mine) - empty:
            self.assertEqual(mine[key].description, real[key].description, key)
        for key, item in mine.items():
            self.assertEqual(getattr(item, "expression", None), getattr(real[key], "expression", None), key)

    def test_it_is_public_and_belongs_to_the_made_up_owner(self):
        self.assertEqual((self.fec.refused, self.fec.level, self.fec.owner), (None, "public", practice.SIGNER))

    def test_something_of_the_real_model_left_in_it_is_found(self):
        path = self.folder / "definition/tables/Independent Expenditures.tmdl"
        kept = path.read_bytes()
        self.addCleanup(path.write_bytes, kept)
        for old, new, said in ((b"\tmeasure _Rows", b"\t/// Metric: X (MET-0003)\n\tmeasure _Rows", "names a metric"), (b"\tcolumn purpose", b"\t/// What it paid for.\n\tcolumn purpose", "aren't the ten")):
            self.assertIn(old, kept)
            path.write_bytes(kept.replace(old, new, 1))
            self.assertIn(said, " ".join(pm.problems(self.project)))

    def test_a_copy_with_something_left_in_it_isnt_opened(self):
        with mock.patch.object(pm, "problems", return_value=["it has a metric link"]), self.assertRaisesRegex(practice.PracticeError, "FEC Practice isn't as it has to be"):
            with with_drafts(Project(ROOT)):
                self.fail("opened")

    # ---- the drafts made earlier

    def test_eight_drafts_are_loaded_and_say_they_were_made_earlier(self):
        drafts = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in sorted((self.project.root / "drafts/powerbi" / pm.KEY).glob("*.yml"))]
        wanted = {pm.key_of(g) for g in pm.GAPS if g[2] not in fake_practice.NOT_DRAFTED}
        self.assertEqual({d["item"] for d in drafts}, wanted)
        logged = {k.replace("pbi:fec:", f"pbi:{pm.KEY}:"): v for k, v in fake_practice.logged_drafts().items()}
        for d in drafts:
            with self.subTest(d["item"]):
                line = logged[d["item"]]
                self.assertEqual((str(d["drafted_at"]), d["drafted_by"], d["drafted_model"], d["basis"], " ".join(d["description"].split())),
                                 (line["at"] + "+00:00", line["drafted_by"], line["model"], line["basis"], " ".join(line["description"].split())))
                self.assertEqual(d[pm.EARLIER]["for_model"], "FEC")
                self.assertEqual(d[pm.EARLIER]["for_item"], line["item"])

    def test_each_of_them_passes_todays_checks_and_could_be_signed(self):
        for gap in pm.GAPS:
            if gap[2] not in fake_practice.NOT_DRAFTED:
                run, target = self.models.items[pm.key_of(gap)]
                found = pi.check_draft(run.context, target)
                self.assertEqual((found.ok, found.stale, found.cant_sign), (True, False, None), gap)

    def test_loading_them_again_keeps_what_is_there(self):
        self.assertEqual(pm.made_earlier(self.project), 0)

    def test_a_changed_source_makes_one_out_of_date(self):
        path = self.project.manifest
        kept = path.read_bytes()
        self.addCleanup(path.write_bytes, kept)
        path.write_bytes(kept.replace(b"Interest group from seeds/", b"The interest group from seeds/"))
        run, target = pi.load(self.project).items[pm.key_of((pm.COMMITTEES, "column", "interest_group"))]
        self.assertEqual(pi.check_draft(run.context, target).problems, ["its evidence dbt:dim_committees.interest_group changed since it was drafted: draft it again"])


class TheFixtures(unittest.TestCase):
    """What is committed is what the real project and the log say."""

    @unittest.skipUnless(HAS_MANIFEST, "needs fec_semantic/target/manifest.json")
    def test_the_small_manifest_is_the_real_one_with_less_in_it(self):
        committed = json.loads((ROOT / pm.MANIFEST).read_text(encoding="utf-8"))
        self.assertEqual(committed, fake_practice.small_manifest(fake_practice.real_manifest()), "run python -m tests.fake_practice --write")
        self.assertNotIn("owner", (ROOT / pm.MANIFEST).read_text(encoding="utf-8"))

    @unittest.skipUnless(HAS_MANIFEST, "needs fec_semantic/target/manifest.json")
    def test_the_drafts_are_those_of_the_log_with_todays_sources(self):
        self.assertEqual(json.loads((ROOT / pm.DRAFTS).read_text(encoding="utf-8")), fake_practice.drafts(fake_practice.real_context()), "run python -m tests.fake_practice --write")

    def test_two_of_the_ten_have_no_draft(self):
        logged = {k.rsplit(":", 1)[1] for k in fake_practice.logged_drafts()}
        self.assertEqual({g[2] for g in pm.GAPS} - logged, fake_practice.NOT_DRAFTED)


if __name__ == "__main__":
    unittest.main()
