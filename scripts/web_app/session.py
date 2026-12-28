"""What the web app is serving: which project, who is signing, and the newest reading of its lineage (docs/plans/web_app.md, section 2).

Holds no rule about lineage or signing: it calls the core and keeps the answer. The real project is only ever read here. banner is what
main.py hands over when it made a practice copy itself. Signing needs more than that: the core is asked, each time, whether this process made the
project's folder (lineage_signing.signs_on_a_screen). No setting, file or request can claim either.

    review(form)               a filled-in form checked: the problems beside their fields, or the confirm step with a one-time token
    sign(token, tick, name)    signs what that token stands for, when everything is still as it was shown. The only thing here that writes
    look(token)                whether that was signed, for a page that never heard the answer
"""

from __future__ import annotations

import datetime as dt
import secrets
import sys
import threading
from dataclasses import dataclass, replace

from countersign_core import lineage_review, lineage_screens, lineage_signing, lineage_view
from countersign_core.lineage_decision import EXCEPTION, KINDS, LINK, LOAD, WITHDRAWN, Fact
from countersign_core.model_files import staged_or_tracked_data_files
from countersign_core.project import Project
from countersign_core.settings import SettingsError, UnreadableSettings, load_setting
from reviews import MINUTES, NotUsable, Reviews

READS_ONLY = "Signing on this screen works in a practice copy only. Use sign.py, or wait for sign-in."


class OnlyRead(RuntimeError):
    """This project is only read here."""


@dataclass(frozen=True)
class Form:
    """What the browser sent. IDs are the short ones it was given: which table, which place, which tables to link."""
    table: str
    kind: str
    place: str = ""
    sources: tuple[str, ...] = ()
    words: str = ""
    source_kind: str = ""
    team: str = ""
    until: str = ""


class CantRead(RuntimeError):
    """Lineage couldn't be worked out. The text says why, in words for a person. details: for whoever fixes it, and safe to show."""

    def __init__(self, words: str, details: str = ""):
        super().__init__(words)
        self.details = details


@dataclass(frozen=True)
class Reading:
    """One run of the lineage rules. Every list a screen shows comes from the same one, so its numbers agree."""
    id: str
    at: str
    view: lineage_view.View
    state: lineage_signing.State                         # what the core needs to say which decisions are allowed


class Session:
    def __init__(self, project: Project, banner: str = ""):
        self.project, self.banner = project, banner
        self._lock = threading.Lock()                    # requests run side by side: one works it out, the others wait for it
        self._newest: Reading | None = None
        self._signing = threading.Lock()                 # one signature at a time, from the last check until it is written
        self._reviews = Reviews()

    def only_read(self) -> bool:
        return not (self.banner and lineage_signing.signs_on_a_screen(self.project))

    def about(self) -> dict:
        """The top of every screen. Worked out for each request, never once at the start."""
        return {"practice": bool(self.banner), "banner": self.banner, "reads_only": READS_ONLY if self.only_read() else "",
                "signer": lineage_screens.who(self.project)}

    def reading(self, again: bool = False) -> Reading:
        """The newest reading. again: work it out now. When that fails there is none, so an old one is never shown as if it were current."""
        with self._lock:
            if again or self._newest is None:
                self._newest = None
                self._newest = self._read()
            return self._newest

    # ---- what the screens show, with what the core allows

    def table(self, now: Reading, which: str) -> dict:
        _, t = lineage_screens.find_table(now.view, which)
        nobody, actions = lineage_signing.actions(now.state, t.row.key)
        by_kind = {a.kind: a for a in actions}
        shown = [(k, self._why_not(nobody, by_kind[k].why_not(), ""), [(c.key, c.label) for c in by_kind[k].open]) for k in KINDS]
        return lineage_screens.a_table(now.view, which, nobody, shown, lambda f: self._asked(now, f, nobody), [c.label for c in by_kind[LOAD].open],
                                       None if self.only_read() or nobody else self._offered(now, t.row.key))

    def _offered(self, now: Reading, key: str | None) -> lineage_screens.Offered:
        first, last = lineage_signing.days_to_accept(now.state)
        return lineage_screens.Offered(lineage_signing.SOURCE_KINDS, lineage_signing.teams_to_name(now.state, key or ""), first.isoformat(), last.isoformat())

    def sources(self, now: Reading, which: str, place: str, text: str) -> dict:
        _, t = lineage_screens.find_table(now.view, which)
        found, note = lineage_signing.tables_to_link(now.state, self._place(now, t.row.key, LINK, place), text)
        return lineage_screens.sources(found, note)

    def _place(self, now: Reading, key: str | None, kind: str, place: str) -> str:
        """The place an ID stands for, among the ones this table lets somebody decide about now."""
        for action in lineage_signing.actions(now.state, key)[1]:
            for c in action.open if action.kind == kind else ():
                if lineage_screens.place_id(c.key) == place:
                    return c.key
        raise lineage_screens.Gone("Nothing can be decided about that place now. Open the table again to see why.")

    def decisions(self, now: Reading) -> dict:
        nobody, _ = lineage_signing.actions(now.state, None)
        return lineage_screens.decisions(now.view, now.state.report.decisions, lineage_signing.withdrawn(now.state), nobody,
                                         lambda f: self._asked(now, f, nobody))

    def _why_not(self, nobody: str, refused: list[str], not_built: str) -> list[str]:
        """The core's reason comes first, on the real project too: sign.py would refuse the same. not_built: said when a practice copy can't do it
        yet; empty when it can."""
        if nobody:
            return []                                    # said once, above
        return [f"Not available: {why}" for why in refused] or ([READS_ONLY] if self.only_read() else [not_built] if not_built else [])

    def _asked(self, now: Reading, fact: Fact, nobody: str) -> lineage_screens.Asked:
        tables = lineage_signing.tables_of(now.state, fact.item)
        if fact.state == WITHDRAWN:
            return lineage_screens.Asked([], None, tables)
        withdraw, again = lineage_signing.about_decision(now.state, fact)
        return lineage_screens.Asked(self._why_not(nobody, [withdraw] if withdraw else [], lineage_screens.NO_WITHDRAW),
                                     None if again is None else self._why_not(nobody, [again] if again else [], lineage_screens.NO_SIGN_AGAIN), tables)

    # ---- from a form to a signature

    def review(self, form: Form) -> dict:
        self._practice_only()
        now = self.reading()
        _, t = lineage_screens.find_table(now.view, form.table)
        if form.kind not in KINDS:
            raise lineage_screens.Gone("That isn't something an owner can decide.")
        if form.kind == EXCEPTION:
            place, sources = t.row.key or "", ()
        else:
            place = self._place(now, t.row.key, form.kind, form.place)
            keys = {lineage_screens.place_id(key): key for key, _ in lineage_signing.tables_to_link(now.state, place)[0]} if form.sources else {}
            if form.kind == LINK and set(form.sources) - set(keys):
                raise lineage_screens.Gone("A table that was picked isn't in the warehouse any more. Pick again.")
            sources = tuple(keys[s] for s in form.sources) if form.kind == LINK else ()
        wish = lineage_signing.Wish(form.kind, place, sources, form.words, form.source_kind if form.kind == LOAD else "",
                                    form.team if form.kind == LOAD else "", form.until if form.kind == EXCEPTION else "")
        return self._shown(self._check(wish), t.row.table)

    def _check(self, wish: lineage_signing.Wish) -> lineage_review.Checked:
        try:
            return lineage_review.check(self.project, wish)
        except SettingsError as e:
            raise CantRead(e.words if isinstance(e, UnreadableSettings) else str(e), getattr(e, "details", "")) from None

    def _shown(self, found: lineage_review.Checked, name: str) -> dict:
        """The problems, or the confirm step. Only what can be signed gets a token."""
        name = lineage_screens.clean(name).strip()       # as the page shows it, so it can be typed
        token = "" if found.problems else self._reviews.add(found, name)
        return lineage_screens.confirm(found, name, token, MINUTES)

    def sign(self, token: str, checked: bool, name: str) -> dict:
        self._practice_only()
        with self._signing:
            try:
                review = self._reviews.take(token)
            except NotUsable as e:
                return {"result": e.why}
            if checked is not True or name.strip() != review.name:
                return {"result": "not confirmed"}
            try:
                lineage_review.sign(self.project, review.seen)
            except lineage_review.Changed as e:
                return {"result": "changed", "review": self._shown(e.now, review.name)}
            except lineage_review.NotWritten as e:
                return {"result": "busy" if e.busy else "refused"}
            finally:
                self._forget()
        return {"result": "signed"}

    def look(self, token: str) -> dict:
        """Waits for a signature that is still being written, and ends the token: after "not signed", a late request can't sign."""
        self._practice_only()
        with self._signing:
            review = self._reviews.look(token)
            if review is None:
                return {"result": "unknown"}
            signed = lineage_review.was_signed(self.project, review.seen)
            self._forget()
        return {"result": "signed" if signed else "not signed"}

    def _practice_only(self) -> None:
        if self.only_read():
            raise OnlyRead(READS_ONLY)

    def _forget(self) -> None:
        """The next screen works lineage out again, so none shows what was true before a signature."""
        with self._lock:
            self._newest = None

    def _read(self) -> Reading:
        found, _ = staged_or_tracked_data_files(self.project.root)
        if found:
            raise CantRead("a Power BI data file is tracked or staged in git. Run python scripts/scan_lineage.py: it says which, and what to do")
        try:
            state = lineage_signing.load(self.project)
        except UnreadableSettings as e:
            raise CantRead(e.words, e.details) from None
        except SettingsError as e:
            raise CantRead(str(e)) from None
        report = state.report
        # nothing set up is not an error: the screen says so, and what the core said about it is its note
        if report.problem and load_setting(self.project, "model_source.folders"):
            raise CantRead(report.problem)
        view = lineage_view.build(report, most=sys.maxsize)
        view = replace(view, notes=[*view.notes, report.problem]) if report.problem else view
        return Reading(secrets.token_hex(6), dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), view, state)
