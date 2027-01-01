"""Link your sign-in to the signer ID you already have in this project (docs/plans/platform.md, section 2.5). A person runs this, at the keyboard.

    python scripts/link_sign_in.py SIGNER-ID

You sign in once in your browser. Then it shows both sides, who signed in and which signer ID that person would get, and asks you to type the ID. It never compares a name or an
email address, because those can change hands: you are the one who says that both are you. It writes one line to governance/private/people.jsonl, which git ignores, and one to
the audit trail. It signs nothing. Without this, you would get a new, random signer ID the first time you sign in to the app.

It works before adapters.web_identity is switched on. It uses the app's own address, so stop the app first. It never runs in CI or offline.

Exit code 0 when the link was written, and 1 otherwise.
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from collections.abc import Callable
from pathlib import Path

for folder in (Path(__file__).resolve().parent, Path(__file__).resolve().parent / "web_app"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
import desk as desks  # noqa: E402
from check_sign_in import NO_CODE, Stopped, ready  # noqa: E402
from countersign_core import audit_trail, ledger, sign_in_link, web_identity  # noqa: E402
from countersign_core.project import Project  # noqa: E402
from countersign_core.settings import load_setting  # noqa: E402
from oidc_client import Client, NotReachable, Refused, SignedIn  # noqa: E402


def signed_in(client: Client, say: Callable[[str], None], open_desk) -> SignedIn:
    with open_desk() as desk:
        say(f"Open {desk.home} in your browser and sign in as yourself. Ctrl+C here stops.")
        address, trip = client.begin(desk.callback)
        given = dict(desk.wait_for("Link your sign-in: sign in as yourself", address, trip))
        if "error" in given or given.get("iss", client.provider.issuer) != client.provider.issuer:
            raise Stopped(NO_CODE.get(given.get("error", ""), "the service sent you back without signing you in. Its own log says why"))
        found = client.finish(given.get("code", ""), trip, desk.callback)
        desk.done("Go back to the window you started this from. It asks you one question.")
    return found


def both_sides(plan: sign_in_link.Plan, name: str) -> list[str]:
    also = [f"  Note: {plan.others} other {'sign-in' if plan.others == 1 else 'sign-ins'} at this service {'has' if plan.others == 1 else 'have'} this signer ID already. Each of them signs as {plan.signer}."] if plan.others else []
    return ["Who signed in:", f"  name there    {name or '(the service gives none)'}   shown to you only, and never saved", f"  service       {plan.issuer}",
            f"  ID there      {plan.subject}", f"  role here     {' and '.join(plan.roles) or 'none'}", f"  signer ID now {plan.before or 'none'}", "",
            "The signer ID they would get:", f"  signer ID     {plan.signer}", f"  role          {plan.role or 'none'}, when signing with a command", f"  in the ledger {plan.signed} entries", *also]


def link(project: Project, client: Client, signer: str, say: Callable[[str], None], typed: Callable[[str], str], open_desk=desks.opened) -> bool:
    found = signed_in(client, say, open_desk)
    known = load_setting(project, "sign_in.roles")
    plan = sign_in_link.plan(project, client.provider.issuer, found.subject, tuple(dict.fromkeys(known[r] for r in found.roles if r in known)), signer)
    say("")
    for line in both_sides(plan, found.name):
        say(line)
    if plan.problems:
        say("Not linked: " + "; ".join(plan.problems) + ".")
        return False
    say("\nFrom then on, whoever signs in there as that person signs here with that ID. Only do this when both are you.")
    if typed(f"Type {signer} to link them, or press Enter to stop: ").strip() != signer:
        say("Not linked: nothing was written.")
        return False
    sign_in_link.write(project, plan)
    try:
        audit_trail.add(project, [audit_trail.line(audit_trail.LINKED, signer)])
    except ledger.LedgerError:
        say("  The audit trail can't be written, so this isn't in it.")
    say(f"Linked, in {web_identity.PEOPLE}. Nothing was signed.")
    return True


def main(argv: list[str] | None = None, project: Project | None = None) -> int:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("signer", metavar="SIGNER-ID", help="yours, as it is in governance/signers.yml")
    args = parser.parse_args(argv)
    project, say = project or Project(), lambda line: print(line, flush=True)
    client = ready(project, say)
    if client is None:
        return 1
    try:
        return 0 if link(project, client, args.signer, say, input) else 1
    except (Stopped, NotReachable, Refused, desks.Taken, desks.NobodyCame, sign_in_link.NotLinked, web_identity.PeopleError) as e:
        say(f"Not linked: {e}.")
    except (KeyboardInterrupt, EOFError):
        say("Not linked: nothing was written.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
