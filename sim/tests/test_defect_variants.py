#!/usr/bin/env python3
"""The negative-control (known-bad) Monte Carlo variants (#417).

Each ``sim/<exp>-defect/`` experiment must be its nominal sibling plus exactly
the declared top-level shunt resistors, an independent seed range and
unchanged limits, so a control can only differ from the nominal campaign by
the declared defects.

    python3 -m unittest discover -s sim/tests -k defect
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]

#: experiment -> the defect cards its stimulus adds after the nominal
#: stimulus, and the tb.json ``params`` that set them.
DEFECTS = {
    "temp-accuracy-mc": (["Rdef xdut.nb 0 {rdef}"], {"rdef"}),
    "por-threshold-mc": (["Rdef xdut.sns 0 {rdef}", "Rhysdef xdut.snsb 0 {rhys}"], {"rdef", "rhys"}),
}


def _tb(slug: str) -> dict:
    return json.loads((SIM / slug / "testbench" / "tb.json").read_text())


def _cards(text: str) -> list[str]:
    """Netlist cards only: comments and blank lines dropped."""
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("*")
    ]


class DefectVariantTest(unittest.TestCase):
    def test_stimulus_is_nominal_plus_declared_shunts(self):
        for nominal, (cards, _) in DEFECTS.items():
            base = (SIM / nominal / "testbench" / "stimulus.spice").read_text()
            extra = (SIM / f"{nominal}-defect" / "testbench" / "stimulus.spice").read_text()
            self.assertTrue(extra.startswith(base.rstrip("\n")), nominal)
            self.assertEqual(_cards(extra[len(base.rstrip("\n")):]), cards, nominal)

    def test_generated_fragment_is_the_stimulus_plus_the_design(self):
        for nominal in DEFECTS:
            directory = SIM / f"{nominal}-defect" / "testbench"
            stim = (directory / "stimulus.spice").read_text()
            netlist = (directory / _tb(f"{nominal}-defect")["netlist"]).read_text()
            self.assertEqual(_cards(netlist)[: len(_cards(stim))], _cards(stim), nominal)

    def test_manifest_differs_only_in_declared_fields(self):
        for nominal, (_, params) in DEFECTS.items():
            a, b = _tb(nominal), _tb(f"{nominal}-defect")
            self.assertEqual(a["checks"], b["checks"], "limits must stay the nominal row limits")
            self.assertEqual(a["measure"], b["measure"])
            self.assertEqual(a["analyses"], b["analyses"])
            self.assertEqual(a["mc"]["n"], b["mc"]["n"])
            self.assertEqual(a["mc"]["binding_points"], b["mc"]["binding_points"])
            self.assertEqual(a["mc"].get("derive"), b["mc"].get("derive"))
            self.assertEqual(set(b["params"]), params)
            self.assertFalse(params & set(a.get("params", {})))

    def test_defect_cards_name_their_params(self):
        for nominal, (cards, params) in DEFECTS.items():
            used = {word[1:-1] for card in cards for word in card.split() if word.startswith("{")}
            self.assertEqual(used, params, nominal)
            for value in _tb(f"{nominal}-defect")["params"].values():
                self.assertIsInstance(value, str, "a tb.json param is emitted verbatim into .param")

    def test_seed_ranges_cannot_overlap(self):
        for nominal in DEFECTS:
            a, b = _tb(nominal)["mc"], _tb(f"{nominal}-defect")["mc"]
            span = len(a["binding_points"]) * 100_000 + a["n"]
            self.assertGreaterEqual(abs(b["seed_base"] - a["seed_base"]), span)


if __name__ == "__main__":
    unittest.main()
