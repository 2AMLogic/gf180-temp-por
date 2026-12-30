"""Grade both ends of the settled CTAT waveform at binding readout corners."""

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
    @classmethod
    def setUpClass(cls):
        try:
            cls.models = pdk.find_pdk()
            runner.ngspice_version()
        except (pdk.PdkNotFound, runner.NgspiceMissing) as exc:
            raise unittest.SkipTest(str(exc)) from exc

        designer = testbench.load(SIM_DIR / "temp-core-designer-check")
        stimulus = (designer.directory / "stimulus.spice").read_text()
        cls.enabled = stimulus.split("* ---- 2. disabled DUT")[0]
        cls.export = (SIM_DIR.parent / "design/netlist/temp_core.spice").read_text()
        # Use the production transfer, limits, load and measurement window.
        cls.bench = replace(
            designer,
            analyses=tuple(line for line in designer.analyses if line.startswith(
                ("tran ", "meas tran tk_avg ", "meas tran vctat_"))),
            measure={name: expr for name, expr in designer.measure.items()
                     if name.startswith("ctat_error_")},
            checks={name: check for name, check in designer.checks.items()
                    if name.startswith("ctat_error_")},
        )

    def assert_readout(self, point, body, expected_failures, *, max_step=None, stimulus=None):
        bench = self.bench
        if max_step:
            tran, *measurements = bench.analyses
            bench = replace(bench, analyses=(f"{tran} 0 {max_step}", *measurements))
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            netlist = directory / "ctat.spice"
            netlist.write_text((self.enabled if stimulus is None else stimulus) + body)
            result = runner.run_point(
                replace(bench, netlist=netlist), self.models, point, directory,
            )
        self.assertEqual(result.status, "ok", result.message)
        self.assertLess(abs(result.measurements["ctat_error_avg_c"]), 3)
        failures = report.evaluate_checks(bench.checks, [result], {})
        self.assertEqual({f["measurement"] for f in failures}, expected_failures,
                         result.measurements)

    def test_unfiltered_pad_at_hot_ff(self):
        point = corners.PvtPoint(corners.CORNERS["ff"], 125, 3.63)
        self.assert_readout(point, self.export, set())
        unfiltered, count = re.subn(r"^XCCF .*\n", "", self.export, flags=re.MULTILINE)
        self.assertEqual(count, 1)
        self.assert_readout(point, unfiltered, {"ctat_error_max_c"})

    def test_res_ss_60c_peak_with_a_passing_mean(self):
        point = corners.PvtPoint(corners.CORNERS["res_ss"], 60, 3.63)
        self.assert_readout(point, self.export, set(), max_step="5n")
        prior, count = re.subn(
            r"^(XCCF .*?c_width=)\S+ c_length=\S+", r"\g<1>50u c_length=50u",
            self.export, flags=re.MULTILINE,
        )
        self.assertEqual(count, 1)
        self.assert_readout(point, prior, {"ctat_error_max_c"}, max_step="5n")

    def test_res_ss_60c_at_specified_minimum_pad_load(self):
        # The larger series resistance also increases the DC load error.
        loaded, count = re.subn(r"^(Rl[pc]\s+\S+ 0 )1T$", r"\g<1>1G",
                                self.enabled, flags=re.MULTILINE)
        self.assertEqual(count, 2)
        point = corners.PvtPoint(corners.CORNERS["res_ss"], 60, 3.63)
        self.assert_readout(point, self.export, set(), max_step="5n", stimulus=loaded)


if __name__ == "__main__":
    unittest.main()
