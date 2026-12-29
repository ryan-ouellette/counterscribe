# The web app

Counterscribe's own screens, on your computer only. They show where each Power BI table's data comes from, where the trail stops, and what owners decided
about it. There are four: **Coverage**, **Map**, a page for each **table**, and **Decisions**. **You can sign a decision, withdraw it and sign it again, in a
practice copy only.** This project itself is only read here: sign with `sign.py`. The plan is in `docs/plans/web_app.md`.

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

Then open http://127.0.0.1:8510. **Press Ctrl+C in the window to stop it.** If you close the window instead, a practice copy's folder may stay in your temp
folder. Nothing in it can sign any more, and you can delete it.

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
- on the real project, that signing here works in a practice copy only. The core's own reason still comes first there, because `sign.py` would refuse too.

When nobody can sign on this computer, one line says so in place of those reasons.

For a table that couldn't be checked, **To do** gives the step for its reason, and only one Counterscribe acts on. When there is none, it says so.
A signed decision that needs a look, such as one that needs review, always comes first in To do. Where an owner can decide on this page, a line points to
**Decide**, which has the buttons. The lines for `organization.yml` are folded under **Settings that would also do it**: they are for whoever keeps that file.

When a link or an explanation is already signed and in use, its button says **Change the link** or **Change the explanation**. The form opens with what was
signed, and the confirm step says what the new one replaces.

## Sign a decision

In a practice copy only, in three steps.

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

In a practice copy only, on a table's page or on Decisions. Press **Withdraw** beside the decision, say why, and press **Continue**. The page shows what is taken back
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

## When something is wrong

If a settings file can't be read, the screen names the file and the line. The parser's own words are folded under "Technical details", and left out when
they could repeat something from the file.

## What keeps it on your computer

- It listens on 127.0.0.1 only. The address is fixed in the code, with no option for it.
- It refuses a request that names another address or comes from another site.
- Two calls write, one for Sign and one for Withdraw, and only in a practice copy that this same start of the app made. Anywhere else the app refuses them before looking at them, whatever the browser sends.
- Each needs a check that works once, for 10 minutes, for that one decision. A check made for signing can't withdraw. Everything is worked out again at the last press, and any difference stops it.
- Its pages load nothing from the internet, and nothing is kept in the browser's cache.
- It doesn't log what you ask for, and an error never repeats what you typed.
- An address holds a short code for a table, never its name, so no name lands in the browser's history.
- Every name and every typed word is shown as text, so none of it can run.
- It starts only on pages built from the source you have.
- It loads nothing from the AI side.

Eight safety checks prove these on every run.

**It can't tell a person from a program.** Another program on this computer, or an AI that controls the browser, could tick, type and press Sign or Withdraw. That is why
the real project is only read here until there is real sign-in.

## Colors and accessibility

Every color is in `lineage_draw.PALETTE`, once. After a change there, run `python scripts/build_web.py --generate`. A status always has an icon and its words. Tests check
every text color's contrast, the keyboard order, a narrow window, 400% zoom, and each state with axe-core. Nobody has done a full check by hand with a screen reader yet, so
this makes no claim of WCAG AA. [The checklist for it](web_app_accessibility.md) uses Narrator, which is part of Windows.
