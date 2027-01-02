"""Who may call the web app: this computer's browser, on this app's own pages, and nobody else (docs/plans/web_app.md, section 4).

    Guard(app, port, signs, during)
                          wraps the whole service. Every request passes through it first, and every answer gets its headers last

The address is fixed here, with no setting for it. A request must name exactly this address (Host), so a website that points its own name
at this computer is refused. One that says it comes from another site (Origin, Sec-Fetch-Site) is refused, and no site is ever given
permission to read an answer.

Anything but GET is refused, apart from the addresses in POSTS, and those too unless signs() says that something can be signed here: in a practice copy
that this process made, or on the real project once people sign in to it (docs/plans/platform.md, section 6.2). Such a request must come from this app's own pages, say so (Origin), be JSON, and be small.

When people sign in (docs/plans/platform.md, section 2.7), three more addresses exist: SIGN_IN and SIGN_OUT, sent the same way, and BACK, where the
sign-in page sends the browser. BACK is the one other address that another site may open, as a page of its own, and it signs nothing. during() says
whose request each one is, for as long as it lasts, or why it isn't let through.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractContextManager

HOST = "127.0.0.1"
PORT, REAL_PORT = 8510, 8511                             # a practice copy, and the real project: never at one address. Streamlit has 8501, OpenMetadata 8585
SIGN, WITHDRAW = "/api/lineage/sign", "/api/lineage/withdraw"             # the calls that write about lineage
PROVE = "/api/lineage/prove"                             # where people sign in: to the sign-in page, for one decision. It writes nothing
# the same for descriptions: SIGN_TEXTS is the only one that signs. EDIT and REJECT change a draft, which is nothing anybody signed
SIGN_TEXTS, PROVE_TEXTS, EDIT, REJECT = "/api/descriptions/sign", "/api/descriptions/prove", "/api/descriptions/edit", "/api/descriptions/reject"
# writing what is signed into the model of a practice copy, and putting it back: each once, for exactly the list that was shown
PUBLISH, UNDO, PUBLISH_LOOK = "/api/descriptions/publish", "/api/descriptions/publish/undo", "/api/descriptions/publish/look"
# a person's own description, and asking AI (asking.py): for drafts, or for another wording of one. None of these signs or publishes
WRITE, AI = "/api/descriptions/write", "/api/descriptions/ai"
AI_WHAT, AI_ASK, AI_CHANGE = "/api/descriptions/ai/what", "/api/descriptions/ai/ask", "/api/descriptions/ai/change"
AI_STOP, AI_KEEP, AI_EARLIER = "/api/descriptions/ai/stop", "/api/descriptions/ai/keep", "/api/descriptions/ai/earlier"
POSTS = ("/api/lineage/reviews", "/api/lineage/reviews/look", PROVE, SIGN, WITHDRAW,
         "/api/descriptions/reviews", "/api/descriptions/reviews/look", PROVE_TEXTS, SIGN_TEXTS, EDIT, REJECT,
         PUBLISH, UNDO, PUBLISH_LOOK,
         WRITE, AI_WHAT, AI_ASK, AI_CHANGE, AI_STOP, AI_KEEP, AI_EARLIER)
SIGN_IN, SIGN_OUT, BACK = "/auth/in", "/auth/out", "/auth/callback"       # only where people sign in
SIGN_POSTS = (SIGN_IN, SIGN_OUT)
MOST_BYTES = 20_000                                      # a filled-in form is far smaller
HEADERS = {
    # the browser may load this app's own files and nothing else, and no page may hold it in a frame
    "content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cross-origin-resource-policy": "same-origin",
    "cross-origin-opener-policy": "same-origin",
    "cache-control": "no-store",
}


NOT_HERE = "Nothing can be signed on a screen of this project now"
Headers = list[tuple[bytes, bytes]]


class Guard:
    def __init__(self, app, port: int = PORT, signs: Callable[[], bool] = lambda: False,
                 during: Callable[[str, Headers], AbstractContextManager[tuple[int, dict] | None]] | None = None, not_here: str = NOT_HERE):
        """during: only where people sign in. Used around each request, and gives the status and the answer it is refused with, or None."""
        self.app, self.address, self.signs, self.during, self.not_here = app, f"{HOST}:{port}", signs, during, not_here

    def refusal(self, method: str, path: str, headers: Headers) -> tuple[int, str] | None:
        """(status, why) for a request that isn't let through. The reason never repeats what was sent."""
        def sent(name: str) -> list[str]:
            return [v.decode("latin-1") for k, v in headers if k.decode("latin-1").lower() == name]
        if sent("host") != [self.address]:
            return 421, "This app answers to its own address only"
        if any(origin != f"http://{self.address}" for origin in sent("origin")):
            return 403, "Another site can't call this app"
        # a link from another page may open the app; anything else another site asks for is refused
        opens_the_page = path == "/" and sent("sec-fetch-mode") == ["navigate"]
        comes_back = self.during is not None and (method, path) == ("GET", BACK) and sent("sec-fetch-mode") == ["navigate"] and sent("sec-fetch-dest") == ["document"]
        if not opens_the_page and not comes_back and any(site not in ("same-origin", "none") for site in sent("sec-fetch-site")):
            return 403, "Another site can't call this app"
        if method == "GET":
            return None
        signs_in = self.during is not None and path in SIGN_POSTS
        if method != "POST" or not (path in POSTS or signs_in):
            return 405, "This app only reads there"
        if not signs_in and not self.signs():
            return 403, self.not_here
        if sent("origin") != [f"http://{self.address}"] or any(site != "same-origin" for site in sent("sec-fetch-site")):
            return 403, "Only this app's own pages can ask for that"
        if [kind.partition(";")[0].strip().lower() for kind in sent("content-type")] != ["application/json"]:
            return 415, "That must be sent as JSON"
        length = sent("content-length")
        if len(length) != 1 or not length[0].isdecimal() or int(length[0]) > MOST_BYTES:
            return 413, "That is too much to send at once, or its size isn't said"
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":                      # a web socket: this app has none
            return await send({"type": "websocket.close", "code": 1008})

        async def answer(message):
            if message["type"] == "http.response.start":
                kept = [(k, v) for k, v in message.get("headers", []) if k.decode("latin-1").lower() not in HEADERS]
                message = {**message, "headers": kept + [(k.encode(), v.encode()) for k, v in HEADERS.items()]}
            await send(message)
        refused = self.refusal(scope["method"], scope["path"], scope["headers"])
        if refused is None and self.during is None:
            return await self.app(scope, receive, answer)
        if refused is None:
            with self.during(scope["path"], scope["headers"]) as why:
                if not why:
                    return await self.app(scope, receive, answer)
            refused = why
        body = json.dumps(refused[1] if isinstance(refused[1], dict) else {"problem": refused[1]}).encode()
        await answer({"type": "http.response.start", "status": refused[0],
                      "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
