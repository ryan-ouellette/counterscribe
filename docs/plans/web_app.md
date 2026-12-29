# The web app, first slice: owners decide about a lineage gap on a screen (R-099, R-046)

Status: **approved on 2026-12-26 with the owner's four changes** (section 13). It replaces commit 3 of `docs/plans/lineage_decisions.md`, which
described Streamlit screens. The product was renamed from Countersign to Counterscribe after commit 1 and before commit 2
(`counterscribe_rename.md`), so every new screen has the new name from the start.

**In short:** a small FastAPI service and a React app, on this computer only. An owner opens a table that failed lineage, picks an action, confirms, signs
and sees the result. The service calls the functions `sign.py` calls. The demo runs on a practice copy with made-up data, signed as a made-up person. **On the
real project the web app only reads,** until real sign-in exists. Five commits; the fourth is the first full demo.

## 1. What I found

### 1.1 What the core already gives the service

| Need | What exists | Enough as it is? |
| --- | --- | --- |
| Lineage results | `lineage_rules.run`, with decisions passed in | Yes |
| Screens' data | `lineage_view.build` gives plain data with no HTML; `lineage_layout` places the boxes | Yes, apart from the fixes in section 7 |
| May this be signed, and why not | `lineage_signing.to_sign` | Nearly: it judges the typed text too, so a button can't ask "is this allowed?" before the form is filled in |
| Tables to pick for a link | Inside `lineage_signing._find_source` | Needs to be a function of its own |
| Sign | `signing.plan_decision` and `signing.commit`, which rechecks the ledger and the facts | Yes |
| Withdraw | `signing.revoke` | Nearly: it can't be told which ledger state the person was looking at |
| Every decision and its state today | `lineage_signing.decisions` | Yes |
| Who is signing | `identity.acting` | Yes. A practice copy has its own local git identity, so nothing changes here |
| "Now" and "after" on the confirm step | Nothing | New: run the same rules again with the decision added or taken out, in memory |

**Speed (corrected on 2026-12-27).** The first version of this plan said a lineage run takes 0.35 seconds. That was measured with the test suite's helper, which keeps the parsed settings. Outside
tests a run takes 2 to 3 seconds, and signing one decision about 7, because `organization.yml` is parsed again every time a setting is read. That is too slow for screens. So commit 2 keeps
the parsed settings for as long as the file's text is the same, as the tests already do. The file is still read every time, so a change is always seen.

**One thing differs from your prompt.** You wrote that nothing in commits 1 and 2 needs to change. No rule or result needs to, but some of the files do:
`lineage_signing.py` (three small splits and the practice copy's permission), `signing.py`, and the drawing files for your three fixes.

### 1.2 What `review_app/` holds that is worth keeping

It has two files: page setup, and the read-only Status screen. No form, signing or Lineage screen was ever started, so nothing has to be undone. What
carries over is the pattern: screens hold no rules, a check proves a screen can only read, and the launcher fixes the address. The Status screen's data comes from
the core, so the web app can have its own Status screen later.

### 1.3 Rules and checks that change (approved)

| Where | Today | Proposed |
| --- | --- | --- |
| CLAUDE.md, "The review app is the one local web server" | One server, Streamlit | "Two local web servers, both on 127.0.0.1 only: the Streamlit Status screen, and the web app under `scripts/web_app/`. FastAPI is imported only there. The app imports nothing from the AI side and loads nothing from the internet. It signs only in a practice copy that it made itself: on the real project it only reads." |
| Safety check "the organization settings file is valid and complete" | Only tests and checks may use `settings_edit` | The practice copy maker may too. It only ever edits its copy, and `settings_edit` still refuses the real file |
| `lineage_signing.py`, made-up data | Signed in test runs only | Also in a practice copy that this same process made (section 5) |

**These stay as they are:** the three Streamlit checks, `run_app.ps1`, the rule that Claude never presses Sign or Withdraw (it already names practice copies), and
the rule that the AI side can't load signing code. The check on files that may not work out who is signing gains the new web files.

## 2. Structure

### 2.1 Folders

```
run_web.ps1                        starts it: run_web.ps1 [-Practice] [-WithExamples]
scripts/web_app/                   the service, and the only place that imports FastAPI
  main.py                          start, address, routes
  guard.py                         who may call: host, origin, headers
  session.py                       which project, who is signing, the banner
  reviews.py                       one-time tokens
scripts/countersign_core/
  lineage_screens.py               new: what each screen shows, as plain data
  practice.py                      new: makes the practice copy
web/                               the browser app: TypeScript source, package.json, package-lock.json
web/dist/                          built pages, git-ignored
```

`run_app.ps1` still starts the Status screen. The web app uses port 8510 (Streamlit has 8501, OpenMetadata 8585).

### 2.2 Who does what

- **The core** decides everything: what failed, which actions are allowed and why not, what a decision would change, and whether it can be signed.
- **The service** turns a request into one core call and the answer into JSON. It has no rule about lineage or signing.
- **On the real project, the service only reads.** It refuses the confirm step and both write calls unless this process made the practice copy it is serving.
  It asks the same in-memory question as section 5.1, so no setting can turn it on.
- **The browser** draws what it is given. A disabled button and its reason both come from the service. If someone enables the button by hand, the service still refuses.

### 2.3 The service calls

Reads:

| Call | Returns |
| --- | --- |
| `GET /api/session` | Signing as (name and role) or why nobody can sign; practice or real; the banner; when the data was read |
| `GET /api/lineage/models` | Each model: counts by status, accepted, and how many need attention |
| `GET /api/lineage/tables` | Tables, filtered by model, status and text: status, where it stops, owner team, decision |
| `GET /api/lineage/map` | Boxes, lines and words for one model, source or consumer |
| `GET /api/lineage/tables/{id}` | The picture, why it failed, what uses it, to-do cards, its decisions, and each action as allowed or not, with the reason |
| `GET /api/lineage/tables/{id}/sources` | Tables that can be picked for a link, searched by text |
| `GET /api/lineage/decisions` | Every decision, grouped as in section 7.3 of the lineage plan, each with whether you may withdraw it |

Checks, which write nothing to the ledger (practice copy only):

| Call | Returns |
| --- | --- |
| `POST /api/lineage/reviews` | Takes a form, for signing or withdrawing. Returns the problems beside their fields, or the confirm step: exactly what will be signed, now and after, and a one-time token |

**Writes (the only two, practice copy only):**

| Call | Does |
| --- | --- |
| **`POST /api/lineage/sign`** | **Signs one decision.** Takes the token, the tick and the typed table name. Returns the new result, or what changed |
| **`POST /api/lineage/withdraw`** | **Withdraws one decision,** with the same protection |

Lists return `items`, `total` and `next` from day one, so paging later changes no screen. IDs in addresses are short hashes, so no table name lands in the
browser's history.

### 2.4 Reusing the map drawing

Yes, it can be reused. Today `lineage_draw.py` works out the boxes, wrapped words and line paths, and writes SVG text in the same step. I split it in two:

1. **A data step:** boxes, words, icons and line paths, as plain data.
2. **The SVG text,** made from that data, byte for byte what it is today.

The HTML view and the committed FEC picture use both steps. React uses the first and draws the boxes itself. So the layout stays in one place, a box is a real
link that a keyboard can reach, and no HTML is ever pasted into a page. The colors and type come from `PALETTE` through a small generated style file, and a test
fails if the two differ. The product's name and motto (`countersign_core/product.py`) come through the same step.

**New colors from commit 2 on.** The owner's palette of 2026-12-26 replaces the teal slate, sage and clay one, once, in `PALETTE`, for the HTML view, the web app and the
committed FEC picture:

| Use | Color |
| --- | --- |
| Page; header, tables, cards and forms; lines around them | `#f8f6f2`; `#ffffff`; `#e2dfd8` (decoration only) |
| Brand: name, links, buttons, selected tab | `#174c5a` |
| Selected row or box | `#e4f1f4` |
| Main text; secondary text | `#17262b`; `#54646a` |
| Traced, on its background | `#1f6b45` on `#e0f1e6` |
| Declared source | `#2b5f8a` on `#e3eef8` |
| Partly traced | `#8a4b12` on `#fbead8` |
| Broken chain | `#a52a2a` on `#fbe3e1` |
| Couldn't check | `#6b5300` on `#f8efcf` |
| No source | `#54646a` on `#eceeee` |

The FEC picture is drawn again once in commit 2. A test proves that only its colors changed: with every color taken out, the old and new files are the same. After that its
bytes are fixed again.

**The mark** is copied into `web/` in commit 2 as `counterscribe-mark.svg`, with the label inside it changed to the new name. It is in the header, beside the word "Counterscribe", and is the tab icon. Its ink blue (`#2f7de1`) is
used nowhere else, because "Declared source" is blue too.

## 3. Tools and packages

Checked today (2026-12-26) on PyPI, the npm registry, nodejs.org and GitHub. Where the newest release was only days old, I picked the newest one that is at least
a week old, so that a bad release has had time to be noticed. That rule set FastAPI, Vite and its React plugin back a little.

**Python (`requirements.txt`):**

| Package | Version | Released | Why |
| --- | --- | --- | --- |
| fastapi | 0.168.3 | 2026-12-17 | The service. Brings one new package, annotated-doc 0.0.7 |
| uvicorn | 0.54.0 | installed already | Runs the service. Streamlit and MCP brought it in; it gets a pin because we now use it directly |
| playwright | 1.66.1 | 2026-12-18 | Tests only: drives a real browser. Brings greenlet 3.5.6 |

Starlette (1.10.0) and pydantic (2.14.4) are installed already and fit FastAPI's limits, so nothing Streamlit or the MCP server uses changes.

**Browser app (`web/package.json`, exact versions):**

| Package | Version | Released | Why |
| --- | --- | --- | --- |
| react, react-dom | 19.3.1 | 2026-10-14 | The screens. The only packages that reach the browser, with their helper `scheduler` |
| typescript | 7.1.2 | 2026-12-17 | Catches mistakes before the app runs |
| vite | 8.4.4 | 2026-12-15 | Builds the pages |
| @vitejs/plugin-react | 6.3.1 | 2026-12-02 | Lets Vite read React files |
| @types/react | 19.3.4 | 2026-12-14 | React's types for TypeScript |
| @types/react-dom | 19.3.0 | 2026-09-09 | The same, for react-dom |
| axe-core | 4.14.1 | 2026-11-16 | Tests only: finds accessibility mistakes |

Vite brings more packages for the build. `package-lock.json` pins every one with its checksum. I left out page-routing, state and component libraries: four screens don't
need them.

**Node.js:** you already have 24.15.0, which is new enough, so nothing has to be installed. But 24.24.0 (2026-12-07) is marked as a security release, so I suggest
you update it yourself before commit 2. Node only builds the pages. It isn't running when you use the app.

**Building:** `run_web.ps1` installs exactly what the lockfile lists (`npm ci --ignore-scripts`, so no package can run code while installing), then builds, and only
when the source changed. The first time needs the internet; running the app never does. **Built files are not committed.** They would make unreadable diffs and could differ from
the source. Each build records a hash of its source, and the service refuses to start on a build that doesn't match.

**Nothing from the internet at run time:** no web fonts (Segoe UI and system fonts, as in the lineage view) and no outside scripts. FastAPI's own help pages load from the
internet, so they are switched off. The browser is also told to load only from this address.

## 4. Signing from a browser

**From section 7.4 of the lineage plan, all kept:** a form, a confirm step with now and after, a tick and the typed table name; one function that signs and one that
withdraws, each called from one place; the signer from the identity source with no name picker; and everything worked out again at Sign.

**What a web service adds:**

| Risk | Protection |
| --- | --- |
| Someone on the network opens it | It listens on 127.0.0.1 only. The address is fixed in code, with no setting for it |
| Another website, open in the same browser, calls it | Each request must name exactly this address (`Host`). Writes must also come from its own pages (`Origin`) and be JSON. No other site is ever given permission |
| Another site shows the app in a hidden frame | Framing is refused |
| Sign is pressed twice, or replayed | The token works once, even if signing then fails, and ends after 10 minutes. It is kept in memory and is lost when the app stops |
| A token is used for something else | It is tied to that decision, signer, ledger state and the facts shown |
| The facts changed after the confirm step | The server plans again, compares, and writes nothing if anything differs. It shows the new facts |
| The browser is tampered with | The tick and the typed name are checked on the server |
| Two writes at once | One lock around "check, then write". See question 6 for `sign.py` running at the same moment |
| Words someone typed run as code | React shows them as text, and the browser is told to run only this app's own script |
| Private text leaks through a message or log | An error never repeats what was typed, requests aren't logged, and pages aren't cached |

**What this does not protect against, until real sign-in exists.** This is why the web app signs only in a practice copy for now:

- **Anyone using this Windows account.** The app believes git's configured identity. It never asks for a password.
- **Another program on this computer.** It can call the service as a browser would, and send the tick and the name too.
- **An AI agent that controls the browser.** It can tick, type and click. Only the rule in CLAUDE.md stops Claude.
- **Someone who edits the files directly.** The ledger's chain shows an edit; it doesn't prevent one.

So a signature on a screen would prove no more than one made with `sign.py`, and would be easier for another program to make. On the real project the owner signs with `sign.py`, which
doesn't change. The platform's sign-in fixes this by asking for a password or key at each signature.

## 5. The practice copy

```powershell
powershell -ExecutionPolicy Bypass -File .\run_web.ps1 -Practice -WithExamples
```

### 5.1 How it is allowed to sign made-up data

- One process makes the copy and serves it. The maker creates a new temporary folder outside the repo and remembers it **in that process's memory only**.
- The signing code asks "did this process make this folder?" Only then may made-up data and the made-up signer be used.
- No setting, environment variable, file or folder name can answer yes, because none is read. The real project refuses, and so does an old practice folder opened by
  `sign.py`.
- The permission covers lineage decisions only. Made-up catalog data and stand-in build results stay refused.

### 5.2 What goes in it

| In | Never in |
| --- | --- |
| Settings and Contoso fixtures from the last **commit**, by a fixed list | Your working files, so no Snowflake trial block or other local line |
| The Contoso models only, and no catalog | The FEC model, whose settings name its owner |
| An **empty** ledger and made-up signers and teams | Your ledger, signed definitions and signers |
| Its own git repository, with `contoso-owner` as identity and no remote | Your git identity, or a link to the real repo |
| A made-up scan it makes itself, so "at risk" has something to show | `scans/`, `.env`, `drafts/`, `backups/` |

- It always signs as `contoso-owner` (Contoso Owner, Business Owner).
- Before it opens, it searches itself for the name, ID and address of every real signer. If one turns up, it refuses to start, without repeating it.
- Each start makes a new copy, and stopping deletes it. If Windows is still holding a file, the folder stays behind and has no permission.
- `-WithExamples` signs the planted decisions through the normal signing code, including one that goes stale, because that is the demo's point.
- Every screen has the banner: **"Practice copy. Made-up data. Nothing here reaches your real ledger."** The service sends it with the session, and the app shows nothing until it has it.

**The code that runs is what is in the folder you start it from.** Only the copy's data comes from the last commit. So while building, new code can be tried on committed data.

## 6. Screens

Every page has the same top: the banner on a practice copy, then the menu, then who is signing.

```
[!] Practice copy. Made-up data. Nothing here reaches your real ledger.
Counterscribe   Lineage:  Coverage | Map | Decisions (3)        Signing as: Contoso Owner, Business Owner
```

### 6.1 Coverage

```
Model [ Contoso Stores v ]  Status [ All v ]  Find [            ]            Read today at 09:12

Contoso Stores: 8 tables, 5 need attention
 Traced 2 | Declared 1 (by an owner 0) | Partly 1 | Broken 2 | Couldn't check 2 | Accepted 0

 Table          Status              Stops at              Owner        Decision
 Footfall       / Partly traced     RAW.DOOR_COUNTS       Stores team  -
 Price List     x Broken chain      MART.PRICE_LIST       Stores team  -
 Staff Uploads  x Broken chain      a personal location   Stores team  -
```

- **Loading:** the headings stay, with "Working out lineage..." read aloud once.
- **Empty:** "No models are set up for lineage. Add one under model_source.folders." With a filter: "No table matches. [Clear filters]".
- **Not checked:** never blank or green: "? Couldn't check: the warehouse read is 9 days old, and 7 is the most allowed."
- **Error:** "Lineage couldn't be worked out," the reason, and [Try again]. Old results are never left up as if they were current.

### 6.2 Map

```
Show [ Contoso Supply v ]    [ - ] [ + ] [ Fit ]    [ Picture | List ]

 scores.contoso.example --> ( Supplier Scorecard            ) --> ( Supply Overview                )
                            ( accepted until 26 Mar 2027    )     ( accepted until 26 Mar 2027     )
```

- Every box is a link to its table. [List] shows the same boxes and links as text, for a screen reader or a small window.
- **Empty:** "Nothing feeds or uses this." **Not checked:** the box with "?" and its reason. **Too big to read:** it starts on one model, never on everything.

### 6.3 Table

```
Price List   x Broken chain                                                  Owner: Stores team
[ picture:  ? origin unknown  - - ->  MART.PRICE_LIST  ->  Price List ]

Why: MART.PRICE_LIST was written 14 times, and nothing says from where.
Used by: nothing known

 [ Add the missing link ]   [ Explain how it's loaded ]   [ Accept as an exception ]
```

**A disabled action, with its reason:**

```
Staff Uploads   x Broken chain
 ( Add the missing link )     Not available: this gap is in a personal location. Move the file to a shared
                              place first.
 [ Accept as an exception ]
```

- A disabled button can still be reached with Tab, and its reason is read aloud. A button that is skipped would hide the reason from the people who need it.
- **The real project:** every action is disabled, with: "Signing on this screen works in a practice copy only. Use `sign.py`, or wait for sign-in."
- **Nobody can sign:** one line above the actions says why ("No signer matches this computer's git identity"), and all are disabled.
- **Couldn't check:** "This can't be accepted, because nobody can say what would be accepted," with what to do.
- **Gone:** "This table is no longer in the model. [Back to Coverage]"

### 6.4 Forms, confirm and done

The three forms, the confirm step and Withdraw are as drawn in section 7.2 of the lineage plan. The web app adds:

```
There are 2 problems                         You are about to sign:
 - Reason: name a team, not a person            MART.PRICE_LIST is filled from RAW.POS_SALES
 - Accepted until: at most 26 Mar 2027          "The pricing job works out list prices from till sales"

 Reason  [                            ]      What changes      Now             After
  x Name a team, not a person                 Price List       x Broken chain  ~ Declared, by an owner

                                             Signing as Contoso Owner, Business Owner.
                                              [ ] I have checked this, and I am signing it.
                                              Type the table's name to sign:  [            ]
                                                               [ Cancel ]   ( Sign )
```

- **Something changed:** "Nothing was signed. The facts changed since you checked them." It shows the new facts and asks for a new confirm.
- **The token ran out:** "This check is more than 10 minutes old. Nothing was signed. [Check again]" The form keeps its text.
- **The answer never came:** "We don't know if this was signed." It looks at the ledger again and says which. It never sends twice by itself.
- **Done:** the table's page with its new status. The reminder to commit the ledger comes when the web app may sign on the real project.

### 6.5 Decisions

The groups are those in section 7.3 of the lineage plan: needs review, ends soon, please confirm, in use. It also lists decisions that couldn't be checked, that
ended, or that were withdrawn. Each has [Open], [Withdraw] and, where it applies, [Sign again]. **Empty:** "No decisions yet. Open a table that needs attention on Coverage."
Screens show a role and a date, never a signer's name, apart from "Signing as".

### 6.6 Keyboard and contrast (N-012, WCAG 2.1 AA)

- Everything works with Tab, Enter, Space and arrow keys, in reading order, with a visible focus ring and a "skip to content" link.
- After a page change, focus goes to its heading. After a refused form, it goes to the list of problems. Results are read aloud.
- Status always has an icon and words, never color alone. Pages work at 400% zoom. The picture scrolls inside its own frame.
- **The new colors pass.** Every status color on its own background is 5.2 to 1 or more, and secondary text is 5.3 or more on the page, on white and on a selected row. The line color
  (`#e2dfd8`) is only 1.3 to 1 on white, so fields and controls are outlined in the secondary text color or the brand teal. A test holds every pair to 4.5 to 1.
- axe-core finds only some problems. Before anyone claims AA, you or a tester should walk through it with a keyboard and a screen reader (Narrator is built into Windows). Commit 5
  has the checklist.

## 7. The three fixes, in the HTML view too

**a. "At risk" and "accepted risk".** The two outlines have only 1.7 to 1 contrast between them. Now:

| | At risk | Accepted risk |
| --- | --- | --- |
| Shape | Square corners, one thick line | Round ends, a double line |
| Icon | Warning triangle | Clock |
| Words | "at risk" | "accepted until 26 Mar 2027" |

With several exceptions, the box shows the first date to run out. A box that stands for a group does the same. The legend explains both.

**b. An accepted table leads with the date.** For Supplier Scorecard:

```
1. Accepted until 26 Mar 2027, by a Business Owner. It still counts as failed, and after that day it is an open problem again
2. To close the gap for good: its owner signs how scores.contoso.example is loaded
   > Settings that would also do it   (folded; the organization.yml lines are here)
```

A table that nobody accepted keeps its cards as they are.

**c. "What built..." explains the place with the gap.** The view only asked about places a warehouse read covers. A web address isn't one, so it fell back to a branch that was
fine. Now it asks about the places where a branch stops first, whatever kind they are, and uses a good branch only when none is bad:

```
What built scores.contoso.example?
 Does a system record what loads it?      Not checked: a web address has no load history we can read
 Is it declared in the settings?          No
 Has an owner explained it?               No
 Has its gap been accepted?               Yes, until 26 Mar 2027
```

The committed FEC picture must keep its exact bytes, because none of this applies to it. A test holds that.

## 8. Room to grow

Designed for now, not built:

| Later | How this structure takes it |
| --- | --- |
| **A database ledger, several people signing** | Screens never touch the ledger file. `LedgerStore` gets a Postgres version whose `append` checks the latest entry and adds the next in one transaction, with a rule that no two entries follow the same one. The second person gets "something changed, check again", which the screens already handle. Signed definitions need the same kind of interface |
| **More than one server** | One-time tokens move from memory to the database |
| **Long lists** | Lists already return `items`, `total` and `next`. Search and filters run on the server |
| **Long jobs** | A job runs in the background and saves its result with a version. Screens read the latest and show "read today at 09:12". A new `jobs` call reports progress |
| **Entra ID** | `session.py` is the only place that asks who is signing. It asks once per request, so another identity source fits. Who is signing is never worked out once at startup |
| **Other people's access** | One function answers "which models may this person see", and every call goes through it. Today it answers "all" |
| **Inbox and Review** | New pages and calls beside Lineage, using the same confirm step, tokens and guard |
| **Teams** | It reads the same calls and links to a table or decision by its ID |
| **Status** | The core already has its data. Streamlit goes when the web app has this screen |

Three things will need a new decision then: "127.0.0.1 only", "the real project only reads", and the ledger living in git.

## 9. Tests and safety checks

**Tests:**

- **Service:** every call, every refusal in section 4, a wrong host, origin or content type, a used, old or swapped token, a missing tick, a wrong name, and facts or ledger that changed.
- **Same answers as `sign.py`:** the same input through both gives the same refusal, or the same entry apart from its time.
- **Practice copy:** what is in it and what isn't; each way of faking the permission; `sign.py` refused in a leftover folder.
- **Browser, on a temporary project:** open a failed table, pick, confirm, sign, see the result, withdraw. Then the same with the keyboard only, and axe-core on every screen and state.
- **Fixes:** each one, the FEC picture's bytes, and all pinned lineage results.

Browser tests use the Edge or Chrome already installed; Playwright downloads nothing. If no browser is found, they **fail** in the pipeline and in CI. They never skip quietly.

**Nine new safety checks** (the three planned for the old commit 3 are among them):

| Commit | Check |
| --- | --- |
| 1 | A practice copy is outside the repo, has no remote, holds nothing real, and signs only as the made-up signer, whom the real project refuses |
| 2 | The web app listens on this machine only, and refuses other hosts and sites |
| 2 | Only `scripts/web_app/` imports FastAPI, and it imports nothing from the AI side |
| 2 | Its pages load nothing from outside |
| 2 | Browser packages are pinned to exact versions and run no install scripts |
| 3 | Screens, the HTML view and counts never name a signer, and a person's words can't run as code |
| 4 | Only the two named calls can write, and they and the confirm step are refused unless this process made the practice copy |
| 4 | Sign needs the tick, the typed name, an unused token and unchanged facts |
| 5 | Withdraw needs the same |

**Expected counts.** Checks are exact; tests are estimates, and reports will give the runner's own number.

| | Now | 1 | 2 | 3 | 4 | 5 |
| --- | --- | --- | --- | --- | --- | --- |
| Safety checks | 222 | 223 | 227 | 228 | 230 | 231 |
| Tests, about | 2,375 | 2,394 | 2,435 | 2,455 | 2,500 | 2,525 |

**Must not move:** 114 ledger entries, the policy fingerprint `6b3e75fe035a4aeb`, the FEC model fingerprint `8c5f32754403e950`, the FEC picture and the pinned lineage results.

**CI:** the same job gains three steps before the tests: set up Node (`actions/setup-node` v7.2.0, pinned by commit), `npm ci --ignore-scripts`, and build. GitHub's Ubuntu machines already have Chrome. It
still uses no secrets. I expect **2 to 3 more minutes**, which is an estimate until commit 2 runs. **That is too close to the limit:** recent runs took 13 to 17 minutes of the 20 allowed. I recommend a
30-minute limit. The local pipeline builds the pages too.

## 10. Commits

| | What | You can see or check |
| --- | --- | --- |
| **1** | The practice copy and the three fixes. No new packages | `python scripts/practice_copy.py --with-examples` makes a practice copy and draws its HTML view, with the fixes |
| **2** | (After the rename to Counterscribe.) The service, its guard, the packages, CI, the new colors and mark, faster settings, and the Coverage screen | Open the web app on a practice copy and look through Coverage |
| **3** | Map, Table and Decisions, read only, with actions shown as allowed or not | Follow a failed table to its cause; see disabled actions and their reasons |
| **4** | Forms, confirm and Sign | **The first full demo of R-099:** open, pick, confirm, sign, see the result |
| **5** | Withdraw, sign again, the keyboard and screen reader pass, and the docs | The whole of R-099 |

- The fixes fit in the first commit: the web app reuses that drawing, and you see them in the HTML view at once.
- Full pipeline runs follow `CLAUDE.md`, with your local lines handled as before and never staged.
- Commit 2 is the only one that adds packages. I will show you the install commands first, and remind you to update Node.js to 24.24.0 or newer.
- **You see each screen before it is committed.** From commit 2 on I save screenshots of every new or changed screen to `Requirements/web-app/commit-N/`, from a `-WithExamples` practice
  copy: a laptop width, a narrow window, and a disabled, an error and a "not checked" state. The confirm step is captured without pressing Sign. Commit 1's show the three fixes.
- **Monday 28 December is the Snowflake import.** No full pipeline run that day without asking, and the trial block stays as it is.

## 11. Docs and requirement notes

**R-099,** once commit 4 is in: "Partly built. An owner can link, explain or accept a lineage gap by command. The web app shows the gaps, the actions and the decisions, and signing on screen works
in a practice copy only, with made-up data. Decisions are signed, kept in the ledger, never shown as traced, and need review when the facts change. Public models only. Left for the platform: signing on
screen for real, with sign-in at each signature, a second approver, reminders, and non-public models." After commit 5, withdrawing on screen is in a practice copy too.

**R-046,** once commit 4 is in: "Partly built. The web app has its Lineage screens, on one computer. On the real project it only reads; signing on screen is for practice copies only. Not built: Entra ID, a hosted
database, other people's access, and the other screens (Inbox, Review, Status, Models, Findings, AI Safety, Rulebook, settings)."

**N-012:** no claim of AA until the manual pass is done. I won't edit the requirements file; the wording above is for you to use.

**`docs/plans/lineage_decisions.md`:**

| Section | Change |
| --- | --- |
| Top | Commit 3 is replaced by `web_app.md` |
| 0 and 7 | "Review app" becomes "web app". The sketches stay |
| 7.1 | `run_web.ps1 -Practice`, and what the copy holds |
| 7.3 | The HTML view says "To decide, open the web app" |
| 11 and 13 | The new files; Streamlit's test tool becomes the browser test; the nine checks |
| 14 | Commit 3 becomes the five here |

**Others:** `docs/lineage_decisions.md` gains "Decide on a screen". `docs/ci.md` gains the new steps and limit. CLAUDE.md gets the rule in section 1.3, the key files and current work. `docs/plans/review_app.md` gets a
note that Inbox and Review move to the web app.

### What commit 2 settled (2026-12-27)

- **Colors.** Signature blue (`#2f7de1`) isn't in `PALETTE`: it is only inside the mark's own file. The names in `PALETTE` now say what a color is for.
- **The banner comes from `main.py`,** which hands it to the service when it made the copy itself. So `practice.made_here` is still asked by
  `lineage_signing.py` only, and the safety check on that didn't change.
- **What the pages take from Python** (colors, icons, name, motto, filters) is written by `scripts/build_web.py --generate` into `web/src/generated/`, which is
  committed. A build stops when it is out of date.
- **FastAPI also needs `opentelemetry-api`,** which section 3 missed. dbt had already installed it, so nothing changed.
- **Speed.** The settings file's text is parsed once for as long as it stays the same. A practice copy with examples went from 29.5 to 6.8 seconds, and a
  lineage run on it from about 2 to 0.3.
- **A tab on another site may link to the app** and open its first page. Every other request that another site starts is refused.

### What commit 3 settled (2026-12-27)

- **The drawing split.** `lineage_scene.py` works out where everything goes, as plain data. `lineage_draw.py` turns that into the HTML page and the committed
  picture, and the web app turns the same data into its own map. The FEC picture came out byte for byte the same before its new color.
- **One new color,** `line` (`#a9b4b6`), for plain boxes in both maps and the FEC picture. Only that color changed in the picture. Its outer frame shares
  the boxes' rule, so it took the darker line too.
- **A button and a signature ask the same checks.** They were split out of `to_sign` in `lineage_signing.py`, with the same words in the same order. `actions`
  and `about_decision` only read. A test compares them for every table and three signers.
- **Unreadable settings** have their own error (`UnreadableSettings`): the file and line in plain words, and the parser's words only when they can't repeat a value.
- **No single example map holds both** an "at risk" and an "accepted until" box: Contoso Sales has the first and Contoso Supply the second.
- **"Couldn't check" tables had nothing under To do** although the page points there. Each reason now has its own step
  (`lineage_steps.py`), or says plainly that there is none. A test does the step for one of them and sees the table pass.

### What commit 4 settled (2026-12-27)

- **One more call,** `POST /api/lineage/reviews/look`: whether what a check stands for was signed. The page asks it when Sign gets no answer it can read. It waits for a
  signature that is still being written, and ends the check, so a late request can't sign after "it wasn't signed". It writes nothing to the ledger. So three calls can
  be sent, and one of them writes. Commit 5 adds the second.
- **The lock** (question 6) is in the ledger store, so `sign.py` and the web app share it. The system holds it, and gives it back when a program stops. A second
  writer waits up to 10 seconds. The entries' format didn't change.
- **One module between a form and a signature,** `lineage_review.py`: it plans, works out "after" by running the same rules with the decision added in memory, compares at
  Sign, and is the only place on the screen's side that writes.
- **"This table's name"** is typed exactly, capitals too. Spaces at either end are ignored.
- **To do** opens the forms on the page where the core allows a decision. Elsewhere it still names the guide.
- **Old rows under a new name.** Each screen keeps an answer with what it was asked for, so another model, status, map or table takes the old one down in the same
  frame. Typing in Find keeps the rows until the new ones come.
- **Dates** are written "27 Mar 2027" everywhere on a screen (`lineage_screens.with_days`), except inside a name or a person's own words, and in the browser's own date
  box, which follows the browser's language. `sign.py` keeps 2027-03-27, which is also what it asks for.
- **Correcting a field** takes away its problem and its line in the list. The others stay, and Continue checks everything again.
- **No fixture changed.** Contoso Sales / Customers suits a link or an explanation, and Contoso Stores / Staff Uploads an exception.

### What commit 5 settled (2026-12-28)

- **Four calls can be sent, and two write:** `POST /api/lineage/sign` and `POST /api/lineage/withdraw`. A check made for the one never does the other. `GET .../tables/{id}/again` gives a signed
  decision's old answers and writes nothing.
- **`signing.revoke` can be told which ledger the person saw,** as `commit` already was. Another entry in between stops it. The command doesn't use it, and no entry's format changed.
- **What changed is worked out, not guessed:** each table's status then and now, the entries since, the signer and the date. It never names a person.
- **Sign again** marks an answer by asking `to_sign` about the old ones, so the form and the signature can't disagree. The page it opens is remembered once and is never in the address.
- **Change the link** opens with the old answers too, when there is one link to change. The owner asked for the name only.
- **On Decisions** the name to type is the first table's. When no table is left, it is the place's.
- **The HTML view still names the command,** not the web app (section 7.3 of the lineage decisions plan): on the real project the web app only reads.
- **The manual accessibility pass** is `docs/web_app_accessibility.md`. It hasn't been done, so nothing claims AA.

### The follow-up to commit 5 (2026-12-29)

- **CI has two jobs side by side:** the safety checks moved to their own, and both must pass. `ci_rules.py` finds a safety check group, a check or the unit tests that no job runs, and a
  job or step that could be skipped or fail unseen. A safety check asks it in one job and a unit test in the other, so each job notices when the other is gone.
- **Sign again** has its own title, "Sign this link again". Change the link keeps its own.
- **To do has no buttons.** What a signed decision asks for comes first, on every project. A line then points to Decide, so a table whose only other step is a setting never says "Nothing to do".
- **Every check brings each decision as it is now,** also when nothing is refused: the confirm step could already differ from a page read earlier. The rest of the page changes with Read again.

## 12. Risks

### Is this the right choice?

**Yes, given where it is going.** For these four screens alone, pages made on the server would be cheaper: no Node, no second language. But Inbox and Review will be heavily used, with editing,
filters and long lists, and those pages would then be rebuilt. The cost is real: a second set of tools to keep updated, and longer CI.

| Risk | What limits it |
| --- | --- |
| The browser packages: many small ones, from many people | Few direct ones, a week's wait, exact pins with checksums, no install scripts, and only React reaches the browser |
| FastAPI is still before 1.0, so an update can break things | An exact pin, and it is imported in one folder |
| Rules creep into the browser | The service refuses on its own, and tests call it without a browser |
| The practice permission is the first use of made-up signing outside tests | It lives in memory only, covers lineage decisions only, and has a safety check |
| Two screens apps at once confuse people | Different launchers and ports; Streamlit's gets nothing new |

## 13. The owner's answers (2026-12-26)

**Yes, as recommended:** a second local web server, with the CLAUDE.md wording in section 1.3; the packages in section 3; built pages made by a script; the practice permission; Contoso
data only; a lock for ledger writes, in commit 4; the 30-minute CI limit; no start-up code; and a separate `run_web.ps1`.

**The four changes:**

1. **On the real project the web app only reads,** until real sign-in exists (sections 2.2, 4, 6.3 and 11). The commit 4 check "Only the two named calls can write" covers it, so the counts
   stay at 230 and 231.
2. **The mark, the name and the new colors** (section 2.4), from commit 2 on.
3. **Screenshots before each commit** (section 10).
4. **No full pipeline run during the Snowflake import on 28 December,** without asking (section 10).
