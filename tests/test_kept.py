"""What a ledger entry points at is kept beside the ledger, exactly, and a new entry can follow somebody else's (platform plan, commit 3)."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.support import ROOT
from tests.test_ledger_store import entry

from countersign_core import kept, ledger, settings_edit
from countersign_core.ledger_store import JsonlLedgerStore, LedgerStoreError
from countersign_core.project import Project
from countersign_core.settings import SettingsError


class Temp(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))


class Kept(Temp):
    def setUp(self):
        super().setUp()
        (self.root / "governance").mkdir()
        shutil.copy2(ROOT / "governance" / "organization.yml", self.root / "governance")
        self.project = Project(self.root)

    def test_the_same_bytes_come_back_and_nothing_replaces_them(self):
        for what in kept.FOLDERS:
            place = kept.kept(self.project, what)
            self.assertEqual(place.names(), [])
            for data in (b"{}", "Žluťoučký, 東京, a line\nbreak and \"quotes\"; DROP TABLE x --".encode(), b"x" * 200_000):
                name = hashlib.sha256(data).hexdigest()
                with self.subTest(what=what, size=len(data)):
                    self.assertIsNone(place.read(name))
                    place.add(name, data)
                    place.add(name, data)                    # again is fine
                    self.assertEqual(place.read(name), data)
                    with self.assertRaisesRegex(kept.KeptError, "altered"):
                        place.add(name, data + b" ")
                    self.assertEqual(place.read(name), data)
                    self.assertTrue((self.root / place.shown(name)).is_file())
            self.assertEqual(len(place.names()), 3)

    def test_a_name_can_t_lead_anywhere_else(self):
        place = kept.kept(self.project, kept.PROOFS)
        for name in ("", "../signoffs", "A" * 64, "a" * 63, "a" * 64 + "\n"):
            for call in (lambda: place.read(name), lambda: place.add(name, b"x")):
                with self.subTest(name), self.assertRaises(kept.KeptError):
                    call()

    def test_a_store_that_isn_t_built_never_falls_back_to_files(self):
        for value in ("postgres", "nowhere"):
            settings_edit.set_value(self.project.settings, "adapters.ledger_store", value)
            with self.subTest(value), self.assertRaises((SettingsError, LedgerStoreError)):
                kept.kept(self.project, kept.DEFINITIONS)


class Again(Temp):
    """ledger.append for whoever compares by decision: the entries are worked out again only when somebody else wrote since."""

    def setUp(self):
        super().setUp()
        self.store = JsonlLedgerStore(self.root / "signoffs.jsonl")
        ledger.append(self.store, [entry("metric:first")], ledger.GENESIS)
        self.planned = self.store.head()

    def items(self) -> list[str]:
        return [e["item"] for e in ledger.entries(self.store)]

    def test_it_isn_t_asked_when_nobody_else_wrote(self):
        ledger.append(self.store, [entry("metric:mine")], self.planned, again=lambda: self.fail("asked"))
        self.assertEqual(self.items(), ["metric:first", "metric:mine"])

    def test_the_new_entry_follows_somebody_else_s(self):
        ledger.append(self.store, [entry("metric:theirs")], self.planned)
        order = []

        def again():
            order.append(self.items())                       # what is in the ledger while no other program can write
            return [entry("metric:mine")]
        written, = ledger.append(self.store, [entry("metric:mine")], self.planned, lambda _: order.append("first"), again)
        self.assertEqual(order, [["metric:first", "metric:theirs"], "first"])
        self.assertEqual(self.items(), ["metric:first", "metric:theirs", "metric:mine"])
        self.assertEqual(ledger.line_hash(self.store.read_lines()[1].raw), written["prev"])
        self.assertEqual(ledger.lines_problems(self.store.read_lines()), [])

    def test_nothing_is_written_when_it_says_no(self):
        ledger.append(self.store, [entry("metric:theirs")], self.planned)
        before = self.store.path.read_bytes()

        def again():
            raise RuntimeError("something changed")
        with self.assertRaisesRegex(RuntimeError, "something changed"):
            ledger.append(self.store, [entry("metric:mine")], self.planned, lambda _: self.fail("saved"), again)
        self.assertEqual(self.store.path.read_bytes(), before)
        ledger.append(self.store, [entry("metric:mine")], self.store.head())             # and nobody is locked out after it

    def test_finished_lines_always_need_their_head(self):
        raws, _ = ledger.chained_lines(self.planned, [entry("metric:mine")])
        with self.assertRaisesRegex(ledger.LedgerError, "need the head"):
            self.store.append(raws, None)
        with self.assertRaisesRegex(ledger.LedgerError, "chain broken"):                 # and one that follows the wrong entry is refused without it
            self.store.append(lambda lines: ledger.chained_lines(ledger.GENESIS, [entry("metric:mine")])[0], None)
        self.assertEqual(self.items(), ["metric:first"])


if __name__ == "__main__":
    unittest.main()
