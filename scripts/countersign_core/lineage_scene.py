"""Where everything in a lineage picture goes, as plain data: boxes, wrapped words, icons and line paths (docs/plans/web_app.md, section 2.4).

    picture_scene(p)       one map, left to right: Scene
    story_scene(s)         the picture for the README, top to bottom
    legend_scenes()        the small samples a legend explains

lineage_draw.svg turns a scene into the SVG text of the lineage page and of the committed picture. The web app sends the same scene to the
browser, which draws the boxes itself. So the layout, the wrapping and the lines are worked out in one place.

No markup and no color: a look is only a name (lineage_draw has the style for it). Words are as they were given, so whoever draws them
escapes them or shows them as text. The same picture always gives the same scene.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass

from .lineage_graph import BROKEN, COULDNT, DECLARED, HIDDEN, NO_SOURCE, PARTLY, TRACED
from .lineage_layout import BETWEEN, BOX, Placed, lay_out
from .lineage_view import DASHED, DOTTED, GAP, GAPS, STEPS, WAVY, Box, Picture, Story, plural

# status -> the look of its words, icon and fill
STATUS_LOOK = {TRACED: "traced", PARTLY: "partly", DECLARED: "declared", BROKEN: "broken", NO_SOURCE: "none", COULDNT: "unknown"}
# each icon in a 12 by 12 square
RISK_ICONS = {"risk": "M6 1.4 11.2 10.6H.8ZM6 4.8V7.2M6 8.9V9", "accepted": "M6 .9a5.1 5.1 0 1 0 .01 0M6 3.2V6.2L8 7.4"}
ICONS = {TRACED: "M2.5 6.5 5 9 9.5 3.5", PARTLY: "M2.5 9.5 9.5 2.5", DECLARED: "M1.5 7q2.25-4 4.5-1t4.5-1", BROKEN: "M3 3 9 9M9 3 3 9",
         NO_SOURCE: "M2.5 6H9.5", COULDNT: "M4 4.4a2 2 0 1 1 2.8 1.8Q6 6.6 6 7.6M6 9.6V9.7"}
PILL = 124
GAP_LOOKS = tuple(GAPS.values())


# ---------------------------------------------------------------- what a scene is made of

@dataclass(frozen=True)
class Words:
    look: str
    x: int
    y: int
    text: str


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    wide: float
    tall: float
    round: float


@dataclass(frozen=True)
class Icon:
    x: int
    y: int
    path: str


@dataclass(frozen=True)
class Line:
    look: str                                            # solid, wavy, dotted or dashed
    path: str
    head: str                                            # its arrow


@dataclass(frozen=True)
class Group:
    look: str
    parts: tuple
    title: str = ""                                      # everything, for the tooltip
    row: str = ""                                        # the page it opens (lineage_view.Box.row)
    key: str = ""                                        # the box it draws


@dataclass(frozen=True)
class Scene:
    title: str
    width: int
    height: int
    parts: tuple


def clean(text: object) -> str:
    """Control and direction characters taken out, so a name can't change how the words around it read."""
    return "".join(c if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn") else " " for c in str(text))


# ---------------------------------------------------------------- measuring words

# About how wide a letter is, as a part of the font's size. A little generous, so the words fit whichever font is there
THIN_LETTERS, WIDE_LETTERS = set("ijlItf.,:;'|!()[] "), set("mwMWQO@%")


def _long(text: str, size: float) -> int:
    parts = sum(3 if c in THIN_LETTERS else 9 if c in WIDE_LETTERS else 7 if c.isupper() else 6 for c in text)     # tenths
    return math.ceil(parts * size / 10)


def _wrap(text: str | list[str], room: int, size: float) -> list[str]:
    """Lines that fit, broken after a space, an underscore, a dot, a slash or a dash, and inside a word only when it has none.
    A list: each part stays whole when a line can hold it."""
    if isinstance(text, list):
        out: list[str] = []
        for part in text:
            if out and _long(f"{out[-1]} {part}", size) <= room:
                out[-1] += f" {part}"
            else:
                *most, last = _wrap(part, room, size)
                if last == "\u2192" and most and _long(most[-1], size) <= room:
                    last = f"{most.pop()} {last}"        # an arrow may use the margin rather than stand alone
                out += [*most, last]
        return out
    words, word = [], ""
    for c in " ".join(text.split()):
        word += c
        if c in " _./-" or _long(word, size) > room - size:
            words.append(word)
            word = ""
    lines = [""]
    for w in words + [word]:
        if lines[-1] and _long(lines[-1] + w.rstrip(), size) > room:
            lines.append("")
        lines[-1] += w
    return [line.strip() for line in lines if line.strip()] or [""]


# ---------------------------------------------------------------- pieces

HEAD, EDGE, LINE_HEIGHT = 34, 22, 17


def outline(look: str, x: float, y: float, wide: float, tall: float) -> tuple[Rect, ...]:
    """At risk: square corners and one thick line. Accepted: round ends and a double line. Everything else: a plain box."""
    if look != "accepted":
        return (Rect(x, y, wide, tall, 0 if look == "risk" else 7),)
    round_ = min(18, tall / 2)
    return tuple(Rect(x + i, y + i, wide - 2 * i, tall - 2 * i, round_ - i) for i in (0, 3.5))


def _pill(status: str, x: int, y: int) -> Group:
    return Group(f"st-{STATUS_LOOK[status]}", (Rect(x, y, PILL, 20, 10), Icon(x + 6, y + 4, ICONS[status]), Words("p", x + 22, y + 14, status)))


def _curve(points: list[tuple[int, int]]) -> list[tuple[int, int, int, int, int, int, int, int]]:
    """Level where it leaves and arrives, one curve per step."""
    out = []
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        half = (x1 - x0) // 2
        out.append((x0, y0, x0 + half, y0, x1 - half, y1, x1, y1))
    return out


def _at(letter: str, x: float, y: float, down: bool) -> str:
    return f"{letter}{y:.1f} {x:.1f}" if down else f"{letter}{x:.1f} {y:.1f}"


def _wave(curves: list[tuple], down: bool) -> str:
    """A wave along the curves, level again before the arrow."""
    dots = []
    for c in curves:
        steps = max(8, int(math.dist(c[:2], c[6:])) // 3)
        for i in range(steps + 1):
            t = i / steps
            u = 1 - t                                    # products, not powers: the same digits on every system, so CI can compare
            a, b, d, e = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
            dots.append((a * c[0] + b * c[2] + d * c[4] + e * c[6], a * c[1] + b * c[3] + d * c[5] + e * c[7]))
    out, gone = [_at("M", *dots[0], down)], 0.0
    long = sum(math.dist(a, b) for a, b in zip(dots, dots[1:]))
    for (ax, ay), (bx, by) in zip(dots, dots[1:]):
        step = math.dist((ax, ay), (bx, by))
        if not step:
            continue
        gone += step
        size = 3.2 * math.sin(gone * 2 * math.pi / 13) * min(1.0, max(0.0, (long - gone) / 10))
        out.append(_at("L", bx - (by - ay) / step * size, by + (bx - ax) / step * size, down))
    return "".join(out)

def line(points: list[tuple[int, int]], look: str, down: bool = False) -> Line:
    """down: the line runs top to bottom, and each point is (how far down, how far across)."""
    x, y = points[-1]
    curves = _curve(points[:-1] + [(x - 6, y)])
    if look == WAVY:
        path = _wave(curves, down)
    else:
        pairs = [points[0]] + [c[i:i + 2] for c in curves for i in (2, 4, 6)]
        said = [f"{b} {a}" if down else f"{a} {b}" for a, b in pairs]
        path = f"M{said[0]}" + "".join("C" + " ".join(said[i:i + 3]) for i in range(1, len(said), 3))
    return Line(look, path, f"M{y} {x}l-4-8h8z" if down else f"M{x} {y}l-8-4v8z")


def _around(xa: int, ya: int, xb: int, yb: int, look: str) -> Line:
    """Between two boxes of one column, or back: around the left side."""
    bend = min(xa, xb) - 30
    return Line(look, f"M{xa} {ya}C{bend} {ya} {bend} {yb} {xb - 6} {yb}", f"M{xb} {yb}l-8-4v8z")


# ---------------------------------------------------------------- one map, left to right

def _words(b: Box, aside: bool) -> tuple[list[str], list[str]]:
    """A box's name and the smaller words under it, wrapped to its width. The steps of a chain have an arrow between them."""
    room = BOX - 22
    names = _wrap([f"{s} \u2192" for s in b.lines[:-1]] + b.lines[-1:], room - 18 * (b.look in RISK_ICONS), 12.5)       # room for its icon
    if b.native and not (b.status and not aside):
        return names, ["Native SQL"]
    if b.status and not aside:
        return names, []
    return names, _wrap(("at risk: " if b.look == "risk" else "") + b.sub, room, 11.5) if b.sub else []


def _mark(b: Box, aside: bool) -> list[str]:
    """The words of a signed decision inside a box. A map shows a table's beside its status instead."""
    return _wrap(b.mark, BOX - 22, 11.5) if b.mark and not (aside and b.status) else []


def _head(p: Picture, column: int, main: int, kinds: set[str]) -> str:
    """Every column has a heading. A column of one kind of thing is called that."""
    if column == main:
        return p.heads[2]
    if column < main and kinds == {HIDDEN}:              # it may be a source, or not
        return "Not shown"
    if column == 0:
        return p.heads[0]
    if column == main + 1:
        return p.used_by
    kinds = kinds - {GAP, HIDDEN}
    return next(iter(kinds)) if len(kinds) == 1 and kinds != {STEPS} else p.heads[1] if column < main else p.used_by


def place(p: Picture) -> tuple[dict, dict[str, int], Placed]:
    """(each box's words, its height, where everything goes)."""
    words = {k: _words(b, p.aside) for k, b in p.boxes.items()}
    heights = {k: 13 + LINE_HEIGHT * len(names) + (14 * len(subs) + 1 if subs else 24 if p.boxes[k].status and not p.aside else 4)
               + 14 * len(_mark(p.boxes[k], p.aside)) for k, (names, subs) in words.items()}
    placed = lay_out(heights, list(p.lines), p.zero, p.down, p.stay, p.order)
    main = max((placed.column[k] for k in p.zero), default=placed.columns - 1)
    if p.down:                                           # what feeds the table starts at the top, however much uses it
        over = min([placed.y[k] for k in p.boxes if placed.column[k] <= main] + [y for r in placed.routes.values() for c, y, _ in r if c <= main])
        placed.y.update({k: placed.y[k] - over for k in p.boxes if placed.column[k] <= main})
        placed.routes = {line: [(c, y - over * (c <= main), z) for c, y, z in r] for line, r in placed.routes.items()}
    return words, heights, placed

def picture_scene(p: Picture) -> Scene:
    words, heights, placed = place(p)
    main = max((placed.column[k] for k in p.zero), default=placed.columns - 1)
    left = [EDGE + 28 * bool(placed.beside) + c * (BOX + BETWEEN) for c in range(placed.columns)]
    width = left[-1] + BOX + EDGE + (18 + max([PILL] + [_long(b.mark, 11.5) for b in p.boxes.values() if b.status]) if p.aside else 0)

    def middle(k: str) -> int:
        return HEAD + placed.y[k] + heights[k] // 2
    out: list = [Words("h", x, 18, _head(p, c, main, {b.kind for k, b in p.boxes.items() if placed.column[k] == c}).upper()) for c, x in enumerate(left)]
    if p.aside:
        out.append(Words("h", left[-1] + BOX + 18, 18, "STATUS"))
    for (a, b), look in sorted(p.lines.items()):
        if (a, b) in placed.beside:
            out.append(_around(left[placed.column[a]], middle(a), left[placed.column[b]], middle(b), look))
            continue
        points = [(left[placed.column[a]] + BOX, middle(a))]
        for c, y, _ in placed.routes[(a, b)]:
            points += [(left[c], HEAD + y), (left[c] + BOX, HEAD + y)]
        out.append(line(points + [(left[placed.column[b]], middle(b))], look))
    for k in in_order(p, placed):
        b, x, y = p.boxes[k], left[placed.column[k]], HEAD + placed.y[k]
        names, subs = words[k]
        inside: list = [*outline(b.look, x, y, BOX, heights[k])]
        if b.look in RISK_ICONS:
            inside.append(Icon(x + BOX - 22, y + 9, RISK_ICONS[b.look]))
        inside += [Words("n", x + 11, y + 19 + i * LINE_HEIGHT, s) for i, s in enumerate(names)]
        below = y + 17 + len(names) * LINE_HEIGHT
        inside += [Words("q" if b.native else "s", x + 11, below + i * 14, s) for i, s in enumerate(subs)]
        if b.status and not p.aside:
            inside.append(_pill(b.status, x + 9, below - 11))
            if b.native:
                inside.append(Words("q", x + PILL + 15, below + 3, "Native SQL"))
        marks = _mark(b, p.aside)
        inside += [Words("k", x + 11, y + heights[k] - 14 * (len(marks) - i) + 3, s) for i, s in enumerate(marks)]
        out.append(Group(b.look + (" gap" if b.look in GAP_LOOKS else ""), tuple(inside), b.full or b.lines[0], b.row or "", k))
        if b.status and p.aside and k in p.zero:
            at = y + heights[k] // 2 - (18 if b.mark else 10)
            out.append(_pill(b.status, x + BOX + 18, at))
            if b.mark:
                out.append(Words("k", x + BOX + 22, at + 34, b.mark))
    return Scene(p.title, width, HEAD + placed.height + EDGE, tuple(out))


def in_order(p: Picture, placed: Placed) -> list[str]:
    """The boxes as they are read: column by column, top to bottom."""
    return sorted(p.boxes, key=lambda k: (placed.column[k], placed.y[k], k))


def columns(p: Picture) -> list[tuple[str, list[str]]]:
    """(a column's heading, its boxes top to bottom), left to right: the same picture as a list."""
    _, _, placed = place(p)
    main = max((placed.column[k] for k in p.zero), default=placed.columns - 1)
    found: dict[int, list[str]] = {}
    for k in in_order(p, placed):
        found.setdefault(placed.column[k], []).append(k)
    return [(_head(p, c, main, {p.boxes[k].kind for k in keys}), keys) for c, keys in sorted(found.items())]


# ---------------------------------------------------------------- the committed picture, top to bottom

SIDE, GUTTER, GAP_DOWN, STEP = 20, 128, 28, 19           # its margin, the room for the row headings, between rows, and a line of a list
MOST = 12                                                # measures named; the rest is a count

def _panel(x: int, y: int, wide: int, tall: int, title: str, inside: list) -> Group:
    return Group("used", (Rect(x, y, wide, tall, 7), Words("n", x + 12, y + 20, title), *inside), title)


def story_scene(s: Story) -> Scene:
    """Every step a row, every table a lane, what uses them below, a legend and nothing to click."""
    names = {k: _wrap(b.lines[0], 270, 12.5) for k, b in s.boxes.items()}
    kinds = [{b.kind for k, b in s.boxes.items() if s.at[k] == r} for r in range(len(s.rows))]
    subs = {k: b.sub if b.look in GAP_LOOKS or len(kinds[s.at[k]]) > 1 else "" for k, b in s.boxes.items()}
    wide = {k: max([_long(n, 12.5) for n in names[k]] + [_long(subs[k], 12), _long(b.mark, 12), PILL - 4 if b.status else 0]) + 24 for k, b in s.boxes.items()}
    for lane in s.lanes():                               # one width per table's own steps, so they stand in one straight lane
        alone = [k for k in lane if sum(s.at[o] == s.at[k] for o in lane) == 1]
        wide.update(dict.fromkeys(alone, max((wide[k] for k in alone), default=0)))
    tall = {k: 13 + LINE_HEIGHT * len(names[k]) + (15 if subs[k] else 24 if b.status else 2) + (15 if b.mark else 0) for k, b in s.boxes.items()}
    placed = lay_out(wide, list(s.lines), order=s.order, at=s.at, lanes=s.lanes())
    tops, y = [], 88
    for r in range(len(s.rows)):
        tops.append(y)
        y += max(tall[k] for k in s.boxes if s.at[k] == r) + GAP_DOWN
    y += 16                                              # room for the lines that fan out to what uses the tables
    deep = [max(tall[k] for k in s.boxes if s.at[k] == r) for r in range(len(s.rows))]
    x = {k: SIDE + GUTTER + placed.y[k] for k in s.boxes}

    # what uses the model: its reports, its measures, and the catalog metric of each
    shown = s.measures[:MOST]
    linked = [m for m in shown if m.metric]
    counted = plural(len(s.measures), "measure") + (f", {plural(s.calculated, 'calculated column')}" if s.calculated else "")
    lists = [m.name for m in shown] + ([f"and {len(s.measures) - MOST} more"] if len(s.measures) > MOST else [])
    measures_wide = max([_long(counted, 12.5)] + [_long(n, 12) for n in lists]) + 24
    metrics = plural(len({m.metric for m in s.measures if m.metric}), "catalog metric")
    metric_wide = max([_long(m.metric, 12) for m in linked] + [0])
    metrics_wide = max(_long(metrics, 12.5), metric_wide + 14 + _long("signed link", 12) + 18) + 24
    report_lines = {r.name: ["report on this model,", "no visuals yet"] if r.empty else ["report"] for r in s.reports}
    reports_wide = max([_long(r.name, 12.5) for r in s.reports] + [_long(w, 12) for v in report_lines.values() for w in v] + [0]) + 24
    decided = any(b.mark for b in s.boxes.values()) or DOTTED in s.lines.values()
    legend = LEGEND if decided else [x for x in LEGEND if x[0] != DOTTED]
    parts = ([reports_wide] if s.reports else []) + ([measures_wide] if s.measures or s.calculated else []) + ([metrics_wide] if linked else [])
    summary_wide, legend_wide = max(_long(s.title, 18), _long(s.summary, 13)), sum(75 + _long(w, 12) for _, w in legend)
    inner = max(placed.height, sum(parts) + 46 * (len(parts) - 1), summary_wide - GUTTER, legend_wide - GUTTER)
    width = GUTTER + inner + 2 * SIDE
    right = width - SIDE
    lines_tall = 34 + STEP * len(lists)
    y_metrics = right - metrics_wide
    x_measures = (y_metrics - 46 if linked else right) - measures_wide
    height = y + (max(lines_tall, len(s.reports) * 74) if parts else -GAP_DOWN - 16) + 52

    out: list = [Words("big", SIDE, 34, s.title), Words("sum", SIDE, 57, s.summary)]
    for r, heading in enumerate(s.rows + (["Used by"] if parts else [])):
        at = tops[r] + deep[r] // 2 + 4 if r < len(s.rows) else y + 20
        said = _wrap(heading.upper(), GUTTER - 14, 13)
        out += [Words("hh", SIDE, at - 7 * (len(said) - 1) + 14 * i, w) for i, w in enumerate(said)]
    for (a, b), look in sorted(s.lines.items()):
        if (a, b) in placed.beside:                      # it closes a loop: around the side
            out.append(_around(x[a], tops[s.at[a]] + tall[a] // 2, x[b], tops[s.at[b]] + tall[b] // 2, look))
            continue
        points = [(tops[s.at[a]] + tall[a], x[a] + wide[a] // 2)]
        for r, across, _ in placed.routes[(a, b)]:
            points += [(tops[r], SIDE + GUTTER + across), (tops[r] + deep[r], SIDE + GUTTER + across)]
        out.append(line(points + [(tops[s.at[b]], x[b] + wide[b] // 2)], look, down=True))

    def below(tables: set[str], to: int, top: int) -> None:
        for t in sorted(tables, key=s.order.index):
            under = [(tops[s.at[t]] + tall[t], x[t] + wide[t] // 2)]
            if s.at[t] < len(s.rows) - 1:                # another row of tables is below this one
                under.append((tops[-1] + deep[-1], under[0][1]))
            out.append(line(under + [(top, to)], "solid", down=True))
    if parts:
        for i, r in enumerate(s.reports):
            below(r.tables, SIDE + GUTTER + reports_wide // 2, y + 74 * i)
        if s.measures or s.calculated:
            below(s.feeds, x_measures + measures_wide // 2, y)
    for k in sorted(s.boxes, key=lambda k: (s.at[k], x[k], k)):
        b, top = s.boxes[k], tops[s.at[k]]
        inside: list = [Rect(x[k], top, wide[k], tall[k], 7)]
        inside += [Words("n", x[k] + 12, top + 19 + i * LINE_HEIGHT, n) for i, n in enumerate(names[k])]
        under = top + 17 + LINE_HEIGHT * len(names[k])
        if subs[k]:
            inside.append(Words("w", x[k] + 12, under, subs[k]))
        elif b.status:
            inside.append(_pill(b.status, x[k] + 10, under - 11))
        if b.mark:
            inside.append(Words("k", x[k] + 12, top + tall[k] - 12, b.mark))
        out.append(Group(b.look + (" gap" if b.look in GAP_LOOKS else ""), tuple(inside), b.full or b.lines[0], key=k))
    for i, r in enumerate(s.reports):
        top, said = y + 74 * i, report_lines[r.name]
        out.append(_panel(SIDE + GUTTER, top, reports_wide, 32 + 15 * len(said), r.name, [
            Words("w", SIDE + GUTTER + 12, top + 37 + 15 * j, w) for j, w in enumerate(said)]))
    if s.measures or s.calculated:
        out.append(_panel(x_measures, y, measures_wide, lines_tall, counted, [
            Words("m" if i < len(linked) else "w", x_measures + 12, y + 41 + STEP * i, n)
            for i, n in enumerate(lists)]))
    if linked:
        marks: list = []
        for i, m in enumerate(linked):
            at = y + 41 + STEP * i
            out.append(line([(x_measures + measures_wide, at - 4), (y_metrics, at - 4)], "solid"))
            marks.append(Words("m", y_metrics + 12, at, m.metric))
            after = y_metrics + 12 + metric_wide + 14
            marks.append(Group(f"st-{STATUS_LOOK[TRACED]}", (Icon(after, at - 10, ICONS[TRACED]), Words("l", after + 16, at, "signed link"))) if m.signed else
                         Words("w", after, at, "not signed"))
        out.append(_panel(y_metrics, y, metrics_wide, 34 + STEP * len(linked), metrics, marks))
    at = SIDE
    for look, said in legend:
        out.append(Group("", (line([(at, height - 20), (at + 44, height - 20)], look), Words("w", at + 52, height - 16, said))))
        at += 75 + _long(said, 12)
    return Scene(s.title, width, height, tuple(out))


LEGEND = (("solid", "recorded, or read from the query"), (WAVY, "declared in settings"), (DOTTED, "declared by an owner"), (DASHED, "a gap"))


def legend_scenes() -> list[tuple[str, Scene]]:
    """(what it means, its small sample): the lines, then the gaps, then what is at risk and what was accepted."""
    out = [(said, Scene("", 50, 12, (line([(0, 6), (48, 6)], look),))) for look, said in LEGEND]
    out += [(said, Scene("", 30, 16, (Group(look, (Rect(1, 1, 28, 14, 3),)),))) for look, said in (
        ("broken", "gap in the chain"), ("none", "no source at all"), ("unknown", "couldn't be checked"))]
    return out + [(said, Scene("", 48, 22, (Group(look, (*outline(look, 2, 2, 44, 18), Icon(18, 5, RISK_ICONS[look]))),))) for look, said in (
        ("risk", "at risk"), ("accepted", "accepted risk, until its date"))]
