"""The reset-only benches ``sim/por-top-*/`` against their siblings (#835).

Each bench on ``por_top`` repeats one that runs on ``temp_por_top``, so that
the two records can be compared check by check. That only holds while the two
decks stay the same apart from the DUT. These tests pin what may differ.

The fault-injection test uses ngspice with independent sources. The file
comparisons also run on hosts without ngspice. Neither needs a PDK.

    python3 -m unittest discover -s sim/tests -t sim/tests -v
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import sys
import unittest
from dataclasses import replace
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from build_tb import FRAGMENTS, MATCHED_BENCHES  # noqa: E402
import por_top_compare as compare  # noqa: E402
from testutil import fake_pdk, published  # noqa: E402
from harness import corners, evidence_store, klt_batch, montecarlo, report, runner, testbench  # noqa: E402

SIBLINGS = {
    "por-top-vth": "por-vth",
    "por-top-ramp-rate": "por-ramp-rate",
    "por-top-brownout": "por-brownout",
    "por-top-brownout-slew": "por-brownout-slew",
    "por-top-brownout-spurious": "por-brownout-spurious",
    "por-top-glitch": "por-glitch",
    "por-top-release": "temp-por-top-release",
}
#: Not a copy of a sibling: it wires the three cells itself.
IBIAS_BENCH = "por-top-ibias-sharing"

SAME_KEYS = ("nominal_supply_v", "supply_tolerance", "temperatures_c", "corners",
             "options", "params", "analyses", "measure")
SENSOR_MEASURES = {"vptat_asserted_mv", "vptat_released_v", "vctat_released_v"}
SENSOR_CARDS = {"vptat_pre", "vptat_post", "vctat_post"}
RATES = ("1vs", "10vs", "100kvs", "1mvs")

_PAD_LOAD = re.compile(r"(Cpp|Cpc|Rlp|Rlc)\w* [pc]tat\w* 0 1[pT]")
_DUT = re.compile(r"(x\w+ vdd\w* 0) ptat\w* ctat\w* (resetn\w*) temp_por_top")


def deck_lines(slug: str, directory: str = "testbench") -> list[str]:
    text = (SIM_DIR / slug / directory / "stimulus.spice").read_text()
    return [line for line in text.splitlines() if line.strip() and not line.startswith("*")]


def manifest(slug: str) -> dict:
    return json.loads((SIM_DIR / slug / "testbench" / "tb.json").read_text())


def limits(checks: dict) -> dict:
    return {name: {k: v for k, v in check.items() if k != "description"}
            for name, check in checks.items()}


def expected_from_sibling(sibling: str) -> dict:
    """The sibling's manifest with the declared differences applied."""
    want = manifest(sibling)
    checks = limits(want["checks"])
    if sibling == "temp-por-top-release":
        want["analyses"] = [a for a in want["analyses"]
                            if a.split()[0] != "meas" or a.split()[2] not in SENSOR_CARDS]
        for name in SENSOR_MEASURES:
            del want["measure"][name], checks[name]
        checks["iq_por_ua"] = {"max": 3.0, "exclusive_max": True}  # DR-018; the sibling holds the withdrawn 1.0
    if sibling == "por-ramp-rate":
        want["options"] += ["trtol=0.5", "chgtol=1e-19"]
        want["analyses"][0] = "tran 2m 3.7 0 200u"
        for n, rate in enumerate(RATES, start=1):
            rail = f"v(vddr{n})"
            raw, bias = f"v(xr{n}.por_raw)", f"v(xr{n}.bias_ok)"
            want["analyses"] += [
                f"let qual{n} = ({bias}+{raw}-abs({bias}-{raw})-{rail})/2",
                f"meas tran tqual{n} when qual{n}=0 rise=last",
            ]
            want["measure"][f"hold_{rate}_ms"] = f"(trel{n}-tqual{n})*1e3"
            checks[f"hold_{rate}_ms"] = {"min": 1.0}
        for n, rate in enumerate(RATES, start=1):
            rail, pad = f"v(vddr{n})", f"v(resetnr{n})"
            want["analyses"] += [
                f"let cmd{n} = v(xr{n}.xpor.rstb)-0.5*{rail}",
                f"meas tran swrail{n} find {rail} when cmd{n}=0 fall=last",
                f"let before{n} = maximum(time*(({rail} lt 2.47) or (cmd{n} ge 0))) + 0*swrail{n}",
                f"let after{n} = minimum(time+(time le before{n})*maximum(time))",
                f"let held{n} = (time le after{n})",
            ]
            want["measure"][f"held_max_{rate}_mv"] = f"maximum({pad}*held{n})*1e3"
            want["measure"][f"held_excess_{rate}_v"] = f"maximum(({pad}-0.1*{rail})*held{n})"
            want["measure"][f"switch_rail_{rate}_v"] = f"swrail{n}"
            want["measure"][f"edge_step_{rate}_ns"] = f"(after{n}-before{n})*1e9"
            checks[f"held_max_{rate}_mv"] = {"max": 300.0}
            checks[f"held_excess_{rate}_v"] = {"max": 1e-8}
    if sibling == "por-brownout-slew":
        want["analyses"][0] = "tran 20u 55m"
        want["analyses"] += [
            "let qual = (v(xdut.bias_ok)+v(xdut.por_raw)-abs(v(xdut.bias_ok)-v(xdut.por_raw))-v(vdd))/2",
            "meas tran tqual_recovery when qual=0 rise=last td=20m",
            "meas tran trel_recovery when v(resetn)=1.0 rise=1 td=20m",
        ]
        want["measure"]["hold_recovery_ms"] = "(trel_recovery-tqual_recovery)*1e3"
        checks["hold_recovery_ms"] = {"min": 1.0}
    want["checks"] = checks
    return want


class SiblingTests(unittest.TestCase):
    def test_every_reset_only_bench_is_covered_here(self):
        slugs = {s for s in FRAGMENTS if s.startswith("por-top-")}
        self.assertEqual(slugs, {*SIBLINGS, IBIAS_BENCH})

    def test_ramp_floor_comparison_uses_the_same_manifest_on_the_five_port_deck(self):
        sibling = SIM_DIR / "por-ramp-rate"
        paired = sibling / "testbench-floor"
        paired_manifest = json.loads((paired / "tb.json").read_text())
        self.assertEqual(paired_manifest, manifest("por-top-ramp-rate"))
        for path in (paired, paired / "tb.json"):
            tb = testbench.load(path)
            self.assertEqual(tb.experiment, "por-ramp-rate")
            self.assertEqual(tb.netlist, (paired / paired_manifest["netlist"]).resolve())

    def test_matched_recovery_stays_at_230_after_ladder_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sim = root / "sim"
            slug = "por-brownout-slew"
            for bench in (slug, "por-top-brownout-slew"):
                shutil.copytree(SIM_DIR / bench, sim / bench, symlinks=True,
                                ignore=shutil.ignore_patterns("records", "control", "__pycache__"))
            shutil.copy(SIM_DIR / "build_tb.py", sim)
            for source in ("design/netlist", "layout/postlayout"):
                (root / source).mkdir(parents=True)
                shutil.copy(SIM_DIR.parent / source / "temp_por_top.spice", root / source)

            subprocess.run([sys.executable, sim / slug / "testbench/gen_rung.py",
                            "--slew-mvus", "2.31", "--label", "probe"], check=True, capture_output=True)
            subprocess.run([sys.executable, sim / "build_tb.py", slug], check=True, capture_output=True)
            baseline = testbench.load(sim / slug)
            self.assertIn(".param slew_mvus = 2.31\n", baseline.netlist.read_text())
            tb = testbench.load(sim / slug / "testbench-hold")
            variant = testbench.load(sim / "por-top-brownout-slew")
            self.assertEqual(tb.experiment, slug)
            self.assertEqual(tb.manifest_sha256, variant.manifest_sha256)
            self.assertIn("2.30 mV/us", tb.claim)
            pdk = fake_pdk(root / "pdk")
            points = corners.build_grid([corners.CORNERS["tt"]], [27], [3.3])
            batch = klt_batch.BatchConfig(pdk, root / "requests")
            request, = runner.stage_batch_grid(tb, pdk, points, root / "decks", batch)
            body = request.path.with_name(request.request["netlist"]).read_text()
            include, = re.findall(r'^\.include "([^"]+)"', body, re.M)
            fragment = (request.path.parent / include).resolve()
            self.assertEqual(fragment, tb.netlist)
            deck = fragment.read_text()
            self.assertEqual(re.findall(r"^\.param slew_mvus = (\S+)", deck, re.M), ["2.3"])
            self.assertIn("xdut vdd 0 ptat ctat resetn temp_por_top", deck)

    def test_all_ramps_resolve_the_first_millivolt_without_changing_slope(self):
        for slug, directory in (("por-top-ramp-rate", "testbench"), ("por-ramp-rate", "testbench-floor")):
            deck = "\n".join(deck_lines(slug, directory)).replace("\n+ ", " ")
            for n, slope in enumerate((1, 10, 1e5, 1e6), start=1):
                with self.subTest(slug=slug, slope=slope):
                    card = next(line for line in deck.splitlines() if line.startswith(f"vr{n} "))
                    knots = card.split("PWL(")[1].split("{")[0].split()
                    times, volts = list(map(float, knots[::2])), list(map(float, knots[1::2]))
                    self.assertEqual((times[0], volts[0], volts[-1]), (0, 0, 0.001))
                    for t, v in zip(times, volts):
                        self.assertAlmostEqual(t*slope, v)
                    for low, high in zip(volts, volts[1:]):
                        self.assertGreater(high, low)
                        self.assertLessEqual(high-low, 0.0001 + 1e-15)

    def test_each_bench_runs_por_top_alone(self):
        for slug in SIBLINGS:
            with self.subTest(slug=slug):
                self.assertEqual(FRAGMENTS[slug][1], ("por_top",))

    def test_the_deck_is_the_siblings_without_the_sensor_pads(self):
        for slug, sibling in SIBLINGS.items():
            with self.subTest(slug=slug):
                directory = MATCHED_BENCHES[sibling][0] if sibling in MATCHED_BENCHES else "testbench"
                want = [_DUT.sub(r"\1 \2 por_top", line) for line in deck_lines(sibling, directory)
                        if not _PAD_LOAD.fullmatch(line)]
                self.assertEqual(deck_lines(slug), want)
                self.assertNotIn("temp_por_top", "\n".join(want))

    def test_the_analysis_and_limits_are_the_siblings(self):
        for slug, sibling in SIBLINGS.items():
            want, got = expected_from_sibling(sibling), manifest(slug)
            for key in SAME_KEYS:
                with self.subTest(slug=slug, key=key):
                    self.assertEqual(got.get(key), want.get(key))
            with self.subTest(slug=slug, key="checks"):
                self.assertEqual(limits(got["checks"]), want["checks"])


class QualificationRecordTests(unittest.TestCase):
    def test_all_cited_hold_and_floor_bounds_pass_over_both_grids(self):
        ramp_limits = {}
        for rate in RATES:
            ramp_limits[f"hold_{rate}_ms"] = {"min": 1}
            ramp_limits[f"held_max_{rate}_mv"] = {"max": 300}
            ramp_limits[f"held_excess_{rate}_v"] = {"max": 1e-8}
        startup_limit = {"hold_startup_ms": {"min": 1}}
        recovery_limit = {"hold_recovery_ms": {"min": 1}}
        matched = "20261231-112146-6a5e7f9"
        for slug, record_id, bounds in (
            ("por-top-ramp-rate", matched, ramp_limits),
            ("por-ramp-rate", "20261231-115956-5b825b4", ramp_limits),
            ("por-top-release", matched, startup_limit),
            ("temp-por-top-release", matched, startup_limit),
            ("por-top-brownout-slew", matched, recovery_limit),
            ("por-brownout-slew", matched, recovery_limit),
        ):
            with self.subTest(slug=slug):
                path = SIM_DIR / slug / "records" / f"{record_id}.md"
                record = compare.read_record(path)
                recorded = limits(compare.recorded_checks(path.read_text()))
                self.assertTrue(record.verified)
                self.assertEqual(len(record.points), 81)
                for name, check in bounds.items():
                    self.assertEqual(recorded[name], check)
                    misses = [c for c in record.points if record.grade(c, name, check) is not True]
                    self.assertEqual(misses, [], name)

    def test_published_corrections_cite_and_resolve_to_their_source_artifacts(self):
        for slug, correction, source in (
            ("por-brownout", "124239", "050537"),
            ("por-brownout-spurious", "124252", "050538"),
            ("por-top-brownout", "124224", "043722"),
            ("por-top-brownout-spurious", "124245", "043722"),
        ):
            with self.subTest(slug=slug):
                corrected_id = f"20261231-{correction}-2b7ab6c"
                source_id = f"20261231-{source}-179120c"
                root = SIM_DIR.parent
                manifest = evidence_store.manifest_relpath(slug, source_id).as_posix()
                self.assertEqual(runner.raw_logs_for(SIM_DIR / slug / "corners", corrected_id),
                                 runner.RawLogs(manifest, stored=True))
                self.assertEqual(evidence_store.corner_log_manifest(root, slug, corrected_id),
                                 evidence_store.corner_log_manifest(root, slug, source_id))


@unittest.skipUnless(shutil.which("ngspice"), "requires ngspice, no PDK")
class QualificationTests(unittest.TestCase):
    def test_glitch_recovery_times_the_final_rise_after_a_brief_rebound(self):
        tb = testbench.load(SIM_DIR / "por-top-glitch")
        # RESETn briefly follows the returning rail, then stays low through
        # the 25.5 ms sample and the end of the original 26 ms transient.
        lines = [
            "Glitch with a late release",
            "Vrail vdd 0 PWL(0 3.3 20m 3.3 20.0001m 0.2 20.0002m 0.2 20.0003m 3.3)",
            "Vrst resetn 0 PWL(0 3.3 20m 3.3 20.0001m 0.2 20.0002m 0.2",
            "+ 20.0003m 3.3 20.02m 0 29m 0 29.033m 3.3)",
            ".subckt por_probe rail",
            "Eraw por_raw 0 rail 0 1",
            ".ends",
            "Xdut vdd por_probe",
        ]
        cards = list(tb.analyses)
        for name, expr in tb.measure.items():
            cards.extend([f"let m_{name} = {expr}", f"print m_{name}"])
        with tempfile.TemporaryDirectory() as tmp:
            deck = Path(tmp) / "rebound.spice"
            deck.write_text("\n".join(lines + runner.deck_control_block(cards)))
            run = subprocess.run(["ngspice", "-b", deck.name], cwd=tmp, capture_output=True,
                                 text=True, check=True)
        values = runner.parse_measurements(run.stdout + "\n" + run.stderr)
        self.assertAlmostEqual(values["resetn_recovery_ms"], 29.028 - 20.0003, places=4)
        self.assertEqual(values["resetn_post_glitch_v"], 0)
        self.assertEqual(values["resetn_min_after_glitch_v"], 0)
        self.assertEqual(values["resetn_final_v"], 3.3)

    def test_missing_nand_switch_leaves_a_required_measurement_unresolved(self):
        tb = testbench.load(SIM_DIR / "por-top-ramp-rate")
        peak, excess = "held_max_1vs_mv", "held_excess_1vs_v"
        switch, step = "switch_rail_1vs_v", "edge_step_1vs_ns"
        independent = "resetn_at_1v_1vs_mv"
        measure = {k: tb.measure[k] for k in (peak, excess, switch, step, independent)}
        tb = replace(tb, measure=measure, checks={k: tb.checks[k] for k in (peak, excess)})
        cards = ["tran 10u 1m", "meas tran rst1_at1v find v(resetnr1) when v(vddr1)=1 rise=1"]
        cards += [a for a in tb.analyses if a.startswith(
            ("let cmd1 ", "meas tran swrail1 ", "let before1 ", "let after1 ", "let held1 "))]
        for name, expression in tb.measure.items():
            cards += [f"let m_{name} = {expression}", f"print m_{name}"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            known = {}
            for rstb in ("PWL(0 0 0.4m 3.3 0.5m 3.3 0.6m 0)", "3.3", "0"):
                deck = root / "fixture.spice"
                lines = ["Synthetic release NAND output", "vr vddr1 0 PWL(0 0 0.4m 3.3)",
                         "vp resetnr1 0 PWL(0 0 0.8m 0 0.81m 0.4 1m 0.4)",
                         "xr1 vddr1 wrapper", ".subckt wrapper rail", "xpor rail gate",
                         ".ends", ".subckt gate rail", f"vc rstb 0 {rstb}", ".ends"]
                deck.write_text("\n".join(lines + runner.deck_control_block(cards) + [""]))
                run = subprocess.run(["ngspice", "-b", deck.name], cwd=tmp, text=True,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True)
                readings = runner.parse_measurements(run.stdout)
                if rstb.startswith("PWL"):
                    self.assertEqual(set(readings), set(measure))
                    self.assertAlmostEqual(readings[switch], 3.3)
                    self.assertEqual(readings[peak], 0)
                    known = readings
                else:
                    self.assertEqual(readings, {independent: 0.0}, rstb)

            # One verified measurement-error result among 80 completed points.
            # Exercise the batch partial-reading path and the actual record renderer.
            points = tb.required_grid()
            unit = klt_batch.DeckUnit("fixture", "fixture", deck.read_text(), root / "fixture.log")
            partial = klt_batch.UnitOutcome(unit, "error",
                message="klt corner status 'error' [derived_input_unavailable, measurement]",
                values={f"m_{k}": v for k, v in readings.items()},
                report_path=root / "report.json", missing_measurements_only=True)
            results = [runner.PointResult(p, "ok", known) for p in points]
            results[-1] = runner._unit_result(tb, points[-1], partial, stepped=True)
            pdk = fake_pdk(root / "pdk")
            (pdk.path / "SOURCES").write_text("open_pdks " + "a"*40 + "\n")
            rec = report.build_record(tb, pdk, points, results, "fixture", root,
                                      "20260101-000000-aaaaaaa", "", 0)
            path = root / "fixture.md"
            path.write_text(report.render_record(published(rec, tb.experiment), tb.experiment))
            parsed = compare.read_record(path)
            for name in (peak, excess):
                grades = {c: parsed.grade(c, name, tb.checks[name]) for c in parsed.points}
                self.assertEqual(compare.side(parsed, name, grades), "80/81: 0 to 0")
                self.assertNotIn(name, parsed.points[points[-1].corner_id])
            self.assertEqual(parsed.points[points[-1].corner_id], {independent: 0.0})
            # A record made with the earlier mask could retain spurious zeros
            # beside its missing release crossing.
            legacy = path.read_text().replace(
                f"`{points[-1].corner_id}` | n/a | n/a | n/a | n/a |",
                f"`{points[-1].corner_id}` | 0 | 0 | n/a | 12 |")
            self.assertNotEqual(legacy, path.read_text())
            path.write_text(legacy.replace(report.POINT_PRECISION_NOTE, ""))
            self.assertEqual(compare.read_record(path).points[points[-1].corner_id],
                             {independent: 0.0})

    def test_short_hold_and_floor_faults_before_release(self):
        # Both conditions become true, one drops out, then the other is last
        # to qualify. A 25 ms power-on clock or a first-crossing clock passes
        # incorrectly. The first pad fault is below 1 mV. The second is
        # above 2.47 V with both NAND inputs already high, before RSTB falls.
        ramp = manifest("por-top-ramp-rate")
        recovery = manifest("por-top-brownout-slew")
        late = "PWL(0 0 10m 0 10.001m 3.3 22m 3.3 22.001m 0 25m 0 25.001m 3.3)"
        early = "PWL(0 0 5m 0 5.001m 3.3 21m 3.3 21.001m 0 23m 0 23.001m 3.3)"
        for bias, raw, fault in ((late, early, ""), (early, late, "24m 0 24.1m 0.41 24.9m 0.41 25m 0")):
            with self.subTest(bias_last=bias == late), tempfile.TemporaryDirectory() as tmp:
                lines = [
                    "Synthetic bias, decision and pad waveforms",
                    "vrail vddr1 0 PWL(0 0 1m 0.0005 2m 0.0005 4m 3.3)",
                    f"vpad resetnr1 0 PWL(0 0 1m 0.00025 1.5m 0.00025 2m 0 {fault} 25.5m 0 25.501m 3.3)",
                    "xr1 vddr1 fixture", "xdut vddr1 fixture",
                    ".subckt fixture rail", f"vb bias_ok 0 {bias}", f"vr por_raw 0 {raw}",
                    "xpor rail gate", ".ends", ".subckt gate rail",
                    "et trip 0 rail 0 1", "ep pgdg 0 rail 0 1",
                    "vc rstb 0 PWL(0 0 4m 3.3 25.4m 3.3 25.401m 0)", ".ends",
                    "ev vdd 0 vddr1 0 1",
                    "vregen resetn 0 PWL(0 0 12m 0 12.001m 3.3 21m 3.3 21.001m 0 25.5m 0 25.501m 3.3)",
                ]
                cards = ["tran 10u 30m"]
                cards += [a for a in ramp["analyses"] if a.startswith(
                    ("let qual1 ", "meas tran tqual1 ", "meas tran trel1 ",
                     "let cmd1 ", "meas tran swrail1 ", "let before1 ", "let after1 ", "let held1 "))]
                cards += [a for a in recovery["analyses"] if a.startswith(
                    ("let qual ", "meas tran tqual_recovery ", "meas tran trel_recovery "))]
                for name, expr in {
                    "startup": ramp["measure"]["hold_1vs_ms"],
                    "recovered": recovery["measure"]["hold_recovery_ms"],
                    "excess": ramp["measure"]["held_excess_1vs_v"],
                    "peak_mv": ramp["measure"]["held_max_1vs_mv"],
                }.items():
                    cards += [f"let {name} = {expr}", f"print {name}"]
                deck = Path(tmp) / "fixture.spice"
                deck.write_text("\n".join(lines + runner.deck_control_block(cards) + [""]))
                run = subprocess.run(["ngspice", "-b", deck.name], cwd=tmp, text=True,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True)
                readings = runner.parse_bare_measurements(run.stdout)
                for name in ("startup", "recovered"):
                    self.assertAlmostEqual(readings[name], 0.5, delta=0.002)
                self.assertAlmostEqual(readings["peak_mv"], 410 if fault else 0.25, delta=1e-6)
                self.assertAlmostEqual(readings["excess"], 0.08 if fault else 0.0002, delta=1e-8)


class ThresholdMismatchTests(unittest.TestCase):
    """Keep the mismatch campaign on the same assembled DUT and spec windows."""

    def test_mismatch_uses_the_reset_only_threshold_deck(self):
        grid = testbench.load(SIM_DIR / "por-top-vth")
        mc = testbench.load(SIM_DIR / "por-top-vth-mc")
        self.assertEqual(mc.netlist.resolve(), grid.netlist.resolve())
        self.assertEqual(mc.params, grid.params)
        self.assertEqual(mc.options, grid.options)
        self.assertEqual(mc.analyses, grid.analyses)
        self.assertEqual(mc.measure, grid.measure)
        self.assertEqual(mc.checks, grid.checks)
        self.assertEqual(mc.checks["rise_chatter_guard_ms"]["min"], 16.0)
        self.assertEqual(mc.checks["fall_chatter_guard_ms"]["min"], 16.0)

    def test_mismatch_covers_all_five_binding_points(self):
        mc = testbench.load(SIM_DIR / "por-top-vth-mc")
        reference = testbench.load(SIM_DIR / "por-threshold-mc")
        points = montecarlo.load_binding_points(mc)
        self.assertEqual(len(points), 5)
        self.assertEqual(points, montecarlo.load_binding_points(reference))
        self.assertGreaterEqual(mc.mc["n"], 500)


class PairedControlTests(unittest.TestCase):
    """Check the diagnoses against the raw logs, without rerunning ngspice."""

    def test_shallow_dip_reaches_valid_low_before_the_threshold(self):
        logs = runner.read_bare_logs(SIM_DIR / "por-top-brownout-slew" / "control")
        self.assertEqual(set(logs), {"tt_27c_3.30v", "res_ss_125c_2.97v"})
        for corner, m in logs.items():
            with self.subTest(corner=corner):
                self.assertGreaterEqual(m["pre"], 2.8)
                self.assertAlmostEqual(m["valley"], 2.219)
                self.assertAlmostEqual(m["below_us"], 30.0)
                self.assertLess(m["valid_low"], m["entry"])
                self.assertLessEqual(m["max_margin"], 0)
                self.assertGreaterEqual(m["final_v"], 2.8)

    def test_floor_control_resolves_all_four_release_edges_on_both_tops(self):
        logs = runner.read_bare_logs(SIM_DIR / "por-top-ramp-rate" / "control")
        self.assertEqual(set(logs), {"por_top", "temp_por_top"})
        for top, m in logs.items():
            for rate in RATES:
                with self.subTest(top=top, rate=rate):
                    self.assertGreater(m[f"edge_step_{rate}_ns"], 0)
                    self.assertLessEqual(m[f"held_max_{rate}_mv"], 300)
                    self.assertLessEqual(m[f"held_excess_{rate}_v"], 1e-8)

    def test_glitch_recovery_straddles_the_sample(self):
        logs = runner.read_bare_logs(SIM_DIR / "por-top-glitch" / "control")
        original, reset_only = logs["temp_por_top"], logs["por_top"]
        self.assertEqual(original["depth"], reset_only["depth"])
        self.assertEqual(original["pre"], reset_only["pre"])
        self.assertLess(reset_only["tim_min"], original["tim_min"])
        self.assertLess(original["recovery"], 0.0255)
        self.assertGreater(reset_only["recovery"], 0.0255)
        for m in (original, reset_only):
            self.assertEqual(m["recovery"], m["last_rise"])
            self.assertGreaterEqual(m["final_v"], 2.8)

    def test_three_pad_depth_bracket_at_the_two_dr017_points(self):
        logs = runner.read_bare_logs(SIM_DIR / "por-top-glitch" / "control", "depth_*.log")
        for point, rail in (("tt_27c_3.30v", 3.30), ("ss_125c_2.97v", 2.97)):
            for valley in (0.50, 0.65):
                with self.subTest(point=point, valley=valley):
                    m = logs[f"depth_{point}_{valley:.2f}v"]
                    self.assertGreaterEqual(m["pre"], 2.8)
                    self.assertAlmostEqual(m["valley_v"], valley)
                    self.assertAlmostEqual(m["final_rail"], rail)
                    self.assertEqual(m["post_min"] < 1.65, valley == 0.50)


class IbiasBenchTests(unittest.TestCase):
    """The bias bench wires the cells itself, so hold it to por_top's netlist."""

    @staticmethod
    def wiring(lines: list[str], alias: dict[str, str]) -> list[list[str]]:
        rows = []
        for line in lines:
            tokens = line.split()
            if tokens[0].startswith("x"):
                rows.append([alias.get(t, t) for t in tokens[1:]])
        return sorted(rows, key=lambda row: row[-1])

    def branch(self, suffix: str) -> list[list[str]]:
        lines = [l for l in deck_lines(IBIAS_BENCH)
                 if re.match(rf"(x|vib)\w+{suffix} ", l)]
        alias = {"vdd": "VDD", "0": "VSS", f"share{suffix}": "IBIAS",
                 f"vref{suffix}": "VREF", f"ok{suffix}": "BIAS_OK",
                 f"por_raw{suffix}": "POR_RAW", f"resetn{suffix}": "RESETn",
                 "por_gated": "POR_RAW"}
        for line in lines:  # a zero-volt ammeter joins its two nodes
            if line.startswith("v"):
                _, plus, minus, *value = line.split()
                self.assertEqual(value, ["dc", "0"], line)
                pin = plus if minus.startswith("share") else minus
                alias[pin] = "IBIAS"
        return self.wiring(lines, alias)

    def test_both_copies_are_wired_as_por_top(self):
        text = (SIM_DIR.parent / "design" / "netlist" / "por_top.spice").read_text()
        block = text.split(".subckt por_top", 1)[1].split(".ends", 1)[0]
        want = self.wiring([l for l in block.splitlines()[1:] if l.startswith("x")], {})
        self.assertEqual(len(want), 3)
        for suffix in "ab":
            with self.subTest(copy=suffix):
                self.assertEqual(self.branch(suffix), want)


if __name__ == "__main__":
    unittest.main()
