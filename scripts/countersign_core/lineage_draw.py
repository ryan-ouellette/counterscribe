"""Draws the lineage view (lineage step L1, commit 4): one self-contained HTML page, and one picture for the README.

    page(view, public)     the whole HTML file
    picture(p)             one map in it, left to right
    story(s)               the picture for the README, top to bottom
    map_css(colors)        a map's style, for the web app

Where everything goes is worked out in lineage_scene.py, as plain data. Here it becomes text.

The page asks for nothing: its styles and its one script are inside it, and a content policy names them by hash and refuses
everything else, so a mistake can't reach out and a name that looks like code can't run. Every name goes through esc(), and none
ever enters the script: the script only shows and hides what is already there.

Every color is in PALETTE, once (a dark mode comes later). Every status has an icon and its name in words, and every gap has a
dashed border, so nothing depends on color. PAIRS lists each text color with what it sits on, and a test holds them to 4.5 to 1.
The same view gives the same bytes.
"""

from __future__ import annotations

import base64
import hashlib
from html import escape
from string import Template

from .lineage_decision import CONFIRM, WORDS as KIND_WORDS, day_words
from .lineage_graph import BROKEN, COULDNT, DECLARED, NO_SOURCE, PARTLY, STATUSES, TRACED
from .lineage_rules import IN_CATALOG
from .lineage_scene import ICONS, RISK_ICONS, STATUS_LOOK, Icon, Line, Rect, Words, clean, legend_scenes, picture_scene, story_scene
from .lineage_usage import ACCEPTED, AT_RISK, NO_RISK, POSSIBLY, Usage
from .lineage_view import DOTTED, ModelView, Picture, Story, TableView, View, plural, seen_words, sentence
from .product import NAME as PRODUCT

# The owner's palette of 2026-12-26 (docs/plans/web_app.md, section 2.4), named by use. The web app gets it from here too (scripts/build_web.py).
# border goes around cards and tables, and is decoration only. line is the outline of a plain box in a map. A line that means something, or goes
# around a control, uses muted or the brand.
PALETTE = {
    "page": "#f8f6f2", "white": "#ffffff", "border": "#e2dfd8", "line": "#a9b4b6", "brand": "#174c5a", "selected": "#e4f1f4", "text": "#17262b", "muted": "#54646a",
    "traced": "#1f6b45", "on_traced": "#e0f1e6", "declared": "#2b5f8a", "on_declared": "#e3eef8", "partly": "#8a4b12", "on_partly": "#fbead8",
    "broken": "#a52a2a", "on_broken": "#fbe3e1", "unknown": "#6b5300", "on_unknown": "#f8efcf", "none": "#54646a", "on_none": "#eceeee",
}
# status -> (its class, text, fill)
LOOKS = {s: (c, c, f"on_{c}") for s, c in STATUS_LOOK.items()}
# every text color and what it is drawn on
PAIRS = [(text, fill) for _, text, fill in LOOKS.values()] + [(text, "white") for _, text, _ in LOOKS.values()] + [
    (text, fill) for text in ("text", "muted", "brand") for fill in ("white", "page", "selected")] + [
    ("text", fill) for _, _, fill in LOOKS.values()] + [("white", "brand")]
WORDS = {TRACED: "to a recorded original source", PARTLY: "one branch ends badly", DECLARED: "a source somebody declared",
         BROKEN: "nothing builds what it reached", NO_SOURCE: "typed in or generated", COULDNT: "never counts as passing"}
FONT = "'Segoe UI',system-ui,-apple-system,Roboto,Helvetica,Arial,sans-serif"

_SVG = Template(f"""
.lin{{font-family:{FONT};fill:$text}}
.lin .bg{{fill:$white}}
.lin .h{{font-size:11px;font-weight:600;letter-spacing:.06em;fill:$muted}}
.lin .n{{font-size:12.5px;font-weight:600}}
.lin .s{{font-size:11.5px;fill:$muted}}
.lin .big{{font-size:18px;font-weight:600}}
.lin .sum{{font-size:13px;fill:$muted}}
.lin .hh{{font-size:12px;font-weight:600;letter-spacing:.03em;fill:$muted}}
.lin .w{{font-size:12px;fill:$muted}}
.lin .m,.lin .l{{font-size:12px}}
.lin .l{{font-weight:600}}
.lin .q{{font-size:11.5px;font-weight:600;fill:$brand}}
.lin .p{{font-size:12px;font-weight:600}}
.lin rect{{fill:$white;stroke:$line;stroke-width:1.2}}
.lin .table rect{{stroke:$brand;stroke-width:1.8}}
.lin .focus rect{{fill:$selected;stroke:$brand;stroke-width:2.4}}
.lin .risk rect{{stroke:$partly;stroke-width:2}}
.lin .broken rect{{fill:$on_broken;stroke:$broken;stroke-width:1.6;stroke-dasharray:6 4}}
.lin .none rect{{fill:$on_none;stroke:$none;stroke-width:1.6;stroke-dasharray:6 4}}
.lin .unknown rect{{fill:$on_unknown;stroke:$unknown;stroke-width:1.6;stroke-dasharray:6 4}}
.lin .gap .s,.lin .gap .w{{fill:$text}}
.lin .e{{fill:none;stroke:$muted;stroke-width:1.5}}
.lin .e.dashed{{stroke:$none;stroke-dasharray:6 4}}
.lin .e.wavy{{stroke:$brand}}
.lin .a{{fill:$muted}}
.lin .a.dashed{{fill:$none}}
.lin .a.wavy{{fill:$brand}}
.lin .i{{fill:none;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}}
""" + "".join(f".lin .st-{c} rect{{fill:${fill};stroke:none}}.lin .st-{c} text{{fill:${text}}}.lin .st-{c} .i{{stroke:${text}}}\n"
              for c, text, fill in LOOKS.values()))
SVG_CSS = _SVG.substitute(PALETTE)

# What a signed decision adds. Apart, so a picture without one keeps the bytes it had
_DECIDED = Template("""
.lin .k{font-size:11.5px;font-weight:600;fill:$text}
.lin .e.dotted{stroke:$brand;stroke-width:2.6;stroke-linecap:round;stroke-dasharray:.1 6}
.lin .a.dotted{fill:$brand}
""")
DECIDED_CSS = _DECIDED.substitute(PALETTE)

# At risk or accepted: they differ by shape and icon, not only by color. Only the page draws these, so the committed picture keeps its bytes
_RISK = Template("""
.lin .risk>rect{stroke:$partly;stroke-width:3}
.lin .accepted>rect{stroke:$unknown;stroke-width:1.4}
.lin .risk>.i{stroke:$partly}
.lin .accepted>.i{stroke:$unknown}
""")
RISK_CSS = _RISK.substitute(PALETTE)

# A box for something this person may not see. The web app's maps only: nobody signs in to a file
_CLOSED = Template("""
.lin .closed rect{fill:$page;stroke:$muted;stroke-width:1.4;stroke-dasharray:2 4}
.lin .closed .n{fill:$muted;font-weight:400}
""")


def map_css(colors: dict[str, str]) -> str:
    """The style of a map with these colors by name: the web app gives the names of its own (scripts/build_web.py)."""
    return "".join(part.substitute(colors) for part in (_SVG, _DECIDED, _RISK, _CLOSED))


PAGE_CSS = SVG_CSS + DECIDED_CSS + RISK_CSS + Template(f"""
*{{box-sizing:border-box}}
[hidden]{{display:none!important}}
body{{margin:0;background:$page;color:$text;font:15px/1.45 {FONT}}}
main{{max-width:1500px;margin:0 auto;padding:28px 32px 60px}}
h1{{font-size:28px;line-height:1.2;margin:4px 0}}
h2{{font-size:26px;line-height:1.2;margin:0 0 4px;overflow-wrap:anywhere}}
h3{{font-size:13px;color:$muted;margin:18px 0 6px}}
p{{margin:4px 0}}
.eyebrow{{color:$brand;font-size:12.5px;font-weight:600;letter-spacing:.07em;text-transform:uppercase}}
.muted{{color:$muted}}
.small{{font-size:13px}}
.notice{{background:$on_unknown;color:$text;border-left:4px solid $unknown;padding:9px 13px;margin:14px 0;border-radius:4px}}
.bar{{display:flex;flex-wrap:wrap;gap:10px 14px;align-items:center;margin:18px 0}}
.switch{{display:inline-flex;border:1px solid $muted;border-radius:8px;overflow:hidden}}
.switch button{{border:0;border-radius:0}}
button,select,input{{font:inherit;color:$text;background:$white;border:1px solid $muted;border-radius:8px;padding:8px 14px}}
select{{max-width:420px}}
button{{cursor:pointer}}
button[aria-pressed=true]{{background:$brand;color:$white;font-weight:600}}
:focus-visible{{outline:3px solid $brand;outline-offset:2px}}
label{{display:inline-flex;gap:8px;align-items:center;color:$muted;font-size:13.5px}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:16px 0}}
.tile,.card{{background:$white;border:1px solid $border;border-radius:10px;padding:14px 16px}}
.tile b{{display:block;font-size:30px;line-height:1.1}}
.tile span{{display:flex;gap:6px;align-items:center;font-weight:600}}
.split{{display:grid;grid-template-columns:minmax(0,1fr) 350px;gap:20px;align-items:start}}
.side{{position:sticky;top:16px;border:2px solid $brand}}
.scroll{{overflow-x:auto;background:$white;border:1px solid $border;border-radius:10px}}
.map{{background:$white;border:1px solid $border;border-radius:10px;overflow:hidden}}
.tools{{display:flex;flex-wrap:wrap;gap:6px;align-items:center;justify-content:flex-end;padding:8px 10px;border-bottom:1px solid $border}}
.tools .muted{{margin-right:auto}}
.tools button{{padding:4px 11px;min-width:36px}}
.frame{{cursor:grab;overflow:hidden}}
.frame.held{{cursor:grabbing}}
.frame:focus-visible{{outline-offset:-3px}}
.frame svg{{display:block;user-select:none}}
table{{border-collapse:collapse;width:100%;background:$white}}
th{{text-align:left;font-size:13px;color:$muted;font-weight:600;padding:11px 14px;border-bottom:1px solid $muted;white-space:nowrap}}
td{{padding:10px 14px;border-bottom:1px solid $border;vertical-align:top;overflow-wrap:break-word}}
td small,li small{{display:block;color:$muted;font-size:13px}}
tr.on td{{background:$selected}}
td button{{border:0;background:none;padding:0;font-weight:600;text-align:left;color:$text;text-decoration:underline;text-decoration-color:$muted;text-underline-offset:3px}}
.pill{{display:inline-flex;align-items:center;gap:5px;border-radius:999px;padding:2px 10px 2px 7px;font-size:13px;font-weight:600;white-space:nowrap}}
.mark{{display:inline-block;border:1px dashed $broken;color:$broken;border-radius:4px;padding:0 5px;font-size:12px;font-weight:600;margin-top:4px}}
.said{{display:block;font-size:12.5px;font-weight:600;margin-top:4px}}
.decision{{border-left:3px solid $brand;padding:2px 0 2px 12px;margin:0 0 12px}}
.decision.off{{border-left-style:dashed;border-left-color:$unknown}}
.sql{{color:$brand;font-weight:600}}
.risky{{color:$partly;font-weight:600}}
.ic{{width:13px;height:13px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}}
.way{{list-style:none;margin:0 0 12px;padding:0}}
.way li{{border:1px solid $border;border-radius:8px;padding:7px 11px;font-weight:600;overflow-wrap:anywhere}}
.way li+li{{margin-top:19px;position:relative}}
.way li+li::before{{content:"\\2193";position:absolute;top:-20px;left:14px;color:$muted;font-weight:400}}
.way .broken{{background:$on_broken;border:1.6px dashed $broken}}
.way .unknown{{background:$on_unknown;border:1.6px dashed $unknown}}
.way .none{{background:$on_none;border:1.6px dashed $none}}
.way .broken small,.way .unknown small,.way .none small{{color:$text}}
.way .focus{{background:$selected;border:2px solid $brand}}
.asked{{margin:0;display:grid;grid-template-columns:auto 1fr;gap:6px 12px}}
.asked dt{{font-weight:600}}
.asked dd{{margin:0}}
.Yes{{color:$traced}}.No{{color:$broken}}.Not{{color:$unknown}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px;margin-top:18px}}
.card h3:first-child{{margin-top:0}}
.owner{{margin-top:16px}}
.card .owner:first-child{{margin-top:0}}
.apart{{margin-top:10px}}
.apart summary{{cursor:pointer;color:$brand;font-weight:600;margin-bottom:6px}}
.todo{{white-space:pre-wrap;overflow-wrap:anywhere;font-family:inherit;margin:0 0 10px}}
ul{{margin:4px 0;padding-left:20px}}
.legend{{display:flex;flex-wrap:wrap;gap:8px 22px;margin:12px 2px;font-size:13px;color:$muted;align-items:center}}
.legend svg{{vertical-align:middle;margin-right:7px}}
[data-open]{{cursor:pointer}}
@media(max-width:1000px){{.split{{grid-template-columns:minmax(0,1fr)}}.side{{position:static}}main{{padding:20px 16px}}}}
""" + "".join(f".t-{c}{{background:${fill};color:${text}}}.n-{c}{{color:${text}}}\n" for c, text, fill in LOOKS.values())
).substitute(PALETTE)

# Shows and hides what is in the page. No name is ever in here: it reads ids and data- attributes only.
SCRIPT = """
(function () {
  'use strict';
  var state = {screen: 'coverage', by: 'model', model: '', source: '', consumer: '', table: ''};
  var all = function (q, from) { return Array.prototype.slice.call((from || document).querySelectorAll(q)); };
  var one = function (id) { return document.getElementById(id); };
  ['model', 'source', 'consumer', 'table'].forEach(function (name) {
    var box = one('pick-' + name);
    if (!box) { return; }
    state[name] = box.value;
    box.addEventListener('change', function () { state[name] = box.value; show(); });
  });
  var maps = all('[data-map]').map(function (box) {
    var frame = box.querySelector('.frame'), svg = frame.querySelector('svg'), focus = svg.querySelector('.focus rect');
    var w = +svg.getAttribute('width'), h = +svg.getAttribute('height');
    var wide = 0, tall = 0, scale = 0, fitted = true, x = w / 2, y = h / 2, held = null;
    function num(name) { return +focus.getAttribute(name); }
    function centre() {
      x = focus ? num('x') + num('width') / 2 : w / 2;
      y = focus ? num('y') + num('height') / 2 : h / 2;
    }
    function draw() {
      var seenW = wide / scale, seenH = tall / scale;
      x = seenW >= w ? w / 2 : Math.min(w - seenW / 2, Math.max(seenW / 2, x));
      y = seenH >= h ? h / 2 : Math.min(h - seenH / 2, Math.max(seenH / 2, y));
      svg.setAttribute('width', wide);
      svg.setAttribute('height', tall);
      svg.setAttribute('viewBox', [x - seenW / 2, y - seenH / 2, seenW, seenH].join(' '));
      box.querySelector('[data-scale]').textContent = Math.round(scale * 100) + '%';
    }
    function lowest() { return Math.min(0.25, wide / w); }
    function fit() {
      var most = focus ? Math.max(360, window.innerHeight * 0.75) : Infinity;
      scale = Math.min(1, wide / w);
      if (h * scale > most) { scale = Math.max(most / h, Math.min(scale, 0.6)); }
      tall = Math.round(Math.max(120, Math.min(most, h * scale)));
      fitted = true;
      centre();
      draw();
    }
    function zoom(to, px, py) {
      to = Math.min(3, Math.max(lowest(), to));
      if (px === undefined) {
        if (fitted) { centre(); }
      } else {
        x += (px - wide / 2) * (1 / scale - 1 / to);
        y += (py - tall / 2) * (1 / scale - 1 / to);
      }
      scale = to;
      fitted = false;
      draw();
    }
    var does = {out: function () { zoom(scale / 1.25); }, in: function () { zoom(scale * 1.25); }, fit: fit, full: function () { zoom(1); }};
    all('[data-zoom]', box).forEach(function (b) { b.addEventListener('click', does[b.dataset.zoom]); });
    frame.addEventListener('wheel', function (e) {
      if (!e.ctrlKey) { return; }
      e.preventDefault();
      var at = frame.getBoundingClientRect(), by = Math.max(-50, Math.min(50, e.deltaY * (e.deltaMode ? 20 : 1)));
      zoom(scale * Math.exp(-by * 0.006), e.clientX - at.left, e.clientY - at.top);
    }, {passive: false});
    frame.addEventListener('keydown', function (e) {
      var step = 60 / scale, moves = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step]}[e.key];
      if (e.ctrlKey || e.metaKey || e.altKey) { return; }
      if (e.key === '+' || e.key === '=') { does.in(); } else if (e.key === '-') { does.out(); } else if (e.key === '0') { fit(); } else if (moves) {
        x += moves[0]; y += moves[1]; fitted = false; draw();
      } else { return; }
      e.preventDefault();
    });
    frame.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 || e.pointerType === 'touch' || e.target.closest('g')) { return; }
      held = [e.clientX, e.clientY];
      frame.setPointerCapture(e.pointerId);
      frame.classList.add('held');
    });
    frame.addEventListener('pointermove', function (e) {
      if (!held) { return; }
      x -= (e.clientX - held[0]) / scale; y -= (e.clientY - held[1]) / scale;
      held = [e.clientX, e.clientY];
      fitted = false;
      draw();
    });
    ['pointerup', 'pointercancel'].forEach(function (name) {
      frame.addEventListener(name, function () { held = null; frame.classList.remove('held'); });
    });
    return function () {                                 /* it is on the screen: a first look fits, a later one keeps its zoom */
      var now = frame.clientWidth;
      if (!now || now === wide) { return; }
      wide = now;
      if (fitted) { fit(); } else { scale = Math.max(scale, lowest()); draw(); }
    };
  });
  window.addEventListener('resize', function () { maps.forEach(function (wake) { wake(); }); });
  function show() {
    var pane = state.screen === 'coverage' ? 'cov-' + state.model :
      state.screen === 'table' ? 'tab-' + state.table :
      state.by === 'model' ? 'map-' + state.model : state.by === 'source' ? 'src-' + state.source : 'con-' + state.consumer;
    all('[data-pane]').forEach(function (x) { x.hidden = x.id !== pane; });
    all('[data-screen]').forEach(function (x) { x.setAttribute('aria-pressed', String(x.dataset.screen === state.screen)); });
    all('[data-by]').forEach(function (x) { x.setAttribute('aria-pressed', String(x.dataset.by === state.by)); });
    all('[data-for]').forEach(function (x) {
      x.hidden = x.dataset.for.split(' ').indexOf(state.screen === 'map' ? 'map-' + state.by : state.screen) < 0 &&
        x.dataset.for.split(' ').indexOf(state.screen) < 0;
    });
    maps.forEach(function (wake) { wake(); });
  }
  function open(id) { state.table = id; one('pick-table').value = id; state.screen = 'table'; show(); window.scrollTo(0, 0); }
  function side(id) {
    var row = one('row-' + id), pane = row.closest('[data-pane]');
    all('tr.on', pane).forEach(function (x) { x.classList.remove('on'); });
    row.classList.add('on');
    all('[data-side]', pane).forEach(function (x) { x.hidden = x.dataset.side !== id; });
  }
  all('[data-screen]').forEach(function (x) { x.addEventListener('click', function () { state.screen = x.dataset.screen; show(); }); });
  all('[data-by]').forEach(function (x) { x.addEventListener('click', function () { state.by = x.dataset.by; show(); }); });
  all('[data-pick]').forEach(function (x) { x.addEventListener('click', function () { side(x.dataset.pick); }); });
  all('[data-open]').forEach(function (x) { x.addEventListener('click', function () { open(x.dataset.open); }); });
  all('[data-model]').forEach(function (x) {
    x.addEventListener('click', function () { state.model = x.dataset.model; one('pick-model').value = state.model; show(); });
  });
  all('[data-filter]').forEach(function (form) {
    var fields = all('select,input', form), pane = form.closest('[data-pane]');
    function filter() {
      var shown = 0;
      all('tbody tr', pane).forEach(function (row) {
        var ok = fields.every(function (f) {
          var v = f.value.trim().toLowerCase();
          if (!v) { return true; }
          return f.name === 'search' ? row.textContent.toLowerCase().indexOf(v) >= 0 :
            row.dataset[f.name].split('|').indexOf(f.value) >= 0;
        });
        row.hidden = !ok;
        shown += ok ? 1 : 0;
      });
      pane.querySelector('[data-shown]').textContent = shown + ' shown';
    }
    fields.forEach(function (f) { f.addEventListener('input', filter); });
  });
  show();
}());
"""


def esc(text: object) -> str:
    """Safe inside HTML and SVG, in text and in attributes: markup escaped, control and direction characters taken out."""
    return escape(clean(text), quote=True)


def _hash(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


# ---------------------------------------------------------------- pictures: the SVG text of a scene

def svg_parts(part) -> str:
    """One piece of a scene as SVG text. Every word is escaped here."""
    if isinstance(part, Words):
        return f'<text class="{part.look}" x="{part.x}" y="{part.y}">{esc(part.text)}</text>'
    if isinstance(part, Rect):
        return f'<rect x="{part.x:g}" y="{part.y:g}" width="{part.wide:g}" height="{part.tall:g}" rx="{part.round:g}"/>'
    if isinstance(part, Icon):
        return f'<path class="i" transform="translate({part.x} {part.y})" d="{part.path}"/>'
    if isinstance(part, Line):
        return f'<path class="e {part.look}" d="{part.path}"/><path class="a {part.look}" d="{part.head}"/>'
    opened = (f' class="{part.look}"' if part.look else "") + (f' data-open="{part.row}"' if part.row else "")
    between = "\n" if part.key else ""                    # a box is written over several lines, its outline on the first
    rects = [p for p in part.parts if isinstance(p, Rect)]
    first = f"<g{opened}>" + (f"<title>{esc(part.title)}</title>" if part.title else "") + "".join(map(svg_parts, rects))
    return between.join([first, *(svg_parts(p) for p in part.parts if not isinstance(p, Rect)), "</g>"])


def picture(p: Picture) -> str:
    """One map of the page, left to right."""
    s = picture_scene(p)
    return (f'<svg class="lin" role="img" aria-label="{esc(s.title)}" width="{s.width}" height="{s.height}" viewBox="0 0 {s.width} {s.height}">'
            + "\n".join([f"<title>{esc(s.title)}</title>", *map(svg_parts, s.parts)]) + "</svg>")


def story(s: Story) -> str:
    """The one file that may be committed, with its own style."""
    drawn = story_scene(s)
    decided = any(b.mark for b in s.boxes.values()) or DOTTED in s.lines.values()
    return (f'<svg xmlns="http://www.w3.org/2000/svg" class="lin" role="img" aria-label="{esc(s.title + ". " + s.summary)}" width="{drawn.width}" '
            f'height="{drawn.height}" viewBox="0 0 {drawn.width} {drawn.height}">' + "\n".join([
                f"<title>{esc(s.title)}</title>", f"<style>{SVG_CSS}{DECIDED_CSS if decided else ''}</style>",
                f'<rect class="bg" width="{drawn.width}" height="{drawn.height}" stroke="none"/>', *map(svg_parts, drawn.parts)]) + "</svg>")


# ---------------------------------------------------------------- the page

def _when(at: str) -> str:
    return esc(at[:16].replace("T", " ") + " UTC")


def _html_icon(status: str) -> str:
    return f'<svg class="ic" viewBox="0 0 12 12" aria-hidden="true"><path d="{ICONS[status]}"/></svg>'


def _html_pill(status: str) -> str:
    return f'<span class="pill t-{LOOKS[status][0]}">{_html_icon(status)}{esc(status)}</span>'


def _options(items: list[tuple[str, str]]) -> str:
    return "".join(f'<option value="{esc(v)}">{esc(t)}</option>' for v, t in items)


def _picture_card(p: Picture | None, missing: str) -> str:
    if p is None:
        return f'<div class="card">{esc(missing)}</div>'
    tools = "".join(f'<button type="button" data-zoom="{z}" aria-label="{said}" title="{said}">{words}</button>' for z, words, said in (
        ("out", "\u2212", "Zoom out"), ("in", "+", "Zoom in"), ("fit", "Fit", "Fit the whole map"), ("full", "100%", "Actual size")))
    return (f'<div class="map" data-map><div class="tools"><span class="muted small">Drag the background to move. Ctrl and the wheel, or +, - and '
            f'0, to zoom</span><span class="small" data-scale></span>{tools}</div><div class="frame" tabindex="0" role="group" '
            f'aria-label="{esc(p.title)}. Plus and minus zoom, 0 fits, arrow keys move">{picture(p)}</div></div>')


def _legend() -> str:
    samples = "".join(f'<span><svg class="lin" width="{s.width}" height="{s.height}" aria-hidden="true">{"".join(map(svg_parts, s.parts))}</svg>{words}</span>'
                      for words, s in legend_scenes())
    return f'<div class="legend">{samples}<span><span class="sql">Native SQL</span> logic written inside the model</span></div>'


def _todo(row) -> str:
    also = "".join(f'<p class="todo">{esc(card)}</p>' for card in row.in_settings)
    return ("".join(f'<p class="todo">{esc(card)}</p>' for card in row.todo) or "<p>Nothing to do.</p>") + (
        f'<details class="apart"><summary>Settings that would also do it</summary>{also}</details>' if also else "")


SHORT_OWNER = {IN_CATALOG: "Set in catalog"}             # in a column, where the whole sentence would fill every row


def _owner(row) -> str:
    said = IN_CATALOG.removeprefix("An owner is ") if row.owner == IN_CATALOG else row.owner
    return f'<p class="owner"><b>Owner:</b> {esc(said)}</p>'


def _asked(t: TableView, most: int | None = None) -> str:
    """What built each warehouse table a branch stops at or starts from: Yes, No or Not checked, each with why."""
    out = []
    for name, answers in t.asked[:most]:
        out.append(f'<h3>What built {esc(name)}?</h3><dl class="asked">' + "".join(
            f'<dt class="{answer.split()[0]}">{answer}</dt><dd>{esc(question)}<br><span class="muted small">{esc(why)}</span></dd>'
            for question, answer, why in answers) + "</dl>")
        if name in t.maybe:
            out.append(f'<p class="muted small">{esc(t.maybe[name])}</p>')
    if most is not None and len(t.asked) > most:
        out.append(f'<p class="muted small">{len(t.asked) - most} more: open the table\'s page.</p>')
    return "".join(out)


def _remarks(t: TableView) -> str:
    """What the warehouse says beside the branches, such as a write that dbt doesn't have."""
    return "".join(f'<p class="muted small">{esc(line)}</p>' for line in t.row.remarks)


def _said(row) -> list[str]:
    """What signed decisions add to a table's status, in a few words each."""
    return ([row.mark] if row.mark else []) + [f"signed {KIND_WORDS[f.kind]}: {f.state}" for f in row.decisions if not f.counts] \
        + [CONFIRM for f in row.decisions if f.confirm][:1]


def _said_html(row) -> str:
    return "".join(f'<span class="said">{esc(x)}</span>' for x in _said(row))


def _decision(f) -> str:
    """One signed decision: what was said, by which role and when, and whether it counts. Never who."""
    about = f"{KIND_WORDS[f.kind][0].upper()}{KIND_WORDS[f.kind][1:]}: {f.label}" + (f", filled from {', '.join(f.sources)}" if f.sources else "")
    more = [f"{f.source_kind}, {f.team}"] if f.source_kind else []
    more += [f"accepted until {day_words(f.expires_on)}" + (f", signed {f.times} times" if f.times > 1 else "")] if f.expires_on else []
    return (f'<div class="decision{"" if f.counts else " off"}"><p><b>{esc(about)}</b></p>' + (f"<p>\u201c{esc(f.words)}\u201d</p>" if f.words else "")
            + "".join(f"<p>{esc(x)}</p>" for x in more)
            + f'<p class="muted small">Signed by a {esc(f.signer_role)} on {day_words(f.signed_on)}. {esc(f.state[0].upper() + f.state[1:])}'
            + ("" if f.counts else ", so it counts for nothing") + "</p>" + "".join(f'<p class="muted small">{esc(x)}</p>' for x in f.remarks()) + "</div>")


TO_DECIDE = ("To decide, a person signs with the sign command: see docs/lineage_decisions.md. Nothing on this page signs, accepts or changes anything.")


def _decisions(row) -> str:
    return "<h3>What an owner decided</h3>" + "".join(_decision(f) for f in row.decisions) if row.decisions else ""


def _side(t: TableView, first: bool) -> str:
    out = [f'<aside class="card side" data-side="{t.id}"{"" if first else " hidden"}><p class="eyebrow">Selected table</p>'
           f'<h2>{esc(t.row.table)}</h2>{_html_pill(t.row.lineage)}{_said_html(t.row)}{_decisions(t.row)}']
    if t.branches:
        out.append("<h3>Trace, upstream first</h3>")
        for way in t.branches[:6]:
            out.append('<ol class="way">' + "".join(
                f'<li class="{look}">{esc(name)}<small>{esc(what)}</small></li>' for name, what, look in way) + "</ol>")
        if len(t.branches) > 6:
            out.append(f"<p>{len(t.branches) - 6} more branches: open the table's page.</p>")
    out.append(_asked(t, 3))
    if t.row.remarks:
        out.append(f"<h3>What the warehouse adds</h3>{_remarks(t)}")
    out.append(f"{_owner(t.row)}<h3>To do</h3>{_todo(t.row)}")
    if t.row.key:
        out.append(f'<button type="button" data-open="{t.id}">Open this table\'s page</button>')
    return "".join(out) + "</aside>"


def _coverage(m: ModelView, view: View) -> str:
    words = {**WORDS, DECLARED: WORDS[DECLARED] + f", {m.by_owner} by an owner"} if m.by_owner else WORDS
    tiles = "".join(f'<div class="tile"><b class="n-{LOOKS[s][0]}">{m.count(s)}</b><span class="n-{LOOKS[s][0]}">{_html_icon(s)}{esc(s)}</span>'
                    f'<small class="muted">{words[s]}</small></div>' for s in STATUSES)
    tiles += (f'<div class="tile"><b class="sql">{m.native}</b><span class="sql">Built on native SQL</span>'
              '<small class="muted">logic lives in the model</small></div>')
    rows = []
    for i, t in enumerate(m.tables):
        r = t.row
        flags = [r.lineage] + (["attention"] if r.status != "passed" else []) + (["native"] if r.native else []) + \
            (["personal"] if r.personal else []) + (["decided"] if r.decisions else [])
        rows.append(f'<tr id="row-{t.id}" class="{"on" if i == 0 else ""}" data-status="{esc("|".join(flags))}" data-owner="{esc(r.owner)}">'
                    f'<td><button type="button" data-pick="{t.id}">{esc(r.table)}</button></td><td>{_html_pill(r.lineage)}{_said_html(r)}'
                    + ('<br><span class="mark">personal location</span>' if r.personal else "")
                    + f'</td><td>{esc(t.traced_to)}<small>{esc(sentence(t.detail))}</small></td><td{" class=sql" if r.native else ""}>{esc(t.query)}</td>'
                    f"<td>{esc(SHORT_OWNER.get(r.owner, r.owner))}</td></tr>")
    owners = sorted({t.row.owner for t in m.tables})
    status = [("", "Every status"), ("attention", "Needs attention")] + [(s, s) for s in STATUSES] + \
        [("native", "Native SQL"), ("personal", "Personal location")] + ([("decided", "An owner decided")] if any(t.row.decisions for t in m.tables) else [])
    return (f'<section data-pane id="cov-{m.id}" hidden><h2>{esc(m.name)}: {plural(len(m.tables), "table")}, {m.attention} '
            f'need{"s" if m.attention == 1 else ""} attention{f", {m.accepted} of them accepted until a date" if m.accepted else ""}</h2>'
            f'<p class="muted">{"From the " + esc(view.scan) if m.scanned else "From the model files on disk"}</p>'
            f'<div class="tiles">{tiles}</div><div class="split"><div><form class="bar" data-filter>'
            f'<label>Status <select name="status">{_options(status)}</select></label>'
            f'<label>Owner <select name="owner">{_options([("", "Every owner")] + [(o, SHORT_OWNER.get(o, o)) for o in owners])}</select></label>'
            '<label>Search <input name="search" type="search" autocomplete="off"></label>'
            f'<span class="muted small" data-shown role="status">{len(m.tables)} shown</span></form><div class="scroll"><table><thead><tr>'
            "<th>Table</th><th>Status</th><th>Traced to</th><th>Query</th><th>Owner</th></tr></thead><tbody>" + "".join(rows)
            + "</tbody></table></div>" + (f'<p class="muted small">Set in catalog: {esc(IN_CATALOG[0].lower() + IN_CATALOG[1:])}. {PRODUCT} keeps no '
                                          "name from a catalog.</p>" if IN_CATALOG in owners else "") + "</div><div>" + "".join(_side(t, i == 0) for i, t in enumerate(m.tables)) + "</div></div></section>")


def _overview(view: View) -> str:
    out = ['<section data-pane id="cov-all" hidden><h2>Every model</h2><p class="muted">Model files and scanned models are counted apart. '
           "Couldn't check never counts as passing.</p>"]
    for scanned, title in ((False, "Model files on disk"), (True, "Models in the Service")):
        models = [m for m in view.models if m.scanned == scanned]
        out.append(f"<h3>{title}{': ' + esc(view.scan) if scanned else ''}</h3>")
        if not models:
            out.append("<p>None.</p>")
            continue
        out.append('<div class="scroll"><table><thead><tr><th>Model</th><th>Tables</th><th>Need attention</th>'
                   + "".join(f"<th>{esc(s)}</th>" for s in STATUSES) + "<th>Native SQL</th></tr></thead><tbody>")
        out += [f'<tr><td><button type="button" data-model="{m.id}">{esc(m.name)}</button></td><td>{len(m.tables)}</td><td>{m.attention}</td>'
                + "".join(f"<td>{m.count(s)}</td>" for s in STATUSES) + f"<td>{m.native}</td></tr>" for m in models]
        out.append("</tbody></table></div>")
    return "".join(out) + _every_decision(view) + _outside(view) + "</section>"


def _every_decision(view: View) -> str:
    """Every signed decision, the ones to look at first, or why none counts."""
    cards = "".join(f'<div class="card">{_decision(f)}</div>' for f in view.decided)
    return ("<h3>What owners decided</h3>" + "".join(f"<p>{esc(line)}</p>" for line in view.decisions)
            + (f'<div class="cards">{cards}</div>' if cards else "")
            + f'<p class="muted small">{TO_DECIDE}</p>')


def _outside(view: View) -> str:
    """Tables built outside dbt, for each warehouse, as the plain lines the commands print."""
    if not view.built:
        return ""
    return ("<h3>Built outside dbt</h3><p class=\"muted\">Every table and view a warehouse lists, counted once. Not checked is never part of "
            'nothing recorded, and a possible builder is only a note.</p><div class="cards">' + "".join(
                f'<div class="card"><h3>{esc(c.title())}</h3>' + "".join(f"<p>{esc(line.strip())}</p>" for line in c.lines()[1:]) + "</div>"
                for c in view.built) + "</div>")


def _uses(usage: Usage | None, t: TableView) -> str:
    known = sum(t.users.values())
    out = [f'<h3>Used by</h3><p><b>Built on it: {known}</b>' + (" (" + esc(", ".join(plural(n, k) for k, n in t.users.items())) + ")" if known else "")
           + "</p>"]
    if t.empty:
        out.append(f'<p><b>Built on the model: {sum(t.empty.values())}</b> ({esc(", ".join(plural(n, k) for k, n in sorted(t.empty.items())))}), '
                   "no visuals yet</p>")
    if t.loose:
        out.append(f"<p><b>Uses the model: {len(t.loose)}</b>, which tables isn't known</p><ul>" + "".join(
            f"<li>{esc(x)}</li>" for x in t.loose[:12]) + (f"<li>and {len(t.loose) - 12} more</li>" if len(t.loose) > 12 else "") + "</ul>")
    declared = usage.declared if usage else []
    out.append(f"<p><b>Declared for the model: {len(declared)}</b></p>")
    if declared:
        out.append("<ul>" + "".join(f"<li>{esc(u.name)} ({esc(u.kind)}, {esc(u.note)}). Owner: {esc(u.owner)}</li>" for u in declared) + "</ul>")
    out.append(f"<p><b>Seen using it:</b> {esc(seen_words(usage))}</p>")
    for line in usage.not_listed if usage else []:
        out.append(f'<p class="muted small">Not in these lists: {esc(line)}</p>')
    if usage and usage.seen_only:
        out.append(f'<p class="muted small">Not in these lists: reports in the activity log but not in the scan: {usage.seen_only}</p>')
    return "".join(out)


def _model_uses(m: ModelView) -> str:
    """Everything built on one model, with what a bad table means for it."""
    if m.usage is None:
        return ""
    risks = m.usage.risks()
    rows = "".join(f"<tr><td>{esc(u.name)}<small>{esc(u.where)}</small></td><td>{esc(u.kind)}</td>"
                   f'<td{" class=risky" if u.risk != NO_RISK else ""}>{esc(u.risk_words)}</td><td>{esc(u.note)}</td></tr>' for u in m.usage.built)
    return (f"<h3>Built on this model: {len(m.usage.built)}. At risk {risks[AT_RISK]}, possibly at risk {risks[POSSIBLY]}, accepted risk {risks[ACCEPTED]}, no known risk "
            f"{risks[NO_RISK]}</h3>" + (f'<div class="scroll"><table><thead><tr><th>Name</th><th>Kind</th><th>Risk</th><th>Why</th></tr></thead>'
                                        f"<tbody>{rows}</tbody></table></div>" if rows else "<p>Nothing found.</p>")
            + "".join(f'<p class="muted small">Not in this list: {esc(x)}</p>' for x in m.usage.not_listed))


def _table_page(m: ModelView, t: TableView) -> str:
    r = t.row
    ends = f" {t.good} of {plural(len(t.branches), 'branch' if len(t.branches) == 1 else 'branche')} end well." if t.branches else ""
    reasons = "".join(f"<li>{esc(x)}</li>" for x in r.reasons + r.notes)
    return (f'<section data-pane id="tab-{t.id}" hidden><p class="eyebrow">{esc(m.name)}</p><h2>{esc(r.table)}</h2><p>{_html_pill(r.lineage)}{ends}{_said_html(r)}'
            + (' <span class="mark">personal location</span>' if r.personal else "") + "</p>"
            + _picture_card(t.picture, "No picture in this file. " + ("The model couldn't be read." if r.key is None else
                                                                      "See the note at the top of the page."))
            + _legend() + f'<div class="cards"><div class="card"><h3>Status</h3>{_html_pill(r.lineage)}<ul>{reasons}</ul>'
            + (f"<p>Comes from: {esc(', '.join(r.sources))}</p>" if r.sources else "") + _remarks(t) + "</div>"
            + (f'<div class="card">{_decisions(r)}</div>' if r.decisions else "")
            + (f'<div class="card">{_asked(t)}</div>' if t.asked else "") + f'<div class="card"><h3>Why it matters</h3>'
            f'<p>{esc(t.why)}</p>{_uses(m.usage, t)}</div><div class="card">{_owner(r)}<h3>To do</h3>'
            + _todo(r) + (f'<p class="muted small">{TO_DECIDE}</p>' if r.todo else "")
            + "</div></div></section>")


def page(view: View, public: bool = False, banner: str = "") -> str:
    """The whole file. public: every model in it is public, so the warning about sharing isn't needed. banner: a practice copy's, which is
    all made up, so it takes that warning's place."""
    policy = (f"default-src 'none'; style-src '{_hash(PAGE_CSS)}'; script-src '{_hash(SCRIPT)}'; base-uri 'none'; form-action 'none'")
    models = [("all", "Every model")] + [(m.id, m.name + (" (Service)" if m.scanned else "")) for m in view.models]
    tables = "".join(f'<optgroup label="{esc(m.name + (" (Service)" if m.scanned else ""))}">' + _options([(t.id, t.row.table) for t in m.tables])
                     + "</optgroup>" for m in view.models)
    notes = "".join(f'<p class="notice">{esc(x)}</p>' for x in view.left_out)
    if banner:
        notes = f'<p class="notice"><b>{esc(banner)}</b></p>' + notes
    elif not public:
        notes = ('<p class="notice"><b>Before you share this file:</b> it can name your organization\'s tables, reports and systems. Git ignores '
                 "it, but it is one file and easy to email.</p>") + notes
    said = "".join(f'<p class="muted small">Note: {esc(n)}</p>' for n in view.notes)
    panes = [_overview(view), '<section data-pane id="map-all" hidden><div class="card">Pick one model to see its map.</div></section>']
    for m in view.models:
        panes.append(_coverage(m, view))
        panes.append(f'<section data-pane id="map-{m.id}" hidden><h2>{esc(m.name)}: where each table comes from</h2><p class="muted">Read left to right. '
                     "Pick a table to open its page.</p>" + _picture_card(m.picture, "No map: the model couldn't be read.") + _legend()
                     + _model_uses(m) + "</section>")
        panes += [_table_page(m, t) for t in m.tables]
    for prefix, items in (("src", view.sources), ("con", view.consumers)):
        panes += [f'<section data-pane id="{prefix}-{i}" hidden><h2>{esc(p.title)}</h2>{_picture_card(p, "")}{_legend()}</section>'
                  for i, (_, p) in enumerate(items)]
        if not items:
            panes.append(f'<section data-pane id="{prefix}-" hidden><div class="card">None found.</div></section>')
    numbered = [[(str(i), label) for i, (label, _) in enumerate(items)] for items in (view.sources, view.consumers)]
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{PRODUCT} lineage</title>
<style>{PAGE_CSS}</style>
</head>
<body>
<main>
<p class="eyebrow">{PRODUCT}</p>
<h1>Where each Power BI table comes from</h1>
<p class="muted">Worked out {_when(view.checked_at)} from files on disk. {esc(view.scan[:1].upper() + view.scan[1:])}. Every number is counted by code, never by AI.</p>
{notes}{said}
<div class="bar">
<div class="switch" role="group" aria-label="Screen"><button type="button" data-screen="coverage">Coverage</button><button type="button" data-screen="map">Map</button><button type="button" data-screen="table">Table</button></div>
<div class="switch" role="group" aria-label="Map" data-for="map"><button type="button" data-by="model">By model</button><button type="button" data-by="source">By source</button><button type="button" data-by="consumer">By consumer</button></div>
<label data-for="coverage map-model">Model <select id="pick-model">{_options(models)}</select></label>
<label data-for="map-source">Source <select id="pick-source">{_options(numbered[0])}</select></label>
<label data-for="map-consumer">Consumer <select id="pick-consumer">{_options(numbered[1])}</select></label>
<label data-for="table">Table <select id="pick-table">{tables}</select></label>
</div>
<noscript><p class="notice">This page needs its own script to switch between screens. It loads nothing from the network.</p></noscript>
{"".join(panes)}
</main>
<script>{SCRIPT}</script>
</body>
</html>
"""
