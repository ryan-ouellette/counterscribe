"""Build the web app's pages from web/ into the git-ignored web/dist/, only when something changed (docs/plans/web_app.md, section 3).

Usage (from the project root):
    python scripts/build_web.py                  install the pinned packages if needed, then build if the source changed
    python scripts/build_web.py --skip-install   the same, without installing: CI has a step of its own for that
    python scripts/build_web.py --generate       only write web/src/generated/ again, after a change to the palette, an icon or the name

web/src/generated/ holds what the pages take from Python: the colors, the type and the icons (lineage_draw.py), a map's style and legend,
the product's name and motto (product.py) and the filters (lineage_screens.py). It is committed, and a build stops when it is out of date.

Installing is npm ci --ignore-scripts: exactly what web/package-lock.json lists, each file checked against its checksum, and no package may run
code of its own. It needs the internet the first time. Building needs none, and neither does running the app.

Each build records a hash of its source in web/dist/build.json. The service starts only on pages whose hash still matches (built_pages).
Exit code 1 when Node.js is missing or too old, or a step fails.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from countersign_core import lineage_draw, lineage_scene, lineage_screens, product  # noqa: E402
from countersign_core.quiet_write import write_text_if_changed  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "web"
GENERATED = "src/generated"
RECORD = "build.json"
OUTSIDE = ("node_modules", "dist")                       # in web/, and not source
HOW = "run_web.ps1 builds them, and so does python scripts/build_web.py"


class NotBuilt(RuntimeError):
    """There are no pages that match the source. The text says what to do."""


def _same_ending(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def source_hash(web: Path = WEB) -> str:
    """Every file under web/ that a build reads, by name and content. A checkout's line endings don't matter."""
    found = hashlib.sha256()
    for path in sorted((p for p in web.rglob("*") if p.is_file() and p.relative_to(web).parts[0] not in OUTSIDE), key=lambda p: p.relative_to(web).as_posix()):
        found.update(f"{path.relative_to(web).as_posix()}\n{hashlib.sha256(_same_ending(path.read_bytes())).hexdigest()}\n".encode())
    return found.hexdigest()


def built_pages(web: Path = WEB) -> dict[str, bytes]:
    """Every built file by its address, or NotBuilt when they aren't the pages of this source."""
    dist = web / "dist"
    try:
        built = json.loads((dist / RECORD).read_text(encoding="utf-8"))["source"]
    except (OSError, ValueError, KeyError, TypeError):
        raise NotBuilt(f"the pages aren't built yet. {HOW}") from None
    if built != source_hash(web):
        raise NotBuilt(f"the pages were built from an older version of web/. {HOW}")
    pages = {p.relative_to(dist).as_posix(): p.read_bytes() for p in dist.rglob("*") if p.is_file() and p.name != RECORD}
    if "index.html" not in pages:
        raise NotBuilt(f"the built pages have no index.html. {HOW}")
    return pages


# ---------------------------------------------------------------- what comes from Python

def theme() -> str:
    colors = "".join(f"  --{name.replace('_', '-')}: {color};\n" for name, color in lineage_draw.PALETTE.items())
    looks = "".join(f".look-{c} {{ color: var(--{text}); background: var(--{fill.replace('_', '-')}); }}\n" for c, text, fill in lineage_draw.LOOKS.values())
    return ("/* Written by scripts/build_web.py from lineage_draw.py. Don't edit it: change the palette there, then run it with --generate */\n"
            f":root {{\n{colors}  --font: {lineage_draw.FONT};\n}}\n{looks}"
            + lineage_draw.map_css({name: f"var(--{name.replace('_', '-')})" for name in lineage_draw.PALETTE}))


def core() -> str:
    looks = {s: {"look": lineage_draw.LOOKS[s][0], "icon": lineage_draw.ICONS[s]} for s in lineage_draw.STATUSES}
    legend = [{"words": words, "scene": lineage_screens.scene(s)} for words, s in lineage_scene.legend_scenes()]
    return ("// Written by scripts/build_web.py from product.py, lineage_draw.py, lineage_scene.py and lineage_screens.py. Don't edit it: run it with --generate\n"
            "import type { Scene } from '../api'\n\n"
            f"export const NAME = {json.dumps(product.NAME)}\nexport const MOTTO = {json.dumps(product.MOTTO)}\n"
            f"export const ACCEPTED_ICON = {json.dumps(lineage_draw.RISK_ICONS['accepted'])}\n"
            f"export const RISK_ICON = {json.dumps(lineage_draw.RISK_ICONS['risk'])}\n"
            f"export const LOOKS: Record<string, {{ look: string; icon: string }}> = {json.dumps(looks, indent=2)}\n"
            f"export const FILTERS: string[] = {json.dumps(lineage_screens.FILTERS)}\n"
            f"export const LEGEND: {{ words: string; scene: Scene }}[] = {json.dumps(legend)}\n")


def generated() -> dict[str, str]:
    return {f"{GENERATED}/theme.css": theme(), f"{GENERATED}/core.ts": core()}


def out_of_date(web: Path = WEB) -> list[str]:
    return [rel for rel, text in generated().items() if not (web / rel).is_file() or _same_ending((web / rel).read_bytes()) != text.encode("utf-8")]


# ---------------------------------------------------------------- building

def _version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)[:3])


def _tool(name: str) -> str:
    found = shutil.which(name)
    if found is None:
        raise NotBuilt(f"{name} isn't on this computer's path. Node.js brings it: https://nodejs.org")
    return found


def _run(web: Path, *args: str) -> None:
    if subprocess.run([_tool(args[0]), *args[1:]], cwd=web).returncode:
        raise NotBuilt(f"{' '.join(args)} failed")


def _node(web: Path) -> None:
    needed = json.loads((web / "package.json").read_text(encoding="utf-8"))["engines"]["node"].removeprefix(">=")
    has = subprocess.run([_tool("node"), "--version"], capture_output=True, text=True, timeout=60).stdout.strip()
    if _version(has) < _version(needed):
        raise NotBuilt(f"Node.js is {has}, and the pages need {needed} or newer")


def install(web: Path = WEB) -> bool:
    """Exactly the lockfile's packages, when it changed since the last time. True when it did anything."""
    lock = hashlib.sha256(_same_ending((web / "package-lock.json").read_bytes())).hexdigest()
    done = web / "node_modules" / ".installed-from"
    if done.is_file() and done.read_text(encoding="utf-8") == lock:
        return False
    _node(web)
    _run(web, "npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund")
    done.write_text(lock, encoding="utf-8")
    return True


def build(web: Path = WEB, may_install: bool = True) -> bool:
    """True when it built, False when the pages already match."""
    old = out_of_date(web)
    if old:
        raise NotBuilt(f"{', '.join(old)} differ from what Python says now. Write them again: python scripts/build_web.py --generate")
    try:
        built_pages(web)
        return False
    except NotBuilt:
        pass
    if may_install:
        install(web)
    _node(web)
    source = source_hash(web)
    _run(web, "npm", "run", "check")
    _run(web, "npm", "run", "build")
    (web / "dist" / RECORD).write_text(json.dumps({"source": source}) + "\n", encoding="utf-8")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skip-install", action="store_true", help="don't install packages: they are there already")
    parser.add_argument("--generate", action="store_true", help="only write web/src/generated/ again")
    args = parser.parse_args(argv)
    if args.generate:
        for rel, text in generated().items():
            (WEB / rel).parent.mkdir(parents=True, exist_ok=True)
            print(f"web/{rel}: " + ("written" if write_text_if_changed(WEB / rel, text) else "unchanged"))
        return 0
    try:
        print("The web app's pages are " + ("built." if build(may_install=not args.skip_install) else "up to date."))
    except NotBuilt as e:
        print(f"Not built: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
