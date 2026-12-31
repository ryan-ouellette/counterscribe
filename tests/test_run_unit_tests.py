"""scripts/run_unit_tests.py: two groups side by side, nothing counted as passed that wasn't, and nothing left running. On small made-up tests in a temporary folder."""

from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.support import ROOT

import run_unit_tests as runner

GROUPS = {"a to m": "test_[a-m]*.py", "n to z": "test_[n-z]*.py"}
CASE = "import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        {}\n"
FINE = CASE.format("pass")
# Says every moment that it is still there, in a file beside the tests, and that it could clean up
LONG = CASE.format("""import pathlib, tempfile, time
        kept = tempfile.TemporaryDirectory()
        pathlib.Path("where.txt").write_text(kept.name)
        self.addCleanup(lambda: None)
        for n in range(1200):
            pathlib.Path("beat.txt").write_text(str(n)); time.sleep(0.05)""")


class SideBySide(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "tests").mkdir()
        (self.root / "tests" / "__init__.py").touch()

    def files(self, **texts: str) -> None:
        for name, text in texts.items():
            (self.root / "tests" / f"test_{name}.py").write_text(text, encoding="utf-8")

    def both(self) -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = runner.both(GROUPS, self.root)
        return code, out.getvalue()

    def wait_for(self, name: str) -> str:
        until = time.monotonic() + 30
        while not ((path := self.root / name).exists() and path.read_text()):
            self.assertLess(time.monotonic(), until, f"{name} never came")
            time.sleep(0.05)
        return path.read_text()

    def assert_stopped(self) -> None:
        """No beat for a second, and its temporary folder is gone."""
        last = (self.root / "beat.txt").read_text()
        time.sleep(1)
        self.assertEqual((self.root / "beat.txt").read_text(), last, "it is still running")
        self.assertLess(int(last), 1199, "it ran to its end")
        self.assertFalse(Path((self.root / "where.txt").read_text()).exists(), "it left its temporary files")

    def test_both_pass_and_each_says_its_own_number(self):
        wait = CASE.format("import pathlib, time; pathlib.Path('{0}').touch()\n        for _ in range(600):\n            if pathlib.Path('{1}').exists(): return\n            time.sleep(0.05)\n        self.fail('the other never ran beside it')")
        self.files(apple=wait.format("a", "z"), berry=FINE, zebra=wait.format("z", "a"))
        code, said = self.both()
        self.assertEqual(code, 0, said)
        self.assertRegex(said, r"unit tests a to m: passed, 2 tests, .* \(OK\)")
        self.assertRegex(said, r"unit tests n to z: passed, 1 tests, .* \(OK\)")

    def test_a_failure_is_shown_and_stops_the_other(self):
        self.files(apple=CASE.format("import pathlib, time\n        while not pathlib.Path('beat.txt').exists(): time.sleep(0.05)\n        self.fail('made up to fail')"), zebra=LONG)
        code, said = self.both()
        self.assertEqual(code, 1)
        self.assertIn("AssertionError: made up to fail", said)
        self.assertRegex(said, r"unit tests a to m: FAILED, 1 tests, .* \(FAILED \(failures=1\)\)")
        self.assertIn("unit tests n to z: stopped before the end", said)
        self.assertNotIn("passed", said)
        self.assert_stopped()

    def test_no_tests_a_file_that_can_t_load_and_a_group_that_vanishes_are_failures(self):
        for what, text in {"none": "", "can't load": "import nothing_like_this\n", "vanishes": CASE.format("import os; os._exit(0)")}.items():
            with self.subTest(what):
                self.files(apple=FINE, zebra=text)
                code, said = self.both()
                self.assertEqual(code, 1)
                self.assertIn("unit tests n to z: FAILED", said)

    def test_a_program_that_a_test_starts_isn_t_held_up_by_the_line(self):
        """It gets an empty input, not the pipe that its group is reading."""
        self.files(apple=CASE.format("import subprocess, sys\n        done = subprocess.run([sys.executable, '-c', 'import sys; print(len(sys.stdin.read()))'], capture_output=True, text=True, timeout=20)\n        self.assertEqual(done.stdout.strip(), '0')"), zebra=FINE)
        code, said = self.both()
        self.assertEqual(code, 0, said)

    def test_each_has_its_own_temporary_folder_and_none_stays(self):
        self.files(**{name: CASE.format(f"import pathlib, tempfile; pathlib.Path('{name}.txt').write_text(tempfile.mkdtemp())") for name in ("apple", "zebra")})
        self.assertEqual(self.both()[0], 0)
        a, z = (Path((self.root / f"{name}.txt").read_text()).parent for name in ("apple", "zebra"))
        self.assertNotEqual(a, z)
        self.assertFalse(a.parent.exists())
        self.assertEqual(a.parent, z.parent)

    def started(self) -> subprocess.Popen:
        self.files(apple=LONG, zebra=FINE)
        code = f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); import run_unit_tests as r; from pathlib import Path; sys.exit(r.both({GROUPS!r}, Path({str(self.root)!r})))"
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {}
        whole = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **flags)
        self.addCleanup(whole.stdout.close)
        self.addCleanup(whole.wait)
        self.addCleanup(whole.kill)
        self.wait_for("beat.txt")
        return whole

    def test_when_it_is_killed_its_groups_end_too(self):
        whole = self.started()
        whole.kill()
        whole.wait()
        until = time.monotonic() + 30
        while Path((self.root / "where.txt").read_text()).exists() and time.monotonic() < until:
            time.sleep(0.2)
        self.assert_stopped()
        made = Path((self.root / "where.txt").read_text()).parents[1]            # nobody was left to remove it
        self.assertTrue(made.name.startswith("cs-"), made)
        for folder in (made, self.root):                                         # Windows lets go of them only once the groups have really ended
            moved = folder.with_name(f"{folder.name}-moved")
            while True:
                try:
                    folder.rename(moved)
                    break
                except PermissionError:
                    self.assertLess(time.monotonic(), until, "a group is still running")
                    time.sleep(0.1)
            moved.rename(folder)
        shutil.rmtree(made)

    def test_ctrl_c_stops_both_and_isn_t_a_pass(self):
        self.files(apple=LONG, zebra=LONG.replace("beat.txt", "other.txt").replace("where.txt", "there.txt"))
        real, asked = runner.time.sleep, []
        def pressed(seconds: float) -> None:
            real(seconds)
            if (self.root / "beat.txt").exists() and (self.root / "other.txt").exists() and not asked:
                asked.append(1)
                raise KeyboardInterrupt
        before = runner.signal.getsignal(runner.signal.SIGINT)
        self.addCleanup(runner.signal.signal, runner.signal.SIGINT, before)
        with mock.patch.object(runner.time, "sleep", pressed):
            code, said = self.both()
        self.assertEqual(code, 1)
        self.assertEqual(said.count("stopped before the end"), 2)
        self.assert_stopped()


if __name__ == "__main__":
    unittest.main()
