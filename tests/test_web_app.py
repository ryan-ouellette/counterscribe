"""The web app's service (web app, commit 2): every call, every refusal, what the screens are given, and the rules the safety checks ask."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import yaml

from tests import fake_decisions
from tests.fake_ai import with_drafts
from tests.fake_decisions import put
from tests.support import ROOT, demo_copy
from tests.test_practice import not_a_test_run
from tests.web_server import build_web, changed, service, serving

from countersign_core import lineage_decision as ld, lineage_draw, lineage_rules, lineage_screens, lineage_signing, lineage_view, practice, product, settings, settings_edit, web_rules
from countersign_core.identity import GitIdentity
from countersign_core.project import Project

PAGES = {"index.html": b"<p>page</p>", "assets/a.js": b"1"}
CALLS = ("/api/session", "/api/lineage/models", "/api/lineage/map", "/api/lineage/decisions")


class Service(unittest.TestCase):
    """One practice copy, made and served as a person does it."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.copy = cls.enterClassContext(with_drafts(Project(ROOT), examples=True))
        cls.app = cls.enterClassContext(serving(cls.copy.project, practice.BANNER, PAGES))

    def tables(self, model: str, **values) -> dict:
        return self.app.json("/api/lineage/tables", model=self.app.model(model)["id"], **values)

    # ---- who and what

    def test_the_session_says_practice_and_who_signs(self):
        self.assertEqual(self.app.json("/api/session"), {
            "practice": True, "banner": practice.BANNER, "time_zone": "local", "reads_only": "", "signer": {"name": "Contoso Owner", "role": "Business Owner", "problem": ""}})

    def test_who_signs_is_asked_for_every_request(self):
        with mock.patch("countersign_core.identity.GitSigners.current", return_value=GitIdentity("Somebody Else", "else@contoso.example")):
            signer = self.app.json("/api/session")["signer"]
        self.assertEqual(signer["name"], "")
        self.assertTrue(signer["problem"])
        self.assertEqual(self.app.json("/api/session")["signer"]["problem"], "")

    def test_a_project_that_is_not_a_practice_copy_is_only_read(self):
        with serving(self.copy.project, pages=PAGES) as app:
            said = app.json("/api/session")
        self.assertEqual((said["practice"], said["banner"]), (False, ""))
        self.assertIn("People don't sign in to it yet", said["reads_only"])

    # ---- Coverage

    def test_the_models_and_their_counts_are_the_lineage_page_s(self):
        answer = self.app.json("/api/lineage/models")
        self.assertEqual((answer["total"], answer["next"]), (len(answer["items"]), None))
        from countersign_core.lineage_signing import signatures
        view = lineage_view.build(lineage_rules.run(self.copy.project, decisions=signatures(self.copy.project)))
        self.assertEqual([(m["name"], m["tables"], m["attention"], m["accepted"], m["by_owner"]) for m in answer["items"]],
                         [(m.name, len(m.tables), m.attention, m.accepted, m.by_owner) for m in view.models])
        for m in answer["items"]:
            self.assertEqual(sum(c["tables"] for c in m["counts"]), m["tables"])
        stores = self.app.model("Contoso Stores")
        self.assertEqual((stores["tables"], stores["attention"], stores["by_owner"], stores["scanned"]), (8, 3, 2, False))

    def test_an_accepted_table_still_needs_attention(self):
        row, = self.tables("Contoso Supply", status="accepted")["items"]
        self.assertEqual((row["table"], row["attention"]), ("Supplier Scorecard", True))
        self.assertRegex(row["decision"], r"^accepted until \d")
        self.assertIn(row["table"], [r["table"] for r in self.tables("Contoso Supply", status="attention")["items"]])

    def test_a_decision_that_needs_review_is_said_in_words(self):
        row, = self.tables("Contoso Sales", text="customers")["items"]
        self.assertEqual((row["status"], row["decision"]), ("Broken chain", ""))
        self.assertEqual(len(row["not_counted"]), 1)
        self.assertIn("needs review", row["not_counted"][0])

    def test_couldn_t_check_always_has_its_reason_and_never_reads_as_passed(self):
        rows = self.tables("Contoso Stores", status="Couldn't check")["items"]
        self.assertEqual([r["table"] for r in rows], ["Old Promotions", "Postcodes"])
        for row in rows:
            self.assertTrue(row["attention"] and row["reason"] and row["stops_at"] and not row["comes_from"])

    def test_filters_by_status_and_text_together(self):
        self.assertEqual(self.tables("Contoso Stores")["total"], 8)
        for status in lineage_screens.FILTERS:
            self.assertEqual(self.tables("Contoso Stores", status=status)["total"], len(self.tables("Contoso Stores", status=status)["items"]))
        self.assertEqual([r["table"] for r in self.tables("Contoso Stores", text="  RECORDED   pos_files ")["items"]], ["Store Sales"])
        self.assertEqual(self.tables("Contoso Stores", text="store sales", status="Broken chain")["total"], 0)

    def test_a_long_list_comes_in_parts_that_add_up(self):
        whole, start, found = self.tables("Contoso Stores")["items"], 0, []
        while start is not None:
            part = self.tables("Contoso Stores", start=start, most=3)
            self.assertEqual(part["total"], 8)
            found, start = found + part["items"], part["next"]
        self.assertEqual(found, whole)

    def test_a_personal_location_is_never_named(self):
        row, = self.tables("Contoso Stores", text="staff uploads")["items"]
        self.assertEqual((row["personal"], row["stops_at"]), (True, ["A personal location"]))

    def test_no_answer_names_who_signed_or_holds_an_address(self):
        text = json.dumps([self.app.json("/api/lineage/models")] + [self.tables(m["name"]) for m in self.app.json("/api/lineage/models")["items"]])
        for word in ("Contoso Owner", "contoso-owner", "@contoso.example"):
            self.assertNotIn(word, text)

    def test_ids_are_short_hashes_that_stay_the_same(self):
        rows = self.tables("Contoso Stores")["items"]
        self.assertEqual(len({r["id"] for r in rows}), 8)
        for found in (self.app.model("Contoso Stores")["id"], *(r["id"] for r in rows)):
            self.assertRegex(found, r"^[0-9a-f]{12}$")
        self.app.json("/api/lineage/models", again="true")
        self.assertEqual(self.tables("Contoso Stores")["items"], rows)

    def test_files_from_a_person_s_stage_are_said_in_plain_words(self):
        answers = {a["question"]: a for b in self.table("Contoso Stores", "Staff Uploads")["built"] for a in b["answers"]}
        self.assertEqual((answers["Loaded from files?"]["answer"], answers["Loaded from files?"]["why"]), ("Yes", "a stage in a personal location"))

    # ---- one table

    def table(self, model: str, name: str, app=None) -> dict:
        which = next(r["id"] for r in self.tables(model)["items"] if r["table"] == name)
        return (app or self.app).json(f"/api/lineage/tables/{which}")

    def actions(self, model: str, name: str) -> list[str]:
        return [" ".join(a["why_not"]) for a in self.table(model, name)["actions"]]

    def test_a_table_says_what_coverage_says_and_more(self):
        for model in ("Contoso Stores", "Contoso Supply", "Marketing Sandbox / Marketing Model"):
            for row in self.tables(model)["items"]:
                with self.subTest(row["table"]):
                    page = self.app.json(f"/api/lineage/tables/{row['id']}")
                    self.assertEqual({k: page[k] for k in row}, row)
                    self.assertEqual(page["model"], model)
                    self.assertTrue(page["picture"] or page["unread"])
                    self.assertEqual([a["kind"] for a in page["actions"]], list(ld.KINDS))

    def ready(self, model: str, name: str) -> list[bool]:
        return [a["ready"] for a in self.table(model, name)["actions"]]

    def test_an_action_is_ready_or_has_the_core_s_reason(self):
        link, load, accept = self.actions("Contoso Stores", "Staff Uploads")
        self.assertIn("Not available: this is a personal location", link)
        self.assertEqual((link, accept), (load, ""))
        self.assertEqual(self.ready("Contoso Stores", "Staff Uploads"), [False, False, True])
        self.assertIn("so there is nothing to accept", self.actions("Contoso Stores", "Store Sales")[2])
        self.assertEqual((self.actions("Contoso Supply", "Sales Customers"), self.ready("Contoso Supply", "Sales Customers")), ([""] * 3, [True] * 3))
        for page in (self.table("Contoso Stores", "Staff Uploads"), self.table("Contoso Supply", "Sales Customers")):
            for a in page["actions"]:
                self.assertEqual((bool(a["places"]), not a["why_not"]), (a["ready"], a["ready"]))

    def test_a_table_that_couldn_t_be_checked_says_why_it_can_t_be_accepted_and_what_to_do(self):
        for name, page in (("Old Promotions", self.table("Contoso Stores", "Old Promotions")), ("Postcodes", self.real("Contoso Stores", "Postcodes"))):
            self.assertIn("nobody can say what would be accepted", page["cant_accept"])
            self.assertIn("To do says how", page["cant_accept"])
            self.assertIn("lineage.declared_sources", page["todo"][0])
            self.assertEqual(page["in_settings"], [])
        page = self.table("Contoso Stores", "Postcodes")                                                     # and the core lets this one be explained
        self.assertEqual((page["todo"], len(page["in_settings"])), ([lineage_screens.DECIDE], 1))
        self.assertEqual(page["cant_accept"], "This can't be accepted, because nobody can say what would be accepted. What you can do here: explain how it's loaded.")
        self.assertEqual([a["name"] for a in page["actions"] if a["ready"]], ["Explain how it's loaded"])     # the button right below it
        self.assertEqual(len(self.table("Contoso Stores", "Old Promotions")["todo"]), 1)                      # and not this one
        self.assertEqual(self.table("Contoso Stores", "Staff Uploads")["cant_accept"], "")

    def real(self, model: str, name: str) -> dict:
        """The same table when it is only read, where To do is as every other list of it."""
        with serving(self.copy.project, pages=PAGES) as app:
            return self.table(model, name, app)

    def test_to_do_leads_with_the_decision_to_review_and_folds_the_settings(self):
        page, real = self.table("Contoso Sales", "Customers"), self.real("Contoso Sales", "Customers")
        self.assertRegex(page["todo"][0], "^Look again at the link signed on .* until someone signs again or withdraws it$")
        self.assertEqual((page["todo"][1], real["todo"][0]), (lineage_screens.DECIDE, page["todo"][0]))      # first where it is only read, too
        self.assertNotIn("organization.yml", json.dumps(page["todo"]))
        self.assertTrue(page["in_settings"])
        self.assertTrue(all("lineage." in c for c in page["in_settings"]))
        here = {*page["todo"], *page["in_settings"]} - {lineage_screens.DECIDE}                              # nothing is lost, and nothing is new
        self.assertEqual(here, {c for c in real["todo"] if lineage_rules.SEE not in c})
        self.assertEqual(real["in_settings"], [])

    def test_a_link_or_an_explanation_in_use_is_changed_not_added(self):
        names = lambda page: [a["name"] for a in page["actions"]]
        plain, change = list(lineage_screens.ACTIONS.values()), lineage_screens.CHANGES
        self.assertEqual(names(self.table("Contoso Stores", "Price List")), [change[ld.LINK], *plain[1:]])
        self.assertEqual(names(self.table("Contoso Stores", "Footfall")), [plain[0], change[ld.LOAD], plain[2]])
        self.assertEqual(names(self.table("Contoso Sales", "Customers")), plain)                             # its link counts for nothing
        page = self.table("Contoso Stores", "Price List")
        self.assertEqual([a["old"] for a in page["actions"]], [page["signed"][0]["id"], "", ""])

    def test_a_table_with_no_step_says_so_and_sends_nobody_to_to_do(self):
        page = self.table("Marketing Sandbox / Marketing Model", "(the whole model)")
        self.assertNotIn("To do", page["cant_accept"])
        self.assertIn("There is no step for this one", page["todo"][0])

    def test_to_do_points_to_decide_here_and_to_the_guide_when_nothing_can_be_decided(self):
        for model, name in (("Contoso Stores", "Staff Uploads"), ("Contoso Supply", "Sales Customers")):
            here = self.table(model, name)["todo"]
            self.assertEqual(here.count(lineage_screens.DECIDE), 1)
            self.assertNotIn(lineage_rules.SEE, json.dumps(here))
        with serving(self.copy.project, pages=PAGES) as app:
            page = self.table("Contoso Stores", "Staff Uploads", app)
        self.assertIsNone(page["form"])
        self.assertNotIn(lineage_screens.DECIDE, page["todo"])
        self.assertIn(lineage_rules.SEE, json.dumps(page["todo"]))

    def test_the_real_project_gives_the_core_s_reason_first(self):
        only_here = "People don't sign in to it yet, and signing on this screen needs that. Use sign.py."
        with serving(self.copy.project, pages=PAGES) as app:
            pages = [self.table("Contoso Stores", n, app) for n in ("Staff Uploads", "Price List", "Old Promotions")]
            decided = [d for g in app.json("/api/lineage/decisions")["groups"] for d in g["items"]]
            here = [self.table("Contoso Stores", p["table"]) for p in pages]
        for real, practice_copy in zip(pages, here):                     # the same reasons as a practice copy, but for what the core allows
            for a, b in zip(real["actions"], practice_copy["actions"]):
                self.assertEqual(a["why_not"], b["why_not"] or [only_here])
                self.assertEqual((a["ready"], a["places"]), (False, []))
        link, load, accept = (a["why_not"] for a in pages[0]["actions"])
        self.assertIn("Not available: this is a personal location", link[0])
        self.assertEqual((link, accept), (load, [only_here]))
        self.assertEqual([d["withdraw"] for d in decided] + [d["again"] for d in decided if d["again"] is not None], [[only_here]] * 5)

    def test_when_nobody_can_sign_one_line_says_why(self):
        with mock.patch("countersign_core.identity.GitSigners.current", return_value=GitIdentity("Somebody Else", "else@contoso.example")):
            page, listed = self.table("Contoso Stores", "Price List"), self.app.json("/api/lineage/decisions")
        for answer in (page, listed):
            self.assertIn("does not match anyone listed", answer["nobody"])
        self.assertEqual([a["why_not"] for a in page["actions"]], [[], [], []])
        self.assertEqual(page["signed"][0]["withdraw"], [])

    def test_an_accepted_table_shows_its_decision_and_keeps_failing(self):
        page = self.table("Contoso Supply", "Supplier Scorecard")
        one, = page["signed"]
        self.assertEqual((one["kind"], one["role"], one["counts"], one["again"]), ("Exception", "Business Owner", True, None))
        self.assertEqual((page["attention"], page["decision"]), (True, f"accepted until {one['until']}"))

    # ---- maps

    def test_every_map_can_be_opened_and_no_key_leaves(self):
        choices = self.app.json("/api/lineage/map")["choices"]
        self.assertEqual({c["group"] for c in choices}, set(lineage_screens.GROUPS.values()))
        self.assertEqual(len({c["id"] for c in choices}), len(choices))
        tables = {r["id"] for m in self.app.json("/api/lineage/models")["items"] for r in self.tables(m["name"])["items"]}
        opened = set()
        for c in choices:
            answer = self.app.json("/api/lineage/map", which=c["id"])
            self.assertEqual((answer["id"], answer["name"]), (c["id"], c["name"]))
            self.assertTrue(answer["picture"] or answer["unread"])
            for key in ('"wh:', '"pbi:', '"svc:', '"gap:', '"personal:', '"key"'):
                self.assertNotIn(key, json.dumps(answer))
            if answer["picture"]:
                drawn = {p["opens"] for p in answer["picture"]["scene"]["parts"] if p["is"] == "group" and p["opens"]}
                self.assertEqual(drawn, {b["opens"] for col in answer["picture"]["columns"] for b in col["boxes"] if b["opens"]})
                opened |= drawn
        self.assertTrue(opened)
        self.assertLessEqual(opened, tables)

    def test_a_map_shows_what_is_at_risk_and_what_was_accepted(self):
        def marks(model: str) -> set[tuple[str, str]]:
            answer = self.app.json("/api/lineage/map", which=self.app.model(model)["id"])
            return {(b["risk"], b["mark"].split(" until")[0]) for c in answer["picture"]["columns"] for b in c["boxes"] if b["risk"]}
        self.assertEqual(marks("Contoso Sales"), {("risk", "at risk")})
        self.assertEqual(marks("Contoso Supply"), {("accepted", "accepted")})

    def test_a_model_that_couldn_t_be_read_has_its_reason_and_no_empty_map(self):
        answer = self.app.json("/api/lineage/map", which=self.app.model("Marketing Sandbox / Marketing Model")["id"])
        self.assertIsNone(answer["picture"])
        self.assertIn("couldn't read", answer["unread"])

    # ---- decisions

    def test_the_decisions_are_grouped_with_what_to_look_at_first(self):
        answer = self.app.json("/api/lineage/decisions")
        self.assertEqual([(g["name"], len(g["items"])) for g in answer["groups"]], [("Needs review", 1), ("In use", 3)])
        self.assertEqual(answer["decisions"], 4)
        stale, = answer["groups"][0]["items"]
        self.assertEqual((stale["again"], stale["withdraw"], stale["here"]), ([], [], True))
        self.assertEqual([t["name"] for t in stale["tables"]], ["Customers", "Sales Customers"])
        for one in answer["groups"][1]["items"]:
            self.assertIsNone(one["again"])
            self.assertTrue(one["tables"])

    # ---- one reading, and when it can't be made

    def test_every_list_comes_from_one_reading_until_it_is_read_again(self):
        first = self.app.json("/api/lineage/models")
        self.assertEqual(self.tables("Contoso Stores")["read"], first["read"])
        again = self.app.json("/api/lineage/models", again="true")
        self.assertNotEqual(again["read"], first["read"])
        self.assertEqual(self.tables("Contoso Stores")["read"], again["read"])

    def test_a_broken_settings_file_gives_the_reason_and_never_old_numbers(self):
        model = self.app.model("Contoso Stores")["id"]
        with changed(self.copy.project.settings, "lineage: [\n"):
            status, _, body = self.app.ask("/api/lineage/models", again="true")
            self.assertEqual(status, 503)
            self.assertEqual(json.loads(body), {"problem": "governance/organization.yml can't be read. Look at line 2. Nothing that uses it will start until it is fixed.",
                                                "details": "expected the node content, but found '<stream end>'"})
            for path in ("/api/lineage/map", "/api/lineage/decisions", "/api/lineage/tables/0"):
                self.assertEqual(self.app.ask(path)[0], 503)
            self.assertEqual(self.app.ask("/api/lineage/tables", model=model)[0], 503)
        self.assertEqual(self.app.model("Contoso Stores")["tables"], 8)

    def test_a_crash_inside_shows_its_kind_and_nothing_else(self):
        with mock.patch.object(lineage_rules, "run", side_effect=ValueError("planted secret")):
            status, headers, body = self.app.ask("/api/lineage/models", again="true")
        self.assertEqual((status, headers["cache-control"]), (500, "no-store"))
        self.assertIn(b"ValueError", body)
        self.assertNotIn(b"planted", body)

    # ---- refusals

    def test_other_hosts_sites_and_methods_are_refused(self):
        own = f"127.0.0.1:{self.app.port}"
        for want, sent in ((421, dict(host="attacker.example")), (421, dict(host=f"localhost:{self.app.port}")), (421, dict(host="127.0.0.1")),
                           (421, dict(host="")), (403, dict(headers={"Origin": "http://attacker.example"})), (403, dict(headers={"Origin": "null"})),
                           (403, dict(headers={"Origin": "http://127.0.0.1:8501"})), (403, dict(headers={"Sec-Fetch-Site": "cross-site"})),
                           (403, dict(headers={"Sec-Fetch-Site": "same-site"})), (405, dict(method="POST", body="{}", headers={"Content-Type": "application/json"})),
                           (405, dict(method="POST", body="a=1", headers={"Origin": f"http://{own}", "Content-Type": "text/plain"})),
                           (405, dict(method="PUT")), (405, dict(method="DELETE")), (405, dict(method="OPTIONS"))):
            for path in CALLS:
                with self.subTest(path=path, **{k: str(v) for k, v in sent.items()}):
                    status, headers, body = self.app.ask(path, **sent)
                    self.assertEqual(status, want)
                    self.assertNotIn("access-control-allow-origin", headers)
                    self.assertNotIn(b"attacker", body)

    def test_a_link_from_another_site_may_open_the_page_but_not_ask_for_data(self):
        linked = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}
        self.assertEqual(self.app.ask("/", headers=linked)[0], 200)
        self.assertEqual(self.app.ask("/api/session", headers=linked)[0], 403)

    def test_what_was_asked_is_never_repeated(self):
        for path, values, want in (("/api/lineage/tables", {"model": "planted"}, 404), ("/api/lineage/tables", {}, 400),
                                   ("/api/lineage/tables", {"model": self.app.model("Contoso Stores")["id"], "status": "planted"}, 404),
                                   ("/api/lineage/tables", {"model": "planted" * 20}, 400), ("/api/lineage/tables", {"model": "a", "start": "planted"}, 400),
                                   ("/api/lineage/tables/planted", {}, 404), ("/api/lineage/tables/" + "planted" * 20, {}, 400),
                                   ("/api/lineage/map", {"which": "planted"}, 404), ("/api/lineage/map", {"which": "planted" * 20}, 400),
                                   ("/planted", {}, 404), ("/api/planted", {}, 404), ("/docs", {}, 404), ("/openapi.json", {}, 404), ("/redoc", {}, 404),
                                   ("/../governance/signers.yml", {}, 404), ("/assets/..%2f..%2fpackage.json", {}, 404), ("/build.json", {}, 404)):
            with self.subTest(path=path, values=values):
                status, _, body = self.app.ask(path, **values)
                self.assertEqual(status, want)
                self.assertEqual(list(json.loads(body)), ["problem"])
                self.assertNotIn(b"planted", body)

    def test_every_answer_has_the_headers_that_keep_it_on_this_machine(self):
        for path in ("/", "/assets/a.js", *CALLS, "/nothing"):
            _, headers, _ = self.app.ask(path)
            self.assertEqual(headers["cache-control"], "no-store")
            self.assertEqual(headers["x-frame-options"], "DENY")
            policy = dict(part.strip().split(" ", 1) for part in headers["content-security-policy"].split(";"))
            self.assertEqual((policy.pop("default-src"), policy.pop("base-uri"), policy.pop("form-action"), policy.pop("frame-ancestors")), ("'none'",) * 4)
            self.assertEqual(set(policy.values()), {"'self'"})
            self.assertNotIn("server", headers)

    def test_nothing_is_written_by_looking(self):
        def files():
            return {p.relative_to(self.copy.project.root).as_posix(): p.read_bytes() for p in self.copy.project.root.rglob("*") if p.is_file() and ".git" not in p.parts}
        before = files()
        self.app.json("/api/lineage/models", again="true")
        self.tables("Contoso Stores")
        self.table("Contoso Stores", "Price List")
        self.app.json("/api/lineage/map")
        self.app.json("/api/lineage/decisions")
        self.assertEqual(files(), before)


class DecisionGroups(unittest.TestCase):
    """Every group, in a temporary project whose decisions the made-up people sign and take back."""

    def test_each_state_has_its_group_and_a_withdrawn_one_can_t_be_withdrawn(self):
        with mock.patch.dict("os.environ", {"CI": "true"}):
            project = fake_decisions.ready(Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))))
            fake_decisions.sign(project, "price-list")
            fake_decisions.sign(project, "scorecard", days=3)
            state = lineage_signing.load(project)
            view = lineage_view.build(state.report)
            fact = {f.kind: f for f in state.report.decisions.found}
            asked = lambda f: lineage_screens.Asked(["no"], None, lineage_signing.tables_of(state, f.item))  # noqa: E731
            soon, link = fact[ld.EXCEPTION], fact[ld.LINK]
            self.assertTrue(soon.ends_soon)
            with mock.patch("countersign_core.identity.GitSigners.current", return_value=fake_decisions.WHO[fake_decisions.OWNER]):
                self.assertEqual(lineage_signing.about_decision(state, soon), ("", ""))
            found = [soon, replace(link, confirm=True), *(replace(link, item=f"lineagegap:{s}", state=s) for s in (ld.NEEDS_REVIEW, ld.CANT_CHECK, ld.ENDED, ld.NOT_NEEDED))]
            answer = lineage_screens.decisions(view, ld.Facts(found=tuple(found)), [replace(link, item="lineagegap:w", state=ld.WITHDRAWN)], "", asked)
        self.assertEqual([g["name"] for g in answer["groups"]], ["Needs review", "Ends soon", "Please confirm", "In use", "Couldn't be checked", "Ended", "No longer needed", "Withdrawn"])
        self.assertEqual([len(g["items"]) for g in answer["groups"]], [1] * 8)
        self.assertEqual([g["items"][0]["withdraw"] for g in answer["groups"]], [["no"]] * 7 + [None])

    def test_when_no_decision_counts_the_screen_says_so(self):
        view = lineage_view.View([], [], [], [], [], "", [], "")
        answer = lineage_screens.decisions(view, ld.Facts("the ledger has a problem", 4), [], "", lambda f: None)
        self.assertEqual((answer["groups"], answer["problem"]), ([], "the ledger has a problem. 4 signed decisions can't be shown, and none counts"))


class Empty(unittest.TestCase):
    def setUp(self):
        self.project = demo_copy(Path(self.enterContext(tempfile.TemporaryDirectory())))
        put(self.project, "model_source.folders", [])
        put(self.project, "lineage.extra_folders", [])
        put(self.project, "adapters.service_scanner", "none")

    def test_no_model_set_up_is_an_empty_list_not_an_error(self):
        with serving(self.project, pages=PAGES) as app:
            answer = app.json("/api/lineage/models")
        self.assertEqual((answer["items"], answer["total"]), ([], 0))
        self.assertIn("model_source.folders is empty", " ".join(answer["notes"]))

    def test_a_tracked_data_file_stops_it(self):
        (self.project.root / "x.abf").write_bytes(b"")
        subprocess.run(["git", "add", "-f", "x.abf"], cwd=self.project.root, check=True, capture_output=True, timeout=60)
        with serving(self.project, pages=PAGES) as app:
            status, _, body = app.ask("/api/lineage/models")
        self.assertEqual(status, 503)
        self.assertIn(b"data file", body)


class Settings(unittest.TestCase):
    """The parsed settings are kept only for as long as the file's text is the same."""

    def test_a_change_to_the_file_is_always_seen(self):
        project = demo_copy(Path(self.enterContext(tempfile.TemporaryDirectory())))
        for hops in (7, 8, 7):
            settings_edit.set_value(project.settings, "lineage.max_hops", hops)
            self.assertEqual(settings.load_setting(project, "lineage.max_hops"), hops)

    def test_nobody_can_change_what_another_reader_gets(self):
        first = settings.load_setting(Project(ROOT), "lineage")
        first["max_hops"] = "planted"
        first["owners"].append("planted")
        again = settings.load_setting(Project(ROOT), "lineage")
        self.assertNotEqual(again["max_hops"], "planted")
        self.assertNotIn("planted", again["owners"])


class Build(unittest.TestCase):
    def setUp(self):
        self.web = Path(self.enterContext(tempfile.TemporaryDirectory())) / "web"
        shutil.copytree(ROOT / "web", self.web, ignore=shutil.ignore_patterns("node_modules", "dist"))

    def built(self, source: str | None = None):
        (self.web / "dist").mkdir(exist_ok=True)
        (self.web / "dist" / "index.html").write_text("page", encoding="utf-8")
        (self.web / "dist" / build_web.RECORD).write_text(json.dumps({"source": source or build_web.source_hash(self.web)}), encoding="utf-8")

    def test_the_generated_files_are_what_python_says(self):
        self.assertEqual(build_web.out_of_date(), [], "run python scripts/build_web.py --generate")

    def test_the_name_motto_and_colors_are_written_once(self):
        generated = {f"web/{rel}" for rel in build_web.generated()}
        for path in [*(ROOT / "web" / "src").rglob("*.*"), ROOT / "web" / "index.html", ROOT / "web" / "vite.config.ts"]:
            text, rel = path.read_text(encoding="utf-8"), path.relative_to(ROOT).as_posix()
            if rel in generated:
                continue
            with self.subTest(rel):
                self.assertNotIn(product.NAME, text)
                self.assertNotIn(product.MOTTO, text)
                self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(", text), [])
        for value in (product.NAME, product.MOTTO):
            self.assertIn(value, build_web.core())
        for color in lineage_draw.PALETTE.values():
            self.assertIn(color, build_web.theme())

    def test_a_new_palette_is_noticed(self):
        with mock.patch.dict(lineage_draw.PALETTE, brand="#000000"):
            self.assertEqual(build_web.out_of_date(), [f"{build_web.GENERATED}/theme.css"])
            with self.assertRaisesRegex(build_web.NotBuilt, "--generate"):
                build_web.build(self.web)

    def test_pages_that_don_t_match_their_source_are_never_served(self):
        with self.assertRaisesRegex(build_web.NotBuilt, "aren't built yet"):
            build_web.built_pages(self.web)
        self.built()
        self.assertEqual(build_web.built_pages(self.web), {"index.html": b"page"})
        with (self.web / "src" / "App.tsx").open("a", encoding="utf-8") as f:
            f.write("// changed\n")
        with self.assertRaisesRegex(build_web.NotBuilt, "older version"):
            build_web.built_pages(self.web)

    def test_line_endings_don_t_make_other_pages(self):
        before = build_web.source_hash(self.web)
        path = self.web / "src" / "App.tsx"
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.assertEqual(build_web.source_hash(self.web), before)

    def test_the_service_doesn_t_start_without_its_pages(self):
        said = io.StringIO()
        with mock.patch.object(build_web, "built_pages", side_effect=build_web.NotBuilt("the pages aren't built yet")), \
                mock.patch.object(practice, "make") as make, contextlib.redirect_stdout(said):
            self.assertEqual(service.main(["--practice"]), 1)
        make.assert_not_called()
        self.assertIn("didn't start", said.getvalue())

    def started(self, then: str, *options: str) -> subprocess.CompletedProcess:
        """The real start, in a process of its own on a free port, with made-up pages."""
        code = ("import signal, socket, sys, threading, time\n"
                f"sys.path.insert(0, {str(ROOT / 'scripts' / 'web_app')!r})\n"
                "import main\n"
                "main.build_web.built_pages = lambda: {'index.html': b'page'}\n"
                "taken = socket.create_server(('127.0.0.1', 0))\n"
                f"main.PORT = main.REAL_PORT = taken.getsockname()[1]\n{then}\n"
                f"print('exit', main.main({list(options)!r}))\n")
        return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)

    def test_ctrl_c_stops_it_and_deletes_the_practice_copy(self):
        stop = ("taken.close()\n"
                "def stop():\n"
                "    while True:\n"
                "        time.sleep(0.2)\n"
                "        try: socket.create_connection(('127.0.0.1', main.PORT), 1).close()\n"
                "        except OSError: continue\n"
                "        return signal.raise_signal(signal.SIGINT)\n"
                "threading.Thread(target=stop, daemon=True).start()")
        ran = self.started(stop, "--practice")
        self.assertEqual(ran.stdout.splitlines()[-2:], ["The practice copy is deleted.", "exit 0"], ran.stdout + ran.stderr)
        self.assertIn(practice.BANNER, ran.stdout)

    def test_a_taken_address_is_said_in_words(self):
        ran = self.started("")
        self.assertIn("already running in another window", ran.stdout)
        self.assertEqual(ran.stdout.splitlines()[-1], "exit 1")

    def test_an_old_node_is_refused(self):
        with mock.patch.object(build_web, "_tool", return_value="node"), \
                mock.patch.object(subprocess, "run", return_value=mock.Mock(stdout="v20.1.0\n")), self.assertRaisesRegex(build_web.NotBuilt, "v20.1.0"):
            build_web._node(self.web)


class Rules(unittest.TestCase):
    """What the safety checks ask, each with something planted that it must find."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(ROOT / "scripts" / "web_app", self.root / "scripts" / "web_app", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(ROOT / "scripts" / "build_web.py", self.root / "scripts")
        (self.root / "scripts" / "countersign_core").mkdir()
        for name in ("lineage_review.py", "lineage_signing.py", "description_screens.py", "description_review.py", "description_publish.py", "description_asking.py"):
            shutil.copy2(ROOT / "scripts" / "countersign_core" / name, self.root / "scripts" / "countersign_core")
        (self.root / ".github" / "workflows").mkdir(parents=True)
        shutil.copy2(ROOT / ".github" / "workflows" / "checks.yml", self.root / ".github" / "workflows")
        (self.root / "web").mkdir()
        for name in ("package.json", "package-lock.json", ".npmrc"):
            shutil.copy2(ROOT / "web" / name, self.root / "web")

    def swap(self, rel: str, old: str, new: str) -> None:
        path = self.root / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def finds(self, rule, rel: str, old: str, new: str, words: str) -> None:
        before = (self.root / rel).read_bytes()
        self.swap(rel, old, new)
        self.assertRegex("; ".join(rule(self.root / "scripts" if rule is not web_rules.package_problems else self.root)), words)
        (self.root / rel).write_bytes(before)

    def test_as_they_are_nothing_is_wrong(self):
        self.assertEqual(web_rules.listen_problems(self.root / "scripts") + web_rules.import_problems(self.root / "scripts") + web_rules.package_problems(self.root), [])

    def test_another_address_or_an_option_for_it_is_found(self):
        main, guard, rule = "scripts/web_app/main.py", "scripts/web_app/guard.py", web_rules.listen_problems
        self.finds(rule, guard, 'HOST = "127.0.0.1"', 'HOST = "0.0.0.0"', "sets HOST")
        self.finds(rule, main, "host=HOST", 'host="0.0.0.0"', "without host=HOST")
        self.finds(rule, main, "access_log=False", "access_log=True", "access_log")
        self.finds(rule, main, 'parser.add_argument("--practice"', 'parser.add_argument("--host")\n    parser.add_argument("--practice"', "--host")
        self.finds(rule, main, "KINDS = {", "import os\nX = os.environ\nKINDS = {", "reads the environment")
        self.finds(rule, main, "uvicorn.run(", "print(", "servers are started in")
        self.finds(rule, main, "KINDS = {", "uvicorn.run(None, host=HOST, access_log=False)\nKINDS = {", "servers are started in")
        self.finds(rule, "scripts/web_app/desk.py", "host=HOST", 'host="0.0.0.0"', "without host=HOST")

    def test_another_way_to_write_is_found(self):
        rule, main, session = web_rules.write_problems, "scripts/web_app/main.py", "scripts/web_app/session.py"
        self.assertEqual(rule(self.root / "scripts"), [])
        self.finds(rule, main, '@app.post("/api/lineage/reviews")', '@app.post("/api/lineage/other")', "lets .* through")
        self.finds(rule, main, '@app.get("/api/session")', '@app.put("/api/session")', "app.put")
        self.finds(rule, main, '@app.get("/api/session")', '@app.api_route("/api/session", methods=["POST"])', "app.api_route")
        self.finds(rule, "scripts/web_app/guard.py", 'PROVE_TEXTS, SIGN_TEXTS, EDIT, REJECT,', 'PROVE_TEXTS, SIGN_TEXTS, EDIT, REJECT, "/api/other",', "lets .* through")
        self.finds(rule, session, "import threading", "import threading\nfrom countersign_core import signing", "imports signing")
        for does, core in (("sign", "signing.commit(seen.plan)"), ("withdraw", "signing.revoke(project, '', '', '')")):
            self.finds(rule, session, "        self._practice_only()\n", f"        self._practice_only()\n        lineage_review.{does}(self.project, None)\n", "not once in session.py")
            self.finds(rule, "scripts/countersign_core/lineage_review.py", "def was_written(project: Project, seen: Checked) -> bool:",
                       f"def was_written(project: Project, seen: Checked) -> bool:\n    {core}", "not once each in")
        texts = "scripts/web_app/descriptions.py"                        # the same for descriptions: each of the three has its one place
        for does in ("sign", "edit", "reject"):
            self.finds(rule, texts, "    def item(self, which: str)", f"    def other(self):\n        description_review.{does}(None)\n\n    def item(self, which: str)", "not once in descriptions.py")
            self.finds(rule, session, "        self._practice_only()\n", f"        self._practice_only()\n        description_review.{does}(self.project, None)\n", "not once in descriptions.py")
        for core in ("signing.commit(None)", "pbi_review.edit(None)", "pbi_review.reject_powerbi_draft(None)"):
            self.finds(rule, "scripts/countersign_core/description_review.py", "def was_written(project: Project, ", f"def other():\n    {core}\n\n\ndef was_written(project: Project, ", "not once each")
        for does in ("write", "put_back"):                               # and for the model file
            self.finds(rule, texts, "    def item(self, which: str)", f"    def other(self):\n        description_publish.{does}(None)\n\n    def item(self, which: str)", "not once in publishing.py")
        self.finds(rule, "scripts/countersign_core/description_publish.py", "def was_done(project: Project, ", "def other():\n    model_writeback.write_plan(None)\n\n\ndef was_done(project: Project, ", "not once each")

    def test_another_way_to_sign_in_is_found(self):
        rule, main, session, client = web_rules.sign_in_problems, "scripts/web_app/main.py", "scripts/web_app/session.py", "scripts/web_app/oidc_client.py"
        self.assertEqual(rule(self.root / "scripts"), [])
        self.finds(rule, session, "import threading", "import threading\nimport urllib.request", "only oidc_client.py may reach")
        self.finds(rule, session, "    def reading(self", "    def other(self):\n        web_identity.during(None)\n\n    def reading(self", "not once in session.py")
        self.finds(rule, client, "    def reachable(self)", "    def other(self):\n        self._opener.open('')\n\n    def reachable(self)", "not once in _send")
        self.finds(rule, main, 'answer.set_cookie(names.session, found.sid, path="/", httponly=True, samesite="strict")', 'answer.set_cookie(names.session, found.sid, path="/", httponly=True, samesite="lax")', "sets a cookie")
        self.finds(rule, main, 'answer.set_cookie(names.session, found.sid, path="/", httponly=True,', 'answer.set_cookie(names.session, found.sid, path="/", httponly=False,', "sets a cookie")
        self.finds(web_rules.write_problems, "scripts/web_app/guard.py", "SIGN_POSTS = (SIGN_IN, SIGN_OUT)", "SIGN_POSTS = (SIGN_IN,)", "lets .* through")

    def git(self, *args: str) -> None:
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        subprocess.run(["git", "-c", "user.name=Made up", "-c", "user.email=made-up@contoso.example", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
                       cwd=self.root, env=env, check=True, capture_output=True, timeout=60)

    def test_a_sign_in_service_is_named_only_in_a_person_s_own_copy(self):
        """Their sign_in values may be there. Staged or committed they may not, and neither may anything else name it."""
        path, word = self.root / web_rules.SETTINGS, "madeupservice"
        nobody = "adapters:\n  web_identity: none\nsign_in:   # people\n  issuer: null\n\n  roles: {}\naccess:\n  models: []\n"
        mine = nobody.replace("issuer: null", "issuer: https://MadeUpService.example/")
        found = lambda: web_rules.service_problems(self.root, word)  # noqa: E731
        path.parent.mkdir()
        path.write_text(nobody, encoding="utf-8")
        self.git("init", "-q")
        self.git("add", web_rules.SETTINGS)
        self.assertEqual(found(), [])
        self.git("commit", "-q", "-m", "made up")
        for end in ("\n", "\r\n"):
            path.write_bytes(mine.replace("\n", end).encode())
            self.assertEqual(found(), [])                                   # only in the working copy
        self.git("add", web_rules.SETTINGS)
        self.assertRegex("; ".join(found()), "^the sign_in values staged or committed")
        path.write_text(nobody, encoding="utf-8")
        self.assertRegex("; ".join(found()), "^the sign_in values staged or committed")          # also when the working copy is clean again
        self.git("commit", "-q", "-m", "made up")
        self.assertRegex("; ".join(found()), "^the sign_in values staged or committed")
        self.git("add", web_rules.SETTINGS)
        self.assertEqual(found(), [])
        for changed in (nobody.replace("models: []", f"models: [{word}]"), nobody.replace("adapters:", f"# {word}\nadapters:"), nobody.replace("access:", f"# {word}\naccess:")):
            with self.subTest(changed):                                     # the rest of that file, as it is here now
                path.write_text(changed, encoding="utf-8")
                self.assertEqual(found(), [f"{web_rules.SETTINGS} names one sign-in service"])
        path.write_text(nobody, encoding="utf-8")
        (self.root / "scripts/other.py").write_text(f"# {word}\n", encoding="utf-8")
        self.assertEqual(found(), ["scripts/other.py names one sign-in service"])

    def test_when_git_can_t_answer_it_is_a_problem(self):
        path = self.root / web_rules.SETTINGS
        path.parent.mkdir()
        path.write_text("sign_in:\n  issuer: null\n", encoding="utf-8")
        found = lambda: "; ".join(web_rules.service_problems(self.root, "madeupservice"))  # noqa: E731
        self.assertIn("git can't say", found())                             # no repository
        self.git("init", "-q")
        self.assertIn("git can't say", found())                             # git doesn't know the file
        self.git("add", web_rules.SETTINGS)
        self.assertEqual(found(), "")
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("git", 60)):
            with mock.patch.object(web_rules.subprocess, "run", side_effect=error):
                self.assertIn("git can't say", found())
        path.write_text("other: 1\n", encoding="utf-8")
        self.git("add", web_rules.SETTINGS)
        self.assertIn("no sign_in block that can be read", found())

    def test_another_way_to_a_model_is_found(self):
        rule, main, session = web_rules.access_problems, "scripts/web_app/main.py", "scripts/web_app/session.py"
        self.assertEqual(rule(self.root / "scripts"), [])
        self.finds(rule, session, "    def decisions(self", "    def other(self):\n        return self._newest.state\n\n    def decisions(self", "_newest is used in .*other")
        self.finds(rule, session, "import threading", "import threading\nfrom countersign_core import lineage_rules", "imports lineage_rules")
        self.finds(rule, session, "    def decisions(self", "    def other(self):\n        return lineage_view.build(None)\n\n    def decisions(self", "lineage_view.build is used in")
        self.finds(rule, main, "        return session.look(token)", "        return session._newest", "past session.py")
        self.finds(rule, main, "        return session.look(token)", "        return lineage_signing.load(session.project)", "past session.py")
        self.finds(rule, "scripts/countersign_core/lineage_signing.py", "access.asking(", "print(", "who is asking")

    def test_a_web_framework_elsewhere_and_the_ai_side_here_are_found(self):
        (self.root / "scripts" / "other.py").write_text("from fastapi import FastAPI\nimport uvicorn\n", encoding="utf-8")
        self.finds(web_rules.import_problems, "scripts/web_app/session.py", "import threading", "import ai_gateway\nimport threading", "other.py imports fastapi.*uvicorn.*AI side")

    def test_text_that_would_become_page_or_code_is_found(self):
        (self.root / "web" / "src").mkdir()
        for text in ("<p dangerouslySetInnerHTML={{ __html: t.name }} />", "box.innerHTML = name", "new Function(name)", "<a href={t.name}>", '<a href="https://x.example">'):
            with self.subTest(text):
                (self.root / "web" / "src" / "a.tsx").write_text(text, encoding="utf-8")
                self.assertTrue(web_rules.source_problems(self.root / "web"))
        self.assertEqual(web_rules.source_problems(ROOT / "web"), [])

    def test_loose_versions_and_install_scripts_are_found(self):
        rule, package, lock, ci = web_rules.package_problems, "web/package.json", "web/package-lock.json", ".github/workflows/checks.yml"
        self.finds(rule, package, '"react": "', '"react": "^', "not one exact version")
        self.finds(rule, package, '"check": ', '"postinstall": "x", "check": ', "postinstall")
        self.finds(rule, lock, "https://registry.npmjs.org/", "https://elsewhere.example/", "registry address")
        self.finds(rule, lock, '"integrity": "sha512-', '"integrity": "sha1-', "checksum")
        self.finds(rule, "web/.npmrc", "ignore-scripts=true", "ignore-scripts=false", "install scripts off")
        self.finds(rule, ci, "npm ci --ignore-scripts", "npm ci", "installs with")
        self.finds(rule, ci, "npm ci --ignore-scripts", "npm install --ignore-scripts", "installs with")
        self.finds(rule, "scripts/build_web.py", '"ci", "--ignore-scripts"', '"ci"', "installs with")

    def test_pages_that_reach_outside_are_found(self):
        for name, text in {"index.html": '<img src="//cdn.example/x.png">', "a.html": '<link href="https://fonts.example/a.css">', "b.html": "<script>go()</script>",
                           "c.html": '<p onclick="go()">', "a.css": "p{background:url(//x.example/a.png)}", "b.css": '@import "other.css";', "c.css": "p{background:url(data:x)}",
                           "a.js": 'fetch("https://x.example")', "b.js": 'new WebSocket("wss://x.example")', "c.js": "eval('1')", "d.js": "navigator.serviceWorker.register('/s.js')"}.items():
            with self.subTest(name):
                self.assertTrue(web_rules.page_problems({name: text.encode()}))
        self.assertEqual(web_rules.page_problems({"index.html": b'<script type="module" src="/assets/a.js"></script>', "a.css": b"p{background:url(/assets/a.svg)}"}), [])


class Ci(unittest.TestCase):
    def test_each_ci_job_builds_the_pages_and_the_manifest_before_what_needs_them(self):
        jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "checks.yml").read_text(encoding="utf-8"))["jobs"]
        for name, last, minutes in (("checks", "unittest discover", 25), ("tests", "unittest discover", 25), ("safety", "check_ai_safety.py", 15)):
            with self.subTest(name):
                job = jobs[name]
                ran = [s.get("run", s.get("uses", "")) for s in job["steps"]]
                place = [next(i for i, r in enumerate(ran) if text in r) for text in ("pip install", "dbt parse", "setup-node@", "npm ci", "build_web.py", last)]
                self.assertEqual(place, sorted(place))
                self.assertEqual(job["timeout-minutes"], minutes)
                node = next(s for s in job["steps"] if "setup-node@" in s.get("uses", ""))["with"]["node-version"]
                self.assertGreaterEqual(build_web._version(node), build_web._version(json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))["engines"]["node"]))

    def test_the_mark_is_named_after_the_product(self):
        self.assertIn(f'aria-label="{product.NAME}"', (ROOT / "web" / "counterscribe-mark.svg").read_text(encoding="utf-8"))
