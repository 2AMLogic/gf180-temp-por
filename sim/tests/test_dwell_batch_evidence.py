"""Regression tests for the batch dwell evidence in PR #809."""

import csv
import hashlib
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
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

        self.run = self.root / "run"
        ctrl = self.run / CONTROL
        ctrl.parent.mkdir(parents=True)
        ctrl.symlink_to(self.control, target_is_directory=True)
        self.events = self.root / "events.jsonl"
        self.cmp = self.root / "compare"
        self.started = self.root / "started"
        self.started.write_text("2026-01-01T00:00:00Z")

    def compare(self, label, *args):
        argv = ["compare", "--repo", str(REPO), "--ref", "HEAD", "--run-dir", str(self.run),
                "--label", label, "--events", str(self.events), "--out", str(self.cmp), *args]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            return compare_dwell.main()

    def stage(self, label):
        args = SimpleNamespace(worktree=self.run, out_root=self.root, id="fixture",
                               run=[f"{label}={self.run}:{self.events}:{self.cmp}:{self.started}"])
        with redirect_stdout(io.StringIO()):
            return package_evidence.stage(args)

    def add_raw_files(self, stage):
        # The harness fixture supplies run.log. Real fleet jobs also return
        # a receipt and the deck ngspice executed for each corner.
        report = json.loads((stage / "report.json").read_text())
        receipt = stage / "klt/batch-receipt.json"
        receipt.write_text(json.dumps({"job_id": report["environment"]["remote"]["job_id"]}))
        for corner in report["corners"]:
            log = Path(corner["artifacts"]["log"])
            log.with_name("corner.cir").write_text(f"* {corner['corner_id']}")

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
        dest = self.control / "logs" / f"{TT}.log"
        dest.parent.mkdir()
        dest.write_bytes((REPO / CONTROL / "logs" / dest.name).read_bytes())
        self.mode("aborted" if aborted else "ok")
        out, = self.submit(self.jobs[:1])
        self.assertEqual(out.ok, not aborted)
        # Overwrite the destination even after a success. The source of fleet
        # measurements must always be the raw artifact owned by the corner.
        baseline = (REPO / CONTROL / "logs" / dest.name).read_bytes()
        dest.write_bytes(baseline)
        self.events.write_text(json.dumps({"event": "failed" if aborted else "accepted", "deck": TT, "job": out.job_id}) + "\n")

        self.assertEqual(self.compare("fixture"), int(aborted))
        with (self.cmp / "jobs.csv").open() as fh:
            row, = csv.DictReader(fh)
        self.assertEqual(row["accepted"], "0" if aborted else "1")
        with (self.cmp / "measurements.csv").open() as fh:
            measures = list(csv.DictReader(fh))
        if aborted:
            self.assertEqual(row["log_bytes"], "0")
            self.assertEqual([(r["within"], r["batch"]) for r in measures], [("NOT ACCEPTED", "")])
        else:
            trip, = (r for r in measures if r["quantity"] == "t_trip")
            self.assertEqual(trip["batch"], "0.125")

        cross = self.root / "cross.csv"
        args = ["cross", "--a", str(self.run), "--b", str(self.run), "--out", str(cross)]
        with mock.patch.object(sys, "argv", args), redirect_stdout(io.StringIO()):
            self.assertEqual(cross_check_runs.main(), int(aborted))
        with cross.open() as fh:
            pairs = list(csv.DictReader(fh))
        self.assertEqual([r["smoke"] for r in pairs], [] if aborted else ["0.125", "0.125"])

        self.add_raw_files(self.batch_dir / TT)
        self.assertEqual(self.stage("fixture"), int(aborted))
        self.assertEqual((self.root / "staged-files.json").exists(), not aborted)
        if not aborted:
            corner = json.loads((self.batch_dir / TT / "report.json").read_text())["corners"][0]
            original = Path(corner["artifacts"]["log"]).read_bytes()
            raw = self.run / "sim/.work/evidence-stage" / package_evidence.SLUG / "fixture/fixture/logs" / dest.name
            self.assertEqual(raw.read_bytes(), original)
            self.assertNotEqual(original, baseline)
        self.assertEqual(dest.read_bytes(), baseline)

    def test_aborted_corner_with_a_baseline_log_is_never_fleet_evidence(self):
        self.check_consumers(aborted=True)

    def test_successful_corner_uses_original_raw_log_in_all_consumers(self):
        self.check_consumers(aborted=False)

    def check_shipped_ledger(self, failed_sibling):
        sweep = grid_driver.sweep
        invoke = klt_batch.invoke_klt

        def packed_report(request, outdir, cfg, timeout_s):
            report = invoke(request, outdir, cfg, timeout_s)
            if failed_sibling:
                report["corners"][1].update(status="error", diagnostics=[
                    {"severity": "error", "code": "timeout", "message": "corner timed out"}])
            return report

        argv = ["run_dwell_sweep.py", "--backend", "batch", "--events", str(self.events)]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()), \
             redirect_stderr(io.StringIO()), \
             mock.patch.object(sweep, "part_a_jobs", return_value=self.jobs), \
             mock.patch.object(sweep, "part_b_jobs", return_value=[]), \
             mock.patch.object(sweep, "write_results"), \
             mock.patch.object(klt_batch, "invoke_klt", packed_report):
            if failed_sibling:
                with self.assertRaises(sweep.runner.DecksFailed):
                    sweep.main()
            else:
                self.assertEqual(sweep.main(), 0)

        self.assertEqual(sum(call[:1] == ["sim"] for call in self.calls()), 1)
        rows = [json.loads(line) for line in self.events.read_text().splitlines()]
        expected = {TT: "accepted", FF: "failed" if failed_sibling else "accepted"}
        self.assertEqual({row["deck"]: row["event"] for row in rows}, expected)
        self.assertEqual({row["job"] for row in rows}, {"klt-sim-fake"})
        stage = self.batch_dir / (TT + "+1")
        self.add_raw_files(stage)
        self.assertEqual(self.compare("fixture"), int(failed_sibling))
        self.assertEqual(self.stage("fixture"), 0)

        report = json.loads((stage / "report.json").read_text())
        raw = self.run / "sim/.work/evidence-stage" / package_evidence.SLUG / "fixture/fixture/logs"
        for (name, _), corner in zip(self.jobs, report["corners"]):
            packaged = raw / f"{name}.log"
            if expected[name] == "accepted":
                self.assertEqual(packaged.read_bytes(), Path(corner["artifacts"]["log"]).read_bytes())
            else:
                self.assertFalse(packaged.exists())
        with (self.cmp / "measurements.csv").open() as fh:
            measured = {row["deck"] for row in csv.DictReader(fh) if row["batch"]}
        self.assertEqual(measured, {name for name, event in expected.items() if event == "accepted"})

    def test_shipped_ledger_stages_both_packed_corners_on_one_job(self):
        self.check_shipped_ledger(failed_sibling=False)

    def test_shipped_ledger_stages_only_the_accepted_packed_sibling(self):
        self.check_shipped_ledger(failed_sibling=True)

    def test_mixed_group_retry_preserves_both_jobs_through_stage_and_restart(self):
        invoke = klt_batch.invoke_klt

        def mixed_report(request, outdir, cfg, timeout_s):
            report = invoke(request, outdir, cfg, timeout_s)
            job = request.parent.name
            report["environment"]["remote"]["job_id"] = job
            if len(report["corners"]) == 2:
                report["corners"][1].update(status="error", diagnostics=[
                    {"severity": "error", "code": "timeout", "message": "corner timed out"}])
            return report

        cfg = klt_batch.BatchConfig(self.pdk, self.batch_dir)
        with mock.patch.object(klt_batch, "invoke_klt", mixed_report), \
             mock.patch.object(grid_driver, "BACKOFF_S", 0), redirect_stdout(io.StringIO()):
            result = grid_driver.grouped_run_all(self.jobs, 1, "batch", cfg)
        self.assertEqual(set(result), {TT, FF})
        self.assertEqual(len(self.calls()), 2)
        for name in (TT + "+1", FF):
            self.add_raw_files(self.batch_dir / name)
        originals = dwell_evidence.collect_evidence(self.control)
        self.assertEqual({key: deck.request_dir for key, deck in originals.items()}, {TT: TT + "+1", FF: FF})
        self.assertEqual(self.compare("fixture"), 0)
        self.assertEqual(self.stage("fixture"), 0)
        raw = self.run / "sim/.work/evidence-stage" / package_evidence.SLUG / "fixture/fixture"
        for name in (TT, FF):
            self.assertEqual((raw / "logs" / f"{name}.log").read_bytes(), originals[name].raw_log.read_bytes())
        self.assertEqual(len(json.loads((self.root / "staged-files.json").read_text())), 12)
        # Old run directories have the original job outcomes in the ledger.
        for legacy in (False, True):
            if legacy:
                for roster in self.batch_dir.glob("*/members.json"):
                    roster.unlink()
            with redirect_stdout(io.StringIO()):
                self.assertEqual(grid_driver.grouped_run_all(self.jobs, 1, "batch", cfg), result)
            self.assertEqual(len(self.calls()), 2)

    def test_partial_full_grid_keeps_measurements_and_ignores_baseline_tables(self):
        table = self.control / "dwell_results.md"
        table.write_bytes((REPO / CONTROL / table.name).read_bytes())
        out, = self.submit(self.jobs[:1])
        self.events.write_text(json.dumps({"deck": TT, "event": "accepted", "job": out.job_id}))
        self.add_raw_files(self.batch_dir / TT)
        for mtime in (1, table.stat().st_mtime):
            os.utime(table, (mtime, mtime))
            self.assertEqual(self.compare("full", "--run-start", self.started.read_text()), 1)
            summary = json.loads((self.cmp / "summary.json").read_text())
            self.assertEqual(summary["grid_coverage"], {
                "complete": False, "part_a_expected": 324, "part_a_accepted": 1,
                "part_b_expected": None, "part_b_accepted": 0})
            self.assertEqual(summary["printed_tables"]["part_a_cells_compared"], 0)
            self.assertEqual(summary["printed_tables"]["part_b_cells_compared"], 0)
        with (self.cmp / "measurements.csv").open() as fh:
            trip, = (r for r in csv.DictReader(fh) if r["quantity"] == "t_trip")
        self.assertEqual(trip["batch"], "0.125")
        self.assertEqual(self.stage("full"), 0)
        self.assertFalse((self.control / "batch-fixture/full/dwell_results.md").exists())

    def test_complete_record_grids_require_a_current_table(self):
        # Replay the recorded numbers here to exercise grid selection and table
        # provenance separately from the fake fleet's collector tests.
        self.events.touch()
        for label in ("smoke", "full"):
            with self.subTest(label=label):
                record = RECORD / label
                with (record / "measurements.csv").open() as fh:
                    measurements = {}
                    for row in csv.DictReader(fh):
                        values = measurements.setdefault(row["deck"], [])
                        if row["batch"]:
                            values.append(f"{row['quantity']} = {row['batch']}")
                evidence = {}
                for name, values in measurements.items():
                    log = self.root / (name + ".log")
                    log.write_text("\n".join(values))
                    corner = {"artifacts": {"log": str(log)}, "status": "pass"}
                    evidence[name] = dwell_evidence.DeckEvidence({"corners": [corner]}, name, corner)
                table = self.control / "dwell_results.md"
                data = (record / table.name).read_bytes()
                table.write_bytes(data)
                expected = json.loads((record / "summary.json").read_text())
                with mock.patch.object(compare_dwell, "collect_evidence", return_value=evidence):
                    self.assertEqual(self.compare(label, "--run-start", self.started.read_text()), 0)
                    summary = json.loads((self.cmp / "summary.json").read_text())
                    self.assertTrue(summary["grid_coverage"]["complete"])
                    self.assertTrue(summary["printed_tables"]["verified"])
                    for key in ("part_a_cells_compared", "part_b_cells_compared", "part_a_cells_differing",
                                "part_b_cells_differing", "part_b_classification_changes"):
                        self.assertEqual(summary["printed_tables"][key], expected["printed_tables"][key])
                    for comparison in (self.cmp, record):
                        self.assertEqual(package_evidence.run_table(
                            self.control, label, evidence, comparison, 1), data)
                    # Exercise the pre-digest record as well as a comparison
                    # generated by an older tool that hashed an incorrect table.
                    invalid_tables = {
                        "local baseline": (REPO / CONTROL / table.name).read_bytes(),
                        "truncated ladder": data.split(b"## Part B")[0],
                        "wrong width": data.replace(b"| 10 ", b"| 11 ", 1),
                        "wrong trip classification": data.replace(b"**trips**", b"no-trip", 1),
                        "wrong crossing time": data.replace("22.42 µs |".encode(), "22.43 µs |".encode(), 1),
                        "wrong ladder floor": data.replace(b"| 2.97 V |", b"| 2.96 V |", 1),
                    }
                    ladder_row = next(line for line in data.splitlines(keepends=True)
                                      if line.startswith(b"| `schematic` |"))
                    invalid_tables["duplicate row"] = data.replace(ladder_row, ladder_row * 2, 1)
                    for problem, invalid in invalid_tables.items():
                        with self.subTest(table=problem):
                            self.assertNotEqual(invalid, data)
                            table.write_bytes(invalid)
                            legacy_printed = dict(expected["printed_tables"],
                                                  source_sha256=hashlib.sha256(invalid).hexdigest())
                            (self.cmp / "summary.json").write_text(json.dumps(
                                dict(summary, printed_tables=legacy_printed)))
                            for comparison in (self.cmp, record):
                                self.assertIsNone(package_evidence.run_table(
                                    self.control, label, evidence, comparison, 1))
                            err = io.StringIO()
                            with redirect_stderr(err):
                                self.assertEqual(self.compare(label), 1)
                            self.assertIn("no results table verified", err.getvalue())
                            result = json.loads((self.cmp / "summary.json").read_text())
                            self.assertFalse(result["printed_tables"]["verified"])
                            self.assertIsNone(result["printed_tables"]["source_sha256"])
                            for part in ("part_a", "part_b"):
                                self.assertEqual(result["printed_tables"][part + "_cells_compared"], 0)
                            with (self.cmp / "measurements.csv").open() as fh:
                                self.assertEqual({row["deck"] for row in csv.DictReader(fh)}, set(evidence))
                    table.write_bytes(data)
                    os.utime(table, (1, 1))
                    self.assertEqual(self.compare(label, "--run-start", self.started.read_text()), 1)
                    summary = json.loads((self.cmp / "summary.json").read_text())
                    self.assertTrue(summary["grid_coverage"]["complete"])
                    self.assertFalse(summary["printed_tables"]["verified"])
                    self.assertEqual(summary["printed_tables"]["part_b_cells_compared"], 0)

    def test_missing_raw_files_fail_staging_and_can_be_restored(self):
        out, = self.submit(self.jobs[:1])
        self.events.write_text(json.dumps({"deck": TT, "event": "accepted", "job": out.job_id}))
        self.add_raw_files(self.batch_dir / TT)
        self.assertEqual(self.compare("fixture"), 0)
        deck = dwell_evidence.collect_evidence(self.control)[TT]
        job = self.batch_dir / TT
        for src in (job / "request.json", job / "report.json", job / "klt/batch-receipt.json",
                    deck.raw_log.with_name("corner.cir"), deck.raw_log, self.control / "decks" / f"{TT}.spice"):
            with self.subTest(missing=src.name):
                data = src.read_bytes()
                src.unlink()
                err = io.StringIO()
                with redirect_stderr(err):
                    self.assertEqual(self.stage("fixture"), 1)
                self.assertIn(TT, err.getvalue())
                self.assertFalse((self.root / "staged-files.json").exists())
                self.assertFalse((self.control / "batch-fixture").exists())
                self.assertFalse((self.run / "sim/.work/evidence-stage").exists())
                src.write_bytes(data)
        self.assertEqual(self.stage("fixture"), 0)
        self.assertEqual(len(json.loads((self.root / "staged-files.json").read_text())), 6)

    def test_missing_comparison_files_can_be_restored_before_staging(self):
        out, = self.submit(self.jobs[:1])
        self.events.write_text(json.dumps({"deck": TT, "event": "accepted", "job": out.job_id}))
        self.add_raw_files(self.batch_dir / TT)
        self.assertEqual(self.compare("fixture"), 0)
        for name in ("measurements.csv", "jobs.csv", "decks.csv", "summary.json",
                     "tables.md", "printed_table_diffs.json"):
            with self.subTest(missing=name):
                src = self.cmp / name
                saved = src.rename(src.with_suffix(".saved"))
                try:
                    err = io.StringIO()
                    with redirect_stderr(err):
                        self.assertEqual(self.stage("fixture"), 1)
                    self.assertIn(name, err.getvalue())
                    self.assertFalse((self.root / "staged-files.json").exists())
                    self.assertFalse((self.control / "batch-fixture").exists())
                    self.assertFalse((self.run / "sim/.work/evidence-stage").exists())
                finally:
                    saved.rename(src)
        measurements = self.cmp / "measurements.csv"
        contents = measurements.read_bytes()
        measurements.write_bytes(b"")
        with redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.stage("fixture"), 1)
        self.assertIn(measurements.name, err.getvalue())
        measurements.write_bytes(contents)
        self.assertEqual(self.stage("fixture"), 0)
        staged = self.control / "batch-fixture/fixture"
        for source in self.cmp.iterdir():
            self.assertEqual((staged / source.name).read_bytes(), source.read_bytes())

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
