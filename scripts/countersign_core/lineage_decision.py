"""What an owner's decision about a lineage gap looks like (R-099): the shape only, so any part may load it.

    lineagegap:<the gap's node>           what fills the place where a chain stops, said by an owner:
                                              lineage_link   "filled from these tables"
                                              lineage_load   "loaded this way"
                                          One gap has one answer: signing the second replaces the first
    lineageexception:<the table's node>   lineage_exception: "we know, and it's fine until this date". One Power BI table

A definition holds what the person said and what they were looking at (docs/plans/lineage_decisions.md, section 4). No dates of reads,
no history windows, no messages and no labels are in it, or every new warehouse read would undo every decision.

Signatures is what was signed, as plain values: whoever may read the ledger looks it up (lineage_signing.signatures) and hands it to
lineage, which works out what each decision does today: Facts. Nothing here reads the ledger, a file or a setting.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

GAP_PREFIX, EXCEPTION_PREFIX = "lineagegap:", "lineageexception:"
LINK, LOAD, EXCEPTION = "lineage_link", "lineage_load", "lineage_exception"
GAP_KINDS = (LINK, LOAD)
KINDS = (*GAP_KINDS, EXCEPTION)
SETTING = {LINK: "link", LOAD: "load", EXCEPTION: "exception"}          # its name under lineage.decisions.roles
WORDS = {LINK: "link", LOAD: "explanation", EXCEPTION: "exception"}
RULE = "model.table.lineage"                         # the only rule an exception can be made to, for now
LONGEST_DAYS = 365                                   # no exception runs longer, whatever settings say
MAX_SOURCES = 10
TEXT_CHARS = (10, 300)                               # a note, an explanation, a reason

# The states a signed decision can be in. Only IN_USE counts.
IN_USE = "in use"
NEEDS_REVIEW = "needs review"
CANT_CHECK = "can't be checked now"
ENDED = "ended"
NOT_NEEDED = "no longer needed"
STATES = (NEEDS_REVIEW, CANT_CHECK, ENDED, NOT_NEEDED, IN_USE)          # the ones to look at first, first
WITHDRAWN = "withdrawn"                              # taken back: no decision any more, only shown on the Decisions screen
CONFIRM = "please confirm this is still true"


def is_decision(ref: str) -> bool:
    return ref.startswith((GAP_PREFIX, EXCEPTION_PREFIX))


def about(item: str) -> str:
    """The node a decision is about."""
    return item.removeprefix(GAP_PREFIX) if item.startswith(GAP_PREFIX) else item.removeprefix(EXCEPTION_PREFIX)


def _gap(kind: str, key: str, node_kind: str, stops: str) -> dict[str, Any]:
    return {"kind": kind, "item": GAP_PREFIX + key, "gap": {"key": key, "kind": node_kind, "stops": stops}, "recorded_source": None}


def link_definition(key: str, node_kind: str, stops: str, sources: list[str], note: str) -> dict[str, Any]:
    """sources: the nodes of the tables picked, each seen in the warehouse."""
    return {**_gap(LINK, key, node_kind, stops), "filled_from": sorted(sources), "note": note}


def load_definition(key: str, node_kind: str, stops: str, loaded_by: str, source_kind: str, team: str) -> dict[str, Any]:
    return {**_gap(LOAD, key, node_kind, stops), "loaded_by": loaded_by, "source_kind": source_kind, "team": team}


def exception_definition(key: str, lineage: str, query: str | None, personal: bool, ends: list[dict[str, str]], reason: str,
                         expires_on: str) -> dict[str, Any]:
    """query: a fingerprint of the table's query, never for a table with a personal location: the query holds the path, and a personal
    path is never hashed. ends: every place its chain stops, and how."""
    return {"kind": EXCEPTION, "item": EXCEPTION_PREFIX + key, "rule": RULE,
            "table": {"key": key, "lineage": lineage, "query": None if personal else query, "personal_location": personal,
                      "stops_at": sorted(ends, key=lambda e: (e["key"], e["state"], e["gap"]))},
            "reason": reason, "expires_on": expires_on}


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def day_words(day: str) -> str:
    """2027-03-26 as people read it: 26 Mar 2027."""
    year, month, number = day.split("-")
    return f"{int(number)} {MONTHS[int(month) - 1]} {year}"


@dataclass(frozen=True)
class Signed:
    """One signed decision as the ledger and its stored definition have it. Never who signed it: their role and the date."""
    item: str
    kind: str
    definition: dict[str, Any] | None
    why: str = ""                                    # why the stored definition can't be used
    signer_role: str = ""
    signed_on: str = ""
    signed_at: str = ""                              # the same signature's time, in UTC
    times: int = 1                                   # how often it was signed, renewals included


@dataclass(frozen=True)
class Signatures:
    problem: str | None = None                       # why no decision counts at all
    ignored: int = 0                                 # signed decisions the problem leaves out
    found: tuple[Signed, ...] = ()


NOT_LOOKED_UP = Signatures("the signed decisions weren't looked up")


@dataclass(frozen=True)
class Fact:
    """One signed decision as it stands now. Never who signed it: their role and the date."""
    item: str
    kind: str
    label: str                                       # what it is about, safe to show
    state: str
    reasons: tuple[str, ...] = ()                    # why it doesn't count, safe to show
    notes: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()                    # a link's tables
    words: str = ""                                  # the note, explanation or reason
    source_kind: str = ""
    team: str = ""
    signer_role: str = ""
    signed_on: str = ""
    signed_at: str = ""
    expires_on: str = ""
    confirm: bool = False                            # it still counts, and was signed so long ago that someone should confirm it
    ends_soon: bool = False
    times: int = 1

    @property
    def counts(self) -> bool:
        return self.state == IN_USE

    def line(self) -> str:
        """What it is and whether it counts, in one line. The words a person typed aren't in it."""
        return (f"{self.state}: {WORDS[self.kind]}: {self.label}" + (f" from {', '.join(self.sources)}" if self.sources else "")
                + (f", accepted until {day_words(self.expires_on)}" if self.expires_on else "") + (f", signed {self.times} times" if self.times > 1 else ""))

    def remarks(self) -> list[str]:
        """Why it doesn't count, what to know about it, and what it asks for."""
        return [*self.reasons, *self.notes, *([CONFIRM] if self.confirm else []), *(["it ends soon"] if self.ends_soon else [])]


@dataclass(frozen=True)
class Facts:
    problem: str | None = None                       # why no decision counts at all
    ignored: int = 0                                 # signed decisions the problem leaves out
    found: tuple[Fact, ...] = ()
    soon_days: int = 14                              # lineage.decisions.due_soon_days

    def lines(self) -> list[str]:
        """Counts only."""
        if self.problem:
            left = f" ({self.ignored} signed, none counts)" if self.ignored else ""
            return [f"Decisions: not checked: {self.problem}{left}"]
        return ["Decisions: none signed"] if not self.found else [self.counts_line()]

    def counts_line(self) -> str:
        """Numbers, also when there is none: for what is printed beside lineage's own counts."""
        if self.problem:
            return self.lines()[0]
        parts = [f"{n} {s}" for s in reversed(STATES) if (n := sum(f.state == s for f in self.found)) or s in (IN_USE, NEEDS_REVIEW)]
        parts.append(f"{sum(f.confirm for f in self.found)} to confirm")
        soon = sum(f.ends_soon for f in self.found)
        parts.append(f"{soon} end{'s' if soon == 1 else ''} in the next {self.soon_days} days")
        return "Decisions: " + ", ".join(parts)
