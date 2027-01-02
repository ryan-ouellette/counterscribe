"""Reviewing a Power BI draft (Connectors C6, commit 3): what a person sees, the check after an edit, and the rejection.

    review(project, key)                     the item, its draft, each cited source and whether that source is signed. Reads only
    recheck(project, key)                    every check again; only the draft file's comment block and its check: value change
    edit(project, key, text, was)            the same draft with a person's own words in it, for a screen. The AI's text stays in the draft log
    write(project, key, text, was)           a description that a person writes, without AI: no source, no best guess, and no AI named
    reword(project, key, text, was, by)      the same draft with another wording in it, which AI gave because a person asked for one
    mark(saved)                              what to compare to see whether a draft is still the one somebody read
    reject_powerbi_draft(project, key, why)  move the draft to rejected/, and log who (from the identity source) and why

No AI here: this module and scripts/review_model.py never load the gateway, and no AI-side script loads them. Nothing here
signs; that is scripts/sign.py. Formulas are never shown.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field

from . import catalog_evidence, ledger, model_drafting as md, pbi_items as pi, pbi_links
from .drafts import DraftError
from .fingerprint import sha256_text
from .identity import WEB_SOURCE, Identity, IdentitySource, acting
from .pbip_model import Table
from .product import NAME as PRODUCT
from .project import Project

MOST_CHARACTERS = 1000                       # of a person's own text. The rubric says how long a good one is
NOT_SHOWN = "(not shown: a person is inside it)"


@dataclass
class Source:
    id: str
    used_for: str
    excerpt: str
    location: str
    signed: str = ""                         # a dbt source: whether Counterscribe holds a signature for it; a catalog
                                             # definition: whether the measure's link to that metric is signed


@dataclass
class ItemReview:
    key: str
    status: pi.PbiStatus
    facts: list[str]                         # kind, type, folder, hidden, supporting
    current: str | None                      # the description in the model now
    description: str                         # the draft
    basis: str
    edited: bool
    sources: list[Source]
    conflicts: list[str]
    check: pi.DraftCheck
    sign_command: str
    cant_sign: str | None                    # a reason that has nothing to do with the draft (the model's level)
    drafted: str = ""
    evidence_changed: list[str] = field(default_factory=list)      # of the earlier signature


def _find(project: Project, key: str) -> tuple[pi.Models, md.ModelRun, md.Target]:
    models = pi.load(project)
    run, target, why = models.find(key)
    if target is None:
        raise DraftError(why)
    if pi.person_inside(run.context, target):
        raise DraftError(pi.PERSON_INSIDE.replace("signed", "reviewed here"))
    return models, run, target


def _dbt_signed(project: Project, ids: list[str]) -> dict[str, str]:
    """For each cited dbt source, the sign-off status of the dbt item that holds its description."""
    if not any(i.startswith("dbt:") for i in ids):
        return {}
    from .signing import item_statuses
    statuses = item_statuses(project)
    by_column = {f"{s.item.model}.{s.item.column}": s for s in statuses.values() if s.item.column}
    found = {}
    for eid in ids:
        name = eid.removeprefix("dbt:")
        if name.startswith("metric."):
            s = statuses.get(f"metric:{name.removeprefix('metric.')}")
        elif "." in name:                    # a column that is no dimension or entity is signed with its model
            s = by_column.get(name) or statuses.get(f"model:{name.split('.')[0]}")
        else:
            s = statuses.get(f"model:{name}")
        if eid.startswith("dbt:"):
            found[eid] = f"{s.status} in {PRODUCT}" if s else "not a governed item"
    return found


def _catalog_signed(project: Project, models: pi.Models, run: md.ModelRun, key: str, ids: list[str]) -> dict[str, str]:
    """For each cited catalog definition, whether this measure's link to that very metric is signed. The AI side can't
    look this up: it takes the annotation as it stands."""
    ids = [i for i in ids if i.startswith(catalog_evidence.PREFIX)]
    if not ids:
        return {}
    signed = {s.definition.get("metric") for s in pbi_links.statuses(project, models, pbi_links.load_catalog(project))
              if s.measure == key and s.counts_as_signed and s.definition}
    found = {}
    for eid in ids:
        definition = run.context.catalog.find(eid)
        found[eid] = ("link not checked" if definition is None
                      else "link signed" if definition.uid in signed else "link not signed")
    return found


def review(project: Project, key: str) -> ItemReview:
    models, run, target = _find(project, key)
    ctx, item = run.context, target.item
    check = pi.check_draft(ctx, target)
    if check.saved is None:
        raise DraftError("; ".join(check.problems))
    saved = check.saved

    def shown(text) -> str:
        return NOT_SHOWN if ctx.patterns.found_in(str(text)) else md._one_line(text)

    facts = [f"{target.kind} in table {target.table.name}" if not isinstance(item, Table) else f"table ({item.kind})"]
    for label, value in (("data type", getattr(item, "data_type", None)), ("display folder",
                         getattr(item, "display_folder", None)), ("format", getattr(item, "format_string", None))):
        if value:
            facts.append(f"{label} {shown(value)}")
    facts.append("hidden" if item.hidden else "visible")
    if target.kind == "measure":
        facts.append("supporting measure" if target.supporting else "business metric")
    evidence = pi._evidence_list(saved) or []
    ids = [e["id"] for e in evidence]
    signed = {**_dbt_signed(project, ids), **_catalog_signed(project, models, run, key, ids)}
    sources = [Source(shown(e["id"]), shown(e["used_for"]), shown(e["excerpt"]), shown(e.get("location") or ""),
                      signed.get(e["id"], "")) for e in evidence]
    text = md._one_line(saved.get("description") or "")
    best_guess, written = saved.get("basis") == "best_guess", saved.get("basis") == md.WRITTEN
    status = pi.statuses(project, models)[key]
    changed = pi.evidence_now(ctx, status.definition)[0] if status.definition and status.status in pi.STANDING else []
    command = f'python scripts\\sign.py sign "{key}" --signer {run.owner or "<your signer ID>"}'
    return ItemReview(
        key, status, facts, shown(item.description) if item.description else None, shown(text),
        "best guess" if best_guess else "written by a person" if written else "cited", not written and saved.get("drafted_text_sha256") != md._sha(text), sources,
        [shown(c) for c in saved.get("conflicts") or []], check,
        command + (" --confirm-best-guess" if best_guess else ""),
        check.cant_sign if run.level == pi.SIGNABLE_LEVEL else f"the model's level is {run.level}; only items of a public "
                                                               "model can be signed for now",
        ("by a person, without AI" if written else f"by {saved.get('drafted_by')} ({saved.get('drafted_model')})") + f" on {str(saved.get('drafted_at'))[:10]}", changed)


def recheck(project: Project, key: str) -> pi.DraftCheck:
    """Run every check again and write the result into the draft file's comment block and check: value. The rest of the
    file, the person's text included, is kept byte for byte."""
    _, run, target = _find(project, key)
    check = pi.check_draft(run.context, target)
    if check.saved is None:
        raise DraftError("; ".join(check.problems))
    raw = check.path.read_bytes().decode("utf-8")
    start = re.search(r"^(?!#)", raw, re.MULTILINE)
    body = raw[start.start():] if start else raw
    body = re.sub(r"^check: [^\r\n]*", f"check: {'pass' if check.ok else 'fail'}", body, count=1, flags=re.MULTILINE)
    problems = check.problems + [f"not checked: {n}" for n in check.not_checked]
    head = md.draft_header(check.saved, problems, check.warnings, target.item.description)
    if not run.context.patterns.found_in(head):
        check.path.write_bytes((head + body).encode("utf-8"))
    return check


class DraftChanged(DraftError):
    """The draft isn't the one the person read any more, so nothing was saved."""


def mark(saved: dict | None) -> str:
    """Everything of a draft that a person reads or signs. The comment block and the saved result aren't in it: they are worked out again each time."""
    return "" if saved is None else sha256_text(json.dumps({k: v for k, v in saved.items() if k != "check"}, sort_keys=True, ensure_ascii=False, default=str))


def _as_read(path, key: str, was: str | None) -> dict:
    """The saved draft. was: the mark of the one the person read."""
    saved = md.load_saved(path) if path.exists() else None
    if was is not None and mark(saved) != was:
        raise DraftChanged("it changed since it was read")
    if saved is None or saved["item"] != key:
        raise DraftError("its draft can't be read")
    return saved


def _own_words(ctx: md.Context, text: str) -> str:
    """What a person typed, on one line. Raises DraftError, never with what they typed."""
    words = md._one_line(text or "")
    if not words:
        raise DraftError("Write a description first")
    if len(words) > MOST_CHARACTERS:
        raise DraftError(f"That is longer than {MOST_CHARACTERS} characters")
    if md.unseen(words):
        raise DraftError("That has a character that can't be seen. Type it again")
    if ctx.patterns.found_in(words):
        raise DraftError("That seems to name a person, or to have an email address or a user folder in it. Say it without")
    return words


def _save(ctx: md.Context, target: md.Target, saved: dict) -> None:
    problems, warnings = md.check_text(ctx, target, saved["description"], [e["excerpt"] for e in pi._evidence_list(saved) or []])
    md.put(md.draft_path(ctx.project, ctx.model.key, target.key), md.draft_header(saved, [p.text for p in problems], [w.text for w in warnings], target.item.description) + md.as_yaml(saved))


def edit(project: Project, key: str, text: str, was: str) -> pi.DraftCheck:
    """Put the person's own words in a draft. Saved also when a check fails, as an edit by hand is: it can't be signed then. What it cites stays."""
    _, run, target = _find(project, key)
    words = _own_words(run.context, text)
    saved = {**_as_read(md.draft_path(project, run.key, key), key, was), "description": words}
    saved.pop(BY_AI, None)                               # these words are theirs now
    if saved.get("basis") == md.WRITTEN:
        saved["drafted_text_sha256"] = md._sha(words)
    _save(run.context, target, saved)
    return recheck(project, key)


BY_AI = md.CHANGED_BY_AI


def write(project: Project, key: str, text: str, was: str, *, source: IdentitySource | None = None, now: dt.datetime | None = None) -> pi.DraftCheck:
    """A description in a person's own words, where there is no draft. was: the mark of the one that was there when they began, which is none. The log says who wrote
    it, so it can't pass for a draft of an AI, nor the other way round. source and now: tests only."""
    _, run, target = _find(project, key)
    ctx, words, path = run.context, _own_words(run.context, text), md.draft_path(project, run.key, key)
    if was or path.exists():
        raise DraftChanged("there is a draft by now")
    who = acting(project, source=source)
    if not who.ok:
        raise DraftError("; ".join(who.problems))
    now = now or dt.datetime.now()
    md.log_line(project, "written", run.key, run.level, now, item=key, written_by=who.signer.id,
                **md._texts(run.level == pi.SIGNABLE_LEVEL, "description", words))
    _save(ctx, target, {"item": key, "item_fingerprint": target.item.fingerprint, "kind": target.kind, "supporting": target.supporting, "model_level": ctx.level.effective,
                        "drafted_at": now.isoformat(timespec="seconds"), "check": "fail", "basis": md.WRITTEN, "description": words, "drafted_text_sha256": md._sha(words), "evidence": [], "conflicts": []})
    return recheck(project, key)


def reword(project: Project, key: str, text: str, was: str, by: dict, *, now: dt.datetime | None = None) -> pi.DraftCheck:
    """Keep another wording that AI gave for a draft. by: the AI, its model, when, and the new words that only the person's request has, or nothing. What the draft cites stays, and so
    does its first text in the log. Nothing of the request is kept."""
    _, run, target = _find(project, key)
    words = _own_words(run.context, text)
    saved = _as_read(md.draft_path(project, run.key, key), key, was)
    if saved.get("basis") == md.WRITTEN:
        raise DraftError("A person wrote this, so AI can't change it")
    if saved.get("drafted_text_sha256") == md._sha(md._one_line(str(saved.get("description") or ""))):       # no person's words were in it, and none are now
        saved["drafted_text_sha256"] = md._sha(words)
    _save(run.context, target, {**saved, "description": words, BY_AI: by})
    md.log_line(project, "reworded", run.key, run.level, now or dt.datetime.now(), item=key, drafted_by=by["by"], model=by["model"],
                **md._texts(run.level == pi.SIGNABLE_LEVEL and _rests_on_public(run.context, md.draft_path(project, run.key, key), key), "description", words))
    return recheck(project, key)


def reject_powerbi_draft(project: Project, key: str, reason: str, *, identity: Identity | None = None,
                         source: IdentitySource | None = None, now: dt.datetime | None = None, was: str | None = None) -> str:
    """Move a draft to rejected/ and log it. Who comes from the identity source, never from typed text (R-021).
    Works for a stale or unreadable draft too. Returns the new path. was: for a screen, the mark
    of the draft the person read. Of somebody who signed in, the log holds the signer ID only. identity, source and now: tests only."""
    reason = md._one_line(reason or "")
    if not reason:
        raise DraftError("Give a reason for rejecting the draft")
    models = pi.load(project)
    run = models.run_for(key)
    if run is None:
        raise DraftError(models.problem or "no configured Power BI model has this item (model_source.folders)")
    path = md.draft_path(project, run.key, key)
    if not path.exists():
        raise DraftError("it has no draft")
    from .service_scan import identity_patterns_for
    patterns = identity_patterns_for(project)
    if patterns.found_in(reason):
        raise DraftError("Not rejected: the reason has a person inside it. The log is kept in git: say why without naming "
                         "anyone")
    who = acting(project, identity=identity, source=source)
    if not who.ok:
        raise DraftError("Not rejected: " + "; ".join(who.problems))
    fields = {"signer": who.signer.id} if who.source_name == WEB_SOURCE else who.entry_fields()
    if was is not None:
        _as_read(path, key, was)
    now = now or dt.datetime.now()
    folder = path.parent / "rejected"
    folder.mkdir(exist_ok=True)
    stamp = now.strftime("%Y%m%dT%H%M%S")
    target, n = folder / f"{path.stem}.{stamp}.yml", 1
    while target.exists():
        n += 1
        target = folder / f"{path.stem}.{stamp}-{n}.yml"
    target.write_bytes(md._header([f"REJECTED by {fields['signer']} on {now.date()}: {reason}"]).encode("utf-8")
                       + path.read_bytes())
    # The log is committed, so for a model that isn't public, or a draft whose evidence isn't known to be public, the reason
    # (which may quote the draft) is only a hash there; the words stay in the rejected file, which is git-ignored.
    public = run.level == pi.SIGNABLE_LEVEL and run.context is not None and _rests_on_public(run.context, path, key)
    path.unlink()
    md.log_line(project, "rejected", run.key, run.level, now,
                item=md.HIDDEN_ITEM if patterns.found_in(key) else key, draft_file=project.rel(path),
                moved_to=project.rel(target), rejected_by=fields.pop("signer"), **fields,
                **md._texts(public, "reason", reason))
    return project.rel(target)


def _rests_on_public(ctx: md.Context, path, key: str) -> bool:
    """Whether every source a draft cites is public, now and when it was drafted. False when that can't be told."""
    saved = md.load_saved(path)
    evidence = pi._evidence_list(saved) if saved else None
    logged = pi._logged(ctx.project, key, saved.get("drafted_at")) if saved else None
    return evidence is not None and logged is not None and not logged.get("evidence_not_public") and all(
        md.source_level(ctx, i) == pi.SIGNABLE_LEVEL for i in [e["id"] for e in evidence] + logged.get("evidence_cited", []))


__all__ = ["DraftError", "ItemReview", "Source", "edit", "ledger", "mark", "recheck", "reject_powerbi_draft", "review", "reword", "write"]
