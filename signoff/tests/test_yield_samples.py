#!/usr/bin/env python3
"""Tests for signoff/yield_samples.py. No klt/PDK/broker needed.

    python3 -m unittest discover -s signoff/tests -t signoff/tests
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import statistics
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIGNOFF_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SIGNOFF_DIR.parent
sys.path.insert(0, str(SIGNOFF_DIR))

import yield_samples as ys  # noqa: E402


class SampleSetTest(unittest.TestCase):
    def test_temperature_counts_and_matches_record(self):
        doc = ys.build_sample_set("temp-accuracy-mc")
        self.assertEqual(len(doc["measurements"]), 8)  # 2 rows x 4 binding points
        record = (REPO_ROOT / "sim/temp-accuracy-mc/records/20260802-082345-989ce7a.md").read_text()
        for m in doc["measurements"]:
            self.assertEqual(len(m["samples"]), 500, m["name"])
            name, label = m["name"].split("@")
            row = re.search(
                rf"\| `{label}` \| `{name}` \| 500 \| (\S+) \| (\S+) \|.*\| ([\d.]+)% \|", record
            )
            self.assertIsNotNone(row, m["name"])
            self.assertAlmostEqual(statistics.fmean(m["samples"]), float(row[1]), delta=abs(float(row[1])) * 1e-5 + 1e-5)
            self.assertAlmostEqual(statistics.stdev(m["samples"]), float(row[2]), delta=float(row[2]) * 1e-5)
            lo, hi = m["limits"]["min"], m["limits"]["max"]
            inside = sum(lo <= v <= hi for v in m["samples"]) / 500 * 100
            self.assertAlmostEqual(inside, float(row[3]), places=2)

    def test_por_rows_and_limits(self):
        doc = ys.build_sample_set("por-threshold-mc")
        self.assertEqual(len(doc["measurements"]), 15)  # 3 rows x 5 binding points
        self.assertEqual({m["spec_row"] for m in doc["measurements"]}, {"por-vth-rise", "por-vth-fall", "por-hysteresis"})
        for m in doc["measurements"]:
            self.assertEqual(len(m["samples"]), 500)
            self.assertEqual(m["limits"]["target_yield"], ys.TARGET_YIELD)

    def test_committed_sample_sets_are_current(self):
        for experiment in ys.CAMPAIGNS:
            self.assertEqual(ys.out_path(experiment).read_text(), ys.render(ys.build_sample_set(experiment)))

    def test_nominal_half_is_unchanged_by_the_control(self):
        """The nominal samples, limits and provenance are what they were
        before the control was attached: strip `negative_control` from the
        committed documents and the committed nominal numbers come back."""
        for experiment in ys.CAMPAIGNS:
            doc = json.loads(ys.out_path(experiment).read_text())
            for m in doc["measurements"]:
                m.pop("negative_control")
            rebuilt = ys.build_sample_set(experiment)
            for a, b in zip(doc["measurements"], rebuilt["measurements"]):
                self.assertEqual({k: v for k, v in b.items() if k != "negative_control"}, a)
            self.assertEqual(doc["provenance"], rebuilt["provenance"])


class NegativeControlTest(unittest.TestCase):
    def test_every_measurement_carries_the_control(self):
        for experiment in ys.CAMPAIGNS:
            doc = ys.build_sample_set(experiment)
            control = {m["name"]: m for m in ys.load_control_set(experiment)["measurements"]}
            prov = ys.load_control_set(experiment)["provenance"]
            self.assertEqual(set(control), {m["name"] for m in doc["measurements"]})
            for m in doc["measurements"]:
                nc = m["negative_control"]
                self.assertEqual(nc["samples"], control[m["name"]]["samples"], m["name"])
                for key in ("errored", "failed_unmeasurable"):
                    self.assertEqual(nc[key], control[m["name"]][key], m["name"])
                self.assertEqual(len(nc["samples"]) + nc["errored"] + nc["failed_unmeasurable"], 500, m["name"])
                self.assertEqual(nc["description"], ys._negative_control(ys.load_control_set(experiment), control[m["name"]], experiment)["description"])
                for expected in (experiment, prov["record_id"], str(prov["seed"]), prov["experiment"]):
                    self.assertIn(expected, nc["description"])
                self.assertIn(prov["defects"]["rdef"], nc["description"])

    def test_control_is_an_independent_population(self):
        for experiment in ys.CAMPAIGNS:
            nominal = json.loads(ys.out_path(experiment).read_text())["provenance"]
            control = ys.load_control_set(experiment)["provenance"]
            span = len(nominal["corner_matrix"]) * ys.SEED_STRIDE + nominal["draws_per_population"]
            self.assertGreaterEqual(abs(control["seed"] - nominal["seed"]), span)
            self.assertEqual(control["corner_matrix"], nominal["corner_matrix"])
            self.assertEqual(control["draws_per_population"], nominal["draws_per_population"])

    def test_control_degrades_every_measurement(self):
        """A tool-free sanity check on the committed numbers (the `klt yield`
        reports carry the graded verdict): the control's empirical yield is
        below the nominal's for every measurement."""
        for experiment in ys.CAMPAIGNS:
            for m in ys.build_sample_set(experiment)["measurements"]:
                lo, hi = m["limits"]["min"], m["limits"]["max"]
                inside = lambda xs: sum(lo <= v <= hi for v in xs) / len(xs)
                self.assertLess(inside(m["negative_control"]["samples"]), inside(m["samples"]), m["name"])

    def test_control_document_is_checked_against_its_record(self):
        for experiment in ys.CAMPAIGNS:
            doc = ys.load_control_set(experiment)
            prov = doc["provenance"]
            self.assertTrue(prov["fleet_jobs"])
            self.assertRegex(prov["fleet_jobs"][0], r"^klt-sim-[0-9a-f]+$")
            self.assertEqual(hashlib.sha256((REPO_ROOT / prov["manifest"]).read_bytes()).hexdigest(), prov["manifest_sha256"])

    def test_a_drifted_control_document_is_refused(self):
        doc = ys.load_control_set("por-threshold-mc")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key in ("record", "manifest"):
                (root / doc["provenance"][key]).parent.mkdir(parents=True, exist_ok=True)
                (root / doc["provenance"][key]).write_bytes((REPO_ROOT / doc["provenance"][key]).read_bytes())
            out = root / ys.control_path("por-threshold-mc").relative_to(REPO_ROOT)
            out.parent.mkdir(parents=True)
            ys.load_control_set("por-threshold-mc", repo_root=root)  # the same bytes pass
            (root / doc["provenance"]["manifest"]).write_text("{}\n")
            out.write_text(ys.render(doc))
            with self.assertRaisesRegex(ValueError, "differs from the bytes"):
                ys.load_control_set("por-threshold-mc", repo_root=root)


def _log(values: dict[str, float]) -> str:
    return "".join(f"m_{name} = {value!r}\n" for name, value in values.items())


class ControlExtractionTest(unittest.TestCase):
    """`--control` reads a known-bad campaign's raw logs through the harness
    parser and counts, never drops, the draws that came back incomplete."""

    RECORD = "20990101-000000-cafe123"
    #: a die whose 25 C reading and binding-temperature reading give a
    #: POSITIVE trimmed curvature, so the half-LSB allowance adds.
    NOMINAL_VALUES = {"vptat25_v": 1.3, "vptattgt_v": 1.75, "vtktgt_k": 398.15,
                      "aoffstgt_uv": 10.0, "dvbetgt_mv": 60.0}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.control = "temp-accuracy-mc-defect"
        real_load = ys.testbench.load

        def small(directory):
            tb = real_load(directory)
            if Path(directory).name.endswith("-defect"):
                tb = dataclasses.replace(tb, mc={**tb.mc, "n": 8})
            return tb

        patches = [
            mock.patch.dict(ys.CONTROLS, {"temp-accuracy-mc": {"experiment": self.control, "record_id": self.RECORD}}),
            mock.patch.object(ys.testbench, "load", small),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.corners = self.root / "sim" / self.control / "corners" / self.RECORD
        self.corners.mkdir(parents=True)
        tb = real_load(ys.SIM_DIR / self.control)
        self.points = {bp.label: bp for bp in ys.montecarlo.load_binding_points(tb)}
        for bi, (label, bp) in enumerate(self.points.items()):
            for sample in range(8):
                if sample == 7:
                    continue  # never came back: errored
                values = dict(self.NOMINAL_VALUES, terr_untrim_c=5.0 + sample)
                if sample == 6:
                    values = {"vptattgt_v": 1.75}  # came back without the 25 C reading
                name = f"{label}_{bp.corner.name}_{bp.temp_c:g}c_{bp.vdd:.2f}v_s{sample:04d}"
                (self.corners / f"{name}.log").write_text(_log(values) + "tail\n")
        record = self.root / "sim" / self.control / "records" / f"{self.RECORD}.md"
        record.parent.mkdir(parents=True)
        record.write_text(f"# Record {self.RECORD}\n\n- `klt-sim-abc012`: ok\n- `klt-sim-def012`: ok\n- `klt-sim-abc012`: again\n")
        manifest = self.root / "manifests" / "artifacts" / f"{self.control}-{self.RECORD}.manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text("{}\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_counts_every_draw(self):
        doc = ys.build_control_set("temp-accuracy-mc", corners_dir=self.corners.parent, repo_root=self.root)
        by_name = {m["name"]: m for m in doc["measurements"]}
        self.assertEqual(len(by_name), 8)
        for m in doc["measurements"]:
            self.assertEqual((len(m["samples"]), m["errored"], m["failed_unmeasurable"]), (6, 1, 1), m["name"])
        trimmed = by_name["terr_trim_c@temp_hi_vdd_lo"]
        # derived per die from that die's own 25 C reading, exactly as the nominal is
        k25 = self.NOMINAL_VALUES["vptat25_v"] / ys.montecarlo.TRIM_REFERENCE_K
        t_k = self.NOMINAL_VALUES["vtktgt_k"]
        curvature = self.NOMINAL_VALUES["vptattgt_v"] / k25 - t_k
        self.assertGreater(curvature, 0)
        self.assertAlmostEqual(trimmed["samples"][0], curvature + ys.montecarlo.TRIM_LSB_FRAC / 2 * t_k)
        self.assertNotIn("vptat25_v", by_name)

    def test_provenance_names_record_manifest_and_fleet_jobs(self):
        prov = ys.build_control_set("temp-accuracy-mc", corners_dir=self.corners.parent, repo_root=self.root)["provenance"]
        self.assertEqual(prov["fleet_jobs"], ["klt-sim-abc012", "klt-sim-def012"])
        self.assertEqual(prov["record"], f"sim/{self.control}/records/{self.RECORD}.md")
        self.assertEqual(prov["manifest_sha256"], hashlib.sha256(b"{}\n").hexdigest())
        self.assertEqual(prov["draws_per_population"], 8)
        self.assertEqual(prov["defects"], {"rdef": "6.8Meg"})

    def test_a_log_beyond_n_is_refused(self):
        bp = next(iter(self.points.values()))
        (self.corners / f"{bp.label}_{bp.corner.name}_{bp.temp_c:g}c_{bp.vdd:.2f}v_s0008.log").write_text(_log(self.NOMINAL_VALUES))
        with self.assertRaisesRegex(ValueError, "sample index >= N"):
            ys.build_control_set("temp-accuracy-mc", corners_dir=self.corners.parent, repo_root=self.root)

    def test_a_control_sharing_the_nominal_seeds_is_refused(self):
        with mock.patch.dict(ys.CONTROLS["temp-accuracy-mc"], {"experiment": "temp-accuracy-mc"}):
            with self.assertRaisesRegex(ValueError, "seed range overlaps"):
                ys.build_control_set("temp-accuracy-mc", corners_dir=self.corners.parent, repo_root=self.root)


if __name__ == "__main__":
    unittest.main()
