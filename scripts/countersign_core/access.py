"""Who sees which model, and who may decide about it (N-001; docs/plans/platform.md, section 4.1). One place: every call of the web app asks here.

    asking(project)            whose request this is, and what the settings give them
    may_see(who, model)        whether they may see one model, and with it everything that belongs to that model alone
    may_sign(who, place)       why they may not decide about a place, or nothing. Seeing comes first: a team or a role alone never opens a model
    in_group(member, person)   whether a member of a team in lineage.decisions.teams is a directory group this person is in
    warnings(rules, models)    what to say when the app starts: rules that match nothing, or that overlap

Where people sign in, only the settings give anybody a model (access.models in governance/organization.yml), a Viewer and an Admin included. Everywhere else,
with git and for every command, the answer is "all".

When several rules match one model, somebody sees it only when EVERY one of those rules lets them, and the same for deciding. So a second rule can only ever
take something away. No rule for a model: nobody sees it. Settings that can't be read raise SettingsError: whoever asked then shows nothing.

The names in a rule are the ones the sign-in service sends for a person, its groups or its roles in this app, spelled exactly the same. They stay in memory.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from fnmatch import fnmatchcase

from . import web_identity
from .project import Project
from .settings import GROUP, load_setting

PART_HIDDEN = ("Part of this is something you don't have access to, so you can't decide about it here. Ask somebody who can see all of it, or your administrator.")
NO_MODELS = "You don't have access to any models yet. Ask your administrator."
ONLY_YOURS = "This shows only what you have access to."
CANT_TELL = "The settings that say who sees what can't be read, so nothing is shown. Ask your administrator."
FILE, SCANNED = "pbi:", "svc:"


@dataclass(frozen=True)
class Model:
    key: str                                             # as lineage has it: contoso-stores for a model file, svc:model:<ID> for a scanned one
    name: str                                            # as it is shown. For a scanned one: its workspace / its name

    @property
    def called(self) -> tuple[str, ...]:
        """What a rule can match. A scanned model always starts with svc:, so a rule for a model file never opens one that is only named alike."""
        return (self.key, f"{SCANNED}{self.name}") if self.key.startswith(SCANNED) else (self.key, f"{FILE}{self.key}")


@dataclass(frozen=True)
class Rule:
    match: str
    see: frozenset[str]
    sign: frozenset[str]

    def fits(self, model: Model) -> bool:
        return any(fnmatchcase(name.lower(), self.match.lower()) for name in model.called)


@dataclass(frozen=True)
class Asking:
    """One request's own. everything: git, or a command. Without that and without names, nothing is given."""
    everything: bool = False
    names: frozenset[str] = frozenset()
    rules: tuple[Rule, ...] = ()


@dataclass(frozen=True)
class Place:
    """What a decision is about, worked out by lineage_seen.Sight.place."""
    models: tuple[Model, ...]                            # of every table it changes
    whole: bool                                          # whether all it rests on, and all it changes, is there for this person to see
    role: Callable[[], str | None] = lambda: None        # why their role may not make this kind of decision
    team: Callable[[], str | None] = lambda: None        # why they don't speak for its team


def rules(project: Project) -> tuple[Rule, ...]:
    return tuple(Rule(r["match"], frozenset(r["see"]), frozenset(r["sign"])) for r in load_setting(project, "access.models"))


def asking(project: Project) -> Asking:
    """Raises SettingsError when the settings can't be read, also for one part of them."""
    if not web_identity.asked():
        return Asking(everything=True)
    person = web_identity.current()
    if not web_identity.may_enter(person):
        return Asking()
    return Asking(names=frozenset(person.given), rules=rules(project))


def _given(who: Asking, model: Model, what: Callable[[Rule], frozenset[str]]) -> bool:
    if who.everything:
        return True
    found = [r for r in who.rules if r.fits(model)]
    return bool(found) and all(who.names & what(r) for r in found)


def may_see(who: Asking, model: Model) -> bool:
    return _given(who, model, lambda r: r.see)


def may_sign(who: Asking, place: Place) -> str:
    """Empty when they may. The first reason only, and none names a model they can't see."""
    if not place.whole or not all(may_see(who, m) for m in place.models):
        return PART_HIDDEN
    if role := place.role():
        return role
    closed = sorted({m.name for m in place.models if not _given(who, m, lambda r: r.sign)})
    if closed:
        return f"you may look at {', '.join(closed)}, but not decide about {'it' if len(closed) == 1 else 'them'} (access.models in the settings)"
    return place.team() or ""


def in_group(member: str, person: web_identity.Person | None) -> bool:
    return person is not None and member.startswith(GROUP) and member.removeprefix(GROUP) in person.given


def warnings(given: Iterable[Rule], models: Iterable[Model]) -> list[str]:
    """For the window the app was started from. Patterns only, never a person or a group."""
    given, models = list(given), list(models)
    if not given:
        return ["access.models is empty, so nobody who signs in sees any model."]
    out = [f"access.models: the pattern {r.match} matches no model, so it gives nobody anything." for r in given if not any(r.fits(m) for m in models)]
    for m in models:
        found = [r.match for r in given if r.fits(m)]
        if len(found) > 1:
            out.append(f"access.models: {m.name} is matched by {len(found)} patterns ({', '.join(found)}). Only somebody whom every one of them lets see it, sees it.")
        elif not found:
            out.append(f"access.models: no pattern matches {m.name}, so nobody who signs in sees it.")
    return out
