#!/usr/bin/env python3
"""Unit tests for sim/por-top-vth-mc/analyze_draws.py (issue #936).

No PDK, ngspice or artifact broker required: the logs are synthetic and the
source record is rendered by the harness's own Monte Carlo renderer, so a
change to that renderer which the accounting can no longer read fails here.

    python3 -m unittest discover -s sim/tests -v
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import evidence_store, mc_report, montecarlo, testbench  # noqa: E402
from harness.runner import PointResult  # noqa: E402
from testutil import fake_pdk, published, stored_manifest  # noqa: E402

RECORD_ID = "20270101-000000-abcdef0"
N = 6
SEED_BASE = 20261231

#: A draw at 3.63 V, the supply of the first binding point. Its second
#: crossings lie on the guard ramps there (22.44 to 35.89 ms, 37.89 to 51.33 ms).
GOOD = {
    "vpor_rise_v": 2.61, "vpor_fall_v": 2.43, "v_hys_mv": 180.0,
    "rise_chatter_guard_ms": 27.4, "fall_chatter_guard_ms": 47.9,
    "vpor_rise_guard_v": 2.60, "vpor_fall_guard_v": 2.44, "v_hys_guard_mv": 160.0,
    "v_hys_rate_guard_delta_mv": 20.0,
    "vref_settle_early_v": 1.2, "vref_settle_late_v": 1.2, "vref_settle_drift_mv": 0.0,
    "por_raw_hi_droop_mv": 0.0,
}
#: The same crossings on the guard ramps at 2.97 V (17 to 25 ms, 27 to 35 ms).
SECOND_AT_2V97 = {"rise_chatter_guard_ms": 22.0, "fall_chatter_guard_ms": 31.0}
PAIR = ("vpor_rise_v", "vpor_fall_v", "v_hys_mv")
GUARD_PAIR = ("vpor_rise_guard_v", "vpor_fall_guard_v", "v_hys_guard_mv", "v_hys_rate_guard_delta_mv")
SECOND = ("rise_chatter_guard_ms", "fall_chatter_guard_ms")


def log_text(values: dict[str, float], extra: str = "") -> str:
    return "\n".join(["No. of Data Rows : 6409", extra, *(f"m_{k} = {v!r}" for k, v in values.items())]) + "\n"


def without(*names: str, **changed: float) -> dict[str, float]:
    return {k: changed.get(k, v) for k, v in GOOD.items() if k not in names}


def good_at(vdd: float) -> dict[str, float]:
    return GOOD if vdd > 3.3 else {**GOOD, **SECOND_AT_2V97}


def load_module():
    spec = importlib.util.spec_from_file_location(
        "analyze_draws_under_test", SIM_DIR / "por-top-vth-mc" / "analyze_draws.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class DrawAccountingFixture(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self.tb = testbench.load(SIM_DIR / "por-top-vth-mc")
        self.bindings = montecarlo.load_binding_points(self.tb)
        self.points = montecarlo.build_mc_grid(self.bindings, N, SEED_BASE, enforce_min=False)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.mod.CORNERS_DIR = root / "sim" / "por-top-vth-mc" / "corners"
        self.mod.RECORDS_DIR = root / "sim" / "por-top-vth-mc" / "records"
        # The producing host's staged copy, which serves without a broker.
        self.logs = evidence_store.stage_dir_for(
            root / "sim" / ".work", "por-top-vth-mc", RECORD_ID) / evidence_store.STAGE_CORNERS
        self.logs.mkdir(parents=True)
        self.manifest = root / evidence_store.manifest_relpath("por-top-vth-mc", RECORD_ID)
        self.manifest.parent.mkdir(parents=True)
        self.mod.RECORDS_DIR.mkdir(parents=True)
        no_broker = mock.patch.dict(os.environ)
        no_broker.start()
        self.addCleanup(no_broker.stop)
        os.environ.pop(evidence_store.BROKER_ENV, None)
        self.pdk = fake_pdk(root / "gf180mcuD")

    def write_record(self, completed: int) -> str:
        results = [
            PointResult(point=p, status="ok" if i < completed else "failed", measurements=dict(GOOD))
            for i, p in enumerate(self.points)
        ]
        record = published(mc_report.build_mc_record(
            tb=self.tb, pdk=self.pdk, binding_points=self.bindings, points=self.points,
            results=results,
            summary=montecarlo.summarize_mc(results, list(self.tb.measure), self.tb.checks),
            ngspice="ngspice-47", repo_root=SIM_DIR.parent, record_id=RECORD_ID,
            started_utc="2027-01-01T00:00:00+00:00", wall_seconds=1.0, n_per_point=N,
            seed_base=SEED_BASE, derived_measures=[],
        ), "por-top-vth-mc")
        text = mc_report.render_mc_record(record, "por-top-vth-mc")
        (self.mod.RECORDS_DIR / f"{RECORD_ID}.md").write_text(text)
        return text

    def write_logs(self, special: dict[tuple[str, int], str | None]) -> None:
        logs = {
            f"{p.corner_id}.log": text for p in self.points
            if (text := special.get((p.label, p.sample), log_text(good_at(p.vdd)))) is not None
        }
        for name, text in logs.items():
            (self.logs / name).write_text(text)
        self.manifest.write_text(stored_manifest("por-top-vth-mc", RECORD_ID, logs))


class ClassifyTests(DrawAccountingFixture):
    def classify(self, text, vdd=3.63):
        point = next(p for p in self.points if p.vdd == vdd)
        return self.mod.classify(point, text, self.tb.checks, self.mod.guard_segment(self.tb, vdd))

    def test_the_guard_ramps_follow_the_supply(self):
        for vdd, expected in ((2.97, (17.0, 25.0, 27.0, 35.0)), (3.63, (22.4433, 35.8866, 37.8866, 51.3299))):
            g = self.mod.guard_segment(self.tb, vdd)
            for got, want in zip((g.up_start, g.up_end, g.down_start, g.down_end), expected):
                self.assertAlmostEqual(got, want, places=4)

    def test_a_recrossing_on_the_plateau_after_16_ms_is_chatter_at_3v63(self):
        # vth-rise-max sample 246 (seed 20261477): a pulse at 20.479 ms on the
        # 2 V plateau supplied a zero guard hysteresis, so the primary pair's
        # -22.954 mV passed the quasi-static check.
        draw = self.classify(log_text(without(
            vpor_fall_v=2.632954, v_hys_mv=-22.954, rise_chatter_guard_ms=20.47884,
            fall_chatter_guard_ms=20.47969, vpor_rise_guard_v=2.0, vpor_fall_guard_v=2.0,
            v_hys_guard_mv=0.0, v_hys_rate_guard_delta_mv=-22.954)))
        self.assertEqual(draw.cause, self.mod.CHATTER)
        self.assertIn("rise_chatter_guard_ms=20.4788", draw.detail)

    def test_the_chatter_limit_is_the_guard_ramp_start_at_each_supply(self):
        for vdd, before, after, fall in ((2.97, 16.9, 17.1, 31.0), (3.63, 22.4, 22.5, 47.9)):
            for rise, cause in ((before, self.mod.CHATTER), (after, self.mod.VALID)):
                with self.subTest(vdd=vdd, rise=rise):
                    draw = self.classify(log_text(without(
                        rise_chatter_guard_ms=rise, fall_chatter_guard_ms=fall)), vdd)
                    self.assertEqual(draw.cause, cause)

    def test_an_early_second_assert_alone_is_chatter(self):
        self.assertEqual(self.classify(log_text(without(fall_chatter_guard_ms=19.1))).cause, self.mod.CHATTER)
        self.assertEqual(
            self.classify(log_text({**good_at(2.97), "fall_chatter_guard_ms": 16.5}), 2.97).cause, self.mod.CHATTER)

    def test_a_second_crossing_off_its_own_guard_ramp_is_a_guard_failure(self):
        # A pulse on the guard up-ramp, a drop in the guard hold, a release in
        # the guard hold. Every other check passes on these readings.
        for vdd, rise, fall in ((3.63, 22.56, 22.57), (3.63, 27.4, 36.5), (3.63, 36.5, 47.9),
                                (2.97, 18.0, 18.1), (2.97, 22.0, 26.0), (2.97, 26.0, 31.0)):
            with self.subTest(vdd=vdd, rise=rise, fall=fall):
                draw = self.classify(log_text(without(
                    rise_chatter_guard_ms=rise, fall_chatter_guard_ms=fall)), vdd)
                self.assertEqual(draw.cause, self.mod.GUARD)
                self.assertIn("not on the guard", draw.detail)

    def test_a_draw_with_every_reading_inside_its_guards_is_a_valid_pair(self):
        self.assertEqual(self.classify(log_text(GOOD)).cause, self.mod.VALID)

    def test_a_reading_outside_its_spec_window_is_still_a_valid_pair(self):
        draw = self.classify(log_text(without(vpor_rise_v=2.80, vpor_rise_guard_v=2.79)))
        self.assertEqual(draw.cause, self.mod.VALID)
        # Sample 349's shape: both asserts near the supply, on their own ramps.
        negative = self.classify(log_text(without(
            vpor_fall_v=3.6208, v_hys_mv=-1010.8, vpor_fall_guard_v=3.6235, v_hys_guard_mv=-1023.5,
            fall_chatter_guard_ms=37.94, v_hys_rate_guard_delta_mv=12.7)))
        self.assertEqual(negative.cause, self.mod.VALID)

    def test_no_release_crossing_is_a_missing_crossing(self):
        draw = self.classify(log_text(without(*PAIR, *SECOND, *GUARD_PAIR, por_raw_hi_droop_mv=3630.0)))
        self.assertEqual(draw.cause, self.mod.MISSING)
        self.assertIn("release", draw.detail)

    def test_a_release_without_an_assert_is_a_missing_crossing(self):
        draw = self.classify(log_text(without("vpor_fall_v", "v_hys_mv", *SECOND, *GUARD_PAIR)))
        self.assertEqual((draw.cause, draw.detail), (self.mod.MISSING, "no assert crossing"))

    def test_a_second_crossing_before_the_guard_segment_is_chatter(self):
        draw = self.classify(log_text(without(
            vpor_fall_v=2.945, v_hys_mv=-324.5, rise_chatter_guard_ms=15.059,
            fall_chatter_guard_ms=15.0593, v_hys_rate_guard_delta_mv=-324.5)))
        self.assertEqual(draw.cause, self.mod.CHATTER)
        self.assertIn("rise_chatter_guard_ms=15.059", draw.detail)

    def test_a_failed_quasi_static_or_settling_check_is_a_guard_failure(self):
        for change in ({"v_hys_rate_guard_delta_mv": 90.0}, {"vref_settle_drift_mv": 3.0},
                       {"vref_settle_late_v": 0.9}, {"por_raw_hi_droop_mv": 60.0}):
            with self.subTest(change=change):
                draw = self.classify(log_text(without(**change)))
                self.assertEqual(draw.cause, self.mod.GUARD)
                self.assertIn(next(iter(change)), draw.detail)

    def test_a_pair_without_its_guard_segment_is_a_guard_failure(self):
        draw = self.classify(log_text(without(*SECOND, *GUARD_PAIR)))
        self.assertEqual(draw.cause, self.mod.GUARD)
        self.assertIn("rise_chatter_guard_ms not measured", draw.detail)

    def test_no_log_an_aborted_run_and_a_truncated_log_are_solver_errors(self):
        self.assertEqual(self.classify(None).cause, self.mod.SOLVER)
        aborted = self.classify(log_text(GOOD, "doAnalyses: TRAN:  Timestep too small; time = 1e-3"))
        self.assertEqual(aborted.cause, self.mod.SOLVER)
        self.assertIn("Timestep too small", aborted.detail)
        truncated = self.classify(log_text(without("vref_settle_late_v", "vref_settle_drift_mv")))
        self.assertEqual(truncated.cause, self.mod.SOLVER)

    def test_a_failed_meas_alone_is_not_a_solver_error(self):
        text = log_text(without(*PAIR, *SECOND, *GUARD_PAIR),
                        "Error: measure  vpor_rise  find(AT) : out of interval")
        self.assertEqual(self.classify(text).cause, self.mod.MISSING)


class CampaignTests(DrawAccountingFixture):
    def test_the_grid_is_rebuilt_from_the_record_the_harness_renders(self):
        campaign = self.mod.read_campaign(self.write_record(completed=len(self.points) - 3))
        self.assertEqual(campaign.labels, [b.label for b in self.bindings])
        self.assertEqual((campaign.n_per_point, campaign.seed_base), (N, SEED_BASE))
        self.assertEqual(campaign.completed, len(self.points) - 3)
        self.assertEqual([(p.corner_id, p.seed) for p in campaign.points],
                         [(p.corner_id, p.seed) for p in self.points])

    def test_a_record_without_its_grid_is_refused(self):
        with self.assertRaisesRegex(ValueError, "does not state"):
            self.mod.read_campaign("# Record x\n")

    def test_a_manifest_that_moved_since_the_record_is_refused(self):
        text = self.write_record(completed=len(self.points))
        sha = self.tb.manifest_sha256
        (self.mod.RECORDS_DIR / f"{RECORD_ID}.md").write_text(text.replace(sha, "0" * 64))
        self.write_logs({})
        with self.assertRaisesRegex(ValueError, "not the manifest the source record ran"):
            self.mod.derive_record(RECORD_ID)


    def test_a_deck_that_moved_since_the_record_is_refused(self):
        text = self.write_record(completed=len(self.points))
        sha = hashlib.sha256(self.tb.netlist.read_bytes()).hexdigest()
        self.assertIn(sha, text)
        (self.mod.RECORDS_DIR / f"{RECORD_ID}.md").write_text(text.replace(sha, "0" * 64))
        self.write_logs({})
        with self.assertRaisesRegex(ValueError, "not the deck the source record ran"):
            self.mod.derive_record(RECORD_ID)


class AccountingTests(DrawAccountingFixture):
    def derive(self, special):
        self.write_record(completed=len(self.points) - len(special))
        self.write_logs(special)
        return self.mod.derive_record(RECORD_ID)

    def test_every_attempted_draw_lands_in_exactly_one_class(self):
        label = self.bindings[0].label
        _, points = self.derive({
            (label, 0): log_text(without(*PAIR, *SECOND, *GUARD_PAIR, por_raw_hi_droop_mv=3630.0)),
            (label, 1): log_text(without(rise_chatter_guard_ms=15.0)),
            (label, 2): log_text(without(v_hys_rate_guard_delta_mv=-90.0)),
            (label, 3): None,
        })
        p = points[label]
        counts = {cause: len(draws) for cause, draws in p["by_cause"].items()}
        self.assertEqual(counts, {self.mod.MISSING: 1, self.mod.CHATTER: 1, self.mod.GUARD: 1, self.mod.SOLVER: 1})
        self.assertEqual((p["attempted"], p["valid"]), (N, N - 4))
        self.assertEqual(p["valid"] + sum(counts.values()), p["attempted"])
        for other in self.bindings[1:]:
            self.assertEqual(points[other.label]["valid"], N)

    def test_yield_counts_a_draw_without_a_pair_as_outside_the_window(self):
        label = self.bindings[0].label
        _, points = self.derive({
            (label, 0): log_text(without(*PAIR, *SECOND, *GUARD_PAIR)),
            (label, 1): log_text(without(vpor_rise_v=2.80, v_hys_mv=370.0)),
        })
        p = points[label]
        rise = p["rows"]["vpor_rise_v"]
        self.assertEqual((rise["n"], rise["in_window"], p["attempted"]), (N - 1, N - 2, N))
        self.assertEqual(p["rows"]["vpor_fall_v"]["in_window"], N - 1)
        self.assertEqual(p["all_rows_in_window"], N - 2)

    def test_a_valid_pair_outside_a_window_is_counted_on_its_side(self):
        label = self.bindings[0].label
        campaign, points = self.derive({
            (label, 0): log_text(without(*PAIR, *SECOND, *GUARD_PAIR)),
            (label, 1): log_text(without(vpor_rise_v=2.80, v_hys_mv=370.0)),
            (label, 2): log_text(without(vpor_rise_v=2.40, vpor_fall_v=2.21, v_hys_mv=190.0)),
            (label, 3): log_text(without(vpor_fall_v=2.96, v_hys_mv=-350.0)),
        })
        p = points[label]
        sides = {name: (s["below"], s["in_window"], s["above"]) for name, s in p["rows"].items()}
        self.assertEqual(sides, {
            "vpor_rise_v": (1, N - 3, 1), "vpor_fall_v": (1, N - 3, 1), "v_hys_mv": (1, N - 3, 1),
        })
        for below, inside, above in sides.values():
            self.assertEqual(below + inside + above, p["valid"])
        self.assertEqual([d.point.sample for d in p["assert_above_release"]], [3])
        text = self.mod.render(RECORD_ID, campaign, points, "2027-01-01T00:00:00+00:00", "tester")
        self.assertIn(f"| `{label}` | `vpor_fall_v` | {N - 1} | 1 | {N - 3} | 1 |", text)
        self.assertIn(f"- `{label}`: 1/{N - 1} (20.00 %): 3", text)
        self.assertIn(f"- `{self.bindings[1].label}`: 0/{N} (0.00 %)\n", text)

    def test_a_guard_threshold_outside_its_window_is_reported_and_not_called_a_held_check(self):
        label = self.bindings[0].label
        campaign, points = self.derive({
            (label, 1): log_text(without(
                vpor_fall_v=3.62, v_hys_mv=-1010.0, vpor_fall_guard_v=3.6235, v_hys_guard_mv=-1023.5,
                fall_chatter_guard_ms=37.94, v_hys_rate_guard_delta_mv=13.5)),
            (label, 2): log_text(without(por_raw_hi_droop_mv=3630.0)),
            (label, 3): log_text(without(rise_chatter_guard_ms=20.5, por_raw_hi_droop_mv=3630.0)),
        })
        p = points[label]
        self.assertEqual(p["valid"], N - 2)
        self.assertEqual({k: len(v) for k, v in p["guard_outside"].items()},
                         {"vpor_rise_guard_v": 0, "vpor_fall_guard_v": 1})
        self.assertEqual(p["rows_without_negative"]["v_hys_mv"]["n"], N - 3)
        self.assertEqual(sorted(d.point.sample for d in p["low_at_hold"]), [2, 3])
        text = self.mod.render(RECORD_ID, campaign, points, "2027-01-01T00:00:00+00:00", "tester")
        self.assertIn(f"| `{label}` | {N - 2} | 0 | 1 | 1 | 1 |", text)
        self.assertIn(f"| `{label}` | 2 | 1 | 1 | 3630 to 3630 |", text)
        self.assertIn(f"| `{label}` | 22.4433 to 35.8866 | 37.8866 to 51.3299 |", text)
        self.assertNotIn("very guard of the bench held", text)
        self.assertNotIn("every guard of `testbench/tb.json` held", text)

    def test_a_correction_is_a_new_record_naming_the_one_it_supersedes(self):
        self.write_record(completed=len(self.points))
        self.write_logs({})
        run = lambda *args: self.mod.main([RECORD_ID, "--author", "tester", *args])  # noqa: E731
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            for refused in (["--revision", "2"], ["--correction", "x"], ["--revision", "2", "--correction", "x"]):
                with self.assertRaises(SystemExit):  # no reason, no revision, nothing to supersede
                    run(*refused, "--write")
            self.assertEqual(run("--write"), 0)
            self.assertEqual(run("--revision", "2", "--correction", "the limit was wrong", "--write"), 0)
        first = (self.mod.RECORDS_DIR / f"{RECORD_ID}-draws.md").read_text()
        second = (self.mod.RECORDS_DIR / f"{RECORD_ID}-draws-v2.md").read_text()
        self.assertIn("- **Supersedes**: none\n", first)
        self.assertNotIn("**Correction**", first)
        self.assertIn(f"- **Record ID**: {RECORD_ID}-draws-v2\n", second)
        self.assertIn("- **Correction**: the limit was wrong\n", second)
        self.assertIn(f"- **Supersedes**: `{RECORD_ID}-draws`\n", second)

    def test_statistics_are_the_harness_summary_of_the_valid_pairs(self):
        label = self.bindings[0].label
        special = {(label, s): log_text(without(vpor_rise_v=2.60 + 0.01 * s)) for s in range(N - 1)}
        special[(label, N - 1)] = log_text(without(*PAIR, *SECOND, *GUARD_PAIR))
        _, points = self.derive(special)
        values = [2.60 + 0.01 * s for s in range(N - 1)]
        expected = montecarlo.summarize_values(values, 2.47, 2.73)
        rise = points[label]["rows"]["vpor_rise_v"]
        for key in ("n", "mean", "stdev", "sigma3_lo", "sigma3_hi", "parametric_3sigma_pass"):
            self.assertEqual(rise[key], expected[key])

    def test_the_release_threshold_is_fitted_against_vref_on_the_valid_pairs(self):
        label = self.bindings[0].label
        vref = [1.17 + 0.01 * s for s in range(N - 1)]
        rise = [2.0 * v + 0.2 + (0.001 if s % 2 else -0.001) for s, v in enumerate(vref)]
        special = {
            (label, s): log_text(without(vref_settle_early_v=vref[s], vref_settle_late_v=vref[s], vpor_rise_v=rise[s]))
            for s in range(N - 1)
        }
        special[(label, N - 1)] = log_text(without(*PAIR, *SECOND, *GUARD_PAIR, vref_settle_late_v=0.3))
        campaign, points = self.derive(special)
        fit = points[label]["vref_fit"]
        self.assertEqual(fit["n"], N - 1)
        self.assertAlmostEqual(fit["vref_mean"], sum(vref) / len(vref))
        self.assertAlmostEqual(fit["stdev"], points[label]["rows"]["vpor_rise_v"]["stdev"])
        self.assertAlmostEqual(fit["slope"], 2.0, delta=0.05)
        self.assertGreater(fit["r"], 0.99)
        self.assertLess(fit["residual_stdev"], 0.002)
        self.assertIsNone(points[self.bindings[1].label]["vref_fit"])
        text = self.mod.render(RECORD_ID, campaign, points, "2027-01-01T00:00:00+00:00", "tester")
        self.assertIn("### Release threshold against `VREF` on the valid pairs", text)
        self.assertIn(f"| `{self.bindings[1].label}` | {N} | no fit |", text)

    def test_a_valid_pair_beyond_three_sigma_is_listed_with_its_seed(self):
        many = 30
        self.points = montecarlo.build_mc_grid(self.bindings, many, SEED_BASE, enforce_min=False)
        label = self.bindings[1].label
        results = [PointResult(point=p, status="ok", measurements=dict(GOOD)) for p in self.points]
        record = published(mc_report.build_mc_record(
            tb=self.tb, pdk=self.pdk, binding_points=self.bindings, points=self.points, results=results,
            summary=montecarlo.summarize_mc(results, list(self.tb.measure), self.tb.checks),
            ngspice="ngspice-47", repo_root=SIM_DIR.parent, record_id=RECORD_ID,
            started_utc="2027-01-01T00:00:00+00:00", wall_seconds=1.0, n_per_point=many,
            seed_base=SEED_BASE, derived_measures=[],
        ), "por-top-vth-mc")
        (self.mod.RECORDS_DIR / f"{RECORD_ID}.md").write_text(
            mc_report.render_mc_record(record, "por-top-vth-mc"))
        special = {
            (label, s): log_text(without(vpor_fall_v=2.43 + 0.0001 * (s % 3), **SECOND_AT_2V97)) for s in range(many)
        }
        special[(label, 7)] = log_text(without(vpor_fall_v=2.50, **SECOND_AT_2V97))
        self.write_logs(special)
        campaign, points = self.mod.derive_record(RECORD_ID)
        excursions = points[label]["rows"]["vpor_fall_v"]["excursions"]
        self.assertEqual([(d.point.sample, d.point.seed, inside) for d, _, inside in excursions],
                         [(7, SEED_BASE + 100000 + 7, True)])
        text = self.mod.render(RECORD_ID, campaign, points, "2027-01-01T00:00:00+00:00", "tester")
        self.assertIn(f"| `{label}` | `vpor_fall_v` | 7 | {SEED_BASE + 100007} | 2.5 |", text)

    def test_the_rendered_record_states_counts_numerators_and_denominators(self):
        label = self.bindings[0].label
        campaign, points = self.derive({
            (label, 0): log_text(without(*PAIR, *SECOND, *GUARD_PAIR, por_raw_hi_droop_mv=3630.0)),
            (label, 4): log_text(without(*PAIR, *SECOND, *GUARD_PAIR, por_raw_hi_droop_mv=3630.0)),
            (label, 5): log_text(without(rise_chatter_guard_ms=15.0)),
        })
        text = self.mod.render(RECORD_ID, campaign, points, "2027-01-01T00:00:00+00:00", "tester")
        self.assertIn(f"| `{label}` | {N} | {N - 3} | 2 | 1 | 0 | 0 | {N} |", text)
        self.assertIn(f"- `{label}`, missing crossing (2): 0, 4", text)
        self.assertIn(f"{N - 3}/{N - 3} (100.00 %) | {N - 3}/{N} (50.00 %)", text)
        self.assertIn(f"Fewer than {self.mod.MIN_VALID} valid pairs at:", text)
        self.assertIn(f"{len(self.points) - 3} of {len(self.points)} attempted draws are valid pairs", text)
        self.assertIn(f"`manifests/artifacts/por-top-vth-mc-{RECORD_ID}.manifest.json` (each log read", text)


class StoredLogTests(DrawAccountingFixture):
    """The logs come from the manifest the source record cites, whatever
    files sit in the checkout."""

    NON_RELEASING = log_text(without(*PAIR, *SECOND, *GUARD_PAIR, por_raw_hi_droop_mv=3630.0))

    def setUp(self):
        super().setUp()
        self.write_record(completed=len(self.points) - 1)
        self.write_logs({(self.bindings[0].label, 1): self.NON_RELEASING})
        self.names = [f"{p.corner_id}.log" for p in self.points[:2]]
        self.shadow = self.mod.CORNERS_DIR / RECORD_ID
        self.shadow.mkdir(parents=True)

    def causes(self) -> list[str]:
        campaign = self.mod.read_campaign((self.mod.RECORDS_DIR / f"{RECORD_ID}.md").read_text())
        return [d.cause for d in self.mod.load_draws(RECORD_ID, campaign, self.tb)]

    def refuses(self, pattern: str) -> None:
        """Neither the reader nor ``--write`` accepts the evidence."""
        with self.assertRaisesRegex((ValueError, evidence_store.EvidenceStoreError), pattern):
            self.causes()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.mod.main([RECORD_ID, "--write", "--author", "tester"]), 2)
        self.assertEqual([p.name for p in self.mod.RECORDS_DIR.iterdir()], [f"{RECORD_ID}.md"])

    def test_a_local_corners_directory_does_not_replace_the_manifest(self):
        # The good log of sample 0 under the name of sample 1, which never releases.
        (self.shadow / self.names[1]).write_bytes((self.logs / self.names[0]).read_bytes())
        self.assertEqual(
            self.causes(), [self.mod.VALID, self.mod.MISSING] + [self.mod.VALID] * (len(self.points) - 2))

    def test_a_listed_log_without_a_verified_copy_stops_the_derivation(self):
        (self.logs / self.names[1]).unlink()
        self.refuses(f"{self.names[1]}: no verified local copy")
        (self.shadow / self.names[1]).write_bytes((self.logs / self.names[0]).read_bytes())
        self.refuses(f"{self.names[1]}: no verified local copy")

    def test_a_changed_local_copy_stops_the_derivation(self):
        path = self.logs / self.names[1]
        path.write_text(path.read_text() + "\n")
        self.refuses(f"{self.names[1]}: no verified local copy")

    def test_a_checkout_without_the_cited_manifest_is_refused(self):
        self.manifest.unlink()
        self.refuses("cannot be read")

    def test_a_record_citing_no_manifest_or_another_runs_is_refused(self):
        record = self.mod.RECORDS_DIR / f"{RECORD_ID}.md"
        text = record.read_text()
        cited = f"por-top-vth-mc-{RECORD_ID}.manifest.json"
        self.assertEqual(text.count(cited), 1)
        record.write_text(text.replace(cited, "por-top-vth-mc-other.manifest.json"))
        self.refuses("not its own manifest")
        record.write_text("".join(line for line in text.splitlines(True) if cited not in line))
        self.refuses("does not cite an artifact manifest")

    def test_a_listed_log_outside_the_recorded_grid_is_refused(self):
        logs = {path.name: path.read_bytes() for path in self.logs.iterdir()}
        logs["stray_ss_-40c_3.63v_s0000.log"] = b"x"
        self.manifest.write_text(stored_manifest("por-top-vth-mc", RECORD_ID, logs))
        self.refuses("stray_ss_-40c_3.63v_s0000.log is not a draw of the source record")


class SeedReplayControlTests(unittest.TestCase):
    """The committed replay logs carry the diagnosis ``design/por_top.md``
    quotes, without rerunning ngspice."""

    def setUp(self):
        control = SIM_DIR / "por-top-vth-mc" / "control"
        spec = importlib.util.spec_from_file_location("seed_replay_under_test", control / "run_seed_replay.py")
        self.control = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.control
        spec.loader.exec_module(self.control)
        self.mod = self.control.load_classifier()
        self.tb = testbench.load(SIM_DIR / "por-top-vth-mc")
        self.logs = control / "logs"

    def test_the_replayed_draws_are_the_reported_seeds(self):
        runs = self.control.replay_points(self.tb)
        self.assertEqual(sorted({(p.label.split(".")[0], p.sample, p.seed) for _, p, _ in runs}),
                         sorted(self.control.REPORTED))
        self.assertEqual(len(runs), 2 * len(self.control.REPORTED))

    def test_both_solves_of_each_draw_give_the_same_class_and_a_circuit_cause(self):
        from harness import runner

        by_draw: dict[tuple[str, int], dict] = {}
        for name, point, variant in self.control.replay_points(self.tb):
            text = (self.logs / f"{name}.log").read_text(errors="replace")
            by_draw.setdefault((point.label.split(".")[0], point.sample), {})[variant] = (
                self.mod.classify(point, text, self.tb.checks, self.mod.guard_segment(self.tb, point.vdd)),
                runner.parse_bare_measurements(text))
        expected = {("vth-rise-max", 1): self.mod.MISSING, ("vth-fall-max", 0): self.mod.CHATTER}
        self.assertEqual(set(by_draw), set(expected))
        for key, cause in expected.items():
            with self.subTest(draw=key):
                (c, c_probes), (t, t_probes) = by_draw[key]["campaign"], by_draw[key]["tight"]
                self.assertEqual((c.cause, t.cause), (cause, cause))
                verdict, _ = self.control.judge(cause, c_probes, t_probes, True, self.mod)
                self.assertEqual(verdict, "circuit")

    def committed_report_sections(self, logs: dict[str, str]) -> tuple[str, str]:
        """The per-draw sections of a report on ``logs`` and of the committed one."""
        report = self.control.results_md(
            self.tb, SimpleNamespace(variant="", version=""), "", "",
            self.control.replay_points(self.tb), logs, self.mod)
        committed = (self.control.CONTROL / "results.md").read_text()
        self.assertIn(f"`{self.tb.netlist_sha256}`", committed)
        return report[report.index("\n## "):], committed[committed.index("\n## "):]

    def test_the_committed_report_is_the_one_its_logs_give(self):
        logs = {name: (self.logs / f"{name}.log").read_text(errors="replace")
                for name, _, _ in self.control.replay_points(self.tb)}
        self.assertEqual(*self.committed_report_sections(logs))
        # One solve's log under the other's name does not pass for two solves.
        campaign, tight = list(logs)[:2]
        self.assertNotEqual(*self.committed_report_sections({**logs, tight: logs[campaign]}))

    def test_a_draw_whose_solves_disagree_is_left_unresolved(self):
        self.assertEqual(self.control.judge(self.mod.MISSING, {}, {}, False, self.mod)[0], "unresolved")
        self.assertEqual(self.control.judge(self.mod.MISSING, {}, {}, True, self.mod)[0], "unresolved")
        self.assertEqual(self.control.judge(self.mod.CHATTER, {}, {}, True, self.mod)[0], "unresolved")

    def test_the_tight_variant_changes_only_the_solver_settings(self):
        tight = self.control.variant_tb(self.tb, "tight")
        self.assertEqual(tight.analyses[1:], self.tb.analyses[1:])
        self.assertEqual(tight.analyses[0], self.tb.analyses[0] + " 0 2u")
        changed = [(a, b) for a, b in zip(self.tb.options, tight.options) if a != b]
        self.assertEqual(changed, [("reltol=1e-5", "reltol=1e-6")])
        self.assertEqual((tight.measure, tight.checks, tight.netlist),
                         (self.tb.measure, self.tb.checks, self.tb.netlist))
        self.assertIs(self.control.variant_tb(self.tb, "campaign"), self.tb)


if __name__ == "__main__":
    unittest.main()
