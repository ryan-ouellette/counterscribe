# Plan: draft, review, sign and publish on screens, with a first Admin section

Written 2027-01-01. **Approved 2027-01-01 with your five changes,** which are worked in below. **Commits 1 to 3 are built.** It follows `docs/plans/platform.md` (finished).

**Your changes:** changing access is the last thing to cut, and not without asking you. People in Auth0 are a commit of their own, the last one, and optional. They need a second free Auth0 account. Renewing the two OpenMetadata tokens is one of your steps. And two commits share one
review and one full pipeline run.

## The short version

You can show the whole story in about ten minutes, on screens, without typing a command:

1. An Admin gives the owner's group access to one model. The owner sees it at the next click.
2. The owner sees 10 items without a description, asks AI for drafts, and sees what was sent and what each draft rests on.
3. The owner edits one, rejects one, signs one, and then signs the rest at once with **one** new sign-in.
4. The owner publishes to the model file and to OpenMetadata, sees both, and undoes it.

It runs in a **practice copy**, on a copy of the FEC model called **FEC Practice** with 10 descriptions taken out. Your real ledger, your real model and your six real metrics aren't touched. The screens call the code that the commands call.

**The ledger's format does not change.** No new field and no new schema number, and all 114 entries stay valid. The ledger already accepts one proof for a whole batch (`ledger.entry_problems`). What is missing is a proof that *names* the whole batch. That is a change to the proof, not to the ledger (question 3).

**Three things to know before you decide:**

- **Only metrics reach the catalog,** as you thought. Of the 10 descriptions, three belong to measures with a metric, so three can arrive. Table and column descriptions stay in the model, and the screen says so (question 4).
- **The catalog text needs a signature of its own.** Today's rule is that an entry copies a description that is *already* signed. So there are two signing moments: the descriptions, then the three catalog texts.
- **Your Auth0 idea works, in a second free account with a tenant of its own.** It saves the memory that Keycloak takes, so one demo can show sign-in, the Admin and the catalog together. That is commit 7, and it can wait until after January. Without it the demo is in two parts (section 10).

**Time:** six commits fit before January 16 if your own steps (section 9) are done on time. If something has to go, it is the Overview first. Changing access stays (section 8).

## 1. What you decided

All 14 are approved, number 9 as changed.

| # | Decision | Approved |
| --- | --- | --- |
| 1 | Which project the demo runs on | **A practice copy with "FEC Practice".** The real project shows the Descriptions screen too, to read only |
| 2 | The practice permission covers more than lineage decisions | **Yes, with the exact limit in question 2** |
| 3 | AI may draft for a practice copy. Today "a copy calls no AI" | **Yes, for FEC Practice only,** through a separate program and the same gateway |
| 4 | One proof for a batch, which then signs **all of it or nothing** | **Yes** |
| 5 | Two signing moments, descriptions and then catalog texts | **Keep the rule.** It costs about 20 seconds in the demo |
| 6 | Three practice metrics in your OpenMetadata, which a demo may change and nothing else may | **Yes: MET-9001 to MET-9003,** made by you once |
| 7 | A second program may load the catalog's write client, for those three metrics only | **Yes.** The web app never gets a token |
| 8 | Who may publish | **The model's owner, in a role that signs.** No new role. No new sign-in, but a look at every change first |
| 9 | Made-up people in Auth0 | **A second free account, with a tenant of its own.** Your real tenant stays untouched. Commit 7, optional |
| 10 | Changing access: where, and how safely | **In a practice copy only, with a new sign-in.** Nobody can give access to themselves |
| 11 | An Admin sees the names of **all** models and groups on the Access screen, and nothing else about them | **Yes.** They can't give access to something they can't name |
| 12 | Two new fields in the audit trail: a number, and a short mark for a model | **Yes.** Still no names |
| 13 | Drafts that AI really made earlier are committed, for a demo without internet | **Yes,** always shown with their date and "made earlier" |
| 14 | The CLAUDE.md lines in section 7 | **Yes,** each in the commit that needs it |

## 2. The ten questions

### Question 1. How drafting starts from a screen

**Today.** `draft_model.py` does it in a terminal, one request per table, 12 seconds apart (`requests_per_minute: 5`). The web app may not import `ai_gateway`, `draft_model` or anything else on the AI side, and a safety check proves it. The gateway reads the allowed providers from **this repo's** `organization.yml` on every call, whatever project it drafts for.

| Option | For and against |
| --- | --- |
| The web app imports the drafter | Least work. Breaks the rule you want to keep |
| A folder with job files that another program watches | Survives a restart. Needs cleaning up, locking, and a second program that somebody has to start |
| **A program of its own, started by the app, that answers over a pipe** | We have this already: `practice_database.py` works this way. It ends when the app ends |

**Recommendation: the third.** `scripts/practice_drafter.py` starts with the practice copy.

- The web app can send it three things only: *draft these items*, *how far are you* and *stop after this request*. A request is a model's key and item IDs: no text, no provider and no setting.
- It checks for itself that the model is FEC Practice, then calls the functions `draft_model.py` calls. Gateway, providers, levels, detectors and both logs are unchanged.
- It writes unsigned drafts and nothing else. It can't load anything that signs or publishes.
- The AI's key stays in that program.
- The provider is chosen as in the command (Gemini today). The screen names it. There is no choice on the screen yet.

**What was sent.** The gateway's log holds counts only, so there is nothing to show from it. The drafter will save the text that the gateway released beside each draft, in the git-ignored `drafts/`. It is public text about a public model.

**What the screen says.** Each line of text comes from the service:

| When | Words |
| --- | --- |
| Working | "Asking Gemini about Independent Expenditures: 8 items. 1 of 2 tables." Finished drafts appear at once. You can go on reviewing |
| Busy (HTTP 503) | "Gemini is busy. Trying again in 30 seconds." After three more tries: "Gemini is still busy. 8 drafts are saved, 2 items are left." |
| Over its limit (HTTP 429) | "Gemini's limit is reached, so this stopped. 8 drafts are saved, 2 items are left. **Ask for the rest** carries on." |
| Unreachable | "Gemini can't be reached. Nothing was drafted." Then the button below |
| Provider not allowed | "Gemini isn't an allowed AI provider here. An administrator can change that in the settings." |
| The drafter stopped | "Drafting stopped unexpectedly. What was saved is still here." |

**Without internet.** A button, **Show drafts made earlier**, appears only when AI can't be used. It copies in drafts that Gemini really made in a rehearsal. Each one says "Made earlier: Gemini, 12 Jan 2027. Not asked now." The page says so above the list too. That line comes from the draft's own date, and nothing plays at being live. They go through the same checks: if an item changed since, its draft is out of date and can't be signed.

Until that rehearsal (section 9), commit 1 uses the drafts Gemini made for the real FEC model on December 15 and 22. They are in the committed draft log already, and cover 8 of the 10 items. The page says which model they were made for.

**Cost:** one program of about 250 lines, one hook in the gateway for "waiting 30 seconds", and about 40 tests. Commit 4.

### Question 2. Which project the demo runs on

**Today.** All 45 FEC items are signed and in the model. A practice copy has the three Contoso models, an empty ledger and made-up signers.

| | The real project | Contoso in a practice copy | **A copy of FEC in a practice copy** |
| --- | --- | --- | --- |
| Something to draft | Nothing, unless you make up a need | 12 items | 10 items, chosen |
| What drafts rest on | dbt, `reference/` | Almost nothing: mostly best guesses | **dbt and `reference/`, as in real life** |
| Your ledger | Made-up needs in it for good | Untouched | **Untouched** |
| Metrics in OpenMetadata | Your real ones | None | Three practice ones |

**Recommendation: the copy of FEC.** The practice copy maker takes the FEC model from the last commit and changes only this:

- It is called `FEC Practice`, so its key is `fec-practice` and nothing mistakes it for `fec`.
- The owner is the made-up `contoso-owner`, and its level is public, as the real one.
- The metric endings and link annotations are taken out. They name your real metrics.
- **Ten descriptions are taken out.** When AI drafted them on December 15, four were best guesses, so the demo should show both kinds:

| Table | Items | Then |
| --- | --- | --- |
| Independent Expenditures | measures *Total Independent Expenditures*, *Candidates Targeted*, *Share of Spending Opposing* | These three have a practice metric. The first and second weren't drafted by AI that day |
| | columns `support_oppose`, `amount` | Based on dbt and `reference/` |
| | columns `purpose`, `payee_name`, `transaction_id` | Best guess |
| Committees | column `interest_group` | Based on dbt |
| | column `party_code` | Best guess |

Two tables means two requests. AI may answer differently next time, so the script doesn't count on four.

**One catch I found.** The dbt files name you as owner, and a practice copy refuses to open when any file names a real signer. That check stays. Instead, a small `fixtures/practice/fec_manifest.json` holds what drafting needs (names, descriptions, levels) and no owner. The Contoso models have such a file already. A test compares it with the real dbt project, so it can't go stale unseen.

**The exact new limit of the practice permission.** Today: "it covers lineage decisions only". New:

> In a practice copy that this process made, a made-up person may also sign Power BI descriptions of `fec-practice`, and the description of the practice metrics MET-9001 to MET-9003. They may write signed descriptions into the model files inside that copy. The permission never covers dbt items, metric links, filing reviews, new metrics, stand-in build results, the made-up catalog, or anything outside the copy.

It stays in the process's memory. No setting, file or variable can give it.

**On the real project** the Descriptions screen reads only: all 45 show "signed and in the model". Draft, sign and publish are shown there, disabled, with the reason.

**Cost:** the copy maker, two fixture files, about 20 tests. Commit 1.

### Question 3. One proof for several signatures

**Today.** The sign-in service puts a number (the nonce) into its token. That number is a hash of the decision: action, item, fingerprint, reason, signer, role and end date. `signing._proof_holds` refuses a proof when more than one entry is written, and `commit_batch` takes none. But the ledger's format is ready: entries with the same `batch_id` may share `identity`, `proved_at` and `proof`.

**Recommendation.** For a batch, the number is a hash of the **whole list, in order**: those same fields for every entry, how many there are, and which ones were added back by hand.

| | A single signature | A batch of 8 |
| --- | --- | --- |
| What the person proves | "I sign this text for this item" | "I sign these 8 texts for these 8 items" |
| What each entry holds | Its item, its fingerprint, `proved_at`, `proof` | The same, each its own item and fingerprint. `proved_at`, `proof`, `batch_id` and `batch_size` are the same in all 8 |
| What is kept beside the ledger | One proof | One proof |
| The check later (`sign.py verify`) | The proof against the entry | The proof against **all 8 together**. Take one away, add one or change one, and all 8 fail |

- **All or nothing.** `sign.py --batch` drops an item that changed meanwhile and signs the rest. With a proof that would be wrong: the person proved a list of 8. So the screen signs all 8 or none, says which item changed, and asks for a new proof. The command keeps working as now.
- `signing.bulk` still decides who may: at most 50 items, and Business Owner only in the demo. Best guesses and warnings are left out until each is ticked by name, as today.
- A proof for a batch can't be used for one item, nor the other way round. The two hashes start differently.

**What is kept beside the ledger: backup, restore and the move to a database.** You asked whether one of them expects one entry per proof. **One does: the restore.** It counts the *entries* whose proof holds and compares that with the number of proof *files* in the backup. A batch of 3 has one file, so a good backup
would be refused with "3 proofs, and 1 when the backup was made". Nothing would be lost, but you couldn't restore it. Both kinds of ledger share that line (`backups._hold`).

| | With one proof for several entries |
| --- | --- |
| Making a backup | Right: it copies and counts files, or rows |
| **Restoring one** | **Wrong today.** Commit 2 makes it count each proof once |
| Moving to a database and back | Right: it compares each proof by its name and bytes |
| The anchor | Right: it keeps the keys the proofs were made with, each once |
| `sign.py verify` | It counts entries, which is right, and will say how many sign-ins that were |

Tests: a batch is backed up, restored, moved and anchored, in both kinds of ledger.

**Cost:** about 120 lines in `proofs.py` and `signing.py`, which are the most sensitive files we have, and about 25 tests. Commit 2.

### Question 4. What really reaches the catalog

**Today,** exactly this can be written to OpenMetadata, each only after a signature:

| Text | Can arrive? |
| --- | --- |
| A metric's description, from a signed measure or typed | **Yes** |
| Its exclusion rules, numerator, denominator and data source | Yes, by command |
| A new metric made from a measure | Yes, by command |
| A table's or a column's description | **No.** OpenMetadata has places for them, but none of our seven approved calls writes there |
| A status, an owner, a name | Never |

| Option | |
| --- | --- |
| Add calls for table and column descriptions | New calls, new rights for the bot, a new kind of signed item. Not by January 16, and worth a plan of its own |
| **Descriptions of measures that have a metric** | What works today |

**Recommendation: the second.** Three metrics get their measure's signed description. A measure and a metric are matched by exact name, with the rule that metric links use now. The person sees both names side by side, and their signature on the catalog text covers that pair.

**What the screen says about the rest:** "6 of these descriptions go to the model only. The catalog takes descriptions for metrics, and these are tables and columns." When a measure has no metric: "No metric in the catalog has this name."

Not in this demo: signing metric links, and the line "Metric: ... (MET-9001)" under a description in the model. Both work by command.

### Question 5. A practice copy and your one real OpenMetadata

**Today.** Your catalog holds MET-0001 to MET-0006, signed for real. A demo that wrote to those would change them, and the real project would show "changed in the catalog".

| Option | |
| --- | --- |
| Write to the real metrics and undo | One failed undo leaves your real metrics wrong. **No** |
| A second OpenMetadata | 5.7 GB more memory. **No** |
| **Three metrics that exist only for practice** | Nothing real is ever in reach |

**Recommendation.** You make **MET-9001, MET-9002 and MET-9003** once, by hand, with a start text, for a model `fec-practice`. I write the exact steps. Then:

- **Who presses Publish:** the made-up owner, so you, in that person's window.
- **Which token:** your reader and writer bots' tokens, from `.env`. Only a second small program reads them, `scripts/practice_catalog.py`. It is started like the drafter and is the only thing that talks to the catalog. Neither the web app nor the browser ever gets a token, and no answer or error names one.
- **What keeps it to three metrics:** that program refuses any write to a metric whose ID isn't one of the three, or that the catalog lists for any model other than `fec-practice`. It reads the metric again right before each write to decide. It can't make a metric. The writer bot itself has rights on every metric, so this limit is in our code, not in OpenMetadata.
- **When a token has run out,** it says so: "The catalog's reading token ran out on January 20. Make a new one in OpenMetadata and put it in `.env`. Nothing was written." It also warns from 7 days before. A token holds its own end date, so this needs no call. It never shows any of the token.
- **The rules stay in one place.** `catalog_writes.run` already hands each read and write to a "target". Here the target passes them on to that program.
- **Putting it back:** **Undo** on the screen, which is a step of the demo. If it is forgotten, or the app was closed first, the three metrics keep the demo's text. That harms nothing real, and the guide has the three start texts to paste back. The window you started from says so when it closes.

**What you will notice in the real project:** a catalog read counts three more metrics, and one model that isn't in your settings. Nothing is signed for them there. OpenMetadata marks a new metric Approved by itself, so after a write the screen says "nobody has approved the new text in the catalog".

### Question 6. Who may publish

**Today** only the model's owner writes to a model, and a catalog entry is written by whoever signed it or owns its model.

**I agree with you: no new role.** Publish needs all of this: the model's owner, a role that signs, and "may sign" for the model in the access rules. An Admin or a Viewer can't.

**No new sign-in either.** Every text that goes out was proved when it was signed, and publishing can't change a word of it. What it needs is a clear look: the button reads **Publish 9 descriptions and 3 metrics**, and it works once, for exactly the list on the screen, for ten minutes. If you open this on the real project one day, look at it again. I would ask for a new sign-in there.

### Question 7. Publish halfway

The model goes first, then the catalog, one metric after the other. **Each place has its own result, and one never undoes the other.** What is done stays done and is listed.

| What happened | What the person sees | How they carry on |
| --- | --- | --- |
| Power BI Desktop is open | Before anything is written: "Power BI Desktop is running. Close it, then press **Check again**." | Close it. The catalog waits too, so there is one clear state |
| A text changed since it was signed | That item is left out: "Changed since it was signed. Sign it again." | Sign it again. The others can go |
| The model file changed since the list was shown | "The model changed since you looked. Nothing was written to it." | **Look again** |
| The model is written, the catalog doesn't answer | "**Model: 9 written. Catalog: not written,** OpenMetadata doesn't answer." | **Try the catalog again.** The model isn't written twice |
| One metric changed in the catalog meanwhile | "MET-9002 was changed in the catalog since you looked. It was left alone." | Look again, for that one |
| The catalog was sent a text and gave no clear answer | "Not known. The metric couldn't be read back." | **Read the catalog.** It is never sent twice |
| The app was closed in the middle | After a start with the same copy there is nothing to show: a practice copy is gone when it closes | Model: gone with the copy. Catalog: the three start texts |

### Question 8. Two people on one draft

**Recommendation: compare, don't lock.** Each page holds a hash of the draft it showed. Editing, rejecting and signing send it back, and when the draft is another one by now, nothing is saved: "Somebody changed this draft since you opened it. Here is the new one." What the person had typed stays in the box. Lineage decisions work the same way today.

A draft whose facts changed is found by checks that exist already: the item changed in the model, a cited text changed, or the AI's citation isn't what was sent. The page says which, and offers a new draft. It can't be signed.

Editing needs one new function in the core. Today you edit the draft's file by hand. Rejecting needs a small change, because its log line wants a git name that somebody who signed in doesn't have. It will hold the signer ID only.

### Question 9. Who sees what

Everything here belongs to **one model**, which makes the rule short: whoever can't see the model gets the answer for an address that doesn't exist. That covers items, drafts, evidence, what was sent, the publish list, its results, undo, and the drafter's progress.

- Every number is counted **after** hidden models are taken out.
- Only one drafting job runs at a time. Somebody else sees "AI is working on another request", without a model, a person or a number.
- Errors use fixed words. The name of a hidden model is in none of them.
- To ask for drafts, edit, reject or sign, a person needs "may sign" for the model. To look, "may see" is enough.
- The Access screen is the one exception: an Admin sees model names there (section 4).

### Question 10. Memory

My estimate. Only the OpenMetadata and container numbers were measured before:

| | Auth0 people, with the catalog (**the demo with commit 7**) | Keycloak people, no catalog | No sign-in, with the catalog |
| --- | --- | --- | --- |
| OpenMetadata | 5.7 GB | | 5.7 GB |
| Keycloak | | 1 GB | |
| PostgreSQL | 0.25 GB | 0.25 GB | |
| The app and its two programs | 0.5 GB | 0.5 GB | 0.5 GB |
| Three browser windows | 1.5 GB | 1.5 GB | 0.5 GB |
| Windows and the rest | 4 GB | 4 GB | 4 GB |
| **Together, of 16 GB** | **about 12 GB** | about 7.3 GB | about 10.7 GB |
| **Shows** | Everything | Sign-in, Admin, drafts, signing, the model | Drafts, signing, model and catalog. No sign-in, no Admin |
| Needs internet | Yes | Only for live AI | Only for live AI |

**With commit 7 the demo uses the first. Without it, the second and then the third.** The first is the better one. It shows a real sign-in at an outside service, and a new one for each signature. Close everything else first. Power BI Desktop has to be closed anyway.

## 3. Made-up people in Auth0

**Today** the app in a practice copy takes its people from Keycloak. The code that signs people in doesn't care which service it is, so this is settings, a secret and a setup guide.

**This is commit 7, and optional.** Commits 1 to 6 use Keycloak.

**Decided: a second free account, with a tenant of its own,** for example "counterscribe-practice", with an application for `http://127.0.0.1:8510/auth/callback`. Auth0's free plan allows one tenant per account. Its staff say that a second free account is the way to get another one (community.auth0.com,
December 28, 2026; you found that). So the first column below is what we build, and the second shows why not the other.

| | A tenant of its own | An application in your real tenant |
| --- | --- | --- |
| Its address (the issuer) | Another one | The same |
| A demo proof on the real project | Refused: another service **and** another app | Refused: another app |
| A demo person on the real project | Doesn't exist there | Exists. Kept out only if you switch their user database off for the real application |
| If you make a mistake in it | The real sign-in isn't affected | It might be |

**What keeps them apart, in code and not only in Auth0:**

- The real project takes a proof only from the issuer and app in its own settings. That holds today (`real_sign_in.why_not_this`).
- New: a practice copy **refuses to start** when its issuer and app are the real project's, or when its secret is the real one.
- Other ports, other cookies, another ledger and another list of people, as today.

**The secret** goes in `.env` as `COUNTERSIGN_PRACTICE_OIDC_SECRET`, beside two values that aren't secret: `COUNTERSIGN_PRACTICE_ISSUER` and `COUNTERSIGN_PRACTICE_CLIENT_ID`. They go there and not in `organization.yml`, so nothing of yours can be committed by mistake. You type them. I never read that file.

**Who is who.** You make three people: the owner, the analyst and the Admin. The made-up owner has to be `contoso-owner` in the copy. You sign in once as the owner, and a command remembers that in the git-ignored `governance/private/practice_people.jsonl`. The analyst isn't needed for the ten minutes, but is good for questions.

**Each person needs a browser profile of their own,** or another browser. Two ordinary windows share a sign-in.

**What changes in `docs/setup/sign-in-auth0.md`.** The sentence "A practice copy has 8510 and must never be in this list" **stays true** for the real application. I would add: "A demo with made-up people has an application of its own, in a tenant of its own: see `sign-in-auth0-practice.md`."

**Without internet** nobody can sign in, and a signature needs a sign-in. The app says "The sign-in service can't be reached" and shows nothing else. So decide before you start: the second or third column in question 10. Changing over takes about three minutes with Keycloak. Keycloak stays for CI and for working offline.

**To check when you set it up,** because I read no web page for this plan: that the second account's free plan gives one Action and lets you add three people yourself.

## 4. The Admin part

Both screens are for an Admin only. To anybody else, their addresses answer like ones that don't exist. It is the rule of the Audit trail, and the same function.

### Access

**Where a change is saved.** In a practice copy, in the copy's own settings file. On the real project the screen only reads, and says: "Change this in `governance/organization.yml`. It is in git, so somebody can see who changed it." I agree with your leaning.

To leave room, one new module (`countersign_core/access_changes.py`) works out a change, checks it and hands it to one `save` function. A client's settings will live elsewhere, and then only `save` gets a second version.

**What keeps it safe:**

| Question | Answer |
| --- | --- |
| A new sign-in? | **Yes.** Opening a model to a group is the most powerful thing on any screen. The Admin proves who they are for exactly this change, before and after included. It makes no ledger entry, so that proof isn't kept |
| An Admin gives themselves access | **Refused,** whenever the change would let *them* see or sign for a model they can't now, also through a group they are in: "You can't give yourself access. Ask another administrator." What this can't stop: somebody who can change groups in the sign-in service, or edit the file |
| The last Admin is removed | Can't happen here. Roles are read-only on this screen and come from the sign-in service. If nobody is an Admin any more, the file is the way back |
| Two Admins at once | The second one saves nothing: "Somebody changed the access rules since you looked." The new rules are shown |
| The file changed meanwhile | The same. The change is tried on a copy of the file first, and all settings are checked. Anything that isn't valid is refused and the file is left alone |
| One rule covers several models | Before and after list **every** model the change touches. A rule for all scanned models can't be changed by accident |
| A model that two rules match | Shown, not changeable: "Two rules cover this model. Change it in the settings file." Both rules have to let somebody in, so one change could mislead |

**When it counts.** At the other person's next click. The rules are read at every request already. A change of a person's *groups* in Auth0 counts at their next sign-in, and the screen says that.

**Which names an Admin sees.** Every model's name and every group's name in the rules. Nothing else: no items, numbers, status, owner or link into the model. A name that holds a person isn't shown: "a model whose name isn't shown". For everything outside this screen an Admin has no more access than before.

**An ID for an Admin.** Today the trail calls an Admin "Somebody without a signer ID". For a change of access that isn't enough. An Admin gets an ID in the list of people, such as `contoso-admin`. It isn't in `signers.yml`, so it can't sign. Without such an ID, a change is refused.

### Overview

To read only. One card each, with a word, an icon and a date, never color alone:

| Card | What it says |
| --- | --- |
| **Sign-in** | Which kind of service, whether it answers now (asked at most once a minute), and how long a session lasts. Never its address, the app's ID or anything of the secret |
| **Ledger** | File or database, reachable, unbroken, every proof holds, how many entries, and when the newest was written |
| **Backups and anchor** | The last backup, the last time one was restored for a check, and the last anchor. "Never" is shown as a problem. What can't be read is "not checked" |
| **AI** | The allowed providers, the highest level each may be sent, and the last time AI was asked. Then: "AI drafts. It can't sign, publish or change a setting: there is no way for it to." |

The AI card reads the settings that the gateway really uses, which are this repo's, also in a practice copy. The Overview changes nothing, and has no button besides **Read again**.

## 5. The screens

**The menu** gets two groups beside Lineage. Everyone sees **Descriptions** and **Publish**; only an Admin sees the last group. At a narrow width the menu wraps, as now.

```text
[mark] Counterscribe                                                    Signed in as Contoso Owner, Business Owner  [Sign out]
Lineage: Coverage  Map  Decisions (4)   |   Descriptions: Models  Publish (9)   |   Admin: Access  Overview  Audit trail
```

### Models: what has no good description

```text
Descriptions                                                                    Read today at 14:05  [Read again]
Model [ FEC Practice v ]   Show [ Needs a description v ]   Kind [ All v ]   Find [            ]

  10 need a description   ·   35 have one, nobody signed it here   ·   0 signed and in the model

  [x]  Independent Expenditures                                                   8 items
  [x]    Total Independent Expenditures      measure    x  No description
  [x]    purpose                             column     x  No description
  ...
  [ Ask AI for 10 drafts ]     Gemini. What is sent: names, types and formulas. Never data.  [See exactly what]

  While it works:  Asking Gemini about Independent Expenditures: 8 items. 1 of 2 tables.   [Stop after this table]
```

"See exactly what" is the dry run that exists today: counts by kind, what is withheld and why. A box that can't be ticked says why.

### One item: review

```text
< Models     purpose     column in Independent Expenditures                                      Item 4 of 10  [Next >]

  In the model now          Nothing
  Draft                     [ What the independent expenditure paid for, as the spender described it on the report.    ]
  ! Best guess              Nothing that was sent says what this column holds. Read it with care.
  Made by                   Gemini, today at 14:07

  What it is based on       Nothing was cited.
                            (Otherwise, each source in full:  dbt  fct_independent_expenditures.amount  "Dollar amount of ...")
  > What was sent           Name, type, table. 24 names of other columns. 3 passages from the reference documents.
                            Withheld: nothing. Never sent: data, queries, connections, people.
  Checks                    + Long enough   + No figure that isn't in its source   + No person in it

  [ Save my wording ]   [ Reject... ]                       [x] I checked this best guess     [ Prove it's me and sign ]
```

Reject asks for a reason, says that it may not name a person, and keeps the draft. After an edit: "Your wording. Gemini's first draft is below." Signing shows now and after before the button works, as for a lineage decision.

### Several at once

```text
Sign 8 descriptions                                                                         Business Owner, contoso-owner

  5 were ready, and you added 3:
  [x]  purpose            best guess, your wording
  [x]  payee_name         best guess
  [x]  party_code         best guess
  Left out:  transaction_id     you rejected its draft

  1  Candidates Targeted               measure    "Number of distinct ..."          [Open]
  2  Share of Spending Opposing        measure    "Share of independent ..."        [Open]
  ...every text in full...

  [x] I have read all 8                     [ Prove it's me and sign all 8 ]
  One sign-in covers exactly this list. If one of them changes meanwhile, none is signed.
```

### Publish: before and after

```text
Publish                                                                          FEC Practice   [Look again]

  To the model file      9 descriptions                         To the catalog (OpenMetadata)     3 metrics
  ----------------------------------------------------------------------------------------------------------
  purpose                                                        MET-9001  Total Independent Expenditures
   -  nothing                                                     -  Start text.
   +  What the independent expenditure paid for, ...              +  Total dollars of ...
  ...                                                            Not signed yet  [ Prove it's me and sign 3 ]

  6 go to the model only. The catalog takes descriptions for metrics, and these are tables and columns.
  Only descriptions change. No formula, name, status or data.

  [ Publish 9 descriptions and 3 metrics ]


  Afterwards
  Model: 9 written today at 14:12.  + The file holds each signed text, word for word.       [ Undo in the model ]
  Catalog: 3 written today at 14:12. + Read back: the catalog holds each signed text.       [ Undo in the catalog ]
  Nobody has approved the new texts in the catalog. That is done there.       [Open OpenMetadata]
```

Undo shows what it will put back, and asks once more. It doesn't touch a signature. "Open OpenMetadata" is a plain link to this computer's catalog, where you have your own sign-in.

### Access and Overview

```text
Access                                                                                            Practice copy
Who may see and sign for each model. Names only: you can't open a model from here.

  Model              May see                     May sign                   Mark
  FEC Practice       cs-reviewers                cs-reviewers               7f3a91   [Change]
  Contoso Stores     cs-owners, cs-stores        cs-owners, cs-stores       c04d17   [Change]
  ...
  Change:   May see  [x] cs-reviewers [x] cs-owners      May sign  [x] cs-reviewers [x] cs-owners
            Before: cs-reviewers.   After: cs-reviewers, cs-owners.   This changes 1 model: FEC Practice.
            [ Prove it's me and save ]   [ Cancel ]

  What each group gives (to read only; set in the sign-in service and the settings)
  cs-owners: Business Owner      cs-admins: Admin      cs-stores: no role, opens models only
```

```text
Overview                                                                         Read today at 14:01  [Read again]
  Sign-in            + Working. An outside service. Sessions last 8 hours, or 30 minutes without use
  Ledger             + Unbroken, in a database. 12 entries, every proof holds
  Backups, anchor    x No backup yet      x Never restored for a check      ? Anchor: not checked in a practice copy
  AI                 Allowed: Claude, Gemini, Ollama. Highest level sent: internal. Gemini: public only
                     AI drafts. It can't sign, publish or change a setting
```

**Look and keyboard.** Same colors, cards, tables, buttons and messages as now. Below 48 rem, tables become cards, and now and after stand under each other. Everything works with Tab, Enter and Space; focus goes to the result after each action; progress is read out once per table and not every second. axe-core runs on every new screen and state, at both widths. We still don't claim WCAG AA before your check with Narrator.

**In an address,** an item is a short hash, as a table is now.

## 6. The audit trail

New lines, fixed words as now. Each comes with the time and a signer ID:

| Line | Why, from a closed list |
| --- | --- |
| Asked AI for drafts (number) | |
| AI drafting ended (number) | finished, stopped by a person, busy, over its limit, unreachable, not allowed |
| Loaded drafts made earlier (number) | |
| Changed a draft · Rejected a draft | |
| Started to publish to the model · to the catalog (number) | |
| Published to the model · to the catalog (number) | |
| Didn't publish · published in part | the facts changed, Desktop open, unreachable, not known |
| Put back what was published (number) | |
| Changed who may see or sign (number of models, mark, hash of the settings) | given, taken away, both |
| Didn't change access | own access, changed meanwhile, not valid, no proof |

- **The number** is new. So is **the mark**: the first characters of a hash of the model's key, which the Access screen shows beside the model. So an Admin can tell which model a line is about, and the trail still holds no name. Honest limit: somebody who knows a model's name can work out its mark.
- **What the trail can't say** is which group. That is in the settings before and after, and each line has their hash. For more you need the client's own settings history.
- Signing a batch writes one "signing" line per entry, as today.
- "Started to publish" and a change of access must be in the trail **before** anything is written. If the trail is down, neither happens. This is the rule for signing now.

## 7. Safety checks and CLAUDE.md

There are 249 safety checks today. None is removed. These change, and each still refuses what it refused:

| Check | Change | Why it isn't weaker |
| --- | --- | --- |
| The web app's calls, and which of them write | The fixed list grows. Each writing call has one named place in the core | Still a closed list, compared exactly |
| The web app reaches nothing that signs or opens the ledger | The new module for descriptions joins `lineage_review` as an allowed door | The web app still can't import the ledger or the signing code itself |
| Who asks for the practice permission | One more file, named | The list stays exact. The check now also tries everything the permission must **not** cover |
| A practice copy holds nothing real | FEC files may be in it, in the changed form | New: no real metric ID, no ending, no link, no real signer |
| A proof is for one decision | Or for one exact list | New: one item missing, extra, changed or in another order is refused |
| Who may load the catalog's write client | `apply_catalog.py` and `practice_catalog.py` | New: the second one is refused every metric but the three |
| What the trail may hold | New words and two fields | Still refuses everything else |

| Commit | Checks | New ones |
| --- | --- | --- |
| Now | 249 | |
| 1 | 251 | FEC Practice differs from the real model only as listed; the Descriptions screens show nothing hidden, also in counts |
| 2 | 253 | A batch's proof holds for exactly its list; descriptions are signed on a screen only inside the new limit |
| The clock rule, after 2 | 254 | Nothing is signed before the sign-in for it, by both clocks (`docs/web_app.md`, "Two clocks") |
| 3 | 255 | A screen writes only signed text, only inside the copy, and only after the look |
| 4 | 257 | The web app can only ask for drafts, never reach AI; a draft made earlier never looks new |
| 5 | 258 | The catalog program's three metrics and its tokens |
| 6 | 260 | Access: nobody gives it to themselves, and nothing is saved that doesn't fit; the Overview holds no secret |
| 7, optional | 261 | Practice people and the real project never mix |

**Lines in CLAUDE.md that need your OK:**

1. The practice permission: the new limit from question 2, word for word.
2. "Only the owner writes to a model": add "On a screen, a made-up owner writes only to the model inside a practice copy."
3. Catalog writes are run "by the owner, by hand": add "or with Publish in a practice copy, to MET-9001 to MET-9003 only."
4. The list of what may reach the network: add `practice_catalog.py`, which uses the two existing clients and their lists of calls.
5. New: "Claude never presses Publish, Undo, Ask AI or Save on a screen that reaches a real service, and never signs in as a practice person."

## 8. Commits

Each one works by itself. **Two share one review and one full pipeline run:** 1 and 2, then 3 and 4, then 5 and 6. They stay separate commits. Before a pair is committed, the smaller checks run on the first one alone too, so each commit holds by itself. You get screenshots before the full run.

**Would a fault in the first of a pair be hard to find later?** I see no such pair now: the two of each pair touch different files, and a failing test names its own part. One thing is different in 5: nobody presses Publish to the real OpenMetadata before the full run of 5 and 6 has passed. If I see more, I stop and say so.

| | What it does | What you can show after it | Tests, about | Aim |
| --- | --- | --- | --- | --- |
| **1. See what is missing** | FEC Practice, the Models and item screens, drafts made earlier with their evidence and what was sent. First, the small fix from `platform.md`: `check_ai_safety.py` leaves `governance/private/` out in two places | The 10 gaps and a draft beside its evidence | 45 | Jan 3 |
| **2. Review and sign** | Edit, reject, sign one, sign several with one proof | **The heart of it:** draft, edit, reject, sign 8 at once | 55 | Jan 5 |
| **3. Publish to the model** | The look before, writing, the result, undo | The story from gap to signed text in the model file | 35 | Jan 7 |
| **4. Ask AI live** | The drafter program, progress, and every way it can fail | The same, with live drafts | 40 | Jan 9 |
| **5. The catalog** | The catalog program, signing the catalog texts, publish and undo there | The full story for the owner | 35 | Jan 11 |
| **6. Admin** | Access and Overview | The opening scene. The demo is whole, in two parts | 45 | Jan 13 |
| **7. People in Auth0** (optional, can wait until after January) | Practice sign-in through a second Auth0 account | Everything in one go | 15 | |

The code has 3,038 tests written today (counted in the files, not run). This adds about 270. These are estimates; the reports will give the runner's number.

**Is it realistic?** The last plan's seven commits took three days, and the web app's five also took three. So the building fits. What can slip is the rest: three full pipeline runs, your OKs, the setup by hand and a real rehearsal. January 14 to 16 are free for the rehearsal and its repairs. **Nothing new after January 14.**

**What I would cut, in this order:**

1. **The Overview.**
2. **People in Auth0.** The demo is then in two parts.
3. **Undo in the catalog.** You paste the start texts back by hand.
4. **Changing access, last of all.** You want to hear about it first. Without it the screen would only read.

**Not to cut:** the batch's proof, the look before publishing, and the words "best guess" and "made earlier". Without those it would look better than it is.

### What commit 3 does differently

Your text for commits 3 and 4 (2027-01-01) wins over this plan. What came out differently, and why:

| The plan said | It is | Why |
| --- | --- | --- |
| Publish sits with the Models | An entry of its own in the menu, **Publish (4)**, with what isn't in the model yet | The next step is then visible from every page |
| Times in the browser's own time zone | `display.time_zone`: `local`, or one zone for everybody. The zone is beside the time on a signature, a decision and the audit trail | You asked for it. It needs no new package: Python and the browser each have their list. On Windows, Python's comes with a package that is pinned already (psycopg brings tzdata) |
| A changed item or file is left out or refused by itself | Everything is refused, and nothing is written | You asked for "exactly that list or nothing". The command `apply_model.py` still goes file by file |
| After Undo, the list is as it was | What was taken out is under "Published before, and taken out since", with a button that puts it on the list again. Until then the menu doesn't count it | This is today's rule of the writer: what somebody took out never goes in again by itself |
| "Only descriptions change. No formula, name, status or data." | Without "status" | A status belongs to the catalog, which is commit 5 |
| "Nothing was written to it", then **Look again** | The list is read again at once. The page says that nothing was published and why, marks what is new or different on the list, and names what isn't on it any more. Until it is read, nothing can be pressed | You asked for it. "Look again" above a button that works didn't say what to do |
| Undo whenever | Refused when the file changed since, and a second time | You asked for it. Undoing would also take out the other change |
| Published halfway | "Only 2 of 4 were written." One file is replaced after the other, so this can happen only when another program holds the second file | Nothing more is written after the first refusal. Publish the rest, or undo it |

**The last day of an exception** still goes by the date of the computer the app runs on, as the day of a signature does. **Decided by the owner on 2027-01-02, to be built with commits 5 and 6:** once a zone is named in `display.time_zone`, last days
follow it. With `local` they stay on the computer's date. It matters before the app runs on a server, because a server's date is usually UTC's: an exception "until 26 March" would then end at 8 in the evening in New York. It changes when a signed exception ends, so it gets
tests of its own.

### What commit 4 does differently

| The plan said | It is | Why |
| --- | --- | --- |
| The web app can send three things: draft, how far, stop | Five. Also *what would be sent*, which sends nothing, and *another wording for this draft*, with a person's own sentence | The second is your addition. The first lets a person read every word before asking |
| A request holds no text | Only a change does: at most 300 characters, and it goes through the gateway as typed text | Your addition |
| "The gateway's log holds counts only" | It holds the full text of each request, and so also what a person typed for a change. It is on this computer only, and git ignores it. The page says so | The plan was wrong here. The log wasn't changed: it is the record of what went to AI |
| The practice copy begins with eight drafts | It begins with none. The eight come with **Show drafts made earlier**, only while AI can't be used | Otherwise there would be nothing to ask for, and an earlier draft could look like today's |
| Six things can be said | Also: no key, or a key that isn't accepted; switched off on this computer; stopped by a person; and as much as one request may ask | They happen, and each needs another next step |
| "Gemini's limit is reached" | Also when to try again: in a minute or so, or tomorrow, when Gemini names it. Otherwise "Gemini doesn't say when to try again" | You asked for it. Nothing is guessed: a limit for a day counts only when Gemini's answer names one |
| An instruction that is held back | It is written nowhere, the gateway's log included. A test looks through every file for it | You asked for it. It was so already |
| "They show it" after a failure | "Show drafts made earlier" also after busy, a limit, or when it stopped by itself | In a demo those are as likely as no internet |
| A day for drafts made earlier | The December log has no time zone. Its times are read as UTC, so the day does not depend on the computer the app runs on | Otherwise the same draft could show another day on a server |
| Nothing about a person's own text | **Write it myself.** In today's ledger format: `basis` is `written_by_person` in the signed definition, and the entry's `note` is "written by a person, no AI and no source" | Your addition. No field, schema or format changed |
| The rehearsal by hand in the app | One command, `scripts/rehearse_drafts.py`. Without `--live` it shows every word and sends nothing | You can read ten drafts in one window, and it saves them in the form the demo uses |

A new wording is checked like any draft. An answer with HTML, a link or hidden characters can't be signed, and one that may be in another language has to be ticked by name. These checks are for every Power BI draft, in the commands too. The eight
drafts of December get none of them.

## 9. What only you can do

| By | What | Time, about |
| --- | --- | --- |
| Before commit 1 | Answer the list in section 1 | |
| Jan 9 | One real drafting run with Gemini for the drafts made earlier. Look at them, and say whether they may be committed | 10 min |
| Jan 10 | Three practice metrics, the value `fec-practice` and a model record in OpenMetadata | 20 min |
| Jan 10 | **Renew both OpenMetadata tokens.** The reader bot's ends on January 20, 2027. Look up the writer's date and renew it too. Put both in `.env` | 10 min |
| With commit 7 | The second Auth0 account, its application, Action and three people; the three lines in `.env`; one sign-in to link the owner | 50 min |
| Jan 14 | The whole demo once, on this computer, with the memory looked at. Then once without internet | 60 min |
| Before anyone claims WCAG AA | The walk with Narrator | 30 min |

I write the OpenMetadata guide in commit 5 and the Auth0 guide in commit 7. I never make those accounts, sign in as those people, run a real draft, or press Publish.

## 10. The demo script

### In one go (with commit 7)

**Before (15 minutes ahead).** Start Docker and OpenMetadata, and close Power BI Desktop. Start the app with one command. Sign in as the owner in the first window and as the Admin in the second. Look at the Overview: every line should be fine, besides the backup. Look at the memory.

| Min | On the screen | What you say |
| --- | --- | --- |
| 0:00 | The owner's Models screen. FEC Practice isn't in it | "This is public election spending data. I own a model, but I can't see it yet. Nobody sees a model by default." |
| 0:30 | Admin, **Access**: add `cs-owners` to FEC Practice, before and after, prove, save | "An administrator opens it for my group. They see names, not content, and can't open it for themselves." |
| 1:30 | Owner, **Read again**. There it is: 10 need a description | "It counts at the next click. Ten items that nobody explained. An AI assistant that answers from this model would be guessing." |
| 2:00 | **See exactly what**, then **Ask AI for 10 drafts** | "Names and formulas go out. Never data, never people. Everything goes through one gate with a log." |
| 2:45 | `support_oppose`: the draft and its source, side by side | "It says where it got this." |
| 3:15 | `purpose`: **Best guess**. Change the wording, save | "Here it found nothing, and says so. I know better, so I change it." |
| 4:00 | `transaction_id`: **Reject**, with a reason | "This one I don't trust. It stays open." |
| 4:30 | *Total Independent Expenditures*: sign it alone | "Only a person signs, and I have to prove it's me for this very text." |
| 5:15 | The list: 5 are ready. Tick the three best guesses, read, sign all 8 with one sign-in | "One sign-in for eight, and it covers exactly this list. Change one afterwards, and all eight fail the check." |
| 6:30 | **Publish**: what changes, and the note about 6 that go to the model only. Sign the 3 catalog texts | "Nothing goes out unseen. The catalog takes metrics today. Columns are a next step." |
| 7:30 | **Publish**. Two results. Then the metric in OpenMetadata | "The same signed words in the model and in the catalog. Here it stands in for yours." |
| 8:30 | **Undo in the catalog** | "And back, without touching my signature." |
| 9:00 | Admin: **Audit trail**, then **Overview** | "Who did what, without names or content. And AI can't sign: there is no button for it anywhere." |
| 9:45 | Models: 9 signed, 1 open | "From nobody knows to signed, in ten minutes." |

Numbers on the day depend on what you reject and on how many best guesses come back. Signing one alone and then 8 makes 9 of 10.

### In two parts (without commit 7)

Keycloak and OpenMetadata don't fit in the memory together. So part 1 shows people, access, AI, signing and the model, and part 2 shows the catalog. Changing over takes about three minutes: plan questions there.

**Before.** Docker is running, OpenMetadata is stopped and Power BI Desktop is closed. Start the practice copy with people.

| Min | On the screen | What you say |
| --- | --- | --- |
| 0:00 to 6:30 | **Part 1, with Keycloak.** The same as above, from the first line up to signing the 8 with one sign-in | The same |
| 6:30 | **Publish to the model**, and the result. The catalog's half says "No catalog is connected in this copy" | "The signed words are in the model now. The catalog comes in a moment." |
| 7:15 | **Undo in the model**, then publish again | "And back, without touching my signature." |
| 7:45 | Admin: **Audit trail**, then **Overview** | "Who did what, without names or content. And AI can't sign: there is no button for it anywhere." |
| 8:30 | Close the app. Start OpenMetadata, then the practice copy without people. **About three minutes: take questions** | "So far, people and rules. Next, the catalog. On this small computer I run them one after the other." |
| 11:30 | **Part 2, without sign-in.** The yellow line says "Practice copy" and the corner says "Signing as Contoso Owner" | "Same screens. Here I don't sign in, so you won't see a proof. What you saw before is how it works with people." |
| 12:00 | **Show drafts made earlier.** Sign the three measures together | "These drafts are from my rehearsal, and it says so." |
| 12:45 | **Publish**: sign the three catalog texts, look at before and after, publish | "Nothing goes out unseen." |
| 13:45 | The metric in OpenMetadata | "The same signed words in the model and in the catalog. It stands in for yours." |
| 14:15 | **Undo in the catalog** | "And back." |

That is about twelve minutes, and the change-over. If you have ten, leave out undoing in the model and signing one alone.

### Afterwards, and when something fails

**To reset:** undo in the catalog, close the app, start it again. The copy, its ledger and its model are gone by themselves. Auth0's people stay, and Keycloak's are made new each time.

**When something doesn't answer:**

| | What to do |
| --- | --- |
| AI is busy or over its limit | Go on with the drafts that are there. If there are none: **Show drafts made earlier**, and say "these are from my rehearsal, as it says here" |
| The catalog doesn't answer | Publish to the model and show the message: "The model is written and the catalog isn't, and it says so." **Try again** later |
| No internet, known before | Start without sign-in, with earlier drafts and the catalog. Show the Admin part with Keycloak afterwards |
| No internet, in the middle | Signing and live drafts stop. Signed in, you can still look and publish what is signed. Go on with that, or start again as above |
| Somebody closed the window | Start again. About two minutes, and the access change has to be made again |

## 11. Risks

| Risk | What limits it |
| --- | --- |
| A mistake in the batch's proof | It is the smallest change that works: no ledger change, all or nothing. One test for each way a list can differ |
| A demo writes to a real metric | The three IDs are in code, not in a setting. The program reads the metric again before each write. Your six real metrics are in the test as what must be refused |
| A practice person or proof counts on the real project | Another tenant, app, port, cookie and ledger, and the copy won't start with the real values |
| An earlier draft is taken for a live one | Date and "made earlier" on the draft, on the list and in the trail |
| 16 GB isn't enough on the day | A rehearsal on January 14, and the demo in two parts |
| A token of OpenMetadata runs out before or on the day | Your step on January 10, a warning from 7 days before, and a plain message |
| Gemini's free limit on the day | Two requests only. The earlier drafts |
| Four new sign-ins in ten minutes feel slow (access, one draft, eight drafts, the catalog) | It is the point of the demo. Use passkeys. To save half a minute, leave out signing one alone |
| Screens repeat a rule | They show what the core says. The tests call the service without a browser |

## 12. Left out on purpose

| Left out | How the design leaves room |
| --- | --- |
| Inbox | Models with "needs a description" is its first list. An inbox can gather such lists from several models |
| A second approver | Publish is a step of its own after signing, so an approval can come between them |
| Notices | The trail's new lines are the events they would be made from |
| Collibra | Publish talks to a "target" behind the catalog interface. No screen names OpenMetadata except where it shows the setting |
| Hosting | The two programs answer over a pipe; later that becomes a queue. The web app still only asks |
| Other Admin settings: AI rules, connectors, rulebook, toggles, roles, agents | Access and Overview are two entries in an Admin group. `access_changes.save` is the pattern: work out, compare, prove, save |
| Table and column descriptions in the catalog | A plan of its own: new calls, new rights and a new kind of signed item |
| Drafting, signing and publishing on the real project's screens | The checks are in the core. Opening it is its own decision, with its own look at Publish |
| Signing the 35 descriptions that are there already, metric links, endings, other catalog fields, choosing a provider | They work by command |
| A look in Power BI Desktop | The screen reads the file back. Desktop has to be closed while publishing |

**Nothing new to install or pay for:** no package, no image, no paid plan.
