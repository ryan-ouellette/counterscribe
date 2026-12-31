"""Who sees what, over the web app's own calls (platform plan, commit 4): somebody who can't see a model asks for it in every way there is. The people, the
groups and the sign-in service are made up. The rules are the ones a practice copy with people has (practice.ACCESS), unless a test changes them."""

from __future__ import annotations

import dataclasses
import datetime as dt
import io
import json
import contextlib
import unittest
from unittest import mock

from tests import test_proofs
from tests.fake_oidc import PEOPLE

import guard  # noqa: E402  (scripts/web_app)
import main as service  # noqa: E402

from countersign_core import access, lineage_decision as ld, lineage_screens, lineage_seen, lineage_signing as ls, practice, settings_edit, signing, web_identity

WHO = {"analyst": ("cs-analysts", "cs-product", "cs-stores"), "viewer": ("cs-viewers", "cs-stores", "cs-supply"), "supply": ("cs-product", "cs-supply"),
       "sales": ("cs-owners", "cs-sales"), "admin": ("cs-admins",), "owner": ("cs-owners",)}
RULES = practice.ACCESS
MISSING = "0" * 12


class Seeing(test_proofs.OverTheService):
    """OverTheService without its own tests: the same calls, for people who see different models."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self.there.people.update, dict(PEOPLE))
        self.addCleanup(self.there.people.pop, "supply", None)
        self.addCleanup(self.there.people.pop, "sales", None)
        for i, (who, given) in enumerate(WHO.items()):
            base = PEOPLE.get(who) or dataclasses.replace(PEOPLE["viewer"], subject=f"made-up-2{i}", name=f"Contoso {who.title()}")
            self.there.people[who] = dataclasses.replace(base, roles=given)
        kept = self.project.settings.read_bytes()
        self.addCleanup(self.project.settings.write_bytes, kept)
        self.rules(RULES)

    def rules(self, rules: list[dict]) -> None:
        settings_edit.set_value(self.project.settings, "access.models", rules)

    def only_sales(self) -> None:
        """Somebody who sees Contoso Sales and nothing else: it feeds a table of Contoso Supply."""
        self.there.people["sales"] = dataclasses.replace(self.there.people["sales"], roles=("cs-product", "cs-sales"))
        self.rules([{"match": "contoso-sales", "see": ["cs-owners", "cs-sales"], "sign": ["cs-owners", "cs-sales"]}, *(r for r in RULES if "sales" not in r["match"])])

    def id_of(self, model: str, name: str) -> str:
        """A table's address, found by somebody who sees everything."""
        view = self.app.session.reading().view
        return next(lineage_screens.table_id(m.scanned, t.row) for m in view.models if m.name == model for t in m.tables if t.row.table == name)

    def names(self, cookie: str) -> list[str]:
        return [m["name"] for m in self.get("/api/lineage/models", cookie)[1]["items"]]

    def sign_as(self, who: str, wish: ls.Wish) -> None:
        """Somebody signs with a command, in the made-up project of this test."""
        with mock.patch.object(practice, "has_people", return_value=False):
            signing.commit(signing.plan_decision(self.project, wish, who))

    def place(self, label: str) -> str:
        return next(k for k in ls.load(self.project).reached_by if self.app.session.reading().state.graph.nodes[k].label.startswith(label))


class WhoSeesWhat(Seeing):
    def test_each_practice_person_has_a_view_of_their_own(self):
        stores, supply = "Contoso Stores", "Contoso Supply"
        for who, wanted in (("analyst", [stores]), ("supply", [supply]), ("viewer", [supply, stores]), ("admin", [])):
            with self.subTest(who):
                self.assertCountEqual(self.names(self.enter(who)[0]), wanted)
        everything = self.names(self.enter("owner")[0])
        self.assertEqual(len(everything), len(self.app.session.reading().view.models))
        self.assertLess({stores, supply, "Contoso Sales"}, set(everything))

    def test_a_role_without_a_model_is_told_whom_to_ask(self):
        cookie = self.enter("admin")[0]
        for path in ("models", "map", "decisions"):
            with self.subTest(path):
                status, said = self.get(f"/api/lineage/{path}", cookie)
                self.assertEqual((status, said["no_models"], said["decisions"]), (200, "You don't have access to any models yet. Ask your administrator.", 0))
                self.assertEqual([said.get(k, []) for k in ("items", "choices", "groups", "notes")], [[], [], [], []])

    def test_a_screen_says_that_it_shows_only_yours_and_never_how_much_is_missing(self):
        cookie, owner = self.enter("analyst")[0], self.enter("owner")[0]
        for path in ("models", "map", "decisions", f"tables/{self.id_of('Contoso Stores', 'Footfall')}"):
            with self.subTest(path):
                said = self.get(f"/api/lineage/{path}", cookie)[1]
                self.assertEqual(said["only_yours"], "This shows only what you have access to.")
                self.assertNotRegex(said["only_yours"], r"\d")
                self.assertEqual(self.get(f"/api/lineage/{path}", owner)[1]["only_yours"], "")

    def test_two_people_at_once_never_get_each_other_s_view(self):
        analyst, supply = self.enter("analyst")[0], self.enter("supply")[0]
        for _ in range(3):
            self.assertEqual((self.names(analyst), self.names(supply)), (["Contoso Stores"], ["Contoso Supply"]))
        self.get("/api/lineage/models?again=true", supply)
        self.assertEqual(self.names(analyst), ["Contoso Stores"])


class Leaks(Seeing):
    def raw(self, cookie: str, path: str) -> tuple[int, dict, bytes]:
        status, headers, body = self.app.ask(path, headers={"Cookie": cookie})
        return status, {k: v for k, v in headers.items() if k != "date"}, body

    def test_a_hidden_address_answers_exactly_like_one_that_doesn_t_exist(self):
        cookie, hidden = self.enter("analyst")[0], self.id_of("Contoso Supply", "Supplier Scorecard")
        model = next(lineage_screens.model_id(m) for m in self.app.session.reading().view.models if m.name == "Contoso Supply")
        choices = {c["name"]: c["id"] for c in lineage_screens.a_map(self.app.session.reading().view)["choices"]}
        source, report = next(i for n, i in choices.items() if "Supplier master list" in n), next(i for n, i in choices.items() if "Supply Overview" in n)
        decision = next(lineage_screens.decision_id(f.item) for f in ls.load(self.project).report.decisions.found if "Scorecard" in f.label)
        for path, ids in (("/api/lineage/tables/{}", [hidden]), ("/api/lineage/tables/{}?again=true", [hidden]), ("/api/lineage/tables/{}/sources?place=x", [hidden]),
                          ("/api/lineage/tables/{}/again?decision=x", [hidden]), ("/api/lineage/tables?model={}", [model]), ("/api/lineage/map?which={}", [model, source, report]),
                          (f"/api/lineage/tables/{self.id_of('Contoso Stores', 'Footfall')}/again?decision={{}}", [decision])):
            for which in ids:
                with self.subTest(path):
                    self.assertEqual(self.raw(cookie, path.format(which)), self.raw(cookie, path.format(MISSING)))
                    self.assertEqual(self.raw(cookie, path.format(MISSING))[0], 404)
        for form in ({"table": hidden, "kind": ld.EXCEPTION}, {"table": "", "kind": "withdraw", "decision": decision}):
            made_up = {k: MISSING if v in (hidden, decision) else v for k, v in form.items()}
            with self.subTest(form["kind"]):
                self.assertEqual(self.send(cookie, "/api/lineage/reviews", form), self.send(cookie, "/api/lineage/reviews", made_up))
                self.assertEqual(self.send(cookie, "/api/lineage/reviews", form)[0], 404)

    def test_searching_and_filtering_find_nothing_hidden(self):
        cookie = self.enter("analyst")[0]
        model = self.get("/api/lineage/models", cookie)[1]["items"][0]
        for text in ("Supplier", "Scorecard", "Contoso Supply", "stg_customers"):
            with self.subTest(text):
                self.assertEqual(self.get(f"/api/lineage/tables?model={model['id']}&text={text.replace(' ', '%20')}", cookie)[1]["total"], 0)
        by_status = [self.get(f"/api/lineage/tables?model={model['id']}&status={s['status'].replace(' ', '%20')}", cookie)[1]["total"] for s in model["counts"]]
        self.assertEqual((sum(by_status), by_status), (model["tables"], [s["tables"] for s in model["counts"]]))

    def test_the_decisions_and_the_number_beside_them_are_only_yours(self):
        cookie, owner = self.enter("analyst")[0], self.enter("owner")[0]
        mine, every = (self.get("/api/lineage/decisions", c)[1] for c in (cookie, owner))
        about = lambda said: {d["about"] for g in said["groups"] for d in g["items"]}        # noqa: E731
        self.assertEqual({a.partition(" in ")[0] for a in about(mine)}, {"MART.PRICE_LIST", "RAW.DOOR_COUNTS"})
        self.assertEqual((mine["decisions"], every["decisions"], len(about(every))), (2, 4, 4))
        self.assertEqual(self.get("/api/lineage/models", cookie)[1]["decisions"], 2)
        checked = self.review(cookie, role="Business Analyst")["decisions"]                              # and beside a form that is checked
        self.assertEqual({d["about"] for d in checked}, about(mine))
        for t in (d for g in mine["groups"] for d in g["items"]):
            self.assertEqual({x["model"] for x in t["tables"]}, {"Contoso Stores"})

    def test_what_somebody_typed_isn_t_shown_when_it_names_something_hidden(self):
        words = "Loaded with the Supplier Scorecard once a month"
        self.sign_as("contoso-owner", ls.Wish(ld.LOAD, self.place("POSTCODE_SHARE"), words=words, source_kind="file upload", team="Stores team"))
        self.app.session._forget()
        analyst, owner = self.enter("analyst")[0], self.enter("owner")[0]
        path = f"/api/lineage/tables/{self.id_of('Contoso Stores', 'Postcodes')}"
        mine, theirs = self.get(path, analyst)[1], self.get(path, owner)[1]
        self.assertEqual((mine["signed"][0]["words"], theirs["signed"][0]["words"]), (lineage_seen.NOT_SHOWN, words))
        self.assertNotIn("Scorecard", json.dumps([mine, self.get("/api/lineage/decisions", analyst)[1]]))
        self.assertIn(access.PART_HIDDEN, " ".join(mine["signed"][0]["withdraw"]))                       # and nobody takes back words they can't read

    def test_something_hidden_that_changes_shows_nowhere(self):
        """Somebody signs about a table the Analyst can't see. The number and the time of what they read stay as they were."""
        analyst, owner = self.enter("analyst")[0], self.enter("owner")[0]
        before, seen = self.get("/api/lineage/models", analyst)[1], self.get("/api/lineage/models", owner)[1]
        confirm = self.review(analyst, role="Business Analyst")["confirm"]
        self.sign_as("contoso-owner", ls.Wish(ld.EXCEPTION, "Contoso Supply / Sales Customers", words="It is replaced by a loaded table in spring",
                                              until=(dt.date.today() + dt.timedelta(20)).isoformat()))
        self.app.session._forget()                                         # as a database's ledger does by itself
        self.assertEqual(self.get("/api/lineage/models", analyst)[1], before)
        after = self.get("/api/lineage/models", owner)[1]
        self.assertNotEqual((after["read"], after["decisions"]), (seen["read"], seen["decisions"]))
        self.assertEqual(self.go(analyst, confirm, "analyst")["state"], "proved")                        # and it stops nothing of theirs
        self.assertEqual(self.send(analyst, guard.SIGN, {"token": confirm["token"], "checked": True, "name": confirm["name"]})[1]["result"], "signed")

    def test_a_message_never_says_that_somebody_signed_something_hidden(self):
        analyst = self.enter("analyst")[0]
        confirm = self.review(analyst, role="Business Analyst")["confirm"]
        self.sign_as("contoso-owner", ls.Wish(ld.EXCEPTION, "Contoso Supply / Sales Customers", words="It is replaced by a loaded table in spring",
                                              until=(dt.date.today() + dt.timedelta(20)).isoformat()))
        self.sign_as("contoso-owner", ls.Wish(ld.LOAD, self.place("POSTCODE_SHARE"), words="Uploaded by hand from the counters", source_kind="file upload", team="Stores team"))
        found = self.send(analyst, guard.PROVE, {"token": confirm["token"], "checked": True, "name": confirm["name"]})[1]
        self.assertEqual(found["result"], "changed")
        self.assertIn("Someone signed this decision in the meantime.", found["changed"])
        self.assertNotIn("Someone signed something else in the meantime.", found["changed"])
        self.assertNotIn("Sales Customers", json.dumps(found))

    def test_nothing_is_kept_in_the_browser_and_nothing_is_logged(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            cookie = self.enter("analyst")[0]
            for path in ("/api/lineage/models", "/api/lineage/map", "/api/lineage/decisions", f"/api/lineage/tables/{self.id_of('Contoso Supply', 'Old Stock')}"):
                self.assertIn("no-store", self.raw(cookie, path)[1]["cache-control"])
        self.assertEqual(out.getvalue(), "")
        said = service.who_sees_what(self.project)
        self.assertFalse([s for s in said if any(g in s for given in WHO.values() for g in given)], said)

    def test_a_failure_inside_names_nothing(self):
        cookie = self.enter("analyst")[0]
        with mock.patch.object(lineage_seen, "look", side_effect=KeyError("pbi:contoso-supply:table:Old Stock")):
            self.app.session._forget()
            status, said = self.get("/api/lineage/models", cookie)
        self.assertEqual(status, 500)
        self.assertNotIn("supply", json.dumps(said).lower())


class Taken(Seeing):
    """Access that is taken away, and settings that can't be read."""

    def test_the_next_click_shows_it(self):
        cookie, table = self.enter("analyst")[0], self.id_of("Contoso Stores", "Footfall")
        self.assertEqual(self.get(f"/api/lineage/tables/{table}", cookie)[0], 200)
        self.rules([r for r in RULES if "stores" not in r["match"]])
        self.assertEqual(self.get(f"/api/lineage/tables/{table}", cookie)[0], 404)
        self.assertEqual(self.names(cookie), [])

    def test_in_the_middle_of_a_proof(self):
        """On the sign-in page, and again right before Sign."""
        less = [r for r in RULES if "stores" not in r["match"]]
        for when in ("on the way", "at the end"):
            with self.subTest(when):
                self.rules(RULES)
                cookie = self.enter("analyst")[0]
                confirm = self.review(cookie, role="Business Analyst")["confirm"]
                if when == "on the way":
                    self.rules(less)
                    self.assertEqual(self.send(cookie, guard.PROVE, {"token": confirm["token"], "checked": True, "name": confirm["name"]})[0], 404)
                    self.rules(RULES)
                    confirm = self.review(cookie, role="Business Analyst")["confirm"]
                    prove = self.send(cookie, guard.PROVE, {"token": confirm["token"], "checked": True, "name": confirm["name"]})[1]
                    self.rules(less)
                    given = "&".join(f"{k}={v}" for k, v in self.there.visit(prove["to"], "analyst"))
                    self.app.ask("/auth/callback?" + given, headers={**self.NAVIGATES, "Cookie": self.trip})
                    status, said = self.get(f"/api/lineage/waiting?which={prove['which']}", cookie)
                    self.assertEqual((status, said), (404, {"problem": "Nothing is waiting here."}))     # what they typed names a table that isn't theirs now
                else:
                    self.go(cookie, confirm, "analyst")
                    self.rules(less)
                status, said = self.send(cookie, guard.SIGN, {"token": confirm["token"], "checked": True, "name": confirm["name"]})
                self.assertEqual((status, said), (404, {"problem": lineage_screens.NO_TABLE}))
                self.assertEqual(self.written(), [])

    def test_a_group_that_is_gone_at_the_proof(self):
        cookie = self.enter("analyst")[0]
        confirm = self.review(cookie, role="Business Analyst")["confirm"]
        self.there.people["analyst"] = dataclasses.replace(self.there.people["analyst"], roles=("cs-analysts", "cs-product"))
        prove = self.send(cookie, guard.PROVE, {"token": confirm["token"], "checked": True, "name": confirm["name"]})[1]
        given = "&".join(f"{k}={v}" for k, v in self.there.visit(prove["to"], "analyst"))
        self.app.ask("/auth/callback?" + given, headers={**self.NAVIGATES, "Cookie": self.trip})
        self.assertEqual(self.names(cookie), [])
        self.assertEqual(self.send(cookie, guard.SIGN, {"token": confirm["token"], "checked": True, "name": confirm["name"]})[0], 404)
        self.assertEqual(self.written(), [])

    def test_settings_that_can_t_be_read_show_nothing_to_anybody(self):
        analyst, owner = self.enter("analyst")[0], self.enter("owner")[0]
        table = self.id_of("Contoso Stores", "Footfall")
        self.assertEqual(self.names(analyst), ["Contoso Stores"])           # it was worked out before
        good = self.project.settings.read_text(encoding="utf-8")
        for broken in ("access: [", good.replace("access:", "acess:")):
            self.project.settings.write_text(broken, encoding="utf-8")
            for cookie in (analyst, owner):
                for path in ("models", "map", "decisions", f"tables/{table}"):
                    with self.subTest(path):
                        self.assertEqual(self.get(f"/api/lineage/{path}", cookie), (503, {"problem": access.CANT_TELL}))
        with self.assertRaises(service.CantServe):
            service.who_sees_what(self.project)

    def test_two_rules_that_disagree_show_less(self):
        self.rules([*RULES, {"match": "contoso-*", "see": ["cs-owners", "cs-supply"], "sign": ["cs-owners"]}])
        self.assertEqual((self.names(self.enter("analyst")[0]), self.names(self.enter("supply")[0])), ([], ["Contoso Supply"]))


class Deciding(Seeing):
    def why(self, cookie: str, model: str, table: str) -> dict[str, dict]:
        return {a["kind"]: a for a in self.get(f"/api/lineage/tables/{self.id_of(model, table)}", cookie)[1]["actions"]}

    def test_a_decision_that_rests_on_something_hidden_is_refused_in_plain_words(self):
        """The chain of Sales Customers passes through a table of Contoso Sales."""
        cookie = self.enter("supply")[0]
        actions = self.why(cookie, "Contoso Supply", "Sales Customers")
        for kind, a in actions.items():
            with self.subTest(kind):
                self.assertEqual((a["ready"], a["places"], a["why_not"]), (False, [], [f"Not available: {access.PART_HIDDEN}"]))
        form = {"table": self.id_of("Contoso Supply", "Sales Customers"), "kind": ld.EXCEPTION, "words": "It is replaced by a loaded table in spring",
                "until": (dt.date.today() + dt.timedelta(20)).isoformat()}                               # sent all the same
        found = self.send(cookie, "/api/lineage/reviews", form)[1]
        self.assertEqual((found["confirm"], [p["words"] for p in found["problems"]]), (None, [access.PART_HIDDEN]))

    def test_nor_one_that_changes_something_hidden(self):
        self.only_sales()
        cookie = self.enter("sales")[0]
        self.assertEqual(self.names(cookie), ["Contoso Sales"])
        a = self.why(cookie, "Contoso Sales", "Customers")[ld.LOAD]
        self.assertEqual((a["ready"], a["why_not"]), (False, [f"Not available: {access.PART_HIDDEN}"]))

    def test_not_even_your_own_signature_is_taken_back_unseen(self):
        """dbo.Customer was signed by the owner. The same person with less access can't withdraw it, because it also changes a table they can't see."""
        self.only_sales()
        self.there.people["owner"] = dataclasses.replace(PEOPLE["owner"], roles=("cs-product", "cs-sales"))
        cookie = self.enter("owner")[0]
        signed = [d for g in self.get("/api/lineage/decisions", cookie)[1]["groups"] for d in g["items"]]
        self.assertEqual({(d["about"].partition(" in ")[0], d["words"]) for d in signed}, {("dbo.Customer", lineage_seen.NOT_SHOWN)})
        self.assertEqual(signed[0]["withdraw"], [f"Not available: {access.PART_HIDDEN}"])
        found = self.send(cookie, "/api/lineage/reviews", {"table": "", "kind": "withdraw", "decision": signed[0]["id"], "words": "It is loaded another way now"})[1]
        self.assertEqual((found["confirm"], [p["words"] for p in found["problems"]]), (None, [access.PART_HIDDEN]))

    def test_seeing_isn_t_deciding(self):
        self.rules([{**r, "sign": ["cs-owners"]} for r in RULES])
        cookie = self.enter("analyst")[0]
        for kind, a in self.why(cookie, "Contoso Stores", "Postcodes").items():
            with self.subTest(kind):
                self.assertFalse(a["ready"])
        self.assertIn("you may look at Contoso Stores, but not decide about it", " ".join(self.why(cookie, "Contoso Stores", "Postcodes")[ld.LOAD]["why_not"]))

    def test_a_directory_group_speaks_for_a_team(self):
        """Nobody lists this person's signer ID for the Supply team. Their group is listed."""
        settings_edit.set_value(self.project.settings, "lineage.decisions.teams", {"Supply team": ["contoso-owner"]})
        wanted = "you aren't listed for it"
        cookie = self.enter("supply")[0]
        self.assertIn(wanted, " ".join(self.why(cookie, "Contoso Supply", "Supplier Scorecard")[ld.EXCEPTION]["why_not"]))
        settings_edit.set_value(self.project.settings, "lineage.decisions.teams", {"Supply team": ["contoso-owner", "group:cs-supply"]})
        self.app.session._forget()
        self.assertTrue(self.why(cookie, "Contoso Supply", "Supplier Scorecard")[ld.EXCEPTION]["ready"])
        with web_identity.during(None):
            self.assertFalse(access.in_group("group:cs-supply", web_identity.current()))

    def test_the_forms_offer_only_what_is_theirs(self):
        cookie = self.enter("analyst")[0]
        page = self.get(f"/api/lineage/tables/{self.id_of('Contoso Stores', 'Postcodes')}", cookie)[1]
        self.assertEqual(page["form"]["teams"], ["Stores team"])
        actions = self.why(cookie, "Contoso Stores", "Footfall")
        which = self.id_of("Contoso Stores", "Footfall")
        found = self.get(f"/api/lineage/tables/{which}/sources?place={actions[ld.LINK]['places'][0]['id']}", cookie)[1]
        self.assertTrue(found["items"])
        self.assertNotIn("Sales warehouse", json.dumps(found))


for case in (Seeing, WhoSeesWhat, Leaks, Taken, Deciding):      # the tests of proofs run in their own file
    for name in dir(test_proofs.OverTheService):
        if name.startswith("test_"):
            setattr(case, name, None)
del case, name

if __name__ == "__main__":
    unittest.main()
