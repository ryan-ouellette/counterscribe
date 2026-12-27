# Renaming Countersign to Counterscribe

Status: **approved on 2026-12-27 with all five recommendations and two changes:** neither the domain nor the trademark check holds up the push (section 5), and it is built on
Sunday 27 December, before the Snowflake import, not after it (section 6).

**In short:** 461 of the 2,383 uses change, in 117 files: everything a person reads. The rest stay: mostly the code package, setting names and dated plans. The name and motto
live in one new file, `scripts/countersign_core/product.py`. No signature, ledger entry or fingerprint moves. Four lines in two pinned result files hold the old name in their
wording, and those four change too. One commit, before web app commit 2 and before the Snowflake import on Monday 28 December.

## 1. What I checked

| Must not move | Holds the name? | Result |
| --- | --- | --- |
| The 114 ledger entries and the signed snapshots | No | Safe |
| The 46 governed dbt definitions | No | Safe |
| Policy fingerprint `6b3e75fe035a4aeb` | No. The name is only in comments in `ai_policy.yml`, and comments aren't hashed | Safe |
| FEC model fingerprint `8c5f32754403e950` | The `DataFolder` path and the link annotations | Safe while both stay as they are |
| The committed FEC lineage picture | No | Nothing to redraw, so nothing to combine with web app commit 2 |
| The SQL for Monday's Snowflake export, and the hash that ties each file to it | No (checked for both warehouse kinds with a made-up entry) | Files exported before the rename still import |
| Pinned lineage results, `expected_lineage.json` | **Yes, one reason's wording**, line 167 | Question 1 |
| Pinned catalog results, `expected_checks.json` | **Yes, three reasons' wording**, lines 168, 469 and 489 | Question 1 |

## 2. One place for the name

`scripts/countersign_core/product.py`, holding only this:

```python
NAME = "Counterscribe"
MOTTO = "Data worth signing."
```

- **Python** (screens, reports, the lineage page, command output) reads `NAME`. Comments and docstrings are plain text.
- **The web app** gets both through the small generated file that web app commit 2 already plans for colors, with the same test that the two agree.
- **Files that can't read Python** (README, docs, `setup.ps1`, `run_app.ps1`) hold the name as text. A new test checks the README title and motto, and both scripts, against `product.py`.
- **Why not `organization.yml`:** that file holds each organization's own choices, and the product's name isn't one. It would also mean a new required setting in every copy, beside your
  uncommitted lines. The policy fingerprint would be safe either way: it covers only that file's `sensitivity` block.

## 3. Group 1: what changes

| Area | Uses | What |
| --- | --- | --- |
| `scripts/` | 238 | Messages, screen and page titles, report text, comments |
| `docs/` | 134 | Current docs, setup guides and `docs/plans/web_app.md` |
| README, `CLAUDE.md` and other top-level files | 29 | Text and motto |
| `tests/` | 26 | Expected wording, in 17 files |
| `governance/` | 23 | Comments in `ai_policy.yml` and the settings template; the two reports, which are generated again |
| Fixture READMEs, hooks, CI, Streamlit settings, one seed description | 11 | Text and comments |

**The motto** is used as a motto in two places, line 3 of `README.md` and of `CLAUDE.md`. Both change. One ordinary sentence stays: `fec_semantic/seeds/filing_reviews.yml` line 9,
"if it isn't signed, it doesn't count as reviewed".

**`docs/plans/web_app.md`:** the name in the screen sketch and the header, the mark's file name, and a note that the rename comes before commit 2. `CLAUDE.md`'s current work says the same.
The mark is copied into `web/` in commit 2 as `counterscribe-mark.svg`, and the "Countersign" label inside it changes in that copy.

**Text that reaches an AI model:** one line of the metric drafting instructions, and the MCP server's description and messages. The policy fingerprint doesn't cover them. Restart Claude Desktop
afterwards to load the new text; the server's own name stays `countersign`.

**Three spots where a plain search and replace would break something:**

1. `lineage_rules.py` sorts reasons by finding the words "a kind Countersign" in them. The message and the search must change together.
2. `warehouse.py` saves "object of a kind Countersign doesn't know" inside a warehouse read, then counts objects by that exact text. Reads saved earlier, Monday's included, must still count
   properly, so both wordings are accepted, with a test.
3. Other saved scans and reads keep the old name in their messages until the next read. Nothing is rewritten.

## 4. Group 2: what stays

The letters are used in the inventory (section 8).

| | Uses | What | Why, and my advice |
| --- | --- | --- | --- |
| **P** | 1,224 | The code package `countersign_core` | An internal name nobody using the product sees, in nearly every script and test. Question 2 |
| **E** | 196 | Variables that start with `COUNTERSIGN_` | Your `.env`, shell and CI use them. Keep |
| **H** | 169 | Dated plans | They describe what was true then. Keep |
| **O** | 153 | Names outside the repo: the scanner app and its group, the OpenMetadata bots, roles and policies, the Snowflake and SQL Server objects and scripts, the names sent with web requests, and made-up copies of these | Keep until you rename the real ones |
| **M** | 60 | `Countersign_MetricLink` | Already written into the FEC model and read back. Changing it would orphan signed links. Keep for good |
| **I** | 54 | Internal labels: the MCP server name, the `countersign` source in the AI log, the `filled_by: countersign` setting, temporary file names, function names | Your tools, logs or settings match on them. Keep |
| **X** | 30 | Notes inside made-up JSON answers | Nobody sees them, and tests compare these files. Keep |
| **F** | 14 | The folder `C:\Development\Countersign` | Also inside the FEC model's fingerprint and Claude Desktop's settings. Keep |
| **S** | 14 | `governance/organization.yml`, comments only | Your uncommitted lines are in this file. Question 3 |
| **Q** | 4 | Wording in the two pinned result files | Question 1 |
| **R** | 2 | "for Countersign on 2026-11-24" in `reference/` | Dated, and these documents are cited as evidence. Keep |

`docs/plans/service_scan.md` is a dated plan, so I don't touch it at all, and your uncommitted lines there are safe.

## 5. Group 3: yours

- **The GitHub repo.** Two lines use its address: `README.md` lines 71 and 72 (`git clone` and `cd`). There are no badges and no other links. No code, test or CI step depends on it.
- **Order:** rename the repo first, then I change those two lines in a small docs commit. Changed earlier, the clone command would fail. GitHub forwards the old address, as long as no new
  repo takes the old name.
- Afterwards, point your local copy at the new address (your command to run): `git remote set-url origin <new address>`.
- **The domain and the trademark check.** The owner searched the USPTO trademark database and found nothing (2026-12-27), and the domain can wait. Neither holds up the push.

## 6. The build

**One commit,** "Rename the product to Counterscribe":

1. Add `product.py` and its test.
2. Change the wording in scripts, and the tests that expect it, area by area, running only those tests and checks.
3. Change the docs, README, `CLAUDE.md` and the web app plan.
4. Add a test that finds any new use of the old name outside the kept list in section 4. It reads tracked files only.
5. Compare before and after: the ledger, both fingerprints, the FEC picture, and every pinned status and count.
6. One full pipeline run. It is needed because hooks, CI and `ai_policy.yml` comments change. Its report updates go in the same commit.

**Tests affected:** 17 files under `tests/` (in section 8, with a number under "Change"), plus the two new tests. **Safety checks affected:** the count stays 223. Four have the name in their title and get
the new one: unknown scan parts, a model level below the suggestion, words against a formula, and a status the catalog gave by itself. A few expected messages change with them. None is loosened.

**When:** Sunday 27 December. If it isn't committed by that evening, it waits until after Monday's import, and nothing runs in full on Monday without asking. The full run needs your
local Snowflake lines set aside for a while; they go back exactly, proven by the file's hash. Before it, made-up warehouse files exported by the code from before the rename are imported with
the new code and must give the same counts. Your uncommitted lines are never staged. I sign nothing, and I push only when you ask.

## 7. Questions (all answered as recommended, 2026-12-27)

| | Question | Recommendation |
| --- | --- | --- |
| 1 | May the name change in four lines of the two pinned result files? | **Yes.** Otherwise the lineage page and catalog checks keep showing the old name. A comparison proves that the name is the only difference: every status, count and row stays |
| 2 | Rename the code package `countersign_core` too? | **Not now.** It is over half of all uses, for no visible gain, and would hide the real changes. If you want it, do it as its own commit when no other work is open |
| 3 | Change the comments in `governance/organization.yml`? | **Later,** once your Snowflake lines are gone. The template changes now |
| 4 | Change the description of the seed `committee_interest_groups`? It says the product "takes no position" on causes | **Yes.** Descriptions aren't part of a seed's signed content, so no signature is voided. The file's new date does mean dbt must build again before the next signing, and the full run does that |
| 5 | Rename the outside names (group O)? | **Not in this commit.** Rename each when you next replace its token or trial. The OpenMetadata bots and the scanner app work under any name |

## 8. Inventory

As it was before the build. Every tracked file with "Countersign" in any letter case, from `git grep`: 268 files, 2,383 uses on 2,263 lines. The folder name `scripts/countersign_core/`, which holds 96 files, is not in those counts. `Requirements/` is
git-ignored, so it isn't counted. "Change" is group 1. "Stay" uses the letters in section 4, and **G** is the repo address in section 5.

| File | Uses | Change | Stay |
| --- | --- | --- | --- |
| `.env.example` | 1 |  | E 1 |
| `.githooks/pre-commit` | 4 | 1 | I 3 |
| `.githooks/pre-push` | 1 | 1 |  |
| `.github/workflows/checks.yml` | 2 | 1 | E 1 |
| `.gitignore` | 1 | 1 |  |
| `.streamlit/config.toml` | 1 | 1 |  |
| `CLAUDE.md` | 94 | 16 | E 3, F 1, M 3, P 71 |
| `README.md` | 11 | 8 | E 1, G 2 |
| `docs/catalog_checks.md` | 17 | 16 | M 1 |
| `docs/catalog_writes.md` | 11 | 11 |  |
| `docs/changed_only_scans.md` | 13 | 13 |  |
| `docs/ci.md` | 10 |  | E 6, I 2, P 2 |
| `docs/lineage.md` | 8 | 8 |  |
| `docs/lineage_decisions.md` | 3 | 3 |  |
| `docs/lineage_warehouse.md` | 18 | 11 | O 6, P 1 |
| `docs/metric_links.md` | 8 | 7 | M 1 |
| `docs/model_checks.md` | 5 | 5 |  |
| `docs/model_drafting.md` | 8 | 6 | M 1, P 1 |
| `docs/plans/allowed_providers.md` | 24 |  | E 18, H 4, P 2 |
| `docs/plans/bulk_signoff.md` | 1 |  | H 1 |
| `docs/plans/catalog.md` | 30 |  | H 18, M 6, P 6 |
| `docs/plans/catalog_links.md` | 10 |  | H 4, M 4, P 2 |
| `docs/plans/catalog_openmetadata.md` | 30 |  | E 4, H 11, O 12, P 3 |
| `docs/plans/catalog_writes.md` | 47 |  | E 1, H 39, O 7 |
| `docs/plans/connectors.md` | 7 |  | H 2, M 1, P 4 |
| `docs/plans/enterprise.md` | 27 |  | E 8, H 4, P 15 |
| `docs/plans/first_live_scan.md` | 2 |  | E 1, P 1 |
| `docs/plans/ledger_store.md` | 14 |  | E 1, F 1, P 12 |
| `docs/plans/lineage.md` | 8 |  | E 1, H 3, M 1, O 1, P 2 |
| `docs/plans/lineage_decisions.md` | 7 |  | H 5, P 2 |
| `docs/plans/lineage_warehouse.md` | 34 |  | H 12, O 17, P 5 |
| `docs/plans/lineage_warehouse_files.md` | 7 |  | H 7 |
| `docs/plans/model_drafting.md` | 19 |  | E 2, H 10, P 7 |
| `docs/plans/model_pbip.md` | 8 |  | E 1, F 3, P 4 |
| `docs/plans/model_signing.md` | 6 |  | H 1, P 5 |
| `docs/plans/model_writeback.md` | 3 |  | H 1, P 2 |
| `docs/plans/review_app.md` | 27 |  | E 1, H 14, P 12 |
| `docs/plans/sensitivity_settings.md` | 18 |  | E 1, H 5, P 12 |
| `docs/plans/service_rules_rls.md` | 12 |  | E 1, H 6, P 5 |
| `docs/plans/service_rules_second_set.md` | 10 |  | E 1, H 7, P 2 |
| `docs/plans/service_scan.md` | 10 |  | E 1, H 5, O 1, P 3 |
| `docs/plans/service_scan_changed.md` | 6 |  | E 2, H 2, P 2 |
| `docs/plans/service_scan_client.md` | 10 |  | E 5, H 1, O 2, P 2 |
| `docs/plans/service_scan_fixture.md` | 2 |  | E 1, H 1 |
| `docs/plans/service_scan_identities.md` | 8 |  | E 2, H 1, P 5 |
| `docs/plans/service_tenant_calls.md` | 14 |  | E 2, H 5, P 7 |
| `docs/plans/web_app.md` | 4 | 3 | P 1 |
| `docs/service_rules.md` | 12 | 12 |  |
| `docs/setup/openmetadata-local.md` | 38 | 20 | F 3, O 15 |
| `docs/setup/powerbi-desktop-fec.md` | 5 | 2 | F 3 |
| `docs/setup/powerbi-trial-tenant.md` | 19 | 10 | E 3, O 6 |
| `docs/setup/snowflake-trial.md` | 7 | 7 |  |
| `docs/setup/snowflake_trial_setup.sql` | 1 |  | O 1 |
| `fec_semantic/seeds/committee_interest_groups.yml` | 1 | 1 |  |
| `fixtures/catalog/contoso/README.md` | 4 | 3 | P 1 |
| `fixtures/catalog/contoso/collibra/assets.json` | 2 |  | P 1, X 1 |
| `fixtures/catalog/contoso/collibra/attributes.json` | 2 |  | P 1, X 1 |
| `fixtures/catalog/contoso/collibra/relations.json` | 2 |  | P 1, X 1 |
| `fixtures/catalog/contoso/collibra/responsibilities.json` | 2 |  | P 1, X 1 |
| `fixtures/catalog/contoso/expected_checks.json` | 3 |  | Q 3 |
| `fixtures/catalog/contoso/openmetadata/api/responses.json` | 35 |  | O 25, X 10 |
| `fixtures/catalog/contoso/openmetadata/datamodels.json` | 3 |  | P 1, X 2 |
| `fixtures/catalog/contoso/openmetadata/glossaryTerms.json` | 2 |  | P 1, X 1 |
| `fixtures/catalog/contoso/openmetadata/metrics.json` | 2 |  | P 1, X 1 |
| `fixtures/catalog/contoso/previous/openmetadata/datamodels.json` | 3 |  | P 1, X 2 |
| `fixtures/catalog/contoso/previous/openmetadata/glossaryTerms.json` | 2 |  | P 1, X 1 |
| `fixtures/catalog/field_names.json` | 4 |  | P 1, X 3 |
| `fixtures/lineage/contoso/expected_lineage.json` | 1 |  | Q 1 |
| `fixtures/lineage/second_org/governance/organization.yml` | 1 |  | I 1 |
| `fixtures/powerbi_model/contoso/Contoso Sales.SemanticModel/definition/tables/Sales.tmdl` | 3 |  | M 3 |
| `fixtures/powerbi_model/contoso/README.md` | 2 | 1 | M 1 |
| `fixtures/powerbi_service/contoso/README.md` | 1 | 1 |  |
| `fixtures/powerbi_service/contoso/tenant/app_users.json` | 1 |  | P 1 |
| `fixtures/powerbi_service/contoso/tenant/apps.json` | 1 |  | P 1 |
| `fixtures/powerbi_service/contoso/tenant/capacities.json` | 1 |  | P 1 |
| `fixtures/powerbi_service/contoso/tenant/connections.json` | 1 |  | P 1 |
| `fixtures/powerbi_service/contoso/tenant/gateways.json` | 1 |  | P 1 |
| `fixtures/powerbi_service/contoso/tenant/pipelines.json` | 1 |  | P 1 |
| `fixtures/powerbi_service/contoso/tenant/tenantsettings.json` | 1 |  | P 1 |
| `fixtures/powerbi_service/contoso/tenant_settings.json` | 2 |  | X 2 |
| `fixtures/warehouse/contoso/README.md` | 2 | 1 | P 1 |
| `fixtures/warehouse/contoso/finance/answers.json` | 1 |  | X 1 |
| `fixtures/warehouse/contoso/orders/answers.json` | 1 |  | X 1 |
| `fixtures/warehouse/contoso/sales/answers.json` | 1 |  | X 1 |
| `fixtures/warehouse/contoso/stores/answers.json` | 2 |  | O 1, X 1 |
| `governance/ai_exposure_report.md` | 5 | 4 | I 1 |
| `governance/ai_policy.yml` | 5 | 4 | P 1 |
| `governance/ai_safety_report.json` | 19 | 4 | E 6, M 2, P 7 |
| `governance/organization.yml` | 15 |  | P 1, S 14 |
| `governance/templates/organization.yml` | 13 | 11 | I 2 |
| `powerbi/FEC.SemanticModel/definition/expressions.tmdl` | 1 |  | F 1 |
| `powerbi/FEC.SemanticModel/definition/tables/Independent Expenditures.tmdl` | 6 |  | M 6 |
| `reference/fec_committee_types.md` | 1 |  | R 1 |
| `reference/fec_independent_expenditures.md` | 1 |  | R 1 |
| `requirements.txt` | 2 | 1 | P 1 |
| `run_app.ps1` | 2 | 2 |  |
| `run_pipeline.ps1` | 5 |  | E 5 |
| `scripts/ai_exposure_report.py` | 16 | 7 | P 9 |
| `scripts/ai_gateway.py` | 19 | 7 | E 5, P 7 |
| `scripts/apply_catalog.py` | 11 | 4 | P 7 |
| `scripts/apply_model.py` | 6 |  | M 1, P 5 |
| `scripts/check_ai_safety.py` | 554 | 6 | E 35, I 16, M 5, O 15, P 477 |
| `scripts/check_commit_identity.py` | 2 |  | P 2 |
| `scripts/check_governance.py` | 7 |  | P 7 |
| `scripts/check_settings.py` | 3 | 1 | P 2 |
| `scripts/countersign_core/__init__.py` | 1 | 1 |  |
| `scripts/countersign_core/ai_policy.py` | 1 |  | P 1 |
| `scripts/countersign_core/app_settings.py` | 2 |  | P 2 |
| `scripts/countersign_core/capture_rules.py` | 4 | 4 |  |
| `scripts/countersign_core/catalog.py` | 8 | 6 | I 2 |
| `scripts/countersign_core/catalog_collibra_write.py` | 3 | 3 |  |
| `scripts/countersign_core/catalog_default.py` | 9 | 9 |  |
| `scripts/countersign_core/catalog_drafting.py` | 2 |  | I 2 |
| `scripts/countersign_core/catalog_entries.py` | 7 | 6 | I 1 |
| `scripts/countersign_core/catalog_entry.py` | 1 | 1 |  |
| `scripts/countersign_core/catalog_evidence.py` | 1 |  | M 1 |
| `scripts/countersign_core/catalog_openmetadata.py` | 5 | 5 |  |
| `scripts/countersign_core/catalog_openmetadata_write.py` | 3 | 3 |  |
| `scripts/countersign_core/catalog_rules.py` | 6 | 4 | M 2 |
| `scripts/countersign_core/catalog_shells.py` | 2 | 2 |  |
| `scripts/countersign_core/catalog_write_log.py` | 1 | 1 |  |
| `scripts/countersign_core/catalog_writes.py` | 4 | 4 |  |
| `scripts/countersign_core/dbt_state.py` | 1 |  | I 1 |
| `scripts/countersign_core/drafts.py` | 2 | 2 |  |
| `scripts/countersign_core/governance.py` | 1 |  | P 1 |
| `scripts/countersign_core/identity.py` | 1 | 1 |  |
| `scripts/countersign_core/lineage_draw.py` | 3 | 3 |  |
| `scripts/countersign_core/lineage_graph.py` | 2 | 2 |  |
| `scripts/countersign_core/lineage_outside.py` | 1 | 1 |  |
| `scripts/countersign_core/lineage_readers.py` | 2 | 2 |  |
| `scripts/countersign_core/lineage_rules.py` | 3 | 3 |  |
| `scripts/countersign_core/lineage_signing.py` | 1 | 1 |  |
| `scripts/countersign_core/lineage_view.py` | 1 | 1 |  |
| `scripts/countersign_core/m_source.py` | 9 | 9 |  |
| `scripts/countersign_core/metric_ending.py` | 5 | 5 |  |
| `scripts/countersign_core/metric_link.py` | 2 | 1 | M 1 |
| `scripts/countersign_core/model_drafting.py` | 2 |  | I 2 |
| `scripts/countersign_core/model_files.py` | 3 | 3 |  |
| `scripts/countersign_core/model_levels.py` | 8 | 7 | P 1 |
| `scripts/countersign_core/model_rules.py` | 1 | 1 |  |
| `scripts/countersign_core/model_writeback.py` | 4 | 1 | I 1, M 2 |
| `scripts/countersign_core/pbi_items.py` | 1 | 1 |  |
| `scripts/countersign_core/pbi_links.py` | 3 | 1 | M 2 |
| `scripts/countersign_core/pbi_review.py` | 2 | 2 |  |
| `scripts/countersign_core/pbip_model.py` | 4 | 1 | M 3 |
| `scripts/countersign_core/practice.py` | 1 | 1 |  |
| `scripts/countersign_core/project.py` | 3 | 1 | E 2 |
| `scripts/countersign_core/rubric.py` | 2 | 1 | P 1 |
| `scripts/countersign_core/rules.py` | 1 | 1 |  |
| `scripts/countersign_core/runtime.py` | 4 | 1 | E 3 |
| `scripts/countersign_core/scan_changed.py` | 2 | 2 |  |
| `scripts/countersign_core/scan_store.py` | 4 | 1 | P 3 |
| `scripts/countersign_core/service_rules.py` | 7 | 7 |  |
| `scripts/countersign_core/service_scan.py` | 3 | 2 | P 1 |
| `scripts/countersign_core/settings.py` | 21 | 15 | I 1, O 2, P 3 |
| `scripts/countersign_core/signing.py` | 1 |  | P 1 |
| `scripts/countersign_core/status.py` | 3 | 3 |  |
| `scripts/countersign_core/tenant_rules.py` | 7 | 7 |  |
| `scripts/countersign_core/warehouse.py` | 6 | 6 |  |
| `scripts/countersign_core/warehouse_answers.py` | 4 | 4 |  |
| `scripts/countersign_core/warehouse_files.py` | 4 | 4 |  |
| `scripts/countersign_core/warehouse_snowflake.py` | 5 | 5 |  |
| `scripts/countersign_core/warehouse_sql.py` | 33 | 6 | O 27 |
| `scripts/countersign_core/warehouse_sqlserver.py` | 1 | 1 |  |
| `scripts/countersign_core/warehouse_store.py` | 1 | 1 |  |
| `scripts/draft_catalog.py` | 10 |  | E 3, P 7 |
| `scripts/draft_metric.py` | 22 | 6 | E 9, I 2, P 5 |
| `scripts/draft_model.py` | 10 |  | E 4, P 6 |
| `scripts/load_fec.py` | 1 |  | O 1 |
| `scripts/mcp_server.py` | 19 | 11 | F 2, I 5, P 1 |
| `scripts/openmetadata_api.py` | 13 | 6 | O 1, P 6 |
| `scripts/openmetadata_write_api.py` | 14 | 9 | O 1, P 4 |
| `scripts/powerbi_admin_api.py` | 10 | 6 | O 1, P 3 |
| `scripts/practice_copy.py` | 2 |  | P 2 |
| `scripts/review_app/app.py` | 3 | 2 | P 1 |
| `scripts/review_app/status.py` | 5 | 2 | P 3 |
| `scripts/review_catalog.py` | 4 |  | P 4 |
| `scripts/review_model.py` | 4 |  | P 4 |
| `scripts/scan_catalog.py` | 8 |  | P 8 |
| `scripts/scan_lineage.py` | 8 |  | P 8 |
| `scripts/scan_model.py` | 12 | 1 | P 11 |
| `scripts/scan_service.py` | 18 |  | P 18 |
| `scripts/scan_warehouse.py` | 9 | 4 | P 5 |
| `scripts/sign.py` | 10 |  | I 1, P 9 |
| `setup.ps1` | 1 | 1 |  |
| `tests/fake_decisions.py` | 3 |  | P 3 |
| `tests/fake_drafter.py` | 2 |  | P 2 |
| `tests/fake_lineage.py` | 3 |  | P 3 |
| `tests/fake_openmetadata.py` | 5 |  | E 1, O 4 |
| `tests/fake_powerbi.py` | 1 |  | P 1 |
| `tests/fake_warehouse.py` | 2 |  | P 2 |
| `tests/support.py` | 13 |  | E 2, I 1, O 1, P 9 |
| `tests/test_activity_capture.py` | 6 |  | E 1, P 5 |
| `tests/test_bulk_signoff.py` | 4 |  | P 4 |
| `tests/test_capture_rules.py` | 12 |  | E 1, P 11 |
| `tests/test_catalog.py` | 6 |  | I 1, P 5 |
| `tests/test_catalog_approvals.py` | 3 |  | P 3 |
| `tests/test_catalog_drafting.py` | 3 |  | P 3 |
| `tests/test_catalog_entries.py` | 8 |  | P 8 |
| `tests/test_catalog_evidence.py` | 2 |  | P 2 |
| `tests/test_catalog_rules.py` | 15 | 2 | I 1, M 5, P 7 |
| `tests/test_catalog_shells.py` | 6 | 2 | P 4 |
| `tests/test_catalog_store.py` | 6 |  | P 6 |
| `tests/test_catalog_writes.py` | 7 | 1 | O 2, P 4 |
| `tests/test_collibra_payloads.py` | 2 |  | P 2 |
| `tests/test_commit_identity.py` | 6 |  | E 1, P 5 |
| `tests/test_drafts.py` | 3 |  | P 3 |
| `tests/test_effective_policy.py` | 7 | 1 | P 6 |
| `tests/test_export_marts.py` | 1 |  | P 1 |
| `tests/test_fec_model.py` | 3 |  | P 3 |
| `tests/test_fingerprints.py` | 3 |  | P 3 |
| `tests/test_formula_fit.py` | 2 |  | P 2 |
| `tests/test_gateway_offline.py` | 9 |  | E 7, I 1, P 1 |
| `tests/test_governance.py` | 4 |  | P 4 |
| `tests/test_identity.py` | 10 |  | E 3, P 7 |
| `tests/test_inbox_review.py` | 5 |  | P 5 |
| `tests/test_ledger.py` | 3 |  | P 3 |
| `tests/test_ledger_sections.py` | 3 |  | P 3 |
| `tests/test_ledger_store.py` | 10 |  | P 10 |
| `tests/test_lineage.py` | 3 |  | E 1, P 2 |
| `tests/test_lineage_decided.py` | 4 |  | E 1, P 3 |
| `tests/test_lineage_decisions.py` | 5 |  | P 5 |
| `tests/test_lineage_downstream.py` | 5 |  | E 2, M 1, P 2 |
| `tests/test_lineage_outside.py` | 2 |  | E 1, P 1 |
| `tests/test_lineage_snowflake.py` | 6 | 1 | E 1, O 1, P 3 |
| `tests/test_lineage_view.py` | 3 |  | P 3 |
| `tests/test_lineage_warehouse.py` | 5 |  | E 1, O 1, P 3 |
| `tests/test_lineage_warehouse_files.py` | 6 | 2 | E 1, P 3 |
| `tests/test_m_source.py` | 1 |  | P 1 |
| `tests/test_metric_ending.py` | 15 | 2 | M 5, P 8 |
| `tests/test_metric_links.py` | 10 |  | M 2, P 8 |
| `tests/test_model_drafting.py` | 8 |  | E 2, I 1, P 5 |
| `tests/test_model_files.py` | 4 | 1 | P 3 |
| `tests/test_model_levels.py` | 8 | 3 | P 5 |
| `tests/test_model_pieces.py` | 7 | 1 | P 6 |
| `tests/test_model_rules.py` | 4 |  | P 4 |
| `tests/test_model_signing.py` | 11 | 1 | P 10 |
| `tests/test_model_writeback.py` | 7 |  | I 1, P 6 |
| `tests/test_openmetadata.py` | 15 | 1 | E 2, O 2, P 10 |
| `tests/test_openmetadata_write.py` | 8 | 2 | E 2, I 1, P 3 |
| `tests/test_pbip_model.py` | 5 | 1 | P 4 |
| `tests/test_powerbi_admin_api.py` | 6 |  | E 3, P 3 |
| `tests/test_practice.py` | 8 |  | E 2, P 6 |
| `tests/test_providers.py` | 12 | 1 | E 6, I 2, P 3 |
| `tests/test_quiet_reports.py` | 4 |  | P 4 |
| `tests/test_repo_addresses.py` | 2 |  | P 2 |
| `tests/test_review_app.py` | 9 | 2 | I 1, P 6 |
| `tests/test_roles.py` | 3 |  | P 3 |
| `tests/test_rubric_power_bi.py` | 6 |  | P 6 |
| `tests/test_rules.py` | 8 |  | P 8 |
| `tests/test_scan_changed.py` | 7 |  | E 1, P 6 |
| `tests/test_scan_model.py` | 4 |  | P 4 |
| `tests/test_scan_shape.py` | 5 |  | E 2, P 3 |
| `tests/test_scan_since.py` | 3 |  | E 1, P 2 |
| `tests/test_scan_store.py` | 3 |  | P 3 |
| `tests/test_seeds.py` | 6 |  | P 6 |
| `tests/test_service_rules.py` | 13 | 2 | E 1, P 10 |
| `tests/test_service_scan.py` | 7 |  | E 1, P 6 |
| `tests/test_settings.py` | 5 |  | E 1, P 4 |
| `tests/test_sign_from_model.py` | 3 |  | P 3 |
| `tests/test_signing.py` | 3 |  | P 3 |
| `tests/test_snapshots.py` | 4 |  | P 4 |
| `tests/test_source_key.py` | 2 |  | P 2 |
| `tests/test_stand_in_results.py` | 11 |  | E 4, I 1, P 6 |
| `tests/test_streamlit_settings.py` | 5 |  | P 5 |
| `tests/test_tenant_capture.py` | 9 |  | E 2, P 7 |
| `tests/test_tenant_rules.py` | 9 |  | E 1, P 8 |
| `tests/test_tmdl.py` | 1 |  | P 1 |
