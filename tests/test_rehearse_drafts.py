"""The owner's one real drafting run (scripts/rehearse_drafts.py), with a stand-in model: what it says, what it saves, and that the demo can use it."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import fake_ai
from tests.fake_ai import raises
from tests.fake_drafter import StandIn
from tests.support import ROOT
from tests.test_practice import not_a_test_run

import rehearse_drafts as rehearse  # noqa: E402  (scripts)
from ai_gateway import RateLimited  # noqa: E402

from countersign_core import ai_drafts, practice, practice_model as pm, runtime
from countersign_core.project import Project


class Rehearsal(unittest.TestCase):
    def setUp(self):
        self.enterContext(not_a_test_run())
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.asked = []

    def run_it(self, *options: str, responder=None) -> tuple[int, str, list[Path]]:
        @contextlib.contextmanager
        def running(project):
            with fake_ai.here(project) as ai:
                ai.responder = responder or StandIn()
                yield ai
                self.asked = [a["do"] for a in ai.asked]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(rehearse.time, "sleep"):
            code = rehearse.main(list(options), running=running, folder=self.folder)
        return code, out.getvalue(), sorted(self.folder.glob("*.json"))

    def test_without_live_it_shows_every_word_and_sends_nothing(self):
        code, said, files = self.run_it()
        self.assertEqual((code, files, self.asked), (0, [], ["progress", "what"]))
        self.assertIn("2 requests for 10 items. Nothing was sent.", said)

    def test_what_it_saves_can_take_the_place_of_the_drafts_of_december(self):
        code, said, (path,) = self.run_it("--live")
        drafts = json.loads(path.read_text(encoding="utf-8"))["drafts"]
        self.assertEqual((code, [d["item"] for d in drafts]), (0, rehearse.ITEMS))
        self.assertIn("10 of 10 drafts are saved", said)
        december = json.loads((ROOT / pm.DRAFTS).read_text(encoding="utf-8"))["drafts"][0]
        self.assertEqual({tuple(d) for d in drafts}, {tuple(december)})
        with practice.make(Project(ROOT)) as copy:
            (copy.project.root / pm.DRAFTS).write_bytes(path.read_bytes())
            self.assertEqual(pm.made_earlier(copy.project), 10)

    def test_the_limit_keeps_what_there_is(self):
        code, said, files = self.run_it("--live", responder=StandIn(limit_at=2))
        self.assertEqual((code, len(files)), (1, 1))
        self.assertIn("Gemini's limit is reached, so this stopped.", said)
        code, said, files = self.run_it("--live", responder=raises(RateLimited("429", [])))
        self.assertEqual((code, len(files)), (1, 1))

    def test_the_real_program_offline_asks_nobody(self):
        with mock.patch.dict("os.environ", {"COUNTERSIGN_OFFLINE": "1"}), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertTrue(runtime.offline())
            self.assertEqual(rehearse.main(["--live"], folder=self.folder), 1)
        self.assertIn(ai_drafts.CANT[ai_drafts.OFF], out.getvalue())


if __name__ == "__main__":
    unittest.main()
