"""Publishing signed descriptions to the model of a practice copy, and putting them back (demo screens, commit 3): what is shown first, that exactly that is written or nothing,
that no file outside the copy can be reached, and the calls. Everything is made up and in a throwaway practice copy."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from tests.support import ROOT
from tests.test_batch_proof import ROLES, Signing
from tests.test_practice import not_a_test_run
from tests.web_server import serving

from countersign_core import (audit_trail, description_publish as dp, description_review as dr, description_screens as ds, model_files, model_writeback as mw, pbi_items as pi,
                              practice, practice_model as pm, settings_edit, web_identity)
from countersign_core.lineage_review import NotHere
from countersign_core.project import Project
from guard import PUBLISH, PUBLISH_LOOK, UNDO  # noqa: E402
from reviews import MINUTES  # noqa: E402

SIGNED = ["interest_group", "amount", "Share of Spending Opposing"]


def files_of(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file() and ".pbi" not in p.parts}


def link(at: Path, to: Path) -> None:
    """A folder that is really another one: a junction on Windows, a symbolic link elsewhere."""
    try:
        at.symlink_to(to, target_is_directory=True)
    except OSError:
        subprocess.run(["cmd", "/c", "mklink", "/J", str(at), str(to)], check=True, capture_output=True)


def unlink(at: Path) -> None:
    at.unlink() if at.is_symlink() else at.rmdir()


class Publishes(Signing):
    """Three descriptions signed, and Power BI Desktop closed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.folder = cls.project.root / pm.FOLDER
        cls.at_first = files_of(cls.folder)
        cls.real = files_of(ROOT / "powerbi")

    def setUp(self):
        self.desktop = mw.CLOSED
        self.enterContext(mock.patch.object(mw, "desktop_state", lambda: self.desktop))
        super().setUp()
        self.addCleanup(lambda: self.assertEqual(files_of(ROOT / "powerbi"), self.real, "the real model changed"))
        self.sign(SIGNED)

    def start_again(self):
        super().start_again()
        for name, held in self.at_first.items():
            if (self.folder / name).read_bytes() != held:
                (self.folder / name).write_bytes(held)
        for place in (self.project.root / "backups", self.project.model_writes_log):
            shutil.rmtree(place) if place.is_dir() else place.unlink(missing_ok=True)

    def look(self, who: str = "owner", again: bool = False) -> dp.Look:
        with self.person(who):
            return dp.to_publish(self.project, again)

    def publish(self, seen: dp.Look | None = None, who: str = "owner") -> dp.Done:
        seen = seen or self.look()
        with self.person(who):
            return dp.write(self.project, seen)

    def look_back(self) -> dp.Look:
        with self.person():
            return dp.to_put_back(self.project)

    def put_back(self, seen: dp.Look | None = None) -> dp.Done:
        seen = seen or self.look_back()
        with self.person():
            return dp.put_back(self.project, seen)

    def refused(self, code: str, what) -> str:
        """It says why, and nothing at all was written."""
        before = files_of(self.folder)
        with self.assertRaises(dp.NotDone) as e:
            what()
        self.assertEqual((e.exception.code, files_of(self.folder)), (code, before))
        return e.exception.words

    def a_file(self) -> Path:
        """One that publishing changes."""
        return self.folder / self.look().plan.files[0].file

    def touch(self, path: Path) -> None:
        path.write_bytes(path.read_bytes().replace(b"displayFolder: ", b"displayFolder: Other ", 1) + b"\n")


class ExactlyWhatWasShown(Publishes):
    def test_the_look_shows_everything_and_writes_nothing(self):
        before = files_of(self.folder)
        seen = self.look()
        self.assertEqual({x.name for x in seen.lines}, set(SIGNED))
        with self.person():
            state = ds.load(self.project)
            self.assertEqual({x.after for x in seen.lines}, {state.statuses[x.key].definition["description"] for x in seen.lines})
            self.assertEqual(dp.waiting(state), 3)
        self.assertEqual(({x.now for x in seen.lines}, seen.left_out, seen.stop, seen.cant, files_of(self.folder)), ({""}, [], "", "", before))

    def test_only_description_lines_and_every_signature_still_holds(self):
        ledger = (self.project.root / "governance/signoffs.jsonl").read_bytes()
        done = self.publish()
        self.assertEqual((done.count, done.of, done.holds), (3, 3, True))
        now = files_of(self.folder)
        for name, held in self.at_first.items():
            left = [x for x in now[name].split(b"\n") if x not in held.split(b"\n")]
            self.assertTrue(all(x.strip().startswith(b"///") for x in left), name)
            self.assertEqual([x for x in now[name].split(b"\n") if not x.strip().startswith(b"///")], [x for x in held.split(b"\n") if not x.strip().startswith(b"///")])
        self.assertEqual((self.project.root / "governance/signoffs.jsonl").read_bytes(), ledger)
        with self.person():
            state = ds.load(self.project)
            self.assertEqual({ds.group_of(state, pm.key_of(g)) for g in pm.GAPS if g[2] in SIGNED}, {ds.SIGNED})
            self.assertEqual(dp.waiting(state), 0)
        self.assertEqual(self.look().lines, [])

    def test_the_same_look_twice(self):
        seen = self.look()
        self.publish(seen)
        self.refused("file_changed", lambda: self.publish(seen))

    def test_a_changed_file_writes_nothing_at_all(self):
        """Also when the file is another one than the first: no part of the list is written."""
        seen = self.look()
        self.assertGreater(len(seen.plan.files), 1)
        for f in seen.plan.files:
            with self.subTest(f.file):
                held = (self.folder / f.file).read_bytes()
                self.touch(self.folder / f.file)
                self.assertIn("The model changed since you looked", self.refused("file_changed", lambda: self.publish(seen)))
                (self.folder / f.file).write_bytes(held)
        self.assertFalse((self.project.root / "backups").exists() and mw.history(self.project, pm.KEY))

    def test_changed_after_the_last_plan_and_before_the_first_file(self):
        seen = self.look()
        last = self.folder / seen.plan.files[-1].file
        save = mw._save_backup

        def and_somebody_saves(*given, **more):
            self.touch(last)
            return save(*given, **more)
        with mock.patch.object(mw, "_save_backup", and_somebody_saves), self.assertRaises(dp.NotDone) as e:
            self.publish(seen)
        self.assertEqual((e.exception.code, {n for n, b in files_of(self.folder).items() if b != self.at_first[n]}), ("file_changed", {seen.plan.files[-1].file}))
        self.assertEqual(mw.history(self.project, pm.KEY), [])

    def test_somebody_signs_or_withdraws_after_the_look(self):
        seen = self.look()
        self.sign(["support_oppose"])
        self.assertIn("signed or withdrew", self.refused("ledger_changed", lambda: self.publish(seen)))

    def test_desktop_open(self):
        seen = self.look()
        for state, said in ((mw.RUNNING, "is running. Close it"), (mw.UNKNOWN, "couldn't say whether")):
            with self.subTest(state):
                self.desktop = state
                shown = self.look()
                self.assertIn(said, shown.stop)
                self.assertEqual((shown.plan, len(shown.lines)), (None, 3))
                self.assertIn(said, self.refused(f"desktop_{'running' if state == mw.RUNNING else 'unknown'}", lambda: self.publish(seen)))

    def test_a_file_that_can_t_be_replaced(self):
        seen = self.look()
        replace, calls = mw.os.replace, []

        def busy_after(n):
            def once(a, b):
                if str(b).endswith(".tmdl"):
                    calls.append(b)
                    if len(calls) > n:
                        raise PermissionError()
                replace(a, b)
            return once
        with mock.patch.object(mw.os, "replace", busy_after(0)):
            self.assertIn("nothing was written", self.refused("in_use", lambda: self.publish(seen)))
        calls.clear()
        with mock.patch.object(mw.os, "replace", busy_after(1)):
            done = self.publish(self.look())
        self.assertLess(done.count, done.of)
        self.assertFalse(done.holds)
        self.put_back()                                                    # what got there goes back, and the file it never got to is left alone
        self.assertEqual(files_of(self.folder), self.at_first)

    def test_changed_since_it_was_signed_is_left_out_with_why(self):
        path = self.folder / next(f.file for f in self.look().plan.files if any(e.key == pm.key_of(next(g for g in pm.GAPS if g[2] == "amount")) for e in f.edits))
        text = path.read_bytes()
        at = text.index(b"column amount")
        path.write_bytes(text[:at] + text[at:].replace(b"dataType: ", b"dataType:  ", 1).replace(b"dataType:  double", b"dataType: int64", 1))
        found = self.look()
        if path.read_bytes() == text:
            self.fail("test setup: nothing changed")
        self.assertEqual([(x.name, x.why) for x in found.left_out], [("amount", "Changed since it was signed. Sign it again.")])
        self.assertNotIn("amount", [x.name for x in found.lines])


class PutBack(Publishes):
    def test_byte_for_byte_and_every_signature_stays(self):
        self.publish()
        ledger = (self.project.root / "governance/signoffs.jsonl").read_bytes()
        seen = self.look_back()
        self.assertEqual(({x.name for x in seen.lines}, {x.after for x in seen.lines}), (set(SIGNED), {""}))
        done = self.put_back(seen)
        self.assertEqual((done.count, done.holds, files_of(self.folder)), (3, True, self.at_first))
        self.assertEqual((self.project.root / "governance/signoffs.jsonl").read_bytes(), ledger)
        with self.person():
            self.assertEqual((dp.waiting(ds.load(self.project)), dp.waiting(ds.load(self.project), again=True)), (0, 3))       # only when somebody asks for them again
            self.assertEqual((dp.to_publish(self.project).waiting, dp.to_publish(self.project, again=True).waiting), (0, 3))

    def test_twice(self):
        self.publish()
        seen = self.look_back()
        self.put_back(seen)
        self.assertEqual(self.refused("already", lambda: self.put_back(seen)), dp.PUT_BACK_ALREADY)
        again = self.look_back()
        self.assertEqual((again.stop, again.plan), (dp.NOTHING_TO_PUT_BACK, None))

    def test_after_somebody_changed_the_file(self):
        changed = self.a_file()
        self.publish()
        seen = self.look_back()
        self.touch(changed)
        self.assertEqual(self.refused("file_changed", lambda: self.put_back(seen)), dp.CHANGED_SINCE)
        now = self.look_back()
        self.assertEqual((now.stop, now.plan, self.look().last.why_not), (dp.CHANGED_SINCE, None, dp.CHANGED_SINCE))

    def test_published_again_only_when_asked(self):
        """What was taken out on purpose never goes in again by itself."""
        self.publish()
        self.put_back()
        found = self.look()
        self.assertEqual((found.lines, found.taken_out, found.plan), ([], 3, None))
        asked = self.look(again=True)
        self.assertEqual((len(asked.lines), asked.taken_out), (3, 0))
        self.assertEqual(self.publish(asked).count, 3)
        self.assertEqual(self.look_back().last.count, 3)

    def test_desktop_open(self):
        self.publish()
        self.desktop = mw.RUNNING
        self.assertIn("Close it", self.look_back().stop)

    def test_a_damaged_copy(self):
        self.publish()
        next((self.project.root / "backups/model").rglob("*.tmdl")).write_bytes(b"something else")
        found = self.look_back()
        self.assertEqual((found.stop, found.plan), (dp.DAMAGED, None))


class NothingElse(Publishes):
    """The files of the real model, and any other, can't be reached."""

    def planned(self) -> dp.Look:
        return self.look()

    def test_another_project_or_folder(self):
        for project, folder in ((Project(ROOT), ROOT / "powerbi/FEC.SemanticModel"), (Project(ROOT), self.folder), (self.project, ROOT / "powerbi/FEC.SemanticModel"),
                                (self.project, self.project.root / "powerbi/FEC.SemanticModel"), (self.project, self.project.root / "powerbi/../powerbi/FEC.SemanticModel"),
                                (self.project, self.project.root), (self.project, None)):
            with self.subTest(str(folder)):
                self.assertIsNotNone(dp._not_there(project, folder))
        self.assertIsNone(dp._not_there(self.project, self.folder))

    def test_a_list_about_another_model(self):
        """Made up by a program: the folder and the project in it point at the real one."""
        for change in ({"folder": ROOT / "powerbi/FEC.SemanticModel"}, {"project": Project(ROOT)}):
            seen = self.look()
            for name, value in change.items():
                setattr(seen.plan, name, value)
            with self.subTest(list(change)), self.assertRaises(NotHere):
                self.publish(seen)

    def test_a_made_up_path(self):
        for file in ("../../../outside.tmdl", "C:/outside.tmdl", "definition/../../x.tmdl", "definition/.pbi/x.tmdl"):
            seen = self.look()
            seen.plan.files[0].file = file
            with self.subTest(file), self.assertRaises(dp.NotDone):
                self.publish(seen)
            self.assertEqual(files_of(self.folder), self.at_first)

    def swapped(self, place: Path, when) -> None:
        """The folder becomes a link to another one with the same files, and back again afterwards."""
        aside = self.project.root / "aside"
        other = self.project.root / "elsewhere"
        shutil.copytree(place, other)
        before = files_of(other)
        seen = self.look()

        def swap():
            place.rename(aside)
            link(place, other)
        try:
            with self.assertRaises((dp.NotDone, NotHere)):
                when(seen, swap)
        finally:
            if model_files.is_link(place):
                unlink(place)
                aside.rename(place)
        self.assertEqual(files_of(other), before, "something was written through the link")
        shutil.rmtree(other)
        self.assertEqual(files_of(self.folder), self.at_first)

    def test_a_folder_that_becomes_a_link_after_the_look(self):
        for place in (self.folder, self.folder.parent, self.folder / "definition/tables"):
            with self.subTest(place.name):
                self.swapped(place, lambda seen, swap: (swap(), self.publish(seen)))

    def test_a_folder_that_becomes_a_link_in_the_middle(self):
        """After every check, and right before the first file is replaced."""
        for place in (self.folder, self.folder.parent, self.folder / "definition/tables"):
            def when(seen, swap):
                part = mw._is_still
                asked = []

                def and_then(plan, f):
                    found = part(plan, f)
                    asked.append(f)
                    if len(asked) == len(plan.files):
                        swap()
                    return found
                with mock.patch.object(mw, "_is_still", and_then):
                    self.publish(seen)
            with self.subTest(place.name):
                self.swapped(place, when)

    def test_a_copy_that_this_process_didn_t_make(self):
        with mock.patch.object(practice, "_MADE", set()):
            with self.person():
                with self.assertRaises(Exception):
                    dp.write(self.project, self.look())
        self.assertEqual(files_of(self.folder), self.at_first)


@mock.patch.dict(ROLES, {"cs-viewers": "Viewer", "cs-admins": "Admin"})
class WhoMay(Publishes):
    def test_only_the_owner_of_the_model(self):
        for who in ("analyst", "viewer", "admin"):
            with self.subTest(who):
                found = self.look(who)
                self.assertTrue(found.cant)
                self.assertIsNone(found.plan)
                with self.assertRaises((NotHere, dr.NotSeen)):
                    self.publish(self.look(), who)
        self.assertEqual(files_of(self.folder), self.at_first)

    def test_switched_off_in_the_settings(self):
        seen = self.look()
        settings_edit.set_value(self.project.settings, "model_writeback.enabled", False)
        self.assertIn("switched off", self.look().stop)
        self.refused("off", lambda: self.publish(seen))


class TheCalls(Publishes):
    """Through the service, without signing in: the practice copy of one person."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.enterClassContext(not_a_test_run())
        cls.app = cls.enterClassContext(serving(cls.project, practice.BANNER, {"/": b""}, lambda home: cls.there.sign_in(cls.copy, home, say=lambda _: None)))

    def setUp(self):
        super().setUp()
        p = self.there.people["owner"]
        who = web_identity.Person(self.there.issuer, p.subject, p.name, ("Business Owner",), "contoso-owner", given=p.roles)
        session = self.app.session
        self.publishing = session.publishing
        self.enterContext(web_identity.during(who))
        self.enterContext(mock.patch.object(session, "_practice_only", lambda: None))
        self.enterContext(mock.patch.object(session, "_whose", lambda: "made-up session"))
        self.enterContext(mock.patch.object(session, "off", lambda: ""))

    def trail(self) -> list[tuple[str, str]]:
        return [(x["what"], x.get("why", "")) for x in map(json.loads, (self.project.root / "governance/private/trail.jsonl").read_text(encoding="utf-8").splitlines())
                if x["what"] in audit_trail.KINDS["models"][1]]

    def test_once_and_only_what_was_shown(self):
        before = len(self.trail())
        token = self.publishing.look(False)["token"]
        self.assertEqual(self.publishing.write(token)["result"], "done")
        now = files_of(self.folder)
        self.assertEqual((self.publishing.write(token)["result"], self.publishing.write("made up")["result"], files_of(self.folder)), ("used", "used", now))
        back = self.publishing.look_back()["token"]
        self.assertEqual(self.publishing.write(back)["result"], "used")            # a token to undo publishes nothing
        back = self.publishing.look_back()["token"]
        self.assertEqual(self.publishing.put_back(back)["result"], "done")
        self.assertEqual(files_of(self.folder), self.at_first)
        said = [w for w, _ in self.trail()[before:]]
        self.assertEqual([w for w in said if w not in (audit_trail.NOT_PUBLISHED, audit_trail.NOT_PUT_BACK)],
                         [audit_trail.PUBLISHING, audit_trail.PUBLISHED, audit_trail.UNDOING, audit_trail.PUT_BACK])

    def test_ten_minutes(self):
        token = self.publishing.look(False)["token"]
        shown = self.publishing._shown
        later = shown._clock() + MINUTES * 60 + 1
        with mock.patch.object(shown, "_clock", lambda: later):
            found = self.publishing.write(token)
        self.assertEqual((found["result"], files_of(self.folder)), ("old", self.at_first))

    def test_nothing_without_the_audit_trail(self):
        token = self.publishing.look(False)["token"]
        with mock.patch.object(self.app.session.sign_in.trail, "must", side_effect=audit_trail.NoTrail()):
            self.assertEqual(self.publishing.write(token)["result"], "no trail")
        self.assertEqual(files_of(self.folder), self.at_first)

    def test_looking_afterwards_ends_the_list(self):
        token = self.publishing.look(False)["token"]
        self.assertEqual(self.publishing.ended(token), {"result": "not done"})
        self.assertEqual((self.publishing.write(token)["result"], files_of(self.folder)), ("used", self.at_first))

    def test_no_path_or_text_can_be_sent(self):
        """The calls take one word each. More of them is refused before anything is read."""
        for path in (PUBLISH, UNDO, PUBLISH_LOOK):
            with self.subTest(path):
                self.assertIn(self.app.post(path, {"token": "x", "folder": str(ROOT / "powerbi")})[0], (401, 403, 422))


class TheRealProject(unittest.TestCase):
    def test_it_only_reads(self):
        before = files_of(ROOT / "powerbi")
        with serving(Project(ROOT), "", {"/": b""}) as app:
            found = app.json(PUBLISH)
            self.assertEqual((found["token"], found["cant"]), ("", dp.READS_ONLY))
            self.assertEqual({p: app.post(p, {"token": "x"})[0] for p in (PUBLISH, UNDO, PUBLISH_LOOK)}, dict.fromkeys((PUBLISH, UNDO, PUBLISH_LOOK), 403))
            self.assertNotEqual(app.ask(UNDO)[0], 200)
        self.assertEqual(files_of(ROOT / "powerbi"), before)


if __name__ == "__main__":
    unittest.main()
