"""Exercise the DR-013 pad measurement against known ngspice waveforms."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM))
from harness import runner, testbench  # noqa: E402

EXPERIMENT = SIM / "por-top-dip-assertion"


class DipAssertionTests(unittest.TestCase):
    def test_fixed_edges_share_the_normalized_slew_deck(self):
        tb = testbench.load(EXPERIMENT)
        for case, seconds in (("b1", 0.0003), ("b3", 0.001), ("b6", 0.003)):
            other = testbench.load(EXPERIMENT / f"testbench-{case}")
            self.assertEqual(other.netlist.resolve(), tb.netlist.resolve())
            self.assertEqual(other.params["fixed_edge_s"], seconds)
            self.assertEqual(other.checks, tb.checks)
            self.assertEqual(other.analyses, tb.analyses)

    @unittest.skipUnless(shutil.which("ngspice"), "requires ngspice, no PDK")
    def test_first_fall_must_occur_within_the_dip(self):
        tb = testbench.load(EXPERIMENT)
        stimulus = (tb.directory / "stimulus.spice").read_text()
        for case, fall_ms in (("early", 20.10), ("valid", 20.50), ("late", 21.10), ("missing", None)):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                # Every trace falls once during startup. The early trace also
                # falls at an acceptable voltage later in the same dip.
                knots = "0 0 1m 1 2m 1 2.001m 0 5m 0 5.001m 1"
                if fall_ms is not None:
                    knots += f" {fall_ms}m 1 {fall_ms+0.001}m 0"
                    if case == "early":
                        knots += " 20.3m 0 20.301m 1 20.5m 1 20.501m 0"
                    knots += " 26m 0 26.001m 1"
                lines = [
                    "* Known reset signals on the production stimulus",
                    ".param fixed_edge_s=0 vdd_val=3.3", stimulus,
                    ".subckt por_top VDD VSS RESETn", f"vstate state 0 PWL({knots})",
                    "bout RESETn 0 v=v(VDD)*v(state)", "eraw por_raw 0 RESETn 0 1",
                    "eok bias_ok 0 por_raw 0 1", "vref vref 0 1.2",
                    "xcmp VDD mock_cmp", "xbias VDD mock_bias", ".ends",
                    ".subckt mock_cmp rail", "es sns 0 rail 0 0.5", ".ends",
                    ".subckt mock_bias rail", "va na 0 0.6", "vb nbtop 0 0.603", ".ends",
                ]
                cards = list(tb.analyses)
                for name, expression in tb.measure.items():
                    cards.extend([f"let m_{name} = {expression}", f"print m_{name}"])
                deck = Path(tmp) / "known.spice"
                deck.write_text("\n".join(lines + runner.deck_control_block(cards)))
                run = subprocess.run(["ngspice", "-b", deck.name], cwd=tmp,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, check=True)
                readings = runner.parse_measurements(run.stdout)
                self.assertAlmostEqual(readings["fall_slew_mvus"], 2.3)
                self.assertEqual(readings["in_envelope"], 1)
                if case == "missing":
                    self.assertNotIn("vdd_at_resetn_v", readings)
                    self.assertNotIn("t_resetn_us", readings)
                    continue
                if case == "valid":
                    self.assertEqual(readings.keys(), tb.measure.keys())
                self.assertEqual(readings["vdd_at_resetn_v"] <= tb.checks["vdd_at_resetn_v"]["max"],
                                 case != "early")
                self.assertEqual(readings["resetn_before_recovery_us"] >= 0, case != "late")
                self.assertEqual(readings["min_pad_margin_in_dip_v"] < 0, case != "late")


class CrossingEdgeTests(unittest.TestCase):
    def test_recorded_fast_edge_crossings_are_split_by_edge(self):
        sys.path.insert(0, str(EXPERIMENT / "control"))
        import crossing_edge

        self.assertEqual(crossing_edge.edge(350.0), "dip")
        self.assertEqual(crossing_edge.edge(350.01), "recovery")
        self.assertEqual(crossing_edge.edge(None), "no crossing")
        table, lost_reset = crossing_edge.classify()
        self.assertEqual(sum(table.values()), 81)
        on_recovery = sum(n for (check, edge, _, _), n in table.items()
                          if check == "pass" and edge == "recovery")
        self.assertEqual(on_recovery, 28)
        self.assertEqual(table[("pass", "recovery", "unmeasured", "no crossing")], 19)
        self.assertEqual(len(lost_reset), 20)
