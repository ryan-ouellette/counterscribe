"""The Descriptions screens' side of the service (docs/plans/demo_screens.md, sections 5 and 8): from a request to one call to the core.

    listing(...)          the models this person may see, and the items of one
    item(which)           one item, with what can't be done here and why

It holds no rule: what may be seen and how an item stands come from description_screens.py, which asks who is asking at every request. So nothing is kept here
between two requests, and an answer never holds what was true a moment ago.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from countersign_core import description_screens
from countersign_core.settings import SettingsError, UnreadableSettings

if TYPE_CHECKING:
    from session import Session

NOT_HERE = "Descriptions are only read on this screen. Use draft_model.py, review_model.py and sign.py."
WHAT = ["Ask AI for a draft", "Sign"]                    # shown, and disabled with the reason


class Descriptions:
    def __init__(self, session: "Session"):
        self._session = session

    def _state(self) -> description_screens.State:
        from session import CantRead                     # it loads this file
        try:
            return description_screens.load(self._session.project)
        except SettingsError as e:
            raise CantRead(e.words if isinstance(e, UnreadableSettings) else str(e), getattr(e, "details", "")) from None

    def listing(self, model: str, show: str, kind: str, text: str, start: int) -> dict[str, Any]:
        return description_screens.listing(self._state(), model, show, kind, text, start)

    def item(self, which: str) -> dict[str, Any]:
        return {**description_screens.item(self._state(), which), "off": NOT_HERE, "cant": WHAT}
