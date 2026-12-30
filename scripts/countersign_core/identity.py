"""Who is signing, and what role they have: one interface, IdentitySource (N-009, toward N-001 and N-002).

Every place that works out the signer asks here: sign, revoke and the review app's Sign (signing.py),
reject (drafts.py, R-021), the Status screen's "Signing as" line and signers table (status.py), and the
commit guard's list of people (commit_identity.py).

    Identity        who is at the keyboard, as the identity source sees them: source, subject (a stable
                    ID from the source), name and email
    Signer          a person the organization lists: signer ID (as in owner fields), name, email, role
    IdentitySource  current()                    who is at the keyboard; never from typed text or an argument
                    signer_for(identity)         the listed person this identity is, or None
                    confirms(signer_id, identity) why this identity is not that signer (empty: it is)
                    people()                     everyone the source lists
                    ledger_fields(identity)      the identity fields every ledger entry records

Two sources. A request of a web app that people sign in to (web_identity.asked()) gets SsoSource: the person of that request, and nobody when
nobody is signed in, never whoever git names on this computer. Everything else gets the one adapters.identity names:

GitSigners is the only source for commands: git user.name and user.email on this machine, matched against
governance/signers.yml. It reads git with every GIT_* environment variable removed, because variables such
as GIT_CONFIG_COUNT and GIT_CONFIG_PARAMETERS can change what git config reports.

Outside any source, in this core, so every source gets them:
    identity_source(project)   reads adapters.identity in governance/organization.yml; only git_signers exists
    role rules                 the role must be one of ledger.ROLES and in signing.allowed_roles in
                               governance/organization.yml; allowed_roles left in signers.yml refuses signing
                               (two files must never disagree, so neither is picked)
    acting(project, ...)       the identity, the signer and every problem, worked out once per confirmation.
                               entry_fields() is what each ledger entry copies: signer, signer_role and the
                               source's ledger fields. A later bulk sign-off (R-093) copies it into every entry.

No message repeats a git name or email address that doesn't match a listed signer.

The identity= and source= parameters exist for tests only. sign.py, the review app, the MCP server and the
AI side never pass them (a safety check enforces it), and an identity passed in still has to match a person
the organization lists. Nothing here reads a token, a service account or an environment variable that
names a signer, so the AI can never become one. An ID token is checked in full by scripts/web_app/oidc_client.py before anybody counts as signed in,
and being signed in is never enough to sign: Acting.entry_fields asks for the proof that they signed in again for this very decision (proofs.py).
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

import yaml

from . import web_identity
from .ledger import GIT, ROLES, SIGN_IN
from .product import NAME as PRODUCT
from .project import Project
from .settings import SettingsError, load_settings

if TYPE_CHECKING:
    from .proofs import Proof

GIT_SOURCE = GIT
WEB_SOURCE = SIGN_IN
NO_PROOF = "somebody who signed in signs only with a proof made for that decision"
CHOOSE_ROLE = "Choose the role you sign in. You have several that may make this decision"


@dataclass(frozen=True)
class Identity:
    source: str            # "git_signers", or "sso" for somebody who signed in to the web app
    subject: str           # a stable ID from the source (git: the email, lower case)
    name: str
    email: str


def GitIdentity(name: str, email: str) -> Identity:  # noqa: N802  (the name older callers and tests use)
    """An identity as the git source sees it."""
    return Identity(GIT_SOURCE, (email or "").strip().lower(), name or "", email or "")


@dataclass(frozen=True)
class Signer:
    id: str              # the signer ID used in owner fields and in the ledger
    name: str
    email: str
    role: str | None


class IdentityError(Exception):
    pass


class IdentitySource(Protocol):
    name: str            # the adapter name in organization.yml
    label: str           # how messages name it, e.g. "git"
    where: str           # where its people are listed, e.g. governance/signers.yml

    def current(self) -> Identity: ...
    def signer_for(self, identity: Identity) -> Signer | None: ...
    def confirms(self, signer_id: str, identity: Identity) -> list[str]: ...
    def people(self) -> dict[str, Signer]: ...
    def ledger_fields(self, identity: Identity) -> dict: ...
    def nobody(self, identity: Identity) -> str: ...      # why this identity is no signer


# ---------------------------------------------------------------- the git source

def _git_env() -> dict[str, str]:
    """This process's environment without any GIT_* variable, so none can change the identity git reports."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}


class GitSigners:
    """git user.name and user.email on this machine, matched against governance/signers.yml."""
    name = GIT_SOURCE
    label = "git"

    def __init__(self, project: Project):
        self.project = project
        self.where = project.rel(project.signers)

    def current(self) -> Identity:
        def get(key: str) -> str:
            result = subprocess.run(["git", "config", key], cwd=self.project.root, capture_output=True,
                                    text=True, env=_git_env())
            return result.stdout.strip()
        return GitIdentity(get("user.name"), get("user.email"))

    def _listed(self) -> dict[str, dict]:
        if not self.project.signers.exists():
            return {}
        doc = yaml.safe_load(self.project.signers.read_text(encoding="utf-8")) or {}
        signers = doc.get("signers") if isinstance(doc, dict) else None
        return {str(k): v for k, v in (signers or {}).items() if isinstance(v, dict)}

    def people(self) -> dict[str, Signer]:
        return {sid: Signer(sid, str(e.get("name") or ""), str(e.get("email") or ""),
                            str(e["role"]) if e.get("role") else None)
                for sid, e in self._listed().items()}

    def signer_for(self, identity: Identity) -> Signer | None:
        if identity.source != self.name or not identity.name or not identity.email:
            return None
        for signer in self.people().values():
            if identity.name == signer.name and identity.email.lower() == signer.email.lower():
                return signer
        return None

    def confirms(self, signer_id: str, identity: Identity) -> list[str]:
        people = self.people()
        if signer_id not in people:
            return [f"{signer_id!r} is not listed in {self.where}"]
        expected = people[signer_id]
        if identity.source != self.name:
            return [f"the identity comes from {identity.source}, not from {self.name}"]
        problems = []
        if not identity.name or not identity.email:
            problems.append("git user.name and user.email must both be set on this machine")
        if identity.name != expected.name:
            problems.append(f"git user.name does not match the name listed for {signer_id}")
        if identity.email.lower() != expected.email.lower():
            problems.append(f"git user.email does not match the email listed for {signer_id}")
        return problems

    def ledger_fields(self, identity: Identity) -> dict:
        return {"git_name": identity.name, "git_email": identity.email}

    def nobody(self, identity: Identity) -> str:
        return f"this machine's {self.label} identity does not match anyone listed in {self.where}"


# ---------------------------------------------------------------- the web app's source: who signed in

class SsoSource:
    """The person whose request this is (web_identity.py). It has no setting, file or variable of its own to ask, so nothing else can name one."""
    name = WEB_SOURCE
    label = "sign-in"
    where = "the sign-in service"

    def __init__(self, project: Project):
        self.project = project

    def current(self) -> Identity:
        person = web_identity.current()
        return Identity(self.name, person.subject, person.name, "") if person else Identity(self.name, "", "", "")

    def people(self) -> dict[str, Signer]:
        """The people the organization lists. The same for every request, because one reading of lineage serves them all: never who is signed in."""
        return GitSigners(self.project).people()

    def signer_for(self, identity: Identity) -> Signer | None:
        person = web_identity.current()
        if person is None or identity != self.current() or not person.signer:
            return None
        role = web_identity.chosen() or (person.signing[0] if len(person.signing) == 1 else "")
        return Signer(person.signer, person.name, "", role) if role in person.signing else None      # never one of several by itself

    def confirms(self, signer_id: str, identity: Identity) -> list[str]:
        signer = self.signer_for(identity)
        return [] if signer is not None and signer.id == signer_id else ["the person who signed in is not that signer"]

    def ledger_fields(self, identity: Identity) -> dict:
        return {}

    def nobody(self, identity: Identity) -> str:
        person = web_identity.current()
        if person is None:
            return "nobody is signed in"
        if len(person.signing) > 1:
            return "you have several roles that sign, and none was chosen"
        if not person.roles:
            return "you don't have access"
        return f"{' and '.join(person.roles)} {'is a role' if len(person.roles) == 1 else 'are roles'} that can't sign"


SOURCES = {GIT_SOURCE: GitSigners}


# ---------------------------------------------------------------- the core: source, roles, acting

def identity_source(project: Project, settings=None) -> IdentitySource:
    """The identity source organization.yml names (adapters.identity), or the person who signed in when this is a request of theirs.
    Raises SettingsError or IdentityError."""
    if web_identity.asked():
        return SsoSource(project)
    settings = settings or load_settings(project)
    name = settings.get("adapters.identity")
    if name not in SOURCES:
        raise IdentityError(f"adapters.identity is {name!r}, and no identity source of that name is built "
                            f"(built: {', '.join(SOURCES)})")
    return SOURCES[name](project)


def allowed_roles(project: Project, settings=None) -> list[str]:
    """signing.allowed_roles in governance/organization.yml. Raises SettingsError on a bad settings file."""
    settings = settings or load_settings(project)
    return [str(r) for r in settings.get("signing.allowed_roles")]


def leftover_problems(project: Project) -> list[str]:
    """allowed_roles still in signers.yml refuses signing, even when it agrees with organization.yml."""
    if not project.signers.exists():
        return []
    try:
        doc = yaml.safe_load(project.signers.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        return [f"{project.rel(project.signers)} is not valid YAML: {e}"]
    if isinstance(doc, dict) and "allowed_roles" in doc:
        return [f"allowed_roles is in {project.rel(project.signers)}, but it now lives in "
                f"{project.rel(project.settings)} (signing.allowed_roles). Remove it from "
                f"{project.rel(project.signers)}; {PRODUCT} never picks one file over the other"]
    return []


def roles_to_sign_in(project: Project) -> list[str]:
    """The roles that whoever is asking could sign in: for somebody who signed in, each of theirs that signs and is allowed here."""
    if not web_identity.asked():
        found = acting(project)
        return [found.signer.role] if found.ok else []
    person = web_identity.current()
    try:
        allowed = allowed_roles(project)
    except SettingsError:
        return []
    return [r for r in person.signing if role_allowed(r, allowed)] if person else []


def role_allowed(role: str | None, allowed: list[str]) -> bool:
    return role is not None and role in ROLES and role in allowed


def role_problems(signer: Signer, allowed: list[str], where: str, settings_where: str,
                  typed_role: str | None = None) -> list[str]:
    """Why this signer can't sign in their role, whatever source listed them. Empty means they can."""
    problems = []
    if typed_role is not None and typed_role not in ROLES:
        problems.append(f"role {typed_role!r} is not one of {', '.join(ROLES)}")
    role = signer.role
    if role is None:
        problems.append(f"{signer.id} has no role in {where}; there is no default role")
        return problems
    if role not in ROLES:
        problems.append(f"{signer.id}'s role {role!r} is not one of {', '.join(ROLES)}")
    elif role not in allowed:
        problems.append(f"{signer.id}'s role {role} is not in signing.allowed_roles in {settings_where}")
    if typed_role is not None and typed_role != role:
        problems.append(f"the role given ({typed_role}) does not match {signer.id}'s role in {where} ({role})")
    return problems


@dataclass
class Acting:
    """Who is acting, worked out once per confirmation. problems is empty when they may sign."""
    identity: Identity | None
    signer: Signer | None
    problems: list[str] = field(default_factory=list)
    identity_confirmed: bool = False            # the identity matches the signer (roles aside)
    source_name: str | None = None
    source_label: str | None = None
    source_where: str | None = None
    ledger_fields: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.signer is not None and not self.problems

    def entry_fields(self, proof: "Proof | None" = None) -> dict:
        """What every ledger entry records about who signed: signer, signer_role and the source's fields. proof: for somebody who signed in."""
        if self.signer is None:
            raise IdentityError("no signer: nothing to record")
        if self.source_name == WEB_SOURCE:
            if proof is None:
                raise IdentityError(NO_PROOF)
            return {"signer": self.signer.id, "signer_role": self.signer.role, "identity": WEB_SOURCE, **proof.fields()}
        return {"signer": self.signer.id, "signer_role": self.signer.role, **self.ledger_fields}

    def shown_as(self) -> str:
        """The identity for a message: name and email only when they match a listed signer."""
        if self.identity is not None and self.identity_confirmed:
            return f"{self.source_label}: {self.identity.name} <{self.identity.email}>"
        return f"{self.source_label or 'identity'}: does not match {self.source_where or 'the listed signers'}"


def acting(project: Project, signer_id: str | None = None, typed_role: str | None = None, *,
           identity: Identity | None = None, source: IdentitySource | None = None) -> Acting:
    """The person acting and why they can't sign (empty when they can).

    signer_id: the signer named on the command (sign, revoke); the identity must be that person. Without it
    (reject, the review app), the signer is whoever the identity belongs to: there is no picker.
    identity and source: tests only.
    """
    try:
        settings = load_settings(project)
        source = source or identity_source(project, settings)
        allowed = allowed_roles(project, settings)
    except (SettingsError, IdentityError) as e:
        return Acting(None, None, [str(e)])
    identity = identity or source.current()
    result = Acting(identity, None, source_name=source.name, source_label=source.label,
                    source_where=source.where)
    if signer_id is None:
        signer = source.signer_for(identity)
        if signer is None:
            result.problems.append(source.nobody(identity))
    else:
        result.problems += source.confirms(signer_id, identity)
        signer = source.people().get(signer_id)
        if source.name == WEB_SOURCE:                    # as they are in this request: the role the service gives them, and also somebody no list has
            signer = source.signer_for(identity) if not result.problems else None
    result.signer = signer
    if signer is not None:
        result.identity_confirmed = not source.confirms(signer.id, identity)
        if result.identity_confirmed:
            result.ledger_fields = source.ledger_fields(identity)
        result.problems += role_problems(signer, allowed, source.where, project.rel(project.settings), typed_role)
    elif typed_role is not None and typed_role not in ROLES:
        result.problems.append(f"role {typed_role!r} is not one of {', '.join(ROLES)}")
    result.problems += leftover_problems(project)
    return result


def signer_for(identity: Identity, project: Project | None = None) -> Signer | None:
    """The listed person this identity belongs to, or None (the configured source decides)."""
    project = project or Project()
    try:
        return identity_source(project).signer_for(identity)
    except (SettingsError, IdentityError):
        return None
