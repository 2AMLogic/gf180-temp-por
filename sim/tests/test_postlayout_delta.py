#!/usr/bin/env python3
"""Unit tests for sim/postlayout_delta.py (#83). No PDK, no ngspice.

The load-bearing property is the regression verdict: a check that PASSES on
the schematic-level record and FAILS on the post-layout one has to be
reported as `ok -> MISS`, because CLAUDE.md says such a row goes back to its
owning design issue rather than being absorbed. The other direction --
a miss the schematic record already carried -- must NOT be reported as a
post-layout regression, or every re-run of an already-failing row would
manufacture a false alarm.

    python3 -m unittest discover -s sim/tests -v
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

import postlayout_delta as pld  # noqa: E402
from harness import report  # noqa: E402

CHECKS = {"vout": {"min": 0.0, "max": 1.0}}
BUILD = "f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7"


def _points(values: dict[str, float]) -> dict[str, dict[str, float]]:
    return {corner_id: {"vout": v} for corner_id, v in values.items()}


GOOD = _points({"tt_27c_3.30v": 0.5, "ss_-40c_2.97v": 0.4, "ff_125c_3.63v": 0.6})
BAD = _points({"tt_27c_3.30v": 0.5, "ss_-40c_2.97v": 0.4, "ff_125c_3.63v": 1.7})


class ParasiticReadoutTests(unittest.TestCase):
    """layout/postlayout.py's star model, read back per net."""

    NETLIST = """\
* a post-layout netlist
.subckt cell VDD VSS OUT
X1 OUT__t0 NG__t0 VSS VSS nfet_03v3 L=1u W=1u
ROUT_t0 OUT__t0 OUT 120.5
ROUT_t1 OUT__t1 OUT 79.5
COUT OUT VSS 10e-15
RNG_t0 NG__t0 NG 10
CNG NG VSS 1e-15
Ccc__OUT__NG OUT NG 2e-16
Rvsubs_dctie VSS 0 1e+12
.ends
"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "cell.spice"
        self.path.write_text(self.NETLIST)

    def test_star_cards_are_summed_onto_the_schematic_net_name(self):
        nets = pld.parasitics_by_net(self.path)
        # The arms sum to the net's one lumped series resistance; the hub
        # carries its lumped C.
        self.assertAlmostEqual(nets["OUT"]["r_ohm"], 200.0)
        self.assertAlmostEqual(nets["OUT"]["c_f"], 10e-15)
        self.assertAlmostEqual(nets["NG"]["c_f"], 1e-15)

    def test_a_coupling_cap_is_counted_on_both_of_its_nets_and_not_on_ground(self):
        # The regression this reader exists to prevent went the other way: a
        # net's capacitance landing on the ground rail it returns to.
        nets = pld.parasitics_by_net(self.path)
        self.assertAlmostEqual(nets["OUT"]["c_coupling_f"], 2e-16)
        self.assertAlmostEqual(nets["NG"]["c_coupling_f"], 2e-16)
        self.assertNotIn("VSS", nets)

    def test_the_substrate_dc_tie_is_not_counted_as_interconnect(self):
        # 1 Tohm would swamp every real net's resistance.
        nets = pld.parasitics_by_net(self.path)
        self.assertEqual(sorted(nets), ["NG", "OUT"])
        self.assertLess(max(v["r_ohm"] for v in nets.values()), 1e6)
        kinds = [c.kind for c in pld.parasitic_cards(self.path)]
        self.assertEqual(kinds.count("substrate_tie"), 1)

    def test_device_cards_are_not_mistaken_for_parasitics(self):
        nets = pld.parasitics_by_net(self.path)
        self.assertEqual(sorted(nets), ["NG", "OUT"])

    def test_a_card_shape_this_reader_cannot_attribute_is_an_error(self):
        # Not a skip and not a guess: the pre-#314 dangling-stub card cannot be
        # attributed under the star model, and reading it as if it could is
        # exactly how a model change silently moved a cell's whole capacitance.
        path = Path(self.tmp.name) / "stub.spice"
        path.write_text(
            ".subckt cell VSS OUT\nR_1 OUT OUT__par 120.5\n.ends\n"
        )
        with self.assertRaises(pld.ParasiticCardError):
            pld.parasitics_by_net(path)

    def test_the_repo_netlist_totals_match_the_audit(self):
        """The per-net readout has to reproduce the extraction's own totals.

        Read out of `layout/postlayout/audit.json` rather than transcribed, so
        a regenerated extraction moves both sides together -- and a reader that
        attributed a net's load to the wrong net would fail here even though
        every individual number still looked plausible.
        """
        cell = "temp_core"
        netlist = SIM_DIR.parent / "layout" / "postlayout" / f"{cell}.spice"
        audit = SIM_DIR.parent / "layout" / "postlayout" / "audit.json"
        if not netlist.is_file() or not audit.is_file():  # pragma: no cover
            self.skipTest(f"layout/postlayout/{cell}.spice not present")
        recorded = next(
            entry["coverage"]
            for entry in json.loads(audit.read_text())["cells"]
            if entry["cell"] == cell
        )
        nets = pld.parasitics_by_net(netlist)
        self.assertAlmostEqual(
            sum(v["c_f"] for v in nets.values()) * 1e15,
            recorded["total_capacitance_ff"],
            places=3,
        )
        self.assertAlmostEqual(
            sum(v["r_ohm"] for v in nets.values()),
            recorded["total_resistance_ohm"],
            places=3,
        )
        # Each coupling capacitor loads two nets, so it is counted twice.
        self.assertAlmostEqual(
            sum(v["c_coupling_f"] for v in nets.values()) * 1e15,
            2 * recorded["coupling_capacitance_ff"],
            places=3,
        )


class VerdictTransitionTests(unittest.TestCase):
    def _transition(self, schematic, extracted) -> str:
        rows = pld.compare(schematic, extracted, CHECKS)["rows"]
        return next(r["transition"] for r in rows if r["measurement"] == "vout")

    def test_a_check_that_still_passes_is_not_a_regression(self):
        self.assertEqual(self._transition(GOOD, GOOD), "ok -> ok")

    def test_a_check_that_starts_failing_post_layout_is_a_regression(self):
        self.assertEqual(self._transition(GOOD, BAD), "ok -> MISS")

    def test_a_miss_the_schematic_record_already_carried_is_not_a_regression(self):
        self.assertEqual(self._transition(BAD, BAD), "MISS -> MISS")

    def test_a_miss_the_extraction_removes_is_reported_as_an_improvement(self):
        self.assertEqual(self._transition(BAD, GOOD), "MISS -> ok")

    def test_the_worst_per_corner_delta_names_its_corner(self):
        rows = pld.compare(GOOD, BAD, CHECKS)["rows"]
        row = next(r for r in rows if r["measurement"] == "vout")
        self.assertAlmostEqual(row["worst_delta"], 1.1)
        self.assertEqual(row["worst_delta_at"], "ff_125c_3.63v")

    def test_only_corners_present_in_both_records_are_compared(self):
        extra = dict(GOOD)
        extra["bjt_ss_27c_3.30v"] = {"vout": 0.55}
        delta = pld.compare(GOOD, extra, CHECKS)
        self.assertEqual(len(delta["shared_corners"]), 3)
        self.assertEqual(delta["extracted_only"], ["bjt_ss_27c_3.30v"])
        self.assertEqual(delta["schematic_only"], [])
        self.assertEqual(delta["rows"][0]["transition"], "incomplete -> ok")

    def test_a_missing_reading_cannot_turn_a_miss_into_a_pass(self):
        partial = {**GOOD, "ff_125c_3.63v": {}}
        self.assertEqual(self._transition(BAD, partial), "MISS -> incomplete")
        self.assertEqual(self._transition(GOOD, {}), "ok -> incomplete")

    def test_disjoint_readings_have_no_delta(self):
        before = _points({"tt_27c_3.30v": 0.5})
        after = _points({"ss_-40c_2.97v": 0.4})
        row, = pld.compare(before, after, CHECKS)["rows"]
        self.assertEqual(row["paired"], 0)
        self.assertIsNone(row["worst_delta"])
        self.assertEqual(row["transition"], "incomplete -> incomplete")

    def test_same_reduced_grid_cannot_decide_a_spread_check(self):
        checks = {"vout": {"min_spread_pct": 50}}
        required = set(GOOD) | {"bjt_ss_27c_3.30v"}
        row, = pld.compare(GOOD, GOOD, checks, required)["rows"]
        self.assertEqual(row["transition"], "incomplete -> incomplete")


class PartialReadingTests(unittest.TestCase):
    def test_logs_without_a_record_do_not_establish_engine_completion(self):
        with tempfile.TemporaryDirectory() as tmp:
            experiment = Path(tmp)
            logs = experiment / "corners/run"
            logs.mkdir(parents=True)
            (logs / "tt_27c_3.30v.log").write_text("m_vout = 0.5\n")
            with self.assertRaises(FileNotFoundError):
                pld.read_record(experiment, "run", "extracted")

    def test_missing_crossing_does_not_hide_another_checks_violation(self):
        a, b, c = "tt_27c_3.30v", "ss_-40c_2.97v", "ff_125c_3.63v"
        checks = {"fast": {"max": 1}, "slow": {"max": 1}}
        with tempfile.TemporaryDirectory() as tmp:
            experiment = Path(tmp)
            (experiment / "records").mkdir()
            (experiment / "records/run.md").write_text(
                f"- **Netlist provenance**: extracted (`sim/{experiment.name}/testbench-postlayout/tb.spice`)\n"
                f"- PDK: gf180mcuD @ open_pdks `{BUILD}`\n"
                f"{report.POINT_PRECISION_NOTE}\n"
                "| corner-id | fast | slow | pass/fail |\n|---|---|---|---|\n"
                f"| `{a}` | 0.5 | 0.4 | PASS |\n"
                f"| `{b}` | n/a | 1.5 | {report.VERIFIED_PARTIAL_STATUS} — no crossing |\n"
                f"| `{c}` | n/a | 9 | ERROR — klt corner status 'error' [measurement] |\n"
            )
            # B has no log. A stray log for C cannot supply either a
            # violation or a paired reading without verified completion.
            logs = experiment / "corners/run"
            logs.mkdir(parents=True)
            (logs / f"{a}.log").write_text("m_fast = 0.5\nm_slow = 0.4\n")
            (logs / f"{c}.log").write_text("m_fast = 9\nm_slow = 9\n")
            record = pld.read_record(experiment, "run", "extracted")
            for from_records in (False, True):
                with self.subTest(from_records=from_records):
                    after = pld.load_source(record, checks, from_records).points
                    before = {k: {"fast": 0.5, "slow": 0.5} for k in (a, b, c)}
                    fast, slow = pld.compare(before, after, checks)["rows"]
                    self.assertEqual(fast["transition"], "ok -> incomplete")
                    self.assertEqual(slow["transition"], "ok -> MISS")
                    self.assertEqual(slow["paired"], 2)
                    self.assertEqual(slow["extracted"]["max"], 1.5)
                    self.assertEqual(slow["worst_delta_at"], b)

    def test_rounded_table_cannot_decide_a_boundary_in_place_of_raw_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            experiment = Path(tmp)
            (experiment / "records").mkdir()
            (experiment / "records/run.md").write_text(
                f"- **Netlist provenance**: schematic (`sim/{experiment.name}/testbench/tb.spice`)\n"
                f"- PDK: gf180mcuD @ open_pdks `{BUILD}`\n"
                "| corner-id | vout | pass/fail |\n|---|---|---|\n"
                "| `tt_27c_3.30v` | 1 | FAIL — vout max=1 (got 1) |\n")
            logs = experiment / "corners/run"
            logs.mkdir(parents=True)
            (logs / "tt_27c_3.30v.log").write_text("m_vout = 1.0000001\n")
            record = pld.read_record(experiment, "run", "schematic")
            with self.assertRaisesRegex(ValueError, "need unrounded vout"):
                pld.load_source(record, CHECKS, True)
            source = pld.load_source(record, CHECKS, False)
            self.assertGreater(source.points["tt_27c_3.30v"]["vout"], 1)

    def test_brownout_spurious_delta_uses_all_verified_readings(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = pld.main(["por-top-brownout-spurious", "20270101-035956-e3ffd9f",
                           "--against", "20261231-124245-2b7ab6c", "--from-records",
                           "--revision", "2"])
        self.assertEqual(rc, 2)  # incomplete coverage, even though all checks miss
        text = out.getvalue()
        self.assertIn("not citable as a clean-tree result", text)
        self.assertNotIn("fetched from the artifact store", text)
        self.assertIn("**Record ID**: `20270101-035956-e3ffd9f-postlayout-delta-v2`", text)
        self.assertIn("**Supersedes**: [`20270101-035956-e3ffd9f-postlayout-delta`]", text)
        self.assertIn("42 complete, 39 verified partial, 0 unverified", text)
        self.assertIn("76 complete, 0 verified partial, 5 unverified", text)
        for edge, misses, both in (("b3", 50, 46), ("b6", 10, 6)):
            self.assertRegex(text, rf"\| `vdd_at_praw_{edge}_v` \| MISS -> MISS \| "
                                   rf".*\({misses} point\(s\)\) \| {both} \|")
        self.assertIn("76 / 81 / 76", text)
        self.assertIn("76 / 42 / 42", text)


class DeltaProvenanceTests(unittest.TestCase):
    def test_historical_revision_uses_recorded_extraction_and_names_both_builds(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = pld.main(["por-brownout-slew", "20261220-043415-d865fa6",
                           "--against", "20260811-211339-551a860",
                           "--from-records", "--revision", "2"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("Cell total: 6717.5 fF", text)
        self.assertIn("45fc4c467b58ec541059c7dcb5ea682e3f2d9f37aa109df9003c53a641971d33", text)
        self.assertIn("289152546834414f364c03c59f05e7f2e9e5750b8db8b9398c11b279b550d09c", text)
        self.assertIn("Cross-build", text)
        self.assertIn("schematic `c6d73a35f524070e85faff4a6a9eef49553ebc2b`", text)
        self.assertIn("extracted `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`", text)

    EXTRACTED = "20270101-032942-e6314ac"
    SCHEMATIC = "20261231-112146-6a5e7f9"

    def _refused(self, reason, extracted=EXTRACTED, schematic=SCHEMATIC):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(pld, "write_derived_record") as write:
            rc = pld.main(["por-top-release", extracted, "--against", schematic,
                           "--from-records", "--write"])
        write.assert_not_called()
        self.assertEqual(rc, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertIn(reason, err.getvalue())

    def test_role_comes_from_each_record(self):
        self._refused("expected extracted", extracted=self.SCHEMATIC)
        self._refused("expected schematic", schematic=self.EXTRACTED)

    def test_unverifiable_sources_cannot_publish_a_delta(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bench = root / "sim/por-top-release"
            for subdir in ("records", "testbench-postlayout"):
                shutil.copytree(SIM_DIR / bench.name / subdir, bench / subdir)
            record = bench / "records" / f"{self.EXTRACTED}.md"
            fragment, = (bench / "testbench-postlayout").glob("*.spice")
            dut = root / "layout/postlayout/por_top.spice"
            dut.parent.mkdir(parents=True)
            shutil.copy(SIM_DIR.parent / "layout/postlayout" / dut.name, dut)
            # Pin the fixture to the copied fragment and remove the Git fallback.
            original = fragment.read_bytes()
            old_hash = hashlib.sha256(original).hexdigest()
            text = (
                f"- **Netlist provenance**: extracted (`{fragment.relative_to(root)}`)\n"
                f"- PDK: gf180mcuD @ open_pdks `{BUILD}`\n"
                f"- Testbench netlist sha256: `{old_hash}`\n"
            )
            with mock.patch.multiple(pld, SIM_DIR=root / "sim", REPO_ROOT=root):
                record.write_text(text.replace(BUILD, "unknown"))
                self._refused("missing open_pdks build")
                record.write_text(text)
                fragment.write_bytes(original + b"* changed\n")
                self._refused("cannot verify sim/por-top-release/testbench-postlayout/")
                fragment.write_bytes(original)
                dut.write_bytes(dut.read_bytes() + b"* changed\n")
                self._refused("cannot verify layout/postlayout/por_top.spice sha256")
                # Even a matching fragment hash cannot vouch for a stale
                # citation when the generated body differs from that DUT.
                shutil.copy(SIM_DIR.parent / "layout/postlayout" / dut.name, dut)
                changed = original + b"* edited body\n"
                fragment.write_bytes(changed)
                record.write_text(text.replace(old_hash, hashlib.sha256(changed).hexdigest()))
                self._refused("inlined DUTs differ")


class MonteCarloRefusalTests(unittest.TestCase):
    """An MC record has no PVT-grid correspondence to difference."""

    def test_a_monte_carlo_experiment_is_refused_not_silently_differenced(self):
        rc = pld.main(
            [
                "temp-accuracy-mc",
                "20260811-064418-3e6b1f3",
                "--against",
                "20260802-082345-989ce7a",
            ]
        )
        self.assertEqual(rc, 2)

    def test_monte_carlo_sample_ids_are_not_grid_points(self):
        """The premise of the refusal: parse_corner_id rejects them."""
        self.assertEqual(pld.as_results({"mc_tt_-40c_2.97v_s7": {"vout": 1.0}}), [])


class RenderingTests(unittest.TestCase):
    def _render(self, schematic, extracted, high_z=("OUT",)) -> str:
        return pld.render(
            experiment="an-experiment",
            extracted=pld.Source("20260811-000000-abcdef1", extracted, "extracted logs", BUILD),
            schematic=pld.Source("20260801-000000-1234567", schematic, "schematic logs", BUILD),
            delta=pld.compare(schematic, extracted, CHECKS),
            parasitics={
                "OUT": {"c_f": 1e-14, "r_ohm": 200.0, "c_coupling_f": 2e-16}
            },
            high_z=list(high_z),
            sources={Path("layout/postlayout/cell.spice"): "a" * 64},
            when="2026-08-11T00:00:00+00:00",
            author="tests",
            argv=["sim/postlayout_delta.py"],
        )

    def test_a_regression_is_called_out_by_name(self):
        text = self._render(GOOD, BAD)
        self.assertIn("**REGRESSION**", text)
        self.assertIn("Regressions (`ok -> MISS`): 1", text)
        self.assertIn("not relaxed", text)

    def test_a_clean_re_run_says_so_without_hedging(self):
        text = self._render(GOOD, GOOD)
        self.assertIn("Regressions (`ok -> MISS`): 0", text)
        self.assertNotIn("**REGRESSION**", text)

    def test_a_named_high_z_net_with_no_interconnect_is_not_silently_dropped(self):
        text = self._render(GOOD, GOOD, high_z=("OUT", "NOWHERE"))
        self.assertIn("`NOWHERE`", text)
        self.assertIn("no drawn interconnect of its own", text)

    def test_the_derived_record_claims_nothing_and_supersedes_nothing(self):
        text = self._render(GOOD, GOOD)
        self.assertIn("**Claim**: none of its own", text)
        self.assertIn("**Supersedes**: (none", text)
        self.assertIn("append-only", text.lower())


if __name__ == "__main__":
    unittest.main()
