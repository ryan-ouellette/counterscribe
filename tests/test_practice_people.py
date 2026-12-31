"""Keycloak for the practice copy (platform plan, commit 1), with a made-up Docker: what is checked first, what is started, and what is removed.
No Docker, no Keycloak, and no network."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import unittest
from types import SimpleNamespace

from tests.support import ROOT

from countersign_core import practice, practice_people as pp
from countersign_core.ledger import ROLES


class FakeDocker:
    """answers: the first words of a command -> (exit code, what it says)."""

    def __init__(self):
        self.answers = {"ps --format": (0, ""), "ps -a": (0, ""), "image inspect": (0, "sha256:x"), "rm --force": (0, "")}
        self.asked: list[list[str]] = []
        self.started = None
        self.lines: list[str] = []
        self.code = None

    def run(self, command, **_):
        self.asked.append(command)
        answer = self.answers[" ".join(command[1:3])]
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(returncode=answer[0], stdout=answer[1])

    def start(self, command, env, **how):
        self.started = SimpleNamespace(command=command, env=env, how=how)
        return SimpleNamespace(stdout=iter(self.lines), poll=lambda: self.code, wait=lambda timeout: 0)


class PeopleCase(unittest.TestCase):
    def make(self, docker: FakeDocker, taken: bool = False, free: int | None = 8000) -> pp.PracticePeople:
        return pp.PracticePeople("http://127.0.0.1:8510", lambda _: taken, docker.run, docker.start, lambda: free)

    @contextlib.contextmanager
    def quiet(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            yield out


class Checks(PeopleCase):
    def why(self, docker: FakeDocker, **how) -> str:
        with self.assertRaises(pp.NotStarted) as e:
            self.make(docker, **how).check()
        said = str(e.exception)
        self.assertNotIn("\n", said)
        self.assertIsNone(docker.started)
        self.assertFalse([c for c in docker.asked if c[1] in ("pull", "stop", "rm", "run", "start", "kill")], "it changed something")
        return said

    def test_everything_there(self):
        docker = FakeDocker()
        self.make(docker).check()
        self.assertFalse([c for c in docker.asked if c[1] in ("pull", "stop", "rm", "run")])

    def test_no_docker(self):
        self.assertIn("isn't on this computer", self.why(self.failing(FileNotFoundError())))

    def failing(self, answer) -> FakeDocker:
        docker = FakeDocker()
        docker.answers["ps --format"] = answer
        return docker

    def test_docker_not_running(self):
        self.assertIn("Open Docker Desktop", self.why(self.failing((1, ""))))

    def test_docker_that_hangs(self):
        self.assertIn("Restart Docker Desktop", self.why(self.failing(subprocess.TimeoutExpired("docker", 60))))

    def test_openmetadata_running(self):
        said = self.why(self.failing((0, "openmetadata_server docker.getcollate.io/openmetadata/server:1\n")))
        self.assertIn("docker compose stop", said)
        self.assertNotIn("down", said)

    def test_one_left_from_an_earlier_start(self):
        docker = FakeDocker()
        docker.answers["ps -a"] = (0, "counterscribe-practice-ab12\n")
        self.assertIn("docker rm -f counterscribe-practice-ab12", self.why(docker))

    def test_too_little_memory(self):
        self.assertIn("Only 2.0 GB", self.why(FakeDocker(), free=2048))
        self.make(FakeDocker(), free=3 * 1024).check()

    def test_memory_that_can_t_be_read(self):
        self.assertIn("doesn't say", self.why(FakeDocker(), free=None))

    def test_the_port_in_use(self):
        self.assertIn("8180", self.why(FakeDocker(), taken=True))

    def test_the_image_missing(self):
        docker = FakeDocker()
        docker.answers["image inspect"] = (1, "")
        self.assertIn(f"docker pull {pp.IMAGE}", self.why(docker))

    def test_this_computer_says_how_much_is_free(self):
        self.assertGreater(pp.free_mb(), 0)


class Running(PeopleCase):
    def run_it(self, docker: FakeDocker, ready=lambda: True, **how):
        people = self.make(docker)
        with self.quiet() as out, people.running(ready, sleep=lambda _: None, **how):
            pass
        return people, out.getvalue()

    def test_how_it_is_started(self):
        docker = FakeDocker()
        people, said = self.run_it(docker)
        command = docker.started.command
        text = " ".join(command)
        for wanted in ("--rm", "--pull=never", "--memory 1g", "--publish 127.0.0.1:8180:8080", "--cap-drop ALL", pp.IMAGE, ",readonly", f"--name {people.container}"):
            self.assertIn(wanted, text)
        self.assertEqual(command.count("--publish"), 1)
        self.assertRegex(pp.IMAGE, r":[\d.]+@sha256:[0-9a-f]{64}$")
        self.assertEqual(said.strip(), "Keycloak is stopped and removed.")

    def test_no_password_is_in_the_command_or_a_file(self):
        docker = FakeDocker()
        people, said = self.run_it(docker)
        values = [v for k, v in people._given.items() if "PASSWORD" in k or "SECRET" in k]
        self.assertEqual(len(values), 8)
        for value in values:
            self.assertNotIn(value, " ".join(map(str, docker.started.command)) + said + pp.REALM_FILE.read_text(encoding="utf-8"))
            self.assertIn(value, docker.started.env.values())

    def test_only_its_own_container_is_removed(self):
        docker = FakeDocker()
        people, _ = self.run_it(docker)
        self.assertEqual([c for c in docker.asked if c[1] in ("rm", "stop", "kill")], [["docker", "rm", "--force", people.container]])

    def test_it_is_removed_when_the_app_stops_with_ctrl_c(self):
        docker = FakeDocker()
        people = self.make(docker)
        with self.quiet(), self.assertRaises(KeyboardInterrupt), people.running(lambda: True):
            raise KeyboardInterrupt
        self.assertIn(["docker", "rm", "--force", people.container], docker.asked)

    def test_it_is_removed_when_ctrl_c_comes_while_it_starts(self):
        docker = FakeDocker()
        people = self.make(docker)

        def ready():
            raise KeyboardInterrupt
        with self.quiet(), self.assertRaises(KeyboardInterrupt), people.running(ready):
            pass
        self.assertIn(["docker", "rm", "--force", people.container], docker.asked)

    def test_one_that_stops_says_why_without_a_password(self):
        docker = FakeDocker()
        people = self.make(docker)
        docker.code, docker.lines = 1, ["starting\n", f"ERROR: made-up trouble with {people.secret}\n"]
        import time
        with self.quiet(), self.assertRaises(pp.NotStarted) as e, people.running(lambda: False, sleep=lambda _: time.sleep(0.2)):
            pass
        self.assertIn("made-up trouble with [hidden]", str(e.exception))
        self.assertNotIn(people.secret, str(e.exception))

    def test_one_that_never_answers(self):
        docker, times = FakeDocker(), iter(range(0, 10_000, 100))
        with self.quiet(), self.assertRaises(pp.NotStarted) as e, self.make(docker).running(lambda: False, sleep=lambda _: None, clock=lambda: next(times)):
            pass
        self.assertIn("4 minutes", str(e.exception))

    def test_one_that_can_t_be_removed_is_said(self):
        docker = FakeDocker()
        docker.answers["ps -a"] = (0, "counterscribe-practice-ab12\n")
        people, said = self.run_it(docker)
        self.assertIn(f"docker rm -f {people.container}", said)

    def test_new_passwords_at_each_start(self):
        a, b = self.make(FakeDocker()), self.make(FakeDocker())
        self.assertFalse(set(a._given.values()) & set(b._given.values()) - {"practice-admin", "http://127.0.0.1:8510"})
        self.assertNotEqual(a.container, b.container)


class Realm(PeopleCase):
    def setUp(self):
        self.people = self.make(FakeDocker())
        self.realm = json.loads(pp.REALM_FILE.read_text(encoding="utf-8"))

    def test_what_the_window_shows(self):
        said = self.people.said()
        for name in ("Owner", "Analyst", "Product", "Viewer", "Admin", "Visitor"):
            self.assertRegex(said, rf"Contoso {name} +username {name.lower()} +password [a-z2-9]{{5}}(-[a-z2-9]{{5}}){{3}}(\n|$)")
        for hidden in ("KC_BOOTSTRAP_ADMIN_PASSWORD", "CS_CLIENT_SECRET"):
            self.assertNotIn(self.people._given[hidden], said)
        self.assertNotIn("practice-admin", said)

    def test_who_they_are_here(self):
        self.assertEqual(sorted(self.people.links.values()), ["contoso-analyst", "contoso-owner", "contoso-product"])
        self.assertEqual(self.people.roles, {"cs-owners": "Business Owner", "cs-analysts": "Business Analyst", "cs-product": "Product Owner",
                                             "cs-viewers": "Viewer", "cs-admins": "Admin"})
        self.assertLess(set(ROLES), set(self.people.roles.values()))
        self.assertEqual([u["username"] for u in self.realm["users"] if not u["clientRoles"]], ["visitor"])

    def test_their_roles_are_the_ones_the_made_up_signers_have(self):
        """The analyst has a second one, so there is somebody who has to choose."""
        planned = json.loads((ROOT / "fixtures/lineage/contoso/decisions.json").read_text(encoding="utf-8"))["signers"]
        by_id = {u["id"]: u for u in self.realm["users"]}
        for subject, signer in self.people.links.items():
            role, *more = [r for r in by_id[subject]["clientRoles"]["counterscribe"] if r in self.people.roles]
            self.assertEqual(more, ["cs-product"] if signer == "contoso-analyst" else [])
            self.assertEqual(self.people.roles[role], planned[signer]["role"])
            self.assertEqual(f"{by_id[subject]['firstName']} {by_id[subject]['lastName']}", planned[signer]["name"])

    def test_who_sees_what_is_the_same_here_as_in_the_guide(self):
        """The other roles in the app only open models (practice.ACCESS). An Admin has none, so there is somebody with a role and an empty view."""
        opens = {name for r in practice.ACCESS for name in r["see"]}
        models = {"contoso-stores": "Stores", "contoso-supply": "Supply", "contoso-sales": "Sales"}
        sees = {}
        for u in self.realm["users"]:
            given = set(u.get("clientRoles", {}).get("counterscribe", []))
            self.assertLessEqual(given, opens | set(self.people.roles))
            sees[u["username"]] = [name for key, name in models.items() if any(r["match"].startswith(key) and given & set(r["see"]) for r in practice.ACCESS)]
        self.assertEqual(sees, {"owner": ["Stores", "Supply", "Sales"], "analyst": ["Stores"], "product": ["Supply"], "viewer": ["Stores", "Supply"], "admin": [], "visitor": []})

    def test_the_file_holds_no_password_or_secret(self):
        given = [c["value"] for u in self.realm["users"] for c in u["credentials"]] + [c["secret"] for c in self.realm["clients"]]
        self.assertEqual(len(given), 7)
        for value in given:
            self.assertRegex(value, r"^\$\{[A-Z_]+\}$")
            self.assertIn(value[2:-1], self.people._given)

    def test_the_app_there_is_as_strict_as_it_can_be(self):
        app, = self.realm["clients"]
        self.assertEqual((app["publicClient"], app["implicitFlowEnabled"], app["directAccessGrantsEnabled"], app["serviceAccountsEnabled"], app["fullScopeAllowed"]), (False,) * 5)
        self.assertEqual(app["redirectUris"], ["${CS_HOME}/auth/callback"])
        self.assertEqual(app["attributes"]["pkce.code.challenge.method"], "S256")


if __name__ == "__main__":
    unittest.main()
