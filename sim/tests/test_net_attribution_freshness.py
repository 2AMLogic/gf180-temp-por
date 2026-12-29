"""Which extraction the net-attribution evidence describes (#913).

The replay tests read a saved copy of the measured netlist, so they cannot
notice the live extraction moving. This module does: the live netlist must be
the measured one, or the one revision declared stale below. Any further change
to the extraction fails here until the control is re-run or the declaration is
deliberately updated.
"""

import hashlib
import unittest

from net_attribution_inputs import (
    MEASURED_EXTRACTION, MEASURED_SHA256, REPO_ROOT,
)

LIVE = REPO_ROOT / "layout" / "postlayout" / "temp_por_top.spice"
RESULTS = (REPO_ROOT / "sim" / "por-brownout-slew" / "control"
           / "net_attribution_results.md")
#: live netlist sha256 -> the issue tracking the re-run.
DECLARED_STALE = {
    "144bd51d3f72b72dd456b4414f46f7c9b9ae40df963dcbd6a99d6c9c970f4539": "#913",
}


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class NetAttributionFreshnessTests(unittest.TestCase):
    def test_saved_netlist_is_the_one_the_results_name(self):
        self.assertEqual(_sha256(MEASURED_EXTRACTION), MEASURED_SHA256)
        self.assertIn(f"(sha256 `{MEASURED_SHA256[:12]}…`)", RESULTS.read_text())

    def test_live_extraction_is_measured_or_declared_stale(self):
        live = _sha256(LIVE)
        self.assertIn(live, {MEASURED_SHA256, *DECLARED_STALE},
                      "the net-attribution evidence no longer describes the "
                      "extraction: re-run run_net_attribution.py")


if __name__ == "__main__":
    unittest.main()
