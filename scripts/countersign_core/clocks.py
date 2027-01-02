"""This computer's clock, and how it goes with the sign-in service's (docs/web_app.md, "Two clocks").

A signature by somebody who signed in has two times, from two clocks: proved_at, when the sign-in service says they signed in for it, and signed_at, when this
computer wrote it. Nobody can sign before they proved who they are, so signed_at is never earlier. The same second is fine.

    now()                      this computer's time, as the ledger writes it
    wait_until(moment)         when this computer's clock is behind that, by WAIT_SECONDS at most, wait until it isn't. Further behind: it doesn't wait at all
    in_order(entry)            whether an entry's two times are the right way round
    ClocksDiffer               they weren't, so nothing was written

Whoever waits does it before anything is locked, opened or checked, so that every check comes after the wait (session.py and descriptions.py of the web app).
Where the ledger is written (signing._record) nothing waits: it only refuses. Neither time is ever changed to make them fit.
"""

from __future__ import annotations

import datetime as dt
import time

from . import ledger

WAIT_SECONDS = 5
_A_MOMENT = 0.05                                         # a wait can end a little before the clock has moved that far
_wall, _sleep = time.time, time.sleep                    # the tests put a pretend clock here, so none of them really waits


class ClocksDiffer(ledger.LedgerError):
    def __init__(self):
        super().__init__("Nothing was signed. This computer's clock and the sign-in service's clock don't agree. Ask your administrator to check the clock, then try again.")


def now() -> str:
    return dt.datetime.fromtimestamp(int(_wall()), dt.timezone.utc).isoformat(timespec="seconds")


def wait_until(moment: str) -> bool:
    """Whether it waited."""
    try:
        then = dt.datetime.fromisoformat(moment).timestamp()
    except ValueError:                                   # no such time: the checks that follow say so
        return False
    left = float(WAIT_SECONDS)
    while 0 < (behind := then - _wall()) <= max(left, _A_MOMENT) and left > -_A_MOMENT:
        _sleep(behind)
        left -= max(behind, 0.001)
    return left < WAIT_SECONDS


def in_order(entry: dict) -> bool:
    signed, proved = ledger.moment(entry.get("signed_at")), ledger.moment(entry.get("proved_at"))
    return signed is not None and proved is not None and proved <= signed
