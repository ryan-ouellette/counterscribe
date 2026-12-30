"""The one-time tokens between the confirm step and Sign or Withdraw (docs/plans/web_app.md, section 4). In this process's memory only, so they are gone when it stops.

    Reviews().add(seen, name, names, kept, whose)
                                  a new token for what one person was shown, and the name they must type. kept: what they filled in. whose: who they are,
                                  where people sign in
    take(token, whose)            what it was for. It works once, whatever happens next, for MINUTES, and for that person only
    peek(token, whose)            the same, and it can still be used after: for whoever goes to the sign-in page first
    look(token)                   the same, for whoever never heard the answer. It ends the token too, so a late request can't write after this

A token is a random text that says nothing. What it stands for (the decision, the signer, the ledger's state and the facts shown) stays here.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field

from countersign_core.lineage_review import Checked

MINUTES = 10
MOST = 50                                                # older ones are forgotten, so memory never fills up


@dataclass
class Review:
    seen: Checked
    name: str                                            # as the page shows it
    names: str                                           # what it is the name of: "table" or "place"
    made: float
    kept: dict = field(default_factory=dict, repr=False)
    whose: tuple[str, ...] = field(default=(), repr=False)
    used: bool = False


class NotUsable(RuntimeError):
    """This token writes nothing. why: "old" or "used"."""

    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


class Reviews:
    def __init__(self, clock=time.monotonic):            # a clock that no change of the computer's time moves
        self._clock, self._kept = clock, {}

    def add(self, seen: Checked, name: str, names: str = "table", kept: dict | None = None, whose: tuple[str, ...] = ()) -> str:
        token = secrets.token_urlsafe(32)
        self._kept[token] = Review(seen, name, names, self._clock(), kept or {}, whose)
        while len(self._kept) > MOST:
            self._kept.pop(next(iter(self._kept)))
        return token

    def peek(self, token: str, whose: tuple[str, ...] = ()) -> Review:
        found = self._kept.get(token)
        if found is None or found.used or found.whose != whose:          # one this process never gave, or somebody else's, looks the same as a used one
            raise NotUsable("used")
        if self._clock() - found.made > MINUTES * 60:
            raise NotUsable("old")
        return found

    def take(self, token: str, whose: tuple[str, ...] = ()) -> Review:
        try:
            return self.peek(token, whose)
        finally:
            self.look(token, whose)

    def look(self, token: str, whose: tuple[str, ...] = ()) -> Review | None:
        found = self._kept.get(token)
        if found is None or found.whose != whose:
            return None
        found.used = True
        return found

    def left(self, review: Review) -> float:
        """Seconds until it is too old."""
        return MINUTES * 60 - (self._clock() - review.made)
