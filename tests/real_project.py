"""A temporary project that nothing here takes for a practice copy, with people who sign in at a service elsewhere: what the real project will be.

The project, the people and the service are made up (fake_oidc.py). Its address ends in .example and never leads anywhere: everything sent there is answered by this process."""

from __future__ import annotations

import contextlib
from unittest import mock

from tests.fake_ai import with_drafts
from tests.fake_oidc import EVERYBODY, LINKS, ROLES, SECRET, FakeOidc, oidc_client
from tests.support import ROOT
from tests.web_server import serving

import set_up  # noqa: E402  (scripts/web_app)
from sign_in import SignIn  # noqa: E402

from countersign_core import practice, settings, settings_edit
from countersign_core.project import Project

ELSEWHERE = "https://login.contoso.example/made-up"


@contextlib.contextmanager
def real_project(link: bool = True):
    """(the project, the sign-in service). link: whether the people have their signer IDs already."""
    with FakeOidc(outside=ELSEWHERE) as there, with_drafts(Project(ROOT)) as copy:
        practice.people_sign_in(copy, there.issuer, there.client, ROLES, LINKS if link else {})
        settings_edit.set_value(copy.project.settings, "access.models", EVERYBODY)
        with mock.patch.object(practice, "_MADE", set()), there.reached_from_here():
            (copy.project.root / "governance/signoffs.jsonl").touch()
            yield copy.project, there


def people(project: Project, home: str, **more) -> SignIn:
    return SignIn(project, oidc_client.Client(set_up.provider(project, SECRET, away=True)), settings.load_settings(project).get("sign_in"), home, **more)


def served(project: Project, **more):
    return serving(project, sign_in=lambda home: people(project, home), **more)
