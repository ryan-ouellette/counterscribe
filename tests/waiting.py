"""Waiting, for the screen tests, in one place. A test that reads a page at once may read what was there before, or nothing at all: a loop over no buttons passes, and a
ledger read right after a click is still empty. Playwright's expect() waits by itself; whatever it can't ask goes through here.

    settled(page)            nothing is being worked out any more, and what came is drawn
    each(found, least)       every element, once there are at least that many
    fits(page)               the page isn't wider than its window, once it has settled
    until(ask, wanted)       asks again until the answer is wanted, or good. For what isn't on the page: the ledger, a file, the calls that were sent.
                             A file that is being replaced at that moment is asked for again
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from playwright.sync_api import Locator, Page, expect

SECONDS = 20
GOOD = object()
# every line that says something is being worked out ends like this (parts.tsx, Working), and so does a button that waits for its answer
BUSY = "() => [...document.querySelectorAll('p[role=status].card, button[aria-disabled=true]')].every((p) => !p.textContent.endsWith('…'))"
DRAWN = "() => document.fonts.ready.then(() => new Promise((yes) => requestAnimationFrame(() => requestAnimationFrame(() => yes(true)))))"


def settled(page: Page) -> Page:
    page.wait_for_function(BUSY)
    page.evaluate(DRAWN)
    return page


def each(found: Locator, least: int = 1) -> list[Locator]:
    expect(found.nth(least - 1)).to_be_visible()
    settled(found.page)
    return found.all()


def fits(page: Page) -> None:
    settled(page)
    page.wait_for_function("(most) => document.documentElement.scrollWidth <= most", arg=page.viewport_size["width"])


def until(ask: Callable[[], Any], wanted: Any = GOOD) -> Any:
    limit = time.monotonic() + SECONDS
    while True:
        try:
            found = ask()
        except PermissionError:                  # Windows, while the app replaces that file
            if time.monotonic() > limit:
                raise
            time.sleep(0.05)
            continue
        if (bool(found) if wanted is GOOD else found == wanted):
            return found
        if time.monotonic() > limit:
            raise AssertionError(f"still {found!r}" + ("" if wanted is GOOD else f", and not {wanted!r}"))
        time.sleep(0.05)
