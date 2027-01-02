#!/usr/bin/env python3
"""Batch backend for ``sim/run_mc.py`` (#420), against a fake ``klt``.

No PDK, no ngspice, no klt, no network (see ``test_klt_batch.py``).

Since #767 the samples of a binding point are ONE ``klt sim`` deck-list
request -- so, on the fleet, one job -- instead of one request per sample:
each sample's seed is written into its own deck, which no corner request can
merge, but a deck list ships the decks verbatim. These tests pin that
grouping, the deck as shipped, and that the result of a sample is judged
exactly as a local run of the same deck would judge it.

    python3 -m unittest discover -s sim/tests -k batch
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))
sys.path.insert(0, str(SIM_DIR.parent / "sim"))

import run_mc  # noqa: E402
from harness import cliutil, klt_batch, montecarlo, runner, testbench  # noqa: E402
from test_klt_batch import BatchTestCase  # noqa: E402

# Every way a deck-list request can fail ALL of its samples short of a clean
# engine exit; each must leave all six an ``error`` with a message and no
# accepted log.
EVERY_SAMPLE_ERROR = ("refuse", "invalid_json", "empty", "failed_unit", "timeout_unit",
                      "no_remote", "mismatch", "wrong_deck", "aborted", "extra_unit",
                      "dup_unit")


class McBatchFixture(BatchTestCase):
    def setUp(self):
        super().setUp()
        exp = self.root / "mc-exp"
        tbd = exp / "testbench"
        tbd.mkdir(parents=True)
        (tbd / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (tbd / "tb.json").write_text(json.dumps({
            "name": "mc-exp", "netlist": "x.spice",
            "analyses": ["op"],
            "measure": {"vout": "v(out)", "iq": "-i(v1)"},
            "mc": {"n": 3, "seed_base": 7,
                   "binding_points": [
                       {"label": "a", "corner": "tt", "temp_c": 27, "vdd": 3.3},
                       {"label": "b", "corner": "ss", "temp_c": 125, "vdd": 2.97}]},
        }))
        self.tb = testbench.load(tbd)
        bps = montecarlo.load_binding_points(self.tb)
        self.points = montecarlo.build_mc_grid(bps, 3, 7, enforce_min=False)
        self.label_of = {p.corner_id: p.label for p in self.points}
        self.log_dir = self.root / "corners" / "rec"
        self.last_run = []

    def grid(self, cfg=None, **kw):
        """``run_mc_grid`` on the batch backend: one ``klt sim`` per request
        unless the config asks for ``--batch-set``."""
        seen = []
        res = montecarlo.run_mc_grid(
            self.tb, self.pdk, self.points, self.root / "work", jobs=2,
            log_dir=self.log_dir, on_result=seen.append,
            backend="batch", batch=cfg or self.cfg(**kw),
        )
        self.last_run = res
        return res, seen

    def assertNoAcceptedLog(self):
        """No sample of the last run left an accepted log behind."""
        written = [r.log for r in self.last_run if r.log and (self.log_dir / r.log).exists()]
        self.assertEqual(written, [], "a rejected sample left an accepted log")

    def requests(self):
        """Every request the fake ``klt`` received, by binding point."""
        received = [json.loads(p.read_text())
                    for p in sorted(self.state.glob("req-*.json"), key=lambda p: int(p.stem[4:]))]
        return {self.label_of[r["decks"][0]["id"]]: r for r in received}

    def patch_env(self, name, value):
        os.environ[name] = json.dumps(value)
        self.addCleanup(os.environ.pop, name, None)

    def assertStreamsReadFrom(self, res, klt_dir_of):
        """Every sample's log is the two streams klt wrote under
        ``klt_dir_of(sample)``, joined as a local run joins them."""
        for r in res:
            unit = klt_dir_of(r.point) / r.point.corner_id
            self.assertEqual((self.log_dir / r.log).read_bytes(),
                             (unit / "stdout.bin").read_bytes() + b"\n" + (unit / "stderr.bin").read_bytes(),
                             r.point.corner_id)


# The two fields a current client (klt 0.10.1+) writes differently (#895),
# each on its own and together: set entries name their member by ``dir``
# instead of its ``report`` file, and a deck-list report's ``outdir`` is a
# committable ``{path, scope}`` entry with no path for the stage directory.
CLIENT_SHAPES = (("entries by dir", {"set_dir": True}),
                 ("outdir as {path, scope}", {"outdir": "object"}),
                 ("both", {"set_dir": True, "outdir": "object"}))


class McDeckGroupingTests(McBatchFixture):
    """#767: one deck-list request per binding point, holding that binding
    point's samples and nothing else."""

    def test_por_threshold_samples_measure_both_edges_in_one_seeded_transient(self):
        self.tb = testbench.load(SIM_DIR / "por-threshold-mc")
        self.points = montecarlo.build_mc_grid(
            montecarlo.load_binding_points(self.tb), 3, 41000000, enforce_min=False,
        )
        self.label_of = {p.corner_id: p.label for p in self.points}
        results, _ = self.grid(batch_set=True)
        requests = self.requests()
        self.assertEqual(len(requests), 5)
        self.assertEqual(len(results), 15)
        for result in results:
            point = result.point
            self.assertEqual(result.status, "ok", result.message)
            self.assertEqual(result.measurements.keys(), self.tb.measure.keys())
            request = requests[point.label]
            self.assertEqual(len(request["decks"]), 3)
            self.assertIn(point.corner_id, [deck["id"] for deck in request["decks"]])
            path = self.root / "stage" / point.label / f"{point.corner_id}.spice"
            lines = [line.strip() for line in path.read_text().splitlines()]
            self.assertEqual([line for line in lines if line.startswith(".option seed=")],
                             [f".option seed={point.seed}"])
            self.assertEqual([line for line in lines if line.startswith(("tran ", "meas "))],
                             list(self.tb.analyses))
            self.assertIn("let m_v_hys_mv = (vpor_rise-vpor_fall)*1e3", lines)

    def test_one_deck_list_per_binding_point_holding_exactly_its_samples(self):
        res, _ = self.grid()
        self.assertTrue(all(r.status == "ok" for r in res), [r.message for r in res])
        self.assertEqual(len(self.requests()), 2)          # a and b -- not six
        self.assertEqual(len(self.calls()), 2)             # one `klt sim` per request
        want = {label: [p.corner_id for p in self.points if p.label == label] for label in "ab"}
        self.assertEqual({label: [d["id"] for d in r["decks"]] for label, r in self.requests().items()},
                         want)

    def test_the_shipped_deck_is_the_local_deck_with_only_its_file_references_respelled(self):
        self.grid()
        pdk, tb = self.pdk, self.tb
        root = f"$PDK_ROOT/{pdk.variant}"
        for p in self.points:
            shipped = (self.root / "stage" / p.label / f"{p.corner_id}.spice").read_text()
            self.assertEqual(shipped, montecarlo.compose_mc_deck_for_fleet(tb, pdk, p))
            local = montecarlo.compose_mc_deck(tb, pdk, p)
            expected = local.replace(f'.include "{pdk.design_include}"',
                                     f'.include "{root}/libs.tech/ngspice/design.ngspice"')
            expected = expected.replace(f'.include "{tb.netlist}"', f'.include "{tb.netlist.name}"')
            for section in p.corner.sections:
                expected = expected.replace(
                    f'.lib "{pdk.model_lib}" {section}',
                    f'.lib "{root}/libs.tech/ngspice/sm141064.ngspice" {section}')
            self.assertEqual(shipped, expected, p.corner_id)
            # and the file references are the ONLY lines that differ
            differing = [a for a, b in zip(local.splitlines(), shipped.splitlines()) if a != b]
            self.assertTrue(differing and all(a.startswith((".include", ".lib")) for a in differing),
                            differing)

    def test_the_request_declares_decks_only_and_names_the_pdk_image(self):
        self.grid()
        for label, req in self.requests().items():
            self.assertEqual(req["backend"], "batch")
            self.assertEqual(req["engine"], "ngspice")
            self.assertEqual(req["models"], {"pdk": self.pdk.variant,
                                             "lib": "libs.tech/ngspice/sm141064.ngspice"})
            self.assertEqual(req["options"], {"timeout_s": runner.DEFAULT_TIMEOUT_S})
            for d in req["decks"]:
                self.assertEqual(d, {"id": d["id"], "deck": f"{d['id']}.spice",
                                     "inputs": [".spiceinit"],
                                     "timeout_s": runner.DEFAULT_TIMEOUT_S}, label)
            for corner_key in ("netlist", "corners", "analysis", "measurements", "exclude"):
                self.assertNotIn(corner_key, req)

    def test_the_fragment_and_the_run_spiceinit_are_staged_beside_the_decks(self):
        self.grid()
        for label in "ab":
            stage = self.root / "stage" / label
            self.assertEqual((stage / self.tb.netlist.name).read_bytes(),
                             self.tb.netlist.read_bytes(), label)
            # the file a local run's working directory holds (#216)
            self.assertEqual((stage / ".spiceinit").read_text(), runner.spiceinit_text(), label)
            self.assertIn("set num_threads=1", (stage / ".spiceinit").read_text())

    def test_every_sample_keeps_its_own_seed_in_the_deck_klt_runs(self):
        self.grid()
        decks = [p.read_text() for p in (self.root / "stage").glob("*/*.spice")
                 if p.name != self.tb.netlist.name]
        self.assertEqual(len(decks), 6)
        # seed formula unchanged: seed_base + binding_index*100000 + sample
        self.assertEqual([p.seed for p in self.points], [7, 8, 9, 100007, 100008, 100009])
        for seed in (p.seed for p in self.points):
            self.assertEqual(sum(f".option seed={seed}\n" in d for d in decks), 1, seed)
        self.assertTrue(all(".param sw_stat_mismatch=1" in d for d in decks))

    def test_an_id_klt_cannot_use_is_refused_before_anything_is_staged(self):
        first = self.points[0]
        bad = montecarlo.McPoint(label="a/b", corner=first.corner, temp_c=first.temp_c,
                                 vdd=first.vdd, sample=0, seed=first.seed)
        with self.assertRaises(klt_batch.BatchIncompatible) as ctx:
            montecarlo.run_mc_grid(self.tb, self.pdk, [bad], self.root / "w",
                                   backend="batch", batch=self.cfg())
        self.assertIn(f"deck id '{bad.corner_id}'", str(ctx.exception))
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / "stage").exists())
        self.assertNoLocalNgspice()

    def test_repeated_model_section_refuses_the_grid_before_submission(self):
        last = self.points[-1]
        corner = replace(last.corner, sections=last.corner.sections + (last.corner.sections[0],))
        self.points[-1] = replace(last, corner=corner)
        with self.assertRaisesRegex(klt_batch.BatchIncompatible, "duplicate model section"):
            self.grid()
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / "stage").exists())

    def test_design_include_aliases_are_refused_before_staging(self):
        manifest_path = self.tb.directory / testbench.MANIFEST_NAME
        manifest = json.loads(manifest_path.read_text())
        symlink = manifest_path.with_name("symlink.spice")
        hardlink = manifest_path.with_name("hardlink.spice")
        symlink.symlink_to(self.pdk.design_include)
        os.link(self.pdk.design_include, hardlink)
        for alias in (symlink, hardlink):
            with self.subTest(alias=alias.name):
                manifest["netlist"] = alias.name
                manifest_path.write_text(json.dumps(manifest))
                self.tb = testbench.load(manifest_path)
                with self.assertRaisesRegex(klt_batch.BatchIncompatible, "design include"):
                    self.grid()
                self.assertEqual(self.calls(), [])
                self.assertFalse((self.root / "stage").exists())

    def test_multiline_manifest_values_are_refused_before_staging(self):
        manifest_path = self.tb.directory / testbench.MANIFEST_NAME
        manifest = json.loads(manifest_path.read_text())
        include = f'.include "{self.tb.netlist}"'
        fragment = manifest_path.with_name("multiline\nfragment.spice")
        fragment.write_bytes(self.tb.netlist.read_bytes())
        first, *remaining = manifest["mc"]["binding_points"]
        cases = {
            "options": [f"reltol=1e-5\n{include}"],
            "params": {"ibias": f"5u\r{include}"},
            "analyses": [f"op\n{include}"],
            "measure": {"vout": f"v(out)\n{include}"},
            "name": f"mc-exp\n{include}",
            "netlist": fragment.name,
            "mc": {**manifest["mc"], "binding_points": [
                {**first, "label": "a\nsecond line"}, *remaining,
            ]},
        }
        for field, value in cases.items():
            with self.subTest(field=field):
                manifest_path.write_text(json.dumps({**manifest, field: value}))
                self.tb = testbench.load(manifest_path)
                bps = montecarlo.load_binding_points(self.tb)
                self.points = montecarlo.build_mc_grid(bps, 3, 7, enforce_min=False)
                with self.assertRaisesRegex(klt_batch.BatchIncompatible, rf"{field}.*one line"):
                    self.grid()
                self.assertEqual(self.calls(), [])
                self.assertFalse((self.root / "stage").exists())


class McDeckResultTests(McBatchFixture):
    def test_samples_come_back_in_points_order_with_logs_and_measurements(self):
        res, seen = self.grid()
        self.assertEqual([r.point.corner_id for r in res], [p.corner_id for p in self.points])
        self.assertEqual(len(seen), 6)
        self.assertTrue(all(r.status == "ok" for r in res), [r.message for r in res])
        for r in res:
            self.assertEqual(r.log, f"{r.point.corner_id}.log")
            self.assertEqual((self.log_dir / r.log).read_text(),
                             "m_vout = 1.2500000000e-01\nm_iq = 1.2500000000e-01\n\n")
            self.assertEqual(r.measurements, {"vout": 0.125, "iq": 0.125})
        # one evidence pair per request, named after its binding point
        self.assertEqual(sorted(p.name for p in self.log_dir.glob("klt-*")),
                         ["klt-a.report.json", "klt-a.request.json",
                          "klt-b.report.json", "klt-b.request.json"])
        self.assertNoLocalNgspice()

    def test_the_log_is_the_two_streams_joined_as_a_local_run_joins_them(self):
        res, _ = self.grid()
        for r in res:
            unit = self.root / "stage" / r.point.label / "klt" / r.point.corner_id
            self.assertEqual((self.log_dir / r.log).read_bytes(),
                             (unit / "stdout.bin").read_bytes() + b"\n" + (unit / "stderr.bin").read_bytes())

    def test_every_failure_mode_is_an_error_never_ok(self):
        for mode in EVERY_SAMPLE_ERROR:
            with self.subTest(mode):
                self.mode(mode)
                res, _ = self.grid()
                self.assertEqual(len(res), 6)
                self.assertTrue(all(r.status == "error" for r in res), mode)
                self.assertTrue(all(r.message for r in res), mode)
                self.assertNoAcceptedLog()
                self.assertNoLocalNgspice()

    def test_a_dropped_unit_is_an_error_and_its_siblings_still_count(self):
        """Each request loses its first sample from the report: that sample
        is an ``error``, never silently dropped, and its siblings still count."""
        self.mode("drop_unit")
        res, seen = self.grid()
        self.assertEqual((len(res), len(seen)), (6, 6))
        bad = [r for r in res if r.status != "ok"]
        self.assertEqual([r.point.corner_id for r in bad],
                         [self.points[0].corner_id, self.points[3].corner_id])
        self.assertTrue(all("no result returned" in r.message for r in bad))
        self.assertEqual(sum(r.status == "ok" for r in res), 4)
        self.assertFalse((self.log_dir / f"{self.points[0].corner_id}.log").exists())

    def test_a_unit_without_its_streams_is_an_error_and_its_siblings_still_count(self):
        self.mode("no_unit_log")              # klt returned no stdout.bin for the first sample
        res, _ = self.grid()
        bad = [r for r in res if r.status != "ok"]
        self.assertEqual([r.point.corner_id for r in bad],
                         [self.points[0].corner_id, self.points[3].corner_id])
        self.assertTrue(all("no raw stdout.bin stream" in r.message for r in bad))
        self.assertEqual(sum(r.status == "ok" for r in res), 4)

    def test_a_missing_measurement_is_a_failed_sample_not_a_dropped_one(self):
        """The engine exited 0 but the log lacks a measurement: judged from
        the log exactly as a local run judges it -- ``failed``, with the
        measurements it does have kept."""
        self.mode("missing_meas")
        res, _ = self.grid()
        for r in res:
            self.assertEqual(r.status, "failed")
            self.assertEqual(r.missing, ["iq"])
            self.assertEqual(r.measurements, {"vout": 0.125})
            self.assertTrue((self.log_dir / r.log).is_file())

    def test_a_unit_that_disagrees_with_itself_is_never_ok(self):
        first_of_each = [self.points[0].corner_id, self.points[3].corner_id]
        for patch, needle in (
                ({"status": "pass", "exit_code": 1}, "the engine exited 1"),
                ({"status": "pass", "timed_out": True, "exit_code": None}, "the engine exited None"),
                ({"status": "pass", "diagnostics": [{"severity": "error", "code": "x", "message": "boom"}]},
                 "contradicts its error diagnostic"),
                ({"deck_sha256": None}, "not the deck this harness composed"),
                ({"deck_sha256": "0" * 64}, "not the deck this harness composed"),
                ({"duration_s": "fast"}, "duration_s is not a finite number"),
                ({"diagnostics": "none"}, "diagnostics is not a list"),
                ({"stdout": None}, "no raw stdout.bin stream"),
                ({"stdout": "nowhere/stdout.bin"}, "no raw stdout.bin stream"),
                ({"stderr": "nowhere/stderr.bin"}, "no raw stderr.bin stream"),
        ):
            with self.subTest(patch=patch):
                self.patch_env("FAKE_KLT_UNIT_PATCH", patch)
                res, _ = self.grid()
                self.assertEqual([r.point.corner_id for r in res if r.status != "ok"], first_of_each)
                self.assertTrue(all(needle in r.message for r in res if r.status != "ok"),
                                [r.message for r in res if r.status != "ok"])
                self.assertEqual(sorted(r.log for r in res if r.log),
                                 sorted(f"{p.corner_id}.log" for p in self.points
                                        if p.corner_id not in first_of_each))
                self.assertFalse((self.log_dir / f"{self.points[0].corner_id}.log").exists())
                self.assertNoLocalNgspice()

    def test_a_report_that_is_not_a_deck_list_is_refused(self):
        for patch, needle in (
                ({"mode": "corners"}, "refused or failed"),
                ({"units": "none"}, "'units' is not a list"),
                ({"units": [{"id": 7}]}, "without a string id"),
                ({"outdir": None}, "'outdir' is not a path"),
                ({"outdir": {"path": "x"}}, "'outdir' is not a path"),
                ({"environment": {}}, "no environment.remote:"),
        ):
            with self.subTest(patch=patch):
                self.patch_env("FAKE_KLT_REPORT_PATCH", patch)
                res, _ = self.grid()
                self.assertTrue(all(r.status == "error" and needle in r.message for r in res),
                                [r.message for r in res])
                self.assertNoAcceptedLog()
                self.assertNoLocalNgspice()

    def test_the_current_clients_report_shapes_need_no_client_pin_as_single_requests(self):
        """#895: one ``klt sim`` per binding point (no ``--batch-set``),
        where klt writes the units into the directory it is given with
        ``-o`` and the report only on stdout."""
        for label, shape in CLIENT_SHAPES:
            with self.subTest(shape=label):
                self.client_shape(**shape)
                res, seen = self.grid()
                self.assertEqual([r.point.corner_id for r in res], [p.corner_id for p in self.points])
                self.assertEqual(len(seen), 6)
                self.assertTrue(all(r.status == "ok" for r in res), [r.message for r in res])
                for r in res:
                    self.assertEqual(r.measurements, {"vout": 0.125, "iq": 0.125})
                self.assertStreamsReadFrom(res, lambda p: self.root / "stage" / p.label / "klt")
                self.assertNoLocalNgspice()

    def test_klt_missing_raises_and_never_runs_local(self):
        (self.bin / "klt").unlink()
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}):
            with self.assertRaises(klt_batch.KltMissing):
                self.grid()
        self.assertNoLocalNgspice()

    def test_batch_without_a_config_refuses_instead_of_running_locally(self):
        with self.assertRaises(klt_batch.BatchError):
            montecarlo.run_mc_grid(self.tb, self.pdk, self.points, self.root / "w",
                                   backend="batch")
        self.assertNoLocalNgspice()


class McDeckSetTests(McBatchFixture):
    def grid_set(self, cfg=None, **kw):
        seen = []
        res = montecarlo.run_mc_grid(
            self.tb, self.pdk, self.points, self.root / "work", jobs=2,
            log_dir=self.log_dir, on_result=seen.append, backend="batch",
            batch=cfg or self.cfg(batch_set=True, max_in_flight=3, **kw),
        )
        self.last_run = res
        return res, seen

    def test_one_batch_set_call_with_a_request_per_binding_point(self):
        res, seen = self.grid_set()
        sims = [c for c in self.calls() if c[0] == "sim"]
        self.assertEqual(len(sims), 1)
        (call,) = sims
        self.assertEqual(call[call.index("--backend") + 1], "batch")
        # 2 binding points x 3 samples = TWO deck-list requests -- one fleet
        # job each -- in ONE --batch-set submission (#440), not six requests.
        first = call.index("--batch-set") + 1
        self.assertEqual([Path(p).name for p in call[first:call.index("--max-in-flight")]],
                         ["a.json", "b.json"])
        self.assertEqual(call[call.index("--max-in-flight") + 1], "3")
        self.assertEqual(len(res), 6)
        self.assertEqual(len(seen), 6)
        self.assertTrue(all(r.status == "ok" for r in res), [r.message for r in res])
        self.assertEqual([r.point.corner_id for r in res], [p.corner_id for p in self.points])
        for r in res:
            self.assertTrue((self.log_dir / r.log).is_file())
        self.assertNoLocalNgspice()

    def test_an_empty_point_list_is_an_empty_run_that_never_reaches_the_fleet(self):
        """#774: ``sim/run_mc.py --backend batch --n 0 --no-write`` builds no
        sample at all. With nothing to stage, the set submission still reached
        ``do_set``, whose ``max()`` over no request raised ``ValueError``; as
        in :func:`runner.run_batch_grid`, nothing to run is an empty result
        and no fleet call."""
        seen = []
        with mock.patch.object(klt_batch, "run_decks") as run_decks:
            res = montecarlo.run_mc_grid(
                self.tb, self.pdk, [], self.root / "work", jobs=2,
                log_dir=self.log_dir, on_result=seen.append, backend="batch",
                batch=self.cfg(batch_set=True, max_in_flight=3),
            )
        self.assertEqual((res, seen), ([], []))
        run_decks.assert_not_called()
        self.assertEqual(self.calls(), [])
        self.assertNoLocalNgspice()

    def test_every_fleet_job_contributes_a_pdk_provenance_row(self):
        """#468: one row per accepted fleet job, all naming the same runner
        model library -- here one job per binding point, not per sample."""
        cfg = self.cfg(batch_set=True, max_in_flight=3)
        res, _ = self.grid_set(cfg)
        self.assertTrue(all(r.status == "ok" for r in res), [r.message for r in res])
        self.assertEqual(len(cfg.provenance), 2)        # one per request / binding point
        self.assertEqual({r["runner_models_lib_sha256"] for r in cfg.provenance},
                         {self.local_models_sha})
        self.assertEqual({r["comparison"]["status"] for r in cfg.provenance}, {"match"})
        self.assertEqual(klt_batch.batch_provenance(cfg)["models_lib_comparison"], "match")

    def test_the_client_waits_for_the_serial_deck_sum_plus_the_fleets_allowance(self):
        cfg = self.cfg(batch_set=True, max_in_flight=1,
                       wait_for_capacity_s=42, client_slack_s=7)
        bounds = []
        real = klt_batch.subprocess.run

        def spy(cmd, **kwargs):
            if "--batch-set" in cmd:
                bounds.append(kwargs.get("timeout"))
            return real(cmd, **kwargs)

        with mock.patch.object(klt_batch.subprocess, "run", spy):
            res = montecarlo.run_mc_grid(
                self.tb, self.pdk, self.points, self.root / "work", timeout_s=10,
                log_dir=self.log_dir, backend="batch", batch=cfg)
        self.assertTrue(all(r.status == "ok" for r in res), [r.message for r in res])
        (bound,) = bounds
        # Each request is three decks at 10 s, bounded serially, plus klt's
        # 120 s allowance. Two requests one in flight are two waves, each
        # carrying its own capacity wait; the client slack is added once.
        self.assertEqual(bound, (3 * 10 + 120) * 2 + 42 * 2 + 7)

    def test_member_refused_is_that_binding_points_error_not_dropped(self):
        self.mode("set_member_refused")
        res, seen = self.grid_set()
        self.assertEqual((len(res), len(seen)), (6, 6))   # every sample still counted
        bad = [r for r in res if r.status == "error"]
        self.assertEqual([r.point.corner_id for r in bad],
                         [p.corner_id for p in self.points if p.label == "a"])
        self.assertTrue(all("batch_no_capacity" in r.message for r in bad))
        self.assertEqual(sum(r.status == "ok" for r in res), 3)

    def test_whole_set_refused_marks_every_sample_error(self):
        self.mode("set_refuse")
        res, _ = self.grid_set()
        self.assertEqual(len(res), 6)
        self.assertTrue(all(r.status == "error" and "set refused" in r.message for r in res))
        self.assertNoLocalNgspice()

    def test_a_runner_pdk_difference_makes_every_sample_an_error(self):
        os.environ["FAKE_KLT_RUNNER_MODELS_SHA"] = "c" * 64
        cfg = self.cfg(batch_set=True, max_in_flight=3)
        res, _ = self.grid_set(cfg)
        self.assertEqual(len(res), 6)
        self.assertTrue(all(r.status == "error" for r in res))
        self.assertTrue(all("c" * 64 in r.message for r in res))
        self.assertEqual(cfg.provenance, [])
        self.assertTrue(cfg.halted)
        self.assertNoLocalNgspice()

    def test_set_mode_failure_modes_are_never_ok(self):
        for mode in ("failed_unit", "timeout_unit", "wrong_deck", "no_remote", "mismatch",
                     "extra_unit", "dup_unit"):
            with self.subTest(mode):
                self.mode(mode)
                res, _ = self.grid_set()
                self.assertEqual(len(res), 6)
                self.assertTrue(all(r.status == "error" for r in res), mode)
                self.assertTrue(all(r.message for r in res), mode)
                self.assertNoAcceptedLog()
                self.assertNoLocalNgspice()

    def test_the_current_clients_report_shapes_need_no_client_pin(self):
        """#895: the default ``--backend batch`` command, whose client writes
        set entries by ``dir`` and a deck-list ``outdir`` as a ``{path,
        scope}`` object -- each on its own, and together -- returns every
        sample in input order with its measurements, its log read from where
        klt wrote it, and the fleet provenance of one job per binding point."""
        for label, shape in CLIENT_SHAPES:
            with self.subTest(shape=label):
                self.client_shape(**shape)
                cfg = self.cfg(batch_set=True, max_in_flight=3)
                res, seen = self.grid_set(cfg)
                self.assertEqual([r.point.corner_id for r in res], [p.corner_id for p in self.points])
                self.assertEqual(len(seen), 6)
                self.assertTrue(all(r.status == "ok" for r in res), [r.message for r in res])
                for r in res:
                    self.assertEqual(r.measurements, {"vout": 0.125, "iq": 0.125})
                # beside the member's own report.json, not the staged copy
                call = self.calls()[-1]
                outdir = Path(call[call.index("-o") + 1])
                self.assertStreamsReadFrom(res, lambda p: outdir / p.label)
                kept = json.loads((self.log_dir / f"klt-{self.points[0].label}.report.json").read_text())
                self.assertEqual(kept, json.loads(
                    (outdir / self.points[0].label / "report.json").read_text()))
                self.assertEqual([row["job_id"] for row in cfg.provenance], ["klt-sim-fake"] * 2)
                self.assertEqual(klt_batch.batch_provenance(cfg)["models_lib_comparison"], "match")
                self.assertNoLocalNgspice()

    def test_retry_keeps_old_artifacts_but_only_accepts_the_new_sibling(self):
        self.client_shape(set_dir=True, outdir="object")
        first, _ = self.grid_set()
        self.assertEqual([r.status for r in first], ["ok"] * 6)
        old_member = self.root / "stage" / "klt-set" / "a"
        old_files = {p: p.read_bytes() for p in old_member.rglob("*") if p.is_file()}
        self.assertIn(old_member / "report.json", old_files)
        self.assertIn(old_member / self.points[0].corner_id / "stdout.bin", old_files)

        self.mode("set_member_refused")
        cfg = self.cfg(batch_set=True)
        with mock.patch.dict(os.environ, {"FAKE_KLT_JOB_ID": "new-job-b"}):
            retry, _ = self.grid_set(cfg)
        call = self.calls()[-1]
        retry_dir = Path(call[call.index("-o") + 1])
        self.assertNotEqual(retry_dir, old_member.parent)
        self.assertFalse((retry_dir / "a" / "report.json").exists())
        self.assertTrue((retry_dir / "b" / "report.json").is_file())
        self.assertEqual([r.status for r in retry], ["error"] * 3 + ["ok"] * 3)
        self.assertEqual([r.point.corner_id for r in retry], [p.corner_id for p in self.points])
        self.assertTrue(all(not r.measurements and not r.log for r in retry[:3]))
        self.assertTrue(all(r.measurements == {"vout": 0.125, "iq": 0.125} and r.log
                            for r in retry[3:]))
        self.assertEqual([row["job_id"] for row in cfg.provenance], ["new-job-b"])
        for path, content in old_files.items():
            self.assertEqual(path.read_bytes(), content)

    def test_member_with_a_current_mixed_report_keeps_its_passing_units(self):
        self.client_shape(set_dir=True, outdir="object")
        self.patch_env("FAKE_KLT_UNIT_PATCH", {"status": "error", "exit_code": 1})
        cfg = self.cfg(batch_set=True)
        results, _ = self.grid_set(cfg)
        self.assertEqual([r.status for r in results], ["error", "ok", "ok"] * 2)
        self.assertEqual([row["job_id"] for row in cfg.provenance], ["klt-sim-fake"] * 2)

    def test_malformed_scoped_outdirs_reject_streams_and_provenance(self):
        self.client_shape(set_dir=True, outdir="object")
        for value in ({"scope": "external"}, {"scope": "external", "path": []}):
            with self.subTest(outdir=value):
                self.patch_env("FAKE_KLT_REPORT_PATCH", {"outdir": value})
                cfg = self.cfg(batch_set=True)
                results, _ = self.grid_set(cfg)
                self.assertEqual([r.status for r in results], ["error"] * 6)
                self.assertTrue(all("'outdir' is not a path" in r.message for r in results))
                self.assertTrue(all(not r.measurements and not r.log for r in results))
                self.assertEqual(cfg.provenance, [])

    def test_under_the_current_shapes_a_refused_member_and_a_missing_stream_still_error(self):
        self.client_shape(set_dir=True, outdir="object")
        first_of_each = [self.points[0].corner_id, self.points[3].corner_id]
        for mode, needles, broken in (
                ("set_member_refused", ("'error' with no report",),
                 [p.corner_id for p in self.points if p.label == "a"]),
                ("no_unit_log", ("no raw stdout.bin stream",), first_of_each),
        ):
            with self.subTest(mode=mode):
                self.mode(mode)
                res, seen = self.grid_set()
                self.assertEqual((len(res), len(seen)), (6, 6))
                bad = [r for r in res if r.status == "error"]
                self.assertEqual([r.point.corner_id for r in bad], broken)
                for r in bad:
                    for needle in needles:
                        self.assertIn(needle, r.message)
                self.assertEqual(sum(r.status == "ok" for r in res), 6 - len(broken))
                self.assertEqual(sorted(r.log for r in res if r.log),
                                 sorted(f"{p.corner_id}.log" for p in self.points
                                        if p.corner_id not in broken))
                self.assertNoLocalNgspice()


class McBatchCliTests(McBatchFixture):
    def _args(self, *extra):
        return run_mc.build_parser().parse_args(
            [str(self.root / "mc-exp"), "--n", "2", "--no-write", "--quiet", *extra])

    def _run(self, *extra):
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(run_mc, "WORK_DIR", self.root / "workdir"):
            return run_mc.run(self._args(*extra))

    def test_backend_batch_never_needs_local_ngspice(self):
        os.remove(self.bin / "ngspice")
        self.assertEqual(self._run("--backend", "batch"), run_mc.EXIT_OK)
        sims = [c for c in self.calls() if c[0] == "sim"]
        # 2 binding points x n=2 samples = 2 deck-list requests, ONE
        # --batch-set submission (#440), one fleet job per request (#767)
        self.assertEqual(len(sims), 1)
        (call,) = sims
        self.assertEqual(call[call.index("--backend") + 1], "batch")
        first = call.index("--batch-set") + 1
        self.assertEqual(len([a for a in call[first:call.index("--max-in-flight")]]), 2)
        self.assertEqual(call[call.index("--max-in-flight") + 1], "4")
        self.assertEqual(call[call.index("--wait-for-capacity") + 1], "600")
        self.assertEqual(call[call.index("--capacity-retries") + 1], "3")

    def test_flags_are_forwarded(self):
        self.assertEqual(self._run("--backend", "batch", "--max-in-flight", "2",
                                   "--wait-for-capacity", "30", "--capacity-retries", "1"),
                         run_mc.EXIT_OK)
        (call,) = [c for c in self.calls() if c[0] == "sim"]
        self.assertEqual(call[call.index("--max-in-flight") + 1], "2")
        self.assertEqual(call[call.index("--wait-for-capacity") + 1], "30")
        self.assertEqual(call[call.index("--capacity-retries") + 1], "1")

    def test_max_draws_per_job_cuts_each_binding_point_into_requests(self):
        """2 binding points x n=2 samples at one draw per job: four requests,
        named after the binding point and the part, in ONE --batch-set
        submission. Every sample still comes back under its own id."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self._run("--backend", "batch", "--max-draws-per-job", "1"),
                             run_mc.EXIT_OK)
        self.assertIn("summary (4/4 samples ok, ", out.getvalue())
        (call,) = [c for c in self.calls() if c[0] == "sim"]
        first = call.index("--batch-set") + 1
        self.assertEqual([Path(p).name for p in call[first:call.index("--max-in-flight")]],
                         ["a-part01.json", "a-part02.json", "b-part01.json", "b-part02.json"])
        self.assertNoLocalNgspice()

    def test_max_draws_per_job_at_or_above_n_keeps_one_request_per_point(self):
        self.assertEqual(self._run("--backend", "batch", "--max-draws-per-job", "2"),
                         run_mc.EXIT_OK)
        (call,) = [c for c in self.calls() if c[0] == "sim"]
        first = call.index("--batch-set") + 1
        self.assertEqual([Path(p).name for p in call[first:call.index("--max-in-flight")]],
                         ["a-part01.json", "b-part01.json"])

    def test_max_draws_per_job_must_be_positive_and_submits_nothing(self):
        for bad in ("0", "-3"):
            with self.subTest(bad=bad), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(self._run("--backend", "batch", "--max-draws-per-job", bad),
                                 run_mc.EXIT_ENVIRONMENT)
                self.assertIn("draws per fleet job", err.getvalue())
        self.assertEqual([c for c in self.calls() if c[0] == "sim"], [])
        self.assertFalse((self.root / "workdir").exists())

    def test_env_selects_batch_and_failure_is_nonzero_not_local(self):
        self.mode("refuse")
        with mock.patch.dict(os.environ, {klt_batch.ENV_BACKEND: "batch"}):
            self.assertNotEqual(self._run(), run_mc.EXIT_OK)
        self.assertNoLocalNgspice()

    def test_missing_klt_is_an_environment_error(self):
        (self.bin / "klt").unlink()
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}):
            self.assertEqual(self._run("--backend", "batch"), run_mc.EXIT_ENVIRONMENT)
        self.assertNoLocalNgspice()

    def test_default_backend_is_local(self):
        self.assertEqual(klt_batch.resolve_backend(self._args().backend), klt_batch.BACKEND_LOCAL)

    def test_the_default_batch_cli_reads_the_current_clients_report_shapes(self):
        """#895: ``--backend batch`` with the host's own ``klt`` -- no
        ``--klt-pin`` -- against a client whose set entries name their
        members by ``dir`` and whose deck-list ``outdir`` is a ``{path,
        scope}`` object. Every sample comes back in input order with its
        measurements and log, the record's fleet provenance names one job per
        binding point, and the CLI exits 0 without a local ngspice."""
        self.client_shape(set_dir=True, outdir="object")
        os.remove(self.bin / "ngspice")
        provenance = []
        real = klt_batch.batch_provenance

        def spy(cfg):
            provenance.append(real(cfg))
            return provenance[-1]

        out = io.StringIO()
        with mock.patch.object(klt_batch, "batch_provenance", spy), \
                contextlib.redirect_stdout(out):
            self.assertEqual(self._run("--backend", "batch"), run_mc.EXIT_OK)
        self.assertIn("summary (4/4 samples ok, ", out.getvalue())
        (call,) = [c for c in self.calls() if c[0] == "sim"]
        self.assertEqual(call[call.index("--backend") + 1], "batch")
        first = call.index("--batch-set") + 1
        self.assertEqual([Path(p).name for p in call[first:call.index("--max-in-flight")]],
                         ["a.json", "b.json"])
        # 2 binding points x n=2 samples: each log is the fleet's own streams
        (workdir,) = (self.root / "workdir" / "mc-exp").iterdir()
        logs = sorted(p.name for p in workdir.glob("*.log"))
        self.assertEqual(len(logs), 4)
        for name in logs:
            self.assertEqual((workdir / name).read_text(),
                             "m_vout = 1.2500000000e-01\nm_iq = 1.2500000000e-01\n\n")
        self.assertEqual(sorted(p.name for p in workdir.glob("klt-*")),
                         ["klt-a.report.json", "klt-a.request.json",
                          "klt-b.report.json", "klt-b.request.json"])
        self.assertEqual(json.loads((workdir / "klt-a.report.json").read_text())["outdir"],
                         {"path": None, "scope": "external"})
        # fleet provenance: one accepted job per binding point, models matching
        (block,) = provenance
        self.assertEqual(block["backend"], "batch")
        self.assertEqual([job["job_id"] for job in block["jobs"]], ["klt-sim-fake"] * 2)
        self.assertEqual(block["models_lib_comparison"], "match")
        self.assertNoLocalNgspice()

    def test_the_cli_submits_with_the_klt_it_is_pointed_at(self):
        """Explicit ``--klt`` still selects the client end to end."""
        alt = self.bin / "klt-runner-build"
        alt.write_text(f'#!/bin/sh\necho called > "$FAKE_KLT_STATE/alt-called"\n'
                       f'exec "{self.bin / "klt"}" "$@"\n')
        alt.chmod(0o755)
        self.assertEqual(self._run("--backend", "batch", "--klt", str(alt)), run_mc.EXIT_OK)
        self.assertEqual((self.state / "alt-called").read_text().strip(), "called")
        self.assertNoLocalNgspice()

    def test_the_cli_submits_with_a_pinned_client_through_uvx(self):
        """Explicit ``--klt-pin`` still selects the client end to end: the
        submission goes through ``uvx --from klayout-tools==VERSION klt`` and
        the host's ``klt`` is never run."""
        uvx = self.bin / "uvx"
        uvx.write_text('#!/bin/sh\necho "$2" > "$FAKE_KLT_STATE/uvx.txt"\nshift 3\nexec klt "$@"\n')
        uvx.chmod(0o755)
        self.assertEqual(self._run("--backend", "batch", "--klt-pin", "0.10.0"), run_mc.EXIT_OK)
        self.assertEqual((self.state / "uvx.txt").read_text().strip(), "klayout-tools==0.10.0")
        self.assertEqual(len([c for c in self.calls() if c[0] == "sim"]), 1)
        self.assertNoLocalNgspice()


if __name__ == "__main__":
    unittest.main()
