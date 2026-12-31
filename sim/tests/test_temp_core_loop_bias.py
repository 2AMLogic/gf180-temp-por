"""Phase-1 AC bench regression at the FS corner with two DC solutions."""

from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import corners, pdk, report, runner, testbench  # noqa: E402


class LoopBiasTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.models = pdk.find_pdk()
            runner.ngspice_version()
        except (pdk.PdkNotFound, runner.NgspiceMissing) as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.bench = testbench.load(SIM_DIR / "temp-core-loop-stability")
        cls.point = corners.PvtPoint(corners.CORNERS["fs"], 27, 3.30)

    def test_margins_at_regulating_bias(self):
        with tempfile.TemporaryDirectory() as tmp:
            point = runner.run_point(self.bench, self.models, self.point, Path(tmp))
        self.assertEqual(point.status, "ok", point.message)
        self.assertEqual(report.evaluate_checks(self.bench.checks, [point], {}), [])
        # Compare independently against the designer bench's unloaded PTAT
        # transfer (4.308842 mV/K, +/-3 C untrimmed) at this temperature.
        slope = 4.308842e-3
        self.assertAlmostEqual(
            point.measurements["vptat_dc_v"], (273.15 + self.point.temp_c) * slope,
            delta=3 * slope,
        )

    def test_saturated_bias_fails_without_relying_on_a_missing_crossing(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Force PG low even on solvers which select the active branch
            # by default. Read DC bias and low-frequency gain directly so a
            # missing phase crossing cannot mask a vacuous bias check.
            stuck = Path(tmp) / "stuck.spice"
            stuck.write_text(self.bench.netlist.read_text() + "\nRstuck xdut.pg 0 1\n")
            probes = ("vptat_dc_v", "dc_loopgain_db")
            bench = replace(
                self.bench, netlist=stuck,
                analyses=tuple(
                    line for line in self.bench.analyses if not line.startswith("meas ac ")
                ),
                measure={key: self.bench.measure[key] for key in probes},
            )
            point = runner.run_point(bench, self.models, self.point, Path(tmp))
        self.assertEqual(point.status, "ok", point.message)
        failures = report.evaluate_checks(self.bench.checks, [point], {})
        self.assertEqual({failure["measurement"] for failure in failures}, set(probes))


if __name__ == "__main__":
    unittest.main()
