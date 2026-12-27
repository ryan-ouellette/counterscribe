"""What the web app is serving: which project, who is signing, and the newest reading of its lineage (docs/plans/web_app.md, section 2).

Holds no rule about lineage or signing: it calls the core and keeps the answer. The real project is only ever read here. banner is what
main.py hands over when it made a practice copy itself: no setting, file or request can claim that. It only decides what the screen says;
what may be signed is the core's to decide.
"""

from __future__ import annotations

import datetime as dt
import secrets
import threading
from dataclasses import dataclass, replace

from countersign_core import lineage_rules, lineage_screens, lineage_signing, lineage_view
from countersign_core.model_files import staged_or_tracked_data_files
from countersign_core.project import Project
from countersign_core.settings import SettingsError, load_setting

READS_ONLY = "Signing on this screen works in a practice copy only. Use sign.py, or wait for sign-in."


class CantRead(RuntimeError):
    """Lineage couldn't be worked out. The text says why, in words for a person."""


@dataclass(frozen=True)
class Reading:
    """One run of the lineage rules. Every list a screen shows comes from the same one, so its numbers agree."""
    id: str
    at: str
    view: lineage_view.View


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

    def _read(self) -> Reading:
        found, _ = staged_or_tracked_data_files(self.project.root)
        if found:
            raise CantRead("a Power BI data file is tracked or staged in git. Run python scripts/scan_lineage.py: it says which, and what to do")
        try:
            report = lineage_rules.run(self.project, decisions=lineage_signing.signatures(self.project))
        except SettingsError as e:
            raise CantRead(str(e)) from None
        # nothing set up is not an error: the screen says so, and what the core said about it is its note
        if report.problem and load_setting(self.project, "model_source.folders"):
            raise CantRead(report.problem)
        view = lineage_view.build(report)
        return Reading(secrets.token_hex(6), dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), replace(view, notes=[*view.notes, report.problem]) if report.problem else view)
