"""CI's work is split over jobs: together they must run every safety check and every unit test, and none may fail unseen (docs/ci.md)."""

from __future__ import annotations

import copy
import os
import subprocess
import sys
import unittest

import yaml

from tests.support import ROOT

from countersign_core import ci_rules

SCRIPT = ROOT / "scripts" / "check_ai_safety.py"
RUN = "python scripts/check_ai_safety.py"


class Jobs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checks = ci_rules.safety_checks(SCRIPT)
        cls.workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "checks.yml").read_text(encoding="utf-8"))

    def changed(self, job: str, run: str = "", **more) -> list[str]:
        """What is wrong once the last step of a job is another one."""
        found = copy.deepcopy(self.workflow)
        found["jobs"][job]["steps"][-1].update({**({"run": run} if run else {}), **more})
        return ci_rules.problems(found, self.checks)

    def test_the_two_jobs_leave_nothing_out(self):
        self.assertEqual(ci_rules.problems(self.workflow, self.checks), [])
        self.assertEqual(list(self.workflow["jobs"]), ["checks", "safety"])

    def test_the_checks_read_from_the_file_are_the_ones_the_script_lists(self):
        done = subprocess.run([sys.executable, str(SCRIPT), "--list"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=300,
                              env={**os.environ, "PYTHONUTF8": "1"})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([f"{group}: {name}" for name, group in self.checks.items()], [line for line in done.stdout.splitlines()[:-1] if line])

    def test_a_group_that_neither_job_runs_is_named(self):
        for group in sorted(set(self.checks.values())):
            others = " ".join(f'--only "{name}"' for name, g in self.checks.items() if g != group and '"' not in name)
            with self.subTest(group):
                self.assertIn(f"no job runs the safety check group {group!r}", self.changed("safety", f"{RUN} {others}"))

    def test_groups_split_over_both_jobs_count_together_and_one_check_left_out_is_named(self):
        found, small = copy.deepcopy(self.workflow), {"a card is blocked": "leaks", "a door is shut": "web app", "a window is shut": "web app"}
        found["jobs"]["safety"]["steps"][-1]["run"] = f"{RUN} --only card"
        self.assertEqual(ci_rules.problems(found, small), ["no job runs the safety check group 'web app'"])
        found["jobs"]["checks"]["steps"].append({"run": f"{RUN} --only 'a DOOR'"})
        self.assertEqual(ci_rules.problems(found, small), ["no job runs 1 of the 2 checks in the group 'web app': a window is shut"])
        found["jobs"]["checks"]["steps"].append({"run": f"{RUN} --only window"})
        self.assertEqual(ci_rules.problems(found, small), [])

    def test_a_job_that_is_gone_is_missed(self):
        for job, words in (("safety", "no job runs the safety check group"), ("checks", "no job runs every unit test")):
            found = {"jobs": {name: j for name, j in self.workflow["jobs"].items() if name != job}}
            self.assertIn(words, " ".join(ci_rules.problems(found, self.checks)))

    def test_a_command_that_can_hide_a_failure_doesn_t_count(self):
        for run in (f"{RUN} || true", f"{RUN}; exit 0", f"{RUN} --list", f"{RUN} --only", f"{RUN} --only ' '", f"echo {RUN}", f"# {RUN}", f"set +e\n{RUN}\ntrue"):
            with self.subTest(run):
                self.assertEqual(len(self.changed("safety", run)), len(set(self.checks.values())))
        for run in ("python -m unittest discover -s tests -t . || true", "python -m unittest tests.test_ledger", "python -m unittest discover -s tests -t . -k ledger"):
            with self.subTest(run):
                self.assertIn("no job runs every unit test", self.changed("checks", run)[0])

    def test_nothing_may_be_skipped_or_fail_unseen(self):
        for key, value in (("if", "github.event_name == 'push'"), ("continue-on-error", True)):
            for job in self.workflow["jobs"]:
                self.assertIn(key, self.changed(job, **{key: value})[0])
                found = copy.deepcopy(self.workflow)
                found["jobs"][job][key] = value
                self.assertIn(f"job {job} has {key!r}", ci_rules.problems(found, self.checks)[0])

    def test_no_check_found_is_a_problem(self):
        self.assertIn("nothing was compared", ci_rules.problems(self.workflow, {})[0])


if __name__ == "__main__":
    unittest.main()
