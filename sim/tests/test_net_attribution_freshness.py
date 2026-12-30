"""Bind a deferred net-attribution rerun to the two extractions it concerns (#913)."""

import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXTRACTED = "layout/postlayout/temp_por_top.spice"
LOGS = ROOT / "sim/por-brownout-slew/control/logs"

# (measured, current). Retire this pair when #913 publishes the new campaign.
DEFERRED = (
    "289152546834414f364c03c59f05e7f2e9e5750b8db8b9398c11b279b550d09c",
    "13a7639d4f041fd20c7f243cca24c85a0b64d148cc0a925dea4c8e4bec1872fe",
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
