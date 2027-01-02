"""One real drafting run for FEC Practice, by hand, for the "drafts made earlier" that a demo without internet falls back on (docs/plans/demo_screens.md, section 9).

Usage (from the project root):
    python scripts/rehearse_drafts.py              shows exactly what would be sent. Nothing is sent
    python scripts/rehearse_drafts.py --live       asks the AI for the ten descriptions, shows each one, and saves them for you to look at

It makes a throwaway practice copy and asks in it what the screens ask, through the same program (practice_drafter.py), so the allowed providers, the levels, the detectors
and the checks are the same. The copy is deleted at the end. What is saved is one file in the git-ignored drafts/practice/, in the form of fixtures/practice/drafts.json.
Nothing is committed, signed or put in a model by it: whether those drafts go into the repo is the owner's decision, after reading them.

Exit code 1 when nothing was drafted, or not all of it. What was drafted is saved all the same.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from countersign_core import ai_drafts, model_drafting as md, practice, practice_model as pm  # noqa: E402
from countersign_core.project import DEFAULT_ROOT, Project  # noqa: E402

FOLDER = "drafts/practice"
ITEMS = [pm.key_of(gap) for gap in pm.GAPS]


def collected(project: Project) -> list[dict]:
    """Each draft that is saved in the copy, in the form of fixtures/practice/drafts.json."""
    lines = [json.loads(x) for x in project.draft_log.read_text(encoding="utf-8").splitlines() if x.strip()] if project.draft_log.exists() else []
    offered = {x["item"]: x["evidence_released"] for x in lines if x.get("event") == "drafted" and "evidence_released" in x}
    found = []
    for key in ITEMS:
        path = md.draft_path(project, pm.KEY, key)
        if path.exists() and (saved := md.load_saved(path)):
            at = dt.datetime.fromisoformat(str(saved["drafted_at"]))
            found.append({"item": key, "at": (at if at.tzinfo else at.astimezone()).isoformat(timespec="seconds"), "drafted_by": saved["drafted_by"], "model": saved["drafted_model"],
                          "basis": saved["basis"], "description": md._one_line(saved["description"]), "evidence": list(saved.get("evidence") or []), "offered": offered.get(key, [])})
    return found


def ask(ai, say=print, sleep=time.sleep) -> dict:
    """The newest request, once it ended. Says each new line once."""
    said, name = "", ""
    found = ai.ask(do="draft", items=ITEMS)
    while True:
        name, job = ai_drafts.name_of(found.get("provider", "")), found.get("job")
        if job is None:
            raise practice.PracticeError("the program that asks AI refused the request")
        if (now := ai_drafts.words(job, name)) != said:
            say(said := now)
        if job["state"] == ai_drafts.ENDED:
            return job
        sleep(0.5)
        found = ai.ask(do="progress")


def main(argv: list[str] | None = None, running=ai_drafts.running, folder: Path = DEFAULT_ROOT / FOLDER) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="really ask the AI")
    args = parser.parse_args(argv)
    print("Making a throwaway practice copy. This takes about ten seconds.", flush=True)
    try:
        with practice.make(Project(DEFAULT_ROOT)) as copy, running(copy.project) as ai:
            at_first = ai.ask(do="progress")
            name = ai_drafts.name_of(at_first["provider"])
            if at_first["cant"]:
                print(ai_drafts.cant(at_first["cant"], name))
                return 1
            what = ai.ask(do="what", items=ITEMS)
            if "problem" in what:
                print(f"Nothing can be sent: {what['problem']}.")
                return 1
            count = sum(r["items"] for r in what["requests"])
            if not args.live:
                for r in what["requests"]:
                    print(f"\n===== {r['table']}: {r['items']} items =====\n{r['text']}")
                print(f"\nThat is every word that would go to {name}: {len(what['requests'])} requests for {count} items. Nothing was sent. Add --live to send it.")
                return 0
            job = ask(ai)
            drafts = collected(copy.project)
    except (practice.PracticeError, ai_drafts.Stopped) as e:
        print(f"Stopped: {e or 'the program that asks AI ended'}. Nothing was saved.")
        return 1
    if not drafts:
        return 1
    for d in drafts:
        kind = "Best guess, no source" if d["basis"] == "best_guess" else "From: " + ", ".join(e["id"] for e in d["evidence"])
        print(f"\n{d['item'].split(':', 3)[3].replace(':', ' > ')}\n  {d['description']}\n  {kind}")
    for no in job["not_drafted"]:
        print(f"\n{no['item'].split(':', 3)[3].replace(':', ' > ')}\n  No draft: {no['why']}")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"drafts-{dt.datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({"_note": "Real drafts for FEC Practice, asked for by hand with rehearse_drafts.py.", "drafts": drafts}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"\n{len(drafts)} of {len(ITEMS)} drafts are saved in {path}\nRead them. Nothing is committed or signed.")
    return 0 if len(drafts) == len(ITEMS) else 1


if __name__ == "__main__":
    sys.exit(main())
