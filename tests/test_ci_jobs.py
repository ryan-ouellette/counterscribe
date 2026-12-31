"""CI's work is split over jobs: together they must run every safety check and every unit test, and none may fail unseen (docs/ci.md)."""

from __future__ import annotations

import copy
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from tests.support import ROOT

from countersign_core import ci_rules

SCRIPT = ROOT / "scripts" / "check_ai_safety.py"
RUN = "python scripts/check_ai_safety.py"
TESTS = "python -m unittest discover -s tests -t ."


class Jobs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checks = ci_rules.safety_checks(SCRIPT)
        cls.files = ci_rules.test_files(ci_rules.TESTS_FOLDER)
        cls.workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "checks.yml").read_text(encoding="utf-8"))

    def changed(self, job: str, run: str = "", **more) -> list[str]:
        """What is wrong once the last step of a job is another one."""
        found = copy.deepcopy(self.workflow)
        found["jobs"][job]["steps"][-1].update({**({"run": run} if run else {}), **more})
        return ci_rules.problems(found, self.checks, self.files)

    def test_the_three_jobs_leave_nothing_out(self):
        self.assertEqual(ci_rules.problems(self.workflow, self.checks), [])
        self.assertEqual(list(self.workflow["jobs"]), ["checks", "tests", "safety"])

    def test_the_checks_read_from_the_file_are_the_ones_the_script_lists(self):
        done = subprocess.run([sys.executable, str(SCRIPT), "--list"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=300,
                              env={**os.environ, "PYTHONUTF8": "1"})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([f"{group}: {name}" for name, group in self.checks.items()], [line for line in done.stdout.splitlines()[:-1] if line])

    def test_a_group_that_no_job_runs_is_named(self):
        for group in sorted(set(self.checks.values())):
            others = " ".join(f'--only "{name}"' for name, g in self.checks.items() if g != group and '"' not in name)
            with self.subTest(group):
                self.assertIn(f"no job runs the safety check group {group!r}", self.changed("safety", f"{RUN} {others}"))

    def test_groups_split_over_jobs_count_together_and_one_check_left_out_is_named(self):
        found, small = copy.deepcopy(self.workflow), {"a card is blocked": "leaks", "a door is shut": "web app", "a window is shut": "web app"}
        found["jobs"]["safety"]["steps"][-1]["run"] = f"{RUN} --only card"
        self.assertEqual(ci_rules.problems(found, small, self.files), ["no job runs the safety check group 'web app'"])
        found["jobs"]["checks"]["steps"].append({"run": f"{RUN} --only 'a DOOR'"})
        self.assertEqual(ci_rules.problems(found, small, self.files), ["no job runs 1 of the 2 checks in the group 'web app': a window is shut"])
        found["jobs"]["checks"]["steps"].append({"run": f"{RUN} --only window"})
        self.assertEqual(ci_rules.problems(found, small, self.files), [])

    def test_a_job_that_is_gone_is_missed(self):
        for job, words in (("safety", "no job runs the safety check group"), ("checks", "test_activity_capture.py"), ("tests", "test_openmetadata.py")):
            found = {"jobs": {name: j for name, j in self.workflow["jobs"].items() if name != job}}
            self.assertIn(words, " ".join(ci_rules.problems(found, self.checks, self.files)))

    def test_a_command_that_can_hide_a_failure_doesn_t_count(self):
        for run in (f"{RUN} || true", f"{RUN}; exit 0", f"{RUN} --list", f"{RUN} --only", f"{RUN} --only ' '", f"echo {RUN}", f"# {RUN}", f"set +e\n{RUN}\ntrue"):
            with self.subTest(run):
                self.assertEqual(len(self.changed("safety", run)), len(set(self.checks.values())))
        for part in ("checks", "tests"):
            own = self.workflow["jobs"][part]["steps"][-1]["run"]
            for run in (f"{own} || true", f"{own}; exit 0", f"{own} -k ledger", f"echo {own}", f"{TESTS} -p", "python -m unittest tests.test_ledger"):
                with self.subTest(part, run=run):
                    found = self.changed(part, run)
                    self.assertEqual(len(found), 1)
                    self.assertRegex(found[0], r"^no job runs \d+ test files: ")

    def test_nothing_may_be_skipped_or_fail_unseen(self):
        for key, value in (("if", "github.event_name == 'push'"), ("continue-on-error", True)):
            for job in self.workflow["jobs"]:
                self.assertIn(key, self.changed(job, **{key: value})[0])
                found = copy.deepcopy(self.workflow)
                found["jobs"][job][key] = value
                self.assertIn(f"job {job} has {key!r}", ci_rules.problems(found, self.checks, self.files)[0])

    def test_a_test_file_in_no_job_or_in_two_is_named(self):
        real = self.files
        self.assertEqual(ci_rules.problems(self.workflow, self.checks, {**real, "test_apple.py": True, "test_zebra.py": True}), [])       # by its name, in one
        for name in ("test_2nd_try.py", "test_Big.py", "testing.py", "ledger_test.py"):
            with self.subTest(name):
                self.assertEqual(ci_rules.problems(self.workflow, self.checks, {**real, name: True}), [f"no job runs 1 test file: {name}"])
        self.assertEqual(ci_rules.problems(self.workflow, self.checks, {**real, "web/test_a.py": False}), ["no job runs 1 test file: web/test_a.py"])
        self.assertEqual(self.changed("tests", f'{TESTS} -p "test_[mn]*.py"')[1], "CI runs more than once " + ci_rules._named([f for f in real if f[5] == "m"]))
        self.assertEqual(self.changed("tests", TESTS), ["CI runs more than once " + ci_rules._named([f for f in real if f[5] <= "m"])])
        found = copy.deepcopy(self.workflow)
        found["jobs"]["checks"]["steps"].append(found["jobs"]["checks"]["steps"][-1])                                                 # twice in one job
        self.assertIn("CI runs more than once", ci_rules.problems(found, self.checks, self.files)[0])

    def test_the_full_run_here_has_the_same_two_groups_and_leaves_nothing_out(self):
        script = (ROOT / "run_pipeline.ps1").read_text(encoding="utf-8").replace("\r\n", "\n")
        def ask(text: str = script, files=self.files, **more) -> str:
            return " | ".join(ci_rules.pipeline_problems(text, self.workflow, files, **more))
        self.assertEqual(ask(), "")
        step = next(line for line in script.splitlines() if ci_rules.RUNNER in line)
        for name, text in {"gone": script.replace(step, ""), "a comment": script.replace(step, "# " + step), "twice": script.replace(step, f"{step}\n{step}"), "in a block comment": script.replace(step, f"<#\n{step}\n#>"),
                           "one more": f"{script}\n& $venvPython -m unittest discover -s tests -t .", "a failure hidden": script.replace(step, step.replace(" }", "; exit 0 }")),
                           "with more in it": script.replace(step, step.replace(ci_rules.RUNNER, f"{ci_rules.RUNNER} --some"))}.items():
            with self.subTest(name):
                self.assertIn("in exactly one step", ask(text))
        self.assertIn("may leave the unit tests out: their step is inside try and if", ask(script.replace(step, f"    if (-not $NoDatabase) {{\n{step}\n    }}")))
        self.assertIn("leaves out 1 test file: test_2nd_try.py", ask(files={**self.files, "test_2nd_try.py": True}))
        first, second = ci_rules.GROUPS.items()
        self.assertIn("the full run leaves out", ask(groups=dict([first])))
        self.assertIn("the full run runs more than once", ask(groups=dict([first, ("m to z", "test_[m-z]*.py")])))
        self.assertIn("it must be two", ask(groups=dict([first, ("n to s", "test_[n-s]*.py"), ("t to z", "test_[t-z]*.py")])))
        found = copy.deepcopy(self.workflow)
        found["jobs"]["checks"]["steps"][-1]["run"] = f'{TESTS} -p "test_[a-l]*.py"'
        self.assertIn("and CI's are ['test_[a-l]*.py', 'test_[n-z]*.py']", " ".join(ci_rules.pipeline_problems(script, found, self.files)))
        self.assertIn("nothing was compared", ask(files={}))

    def test_a_file_with_tests_is_found_whatever_its_name_or_folder(self):
        case = "import unittest\nclass A(unittest.TestCase):\n    def test_a(self): pass\n"
        with tempfile.TemporaryDirectory() as made:
            folder = Path(made)
            for name, text in {"test_a.py": case, "a_test.py": case, "support.py": "def test_a(): pass\n", "in/__init__.py": "", "in/test_b.py": case, "out/test_c.py": case}.items():
                (folder / name).parent.mkdir(exist_ok=True)
                (folder / name).write_text(text, encoding="utf-8")
            self.assertEqual(ci_rules.test_files(folder), {"a_test.py": True, "in/test_b.py": True, "out/test_c.py": False, "test_a.py": True})

    def test_nothing_found_is_a_problem(self):
        self.assertIn("nothing was compared", ci_rules.problems(self.workflow, {}, self.files)[0])
        self.assertIn("nothing was compared", ci_rules.problems(self.workflow, self.checks, {})[0])


if __name__ == "__main__":
    unittest.main()
