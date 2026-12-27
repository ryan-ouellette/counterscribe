# The web app

Counterscribe's own screens, on your computer only. So far it has one: **Coverage**, which shows where each Power BI table's data comes from and where
the trail stops. It only reads. The plan for the rest is in `docs/plans/web_app.md`.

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
the old numbers down. "Couldn't check" always has its reason, and never counts as passed.

## What keeps it on your computer

- It listens on 127.0.0.1 only. The address is fixed in the code, with no option for it.
- It refuses a request that names another address, comes from another site, or tries to change something.
- Its pages load nothing from the internet, and nothing is kept in the browser's cache.
- It doesn't log what you ask for, and an error never repeats what you typed.
- It starts only on pages built from the source you have.
- It loads nothing from the AI side.

Four safety checks prove these on every run.

## Colors and accessibility

Every color is in `lineage_draw.PALETTE`, once. After a change there, run `python scripts/build_web.py --generate`. A status always has an icon and its words. Tests check
every text color's contrast, the keyboard order, a narrow window, 400% zoom, and each state with axe-core. Nobody has done a full check by hand with a screen reader yet, so
this makes no claim of WCAG AA.
