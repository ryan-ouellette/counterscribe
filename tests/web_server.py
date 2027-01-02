"""The web app's service for tests: a free port on this machine, in a thread of the test's own process."""

from __future__ import annotations

import contextlib
import http.client
import json
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

import uvicorn

from tests.support import ROOT

sys.path.insert(0, str(ROOT / "scripts" / "web_app"))
import build_web  # noqa: E402
import main as service  # noqa: E402
from session import Session  # noqa: E402


class Served:
    def __init__(self, session: Session, port: int, app=None):
        self.app, self.session, self.port, self.url = app, session, port, f"http://127.0.0.1:{port}"

    def ask(self, path: str, method: str = "GET", headers: dict | None = None, host: str | None = None, body: str | None = None,
            **values) -> tuple[int, dict, bytes]:
        call = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            call.putrequest(method, path + (f"?{urlencode(values)}" if values else ""), skip_host=True)
            call.putheader("Host", f"127.0.0.1:{self.port}" if host is None else host)
            for k, v in {**(headers or {}), **({"Content-Length": str(len(body))} if body else {})}.items():
                call.putheader(k, v)
            call.endheaders(body.encode() if body else None)
            answer = call.getresponse()
            return answer.status, {k.lower(): v for k, v in answer.getheaders()}, answer.read()
        finally:
            call.close()

    def json(self, path: str, **values) -> dict:
        status, _, body = self.ask(path, **values)
        if status != 200:
            raise AssertionError(f"{path}: {status} {body.decode()}")
        return json.loads(body)

    def post(self, path: str, given: dict | str, headers: dict | None = None) -> tuple[int, dict]:
        """As this app's own page sends it. headers: others, or None to leave one out."""
        own = {"Origin": self.url, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json", **(headers or {})}
        status, _, body = self.ask(path, "POST", {k: v for k, v in own.items() if v is not None}, body=given if isinstance(given, str) else json.dumps(given))
        return status, json.loads(body)

    def model(self, name: str) -> dict:
        return next(m for m in self.json("/api/lineage/models")["items"] if m["name"] == name)


@contextlib.contextmanager
def serving(project, banner: str = "", pages: dict[str, bytes] | None = None, sign_in=None, lacking=(), ai=None):
    """ai: the drafter program, or tests/fake_ai.py's stand-in for it. sign_in: gets this app's address and gives the SignIn that people use (tests/fake_oidc.py). Fails, never skips, when the pages aren't built: a test that didn't run would look like one that passed."""
    pages = build_web.built_pages() if pages is None else pages
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    session = Session(project, banner, sign_in(f"http://127.0.0.1:{port}") if sign_in else None, lacking, ai)
    app = service.make_app(session, pages, port)
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="critical", ws="none", lifespan="off", server_header=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        limit = time.monotonic() + 30
        while not server.started:
            if time.monotonic() > limit or not thread.is_alive():
                raise AssertionError("the web app's service didn't start")
            time.sleep(0.01)
        yield Served(session, port, app)
    finally:
        server.should_exit = True
        thread.join(30)
        listener.close()


@contextlib.contextmanager
def changed(path: Path, text: str):
    """A file of a throwaway project with other text, for as long as this lasts."""
    before = path.read_bytes()
    path.write_text(text, encoding="utf-8")
    try:
        yield
    finally:
        path.write_bytes(before)
