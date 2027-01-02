"""One proof for a whole list (demo screens, commit 2): what it holds for, everything it doesn't, that a refused list leaves nothing behind, and what
verify, a backup and the anchor make of it later. Written before the code. The people and the sign-in service are made up (tests/fake_oidc.py)."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import fake_decisions as fd
from tests.fake_ai import with_drafts
from tests.fake_oidc import OTHER_KEY, PEOPLE, FakeOidc
from tests.support import ROOT
from tests.test_practice import not_a_test_run

import sign  # noqa: E402  (scripts)

from countersign_core import (anchors, audit_trail, backups, description_review as dr, description_screens as ds, kept, ledger, ledger_store, lineage_review, model_drafting as md,
                              practice, practice_model as pm, proofs, settings_edit, signing, snapshots, web_identity)
from countersign_core.project import Project

ROLES = {"cs-owners": "Business Owner", "cs-analysts": "Business Analyst"}
GAP = {g[2]: ds.item_id(pm.key_of(g)) for g in pm.GAPS}
READY = ["interest_group", "support_oppose", "amount", "Share of Spending Opposing"]
GUESSES = ["party_code", "purpose", "payee_name", "transaction_id"]
PART = "made-up-part"


class Signing(unittest.TestCase):
    """A practice copy that the made-up people sign in to, with the eight drafts, and nothing signed."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(not_a_test_run())
        cls.there = cls.enterClassContext(FakeOidc())
        cls.copy = cls.enterClassContext(cls.a_copy())
        cls.project = cls.copy.project
        app = cls.there.sign_in(cls.copy, "http://127.0.0.1:1", say=lambda _: None)
        for who in ("owner", "analyst", "both"):                           # so the list of people knows them
            address, trip = app.start("#/", "")
            app.come_back(cls.there.visit(address, who), trip)
        cls.settings = cls.project.settings.read_bytes()
        cls.drafts = {p: p.read_bytes() for p in (cls.project.drafts_dir / "powerbi").rglob("*.yml")}

    @classmethod
    def a_copy(cls):
        return with_drafts(Project(ROOT))

    def setUp(self):
        self.start_again()

    def start_again(self) -> None:
        (self.project.root / "governance/signoffs.jsonl").write_bytes(b"")
        for folder in kept.FOLDERS.values():
            shutil.rmtree(self.project.root / folder, ignore_errors=True)
        (self.project.root / anchors.FILE).unlink(missing_ok=True)
        self.project.settings.write_bytes(self.settings)
        for path, text in self.drafts.items():
            path.write_bytes(text)

    def person(self, who: str = "owner"):
        p = PEOPLE[who]
        signer = web_identity.find(self.project, self.there.issuer, p.subject)
        return web_identity.during(web_identity.Person(self.there.issuer, p.subject, p.name, tuple(ROLES[r] for r in p.roles), signer, given=p.roles))

    def check(self, names: list[str] = READY, ticked: list[str] = (), who: str = "owner", together: bool = True, fine: bool = True) -> dr.Checked:
        with self.person(who):
            found = dr.check(self.project, [GAP[n] for n in names], [GAP[n] for n in ticked], together=together)
        if fine:
            self.assertEqual(found.problems, [])
        return found

    def one(self, name: str = "amount") -> dr.Checked:
        return self.check([name], [name] if name in GUESSES else [], together=False)

    def proof(self, stands_for, who: str = "owner", claims=None) -> proofs.Proof:
        said = self.there.claims_of(who, proofs.nonce(stands_for, PART), "openid")
        return proofs.Proof(self.there.signed({**said, **(claims or {})}), self.there.keys[0], PART)

    def write(self, seen: dr.Checked, proof, who: str = "owner") -> list[dict]:
        with self.person(who):
            return dr.sign(self.project, seen, proof)

    def sign(self, names: list[str] = READY, ticked: list[str] = ()) -> list[dict]:
        seen = self.check(names, ticked)
        return self.write(seen, self.proof(seen.stands_for))

    def everything(self) -> tuple:
        """The ledger, the definitions and the proofs, as they are kept."""
        store = ledger_store.ledger_store(self.project)
        return ([x.raw for x in store.read_lines()], *({n: kept.kept(self.project, what).read(n) for n in kept.kept(self.project, what).names()} for what in (kept.DEFINITIONS, kept.PROOFS)))

    @contextlib.contextmanager
    def nothing_changes(self):
        before = self.everything()
        yield
        self.assertEqual(self.everything(), before)

    def refuses(self, seen: dr.Checked, proof, who: str = "owner", project: Project | None = None) -> None:
        with self.nothing_changes(), self.assertRaises((dr.NotWritten, dr.Changed, ledger.LedgerError)):
            self.write(seen, proof, who)

    def edit(self, name: str, text: str) -> None:
        path = md.draft_path(self.project, pm.KEY, pm.key_of(next(g for g in pm.GAPS if g[2] == name)))
        said = path.read_text(encoding="utf-8")
        old = md.load_saved(path)["description"]
        words = old.split()[:3]
        self.assertIn(" ".join(words), said)
        path.write_text(said.replace(" ".join(words), text, 1), encoding="utf-8")

    def verify(self, project: Project | None = None) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch("sys.argv", ["sign.py", "verify", "--in", str((project or self.project).root)]), self.assertRaises(SystemExit) as ended:
            sign.main()
        return ended.exception.code or 0, out.getvalue()


class TheNumber(unittest.TestCase):
    """What the sign-in service is asked to put in its token, alone."""
    LIST = [{"action": "sign", "item": f"pbi:m:column:T:{i}", "fingerprint": "sha256:" + str(i) * 64, "signer": "contoso-owner", "signer_role": "Business Owner"} for i in range(1, 4)]

    def number(self, entries: list[dict], batch: bool = True) -> str:
        entries = [{**e, **({"batch_id": "batch:" + "0" * 16, "batch_size": len(entries)} if batch else {})} for e in entries]
        return proofs.nonce(proofs.stands_for(entries), PART)

    def test_any_difference_is_another_number(self):
        a, b, c = self.LIST
        d = {**a, "item": "pbi:m:column:T:4"}
        told = {"as it is": [a, b, c], "one missing": [a, b], "one extra": [a, b, c, d], "one twice": [a, b, b], "another order": [b, a, c], "another item": [a, b, d],
                "another text": [a, b, {**c, "fingerprint": "sha256:" + "9" * 64}], "another role": [a, b, {**c, "signer_role": "Product Owner"}],
                "another signer": [a, b, {**c, "signer": "contoso-analyst"}], "withdrawn": [a, b, {**c, "action": "revoke"}], "one added back by hand": [a, b, {**c, "batch_exception": True}],
                "another added back": [{**a, "batch_exception": True}, b, c]}
        numbers = {k: self.number(v) for k, v in told.items()}
        self.assertEqual(len(set(numbers.values())), len(told))
        self.assertEqual(self.number([a, b, c]), numbers["as it is"])

    def test_a_list_of_one_isn_t_a_single_signature(self):
        one = self.LIST[:1]
        self.assertNotEqual(self.number(one), self.number(one, batch=False))

    def test_a_single_one_has_the_number_it_always_had(self):
        """Written down, so a change to it is seen: every proof saved before would stop holding."""
        said = {"action": "sign", "item": "lineagegap:made-up", "fingerprint": "sha256:" + "a" * 64, "reason": "", "signer": "contoso-owner", "signer_role": "Business Owner", "expires_on": ""}
        self.assertEqual(proofs.nonce(said, "x"), "0685b6b5d7c8bee2583422886f60925bd0f7117f94bf02cc2f91a44790224a7d")
        self.assertEqual(proofs.nonce(proofs.stands_for([said]), "x"), proofs.nonce(said, "x"))


class OneProofForAList(Signing):
    # ---- what is written

    def test_the_entries_share_one_proof(self):
        def lines():
            return sum(f'"{audit_trail.SIGNING}"' in x for x in audit_trail.everything(self.project))
        before = lines()
        entries = self.sign()
        self.assertEqual(lines(), before + 4)                              # one for each, as for a single one
        self.assertEqual([e["item"] for e in entries], [pm.key_of(next(g for g in pm.GAPS if g[2] == n)) for n in READY])
        for shared in ("signer", "signer_role", "identity", "proved_at", "proof", "signed_at", "batch_id", "batch_size", "schema"):
            self.assertEqual(len({str(e[shared]) for e in entries}), 1, shared)
        self.assertEqual((entries[0]["schema"], entries[0]["batch_size"], len({e["fingerprint"] for e in entries})), (4, 4, 4))
        self.assertEqual(len(self.everything()[2]), 1)
        found = signing.verify(self.project).proofs
        self.assertEqual((found.ok, found.checked, found.sign_ins, found.unused, sum(found.keys.values())), (True, 4, 1, 0, 1))
        code, said = self.verify()
        self.assertEqual(code, 0, said)
        self.assertIn("Proofs: 4 checked, each against the key that was saved with it (1 sign-in: a list signed together has one)", said)

    def test_one_added_back_by_hand_says_so(self):
        entries = self.sign([*READY, "purpose"], ["purpose"])
        self.assertEqual([e.get("batch_exception", False) for e in entries], [False] * 4 + [True])
        self.assertEqual(self.verify()[0], 0)

    def test_a_list_and_single_ones_side_by_side(self):
        seen = self.one("amount")
        self.write(seen, self.proof(seen.stands_for))
        self.sign(["interest_group", "support_oppose"])
        seen = self.one("party_code")
        self.write(seen, self.proof(seen.stands_for))
        found = signing.verify(self.project).proofs
        self.assertEqual((found.ok, found.checked, found.sign_ins), (True, 4, 3))
        self.assertEqual(self.verify()[0], 0)

    # ---- a proof for another list, each for one reason

    def test_a_proof_for_another_list_signs_nothing(self):
        seen = self.check([*READY, "purpose"], ["purpose"])
        said = seen.stands_for
        other = self.check(["party_code"], ["party_code"]).stands_for[0]
        for why, wrong in {"one missing": said[:-1], "one extra": [*said, other], "one changed": [{**said[0], "fingerprint": "sha256:" + "0" * 64}, *said[1:]],
                           "one twice": [*said, said[-1]], "twice in the place of another": [said[1], *said[1:]], "another order": [said[1], said[0], *said[2:]],
                           "added back by hand, and the proof doesn't say so": [*said[:-1], {**said[-1], "batch_exception": ""}],
                           "the proof says so of another one": [{**said[0], "batch_exception": "true"}, *said[1:]], "another role": [{**x, "signer_role": "Product Owner"} for x in said]}.items():
            with self.subTest(why):
                self.assertNotEqual(wrong, said)
                self.refuses(seen, self.proof(wrong))

    def test_a_single_proof_never_signs_a_list_nor_the_other_way_round(self):
        alone, together = self.one("amount"), self.check(["amount"])
        self.refuses(together, self.proof(alone.stands_for))
        self.refuses(alone, self.proof(together.stands_for))
        self.refuses(self.check(), self.proof(alone.stands_for))

    def test_a_proof_used_twice(self):
        seen = self.check(READY[:2])
        proof = self.proof(seen.stands_for)
        self.write(seen, proof)
        self.refuses(seen, proof)
        self.refuses(self.check(READY[2:]), proof)
        entries = [json.loads(x) for x in self.everything()[0]]
        again = [(i, e) for i, e in enumerate([*entries, *({**e, "batch_id": "batch:" + "1" * 16} for e in entries)], 1)]
        self.assertTrue(any("proof" in p for p in ledger.entry_problems(again)))

    def test_no_proof_somebody_else_s_another_key_and_one_with_a_name(self):
        seen = self.check()
        self.refuses(seen, None)
        self.refuses(seen, self.proof(seen.stands_for, "analyst"))
        good = self.proof(seen.stands_for)
        self.refuses(seen, proofs.Proof(self.there.signed(good.claims(), OTHER_KEY), good.key, PART))
        self.refuses(seen, self.proof(seen.stands_for, claims={"name": "Contoso Owner"}))

    # ---- what changed between the proof and the writing

    def test_one_item_that_changed_signs_none(self):
        seen = self.check()
        proof = self.proof(seen.stands_for)
        self.edit("amount", "Another text that somebody typed about")
        with self.nothing_changes(), self.assertRaises(dr.Changed) as no:
            self.write(seen, proof)
        (one,), rest = no.exception.items, no.exception.rest
        self.assertEqual((one.line.name, one.what, one.old, rest), ("amount", dr.DRAFT, seen.items[READY.index("amount")].after, ()))

    def test_one_that_somebody_signed_in_the_meantime_signs_none(self):
        seen, alone = self.check(), self.one("amount")
        proof = self.proof(seen.stands_for)
        self.write(alone, self.proof(alone.stands_for))
        with self.nothing_changes(), self.assertRaises(dr.Changed) as no:
            self.write(seen, proof)
        self.assertEqual([(d.line.name, d.what, d.old) for d in no.exception.items], [("amount", dr.SIGNED, "")])

    def test_one_signed_while_this_was_about_to_write(self):
        """Another program gets in after the last look and before the lock."""
        seen, alone = self.check(), self.one("amount")
        proof, real, done = self.proof(seen.stands_for), ledger.append, []

        def late(*args, **more):
            if not done:
                done.append(True)
                self.write(alone, self.proof(alone.stands_for))
            return real(*args, **more)
        with mock.patch.object(ledger, "append", late), self.assertRaises(dr.Changed):
            self.write(seen, proof)
        self.assertEqual([json.loads(x)["item"] for x in self.everything()[0]], [alone.items[0].key])

    def test_something_else_signed_in_the_meantime_stops_nobody(self):
        """Another decision moves the ledger's head. The list is the same, so its proof still holds, under an ID of its own."""
        seen = self.check()
        proof = self.proof(seen.stands_for)
        with self.person():
            other = lineage_review.check(self.project, fd.wish("door-counts"))
            lineage_review.sign(self.project, other, self.proof(other.stands_for, claims={"auth_time": int(__import__("time").time()) - 20}))
        self.assertEqual(len(self.write(seen, proof)), 4)
        self.assertEqual(self.verify()[0], 0)

    def test_the_rule_for_lists_changed(self):
        for name, value in (("signing.bulk.enabled", False), ("signing.bulk.roles", ["Product Owner"]), ("signing.bulk.max_items", 3)):
            with self.subTest(name):
                self.start_again()
                seen = self.check()
                settings_edit.set_value(self.project.settings, name, value)
                self.refuses(seen, self.proof(seen.stands_for))

    def test_the_ledger_stops_answering_between_the_proof_and_the_writing(self):
        seen = self.check()
        proof = self.proof(seen.stands_for)
        store = type(ledger_store.ledger_store(self.project))
        with self.nothing_changes():
            for down in (ledger_store.LedgerDown, ledger_store.LedgerBusy):
                with self.subTest(down.__name__), mock.patch.object(store, "append", side_effect=down()), self.assertRaises(dr.NotWritten):
                    self.write(seen, proof)
        self.assertEqual(len(self.write(seen, proof)), 4)                  # the same proof, because nothing was written with it

    def test_the_audit_trail_can_t_be_written(self):
        seen = self.check()
        with mock.patch.object(audit_trail, "add", side_effect=audit_trail.NoTrail()), self.assertRaises(dr.NotWritten) as no:
            self.write(seen, self.proof(seen.stands_for))
        self.assertTrue(no.exception.trail)
        self.assertEqual(self.everything()[0], [])

    def test_a_list_has_no_item_twice_and_isn_t_empty(self):
        for names in ([], ["amount", "amount"]):
            with self.subTest(names):
                found = self.check(names, fine=False)
                self.assertTrue(found.problems)
                self.assertRaises((dr.NotWritten, dr.Changed, ledger.LedgerError), self.write, found, None)

    # ---- later

    def tampered(self, change) -> tuple[bool, list[str]]:
        """What verify says once change() had the ledger's entries, chained again as somebody who can write files would do it."""
        entries = [json.loads(x) for x in self.everything()[0]]
        before = (self.project.root / "governance/signoffs.jsonl").read_bytes()
        changed = change(copy.deepcopy(entries))
        head = ledger.GENESIS
        for e in changed:
            e.pop("prev", None)
        if changed and len({e.get("batch_id") for e in changed}) == 1 and changed[0].get("batch_id"):
            for e in changed:
                e.update(batch_id=ledger.batch_id(head, changed), batch_size=len(changed))
        raws, _ = ledger.chained_lines(head, changed)
        path = self.project.root / "governance/signoffs.jsonl"
        path.write_bytes(b"".join(r.encode() + b"\n" for r in raws))
        try:
            found = signing.verify(self.project).proofs
            return found.ok, found.wrong
        finally:
            path.write_bytes(before)

    def test_take_one_away_add_one_or_change_one_and_all_of_them_fail(self):
        self.sign(READY[:3])
        self.assertEqual(self.tampered(lambda e: e), (True, []))
        more = {**json.loads(self.everything()[0][0]), "item": pm.key_of(pm.GAPS[0])}
        for why, change, left in (("one away", lambda e: e[:2], 2), ("one added", lambda e: [*e, dict(more)], 4), ("one changed", lambda e: [{**e[0], "fingerprint": "sha256:" + "1" * 64}, *e[1:]], 3),
                                  ("another order", lambda e: [e[1], e[0], e[2]], 3), ("added back by hand", lambda e: [{**e[0], "batch_exception": True}, *e[1:]], 3),
                                  ("made single ones", lambda e: [{k: v for k, v in x.items() if k not in ledger.BATCH_FIELDS} for x in e], 3)):
            with self.subTest(why):
                ok, wrong = self.tampered(change)
                self.assertFalse(ok)
                self.assertEqual(len(wrong), left, wrong)

    def test_the_count_is_part_of_it(self):
        entries = self.sign(READY[:3])
        proof = proofs._read(next((self.project.root / proofs.FOLDER).glob("*")).read_bytes())
        self.assertEqual(proofs.problems(self.project, entries, proof), [])
        for size in (2, 4):
            self.assertEqual(proofs.problems(self.project, [{**e, "batch_size": size} for e in entries], proof), ["it was made for something else"])

    def test_without_its_proof_or_with_a_changed_one_none_of_them_counts(self):
        self.sign()
        file = next((self.project.root / proofs.FOLDER).glob("*"))
        before = file.read_bytes()
        file.write_bytes(before.replace(b'"part"', b'"Part"'))
        self.assertEqual(len(signing.verify(self.project).proofs.wrong), 4)
        file.unlink()
        found = signing.verify(self.project).proofs
        self.assertEqual((len(found.missing), found.checked, found.sign_ins), (4, 0, 0))
        with self.person():
            groups = [ds.group_of(s, k) for s in [ds.load(self.project)] for k in s.models.items if k in {pm.key_of(g) for g in pm.GAPS}]
        self.assertNotIn(ds.WAITING, groups)
        file.write_bytes(before)
        with self.person():
            s = ds.load(self.project)
        self.assertEqual(sum(ds.group_of(s, k) == ds.WAITING for k in s.models.items), 4)

    def test_a_stop_after_the_proof_leaves_no_entry(self):
        class Stopped(BaseException):
            pass
        seen = self.check()
        for where, name in ((proofs, "save"), (snapshots, "write_snapshot"), (audit_trail, "add")):
            with self.subTest(name):
                self.start_again()
                real = getattr(where, name)

                def stop(*args, **more):
                    real(*args, **more)
                    raise Stopped
                with mock.patch.object(where, name, stop), self.assertRaises(Stopped):
                    self.write(seen, self.proof(seen.stands_for))
                self.assertEqual(self.everything()[0], [])
                found = signing.verify(self.project).proofs
                self.assertEqual((found.ok, found.unused), (True, 1))      # a proof that nothing uses is harmless

    # ---- kept elsewhere

    def test_backed_up_restored_and_anchored(self):
        self.sign(READY[:3])
        seen = self.one("party_code")
        self.write(seen, self.proof(seen.stands_for))
        said = anchors.plan(self.project)
        self.assertEqual((said["entries"], len(said["keys"])), (4, 1))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            made = backups.from_files(self.project, Path(folder) / "backups")
            self.assertEqual((made.counts["entries"], made.counts["proofs"]), (4, 2))
            back = Path(folder) / "back"
            backups.restore_files(made.folder, back)
            (back / "governance/organization.yml").write_bytes(self.settings)
            self.assertEqual((back / "governance/signoffs.jsonl").read_bytes(), (self.project.root / "governance/signoffs.jsonl").read_bytes())
            found = proofs.verify(Project(back))
            self.assertEqual((found.ok, found.checked, found.sign_ins), (True, 4, 2))


if __name__ == "__main__":
    unittest.main()
