"""settings_edit reads with PyYAML's faster reader. It must find every key and value where the slow one finds it, or a test would edit the wrong text."""

from __future__ import annotations

import itertools
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tests import support
from tests.support import MODEL_FIXTURE, ROOT, ScanProject, demo_copy, read_once

from countersign_core import model_files, settings_edit


def places(node: yaml.Node, path: tuple = ()) -> dict[tuple, tuple]:
    """Everything settings_edit asks of a node, for the node and all inside it."""
    own = (type(node).__name__, node.tag, node.start_mark.index, node.start_mark.line, node.start_mark.column, settings_edit._end(node))
    if isinstance(node, yaml.ScalarNode):
        return {path: (*own, node.end_mark.line, node.value, bool(node.style))}
    pairs = [(f"{k.value}:{n}" if isinstance(k, yaml.ScalarNode) else n, k, v) for n, (k, v) in enumerate(node.value)] if isinstance(node, yaml.MappingNode) else []
    found = {path: (*own, bool(node.flow_style))}
    for name, key, value in pairs:
        found |= places(key, (*path, name, "key")) | places(value, (*path, name))
    for n, value in enumerate(node.value if isinstance(node, yaml.SequenceNode) else []):
        found |= places(value, (*path, n))
    return found


class SamePlaces(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "organization.yml"

    def same(self, text: str, what: str) -> int:
        slow, fast = (places(yaml.compose(text, Loader=loader)) for loader in (yaml.SafeLoader, yaml.CSafeLoader))
        self.assertEqual(slow, fast, what)
        self.assertEqual(yaml.load(text, Loader=yaml.SafeLoader), yaml.load(text, Loader=yaml.CSafeLoader), what)
        return len(slow)

    def test_the_faster_reader_is_the_one_in_use(self):
        self.assertIs(settings_edit.LOADER, yaml.CSafeLoader)

    def test_every_settings_file_in_the_repo_and_every_way_the_tests_change_one(self):
        listed = subprocess.run(["git", "ls-files", "-z", "*organization*.yml"], cwd=ROOT, capture_output=True, check=True, timeout=60).stdout.decode().split("\0")
        files = [f for f in listed if f]
        self.assertEqual(len(files), 3, "a settings file was added: is it compared here?")
        for rel in files:
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertGreater(self.same(text, rel), 500)
            self.path.write_text(text, encoding="utf-8")
            first, *_ = keys = [k for k, v in yaml.safe_load(text).items() if isinstance(v, dict)]
            changes = [("another layout", settings_edit.reformat), ("a key more", lambda p: settings_edit.add_top_level(p, "extra", {"a": [1, "\u00fc: #"]}))]
            values = itertools.cycle(({}, [], None, "\u58f2\u4e0a: 'x'", {"a": [{"b": None}, []]}))
            changes += [(f"{key} {value!r}", lambda p, key=key, value=value: settings_edit.set_value(p, key, value)) for key, value in zip(keys, values)]
            changes += [("twice", lambda p: settings_edit.repeat_key(p, first)), ("renamed", lambda p: settings_edit.rename_key(p, first, "other")),
                        ("gone", lambda p: settings_edit.remove_key(p, first))]
            for name, change in changes:
                with self.subTest(rel, change=name):
                    self.path.write_text(text, encoding="utf-8")
                    change(self.path)
                    self.same(self.path.read_text(encoding="utf-8"), name)

    def test_where_the_readers_disagree_the_slow_one_is_asked(self):
        def asked(loader) -> tuple[int, ...]:
            with mock.patch.object(settings_edit, "LOADER", loader):
                _, key, node = settings_edit._find(text, dotted)
            return key.start_mark.index, key.end_mark.index, node.start_mark.index, settings_edit._end(node)
        for text, dotted in (("\ufeffa: 1\nb: 2\n", "b"), ("a: 1\nb: {c: [1, 2], d: }\n", "b.d"), ("b: {c: [1, 2], d: }\n", "b"), ("b:\n  - x\n  - {d: }\nc: 1\n", "b"), ("a:\nb: 1\n", "a")):
            with self.subTest(text):
                self.assertEqual(asked(yaml.CSafeLoader), asked(yaml.SafeLoader))

    def test_text_that_is_hard_to_place(self):
        for text in ("a: \u00e9\u58f2 # \u00fc\nb: 'it''s'\n", "a:\nb: 1\n", "a:\n\n  # why\n  - x\n\n  # more\n\nb: {c: [1, 2], d: x }\n", "a: |\n  two\n  lines\nb: >-\n  folded\n\nc: \"x\\ny\"\n",
                     "a: \U0001f600\nb: [\U0001f600, x]\n", "a:\r\n  b: 1\r\nc: 2\r\n"):
            with self.subTest(text):
                self.same(text, text)


class ModelFilesOnce(unittest.TestCase):
    """tests/support.py opens a model file once while it stays the same. Nothing that must be refused or noticed may be missed because of that."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = demo_copy(Path(self._tmp.name))
        self.folder = self.project.root / MODEL_FIXTURE.relative_to(ROOT)
        self.rel = "definition/tables/Sales.tmdl"

    def test_a_change_is_seen_and_so_is_every_refusal(self):
        self.assertIs(model_files.read_model_bytes, read_once)
        path = self.folder / self.rel
        first = read_once(self.folder, self.rel, 1 << 20)
        self.assertIs(read_once(self.folder, self.rel, 1 << 20), first)
        path.write_bytes(first.replace(b"Sales", b"Sbles"))                      # as long as it was
        self.assertEqual(read_once(self.folder, self.rel, 1 << 20), first.replace(b"Sales", b"Sbles"))
        other = path.with_suffix(".new")
        other.write_bytes(first)
        os.utime(other, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns))   # another file in its place, with its time and size
        os.replace(other, path)
        self.assertEqual(read_once(self.folder, self.rel, 1 << 20), first)
        with self.assertRaisesRegex(model_files.ModelFileRefused, "too big"):
            read_once(self.folder, self.rel, 100)
        path.unlink()
        with self.assertRaisesRegex(model_files.ModelFileRefused, "not found"):
            read_once(self.folder, self.rel, 1 << 20)
        with self.assertRaisesRegex(model_files.ModelFileRefused, "allow-list"):
            read_once(self.folder, "diagramLayout.json", 1 << 20)


class PrivateStaysBehind(unittest.TestCase):
    """governance/private holds who people are and their proofs. No throwaway project gets a copy, whatever a file in it is called."""

    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())) / "made_up"
        for rel in ("governance/organization.yml", ".gitignore"):
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_bytes((ROOT / rel).read_bytes())
        for rel in ("people.jsonl", "proofs/one.json", "proofs/two.jwt", "notes.txt", "deeper/still/three"):
            self.put(f"governance/private/{rel}", "made up")
        for rel in ("fixtures/one.txt", "powerbi/one.txt", "data/export_record.json", "data/raw/load_log.jsonl"):
            self.put(rel, "{}")
        self.enterContext(mock.patch.multiple(support, ROOT=self.repo, HAS_MANIFEST=False))

    def put(self, rel: str, text: str) -> None:
        (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / rel).write_text(text, encoding="utf-8")

    def nothing_private(self, root: Path) -> None:
        self.assertTrue((root / "governance" / "organization.yml").is_file())     # something was copied
        self.assertFalse((root / "governance" / "private").exists())

    def test_the_demo_copy(self):
        self.nothing_private(demo_copy(self.repo.parent / "copy").root)

    def test_the_scan_project(self):
        made = ScanProject()
        made.setUp()
        self.addCleanup(made.tearDown)
        self.nothing_private(made.project.root)


if __name__ == "__main__":
    unittest.main()
