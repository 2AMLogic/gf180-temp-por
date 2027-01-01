"""``sim/por_top_compare.py`` must not hide a point that got worse (#835).

No PDK, no ngspice: the records are small ones written here.

    python3 -m unittest discover -s sim/tests -t sim/tests -v
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

import por_top_compare as compare  # noqa: E402
import por_top_postlayout_compare as postlayout  # noqa: E402
from harness import corners, report, runner  # noqa: E402

BUILD = "f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7"
OTHER_BUILD = "0" * 40
A, B = "tt_27c_3.30v", "ss_-40c_2.97v"


def record(points: dict[str, str], build: str = BUILD, provenance: str = "schematic",
           omit: tuple[str, ...] = ()) -> str:
    grid = corners.build_grid(corners.resolve_corners(["full"]),
                              corners.DEFAULT_TEMPERATURES_C, corners.supply_points())
    points = {p.corner_id: points.get(p.corner_id, "90") for p in grid if p.corner_id not in omit}
    rows = "\n".join(f"  | `{corner}` | {value} | PASS |" for corner, value in points.items())
    return (f"- **Netlist provenance**: {provenance} (`x.spice`)\n"
            f"  | corner-id | v_mv | checks |\n  |---|---|---|\n{rows}\n\n"
            f"- PDK: gf180mcuD @ open_pdks `{build}` (/somewhere)\n")


class CompareTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sim = Path(tmp.name) / "sim"
        for patch in (mock.patch.object(compare, "SIM", self.sim),
                      mock.patch.object(compare, "PAIRS", {"new": "old"})):
            patch.start()
            self.addCleanup(patch.stop)
        (self.sim / "new" / "testbench").mkdir(parents=True)
        (self.sim / "new" / "testbench" / "tb.json").write_text(
            json.dumps({"checks": {"v_mv": {"max": 100}}}))

    def write(self, slug: str, text: str, name: str = "20260101-000000-aaaaaaa.md"):
        path = self.sim / slug / "records" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_main(self) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = compare.main()
        return code, out.getvalue()

    def test_point_that_gets_worse_is_named(self):
        self.write("old", record({A: "90", B: "90"}))
        self.write("new", record({A: "90", B: "101"}))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(f"| 81/81: 90 to 90 | 80/81: 90 to 101 | `{B}` (90 → 101) |", out)

    def test_unresolved_value_is_not_a_pass(self):
        self.write("old", record({A: "90", B: "90"}))
        self.write("new", record({A: "90", B: "n/a"}))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(f"| 80/81: 90 to 90 | `{B}` (90 → n/a) |", out)

    def test_existing_miss_is_not_counted_as_new(self):
        self.write("old", record({A: "90", B: "101"}))
        self.write("new", record({A: "90", B: "102"}))
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("| 80/81: 90 to 101 | 80/81: 90 to 102 | 0 |", out)

    def test_older_records_cannot_satisfy_a_new_check(self):
        for slug in ("old", "new"):
            self.write(slug, record({}).replace("v_mv", "old_interval_mv"))
        code, out = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("| not measured | not measured | n/a |", out)

    def test_forced_sensor_enable_is_not_a_five_pad_release_check(self):
        bench = "por-top-ibias-sharing"
        sibling = "por-output-chain-ibias-sharing"
        manifest = self.sim / bench / "testbench" / "tb.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"checks": {"resetn_released_v": {"min": 2.8},
                                                   "dwell_released_us": {"max": 30}}}))
        five_pad = record({}).replace("v_mv", "resetn_released_v")
        self.write(sibling, five_pad.replace("| 90 | PASS", "| 0 | PASS"))
        three_pad = record({}).replace("v_mv", "resetn_released_v | dwell_released_us")
        self.write(bench, three_pad.replace("| 90 | PASS", "| 3.3 | 12 | PASS"))
        with mock.patch.object(compare, "PAIRS", {bench: sibling}):
            code, out = self.run_main()
            self.assertEqual(code, 0)
            self.assertIn("81/81 measured: 0 to 0 | 81/81: 3.3 to 3.3 | n/a |", out)
            self.assertIn("≤ 30 | — | 81/81: 12 to 12 | n/a |", out)
            self.assertIn("sensor enabled", out)
            self.write(bench, three_pad.replace("| 90 | PASS", "| 3.3 | n/a | PASS"))
            self.assertEqual(self.run_main()[0], 2)
            self.write(bench, three_pad.replace("| 90 | PASS", "| 0.01 | 12 | PASS"))
            self.assertEqual(self.run_main()[0], 1)

    def legacy_record(self, slug: str, checks: dict, row_status: str) -> str:
        manifest = self.sim / slug / "testbench" / "tb.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"checks": {"v_mv": checks}}))
        digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
        return (record({A: "1"}).replace(f"`{A}` | 1 | PASS", f"`{A}` | 1 | {row_status}")
                + f"  - Testbench: `x.spice`, `sim/{slug}/testbench/tb.json`\n"
                + f"- Manifest sha256: `{digest}`\n")

    def test_rounded_legacy_rows_keep_each_original_check_decision(self):
        self.write("old", self.legacy_record("old", {"min": 1}, "FAIL — other max=2 (got 3)"))
        self.write("new", self.legacy_record("new", {"min": 1}, "FAIL — v_mv min=1 (got 1)"))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(f"81/81: 1 to 90 | 80/81: 1 to 90 | `{A}` (1.0 (pass) → 1.0 (fail))", out)

    def test_changed_limit_at_a_rounded_value_reports_uncertainty(self):
        self.write("old", self.legacy_record("old", {"min": 0.9}, "PASS"))
        self.write("new", self.legacy_record("new", {"min": 1}, "PASS"))
        code, out = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn(f"`{A}` (rounded temp_por_top value at limit, unresolved)", out)

    def test_partial_error_row_has_no_recorded_pass_at_a_rounded_limit(self):
        partial = self.legacy_record(
            "old", {"min": 1}, f"{report.VERIFIED_PARTIAL_STATUS} — missing crossing")
        self.write("old", partial.replace("v_mv | checks", "v_mv | time | checks")
                   .replace("| 90 | PASS", "| 90 | 1 | PASS").replace("| 1 | ERROR", "| 1 | n/a | ERROR"))
        self.write("new", self.legacy_record("new", {"min": 1}, "PASS"))
        code, out = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn(f"`{A}` (rounded temp_por_top value at limit, unresolved)", out)

    def test_new_point_values_round_trip_and_can_be_regraded(self):
        points = corners.build_grid(corners.resolve_corners(["full"]),
                                    corners.DEFAULT_TEMPERATURES_C, corners.supply_points())
        check = {"min": 1}
        (self.sim / "new" / "testbench" / "tb.json").write_text(
            json.dumps({"checks": {"v_mv": check}}))
        for slug, boundary in (("old", 1.0000001), ("new", 0.9999999)):
            results = [runner.PointResult(p, "ok", {"v_mv": boundary if p.corner_id == A else 2.0})
                       for p in points]
            # The original bounds both passed. Only a later, tighter limit
            # distinguishes these two readings.
            original = {"v_mv": {"min": 0.9}}
            summary = report.summarize(results, ["v_mv"])
            result = {"points": [p.as_dict() for p in results], "measure": {"v_mv": "v(out)"},
                      "checks": {"spec": original, "failures": report.evaluate_checks(original, results, summary)},
                      "summary": summary, "status": "pass"}
            self.write(slug, "- **Netlist provenance**: schematic\n"
                       + "\n".join(report._result_lines(result)) + f"\nopen_pdks `{BUILD}`\n")
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("81/81: 1 to 2 | 80/81: 1 to 2", out)
        self.assertIn(f"`{A}` (1.0000001 (pass) → 0.9999999 (fail))", out)

    def test_different_pdk_builds_are_refused(self):
        self.write("old", record({A: "90"}, build=OTHER_BUILD))
        self.write("new", record({A: "90"}))
        with self.assertRaisesRegex(SystemExit, "DR-032"):
            self.run_main()

    def test_unverified_runner_models_give_no_pass_or_fail(self):
        batch = "- ngspice: batch via klt sim; ngspice runs on the fleet\n"
        match = batch + "- PDK the fleet runner read: match (3 fleet job(s), backend batch)\n"
        unknown = batch + ("- PDK the fleet runner read: not_comparable "
                           "(3 fleet job(s), backend batch)\n")
        for old, new in ((match, unknown), (unknown, match), (match, batch)):
            self.write("old", record({}) + old)
            self.write("new", record({B: "101"}) + new)
            code, out = self.run_main()
            self.assertEqual(code, 2)
            self.assertIn("not compared: runner models unverified", out)
            self.assertNotIn("81/81:", out)
        self.write("old", record({}) + match)
        self.write("new", record({}) + match)
        self.assertEqual(self.run_main()[0], 0)

    def test_only_falling_edge_crossings_are_graded(self):
        name, time = "vdd_at_praw_b1_v", "t_praw_b1_us"
        (self.sim / "new" / "testbench" / "tb.json").write_text(
            json.dumps({"checks": {name: {"max": 2.73}}}))
        base = record({}).replace("v_mv", f"{time} | {name}").replace(
            "| 90 | PASS", "| 20 | 2.5 | PASS")
        self.write("old", base)
        self.write("new", base.replace(f"`{B}` | 20 | 2.5", f"`{B}` | 627 | 2.5")
                   .replace(f"`{A}` | 20 | 2.5", f"`{A}` | 37 | 2.7"))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("80/81: 2.5 to 2.7; 1 no crossing during fall, 0 unmeasured", out)
        self.assertIn(f"`{B}` (2.5 (pass) → 2.5 (fail))", out)
        # The same 2.7 V reading passes the rising ceiling, not the falling one.
        self.assertIn("| 2.63 |", out.replace("≤ ", ""))
        self.assertIn("79/81: 2.5 to 2.7; 1 no crossing", out)

    def test_different_points_are_refused(self):
        self.write("old", record({A: "90", B: "90"}))
        self.write("new", record({A: "90"}, omit=(B,)))
        with self.assertRaisesRegex(SystemExit, B):
            self.run_main()

    def test_matching_incomplete_grids_are_refused(self):
        for slug in ("old", "new"):
            self.write(slug, record({}, omit=(B,)))
        with self.assertRaisesRegex(SystemExit, B):
            self.run_main()

    def test_duplicate_corner_is_refused(self):
        self.write("old", record({}))
        self.write("new", record({}).replace(B, A))
        with self.assertRaisesRegex(SystemExit, f"duplicate corner {A}"):
            self.run_main()

    def test_failed_batch_submission_is_not_a_measured_corner(self):
        self.write("old", record({}))
        sample = record({}).replace(f"`{B}` | 90 | PASS", f"`{B}` | n/a | ERROR — "
                                    "klt sim refused or failed: batch_no_capacity")
        self.write("new", sample)
        with self.assertRaisesRegex(SystemExit, B):
            self.run_main()

    def test_unresolved_measurement_row_is_not_a_lost_submission(self):
        self.write("old", record({}))
        new = record({}).replace("v_mv | checks", "v_mv | rail | checks").replace(
            "| 90 | PASS", "| 90 | 2.97 | PASS")
        self.write("new", new.replace(f"`{B}` | 90 | 2.97 | PASS",
                                     f"`{B}` | n/a | 2.97 | {report.VERIFIED_PARTIAL_STATUS} — no crossing"))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(f"`{B}` (90 → n/a)", out)

    def test_error_rows_with_readings_need_the_completed_run_class(self):
        # A truncated run keeps a passing minimum; that must not be graded.
        self.write("old", record({}))
        for message in (
                "Error: measure  t_end  find(AT) : out of interval; tran simulation(s) aborted",
                "the analysis aborted on the fleet (ngspice: 'simulation(s) aborted')",
                "klt did not confirm engine completion (engine_exit_code=1) [measurement]: x",
                f"worker diagnostic: {report.VERIFIED_PARTIAL_STATUS}",
                "klt corner status 'error' [derived_input_unavailable]: x",
                "klt corner status 'error' [measurement, timestep]: x"):
            with self.subTest(message=message):
                self.write("new", record({}).replace(
                    f"`{B}` | 90 | PASS", f"`{B}` | 90 | ERROR — {message}"))
                with self.assertRaisesRegex(SystemExit, f"unverified error row.*{B}"):
                    self.run_main()

    def test_historical_failed_exit_with_the_missing_crossing_diagnostic_is_unverified(self):
        # At 2b7ab6c0 a failed engine exit produced the same text as exit 0.
        # Even the missing-card diagnostic says the step completed.
        status = ("ERROR — klt corner status 'error' [derived_input_unavailable, measurement]: "
                  "measurement: step 's1' completed, but its .meas card printed no value "
                  "(measurement(s) without a value: m_time)")
        base = record({}).replace("v_mv | checks", "v_mv | time | checks").replace(
            "90 | PASS", "90 | 1.0 | PASS")
        self.write("old", base)
        legacy = base.replace(f"`{B}` | 90 | 1.0 | PASS", f"`{B}` | 5 | n/a | {status}")
        self.write("new", legacy)
        code, out = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("80/81: 90 to 90", out)
        self.assertIn("unverified", out)
        self.assertIn(B, out)
        self.write("new", legacy.replace(f"`{A}` | 90", f"`{A}` | 101"))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(f"`{A}` (90 → 101)", out)

    def test_completed_run_readings_beside_a_missing_crossing_are_graded(self):
        self.write("old", record({}))
        for codes in ("derived_input_unavailable, measurement", "measurement"):
            with self.subTest(codes=codes):
                new = record({}).replace("v_mv | checks", "v_mv | time | checks").replace(
                    "| 90 | PASS", "| 90 | 1 | PASS")
                self.write("new", new.replace(
                    f"`{B}` | 90 | 1 | PASS",
                    f"`{B}` | 90 | n/a | {report.VERIFIED_PARTIAL_STATUS} — "
                    f"klt corner status 'error' [{codes}]: no value"))
                code, out = self.run_main()
                self.assertEqual(code, 0)
                self.assertIn("81/81: 90 to 90 | 81/81: 90 to 90", out)

    def test_verified_partial_status_requires_finite_and_missing_record_columns(self):
        self.write("old", record({}))
        for cells in ("90 | 1.0", "n/a | n/a", "90 | nan", "invalid | n/a"):
            with self.subTest(cells=cells):
                base = record({}).replace("v_mv | checks", "v_mv | time | checks").replace(
                    "| 90 | PASS", "| 90 | 1.0 | PASS")
                self.write("new", base.replace(
                    f"`{B}` | 90 | 1.0 | PASS", f"`{B}` | {cells} | {report.VERIFIED_PARTIAL_STATUS} — x"))
                with self.assertRaisesRegex(SystemExit, f"invalid verified partial measurements for {B}"):
                    self.run_main()

    def test_strict_current_ceiling(self):
        check = {"max": 3.0, "exclusive_max": True}
        self.assertFalse(compare.passes(3.0, check))
        self.assertTrue(compare.passes(2.999, check))
        self.assertEqual(compare.limit(check), "< 3")

    def test_unmeasured_corner_is_refused_even_with_a_new_fleet_error(self):
        self.write("old", record({}))
        self.write("new", record({}).replace(f"`{B}` | 90 | PASS",
                                             f"`{B}` | n/a | ERROR — runner lost"))
        with self.assertRaisesRegex(SystemExit, B):
            self.run_main()

    def test_recovery_comparison_selects_the_matched_rung_and_hold_clock(self):
        slug = "por-brownout-slew"
        self.write(slug, record({}) + "- **Claim**: rung 'e-slew-2.30mvus'\n", "a.md")
        self.write(slug, record({}) + "- **Claim**: rung 'b-slew-7.667mvus'\n", "c.md")
        self.assertEqual(compare.newest_schematic_record(slug).name, "a.md")
        paired = record({}).replace("x.spice", "sim/por-brownout-slew/testbench-hold/x.spice")
        self.write(slug, paired, "b.md")
        self.assertEqual(compare.newest_schematic_record(slug).name, "b.md")

    def test_newer_postlayout_record_is_not_the_baseline(self):
        self.write("old", record({A: "90"}))
        self.write("old", record({A: "50"}, provenance="extracted"), "20270101-000000-bbbbbbb.md")
        self.write("new", record({A: "90"}))
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("| 81/81: 90 to 90 | 81/81: 90 to 90 | 0 |", out)

    def test_postlayout_comparison_inherits_either_source_stamp(self):
        baseline, extracted = "20260101-000000-aaaaaaa", "20260102-000000-bbbbbbb"
        with mock.patch.object(postlayout, "SIM", self.sim), mock.patch.object(
                postlayout, "BASELINES", {"new": baseline}):
            for dirty in ("schematic", "extracted", None):
                for side, rid in (("schematic", baseline), ("extracted", extracted)):
                    provenance = side + (f" — {report.DIRTY_STAMP}" if side == dirty else "")
                    self.write("new", record({}, provenance=provenance), f"{rid}.md")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(postlayout.main(), 0)
                text = out.getvalue()
                if dirty:
                    self.assertIn("Provisional results and deltas", text)
                    self.assertIn("dirty working tree", text)
                    self.assertIn(f"- `new` {dirty} `", text)
                else:
                    self.assertNotIn("Provisional", text)


if __name__ == "__main__":
    unittest.main()
