"""The web app's service (R-099, R-046; docs/plans/web_app.md): turns a request into one call to the core, and the answer into JSON.

    python scripts/web_app/main.py                                 serve this project. It is only read
    python scripts/web_app/main.py --practice [--with-examples]    make a practice copy, serve it, and delete it at the end

run_web.ps1 builds the pages first and then starts this. It listens on 127.0.0.1:8510 only (guard.py), logs no request, keeps no page in the
browser's cache and loads nothing from the internet. It never starts on pages that don't match their source (scripts/build_web.py).

Two calls write: POST /api/lineage/sign, which signs one decision, and POST /api/lineage/withdraw, which takes one back, and only in a practice copy
that this same process made. guard.py refuses them anywhere else before anything here sees them, and session.py asks again.

This folder is the only place that imports FastAPI, and it imports nothing from the AI side. scripts/check_ai_safety.py checks both.
Exit code 1 when there are no matching pages, the practice copy can't be made, or the address is taken.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
for folder in (SCRIPTS, Path(__file__).resolve().parent):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import uvicorn  # noqa: E402
from fastapi import Body, FastAPI, Path as PathValue, Query, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402
from starlette.exceptions import HTTPException  # noqa: E402

import build_web  # noqa: E402
from countersign_core import lineage_screens, practice  # noqa: E402
from countersign_core.product import NAME as PRODUCT  # noqa: E402
from countersign_core.project import DEFAULT_ROOT, Project  # noqa: E402
from guard import HOST, PORT, SIGN, WITHDRAW, Guard  # noqa: E402
from session import CantRead, Form, OnlyRead, Reading, Session  # noqa: E402

KINDS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


def make_app(session: Session, pages: dict[str, bytes], port: int = PORT) -> Guard:
    """pages: the built files, read once at the start, so an address can only ever name one of them."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)       # its help pages load from the internet

    def problem(status: int, words: str) -> JSONResponse:
        return JSONResponse({"problem": words}, status)

    # no answer repeats what was asked, or shows what went wrong inside
    @app.exception_handler(RequestValidationError)
    async def asked_wrongly(_: Request, __: RequestValidationError):
        return problem(400, "That isn't something this app can use")

    @app.exception_handler(HTTPException)
    async def not_there(_: Request, e: HTTPException):
        return problem(e.status_code, "There is nothing at this address")

    @app.exception_handler(lineage_screens.Gone)
    async def gone(_: Request, e: lineage_screens.Gone):
        return problem(404, str(e))

    @app.exception_handler(OnlyRead)
    async def only_read(_: Request, e: OnlyRead):
        return problem(403, str(e))

    @app.exception_handler(CantRead)
    async def cant_read(_: Request, e: CantRead):
        return JSONResponse({"problem": str(e), **({"details": e.details} if e.details else {})}, 503)

    @app.exception_handler(Exception)
    async def broke(_: Request, e: Exception):
        return problem(500, f"something went wrong inside {PRODUCT} ({e.__class__.__name__})")

    @app.get("/api/session")
    def about():
        return session.about()

    def about_reading(now: Reading) -> dict:
        """Which reading an answer is from, and how many decisions are signed: the menu shows it. None when that couldn't be looked up."""
        facts = now.state.report.decisions
        return {"read": now.id, "read_at": now.at, "decisions": None if facts.problem else len(facts.found)}

    @app.get("/api/lineage/models")
    def models(again: bool = False):
        now = session.reading(again)
        return {**about_reading(now), **lineage_screens.models(now.view)}

    @app.get("/api/lineage/tables")
    def tables(model: str = Query(max_length=40), status: str = Query(lineage_screens.ALL, max_length=40), text: str = Query("", max_length=200),
               start: int = Query(0, ge=0), most: int = Query(lineage_screens.MOST, ge=1, le=lineage_screens.MOST)):
        now = session.reading()
        return {**about_reading(now), **lineage_screens.tables(now.view, model, status, text, start, most)}

    @app.get("/api/lineage/tables/{which}")
    def table(which: str = PathValue(max_length=40), again: bool = False):
        now = session.reading(again)
        return {**about_reading(now), **session.table(now, which)}

    @app.get("/api/lineage/tables/{which}/sources")
    def sources(which: str = PathValue(max_length=40), place: str = Query(max_length=40), text: str = Query("", max_length=200)):
        now = session.reading()
        return {**about_reading(now), **session.sources(now, which, place, text)}

    @app.get("/api/lineage/tables/{which}/again")
    def again(which: str = PathValue(max_length=40), decision: str = Query(max_length=40)):
        return session.again(which, decision)

    @app.get("/api/lineage/map")
    def a_map(which: str = Query("", max_length=40), again: bool = False):
        now = session.reading(again)
        return {**about_reading(now), **lineage_screens.a_map(now.view, which)}

    @app.get("/api/lineage/decisions")
    def decisions(again: bool = False):
        now = session.reading(again)
        return {**about_reading(now), **session.decisions(now)}

    # ---- signing and withdrawing. A form checked writes nothing; only the last two calls do

    @app.post("/api/lineage/reviews")
    def review(table: str = Body(max_length=40), kind: str = Body(max_length=40), place: str = Body("", max_length=40),
               sources: list[str] = Body([], max_length=50), words: str = Body("", max_length=2000), source_kind: str = Body("", max_length=200),
               team: str = Body("", max_length=200), until: str = Body("", max_length=40), decision: str = Body("", max_length=40)):
        return session.review(Form(table, kind, place, tuple(sources), words, source_kind, team, until, decision))

    @app.post("/api/lineage/reviews/look")
    def look(token: str = Body(max_length=100, embed=True)):
        return session.look(token)

    @app.post(SIGN)
    def sign(token: str = Body(max_length=100), checked: bool = Body(strict=True), name: str = Body(max_length=400)):
        return session.sign(token, checked, name)

    @app.post(WITHDRAW)
    def withdraw(token: str = Body(max_length=100), checked: bool = Body(strict=True), name: str = Body(max_length=400)):
        return session.withdraw(token, checked, name)

    @app.get("/{path:path}")
    def page(path: str):
        name = path or "index.html"
        if name not in pages:
            raise HTTPException(404)
        return Response(pages[name], media_type=KINDS.get(Path(name).suffix, "application/octet-stream"))

    return Guard(app, port, lambda: not session.only_read())


class CantServe(RuntimeError):
    """The address couldn't be opened."""


def serve(project: Project, pages: dict[str, bytes], banner: str = "") -> None:
    print(f"Open http://{HOST}:{PORT} in a browser. Ctrl+C here stops {PRODUCT}.", flush=True)
    try:
        uvicorn.run(make_app(Session(project, banner), pages, PORT), host=HOST, port=PORT, access_log=False, log_level="warning", proxy_headers=False,
                    server_header=False, ws="none")
    except SystemExit:
        raise CantServe(f"{HOST}:{PORT} couldn't be opened. Is {PRODUCT} already running in another window?") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--practice", action="store_true", help="serve a throwaway copy with made-up data instead of this project")
    parser.add_argument("--with-examples", action="store_true", help="with --practice: start with four made-up decisions already signed")
    args = parser.parse_args(argv)
    if args.with_examples and not args.practice:
        parser.error("--with-examples goes with --practice")
    try:
        pages = build_web.built_pages()
    except build_web.NotBuilt as e:
        print(f"{PRODUCT} didn't start: {e}")
        return 1
    copy = None
    try:
        if not args.practice:
            print("Serving this project. It is only read here.")
            serve(Project(DEFAULT_ROOT), pages)
            return 0
        print("Making the practice copy. This takes about ten seconds.", flush=True)
        with practice.make(Project(DEFAULT_ROOT), examples=args.with_examples) as copy:
            print(practice.BANNER)
            serve(copy.project, pages, practice.BANNER)
    except practice.PracticeError as e:
        print(f"No practice copy: {e}")
        return 1
    except CantServe as e:
        print(f"{PRODUCT} didn't start: {e}")
        return 1
    except KeyboardInterrupt:                            # Ctrl+C: how a person stops it
        pass
    if copy is not None:
        print("The practice copy is deleted." if not copy.left_behind else
              f"A program still holds a file, so this folder is still there. Nothing in it can sign any more; delete it when you like:\n  {copy.project.root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
