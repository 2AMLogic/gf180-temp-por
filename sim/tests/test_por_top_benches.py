"""The reset-only benches ``sim/por-top-*/`` against their siblings (#835).

Each bench on ``por_top`` repeats one that runs on ``temp_por_top``, so that
the two records can be compared check by check. That only holds while the two
decks stay the same apart from the DUT. These tests pin what may differ.

No PDK, no ngspice: they read the committed testbench files.

    python3 -m unittest discover -s sim/tests -t sim/tests -v
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from build_tb import FRAGMENTS  # noqa: E402
from harness import montecarlo, runner, testbench  # noqa: E402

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


def deck_lines(slug: str) -> list[str]:
    text = (SIM_DIR / slug / "testbench" / "stimulus.spice").read_text()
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
        for n, rate in enumerate(RATES, start=1):
            rail = f"v(vddr{n})"
            held = (f"v(resetnr{n})*(({rail} lt 2.47) or (v(xr{n}.xpor.trip) lt 0.3*{rail})"
                    f" or (v(xr{n}.xpor.pgdg) lt 0.3*{rail}))")
            want["measure"][f"floor_ratio_{rate}"] = (
                f"maximum({held}*(v(vddr{n}) gt 1e-3)/(v(vddr{n})+1e-9))")
            want["measure"][f"floor_mv_{rate}"] = f"maximum({held})*1e3"
            checks[f"floor_ratio_{rate}"] = {"max": 0.1}
            checks[f"floor_mv_{rate}"] = {"max": 300.0}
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
            self.assertEqual(tb.netlist_sha256, testbench.load(sibling).netlist_sha256)
        self.assertEqual((paired / paired_manifest["netlist"]).read_bytes(),
                         (sibling / "testbench" / manifest("por-ramp-rate")["netlist"]).read_bytes())

    def test_each_bench_runs_por_top_alone(self):
        for slug in SIBLINGS:
            with self.subTest(slug=slug):
                self.assertEqual(FRAGMENTS[slug][1], ("por_top",))

    def test_the_deck_is_the_siblings_without_the_sensor_pads(self):
        for slug, sibling in SIBLINGS.items():
            with self.subTest(slug=slug):
                want = [_DUT.sub(r"\1 \2 por_top", line) for line in deck_lines(sibling)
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

    def test_floor_cutoff_excludes_release_on_both_tops(self):
        logs = runner.read_bare_logs(SIM_DIR / "por-top-ramp-rate" / "control")
        self.assertEqual(set(logs), {"por_top", "temp_por_top"})
        for top, m in logs.items():
            with self.subTest(top=top):
                self.assertLess(0.4, m["trip_at_switch"])
                self.assertLess(m["trip_at_switch"], 0.5)
                self.assertEqual(m["ratio_3"], m["ratio_4"])
                self.assertEqual(m["mv_3"], m["mv_4"])
                self.assertLess(m["ratio_3"], 0.1)
                self.assertGreater(m["ratio_5"], 0.1)

    def test_glitch_recovery_straddles_the_sample(self):
        logs = runner.read_bare_logs(SIM_DIR / "por-top-glitch" / "control")
        original, reset_only = logs["temp_por_top"], logs["por_top"]
        self.assertEqual(original["depth"], reset_only["depth"])
        self.assertEqual(original["pre"], reset_only["pre"])
        self.assertLess(reset_only["tim_min"], original["tim_min"])
        self.assertLess(original["recovery"], 0.0255)
        self.assertGreater(reset_only["recovery"], 0.0255)
        for m in logs.values():
            self.assertEqual(m["recovery"], m["last_rise"])
            self.assertGreaterEqual(m["final_v"], 2.8)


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
