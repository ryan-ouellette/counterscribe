"""What two sign-ins say about a sign-in service, for scripts/check_sign_in.py (docs/plans/platform.md, section 2.2). Pure: tokens in, words out.

    look(first, proof, rules, keys)     the table of section 2.2, a Row each: HOLDS, FAILS or UNKNOWN, what was found, and what to change
    words(rows, first, proof)           the same for a person at the keyboard

first is the ordinary sign-in, which opens a session. proof is the second one, asked for as before a signature. Times are measured, claims are named, and no value that
could say who somebody is appears anywhere: not a name, an ID, an address or a group. Uses the same functions as the app itself, so the two can't disagree.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import proofs
from .ledger import ROLES

HOLDS, FAILS, UNKNOWN = "holds", "DOESN'T HOLD", "not checked"
MARGIN = 30                                              # added to what was measured, for the setting


@dataclass(frozen=True)
class Seen:
    """One sign-in. refused: why its token was not believed at all, in the client's fixed words. Then the rest is empty."""
    sent: int                                            # when the person was sent away, by this computer's clock
    back: int                                            # when the token was here
    claims: dict = field(default_factory=dict, repr=False)
    token: str = field(default="", repr=False)
    key: dict = field(default_factory=dict, repr=False)
    contexts: tuple[str, ...] = ()
    refused: str = ""

    @property
    def at(self) -> int | None:
        at = self.claims.get("auth_time")
        return at if isinstance(at, int) and not isinstance(at, bool) and at > 0 else None


@dataclass(frozen=True)
class Rules:
    """What the settings say."""
    subject_claim: str
    roles_claim: str
    roles: dict[str, str]
    clock: int
    early: int
    ask: str
    context: str = ""


@dataclass(frozen=True)
class Keys:
    """Fingerprints: what the service publishes now, what the saved proofs from it were made with, and what the anchors hold."""
    published: frozenset[str]
    used: frozenset[str]
    anchored: frozenset[str]


@dataclass(frozen=True)
class Row:
    name: str
    how: str
    said: str
    change: str = ""


def _seconds(n: int) -> str:
    return f"{abs(n)} second{'' if abs(n) == 1 else 's'}"


def _roles(seen: Seen, rules: Rules) -> tuple[list[str], int]:
    """(their roles here, how many the token names)"""
    given = seen.claims.get(rules.roles_claim, [])
    given = [given] if isinstance(given, str) else given if isinstance(given, list) else []
    known = {rules.roles[g] for g in given if isinstance(g, str) and g in rules.roles}
    return [r for r in dict.fromkeys(rules.roles.values()) if r in known], len(given)


def look(first: Seen, proof: Seen, rules: Rules, keys: Keys | None) -> list[Row]:
    trust = "The service signed it, for this app, and its time hasn't run out"
    if first.refused or proof.refused:
        which = "the first sign-in" if first.refused else "the second sign-in"
        return [Row(trust, FAILS, f"{which}: {first.refused or proof.refused}", "Check sign_in.issuer, sign_in.client_id and the secret in .env, and this computer's clock. "
                    "Nothing else can be said until this holds")]
    out = [Row(trust, HOLDS, "both sign-ins"), Row("It was made for this one decision", HOLDS, "each token came back with the number that was sent along"),
           *_times(first, proof, rules), _names(proof), _same(first, proof, rules), *_strong(proof, rules), *_role(first, proof, rules)]
    return [*out, _key_row(keys)]


def _times(first: Seen, proof: Seen, rules: Rules) -> list[Row]:
    says = "It says when you signed in (auth_time)"
    ask = f"The service has to put auth_time in the ID token. sign_in.fresh.ask is {rules.ask} now: some services send it only when they are asked another way " \
          "(max_age, prompt_login or both). For others, their admin has to add it"
    lacks = [name for name, seen in (("the first sign-in", first), ("the second one", proof)) if seen.at is None]
    out = [Row(says, FAILS, f"it is missing in {' and in '.join(lacks)}. " + ("Without it nothing can be signed in that session" if proof.at is not None else
               "So nobody can know that you signed in just now"), ask) if lacks else Row(says, HOLDS, "both sign-ins")]
    fresh, later = "You really signed in again, after you were sent away", "Later than every sign-in known before"
    order, future = "It isn't later than the token itself (iat), past the allowance", "It isn't in the future by this computer's clock"
    if proof.at is None:
        return [*out, *(Row(name, UNKNOWN, "auth_time is missing", "") for name in (fresh, order, future, later))]
    old = "The service used your earlier sign-in. Try another sign_in.fresh.ask: max_age, prompt_login or both"
    since, gap, ahead = proof.at - proof.sent, proof.at - proof.claims["iat"], proof.at - proof.back
    out.append(Row(fresh, FAILS if since < -rules.clock else HOLDS, f"{_seconds(since)} {'before' if since < 0 else 'after'}", old if since < -rules.clock else ""))
    out.append(_order(order, max([gap, *([first.at - first.claims["iat"]] if first.at is not None else [])]), rules))
    out.append(Row(future, FAILS if ahead > rules.clock else HOLDS, f"{_seconds(ahead)} {'ahead of' if ahead > 0 else 'before'} the moment it arrived here. Up to {rules.clock} ahead is accepted",
                   "Set this computer's clock (Windows: Settings, Time, Sync now), then run this again" if ahead > rules.clock else ""))
    if first.at is None:
        return [*out, Row(later, UNKNOWN, "the first sign-in doesn't say when it was")]
    after = proof.at - first.at
    return [*out, Row(later, HOLDS if after > 0 else FAILS, f"{_seconds(after)} after the first one" if after > 0 else "it is the first sign-in again", "" if after > 0 else old)]


def _order(name: str, gap: int, rules: Rules) -> Row:
    said = f"auth_time is {_seconds(gap)} {'later' if gap > 0 else 'earlier'} than iat. The allowance is {rules.early}"
    if gap == 0:
        said = f"both are the same second. The allowance is {rules.early}"
    if not proofs.made_too_early(gap, 0, rules.early):
        return Row(name, HOLDS, said)
    enough = min(proofs.MOST_EARLY, -(-(gap + MARGIN) // 10) * 10)
    if gap > proofs.MOST_EARLY:
        return Row(name, FAILS, said, f"More than {proofs.MOST_EARLY} seconds is never accepted. This service can't be used until its admin corrects its times")
    return Row(name, FAILS, said, f"This service dates its tokens early. If it does so each time, set sign_in.fresh.early_token_seconds to {enough}, then run this again")


def _names(proof: Seen) -> Row:
    name, found = "The proof holds no name, email or username", proofs.personal(proof.token)
    return Row(name, FAILS, f"it holds {', '.join(found)}", "Have the service stop sending that to this app. Nothing is signed while it does") if found else Row(name, HOLDS, "none that is known. Look through the names of its claims below")


def _same(first: Seen, proof: Seen, rules: Rules) -> Row:
    ids = [s.claims.get(rules.subject_claim) for s in (first, proof)]
    good = isinstance(ids[0], str) and 1 <= len(ids[0]) <= 255 and ids[0] == ids[1]
    return Row("The same person both times", HOLDS if good else FAILS, f"by the claim {rules.subject_claim}" if good else f"the claim {rules.subject_claim} is missing or differs",
               "" if good else "Sign in as yourself both times. If you did, check sign_in.subject_claim")


def _strong(proof: Seen, rules: Rules) -> list[Row]:
    name = "The stronger sign-in that the settings ask for"
    if not rules.context:
        return [Row(name, HOLDS, "none is asked for (sign_in.fresh.context is empty)")]
    good = rules.context in proof.contexts
    return [Row(name, HOLDS if good else FAILS, "the token names it" if good else "the token doesn't name it", "" if good else "Check sign_in.fresh.context, and how the service calls it")]


def _role(first: Seen, proof: Seen, rules: Rules) -> list[Row]:
    out = []
    for name, seen in (("Your role arrives at the first sign-in", first), ("Your role arrives in the proof as well", proof)):
        roles, given = _roles(seen, rules)
        signs = [r for r in roles if r in ROLES]
        if signs:
            out.append(Row(name, HOLDS, " and ".join(roles)))
        elif roles:
            out.append(Row(name, FAILS, f"{' and '.join(roles)}, which can look but not sign", "Give yourself a role at the service that sign_in.roles turns into one that signs"))
        elif rules.roles_claim not in seen.claims:
            out.append(Row(name, FAILS, f"the token has no claim {rules.roles_claim}", "The service has to add it, also when only openid is asked for. Check the name in sign_in.roles_claim, letter for letter"))
        else:
            out.append(Row(name, FAILS, f"the token names {given}, and sign_in.roles lists none of them", "Check the names in sign_in.roles, letter for letter"))
    return out


def _key_row(keys: Keys | None) -> Row:
    name = "The keys of the saved proofs are the service's own"
    if keys is None:
        return Row(name, UNKNOWN, "the service's keys, the saved proofs or the anchors can't be read", "Run python scripts/sign.py verify")
    if not keys.used:
        return Row(name, HOLDS, f"no signature rests on a proof from this service yet, so there is nothing to compare. It publishes {len(keys.published)}")
    gone = keys.used - keys.published
    if not gone:
        return Row(name, HOLDS, f"the service publishes {'the one' if len(keys.used) == 1 else f'all {len(keys.used)}'} they were made with")
    if gone <= keys.anchored:
        return Row(name, HOLDS, f"{len(gone)} of {len(keys.used)} isn't published any more, and an anchor holds it. Services change their keys")
    return Row(name, UNKNOWN, f"{len(gone - keys.anchored)} of {len(keys.used)} is neither published now nor in an anchor",
               "A service may have changed its key before you made an anchor. If it didn't, somebody made that proof up: compare the dates in the service's own log")


def words(rows: list[Row], first: Seen, proof: Seen) -> list[str]:
    wide = max(len(r.how) for r in rows)
    out = []
    for r in rows:
        out.append(f"  {r.how.ljust(wide)}  {r.name}: {r.said}.")
        if r.change:
            out.append(f"  {' ' * wide}    What to change: {r.change}.")
    if proof.token:
        out += ["", "The names of all claims, without any value. Is there one that could hold your name, under a word this program doesn't know?",
                f"  the first sign-in: {', '.join(proofs.names(first.token))}", f"  the proof, which is what would be kept: {', '.join(proofs.names(proof.token))}"]
    bad, unknown = sum(r.how == FAILS for r in rows), sum(r.how == UNKNOWN for r in rows)
    out.append("")
    if bad or unknown:
        out.append(f"Not ready: {bad} {'row doesn' if bad == 1 else 'rows don'}'t hold" + (f", and {unknown} couldn't be checked" if unknown else "") + ". Nothing can be relied on until each one holds.")
    else:
        out.append("Every row holds: this service can be used to sign.")
    return out
