"""Changing, rejecting and signing descriptions from a screen (demo screens, commit 2): who may, what is refused, and that the real project only reads. The people and the
sign-in service are made up, and every signature is in a throwaway practice copy. What one proof holds for is in tests/test_batch_proof.py."""

from __future__ import annotations

import contextlib
import unittest

from tests.fake_ai import with_drafts
from tests.support import ROOT
from tests.test_batch_proof import GAP, GUESSES, READY, Signing
from tests.test_practice import not_a_test_run
from tests.web_server import serving

from countersign_core import (audit_trail, description_review as dr, description_screens as ds, model_drafting as md, practice, practice_model as pm, settings_edit)
from countersign_core.lineage_screens import Gone
from countersign_core.project import Project
from guard import POSTS  # noqa: E402

WORDS = "How much money one reported expenditure spent, in US dollars."
MODEL = ds.model_id(pm.KEY)
TEXTS = tuple(p for p in POSTS if p.startswith("/api/descriptions/"))


def draft_file(project: Project, name: str):
    return md.draft_path(project, pm.KEY, pm.key_of(next(g for g in pm.GAPS if g[2] == name)))


class Changing(Signing):
    """In the core."""

    def setUp(self):
        super().setUp()
        log = self.project.draft_log
        self.addCleanup(log.write_bytes, log.read_bytes())

    def read(self, name: str = "amount", who: str = "owner") -> tuple[dict, dr.Can]:
        with self.person(who):
            state = ds.load(self.project)
            return ds.item(state, GAP[name]), dr.can(state, GAP[name])

    def edits(self, text: str, name: str = "amount", who: str = "owner", was: str | None = None) -> None:
        mark = self.read(name)[1].mark if was is None else was
        with self.person(who):
            dr.edit(self.project, GAP[name], text, mark)

    def rejects(self, reason: str, name: str = "amount", who: str = "owner", was: str | None = None) -> None:
        mark = self.read(name)[1].mark if was is None else was
        with self.person(who):
            dr.reject(self.project, GAP[name], reason, mark)

    @contextlib.contextmanager
    def no_draft_changes(self):
        before = {p: p.read_bytes() for p in self.drafts}
        yield
        self.assertEqual({p: p.read_bytes() for p in self.drafts}, before)

    def test_own_words_are_kept_beside_the_first_draft(self):
        first = self.read()[0]["drafted"]
        self.edits(WORDS)
        now = self.read()[0]["drafted"]
        self.assertEqual((now["text"], now["edited"], now["first"], now["guess"]), (WORDS, True, first["text"], False))
        self.assertEqual(now["sources"], first["sources"])
        line = self.one("amount").items[0]
        self.assertEqual((line.after, line.edited), (WORDS, True))

    def test_a_best_guess_stays_one_after_a_change(self):
        """Somebody's own words cite nothing either, so it still has to be ticked."""
        self.edits("What the money was spent on, as the spender wrote it.", "purpose")
        self.assertTrue(self.read("purpose")[0]["drafted"]["guess"])
        self.assertTrue(self.check(["purpose"], together=False, fine=False).problems)

    def test_words_that_are_refused(self):
        with self.no_draft_changes():
            for text, said in (("", "Write a description"), ("   \n ", "Write a description"), ("x" * 1001, "longer than"), ("Ask made.up@contoso.example about it.", "name a person"),
                               ("It is in C:\\Users\\madeup\\file.xlsx", "name a person"), ("An amount\u202e backwards.", "can't be seen")):
                with self.subTest(text[:20]), self.assertRaisesRegex(dr.DraftError, said):
                    self.edits(text)

    def test_words_that_fail_a_check_are_kept_and_can_t_be_signed(self):
        self.edits("TBD")
        item, can = self.read()
        self.assertEqual((item["drafted"]["text"], item["draft"]), ("TBD", ds.WORK))
        self.assertIn("can't be signed yet", can.sign)
        self.assertTrue(self.check(["amount"], together=False, fine=False).problems)

    def test_two_people_on_one_draft(self):
        """The second one read the first wording: nothing of theirs is written over what the first one saved."""
        mark = self.read()[1].mark
        self.edits(WORDS, was=mark)
        for how in (lambda: self.edits("Something else that is long enough to be a description.", was=mark), lambda: self.rejects("It isn't right", was=mark)):
            with self.no_draft_changes_since_now(), self.assertRaises(dr.DraftChanged):
                how()
        with self.person():
            found = dr.check(self.project, [GAP["amount"]], together=False, was=[(GAP["amount"], mark)])
        self.assertEqual(found.problems, [(GAP["amount"], dr.NEW_DRAFT)])

    def no_draft_changes_since_now(self):
        return self.no_draft_changes()

    def test_rejecting_keeps_why_and_never_a_name(self):
        for reason, said in (("", "Say why"), ("Ask made.up@contoso.example", "name a person")):
            with self.subTest(reason), self.no_draft_changes(), self.assertRaisesRegex(dr.DraftError, said):
                self.rejects(reason)
        self.rejects("It leaves out that amounts can be corrected later")
        item = self.read()[0]
        self.assertEqual((item["draft"], item["drafted"], item["rejected"]["reason"]), (ds.REJECTED, None, "It leaves out that amounts can be corrected later"))
        line = self.project.draft_log.read_text(encoding="utf-8").splitlines()[-1]
        self.assertIn(practice.SIGNER, line)
        self.assertNotIn("Contoso Owner", line)
        self.assertNotIn("example", line)
        with self.person():
            self.assertIn("rejected", {x.name: x.why for x in dr.candidates(self.project, MODEL).left_out}["amount"])

    def test_who_may_and_who_may_not(self):
        """A Viewer changes nothing. Somebody else who signs may change a draft, and only the model's owner signs it."""
        self.assertEqual((self.read()[1].change, self.read()[1].sign), ("", ""))
        item, can = self.read(who="analyst")
        self.assertEqual(can.change, "")
        self.assertIn(dr.OWNER_SIGNS, can.sign)
        found = self.check(["amount"], who="analyst", together=False, fine=False)
        self.assertTrue(found.problems)
        self.refuses(found, None, "analyst")
        from countersign_core import web_identity
        with web_identity.during(web_identity.Person(self.there.issuer, "x", "Made Up", ("Viewer",), "", given=("cs-viewers",))):
            state = ds.load(self.project)
            self.assertEqual(dr.can(state, GAP["amount"]).change, dr.NO_ROLE)
            self.assertEqual(dr.can(state, GAP["amount"]).mark, "")
            with self.no_draft_changes():
                for how in (dr.edit, dr.reject):
                    self.assertRaises(dr.DraftError, how, self.project, GAP["amount"], WORDS, "")

    def test_another_model_or_one_they_can_t_see(self):
        state = ds.load(self.project)
        other = next(ds.item_id(k) for k, (run, _) in state.models.items.items() if run.key != pm.KEY)
        with self.person(), self.no_draft_changes():
            for how in (lambda: dr.edit(self.project, other, WORDS, ""), lambda: dr.reject(self.project, other, "no", ""), lambda: dr.check(self.project, [other], together=True)):
                self.assertRaises(dr.NotHere, how)
            self.assertEqual(dr.can(ds.load(self.project), other).change, dr.OTHER_MODEL)
        settings_edit.set_value(self.project.settings, "access.models", [{"match": "*Contoso*", "see": ["cs-owners"], "sign": ["cs-owners"]}])
        said = []
        with self.person():
            for which in (GAP["amount"], "0" * 12):        # the same answer for what is hidden and what isn't there
                with self.assertRaises(dr.NotSeen) as no:
                    dr.check(self.project, [which], together=True)
                said.append(str(no.exception))
            self.assertRaises(Gone, dr.candidates, self.project, MODEL)
        self.assertEqual(said[0], said[1])

    def test_what_could_be_signed_together(self):
        with self.person():
            found = dr.candidates(self.project, MODEL)
        self.assertEqual(({x.name for x in found.ready}, {x.name for x in found.look}), (set(READY), set(GUESSES)))
        self.assertTrue(all(x.guess for x in found.look) and not any(x.guess for x in found.ready))
        self.assertEqual({x.name: x.why for x in found.left_out}, dict.fromkeys(("Total Independent Expenditures", "Candidates Targeted"), "it has no draft"))
        self.assertEqual((found.cant, found.name), ("", pm.NAME))
        with self.person("analyst"):
            self.assertTrue(dr.candidates(self.project, MODEL).cant)


class Calls(Signing):
    """Through the service, where people sign in."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.app = cls.enterClassContext(serving(cls.project, practice.BANNER, None, lambda home: cls.there.sign_in(cls.copy, home, say=lambda _: None)))

    def setUp(self):
        super().setUp()
        log = self.project.draft_log
        self.addCleanup(log.write_bytes, log.read_bytes())
        self.app.session._forget()

    def sign_in(self, who: str = "owner") -> dict:
        sign_in = self.app.session.sign_in
        address, trip = sign_in.start("#/", "")
        return {"Cookie": f"{self.app.session.cookies.session}={sign_in.come_back(self.there.visit(address, who), trip).sid}"}

    def get(self, path: str, me: dict) -> dict:
        import json
        status, _, body = self.app.ask(path, headers=me)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def item(self, name: str, me: dict) -> dict:
        return self.get(f"/api/descriptions/items/{GAP[name]}", me)

    def review(self, names, me, ticked=(), together=True, marks=None) -> dict:
        was = [(marks or {}).get(n) or self.item(n, me)["was"] for n in names]
        status, found = self.app.post("/api/descriptions/reviews", {"items": [GAP[n] for n in names], "was": was, "ticked": [GAP[n] for n in ticked], "together": together}, me)
        self.assertEqual(status, 200, found)
        return found

    def prove(self, token: str, me: dict, who: str = "owner") -> tuple[dict, str]:
        sign_in = self.app.session.sign_in
        status, headers, body = self.app.ask("/api/descriptions/prove", "POST", {"Origin": self.app.url, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json", **me},
                                             body=__import__("json").dumps({"token": token, "checked": True}))
        found = __import__("json").loads(body)
        self.assertEqual((status, found.get("result")), (200, "prove"), found)
        trip = headers["set-cookie"].split(";")[0].split("=", 1)[1]
        return found, sign_in.come_back(self.there.visit(found["to"], who), trip).to

    def send(self, token: str, me: dict) -> dict:
        return self.app.post("/api/descriptions/sign", {"token": token, "checked": True}, me)[1]

    def trail(self, what: str) -> int:
        self.app.session.sign_in.trail.flush() if hasattr(self.app.session.sign_in.trail, "flush") else None
        return sum(f'"{what}"' in x for x in audit_trail._lines(self.project))

    def test_from_eight_drafts_to_eight_entries_with_one_sign_in(self):
        me = self.sign_in()
        found = self.get(f"/api/descriptions/together?model={MODEL}", me)
        names = [x["name"] for x in found["ready"] + found["look"]]
        self.assertEqual(len(names), 8)
        confirm = self.review(names, me, GUESSES)["confirm"]
        self.assertEqual([x["name"] for x in confirm["items"]], names)
        self.assertEqual(self.send(confirm["token"], me), {"result": "not proved"})
        told, back = self.prove(confirm["token"], me)
        self.assertEqual(back, f"#/back/{told['which']}/together/{MODEL}")
        self.assertEqual(self.everything()[0], [])                         # coming back signs nothing
        waits = self.get(f"/api/descriptions/waiting?which={told['which']}", me)
        self.assertEqual((waits["state"], waits["kept"]["items"]), ("proved", [GAP[n] for n in names]))
        self.assertEqual(self.app.ask(f"/api/lineage/waiting?which={told['which']}", headers=me)[0], 404)       # the lineage page knows nothing of it
        self.assertEqual(self.send(waits["confirm"]["token"], me), {"result": "signed", "count": 8})
        self.assertEqual(len(self.everything()[0]), 8)
        self.assertEqual(self.send(confirm["token"], me)["result"], "not proved")
        self.assertEqual(self.app.post("/api/descriptions/reviews/look", {"token": confirm["token"]}, me)[1], {"result": "signed"})
        self.assertEqual(self.verify()[0], 0)
        self.assertEqual(self.item("amount", me)["group"], ds.WAITING)

    def test_a_best_guess_needs_its_own_tick(self):
        me = self.sign_in()
        found = self.review(["amount", "purpose"], me)
        self.assertIsNone(found["confirm"])
        self.assertEqual([p["item"] for p in found["problems"]], [GAP["purpose"]])
        self.assertIn("ick", found["problems"][0]["words"])

    def test_one_changed_while_they_were_on_the_sign_in_page(self):
        me, other = self.sign_in(), self.sign_in("analyst")
        confirm = self.review(READY, me)["confirm"]
        told, _ = self.prove(confirm["token"], me)
        status, saved = self.app.post("/api/descriptions/edit", {"which": GAP["amount"], "text": WORDS, "was": self.item("amount", other)["was"]}, other)
        self.assertEqual((status, saved["result"]), (200, "saved"))
        with self.nothing_changes():
            found = self.send(confirm["token"], me)
        self.assertEqual(found["result"], "changed")
        told = found["review"]["changed"]
        (one,) = told["items"]
        before = next(x["after"] for x in confirm["items"] if x["name"] == "amount")
        self.assertEqual((one["id"], one["name"], one["where"], one["old"]), (GAP["amount"], "amount", "column in Independent Expenditures", before))
        self.assertEqual((one["start"], one["end"], told["last"]), ("The draft for ", " changed since you opened this list.", "Read it again, then sign."))
        again = found["review"]["confirm"]                                 # the same list, with the new words, and a proof of its own to come
        self.assertIn(WORDS, [x["after"] for x in again["items"]])
        self.assertEqual(self.send(again["token"], me), {"result": "not proved"})

    def test_a_page_with_the_old_draft(self):
        me = self.sign_in()
        old = self.item("amount", me)["was"]
        self.assertEqual(self.app.post("/api/descriptions/edit", {"which": GAP["amount"], "text": WORDS, "was": old}, me)[1]["result"], "saved")
        status, found = self.app.post("/api/descriptions/reject", {"which": GAP["amount"], "reason": "Not right", "was": old}, me)
        self.assertEqual((status, found["result"], found["words"], found["item"]["drafted"]["text"]), (200, "changed", dr.NEW_DRAFT, WORDS))
        found = self.review(["amount"], me, together=False, marks={"amount": old})
        self.assertEqual(([x["name"] for x in found["changed"]["items"]], found["problems"], found["confirm"]), (["amount"], [], None))

    def test_words_that_aren_t_saved_say_why(self):
        me = self.sign_in()
        status, found = self.app.post("/api/descriptions/edit", {"which": GAP["amount"], "text": "Ask made.up@contoso.example", "was": self.item("amount", me)["was"]}, me)
        self.assertEqual((status, found["result"]), (200, "not saved"))
        self.assertNotIn("made.up", str(found))

    def test_the_trail_has_what_was_done_and_never_the_words(self):
        me = self.sign_in()
        self.app.post("/api/descriptions/edit", {"which": GAP["amount"], "text": WORDS, "was": self.item("amount", me)["was"]}, me)
        self.app.post("/api/descriptions/reject", {"which": GAP["purpose"], "reason": "Not right at all", "was": self.item("purpose", me)["was"]}, me)
        self.app.session.sign_in.trail.close()
        said = "\n".join(audit_trail._lines(self.project))
        for what in (audit_trail.REWORDED, audit_trail.PUT_ASIDE):
            self.assertIn(f'"{what}"', said)
        for words in (WORDS, "Not right", "amount", "purpose"):
            self.assertNotIn(words, said)

    def test_somebody_else_s_check_and_what_waits_for_them(self):
        me, other = self.sign_in(), self.sign_in("analyst")
        token = self.review(READY, me)["confirm"]["token"]
        told, _ = self.prove(token, me)
        self.assertEqual(self.app.ask(f"/api/descriptions/waiting?which={told['which']}", headers=other)[0], 404)
        with self.nothing_changes():
            self.assertEqual(self.send(token, other), {"result": "not proved"})
            self.assertEqual(self.app.post("/api/descriptions/reviews/look", {"token": token}, other)[1], {"result": "unknown"})
        self.assertEqual(self.send(token, me)["result"], "signed")

    def test_access_taken_away_on_the_way(self):
        me = self.sign_in()
        token = self.review(READY, me)["confirm"]["token"]
        told, _ = self.prove(token, me)
        settings_edit.set_value(self.project.settings, "access.models", [{"match": "*Contoso*", "see": ["cs-owners"], "sign": ["cs-owners"]}])
        self.assertEqual(self.app.ask(f"/api/descriptions/waiting?which={told['which']}", headers=me)[0], 404)
        with self.nothing_changes():
            found = self.send(token, me)
        self.assertEqual(found["result"], "changed")
        for name in READY:
            self.assertNotIn(name, str(found))
        gone = [self.app.ask(f"/api/descriptions/{path}", headers=me)[::2] for path in
                (f"items/{GAP['amount']}", f"items/{'0' * 12}", f"together?model={MODEL}", f"together?model={'0' * 12}")]
        self.assertEqual({s for s, _ in gone}, {404})
        self.assertEqual((gone[0], gone[2]), (gone[1], gone[3]))

    def test_nobody_signed_in(self):
        with self.nothing_changes():
            for path in TEXTS:
                self.assertEqual(self.app.post(path, {})[0], 401, path)


class WithGit(unittest.TestCase):
    """The practice copy without the sign-in service: git says who signs, and a tick is enough."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.project = cls.enterClassContext(with_drafts(Project(ROOT))).project
        cls.app = cls.enterClassContext(serving(cls.project, practice.BANNER))

    def test_sign_one_and_then_two(self):
        item = self.app.json(f"/api/descriptions/items/{GAP['amount']}")
        self.assertEqual((item["sign"], item["proves"]), ("", False))
        body = {"items": [GAP["amount"]], "was": [item["was"]], "ticked": [], "together": False}
        token = self.app.post("/api/descriptions/reviews", body)[1]["confirm"]["token"]
        self.assertEqual(self.app.post("/api/descriptions/sign", {"token": token, "checked": False})[1], {"result": "not confirmed"})
        token = self.app.post("/api/descriptions/reviews", body)[1]["confirm"]["token"]
        self.assertEqual(self.app.post("/api/descriptions/prove", {"token": token, "checked": True})[0], 404)
        self.assertEqual(self.app.post("/api/descriptions/sign", {"token": token, "checked": True})[1], {"result": "signed", "count": 1})
        self.assertEqual(self.app.post("/api/descriptions/sign", {"token": token, "checked": True})[1], {"result": "used"})
        two = ["interest_group", "support_oppose"]
        body = {"items": [GAP[n] for n in two], "was": [self.app.json(f"/api/descriptions/items/{GAP[n]}")["was"] for n in two], "ticked": [], "together": True}
        token = self.app.post("/api/descriptions/reviews", body)[1]["confirm"]["token"]
        self.assertEqual(self.app.post("/api/descriptions/sign", {"token": token, "checked": True})[1], {"result": "signed", "count": 2})
        for given in ({**body, "together": "yes"}, {**body, "items": "x"}, {**body, "items": ["0" * 12] * 201}):
            self.assertEqual(self.app.post("/api/descriptions/reviews", given)[0], 400)


class TheRealProjectOnlyReads(unittest.TestCase):
    """Not a disabled button: every call that could change something is refused, and nothing of the project moves."""
    KEPT = ("governance/signoffs.jsonl", "governance/draft_log.jsonl", "governance/organization.yml")

    def test_every_call_is_refused_and_nothing_moves(self):
        project = Project(ROOT)
        before = {p: (ROOT / p).read_bytes() for p in self.KEPT}
        drafts = {p: p.read_bytes() for p in (project.drafts_dir / "powerbi").rglob("*")if p.is_file()}
        with serving(project) as app:
            listing = app.json("/api/descriptions")
            self.assertEqual(listing["together"], "")
            fec = next(m["id"] for m in listing["models"] if m["name"] == "FEC")
            which = app.json("/api/descriptions", model=fec, show="all")["items"][0]["id"]
            item = app.json(f"/api/descriptions/items/{which}")
            self.assertEqual((item["was"], bool(item["cant"])), ("", True))
            self.assertTrue(item["change"] and item["sign"])
            self.assertEqual(app.ask("/api/descriptions/together", model=fec)[0], 403)
            given = {"which": which, "text": WORDS, "reason": "no", "was": "", "items": [which], "ticked": [], "together": False, "token": "x", "checked": True}
            bodies = {"/api/descriptions/edit": ("which", "text", "was"), "/api/descriptions/reject": ("which", "reason", "was"), "/api/descriptions/reviews/look": ("token",),
                      "/api/descriptions/prove": ("token", "checked"), "/api/descriptions/sign": ("token", "checked")}
            for path in TEXTS:
                body = {k: given[k] for k in bodies.get(path, ("items", "ticked", "together"))}
                body |= {"was": [""]} if path.endswith("/reviews") else {}
                self.assertEqual(app.post(path, body)[0], 403, path)
            for how in (lambda: app.session.descriptions.edit(which, WORDS, ""), lambda: app.session.descriptions.reject(which, "no", ""),
                        lambda: app.session.descriptions.review([which], [""], [], False, ""), lambda: app.session.descriptions.sign("x", True)):
                self.assertRaises(Exception, how)                          # and past the guard as well
        for how in (lambda: dr.edit(project, which, WORDS, ""), lambda: dr.reject(project, which, "no", ""), lambda: dr.check(project, [which], together=False)):
            self.assertRaises(dr.NotHere, how)                             # and in the core
        self.assertEqual({p: (ROOT / p).read_bytes() for p in self.KEPT}, before)
        self.assertEqual({p: p.read_bytes() for p in drafts}, drafts)

    def test_the_real_project_with_people_who_sign_in(self):
        """Real sign-in opens lineage decisions there, and never these."""
        from tests.real_project import people, real_project
        with not_a_test_run(), real_project() as (project, there), serving(project, sign_in=lambda home: people(project, home, say=lambda _: None)) as app:
            address, trip = app.session.sign_in.start("#/", "")
            me = {"Cookie": f"{app.session.cookies.session}={app.session.sign_in.come_back(there.visit(address, 'owner'), trip).sid}"}
            status, found = app.post("/api/descriptions/reviews", {"items": [GAP["amount"]], "was": [""], "ticked": [], "together": False}, me)
            self.assertIn(status, (403, 404), found)
            status, found = app.post("/api/descriptions/edit", {"which": GAP["amount"], "text": WORDS, "was": ""}, me)
            self.assertIn(status, (403, 404), found)
            self.assertEqual((project.root / "governance/signoffs.jsonl").read_bytes(), b"")


if __name__ == "__main__":
    unittest.main()
