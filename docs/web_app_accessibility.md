# Checking the web app by hand: keyboard and Narrator

The tests check contrast, focus and structure. They can't tell whether the app makes sense when you only hear it. This walk-through does, in about 30 minutes.
**Until you have done it and it passes, nobody should say the app meets WCAG AA.** It covers the parts of WCAG 2.1 AA that a person has to judge, not all of it.

Use a practice copy. You will sign and withdraw made-up decisions in it.

```powershell
powershell -ExecutionPolicy Bypass -File .\run_web.ps1 -Practice -WithExamples
```

Open http://127.0.0.1:8510 in Edge.

## The keys

| Key | What it does |
| --- | --- |
| Windows + Ctrl + Enter | Turns Narrator on and off |
| Tab, Shift + Tab | Next and previous button, link or field |
| Enter, Space | Press a button. Space ticks a box |
| Caps Lock + down arrow | Reads on from here |
| Caps Lock + F7 | Lists the headings, links and landmarks |
| H, D and T | Next heading, landmark and table, in scan mode |
| Caps Lock + Space | Turns scan mode on and off. Turn it off to type in a field |
| Ctrl | Stops the voice |

## Part 1: the keyboard only, with Narrator off

Put the mouse aside.

- [ ] The first Tab on a page shows "Skip to content". Enter takes you past the menu.
- [ ] You always see where you are: every stop has a clear ring around it.
- [ ] Tab goes in reading order and never gets stuck, also in the map.
- [ ] **Coverage:** pick a model and a status, type in Find, and open a table.
- [ ] **Map:** scroll the picture with the arrow keys, and switch to List.
- [ ] **Table:** open a form and press Cancel. You are back on the button you pressed.
- [ ] Sign one decision (Part A of [the demo](web_app.md)) without the mouse.
- [ ] Withdraw one (Part C) without the mouse.
- [ ] Set the browser to 400% zoom. Nothing is cut off, and only the picture scrolls sideways.

## Part 2: with Narrator on

Look away from the screen where you can.

| Do this | You should hear |
| --- | --- |
| Open each of the four screens | Its name, as a heading |
| Change the status filter on Coverage | How many tables are shown now |
| Move through the table of tables | Each value with its column's name. A status in words, never only a color |
| Open a map and choose List | Every box, its status, and what feeds it |
| Tab to an action you can't use | That it is unavailable, and why |
| Press Continue on an empty form | "There are 3 problems", then each one. In a field: its name, its hint and what is wrong |
| Reach the confirm step | "You are about to sign", then what is signed, and the table with Now and After |
| Tab to Sign before you tick and type | What is still missing |
| Press Sign | "Signed", then the table's new status, without looking for it |
| On Decisions, Tab through the buttons | "Withdraw the link for ...", not only "Withdraw" |
| Press Withdraw and go through it | The same as for Sign, with "Withdrawn" at the end |
| Press Sign again under Needs review | "1 answer no longer fits", and which one. The form's heading above it is "Sign this link again" |

- [ ] Every line above was as described.
- [ ] Nothing important was only visible, and nothing was read twice in a way that confuses.
- [ ] You could sign and withdraw, and knew at each step what would happen.

## Part 3: a message you didn't expect

- [ ] Reach the confirm step in one tab. In a second tab, sign something else. Go back and press Sign. You hear that nothing was signed, and that someone signed something else
  in the meantime.
- [ ] Stop the app with Ctrl+C, then press Read again. You hear that the app isn't answering.

## Write down what you find

| Where | What happened | What you expected |
| --- | --- | --- |
| | | |

Anything you couldn't do, or couldn't understand without looking, is a problem to fix first. Note the date, the Windows and Edge versions, and who did it.
