#!/usr/bin/env python3
"""``sim/temp-accuracy-vt/build_trimmed_model_run.py`` -- the `model-run`
envelope producer for gain trim and supply sensitivity.

The envelope is graded by ``klt signoff`` like a ``klt sim`` report: every
``corners[]`` entry must carry its own ``pass``, and the one measurement must
be tagged with the row and bounded by the ratified limit. These tests pin the
corner-id translation, the per-point agreement with ``analyze_derived``'s
model over a synthetic envelope report, and the fail path.

    python3 -m unittest discover -s sim/tests -t sim/tests -v
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))
sys.path.insert(0, str(SIM_DIR / "temp-accuracy-vt"))

import analyze_derived  # noqa: E402
from harness import corners  # noqa: E402

_SPEC = importlib.util.spec_from_file_location(
    "build_trimmed_model_run", SIM_DIR / "temp-accuracy-vt" / "build_trimmed_model_run.py"
)
bm = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(bm)

RECORD_ID = "20990101-000000-abcdef12"


def klt_corner_id(process: str, temp: int, vdd: float) -> str:
    sections = "+".join(corners.CORNERS[process].sections)
    return f"{sections}/novdd/{temp}C/params:temp_c={temp},vdd_val={vdd:g}"


def synthetic_report(vptat_of) -> dict:
    """A passing envelope report whose per-corner ``vptat_v`` is ``vptat_of(process, temp, vdd)``."""
    pts = []
    for process in corners.CORNER_SETS["full"]:
        for temp in (-40, 25, 27, 125):
            for vdd in (2.97, 3.3, 3.63):
                cid = klt_corner_id(process, temp, vdd)
                pts.append({
                    "corner_id": cid,
                    "process": "+".join(corners.CORNERS[process].sections),
                    "temperature_c": temp,
                    "params": {"temp_c": temp, "vdd_val": vdd},
                    "status": "pass",
                    "measurements": [
                        {"name": "s1.raw_m_vptat_v", "status": "pass", "value": vptat_of(process, temp, vdd)},
                        {"name": "s1.raw_m_vctat_v", "value": 0.65},
                    ],
                })
    return {
        "status": "pass",
        "corner_count": len(pts),
        "corners": pts,
        "measurements": [{"name": "s1.raw_m_vptat_v", "status": "pass"}],
        "environment": {"remote": {"job_id": "klt-sim-000000000000"}},
    }


class BuildTests(unittest.TestCase):
    def build(self, report: dict, row: str = bm.TRIM_ROW):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        tmp = Path(directory.name)
        records = tmp / "records"
        (records / f"{RECORD_ID}-envelope").mkdir(parents=True)
        (records / f"{RECORD_ID}-envelope" / "report.json").write_text(json.dumps(report))
        with mock.patch.object(bm, "RECORDS_DIR", records), \
             mock.patch.object(bm, "REPO_ROOT", tmp):
            return bm.build(RECORD_ID, row), records / f"{RECORD_ID}-envelope" / "report.json"

    def test_equivalent_supply_spelling_identifies_the_same_point(self):
        report = synthetic_report(lambda p, t, v: 1.0)
        key = klt_corner_id("tt", 25, 3.30)
        corner = next(c for c in report["corners"] if c["corner_id"] == key)
        corner["corner_id"] = key + "0"
        self.assertIn("tt_25c_3.30v", bm.envelope_points(report))
        corner["corner_id"] = key + "1"
        with self.assertRaisesRegex(SystemExit, "unexpected corner"):
            bm.envelope_points(report)
        corner["corner_id"] = key.replace("temp_c=25", "temp_c=27")
        with self.assertRaisesRegex(SystemExit, "coordinates disagree"):
            bm.envelope_points(report)

    def test_the_envelope_agrees_with_analyze_derived_point_by_point(self):
        def vptat_of(process, temp, vdd):
            # A PTAT that is 0.4 % fast at 125 C and 0.1 % slow at -40 C, per corner.
            k = 4.308842e-3 * (1.0 + 0.01 * corners.CORNER_SETS["full"].index(process))
            return k * (temp + 273.15) * (1.0 + (0.004 if temp == 125 else -0.001 if temp == -40 else 0.0))

        report = synthetic_report(vptat_of)
        envelope, _ = self.build(report)
        points = bm.envelope_points(report)
        rows = {
            r["corner_id"]: r
            for r in analyze_derived.derive_trimmed(points, analyze_derived.parse_corner_ids(points))
        }
        self.assertEqual(envelope["kind"], "model-run")
        self.assertEqual(envelope["spec_row"], "temp-accuracy-trimmed")
        self.assertEqual(envelope["corner_count"], 108)
        self.assertEqual(len(envelope["corners"]), len(rows))
        for corner in envelope["corners"]:
            row = rows[corner["corner_id"]]
            self.assertEqual(corner["value"], row["trimmed_error_c"])
            self.assertEqual(corner["vptat_v"], row["vptat_v"])
            self.assertEqual(corner["status"], "pass" if row["status"] == "PASS" else "fail")

    def test_the_measurement_is_the_row_bounded_by_the_ratified_limit(self):
        envelope, _ = self.build(synthetic_report(lambda p, t, v: 4.308842e-3 * (t + 273.15)))
        (m,) = envelope["measurements"]
        self.assertEqual(m["spec_row"], "temp-accuracy-trimmed")
        self.assertEqual(m["limits"], {"min": -analyze_derived.TARGET_TRIMMED_C,
                                       "max": analyze_derived.TARGET_TRIMMED_C})
        self.assertEqual(m["status"], "pass")
        self.assertEqual(envelope["status"], "pass")
        self.assertTrue(all(c["status"] == "pass" for c in envelope["corners"]))
        worst_abs = max(abs(c["value"]) for c in envelope["corners"])
        self.assertAlmostEqual(m["worst_case"]["margin"], analyze_derived.TARGET_TRIMMED_C - worst_abs)
        self.assertLessEqual(m["min"]["value"], m["max"]["value"])

    def test_a_point_outside_the_bound_fails_the_run_and_the_measurement(self):
        def vptat_of(process, temp, vdd):
            v = 4.308842e-3 * (temp + 273.15)
            return v * 1.01 if (process == "ff" and temp == 125 and vdd == 3.63) else v

        envelope, _ = self.build(synthetic_report(vptat_of))
        self.assertEqual(envelope["status"], "fail")
        self.assertEqual(envelope["measurements"][0]["status"], "fail")
        failing = [c for c in envelope["corners"] if c["status"] != "pass"]
        self.assertEqual([c["corner_id"] for c in failing], ["ff_125c_3.63v"])

    def test_a_common_gain_error_is_not_calibrated_away(self):
        """The strap is fixed, so a gain shift on every reading must show (#910)."""
        committed = json.loads((bm.MODEL_DIR / f"{bm.TRIM_ROW}.model-run.json").read_bytes())
        report = json.loads((bm.REPO_ROOT / committed["source"]).read_bytes())
        baseline, _ = self.build(report)
        self.assertEqual(baseline["status"], "pass")
        (m,) = baseline["measurements"]
        self.assertAlmostEqual(m["min"]["value"], -0.3347, places=4)
        self.assertEqual(m["min"]["corner_id"], "ff_25c_2.97v")
        self.assertAlmostEqual(m["max"]["value"], 0.0990, places=4)
        self.assertEqual(m["max"]["corner_id"], "bjt_ss_125c_3.63v")

        for corner in report["corners"]:
            for reading in corner["measurements"]:
                if reading["name"] == "s1.raw_m_vptat_v":
                    reading["value"] *= 1.006
        shifted, _ = self.build(report)
        self.assertEqual(shifted["status"], "fail")
        (m,) = shifted["measurements"]
        self.assertAlmostEqual(m["max"]["value"], 2.4885, places=4)

    def test_a_missing_value_or_a_non_passing_source_is_refused(self):
        report = synthetic_report(lambda p, t, v: 1.0)
        report["corners"][0]["measurements"] = []
        with self.assertRaises(SystemExit):
            self.build(report)
        report = synthetic_report(lambda p, t, v: 1.0)
        report["status"] = "fail"
        with self.assertRaises(SystemExit):
            self.build(report)

    def test_missing_binding_point_or_25c_point_is_refused(self):
        for temp in (125, 25):
            with self.subTest(temp=temp):
                report = synthetic_report(lambda p, t, v: 1.0)
                key = klt_corner_id("res_ff", temp, 3.63)
                report["corners"] = [c for c in report["corners"] if c["corner_id"] != key]
                report["corner_count"] = len(report["corners"])
                with self.assertRaisesRegex(SystemExit, f"res_ff_{temp}c_3.63v"):
                    self.build(report)

    def test_replacing_a_corner_with_a_duplicate_is_refused_even_with_108_entries(self):
        report = synthetic_report(lambda p, t, v: 1.0)
        report["corners"][-1] = report["corners"][0]
        with self.assertRaisesRegex(SystemExit, "duplicate corner"):
            self.build(report)

    def test_off_grid_and_inconsistent_coordinates_are_refused(self):
        report = synthetic_report(lambda p, t, v: 1.0)
        corner = report["corners"][0]
        corner["params"]["vdd_val"] = 2.971  # used to round to the valid 2.97 V ID
        with self.assertRaisesRegex(SystemExit, "coordinates disagree"):
            self.build(report)
        corner["corner_id"] = klt_corner_id("tt", -40, 2.971)
        with self.assertRaisesRegex(SystemExit, "unexpected corner"):
            self.build(report)

    def test_the_raw_log_analyzer_refuses_incomplete_evidence(self):
        complete = {
            p.corner_id: {"vptat_v": analyze_derived.K0 * (p.temp_c + 273.15), "vctat_v": 0.65}
            for p in analyze_derived.GRID
        }
        no_25c = {c: m for c, m in complete.items() if "_25c_" not in c}
        no_point = {c: m for c, m in complete.items() if c != "ff_25c_2.97v"}
        no_reading = {**complete, "ff_25c_2.97v": {"vctat_v": 0.65}}
        for name, points, rc in (
            ("complete", complete, 0),
            ("no 25 C plane", no_25c, 2),
            ("no binding point", no_point, 2),
            ("no PTAT reading", no_reading, 2),
        ):
            with self.subTest(name), \
                    mock.patch.object(analyze_derived, "load_points", return_value=points), \
                    mock.patch.object(analyze_derived, "source_provenance", return_value="x."), \
                    mock.patch.object(analyze_derived, "raw_logs_for",
                                      return_value=mock.Mock(citation="logs", stored=False)), \
                    contextlib.redirect_stdout(io.StringIO()) as out, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(analyze_derived.main([RECORD_ID]), rc)
                if rc:
                    self.assertEqual(out.getvalue(), "")
                    self.assertIn("ff_25c_2.97v", err.getvalue())

    def test_local_logs_and_markdown_cannot_supply_model_provenance(self):
        # This real record has both the 108 legacy logs and the Markdown derivation.
        with self.assertRaisesRegex(SystemExit, "committed fleet report is required"):
            bm.build("20260801-121458-660d016")

    def test_opposite_rail_shifts_fail_the_full_window(self):
        def vptat_of(process, temp, vdd):
            shift = 0.0
            if process == "ss" and temp == 125:
                shift = {2.97: -0.20, 3.3: 0, 3.63: 0.20}[vdd]
            return analyze_derived.K0 * (temp + 273.15 + shift)

        envelope, _ = self.build(synthetic_report(vptat_of), bm.SUPPLY_ROW)
        self.assertEqual(envelope["corner_count"], 36)
        self.assertEqual(envelope["status"], "fail")
        (m,) = envelope["measurements"]
        self.assertEqual(m["status"], "fail")
        self.assertEqual(m["spec_row"], "temp-supply-sensitivity")
        self.assertEqual(m["limits"], {"max": 0.33})
        self.assertEqual(m["worst_case"]["corner_id"], "ss_125c")
        self.assertAlmostEqual(m["worst_case"]["value"], 0.40)
        self.assertAlmostEqual(m["worst_case"]["margin"], -0.07)
        failed = [c for c in envelope["corners"] if c["status"] == "fail"]
        self.assertEqual([c["corner_id"] for c in failed], ["ss_125c"])

    def test_committed_model_runs_reproduce_from_fleet_bytes(self):
        for row in (bm.TRIM_ROW, bm.SUPPLY_ROW):
            with self.subTest(row=row):
                path = bm.MODEL_DIR / f"{row}.model-run.json"
                committed = json.loads(path.read_bytes())
                record = Path(committed["source"]).parent.name.removesuffix("-envelope")
                result = bm.build(record, row)
                self.assertEqual((json.dumps(result, indent=2) + "\n").encode(), path.read_bytes())

    def test_both_models_record_all_fleet_jobs(self):
        report = synthetic_report(lambda p, t, v: analyze_derived.K0 * (t + 273.15))
        ids = ["klt-sim-first", "klt-sim-second"]
        report["environment"]["remote"] = {
            "job_ids": ids,
            "fleet": [{"job_id": job_id, "runner_compatibility": "match"} for job_id in ids],
        }
        for row, count in ((bm.TRIM_ROW, 108), (bm.SUPPLY_ROW, 36)):
            with self.subTest(row=row):
                envelope, source = self.build(report, row)
                self.assertEqual(envelope["status"], "pass")
                self.assertEqual(envelope["corner_count"], count)
                self.assertEqual(envelope["source_kind"], "klt sim envelope klt-sim-first, klt-sim-second")
                self.assertEqual(envelope["provenance"]["input"]["content_hash"],
                                 "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest())

        report["environment"]["remote"]["job_ids"] = ids[::-1]
        with self.assertRaisesRegex(SystemExit, "job_ids differ from its fleet members"):
            self.build(report)

    def test_the_envelope_cites_the_source_report_by_hash(self):
        envelope, report_path = self.build(synthetic_report(lambda p, t, v: 4.308842e-3 * (t + 273.15)))
        source = envelope["source"]
        self.assertEqual(envelope["provenance"]["input"]["path"], {"path": source, "scope": "repo"})
        self.assertEqual(envelope["provenance"]["input"]["content_hash"], "sha256:" + hashlib.sha256(report_path.read_bytes()).hexdigest())
        self.assertEqual(report_path.name, "report.json")
        self.assertIn("analyze_derived.py", envelope["method"])


if __name__ == "__main__":
    unittest.main()
