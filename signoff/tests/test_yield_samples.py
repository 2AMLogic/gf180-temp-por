#!/usr/bin/env python3
"""Tests for signoff/yield_samples.py. No klt/PDK/broker needed.

    python3 -m unittest discover -s signoff/tests -t signoff/tests
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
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
from harness import klt_batch, mc_report  # noqa: E402

sys.path.insert(0, str(REPO_ROOT / "sim" / "tests"))
from testutil import fake_pdk, published, stored_manifest  # noqa: E402


class SampleSetTest(unittest.TestCase):
    def test_temperature_counts_and_matches_record(self):
        doc = ys.build_sample_set("temp-accuracy-mc")
        self.assertEqual(len(doc["measurements"]), 8)  # 2 rows x 4 binding points
        record = (REPO_ROOT / "sim/temp-accuracy-mc/records/20260802-082345-989ce7a.md").read_text()
        untrimmed = [m for m in doc["measurements"] if m["spec_row"] == "temp-accuracy-untrimmed"]
        self.assertEqual(len(untrimmed), 4)
        for m in untrimmed:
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

    def test_shipped_trim_yield_uses_the_ptat_pin_at_fixed_gain(self):
        experiment = "temp-accuracy-mc"
        doc = ys.build_sample_set(experiment)
        report = json.loads((ys.OUT_DIR / f"{experiment}.yield.json").read_text())
        tb = ys.testbench.load(ys.SIM_DIR / experiment)
        logs = ys.montecarlo.load_samples(tb, ys.CAMPAIGNS[experiment]["record_id"])
        samples = {m["name"]: m for m in doc["measurements"] if m["spec_row"] == "temp-accuracy-trimmed"}
        grades = {m["name"]: m for m in report["measurements"] if m["spec_row"] == "temp-accuracy-trimmed"}
        self.assertEqual(set(samples), {f"terr_code32_c@{label}" for label in logs})
        self.assertEqual(set(samples), set(grades))
        for label, draws in logs.items():
            name = f"terr_code32_c@{label}"
            with self.subTest(label=label):
                errors = [d.measurements["vptattgt_v"] / 4.308842e-3 - d.measurements["vtktgt_k"] for d in draws]
                self.assertEqual(len(samples[name]["samples"]), 500)
                self.assertEqual(grades[name]["n"], len(errors))
                for actual, expected in zip(samples[name]["samples"], errors):
                    self.assertAlmostEqual(actual, expected, places=6)
                limits = {"min": -1.5, "max": 1.5, "target_yield": ys.TARGET_YIELD}
                self.assertEqual(samples[name]["limits"], limits)
                self.assertEqual(grades[name]["limits"], limits)
                self.assertEqual(grades[name]["yield"]["empirical"]["estimate"],
                                 sum(abs(e) <= 1.5 for e in errors) / len(errors))
                self.assertEqual(grades[name]["status"], "fail")
                self.assertEqual(grades[name]["negative_control"]["verdict"], "detected")

    def test_por_rows_limits_and_recorded_campaign(self):
        """The POR set is verified offline against its DR-030 record (#416):
        the seed and the draw count are the record's own -- run_mc.py
        overrides of this testbench's N=500 / 20260802 defaults, so a builder
        that read tb.json would misstate them -- and every row accounts for
        each recorded draw."""
        doc = ys.load_sample_set("por-threshold-mc")
        self.assertEqual(len(doc["measurements"]), 15)  # 3 rows x 5 binding points
        self.assertEqual({m["spec_row"] for m in doc["measurements"]}, {"por-vth-rise", "por-vth-fall", "por-hysteresis"})
        prov = doc["provenance"]
        n = prov["draws_per_population"]
        # 1 365 zero-failure draws is what bounds a 99.73 % yield at 95 % confidence
        self.assertGreaterEqual(n, 1365)
        tb = ys.testbench.load(ys.SIM_DIR / "por-threshold-mc")
        self.assertNotEqual((n, prov["seed"]), (tb.mc["n"], tb.mc["seed_base"]))
        self.assertEqual(prov["record_id"], ys.CAMPAIGNS["por-threshold-mc"]["record_id"])
        for m in doc["measurements"]:
            self.assertEqual(m["limits"]["target_yield"], ys.TARGET_YIELD)
            self.assertEqual((len(m["samples"]), m["errored"], m["failed_unmeasurable"]), (n, 0, 0), m["name"])

    def test_committed_sample_sets_pass_the_offline_check(self):
        """`--check` is what CI runs: no broker, nothing fetched."""
        self.assertEqual(ys.main(["--check"]), 0)

    def test_check_rejects_stale_por_samples_and_provenance(self):
        """The committed POR set stands in for logs that live in the artifact
        store, so it is verified against the record: a stale sample set, a
        miscounted draw, or provenance that disagrees with the recorded
        count or seed fails the check (#416)."""
        doc = json.loads(ys.sample_path("por-threshold-mc").read_text())
        first = lambda d: d["measurements"][0]  # noqa: E731
        for name, mutate, error in [
            ("the superseded N=500 rows", lambda d: [m["samples"].__delitem__(slice(500, None)) for m in d["measurements"]],
             "sample statistics differ"),
            ("one sample moved", lambda d: first(d)["samples"].__setitem__(0, first(d)["samples"][0] + 0.1),
             "sample statistics differ"),
            ("one sample dropped", lambda d: first(d)["samples"].pop(), "sample statistics differ"),
            ("two draws' fall thresholds swapped", lambda d: d["measurements"][1]["samples"].__setitem__(
                slice(0, 2), d["measurements"][1]["samples"][1::-1]), "not one transient"),
            ("a draw reclassified as errored", lambda d: first(d).__setitem__("errored", 1), "draw counts differ"),
            ("the testbench's default seed", lambda d: d["provenance"].__setitem__("seed", 20260802), "seed differs"),
            ("the testbench's default N", lambda d: d["provenance"].__setitem__("draws_per_population", 500),
             "draws_per_population differs"),
            ("a provenance field removed", lambda d: d["provenance"].pop("manifest"), "manifest differs"),
            # equal by value, but `klt yield` rejects both
            ("a float draw count", lambda d: d["provenance"].__setitem__(
                "draws_per_population", float(d["provenance"]["draws_per_population"])), "not the document"),
            ("a corners array", lambda d: d.__setitem__("corners", []), "not the document"),
        ]:
            # inside the repository, so the check's repo-relative
            # "ok" line resolves; a copy anywhere else is not under the repo root
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=ys.SIM_DIR) as tmp:
                path = Path(tmp) / "por-threshold-mc.samples.json"
                with mock.patch.object(ys, "sample_path", return_value=path):
                    path.write_text(ys.render(doc))
                    self.assertEqual(ys.check_sample_set("por-threshold-mc"), 0)
                    drifted = copy.deepcopy(doc)
                    mutate(drifted)
                    path.write_text(ys.render(drifted))
                    with self.assertRaisesRegex(ValueError, error):
                        ys.check_sample_set("por-threshold-mc")

    def test_changed_line_endings_are_refused(self):
        """Only the bytes differ, so the parsed document still matches."""
        for attr, load, experiment in [
            ("sample_path", ys.load_sample_set, "por-threshold-mc"),
            ("control_path", ys.load_control_set, "por-threshold-mc"),
        ]:
            committed = getattr(ys, attr)(experiment).read_bytes()
            for ending in (b"\r\n", b"\r"):
                with self.subTest(attr=attr, ending=ending), tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "por-threshold-mc.samples.json"
                    path.write_bytes(committed.replace(b"\n", ending))
                    with mock.patch.object(ys, attr, return_value=path):
                        with self.assertRaisesRegex(ValueError, "not the document"):
                            load(experiment)

    def test_changed_line_endings_make_a_rederived_set_stale(self):
        committed = ys.sample_path("temp-accuracy-mc").read_bytes()
        with tempfile.TemporaryDirectory(dir=ys.SIM_DIR) as tmp:
            path = Path(tmp) / "temp-accuracy-mc.samples.json"
            path.write_bytes(committed.replace(b"\n", b"\r\n"))
            with mock.patch.object(ys, "sample_path", return_value=path):
                self.assertEqual(ys.check_sample_set("temp-accuracy-mc"), 1)

    def test_a_cited_manifest_is_required_even_beside_local_logs(self):
        """A partial restore -- the record without its manifest, other logs
        under its corner directory -- is refused by both modes, never re-read
        as a record with committed logs."""
        experiment = "por-threshold-mc"
        record_id = ys.CAMPAIGNS[experiment]["record_id"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bench = root / "sim" / experiment
            shutil.copytree(ys.SIM_DIR / experiment / "testbench", bench / "testbench")
            (bench / "records").mkdir()
            shutil.copyfile(ys.SIM_DIR / experiment / "records" / f"{record_id}.md", bench / "records" / f"{record_id}.md")
            shutil.copytree(ys.SIM_DIR / experiment / "corners" / "20260802-083749-3b9b414",
                            bench / "corners" / record_id)
            committed = ys.sample_path(experiment)
            with mock.patch.object(ys, "REPO_ROOT", root), mock.patch.object(ys, "sample_path", return_value=committed):
                for call in (ys.build_sample_set, ys.check_sample_set):
                    with self.subTest(call=call.__name__), self.assertRaisesRegex(
                        (OSError, ys.evidence_store.EvidenceStoreError), "manifest"
                    ):
                        call(experiment)

    def test_nominal_half_is_unchanged_by_the_control(self):
        """Strip `negative_control` from the committed documents and the
        committed nominal samples, limits, draw counts and provenance are
        what each record states -- offline, for a committed and a stored
        record alike."""
        for experiment in ys.CAMPAIGNS:
            doc = json.loads(ys.sample_path(experiment).read_text())
            for m in doc["measurements"]:
                m.pop("negative_control")
            run = ys._read_campaign(experiment, ys.CAMPAIGNS[experiment]["record_id"], ys.REPO_ROOT)
            control_set = ys.load_control_set(experiment)
            values = {m["name"]: m["samples"] for m in doc["measurements"]}
            rebuilt = [{k: v for k, v in m.items() if k != "negative_control"}
                       for m in ys._nominal_measurements(run, values, control_set, experiment)]
            self.assertEqual(rebuilt, doc["measurements"], experiment)
            self.assertEqual(doc["provenance"], run.provenance, experiment)


class YieldReportTest(unittest.TestCase):
    """The committed `klt yield` report is the machine-checkable evidence
    `klt signoff` grades item 6 on. With N >= 1 365 draws per binding point
    every POR measurement clears the sample-size verdict the N=500 campaign
    could not (#416); nothing else about the report was relaxed."""

    def test_por_sample_size_is_sufficient_on_every_measurement(self):
        report = json.loads((REPO_ROOT / "signoff/evidence/yield/por-threshold-mc.yield.json").read_text())
        self.assertEqual((report["confidence"], report["target_ci_halfwidth"]), (0.95, 0.05))
        self.assertEqual(report["measurement_count"], 15)
        samples = json.loads(ys.sample_path("por-threshold-mc").read_text())
        for m, s in zip(report["measurements"], samples["measurements"]):
            self.assertEqual(m["name"], s["name"])
            self.assertEqual(m["spec_row"], s["spec_row"])
            self.assertEqual(m["limits"], s["limits"])
            self.assertEqual(m["n"], len(s["samples"]), m["name"])
            self.assertEqual(m["sample_size"]["verdict"], "sufficient", m["name"])
            self.assertEqual(m["negative_control"]["verdict"], "detected", m["name"])

    def test_por_report_carries_the_recorded_provenance(self):
        report = json.loads((REPO_ROOT / "signoff/evidence/yield/por-threshold-mc.yield.json").read_text())
        samples = json.loads(ys.sample_path("por-threshold-mc").read_text())
        self.assertEqual(report["source"]["provenance"], samples["provenance"])


class NegativeControlTest(unittest.TestCase):
    def test_every_measurement_carries_the_control(self):
        for experiment in ys.CAMPAIGNS:
            doc = json.loads(ys.sample_path(experiment).read_text())
            control_doc = ys.load_control_set(experiment)
            control = {m["name"]: m for m in control_doc["measurements"]}
            prov = control_doc["provenance"]
            self.assertEqual(set(control), {m["name"] for m in doc["measurements"]})
            for m in doc["measurements"]:
                nc = m["negative_control"]
                self.assertEqual(nc["samples"], control[m["name"]]["samples"], m["name"])
                for key in ("errored", "failed_unmeasurable"):
                    self.assertEqual(nc[key], control[m["name"]][key], m["name"])
                self.assertEqual(
                    len(nc["samples"]) + nc["errored"] + nc["failed_unmeasurable"], prov["draws_per_population"], m["name"]
                )
                # the two PDK builds the comparison straddles, each read from its own record
                nominal_record = (REPO_ROOT / "sim" / experiment / "records" / f"{ys.CAMPAIGNS[experiment]['record_id']}.md").read_text()
                control_record = (REPO_ROOT / prov["record"]).read_text()
                unidentified = "runner_hash_unavailable" in nominal_record
                nominal_said = "submitting host reported" if unidentified else "record used"
                nominal_pdk = ys._record_field(nominal_record, ys._PDK_RE, "nominal open_pdks revision")[:8]
                control_pdk = ys._record_field(control_record, ys._PDK_RE, "control open_pdks revision")[:8]
                for expected in (experiment, prov["record_id"], str(prov["seed"]), prov["experiment"],
                                 f"The nominal {nominal_said} open_pdks {nominal_pdk}",
                                 f"The control submitting host reported open_pdks {control_pdk}",
                                 "fleet runner's model-library hash was unavailable"):
                    self.assertIn(expected, nc["description"], m["name"])
                self.assertIn(prov["defects"]["rdef"], nc["description"])

    def test_control_is_an_independent_population(self):
        """The control's seeds never touch the nominal's. Its draw count is
        its own record's (the POR control keeps the 500 it was committed with
        in #417; `klt yield` grades it as a population with its own
        denominator), so only the seed ranges are compared across the two."""
        for experiment in ys.CAMPAIGNS:
            nominal = json.loads(ys.sample_path(experiment).read_text())["provenance"]
            control = ys.load_control_set(experiment)["provenance"]
            span = len(nominal["corner_matrix"]) * 100_000 + nominal["draws_per_population"]
            self.assertGreaterEqual(abs(control["seed"] - nominal["seed"]), span)
            self.assertEqual(control["corner_matrix"], nominal["corner_matrix"])

    def test_control_degrades_every_measurement(self):
        """A tool-free sanity check on the committed numbers (the `klt yield`
        reports carry the graded verdict): the control's empirical yield is
        below the nominal's for every measurement."""
        for experiment in ys.CAMPAIGNS:
            for m in json.loads(ys.sample_path(experiment).read_text())["measurements"]:
                lo, hi = m["limits"]["min"], m["limits"]["max"]
                inside = lambda xs: sum(lo <= v <= hi for v in xs) / len(xs)  # noqa: E731
                self.assertLess(inside(m["negative_control"]["samples"]), inside(m["samples"]), m["name"])

    def test_control_document_is_checked_against_its_record(self):
        for experiment in ys.CAMPAIGNS:
            doc = ys.load_control_set(experiment)
            prov = doc["provenance"]
            self.assertTrue(prov["fleet_jobs"])
            self.assertRegex(prov["fleet_jobs"][0], r"^klt-sim-[0-9a-f]+$")
            self.assertEqual(hashlib.sha256((REPO_ROOT / prov["manifest"]).read_bytes()).hexdigest(), prov["manifest_sha256"])

    def test_control_record_is_opened_once_and_each_grid_built_once(self):
        """Extraction and the offline check share one control reader. The
        text it hashes is the text every later check reads, and the grid
        that places the manifest's logs supplies the seeds compared with the
        nominal's own grid, which is still built from the nominal record."""
        real_open = Path.open
        for experiment in ys.CAMPAIGNS:
            opened = []

            def counting_open(path, *args, **kwargs):
                opened.append(path.name)
                return real_open(path, *args, **kwargs)

            with self.subTest(experiment=experiment):
                with mock.patch.object(Path, "open", counting_open), mock.patch.object(
                    ys.montecarlo, "build_mc_grid", wraps=ys.montecarlo.build_mc_grid
                ) as build:
                    control = ys.load_control_set(experiment)["provenance"]
                nominal = json.loads(ys.sample_path(experiment).read_text())["provenance"]
                self.assertEqual(opened.count(f"{control['record_id']}.md"), 1)
                self.assertCountEqual(
                    [call.args[1:] for call in build.call_args_list],
                    [(p["draws_per_population"], p["seed"]) for p in (control, nominal)],
                )

    def test_a_drifted_control_document_is_refused(self):
        doc = ys.load_control_set("por-threshold-mc")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sim").symlink_to(REPO_ROOT / "sim", target_is_directory=True)
            manifest = root / doc["provenance"]["manifest"]
            manifest.parent.mkdir(parents=True)
            shutil.copyfile(REPO_ROOT / doc["provenance"]["manifest"], manifest)
            out = ys.control_path("por-threshold-mc", root)
            out.parent.mkdir(parents=True)
            out.write_text(ys.render(doc))
            ys.load_control_set("por-threshold-mc", repo_root=root)
            with manifest.open("a") as f:
                f.write("\n")
            with self.assertRaisesRegex(ValueError, "manifest_sha256 differs"):
                ys.load_control_set("por-threshold-mc", repo_root=root)

    def test_swapped_low_rail_arrays_fail_offline_check(self):
        experiment = "temp-accuracy-mc"
        doc = json.loads(ys.control_path(experiment).read_text())
        rows = {m["name"]: m for m in doc["measurements"]}
        cold = rows["terr_untrim_c@temp_lo_vdd_lo"]
        hot = rows["terr_untrim_c@temp_hi_vdd_lo"]
        cold["samples"], hot["samples"] = hot["samples"], cold["samples"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "swapped.samples.json"
            path.write_text(ys.render(doc))
            with mock.patch.object(ys, "control_path", return_value=path):
                with self.assertRaisesRegex(ValueError, "terr_untrim_c@temp_lo_vdd_lo: sample statistics"):
                    ys.build_sample_set(experiment)

    def test_recorded_row_check_verifies_the_live_summary_at_its_printed_precision(self):
        """The verifier re-derives a row with the harness's own arithmetic on
        the inclusive sample-set limits, so what mc_report renders from the
        live summary verifies -- a sample sitting on the ceiling included --
        while a tighter limit (another yield) or another spread (another σ,
        with the same n, mean and yield) does not."""
        values = [1.0, 2.0, 3.0]
        record = {
            "summary": {"a": {"v": ys.montecarlo.summarize_values(values, 1.0, 3.0)}},
            "checks": {"failures": []},
            "status": "pass",
        }
        cells = ys._result_rows("\n".join(mc_report._result_lines(record)))["v@a"]
        limits = {"min": 1.0, "max": 3.0, "target_yield": ys.TARGET_YIELD}
        ys._check_recorded_samples("v@a", values, limits, cells)
        for tighter in ({"min": 1.5}, {"max": 2.5}):
            with self.subTest(tighter=tighter), self.assertRaisesRegex(ValueError, "v@a: sample statistics"):
                ys._check_recorded_samples("v@a", values, {**limits, **tighter}, cells)
        with self.assertRaisesRegex(ValueError, "v@a: sample statistics"):
            ys._check_recorded_samples("v@a", [1.5, 2.0, 2.5], limits, cells)

    def test_recorded_row_check_keeps_a_no_data_row(self):
        for n in (0, 1):
            cells = [str(n), "no data", "", "", "", "", "", ""]
            ys._check_recorded_samples("v@a", [1.0] * n, {"min": 0, "max": 2}, cells)
            with self.subTest(n=n), self.assertRaisesRegex(ValueError, "v@a: sample statistics"):
                ys._check_recorded_samples("v@a", [1.0] * n, {"min": 0, "max": 2}, [str(n)] * 8)

    def test_recorded_row_check_refuses_a_non_numeric_or_non_finite_sample(self):
        for bad in (float("nan"), float("inf"), -float("inf"), "1.5", True, None):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "v@a: non-finite or non-numeric"):
                ys._check_recorded_samples("v@a", [1.0, bad], {"min": 0, "max": 2}, [])


def _log(values: dict[str, float]) -> str:
    return "".join(f"m_{name} = {value!r}\n" for name, value in values.items())


class ControlExtractionTest(unittest.TestCase):
    """`--control` reads a known-bad campaign's raw logs through the harness
    parser and counts, never drops, the draws that came back incomplete."""

    RECORD = "20990101-000000-cafe123"
    # A common +0.6% PTAT gain error cancels in a per-die 25 C trim.
    # At fixed code 32 it costs 2.39 C at the hot binding point.
    NOMINAL_VALUES = {"vptat25_v": 4.308842e-3 * 298.15 * 1.006,
                      "vptattgt_v": 4.308842e-3 * 398.15 * 1.006, "vtktgt_k": 398.15,
                      "aoffstgt_uv": 10.0, "dvbetgt_mv": 60.0, "terr_untrim_c": 398.15 * 0.006}
    POR_VALUES = {"vpor_rise_v": 2.75, "vpor_fall_v": 2.45, "v_hys_mv": 300.0,
                  "rise_chatter_mv": 0.0, "fall_chatter_mv": 0.0,
                  "comp_offs_rise_mv": 6.0, "comp_offs_fall_mv": 5.0}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enter_patch(mock.patch.dict(os.environ, {ys.evidence_store.BROKER_ENV: ""}))
        self.prepare_campaign("temp-accuracy-mc", self.NOMINAL_VALUES, "aoffstgt_uv", n=8, missing_logs=1)

    def prepare_campaign(self, experiment, values, missing_measurement, *, n, missing_logs=0):
        self.root = Path(self.tmp.name) / f"{experiment}-{n}"
        self.experiment = experiment
        self.control = ys.CONTROLS[experiment]["experiment"]
        for slug in (self.experiment, self.control):
            relative = Path("sim") / slug / "testbench"
            shutil.copytree(REPO_ROOT / relative, self.root / relative)
        nominal_record = Path("sim") / self.experiment / "records" / f"{ys.CAMPAIGNS[self.experiment]['record_id']}.md"
        (self.root / nominal_record).parent.mkdir()
        shutil.copyfile(REPO_ROOT / nominal_record, self.root / nominal_record)
        self.enter_patch(mock.patch.dict(ys.CONTROLS[self.experiment], {"record_id": self.RECORD}))

        tb = ys.testbench.load(self.root / "sim" / self.control)
        self.corners = tb.experiment_dir / "corners" / self.RECORD
        self.corners.mkdir(parents=True)
        seed = 40123456  # run_mc.py override of the bench's default
        binding_points = ys.montecarlo.load_binding_points(tb)
        points = ys.montecarlo.build_mc_grid(binding_points, n, seed, enforce_min=False)
        logs = {}
        results = []
        first_missing_log = n - missing_logs
        for point in points:
            path = self.corners / f"{point.corner_id}.log"
            unit = klt_batch.DeckUnit(point.corner_id, point.label, "* fixture", path)
            if point.sample >= first_missing_log:
                outcome = klt_batch.UnitOutcome(unit, "error")
            else:
                readings = dict(values)
                if point.sample == first_missing_log - 1:
                    del readings[missing_measurement]  # other signoff readings survive
                logs[path.name] = _log(readings)
                path.write_text(logs[path.name])
                outcome = klt_batch.UnitOutcome(unit, "ok", log_path=path)
            results.append(ys.runner._unit_result(tb, point, outcome, stepped=False))

        rel = ys.evidence_store.manifest_relpath(self.control, self.RECORD)
        self.manifest = self.root / rel
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text(stored_manifest(self.control, self.RECORD, logs))

        derived = ys.montecarlo.apply_derive_hook(tb, results)
        summary = ys.montecarlo.summarize_mc(results, [*tb.measure, *derived], tb.checks)
        pdk = fake_pdk(self.root / "gf180mcuD")
        record = mc_report.build_mc_record(
            tb=tb, pdk=pdk, binding_points=binding_points, points=points, results=results,
            summary=summary, ngspice="ngspice-fixture", repo_root=self.root, record_id=self.RECORD,
            started_utc="2099-01-01T00:00:00+00:00", wall_seconds=0,
            n_per_point=n, seed_base=seed, derived_measures=derived,
            git={"dirty": False, "commit": "cafe123", "branch": "fixture"},
            batch={"jobs": [{"job_id": "klt-sim-abc012"}, {"job_id": "klt-sim-def012"}]},
        )
        self.record = tb.experiment_dir / "records" / f"{self.RECORD}.md"
        self.record.parent.mkdir()
        self.record.write_text(mc_report.render_mc_record(published(record, self.control), self.control))

    def enter_patch(self, patch):
        patch.start()
        self.addCleanup(patch.stop)

    def extract(self):
        return ys.build_control_set(self.experiment, repo_root=self.root)

    def test_counts_every_draw(self):
        doc = self.extract()
        by_name = {m["name"]: m for m in doc["measurements"]}
        self.assertEqual(len(by_name), 8)
        for m in doc["measurements"]:
            self.assertEqual((len(m["samples"]), m["errored"], m["failed_unmeasurable"]), (6, 1, 1), m["name"])
        trimmed = by_name["terr_code32_c@temp_hi_vdd_lo"]
        self.assertEqual(trimmed["samples"], [self.NOMINAL_VALUES["terr_untrim_c"]] * 6)
        self.assertGreater(trimmed["samples"][0], trimmed["limits"]["max"])
        self.assertLess(abs(ys.montecarlo.derive_temp_trim(self.NOMINAL_VALUES)["terr_trim_c"]),
                        trimmed["limits"]["max"])

    def test_partial_draw_is_unmeasurable_for_every_row(self):
        for experiment, values, missing_measurement in (
            ("temp-accuracy-mc", self.NOMINAL_VALUES, "aoffstgt_uv"),
            ("por-threshold-mc", self.POR_VALUES, "vpor_fall_v"),
        ):
            with self.subTest(experiment=experiment):
                self.prepare_campaign(experiment, values, missing_measurement, n=500)
                for m in self.extract()["measurements"]:
                    self.assertEqual((len(m["samples"]), m["errored"], m["failed_unmeasurable"]),
                                     (499, 0, 1), m["name"])

    def test_provenance_names_record_manifest_and_fleet_jobs(self):
        prov = self.extract()["provenance"]
        self.assertEqual(prov["fleet_jobs"], ["klt-sim-abc012", "klt-sim-def012"])
        self.assertEqual(prov["record"], f"sim/{self.control}/records/{self.RECORD}.md")
        self.assertEqual(prov["manifest_sha256"], hashlib.sha256(self.manifest.read_bytes()).hexdigest())
        # Both settings are run_mc.py overrides of this archived testbench's defaults.
        self.assertEqual(prov["draws_per_population"], 8)
        self.assertEqual(prov["seed"], 40123456)
        self.assertEqual(prov["defects"], {"rdef": "6.8Meg"})

    def test_offline_check_rejects_wrong_seed_or_reclassified_errors(self):
        doc = self.extract()
        path = ys.control_path(self.experiment, self.root)
        path.parent.mkdir(parents=True)
        for changes, target, error in [
            ({"seed": 30261106}, doc["provenance"], "seed differs"),
            ({"errored": 0, "failed_unmeasurable": 2}, doc["measurements"][0], "draw counts differ"),
        ]:
            with self.subTest(changes=changes), mock.patch.dict(target, changes):
                path.write_text(ys.render(doc))
                with self.assertRaisesRegex(ValueError, error):
                    ys.load_control_set(self.experiment, repo_root=self.root)

    def test_unlisted_log_never_fills_a_missing_draw(self):
        log = next(self.corners.glob("*s0000.log"))
        log.with_name(log.name.replace("s0000", "s0007")).write_bytes(log.read_bytes())
        self.assertTrue(all(m["errored"] == 1 for m in self.extract()["measurements"]))

    def test_listed_log_must_be_retrievable_and_match_both_size_and_digest(self):
        log = next(self.corners.glob("*.log"))
        original = log.read_bytes()
        log.unlink()
        for replacement in (None, b"x" * len(original), original + b"x"):
            with self.subTest(replacement_size=None if replacement is None else len(replacement)):
                if replacement is not None:
                    log.write_bytes(replacement)
                with self.assertRaisesRegex(ys.evidence_store.EvidenceStoreError, "no verified local copy"):
                    self.extract()

    def test_verified_cache_and_stage_can_complete_a_partial_restore(self):
        expected = self.extract()
        logs = list(self.corners.glob("*s0000.log"))
        work = self.root / "sim" / ".work"
        for log, directory in zip(logs, (ys.evidence_store.fetch_dir_for, ys.evidence_store.stage_dir_for)):
            dest = directory(work, self.control, self.RECORD) / "corners"
            dest.mkdir(parents=True)
            log.rename(dest / log.name)
            log.write_text("m_terr_untrim_c = 999\n")  # stale local copy
        self.assertEqual(self.extract(), expected)

    def test_manifest_log_outside_the_recorded_grid_is_refused(self):
        data = json.loads(self.manifest.read_text())
        data["entries"][0]["name"] = data["entries"][0]["name"].replace("s0000.log", "s0008.log")
        self.manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "outside the recorded grid"):
            self.extract()

    def test_changed_testbench_or_netlist_stops_extraction(self):
        tb = ys.testbench.load(self.root / "sim" / self.control)
        manifest = tb.directory / "tb.json"
        original = manifest.read_text()
        manifest.write_text(original.replace("30261106", "40123456"))
        with self.assertRaisesRegex(ValueError, "Manifest sha256 differs"):
            self.extract()
        manifest.write_text(original)
        with tb.netlist.open("a") as f:
            f.write("* edited netlist\n")
        with self.assertRaisesRegex(ValueError, "Testbench netlist sha256 differs"):
            self.extract()

    def test_a_control_sharing_the_nominal_seeds_is_refused(self):
        """A recorded draw holds its seed whether or not its log came back.
        Seven below the nominal base, only this fixture's last draw (sample
        7, whose log is missing at every binding point) lands on a nominal
        seed. One lower, the two ranges are adjacent and share nothing."""
        recorded = self.record.read_text()
        nominal_seed = 20260802
        for seed in (nominal_seed, nominal_seed - 7):
            with self.subTest(seed=seed):
                self.record.write_text(recorded.replace("40123456", str(seed)))
                with self.assertRaisesRegex(ValueError, "seed range overlaps"):
                    self.extract()
        self.record.write_text(recorded.replace("40123456", str(nominal_seed - 8)))
        doc = self.extract()
        self.assertEqual(doc["provenance"]["seed"], nominal_seed - 8)
        self.assertTrue(all(m["errored"] == 1 for m in doc["measurements"]))


if __name__ == "__main__":
    unittest.main()
