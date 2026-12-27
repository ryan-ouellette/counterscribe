"""Who may call the web app: this computer's browser, on this app's own pages, and nobody else (docs/plans/web_app.md, section 4).

    Guard(app, port)      wraps the whole service. Every request passes through it first, and every answer gets its headers last

The address is fixed here, with no setting for it. A request must name exactly this address (Host), so a website that points its own name
at this computer is refused. One that says it comes from another site (Origin, Sec-Fetch-Site) is refused, and no site is ever given
permission to read an answer. Only reading is built: anything but GET is refused.
"""

from __future__ import annotations

import json

HOST = "127.0.0.1"
PORT = 8510                                              # Streamlit has 8501, OpenMetadata 8585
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


class Guard:
    def __init__(self, app, port: int = PORT):
        self.app, self.address = app, f"{HOST}:{port}"

    def refusal(self, method: str, path: str, headers: list[tuple[bytes, bytes]]) -> tuple[int, str] | None:
        """(status, why) for a request that isn't let through. The reason never repeats what was sent."""
        def sent(name: str) -> list[str]:
            return [v.decode("latin-1") for k, v in headers if k.decode("latin-1").lower() == name]
        if sent("host") != [self.address]:
            return 421, "This app answers to its own address only"
        if any(origin != f"http://{self.address}" for origin in sent("origin")):
            return 403, "Another site can't call this app"
        # a link from another page may open the app; anything else another site asks for is refused
        opens_the_page = path == "/" and sent("sec-fetch-mode") == ["navigate"]
        if not opens_the_page and any(site not in ("same-origin", "none") for site in sent("sec-fetch-site")):
            return 403, "Another site can't call this app"
        if method != "GET":
            return 405, "This app only reads"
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
        if refused is None:
            return await self.app(scope, receive, answer)
        body = json.dumps({"problem": refused[1]}).encode()
        await answer({"type": "http.response.start", "status": refused[0],
                      "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
