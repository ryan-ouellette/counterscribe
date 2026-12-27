"""The web app's service (web app, commit 2): every call, every refusal, what the screens are given, and the rules the safety checks ask."""

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tests.fake_decisions import put
from tests.support import ROOT, demo_copy
from tests.test_practice import not_a_test_run
from tests.web_server import build_web, changed, service, serving

from countersign_core import lineage_draw, lineage_rules, lineage_screens, lineage_view, practice, product, settings, settings_edit, web_rules
from countersign_core.identity import GitIdentity
from countersign_core.project import Project

PAGES = {"index.html": b"<p>page</p>", "assets/a.js": b"1"}
CALLS = ("/api/session", "/api/lineage/models")


class Service(unittest.TestCase):
    """One practice copy, made and served as a person does it."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.copy = cls.enterClassContext(practice.make(Project(ROOT), examples=True))
        cls.app = cls.enterClassContext(serving(cls.copy.project, practice.BANNER, PAGES))

    def tables(self, model: str, **values) -> dict:
        return self.app.json("/api/lineage/tables", model=self.app.model(model)["id"], **values)

    # ---- who and what

    def test_the_session_says_practice_and_who_signs(self):
        self.assertEqual(self.app.json("/api/session"), {
            "practice": True, "banner": practice.BANNER, "reads_only": "", "signer": {"name": "Contoso Owner", "role": "Business Owner", "problem": ""}})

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
        self.assertIn("practice copy only", said["reads_only"])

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
        self.assertEqual((row["personal"], row["stops_at"]), (True, ["a personal location"]))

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
            self.assertIn("organization.yml", json.loads(body)["problem"])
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
        self.assertEqual(files(), before)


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
                f"main.PORT = taken.getsockname()[1]\n{then}\n"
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
        self.finds(rule, main, "uvicorn.run(", "print(", "0 servers")

    def test_a_web_framework_elsewhere_and_the_ai_side_here_are_found(self):
        (self.root / "scripts" / "other.py").write_text("from fastapi import FastAPI\nimport uvicorn\n", encoding="utf-8")
        self.finds(web_rules.import_problems, "scripts/web_app/session.py", "import threading", "import ai_gateway\nimport threading", "other.py imports fastapi.*uvicorn.*AI side")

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
    def test_ci_builds_the_pages_before_the_tests_that_need_them(self):
        job = yaml.safe_load((ROOT / ".github" / "workflows" / "checks.yml").read_text(encoding="utf-8"))["jobs"]["checks"]
        ran = [s.get("run", s.get("uses", "")) for s in job["steps"]]
        place = [next(i for i, r in enumerate(ran) if text in r) for text in ("setup-node@", "npm ci", "build_web.py", "unittest discover", "check_ai_safety.py")]
        self.assertEqual(place, sorted(place))
        self.assertEqual(job["timeout-minutes"], 30)
        node = next(s for s in job["steps"] if "setup-node@" in s.get("uses", ""))["with"]["node-version"]
        self.assertGreaterEqual(build_web._version(node), build_web._version(json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))["engines"]["node"]))

    def test_the_mark_is_named_after_the_product(self):
        self.assertIn(f'aria-label="{product.NAME}"', (ROOT / "web" / "counterscribe-mark.svg").read_text(encoding="utf-8"))
