"""Check the settled CTAT readout with and without the on-chip filter."""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import corners, pdk, report, runner, testbench  # noqa: E402


class CtatReadoutTest(unittest.TestCase):
    def test_extrema_detect_chop_kick_that_the_mean_hides(self):
        try:
            models = pdk.find_pdk()
            runner.ngspice_version()
        except (pdk.PdkNotFound, runner.NgspiceMissing) as exc:
            self.skipTest(str(exc))

        designer = testbench.load(SIM_DIR / "temp-core-designer-check")
        # Keep the designer bench's enabled DUT, pad load and readout window.
        # The disabled, nominal-rail and loaded copies measure other effects.
        stimulus = (designer.directory / "stimulus.spice").read_text()
        enabled = stimulus.split("* ---- 2. disabled DUT")[0]
        export = (SIM_DIR.parent / "design/netlist/temp_core.spice").read_text()
        unfiltered, count = re.subn(r"^XCCF .*\n", "", export, flags=re.MULTILINE)
        self.assertEqual(count, 1)
        checks = {name: check for name, check in designer.checks.items()
                  if name.startswith("ctat_error_")}
        bench = replace(
            designer,
            analyses=tuple(line for line in designer.analyses if line.startswith(
                ("tran ", "meas tran tk_avg ", "meas tran vctat_"))),
            measure={name: expr for name, expr in designer.measure.items()
                     if name.startswith("ctat_error_")},
            checks=checks,
        )
        point = corners.PvtPoint(corners.CORNERS["ff"], 125, 3.63)

        with tempfile.TemporaryDirectory() as work:
            for name, body, expected_failures in (
                ("filtered", export, set()),
                ("unfiltered", unfiltered, {"ctat_error_max_c"}),
            ):
                with self.subTest(name=name):
                    directory = Path(work) / name
                    directory.mkdir()
                    netlist = directory / "ctat.spice"
                    netlist.write_text(enabled + body)
                    result = runner.run_point(
                        replace(bench, netlist=netlist), models, point, directory,
                    )
                    self.assertEqual(result.status, "ok", result.message)
                    self.assertLess(abs(result.measurements["ctat_error_avg_c"]), 3)
                    failures = report.evaluate_checks(checks, [result], {})
                    self.assertEqual(
                        {failure["measurement"] for failure in failures}, expected_failures
                    )


if __name__ == "__main__":
    unittest.main()
