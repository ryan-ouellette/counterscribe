"""The product's name and motto: the one place that screens, reports, command output and the web app read them from.

Not a setting: an organization doesn't choose them, so they aren't in organization.yml, and they are in no fingerprint. Files that can't
read Python (README, docs, setup.ps1, run_app.ps1) hold them as text, and tests/test_product.py checks that they agree.
"""

from __future__ import annotations

NAME = "Counterscribe"
MOTTO = "Data worth signing."
