"""The one-time tokens between the confirm step and Sign or Withdraw (docs/plans/web_app.md, section 4). In this process's memory only, so they are gone when it stops.

    Reviews().add(seen, name, names)
                                  a new token for what one person was shown, and the name they must type
    take(token)                   what it was for. It works once, whatever happens next, and for MINUTES
    look(token)                   the same, for whoever never heard the answer. It ends the token too, so a late request can't write after this

A token is a random text that says nothing. What it stands for (the decision, the signer, the ledger's state and the facts shown) stays here.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

from countersign_core.lineage_review import Checked

MINUTES = 10
MOST = 50                                                # older ones are forgotten, so memory never fills up


@dataclass
class Review:
    seen: Checked
    name: str                                            # as the page shows it
    names: str                                           # what it is the name of: "table" or "place"
    made: float
    used: bool = False


class NotUsable(RuntimeError):
    """This token writes nothing. why: "old" or "used"."""

    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


class Reviews:
    def __init__(self, clock=time.monotonic):            # a clock that no change of the computer's time moves
        self._clock, self._kept = clock, {}

    def add(self, seen: Checked, name: str, names: str = "table") -> str:
        token = secrets.token_urlsafe(32)
        self._kept[token] = Review(seen, name, names, self._clock())
        while len(self._kept) > MOST:
            self._kept.pop(next(iter(self._kept)))
        return token

    def take(self, token: str) -> Review:
        found = self._kept.get(token)
        if found is None or found.used:                  # one this process never gave looks the same as a used one
            raise NotUsable("used")
        found.used = True
        if self._clock() - found.made > MINUTES * 60:
            raise NotUsable("old")
        return found

    def look(self, token: str) -> Review | None:
        found = self._kept.get(token)
        if found is not None:
            found.used = True
        return found
