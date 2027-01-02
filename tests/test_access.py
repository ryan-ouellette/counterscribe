"""Who sees what (platform plan, commit 4): the one place that decides it, its settings, and what is left of lineage for one person. Everything here is made up."""

from __future__ import annotations

import json
import re
import unittest
from unittest import mock

from tests.fake_ai import with_drafts
from tests.support import ROOT, TempProject
from tests.test_practice import not_a_test_run

from countersign_core import access, identity, lineage_draw, lineage_screens, lineage_seen, lineage_signing as ls, lineage_view, practice, settings, settings_edit, web_identity
from countersign_core.access import Asking, Model, Place, Rule
from countersign_core.ledger import ROLES
from countersign_core.project import Project

STORES, SUPPLY, SALES = (Model(f"contoso-{n.lower()}", f"Contoso {n}") for n in ("Stores", "Supply", "Sales"))
SCANNED = Model("svc:model:00000000-0000-4000-8000-000000000202", "Sales Analytics / Sales Model")


def rule(match: str, see: str = "", sign: str = "") -> Rule:
    return Rule(match, frozenset(see.split()), frozenset(sign.split()))


def asks(names: str, *rules: Rule) -> Asking:
    return Asking(names=frozenset(names.split()), rules=rules)


def person(*given: str, roles: tuple[str, ...] = ("Viewer",)) -> web_identity.Person:
    return web_identity.Person("https://made-up.example", "x", "Made Up", roles, given=given)


class Deciding(unittest.TestCase):
    """may_see and may_sign alone."""

    def sees(self, names: str, *rules: Rule) -> list[Model]:
        return [m for m in (STORES, SUPPLY, SALES, SCANNED) if access.may_see(asks(names, *rules), m)]

    def test_only_a_rule_gives_a_model(self):
        self.assertEqual(self.sees("a"), [])
        self.assertEqual(self.sees("a", rule("contoso-stores*", "b")), [])
        self.assertEqual(self.sees("a", rule("contoso-stores*", "a")), [STORES])
        self.assertEqual(self.sees("a", rule("CONTOSO-S*", "a")), [STORES, SUPPLY, SALES])
        self.assertEqual(self.sees("A", rule("*", "a")), [])                # a group is spelled exactly as the service does

    def test_a_scanned_model_is_never_opened_by_a_model_file_s_rule(self):
        alike = Model("svc:model:1", "contoso-stores / contoso-stores")
        self.assertFalse(access.may_see(asks("a", rule("contoso-stores*", "a")), alike))
        self.assertEqual(self.sees("a", rule("svc:Sales Analytics / *", "a")), [SCANNED])
        self.assertEqual(self.sees("a", rule(SCANNED.key, "a")), [SCANNED])

    def test_with_two_rules_every_one_of_them_has_to_agree(self):
        wide, narrow = rule("contoso-*", "a b", "a b"), rule("contoso-stores", "b c", "b")
        self.assertEqual(self.sees("a", wide, narrow), [SUPPLY, SALES])
        self.assertEqual(self.sees("a", narrow, wide), [SUPPLY, SALES])     # their order changes nothing
        self.assertEqual(self.sees("c", wide, narrow), [])
        self.assertEqual(self.sees("b", wide, narrow), [STORES, SUPPLY, SALES])
        self.assertEqual(self.sees("a c", wide, narrow), [STORES, SUPPLY, SALES])                       # each rule by a group of its own

    def test_signing_needs_seeing_whatever_the_role_and_the_team_say(self):
        yes = Place((STORES,), True)
        self.assertEqual(access.may_sign(asks("a", rule("*", "a", "a")), yes), "")
        self.assertEqual(access.may_sign(asks("a", rule("*", "b", "a")), yes), access.PART_HIDDEN)      # sign without see
        self.assertEqual(access.may_sign(asks("a"), yes), access.PART_HIDDEN)
        self.assertIn("not decide about it", access.may_sign(asks("a", rule("*", "a", "b")), yes))

    def test_what_is_partly_hidden_is_refused_before_anything_is_said_about_it(self):
        def never():
            self.fail("asked about something this person can't see")
        self.assertEqual(access.may_sign(asks("a", rule("*", "a", "a")), Place((STORES,), False, never, never)), access.PART_HIDDEN)
        self.assertEqual(access.may_sign(asks("a", rule("contoso-stores", "a", "a")), Place((STORES, SUPPLY), True, never, never)), access.PART_HIDDEN)
        self.assertEqual(access.may_sign(asks("a", rule("*", "a", "a")), Place((STORES,), True, lambda: "the role", never)), "the role")
        self.assertEqual(access.may_sign(asks("a", rule("*", "a", "a")), Place((STORES,), True, team=lambda: "the team")), "the team")

    def test_what_the_window_says_at_the_start(self):
        said = access.warnings([rule("contoso-stores*", "a"), rule("contoso-s*", "a"), rule("nothing-*", "secret-group")], [STORES, SALES, SCANNED])
        self.assertEqual(len(said), 3)
        self.assertIn("nothing-* matches no model", said[0])
        self.assertIn("Contoso Stores is matched by 2 patterns", said[1])
        self.assertIn("no pattern matches Sales Analytics / Sales Model", said[2])
        self.assertNotIn("secret-group", " ".join(said))
        self.assertIn("nobody who signs in", access.warnings([], [STORES])[0])


class Settings(TempProject):
    def models(self, value) -> list[str]:
        settings_edit.set_value(self.project.settings, "access.models", value)
        return [p for p in settings.settings_problems(self.project.settings, self.project) if p.startswith("access")]

    def test_mistakes_are_said_in_plain_words_and_never_name_a_group(self):
        good = {"match": "a*", "see": ["secret-group"], "sign": []}
        self.assertEqual(self.models([good, {**good, "match": "svc:Sales / *"}]), [])
        for wrong, words in (({**good, "match": ""}, "match"), ({**good, "match": 3}, "match"), ({**good, "see": "secret-group"}, "list of directory groups"),
                             ({**good, "see": ["secret-group", 7]}, "list of directory groups"), ({**good, "see": ["secret-group"] * 2}, "twice"),
                             ({**good, "see": [], "sign": ["secret-group"]}, "nobody may see it"), ({"match": "a*", "see": ["secret-group"]}, "sign"),
                             ({**good, "may": ["secret-group"]}, "may")):
            with self.subTest(wrong):
                said = self.models([wrong])
                self.assertTrue(said and words in " ".join(said), said)
                self.assertNotIn("secret-group", " ".join(said))
        self.assertIn("listed twice", " ".join(self.models([good, {**good, "match": "A*"}])))
        self.assertTrue(self.models("everybody"))

    def test_a_team_can_name_a_group(self):
        def teams(members) -> list[str]:
            settings_edit.set_value(self.project.settings, "lineage.decisions.teams", {"Made-up team": members})
            return [p for p in settings.settings_problems(self.project.settings, self.project) if "teams" in p]
        self.assertEqual(teams(["group:cs supply"]), [])
        for wrong in (["group:"], ["group:x", "group:x"], ["Group X"], ["nobody-listed"]):
            with self.subTest(wrong):
                self.assertTrue(teams(wrong))

    def test_a_group_counts_only_for_whoever_is_in_it(self):
        self.assertTrue(access.in_group("group:cs-supply", person("cs-supply")))
        self.assertFalse(access.in_group("group:cs-supply", person("CS-Supply")))
        self.assertFalse(access.in_group("cs-supply", person("cs-supply")))                              # a signer ID is no group
        self.assertFalse(access.in_group("group:cs-supply", None))                                       # nor is anybody with git

    def test_with_git_everything_is_there_and_without_a_role_nothing(self):
        self.assertTrue(access.asking(self.project).everything)
        self.assertEqual(self.models([{"match": "*", "see": ["cs"], "sign": []}]), [])
        for who, sees in ((None, False), (person("cs", roles=()), False), (person("cs"), True), (person(roles=("Admin",)), False), (person(roles=ROLES), False)):
            with self.subTest(who), web_identity.during(who):
                asked = access.asking(self.project)
                self.assertEqual((asked.everything, access.may_see(asked, STORES)), (False, sees))

    def test_settings_that_can_t_be_read_give_nothing(self):
        for text in ("access: [", "access:\n  models: everybody\n"):
            self.project.settings.write_text(text, encoding="utf-8")
            with self.subTest(text), web_identity.during(person("cs")), self.assertRaises(settings.SettingsError):
                access.asking(self.project)


class Views(unittest.TestCase):
    """What is left of the made-up lineage for somebody who sees some of its models. Nothing is signed here but the planted examples."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.project = cls.enterClassContext(with_drafts(Project(ROOT), examples=True)).project
        cls.state = ls.load(cls.project)
        cls.graph = cls.state.report.built.graph
        asked = identity.GitSigners(cls.project).current()                  # git is asked once: who is signing isn't what these are about
        cls.enterClassContext(mock.patch.object(identity.GitSigners, "current", lambda _: asked))

    def of(self, *matches: str) -> tuple[ls.State, lineage_view.View]:
        state = ls.seen_by(self.state, asks("a", *(rule(m, "a", "a") for m in matches)))
        return state, lineage_view.build(lineage_seen.limited(state.report, state.sight))

    def everything(self, state: ls.State, view: lineage_view.View) -> str:
        """All that a page could get, with every map and every table's page."""
        listed = lineage_screens.models(view)
        said = [listed, *(lineage_screens.tables(view, m["id"]) for m in listed["items"]), *(lineage_screens.a_map(view, c["id"]) for c in lineage_screens.a_map(view)["choices"]),
                lineage_screens.as_they_are([*ls.decided(state), *ls.withdrawn(state)])]
        for m in view.models:
            for t in m.tables:
                _, found = ls.actions(state, t.row.key)
                actions = [(a.kind, a.why_not(), [(c.key, c.label) for c in a.open]) for a in found]
                said.append(lineage_screens.a_table(view, lineage_screens.table_id(m.scanned, t.row), "", actions,
                                                    lambda f: lineage_screens.Asked([ls.about_decision(state, f)[0]], None, ls.tables_of(state, f.item))))
                said += [ls.tables_to_link(state, c[0]) for _, _, places in actions for c in places] + [ls.teams_to_name(state, t.row.key or "")]
        return json.dumps(said)

    def names(self, *models: str) -> set[str]:
        """Every name in the graph that only these models lead to, worked out here in another way than lineage_seen does."""
        def behind(keys) -> set[str]:
            seen, more = set(), set(keys)
            while more:
                seen |= more
                more = {e.source for e in self.graph.edges if e.target in more} - seen
            return seen
        rows = self.state.rows
        hidden, others = behind(k for k, r in rows.items() if r.model in models), behind(k for k, r in rows.items() if r.model not in models)
        labels = lambda keys: {self.graph.nodes[k].label.removeprefix("the model ").partition(" in ")[0].rpartition(" / ")[2] for k in keys if not self.graph.nodes[k].personal}        # noqa: E731
        words = labels(hidden - others) - labels(others) - {r.model for r in rows.values()}
        return {w for w in words if re.search(r"[A-Za-z][._ ][A-Za-z]", w)} | set(models)

    def test_nothing_hidden_is_named_anywhere(self):
        every = {r.model for r in self.state.rows.values()}
        for shown in (["Contoso Stores"], ["Contoso Supply"], ["Contoso Sales"], ["Contoso Stores", "Contoso Supply"], ["Sales Analytics / Sales Model"]):
            matches = [f"svc:{n}" if "/" in n else n.lower().replace(" ", "-") for n in shown]
            state, view = self.of(*matches)
            said, hidden = self.everything(state, view), self.names(*sorted(every - set(shown)))
            with self.subTest(shown):
                self.assertEqual({m.name for m in view.models}, set(shown))
                self.assertGreater(len(hidden), 5)
                self.assertEqual([n for n in sorted(hidden) if re.search(rf"(?<![\w.]){re.escape(n)}(?!\w)", said, re.I)], [])

    def test_the_check_above_would_find_a_name(self):
        """The same search, on somebody who sees everything."""
        state, view = self.of("*")
        self.assertTrue(state.sight.full)
        said = self.everything(state, view)
        for n in self.names("Contoso Stores", "Contoso Supply"):
            with self.subTest(n):
                self.assertIn(n.lower(), said.lower())

    def test_somebody_who_sees_everything_gets_the_run_itself(self):
        state = ls.seen_by(self.state, asks("a", rule("*", "a")))
        self.assertIs(lineage_seen.limited(state.report, state.sight), self.state.report)

    def test_nobody_s_view_is_empty_and_says_nothing(self):
        state, view = self.of("nothing-like-this")
        self.assertEqual((view.models, view.sources, view.consumers, view.notes, view.decided, view.scan, ls.decided(state)), ([], [], [], [], [], "", []))

    def test_a_chain_through_something_hidden_has_one_box_without_a_name(self):
        _, view = self.of("contoso-supply")
        supply, = view.models
        t = next(t for t in supply.tables if t.row.table == "Sales Customers")
        whole = next(r for r in self.state.rows.values() if r.subject == "Contoso Supply / Sales Customers")
        self.assertEqual((t.row.lineage, t.row.status), (whole.lineage, whole.status))                 # its status is about a table they see
        boxes = [b for b in t.picture.boxes.values() if b.look == "closed"]
        self.assertEqual([(b.lines, b.sub, b.mark, b.row) for b in boxes], [([lineage_seen.WORDS], "", "", None)])
        self.assertIn(lineage_seen.REASON, t.row.reasons + t.row.notes)
        self.assertIn(".lin .closed rect", lineage_draw.map_css({k: k for k in lineage_draw.PALETTE}))

    def test_something_hidden_that_uses_a_table_is_said_and_not_counted(self):
        _, view = self.of("contoso-sales")
        t = next(t for t in view.models[0].tables if t.row.table == "Customers")
        self.assertIn("Something you don't have access to uses it too.", t.why)
        self.assertNotIn("hidden", t.users)
        self.assertEqual(len([b for b in t.picture.boxes.values() if b.look == "closed"]), 1)
        self.assertIn(f"{lineage_seen.WORDS} uses this model too", view.models[0].usage.not_listed)

    def test_counts_are_of_what_is_left(self):
        _, view = self.of("contoso-stores")
        shown = lineage_screens.models(view)
        self.assertEqual([(m["name"], m["tables"]) for m in shown["items"]], [("Contoso Stores", 8)])
        self.assertEqual(shown["total"], 1)
        self.assertEqual({c["group"] for c in lineage_screens.a_map(view)["choices"]} - {"Model files", "Sources", "What uses the models"}, set())

    def test_words_somebody_typed_are_kept_back_when_they_name_something_hidden(self):
        state, _ = self.of("contoso-stores")
        key = next(ls.ld.about(f.item) for f in self.state.report.decisions.found if "DOOR_COUNTS" in f.label)
        for words, shown in (("Uploaded by hand from the counters", True), ("Comes with Supplier Scorecard each month", False), ("see DBO.CUSTOMER", False),
                             ("The Contoso Supply team knows", False), ("Orders are typed in by hand", True)):         # an ordinary word is no secret
            with self.subTest(words):
                self.assertEqual(state.sight.typed(key, words), words if shown else lineage_seen.NOT_SHOWN)
        self.assertEqual(self.of("*")[0].sight.typed(key, "see DBO.CUSTOMER"), "see DBO.CUSTOMER")

    def test_the_tables_to_link_leave_out_what_only_a_hidden_model_reads(self):
        place = next(k for k in self.state.reached_by if k.endswith("dbo.customer") and "sales-dw" in k)
        both = {name for _, name in ls.tables_to_link(self.of("contoso-sales", "contoso-supply")[0], place)[0]}
        less = {name for _, name in ls.tables_to_link(self.of("contoso-sales")[0], place)[0]}
        self.assertLess(less, both)
        self.assertTrue(all(not self.state.reached_by.get(k) or any(r.model == "Contoso Sales" for r in self.state.reached_by[k])
                            for k, _ in ls.tables_to_link(self.of("contoso-sales")[0], place)[0]))

    def test_a_decision_that_changes_a_hidden_table_can_t_be_made(self):
        """dbo.Customer feeds a table of Contoso Sales and, through it, one of Contoso Supply."""
        place = next(k for k in self.state.reached_by if k.endswith("dbo.customer") and "sales-dw" in k)
        signer = next(iter(self.state.people.values()))
        node = self.state.graph.nodes[place]
        self.assertEqual(ls._gap_no(self.of("contoso-sales")[0], node, signer).words, access.PART_HIDDEN)
        self.assertNotEqual(getattr(ls._gap_no(self.of("contoso-sales", "contoso-supply")[0], node, signer), "words", ""), access.PART_HIDDEN)

    def test_a_file_and_the_ledger_never_change(self):
        before = json.dumps(self.state.report.content(), sort_keys=True), (self.project.root / "governance/signoffs.jsonl").read_bytes()
        self.of("contoso-stores"), self.of("contoso-supply")
        self.assertEqual((json.dumps(self.state.report.content(), sort_keys=True), (self.project.root / "governance/signoffs.jsonl").read_bytes()), before)


if __name__ == "__main__":
    unittest.main()
