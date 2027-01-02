"""Pairing the five-pad and bias_core draw accountings by seed (#971).

Synthetic accountings only: rows built through the same ``mc_draws.draws_csv``
the two ``analyze_draws.py`` scripts write, so the pairing is tested on the
file shape it reads.
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

import mc_draws  # noqa: E402
from harness import montecarlo, testbench  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pairs = _load("pair_bias_draws", SIM_DIR / "por-vth-mc" / "pair_bias_draws.py")

POR_COLUMNS = ["vpor_rise_v", "vpor_fall_v", "v_hys_mv", "vref_settle_late_v", "dv_settle_late_mv"]
BIAS_COLUMNS = ["vref_hold_late_v", "dv_settle_late_mv", "v_ok_fall_v"]


def _grid(slug: str, n: int) -> list[montecarlo.McPoint]:
    tb = testbench.load(SIM_DIR / slug)
    return montecarlo.build_mc_grid(
        montecarlo.load_binding_points(tb), n, int(tb.mc["seed_base"]), enforce_min=False,
    )


class SeedArithmeticTests(unittest.TestCase):
    def test_the_two_benches_share_all_but_one_seed_per_binding_point(self):
        """The pairing rests on this: seed bases one apart, same binding
        points in the same order, so five-pad draw s and bias_core draw
        s + 1 run on one seed."""
        por = {(p.label, p.seed): p.sample for p in _grid("por-vth-mc", 4)}
        bias = {(p.label, p.seed): p.sample for p in _grid("bias-core-mc", 4)}
        shared = set(por) & set(bias)
        self.assertEqual(len(shared), 5 * 3)
        self.assertTrue(all(bias[key] == por[key] + 1 for key in shared))


class PairingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        por_points = [p for p in _grid("por-vth-mc", 3) if p.label == "vth-rise-min"]
        bias_points = [p for p in _grid("bias-core-mc", 3) if p.label == "vth-rise-min"]
        # Shared seeds: five-pad samples 0 and 1 with bias_core samples 1 and 2.
        self.por = [
            mc_draws.Draw(por_points[0], "valid pair", "", {
                "vpor_rise_v": 2.60, "vpor_fall_v": 2.9605, "v_hys_mv": -360.5,
                "vref_settle_late_v": 1.200001, "dv_settle_late_mv": 3.1,
            }),
            mc_draws.Draw(por_points[1], "missing crossing", "no release or assert crossing", {
                "vref_settle_late_v": 1.19, "dv_settle_late_mv": 0.9,
            }),
            mc_draws.Draw(por_points[2], "valid pair", "", {
                "vpor_rise_v": 2.61, "vpor_fall_v": 2.44, "v_hys_mv": 170.0,
                "vref_settle_late_v": 1.21, "dv_settle_late_mv": 3.3,
            }),
        ]
        self.bias = [
            mc_draws.Draw(bias_points[0], "holds through both", "", {
                "vref_hold_late_v": 1.18, "dv_settle_late_mv": 2.0, "v_ok_fall_v": 1.2,
            }),
            mc_draws.Draw(bias_points[1], "drops out on the falling ramp", "fell at 2.9604 V", {
                "vref_hold_late_v": 1.2, "dv_settle_late_mv": 3.1, "v_ok_fall_v": 2.9604,
            }),
            mc_draws.Draw(bias_points[2], "drops out before the hold", "", {
                "vref_hold_late_v": 1.195, "dv_settle_late_mv": 0.9, "v_ok_fall_v": 2.1,
            }),
        ]

    def joined(self):
        (self.dir / "por.csv").write_text(mc_draws.draws_csv(self.por, POR_COLUMNS))
        (self.dir / "bias.csv").write_text(mc_draws.draws_csv(self.bias, BIAS_COLUMNS))
        return pairs.pair(pairs.read_draws(self.dir / "por.csv"), pairs.read_draws(self.dir / "bias.csv"))

    def test_draws_pair_on_seed_not_on_sample_index(self):
        joined = self.joined()
        got = [(a["sample"], b["sample"]) for a, b in joined["pairs"]["vth-rise-min"]]
        self.assertEqual(got, [(0, 1), (1, 2)])
        self.assertEqual([r["sample"] for r in joined["por_only"]], [2])
        self.assertEqual([r["sample"] for r in joined["bias_only"]], [0])

    def test_cross_table_counts_each_shared_seed_once(self):
        table = pairs.cross_table(self.joined()["pairs"]["vth-rise-min"])
        self.assertEqual(table[("drops out on the falling ramp", "valid pair")], 1)
        self.assertEqual(table[("drops out before the hold", "missing crossing")], 1)
        self.assertEqual(sum(table.values()), 2)

    def test_agreement_counts_a_reading_outside_the_tolerance(self):
        agree = pairs.agreement(self.joined()["pairs"]["vth-rise-min"])
        vref = agree["`VREF` at 10.9 ms"]
        # 1.200001 against 1.2 is inside 2 uV; 1.19 against 1.195 is not.
        self.assertEqual((vref["compared"], len(vref["differing"])), (2, 1))
        self.assertEqual(vref["differing"][0][0]["sample"], 1)
        dv = agree["`V(NBTOP) − V(NA)` at 10.9 ms"]
        self.assertEqual((dv["compared"], len(dv["differing"])), (2, 0))

    def test_a_reading_one_side_lacks_is_not_compared(self):
        del self.bias[1].measurements["vref_hold_late_v"]
        vref = pairs.agreement(self.joined()["pairs"]["vth-rise-min"])["`VREF` at 10.9 ms"]
        self.assertEqual((vref["compared"], len(vref["differing"])), (1, 1))

    def test_inverted_pairs_are_the_valid_pairs_with_negative_hysteresis(self):
        flipped = pairs.inverted(self.joined()["pairs"]["vth-rise-min"])
        self.assertEqual([(a["sample"], b["class"]) for a, b in flipped],
                         [(0, "drops out on the falling ramp")])

    def test_a_repeated_seed_is_refused(self):
        self.bias.append(self.bias[0])
        with self.assertRaises(ValueError):
            self.joined()

    def test_record_renders_the_counts_it_was_given(self):
        text = pairs.render("POR", "BIAS", self.joined(), "2027-01-02T00:00:00+00:00", "tester")
        self.assertIn("The five-pad accounting lists 3 draws and the `bias_core` accounting 3. "
                      "2 seeds are in both.", text)
        self.assertIn("| `vth-rise-min` | 2 | 2 | 0 |", text)
        self.assertIn("| drops out on the falling ramp | 1 | 0 | 1 |", text)
        self.assertIn("| sum | 1 | 1 | 2 |", text)
        self.assertIn("1 valid pairs on shared seeds read an assert above their release.", text)
        self.assertIn("differ by at most 0.1 mV", text)
        self.assertIn("`VREF` at 10.9 ms differs by -0.005 V at `vth-rise-min`", text)

    def test_missing_accounting_names_the_step_to_run(self):
        with self.assertRaises(FileNotFoundError) as caught:
            pairs.read_draws(self.dir / "absent.csv")
        self.assertIn("analyze_draws.py --write", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
