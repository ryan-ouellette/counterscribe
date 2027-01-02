"""The calls for asking AI (demo screens, commit 4): what the service passes on, what it refuses, and what the audit trail says. The model is a stand-in."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from tests import fake_ai
from tests.fake_ai import Held, Reword, raises
from tests.fake_drafter import StandIn
from tests.support import ROOT
from tests.test_ai_drafts import ALL, KEY
from tests.test_practice import not_a_test_run
from tests.waiting import until
from tests.web_server import serving

from ai_gateway import Unreachable  # noqa: E402

from countersign_core import ai_drafts as ad, audit_trail as at, description_screens as ds, model_drafting as md, practice, practice_model as pm
from countersign_core.project import Project
import asking  # noqa: E402  (scripts/web_app)
from guard import AI, AI_ASK, AI_CHANGE, AI_EARLIER, AI_KEEP, AI_STOP, AI_WHAT, EDIT, POSTS, WRITE  # noqa: E402

IDS = {name: ds.item_id(key) for name, key in KEY.items()}


class Calls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())

    def setUp(self):
        self.project = self.enterContext(practice.make(Project(ROOT))).project
        self.ai = self.enterContext(fake_ai.here(self.project))
        self.enterContext(mock.patch.object(asking, "AGAIN", 0.05))
        self.app = self.enterContext(serving(self.project, practice.BANNER, ai=self.ai))

    def post(self, path: str, **given) -> dict:
        status, found = self.app.post(path, given)
        self.assertEqual(status, 200, found)
        return found

    def state(self) -> dict:
        return self.app.json(AI)

    def ended(self) -> dict:
        return until(lambda: (job := self.state()["job"]) and not job["working"] and job)

    def trail(self) -> list[tuple]:
        path = self.project.root / at.FILE
        return [(x["what"], x.get("why", ""), x.get("count")) for x in map(json.loads, path.read_text(encoding="utf-8").splitlines())] if path.exists() else []

    def item(self, name: str) -> dict:
        return self.app.json(f"/api/descriptions/items/{IDS[name]}")

    def test_from_the_list_to_ten_drafts(self):
        listed = self.app.json("/api/descriptions")
        self.assertEqual((len(listed["ask"]["items"]), listed["ask"]["off"], listed["made_earlier"]), (10, "", []))
        ids = [x["id"] for x in listed["ask"]["items"]]
        what = self.post(AI_WHAT, items=ids)
        self.assertEqual((sum(r["items"] for r in what["requests"]), self.trail()), (10, []))
        found = self.post(AI_ASK, items=ids)
        self.assertEqual(found["result"], "asked")
        job = self.ended()
        self.assertEqual((job["words"], job["saved"], job["left"]), ("Gemini made 10 drafts. Read them before you sign.", 10, []))
        until(lambda: len(self.trail()), 2)
        self.assertEqual(self.trail(), [(at.ASKED, "", 10), (at.ASKED_ENDED, "done", 10)])
        self.assertEqual((self.app.json("/api/descriptions")["ask"]["items"], self.state()["earlier"]), ([], 0))

    def test_an_item_that_is_being_asked_about_waits(self):
        self.ai.responder = held = Held(1)
        self.post(AI_ASK, items=[IDS["amount"]])
        self.assertTrue(held.there.wait(20))
        self.assertEqual(self.post(WRITE, which=IDS["amount"], text="How much money one reported expenditure spent."), {"result": "not saved", "words": asking.ON_IT})
        self.assertEqual(self.post(AI_ASK, items=[IDS["purpose"]]), {"result": "not asked", "words": asking.YOURS})
        self.assertTrue(self.post(AI_STOP)["job"]["stopping"])
        held.go_on.set()
        self.ended()

    def test_earlier_ones_only_when_ai_can_t_be_used(self):
        self.assertEqual((self.state()["earlier"], self.post(AI_EARLIER)), (0, {"count": 0}))
        self.ai.responder = raises(Unreachable("no way"))
        self.post(AI_ASK, items=[IDS["amount"]])
        self.assertEqual(self.ended()["words"], "Gemini can't be reached. Nothing was drafted.")
        self.assertEqual((self.state()["earlier"], self.post(AI_EARLIER), self.state()["earlier"]), (8, {"count": 8}, 0))
        self.assertEqual(len(self.app.json("/api/descriptions")["made_earlier"]), 8)
        self.assertIn((at.LOADED, "", 8), self.trail())

    def test_the_program_that_stops_is_said_and_nothing_is_lost(self):
        self.ai.responder = held = Held(2)
        self.post(AI_ASK, items=list(IDS.values()))
        self.assertTrue(held.there.wait(20))
        until(lambda: self.state()["job"]["saved"])
        self.ai.gone = True
        job = self.ended()
        self.assertEqual((job["how"], job["words"], job["saved"] > 0), (ad.BROKE, "Drafting stopped unexpectedly. What was saved is still here.", True))
        self.assertEqual(self.post(AI_ASK, items=job["left"])["words"], asking.NOT_RUNNING)
        until(lambda: self.trail()[-1][:2], (at.ASKED_ENDED, "broke"))
        held.go_on.set()

    def changed(self, responder=None, wish: str = "Shorter") -> dict:
        self.ai.responder = responder or Reword()
        found = self.post(AI_CHANGE, which=IDS["amount"], was=self.item("amount")["was"], wish=wish)
        self.assertEqual(found["result"], "asked", found)
        return self.ended()

    def test_another_wording_is_kept_or_not_and_once(self):
        pm.made_earlier(self.project)
        old = self.item("amount")["drafted"]["text"]
        answer = self.changed()["answer"]
        self.assertEqual((answer["was"], answer["text"], self.item("amount")["drafted"]["text"]), (old, fake_ai.WORDING, old))
        kept = self.post(AI_KEEP, token=answer["token"], new=True)
        self.assertEqual((kept["result"], kept["item"]["drafted"]["text"], kept["item"]["drafted"]["edited"]), ("saved", fake_ai.WORDING, False))
        self.assertEqual(self.post(AI_KEEP, token=answer["token"], new=True)["words"], asking.GONE["used"])
        answer = self.changed(Reword("The amount that was reported for this one expenditure."))["answer"]
        self.assertEqual((self.post(AI_KEEP, token=answer["token"], new=False)["result"], self.item("amount")["drafted"]["text"], self.state()["job"]), ("rejected", fake_ai.WORDING, None))

    def test_a_wording_that_can_t_be_kept_or_whose_draft_changed(self):
        pm.made_earlier(self.project)
        answer = self.changed(Reword("The <b>dollar amount</b> of this one expenditure by the group."))["answer"]
        self.assertTrue(answer["problems"])
        self.assertTrue(self.post(AI_KEEP, token=answer["token"], new=True)["words"].startswith("This wording can't be kept: "))
        answer = self.changed()["answer"]
        mine = "How much money one reported expenditure spent, in US dollars."
        self.assertEqual(self.post(EDIT, which=IDS["amount"], text=mine, was=self.item("amount")["was"])["result"], "saved")
        self.assertEqual((self.post(AI_KEEP, token=answer["token"], new=True)["result"], self.item("amount")["drafted"]["text"]), ("changed", mine))

    def test_what_they_typed_is_in_no_file_and_no_answer(self):
        pm.made_earlier(self.project)
        self.changed(wish="Shorter, zyxwv")
        found = json.dumps(self.state()).replace(json.dumps(self.state()["job"]["answer"]["sent"]), "")
        self.assertNotIn("zyxwv", found)
        self.assertEqual([p for p in self.project.root.rglob("*") if p.is_file() and b"zyxwv" in p.read_bytes()], [])
        self.assertIn((at.ASKED_CHANGE, "", 1), self.trail())

    def test_held_back_and_too_long(self):
        pm.made_earlier(self.project)
        reword = Reword()
        self.assertTrue(self.changed(reword, "Ask made.up@contoso.example")["words"].startswith("Nothing was sent."))
        until(lambda: self.trail()[-1][0] == at.ASKED_ENDED)
        everywhere = [p for where in (self.project.root, self.ai.log.parent) for p in where.rglob("*") if p.is_file()]
        self.assertIn(self.project.root / at.FILE, everywhere)
        self.assertEqual([p.name for p in everywhere if b"made.up@" in p.read_bytes() and ".git" not in p.parts], [])         # the audit trail included
        was = self.item("amount")["was"]
        for wish, words in ((" ", "Say what should be different."), ("x" * 301, "That is longer than 300 characters.")):
            self.assertEqual(self.post(AI_CHANGE, which=IDS["amount"], was=was, wish=wish), {"result": "not asked", "words": words})
        self.assertEqual(reword.prompts, [])

    def test_written_by_a_person(self):
        found = self.post(WRITE, which=IDS["party_code"], text="The party that the candidate belongs to, as a short code.")
        self.assertEqual((found["result"], found["item"]["write"], found["item"]["change_by_ai"], found["item"]["draft_said"]), ("saved", False, False, "Written by a person"))
        self.assertEqual(self.trail(), [(at.WROTE, "", None)])

    def test_only_these_calls_and_only_ids_of_this_model(self):
        self.assertTrue({WRITE, AI_WHAT, AI_ASK, AI_CHANGE, AI_STOP, AI_KEEP, AI_EARLIER} <= set(POSTS))
        for ids in (["x"], [IDS["amount"], "pbi:fec:column:x"]):
            self.assertEqual(self.app.post(AI_ASK, {"items": ids})[0], 404)
        self.assertEqual(self.app.post(AI_ASK, {"items": ["x"] * 51})[0] // 100, 4)
        sales = self.app.json("/api/descriptions", model=next(m["id"] for m in self.app.json("/api/descriptions")["models"] if m["name"] == "Contoso Sales"), show="needs")
        self.assertIsNone(sales["ask"])
        self.assertNotEqual(self.app.post(AI_ASK, {"items": [sales["items"][0]["id"]]})[0], 200)
        self.assertEqual([a for a in self.ai.asked if a["do"] != "progress"], [])


class TheRealProject(unittest.TestCase):
    def test_it_only_reads(self):
        with not_a_test_run(), serving(Project(ROOT)) as app:
            self.assertTrue(app.json(AI)["off"])
            for path in (WRITE, AI_WHAT, AI_ASK, AI_CHANGE, AI_STOP, AI_KEEP, AI_EARLIER):
                with self.subTest(path):
                    self.assertEqual(app.post(path, {"items": ["x"], "which": "x", "was": "", "text": "x", "wish": "x", "token": "x", "new": True})[0], 403)


if __name__ == "__main__":
    unittest.main()
