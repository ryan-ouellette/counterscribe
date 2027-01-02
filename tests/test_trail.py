"""The audit trail (platform plan, commit 5): what a line may hold, what happens when it can't be written, who may read it, and that nobody can fill it up.
The people and the sign-in service are made up. The database's side of it is in test_restore.py."""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from tests import fake_decisions as fd, test_proofs, test_sign_in as ts
from tests.fake_oidc import OTHER_KEY, PEOPLE

from countersign_core import audit_trail as at, ledger, ledger_store, lineage_decision as ld, lineage_review, lineage_screens, lineage_view, practice, signing
from countersign_core.ledger_store import NoTrail
from countersign_core.project import Project

PLANTED = ("Contoso Owner", "owner@contoso.example", "made-up-1", "eyJhbGciOi.made.up", "Postcodes", "contoso-stores/Postcodes", "What was typed, by hand", "sha256:abc", "", "x" * 65)


def said(project: Project) -> list[dict]:
    return [json.loads(x) for x in at.everything(project)]


def words_of(project: Project) -> list[tuple]:
    return [(x["what"], x["who"], x.get("why", "")) for x in said(project)]


@contextlib.contextmanager
def cant_be_written(project: Project):
    """A folder where its file should be: every program is refused, whoever runs it."""
    path = project.root / at.FILE
    kept = path.read_bytes() if path.exists() else None
    path.unlink(missing_ok=True)
    path.mkdir(parents=True)
    try:
        yield
    finally:
        path.rmdir()
        if kept is not None:
            path.write_bytes(kept)


class Lines(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        (self.root / "governance").mkdir()
        (self.root / "governance/organization.yml").write_text("adapters:\n  ledger_store: jsonl\n", encoding="utf-8")
        self.project, self.now = Project(self.root), 0.0

    def file(self) -> list[str]:
        return (self.root / at.FILE).read_text(encoding="ascii").splitlines()

    def test_nothing_but_its_own_words_gets_in(self):
        fine = json.loads(at.line(at.NOT_SIGNED, "contoso-owner", "busy", entry="sha256:" + "a" * 64, count=3, since=at.now()))
        self.assertEqual(at.problem(fine), "")
        for value in (*PLANTED, None, 1.5, True, ["x"], {"x": 1}):
            for key in at.FIELDS:
                if key == "who" and value in ("made-up-1", "Postcodes"):        # a word of its form: only a signer ID is ever given here, see the test of the whole way
                    continue
                with self.subTest(key, value=value):
                    self.assertNotEqual(at.problem({**fine, key: value}), "")
        for wrong in ({**fine, "more": 1}, {"at": fine["at"]}, [], "x", {**fine, "why": "The table Postcodes changed"}, {k: v for k, v in fine.items() if k != "why"}):
            self.assertNotEqual(at.problem(wrong), "")
        with self.assertRaises(at.TrailError) as no:
            at.line(at.NOT_SIGNED, "owner@contoso.example", "busy")
        self.assertNotIn("@", str(no.exception))
        with self.assertRaises(at.TrailError):
            at.add(self.project, ['{"at": "x"}'])

    def test_a_line_that_was_cut_off_spoils_no_other(self):
        at.add(self.project, [at.line(at.SIGNED_IN, "contoso-owner")])
        with (self.root / at.FILE).open("ab") as f:
            f.write(b'{"at":"2026')
        at.add(self.project, [at.line(at.SIGNED_OUT, "contoso-owner")])
        self.assertEqual(len(self.file()), 3)
        found = at.page(self.project)
        self.assertEqual(([x["what"] for x in found["items"]], found["unreadable"]), (["Signed out", "Signed in"], 1))

    def test_many_refusals_are_a_few_lines(self):
        trail = at.Trail(self.project, lambda: self.now)
        for i in range(1000):
            self.now = i
            trail.count(at.NOT_IN, why="refused")
        self.assertEqual([x.get("count", 1) for x in said(self.project)], [1, 599, 1])
        self.assertEqual(trail.waiting(), 399)
        trail.close()
        self.assertEqual(sum(x.get("count", 1) for x in said(self.project)), 1000)
        first, many = said(self.project)[:2]
        self.assertEqual(many["since"], first["at"])
        shown = at.page(self.project)["items"][-2]
        self.assertEqual((shown["what"], shown["why"], shown["count"]), ("Refused to sign somebody in", "the answer couldn't be trusted", 599))

    def test_what_can_t_be_written_is_said_or_kept_for_later(self):
        trail = at.Trail(self.project, lambda: self.now)
        with cant_be_written(self.project):
            with self.assertRaises(NoTrail):
                trail.must(at.SIGNED_IN, "contoso-owner")
            trail.count(at.NOT_SEEN, "contoso-analyst")
            trail.count(at.NOT_SEEN, "contoso-analyst")
            trail.now_or_later(at.SIGNED_OUT, "contoso-owner")
        trail.close()
        self.assertEqual([(x["what"], x["count"]) for x in said(self.project)], [(at.NOT_SEEN, 2), (at.SIGNED_OUT, 1)])

    def test_a_page_of_fifty_a_kind_and_the_days(self):
        days = [f"2026-11-{d:02d}T10:00:00+00:00" for d in range(1, 31)]
        at.add(self.project, [at.line(w, "contoso-owner", at=d) for d in days for w in (at.SIGNED_IN, at.SIGNED_OUT, at.PROVED)])
        first, second = at.page(self.project), at.page(self.project, start="50")
        self.assertEqual((first["total"], len(first["items"]), len(second["items"])), (90, 50, 40))
        self.assertEqual((first["items"][0]["at"], second["items"][-1]["at"]), (days[-1], days[0]))
        self.assertEqual({x["what"] for x in at.page(self.project, "proofs")["items"]}, {"Proved who they are, for a decision"})
        self.assertEqual(at.page(self.project, "in", "2026-11-29T00:00:00+00:00", "2026-11-30T00:00:00+00:00")["total"], 2)
        self.assertEqual(at.page(self.project, "in", days[28], days[28])["total"], 0)                    # until just before the other
        self.assertEqual(at.page(self.project, "in", days[28])["total"], 4)
        for wrong in (("made-up",), ("", "yesterday"), ("", "2026-11-29"), ("", "2026-02-31T00:00:00+00:00"), ("", "", "2026-01-01T00:00:00-05:00"), ("", "", "", "-1"), ("", "", "", "x")):
            with self.subTest(wrong), self.assertRaises(at.NotAFilter):
                at.page(self.project, *wrong)

    def test_old_lines_go_and_a_line_says_so(self):
        then = lambda days: (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).isoformat(timespec="seconds")       # noqa: E731
        at.add(self.project, [at.line(at.SIGNED_IN, "contoso-owner", at=then(d)) for d in (400, 366, 364, 0)])
        with (self.root / at.FILE).open("ab") as f:
            f.write(b"damaged\n")
        before = self.file()
        self.assertEqual(at.remove_old(self.project, 365), (2, 3))
        self.assertEqual(self.file(), before)                              # only shown
        self.assertEqual(at.remove_old(self.project, 365, "contoso-owner", write=True), (2, 3))
        self.assertEqual(self.file()[:3], before[2:])
        self.assertEqual({k: v for k, v in json.loads(self.file()[3]).items() if k != "at"}, {"what": at.REMOVED, "who": "contoso-owner", "count": 2})

    def test_other_settings_than_the_last_time_are_one_line(self):
        trail = at.Trail(self.project)
        for _ in range(2):
            trail.started()
        self.project.settings.write_text("adapters:\n  ledger_store: jsonl\n# changed\n", encoding="utf-8")
        trail.started()
        self.assertEqual([x["what"] for x in said(self.project)], [at.SETTINGS] * 2)
        self.assertNotEqual(*(x["settings"] for x in said(self.project)))


class WithTheLedger(test_proofs.Saving):
    """The order on disk (section 3.4), in the practice copy of the tests of proofs."""

    def setUp(self):
        super().setUp()
        (self.project.root / at.FILE).unlink(missing_ok=True)

    def test_each_entry_has_its_line_and_the_line_has_its_hash(self):
        first = self.sign()
        with self.person():
            seen = lineage_review.check(self.project, dataclasses.replace(test_proofs.ls.Withdrawal(first["item"], "The team counts them by itself now")))
        self.write(seen, self.proof(seen))
        hashes = [ledger.line_hash(x.raw) for x in ledger_store.ledger_store(self.project).read_lines()]
        self.assertEqual([(x["what"], x["who"], x["entry"]) for x in said(self.project)], [(at.SIGNING, "contoso-owner", hashes[0]), (at.WITHDRAWING, "contoso-owner", hashes[1])])
        self.assertIn("Audit trail: 2 lines", self.verify()[1])

    def test_a_stop_between_the_line_and_the_entry_reads_as_never_finished(self):
        seen = self.check()
        real = at.add

        def stop(*args):
            real(*args)
            raise test_proofs.Stopped
        with mock.patch.object(at, "add", stop), self.assertRaises(test_proofs.Stopped):
            self.write(seen, self.proof(seen))
        self.nothing_was_written()
        self.assertEqual([x["what"] for x in at.page(self.project)["items"]], ["Started to sign a decision, and never finished"])
        code, words = self.verify()
        self.assertEqual(code, 0, words)
        self.assertIn("1 started and never finished", words)

    def test_without_the_trail_nothing_is_signed(self):
        seen = self.check()
        with cant_be_written(self.project), self.assertRaises(lineage_review.NotWritten) as no:
            self.write(seen, self.proof(seen))
        self.assertTrue(no.exception.trail)
        self.nothing_was_written()
        self.assertTrue(signing.verify(self.project).ledger_ok)


for name in [n for n in vars(test_proofs.Saving) if n.startswith("test_")]:
    setattr(WithTheLedger, name, None)                   # they run where they are written


class OverTheService(test_proofs.OverTheService):
    """The whole way, over the service's own addresses."""

    def lines(self, wanted: int | None = None) -> list[tuple]:
        """What somebody may not see is recorded after the answer is sent, so this may wait a moment."""
        until = time.monotonic() + 10
        while wanted and len(words_of(self.project)) < wanted and time.monotonic() < until:
            time.sleep(0.02)
        return words_of(self.project)

    def go_and_sign(self, cookie: str, confirm: dict, who: str = "owner") -> str:
        self.go(cookie, confirm, who)
        return self.send(cookie, ts.guard.SIGN, {"token": confirm["token"], "checked": True, "name": confirm["name"]})[1].get("result", "")

    def test_what_happened_from_signing_in_to_signing_out(self):
        cookie = self.enter()[0]
        self.assertEqual(self.go_and_sign(cookie, self.review(cookie)["confirm"]), "signed")
        self.app.ask("/auth/out", "POST", self.own(Cookie=cookie), body="{}")
        me = "contoso-owner"
        self.assertEqual([x for x in self.lines() if x[0] != at.LINKED], [(at.SIGNED_IN, me, ""), (at.PROVED, me, ""), (at.SIGNING, me, ""), (at.SIGNED_OUT, me, "")])

    def test_nothing_planted_reaches_it(self):
        """Names, addresses, tokens, typed text, models and tables, in every place that a request, an answer or an error could bring them from."""
        view = self.app.session.reading().view
        names = {m.name for m in view.models} | {t.row.table for m in view.models for t in m.tables}
        typed = "Typed by hand for the table Postcodes"
        cookie = self.enter()[0]
        analyst = self.enter("analyst")[0]
        for who in ("visitor", "stranger", "viewer", "admin"):
            self.enter(who)
        review = self.review(cookie, words=typed)
        self.go_and_sign(cookie, review["confirm"], "analyst")                      # somebody else proves it
        self.there.claims = lambda c: {**c, "email": "owner@contoso.example"}
        self.go_and_sign(cookie, self.review(cookie, words=typed)["confirm"])
        self.there.claims = lambda c: c
        for path in ("/api/trail", "/api/lineage/tables/Postcodes", "/api/lineage/map", "/auth/callback", "/owner@contoso.example"):
            self.app.ask(path + "?" + urlencode({"which": "Postcodes", "kind": typed, "code": self.there.tokens[0], "state": typed, "error": "access_denied"}),
                         headers={"Cookie": analyst, "User-Agent": typed, "X-Name": "Contoso Owner"})
        self.send(cookie, "/api/lineage/sign", {"token": self.there.tokens[0], "checked": True, "name": typed})
        with mock.patch.object(lineage_review, "sign", side_effect=ledger.LedgerError(typed)), contextlib.suppress(Exception):
            self.go_and_sign(cookie, self.review(cookie, words=typed)["confirm"])
        self.assertEqual(self.go_and_sign(cookie, self.review(cookie, words="The stores send these files every week")["confirm"]), "signed")
        self.there.token = lambda c: self.there.signed(c, OTHER_KEY)
        self.enter_refused()
        self.app.session.sign_in.trail.close()
        text = (self.project.root / at.FILE).read_text(encoding="ascii")
        self.assertGreater(len(text.splitlines()), 10)
        people = [x for p in PEOPLE.values() for x in (p.name, p.subject)]
        for secret in (*names, *people, *self.there.tokens, *self.there.codes, "contoso.example", "@", "Typed", "Postcodes", cookie.split("=")[1], self.there.issuer):
            self.assertNotIn(secret, text)
        for line in text.splitlines():
            self.assertEqual(at.problem(json.loads(line)), "", line)

    def enter_refused(self) -> None:
        status, headers, body = self.app.ask("/auth/in", "POST", self.own(), body=json.dumps({"back": "#/"}))
        self.assertEqual(status, 200)
        given = self.there.visit(json.loads(body)["to"], "owner")
        self.app.ask("/auth/callback?" + urlencode(given), headers={**self.NAVIGATES, "Cookie": headers["set-cookie"].split(";")[0]})

    def test_only_an_admin_finds_it(self):
        """Anybody else gets exactly what an address that doesn't exist answers, whatever they ask for, and the first question of the page doesn't mention it."""
        for who in ("owner", "analyst", "viewer", "both"):
            cookie = self.enter(who)[0]
            wanted = self.app.ask("/api/nothing", headers={"Cookie": cookie})
            for path in ("/api/trail", "/api/trail?kind=in", "/api/trail?kind=made-up&start=x", "/api/trail?first=2026-01-01&first=2"):
                found = self.app.ask(path, headers={"Cookie": cookie})
                self.assertEqual((found[0], found[2]), (wanted[0], wanted[2]))
                self.assertEqual({k: v for k, v in found[1].items() if k != "date"}, {k: v for k, v in wanted[1].items() if k != "date"})
            self.assertNotIn("trail", self.get("/api/session", cookie)[1]["sign_in"])
        self.assertEqual(self.get("/api/trail")[0], 401)
        self.assertIn((at.NOT_SEEN, "contoso-analyst", ""), self.lines(10))
        admin = self.enter("admin")[0]
        self.assertTrue(self.get("/api/session", admin)[1]["sign_in"]["trail"])
        status, found = self.get("/api/trail", admin)
        self.assertEqual((status, found["items"][0]["what"], found["items"][0]["who"]), (200, "Signed in", ""))
        self.assertGreater(found["waiting"], 0)
        self.assertEqual(self.get("/api/trail?kind=made-up", admin)[0], 400)
        self.assertEqual(self.app.ask("/api/trail", "POST", self.own(Cookie=admin), body="{}")[0], self.app.ask("/api/nothing", "POST", self.own(Cookie=admin), body="{}")[0])

    def test_something_hidden_is_recorded_and_something_that_isn_t_there_is_not(self):
        fd.put(self.project, "access.models", practice.ACCESS)
        cookie = self.enter("analyst")[0]
        self.get("/api/lineage/models", cookie)
        seen, every = [], self.app.session._everything()
        for start in ("models", "decisions"):
            seen += [x["id"] for x in self.get(f"/api/lineage/{start}", cookie)[1].get("items", [])]
        for model in list(seen):
            seen += [t["id"] for t in self.get(f"/api/lineage/tables?model={model}", cookie)[1]["items"]]
        view = lineage_view.build(self.app.session._newest.state.report)
        hidden = next(i for m in view.models for t in m.tables if (i := lineage_screens.table_id(m.scanned, t.row)) not in seen)
        self.assertIn(hidden, every)
        nothing = self.app.ask("/api/lineage/tables/000000000000", headers={"Cookie": cookie})
        time.sleep(0.3)
        self.assertNotIn(at.NOT_SEEN, [x[0] for x in self.lines()])
        found = self.app.ask(f"/api/lineage/tables/{hidden}", headers={"Cookie": cookie})
        self.assertEqual((found[0], found[2]), (nothing[0], nothing[2]))
        until = time.monotonic() + 10
        while at.NOT_SEEN not in [x[0] for x in self.lines()] and time.monotonic() < until:
            time.sleep(0.02)
        self.assertEqual(self.lines()[-1], (at.NOT_SEEN, "contoso-analyst", ""))
        self.assertNotIn(hidden, (self.project.root / at.FILE).read_text(encoding="ascii"))

    def test_when_it_can_t_be_written_nobody_gets_in_or_signs_and_everybody_still_reads(self):
        cookie = self.enter()[0]
        ready = self.review(cookie)["confirm"]
        with cant_be_written(self.project):
            status, headers, body = self.app.ask("/auth/in", "POST", self.own(), body=json.dumps({"back": "#/map"}))
            given = self.there.visit(json.loads(body)["to"], "analyst")
            back = self.app.ask("/auth/callback?" + urlencode(given), headers={**self.NAVIGATES, "Cookie": headers["set-cookie"].split(";")[0]})
            self.assertIn("#/sign-in/no-trail/map", back[2].decode())
            self.assertNotIn("counterscribe_session=", str(back[1].get("set-cookie")))
            self.assertEqual(self.go(cookie, ready)["state"], "no trail")
            self.assertEqual(self.send(cookie, ts.guard.SIGN, {"token": ready["token"], "checked": True, "name": ready["name"]})[1]["result"], "not proved")
            self.assertEqual(self.written(), [])
            for path in ("/api/lineage/models", "/api/lineage/map", "/api/lineage/decisions", "/api/session"):
                self.assertEqual(self.get(path, cookie)[0], 200, path)
            self.assertEqual(self.app.ask("/auth/out", "POST", self.own(Cookie=cookie), body="{}")[0], 200)
            self.assertEqual(self.get("/api/lineage/models", cookie)[0], 401)

    def test_a_proof_that_was_good_and_then_the_trail_is_gone(self):
        """Between coming back and the ledger: the entry's own line can't be written, so there is no entry either."""
        cookie = self.enter()[0]
        c = self.review(cookie)["confirm"]
        real = self.app.session._written

        def later(*args):
            with cant_be_written(self.project):
                return real(*args)
        with mock.patch.object(self.app.session, "_written", later):
            self.assertEqual(self.go_and_sign(cookie, c), "no trail")
        self.assertEqual(self.written(), [])
        self.assertEqual(self.lines()[-1], (at.NOT_SIGNED, "contoso-owner", "no_trail"))

    def test_refused_sign_ins_in_a_row(self):
        for _ in range(60):
            self.app.ask("/auth/callback?code=x&state=y", headers=self.NAVIGATES)
        self.assertEqual([x for x in self.lines() if x[0] == at.NOT_IN], [(at.NOT_IN, at.NOBODY, "again")])
        self.assertEqual(self.app.session.sign_in.trail.waiting(), 59)


for name in [n for n in vars(test_proofs.OverTheService) if n.startswith("test_")]:
    setattr(OverTheService, name, None)
assert ld.LOAD


if __name__ == "__main__":
    unittest.main()
