# Deciding what to do about a lineage gap

Lineage says where each Power BI table's data comes from ([lineage](lineage.md)). Some chains stop, and nothing in a warehouse, dbt or a load record can
say why. A person can. There are three decisions, and each is signed like everything else in Counterscribe.

| Decision | What it says | Example |
| --- | --- | --- |
| Link | "This table is filled from these tables" | `MART.PRICE_LIST` is filled from `RAW.POS_SALES` |
| Explanation | "No system records it, and this is how it is loaded" | `RAW.DOOR_COUNTS` is a monthly upload by the Stores team |
| Exception | "We know, and it's fine until this date" | Supplier Scorecard, until 26 March 2027 |

A person's word is never shown as a system's record. An exception never turns "failed" into "passed". You decide by command,
or on a screen in a practice copy.

## Try it on a practice copy

```powershell
python scripts/practice_copy.py --with-examples
```

This makes a throwaway project outside this one, with the made-up Contoso models, an empty ledger and four decisions signed as the made-up Contoso Owner.
It draws the lineage page there, prints where it is, and deletes the copy when you press Enter. It takes about half a minute. Without
`--with-examples` nothing is signed yet. Nothing in it can reach your ledger. Made-up decisions can be signed only by the command that made the copy: this
project refuses them, and so does a copy that is left behind.

## Decide on a screen

The [web app](web_app.md) has a form for each decision, then shows what would change, and signs after a tick and the table's typed name. It withdraws the same way, and
**Sign again** opens the form with the old answers. It works in a practice copy, with made-up data. On this project it shows the same tables and reasons, and you sign by command, until [real sign-in](web_app.md#real-sign-in) is set up. Both use the same checks, so a screen can't sign what
the command refuses.

## What a decision changes

What fills a table is taken in this order: what a system recorded, then an owner's signed decision, then a declared source in settings, or else it is a gap.

| Decision in use | The table | Counted as |
| --- | --- | --- |
| Link or explanation | Declared source, marked "by an owner" once every other branch ends well. Never Traced | passed, and "2 declared by an owner" beside the count |
| Exception | keeps its status, marked "accepted until 26 Mar 2027" | failed, and "1 accepted until 26 Mar 2027" beside the count |

- A link leads on to the table it names. If that one is a gap too, the gap has only moved, until someone speaks for it as well.
- **"Failed" always includes the accepted ones.** Tables built outside dbt are counted the same with or without a decision.
- **What uses an accepted table** shows as "accepted risk until" the earliest last day. One failed table that nobody accepted keeps it at risk. When
  Counterscribe can't tell which tables something uses, it is "possibly at risk" unless every failed table in the model is accepted.
- A decision that doesn't count changes nothing, and is still listed with why. A link or explanation that can't be checked makes its gap "couldn't check".
- **No decision changes who owns a table,** so signing one never gives anybody a say they didn't have.
- If nobody looked the decisions up, the line reads "Decisions: not checked", never "none".

In the view (`scan_lineage.py --view`) an owner's link is a dotted line, an accepted gap keeps its box and says until when, and each table's page has what was
decided, by which role and when. An accepted table's to-do list starts with its last day, then what would close the gap for good. The settings that would also
do it are folded away below. The page has no buttons and names no signer.

## Before anyone can decide

Settings are in `governance/organization.yml`, under `lineage.decisions`:

| Setting | What it does | Default |
| --- | --- | --- |
| `enabled` | `false`: nothing can be signed, and nothing signed counts | `false` in the template |
| `roles` | who may make each kind: `link`, `load` (an explanation), `exception`. When decisions are on, each must also be in `signing.allowed_roles` | exceptions: Business Owner and Product Owner |
| `teams` | who may decide for each team: signer IDs, or a directory group as `group:NAME` for people who sign in ([web_app.md](web_app.md)) | `{}`: nobody |
| `exception_max_days` | the longest exception, 1 to 365 | 90 |
| `confirm_after_days` | when a link or explanation asks to be confirmed again, 30 to 1095 | 365 |
| `due_soon_days` | an exception that ends this soon is pointed out | 14 |
| `on_certified` | an exception on a Certified model is refused; there is no other choice yet | `refuse` |

**You must fill in `teams` first.** The team is the table's owner, as `scan_lineage.py --checks --where MODEL` shows it. The model's owner in
`model_source.folders` may decide too. When several teams' tables reach one gap, any of them may decide, and the command lists every table it touches. If
`lineage.owners` names a team for the warehouse table itself, only that team may.

## Signing

Only a person runs these. They show what would be signed, then ask. `--dry-run` writes nothing.

```powershell
python scripts\sign.py sign --gap "MART.PRICE_LIST" --from "RAW.POS_SALES" --note "<how you know>" --signer <your signer ID>
```

```powershell
python scripts\sign.py sign --gap "RAW.DOOR_COUNTS" --loaded-by "<how it is loaded>" --kind-of-source "file upload" --team "Stores team" --signer <your signer ID>
```

```powershell
python scripts\sign.py sign --exception "Contoso Supply / Supplier Scorecard" --reason "<why it is fine>" --until 2027-03-26 --signer <your signer ID>
```

- `--gap` names the place where the chain stops, not the Power BI table. `--from` can be repeated, up to 10 tables in the same warehouse.
- One gap has one answer. Signing an explanation replaces a link, and the other way round.
- **An exception's last day is a whole day by this computer's date**, the same clock as the signing date. An exception until 26 March counts through 23:59
  that day.
- There is no bulk signing: each decision is its own.

## What is refused

- **A personal location** (someone's own drive, OneDrive or Snowflake stage) can't be linked or explained. Move the file, or accept it as an exception.
- A place that a system already records, or that couldn't be read just now. "Not checked" never becomes a decision.
- A link to a table that isn't in the warehouse, to the table itself, or one that would go round in a loop.
- An exception on a table that passes, that couldn't be checked, or whose model is Certified.
- **Any text that names a person:** an email address, a listed signer, or a match with an identity pattern. The message never repeats it. Counterscribe can't
  recognize every name, so write a team or a role. Text is 10 to 300 characters on one line.
- **A model that isn't public.** Signed text is kept in git. If any model that reaches a gap isn't public, nobody can decide about that gap yet.
- Made-up data and made-up signers, except in tests.

## Does it still count?

```powershell
python scripts\sign.py status --kind lineage
```

```powershell
python scripts\scan_lineage.py --decisions
```

The first says who signed. The second doesn't, and is the one to share. Each decision is worked out again every time:

| State | When | Counts |
| --- | --- | --- |
| In use | everything it was signed on is still true | yes |
| Needs review | a system now records the source, a linked table is gone, the table's query changed, its chain stops somewhere else | no |
| Can't be checked now | the warehouse or the model couldn't be read in full | no |
| Ended | an exception's last day has passed | no |
| No longer needed | an exception's table passes now | no |

**Once a year, a link or explanation asks to be confirmed.** It still counts, and shows "please confirm this is still true". Sign it again with the same words
to reset the clock.

If the ledger is broken, or decisions are switched off, none counts, and the line says how many were left out.

## Withdrawing

```powershell
python scripts\sign.py revoke "lineagegap:<the gap>" --signer <your signer ID> --reason "<why>"
```

In a practice copy, **Withdraw** in the web app does the same. The person who signed may always withdraw it. So may anyone who may decide for that team today, so nothing is stuck when a signer leaves. The reason follows
the same text rules.

## In the ledger

A link or explanation is a normal entry (section `metadata`, item `lineagegap:...`). An exception is in the section `waivers` (item
`lineageexception:...`) with its reason, the rule it is made to and its last day. The ledger itself refuses a waiver without them, one longer than 365 days,
and any waiver that isn't a lineage exception.
