"""The drafter program of a practice copy, in the test's own process and with a stand-in model: no AI is called, nothing leaves the machine, and its audit log is in a
temporary folder. What scripts/practice_drafter.py answers is turned into JSON and back, as over its pipe."""

from __future__ import annotations

import contextlib
import json
import re
import tempfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import yaml

from tests.fake_drafter import StandIn, gateway_for

import practice_drafter  # noqa: E402  (scripts)

from countersign_core import ai_drafts, practice, practice_model
from countersign_core.project import Project

WORDING = "The dollar amount that the spender reported for this one expenditure."


class Reword:
    """Answers a request for another wording. raw: the whole answer instead. only: called first, to fail or to wait."""

    def __init__(self, text: str = WORDING, raw: str | None = None, first: Callable[[], None] | None = None):
        self.text, self.raw, self.first, self.prompts = text, raw, first, []

    def __call__(self, system: str, prompt: str, model: str) -> str:
        self.prompts.append(f"{system}\n\n{prompt}")
        if self.first:
            self.first()
        key = re.findall(r'^- item: "(pbi:.+)"$', prompt, re.M)[-1]
        return self.raw.replace("ITEM", key) if self.raw is not None else "```yaml\n" + yaml.safe_dump([{"item": key, "description": self.text}], allow_unicode=True) + "```"


def raises(what: BaseException) -> Callable:
    """A model that always fails in this way."""
    def answer(system: str, prompt: str, model: str) -> str:
        raise what
    return answer


class Held:
    """A stand-in that stops before one of its requests until the test lets it go on."""

    def __init__(self, at: int = 2, then: Callable | None = None):
        self.at, self.then, self.there, self.go_on, self.n = at, then or StandIn(), threading.Event(), threading.Event(), 0

    def __call__(self, *args: str) -> str:
        self.n += 1
        if self.n == self.at:
            self.there.set()
            if not self.go_on.wait(60):
                raise AssertionError("nobody let it go on")
        return self.then(*args)


class Here:
    """As ai_drafts.Link, without a program of its own. responder can be replaced between two requests."""

    def __init__(self, project: Project, folder: Path, provider: str = "gemini"):
        self.responder, self.over, self.gone, self.waited, self.asked = StandIn(), False, False, [], []
        self.gateway = gateway_for(folder, lambda *a: self.responder(*a))
        self.work = practice_drafter.Work(project, self.gateway, provider, sleep=self.wait)
        self.wait_for: threading.Event | None = None     # a test that looks at the page while it waits for the next try
        self.log = folder / "audit.jsonl"

    def wait(self, seconds: float) -> None:
        self.waited.append(seconds)
        if self.wait_for is not None and seconds in (15, 30, 60):
            self.wait_for.wait(60)

    def ask(self, **asked) -> dict:
        self.asked.append(asked)
        if self.over or self.gone:
            raise ai_drafts.Stopped()
        return json.loads(json.dumps(self.work.answer(json.loads(json.dumps(asked)))))

    def finish(self) -> dict:
        """The newest request, once it ended."""
        if self.work._thread:
            self.work._thread.join(60)
        return self.work.answer({"do": "progress"})["job"]


@contextlib.contextmanager
def here(project: Project, provider: str = "gemini") -> Iterator[Here]:
    with tempfile.TemporaryDirectory() as folder:
        link = Here(project, Path(folder), provider)
        try:
            yield link
        finally:
            link.over = True
            link.work.stop.set()
            if link.wait_for is not None:
                link.wait_for.set()
            link.finish()


@contextlib.contextmanager
def with_drafts(repo: Project, **more) -> Iterator[practice.Copy]:
    """A practice copy in which somebody showed the drafts made earlier already: most tests are about what comes after."""
    with practice.make(repo, **more) as copy:
        practice_model.made_earlier(copy.project)
        yield copy
