"""The practice copy (R-099): a throwaway project with made-up data, where a made-up person may sign decisions about lineage gaps and the descriptions of one
Power BI model.

    with make(Project(...), examples=True) as copy:     a new folder outside the repo, deleted again at the end
        copy.project                                    the project in it
        make(..., database=access)                      its ledger, definitions and proofs in a database (postgres_store.py), from the first example on
    people_sign_in(copy, issuer, ...)                   from now on people sign in to use it on a screen, at the service this process started. Each signature
                                                        on a screen then needs a new sign-in for that very decision (proofs.py)
    made_here(project)                                  whether this process made that folder: the only thing that lets made-up data be
                                                        signed outside a test run (lineage_signing.py asks for decisions, description_review.py for descriptions)
    outside_the_limit(project, items)                   the same limit at the one place that writes to the ledger: whatever else was planned is refused there

THE LIMIT (docs/plans/demo_screens.md, question 2). In a practice copy that this process made, a made-up person signs lineage decisions and the Power BI descriptions of
fec-practice. The permission never covers dbt items, metric links, filing reviews, new metrics, stand-in build results, the made-up catalog, or anything outside the copy.

The permission is a set in this process's memory. No setting, environment variable, file or folder name is looked at, so none can turn it
on: the real project refuses, and so does a copy that another process made, or one that is left behind.

What goes in: the Contoso fixtures, the settings, the rubric, the AI policy and the reference documents as they were last committed (FILES), never the
working files, so no local line of anyone's comes along. The settings name the AI policy, so it has to be there. This process never reaches AI: a screen can ask the
drafter program for drafts (ai_drafts.py), and which providers are allowed is read from the repo that it runs from, never from a copy. Beside the Contoso models there is
FEC Practice: the committed FEC model with ten descriptions and everything that names a real metric taken out, with a name and an owner of its own, and the drafts that
AI made for the real model in December, for when AI can't be used (practice_model.py). The ledger is empty, the signers are
the made-up people of fixtures/lineage/contoso/decisions.json, and the copy has its own git identity and no remote. Before anyone gets to see it, every
file is searched for the name, ID and address of the real project's signers.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

import yaml

from . import audit_trail, lineage_decision, practice_model, scan_store, service_scan, settings_edit, web_identity
from .identity import _git_env
from .metric_ending import rule_from
from .project import Project
from .settings import load_setting

SIGNER = "contoso-owner"
BANNER = "Practice copy. Made-up data. Nothing here reaches your real ledger."
PLANNED = "fixtures/lineage/contoso/decisions.json"
RECORDS = ("data/export_record.json", "data/raw/load_log.jsonl")          # what the FEC tables were loaded from and exported to: no person, no data
FILES = ("fixtures/lineage/contoso", "fixtures/powerbi_model/contoso", "fixtures/powerbi_service/contoso", "fixtures/warehouse/contoso",
         "governance/organization.yml", "governance/rubric.yml", "governance/ai_policy.yml", ".gitignore", "reference", *RECORDS)
MODELS = ("fixtures/powerbi_model/contoso/Contoso Sales.SemanticModel", "fixtures/lineage/contoso/Contoso Supply.SemanticModel",
          "fixtures/lineage/contoso/Contoso Stores.SemanticModel")
REPORTS = ("fixtures/lineage/contoso/Supply Overview.Report",)
BECAUSE = "Made up, for practice"
# Who sees what once people sign in to a practice copy (access.py). cs-owners is a role in the app; the other two are groups that only open models
ACCESS = [{"match": match, "see": who, "sign": who} for match, who in (
    ("contoso-stores*", ["cs-owners", "cs-stores"]), ("contoso-supply*", ["cs-owners", "cs-supply"]), ("contoso-sales*", ["cs-owners"]), (f"{practice_model.KEY}*", ["cs-owners"]),
    ("svc:*", ["cs-owners"]))]
SALES_ANSWERS = "fixtures/warehouse/contoso/sales/answers.json"

_MADE: set[Path] = set()                                  # the folders this process made, and nothing else ever adds to it
_PEOPLE: set[Path] = set()                                # the ones people sign in to


class PracticeError(RuntimeError):
    """The copy couldn't be made. The message never repeats a name or an address."""


@dataclass
class Copy:
    project: Project
    commit: str                                           # the commit its files come from
    signed: list[dict] = field(default_factory=list)      # the examples, when they were asked for
    left_behind: bool = False                             # Windows still held a file when it was deleted


def made_here(project: Project) -> bool:
    return project.root.resolve() in _MADE


def outside_the_limit(project: Project, items: Iterable[str]) -> bool:
    """Whether a ledger entry about one of these is more than a practice copy may ever hold, whoever asks and however it was planned. signing.py asks this at the one place
    that writes. Always False elsewhere: it only ever refuses."""
    return made_here(project) and not all(i.startswith((lineage_decision.GAP_PREFIX, lineage_decision.EXCEPTION_PREFIX, f"pbi:{practice_model.KEY}:")) for i in items)


def has_people(project: Project) -> bool:
    return project.root.resolve() in _PEOPLE


def people_sign_in(copy: Copy, issuer: str, client_id: str, roles: dict[str, str], links: dict[str, str]) -> None:
    """links: the ID the service gives a made-up person -> the made-up signer they already are here."""
    project = copy.project
    if not made_here(project):
        raise PracticeError("only a practice copy that this program made can have made-up people signing in")
    _PEOPLE.add(project.root.resolve())
    settings_edit.set_value(project.settings, "sign_in", {**_sign_in_off(), "issuer": issuer, "client_id": client_id, "roles": dict(roles)})
    settings_edit.set_value(project.settings, "access.models", ACCESS)
    groups = json.loads((Path(__file__).resolve().parents[2] / PLANNED).read_text(encoding="utf-8"))["groups"]       # who may decide for a team as well
    teams = load_setting(project, "lineage.decisions.teams")
    settings_edit.set_value(project.settings, "lineage.decisions.teams", {**teams, **{t: list(dict.fromkeys([*teams[t], *more])) for t, more in groups.items() if t in teams}})
    settings_edit.set_value(project.settings, "adapters.web_identity", "sso")
    for subject, signer in links.items():
        if web_identity.find(project, issuer, subject) != signer:        # a restored copy knows them already
            web_identity.link(project, issuer, subject, signer)
            audit_trail.add(project, [audit_trail.line(audit_trail.LINKED, signer)])


def take_back(copy: Copy, backup: Path) -> None:
    """What a practice backup has beside its database: who is who, and the anchors. The database itself is restored already."""
    from . import anchors, backups
    if not made_here(copy.project):
        raise PracticeError("only a practice copy that this program made can be filled from a practice backup")
    for name, place in (("people.jsonl", web_identity.PEOPLE), ("ledger_anchors.jsonl", anchors.FILE)):
        if (backup / name).exists():
            (copy.project.root / place).parent.mkdir(parents=True, exist_ok=True)
            (copy.project.root / place).write_bytes((backup / name).read_bytes())
    audit_trail.add(copy.project, [audit_trail.line(audit_trail.RESTORED, entry=backups.look(backup).head)])


def _sign_in_off() -> dict:
    """A practice copy never takes the project's own sign-in service."""
    return {"issuer": None, "client_id": "counterscribe", "subject_claim": "sub", "roles_claim": "roles", "roles": {},
            "fresh": {"ask": "max_age", "context": "", "clock_difference_seconds": 30, "early_token_seconds": 0}, "session": {"hours": 8, "idle_minutes": 30}}


@contextlib.contextmanager
def make(repo: Project, examples: bool = False, database: "Access | None" = None) -> Iterator[Copy]:  # noqa: F821
    """A new copy, ready to use. At the end its permission is gone and its folder is deleted. database: where its ledger is kept, instead of in a file."""
    if database is not None:
        from . import postgres_store                     # only here: a copy with a file needs no database driver
    root = Path(tempfile.mkdtemp(prefix="counterscribe-practice-")).resolve()
    copy = Copy(Project(root), "")
    try:
        if root.is_relative_to(repo.root.resolve()):
            raise PracticeError("the temporary folder is inside the project, so no practice copy is made. Check the TEMP variable")
        copy.commit = _files(repo.root, root)
        _fec_practice(repo.root, root, copy.commit)
        planned = json.loads((root / PLANNED).read_text(encoding="utf-8"))
        _settings(copy.project, planned)
        if wrong := practice_model.problems(copy.project):
            raise PracticeError(f"{practice_model.NAME} isn't as it has to be: {wrong[0]}")
        _git(root, planned["signers"][SIGNER])
        _scan(copy.project)
        _nobody_real(repo, root)
        _MADE.add(root)
        if database is not None:
            postgres_store.hold(copy.project, database)
            settings_edit.set_value(copy.project.settings, "adapters.ledger_store", "postgres")
        if examples:
            copy.signed = _examples(copy.project, planned)
            _nobody_real(repo, root)
        yield copy
    finally:
        if database is not None:
            postgres_store.let_go(copy.project)
        _MADE.discard(root)
        _PEOPLE.discard(root)
        copy.left_behind = not _delete(root)


# ---------------------------------------------------------------- what goes in

def _run(where: Path, *args: str) -> bytes:
    done = subprocess.run(["git", *args], cwd=where, env=_git_env(), capture_output=True, timeout=120)
    if done.returncode:
        raise PracticeError(f"git {next(a for a in args if not a.startswith('-') and '=' not in a)} failed, so no practice copy is made")
    return done.stdout


def _files(repo: Path, root: Path) -> str:
    """The listed files of the last commit. Returns that commit."""
    commit = _run(repo, "rev-parse", "HEAD").decode("ascii").strip()
    with tarfile.open(fileobj=io.BytesIO(_run(repo, "archive", "--format=tar", commit, "--", *FILES))) as tar:
        tar.extractall(root, filter="data")
    return commit


def _fec_practice(repo: Path, root: Path, commit: str) -> None:
    """The committed FEC model as FEC Practice, and what belongs to it. The real one never gets into the copy."""
    with tarfile.open(fileobj=io.BytesIO(_run(repo, "archive", "--format=tar", commit, "--", practice_model.REAL))) as tar:
        files = {m.name.removeprefix(f"{practice_model.REAL}/"): tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}
    settings = yaml.safe_load((root / "governance" / "organization.yml").read_text(encoding="utf-8"))
    try:
        files = practice_model.changed(files, rule_from(settings["catalog"]))
    except (ValueError, KeyError) as e:
        raise PracticeError(f"{practice_model.NAME} can't be made: {e}") from None
    own = Path(__file__).resolve().parents[2]            # the made-up parts are this program's own, as its code is
    made = {**{f"{practice_model.FOLDER}/{rel}": data for rel, data in files.items()},
            **{rel: (own / rel).read_bytes() for rel in (practice_model.MANIFEST, practice_model.DRAFTS)}}
    made[Project(root).manifest.relative_to(root).as_posix()] = made[practice_model.MANIFEST]
    for rel, data in made.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)


def _settings(project: Project, planned: dict) -> None:
    """The committed settings, with the Contoso parts and FEC Practice only, and every model public."""
    settings = yaml.safe_load(project.settings.read_text(encoding="utf-8"))
    lineage = settings["lineage"]
    if "sign_in" not in settings:                        # the last commit is older than these settings
        settings_edit.add_top_level(project.settings, "sign_in", {})
        settings_edit.set_value(project.settings, "adapters", {**settings["adapters"], "web_identity": "none"})
    if "trail_days" not in settings["retention"]:
        settings_edit.set_value(project.settings, "retention", {**settings["retention"], "trail_days": 365})
    if "require_sign_in" not in settings["signing"]:
        settings_edit.set_value(project.settings, "signing", {**settings["signing"], "require_sign_in": False})
    if "access" not in settings:
        settings_edit.add_top_level(project.settings, "access", {"models": []})
    if "display" not in settings:
        settings_edit.add_top_level(project.settings, "display", {"time_zone": "local"})
    scanned = [team for e in settings["service_rules"]["owning_teams"] for team in e["groups"]]     # so a certified model there says why it is refused

    fec = project.manifest.relative_to(project.root).as_posix()                    # the warehouse that FEC Practice reads, by its manifest: _fec_practice wrote it there

    def contoso(entries: list[dict], name: str) -> list[dict]:
        return [e for e in entries if str(e[name]).removeprefix("pbi:").startswith("contoso-")]
    for key, value in {
        "adapters.web_identity": "none", "sign_in": _sign_in_off(), "access.models": [], "signing.require_sign_in": False,
        "adapters.ai_providers": [], "adapters.governance_catalog": "none", "adapters.service_scanner": "fixture",
        "adapters.model_source": "pbip_folder",
        "model_source.folders": [*({"folder": f, "sensitivity": "public", "lowered_because": BECAUSE} for f in MODELS),
                                 {"folder": practice_model.FOLDER, "sensitivity": "public", "owner": SIGNER}],
        "lineage.extra_folders": [], "lineage.report_folders": list(REPORTS), "lineage.same_model": [],
        "lineage.warehouses": [*contoso(lineage["warehouses"], "name"), *(w for w in lineage["warehouses"] if w["dbt_manifest"] == fec)],
        "lineage.declared_sources": contoso(lineage["declared_sources"], "id"),
        "lineage.consumers": contoso(lineage["consumers"], "id"),
        "lineage.owners": [*contoso(lineage["owners"], "match"), *planned["owners"]],
        "lineage.decisions.enabled": True,
        "lineage.decisions.teams": {**planned["teams"], **{team: [SIGNER] for team in scanned}},
    }.items():
        settings_edit.set_value(project.settings, key, value)
    project.signers.write_text(yaml.safe_dump({"signers": planned["signers"]}, sort_keys=False), encoding="utf-8", newline="\n")


def _git(root: Path, person: dict) -> None:
    """A repository of its own, with the made-up person's identity, no hooks and no remote."""
    _run(root, "init", "-q", "--template=")
    for key, value in (("user.name", person["name"]), ("user.email", person["email"]), ("user.useConfigOnly", "true"),
                       ("commit.gpgsign", "false"), ("core.hooksPath", ".git/no-hooks")):
        _run(root, "config", "--local", key, value)


def _scan(project: Project) -> None:
    """A scan of the made-up tenant, so the practice copy has reports and dashboards that are at risk."""
    saved = service_scan.run_scan(service_scan.FixtureScanner(project.root / service_scan.FIXTURE_DIR), {o: True for o in service_scan.OPTIONS},
                                  {f: True for f in service_scan.WORKSPACE_FILTERS})
    scan_store.save(project, saved)


def _nobody_real(repo: Project, root: Path) -> None:
    """Refuse a copy that holds the name, ID or address of a real signer. Never says which, or repeats it."""
    listed = [repo.signers.read_bytes(), _run(repo.root, "show", "HEAD:governance/signers.yml")]
    made_up = {SIGNER, *yaml.safe_load((root / "governance" / "signers.yml").read_text(encoding="utf-8"))["signers"]}
    people = {str(v).casefold().encode("utf-8") for text in listed for who, entry in (yaml.safe_load(text) or {}).get("signers", {}).items()
              if who not in made_up for v in (who, entry.get("name"), entry.get("email")) if v}
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        data = path.read_bytes().decode("utf-8", errors="replace").casefold().encode("utf-8")
        if any(p in data for p in people):
            raise PracticeError(f"{path.relative_to(root).as_posix()} names a real signer, so the practice copy isn't opened")


# ---------------------------------------------------------------- the examples

def wish(entry: dict, today: dt.date):
    """One planned decision, as a person would type it. days: how long an exception runs, from today."""
    from . import lineage_signing
    until = (today + dt.timedelta(days=entry["days"])).isoformat() if entry.get("days") is not None else entry.get("until", "")
    return lineage_signing.Wish(entry["kind"], entry["place"], tuple(entry.get("sources", ())), entry["words"], entry.get("source_kind", ""),
                                entry.get("team", ""), until)


def list_table(database: dict, name: str) -> None:
    """As a made-up warehouse was when one of its tables was linked to this one: it was still there."""
    schema, table = name.split(".")
    database["objects"]["rows"].append([schema, table, "U"] + [None] * (len(database["objects"]["columns"]) - 3))


def _examples(project: Project, planned: dict) -> list[dict]:
    """Sign the planned decisions the way sign.py does. The last one's table is taken away again, so it needs review."""
    answers = project.root / SALES_ANSWERS
    kept = answers.read_bytes()
    changed, stale = json.loads(kept), planned["goes_stale"]
    linked = stale["place"].split(".")
    list_table(next(d for d in changed["databases"].values() if any(row[:2] == linked for row in d["objects"]["rows"])), *stale["sources"])
    answers.write_text(json.dumps(changed), encoding="utf-8")
    try:
        signed = [_sign(project, stale)]
    finally:
        answers.write_bytes(kept)
    return signed + [_sign(project, entry) for entry in planned["accepted"]]


def _sign(project: Project, entry: dict) -> dict:
    from . import signing                                 # only here: nothing else in this file signs
    from .lineage_decided import this_day
    plan = signing.plan_decision(project, wish(entry, this_day()), SIGNER)
    if not plan.ok:
        raise PracticeError(f"the example {entry['id']} couldn't be signed: "
                            + "; ".join([*plan.problems, *(p for c in plan.checks for p in (*c.problems, *c.not_checked))]))
    written, = signing.commit(plan)
    return written


def _delete(root: Path) -> bool:
    def again(remove, path, _):
        with contextlib.suppress(OSError):
            os.chmod(path, stat.S_IWRITE)
            remove(path)
    shutil.rmtree(root, onerror=again)
    return not root.exists()
