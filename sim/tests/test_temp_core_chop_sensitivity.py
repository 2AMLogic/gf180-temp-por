#!/usr/bin/env python3
"""Single-corner sensitivity checks for the DR-031 chopper.

Run with ngspice and the gf180mcuD PDK. Every variant is a scratch copy of
the designer bench at TT/27 C/3.30 V, never an evidence record.

* A deterministic threshold perturbation on one input-pair or load-mirror
  device must not reach the averaged offset V(NA) - V(NB): the chopper has
  to modulate both.
* A commutator phase held static must fail the designer bench.
"""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import corners, pdk, runner, testbench  # noqa: E402

# About the installed model's one-device threshold sigma for the mirror.
DELVTO_V = 0.0006


class ChopSensitivityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.models = pdk.find_pdk()
            runner.ngspice_version()
        except (pdk.PdkNotFound, runner.NgspiceMissing) as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.bench = testbench.load(SIM_DIR / "temp-core-designer-check")
        cls.point = corners.PvtPoint(corners.CORNERS["tt"], 27, 3.3)
        cls.nominal = cls.run_bench(cls.bench)

    @classmethod
    def run_bench(cls, bench):
        with tempfile.TemporaryDirectory() as tmp:
            result = runner.run_point(bench, cls.models, cls.point, Path(tmp))
        if result.status != "ok":
            raise AssertionError(result.message)
        return result.measurements

    def assert_offset_chopped(self, device):
        alter = f"alter @m.xdut.{device}.m0[delvto]={DELVTO_V}"
        shifted = self.run_bench(
            replace(self.bench, analyses=(alter, *self.bench.analyses))
        )
        # Unchopped, this perturbation moves the offset by hundreds of uV.
        self.assertLess(abs(shifted["aoffs_uv"] - self.nominal["aoffs_uv"]), 50.0)
        self.assertLess(abs(shifted["vptat"] - self.nominal["vptat"]), 1.5e-3)

    def test_input_pair_offset_is_chopped(self):
        self.assert_offset_chopped("xmi2")

    def test_load_mirror_offset_is_chopped(self):
        self.assert_offset_chopped("xml2")

    def test_stuck_phases_fail_the_bench(self):
        # Hold the switches in phase 1 while the ring keeps running.
        stuck, count = re.subn(
            r"^(\.subckt temp_core .*)$",
            r"\1\nVSTK1 P1 EN 0\nVSTK2 P2 VSS 0",
            self.bench.netlist.read_text(),
            flags=re.MULTILINE,
        )
        self.assertEqual(count, 1)
        with tempfile.TemporaryDirectory() as tmp:
            variant = Path(tmp) / "stuck.spice"
            variant.write_text(stuck)
            got = self.run_bench(replace(self.bench, netlist=variant))
        for name in ("p1_swing_pct", "p2_swing_pct"):
            self.assertLess(got[name], self.bench.checks[name]["min"])
            self.assertGreaterEqual(
                self.nominal[name], self.bench.checks[name]["min"]
            )


class StartupStoppedRingTest(unittest.TestCase):
    def test_stopped_ring_fails_the_startup_bench(self):
        try:
            models = pdk.find_pdk()
            runner.ngspice_version()
        except (pdk.PdkNotFound, runner.NgspiceMissing) as exc:
            raise unittest.SkipTest(str(exc)) from exc
        bench = testbench.load(SIM_DIR / "temp-core-startup")
        point = corners.PvtPoint(corners.CORNERS["tt"], 27, 3.3)
        # Hold the ring stopped through the cold start and the restart.
        stopped, count = re.subn(
            r"^(xdut .* temp_core)$",
            r"\1\nRstop xdut.r0 0 1",
            bench.netlist.read_text(),
            flags=re.MULTILINE,
        )
        self.assertEqual(count, 1)
        with tempfile.TemporaryDirectory() as tmp:
            live = runner.run_point(bench, models, point, Path(tmp) / "live")
            variant = Path(tmp) / "stopped.spice"
            variant.write_text(stopped)
            dead = runner.run_point(
                replace(bench, netlist=variant), models, point, Path(tmp) / "dead"
            )
        self.assertEqual(live.status, "ok", live.message)
        self.assertEqual(dead.status, "ok", dead.message)
        for run in ("run1", "run2"):
            for phase in ("p1", "p2"):
                name = f"{phase}_swing_{run}_pct"
                floor = bench.checks[name]["min"]
                self.assertGreaterEqual(live.measurements[name], floor)
                self.assertLess(dead.measurements[name], floor)


class TopReleaseStoppedRingTest(unittest.TestCase):
    def test_stopped_ring_fails_the_top_release_bench(self):
        try:
            models = pdk.find_pdk()
            runner.ngspice_version()
        except (pdk.PdkNotFound, runner.NgspiceMissing) as exc:
            raise unittest.SkipTest(str(exc)) from exc
        bench = testbench.load(SIM_DIR / "temp-por-top-release")
        point = corners.PvtPoint(corners.CORNERS["tt"], 27, 3.3)
        # RESETn releases near 10 ms at this point, so move the 27-29 ms
        # released window to 12.0-12.2 ms and keep the live run short.
        analyses = tuple(
            a.replace("tran 1u 30m", "tran 1u 12.2m")
            .replace("from=27m to=29m", "from=12m to=12.2m")
            .replace("from=28m to=30m", "from=12m to=12.2m")
            .replace("at=28m", "at=12m")
            for a in bench.analyses
        )
        bench = replace(bench, analyses=analyses)
        stopped, count = re.subn(
            r"^(xdut .* temp_por_top)$",
            r"\1\nRstop xdut.xtemp.r0 0 1",
            bench.netlist.read_text(),
            flags=re.MULTILINE,
        )
        self.assertEqual(count, 1)
        with tempfile.TemporaryDirectory() as tmp:
            live = runner.run_point(
                bench, models, point, Path(tmp) / "live", timeout_s=900
            )
            variant = Path(tmp) / "stopped.spice"
            variant.write_text(stopped)
            dead = runner.run_point(
                replace(bench, netlist=variant), models, point,
                Path(tmp) / "dead", timeout_s=900,
            )
        self.assertEqual(live.status, "ok", live.message)
        self.assertEqual(dead.status, "ok", dead.message)
        for name in ("p1_swing_pct", "p2_swing_pct"):
            floor = bench.checks[name]["min"]
            self.assertGreaterEqual(live.measurements[name], floor)
            self.assertLess(dead.measurements[name], floor)


if __name__ == "__main__":
    unittest.main()
