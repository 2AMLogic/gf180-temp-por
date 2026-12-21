"""Regression tests for the batch dwell evidence in PR #809."""

import csv
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from test_klt_batch import BatchTestCase, FILE_SCOPE_DECK, klt_batch

REPO = Path(__file__).resolve().parents[2]
CONTROL = Path("sim/por-output-chain-deglitch/control")
RECORD = REPO / CONTROL / "batch-20261221-074305-11167b1"
TT = "d_schematic__stress__tt_27c_3.30v"
FF = "d_schematic__stress__ff_27c_3.30v"

with mock.patch.object(sys, "argv", ["driver", str(REPO), str(RECORD), "--"]), \
     mock.patch.object(sys, "path", [str(RECORD / "tools"), *sys.path]):
    import compare_dwell
    import cross_check_runs
    import dwell_evidence
    import grid_driver
    import package_evidence
    import resume_driver


class DwellEvidenceTests(BatchTestCase):
    def setUp(self):
        super().setUp()
        for obj, attr, value in ((sys, "path", sys.path.copy()),
                                 (grid_driver.sweep, "CONTROL_DIR", self.control),
                                 (grid_driver, "OUT", self.root), (resume_driver, "OUT", self.root),
                                 (tempfile, "tempdir", str(self.root))):
            patch = mock.patch.object(obj, attr, value)
            patch.start()
            self.addCleanup(patch.stop)
        os.environ["GF180_PDK_PATH"] = str(self.pdk.path)
        self.batch_dir = self.control / "batch"
        self.jobs = [(TT, self.deck(FILE_SCOPE_DECK)),
                     (FF, self.deck(FILE_SCOPE_DECK).replace('" tt', '" ff'))]
        for name, text in self.jobs:
            (self.control / "decks" / f"{name}.spice").write_text(text)

    def submit(self, jobs):
        cfg = klt_batch.BatchConfig(self.pdk, self.batch_dir)
        units = [grid_driver.unit_for(name, text, cfg) for name, text in jobs]
        return klt_batch.run_units(units, cfg, tolerate_absent=True)

    def check_restart(self, packed, mismatch):
        jobs = self.jobs if packed else self.jobs[:1]
        if mismatch is klt_batch.BatchRunnerMismatch:
            self.mode("mismatch")
        else:
            os.environ["FAKE_KLT_RUNNER_MODELS_SHA"] = "1" * 64
        self.assertTrue(all(not out.ok for out in self.submit(jobs)))
        stage = self.batch_dir / (TT + "+1" if packed else TT)
        self.assertTrue((stage / "report.json").is_file())
        if packed:
            self.assertFalse((self.batch_dir / TT).exists())
            for name, _ in jobs:
                dest = self.control / "logs" / f"{name}.log"
                dest.parent.mkdir(exist_ok=True)
                dest.write_text("stale baseline")
        else:
            self.assertFalse((self.control / "logs" / f"{TT}.log").exists())

        self.mode("ok")
        os.environ["FAKE_KLT_RUNNER_MODELS_SHA"] = self.local_models_sha
        for restart in (grid_driver.grouped_run_all, resume_driver.resumable_run_all):
            with self.subTest(driver=restart.__name__):
                cfg = klt_batch.BatchConfig(self.pdk, self.batch_dir)
                before = self.calls()
                # Put another deck first to exercise the concurrent resume preflight.
                with self.assertRaises(mismatch):
                    restart(self.jobs[::-1], 2, "batch", cfg)
                self.assertTrue(cfg.halted)
                self.assertEqual(self.calls(), before)

    def test_packed_restart_runner_mismatch(self):
        self.check_restart(True, klt_batch.BatchRunnerMismatch)

    def test_packed_restart_pdk_mismatch(self):
        self.check_restart(True, klt_batch.BatchPdkMismatch)

    def test_single_restart_runner_mismatch_without_destination_log(self):
        self.check_restart(False, klt_batch.BatchRunnerMismatch)

    def test_single_restart_pdk_mismatch_without_destination_log(self):
        self.check_restart(False, klt_batch.BatchPdkMismatch)

    def test_packed_corners_use_original_job_logs(self):
        outcomes = self.submit(self.jobs)
        self.assertTrue(all(out.ok for out in outcomes))
        grid_driver.keep_per_deck(outcomes, grid_driver.stage_index())
        events = {}
        for out in outcomes:
            out.log_path.write_text("old baseline")
            events[out.unit.key] = [{"event": "reuse", "job": out.job_id}]
        evidence = dwell_evidence.collect_evidence(self.control, events)
        logs = [evidence[name].raw_log for name, _ in self.jobs]
        self.assertEqual(len(set(logs)), 2)
        for log in logs:
            self.assertIn(b"t_trip = ", log.read_bytes())
        events[FF] = [{"event": "accepted", "job": "other-job"}]
        evidence = dwell_evidence.collect_evidence(self.control, events)
        self.assertIsNone(evidence[FF].raw_log)
        self.assertIsNotNone(evidence[TT].raw_log)

    def check_consumers(self, aborted):
        run = self.root / "run"
        ctrl = run / CONTROL
        ctrl.parent.mkdir(parents=True)
        ctrl.symlink_to(self.control, target_is_directory=True)
        dest = ctrl / "logs" / f"{TT}.log"
        dest.parent.mkdir()
        dest.write_bytes((REPO / CONTROL / "logs" / dest.name).read_bytes())
        self.mode("aborted" if aborted else "ok")
        out, = self.submit(self.jobs[:1])
        self.assertEqual(out.ok, not aborted)
        # Overwrite the destination even after a success. The source of fleet
        # measurements must always be the raw artifact owned by the corner.
        baseline = (REPO / CONTROL / "logs" / dest.name).read_bytes()
        dest.write_bytes(baseline)
        events = self.root / "events.jsonl"
        events.write_text(json.dumps({"event": "failed" if aborted else "accepted", "deck": TT, "job": out.job_id}) + "\n")

        cmp_dir = self.root / "compare"
        args = ["compare", "--repo", str(REPO), "--ref", "HEAD", "--run-dir", str(run),
                "--label", "fixture", "--events", str(events), "--out", str(cmp_dir)]
        with mock.patch.object(sys, "argv", args), redirect_stdout(io.StringIO()):
            self.assertEqual(compare_dwell.main(), int(aborted))
        with (cmp_dir / "jobs.csv").open() as fh:
            row, = csv.DictReader(fh)
        self.assertEqual(row["accepted"], "0" if aborted else "1")
        with (cmp_dir / "measurements.csv").open() as fh:
            measures = list(csv.DictReader(fh))
        if aborted:
            self.assertEqual(row["log_bytes"], "0")
            self.assertEqual([(r["within"], r["batch"]) for r in measures], [("NOT ACCEPTED", "")])
        else:
            trip, = (r for r in measures if r["quantity"] == "t_trip")
            self.assertEqual(trip["batch"], "0.125")

        cross = self.root / "cross.csv"
        args = ["cross", "--a", str(run), "--b", str(run), "--out", str(cross)]
        with mock.patch.object(sys, "argv", args), redirect_stdout(io.StringIO()):
            self.assertEqual(cross_check_runs.main(), int(aborted))
        with cross.open() as fh:
            pairs = list(csv.DictReader(fh))
        self.assertEqual([r["smoke"] for r in pairs], [] if aborted else ["0.125", "0.125"])

        started = self.root / "started"
        started.write_text("2026-01-01T00:00:00Z")
        args = SimpleNamespace(worktree=run, out_root=self.root, id="fixture",
                               run=[f"fixture={run}:{events}:{cmp_dir}:{started}"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(package_evidence.stage(args), int(aborted))
        self.assertEqual((self.root / "staged-files.json").exists(), not aborted)
        if not aborted:
            corner = json.loads((self.batch_dir / TT / "report.json").read_text())["corners"][0]
            original = Path(corner["artifacts"]["log"]).read_bytes()
            raw = run / "sim/.work/evidence-stage" / package_evidence.SLUG / "fixture/fixture/logs" / dest.name
            self.assertEqual(raw.read_bytes(), original)
            self.assertNotEqual(original, baseline)
        self.assertEqual(dest.read_bytes(), baseline)

    def test_aborted_corner_with_a_baseline_log_is_never_fleet_evidence(self):
        self.check_consumers(aborted=True)

    def test_successful_corner_uses_original_raw_log_in_all_consumers(self):
        self.check_consumers(aborted=False)

    def test_submission_counts_match_committed_driver_events(self):
        for run in ("smoke", "full"):
            events = dwell_evidence.read_events([RECORD / run / "events.jsonl"])
            with (RECORD / run / "jobs.csv").open() as fh:
                rows = list(csv.DictReader(fh))
            for row in rows:
                history = compare_dwell.submission_history(events[row["deck"]], row["job_id"])
                self.assertTrue(history["how"])
                for field, value in history.items():
                    self.assertEqual(row[field], str(value), (row["deck"], field))
            if run == "full":
                self.assertEqual(sum(r["part"] == "A" and r["attempts"] == "1" for r in rows), 180)
                self.assertEqual(sum(r["part"] == "A" and r["attempts"] == "2" for r in rows), 144)
                self.assertEqual(sum(r["attempts"] == "" for r in rows), 37)
