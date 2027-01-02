"""The proof behind a signed-in signature: that this person signed in again for this very decision (N-001; docs/plans/platform.md, 2.2 and 3.4).

    said(entry)                what is being signed: the fields of the ledger entry that a proof covers (SAID)
    stands_for(entries)        the same for everything that is signed at once: one entry's fields, or a whole batch's as a list, in its order
    nonce(what, part)          what the sign-in service is asked to put in the ID token: the hash of that, with a random part
    names(token)               the names of all its claims, nested ones too, for a person to look through. Never a value
    personal(token)            the names of the claims that hold, or may hold, a name, an address or the like. Never a value
    Proof                      the ID token, the service's public key and the random part. fields(): what the ledger entry records of it
    problems(project, entries, proof)
                               why this proof isn't one for this entry, or for exactly this batch. Empty: it is
    save(project, proof)       keep it (kept.py) beside the ledger. Refused before anything is written when personal() finds something
    why_not(project, entry)    the same check from what was kept: MISSING, or why it doesn't match, or nothing
    verify(project)            the same for every entry, how many saved proofs no entry uses, and which services and keys the proofs are from
    last(project, signer)      when this signer last proved who they are
    made_too_early(...)        whether a token says that the person signed in after it was made, past what is allowed. The one place that compares the two

An entry that says it was signed before the person signed in for it doesn't count, whatever its proof says (clocks.py).

A batch (signing.py) has one proof for all its entries. What is hashed is then the whole list, in order, how many there are, and which ones the person added back
by hand. So the proof holds for exactly that list: with one entry missing, extra, changed or moved, it holds for none of them. The hash of a batch is of another form
than that of one entry, so neither can stand in for the other, also when a batch has only one.

The allowance: some sign-in services date their tokens a few minutes early (sign_in.fresh.early_token_seconds). The number that was used is saved in the proof, so
the check later doesn't depend on what the setting says by then, or on which service is used. It is never more than MOST_EARLY, whatever a file says, and a proof
that was saved without one had none.

A proof is one file in the git-ignored governance/private/proofs/, named by the hash of all its bytes: the token, the key, the random part, the subject
claim and the allowance. The ledger entry holds that hash, so none of them can be changed later without a trace. signing.py saves it first, then the signed
definition, then the ledger entry, each on disk before the next. So a stop at any point leaves at most a proof that nothing uses, which is
harmless and is never deleted, and never a signature without its proof.

Nothing here reaches a network. The sign-in service's own checks (scripts/web_app/oidc_client.py) come first, when the token arrives. Later, this checks again
with the key that was kept beside the token. What that can't show: that the key was the service's own. Someone who can write files could make a new entry, with
a token and a key of their own. So verify names each service and key it met, and says that this was not checked. Compare them with what the service publishes.
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from . import clocks, ledger, web_identity
from .fingerprint import canonical, sha256_text
from .kept import FOLDERS, PROOFS, KeptError, kept
from .ledger_store import ledger_store
from .project import Project

FOLDER = FOLDERS[PROOFS]                             # where the files are, when it is files
ALGORITHMS = {"RS256": "RSA", "PS256": "RSA", "ES256": "EC"}         # each with the kind of key it needs. Never "none", and never a shared secret
PUBLIC = {"RSA": ("kty", "n", "e"), "EC": ("kty", "crv", "x", "y")}   # all that is kept of a key: a certificate could hold a name
SAID = ("action", "item", "fingerprint", "reason", "signer", "signer_role", "expires_on")
ADDED = "batch_exception"                            # a batch's entry that the person added back by hand
Said = dict[str, str] | list[dict[str, str]]         # one entry's fields, or a batch's
KEPT_BEFORE = {"token", "key", "part", "subject_claim"}          # proofs saved before there was an allowance: it counts as 0
KEPT = KEPT_BEFORE | {"early"}
MOST_EARLY = 600                                     # seconds. The most that sign_in.fresh.early_token_seconds may be, and the most that is ever accepted later

# Claims for a person's name, address, phone, picture and the like, without their punctuation. A claim can also be an address of its own: the last part counts
PERSONAL = frozenset("""name givenname familyname middlename nickname displayname commonname fullname firstname lastname surname preferredusername username
    userprincipalname upn uniquename login loginname samaccountname email emailaddress emails emailverified mail othermails proxyaddresses verifiedprimaryemail
    verifiedsecondaryemail phone phonenumber phonenumberverified mobile mobilephone address streetaddress postaladdress locality postalcode picture photo avatar
    profile website birthdate birthday gender ip ipaddr ipaddress""".split())
ADDRESS = re.compile(r"\S@\S")
SHOWN = re.compile(r"[\w.:/#-]{1,120}")

MISSING = "its proof is missing"
WRONG = "its proof doesn't match"


class ProofError(ledger.LedgerError):
    """This proof isn't kept, and nothing is signed with it. Never says what it holds."""


def said(entry: dict) -> dict[str, str]:
    return {k: str(entry.get(k) or "") for k in SAID}


def stands_for(entries: list[dict]) -> Said:
    """Whether they are a batch is what the entries themselves say, never how many there are."""
    if len(entries) == 1 and "batch_id" not in entries[0]:
        return said(entries[0])
    return [{**said(e), ADDED: "true" if e.get(ADDED) else ""} for e in entries]


def nonce(what: Said, part: str) -> str:
    if isinstance(what, dict):
        value: dict = {"part": part, "said": {k: what[k] for k in SAID}}
    else:
        value = {"batch": [{k: one[k] for k in (*SAID, ADDED)} for one in what], "part": part, "size": len(what)}
    return sha256_text(canonical(value)).removeprefix("sha256:")


def signer_of(what: Said) -> tuple[str, str]:
    """(signer, role) of what is being signed. A batch has one of each (ledger.batch_problems)."""
    first = what if isinstance(what, dict) else what[0]
    return first["signer"], first["signer_role"]


def made_too_early(signed_in: int, made: int, allowed: int) -> bool:
    """signed_in: auth_time. made: iat. Both by the service's own clock, so no difference between clocks is allowed here."""
    return signed_in - made > allowed


# ---------------------------------------------------------------- what a token holds

class _Pairs(list):
    """An object of a token with every name it holds, also one that is there twice: a plain dict would keep only the last."""


def _part(token: str, which: int) -> object:
    text = token.split(".")[which]
    return json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)), object_pairs_hook=_Pairs)


def _inside(value: object, path: str = "", name: str = "") -> Iterator[tuple[str, str, object]]:
    """Every claim, nested ones too: the way to it, its own name and its value."""
    if isinstance(value, _Pairs):
        for key, inner in value:
            way = f"{path}.{key}" if path else key
            yield way, key, inner
            yield from _inside(inner, way, key)
    elif isinstance(value, list):
        for inner in value:
            yield path, name, inner
            yield from _inside(inner, path, name)


def _names_a_person(name: str) -> bool:
    return any(re.sub(r"[\W_]", "", n).casefold() in PERSONAL for n in (name, re.split(r"[/:.#]", name)[-1]))


def _all(token: str) -> list[tuple[str, str, object]]:
    try:
        return [*_inside(_part(token, 0)), *_inside(_part(token, 1))]
    except (ValueError, IndexError, RecursionError, binascii.Error):
        raise ProofError("the proof can't be read, so nobody knows what it holds") from None


def _shown(path: str) -> str:
    return path if SHOWN.fullmatch(path) else "a claim whose name can't be shown"


def names(token: str) -> list[str]:
    """Of the claims, not of the token's own header. Raises ProofError."""
    _all(token)
    return sorted({_shown(path) for path, _, _ in _inside(_part(token, 1))})


def personal(token: str) -> list[str]:
    """Raises ProofError when it can't be read: then nobody knows what it holds."""
    return list(dict.fromkeys(_shown(path) for path, name, value in _all(token)
                              if _names_a_person(name) or ADDRESS.search(name) or isinstance(value, str) and ADDRESS.search(value)))


def _public(key: dict) -> dict:
    return {k: key[k] for k in PUBLIC[key["kty"]]}


def key_print(key: dict) -> str:
    return _hash(_bytes(_public(key)))


@dataclass(frozen=True)
class Proof:
    token: str = field(repr=False)
    key: dict = field(repr=False)                        # the service's public key, as it publishes it
    part: str = field(repr=False)                        # the random part of the nonce
    subject_claim: str = "sub"
    early: int | None = None                             # the allowance it was accepted with, in seconds. None: saved before there was one, so 0

    @property
    def hash(self) -> str:
        """Of everything that is kept, not only the token."""
        return _hash(self.stored())

    @property
    def key_print(self) -> str:
        """The key's fingerprint, made the standard way (RFC 7638), so it can be compared with what the service publishes."""
        return key_print(self.key)

    def _public(self) -> dict:
        return _public(self.key)

    def claims(self) -> dict:
        """What the token says, once its signature holds. Raises ValueError. Its times aren't compared with today: a proof is kept for years."""
        import jwt                                       # here, so a ledger without signed-in signatures never loads it
        try:
            algorithm = jwt.get_unverified_header(self.token).get("alg")
            if algorithm not in ALGORITHMS or self.key.get("kty") != ALGORITHMS[algorithm]:
                raise ValueError("another kind of key")
            return jwt.decode(self.token, jwt.PyJWK(self.key, algorithm).key, algorithms=[algorithm],
                              options={"verify_aud": False, "verify_exp": False, "verify_iat": False, "verify_nbf": False})
        except jwt.PyJWTError:
            raise ValueError("its signature doesn't hold") from None

    def fields(self) -> dict[str, str]:
        """What the ledger entry records."""
        return {"proved_at": moment(json.loads(_text(self.token)).get("auth_time")), "proof": self.hash}

    def stored(self) -> bytes:
        return _bytes({"token": self.token, "key": self._public(), "part": self.part, "subject_claim": self.subject_claim,
                       **({} if self.early is None else {"early": self.early})})


def _bytes(value: dict) -> bytes:
    """One fixed form, and exact: nothing is trimmed or left out, so two different proofs never have the same bytes."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _hash(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _text(token: str) -> bytes:
    part = token.split(".")[1]
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def moment(seconds: object) -> str:
    """A time as the service gives it, as the ledger writes it. Empty when it is no such time."""
    if not isinstance(seconds, int) or isinstance(seconds, bool):
        return ""
    try:
        return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return ""


# ---------------------------------------------------------------- one proof, and one entry or one batch

def problems(project: Project, entries: dict | list[dict], proof: Proof) -> list[str]:
    """entries: one, or every one of a batch in its order. The first thing that doesn't hold, in words that are safe to show."""
    entries = [entries] if isinstance(entries, dict) else entries
    if not entries:
        return ["there is nothing it could be for"]
    entry = entries[0]
    try:
        if any(proof.hash != e.get("proof") for e in entries):
            return ["it is another proof"]
        if len({(e.get("batch_id"), e.get("proved_at"), e.get("signer"), e.get("signer_role")) for e in entries}) != 1 \
                or any(e.get("batch_size", 1) != len(entries) for e in entries):
            return ["it was made for something else"]
        claims = proof.claims()
        if claims.get("nonce") != nonce(stands_for(entries), proof.part):
            return ["it was made for another list" if "batch_id" in entry else "it was made for something else"]
        if not claims.get("auth_time") or moment(claims["auth_time"]) != entry.get("proved_at"):
            return ["it says another time"]
        allowed = proof.early or 0
        if not _seconds(allowed) or not 0 <= allowed <= MOST_EARLY:
            return [f"it was saved with an allowance that isn't from 0 to {MOST_EARLY} seconds"]
        if not _seconds(claims.get("iat")) or made_too_early(claims["auth_time"], claims["iat"], allowed):
            return ["it says that the person signed in after it was made"]
        if personal(proof.token):
            return ["it holds a name or an address"]
        signer = web_identity.find(project, str(claims.get("iss")), str(claims.get(proof.subject_claim)))
    except (ValueError, TypeError, KeyError, AttributeError):
        return ["its signature doesn't hold, or it can't be read"]
    except (web_identity.PeopleError, OSError):
        return ["the list of people can't be read, so nobody knows whose it is"]
    except ProofError as e:
        return [str(e)]
    if signer is None:
        return ["the list of people doesn't say whose it is"]
    return [] if signer == entry.get("signer") else ["it is somebody else's"]


def save(project: Project, proof: Proof) -> None:
    if personal(proof.token):                            # asked before anything is opened: not even a temporary file ever holds a name
        raise ProofError("the proof holds a name or an address, so it isn't kept")
    try:
        kept(project, PROOFS).add(proof.hash.removeprefix("sha256:"), proof.stored())
    except KeptError:
        raise ProofError("the proof couldn't be kept") from None


def _seconds(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _read(data: bytes) -> Proof:
    said = json.loads(data)
    if not isinstance(said, dict) or set(said) not in (KEPT, KEPT_BEFORE) or not isinstance(said["key"], dict) \
            or not all(isinstance(said[k], str) for k in KEPT_BEFORE - {"key"}) or "early" in said and not _seconds(said["early"]):
        raise ValueError("not a proof")
    return Proof(said["token"], said["key"], said["part"], said["subject_claim"], said.get("early"))


def why_not(project: Project, entry: dict, batches: dict[str, str] | None = None) -> str:
    """Why this entry's proof doesn't stand behind it, or nothing. An entry signed with git has none, and needs none. One of a batch is looked at with all the
    others: it holds for all of them or for none. batches: the answers so far, for whoever asks about many entries."""
    if entry.get("identity") != ledger.SIGN_IN:
        return ""
    batch = entry.get("batch_id")
    if batch is None:
        return _why_not(project, [entry])
    batches = {} if batches is None else batches
    if batch not in batches:
        batches[batch] = _why_not(project, [e for e in ledger.entries(ledger_store(project)) if e.get("batch_id") == batch])
    return batches[batch]


def _why_not(project: Project, entries: list[dict]) -> str:
    if not entries:
        return f"{WRONG}: it isn't in the ledger"
    if not all(clocks.in_order(e) for e in entries):     # the entry says so itself, so also where its proof isn't
        return f"{WRONG}: it says that it was signed before the person signed in for it"
    entry = entries[0]
    if not ledger.PROOF.fullmatch(str(entry.get("proof"))):
        return MISSING
    try:
        data = _kept(project, entry)
        if data is None:
            return MISSING
        found = problems(project, entries, _read(data)) if _hash(data) == entry["proof"] else ["the file was changed"]
    except (OSError, ValueError, TypeError):
        found = ["the file can't be read"]
    return f"{WRONG}: {found[0]}" if found else ""


def _kept(project: Project, entry: dict) -> bytes | None:
    return kept(project, PROOFS).read(entry["proof"].removeprefix("sha256:"))


def last(project: Project, signer: str) -> str:
    """The latest proved_at of this signer, or nothing."""
    return max((e.get("proved_at") or "" for e in ledger.entries(ledger_store(project)) if e.get("signer") == signer), default="")


# ---------------------------------------------------------------- the whole ledger

@dataclass
class ProofReport:
    checked: int = 0                                     # entries whose proof holds
    sign_ins: int = 0                                    # the proofs behind those: a batch has one for all its entries
    missing: list[str] = field(default_factory=list)     # "line 5, the entry's item"
    wrong: list[str] = field(default_factory=list)       # the same, and why
    elsewhere: int = 0                                   # not checked: missing where proofs never are, a copy from git
    keys: dict[tuple[str, str], int] = field(default_factory=dict)       # (service, the key's fingerprint) -> how many of the proofs that hold
    by_line: list[tuple[int, str]] = field(default_factory=list)         # (which entry, the fingerprint of its proof's key), for the anchor
    unused: int = 0                                      # saved proofs that no entry names: a signature that was stopped halfway. Harmless

    @property
    def ok(self) -> bool:
        return not self.missing and not self.wrong

    @property
    def needed(self) -> int:
        return self.checked + len(self.missing) + len(self.wrong) + self.elsewhere


def together(found: ProofReport) -> str:
    """What to add to the number of entries, when one sign-in stands behind several."""
    return "" if found.sign_ins == found.checked else f" ({found.sign_ins} sign-in{'s' * (found.sign_ins != 1)}: a list signed together has one)"


def verify(project: Project) -> ProofReport:
    report, used, sign_ins, batches = ProofReport(), set(), {}, {}
    for line in ledger_store(project).read_lines():
        if line.entry is None or line.entry.get("identity") != ledger.SIGN_IN:
            continue
        used.add(str(line.entry.get("proof")).removeprefix("sha256:"))
        why, where = why_not(project, line.entry, batches), f"line {line.number}, {line.entry.get('item')}"
        if not why:
            proof = _read(_kept(project, line.entry))
            claims = json.loads(_text(proof.token))
            # One key can be written in more than one way, so the ledger's own rule (no proof twice) isn't enough
            new = (claims["iss"], claims["nonce"]) not in sign_ins
            first, one = sign_ins.setdefault((claims["iss"], claims["nonce"]), (line.number, proof.hash))
            if one != proof.hash:
                report.wrong.append(f"{where}: the sign-in of line {first} again")
                continue
            report.checked += 1
            key = (claims["iss"], proof.key_print)
            report.sign_ins += new
            report.keys[key] = report.keys.get(key, 0) + new
            report.by_line.append((line.number, proof.key_print))
        elif why == MISSING:
            report.missing.append(where)
        else:
            report.wrong.append(f"{where}: {why.removeprefix(WRONG + ': ')}")
    report.unused = sum(1 for name in kept(project, PROOFS).names() if name not in used)
    return report
