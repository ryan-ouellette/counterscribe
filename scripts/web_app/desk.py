"""A page at the app's own address for as long as a command needs somebody to sign in (scripts/check_sign_in.py and link_sign_in.py).

    with opened() as desk:
        given = desk.wait_for(title, address, trip)       what the browser brings back from the sign-in page, once. Raises NobodyCame
        desk.done(words)                                  what the page says at the end

It uses the real project's address, because the sign-in service sends people back to that one only. So the app can't be running at the same time: that raises Taken.
It is behind the same Guard, shows a link and nothing about the project, takes nothing that is sent, and writes nothing. What comes back counts only with this
browser's own cookie and the number that went out, and only once.
"""

from __future__ import annotations

import contextlib
import hmac
import html
import secrets
import threading
import time
from collections.abc import Iterator

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import Response

from countersign_core.product import NAME as PRODUCT
from guard import BACK, HOST, REAL_PORT, Guard
from oidc_client import Trip
from sign_in import TRIP_MINUTES, cookie, cookies

HTML = "text/html; charset=utf-8"
SCRIPT = "/auth/back.js"
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{title} | {product}</title></head>
<body><main><h1>{title}</h1>{body}</main></body></html>
"""
RETURN = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Signing in | {PRODUCT}</title><script src="{SCRIPT}" defer></script></head>
<body><p>One moment. If nothing happens, <a href="/">go on here</a>.</p></body></html>
"""


class Taken(RuntimeError):
    """The address is in use."""


class NobodyCame(RuntimeError):
    """The person didn't come back from the sign-in page in time."""


class Desk:
    def __init__(self, port: int):
        self.home, self.callback = f"http://{HOST}:{port}", f"http://{HOST}:{port}{BACK}"
        self._turn = threading.Condition()
        self._page = ""                                  # "": the command is still working on what comes next
        self._number = self._state = ""
        self._given: list[tuple[str, str]] | None = None

    def wait_for(self, title: str, address: str, trip: Trip, seconds: float = TRIP_MINUTES * 60) -> list[tuple[str, str]]:
        """trip: what went out with that address. Gives what the address held that the person came back to."""
        link = f'<p><a href="{html.escape(address, quote=True)}">Go to the sign-in page</a></p>'
        with self._turn:
            self._number, self._state, self._given = secrets.token_urlsafe(32), trip.state, None
            self._show(title, link)
            until = time.monotonic() + seconds
            while self._given is None:
                if time.monotonic() > until:
                    self._number = self._state = ""
                    raise NobodyCame(f"nobody came back from the sign-in page within {round(seconds / 60)} minutes")
                self._turn.wait(0.5)                     # short, so Ctrl+C works on Windows too
            return self._given

    def done(self, words: str) -> None:
        with self._turn:
            self._show("Done", f"<p>{html.escape(words)}</p>")

    def _show(self, title: str, body: str) -> None:
        self._page = PAGE.format(title=html.escape(title), product=PRODUCT, body=body)
        self._turn.notify_all()

    def page(self) -> tuple[str, str]:
        """(the page as it is once the command knows what comes next, the cookie's number or nothing)"""
        with self._turn:
            self._turn.wait_for(lambda: self._page, 20)
            return self._page or PAGE.format(title="One moment", product=PRODUCT, body='<p>Look at the window you started this from, then <a href="/">look again</a>.</p>'), self._number

    def back(self, given: list[tuple[str, str]], number: str) -> bool:
        one = dict(given)
        with self._turn:
            if len(one) != len(given) or not self._number or not hmac.compare_digest(self._number.encode(), number.encode("utf-8", "replace")) \
                    or not hmac.compare_digest(self._state.encode(), one.get("state", "").encode("utf-8", "replace")):
                return False
            self._given, self._number, self._state, self._page = given, "", "", ""
            self._turn.notify_all()
            return True

    def app(self, port: int) -> Guard:
        app, names = FastAPI(docs_url=None, redoc_url=None, openapi_url=None), cookies(practice=False)

        @app.get("/")
        def page():
            text, number = self.page()
            answer = Response(text, media_type=HTML)
            if number:
                answer.set_cookie(names.trip, number, max_age=TRIP_MINUTES * 60, path=BACK, httponly=True, samesite="lax")
            return answer

        @app.get(BACK)
        def back(request: Request):
            came = self.back(request.query_params.multi_items(), cookie(request.scope["headers"], names.trip))
            answer = Response(RETURN if came else PAGE.format(title="That sign-in isn't the one this waits for", product=PRODUCT, body='<p><a href="/">Start again here</a>.</p>'), media_type=HTML)
            answer.delete_cookie(names.trip, path=BACK, httponly=True, samesite="lax")
            return answer

        @app.get(SCRIPT)
        def script():
            return Response("location.replace('/')\n", media_type="text/javascript; charset=utf-8")       # so the address with the code isn't kept
        return Guard(app, port, during=lambda _path, _headers: contextlib.nullcontext(None))


@contextlib.contextmanager
def opened(port: int = REAL_PORT) -> Iterator[Desk]:
    desk = Desk(port)
    server = uvicorn.Server(uvicorn.Config(desk.app(port), host=HOST, port=port, access_log=False, log_level="critical", proxy_headers=False, server_header=False, ws="none",
                                           lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        while not server.started:
            if not thread.is_alive():
                raise Taken(f"{HOST}:{port} couldn't be opened. Is {PRODUCT} running for this project? Stop it first")
            time.sleep(0.02)
        yield desk
        time.sleep(1)                                    # so the browser still gets the last page
    finally:
        server.should_exit = True
        thread.join(10)
