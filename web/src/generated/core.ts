// Written by scripts/build_web.py from product.py, lineage_draw.py, lineage_scene.py and lineage_screens.py. Don't edit it: run it with --generate
import type { Scene } from '../api'

export const NAME = "Counterscribe"
export const MOTTO = "Data worth signing."
export const ACCEPTED_ICON = "M6 .9a5.1 5.1 0 1 0 .01 0M6 3.2V6.2L8 7.4"
export const RISK_ICON = "M6 1.4 11.2 10.6H.8ZM6 4.8V7.2M6 8.9V9"
export const LOOKS: Record<string, { look: string; icon: string }> = {
  "Traced": {
    "look": "traced",
    "icon": "M2.5 6.5 5 9 9.5 3.5"
  },
  "Partly traced": {
    "look": "partly",
    "icon": "M2.5 9.5 9.5 2.5"
  },
  "Declared source": {
    "look": "declared",
    "icon": "M1.5 7q2.25-4 4.5-1t4.5-1"
  },
  "Broken chain": {
    "look": "broken",
    "icon": "M3 3 9 9M9 3 3 9"
  },
  "No source": {
    "look": "none",
    "icon": "M2.5 6H9.5"
  },
  "Couldn't check": {
    "look": "unknown",
    "icon": "M4 4.4a2 2 0 1 1 2.8 1.8Q6 6.6 6 7.6M6 9.6V9.7"
  }
}
export const FILTERS: string[] = ["all", "attention", "Traced", "Partly traced", "Declared source", "Broken chain", "No source", "Couldn't check", "accepted"]
export const LEGEND: { words: string; scene: Scene }[] = [{"words": "recorded, or read from the query", "scene": {"title": "", "width": 50, "height": 12, "parts": [{"is": "line", "look": "solid", "path": "M0 6C21 6 21 6 42 6", "head": "M48 6l-8-4v8z"}]}}, {"words": "declared in settings", "scene": {"title": "", "width": 50, "height": 12, "parts": [{"is": "line", "look": "wavy", "path": "M0.0 6.0L4.2 8.9L7.8 4.1L11.0 3.4L13.8 7.3L16.4 9.2L18.7 7.2L21.0 3.9L23.3 2.9L25.6 5.4L28.2 8.8L31.0 8.1L34.2 4.2L37.8 5.3L42.0 6.0", "head": "M48 6l-8-4v8z"}]}}, {"words": "declared by an owner", "scene": {"title": "", "width": 50, "height": 12, "parts": [{"is": "line", "look": "dotted", "path": "M0 6C21 6 21 6 42 6", "head": "M48 6l-8-4v8z"}]}}, {"words": "a gap", "scene": {"title": "", "width": 50, "height": 12, "parts": [{"is": "line", "look": "dashed", "path": "M0 6C21 6 21 6 42 6", "head": "M48 6l-8-4v8z"}]}}, {"words": "gap in the chain", "scene": {"title": "", "width": 30, "height": 16, "parts": [{"is": "group", "look": "broken", "title": "", "opens": "", "says": "", "parts": [{"is": "rect", "x": 1, "y": 1, "wide": 28, "tall": 14, "round": 3}]}]}}, {"words": "no source at all", "scene": {"title": "", "width": 30, "height": 16, "parts": [{"is": "group", "look": "none", "title": "", "opens": "", "says": "", "parts": [{"is": "rect", "x": 1, "y": 1, "wide": 28, "tall": 14, "round": 3}]}]}}, {"words": "couldn't be checked", "scene": {"title": "", "width": 30, "height": 16, "parts": [{"is": "group", "look": "unknown", "title": "", "opens": "", "says": "", "parts": [{"is": "rect", "x": 1, "y": 1, "wide": 28, "tall": 14, "round": 3}]}]}}, {"words": "at risk", "scene": {"title": "", "width": 48, "height": 22, "parts": [{"is": "group", "look": "risk", "title": "", "opens": "", "says": "", "parts": [{"is": "rect", "x": 2, "y": 2, "wide": 44, "tall": 18, "round": 0}, {"is": "icon", "x": 18, "y": 5, "path": "M6 1.4 11.2 10.6H.8ZM6 4.8V7.2M6 8.9V9"}]}]}}, {"words": "accepted risk, until its date", "scene": {"title": "", "width": 48, "height": 22, "parts": [{"is": "group", "look": "accepted", "title": "", "opens": "", "says": "", "parts": [{"is": "rect", "x": 2, "y": 2, "wide": 44, "tall": 18, "round": 9.0}, {"is": "rect", "x": 5.5, "y": 5.5, "wide": 37.0, "tall": 11.0, "round": 5.5}, {"is": "icon", "x": 18, "y": 5, "path": "M6 .9a5.1 5.1 0 1 0 .01 0M6 3.2V6.2L8 7.4"}]}]}}]
