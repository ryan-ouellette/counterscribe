# The web app

Counterscribe's own screens, on your computer only. They show where each Power BI table's data comes from, where the trail stops, and what owners decided
about it. There are four: **Coverage**, **Map**, a page for each **table**, and **Decisions**. They only read. The plan for the rest is in `docs/plans/web_app.md`.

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
missing link, explain how it's loaded, or accept it as an exception. None of them can be used on this screen yet, and each says why:

- the core's own reason, when signing would be refused (the same check that `sign.py` makes);
- "Signing on this screen is not built yet.", in a practice copy, when the core would allow it;
- on the real project, that signing here works in a practice copy only. The core's own reason still comes first there, because `sign.py` would refuse too.

When nobody can sign on this computer, one line says so in place of those reasons.

For a table that couldn't be checked, **To do** gives the step for its reason, and only one Counterscribe acts on. When there is none, it says so.

## Decisions

Everything owners signed about a gap, with the ones to look at first: needs review, ends soon, please confirm, in use, couldn't be checked, ended, no longer
needed and withdrawn. A group with nothing in it isn't shown. Each says a role and a date, and never the signer's name. Withdraw and Sign again are shown the same way as the
actions above.

## When something is wrong

If a settings file can't be read, the screen names the file and the line. The parser's own words are folded under "Technical details", and left out when
they could repeat something from the file.

## What keeps it on your computer

- It listens on 127.0.0.1 only. The address is fixed in the code, with no option for it.
- It refuses a request that names another address, comes from another site, or tries to change something.
- Its pages load nothing from the internet, and nothing is kept in the browser's cache.
- It doesn't log what you ask for, and an error never repeats what you typed.
- An address holds a short code for a table, never its name, so no name lands in the browser's history.
- Every name and every typed word is shown as text, so none of it can run.
- It starts only on pages built from the source you have.
- It loads nothing from the AI side.

Five safety checks prove these on every run.

## Colors and accessibility

Every color is in `lineage_draw.PALETTE`, once. After a change there, run `python scripts/build_web.py --generate`. A status always has an icon and its words. Tests check
every text color's contrast, the keyboard order, a narrow window, 400% zoom, and each state with axe-core. Nobody has done a full check by hand with a screen reader yet, so
this makes no claim of WCAG AA.
