"""Bind a deferred net-attribution rerun to the two extractions it concerns (#913)."""

import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXTRACTED = "layout/postlayout/temp_por_top.spice"
LOGS = ROOT / "sim/por-brownout-slew/control/logs"

# (measured, current). Retire this pair when #913 publishes the new campaign.
# `current` is the CO.6a Metal1 extension on the #864 resistor and #856 PNP
# redraws (#852), which regenerates layout/postlayout/temp_por_top.spice.
DEFERRED = (
    "289152546834414f364c03c59f05e7f2e9e5750b8db8b9398c11b279b550d09c",
    "179303f775cde03b3870d26330d783ffefa6843e0324d758cb85aa6c1b477876",
)


class NetAttributionFreshnessTests(unittest.TestCase):
    def test_live_extraction_is_measured_or_declared_stale(self):
        live = hashlib.sha256((ROOT / EXTRACTED).read_bytes()).hexdigest()
        reports = list(LOGS.glob("klt-na-ext-*.report.json"))
        self.assertEqual(len(reports), 6)  # two slews at each of three supplies
        for path in reports:
            with self.subTest(report=path.name):
                closure = json.loads(path.read_bytes())["environment"]["netlist_closure"]
                measured, = [entry["sha256"] for entry in closure if entry["path"] == EXTRACTED]
                if measured != live:
                    self.assertEqual((measured, live), DEFERRED,
                                     "re-run the net-attribution grid on the new extraction")


if __name__ == "__main__":
    unittest.main()
