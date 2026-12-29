# R-099: owners act on a lineage gap

**Status: approved on 2026-12-26 with four changes** (the withdraw form, a made-up signer in the practice copy, a yearly reminder for links and
explanations, and which clock ends an exception), all worked in below. Three commits. **Commits 1 and 2 are built**; section 18 says what differs from the plan.
Commit 2 no longer waits for the 28 December import: the owner lifted that wait on 2026-12-26, with the safeguards in section 11.

Today a table that fails lineage shows three to-do cards made of words. This plan turns them into three signed decisions:

1. **Add the missing link:** "this table is filled from that one".
2. **Explain how it's loaded:** "loaded by the finance team's monthly upload".
3. **Accept as an exception:** "we know, and it's fine until this date, because ...".

A decision changes what lineage says about the table, and always shows as a person's decision. It never makes a table Traced.

**Who does what.** Only the owner signs, revokes or writes to the real ledger, dry runs included. Claude builds and tests in temporary projects
with a temporary ledger.

**What I checked for the plan.** I read the code, plans, requirements, mockups and made-up data. I ran no tests, pipeline, scan or `sign.py` command, so
the "last recorded" counts are the ones written down before.

> **Commit 3 is replaced by the web app** (`docs/plans/web_app.md`, approved 2026-12-26). Where this plan says "review app" or Streamlit, read "web app". The
> sketches in section 7 still hold. Signing on a screen works in a practice copy only, until real sign-in exists.

## 0. What I found

**What the review app can do today.**

| | Today |
| --- | --- |
| Screens | One: Status. Inbox and Review are planned (`review_app.md`), not built |
| Controls | One: Refresh |
| Signing from a screen | Not possible. All signing goes through `sign.py`. A safety check keeps the Status screen read only |
| What is ready underneath | `signing.sign_reviewed`, written for a future Sign button: it takes the signer from the identity source, needs a confirmation, and refuses if an item changed since it was shown. No screen calls it, and it doesn't handle links, catalog entries or lineage |
| Lineage on the Status screen | Counts, warehouse lines, and the path of the view file |
| The lineage view | A separate file, `scans/lineage/view.html`, with Coverage, Map and Table screens. It is a picture of one moment. It can't sign or call back, and its content policy blocks every request |

So the three actions need a real screen in the review app. The HTML view can only show the result.

**Five facts that shape the design.**

- **The real project has nothing to decide.** The FEC model is the only public one, and all its tables are Traced. Every gap is in made-up Contoso data.
- **Signed text goes into git.** The ledger and the signed snapshots are committed, so today only a public model's items can be signed. A decision names tables
  and holds a person's words, so the same rule has to apply.
- **Lineage owners are teams** ("Stores team"), while signers are people. Nothing says which signer speaks for which team.
- **There is one signer.** A second approver can't be shown, and separation of duties isn't built.
- **The ledger already reserves a `waivers` section** for R-086 (an exception with a reason, an approver and an expiry). An accepted lineage gap is the first
  one.

## 1. Expected numbers

| | Last recorded | After commit 1 | After commit 2 | After commit 3 |
| --- | --- | --- | --- | --- |
| Safety checks | 213 | **218** | **222** | 225 |
| of which `lineage` | 29 | 34 | 38 | 41 |
| Tests ("Ran N tests") | 2,260 just before this step | **2,322** (62 more) | **2,375** (53 more) | about 50 more |

The owner's four changes moved no safety check count: Withdraw and the made-up signer go into checks that were already planned. They add tests.

**These must not move:** the policy fingerprint `6b3e75fe035a4aeb`, the FEC model's `8c5f32754403e950`,
the 114 ledger entries, the committed FEC picture, and today's pinned lineage rows (29 model-file tables: 17 passed, 7 failed, 5 not checked; scanned
models: 5, 3 and 1).

## 2. The three decisions

### 2.1 What each one is about

A link or an explanation is about **the place where the chain stops**. An exception is about **one Power BI table**.

This matters because one gap can break several tables. Nothing says what fills `dbo.Customer`, and that breaks both Contoso Sales / Customers and
Contoso Supply / Sales Customers. One link repairs both. An exception for one must not excuse the other.

| | Add the missing link | Explain how it's loaded | Accept as an exception |
| --- | --- | --- | --- |
| About | A warehouse table | A warehouse table, shared file, web address, share, or table in a warehouse with no reader | One Power BI table that failed |
| The person gives | One to ten tables it is filled from, picked from a list, and a note | How it is loaded, what kind of source it is, and the owning team | A reason and an end date |
| Effect | The walk goes on from the tables picked | The branch ends at a declared source | None on the status |
| Best result | Declared source | Declared source | Still failed, "accepted until 26 March 2027" |
| Can be used on a personal location | Never | Never | Yes |

**The rule for explanations:** an owner can explain only what `lineage.declared_sources` could declare. A query Countersign couldn't read
isn't on that list: the fix is the query, not a statement about it.

**One answer per gap.** A link and an explanation share one item ID, so signing the second replaces the first. Both stay in the ledger.

### 2.2 Rules that never bend

- A link or explanation never gives Traced. Even if everything behind a link is recorded, the table is **Declared source**, because one step rests on
  a person's word. It is marked "declared by an owner".
- If a linked table has its own gap, the chain stops there and the table still fails.
- A recorded builder always beats a decision (section 4).
- A personal location can't be linked or explained, whether from the screen, the command or a hand-edited file. The form says: "This is a personal location. Move the
  file to a shared place, or accept it as an exception."
- An exception never adds to "passed". It ends by itself after its last day, and the table is then an ordinary failure.
- **Which clock.** The last day is a whole day by the date of the computer Countersign runs on: the same clock as the signing date (`signed_on`). An
  exception until 26 March counts through 23:59 that day and has ended at midnight. The form says so beside the date.
- Nothing about a decision goes to AI.

### 2.3 The text a person types

The note, explanation and reason are each 10 to 300 characters on one line. They are refused if they hold an email address, a match for an identity pattern, or
a listed signer's name or ID. The message never repeats the text.

**This check can't spot every name.** "Jane does it by hand" would pass. The form says "Name a team, never a person", and the confirm step shows the text
again.

## 3. The ledger

**This needs your explicit yes (question 1).** The schema stays 3 and all 114 entries stay valid as they are.

| | Section | Kind | Item |
| --- | --- | --- | --- |
| Link | `metadata` | `lineage_link` | `lineagegap:<the gap's key>` |
| Explanation | `metadata` | `lineage_load` | `lineagegap:<the gap's key>` |
| Exception | `waivers` | `lineage_exception` | `lineageexception:<the table's key>` |

What changes in the format:

- `waivers` becomes writable, with `sign` and `revoke`, for kind `lineage_exception` only. `service_governance` stays closed.
- Two new fields, allowed only on a waiver: `rule` (always `model.table.lineage` for now) and `expires_on`. The existing `reason` field is required.
- The ledger refuses a waiver that has no reason or end date, or that ends more than 365 days after signing, whatever the settings say.
- `verify` checks that the reason, rule and date in the entry match the signed snapshot.

A made-up exception entry:

```json
{"schema": 3, "section": "waivers", "kind": "lineage_exception",
 "item": "lineageexception:pbi:contoso-supply:table:Supplier Scorecard",
 "action": "sign", "method": "sign", "fingerprint": "sha256:5e1f...",
 "rule": "model.table.lineage", "expires_on": "2027-03-26",
 "reason": "The supplier's score site keeps no load history. We replace it in the spring.",
 "signer": "contoso-owner", "signer_role": "Business Owner",
 "git_name": "Contoso Owner", "git_email": "(the signer's listed address)",
 "signed_on": "2026-12-26", "signed_at": "2026-12-26T15:04:05Z",
 "rubric_version": 1, "rubric_hash": "sha256:...", "prev": "sha256:..."}
```

**Snapshots** go in `governance/signed/`, as for every other item. For links and explanations, the note is only in the snapshot.

**Withdraw** works as revoke does today: `sign.py revoke ITEM --reason "..."`. Two kinds of people may withdraw a decision: the person who signed it, and
anyone who may currently decide for that team (section 5). So a decision isn't stuck when its signer leaves. The reason follows section 2.3.

**No bulk sign-off.** Each decision needs its own words, so `--batch` leaves these kinds out and says so.

**Older code will call a new entry invalid.** Every copy of the repo, CI included, needs commit 1 before the first real decision is signed.

## 4. What a decision is tied to, and when it needs review

The fingerprint covers what the person said and what they were looking at.

| | What was said | What was seen |
| --- | --- | --- |
| Link | The tables picked, the note | The gap's key and kind; that nothing recorded fills it; that each picked table exists |
| Explanation | The words, the kind of source, the team | The gap's key and kind; that nothing recorded fills it |
| Exception | The reason, the end date | The table's key and status; a hash of its query; every place its chain stops, and how |

Dates, history windows and message text are left out. Otherwise every new warehouse read would undo every decision.

**The query hash is left out for a table with a personal location,** because the query holds the path and a personal path is never hashed. The entry covers
"one personal location" instead. If the owner switches to a different personal file, Countersign can't notice.

Each time lineage runs, every decision gets one state:

| State | When | Effect |
| --- | --- | --- |
| **In use** | Everything seen is still so | Counts |
| **Needs review** | Something seen has changed (below) | None. The table goes back to what lineage finds, with a card saying what changed |
| **Can't be checked now** | The warehouse answer is old, missing or cut off | None. The table is "couldn't check" |
| **Ended** | An exception's last day has passed | None. The table is an ordinary failure |
| **No longer needed** | An exception's table now passes | None. Suggests withdrawing it |

**A yearly reminder for links and explanations.** If a team stops its monthly upload, nothing in the data may change, so an explanation could stay signed and
wrong for years. Once a link or explanation is `lineage.decisions.confirm_after_days` old (365 by default), it still counts, and shows "please confirm this
is still true" on the table page and in the Decisions tab. Signing it again with the same words resets the clock. The date is worked out from the signing
date, so the ledger needs no extra field. Exceptions have an end date instead.

**What makes a decision need review:**

- The warehouse, dbt or a load record now says what fills the table. The recorded answer is used at once.
- A table picked in a link is no longer in the warehouse.
- For an exception: the query changed, or the chain now stops somewhere else, in more places or in fewer.

**What doesn't:** a new write with no known source, or a new possible builder. The first is what a monthly upload looks like. The second is only a note, and
it still shows as one.

A decision that needs review is never dropped silently: it is on the decisions list and the table's page until someone signs again or withdraws it. If the
facts go back to what was signed, it counts again, as other signatures do.

## 5. Who may decide

Checked in this order. The first one that fails is the message shown.

1. Decisions are switched on.
2. The person is a listed signer with a role allowed for this kind of decision.
3. The person may speak for the table's owner. L1's owner order finds the team, and a new setting lists the signers for each team. If the model's owner in
   `model_source.folders` is a signer, that person may decide too.
4. The table and its gap can be read in full right now.
5. The model is public and the data isn't made up, except in a practice copy (section 7).

**With no signer listed for a team, nobody can decide for it.** The message names the team and the setting.

**A gap shared by several teams.** The owner of the table being looked at may sign. The confirm step lists every other table that will change, with its team.
Those teams see the decision on their own tables. If `lineage.owners` names an owner for the warehouse table itself, only that team may sign.

**A non-public model:** a link or explanation is refused if any model that reaches the gap isn't public, because the snapshot would name its tables.

**Certified content.** A second approver needs a second signer and real sign-in, so it belongs in the platform step. Until then, an exception on a
scanned model marked Certified is **refused**, with the reason. Model files carry no certification, so this applies to scanned models only.

**"Nobody can sign about a table they can't see."** Locally, rule 4 is the most Countersign can enforce: anyone with the folder sees everything in it.
Per-person visibility needs the platform (N-007).

## 6. Settings beside signed decisions

**Your lean works, and I'd keep both.** Settings are the admin's way to cover many sources with one pattern. Signed decisions are an owner's answer about
one table. The FEC demo depends on a declared source, so the existing settings stay as they are.

What fills a table is decided in this order:

1. What a system recorded: a load record, a view, dbt, the warehouse's history.
2. A signed decision that is in use.
3. A declared source in settings.
4. Otherwise, a gap.

If both 2 and 3 apply, the signed decision is shown, with a note that settings also declare it. If they name different teams, the note says so. The marks
differ: "declared in settings" and "declared by an owner".

New settings, all required like every other key:

```yaml
lineage:
  decisions:
    enabled: true                  # template: false
    roles:                         # each must also be in signing.allowed_roles
      link: [Business Analyst, Business Owner, Product Owner]
      load: [Business Analyst, Business Owner, Product Owner]
      exception: [Business Owner, Product Owner]
    teams: {}                      # who may decide for each team: {Stores team: [signer-id]}
    exception_max_days: 90         # 1 to 365
    confirm_after_days: 365        # 30 to 1095: when a link or explanation asks to be confirmed again
    due_soon_days: 14              # 1 to 60
    on_certified: refuse           # the only choice until a second approver is built
```

`check_settings.py` checks that each role is allowed and each signer is listed.

## 7. The screens

You said you will only demo what is on a screen, so signing from a screen is part of R-099, not the platform step.

### 7.1 A practice copy, so there is something to demo

The real project has no gap to decide, and made-up decisions must never enter the real ledger. So:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_web.ps1 -Practice
```

This makes a throwaway copy in a new temporary folder, with the Contoso data and an **empty ledger**, and opens the same app on it. Every
screen has a banner: "Practice copy. Made-up data. Nothing here reaches your real ledger." The copy has no git remote, and each start makes a new one.

- **It never uses your identity.** A practice copy always signs as the made-up `contoso-owner` (Contoso Owner, Business Owner, with an address on
  `contoso.example`). Its settings list that signer for the Contoso teams, because nobody can decide for a team with no signer.
- **That signer exists only in the practice copy and in tests.** The real project refuses it, and a safety check proves it.

- `-Practice -WithExamples` starts with the planted decisions of section 8, signed by the same made-up person, so you can show the marks at once.
- Made-up data can already be signed in test runs only. This adds one more place: a copy made by this command, outside the repo. No setting or environment
  variable can turn it on. Stand-in build results stay refused there.

### 7.2 From a failed table to a signed decision

New **Lineage** screens in the web app use the same data and drawings as the HTML view.

**Step 1, Coverage:**

```
Status | Lineage                                       Signing as: Contoso Owner, Business Owner
------------------------------------------------------------------------------------------------
Contoso Stores: 8 tables, 5 need attention                  [Coverage] [Map] [Decisions (0)]

 Traced 2 | Declared 1 (by an owner 0) | Partly 1 | Broken 2 | Couldn't check 2 | Accepted 0

 Table          Status           Stops at              Owner        Decision
 Footfall       Partly traced    RAW.DOOR_COUNTS       Stores team  -            [Open]
 Price List     Broken chain     MART.PRICE_LIST       Stores team  -            [Open]
 Staff Uploads  Broken chain     a personal location   Stores team  -            [Open]
```

**Step 2, the table:** the picture, why it fails, what uses it, and the actions.

```
Price List   (!) Broken chain
[ picture:  ? origin unknown  - - ->  MART.PRICE_LIST  ->  Price List ]

Why: MART.PRICE_LIST was written 14 times, and nothing says from where.
Used by: nothing known.          Owner: Stores team

 [ Add the missing link ]   [ Explain how it's loaded ]   [ Accept as an exception ]
```

If you can't take an action, its button is disabled and the reason is beside it.

**Step 3, the form.** One of these:

```
Add the missing link                      Explain how it's loaded
 MART.PRICE_LIST is filled from:           How: [The counter supplier's nightly file     ]
 [ RAW.POS_SALES                 v]        Kind of source: [ supplier file            v]
 Note: [The pricing job works out  ]       Owning team:    [ Stores team              v]
       [list prices from till sales]       Name a team, never a person.
                 [Continue]                               [Continue]

Accept as an exception
 Reason: [The supplier's score site keeps no load history. We replace it in the spring.]
 Accepted until: [2027-03-26]   at most 90 days from today. It ends at the end of that day, by this
                                computer's date: the same clock as the signing date
                 [Continue]
```

**Step 4, confirm.** Nothing has been written yet.

```
You are about to sign:
   MART.PRICE_LIST is filled from RAW.POS_SALES
   "The pricing job works out list prices from till sales"

What changes            Now             After
 Contoso Stores / Price List   Broken chain    Declared source, declared by an owner

Signing as Contoso Owner, Business Owner.
 [ ] I have checked this, and I am signing it.
 Type the table's name to sign:  [            ]
                              [Cancel]   [Sign]  (disabled until both are done)
```

**Withdraw** uses the same steps. The form asks for a reason (section 2.3), and the confirm step shows what changes:

```
You are about to withdraw:
   MART.PRICE_LIST is filled from RAW.POS_SALES, signed by a Business Owner on 26 Dec 2026
   Reason: "The pricing job now reads the supplier's file instead"

What changes            Now                                      After
 Contoso Stores / Price List   Declared source, by an owner      Broken chain

Withdrawing as Contoso Owner, Business Owner.
 [ ] I have checked this, and I am withdrawing it.
 Type the table's name to withdraw:  [            ]
                              [Cancel]   [Withdraw]  (disabled until both are done)
```

**Built in the web app** (`docs/plans/web_app.md`), in a practice copy only. [Withdraw] is offered to the person who signed, and to anyone who may currently decide for that team.

**Step 5, done:** the table's page again, with its new status and mark, and a reminder to commit `governance/signoffs.jsonl` and `governance/signed/`. A
practice copy leaves the reminder out.

### 7.3 How a decision shows everywhere

| Screen | Link or explanation | Exception |
| --- | --- | --- |
| Coverage | Declared source, with "by an owner" | The real status, with "accepted until 26 Mar 2027" |
| Map and table picture | A dotted line labelled "declared by an owner" | The gap box stays, with an "accepted until" tag |
| Table page | The words, the role and date, and [Withdraw] | The reason, the role, the end date, and [Withdraw] |
| Status screen | A count | A count, and how many end soon |
| HTML view | The same marks, no buttons: it names the command, because the web app only reads this project | The same |

**Screens show the signer's role and date, not their name.** Lineage never names a person, and the HTML file can be passed around. `sign.py status` and the
ledger say who. The exception is "Signing as", which shows you your own name.

**The Decisions tab** lists every decision, the ones needing action first:

```
Needs review (1)   dbo.Customer    staging.stg_customers is no longer in the warehouse
Ends soon (1)      Supplier Scorecard    accepted until 5 Jan 2027, accepted 2 times
Please confirm (1) RAW.DOOR_COUNTS       signed over a year ago: is it still true?
In use (2)         MART.PRICE_LIST, RAW.DOOR_COUNTS
```

A decision to confirm still counts, so it is also under "In use".

"Accepted 2 times" comes from the ledger, so an exception that is renewed again and again is easy to see. Nothing renews itself.

### 7.4 What makes signing from a screen safe

- Sign and Withdraw both write to the ledger, so both have the same protection: a form, a confirm step that shows now and after, the tick and the typed name.
- One function signs and one withdraws, and each is called by its own button only. A safety check covers both, and proves that no other code on the
  screen can write.
- The signer comes from the identity source. There is no name picker.
- Pressing Sign or Withdraw works everything out again. If anything changed since the confirm step, it writes nothing and shows the new facts.
- The Status screen stays read only. The app stays on 127.0.0.1.

**What it can't do:** tell a person from a program that controls the browser. An AI agent with browser control could tick, type and click. So CLAUDE.md
gets a rule: Claude never presses Sign or Withdraw on this project, practice copies included, and tests use temporary projects only. Real
protection is the platform's sign-in, which can ask for a password or key at each signature.

### 7.5 The command

```powershell
python scripts/sign.py sign --gap "MART.PRICE_LIST" --from "RAW.POS_SALES" --note "..." --signer ID
python scripts/sign.py sign --gap "RAW.DOOR_COUNTS" --loaded-by "..." --kind-of-source "supplier file" --team "Stores team" --signer ID
python scripts/sign.py sign --exception "Contoso Supply / Supplier Scorecard" --reason "..." --until 2027-03-26 --signer ID
python scripts/sign.py status --kind lineage
python scripts/scan_lineage.py --decisions
```

All of them use the same code as the screen. A name that fits two tables is refused and both are listed. The last one only reads. `--yes` works as it does for
other single signatures, so a person can script their own; Claude never runs it here.

## 8. The made-up data, before and after

The planted decisions are plain descriptions in `fixtures/lineage/contoso/decisions.json`, not ledger entries. Tests and `-WithExamples` sign them in a
temporary project. The committed project has none, so today's pinned rows stay the same and the results with decisions are pinned beside them.

| Table | Before | Planted decision | After |
| --- | --- | --- | --- |
| Contoso Stores / Price List | Broken, failed | **Link** from `RAW.POS_SALES` | Declared source by an owner, passed |
| Contoso Stores / Footfall | Partly traced, failed | **Explanation** of `RAW.DOOR_COUNTS` | Declared source by an owner, passed |
| Contoso Supply / Supplier Scorecard | Partly traced, failed | **Exception**, 90 days | Partly traced, failed, accepted until its end date |
| Contoso Sales / Customers | Broken, failed | **Gone stale:** a link from `staging.stg_customers`, which has since left the warehouse | Broken, failed, needs review |
| Contoso Supply / Sales Customers | Broken, failed | The same link | Broken, failed, needs review |
| Contoso Sales / Targets | Broken, personal | **Refused:** an explanation | Unchanged, nothing in the ledger |
| Contoso Stores / Staff Uploads | Broken, personal | **Refused:** a link | Unchanged, nothing in the ledger |
| Finance / Budget Model / CostCentre (scanned, Certified) | Broken, failed | **Refused:** an exception | Unchanged, nothing in the ledger |

| Model files (29 tables) | Passed | Failed | Not checked |
| --- | --- | --- | --- |
| Before | 17 | 7 | 5 |
| After | 19, of which 2 declared by an owner | 5, of which 1 accepted | 5 |

Scanned models stay at 5, 3 and 1.

To make the stale link, the tests sign against a copy of the recorded answers that still lists `staging.stg_customers`, then switch to today's. The committed
answers don't change.

**Second organization.** Contoso Coffee gets its own `decisions` block: 30 days at most, exceptions by Product Owners only. Tests prove that a 45-day exception is
refused there and allowed for Contoso, with no code change.

## 9. Downstream

An item is an **accepted risk until a date** when every failed table it uses has an exception in use. The earliest end date is shown. If one failed
table isn't accepted, it stays At risk.

| Contoso Supply | Before | After |
| --- | --- | --- |
| Average Supplier Score, Suppliers Below Target | At risk | Accepted risk until 26 March 2027 |
| Page Suppliers, report Supply Overview | At risk | Accepted risk until 26 March 2027 |
| Planning assistant (declared for the whole model) | Possibly at risk | Possibly at risk: Sales Customers is still broken |

A link or explanation needs no new word: a table that is now declared puts nothing at risk. Accepted risk has its own count and is never part of
"no known risk".

## 10. Counts and reports

```
Model files: 29 tables. 19 passed (2 declared by an owner), 5 failed (1 accepted until 26 Mar 2027), 5 not checked
Decisions: 3 in use, 1 needs review, 0 end in the next 14 days
```

- "Failed" always includes the accepted ones, so the overall result stays failed.
- "Ends soon" uses `lineage.decisions.due_soon_days`, 14 by default.
- `--scan-counts` and `scan_warehouse.py --counts` gain numbers only: never a name, reason or note.
- **Built outside dbt** (R-101) doesn't change its buckets: a decided table still has nothing recorded. "Declared" there splits into settings and owners.

## 11. How it is built

| File | What it does |
| --- | --- |
| `countersign_core/lineage_decision.py` (new) | The shape only: IDs, definitions, plain facts. Anything may load it |
| `countersign_core/lineage_signing.py` (new) | A person's side: refusals, plan, states, `facts`. Never loaded by lineage or AI code |
| `ledger.py`, `signing.py`, `snapshots.py`, `sign.py` | The section, the two fields, commit and revoke |
| `settings.py`, both organizations' settings, the template | The `decisions` block |
| `lineage_graph.py`, `lineage_readers.py`, `lineage_rules.py`, `lineage_usage.py`, `lineage_outside.py` | Take the facts as plain data and use them |
| `lineage_view.py`, `lineage_draw.py` | The marks |
| `web_app/`, `web/`, `lineage_screens.py`, `lineage_review.py`, `practice.py` (new), `run_web.ps1` | The screens, from a form to a signature, and the practice copy (`web_app.md`) |

The lineage code still never reads the ledger. The caller looks the decisions up and passes them in, as it does for signed metric links.

**The Snowflake import on 28 December.** The plan needs no change to the warehouse reader, the export SQL or `scans/warehouse_files/`. Commit 2 changes
`lineage_readers.py`, which joins a warehouse read to the graph, so this plan first made it wait until the import was done.

**The owner lifted that wait on 2026-12-26, with four safeguards instead:**

1. **Before any code changes,** the owner runs read-only commands that print the lineage and warehouse counts for the real project and the import already
   there, and saves the output as `Requirements\r099-before.txt` (git-ignored). Building starts once the owner says it is saved.
2. **When the build is finished,** the owner runs the same commands on the same import and saves `Requirements\r099-after.txt`. The real project has no
   signed decisions, so every number that was there before must be the same. New lines about decisions may appear, and must show zero. Any other difference
   is a bug to fix before the commit.
3. The warehouse reader, the export SQL, the import code and `scans/warehouse_files/` stay untouched. If one of them must change, work stops and the
   owner is told.
4. If commit 2 isn't finished, tested and committed by the evening of Sunday 27 December, it is set aside on a local branch, so that `main` is at `5361b60`
   for Monday's import. Nothing is moved without asking the owner first, because their local lines in `organization.yml` and
   `docs/plans/service_scan.md` must survive.

## 12. Not checked, never a quiet pass

| When | Then |
| --- | --- |
| The ledger can't be read, or its chain is broken | No decision counts, and every page says why |
| Decisions weren't looked up | "Decisions: not checked", never "none" |
| A decision's snapshot is missing or altered | That decision counts for nothing and needs review |
| The warehouse answer is old, missing or cut off | The table is couldn't check, even with a decision |
| A link makes a loop | Refused when signing. If it appears later: couldn't check |
| Decisions are switched off after some were signed | None counts, and the page says how many are being ignored |

## 13. Safety checks, tests and docs

**Twelve new safety checks,** all in the `lineage` group:

| Commit | Check |
| --- | --- |
| 1 | A personal location can't be linked or explained, by any route |
| 1 | A waiver without a reason, a rule or an end date in range is refused, and so is any other kind of waiver |
| 1 | Text that names a person is refused, and the message doesn't repeat it |
| 1 | The real project refuses a decision on made-up or non-public data |
| 1 | No AI-side script, MCP tool or lineage module can load the signing code or read a decision's text |
| 2 | An owner's word never gives Traced, and a recorded builder always wins |
| 2 | An exception never changes a status or adds to passed, and ends the day after its last day |
| 2 | A decision that needs review, or can't be checked, counts for nothing and is always listed |
| 2 | An accepted risk is never counted as no known risk, and one unaccepted failure keeps an item at risk |
| Web app 4 and 5 | The Sign and Withdraw buttons each write through one function only, after the tick, the typed name and unchanged facts (three checks there) |
| 3 | A practice copy can't write to the real project, has no remote, is refused inside the repo, and signs only as the made-up signer, whom the real project refuses |
| 3 | Screens, the HTML view and counts never name a signer, and a person's words can't run as code |

One existing check changes with your yes: it says today that only `metadata` can be written. It will say `metadata`, and in `waivers` only lineage exceptions.

**Tests** cover each refusal, each state in section 4 with the fact that causes it, the last day and the day after around midnight, the yearly reminder and
signing again, who may withdraw, each row of section 8, both
organizations, and the screens end to end in a real browser. Dates are relative to now. Every ledger is temporary.

**Docs:** a new `docs/lineage_decisions.md` for owners, short additions to `docs/lineage.md` and the review app's docs, and the new rule and files in CLAUDE.md.

## 14. Commits

| | What | You can then |
| --- | --- | --- |
| **1** | Ledger format, fingerprints, rules, settings, `sign.py`, tests | Sign and revoke by command, in tests only: no decision affects lineage yet |
| **2** | Lineage results, coverage, downstream, counts, marks in the HTML view, and the two role checks below | See decisions in the results |
| **3** | Replaced by the five commits of `web_app.md`: the practice copy, the screens, signing, and withdrawing | **Demo it** |

Each commit gets one full pipeline run, with your Snowflake trial block commented out and put back after. `governance/organization.yml` holds your local
lines, so I stage only the new `decisions` block.

**Left for the platform step:** real sign-in for each signature, a second approver, who can see which table, reminders by Teams or email, decisions on
non-public models (they need a home outside git), and general waivers for other rules (the rest of R-086).

**Added to commit 2 by the owner (2026-12-26): the role check follows the switch.** Today, a role under `lineage.decisions.roles` that isn't in
`signing.allowed_roles` stops the settings from loading, even with decisions switched off. An organization that allows one signing role would be stopped by
a feature it doesn't use, because the template lists all three roles.

- The check applies only when `lineage.decisions.enabled` is true. The rest of the block is still checked either way.
- Its message names the setting to fix, for example: "lineage.decisions.roles.link: take out Business Analyst, or add it to signing.allowed_roles".
- **Bulk sign-off's role check gets the same fix:** `signing.bulk.roles` is checked against `signing.allowed_roles` only when `signing.bulk.enabled` is true,
  with a message that names the setting and the fix. Tests cover it switched off and on.
- Tests: one signing role with decisions off loads and can sign a metric; the same with decisions on is refused with that message; and the template, cut to
  one role, loads.

## 15. Risks

- **An owner can be wrong.** Countersign records who said what and never presents it as traced. It can't check the statement.
- **Exceptions could become a habit.** End dates, the renewal count and a result that stays failed work against that.
- **A decision about a shared table changes other teams' results.** The confirm step and their own pages show it.
- **A signing screen is a new way to sign.** Section 7.4 says what protects it and what doesn't.
- **The practice copy widens where made-up data can be signed.** It is limited to a folder outside the repo, made by one command, with its own ledger.
- **A real organization can't use this on its own models yet,** because they aren't public. This plan proves the design on made-up data.

## 16. Proposed requirement notes

- **R-099:** "partly built (R-099 plan: an owner adds a missing link, explains how a table is loaded, or accepts it as an exception until a date, from the
  review app or by command. Each decision is signed and kept in the ledger, is never shown as traced, and needs review when the facts change. Public models
  and practice copies only; a second approver and per-person visibility come with the platform)"
- **R-097:** add "An owner can also declare how one table is loaded, as a signed decision with an owning team. A personal location is refused there too."
- **R-051:** add "A gap can be closed by an owner's signed link or explanation (Declared source, marked as an owner's), or accepted until a date, in which case the
  table still fails."
- **R-086:** "partly built (lineage exceptions only: a reason and an end date, in the ledger's `waivers` section. No separate approver yet)"

## 17. Questions, with my recommendation

**Answered on 2026-12-26:** yes to all, as recommended, except question 11: links and explanations get a yearly reminder instead (section 4).

1. **May the ledger format change as in section 3?** That is: three new kinds, `waivers` opened for lineage exceptions only, and two new fields there. **Yes.**
2. **Should signing from a screen be part of R-099?** **Yes,** with the tick, the typed name and the CLAUDE.md rule. The alternative is a screen that
   prepares the decision and shows a `sign.py` command to run.
3. **Is a practice copy the right way to demo?** **Yes.** The alternative is to mark Contoso public and sign made-up decisions in your real
   ledger, where they stay forever.
4. **May `-WithExamples` plant decisions signed by a made-up person, in the practice copy only?** **Yes.**
5. **Exceptions: is an end date required, and what is the longest?** **Required, 90 days by default,** as a setting from 1 to 365. A longer need means signing again.
6. **Exceptions on certified content?** **Refuse them** until the platform has a second approver.
7. **Can an exception cover a table that is "couldn't check"?** **Not yet, only failed ones.** Accepting something nobody has checked hides more than it
   explains.
8. **Who may decide?** **The three signing roles for links and explanations; Business Owner and Product Owner for exceptions.** Signers are listed for each team,
   and nobody can decide for a team with none.
9. **When a gap affects several teams, may the owner of one table sign for all?** **Yes,** with the other tables listed at the confirm step, unless
   `lineage.owners` names an owner for the warehouse table.
10. **Should screens show the signer's role and date, but not their name?** **Yes.** Your prompt asks for "who signed it", so this is a change from it: the
    ledger and `sign.py status` give the name.
11. **Do links and explanations need an end date too?** **No.** They need review when the facts change. **The owner's answer:** no end date, but a yearly
    reminder (`confirm_after_days`).
12. **Do declared sources in settings stay?** **Yes,** below signed decisions and beside them.

## 18. What differs from the plan (commit 1)

- **`snapshots.py` didn't change.** An exception's reason, rule and end date are compared with its signed definition when the ledger is verified.
- **An exception is only for a table that failed.** One that couldn't be checked can't be accepted, because nobody can say what would be accepted.
- **Withdrawing when the place is gone.** If no table reaches the gap any more, there is no owner to look up. Then the team `lineage.owners` names for the
  place, the team in the explanation, or the model's owner says who may withdraw it.
- **A made-up signer is refused by its address too.** Outside tests, anyone listed with a reserved example address can't sign a decision, even if someone
  adds them to `signers.yml`.
- **For commit 3:** made-up data can only be signed in a test run today. The practice copy isn't one, so commit 3 needs a rule of its own that lets it sign,
  which the real project must never meet.
- **`sign.py status` and `sign.py verify` have a line about decisions**, and `verify --strict-ledger` warns about one that needs a look, without failing.

**Commit 2:**

- **`lineage_readers.py` didn't change.** Decisions are used in a file of their own, `lineage_decided.py`, after the graph is built. So the code that joins a
  warehouse read to the graph is the same as before the 28 December import.
- **No decision changes who owns a table.** The owner is worked out from the chain as it is without any decision. Otherwise a link to another team's table
  could give that team a say.
- **A gap can be signed about when a link leads to it.** Exceptions and new gaps are judged with the links and explanations in use. The gap a decision is about
  is judged without that decision, or nobody could renew it.
- **A link or explanation that can't be checked** makes its gap "couldn't check", not "broken", when the gap itself is still there.
- **The third to-do card has new words.** "Not built yet" was no longer true. It now says the owner can sign, and points to the docs. Nothing else in the
  output changes when nothing is signed, apart from the new lines about decisions.
- **The view points to the sign command,** not to the review app, because the screen comes in commit 3.
- **The decisions line always has numbers** where counts are printed ("0 in use, 0 needs review, ..."), so that a before-and-after comparison shows zeros. The
  `--decisions` command still says "none signed".
