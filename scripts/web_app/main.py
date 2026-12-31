"""The web app's service (R-099, R-046; docs/plans/web_app.md): turns a request into one call to the core, and the answer into JSON.

    python scripts/web_app/main.py                                 serve this project. It is only read
    python scripts/web_app/main.py --practice [--with-examples] [--people]    make a practice copy, serve it, and delete it at the end

run_web.ps1 builds the pages first and then starts this. It listens on 127.0.0.1:8510 only (guard.py), logs no request, keeps no page in the
browser's cache and loads nothing from the internet. It never starts on pages that don't match their source (scripts/build_web.py).

With --people as well, made-up people sign in to the practice copy through Keycloak, and its ledger is in PostgreSQL. This starts both in Docker and removes
both at the end (countersign_core/practice_people.py and practice_database.py). Each signature then needs a new sign-in for that very decision (POST /api/lineage/prove, which writes nothing).

Two calls write: POST /api/lineage/sign, which signs one decision, and POST /api/lineage/withdraw, which takes one back, and only in a practice copy
that this same process made. guard.py refuses them anywhere else before anything here sees them, and session.py asks again.

This folder is the only place that imports FastAPI, and it imports nothing from the AI side. scripts/check_ai_safety.py checks both.
Exit code 1 when there are no matching pages, the practice copy can't be made, or the address is taken.
"""

from __future__ import annotations

import argparse
import contextlib
import html
import sys
import threading
import time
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
from countersign_core import access, lineage_review, lineage_screens, lineage_seen, lineage_signing, practice  # noqa: E402
from countersign_core.product import NAME as PRODUCT  # noqa: E402
from countersign_core.project import DEFAULT_ROOT, Project  # noqa: E402
from countersign_core.settings import MissingSettings, SettingsError, UnreadableSettings, load_setting, load_settings  # noqa: E402
from countersign_core import practice_database  # noqa: E402
from countersign_core.practice_people import NotStarted, PracticePeople  # noqa: E402
from guard import BACK, HOST, PORT, PROVE, SIGN, SIGN_IN, SIGN_OUT, WITHDRAW, Guard  # noqa: E402
from oidc_client import Client, NotReachable, Provider, port_taken  # noqa: E402
from session import CantRead, Form, OnlyRead, Reading, Session  # noqa: E402
from sign_in import SESSION, TRIP, TRIP_MINUTES, UNREACHABLE, SignIn, cookie  # noqa: E402

KINDS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


NO_LEDGER = ("The ledger's database doesn't answer, so nobody can say what is signed now. Try again in a moment. If it stays like this, stop the app in the window "
             "it was started from, and start it again.")
LEDGER_HELD = "Another program is writing to the ledger, so it can't be looked up yet. Try again in a moment."

RETURN_SCRIPT = "/auth/back.js"
RETURN_PAGE = f"""<!doctype html>
<html lang="en" data-to="PLACE"><head><meta charset="utf-8"><title>Signing in | {PRODUCT}</title><script src="{RETURN_SCRIPT}" defer></script></head>
<body><p>Going back to {PRODUCT}. If nothing happens, <a href="/">open it here</a>.</p></body></html>
"""
RETURN_CODE = "location.replace('/' + document.documentElement.dataset.to)\n"      # in place of this page, so its address isn't kept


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

    @app.exception_handler(lineage_review.LedgerDown)
    async def no_ledger(_: Request, __: lineage_review.LedgerDown):
        return JSONResponse({"problem": NO_LEDGER, "why": "no ledger"}, 503)

    @app.exception_handler(lineage_review.LedgerBusy)
    async def ledger_held(_: Request, __: lineage_review.LedgerBusy):
        return JSONResponse({"problem": LEDGER_HELD, "why": "no ledger"}, 503)

    @app.exception_handler(Exception)
    async def broke(_: Request, e: Exception):
        return problem(500, f"something went wrong inside {PRODUCT} ({e.__class__.__name__})")

    @app.get("/api/session")
    def about(request: Request):
        return session.about(cookie(request.scope["headers"], SESSION))

    # ---- signing in and out, where people do (docs/plans/platform.md, section 2.7). Anywhere else these addresses don't exist

    @app.exception_handler(NotReachable)
    async def not_reachable(_: Request, __: NotReachable):
        return JSONResponse({"problem": "The sign-in service can't be reached", "why": UNREACHABLE}, 503)

    def people() -> SignIn:
        if session.sign_in is None:
            raise HTTPException(404)
        return session.sign_in

    @app.post(SIGN_IN)
    def go(request: Request, back: str = Body("", max_length=200, embed=True)):
        address, trip = people().start(back, cookie(request.scope["headers"], SESSION))
        return with_trip(JSONResponse({"to": address}), trip)

    def with_trip(answer: Response, trip: str) -> Response:
        answer.set_cookie(TRIP, trip, max_age=TRIP_MINUTES * 60, path=BACK, httponly=True, samesite="lax")
        return answer

    @app.get(BACK)
    def come_back(request: Request):
        """Not a redirect: that would still count as coming from the other site. This page is our own, and its one script opens the next."""
        trip = cookie(request.scope["headers"], TRIP)
        found = people().come_back(request.query_params.multi_items(), trip)
        answer = Response(RETURN_PAGE.replace("PLACE", html.escape(found.to, quote=True)), media_type=KINDS[".html"])
        if not people().still_away(trip):
            answer.delete_cookie(TRIP, path=BACK, httponly=True, samesite="lax")
        if found.sid:
            answer.set_cookie(SESSION, found.sid, path="/", httponly=True, samesite="strict")
        return answer

    @app.get(RETURN_SCRIPT)
    def back_script():
        people()
        return Response(RETURN_CODE, media_type=KINDS[".js"])

    @app.post(SIGN_OUT)
    def leave(request: Request):
        answer = JSONResponse({"to": people().end(cookie(request.scope["headers"], SESSION))})
        answer.delete_cookie(SESSION, path="/", httponly=True, samesite="strict")
        return answer

    def about_reading(now: Reading) -> dict:
        """Which reading an answer is from, how many of the decisions this person may see are signed (the menu shows it; None when that couldn't be looked up),
        and whether something is left out for them."""
        return {"read": now.id, "read_at": now.at, "decisions": None if now.state.report.decisions.problem else len(now.facts), **now.access}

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

    # ---- signing and withdrawing. A form checked writes nothing, and neither does going to prove who you are; only the last two calls do

    @app.post("/api/lineage/reviews")
    def review(table: str = Body(max_length=40), kind: str = Body(max_length=40), place: str = Body("", max_length=40),
               sources: list[str] = Body([], max_length=50), words: str = Body("", max_length=2000), source_kind: str = Body("", max_length=200),
               team: str = Body("", max_length=200), until: str = Body("", max_length=40), decision: str = Body("", max_length=40),
               role: str = Body("", max_length=40)):
        return session.review(Form(table, kind, place, tuple(sources), words, source_kind, team, until, decision, role))

    @app.post("/api/lineage/reviews/look")
    def look(token: str = Body(max_length=100, embed=True)):
        return session.look(token)

    @app.post(PROVE)
    def prove(token: str = Body(max_length=100), checked: bool = Body(strict=True), name: str = Body(max_length=400), opened: str = Body("", max_length=100)):
        found, trip = session.prove(token, checked, name, opened)
        return with_trip(JSONResponse(found), trip) if trip else found

    @app.get("/api/lineage/waiting")
    def waiting(which: str = Query(max_length=40)):
        return session.waiting(which)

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

    session.open = frozenset({"/", *(f"/{name}" for name in pages), BACK, RETURN_SCRIPT, SIGN_OUT})
    session.signed_out = frozenset({"/api/session", SIGN_IN})
    return Guard(app, port, session.signs_here, session.during if session.sign_in else None)


class CantServe(RuntimeError):
    """The address couldn't be opened."""


def why_not_real(project: Project) -> str:
    """Why this project itself isn't served, or nothing. A file that is missing or isn't YAML is shown on the screen, as before."""
    try:
        if load_setting(project, "adapters.web_identity") != "none":
            return ("adapters.web_identity is sso, and signing in on a real project is not built yet. Set it to none in governance/organization.yml: "
                    "the web app then only reads")
    except (MissingSettings, UnreadableSettings):
        pass
    except SettingsError as e:
        return str(e)
    return ""


def signing_in(project: Project, secret: str) -> SignIn:
    found = load_settings(project).get("sign_in")
    provider = Provider(found["issuer"], found["client_id"], secret, found["subject_claim"], found["roles_claim"], found["fresh"]["clock_difference_seconds"],
                        found["fresh"]["ask"], found["fresh"]["context"])
    return SignIn(project, Client(provider), found, f"http://{HOST}:{PORT}", lambda said: print(said, flush=True))


def who_sees_what(project: Project) -> list[str]:
    """Said once at the start, where people sign in: the patterns of access.models that match nothing, or overlap. Raises CantServe on a mistake in the settings."""
    try:
        return access.warnings(access.rules(project), lineage_seen.models_of(lineage_signing.load(project).report).values())
    except SettingsError as e:
        raise CantServe(f"the settings that say who sees what can't be used. {e}") from None


def serve(project: Project, pages: dict[str, bytes], banner: str = "", sign_in: SignIn | None = None) -> None:
    print(f"Open http://{HOST}:{PORT} in a browser. Ctrl+C here stops {PRODUCT}.", flush=True)
    try:
        uvicorn.run(make_app(Session(project, banner, sign_in), pages, PORT), host=HOST, port=PORT, access_log=False, log_level="warning", proxy_headers=False,
                    server_header=False, ws="none")
    except SystemExit:
        raise CantServe(f"{HOST}:{PORT} couldn't be opened. Is {PRODUCT} already running in another window?") from None


@contextlib.contextmanager
def checked_on_enter(project: Project, pressed=None):
    """While the app runs, Enter in its window checks the ledger. Only looks whether a key was pressed, so nothing is left waiting at the end."""
    pressed, over = pressed or _enter_pressed, threading.Event()

    def watch() -> None:
        while not over.wait(0.3):
            if pressed():
                try:
                    said = lineage_review.verified(project)
                except (lineage_review.LedgerDown, SettingsError) as e:
                    said = [f"Not checked: {e}"]
                print("\n".join([f"\n{time.strftime('%H:%M:%S')}", *said]), flush=True)
    watching = threading.Thread(target=watch, daemon=True)
    watching.start()
    try:
        yield
    finally:
        over.set()
        watching.join(30)


def _enter_pressed() -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    try:
        import msvcrt
    except ImportError:                                  # not Windows
        import select
        return bool(select.select([sys.stdin], [], [], 0)[0]) and bool(sys.stdin.readline())
    found = False
    while msvcrt.kbhit():
        found = msvcrt.getwch() in "\r\n" or found
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--practice", action="store_true", help="serve a throwaway copy with made-up data instead of this project")
    parser.add_argument("--with-examples", action="store_true", help="with --practice: start with four made-up decisions already signed")
    parser.add_argument("--people", action="store_true", help="with --practice: made-up people sign in, through Keycloak in Docker, and again for each signature. The ledger is in PostgreSQL, also in Docker")
    args = parser.parse_args(argv)
    if args.with_examples and not args.practice:
        parser.error("--with-examples goes with --practice")
    if args.people and not args.practice:
        parser.error("--people goes with --practice")
    try:
        pages = build_web.built_pages()
    except build_web.NotBuilt as e:
        print(f"{PRODUCT} didn't start: {e}")
        return 1
    copy = None
    try:
        if not args.practice:
            if why := why_not_real(Project(DEFAULT_ROOT)):
                print(f"{PRODUCT} didn't start: {why}")
                return 1
            print("Serving this project. It is only read here.")
            serve(Project(DEFAULT_ROOT), pages)
            return 0
        people = PracticePeople(f"http://{HOST}:{PORT}", port_taken) if args.people else None
        if people is None:
            print("Making the practice copy. This takes about ten seconds.", flush=True)
            with practice.make(Project(DEFAULT_ROOT), examples=args.with_examples) as copy:
                print(practice.BANNER)
                serve(copy.project, pages, practice.BANNER)
        else:
            people.check()
            print("Starting PostgreSQL, for the ledger, and making the practice copy. This takes about 20 seconds.", flush=True)
            with practice_database.running() as database, practice.make(Project(DEFAULT_ROOT), examples=args.with_examples, database=database) as copy:
                print(practice.BANNER)
                practice.people_sign_in(copy, people.issuer, people.client_id, people.roles, people.links)
                for line in who_sees_what(copy.project):
                    print(line, flush=True)
                sign_in = signing_in(copy.project, people.secret)
                print("Starting Keycloak. This takes up to two minutes.", flush=True)
                with people.running(sign_in.client.reachable):
                    print(people.said(), flush=True)
                    print("Press Enter in this window at any time to check the ledger, its definitions and its proofs. No other window can: only this one has the database's password.",
                          flush=True)
                    with checked_on_enter(copy.project):
                        serve(copy.project, pages, practice.BANNER, sign_in)
    except practice.PracticeError as e:
        print(f"No practice copy: {e}")
        return 1
    except (CantServe, NotStarted, lineage_review.LedgerDown) as e:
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
