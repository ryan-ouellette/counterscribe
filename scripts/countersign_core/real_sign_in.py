"""When somebody may sign on a screen of the real project (docs/plans/platform.md, section 6.2), as far as a program can check it.

    missing(project)               what the sign-in settings still lack, a line each. Empty: people could sign in. Asked whether or not signing in is switched on
    why_not(project)               why nothing can be signed on the real project's screens now, or nothing. Asked again at every signature
    why_not_this(project, proof)   why this proof isn't one that a new signature may rest on now, or nothing
    this_computer(issuer)          whether an address names this computer, as far as its text says

No single setting opens it: signing in is switched on, the service is named with https, it isn't on this computer, somebody has a role, and each signature needs a proof
from that very service for that very decision. The address is looked up as well before anything is sent (scripts/web_app/oidc_client.py), because a name can lead back here.

What no program here can know: whether the service really is somewhere else, when a virtual machine or a tunnel on this computer answers under another name, whether the
person used a passkey, and whether scripts/check_sign_in.py passed. Those are the owner's to check.

None of this is asked about a signature that is already in the ledger: it was right when it was made, and the settings may name another service by now.
Imports nothing that reaches a network.
"""

from __future__ import annotations

import ipaddress
import platform
import urllib.parse

from . import proofs
from .project import Project
from .settings import SettingsError, UnreadableSettings, load_setting, load_settings

HERE = "names this computer. Whoever can use this computer could change a service that runs on it, so it never counts for the real project"


def this_computer(issuer: str) -> bool:
    host = (urllib.parse.urlsplit(issuer).hostname or "").rstrip(".").lower()
    try:
        ipaddress.ip_address(host)
        return True                                      # a number says nothing about whose it is, so none is accepted
    except ValueError:
        pass
    own = platform.node().lower()
    return not host or host == "localhost" or host.endswith((".localhost", ".docker.internal")) or bool(own) and host in (own, f"{own}.local")


def missing(project: Project) -> list[str]:
    try:
        settings = load_settings(project)
    except UnreadableSettings as e:
        return [e.words]
    except SettingsError as e:
        return list(e.problems)
    issuer, out = settings.get("sign_in.issuer"), []
    if not issuer:
        out.append("sign_in.issuer: is empty. It is the sign-in service's address, exactly as the service publishes it")
    elif not issuer.startswith("https://"):
        out.append("sign_in.issuer: must start with https on the real project")
    elif this_computer(issuer):
        out.append(f"sign_in.issuer: {HERE}")
    if not settings.get("sign_in.roles"):
        out.append("sign_in.roles: is empty, so nobody would get in. It says which role or group of the service gives which role here")
    return out


def why_not(project: Project) -> str:
    try:
        if load_setting(project, "adapters.web_identity") != "sso":
            return "adapters.web_identity isn't sso"
    except SettingsError as e:
        return e.problems[0]
    return next(iter(missing(project)), "")


def why_not_this(project: Project, proof: proofs.Proof) -> str:
    """Also for a practice copy: a proof from another service, for another app, or with a larger allowance than the settings give, is never used."""
    try:
        block, claims = load_setting(project, "sign_in"), proof.claims()
    except (SettingsError, ValueError):
        return "the settings or the proof can't be read"
    if claims.get("iss") != block["issuer"]:
        return "it is from another sign-in service than the settings name"
    if block["client_id"] not in (claims["aud"] if isinstance(claims.get("aud"), list) else [claims.get("aud")]):
        return "it was made for another app"
    if proof.subject_claim != block["subject_claim"] or (proof.early or 0) > block["fresh"]["early_token_seconds"]:
        return "it was accepted by other rules than the settings give"
    return ""


__all__ = ["missing", "this_computer", "why_not", "why_not_this"]
