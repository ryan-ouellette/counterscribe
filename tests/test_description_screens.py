"""The Descriptions screens (demo screens, commit 1): what they show, as plain data and over the service's own addresses. Nothing is signed or written here."""

from __future__ import annotations

import json
import re
import unittest
from unittest import mock

import yaml

from tests.fake_ai import with_drafts
from tests.support import ROOT
from tests.test_practice import not_a_test_run
from tests.web_server import serving

from countersign_core import access, audit_trail, description_screens as ds, ledger, ledger_store, model_drafting as md, pbi_items as pi, practice, practice_model as pm, settings_edit, web_identity
from countersign_core.project import Project

PURPOSE, AMOUNT = (next(g for g in pm.GAPS if g[2] == name) for name in ("purpose", "amount"))
NO_DRAFT = next(g for g in pm.GAPS if g[2] == "Candidates Targeted")


def which(gap: tuple[str, str, str]) -> str:
    return ds.item_id(pm.key_of(gap))


def somebody(*groups: str, roles: tuple[str, ...] = ("Business Owner",), signer: str = practice.SIGNER):
    return web_identity.during(web_identity.Person("https://made-up.example", "x", "Made Up", roles, signer, given=groups))


class PracticeCopy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.project = cls.enterClassContext(with_drafts(Project(ROOT))).project

    def setUp(self):
        log = self.project.draft_log
        self.addCleanup(log.write_bytes, log.read_bytes())

    def state(self) -> ds.State:
        return ds.load(self.project)

    def item(self, gap: tuple[str, str, str]) -> dict:
        return ds.item(self.state(), which(gap))


class WhatTheListShows(PracticeCopy):
    def test_it_opens_with_the_ten_that_need_a_description(self):
        found = ds.listing(self.state())
        model = next(m for m in found["models"] if m["id"] == found["model"])
        self.assertEqual((model["name"], found["total"]), ("FEC Practice", 10))
        self.assertEqual({c["group"]: c["items"] for c in model["counts"]}, {"needs": 10, "unsigned": 37, "signed": 0})
        self.assertEqual({i["id"] for i in found["items"]}, {which(g) for g in pm.GAPS})
        drafts = [i["draft"] for i in found["items"]]
        self.assertEqual({d: drafts.count(d) for d in set(drafts)}, {"ready": 4, "guess": 4, "none": 2})

    def test_every_count_is_the_number_of_rows_behind_it(self):
        state = self.state()
        for m in ds.listing(state)["models"]:
            with self.subTest(m["name"]):
                self.assertEqual(sum(c["items"] for c in m["counts"]), m["total"])
                self.assertEqual(ds.listing(state, m["id"], ds.ALL)["total"], m["total"])
                for c in m["counts"]:
                    self.assertEqual(ds.listing(state, m["id"], c["group"])["total"], c["items"])

    def test_the_filters(self):
        state = self.state()
        fec = ds.model_id(pm.KEY)
        self.assertEqual([i["name"] for i in ds.listing(state, fec, kind="measure")["items"]], ["Total Independent Expenditures", "Candidates Targeted", "Share of Spending Opposing"])
        self.assertEqual(ds.listing(state, fec, ds.DRAFTED)["total"], 8)
        self.assertEqual({i["name"] for i in ds.listing(state, fec, text="best GUESS")["items"]}, {"party_code", "purpose", "payee_name", "transaction_id"})
        self.assertEqual(ds.listing(state, fec, text="nothing is called this")["total"], 0)
        first = ds.listing(state, fec, ds.ALL, most=20)
        self.assertEqual((len(first["items"]), first["next"], first["total"]), (20, 20, 47))
        for wrong in ({"model": "0" * 12}, {"show": "everything"}, {"kind": "role"}):
            with self.subTest(wrong), self.assertRaises(ds.Gone):
                ds.listing(state, **wrong)

    def test_a_person_s_name_in_a_model_is_never_shown(self):
        state = self.state()
        hidden = [k for k, (r, t) in state.models.items.items() if pi.person_inside(r.context, t)]
        sales = ds.listing(state, ds.model_id("contoso-sales"), ds.ALL)["items"]
        self.assertEqual(sum(i["name"] == ds.NOT_SHOWN for i in sales), len([k for k in hidden if ":contoso-sales:" in k]))
        self.assertTrue(all(i["id"] == "" for i in sales if i["name"] == ds.NOT_SHOWN))
        for key in hidden:
            with self.assertRaises(ds.Gone):
                ds.item(state, ds.item_id(key))


class WhatAnItemShows(PracticeCopy):
    def test_a_draft_beside_what_it_is_based_on(self):
        d = self.item(AMOUNT)["drafted"]
        self.assertEqual((d["how"], d["guess"], d["by"]), ("ready", False, "Gemini"))
        self.assertEqual({(s["kind"], s["text"]) for s in d["sources"] if s["kind"] == "dbt"}, {("dbt", "Dollar amount of this expenditure.")})
        self.assertTrue(all(c["ok"] for c in d["checks"]))
        self.assertIn(ds.SAME_SOURCES, [c["words"] for c in d["checks"]])
        self.assertEqual(d["sent"][0], "Its name and its table")
        self.assertIn("6 descriptions in dbt", d["sent"])
        self.assertEqual(d["never_sent"], ds.NEVER_SENT)

    def test_a_best_guess_says_so(self):
        d = self.item(PURPOSE)["drafted"]
        self.assertEqual((d["how"], d["guess"], d["sources"], d["nothing_cited"]), ("guess", True, [], ds.CITED_NOTHING))
        self.assertNotIn(ds.SAME_SOURCES, [c["words"] for c in d["checks"]])      # there are none, so nothing was checked

    def test_a_draft_from_december_says_when_by_which_ai_and_for_which_model(self):
        for gap in pm.GAPS:
            d = self.item(gap)["drafted"]
            if d is None:
                continue
            with self.subTest(gap):
                self.assertRegex(d["earlier"], r"^FEC$")
                self.assertRegex(d["when"], r"^2026-12-(15|22)T\d\d:\d\d:\d\d\+00:00$")
                self.assertTrue(d["ai"].startswith("gemini"))
                self.assertIn("isn't known", d["not_known"])                      # only what was offered is in the log

    def test_an_item_without_a_draft_and_the_way_through_the_ten(self):
        self.assertIsNone(self.item(NO_DRAFT)["drafted"])
        state, seen, at = self.state(), [], which(pm.GAPS[0])
        for _ in pm.GAPS:
            seen.append(at)
            at = ds.item(state, at)["next"]
        self.assertEqual((set(seen), at), ({which(g) for g in pm.GAPS}, seen[0]))
        self.assertRegex(ds.item(state, at)["place"], r"^\d+ of 10 items to describe$")

    def test_a_source_that_changed_since(self):
        dbt = self.project.manifest
        before = dbt.read_bytes()
        self.addCleanup(dbt.write_bytes, before)
        dbt.write_bytes(before.replace(b"Dollar amount of this expenditure.", b"Something else, and long enough to be one."))
        d = self.item(AMOUNT)["drafted"]
        self.assertEqual(d["how"], "work")
        self.assertTrue(any("changed since it was drafted" in c["words"] for c in d["checks"] if not c["ok"]))
        self.assertFalse([c for c in d["checks"] if c["ok"]])                     # nothing passed is claimed beside it

    def test_an_edited_draft_shows_the_ai_s_own_words_too(self):
        path = md.draft_path(self.project, pm.KEY, pm.key_of(PURPOSE))
        before = path.read_bytes()
        self.addCleanup(path.write_bytes, before)
        saved = yaml.safe_load(before)
        text = "What the committee paid for, in the words of the filer."
        path.write_text(yaml.safe_dump({**saved, "description": text}, sort_keys=False, allow_unicode=True), encoding="utf-8")
        d = self.item(PURPOSE)["drafted"]
        self.assertEqual((d["text"], d["edited"], d["first"]), (text, True, md._one_line(saved["description"])))

    def test_a_rejected_draft(self):
        key = pm.key_of(PURPOSE)
        path = md.draft_path(self.project, pm.KEY, key)
        before = path.read_bytes()
        self.addCleanup(path.write_bytes, before)
        path.unlink()
        with self.project.draft_log.open("a", encoding="utf-8") as log:
            log.write(json.dumps({"event": "rejected", "item": key, "at": "2027-01-02T10:00:00+00:00", "reason": "Too vague to be of use"}) + "\n")
        found = self.item(PURPOSE)
        self.assertEqual((found["draft"], found["drafted"], found["rejected"]), ("rejected", None, {"when": "2027-01-02T10:00:00+00:00", "reason": "Too vague to be of use"}))

    def test_no_formula_is_shown(self):
        said = json.dumps([ds.item(self.state(), which(g)) for g in pm.GAPS])
        for word in ("SUM(", "DIVIDE", "DISTINCTCOUNT", "CALCULATE"):
            self.assertNotIn(word, said)


class WhoSeesWhat(PracticeCopy):
    """A hidden model is nowhere: not in the list, not in a count, and its items answer like ones that don't exist."""

    def setUp(self):
        super().setUp()
        settings_edit.set_value(self.project.settings, "access.models", practice.ACCESS)

    def test_the_owner_sees_it_and_the_analyst_doesn_t(self):
        with somebody("cs-owners"):
            self.assertIn("FEC Practice", [m["name"] for m in ds.listing(self.state())["models"]])
            self.assertEqual(self.item(AMOUNT)["name"], "amount")
        with somebody("cs-stores", roles=("Business Analyst",)):
            found = ds.listing(self.state())
            self.assertEqual([m["name"] for m in found["models"]], ["Contoso Stores"])
            self.assertEqual(found["only_yours"], access.ONLY_YOURS)
            for hidden in ("FEC", "Contoso Sales", "Supply", "amount"):
                self.assertNotIn(hidden, json.dumps(found))
            said = []
            for asked in (lambda: self.item(AMOUNT), lambda: ds.item(self.state(), "0" * 12)):
                with self.assertRaises(ds.Gone) as no:
                    asked()
                said.append(str(no.exception))
            self.assertEqual(said, [ds.NO_ITEM] * 2)
            with self.assertRaises(ds.Gone):
                ds.listing(self.state(), ds.model_id(pm.KEY))

    def test_somebody_without_a_model(self):
        with somebody("cs-admins", roles=("Admin",), signer=""):
            found = ds.listing(self.state())
        self.assertEqual((found["models"], found["items"], found["total"], found["gone"], found["no_models"]), ([], [], 0, 0, access.NO_MODELS))

    def test_a_signed_item_that_is_gone_is_counted_only_for_who_sees_everything(self):
        """Its name would be one of a model that somebody may not see."""
        gone = {"pbi:made-up:table:Gone": pi.PbiStatus("pbi:made-up:table:Gone", pi.NOT_CHECKED, entry={"action": "sign"})}
        real = pi.statuses
        with mock.patch.object(pi, "statuses", side_effect=lambda *a: {**real(*a), **gone}):
            self.assertEqual(ds.listing(self.state())["gone"], 1)
            with somebody("cs-owners"):
                self.assertEqual(ds.listing(self.state())["gone"], 0)

    def test_every_id_is_of_everything(self):
        with somebody("cs-stores"):
            ids = ds.every_id(self.project)
        self.assertLessEqual({which(g) for g in pm.GAPS} | {ds.model_id(pm.KEY)}, ids)


class OverTheService(PracticeCopy):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.app = cls.enterClassContext(serving(cls.project, practice.BANNER, pages={"index.html": b""}))

    def test_the_two_addresses(self):
        found = self.app.json("/api/descriptions")
        self.assertEqual(found["total"], 10)
        item = self.app.json(f"/api/descriptions/items/{which(AMOUNT)}")
        self.assertEqual(item["name"], "amount")
        self.assertEqual([self.app.json("/api/descriptions", model=found["model"], show="all", kind="measure")["total"]], [6])

    def test_what_isn_t_there(self):
        for path in (f"/api/descriptions/items/{'0' * 12}", "/api/descriptions/items/purpose"):
            status, _, body = self.app.ask(path)
            self.assertEqual((status, json.loads(body)), (404, {"problem": ds.NO_ITEM}))
        self.assertEqual(self.app.ask("/api/descriptions", show="x" * 41)[0], 400)
        self.assertEqual(self.app.ask("/api/descriptions", start=-1)[0], 400)

    def test_an_id_never_holds_a_name(self):
        for i in self.app.json("/api/descriptions")["items"]:
            self.assertTrue(re.fullmatch(r"[0-9a-f]{12}", i["id"]))

    def test_settings_that_cant_be_read(self):
        before = self.project.settings.read_bytes()
        self.addCleanup(self.project.settings.write_bytes, before)
        self.project.settings.write_text("model_source: [", encoding="utf-8")
        status, _, body = self.app.ask("/api/descriptions")
        self.assertEqual(status, 503)
        self.assertNotIn("FEC", body.decode())

    def test_looking_for_a_hidden_one_is_counted_and_a_made_up_one_isn_t(self):
        session, counted = self.app.session, []
        session.sign_in = mock.Mock(trail=mock.Mock(count=lambda *a: counted.append(a)))
        self.addCleanup(setattr, session, "sign_in", None)
        with somebody("cs-stores"):
            session.looked_for([which(AMOUNT)])
            session.looked_for(["0" * 12])
        self.assertEqual(counted, [(audit_trail.NOT_SEEN, practice.SIGNER)])


class TheRealProject(unittest.TestCase):
    """Only read. Nothing of it is changed, and what is signed shows as that."""

    @classmethod
    def setUpClass(cls):
        cls.project = Project(ROOT)
        cls.ledger = cls.project.root / "governance/signoffs.jsonl"
        cls.before = cls.ledger.read_bytes()
        cls.app = cls.enterClassContext(serving(cls.project, pages={"index.html": b""}))

    def tearDown(self):
        self.assertEqual(self.ledger.read_bytes(), self.before)

    def fec(self, show: str) -> dict:
        return self.app.json("/api/descriptions", show=show, model=ds.model_id("fec"))

    def test_all_of_fec_is_signed_and_in_the_model(self):
        found = self.fec("signed")
        self.assertEqual(found["total"], next(m for m in found["models"] if m["id"] == found["model"])["total"])
        self.assertGreaterEqual(found["total"], 47)
        item = self.app.json(f"/api/descriptions/items/{found['items'][0]['id']}")
        self.assertEqual((item["group"], item["drafted"]), ("signed", None))
        self.assertEqual(item["signed"]["text"], item["now"])

    def test_nothing_can_be_done_and_it_says_why(self):
        item = self.app.json(f"/api/descriptions/items/{self.fec('signed')['items'][0]['id']}")
        self.assertIn("only read", item["off"])
        self.assertTrue(item["cant"])

    def test_who_signed_is_never_said(self):
        said = json.dumps([self.fec("all"), *(self.app.json(f"/api/descriptions/items/{i['id']}") for i in self.fec("signed")["items"][:3])])
        for entry in ledger.entries(ledger_store.ledger_store(self.project))[-3:]:
            self.assertNotIn(entry["signer"], said)
        self.assertNotIn("@", said)


if __name__ == "__main__":
    unittest.main()
