# Try the Snowflake SQL on a trial account

A checklist for proving, on a real Snowflake account, the SQL that `scan_warehouse.py --export-sql` prints: does every
statement run, give the expected columns and import cleanly? Counterscribe connects to nothing here. You run the SQL in
Snowflake's own web page, download the answers and import the files yourself.

Everything in the account is made up. Snowflake's public pages were checked on 2026-12-26; if a screen looks different,
the linked page is the authority. **(To confirm)** marks what those pages don't say.

**How long it takes.** The work is about an hour, spread over three days:

| When | What | Steps |
|---|---|---|
| Day 1 | sign up and run the setup script | 1 to 3 |
| Day 1, about 4 hours later | first import: does every statement run and import? | 4 to 7 |
| Day 3, more than 48 hours after the setup | second import: the final counts | 8 |
| After that | clean up | 9 |

The second import is needed because Snowflake can take 2 days to show a small load. Until then Counterscribe won't say that
nothing filled a table.

## 1. Sign up

At `https://signup.snowflake.com`:

- **Edition: Enterprise.** The history of writes (`ACCESS_HISTORY`) needs it. Standard doesn't have it.
- **Cloud and region:** any, near you.
- **A neutral user name,** for example `trial_admin`, and nothing that names you or an employer for the organization or
  account. Snowflake names your own stage after your user. The printed SQL hides that name, and this trial is what proves it
  (step 5).
- **No card.** Snowflake asks for a valid email address and no payment details.

You read and accept Snowflake's terms yourself. The trial lasts 30 days or until its free balance runs out, whichever
comes first. The account is then suspended. Nothing is charged unless you add a card.
[Trial accounts](https://docs.snowflake.com/en/user-guide/admin-trial-account)

## 2. Open a SQL file

Snowsight, Snowflake's web page, now has **Workspaces** in place of worksheets.

1. **Projects → Workspaces**. In My Workspace: **+ Add New → SQL File**.
2. In the file's editor choose the role `ACCOUNTADMIN`.
3. To run one statement, select it and press **Ctrl+Enter**. To run the whole file, press **Ctrl+Shift+Enter**.

[Workspaces](https://docs.snowflake.com/en/user-guide/ui-snowsight/workspaces)

## 3. Run the setup script

1. Paste all of [`snowflake_trial_setup.sql`](snowflake_trial_setup.sql) into the file and run the whole file **once**.
2. Check that no statement failed. What a run does after an error isn't documented (to confirm). The script never replaces
   anything, so if it stopped partway, do the clean-up in step 9 and run it again. One exception: if only `MART.NATIONS`
   failed, leave it and go on.
3. **Write down the time.** Both waits count from here.
4. A minute later, run the last `SELECT` alone. Its first line should show 10 rows, which means the task ran. If it still
   shows 0, the task failed: tell Claude. Don't fill the table by hand, because that would hide what is being tested.

It makes the warehouse `CONTOSO_TRIAL_WH` (the smallest size, off after a minute) and the database `CONTOSO_TRIAL`.

## 4. Add the warehouse to your settings, by hand

In your local `governance/organization.yml`, add this at the end of the `lineage.warehouses` list, just above
`declared_sources:`, with the same indentation:

```yaml
    - name: snowflake-trial                # local only: never stage or commit this block
      label: Snowflake trial
      reader: snowflake
      sources: []                          # no Power BI model reads it
      dbt_manifest: null
      load_records: []
      export_records: []
      read:
        from: saved
        recorded: null
        address: null                      # nothing connects, so there is no address
        databases: [CONTOSO_TRIAL, SNOWFLAKE_SAMPLE_DATA]
        secret: null
        through: account_usage
        warehouse: null
        role: null
        history_days: 90
        max_rows: 100000
        max_age_hours: 168
```

> **Never stage or commit this block.** It describes your own trial account, and `organization.yml` is a tracked file, so
> `git add .` or `git commit -a` would take it. Stage files by name, and take the block out when you finish (step 9).

`address`, `recorded`, `secret`, `warehouse` and `role` stay in as `null`: Counterscribe requires every key. Then check it:

```powershell
.\.venv\Scripts\python.exe scripts\check_settings.py
```

Don't change the block between printing the SQL and importing. A file belongs to the exact SQL and settings it was printed
with. If you do change it, print and run the SQL again.

## 5. After about 4 hours: run the printed SQL

Snowflake's history can be 3 hours late.

1. Run the last `SELECT` of the setup script again. When every `found` is at least its `expected`, go on. If something is
   still short after 6 hours, go on anyway: what is missing is a finding.
2. Print the five statements:

   ```powershell
   .\.venv\Scripts\python.exe scripts\scan_warehouse.py --export-sql --where snowflake-trial
   ```

3. Paste them into a new SQL file, with the role `ACCOUNTADMIN` and the warehouse `CONTOSO_TRIAL_WH`.
4. Run them **one at a time**. After each one, choose **Download results** as CSV. Snowflake documents that button for
   query results, but not where it is in Workspaces (to confirm).
5. Put the five files in `scans\warehouse_files\snowflake-trial\` (make the folder; it is git-ignored). File names don't
   matter. Don't open and save them in Excel.
6. **Read each file in a text editor**, as an admin would. Look for your own user name. **It must not be in any of them.**
   In `loads`, a named stage shows as `stages/` and an ID, because that history never gives its name. Where a file names your
   own stage, in `loads` or on either side of a line in `writes`, it should say
   `(a user's own stage)`. A write to or from a storage address says `Address` as its kind, and the address must not be there.
   If you see your name, don't send the file to anyone, and tell Claude which file and column.

If a statement fails, note its number and Snowflake's message, and go on with the others. A missing file isn't an error:
its part is "not checked".

## 6. Import the files and see the counts

```powershell
.\.venv\Scripts\python.exe scripts\scan_warehouse.py --import --where snowflake-trial
```

```powershell
.\.venv\Scripts\python.exe scripts\scan_warehouse.py --counts
```

`--import` should say "2 tables loaded from 2 stages": the named one and your own. More than 2 means Snowflake wrote one of them in
a form Counterscribe doesn't know: tell Claude.

If the import refuses a file, it says which one, by its place in the list of names, and why. Nothing is saved then.

Delete the CSV files after a good import. Counterscribe never does, and a second set beside the first would be refused.

## 7. Tell Claude what happened

Paste back **only what `--import` and `--counts` printed**, and which of the points in "What this settles" you can answer.
**Never paste what a file holds,** and don't ask Claude to open `scans\`. If a statement failed, give its number and
Snowflake's error code. Leave out your account and user name.

## 8. More than 48 hours after the setup: import again

Repeat steps 5 and 6 with new files. The same printed SQL works if neither the settings nor Counterscribe has
changed. If you printed it before 2026-12-29, print it again and export all five files again: the `writes` statement and the form of a
saved read changed. This is the run to compare
with the tables below.

## 9. Clean up

In Snowflake, as `ACCOUNTADMIN`:

```sql
DROP DATABASE IF EXISTS CONTOSO_TRIAL;
REMOVE @~/contoso_trial/;
DROP WAREHOUSE IF EXISTS CONTOSO_TRIAL_WH;
```

- This drops the stage, the procedure, the task and the dynamic table with the database. `REMOVE` deletes the one made-up
  file in your own stage.
- Take the block out of `organization.yml`, and delete `scans\warehouse_files\snowflake-trial\`.
- **A trial can't be cancelled on the web page,** only through Snowflake Support. You can leave it: it suspends itself after
  30 days.

## Expected results

Worked out by hand from the rules in `docs/plans/lineage_warehouse.md`, section 3.6, then checked offline with made-up
answers in the form Snowflake's pages describe. A difference is a finding, not a mistake of yours.

### Each object

No Power BI model reads this account, so no screen shows these statuses. They are what a Power BI table reading the object
would get. What you can see is the last column: where `--counts` puts it.

| Object | How it is filled | Status on day 1 | Status from day 3 | In `--counts` from day 3 |
|---|---|---|---|---|
| `RAW.STORE_ORDERS` | loaded from the named stage `RAW.LANDING` | Traced | **Traced** | files |
| `RAW.STAFF_UPLOADS` | loaded from your own stage | Broken chain | **Broken chain**, personal location | files |
| `RAW.PRICE_LIST` | `INSERT ... VALUES` | Couldn't check | **Broken chain**, "nothing says from where" | nothing recorded |
| `RAW.SPARE_SHELVES` | never written | Couldn't check | **Broken chain**, "nothing wrote or loaded it" | nothing recorded |
| `MART.STORE_LIST` | made from a query on `STORE_ORDERS` | Traced | **Traced** | other recorded SQL |
| `MART.STORE_TARGETS` | a task calls a procedure that reads `STORE_ORDERS` | Traced | **Traced** | other recorded SQL |
| `MART.STORE_SALES` | a view on `STORE_ORDERS` | Traced | **Traced** | other recorded SQL |
| `MART.SALES_BY_STORE` | a dynamic table on `STORE_ORDERS` | Traced | **Traced** | other recorded SQL |
| `MART.PRICED_SALES` | a view on `STORE_ORDERS` and `PRICE_LIST` | Partly traced | **Partly traced** | other recorded SQL |
| `MART.NATIONS` | a view on Snowflake's sample share | Couldn't check | **Couldn't check** | other recorded SQL |

### The counts

| Line in `--counts` | Day 1 | From day 3 |
|---|---|---|
| Tables and views | 10 | **10** |
| Built by dbt | 0 | **0** |
| Other recorded SQL | 6 | **6** |
| Files | 2 | **2** |
| Shares | 0 | **0** |
| Nothing recorded | 0 | **2** |
| Not checked | 2 | **0** |

- **If Snowflake lists the sample share's own tables** (to confirm), Shares and the total go up by the same number.
- **If you don't have the sample share,** the total is 9 and other recorded SQL is 5.
- The two tables with nothing recorded are named, with why, in the page `scan_lineage.py --view` saves on your own computer
  (`scans\lineage\view.html`). Don't send that page to anyone.

## What this settles

Each is marked "(to confirm)" in `docs/plans/lineage_warehouse.md`, section 3, or isn't in Snowflake's pages.

| Question | How you can tell |
|---|---|
| Do all five statements run and import? | step 6 accepts five files |
| Does work done by a task show up? | other recorded SQL is 6 from day 3. If `STORE_TARGETS` is missing from it, no |
| What does `INSERT ... VALUES` leave behind? | `PRICE_LIST` says "written, and nothing says from where" in the view page, from day 3. "Nothing wrote or loaded it" means the write isn't recorded |
| Does a dynamic table show what it reads? | answered on 2026-12-26: yes. The setup's last `SELECT` finds 5 lines for "what views and dynamic tables read" (4 while the history is late) |
| How does the history of loads write a stage? | answered on 2026-12-26: `stages/<ID>/` for a named one and `users/<number>/` for your own, never a name |
| How does the history of writes give a storage address? | answered on 2026-12-28: as `locations`, with no name or kind, on both sides of a write |
| Is your user's name hidden? | step 5, point 6 |
| Are a share's tables listed? | the Shares count |
| Does `LAST_ALTERED` move with data changes? | already answered by Snowflake's page: yes, for tables |

**What it can't settle:** Snowpipe, streams, functions, replication, a stage at an outside address, and the admin's own views
(`through: views`) with a role that has no other grant. An export always reads Snowflake's own views.

If the two tables stay "not checked" on day 3, `--counts` says why beside the number, such as "held back by history lines that name no
table". Counterscribe then calls nothing broken, on purpose. Tell Claude.
