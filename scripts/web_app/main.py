"""The web app's service (R-099, R-046; docs/plans/web_app.md): turns a request into one call to the core, and the answer into JSON.

    python scripts/web_app/main.py                                 serve this project, on port 8511. It is only read, until people sign in to it
    python scripts/web_app/main.py --practice [--with-examples] [--people] [--restore BACKUP]    make a practice copy, serve it, and delete it at the end

run_web.ps1 builds the pages first and then starts this. It listens on 127.0.0.1 only, port 8510 for a practice copy and 8511 for this project (guard.py), logs no request, keeps no page in the
browser's cache and loads nothing from the internet. It never starts on pages that don't match their source (scripts/build_web.py).

With --people as well, made-up people sign in to the practice copy through Keycloak, and its ledger is in PostgreSQL. This starts both in Docker and removes
both at the end (countersign_core/practice_people.py and practice_database.py). Each signature then needs a new sign-in for that very decision (POST /api/lineage/prove, which writes nothing).

With adapters.web_identity: sso, people sign in to this project itself, through the service that the settings name. It may not run on this computer, and each signature
needs a new sign-in there. While something is missing in the settings, one page says what, and nothing else is served.

Two calls write about lineage: POST /api/lineage/sign, which signs one decision, and POST /api/lineage/withdraw, which takes one back: in a practice copy that this same
process made, or on the real project as above. guard.py refuses them anywhere else before anything here sees them, and session.py and the core ask again.
For the descriptions of FEC Practice, in such a practice copy only, POST /api/descriptions/sign signs one or a whole list, and edit and reject change a draft (descriptions.py).
There too, POST /api/descriptions/publish writes what is signed into the copy's own model file, and /undo puts it back (publishing.py).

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
from collections.abc import Callable
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
for folder in (SCRIPTS, Path(__file__).resolve().parent):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import uvicorn  # noqa: E402
from fastapi import Body, FastAPI, Path as PathValue, Query, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402
from starlette.background import BackgroundTask  # noqa: E402
from starlette.exceptions import HTTPException  # noqa: E402

import build_web  # noqa: E402
from countersign_core import access, anchors, audit_trail, backups, lineage_review, lineage_screens, lineage_seen, lineage_signing, practice  # noqa: E402
from countersign_core.product import NAME as PRODUCT  # noqa: E402
from countersign_core.project import DEFAULT_ROOT, Project  # noqa: E402
from countersign_core.settings import MissingSettings, SettingsError, UnreadableSettings, load_setting, load_settings  # noqa: E402
from countersign_core import ai_drafts, practice_database  # noqa: E402
from countersign_core.practice_people import NotStarted, PracticePeople  # noqa: E402
from guard import AI, AI_ASK, AI_CHANGE, AI_EARLIER, AI_KEEP, AI_STOP, AI_WHAT, WRITE  # noqa: E402
from guard import BACK, EDIT, HOST, PORT, PROVE, PROVE_TEXTS, PUBLISH, PUBLISH_LOOK, REAL_PORT, REJECT, SIGN, SIGN_IN, SIGN_OUT, SIGN_TEXTS, UNDO, WITHDRAW, Guard  # noqa: E402
from oidc_client import Client, NotReachable, port_taken  # noqa: E402
from session import CantRead, Form, OnlyRead, Reading, Session  # noqa: E402
from set_up import lacks, provider, secret_of  # noqa: E402
from sign_in import TRIP_MINUTES, UNREACHABLE, SignIn, cookie  # noqa: E402

KINDS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


NO_LEDGER = ("The ledger's database doesn't answer, so nobody can say what is signed now. Try again in a moment. If it stays like this, stop the app in the window "
             "it was started from, and start it again.")
LEDGER_HELD = "Another program is writing to the ledger, so it can't be looked up yet. Try again in a moment."

NOTHING_HERE = "There is nothing at this address"

RETURN_SCRIPT = "/auth/back.js"
RETURN_PAGE = f"""<!doctype html>
<html lang="en" data-to="PLACE"><head><meta charset="utf-8"><title>Signing in | {PRODUCT}</title><script src="{RETURN_SCRIPT}" defer></script></head>
<body><p>Going back to {PRODUCT}. If nothing happens, <a href="/">open it here</a>.</p></body></html>
"""
RETURN_CODE = "location.replace('/' + document.documentElement.dataset.to)\n"      # in place of this page, so its address isn't kept


def make_app(session: Session, pages: dict[str, bytes], port: int = PORT) -> Guard:
    """pages: the built files, read once at the start, so an address can only ever name one of them."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)       # its help pages load from the internet
    names = session.cookies                              # a practice copy's, or the real project's

    def problem(status: int, words: str, then: BackgroundTask | None = None) -> JSONResponse:
        return JSONResponse({"problem": words}, status, background=then)

    # no answer repeats what was asked, or shows what went wrong inside
    @app.exception_handler(RequestValidationError)
    async def asked_wrongly(_: Request, __: RequestValidationError):
        return problem(400, "That isn't something this app can use")

    @app.exception_handler(HTTPException)
    async def not_there(_: Request, e: HTTPException):
        return problem(e.status_code, NOTHING_HERE)

    @app.exception_handler(lineage_screens.Gone)
    async def gone(request: Request, e: lineage_screens.Gone):
        asked = (*request.path_params.values(), *request.query_params.values(), *getattr(e, "asked", ()))
        return problem(404, str(e), BackgroundTask(session.looked_for, asked, getattr(e, "hidden", False)))        # after the answer, which is the same either way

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
        return session.about(cookie(request.scope["headers"], names.session))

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
        address, trip = people().start(back, cookie(request.scope["headers"], names.session))
        return with_trip(JSONResponse({"to": address}), trip)

    def with_trip(answer: Response, trip: str) -> Response:
        answer.set_cookie(names.trip, trip, max_age=TRIP_MINUTES * 60, path=BACK, httponly=True, samesite="lax")
        return answer

    @app.get(BACK)
    def come_back(request: Request):
        """Not a redirect: that would still count as coming from the other site. This page is our own, and its one script opens the next."""
        trip = cookie(request.scope["headers"], names.trip)
        found = people().come_back(request.query_params.multi_items(), trip)
        answer = Response(RETURN_PAGE.replace("PLACE", html.escape(found.to, quote=True)), media_type=KINDS[".html"])
        if not people().still_away(trip):
            answer.delete_cookie(names.trip, path=BACK, httponly=True, samesite="lax")
        if found.sid:
            answer.set_cookie(names.session, found.sid, path="/", httponly=True, samesite="strict")
        return answer

    @app.get(RETURN_SCRIPT)
    def back_script():
        people()
        return Response(RETURN_CODE, media_type=KINDS[".js"])

    @app.post(SIGN_OUT)
    def leave(request: Request):
        answer = JSONResponse({"to": people().end(cookie(request.scope["headers"], names.session))})
        answer.delete_cookie(names.session, path="/", httponly=True, samesite="strict")
        return answer

    @app.get("/api/trail")
    def trail(request: Request):
        """For an Admin. Anybody else gets what any address that doesn't exist answers, whatever they asked for."""
        try:
            found = session.trail(dict(request.query_params))
        except audit_trail.NotAFilter:
            return problem(400, "That isn't something this app can use")
        except audit_trail.TrailUnread as e:
            return problem(503, str(e))
        return problem(404, NOTHING_HERE, BackgroundTask(session.looked_for, (), True)) if found is None else found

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

    # ---- descriptions of Power BI items (descriptions.py)

    @app.get("/api/descriptions")
    def descriptions(model: str = Query("", max_length=40), show: str = Query("needs", max_length=40), kind: str = Query("all", max_length=40),
                     text: str = Query("", max_length=200), start: int = Query(0, ge=0)):
        return session.descriptions.listing(model, show, kind, text, start)

    @app.get("/api/descriptions/items/{which}")
    def description(which: str = PathValue(max_length=40)):
        return session.descriptions.item(which)

    @app.get("/api/descriptions/together")
    def together(model: str = Query(max_length=40)):
        return session.descriptions.together(model)

    @app.get("/api/descriptions/waiting")
    def waiting_texts(which: str = Query(max_length=40)):
        return session.descriptions.waiting(which)

    # a draft changed or put aside is nothing signed. Of the calls after these two, only the last one signs

    @app.post(EDIT)
    def edit(which: str = Body(max_length=40), text: str = Body(max_length=2000), was: str = Body(max_length=100)):
        return session.descriptions.edit(which, text, was)

    @app.post(REJECT)
    def reject(which: str = Body(max_length=40), reason: str = Body(max_length=2000), was: str = Body(max_length=100)):
        return session.descriptions.reject(which, reason, was)

    @app.post(WRITE)
    def write(which: str = Body(max_length=40), text: str = Body(max_length=2000), was: str = Body("", max_length=100)):
        return session.descriptions.write(which, text, was)

    # ---- asking AI (asking.py). A program of its own does it: this service reaches no AI, and holds no key

    @app.get(AI)
    def ai_state():
        return session.asking.state()

    @app.post(AI_WHAT)
    def ai_what(items: list[str] = Body(max_length=50, embed=True)):
        return session.asking.what(items)

    @app.post(AI_ASK)
    def ai_ask(items: list[str] = Body(max_length=50, embed=True)):
        return session.asking.ask(items)

    @app.post(AI_CHANGE)
    def ai_change(which: str = Body(max_length=40), was: str = Body(max_length=100), wish: str = Body(max_length=2000)):
        return session.asking.change(which, was, wish)

    @app.post(AI_STOP)
    def ai_stop():
        return session.asking.stop()

    @app.post(AI_KEEP)
    def ai_keep(token: str = Body(max_length=100), new: bool = Body(strict=True)):
        return session.asking.keep(token, new)

    @app.post(AI_EARLIER)
    def ai_earlier():
        return session.asking.earlier()

    @app.post("/api/descriptions/reviews")
    def review_texts(items: list[str] = Body(max_length=200), was: list[str] = Body(max_length=200), ticked: list[str] = Body([], max_length=200),
                     together: bool = Body(strict=True), role: str = Body("", max_length=40)):
        return session.descriptions.review(items, was, ticked, together, role)

    @app.post("/api/descriptions/reviews/look")
    def look_texts(token: str = Body(max_length=100, embed=True)):
        return session.descriptions.look(token)

    @app.post(PROVE_TEXTS)
    def prove_texts(token: str = Body(max_length=100), checked: bool = Body(strict=True)):
        found, trip = session.descriptions.prove(token, checked)
        return with_trip(JSONResponse(found), trip) if trip else found

    @app.post(SIGN_TEXTS)
    def sign_texts(token: str = Body(max_length=100), checked: bool = Body(strict=True)):
        return session.descriptions.sign(token, checked)

    # ---- publishing what is signed to the model of a practice copy (publishing.py). Looking writes nothing

    @app.get(PUBLISH)
    def to_publish(again: bool = Query(False)):
        return session.publishing.look(again)

    @app.get(UNDO)
    def to_put_back():
        return session.publishing.look_back()

    @app.post(PUBLISH)
    def publish(token: str = Body(max_length=100, embed=True)):
        return session.publishing.write(token)

    @app.post(UNDO)
    def put_back(token: str = Body(max_length=100, embed=True)):
        return session.publishing.put_back(token)

    @app.post(PUBLISH_LOOK)
    def publish_ended(token: str = Body(max_length=100, embed=True)):
        return session.publishing.ended(token)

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
    return Guard(app, port, session.signs_here, session.during if session.sign_in or session.lacking else None)


class CantServe(RuntimeError):
    """The address couldn't be opened."""


def people_sign_in_here(project: Project) -> bool:
    """Whether adapters.web_identity says so. Anything there but none counts as yes, and then what is wrong is shown: a mistake never means "only read".
    A file that is missing or isn't YAML is shown on the screens themselves."""
    try:
        return load_setting(project, "adapters.web_identity") != "none"
    except (MissingSettings, UnreadableSettings):
        return False
    except SettingsError:
        return True


def started_filling_in(project: Project) -> bool:
    try:
        return bool(load_setting(project, "sign_in.issuer"))
    except SettingsError:
        return False


def signing_in(project: Project, secret: str, practice_copy: bool) -> SignIn:
    home = f"http://{HOST}:{PORT if practice_copy else REAL_PORT}"
    return SignIn(project, Client(provider(project, secret, not practice_copy)), load_settings(project).get("sign_in"), home, lambda said: print(said, flush=True))


def who_sees_what(project: Project) -> list[str]:
    """Said once at the start, where people sign in: the patterns of access.models that match nothing, or overlap. Raises CantServe on a mistake in the settings."""
    try:
        return access.warnings(access.rules(project), lineage_seen.models_of(lineage_signing.load(project).report).values())
    except SettingsError as e:
        raise CantServe(f"the settings that say who sees what can't be used. {e}") from None


def serve(project: Project, pages: dict[str, bytes], banner: str = "", sign_in: SignIn | None = None, lacking: list[str] | None = None, ai: ai_drafts.Link | None = None) -> None:
    """banner and ai: only for a practice copy, which has a port of its own."""
    port = PORT if banner else REAL_PORT
    print(f"Open http://{HOST}:{port} in a browser. Ctrl+C here stops {PRODUCT}.", flush=True)
    try:
        uvicorn.run(make_app(Session(project, banner, sign_in, lacking or [], ai), pages, port), host=HOST, port=port, access_log=False, log_level="warning", proxy_headers=False,
                    server_header=False, ws="none")
    except SystemExit:
        raise CantServe(f"{HOST}:{port} couldn't be opened. Is {PRODUCT} already running in another window?") from None


def serve_this(project: Project, pages: dict[str, bytes]) -> None:
    """This project itself: only read, or with people who sign in, or, while something is missing for that, one page that says what."""
    if not people_sign_in_here(project):
        print("Serving this project. It is only read here.")
        if started_filling_in(project):
            print("sign_in is filled in, but adapters.web_identity is none, so nobody signs in. scripts/check_sign_in.py says whether the service can be used.")
        return serve(project, pages)
    if lacking := lacks(project):
        print("\n".join(["Signing in to this project isn't set up yet, so nothing of it is shown and nothing can be signed. Missing:", *(f"  - {line}" for line in lacking)]))
        return serve(project, pages, lacking=lacking)
    for line in who_sees_what(project):
        print(line, flush=True)
    sign_in = signing_in(project, secret_of(project), False)
    print("Serving this project. People sign in to it. What they sign goes into the real ledger, for good.")
    if why := sign_in.client.trouble():
        print(f"Nobody can sign in yet: {why}. The app can stay open: it asks again each time.")
    with contextlib.closing(sign_in.trail):
        sign_in.trail.started()
        serve(project, pages, sign_in=sign_in)


def checked(project: Project) -> list[str]:
    try:
        return lineage_review.verified(project)
    except (lineage_review.LedgerDown, SettingsError) as e:
        return [f"Not checked: {e}"]


def backed_up(project: Project, database: practice_database.Database, into: Path) -> list[str]:
    try:
        made = database.back_up(project, into)
    except backups.BackupError as e:
        return [f"No backup: {e}"]
    with contextlib.suppress(audit_trail.NoTrail):       # the backup is there all the same
        audit_trail.add(project, [audit_trail.line(audit_trail.BACKED_UP)])
    return [f"Backed up: {made['entries']} entries and {made['proofs']} proofs, in", f"  {made['made']}", f"  {backups.PRIVATE}"]


def anchored(project: Project) -> list[str]:
    """In the practice copy only, so it is gone with it. It goes along in a backup made after it."""
    try:
        said = anchors.plan(project)
        anchors.write(project, said)
    except (anchors.AnchorError, lineage_review.LedgerDown) as e:
        return [f"No anchor: {e}"]
    with contextlib.suppress(audit_trail.NoTrail):
        audit_trail.add(project, [audit_trail.line(audit_trail.ANCHORED, entry=said["head"])])
    return [f"Anchored: {said['entries']} entries, the newest {said['head'].removeprefix('sha256:')[:12]}"]


@contextlib.contextmanager
def answering_keys(does: dict[str, Callable[[], list[str]]], pressed=None):
    """While the app runs, a key in its window does something: ENTER, or a letter. Only looks whether one was pressed, so nothing is left waiting at the end."""
    pressed, over = pressed or _pressed, threading.Event()

    def watch() -> None:
        while not over.wait(0.3):
            if (key := pressed()) in does:
                try:
                    said = does[key]()
                except Exception as e:                   # the keys go on working, and its words could repeat something
                    said = [f"That didn't work ({e.__class__.__name__})"]
                print("\n".join([f"\n{time.strftime('%H:%M:%S')}", *said]), flush=True)
    watching = threading.Thread(target=watch, daemon=True)
    watching.start()
    try:
        yield
    finally:
        over.set()
        watching.join(30)


ENTER = "enter"


def _pressed() -> str:
    """The last key pressed since, or nothing."""
    if not sys.stdin or not sys.stdin.isatty():
        return ""
    try:
        import msvcrt
    except ImportError:                                  # not Windows
        import select
        return (sys.stdin.readline().strip().lower() or ENTER) if select.select([sys.stdin], [], [], 0)[0] else ""
    found = ""
    while msvcrt.kbhit():
        key = msvcrt.getwch()
        found = ENTER if key in "\r\n" else key.lower()
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--practice", action="store_true", help="serve a throwaway copy with made-up data instead of this project")
    parser.add_argument("--with-examples", action="store_true", help="with --practice: start with four made-up decisions already signed")
    parser.add_argument("--people", action="store_true", help="with --practice: made-up people sign in, through Keycloak in Docker, and again for each signature. The ledger is in PostgreSQL, also in Docker")
    parser.add_argument("--restore", type=Path, help="with --practice --people: start with the ledger, definitions, proofs and people of a practice backup")
    args = parser.parse_args(argv)
    if args.restore and (not args.people or args.with_examples):
        parser.error("--restore goes with --practice --people, and without --with-examples")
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
            serve_this(Project(DEFAULT_ROOT), pages)
            return 0
        people = PracticePeople(f"http://{HOST}:{PORT}", port_taken) if args.people else None
        if people is None:
            print("Making the practice copy. This takes about ten seconds.", flush=True)
            with practice.make(Project(DEFAULT_ROOT), examples=args.with_examples) as copy, ai_drafts.running(copy.project) as ai:
                print(practice.BANNER)
                serve(copy.project, pages, practice.BANNER, ai=ai)
        else:
            people.check()
            if args.restore and not backups.look(args.restore).practice:
                raise CantServe("that backup isn't of a practice copy, and a practice copy never holds anything real")
            print("Starting PostgreSQL, for the ledger, and making the practice copy. This takes about 20 seconds.", flush=True)
            with practice_database.running(args.restore) as database, practice.make(Project(DEFAULT_ROOT), examples=args.with_examples, database=database.access) as copy:
                if args.restore:
                    practice.take_back(copy, args.restore)
                    print("\n".join(["Restored from the backup:", *checked(copy.project)]), flush=True)
                print(practice.BANNER)
                practice.people_sign_in(copy, people.issuer, people.client_id, people.roles, people.links)
                for line in who_sees_what(copy.project):
                    print(line, flush=True)
                sign_in = signing_in(copy.project, people.secret, True)
                print("Starting Keycloak. This takes up to two minutes.", flush=True)
                with people.running(sign_in.client.reachable), ai_drafts.running(copy.project) as ai:
                    print(people.said(), flush=True)
                    print("In this window, at any time: Enter checks the ledger, its definitions and its proofs. b makes a backup. a writes an anchor in the practice copy. "
                          "No other window can: only this one has the database.", flush=True)
                    into = DEFAULT_ROOT / backups.FOLDER
                    with contextlib.closing(sign_in.trail), answering_keys({ENTER: lambda: checked(copy.project), "b": lambda: backed_up(copy.project, database, into), "a": lambda: anchored(copy.project)}):
                        sign_in.trail.started()
                        serve(copy.project, pages, practice.BANNER, sign_in, ai=ai)
    except practice.PracticeError as e:
        print(f"No practice copy: {e}")
        return 1
    except (CantServe, NotStarted, lineage_review.LedgerDown, audit_trail.NoTrail, backups.BackupError) as e:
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
