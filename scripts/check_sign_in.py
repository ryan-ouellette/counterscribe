"""Check your sign-in service before the web app relies on it for this project (docs/plans/platform.md, section 2.2). A person runs this, at the keyboard.

    python scripts/check_sign_in.py

It has you sign in twice in your browser: once as at the start of the app, and once as before a signature. Then it says which rows of the plan's table hold, in plain
words, and what to change at the service or in the settings when one doesn't. It lists the names of the claims in both tokens, and never a value that says who you are.

It works before adapters.web_identity is switched on: it needs sign_in in governance/organization.yml and the secret in .env. It uses the app's own address, so stop the
app first. It signs nothing, saves no token and writes no file. It never runs in CI or offline.

Exit code 0 when every row holds, and 1 otherwise.
"""

from __future__ import annotations

import argparse
import contextlib
import secrets
import sys
import time
from collections.abc import Callable
from pathlib import Path

for folder in (Path(__file__).resolve().parent, Path(__file__).resolve().parent / "web_app"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
import desk as desks  # noqa: E402
from countersign_core import anchors, proofs, runtime, sign_in_check  # noqa: E402
from countersign_core.project import Project  # noqa: E402
from countersign_core.settings import load_setting, load_settings  # noqa: E402
from guard import HOST, REAL_PORT  # noqa: E402
from oidc_client import Client, NotReachable, Refused  # noqa: E402
from set_up import lacks, provider, secret_of  # noqa: E402

NO_CODE = {"access_denied": "you came back without signing in, or the service refused you"}
CANT_TELL = ("What no program can tell you: whether you used a passkey, and whether the service really runs somewhere else, when a virtual machine or a tunnel on this "
             "computer answers for it. You know both.")


class Stopped(RuntimeError):
    """The check couldn't be made. The text says why, in fixed words."""


def one_sign_in(desk: desks.Desk, client: Client, title: str, proves: bool) -> sign_in_check.Seen:
    """Exactly the requests that the app makes. proves: the one before a signature. Its number stands for no decision, so its token fits none."""
    number = proofs.nonce({k: "check_sign_in" for k in proofs.SAID}, secrets.token_urlsafe(32))
    sent = int(time.time())
    address, trip = client.begin_proof(desk.callback, number) if proves else client.begin(desk.callback)
    given = dict(desk.wait_for(title, address, trip))
    back = int(time.time())
    if "error" in given:
        raise Stopped(NO_CODE.get(given["error"], "the service sent you back without signing you in. Its own log says why"))
    if given.get("iss", client.provider.issuer) != client.provider.issuer:
        return sign_in_check.Seen(sent, back, refused="the answer is from another service")
    try:
        claims, token, key = client.token(given.get("code", ""), trip, desk.callback)
    except Refused as e:
        return sign_in_check.Seen(sent, back, refused=str(e))
    contexts = ()
    try:
        contexts = client.person(claims).contexts
    except Refused as e:
        if e.reason not in ("order", "ahead", "missing"):              # those three have a row of their own
            return sign_in_check.Seen(sent, back, refused=str(e))
    return sign_in_check.Seen(sent, back, claims, token, key, contexts)


def keys(project: Project, client: Client) -> sign_in_check.Keys | None:
    """None: something can't be read, and then nothing is said about them."""
    kept, (found, wrong) = proofs.verify(project), anchors.read(project.root / anchors.FILE)
    if wrong or not kept.ok:
        return None
    published = frozenset(proofs.key_print(k) for k in client.published() if k.get("kty") in proofs.PUBLIC)
    return sign_in_check.Keys(published, frozenset(k for issuer, k in kept.keys if issuer == client.provider.issuer), frozenset(k for said in found for k in said["keys"]))


def rules(project: Project) -> sign_in_check.Rules:
    s = load_settings(project).get("sign_in")
    return sign_in_check.Rules(s["subject_claim"], s["roles_claim"], s["roles"], s["fresh"]["clock_difference_seconds"], s["fresh"]["early_token_seconds"], s["fresh"]["ask"],
                               s["fresh"]["context"])


def check(project: Project, client: Client, say: Callable[[str], None], open_desk=desks.opened) -> bool:
    with open_desk() as desk:
        say(f"Open {desk.home} in your browser. You sign in twice. Ctrl+C here stops.")
        say("1 of 2: as at the start of the app. Waiting for you...")
        first = one_sign_in(desk, client, "Sign-in check, 1 of 2: sign in as usual", False)
        say("2 of 2: as before a signature. The service has to ask you again. Waiting for you...")
        time.sleep(1)                                    # so that two sign-ins are never in one second
        proof = one_sign_in(desk, client, "Sign-in check, 2 of 2: sign in again", True)
        desk.done("That was all. The window you started this from says how it went. Nothing was signed.")
    found = sign_in_check.look(first, proof, rules(project), keys(project, client))
    say("")
    for line in sign_in_check.words(found, first, proof):
        say(line)
    say(CANT_TELL)
    say("Nothing was signed, and no token was saved.")
    good = all(r.how == sign_in_check.HOLDS for r in found)
    if good and load_setting(project, "adapters.web_identity") != "sso":
        say("Next: python scripts/link_sign_in.py YOUR-SIGNER-ID. Signing in to this project is still switched off (adapters.web_identity).")
    return good


def ready(project: Project, say: Callable[[str], None]) -> Client | None:
    """The sign-in client, for the two commands that need one. None: it was said why not. Nothing is asked of the service before every setting is there."""
    if runtime.offline() or not (sys.stdin and sys.stdin.isatty()):
        say("Stopped: this needs a person at the keyboard, and never runs in CI or offline mode.")
        return None
    if lacking := lacks(project):
        say("Stopped: signing in isn't set up yet. Missing:")
        for line in lacking:
            say(f"  - {line}")
        return None
    return Client(provider(project, secret_of(project), away=True))


def main(argv: list[str] | None = None, project: Project | None = None) -> int:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    project, say = project or Project(), lambda line: print(line, flush=True)
    client = ready(project, say)
    if client is None:
        return 1
    say(f"The sign-in service: {client.provider.issuer}\nIt has to know this return address: http://{HOST}:{REAL_PORT}/auth/callback")
    try:
        return 0 if check(project, client, say) else 1
    except (Stopped, NotReachable, desks.Taken, desks.NobodyCame) as e:
        say(f"Stopped: {e}. Nothing was signed, and no token was saved.")
    except KeyboardInterrupt:
        say("Stopped. Nothing was signed, and no token was saved.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
