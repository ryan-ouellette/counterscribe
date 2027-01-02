"""One proof for a whole list, in a ledger that is in PostgreSQL (demo screens, commit 2): a refused list leaves nothing behind there either, and a backup, a restore, a move
and the anchor take a list with one proof. The same tests as for a file, and the ones that only a database can fail."""

from __future__ import annotations

import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.fake_ai import with_drafts
from tests.database import database
from tests.support import ROOT
from tests.test_batch_proof import READY, OneProofForAList, Signing

from countersign_core import anchors, backups, description_review as dr, ledger_move, postgres_store, practice, proofs, signing
from countersign_core.project import Project


class InTheDatabase(Signing):
    locals().update({name: getattr(OneProofForAList, name) for name in (
        "test_the_entries_share_one_proof", "test_a_proof_for_another_list_signs_nothing", "test_a_single_proof_never_signs_a_list_nor_the_other_way_round", "test_a_proof_used_twice",
        "test_no_proof_somebody_else_s_another_key_and_one_with_a_name", "test_one_item_that_changed_signs_none", "test_one_that_somebody_signed_in_the_meantime_signs_none",
        "test_one_signed_while_this_was_about_to_write", "test_something_else_signed_in_the_meantime_stops_nobody", "test_the_rule_for_lists_changed",
        "test_the_audit_trail_can_t_be_written")})

    @classmethod
    def a_copy(cls):
        cls.server = database()
        cls.first = cls.server.fresh()
        return with_drafts(Project(ROOT), database=cls.first)

    def start_again(self) -> None:
        """The same empty ledger, in a database of its own."""
        self.access = self.server.clone(self.first)
        postgres_store.let_go(self.project)
        postgres_store.hold(self.project, self.access)
        (self.project.root / anchors.FILE).unlink(missing_ok=True)
        self.project.settings.write_bytes(self.settings)
        for path, text in self.drafts.items():
            path.write_bytes(text)

    def verify(self, project: Project | None = None) -> tuple[int, str]:
        """sign.py verify reads another program's files. This ledger is in this process's database, so it is asked here."""
        found = signing.verify(project or self.project)
        said = f"Proofs: {found.proofs.checked} checked, each against the key that was saved with it{proofs.together(found.proofs)}"
        return int(not found.ledger_ok), said

    def rows(self) -> tuple:
        with contextlib.closing(self.server.admin(self.access.database)) as conn:
            return conn.execute("SELECT (SELECT count(*) FROM counterscribe.ledger), (SELECT count(*) FROM counterscribe.signed_definitions), (SELECT count(*) FROM counterscribe.proofs)").fetchone()

    def test_it_stops_anywhere_in_the_middle_and_nothing_is_there(self):
        """The database goes away after each of the statements in turn."""
        seen = self.check()
        real, went = postgres_store.psycopg.Connection.execute, []

        for stop in range(1, 40):
            count = [0]

            def execute(conn, *args, **more):
                if "INSERT" in str(args[0]):
                    count[0] += 1
                    if count[0] == stop:
                        conn.close()
                return real(conn, *args, **more)
            with mock.patch.object(postgres_store.psycopg.Connection, "execute", execute):
                try:
                    self.write(seen, self.proof(seen.stands_for))
                    break
                except (dr.NotWritten, dr.Changed):
                    went.append(stop)
            self.assertEqual(self.rows(), (0, 0, 0), stop)
        self.assertGreaterEqual(len(went), 4)                              # so it did stop in between
        self.assertEqual(self.rows(), (4, 4, 1))

    def test_a_backup_and_a_restore(self):
        self.sign(READY[:3])
        seen = self.one("party_code")
        self.write(seen, self.proof(seen.stands_for))
        self.assertEqual(len(anchors.plan(self.project)["keys"]), 1)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            made = backups.from_database(self.server.container, self.server.for_backup(self.access), self.project.root, Path(folder), practice=True)
            self.assertEqual((made.counts["entries"], made.counts["proofs"]), (4, 2))
            name = f"{self.access.database}_again"
            backups.restore_database(made.folder, self.server.container, self.server.admin, name)
            before = self.everything()
            postgres_store.let_go(self.project)
            postgres_store.hold(self.project, postgres_store.Access(self.access.port, name, self.access.password, trail=self.access.trail))
            self.assertEqual(self.everything(), before)
            self.assertTrue(proofs.verify(self.project).ok)


class MovedIntoADatabase(Signing):
    def test_a_file_with_a_list_goes_there_and_back(self):
        server = database()
        self.sign(READY[:3])
        found = ledger_move.source(self.project)
        before = (self.project.root / "governance/signoffs.jsonl").read_bytes()
        with contextlib.closing(server.admin(server.fresh().database)) as conn, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            ledger_move.copy(found, conn)
            ledger_move.compare(found, conn)
            self.assertEqual(ledger_move.export(conn, Path(folder) / "out.jsonl"), before)


del Signing, OneProofForAList                                # so their own tests don't run a second time here

if __name__ == "__main__":
    unittest.main()
