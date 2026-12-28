"""The deglitch controls share ``control/decks/``; their DUT copies must not.

Each control overwrites the netlist copy its decks ``.include`` on every run. A
shared filename lets one control's run silently change which extraction a
sibling's committed decks replay against (#324).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

CONTROL = Path(__file__).resolve().parents[1] / "por-output-chain-deglitch" / "control"
DUT_INCLUDE = re.compile(r'^\.include "(dut_[^"]+)"', re.MULTILINE)


def committed_includes(pattern: str) -> set[str]:
    return {
        name
        for deck in (CONTROL / "decks").glob(pattern)
        for name in DUT_INCLUDE.findall(deck.read_text())
    }


class ControlInputIsolationTest(unittest.TestCase):
    def test_width_decks_include_only_their_own_copies(self):
        self.assertEqual(
            committed_includes("w_*.spice"),
            {"dut_width_schematic.spice", "dut_width_postlayout.spice"},
        )

    def test_asymmetry_decks_do_not_include_a_siblings_copy(self):
        names = committed_includes("postlayout__*.spice") | committed_includes("schematic__*.spice")
        self.assertEqual(names, {"dut_schematic.spice", "dut_postlayout.spice"})

    def test_runners_write_the_names_their_decks_include(self):
        for script, prefix in (("run_dwell_sweep.py", "dut_dwell_"),
                               ("run_glitch_width_sweep.py", "dut_width_")):
            names = set(re.findall(r"dut_\w*\{variant\}", (CONTROL / script).read_text()))
            self.assertEqual(names, {prefix + "{variant}"}, script)


if __name__ == "__main__":
    unittest.main()
