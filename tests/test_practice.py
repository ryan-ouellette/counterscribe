"""The practice copy (web app, commit 1): what is in it, who may sign in it, and that nothing but this process's own memory allows that."""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tests.fake_decisions import OWNER, PLANNED, why
from tests.support import ROOT

import practice_copy
from countersign_core import dbt_state, ledger, lineage_decision as ld, lineage_rules as lr, lineage_signing as ls, pbi_links, practice, signing
from countersign_core.ledger_store import ledger_store
from countersign_core.project import Project
from countersign_core.settings import load_settings

REPO = Project(ROOT)


@contextlib.contextmanager
def not_a_test_run():
    """As a person runs the command: stand-ins and made-up data have no permission from being in a test."""
    dbt_state.allow_stand_ins_in_tests(False)
    try:
        yield
    finally:
        dbt_state.allow_stand_ins_in_tests(True)


class OneCopy(unittest.TestCase):
    """One copy with its examples, made as a person makes it."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.copy = cls.enterClassContext(practice.make(REPO, examples=True))
        cls.project, cls.root = cls.copy.project, cls.copy.project.root

    def text(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8")

    def test_only_what_is_on_the_list_is_in_it(self):
        found = {p.relative_to(self.root).parts[0] for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(found, {".git", ".gitignore", "data", "drafts", "fec_semantic", "fixtures", "governance", "powerbi", "reference", "scans"})
        self.assertEqual({p.name for p in (self.root / "governance").iterdir()},
                         {"organization.yml", "rubric.yml", "ai_policy.yml", "signers.yml", "signoffs.jsonl", "draft_log.jsonl", "signed", "private"})
        self.assertEqual({p.name for p in (self.root / "governance/private").iterdir()}, {"trail.jsonl", "trail.lock"})
        self.assertEqual({p.name for p in (self.root / "scans").iterdir()}, {"service"})
        self.assertEqual([p.name for p in (self.root / "powerbi").iterdir()], ["FEC Practice.SemanticModel"])
        self.assertEqual({p.relative_to(self.root / "data").as_posix() for p in (self.root / "data").rglob("*") if p.is_file()}, {"export_record.json", "raw/load_log.jsonl"})
        self.assertEqual([p.name for p in (self.root / "fec_semantic").rglob("*") if p.is_file()], ["manifest.json"])

    def test_its_settings_are_valid_and_about_contoso_and_fec_practice_only(self):
        settings = load_settings(self.project)
        self.assertEqual(settings.get("adapters.ai_providers"), [])
        self.assertEqual([(f["owner"], f["sensitivity"]) for f in settings.get("model_source.folders") if "FEC" in f["folder"]], [(OWNER, "public")])
        self.assertEqual([w["name"] for w in settings.get("lineage.warehouses") if not w["name"].startswith("contoso-")], ["fec-duckdb"])
        for key in ("lineage.owners", "lineage.declared_sources", "lineage.consumers", "lineage.report_folders"):
            with self.subTest(key):
                self.assertNotRegex(str(settings.get(key)).lower(), r"\bfec\b|fec[-_./]")

    def test_the_files_come_from_the_last_commit(self):
        committed = subprocess.run(["git", "show", f"{self.copy.commit}:governance/rubric.yml"], cwd=ROOT, capture_output=True, check=True, timeout=60)
        self.assertEqual(self.text("governance/rubric.yml").splitlines(), committed.stdout.decode("utf-8").splitlines())

    def test_it_has_its_own_identity_and_no_remote(self):
        def git(*args):
            return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, timeout=60).stdout.strip()
        self.assertEqual((git("remote"), git("config", "--local", "user.name")), ("", PLANNED["signers"][OWNER]["name"]))

    def test_the_examples_are_signed_and_one_needs_review(self):
        entries = ledger_store(self.project).read_lines()
        self.assertEqual(len(entries), 4)
        self.assertEqual({e["signer"] for e in self.copy.signed}, {OWNER})
        report = lr.run(self.project, decisions=ls.signatures(self.project))
        self.assertEqual(sorted(f.state for f in report.decisions.found), sorted([ld.IN_USE] * 3 + [ld.NEEDS_REVIEW]))
        self.assertTrue(report.scan_rows, "it has no made-up scan, so nothing in the Service is at risk")

    def test_the_permission_is_for_decisions_only(self):
        self.assertTrue(practice.made_here(self.project))
        self.assertFalse(dbt_state.stand_ins_accepted())
        self.assertFalse(pbi_links.stand_in_accepted(self.project))

    def test_the_one_place_that_writes_takes_nothing_else(self):
        """Whatever was planned, and however: a supporting measure needs nothing made up, so only this stops it."""
        item = "pbi:fec-practice:measure:Independent Expenditures:Share of Spending Opposing"
        before = (self.copy.project.root / "governance/signoffs.jsonl").read_bytes()
        plan = signing.plan_link(self.copy.project, pbi_links.Wish(item, supporting=True), practice.SIGNER)
        self.assertTrue(plan.ok, plan.problems)
        with self.assertRaisesRegex(ledger.LedgerError, "in a practice copy only lineage decisions and the descriptions of FEC Practice"):
            signing.commit(plan)
        self.assertEqual((self.copy.project.root / "governance/signoffs.jsonl").read_bytes(), before)
        for others, outside in ((["pbi:contoso-sales:table:Customers"], True), ([item, "metric:x"], True), (["pbi:fec-practice-2:table:x"], True), ([item, "lineagegap:x"], False)):
            self.assertEqual(practice.outside_the_limit(self.copy.project, others), outside, others)
        self.assertFalse(practice.outside_the_limit(Project(ROOT), ["metric:x"]))          # a limit for practice copies only

    def test_a_certified_model_says_why_it_is_refused(self):
        entry = next(e for e in PLANNED["refused"] if e["because"] == "certified")
        plan = signing.plan_decision(self.project, practice.wish(entry, ls.this_day()), OWNER)
        self.assertIn("certified", why(plan))

    def test_another_process_may_not_sign_in_it_whatever_the_environment_says(self):
        code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from countersign_core import practice\n"
                "from countersign_core.project import Project; print(practice.made_here(Project()), Project().root == Path(sys.argv[2]))")
        env = {**os.environ, "COUNTERSIGN_ROOT": str(self.root), "COUNTERSIGN_PRACTICE": "1"}
        done = subprocess.run([sys.executable, "-c", code, str(ROOT / "scripts"), str(self.root)], capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(done.stdout.split(), ["False", "True"], done.stderr[-300:])


class Refusals(unittest.TestCase):
    def setUp(self):
        self.enterContext(not_a_test_run())

    def test_at_the_end_the_permission_and_the_folder_are_gone(self):
        with practice.make(REPO) as copy:
            self.assertEqual((copy.signed, ledger_store(copy.project).head()), ([], ledger.GENESIS))
        self.assertFalse(practice.made_here(copy.project))
        self.assertFalse(copy.project.root.exists() or copy.left_behind)

    def test_a_mistake_inside_it_still_ends_it(self):
        with self.assertRaises(ZeroDivisionError), practice.make(REPO) as copy:
            1 / 0
        self.assertFalse(practice.made_here(copy.project) or copy.project.root.exists())

    def test_the_real_project_never_has_the_permission(self):
        with practice.make(REPO):
            self.assertFalse(practice.made_here(REPO))
            self.assertFalse(practice.made_here(Project(ROOT / "fixtures")))

    def test_a_folder_inside_the_repo_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            inside = Path(tmp) / "repo" / "temp"
            inside.mkdir(parents=True)
            with mock.patch.object(practice.tempfile, "mkdtemp", lambda prefix: str(inside)), self.assertRaisesRegex(practice.PracticeError, "inside the project"):
                with practice.make(Project(Path(tmp) / "repo")):
                    self.fail("made inside the repo")
            self.assertFalse(inside.exists())

    def test_a_real_signers_name_stops_it_and_is_not_repeated(self):
        listed = yaml.safe_load(REPO.signers.read_text(encoding="utf-8"))["signers"]
        name = next(iter(listed.values()))["name"]
        scan = practice._scan

        def with_a_name(project):
            scan(project)
            (project.root / "fixtures" / "note.txt").write_text(f"Ask {name.upper()} first", encoding="utf-8")
        with mock.patch.object(practice, "_scan", with_a_name), self.assertRaises(practice.PracticeError) as caught:
            with practice.make(REPO):
                self.fail("opened with a real name in it")
        self.assertIn("fixtures/note.txt", str(caught.exception))
        self.assertNotIn(name.lower(), str(caught.exception).lower())


class Command(unittest.TestCase):
    def test_it_draws_the_page_with_the_banner_and_deletes_the_copy(self):
        seen = []

        def look(_):
            page = Path(next(line for line in out.getvalue().splitlines() if line.strip().endswith("view.html")).strip())
            seen.append((page, page.read_text(encoding="utf-8")))
        with not_a_test_run(), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(practice_copy.main([], wait=look), 0)
        (page, html), = seen
        self.assertIn(practice.BANNER, html)
        self.assertNotIn("Before you share this file", html)
        self.assertIn("Contoso Supply", html)
        self.assertFalse(page.exists())
        self.assertIn("The practice copy is deleted.", out.getvalue())

    def test_a_copy_that_cant_be_made_says_so(self):
        with mock.patch.object(practice, "_files", side_effect=practice.PracticeError("git archive failed")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(practice_copy.main([]), 1)
        self.assertIn("No practice copy: git archive failed", out.getvalue())


if __name__ == "__main__":
    unittest.main()
