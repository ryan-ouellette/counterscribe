"""What the web app is serving: which project, who is signing, and the newest reading of its lineage (docs/plans/web_app.md, section 2).

Holds no rule about lineage or signing: it calls the core and keeps the answer. The real project is only ever read here. banner is what
main.py hands over when it made a practice copy itself: no setting, file or request can claim that. It only decides what the screen says;
what may be signed is the core's to decide.
"""

from __future__ import annotations

import datetime as dt
import secrets
import sys
import threading
from dataclasses import dataclass, replace

from countersign_core import lineage_screens, lineage_signing, lineage_view
from countersign_core.lineage_decision import KINDS, LOAD, WITHDRAWN, Fact
from countersign_core.model_files import staged_or_tracked_data_files
from countersign_core.project import Project
from countersign_core.settings import SettingsError, UnreadableSettings, load_setting

READS_ONLY = "Signing on this screen works in a practice copy only. Use sign.py, or wait for sign-in."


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

    def about(self) -> dict:
        """The top of every screen. Worked out for each request, never once at the start."""
        return {"practice": bool(self.banner), "banner": self.banner, "reads_only": "" if self.banner else READS_ONLY,
                "signer": lineage_screens.who(self.project)}

    def reading(self, again: bool = False) -> Reading:
        """The newest reading. again: work it out now. When that fails there is none, so an old one is never shown as if it were current."""
        with self._lock:
            if again or self._newest is None:
                self._newest = None
                self._newest = self._read()
            return self._newest

    # ---- what the screens show, with what the core allows. Nothing here can be done on a screen yet, so every action has a reason

    def table(self, now: Reading, which: str) -> dict:
        _, t = lineage_screens.find_table(now.view, which)
        nobody, actions = lineage_signing.actions(now.state, t.row.key)
        by_kind = {a.kind: a for a in actions}
        return lineage_screens.a_table(now.view, which, nobody, [(k, self._why_not(nobody, by_kind[k].why_not())) for k in KINDS],
                                       lambda f: self._asked(now, f, nobody), [c.label for c in by_kind[LOAD].choices if not c.no and not by_kind[LOAD].no])

    def decisions(self, now: Reading) -> dict:
        nobody, _ = lineage_signing.actions(now.state, None)
        return lineage_screens.decisions(now.view, now.state.report.decisions, lineage_signing.withdrawn(now.state), nobody,
                                         lambda f: self._asked(now, f, nobody))

    def _why_not(self, nobody: str, refused: list[str]) -> list[str]:
        """The core's reason comes first, on the real project too: sign.py would refuse the same."""
        if nobody:
            return []                                    # said once, above
        return [f"Not available: {why}" for why in refused] or [lineage_screens.NOT_BUILT if self.banner else READS_ONLY]

    def _asked(self, now: Reading, fact: Fact, nobody: str) -> lineage_screens.Asked:
        tables = lineage_signing.tables_of(now.state, fact.item)
        if fact.state == WITHDRAWN:
            return lineage_screens.Asked([], None, tables)
        withdraw, again = lineage_signing.about_decision(now.state, fact)
        return lineage_screens.Asked(self._why_not(nobody, [withdraw] if withdraw else []),
                                     None if again is None else self._why_not(nobody, [again] if again else []), tables)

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
