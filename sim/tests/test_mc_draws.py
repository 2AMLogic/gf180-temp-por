"""Draw accounting for the two #971 mismatch benches, on synthetic logs.

No ngspice and no PDK: every log here is hand-written ``m_<name> = <value>``
text, the shape ``sim/harness/runner.py`` parses. The tests hold three
things: the benches stay on the deck and windows they claim, every draw
lands in exactly one class, and the counts a derived record prints add up
to the draws attempted.
"""

from __future__ import annotations

import functools
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

import mc_draws  # noqa: E402
from harness import evidence_store, montecarlo, testbench  # noqa: E402
from testutil import FAKE_BROKER_ENV, fake_klt_get, stored_manifest  # noqa: E402


def _load(slug: str):
    path = SIM_DIR / slug / "analyze_draws.py"
    spec = importlib.util.spec_from_file_location(f"analyze_draws_{slug.replace('-', '_')}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


five_pad = _load("por-vth-mc")
bias = _load("bias-core-mc")


def _log(readings: dict[str, float], extra: str = "") -> str:
    return "\n".join(f"m_{k} = {v:.10e}" for k, v in readings.items()) + "\n" + extra


def _failed(slug: str, *names: str) -> str:
    """What ngspice prints for each named ``meas`` card that found nothing."""
    cards = {card.split()[2]: card for card in testbench.load(SIM_DIR / slug).analyses[1:]}
    return "".join(
        f"\n\nError: measure  {name}  when(WHEN) : out of interval\n {cards[name]} failed!\n" for name in names
    )


#: The ``meas`` cards behind the crossings of ``POR_RAW`` and ``BIAS_OK``.
RELEASE = ("vpor_rise", "ok_at_rise")
ASSERT = ("vpor_fall", "ok_at_fall")
SECOND = ("t_rise2_s", "t_fall2_s", "vpor_rise_guard", "vpor_fall_guard")
OK_RISE = ("t_ok_rise", "v_ok_rise", "t_ok_rise_last")
OK_FALL = ("t_ok_fall", "v_ok_fall", "t_ok_fall_last")


def _bench(slug: str) -> list[str]:
    """The deck's cards as a record of today's fragment and manifest ran them."""
    tb = testbench.load(SIM_DIR / slug)
    record = (
        f"- Manifest sha256: `{tb.manifest_sha256}`\n"
        f"- Testbench netlist sha256: `{tb.netlist_sha256}`\n"
    )
    return mc_draws.bench_as_run(record, tb)


def _points(slug: str, n: int = 1) -> list[montecarlo.McPoint]:
    tb = testbench.load(SIM_DIR / slug)
    return montecarlo.build_mc_grid(
        montecarlo.load_binding_points(tb), n, int(tb.mc["seed_base"]), enforce_min=False,
    )


#: A five-pad draw on which every guard holds and all three rows are in
#: window. The two second crossings are where the half-rate guard segment
#: puts them at 3.63 V: the release on its rising ramp (from 22.443 ms), the
#: assert on its falling ramp (from 37.887 ms).
GOOD_PAIR = {
    "vpor_rise_v": 2.60, "vpor_fall_v": 2.45, "v_hys_mv": 150.0,
    "rise_chatter_guard_ms": 27.4, "fall_chatter_guard_ms": 47.6,
    "vpor_rise_guard_v": 2.59, "vpor_fall_guard_v": 2.45, "v_hys_guard_mv": 140.0,
    "v_hys_rate_guard_delta_mv": 10.0,
    "vref_settle_early_v": 1.20, "vref_settle_late_v": 1.20, "vref_settle_drift_mv": 0.0,
    "por_raw_hi_droop_mv": 0.0,
    "ok_hold_early_droop_mv": 0.0, "ok_hold_droop_mv": 0.0, "dv_settle_late_mv": 2.7,
    "bias_ok_at_rise_ratio": 1.0, "bias_ok_at_fall_ratio": 1.0,
}


#: The same draw with no ``POR_RAW`` crossing at all: every reading that
#: depends on a crossing is absent and the output sits low in the hold.
NO_CROSSING = {
    **{k: v for k, v in GOOD_PAIR.items() if k.startswith(("vref_", "ok_hold_", "dv_"))},
    "por_raw_hi_droop_mv": 3630.0, "por_raw_up_2p73_v": 0.0, "por_raw_dn_2p22_v": 0.0,
}
NONE_FOUND = _failed("por-vth-mc", *RELEASE, *ASSERT, *SECOND)
#: Released and never asserted: the output is still high at 2.22 V falling.
NO_ASSERT = {
    **NO_CROSSING, "vpor_rise_v": 2.60, "bias_ok_at_rise_ratio": 1.0,
    "por_raw_hi_droop_mv": 0.0, "por_raw_up_2p73_v": 2.73, "por_raw_dn_2p22_v": 2.22,
}


def _without(readings: dict[str, float], *names: str) -> dict[str, float]:
    return {k: v for k, v in readings.items() if k not in names}


class BenchIdentityTests(unittest.TestCase):
    """The five-pad campaign is por-vth's deck, guards and windows, plus probes."""

    def test_five_pad_mismatch_runs_the_por_vth_deck(self):
        grid = testbench.load(SIM_DIR / "por-vth")
        mc = testbench.load(SIM_DIR / "por-vth-mc")
        self.assertEqual(mc.netlist.resolve(), grid.netlist.resolve())
        self.assertEqual(mc.params, grid.params)
        self.assertEqual(mc.options, grid.options)
        self.assertEqual(mc.analyses[: len(grid.analyses)], grid.analyses)
        for name, expr in grid.measure.items():
            self.assertEqual(mc.measure[name], expr)
        self.assertEqual(mc.checks, grid.checks)

    def test_added_readings_are_probes_without_limits(self):
        grid = testbench.load(SIM_DIR / "por-vth")
        mc = testbench.load(SIM_DIR / "por-vth-mc")
        added = set(mc.measure) - set(grid.measure)
        self.assertIn("dv_settle_late_mv", added)
        self.assertIn("bias_ok_at_fall_ratio", added)
        self.assertFalse(added & set(mc.checks))

    def test_both_benches_cover_the_five_binding_points(self):
        reference = montecarlo.load_binding_points(testbench.load(SIM_DIR / "por-threshold-mc"))
        for slug in ("por-vth-mc", "bias-core-mc"):
            with self.subTest(slug=slug):
                tb = testbench.load(SIM_DIR / slug)
                self.assertEqual(montecarlo.load_binding_points(tb), reference)
                self.assertGreaterEqual(tb.mc["n"], montecarlo.MIN_SAMPLES)

    def test_spec_windows_are_the_ratified_ones(self):
        checks = testbench.load(SIM_DIR / "por-vth-mc").checks
        self.assertEqual(mc_draws.limits("vpor_rise_v", checks), (2.47, 2.73))
        self.assertEqual(mc_draws.limits("vpor_fall_v", checks), (2.22, 2.63))
        self.assertEqual(mc_draws.limits("v_hys_mv", checks), (100.0, 250.0))

    def test_bias_stimulus_matches_the_por_vth_primary_segment(self):
        bias_tb = testbench.load(SIM_DIR / "bias-core-mc")
        grid = testbench.load(SIM_DIR / "por-vth")
        self.assertEqual(bias_tb.params["dvdd_dt_v_per_s"], grid.params["dvdd_dt_v_per_s"])
        stimulus = (SIM_DIR / "por-vth" / "testbench" / "stimulus.spice").read_text()
        self.assertIn(".param t_pre=1m", stimulus)
        self.assertIn(".param t_hold=6m", stimulus)
        self.assertEqual(bias_tb.params["t_pre_s"], 0.001)
        self.assertEqual(bias_tb.params["t_hold_s"], 0.006)
        # The two hold samples lie inside the hold at both supplies of the grid.
        for vdd in (2.97, 3.63):
            seg = bias.segments_ms(bias_tb.params, vdd)
            self.assertLess(seg["t_b"], 8.0)
            self.assertGreater(seg["t_c"], 10.9)


class FivePadClassTests(unittest.TestCase):
    def setUp(self):
        self.tb = testbench.load(SIM_DIR / "por-vth-mc")
        self.checks = self.tb.checks
        self.bench = _bench("por-vth-mc")
        points = {p.label: p for p in _points("por-vth-mc")}
        self.point = points["vth-rise-max"]       # 3.63 V
        self.low_rail = points["vth-rise-min"]    # 2.97 V
        self.start = five_pad.guard_ramp_start_ms(self.bench, self.point.vdd)

    def classify(self, readings, extra="", point=None):
        point = point or self.point
        start = five_pad.guard_ramp_start_ms(self.bench, point.vdd)
        return five_pad.classify(point, _log(readings, extra), self.tb, start)

    def test_valid_pair(self):
        self.assertEqual(self.classify(GOOD_PAIR).cause, five_pad.VALID)

    def test_guard_ramp_start_follows_the_supply(self):
        self.assertEqual((self.point.vdd, self.low_rail.vdd), (3.63, 2.97))
        self.assertAlmostEqual(self.start, 22.4433, places=3)
        self.assertAlmostEqual(five_pad.guard_ramp_start_ms(self.bench, 2.97), 17.0, places=6)
        # t_e is where the supply, back at the ramp's start value, begins the guard ramp.
        at = next(i for i, card in enumerate(self.bench) if card.startswith("vsup "))
        supply = self.bench[at] + " " + self.bench[at + 1].lstrip("+ ")
        self.assertIn("{t_d} 2.0 {t_e} 2.0 {t_f} {vdd_val}", supply)
        with self.assertRaises(ValueError):
            five_pad.guard_ramp_start_ms([".param t_a=1m"], 3.63)

    def test_second_crossing_on_the_primary_falling_ramp_is_chatter(self):
        # At 3.63 V the primary falling ramp runs from 13.722 ms to 20.443 ms,
        # so a second crossing on it is later than the bench's fixed 16 ms limit.
        readings = dict(GOOD_PAIR, rise_chatter_guard_ms=18.8, fall_chatter_guard_ms=18.9)
        for name in five_pad.CHATTER_GUARDS:
            self.assertFalse(mc_draws.outside(name, readings[name], self.checks))
        draw = self.classify(readings)
        self.assertEqual(draw.cause, five_pad.CHATTER)
        self.assertIn("guard ramp starts at 22.443 ms", draw.detail)
        one_edge = self.classify(dict(GOOD_PAIR, rise_chatter_guard_ms=18.8))
        self.assertEqual(one_edge.cause, five_pad.CHATTER)
        summary = five_pad.summarize_point([draw, self.classify(GOOD_PAIR)], self.checks, self.start)
        self.assertEqual(summary["chatter_past_fixed_check"], [draw])
        # At 2.97 V the guard ramp starts at 17 ms: the same times are on it.
        low = dict(GOOD_PAIR, rise_chatter_guard_ms=18.8, fall_chatter_guard_ms=29.0)
        self.assertEqual(self.classify(low, point=self.low_rail).cause, five_pad.VALID)
        self.assertEqual(
            self.classify(dict(low, rise_chatter_guard_ms=16.5), point=self.low_rail).cause,
            five_pad.CHATTER,
        )

    def test_no_log_and_aborted_solve_are_errors(self):
        self.assertEqual(
            five_pad.classify(self.point, None, self.tb, self.start).cause, five_pad.SOLVER,
        )
        aborted = self.classify(GOOD_PAIR, "doAnalyses: TRAN:  Timestep too small; time = 1e-3\n")
        self.assertEqual(aborted.cause, five_pad.SOLVER)
        incomplete = self.classify(_without(GOOD_PAIR, "vref_settle_late_v"))
        self.assertEqual(incomplete.cause, five_pad.SOLVER)

    def test_missing_crossing(self):
        no_fall = self.classify(NO_ASSERT, _failed("por-vth-mc", *ASSERT, *SECOND))
        self.assertEqual((no_fall.cause, no_fall.detail), (five_pad.MISSING, "no assert crossing"))
        no_rise = self.classify(NO_CROSSING, NONE_FOUND)
        self.assertEqual(
            (no_rise.cause, no_rise.detail), (five_pad.MISSING, "no release or assert crossing"),
        )

    def test_one_lost_crossing_reading_is_a_measurement_error(self):
        """A crossing that another reading shows was found is not missing."""
        names = [n for _, group in five_pad.CROSSINGS for n in group] + list(five_pad.DERIVED)
        for name in names:
            with self.subTest(lost=name):
                draw = self.classify(_without(GOOD_PAIR, name))
                self.assertEqual(draw.cause, five_pad.SOLVER)
                self.assertIn(name, draw.detail)

    def test_contradictory_crossing_readings_are_measurement_errors(self):
        assert_readings = ("vpor_fall_v", "bias_ok_at_fall_ratio")
        cases = {
            "hysteresis without the assert crossing": _without(GOOD_PAIR, *assert_readings),
            "second release without the assert crossing": _without(
                GOOD_PAIR, *assert_readings, *five_pad.DERIVED,
            ),
            "assert without release": {
                **NO_CROSSING, "vpor_fall_v": 2.45, "bias_ok_at_fall_ratio": 1.0,
            },
            "hysteresis alone": {**NO_CROSSING, "v_hys_mv": 150.0},
            "high in the hold without release": {**NO_CROSSING, "por_raw_hi_droop_mv": 0.0},
            "low after the hold without assert": {**NO_ASSERT, "por_raw_dn_2p22_v": 0.0},
            "high before the hold without release": {**NO_CROSSING, "por_raw_up_2p73_v": 2.73},
            "low in the hold without assert": {**NO_ASSERT, "por_raw_hi_droop_mv": 3630.0},
        }
        for label, readings in cases.items():
            with self.subTest(label):
                # The readings alone give it away, whatever ngspice reported.
                draw = self.classify(readings, NONE_FOUND)
                self.assertEqual(draw.cause, five_pad.SOLVER)

    def test_lost_group_of_crossing_readings_is_a_measurement_error(self):
        """No reading of a crossing is left, and ngspice did not report it missing."""
        native = "vpor_rise           =  2.60000e+00\nvpor_fall           =  2.45000e+00\n"
        measured = self.classify(NO_CROSSING, native)
        self.assertEqual(measured.cause, five_pad.SOLVER)
        self.assertIn("ngspice measured vpor_rise = 2.6", measured.detail)
        self.assertEqual(self.classify(NO_CROSSING).cause, five_pad.SOLVER)
        # The second pair alone: not a guard that was never measured.
        second = ("v_hys_guard_mv", "v_hys_rate_guard_delta_mv", *five_pad.CHATTER_GUARDS, *five_pad.MEASURED_ONLY)
        draw = self.classify(_without(GOOD_PAIR, *second), "t_rise2_s           =  2.74000e-02\n")
        self.assertEqual(draw.cause, five_pad.SOLVER)
        self.assertIn("t_rise2_s", draw.detail)

    def test_chatter_wins_over_the_other_guards(self):
        readings = dict(GOOD_PAIR, rise_chatter_guard_ms=5.0, v_hys_rate_guard_delta_mv=300.0)
        draw = self.classify(readings)
        self.assertEqual(draw.cause, five_pad.CHATTER)
        # It fails the bench's own fixed check too, so it is not one the start alone found.
        summary = five_pad.summarize_point([draw], self.checks, self.start)
        self.assertEqual(summary["chatter_past_fixed_check"], [])

    def test_guard_failures(self):
        rate = self.classify(dict(GOOD_PAIR, v_hys_rate_guard_delta_mv=90.0))
        self.assertEqual(rate.cause, five_pad.GUARD)
        droop = self.classify(dict(GOOD_PAIR, por_raw_hi_droop_mv=400.0))
        self.assertEqual(droop.cause, five_pad.GUARD)
        # One threshold pair and no guard pair: absent as a whole, not in part.
        unmeasured = self.classify(_without(
            GOOD_PAIR, *five_pad.CHATTER_GUARDS, *five_pad.MEASURED_ONLY,
            "v_hys_guard_mv", "v_hys_rate_guard_delta_mv",
        ), _failed("por-vth-mc", *SECOND))
        self.assertEqual(unmeasured.cause, five_pad.GUARD)

    def test_out_of_window_pair_stays_valid(self):
        # Assert above release: negative hysteresis, every guard held.
        negative = self.classify(dict(GOOD_PAIR, vpor_fall_v=2.95, v_hys_mv=-350.0))
        self.assertEqual(negative.cause, five_pad.VALID)
        # A guard-segment threshold outside its window is a result, not a disqualification.
        guard_out = self.classify(dict(GOOD_PAIR, vpor_rise_guard_v=2.80))
        self.assertEqual(guard_out.cause, five_pad.VALID)

    def test_flag_states_in_the_hold(self):
        def state(early, late):
            return five_pad.flag_in_hold(
                mc_draws.Draw(self.point, five_pad.VALID, measurements={
                    "ok_hold_early_droop_mv": early, "ok_hold_droop_mv": late,
                })
            )
        self.assertEqual(state(0.0, 0.0), "high")
        self.assertEqual(state(3630.0, 3630.0), "low")
        self.assertEqual(state(0.0, 3630.0), "dropped")
        self.assertEqual(state(3630.0, 0.0), "rose")
        self.assertEqual(five_pad.flag_in_hold(mc_draws.Draw(self.point, five_pad.SOLVER)), "not read")


class FivePadReconciliationTests(unittest.TestCase):
    def test_every_attempt_is_counted_once(self):
        tb = testbench.load(SIM_DIR / "por-vth-mc")
        checks = tb.checks
        points = [p for p in _points("por-vth-mc", 9) if p.label == "vth-rise-max"]
        start = five_pad.guard_ramp_start_ms(_bench("por-vth-mc"), points[0].vdd)
        logs = [
            _log(GOOD_PAIR),
            _log(dict(GOOD_PAIR, vpor_rise_v=2.75)),                       # valid, release above window
            _log(dict(GOOD_PAIR, vpor_fall_v=2.95, v_hys_mv=-350.0,
                      bias_ok_at_fall_ratio=0.3)),                         # valid, negative hysteresis
            _log(NO_CROSSING, NONE_FOUND),
            _log(dict(GOOD_PAIR, fall_chatter_guard_ms=9.0)),
            _log(dict(GOOD_PAIR, vref_settle_drift_mv=5.0)),
            None,
            _log(GOOD_PAIR),
            _log(_without(GOOD_PAIR, "v_hys_mv")),                       # both edges, missing measurement
        ]
        draws = [five_pad.classify(p, text, tb, start) for p, text in zip(points, logs)]
        summary = five_pad.summarize_point(draws, checks, start)
        counted = summary["valid"] + sum(len(v) for v in summary["by_cause"].values())
        self.assertEqual(counted, summary["attempted"])
        self.assertEqual(summary["attempted"], 9)
        self.assertEqual(summary["valid"], 4)
        self.assertEqual(
            {cause: len(v) for cause, v in summary["by_cause"].items()},
            {five_pad.MISSING: 1, five_pad.CHATTER: 1, five_pad.GUARD: 1, five_pad.SOLVER: 2},
        )
        self.assertIn("v_hys_mv", draws[-1].detail)
        self.assertEqual([row["n"] for row in summary["rows"].values()], [4, 4, 4])
        self.assertEqual(summary["rows"]["vpor_rise_v"]["in_window"], 3)
        self.assertEqual(summary["rows"]["vpor_rise_v"]["above"], 1)
        self.assertEqual(summary["rows"]["v_hys_mv"]["below"], 1)
        self.assertEqual(summary["all_rows_in_window"], 2)
        self.assertEqual([d.point.sample for d in summary["negative_hysteresis"]], [2])
        self.assertEqual([d.point.sample for d in summary["fall_by_flag"]], [2])
        # Each draw is traceable to its seed: base + binding_index*100000 + sample.
        self.assertEqual([d.point.seed - points[0].seed for d in draws], list(range(9)))

    def test_csv_has_one_line_per_attempt_and_no_invented_zeros(self):
        tb = testbench.load(SIM_DIR / "por-vth-mc")
        points = _points("por-vth-mc", 1)[:2]
        draws = [
            five_pad.classify(points[0], _log(GOOD_PAIR), tb, 22.443),
            five_pad.classify(points[1], None, tb, 17.0),
        ]
        lines = mc_draws.draws_csv(draws, ["vpor_rise_v", "vpor_fall_v"]).splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[1].endswith(",2.6,2.45"))
        self.assertTrue(lines[2].endswith(",,"))
        self.assertIn(str(points[1].seed), lines[2])


class StoredLogTests(unittest.TestCase):
    """A local replay or partial restore cannot replace a stored campaign."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.experiment = self.root / "sim" / "por-vth-mc"
        self.local = self.experiment / "corners" / "rid"
        self.local.mkdir(parents=True)
        self.manifest = evidence_store.manifest_relpath(self.experiment.name, "rid")
        (self.root / self.manifest).parent.mkdir(parents=True)
        self.record = (
            "  - `a`: corner `ss` (slow), -40 °C, 3.63 V -- sections: ss\n"
            "  - 3 samples per binding point x 1 binding points = 3 ngspice invocations, 2 completed.\n"
            "  - seed=<100 + binding_index*100000 + sample>\n"
        )
        self.campaign = mc_draws.read_campaign(
            self.record + f"  - Artifact manifest (stored by sha256): `{self.manifest}`\n"
        )
        self.first, self.second, self.absent = [f"{p.corner_id}.log" for p in self.campaign.points]
        self.logs = {
            self.second: _log(GOOD_PAIR),
            self.first: _log(dict(GOOD_PAIR, vpor_fall_v=2.44, v_hys_mv=160.0)),
        }
        (self.root / self.manifest).write_text(stored_manifest(self.experiment.name, "rid", self.logs))

    def test_partial_restore_uses_verified_bytes_in_grid_order(self):
        (self.local / self.first).write_text(_log(GOOD_PAIR))  # same size, wrong hash
        (self.local / self.absent).write_text(_log(GOOD_PAIR))  # absent from manifest
        run = fake_klt_get({f"por-vth-mc/rid/corners/{name}": text for name, text in self.logs.items()})
        verify = functools.partial(
            evidence_store.verified_log_bytes, klt=sys.executable, env=FAKE_BROKER_ENV, run=run,
        )
        with mock.patch.object(evidence_store, "verified_log_bytes", verify):
            loaded = mc_draws.load_logs(self.experiment, "rid", self.campaign)
        self.assertEqual([p.seed for p, _ in loaded], [100, 101, 102])
        self.assertEqual([text for _, text in loaded], [self.logs[self.first], self.logs[self.second], None])

    def test_verified_local_logs_need_no_broker(self):
        for name, text in self.logs.items():
            (self.local / name).write_text(text)
        with mock.patch.dict(os.environ, {evidence_store.BROKER_ENV: ""}):
            loaded = mc_draws.load_logs(self.experiment, "rid", self.campaign)
        self.assertEqual([text for _, text in loaded], [self.logs[self.first], self.logs[self.second], None])
        self.assertIn(f"`{self.manifest}`", self.campaign.raw_logs_link(self.experiment.name, "rid"))

    def test_unavailable_listed_log_is_fatal(self):
        (self.local / self.first).write_text(self.logs[self.first])
        with mock.patch.dict(os.environ, {evidence_store.BROKER_ENV: ""}):
            with self.assertRaisesRegex(evidence_store.EvidenceStoreError, "no verified local copy"):
                mc_draws.load_logs(self.experiment, "rid", self.campaign)

    def test_missing_manifest_cannot_fall_back_to_local_logs(self):
        (self.root / self.manifest).unlink()
        (self.local / self.first).write_text(_log(GOOD_PAIR))
        with self.assertRaisesRegex(evidence_store.EvidenceStoreError, "cannot be read"):
            mc_draws.load_logs(self.experiment, "rid", self.campaign)

    def test_manifest_must_belong_to_the_record(self):
        wrong = evidence_store.manifest_relpath(self.experiment.name, "other")
        campaign = mc_draws.read_campaign(self.record + f"  - Artifact manifest (stored by sha256): `{wrong}`\n")
        with self.assertRaisesRegex(ValueError, "expected artifact manifest"):
            mc_draws.load_logs(self.experiment, "rid", campaign)

    def test_unexpected_manifest_log_is_rejected(self):
        self.logs["other.log"] = _log(GOOD_PAIR)
        (self.root / self.manifest).write_text(stored_manifest(self.experiment.name, "rid", self.logs))
        with self.assertRaisesRegex(ValueError, "outside the recorded grid"):
            mc_draws.load_logs(self.experiment, "rid", self.campaign)

    def test_legacy_record_reads_committed_logs(self):
        (self.local / self.first).write_text(_log(GOOD_PAIR))
        campaign = mc_draws.read_campaign(self.record + "  - Raw per-sample logs: `sim/por-vth-mc/corners/rid/`\n")
        loaded = mc_draws.load_logs(self.experiment, "rid", campaign)
        self.assertEqual([text for _, text in loaded], [_log(GOOD_PAIR), None, None])
        self.assertEqual(campaign.raw_logs_link(self.experiment.name, "rid"), "`sim/por-vth-mc/corners/rid/`")


class RenderTests(unittest.TestCase):
    """The derived records render from the campaign and draws alone, except
    for the source record's provenance, which is stood in for here."""

    RECORD_ID = "20270102-000000-abcdef0"

    def render(self, module, *args):
        with mock.patch.object(module, "source_provenance", return_value="clean tree"):
            return module.render(self.RECORD_ID, *args)

    def test_five_pad_record_states_the_chatter_boundary_at_each_point(self):
        tb = testbench.load(SIM_DIR / "por-vth-mc")
        checks = tb.checks
        bench = _bench("por-vth-mc")
        grid = _points("por-vth-mc", 3)
        labels = list(dict.fromkeys(p.label for p in grid))
        draws = []
        for point in grid:
            high_rail = point.vdd > 3.0
            readings = dict(GOOD_PAIR) if high_rail else dict(
                GOOD_PAIR, rise_chatter_guard_ms=21.9, fall_chatter_guard_ms=31.5,
            )
            if point.sample == 1:
                # A second crossing on the primary falling ramp of that supply.
                readings.update(
                    rise_chatter_guard_ms=18.8 if high_rail else 13.3,
                    fall_chatter_guard_ms=18.9 if high_rail else 13.4,
                )
            text = None if point.sample == 2 else _log(readings)
            draws.append(five_pad.classify(point, text, tb, five_pad.guard_ramp_start_ms(bench, point.vdd)))
        points = {}
        for label in labels:
            mine = [d for d in draws if d.point.label == label]
            points[label] = five_pad.summarize_point(
                mine, checks, five_pad.guard_ramp_start_ms(bench, mine[0].point.vdd),
            )
        manifest = evidence_store.manifest_relpath("por-vth-mc", self.RECORD_ID).as_posix()
        campaign = mc_draws.Campaign(grid, labels, 3, 20270103, 10, manifest)
        text = self.render(five_pad, campaign, points, "2027-01-02T00:00:00Z", "tester", None, bench)
        self.assertIn(f"Raw per-sample logs: `{manifest}`", text)
        for label in labels:
            self.assertIn(f"| `{label}` | 3 | 1 | 0 | 1 | 0 | 1 | 3 |", text)
        self.assertIn("22.443 ms at `vth-rise-max`", text)
        self.assertIn("17.000 ms at `vth-rise-min`", text)
        self.assertIn("fixed 16 ms at every supply", text)
        # Only at 3.63 V is the second crossing later than the bench's fixed limit.
        self.assertIn(
            "`vth-rise-max` 1, `vth-rise-min` 0, `vth-fall-min` 1, `vth-fall-max` 0, `hysteresis-min` 0",
            text,
        )
        self.assertIn("Fewer than 500 valid pairs", text)

    def test_bias_record_renders(self):
        tb = testbench.load(SIM_DIR / "bias-core-mc")
        grid = _points("bias-core-mc", 2)
        labels = list(dict.fromkeys(p.label for p in grid))
        good = {
            "vref_hold_early_v": 1.2, "vref_hold_late_v": 1.2, "bias_ok_hold_early_v": 2.97,
            "bias_ok_hold_late_v": 2.97, "ok_hold_droop_mv": 0.0, "ok_hold_early_droop_mv": 0.0,
            "dv_settle_early_mv": 2.7, "dv_settle_late_mv": 2.7, "noko_hold_v": 0.0,
            "ibias_hold_na": 300.0, "v_ok_rise_v": 2.1, "t_ok_rise_ms": 1.4,
            "t_ok_rise_last_ms": 1.4, "v_ok_fall_v": 1.2, "t_ok_fall_ms": 23.9, "t_ok_fall_last_ms": 23.9,
        }
        draws = [
            bias.classify(point, None if point.sample else _log(good), tb) for point in grid
        ]
        points = {
            label: bias.summarize_point([d for d in draws if d.point.label == label]) for label in labels
        }
        campaign = mc_draws.Campaign(grid, labels, 2, 20270102, 5)
        text = self.render(
            bias, campaign, points, dict(tb.params), "2027-01-02T00:00:00Z", "tester", None,
            _bench("bias-core-mc"),
        )
        self.assertIn(f"# Record {self.RECORD_ID}-draws (derived)", text)
        self.assertIn(f"Raw per-sample logs: `sim/bias-core-mc/corners/{self.RECORD_ID}/`", text)
        for label in labels:
            self.assertIn(f"`{label}`", text)
        self.assertEqual({d.cause for d in draws}, {bias.HOLDS, bias.UNREADABLE})


class BiasClassTests(unittest.TestCase):
    def setUp(self):
        self.tb = testbench.load(SIM_DIR / "bias-core-mc")
        # vth-rise-min: 2.97 V, so hold 5 to 11 ms and falling ramp 11 to 15 ms.
        self.point = _points("bias-core-mc")[1]
        self.assertAlmostEqual(self.point.vdd, 2.97)
        self.base = {
            "vref_hold_early_v": 1.2, "vref_hold_late_v": 1.2,
            "bias_ok_hold_early_v": 2.97, "bias_ok_hold_late_v": 2.97,
            "ok_hold_droop_mv": 0.0, "ok_hold_early_droop_mv": 0.0,
            "dv_settle_early_mv": 3.6, "dv_settle_late_mv": 3.6,
            "v_ok_rise_v": 1.4, "t_ok_rise_ms": 0.7, "t_ok_rise_last_ms": 0.7,
        }

    def classify(self, extra="", **readings):
        # One downward crossing unless the case says otherwise.
        if "t_ok_fall_ms" in readings:
            readings.setdefault("t_ok_fall_last_ms", readings["t_ok_fall_ms"])
        return bias.classify(self.point, _log({**self.base, **readings}, extra), self.tb)

    def test_segments(self):
        seg = bias.segments_ms(self.tb.params, 2.97)
        self.assertAlmostEqual(seg["t_b"], 5.0, places=6)
        self.assertAlmostEqual(seg["t_c"], 11.0, places=6)
        self.assertAlmostEqual(seg["t_d"], 15.0, places=6)

    def test_holds_through_both(self):
        self.assertEqual(self.classify(t_ok_fall_ms=17.4, v_ok_fall_v=1.2).cause, bias.HOLDS)
        # A drop in the tail, with the rail already at the endpoint, is after both.
        self.assertEqual(self.classify(t_ok_fall_ms=15.5, v_ok_fall_v=2.0).cause, bias.HOLDS)

    def test_dropouts_by_segment(self):
        self.assertEqual(self.classify(t_ok_fall_ms=3.0, v_ok_fall_v=2.485).cause, bias.BEFORE_HOLD)
        in_hold = self.classify(
            t_ok_fall_ms=9.0, v_ok_fall_v=2.97, bias_ok_hold_late_v=0.0, ok_hold_droop_mv=2970.0,
        )
        self.assertEqual(in_hold.cause, bias.IN_HOLD)
        on_ramp = self.classify(t_ok_fall_ms=11.5, v_ok_fall_v=2.849)
        self.assertEqual(on_ramp.cause, bias.ON_RAMP)

    def test_a_flag_that_asserts_and_falls_in_the_cold_start_dropped_before_the_hold(self):
        """The downward search starts at t_a (1 ms). A flag up at 0.5 ms and
        low at both hold samples, with no later upward crossing, fell before
        the search began: a dropout before the hold, not an unreadable draw."""
        low = {
            "bias_ok_hold_early_v": 2.7e-9, "bias_ok_hold_late_v": 2.7e-9,
            "ok_hold_droop_mv": 2970.0, "ok_hold_early_droop_mv": 2970.0,
            "v_ok_rise_v": 1.0, "t_ok_rise_ms": 0.5, "t_ok_rise_last_ms": 0.5,
        }
        no_fall = _failed("bias-core-mc", *OK_FALL)
        draw = self.classify(no_fall, **low)
        self.assertEqual((draw.cause, draw.detail), (bias.BEFORE_HOLD, bias.COLD_START_FALL))
        summary = bias.summarize_point([draw, self.classify(t_ok_fall_ms=3.0, v_ok_fall_v=2.485)])
        self.assertEqual(len(summary["by_class"][bias.BEFORE_HOLD]), 2)
        self.assertEqual(summary["cold_start_fall"], [draw])
        # High at a hold sample, or up again after the cold start, with no
        # downward crossing: the readings contradict each other.
        self.assertEqual(self.classify(no_fall, **{**low, "bias_ok_hold_late_v": 2.97}).cause, bias.UNREADABLE)
        self.assertEqual(self.classify(no_fall, **{**low, "t_ok_rise_last_ms": 4.0}).cause, bias.UNREADABLE)

    def test_never_asserts(self):
        low = {
            "bias_ok_hold_early_v": 0.0, "bias_ok_hold_late_v": 0.0,
            "ok_hold_droop_mv": 2970.0, "ok_hold_early_droop_mv": 2970.0,
        }
        readings = {k: v for k, v in {**self.base, **low}.items() if "ok_rise" not in k}
        absent = _failed("bias-core-mc", *OK_RISE, *OK_FALL)
        draw = bias.classify(self.point, _log(readings, absent), self.tb)
        self.assertEqual(draw.cause, bias.NEVER)

    def test_lost_group_of_crossing_readings_is_unreadable(self):
        """A log cut short before the crossing readings: ngspice's own results,
        printed earlier, show the edges, or nothing says they are absent."""
        low = {
            "bias_ok_hold_early_v": 0.0, "bias_ok_hold_late_v": 0.0,
            "ok_hold_droop_mv": 2970.0, "ok_hold_early_droop_mv": 2970.0,
        }
        fall = "t_ok_fall           =  7.85234e-03\n"
        rise = "t_ok_rise           =  7.00000e-04\n"
        no_rise = _without({**self.base, **low}, *bias.RISE_READINGS)
        # Each would otherwise be a cold-start dropout or a flag that never asserts.
        for readings, native in (({**self.base, **low}, fall), (no_rise, rise + fall)):
            name = native.split()[0]
            with self.subTest(measured=name):
                draw = bias.classify(self.point, _log(readings, native), self.tb)
                self.assertEqual(draw.cause, bias.UNREADABLE)
                self.assertIn(f"ngspice measured {name}", draw.detail)
                silent = bias.classify(self.point, _log(readings), self.tb)
                self.assertEqual(silent.cause, bias.UNREADABLE)
                self.assertIn("no ngspice report", silent.detail)

    def test_one_lost_crossing_reading_is_unreadable(self):
        """Another reading of the same crossing shows that it was found, so
        the draw neither failed to assert nor fell in the cold start."""
        low_hold = {
            "bias_ok_hold_early_v": 0.0, "bias_ok_hold_late_v": 0.0,
            "ok_hold_droop_mv": 2970.0, "ok_hold_early_droop_mv": 2970.0,
        }
        in_hold = {
            **self.base, **low_hold,
            "t_ok_fall_ms": 7.852343, "v_ok_fall_v": 2.97, "t_ok_fall_last_ms": 7.852343,
        }
        self.assertEqual(
            bias.classify(self.point, _log(in_hold), self.tb).cause, bias.IN_HOLD,
        )
        for name in bias.RISE_READINGS + bias.FALL_READINGS:
            with self.subTest(lost=name):
                draw = bias.classify(self.point, _log(_without(in_hold, name)), self.tb)
                self.assertEqual(draw.cause, bias.UNREADABLE)
                self.assertIn(name, draw.detail)
        # A flag that starts low cannot fall without having risen.
        no_rise = bias.classify(
            self.point, _log(_without(in_hold, *bias.RISE_READINGS)), self.tb,
        )
        self.assertEqual(no_rise.cause, bias.UNREADABLE)

    def test_unreadable(self):
        self.assertEqual(bias.classify(self.point, None, self.tb).cause, bias.UNREADABLE)
        partial = bias.classify(self.point, _log({"vref_hold_late_v": 1.2}), self.tb)
        self.assertEqual(partial.cause, bias.UNREADABLE)
        # Asserted, and the rail collapses, yet no downward crossing was returned.
        no_fall = self.classify(_failed("bias-core-mc", *OK_FALL))
        self.assertEqual(no_fall.cause, bias.UNREADABLE)
        self.assertIn("although the rail collapses", no_fall.detail)

    def test_point_summary_adds_up_and_bins_ramp_dropouts(self):
        draws = [
            self.classify(t_ok_fall_ms=17.4, v_ok_fall_v=1.2),
            self.classify(t_ok_fall_ms=11.5, v_ok_fall_v=2.849),   # above the assert window
            self.classify(t_ok_fall_ms=13.0, v_ok_fall_v=2.485),   # inside it
            self.classify(t_ok_fall_ms=14.5, v_ok_fall_v=2.121),   # below it
            bias.classify(self.point, None, self.tb.params),
        ]
        summary = bias.summarize_point(draws)
        self.assertEqual(sum(len(v) for v in summary["by_class"].values()), summary["attempted"])
        self.assertEqual(len(summary["by_class"][bias.ON_RAMP]), 3)
        self.assertEqual(
            (len(summary["ramp_above"]), len(summary["ramp_inside"]), len(summary["ramp_below"])),
            (1, 1, 1),
        )
        self.assertEqual(summary["observed"]["dv_settle_late_mv"]["all"]["n"], 4)


class SharedHelperTests(unittest.TestCase):
    RECORD = "\n".join([
        "  - `a`: corner `ss` (all device families slow), -40 °C, 3.63 V -- sections: ss",
        "  - `b`: corner `ff` (all device families fast), 125 °C, 2.97 V -- sections: ff",
        "  - 3 samples per binding point x 2 binding points = 6 ngspice invocations, 4 completed.",
        "- **Statistical convention**: each sample reproducible via `.option seed=<100 + binding_index*100000 + sample>`",
        "- Manifest sha256: `" + "a" * 64 + "`",
    ])

    def test_campaign_is_read_from_the_record(self):
        campaign = mc_draws.read_campaign(self.RECORD)
        self.assertEqual(campaign.labels, ["a", "b"])
        self.assertEqual((campaign.n_per_point, campaign.seed_base, campaign.completed), (3, 100, 4))
        self.assertEqual([p.seed for p in campaign.points], [100, 101, 102, 100100, 100101, 100102])

    def test_inconsistent_record_is_refused(self):
        with self.assertRaises(ValueError):
            mc_draws.read_campaign(self.RECORD.replace("= 6 ngspice", "= 7 ngspice"))

    def test_changed_manifest_is_refused(self):
        tb = testbench.load(SIM_DIR / "por-vth-mc")
        with self.assertRaises(ValueError):
            mc_draws.require_recorded_manifest(self.RECORD, tb)
        mc_draws.require_recorded_manifest(self.RECORD.replace("a" * 64, tb.manifest_sha256), tb)

    def test_bench_as_run_is_the_fragment_the_record_hashed(self):
        for slug, card in (
            ("por-vth-mc", "xdut vdd 0 ptat ctat resetn temp_por_top"),
            ("bias-core-mc", "xdut vdd 0 nib vref bias_ok bias_core"),
        ):
            with self.subTest(slug=slug):
                tb = testbench.load(SIM_DIR / slug)
                record = (
                    f"- Manifest sha256: `{tb.manifest_sha256}`\n"
                    f"- Testbench netlist sha256: `{tb.netlist_sha256}`\n"
                )
                cards = mc_draws.bench_as_run(record, tb)
                self.assertIn(card, cards)
                self.assertIn(".param dvdd_dt_v_per_s=242.5", cards)
                self.assertIn(".options reltol=1e-5", cards)
                self.assertEqual(cards[-1], tb.analyses[0])
                # Nothing of the inlined DUT, and no comment, leaks into the cards.
                self.assertFalse([c for c in cards if c.startswith("*") or "pfet_03v3" in c])
                with self.assertRaises(ValueError):
                    mc_draws.bench_as_run(record.replace(tb.netlist_sha256, "b" * 64), tb)

    def test_deck_params_are_evaluated_in_the_order_written(self):
        cards = [".param A=2k", ".param b={-a/4}", ".param c='(vdd_val-2.0)/b'", "vsup vdd 0 dc {vdd_val}",
                 ".param vdd_val=9"]
        values = mc_draws.deck_params(cards, {"VDD_VAL": 3.0})
        self.assertEqual(values, {"vdd_val": 3.0, "a": 2000.0, "b": -500.0, "c": -0.002})
        self.assertAlmostEqual(mc_draws.deck_params([".param t=1.5MEG", ".param u=6m"], {})["u"], 0.006)
        for refused in (".param a=1 b=2", ".param a='b+1'", ".param a='sqrt(4)'", ".param a='1 +'"):
            with self.subTest(card=refused), self.assertRaises(ValueError):
                mc_draws.deck_params([refused], {})

    def test_sample_ranges_and_spread(self):
        self.assertEqual(mc_draws.sample_ranges([11, 9, 1, 10, 5]), "1, 5, 9-11")
        self.assertEqual(mc_draws.sample_ranges([]), "none")
        self.assertEqual(mc_draws.spread([]), {"n": 0})
        self.assertIsNone(mc_draws.spread([1.0])["stdev"])
        stats = mc_draws.window_stats([1.0, 2.0, 3.0, 9.0], 1.5, 3.5)
        self.assertEqual((stats["below"], stats["in_window"], stats["above"]), (1, 2, 1))


if __name__ == "__main__":
    unittest.main()
