"""Whether people can sign in to the real project here, and what is missing (docs/plans/platform.md, section 6.2).

    lacks(project)             every setting that is missing or can't be used, and the secret, a line each. Never a value
    provider(project, secret)  the sign-in service as the settings describe it
    KEY                        the secret's name in .env. It is read from that file only, never from the environment, and never printed

Nothing falls back to anything: while a line is left, nobody signs in and the app shows only the page that says so.
"""

from __future__ import annotations

from pathlib import Path

from countersign_core import real_sign_in, runtime
from countersign_core.project import Project
from countersign_core.settings import load_settings
from oidc_client import Provider

KEY = "COUNTERSIGN_OIDC_SECRET"
OFFLINE = "Offline mode is on in this window, so .env isn't read and no sign-in service is asked. Start the app in a window without it"


def read_secret(path: Path) -> str:
    """The last one in the file, or nothing. A file that can't be read has none."""
    found = ""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []
    except OSError:
        lines = []
    for line in lines:
        key, sign, value = line.strip().partition("=")
        if sign and key.strip().removeprefix("export ").strip() == KEY:
            found = value.strip()
            if len(found) >= 2 and found[0] == found[-1] and found[0] in "'\"":
                found = found[1:-1]
    return found


def secret_of(project: Project) -> str:
    return "" if runtime.offline() else read_secret(project.root / ".env")


def lacks(project: Project) -> list[str]:
    out = [line.rstrip(".") for line in real_sign_in.missing(project)]
    if runtime.offline():
        return [*out, OFFLINE]
    secret = secret_of(project)
    if not secret:
        out.append(f"{KEY}: is missing or empty in .env. It is the secret that the sign-in service gives this app. Type it there yourself")
    elif not secret.isascii() or not secret.isprintable() or " " in secret:
        out.append(f"{KEY}: in .env, holds a space or a character that no such secret has (value not shown)")
    return out


def provider(project: Project, secret: str, away: bool) -> Provider:
    """away: the service may not run on this computer. Only a practice copy says no."""
    found = load_settings(project).get("sign_in")
    fresh = found["fresh"]
    return Provider(found["issuer"], found["client_id"], secret, found["subject_claim"], found["roles_claim"], fresh["clock_difference_seconds"], fresh["ask"],
                    fresh["context"], fresh["early_token_seconds"], away, found["session"]["hours"] * 3600)
