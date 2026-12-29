#!/usr/bin/env python3
"""The shipped dwell sweep entry point on the batch fleet (#815).

``sim/por-output-chain-deglitch/control/run_dwell_sweep.py`` gives every deck
the per-unit timeout that lets ``runner.run_decks`` pack the nine process
corners of a (netlist, bias, temperature, supply) into one ``klt sim``
request. With the real Part A inputs and the harness's own request planner --
no klt, no fleet -- Part A must be 324 distinct decks in 36 bounded requests,
and the smoke and the adaptive Part B ladder must compose the same decks as
before. The entry point is then run end to end against the fake klt, and what
it retained is read back per deck with ``runner.replay_decks``.

No PDK and no ngspice: ``fake_pdk()`` stands in for the PDK, the control's own
directory is pointed at a scratch copy so no committed deck, log or result is
touched, and the only klt is ``test_klt_batch.FAKE_KLT``.

    python3 -m unittest discover -s sim/tests -t sim/tests -p 'test_dwell_sweep_batch.py'
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from test_klt_batch import BatchTestCase, klt_batch

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import corners, runner  # noqa: E402

CONTROL = Path(__file__).resolve().parents[2] / "sim/por-output-chain-deglitch/control"
SUPPLIES = ("2.97v", "3.30v", "3.63v")
WIDTHS = ("10us", "15us", "20us", "25us", "30us", "35us", "40us", "50us")
LADDER_POINTS = tuple(f"ss_-40c_{v}" for v in SUPPLIES)   # what the scoring below makes slowest


def load():
    """Import the sweep script by path, fresh each time (it is a script)."""
    spec = importlib.util.spec_from_file_location("dwell_sweep_batch", CONTROL / "run_dwell_sweep.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def slowest_at_ss(corner) -> float:
    """A crossing time in µs past the dip that depends on the corner: the ss
    MOS skew is slowest and -40 C slowest within it, so the ladder selection
    has a measurable answer instead of a tie."""
    mos = corner["process"].split("+")[0]
    return {"ss": 30.0, "typical": 20.0}.get(mos, 10.0) - corner["temperature_c"] / 100


class DwellSweepBatchTests(BatchTestCase):
    def setUp(self):
        super().setUp()
        self.sweep = load()
        self.decks = self.control / "decks"
        # the control's own fragment beside the decks that include it, as main() finds it
        fragment = self.control / "dwell_sweep.spice"
        fragment.write_bytes((CONTROL / "dwell_sweep.spice").read_bytes())
        for variant, path in self.sweep.VARIANTS:   # the DUT netlist each deck includes
            (self.decks / f"dut_dwell_{variant}.spice").write_text(path.read_text())
        for target, value in (("CONTROL_DIR", self.control), ("FRAGMENT", fragment)):
            patcher = mock.patch.object(self.sweep, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ["GF180_PDK_PATH"] = str(self.pdk.path)
        manifest = self.sweep.cliutil.load_manifest(self.sweep.MANIFEST)
        supplies = corners.supply_points(manifest["nominal_supply_v"], manifest["supply_tolerance"])
        self.points = self.sweep.grid_points(manifest["temperatures_c"], supplies)
        self.options = list(manifest.get("options", []))
        self.logs = self.control / "logs"

    def part_a(self):
        return self.sweep.part_a_jobs(self.pdk, self.sweep.VARIANTS, self.points, self.options, self.decks)

    def translate(self, jobs, timeout_s):
        init = klt_batch.compat_init_lines()
        return [klt_batch.translate_deck(text, key=name, log_path=self.root / f"{i}.log", pdk=self.pdk,
                                         deck_dir=self.decks, extra_init=init, timeout_s=timeout_s)
                for i, (name, text) in enumerate(jobs)]

    def sizes(self, requests):
        """Corners per request, as a multiset."""
        return Counter(len(r["corners"]["process"]) for r in requests)

    def fake_requests(self):
        """Every request the fake klt received."""
        paths = sorted(self.state.glob("req-*.json"), key=lambda p: int(p.stem.split("-")[1]))
        return [json.loads(p.read_text()) for p in paths]

    def run_main(self, *argv, score=None):
        """``main(argv)`` against the fake fleet. Each request reports its own
        fleet job id; with ``score`` every corner's ``t_trip`` is that
        function of the corner, in the report and in its raw log alike."""
        invoke = klt_batch.invoke_klt

        def scored(request, outdir, cfg, timeout_s):
            report = invoke(request, outdir, cfg, timeout_s)
            report["environment"]["remote"]["job_id"] = request.parent.name
            for corner in report["corners"] if score else []:
                t_trip = self.sweep.T_DIP_S + score(corner) * 1e-6
                log = Path(corner["artifacts"]["log"])
                log.write_bytes(log.read_bytes().replace(
                    b"t_trip = 1.2500000000e-01", f"t_trip = {t_trip!r}".encode()))
                next(m for m in corner["measurements"] if m["name"] == "t_trip")["value"] = t_trip
            return report

        argv = ["run_dwell_sweep.py", "--backend", "batch", *argv]
        out = io.StringIO()
        with mock.patch.object(klt_batch, "invoke_klt", scored), \
                mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
            code = self.sweep.main()
        self.assertEqual(code, 0, out.getvalue())
        self.assertNoLocalNgspice()
        return out.getvalue()

    def test_the_ladder_follows_the_measured_crossing_not_the_grid_order(self):
        slowest = "fs_125c_3.30v"
        probe = {f"d_{v}__{b}__{p}": {"t_trip": self.sweep.T_DIP_S + 10e-6}
                 for v, _ in self.sweep.VARIANTS for b, _ in self.sweep.BIASES for p, *_ in self.points}
        for variant, _ in self.sweep.VARIANTS:
            probe[f"d_{variant}__stress__{slowest}"] = {"t_trip": self.sweep.T_DIP_S + 20e-6}
        probe["d_postlayout__stress__tt_-40c_2.97v"] = {"pgdg_min": 1.5}   # never reached the trip point
        ranked = self.sweep.ladder_points(probe, self.sweep.VARIANTS, self.points)
        self.assertEqual(ranked[0], ("schematic", slowest))            # slowest first, wherever it sits
        self.assertEqual(ranked[3], ("postlayout", slowest))
        self.assertNotIn(("postlayout", "tt_-40c_2.97v"), ranked)       # a point that never tripped is off the ladder
        self.assertEqual(len(ranked), 2 * self.sweep.LADDER_POINTS_PER_VARIANT)

    def test_part_a_is_324_distinct_decks_in_36_bounded_requests(self):
        jobs = self.part_a()
        names = [name for name, _ in jobs]
        self.assertEqual((len(jobs), len(set(names)), len({text for _, text in jobs})), (324, 324, 324))
        units = self.translate(jobs, self.sweep.BATCH_DECK_TIMEOUT_S)
        groups = klt_batch.plan_requests(units, klt_batch.DEFAULT_MAX_JOB_SECONDS)
        self.assertEqual(Counter(len(g) for g in groups), {9: 36})
        self.assertEqual(sorted(units[i].key for g in groups for i in g), sorted(names))
        for group in groups:
            members = [units[i] for i in group]
            self.assertEqual(len({(u.body, u.temp_c) for u in members}), 1)      # one bias, temperature and supply
            self.assertEqual(len({u.process_name for u in members}), 9)         # its nine process corners
            self.assertLessEqual(sum(u.timeout_s for u in members) + 120, klt_batch.DEFAULT_MAX_JOB_SECONDS)
        # the harness default fits one deck per job: that is the 324 launches the fleet refused
        units = self.translate(jobs, klt_batch.DEFAULT_TIMEOUT_S)
        self.assertEqual(Counter(len(g) for g in klt_batch.plan_requests(units, klt_batch.DEFAULT_MAX_JOB_SECONDS)),
                         {1: 324})
        self.assertEqual(self.calls(), [])

    def test_run_all_hands_the_bounded_timeout_to_run_decks(self):
        self.assertEqual(self.sweep.BATCH_DECK_TIMEOUT_S, 120)
        self.assertEqual(klt_batch.max_units_per_job(self.sweep.BATCH_DECK_TIMEOUT_S), 29)
        jobs = [("d_a", "* a\n.end\n"), ("d_b", "* b\n.end\n")]
        for backend, batch in ((klt_batch.BACKEND_LOCAL, None), (klt_batch.BACKEND_BATCH, self.cfg())):
            with self.subTest(backend=backend), mock.patch.object(runner, "run_decks", return_value={}) as run:
                self.sweep.run_all(jobs, 3, backend, batch)
                run.assert_called_once_with(jobs, self.control, 3, backend=backend, batch=batch,
                                            timeout_s=self.sweep.BATCH_DECK_TIMEOUT_S)

    def test_smoke_keeps_its_twenty_deck_identities(self):
        points = ("ss_-40c_2.97v", "ff_125c_3.63v")
        part_a = {f"d_schematic__{bias}__{point}" for bias in ("stress", "nominal") for point in points}
        part_b = {f"d_schematic__stress__{point}__{width}" for point in points for width in WIDTHS}
        self.run_main("--smoke", score=slowest_at_ss)
        self.assertEqual({p.stem for p in self.decks.glob("d_*.spice")}, part_a | part_b)
        self.assertEqual({p.stem for p in self.logs.glob("d_*.log")}, part_a | part_b)
        requests = self.fake_requests()
        self.assertEqual(self.sizes(requests), {1: 20})       # every smoke deck differs: 20 jobs, as before
        self.assertEqual({r["options"]["timeout_s"] for r in requests}, {120})
        for name in part_a | part_b:
            for kind in ("request", "report"):
                self.assertTrue((self.logs / f"klt-{name}.{kind}.json").is_file(), name)
        self.assertIn("SMOKE RUN", (self.control / "dwell_results.md").read_text())
        outs = runner.replay_decks([(n, (self.decks / f"{n}.spice").read_text()) for n in sorted(part_a | part_b)],
                                   self.control, klt_batch.BatchConfig(self.pdk, self.control / "batch"),
                                   timeout_s=120)
        self.assertTrue(all(out.ok for out in outs), [out.message for out in outs])
        self.assertEqual(len({out.job_id for out in outs}), 20)

    def test_full_grid_packs_part_a_and_keeps_the_adaptive_ladder(self):
        stdout = self.run_main(score=slowest_at_ss)
        part_a = [name for name, _ in self.part_a()]
        part_b = {f"d_{variant}__stress__{point}__{width}"
                  for variant, _ in self.sweep.VARIANTS for point in LADDER_POINTS for width in WIDTHS}
        self.assertEqual({p.stem for p in self.decks.glob("d_*.spice")}, set(part_a) | part_b)
        self.assertEqual({p.stem for p in self.logs.glob("d_*.log")}, set(part_a) | part_b)
        requests = self.fake_requests()
        self.assertEqual(self.sizes(requests), {9: 36, 1: 48})  # Part A in 36 jobs of nine; Part B one apiece
        self.assertEqual({r["options"]["timeout_s"] for r in requests}, {120})

        table = (self.control / "dwell_results.md").read_text()
        self.assertNotIn("SMOKE RUN", table)
        # the three slowest stress crossings per netlist -- not the first three points in grid order
        for variant, _ in self.sweep.VARIANTS:
            for point in LADDER_POINTS:
                self.assertIn(f"| `{variant}` | `{point}` | 30.40 µs |", table)
        self.assertIn("slowest crossing at the stress bias: 30.400 us -> T_dip,min(new) = 35 us", stdout)

        # read back: 324 deck names on 36 jobs, nine decks to a job, each with its own corner's log
        cfg = klt_batch.BatchConfig(self.pdk, self.control / "batch")
        outs = runner.replay_decks(self.part_a(), self.control, cfg, timeout_s=120)
        self.assertEqual([out.unit.key for out in outs], part_a)
        self.assertTrue(all(out.ok for out in outs), [out.message for out in outs if not out.ok][:3])
        jobs_of = Counter(out.job_id for out in outs)
        self.assertEqual(len(jobs_of), 36)
        self.assertEqual(set(jobs_of.values()), {9})
        for out in outs:
            self.assertEqual(runner.parse_bare_measurements(out.text()),
                             runner.parse_bare_measurements(
                                 (self.logs / f"{out.unit.key}.log").read_text(errors="replace")))
            self.assertEqual(out.report_path.read_bytes(),
                             (self.control / "batch" / out.job_id / "report.json").read_bytes())
        ladder = [(p.stem, p.read_text()) for p in sorted(self.decks.glob("d_*us.spice"))]
        outs = runner.replay_decks(ladder, self.control, cfg, timeout_s=120)
        self.assertEqual({out.unit.key for out in outs}, part_b)
        self.assertEqual(len({out.job_id for out in outs}), 48)


if __name__ == "__main__":
    unittest.main()
