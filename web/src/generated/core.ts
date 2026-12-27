// Written by scripts/build_web.py from product.py, lineage_draw.py and lineage_screens.py. Don't edit it: run it with --generate
export const NAME = "Counterscribe"
export const MOTTO = "Data worth signing."
export const ACCEPTED_ICON = "M6 .9a5.1 5.1 0 1 0 .01 0M6 3.2V6.2L8 7.4"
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
