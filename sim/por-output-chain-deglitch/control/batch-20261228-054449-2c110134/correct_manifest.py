#!/usr/bin/env python3
"""Issue #324: correct the stale figures in the post-layout deglitch manifest.

    python3 correct_manifest.py SLOWEST_POSTLAYOUT_STRESS_US COMBINED_FASTEST_US \
        COMBINED_SLOWEST_US NOMINAL_FASTEST_US NOMINAL_SLOWEST_US \
        WIDE_CHATTER_MIN_V WIDE_CHATTER_CORNER

Each argument is a figure the regenerated control/dwell_results.md (first five)
or the new record (last two) carries; each replaces the retired-extraction
figure the manifest's description strings still quote. Every replacement must
match exactly once, so a string that moved fails loudly instead of silently
not being corrected. Rewrites the file in place, preserving its formatting
(json.dump with the manifest's own indent and key order).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
MANIFEST = REPO / "sim/por-output-chain-deglitch/testbench-postlayout/tb.json"


def main(argv: list[str]) -> int:
    slow_pl, comb_fast, comb_slow, nom_fast, nom_slow, wc, wc_corner = argv
    text = MANIFEST.read_text()
    replacements = [
        ("20.771 us at ss/-40C/2.97V against this netlist",
         f"{float(slow_pl):.2f} us at ss/-40C/2.97V against this netlist"),
        ("control/run_dwell_sweep.py measured 6.14-23.11 us across both netlist levels",
         f"control/run_dwell_sweep.py measured {float(comb_fast):.2f}-{float(comb_slow):.2f} us"
         " across both netlist levels"),
        ("this arm measures 1.28-4.17 us",
         f"this arm measures {float(nom_fast):.2f}-{float(nom_slow):.2f} us"),
        ("2.45 V post-layout at ff/125 C/2.97 V, 2.93 V schematic",
         f"{float(wc):.2f} V post-layout at {wc_corner}, 2.93 V schematic"),
    ]
    for old, new in replacements:
        n = text.count(old)
        assert n == 1, (old, n)
        text = text.replace(old, new)
    json.loads(text)  # still a valid manifest
    MANIFEST.write_text(text)
    print(f"rewrote {MANIFEST.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
