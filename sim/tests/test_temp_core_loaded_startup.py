#!/usr/bin/env python3
"""Single-corner regression for the DR-031 loaded startup limit cycle.

Run with ngspice and the gf180mcuD PDK. The variants are scratch copies
of the designer bench, never evidence records or edited source decks.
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


class LoadedStartupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.models = pdk.find_pdk()
            runner.ngspice_version()
        except (pdk.PdkNotFound, runner.NgspiceMissing) as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.bench = testbench.load(SIM_DIR / "temp-core-designer-check")
        cls.point = corners.PvtPoint(corners.CORNERS["ss"], -40, 2.97)

    def run_probe(self, netlist):
        # The 80–120 µs window spans about 34 cycles of the failure.
        # The slow PTAT filter is still settling, so probe the loop itself.
        probes = {
            "nd_peak": "max v(xld.nd)",
            "n2_low": "min v(xld.n2)",
            "n2_peak": "max v(xld.n2)",
            "pg_low": "min v(xld.pg)",
            "pg_high": "max v(xld.pg)",
        }
        analyses = [
            f"meas tran {name} {expr} from=80u to=120u"
            for name, expr in probes.items()
        ]
        bench = replace(
            self.bench, netlist=netlist, analyses=("tran 20n 120u", *analyses),
            measure={name: name for name in probes},
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = runner.run_point(bench, self.models, self.point, Path(tmp))
        self.assertEqual(result.status, "ok", result.message)
        return result.measurements

    def probe_with_one_pad_loaded(self, wide, unloaded_resistor):
        text, count = re.subn(
            rf"^({unloaded_resistor}\s+\S+\s+0\s+)10meg$", r"\g<1>1T", wide,
            flags=re.MULTILINE,
        )
        self.assertEqual(count, 1)
        with tempfile.TemporaryDirectory() as tmp:
            variant = Path(tmp) / "control.spice"
            variant.write_text(text)
            return self.run_probe(variant)

    def test_loaded_startup(self):
        # The standard load check averages PTAT. Check the loaded copy's
        # detector peak too, so repeated kicks cannot hide in an average.
        live = self.run_probe(self.bench.netlist)
        nd_limit = self.bench.checks["vnd_mv"]["max"] / 1000
        self.assertLess(live["nd_peak"], nd_limit)

        # Widen the detector while keeping the PTAT filter in both controls.
        # The CTAT capacitor suppresses repeated kicks even with this detector.
        wide, count = re.subn(
            r"^(XMSU2 .*? W=)\S+", r"\g<1>2u", self.bench.netlist.read_text(),
            flags=re.MULTILINE,
        )
        self.assertEqual(count, 1)
        filtered_ctat = self.probe_with_one_pad_loaded(wide, "Rlpl")
        self.assertLess(filtered_ctat["nd_peak"], nd_limit)

        # The original limit cycle also used a 20 kOhm isolation resistor
        # and the 12 um Miller plate. Reproduce that loop in the control.
        original_loop, count = re.subn(
            r"^(XRISO .*? r_length=)\S+", r"\g<1>111.05u", wide, flags=re.MULTILINE,
        )
        self.assertEqual(count, 1)
        original_loop, count = re.subn(
            r"^(XCC .*? c_width=)\S+ c_length=\S+", r"\g<1>12u c_length=12u",
            original_loop, flags=re.MULTILINE,
        )
        self.assertEqual(count, 1)
        unfiltered, count = re.subn(r"^XCCF .*\n", "", original_loop, flags=re.MULTILINE)
        self.assertEqual(count, 1)
        ctat = self.probe_with_one_pad_loaded(unfiltered, "Rlpl")
        ptat = self.probe_with_one_pad_loaded(unfiltered, "Rlcl")
        self.assertGreater(ctat["nd_peak"], nd_limit)
        self.assertLess(ctat["n2_peak"], live["n2_low"])
        self.assertLess(ctat["pg_low"], live["pg_low"])
        self.assertGreater(ctat["pg_high"], live["pg_high"])
        self.assertLess(ptat["nd_peak"], nd_limit)


if __name__ == "__main__":
    unittest.main()
