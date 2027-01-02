# The web app

Counterscribe's own screens, on your computer only. They show where each Power BI table's data comes from, where the trail stops, and what owners decided
about it. There are four: **Coverage**, **Map**, a page for each **table**, and **Decisions**. **You can sign a decision, withdraw it and sign it again, in a
practice copy.** This project itself is only read here, until people sign in to it ("Real sign-in", below): sign with `sign.py`. The plan is in `docs/plans/web_app.md`.

## Open it

You need Node.js 24.24.0 or newer, once, to build the pages. The first start installs the pinned browser packages and needs the internet. After that nothing does.

With made-up data, in a throwaway copy that is deleted when you stop it:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_web.ps1 -Practice -WithExamples
```

On this project, read only:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_web.ps1
```

Then open http://127.0.0.1:8510 for the practice copy, or http://127.0.0.1:8511 for this project. **Press Ctrl+C in the window to stop it.** If you close the window instead, a practice copy's folder may stay in your temp
folder. Nothing in it can sign any more, and you can delete it.

## Let made-up people sign in

This needs Docker Desktop and about 3 GB of free memory. It starts Keycloak, a sign-in service, and PostgreSQL, which holds the practice copy's ledger, on this computer only. **Each signature then needs a new
sign-in for that very decision** ("Prove it's you", below). Without `-People`, practice works as above and needs no Docker.

1. **Once, download the image** (about 265 MB). The app never does this by itself:

   ```powershell
   docker pull quay.io/keycloak/keycloak:26.8.4@sha256:d6fa62cdbf02f731d58ecc23d26dc90d3696a7bd839d6452189ad19b454bb165
   ```
   ```powershell
   docker pull postgres:18.7-alpine@sha256:8b91ad9fee480dd9c050dd82285299bd6922db2a7cf19afb00fdb936ec561ce5
   ```
2. **Start it.** It first checks Docker, OpenMetadata, the memory, port 8180 and the image, and says in one line what is missing:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run_web.ps1 -Practice -WithExamples -People
   ```
   After up to two minutes the window shows six made-up people and their passwords. The passwords work for this run only.
3. **Sign in:** open http://127.0.0.1:8510 and press **Go to the sign-in page**. Type a username and password there. You come back to the page you wanted.
4. **Sign out:** press **Sign out**. Keycloak asks "Do you want to log out?", because the app puts no token in an address. Confirm, and you are back at Sign in.
5. **Stop:** press Ctrl+C in the window. It removes Keycloak, PostgreSQL and the practice copy. If you closed the window instead, the next start says which container is left
   and how to remove it.

| Who | Role | What they get |
| --- | --- | --- |
| owner | Business Owner | Every model, and "Signing as" with their name and role |
| analyst | Business Analyst and Product Owner | Contoso Stores only, for the Stores team. With two roles that may sign, each form asks which one |
| product | Product Owner | Contoso Supply only, for the Supply team |
| viewer | Viewer | Contoso Stores and Contoso Supply, and "Signed in as". A Viewer never signs |
| admin | Admin | No model: "You don't have access to any models yet. Ask your administrator." An Admin never signs |
| visitor | None | "You don't have access. Ask your administrator.", their own name, in case it is the wrong account, and Sign out. The service gives them nothing else, whatever address they ask for |

| What the page may say | What it means |
| --- | --- |
| You are signed out | Nobody is signed in. Every screen needs it |
| The audit trail can't be written | Nobody can sign in or sign until it can. Whoever is signed in can still read. Look at the disk, or at the database |
| Your session has ended | After 30 minutes without use, after 8 hours, or when the app was started again. Signing in goes back to where you were |
| You came back without signing in | You cancelled, or pressed Back. Nothing changed |
| The sign-in service can't be reached | Keycloak doesn't answer. Look in the window you started the app from |
| The sign-in service's answer couldn't be trusted | A check of the token failed. The window says which, and never what the token held |
| That sign-in was already used, took too long, or was replaced | Start again on that page |

The settings are `adapters.web_identity` and `sign_in` in `governance/organization.yml`. For this project itself, see "Real sign-in".
Which role or group gives which role is in `sign_in.roles`: Viewer, a role that signs, or Admin. One that isn't listed gives nothing.

## Prove it's you

Only with `-People`. It is the same for signing and for withdrawing. The form and the checks are the ones under "Sign a decision".

1. **Fill in the form and press Continue.** If more than one of your roles may make this decision, choose one under **Sign as**. Nothing is chosen for you, and the ledger keeps your choice.
2. **Read what would change.** Tick, and type the table's name. The line above the button names the decision you are about to prove.
3. **Press Prove it's me and sign,** and sign in again on the sign-in page. That page can't show the decision, so read ours first.
4. **You come back to the table.** It says what was signed and the new status, and has **Withdraw what you just signed**.

You have 10 minutes from Continue, the time on the sign-in page included. **Nothing you typed is lost** if you cancel, press Back or are refused: the form comes back filled in. It is kept
in the app's memory, never in the address or the browser.

| What the page may say (nothing was signed) | What it means, and what to do |
| --- | --- |
| You came back without signing in | You cancelled, or pressed Back. Press Continue when you are ready |
| A different person signed in on the way | The sign-in page had somebody else's account. The app doesn't say whose. Try again as yourself |
| The sign-in service used your earlier sign-in | It didn't ask you again, so it proves nothing new. Try again. If it happens twice, its admin has to look at `sign_in.fresh.ask` |
| The sign-in service didn't say when you signed in | Its admin has to add `auth_time` to the ID token. If your first sign-in had none, you can look, but not sign |
| Your sign-in service adds `email` (or another claim) to the proof | A proof is kept, so it may not say who you are. Nothing was saved. Its admin has to stop sending that claim to this app. The page says where, for Keycloak and Entra |
| That sign-in wasn't as strong as your organization asks for | `sign_in.fresh.context` names a stronger way to sign in |
| The role you chose is no longer yours | It was taken away since you signed in |
| The time for this check ran out | More than 10 minutes passed. Press **Check again** |
| Your proof wasn't used in time | A proof is good for one minute after you come back. Press **Check again** |
| You went to the sign-in page again from another window | One proof at a time for each session. The newer one counts |
| This computer's clock and the sign-in service's clock don't agree | See "Two clocks" below. Ask your administrator to check the clock, then press **Check again** |
| Nothing was signed, because the facts changed. Or: Someone signed this decision in the meantime | It says what changed. Read, tick, type and prove it again |
| The answer couldn't be trusted, or the service can't be reached | As when signing in: the window you started the app from says why |

**Two clocks.** A signature has two times, and they come from two clocks: `proved_at`, when the sign-in service says you signed in for it, and `signed_at`, when this computer wrote it. Nobody signs before
they proved who they are, so `signed_at` may never be the earlier one. The same second is fine. If this computer's clock is up to 5 seconds behind, the app waits until it has caught up, and only then checks everything and signs. If it is
further behind, nothing is signed. Neither time is ever changed or rounded to make them fit. This holds for one description, a list, a lineage decision and Withdraw. `verify` fails an entry with the two the wrong way round and names it. An entry
signed with git has one clock, so this isn't asked about it.

**What is kept.** With `-People` all of it is in the database, not in files. The ledger entry says that a sign-in stands behind it, when you proved it, and the hash of the whole proof. The proof itself is kept beside the ledger (for a ledger in a file: in `governance/private/proofs/`): the token, the
service's public key, a random part and the name of the claim that says who you are. It holds no name and no email, and is never in git. Entry, definition and proof are saved together or not at all.

**Check it later.** Press **Enter** in the window you started the app from. It reads the ledger, the definitions and the proofs from the database again and checks each. No other window can: the
database's password is only in that one's memory. For a ledger in a file, the command is `sign.py verify`.

| It says | What it means |
| --- | --- |
| Chain: intact | No line was changed, removed or put in between. Lines cut off at the end are only seen with an anchor, see below |
| Audit trail: 6 lines | Every entry has its line there. "Started and never finished" is a signature that was stopped halfway: nothing was signed |
| Anchor: none yet | Nothing would show that lines were cut off at the end. It says how many entries no anchor covers |
| Proofs: 3 checked, each against the key that was saved with it | The number depends on what you signed. A list signed together says how many sign-ins stand behind it. Under it is each sign-in service, a short fingerprint of its key, and how many proofs it is behind |
| not checked: whether this key really belongs to the sign-in service | This command uses no network, so it can't know. Compare the fingerprint with the keys that the service publishes |
| Proof missing | The entry's proof isn't there. That decision stops counting, and the check fails |
| Proof doesn't match | The file was changed in any part, belongs to something else, or uses the sign-in of another entry. The same |
| It says that it was signed before the person signed in for it | The entry's two times are the wrong way round. It stops counting, and the check fails. See "Two clocks" above |
| Proofs that no entry uses | A signature that was stopped halfway. Harmless, and never deleted |

## Who sees what

Only where people sign in. With git, and in every command, report and the ledger, all of it is there as before.

**Nobody sees a model that no setting gives them,** a Viewer and an Admin included. The setting is `access.models` in `governance/organization.yml`:

```yaml
access:
  models:
    - {match: "contoso-stores*", see: [cs-owners, cs-stores], sign: [cs-owners]}
    - {match: "svc:Sales Analytics / *", see: [cs-owners], sign: []}
```

| Part | What to write |
| --- | --- |
| `match` | A model file by its folder's name, in lower case with dashes. A scanned model as `svc:Workspace / Model`, or by its ID. `*` and `?` stand for anything |
| `see` | The groups or roles that may look at it, exactly as the sign-in service names them |
| `sign` | The ones that may also decide about it. They need `see` as well, and a role and a team that may decide: this setting never gives either |

- **When several lines match one model, every one of them has to let you in.** So a second line can only take access away, never add it, and their order doesn't matter.
- **A mistake stops the app at the start** and says where it is. A line that matches no model is a warning in the window, and so is a model that no line or more than one matches.
- **It is asked at every click,** on the service and not in the browser. If access is taken away, or the settings can't be read, the next click shows nothing. That is also so between
  Continue and Sign. A change of somebody's groups in the directory counts from their next sign-in, or their next proof.
- **A team can name a group:** `Supply team: [contoso-owner, "group:cs-supply"]` under `lineage.decisions.teams`.

**What you see when something is hidden.** Each screen says "This shows only what you have access to." It never says how much is missing. All counts are of what you see. The address of a
hidden table answers exactly like one that doesn't exist.

| Where | What it shows |
| --- | --- |
| A chain that passes through a hidden table | One box, "Something you don't have access to", and the last places you may know. The table keeps its real status |
| Used by | "Something you don't have access to uses it too." Without a name or a number |
| A decision that also changes or rests on something hidden | Its state, and on each button "Part of this is something you don't have access to, so you can't decide about it here." **You can't sign or withdraw it,** not even one you signed yourself before |
| What a person typed (reasons and explanations) | Shown when you see every table that the decision is about, and the text names nothing hidden. Otherwise a fixed sentence says that it isn't shown |

**Two known limits:**

1. **Typed text can still name something hidden.** The app looks for the names it knows: models, tables, reports and sources. It doesn't notice a name that is misspelled, a name that is a single common word (such as "Orders"),
   or a hidden table described in other words. So don't write in a reason what the readers of that table shouldn't know.
2. **Some warehouse table names are seen by everybody who may add a link.** Tables that no model reads belong to no model, so no line of `access.models` covers them. They stay in the list of tables to link to.

## Two people at once

With `-People`, the ledger is in PostgreSQL. Use a normal window for one person and a private window for the other: they share nothing.

**What the database promises.** The app may read and add, and nothing else. Changing or removing an entry is refused by PostgreSQL itself, not by our code. Each signature is one step: the entry,
its definition and its proof are all saved, or none is. Only one signature is saved at a time, and nobody waits longer than 5 seconds. Before each signature the app checks that the tables, triggers and rights
are exactly the ones it expects.

| What the page may say | What it means, and what to do |
| --- | --- |
| Someone signed this decision in the meantime. Nothing was signed for you | Somebody was first at the same table. Nothing of yours was saved. Read what it is now, and decide whether you still want to change it. A signature on another table doesn't stop yours |
| Couldn't save. Another program was writing to the ledger | Nothing was signed. Press **Check again** in a moment |
| Couldn't save. The ledger's database doesn't answer | Nothing was signed. The same |
| The ledger's database doesn't answer, so nobody can say what is signed now | No page shows old answers in its place. If it stays like this, stop the app and start it again. A practice copy starts empty |
| We don't know if this was signed | The answer got lost at the last step. Press **Look again**. The app never sends a signature twice |
| Nothing can be signed in this database | A table, trigger or right isn't what this version expects. It names which. Start the practice copy again |

| What the window may say at the start | What to do |
| --- | --- |
| Another program uses port 5433 | Stop that program. `docker ps` shows whether it is a container |
| A practice database from an earlier start is still there | If no other window uses it, run the command it gives |
| The PostgreSQL image isn't on this computer | Run the command it gives. The app never downloads an image itself |

## Audit trail

For an Admin only. It says what happened around the decisions, newest first: the time, what happened, the signer ID and the entry's short hash. Filter by kind and by date. The times and the days are the ones where you are;
the trail itself keeps UTC. It can only be read. For anybody else the
menu doesn't show it, and its address answers like one that doesn't exist.

**It records** signing in, being refused and signing out; proofs, accepted or refused; decisions signed, withdrawn or refused; asking for something you may not see; people who got a signer ID; anchors, backups,
restores and exports; publishing to a model and undoing it, with how many; and other settings than at the last start.

**It never holds** a name, an email, an address, a token, what somebody typed, or a model's or table's name. A refusal is one fixed word, never the message the person saw. Somebody without a signer ID, such as a Viewer,
is written as "Somebody without a signer ID", so the trail can't tell two Viewers or two Admins apart.

- **If it can't be written, nobody can sign in or sign,** and the page says so. Whoever is signed in can still read.
- **An entry and its line belong together.** In the database both are saved, or neither. In a file, the line comes first, with the hash the entry will have. If the program stops in between, `verify` says "started and never finished".
- **Nobody can fill it up.** The first refusal of a kind is written at once. More of the same kind are counted, and become one line every 10 minutes. The page says how many are being counted.
- **It isn't proof.** Only the ledger is. If they disagree, the ledger is right.
- **Only the web app writes to it when it refuses something.** A command such as `sign.py` records what it signed, and not what it refused.
- **It is kept for 365 days** (`retention.trail_days`). Nothing removes old lines by itself. The owner does, and one line says how many went:

```powershell
python scripts/ledger_care.py trail
```

Add `--remove-old` to remove them.

**Who can do what in the database.** The app writes as `cs_app`, which can add a line and can't read, change or remove one. The page reads as `cs_trail`, which can only read this one table.
**What that does and doesn't protect:** one program, the app, holds both passwords, in its memory. A mistake in one of its commands can't change or remove a line, and a screen's command can't show the trail by accident. But somebody who
takes over the whole program has both, so they could read the trail and add false lines. They still couldn't change or remove one. With a ledger in a file, the trail is a file too (`governance/private/trail.jsonl`): whoever can write to that folder can change it.

## Backups and anchors

**A backup** holds the ledger, the definitions, the proofs, the people, the audit trail and the anchors, all of one moment, even when somebody signs while it runs. It goes to `backups/ledger/`, which git ignores and the pre-commit hook refuses.
**It is private: it holds proofs and people.** Nothing copies it anywhere else. Keep a copy somewhere else yourself, such as an encrypted disk: a backup on this computer is lost with this computer.

**A restore never writes over anything.** It goes into a new or empty folder or database, and is only kept when every file is unchanged, the chain is intact, every definition and proof is there, and it isn't older than your last anchor.

**An anchor** is one line in `governance/ledger_anchors.jsonl`: how many entries there are, the newest hash, the fingerprints of the sign-in services' keys, and the date. It holds no name. You commit and push it, so that somebody else has it too.

| An anchor shows | It doesn't show |
| --- | --- |
| That an entry it covers was changed, or removed from the end | Anything about entries signed after it. `verify` says how many those are, so anchor often |
| That a backup is too old | Who signed. The proof does that |
| That a proof was made with another key than before | Whether that key really is the sign-in service's |

For this project's own ledger, which is a file, you run these yourself. First the backup, and a check that it can be restored:

```powershell
python scripts/ledger_care.py backup
```

```powershell
python scripts/ledger_care.py check
```

Then the anchor. Without `--write` it only shows it. Commit and push the file afterwards.

```powershell
python scripts/ledger_care.py anchor --write
```

`list` shows the backups and when each was last checked. `restore FOLDER --into NEW` puts one into a new folder. A practice copy's database is backed up with the key **B** in the window it runs in, and anchored with **A**: no other program has a password for it.

## Moving a ledger

A ledger in a file can move into PostgreSQL and back without changing a byte. **This project's ledger stays the file.** One command rehearses the move on a copy:

```powershell
python scripts/move_ledger.py rehearse
```

It starts a throwaway database, copies every entry, definition, proof and audit line into it in one step, compares, exports the file again, and goes back with one made-up entry added. Then it removes the database.
Your ledger file is opened for reading only, and no setting is changed.

It refuses a database that isn't empty, a ledger that doesn't verify, and a copy whose count, newest hash or file differs. If it is stopped halfway, the database is as empty as before, because everything is saved in one step.

## Coverage

| Part | What it says |
| --- | --- |
| Top | Whether this is a practice copy or the real project, and who is signing on this computer |
| Model, Status, Find | Which tables to show. Model files and scanned models are listed apart, and never counted together |
| The counts | How many tables have each status, and how many are accepted as an exception. An accepted table still needs attention |
| Stops at | The last known place, and why the trail ends there. A personal location is never named |
| Decision | What an owner signed about it: by an owner, accepted until a date, or signed but not counting now. Never who signed |

The numbers are the ones `scan_lineage.py --view` shows, from one reading. **Read again** works them out now. If that fails, the screen says why and takes
the old numbers down. "Couldn't check" always has its reason, and never counts as passed. A table's name opens its page, and going back finds Coverage as you left it.

## Map

A whole model, or everything one source feeds or one report uses, from left to right. Zoom with the buttons, and scroll with the mouse or the arrow keys.
**List** shows the same boxes and links as text, and a narrow window starts with it. A table's box opens its page. A model that couldn't be read has its
reason in place of a map.

## A table's page

Its own map, why it has its status, what uses it, what was decided, what to do, and what built it. **Decide** shows the three actions an owner has: add the
missing link, explain how it's loaded, or accept it as an exception. In a practice copy each one opens a form ("Sign a decision", below). One that can't be used says why:

- the core's own reason, when signing would be refused (the same check that `sign.py` makes);
- on the real project, that people don't sign in to it yet, or what is wrong with that. The core's own reason still comes first there, because `sign.py` would refuse too.

When nobody can sign on this computer, one line says so in place of those reasons.

For a table that couldn't be checked, **To do** gives the step for its reason, and only one Counterscribe acts on. When there is none, it says so.
A signed decision that needs a look, such as one that needs review, always comes first in To do. Where an owner can decide on this page, a line points to
**Decide**, which has the buttons. The lines for `organization.yml` are folded under **Settings that would also do it**: they are for whoever keeps that file.

When a link or an explanation is already signed and in use, its button says **Change the link** or **Change the explanation**. The form opens with what was
signed, and the confirm step says what the new one replaces.

## Sign a decision

In a practice copy, or on this project with real sign-in, in three steps.

1. **Fill in the form.** A link needs the tables it is filled from (1 to 10, of the same warehouse) and a note. An explanation needs what fills it, the kind of
   source and a team. An exception needs a reason and its last day. Name a team or a role, never a person. **Continue** checks it and writes nothing. Every
   problem is listed at once, and again beside its field. Correct a field and its problem goes.
2. **Read what would change.** The page shows exactly what is signed, and each table it touches, now and after. An exception leaves the table failed.
3. **Tick, type the table's name, and press Sign.** Until both are done, Sign says what is missing. Cancel goes back to the form with your text.

The table's page then says the new status. Coverage, Map and Decisions show it too.

| What the page may say | What it means |
| --- | --- |
| Nothing was signed, because the facts changed | It says what changed, such as "Its status was Broken chain when you checked, and is now Couldn't check." If only the ledger moved, it says that someone signed or withdrew something else in the meantime. Read the new facts, then tick and type again. The decision's own line on the page says what it is now, too |
| This check is more than 10 minutes old | Nothing was signed. Check again |
| This check was already used | A check works once. Nothing more was signed |
| Another program was writing to the ledger | Nothing was signed. Try again in a moment |
| We don't know if this was signed | The answer was lost. The app looks in the ledger by itself, and never sends it twice. If it can't look, press Look again |

## Withdraw a decision

In a practice copy, or on this project with real sign-in, on a table's page or on Decisions. Press **Withdraw** beside the decision, say why, and press **Continue**. The page shows what is taken back
and each table it touches, now and after. Tick, type the table's name, and press **Withdraw**. It has the same protection as signing, and the same messages. A
decision that no table's trail reaches any more asks for the place's name instead.

Whoever signed it, or anyone who may decide for that team today, can withdraw it. Nothing is erased: the ledger gains an entry with the reason, and Decisions
lists it under Withdrawn.

## Sign again

A decision that needs review, has ended, ends soon or was signed long ago has **Sign again**. It opens the form on the table's page with the old answers,
under "Sign this link again" (or this explanation, or this exception). An answer that no longer fits is marked, with why: a table that has left the warehouse,
a team that is gone, or a last day that must be later. When nothing needs to change, press **Continue** and sign the same words again: that says they are
still true.

## A five-minute demo

Use one practice copy for all of it:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_web.ps1 -Practice -WithExamples
```

Part A explains a gap. The table passes.

1. **Coverage:** pick the model **Contoso Sales** and the status **Needs attention**. Open **Customers**.
2. **Why, and who cares:** the trail stops at `dbo.Customer`, because nothing recorded fills it. The picture shows a table in another model that is at risk with it. An
   earlier link needs review, so it counts for nothing.
3. **Decide:** press **Explain how it's loaded**. Type "A nightly job loads new customers from the sales system", pick **scheduled job** and **Sales team**,
   and press **Continue**. (To show the checks, first type only "nightly".)
4. **Now and after:** both tables go from Broken chain to Declared source, by an owner. Tick, type **Customers**, and press **Sign**.
5. **See it:** the page says the new status. On **Coverage**, Customers has passed. On **Decisions**, the explanation is in use and "Needs review" is gone.

Part B accepts a gap for now. The table still fails, and that is the point.

1. **Coverage:** pick **Contoso Stores** and **Needs attention**. Open **Staff Uploads**.
2. **Why:** its data comes from a personal location, which is never named. It can't be linked or explained, and the two buttons say so.
3. **Decide:** press **Accept as an exception**. Type "The stores send this by hand until the new system starts", pick a day next month, and press **Continue**.
4. **Now and after:** Broken chain stays, with "accepted until" and the date. Tick, type **Staff Uploads**, and press **Sign**.
5. **See it:** on **Coverage** it still needs attention, and is counted as accepted. On **Decisions** it is in use, with its last day.

Part C takes a decision back. The gap opens again.

1. **Decisions:** find the link for `MART.PRICE_LIST`, under In use. Press **Withdraw**.
2. **Say why:** type "The pricing job now reads the supplier's file instead", and press **Continue**.
3. **Now and after:** Price List goes from Declared source, by an owner, to Broken chain. Tick, type **Price List**, and press **Withdraw**.
4. **See it:** the link is under Withdrawn, with its reason. On **Coverage**, Price List needs attention again.

Part D signs again what no longer fits. **Start a new practice copy first:** Part A already replaced this link.

1. **Decisions:** under Needs review, the link for `dbo.Customer` counts for nothing, because `staging.stg_customers` has left the warehouse. Press **Sign again**.
2. **The old answers:** the form opens on Customers' page, filled in. "1 answer no longer fits" says which.
3. **Correct it:** press **Remove** beside `staging.stg_customers`, find `landing.orders`, tick it, and press **Continue**.
4. **Sign:** tick, type **Customers**, and press **Sign**. Customers and Sales Customers are both Declared source, by an owner.

To start over, press Ctrl+C and start it again: every practice copy is new. For a link in place of Part A, press **Add the missing link** and find `landing.orders`.

## Decisions

Everything owners signed about a gap, with the ones to look at first: needs review, ends soon, please confirm, in use, couldn't be checked, ended, no longer
needed and withdrawn. A group with nothing in it isn't shown. Each says a role and a date, and never the signer's name. **Withdraw** and **Sign again** are beside
each one that allows them, in a practice copy. On this project they say why they can't be used: withdraw with `sign.py`.

## Descriptions

**Models** in the menu shows what each table, column and measure of a Power BI model means, and which ones nobody has described yet. It opens with the model that has the
most drafts to review. Each item is in one group: needs a description, has one that nobody signed here, signed and not in the model yet, signed and in the model, or needs a look.

An item's page shows what the model says now, the draft beside what it is based on, the checks, and what was sent to AI. A draft with nothing to cite is a **best guess**
and says so in the list and on the page.

A practice copy holds a second model, **FEC Practice**. It is this repo's public FEC model with the descriptions of ten items taken out, and with no metric ending and no metric link.
It starts without one draft. You ask AI for them, or write them yourself.

You see only the models you have access to. Anything else isn't listed or counted, and its address answers like one that doesn't exist. Names with a person in them aren't shown.
The real project is only read here.

### Ask AI for drafts

In a practice copy, for FEC Practice, by anybody with a role that signs and access to the model. AI only drafts: nothing is signed, and nothing in the model changes.

1. **See exactly what is sent.** It opens every word that would go out. Nothing is sent by looking.
2. **Ask AI for 10 drafts** asks once per table. Each draft appears in the list as soon as it is there, and you can go on reading. **Stop after this table** ends it. On an item's page, **Ask AI** asks for that one.
3. Read each draft before you sign it. Its page has what it is based on and what was sent for it.

AI gets names, types, formulas and public descriptions, and never data. The app itself never reaches AI and doesn't have its key. A program of its own does it (`scripts/practice_drafter.py`), which starts when somebody
first opens the list, takes five requests and no other, and ends with the app. Which AI is asked is set as for `draft_model.py`, and the page names it.

| The page says | What to do |
| --- | --- |
| Gemini is busy. Trying again in 30 seconds | Nothing. It tries three more times |
| Gemini is still busy | Wait a few minutes, then press **Ask for the rest** (or **Ask again**, when nothing was saved) |
| Gemini's limit is reached | The page says when to try again, if Gemini does: in a minute or so, or tomorrow when the limit for the day is used up. If Gemini doesn't say, the page says that. Wait a minute and try once more, and if it is the same, tomorrow |
| Gemini can't be reached | Check the internet connection, or press **Show drafts made earlier** |
| Gemini isn't an allowed AI provider here | An administrator adds it to `adapters.ai_providers` |
| Gemini doesn't accept this app's key, or there is none | An administrator puts the key in `.env` |
| Drafting stopped unexpectedly | Press **Ask for the rest**. What was saved is still there |
| AI is working on another request | Somebody else asked. Wait until it is done |

**Show drafts made earlier** appears only while AI can't be used. It brings in drafts that AI really made before. Each one says "Made earlier", by which AI and on which day, and so does a line above the list. A draft never loses that.

### Ask AI to change a draft

**Ask AI to change it…** beside a draft takes one sentence, at most 300 characters: what should be different. You then see the old and the new wording side by side, and keep one. Until then nothing changed.

- It changes the wording, not the facts. A new wording with a figure that no source has can't be kept. Words that only your request says are marked as yours and not from a source, and words that nobody said are pointed out.
- If what you typed seems to name a person, or has an email address or a phone number in it, nothing is sent, and what you typed is written nowhere, not in the log below either. Your text stays in the box.
- What you typed isn't in git, in the ledger, in the draft or in the audit trail, which says only that somebody asked. It is in one place: this computer's own log of everything sent to AI (`governance/ai_gateway_log.jsonl`), which git ignores.

### Write it yourself

An item without a draft, or with a rejected one, has **Write it myself** beside **Ask AI**. Your text goes through the same checks. It says "Written by a person" in the list, on its page and when it is signed, and it cites no source. It never counts as
a best guess and never names an AI. The ledger entry says "written by a person, no AI and no source".

### Change or reject a draft

In a practice copy, for FEC Practice, by anybody with a role that signs and access to the model.

- **Change the wording** opens the draft in a box. What you save stays beside AI's first words, and everybody sees that a person changed it. Nothing is signed yet. Text that seems to name a person isn't saved.
  Text that fails a check is saved, and can't be signed until it passes.
- **Reject** asks why. The reason is kept and shown with the item. The draft is gone from the list of what can be signed, and the page offers **Ask AI** and **Write it myself**.
- If somebody else changed the draft while you read it, nothing of yours is written over theirs. You see the new one, and what you typed stays in the box.

### Sign one, or several at once

Only the owner of the model signs its descriptions. A signature changes nothing in the model yet.

- **One:** press **Sign it** on its page. A best guess first needs your tick that you checked it. Read it once more, now and after, tick, and press the button.
- **Several:** press **Sign several at once** above the list. The ready ones are picked already. A best guess is never picked for you: tick it by name. What can't be signed is listed under "Left out", with why.
  Then read every text in full, tick, and press the button. It takes at most 50 (`signing.bulk.max_items`), and the role has to be in `signing.bulk.roles`.

With `-People` you sign in again. **One sign-in covers exactly the list you read,** in that order. Each description gets its own entry, and all of them share the one proof.

**All or nothing.** If one of them changed, was signed by somebody else, or can't be signed any more, none is signed. The page names each one with its table and says why. The name leads to it in the list, where it has a border and the word "Changed",
with the old and the new wording. You read it again and prove it again. The same happens when a draft changed while you were still picking.

**Later,** `verify` checks the whole list against its proof. If one entry is taken away, added or changed, the others fail as well, because the proof no longer fits the list. Without the proof, none of them counts.

### Publish to the model

A signature alone changes nothing in Power BI. **Publish** in the menu writes what is signed into the model file, and says in brackets how many signed descriptions wait for it. Only FEC Practice in a practice copy can be
written to, and only by its owner. Nobody signs in again for it: each text was proved when it was signed, and publishing can't change a word.

1. **Look.** Every description is listed, as the model has it now and as it will be. What can't go is under "Left out", with why. Nothing else changes: no formula, name or data, and not the ledger.
2. **Publish.** The button writes exactly this list, once, for ten minutes. If anything is different by then, nothing at all is written, and the page says what to do.
3. **Read the result.** The page reads the file back and says whether it holds each signed text, word for word.
4. **Undo in the model…** shows what goes back, and asks once more. The file is then the same as before, byte for byte. No signature changes. What you took out doesn't go in again by itself, and the menu doesn't count it: press **Put them on the list again**.

| The page says | What to do |
| --- | --- |
| Power BI Desktop is running | Close it, then press **Check again**. Desktop would write its own version over the file |
| Nothing was published. The model changed since you looked | The list below was read again already. Read it, then publish. What is new or different on it is marked, and what isn't on it any more is named. If it couldn't be read again, there is no button until it is |
| Somebody signed or withdrew something since you looked | The same |
| Changed since it was signed | Open the description and sign it again. The others can go |
| Somebody changed the model file since it was published | It can't be undone from here any more, because that would also undo the other change |
| Only some were written | Another program held the file. What is done stays done: publish the rest, or undo it |
| We don't know if this was written | The answer never came. Press **Look in the model**. Nothing is sent a second time |

## Times

Every time is kept in UTC. `display.time_zone` in `governance/organization.yml` says how the screens show it:

- `local` (the start): each person's own time zone. Two people in two countries read another clock time for the same moment, and near midnight another day.
- A name such as `America/New_York`: the same for everybody. An unknown name is refused when the settings are checked, with the nearest known one.

A signature, a decision and the audit trail show the zone beside the time. Everything else shows the time alone. Reload the page after you change the setting. A practice copy takes the setting from the last commit.

Two things don't follow it. The last day of an exception goes by the date of the computer the app runs on. And a sentence that names the day of a signature, such as "the link signed on 2026-12-26", has the day that computer wrote.
Commands and the Status screen aren't changed.

## When something is wrong

If a settings file can't be read, the screen names the file and the line. The parser's own words are folded under "Technical details", and left out when
they could repeat something from the file.

## What keeps it on your computer

- It listens on 127.0.0.1 only. The address is fixed in the code, with no option for it.
- It refuses a request that names another address or comes from another site.
- Where people sign in, Sign and Withdraw also need a proof: a new sign-in by the same person, for that very decision or exactly that list, used once.
- Two calls write a decision, one for Sign and one for Withdraw. For descriptions, one signs, one publishes and one undoes that. The others change, reject or write a draft, ask AI for one, or keep a new wording: none of those signs anything. All of them work only in a practice copy that this same start of the app made. Anywhere else the app refuses them before looking at them, whatever the browser sends.
- Each needs a check that works once, for 10 minutes, for that one decision. A check made for signing can't withdraw. Everything is worked out again at the last press, and any difference stops it.
- Its pages load nothing from the internet, and nothing is kept in the browser's cache.
- It doesn't log what you ask for, and an error never repeats what you typed.
- An address holds a short code for a table, never its name, so no name lands in the browser's history.
- Every name and every typed word is shown as text, so none of it can run.
- It starts only on pages built from the source you have.
- It loads nothing from the AI side. In a practice copy it can ask the drafter program for drafts, and that program is the only one that reaches AI. On the real project there is no such program.


Where people sign in:

- Every address is refused unless somebody with a role asks. Only the page itself, signing in and signing out are open.
- The browser holds a random number, in a cookie that no script can read and no other site can use. It never gets a token.
- A token is believed only when its signature, algorithm, service, app, times and one-time numbers are all right. It is fetched by the app itself, from one host.
- No token, code, secret or name is in a log, an error, an address or the browser's storage. The list of people holds no names, and git ignores it.
- **One gap:** a browser sends a cookie for 127.0.0.1 to every port on it, so another local server you open could read screens as you. It can't sign.

Twenty safety checks prove these on every run.

**It can't tell a person from a program.** Another program on this computer, or an AI that controls the browser, could tick, type and press Sign or Withdraw. A proof stops that,
as long as only you can sign in: a password that the browser fills in by itself is no help. So the real project is only read here until people sign in to it at a service elsewhere.

## Real sign-in

People can sign in to this project itself, at a sign-in service that speaks OpenID Connect and doesn't run on this computer. Then they sign lineage decisions here, each with a new sign-in, **into the real ledger, for good**. Everything else is still
signed with `sign.py`. [A guide for one such service](setup/sign-in-auth0.md) has every step.

**What has to be there.** No single one opens it. While something is missing, one page says what, and nothing else is shown:

- `adapters.web_identity: sso`;
- `sign_in`: the service's address with https, this app's name there, and which role gives which role here;
- the secret, as `COUNTERSIGN_OIDC_SECRET` in `.env`. It is never read in CI or offline mode;
- for each person, a line in `access.models` for what they may see.

**Three commands, in this order.** A person runs them, with the app stopped:

| Command | What it does |
| --- | --- |
| `python scripts/check_sign_in.py` | You sign in twice. It says whether the service can be used, and what to change when it can't. It signs nothing and saves no token |
| `python scripts/link_sign_in.py YOUR-SIGNER-ID` | Gives your sign-in the signer ID you have already. It shows both sides first, and never compares names or addresses |
| `run_web.ps1` | Starts the app, on port 8511 |

**When the service dates its tokens early,** the check measures by how much. `sign_in.fresh.early_token_seconds` allows it, up to 600 seconds. The number is saved inside each proof, so `sign.py verify` never needs the setting: an old proof still verifies when
you change the number or the service.

**Certificates.** On Windows, the service's certificate is checked against the computer's ROOT and CA stores, without expired ones. A file named in `SSL_CERT_FILE` isn't used there.

**When the service is down,** whoever is signed in can still read and sign out. Nobody can sign, and the page says why.

**`signing.require_sign_in: true`** makes `sign.py sign` and `revoke` refuse, so nobody signs without a proof. It is `false` here, because only lineage decisions have a screen.

**A practice copy and this project can't be mixed up.** They have different ports (8510 and 8511) and different cookies, a proof counts only from the service in the settings, and only a practice copy has the yellow banner.

**What no program here can check:** that you used a passkey, and that the service really runs somewhere else, when a virtual machine or a tunnel on this computer answers for it.

**Never commit** your `sign_in` values, `web_identity: sso`, or lines of `access.models` and `lineage.decisions` that name real people. The safety checks fail while `web_identity` isn't `none`: set it back before a full pipeline run.
Your `sign_in` values may stay in your own copy: one check reads that block as it is staged or committed, and fails when it names the service from the guide there.

## Colors and accessibility

Every color is in `lineage_draw.PALETTE`, once. After a change there, run `python scripts/build_web.py --generate`. A status always has an icon and its words. Tests check
every text color's contrast, the keyboard order, a narrow window, 400% zoom, and each state with axe-core. Nobody has done a full check by hand with a screen reader yet, so
this makes no claim of WCAG AA. [The checklist for it](web_app_accessibility.md) uses Narrator, which is part of Windows.

## To test by hand

Everything that needs a person, in one place: signing in, proving it, two people, who sees what, the audit trail, a recovery drill and the move. It needs Docker, 3 GB of free memory, and OpenMetadata stopped. Do them in this order, in one run.

```powershell
powershell -ExecutionPolicy Bypass -File .\run_web.ps1 -Practice -WithExamples -People
```

**A. Signing in**

1. **Look before you sign in.** Open http://127.0.0.1:8510. You see "Sign in" and no menu.
2. **Sign in as owner.** You come back to Coverage. The top says "Signing as: Contoso Owner, Business Owner".
3. **Sign out.** Keycloak asks "Do you want to log out?". Confirm. You see "You are signed out."
4. **Sign in as visitor.** You see "You don't have access. Ask your administrator.", their name and Sign out, and nothing else.

**B. Proving it's you**

1. **Sign in as owner.** On Coverage, pick **Contoso Stores** and open **Postcodes**. Press **Explain how it's loaded**, type "The stores send these files every week", type **file upload**, pick **Stores team**,
   and press **Continue**. Tick, type **Postcodes**, press **Prove it's me and sign**, and sign in again. The page says Signed.
2. **Cancel one.** Open **Staff Uploads**, accept it as an exception, and press **Prove it's me and sign**. On the sign-in page, press the browser's Back button. The form is still filled in.
3. **Take it back.** On Postcodes, press **Withdraw**, give a reason and prove it again.
4. **Choose a role.** Sign out, sign in as **analyst**, and open **Footfall**. The form asks for a role. On Staff Uploads it doesn't, because only a Product Owner may accept an exception.
5. **Try the Viewer.** Sign out and sign in as **viewer**. Every button says why it can't be used.

**C. Two people**

1. **Two windows.** Open the address in a normal window and sign in as **owner**. Open it in a private window and sign in as **analyst**.
2. **The same table.** In both, open **Contoso Stores**, **Postcodes**, press **Explain how it's loaded**, fill it in for the **Stores team** (the analyst also picks a role under **Sign as**), press **Continue**, tick, and type **Postcodes**.
3. **Both prove it.** In both, press **Prove it's me and sign**, so that both are at the sign-in page. Sign in as owner first: it says Signed. Then as analyst: "Someone signed this decision in the meantime. Nothing was signed for you," and then what changed.
4. **Different tables.** As owner, accept **Staff Uploads** as an exception, up to the sign-in page. As analyst, change the explanation of **Postcodes** and sign it. Then finish as owner. Both are signed.
5. **Check the ledger.** Press Enter in the window you started the app from. It says the chain is intact.

**D. Who sees what**

1. **Owner.** Sign in as **owner**. Coverage lists every model. On Map, pick **Contoso Stores** and remember it. No line says that something is left out.
2. **Analyst.** In the private window, sign in as **analyst**. Coverage lists **Contoso Stores** and nothing else, and says "This shows only what you have access to." On Map, only that model and what feeds or uses it can be picked.
3. **A hidden address.** As owner, open **Contoso Supply**, **Supplier Scorecard**, and copy its address into the analyst's window. It says "This table isn't here". Change a few letters at the end of the address: the same words.
4. **Something hidden in a chain.** Sign out and sign in as **product**. Open **Sales Customers**. The map has a dotted box, "Something you don't have access to". Under Decide, no button works, and each says "Part of this is something you don't have access to".
5. **Decisions.** Still as product, open Decisions. The number in the menu is smaller than the owner's, and no decision names a table of another model.
6. **No models.** Sign in as **admin**. Coverage, Map and Decisions each say "You don't have access to any models yet. Ask your administrator."
7. **Viewer.** Sign in as **viewer**. Two models are listed. You can open everything in them, and no button signs.

**E. The audit trail**

1. **As admin.** Sign in as **admin** and open **Audit trail**. You see what you did above, newest first, with signer IDs and no names.
2. **Filter.** Pick **Decisions**. Compare the newest short hash with the one that Enter shows in the window you started the app from.
3. **As owner.** Sign in as **owner**. The menu has no Audit trail. Type `#/trail` at the end of the address: you get Coverage.

**F. Recovery drill**

1. **Sign something** as owner, for example the explanation of **Postcodes**, and remember the short hash on the audit trail.
2. **Anchor and back up.** In the window you started the app from, press **A**, then **B**. It says how many entries, and which folder.
3. **Lose the copy.** Press Ctrl+C. The database and the practice copy are gone.
4. **Check the backup.** `python scripts/ledger_care.py check` restores the newest one in a throwaway database. It ends with "It can be restored."
5. **Restore it.** Start again with the folder from step 2:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_web.ps1 -Practice -People -Restore backups\ledger\FOLDER
```

6. **See the signature again.** Sign in as owner and open **Postcodes**. It is signed as before. Press Enter in the window: the chain is intact, and the anchor matches. As admin, the trail ends with "Restored a backup" and your new sign-ins.

**G. Rehearse the move.** Run `python scripts/move_ledger.py rehearse`. It says 114 entries twice, and ends with "The real ledger file is as it was".

**H. Stop.** Press Ctrl+C in the window you started the app from. It says that Keycloak, the database and the practice copy are gone.

The check with only the keyboard and with Narrator has a page of its own: [web_app_accessibility.md](web_app_accessibility.md).
