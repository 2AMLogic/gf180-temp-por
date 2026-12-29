"""Regression tests for collecting and replaying the batch dwell evidence."""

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
COLD = "d_schematic__stress__tt_-40c_3.30v"

PUBLISHED = REPO / CONTROL / "batch-20261228-054449-2c110134"
with mock.patch.object(sys, "path", [str(RECORD / "tools"), str(REPO / CONTROL), str(PUBLISHED), *sys.path]):
    import compare_dwell
    import cross_check_runs
    import dwell_evidence
    import package_evidence
    import regen_results
    import run_dwell_sweep as sweep


class DwellEvidenceTests(BatchTestCase):
    def setUp(self):
        super().setUp()
        for obj, attr, value in ((sys, "path", sys.path.copy()),
                                 (sweep, "CONTROL_DIR", self.control),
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
        # Use the same source tree and local-record revision as the archived comparison.
        refs = json.loads((RECORD / "full" / "summary.json").read_text())
        argv = ["compare", "--repo", str(REPO), "--ref", refs["ref"],
                "--record-ref", refs["record_ref"], "--run-dir", str(self.run),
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
        units = [klt_batch.translate_deck(
            text, key=name, log_path=sweep.CONTROL_DIR / "logs" / f"{name}.log",
            pdk=cfg.pdk, deck_dir=sweep.CONTROL_DIR / "decks",
            extra_init=klt_batch.compat_init_lines(), timeout_s=sweep.BATCH_DECK_TIMEOUT_S)
            for name, text in jobs]
        return klt_batch.run_units(units, cfg, tolerate_absent=True)

    def run_shipped(self, jobs, cfg):
        """The shipped `run_all` writing its event ledger, as `--events` runs
        it. Every call's rows accumulate in one ledger, which is what the
        readers make of several `--events` files."""
        with self.events.open("a") as ledger:
            return sweep.run_all(jobs, 1, "batch", cfg, events=ledger)

    def check_condemned(self, packed, mismatch):
        """A report the fleet gate condemns (a runner, or a PDK, that is not
        this host's) is never a result. The shipped run halts on it: nothing
        of it is accepted, no stale local log is left in place of a fleet log,
        and the request after it is not submitted, nor is anything on a rerun
        with the same config. The fleet then matches again, and reading the
        run back still refuses it on the retained report."""
        if mismatch is klt_batch.BatchRunnerMismatch:
            self.mode("mismatch")
            why = "runner_compatibility='mismatch'"
        else:
            os.environ["FAKE_KLT_RUNNER_MODELS_SHA"] = "1" * 64
            why = "1" * 64
        condemned = self.jobs if packed else self.jobs[:1]
        later = (COLD, self.deck(FILE_SCOPE_DECK).replace(".temp 27.0", ".temp -40.0"))
        jobs = [*condemned, later]
        logs = self.control / "logs"
        logs.mkdir(exist_ok=True)
        for name, _ in jobs:
            (logs / f"{name}.log").write_text("stale baseline")
        cfg = klt_batch.BatchConfig(self.pdk, self.batch_dir)
        with self.assertRaises(sweep.runner.DecksFailed) as caught:
            self.run_shipped(jobs, cfg)
        failed = caught.exception.failed
        self.assertEqual((caught.exception.results, list(failed)), ({}, [name for name, _ in jobs]))
        self.assertEqual(len(self.calls()), 1)  # one worker: the request after the condemned one never left
        for name, _ in condemned:
            self.assertIn(why, failed[name])
            self.assertTrue((logs / f"klt-{name}.report.json").is_file())
        self.assertTrue(failed[COLD].startswith("not submitted:"), failed[COLD])
        self.assertFalse((logs / f"klt-{COLD}.request.json").exists())
        self.assertIn(why, caught.exception.halted)
        for name, _ in jobs:
            self.assertFalse((logs / f"{name}.log").exists())
        rows = [json.loads(line) for line in self.events.read_text().splitlines()]
        self.assertEqual({row["deck"]: row["event"] for row in rows}, {name: "failed" for name, _ in jobs})
        self.assertIn(why, next(row["message"] for row in rows if row["deck"] == TT))

        # The fleet matches again: every refusal from here on is the retained report's.
        self.mode("ok")
        os.environ["FAKE_KLT_RUNNER_MODELS_SHA"] = self.local_models_sha
        before = self.calls()
        reader = klt_batch.BatchConfig(self.pdk, self.batch_dir)
        with self.assertRaises(mismatch):
            dwell_evidence.collect_evidence(self.control, dwell_evidence.read_events([self.events]), batch=reader)
        self.assertIn(why, reader.halted)
        with self.assertRaises(mismatch):
            self.compare("fixture")
        with self.assertRaises(sweep.runner.DecksFailed) as again:
            self.run_shipped(caught.exception.failed_jobs, cfg)
        self.assertEqual((again.exception.results, list(again.exception.failed)), ({}, list(failed)))
        self.assertTrue(all(reason.startswith("not submitted:") for reason in again.exception.failed.values()),
                        again.exception.failed)
        self.assertEqual(self.calls(), before)

    def test_packed_runner_mismatch_halts_the_run_and_the_readback(self):
        self.check_condemned(True, klt_batch.BatchRunnerMismatch)

    def test_packed_pdk_mismatch_halts_the_run_and_the_readback(self):
        self.check_condemned(True, klt_batch.BatchPdkMismatch)

    def test_single_runner_mismatch_halts_the_run_and_the_readback(self):
        self.check_condemned(False, klt_batch.BatchRunnerMismatch)

    def test_single_pdk_mismatch_halts_the_run_and_the_readback(self):
        self.check_condemned(False, klt_batch.BatchPdkMismatch)

    def test_packed_corners_use_original_job_logs(self):
        cfg = klt_batch.BatchConfig(self.pdk, self.batch_dir)
        self.assertEqual(set(self.run_shipped(self.jobs, cfg)), {TT, FF})
        events = dwell_evidence.read_events([self.events])
        for name, _ in self.jobs:
            (self.control / "logs" / f"{name}.log").write_text("old baseline")
        evidence = dwell_evidence.collect_evidence(self.control, events)
        logs = [evidence[name].raw_log for name, _ in self.jobs]
        self.assertEqual(len(set(logs)), 2)
        for log in logs:
            self.assertIn(b"t_trip = ", log.read_bytes())
        # Acceptance is the ledger's word, not the report's: FF rode the job
        # and its corner passed, but no accepted row names FF on it.
        events[FF] = [{"event": "failed", "job": events[TT][0]["job"]}]
        evidence = dwell_evidence.collect_evidence(self.control, events)
        self.assertIsNone(evidence[FF].raw_log)
        self.assertIsNotNone(evidence[TT].raw_log)

    def check_consumers(self, aborted):
        dest = self.control / "logs" / f"{TT}.log"
        dest.parent.mkdir()
        baseline = b"t_trip = 2.01990e-03\npgdg_min = 0.5\n"
        dest.write_bytes(baseline)
        self.mode("aborted" if aborted else "ok")
        out, = self.submit(self.jobs[:1])
        self.assertEqual(out.ok, not aborted)
        # Overwrite the destination even after a success. The source of fleet
        # measurements must always be the raw artifact owned by the corner.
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

    def test_published_replay_verifies_packed_job_after_relocation(self):
        # Produce real sidecars through the harness, with the dwell sweep's
        # full process bundles so that both corners share a fleet report.
        jobs = []
        lib = f'.lib "{self.pdk.model_lib}"'
        for name, process in ((TT, "tt"), (FF, "ff")):
            libs = "\n".join(f"{lib} {section}" for section in sweep.corners_mod.CORNERS[process].sections)
            jobs.append((name, self.deck(FILE_SCOPE_DECK).replace(f"{lib} tt", libs)))
        expected = self.run_shipped(jobs, klt_batch.BatchConfig(self.pdk, self.batch_dir))
        rows = dwell_evidence.read_events([self.events])
        self.assertEqual(len(self.calls()), 1)

        published = self.root / "published"
        (self.control / "logs").rename(published)
        self.batch_dir.rename(self.root / "retired-stage")  # invalidate the report's absolute paths
        job = rows[FF][0]["job"]
        log = published / f"{FF}.log"
        raw = log.read_bytes()
        entry = {"sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}
        for raw_dir in (None, published):
            self.assertEqual(regen_results.measurements(FF, job, entry, published, raw_dir), expected[FF])

        with self.assertRaisesRegex(ValueError, "accepted job differs"):
            regen_results.measurements(FF, "another-job", entry, published, None)
        with self.assertRaisesRegex(ValueError, "differs from raw binding"):
            regen_results.measurements(FF, job, dict(entry, sha256="0" * 64), published, None)
        log.write_bytes((published / f"{TT}.log").read_bytes())
        with self.assertRaisesRegex(ValueError, "restored log differs"):
            regen_results.measurements(FF, job, entry, published, published)
        report = published / f"klt-{FF}.report.json"
        report.write_bytes(report.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "report, log or accepted job differs"):
            regen_results.measurements(FF, job, entry, published, None)

    def check_shipped_ledger(self, failed_sibling):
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

    def test_mixed_group_retry_preserves_both_jobs_through_stage(self):
        """A packed request whose second corner fails is resubmitted for that
        deck alone, as `DecksFailed.failed_jobs` says to. Each deck then reads
        back as evidence of the job that carried it, through staging."""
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
        with mock.patch.object(klt_batch, "invoke_klt", mixed_report), redirect_stdout(io.StringIO()):
            with self.assertRaises(sweep.runner.DecksFailed) as caught:
                self.run_shipped(self.jobs, cfg)
            self.assertEqual((list(caught.exception.results), list(caught.exception.failed)), ([TT], [FF]))
            self.assertEqual(list(self.run_shipped(caught.exception.failed_jobs, cfg)), [FF])
        self.assertEqual(len(self.calls()), 2)
        for name in (TT + "+1", FF):
            self.add_raw_files(self.batch_dir / name)
        originals = dwell_evidence.collect_evidence(self.control, dwell_evidence.read_events([self.events]))
        self.assertEqual({key: deck.request_dir for key, deck in originals.items()}, {TT: TT + "+1", FF: FF})
        self.assertEqual(self.compare("fixture"), 0)
        self.assertEqual(self.stage("fixture"), 0)
        raw = self.run / "sim/.work/evidence-stage" / package_evidence.SLUG / "fixture/fixture"
        for name in (TT, FF):
            self.assertEqual((raw / "logs" / f"{name}.log").read_bytes(), originals[name].raw_log.read_bytes())
        self.assertEqual(len(json.loads((self.root / "staged-files.json").read_text())), 12)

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
                        "retired-extraction baseline": compare_dwell.git(
                            REPO, "show", f"{expected['record_ref']}:{CONTROL}/{table.name}"),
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
