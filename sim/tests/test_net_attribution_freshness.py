"""Keep the retained net-attribution evidence measured on the live extraction (#913)."""

import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXTRACTED = "layout/postlayout/temp_por_top.spice"
LOGS = ROOT / "sim/por-brownout-slew/control/logs"


class NetAttributionFreshnessTests(unittest.TestCase):
    def test_live_extraction_is_measured(self):
        """Every retained extracted-anchor report names the extraction on disk.

        A layout change that regenerates the extraction fails this until the
        60-deck grid is re-run on it (#913); the rerun is not deferred here."""
        live = hashlib.sha256((ROOT / EXTRACTED).read_bytes()).hexdigest()
        reports = list(LOGS.glob("klt-na-ext-*.report.json"))
        self.assertEqual(len(reports), 6)  # two slews at each of three supplies
        for path in reports:
            with self.subTest(report=path.name):
                closure = json.loads(path.read_bytes())["environment"]["netlist_closure"]
                measured, = [entry["sha256"] for entry in closure if entry["path"] == EXTRACTED]
                self.assertEqual(measured, live, "re-run the net-attribution grid on the new extraction")


if __name__ == "__main__":
    unittest.main()
