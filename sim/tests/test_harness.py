#!/usr/bin/env python3
"""Unit tests for the PVT harness. No PDK and no ngspice required.

    python3 -m unittest discover -s sim/tests -v
"""

from __future__ import annotations

import datetime
import io
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import (  # noqa: E402
    cli, cliutil, corners, evidence_store, klt_batch, montecarlo, report, runner, testbench,
)
from harness.pdk import PdkNotFound  # noqa: E402
from testutil import (  # noqa: E402
    FAKE_BROKER_ENV, fake_klt_get, fake_pdk, fetch_logs_through, published, stored_manifest,
)

import run_mc  # noqa: E402


class CornerTests(unittest.TestCase):
    def test_pvt_axes_match_the_mandated_grid(self):
        self.assertEqual(corners.DEFAULT_TEMPERATURES_C, (-40.0, 27.0, 125.0))
        self.assertAlmostEqual(corners.DEFAULT_SUPPLY_TOLERANCE, 0.10)

    def test_supply_points_are_nominal_plus_minus_ten_percent(self):
        self.assertEqual(corners.supply_points(3.3, 0.10), [2.97, 3.3, 3.63])

    def test_zero_tolerance_collapses_the_voltage_axis(self):
        self.assertEqual(corners.supply_points(3.3, 0.0), [3.3])

    def test_every_corner_names_one_section_per_device_family(self):
        for name, corner in corners.CORNERS.items():
            with self.subTest(corner=name):
                self.assertEqual(len(corner.sections), 6, corner.sections)
                self.assertEqual(len(set(corner.sections)), 6, corner.sections)

    def test_corner_sets_expand_and_deduplicate(self):
        resolved = corners.resolve_corners(["mos", "tt"])
        self.assertEqual([c.name for c in resolved], ["tt", "ff", "ss", "fs", "sf"])

    def test_default_corner_set_covers_the_passive_corners(self):
        """DR-006: this repo defaults to `full`, not upstream's `mos`.

        Temperature accuracy and the POR threshold both ride on resistor sheet
        rho and BJT Is/beta, so a MOS-only default would silently under-cover
        the devices that set the spec.
        """
        self.assertEqual(corners.DEFAULT_CORNER_SET, "full")
        names = [c.name for c in corners.resolve_corners(None)]
        self.assertEqual(len(names), 9)
        for required in ("res_ff", "res_ss", "bjt_ff", "bjt_ss"):
            self.assertIn(required, names)

    def test_unknown_corner_is_rejected(self):
        with self.assertRaises(KeyError):
            corners.resolve_corners(["nope"])

    def test_grid_is_full_factorial_and_ordered(self):
        grid = corners.build_grid(corners.resolve_corners(["mos"]), (-40, 27, 125), [2.97, 3.3, 3.63])
        self.assertEqual(len(grid), 5 * 3 * 3)
        self.assertEqual(len({p.corner_id for p in grid}), 45)

    def test_corner_id_matches_the_ratified_naming(self):
        """sim/README.md: <corner-id> is <process>_<temp>c_<supply>v."""
        grid = corners.build_grid(
            corners.resolve_corners(["tt", "ss", "ff"]), (-40, 27, 125), [2.97, 3.3, 3.63]
        )
        ids = {p.corner_id for p in grid}
        self.assertIn("tt_27c_3.30v", ids)
        self.assertIn("ss_-40c_2.97v", ids)
        self.assertIn("ff_125c_3.63v", ids)

    def test_parse_corner_id_splits_the_ratified_naming(self):
        self.assertEqual(corners.parse_corner_id("tt_27c_3.30v"), ("tt", 27.0, "3.30"))
        self.assertEqual(corners.parse_corner_id("ss_-40c_2.97v"), ("ss", -40.0, "2.97"))
        self.assertEqual(corners.parse_corner_id("bjt_ff_125c_3.63v"), ("bjt_ff", 125.0, "3.63"))
        self.assertEqual(corners.parse_corner_id("tt_25.5c_3.30v"), ("tt", 25.5, "3.30"))

    def test_parse_corner_id_returns_the_supply_verbatim(self):
        """The supply stays a string: it is a grouping key and a table cell.

        PvtPoint.corner_id always writes two decimals, so `"3.30"` is what a
        real record carries -- but the parser hands back whatever the id
        spelled rather than normalising it to a float.
        """
        self.assertEqual(corners.parse_corner_id("tt_27c_3.30v"), ("tt", 27.0, "3.30"))
        self.assertEqual(corners.parse_corner_id("tt_27c_3.3v"), ("tt", 27.0, "3.3"))

    def test_parse_corner_id_round_trips_every_point_of_the_default_grid(self):
        """The parser is the exact inverse of PvtPoint.corner_id."""
        grid = corners.build_grid(
            corners.resolve_corners(None),
            corners.DEFAULT_TEMPERATURES_C,
            corners.supply_points(),
        )
        self.assertEqual(len(grid), 81)
        for point in grid:
            with self.subTest(corner_id=point.corner_id):
                parsed = corners.parse_corner_id(point.corner_id)
                self.assertIsNotNone(parsed)
                process, temp_c, supply = parsed
                self.assertEqual(process, point.corner.name)
                self.assertAlmostEqual(temp_c, point.temp_c)
                self.assertAlmostEqual(float(supply), point.vdd)

    def test_parse_corner_id_returns_none_for_foreign_ids(self):
        """Callers skip names in other shapes instead of catching an exception.

        The Monte Carlo per-sample id (`<label>_<corner>_<temp>c_<vdd>v_s<n>`,
        sim/temp-accuracy-mc/) is deliberately NOT a ratified corner id.
        """
        for foreign in (
            "",
            "tt_27c",
            "tt_27_3.30v",
            "tt_27c_3v",  # supply needs a decimal point
            "TT_27c_3.30v",  # process corners are lower case
            "mc_tt_27c_3.30v_s7",  # Monte Carlo per-sample id
            "summary.json",
        ):
            with self.subTest(corner_id=foreign):
                self.assertIsNone(corners.parse_corner_id(foreign))


class TestbenchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _write(self, netlist: str, manifest: dict | None = None) -> Path:
        """Lay out sim/<slug>/testbench/ the way sim/README.md specifies."""
        tb_dir = self.dir / "an-experiment" / "testbench"
        tb_dir.mkdir(parents=True, exist_ok=True)
        (tb_dir / "x.spice").write_text(netlist)
        base = {"name": "x", "netlist": "x.spice", "measure": {"vout": "v(out)"}}
        base.update(manifest or {})
        (tb_dir / "tb.json").write_text(json.dumps(base))
        return tb_dir

    def test_loads_a_valid_manifest(self):
        tb = testbench.load(self._write("v1 out 0 dc {vdd_val}\n"))
        self.assertEqual(tb.name, "x")
        self.assertEqual(tb.measure, {"vout": "v(out)"})
        self.assertEqual(tb.temperatures_c, (-40.0, 27.0, 125.0))

    def test_experiment_slug_comes_from_the_directory_layout(self):
        tb_dir = self._write("v1 out 0 dc {vdd_val}\n")
        # Loadable by testbench dir *and* by experiment dir.
        for target in (tb_dir, tb_dir.parent):
            with self.subTest(target=target.name):
                tb = testbench.load(target)
                self.assertEqual(tb.experiment, "an-experiment")
                self.assertEqual(tb.experiment_dir.name, "an-experiment")

    def test_discover_finds_experiments_not_bare_manifest_dirs(self):
        self._write("v1 out 0 dc {vdd_val}\n")
        found = testbench.discover(self.dir)
        self.assertEqual([p.name for p in found], ["an-experiment"])

    def test_rejects_netlists_that_pin_the_temperature(self):
        with self.assertRaises(ValueError) as ctx:
            testbench.load(self._write("v1 out 0 dc 3.3\n.temp 27\n"))
        self.assertIn(".temp", str(ctx.exception))

    def test_rejects_netlists_that_include_models_themselves(self):
        with self.assertRaises(ValueError):
            testbench.load(self._write('.lib "models" typical\nv1 out 0 dc 3.3\n'))

    def test_rejects_a_manifest_without_measurements(self):
        with self.assertRaises(ValueError):
            testbench.load(self._write("v1 out 0 dc 3.3\n", {"measure": {}}))

    def test_the_repo_smoke_testbench_is_valid(self):
        tb = testbench.load(SIM_DIR / "smoke-bias")
        self.assertEqual(tb.nominal_supply_v, 3.3)  # DR-001: 3.3 V flavor
        self.assertEqual(tb.supply_tolerance, 0.1)  # DR-001: +/-10 %
        self.assertEqual(tb.temperatures_c, (-40.0, 27.0, 125.0))
        self.assertEqual(tb.experiment, "smoke-bias")
        self.assertIn("vbe", tb.measure)
        self.assertIn("vbe", tb.checks)

    def test_every_repo_experiment_sweeps_the_passive_corners(self):
        """DR-006: no experiment in this repo may quietly run MOS-only."""
        experiments = testbench.discover(SIM_DIR)
        self.assertTrue(experiments, "no experiments found under sim/")
        for directory in experiments:
            with self.subTest(experiment=directory.name):
                tb = testbench.load(directory)
                names = [c.name for c in corners.resolve_corners(list(tb.corners))]
                for required in ("res_ff", "res_ss", "bjt_ff", "bjt_ss"):
                    self.assertIn(required, names)

    def test_netlist_provenance_defaults_to_schematic(self):
        """sim/README.md: provenance is schematic unless the manifest says otherwise."""
        tb = testbench.load(self._write("v1 out 0 dc {vdd_val}\n"))
        self.assertEqual(tb.netlist_provenance, "schematic")
        self.assertEqual(tb.netlist_provenance_note, "")
        self.assertEqual(tb.provenance()["netlist_provenance"], "schematic")

    def test_netlist_provenance_extracted_is_accepted_with_its_note(self):
        tb = testbench.load(
            self._write(
                "v1 out 0 dc {vdd_val}\n",
                {
                    "netlist_provenance": "extracted",
                    "netlist_provenance_note": "see layout/postlayout/AUDIT.md",
                },
            )
        )
        self.assertEqual(tb.netlist_provenance, "extracted")
        self.assertEqual(tb.netlist_provenance_note, "see layout/postlayout/AUDIT.md")
        provenance = tb.provenance()
        self.assertEqual(provenance["netlist_provenance"], "extracted")
        self.assertEqual(provenance["netlist_provenance_note"], "see layout/postlayout/AUDIT.md")

    def test_netlist_provenance_rejects_unknown_values(self):
        with self.assertRaises(ValueError) as ctx:
            testbench.load(
                self._write("v1 out 0 dc {vdd_val}\n", {"netlist_provenance": "simulated"})
            )
        self.assertIn("netlist_provenance", str(ctx.exception))

    def test_every_postlayout_experiment_declares_extracted_provenance(self):
        """#86/#709: sim/README.md requires an extracted record to say so and carry
        the layout/postlayout/AUDIT.md caveat -- derived from audit.json, never
        hand-copied. This is the manifest half of that requirement, checked for
        every testbench-postlayout/ directory the repo commits (independent of
        testbench.discover(), which only looks under the schematic "testbench"
        dirname): every committed manifest is extracted, loads, and its caveat
        carries each cited cell's live audit figures."""
        postlayout_dirs = sorted(SIM_DIR.glob("*/testbench-postlayout/tb.json"))
        self.assertTrue(postlayout_dirs, "no testbench-postlayout/ manifests found under sim/")
        audit = {
            entry["cell"]: entry
            for entry in json.loads(testbench.POSTLAYOUT_AUDIT.read_text())["cells"]
        }
        for manifest_path in postlayout_dirs:
            with self.subTest(experiment=manifest_path.parent.parent.name):
                tb = testbench.load(manifest_path)
                self.assertEqual(tb.netlist_provenance, "extracted")
                self.assertIn("layout/postlayout/AUDIT.md", tb.netlist_provenance_note)
                cited = testbench.cited_postlayout_cells(tb.netlist.read_text())
                self.assertTrue(cited, f"{tb.netlist} cites no layout/postlayout/<cell>.spice")
                for cell in cited:
                    entry = audit[cell]
                    note = tb.netlist_provenance_note
                    self.assertIn(f"{cell} -- {entry['device_total']} drawn devices", note)
                    self.assertIn(f"across {entry['parasitic_cards']} cards", note)
                    self.assertIn(f"klt {entry['provenance']['klt_version']}", note)

    def test_no_postlayout_manifest_carries_a_hand_copied_audit_note(self):
        """#709: the audit figures live in layout/postlayout/audit.json and are
        derived at load; a manifest's ``netlist_provenance_note`` is only an
        experiment-specific addendum. Every one of the 21 hand-written copies
        had drifted from the extraction, so nothing may restate the audit."""
        for manifest_path in sorted(SIM_DIR.glob("*/testbench-postlayout/tb.json")):
            note = json.loads(manifest_path.read_text()).get("netlist_provenance_note")
            if note is None:
                continue
            with self.subTest(experiment=manifest_path.parent.parent.name):
                self.assertNotIn("drawn devices", note)
                self.assertNotIn("body/well/plate", note)
                self.assertNotIn("klt 0.", note)

    def test_extracted_provenance_requires_a_caveat_note(self):
        """sim/README.md: an 'extracted' record must carry the netlist header's caveat,
        so a manifest whose fragment cites no audit cell is rejected outright
        when the note is missing (#84) rather than silently rendering a bare
        'extracted' provenance line."""
        with self.assertRaises(ValueError) as ctx:
            testbench.load(
                self._write("v1 out 0 dc {vdd_val}\n", {"netlist_provenance": "extracted"})
            )
        self.assertIn("netlist_provenance_note", str(ctx.exception))

    #: A generated fragment's "Sources:" line and a hand-maintained fork's
    #: "Forked from" line -- the two spellings of the citation the harness
    #: reads (and sim/tests/test_postlayout_forks.py pins to the netlist).
    _CITES_TEMP_CORE = (
        "*   layout/postlayout/temp_core.spice  (sha256 "
        "267756ab3bcde0c257a0aa7034b6a66d3ebf38e4c0f7d67d1e8c7bc92842f9e6)\n"
    )
    _CITES_TEMP_CORE_WRAPPED = (
        "* Forked from layout/postlayout/temp_core.spice (sha256\n"
        "* 267756ab3bcde0c257a0aa7034b6a66d3ebf38e4c0f7d67d1e8c7bc92842f9e6)\n"
    )
    _CITES_COMPARATOR = (
        "*   layout/postlayout/por_comparator.spice  (sha256 "
        "f1351692f8aff67207b0dfc243f4d8293822a6687535f099c13d9f501f275729)\n"
    )

    def _audit(self) -> dict:
        return {
            entry["cell"]: entry
            for entry in json.loads(testbench.POSTLAYOUT_AUDIT.read_text())["cells"]
        }

    def test_cited_postlayout_cells_reads_both_citation_spellings(self):
        self.assertEqual(testbench.cited_postlayout_cells(self._CITES_TEMP_CORE), ["temp_core"])
        self.assertEqual(
            testbench.cited_postlayout_cells(self._CITES_TEMP_CORE_WRAPPED), ["temp_core"]
        )

    def test_cited_postlayout_cells_keeps_first_citation_order_and_dedupes(self):
        header = self._CITES_TEMP_CORE + self._CITES_COMPARATOR + self._CITES_TEMP_CORE
        self.assertEqual(
            testbench.cited_postlayout_cells(header), ["temp_core", "por_comparator"]
        )

    def test_cited_postlayout_cells_ignores_a_plain_mention_without_a_digest(self):
        """``layout/postlayout/AUDIT.md`` and prose mentions are not citations."""
        text = "* NOT FROM THE LAYOUT -- see layout/postlayout/AUDIT.md:\n" \
               "* if layout/postlayout/temp_core.spice is regenerated\n"
        self.assertEqual(testbench.cited_postlayout_cells(text), [])

    def test_extracted_provenance_caveat_is_derived_from_audit_json(self):
        """#709: the caveat an extracted record carries is rendered from
        layout/postlayout/audit.json for the cells the fragment cites, so its
        figures are the extraction's, by construction."""
        tb = testbench.load(
            self._write(self._CITES_TEMP_CORE + "v1 out 0 dc {vdd_val}\n",
                        {"netlist_provenance": "extracted"})
        )
        entry = self._audit()["temp_core"]
        note = tb.netlist_provenance_note
        self.assertTrue(note.startswith("Per layout/postlayout/AUDIT.md: temp_core -- "))
        self.assertIn(f"{entry['device_total']} drawn devices", note)
        self.assertIn(f"across {entry['parasitic_cards']} cards", note)
        stats = entry["coverage"]
        self.assertIn(
            f"parasitic R/C on {stats['nets_with_parasitics']}/{stats['nets_total']} nets", note
        )
        self.assertIn(f"ΣR {stats['total_resistance_ohm']:.0f} Ω", note)
        self.assertIn(f"ΣC {stats['total_capacitance_ff']:.1f} fF", note)
        for net, tied in entry["ties"].items():
            self.assertIn(f"{net}->{tied}", note)
        for item in entry["substitutions"]:
            self.assertIn(f"{item['extracted_as']} emitted as {item['emitted_as']}", note)
        self.assertIn(f"extracted with klt {entry['provenance']['klt_version']}", note)
        self.assertEqual(tb.provenance()["netlist_provenance_note"], note)

    def test_a_multi_cell_fragment_gets_one_caveat_per_cited_cell(self):
        tb = testbench.load(
            self._write(
                self._CITES_TEMP_CORE + self._CITES_COMPARATOR + "v1 out 0 dc {vdd_val}\n",
                {"netlist_provenance": "extracted"},
            )
        )
        note = tb.netlist_provenance_note
        temp_core_at = note.index(" temp_core -- ")
        comparator_at = note.index(" por_comparator -- ")
        self.assertLess(temp_core_at, comparator_at)
        self.assertEqual(note.count(" drawn devices, "), 2)

    def test_an_explicit_note_is_kept_as_an_addendum_after_the_derived_caveat(self):
        addendum = "PG_FB is not a drawn net and carries no interconnect model of its own."
        tb = testbench.load(
            self._write(
                self._CITES_TEMP_CORE + "v1 out 0 dc {vdd_val}\n",
                {"netlist_provenance": "extracted", "netlist_provenance_note": addendum},
            )
        )
        self.assertTrue(tb.netlist_provenance_note.startswith("Per layout/postlayout/AUDIT.md: "))
        self.assertTrue(tb.netlist_provenance_note.endswith(" " + addendum))

    def test_the_loop_stability_addendum_survives_derivation(self):
        """The one committed manifest with an addendum: its PG_FB loop-break
        paragraph follows the derived temp_core caveat, verbatim."""
        manifest_path = SIM_DIR / "temp-core-loop-stability" / "testbench-postlayout" / "tb.json"
        addendum = json.loads(manifest_path.read_text())["netlist_provenance_note"]
        tb = testbench.load(manifest_path)
        self.assertTrue(tb.netlist_provenance_note.startswith("Per layout/postlayout/AUDIT.md: temp_core -- "))
        self.assertTrue(tb.netlist_provenance_note.endswith(" " + addendum))
        self.assertIn("PG_FB", addendum)

    def test_extracted_provenance_fails_closed_when_a_cited_cell_is_not_in_the_audit(self):
        header = (
            "*   layout/postlayout/no_such_cell.spice  (sha256 "
            + "0" * 64 + ")\n"
        )
        with self.assertRaises(ValueError) as ctx:
            testbench.load(self._write(header + "v1 out 0 dc {vdd_val}\n",
                                      {"netlist_provenance": "extracted"}))
        self.assertIn("no_such_cell", str(ctx.exception))
        self.assertIn("audit.json", str(ctx.exception))

    def test_extracted_provenance_fails_closed_when_the_audit_is_unreadable(self):
        with mock.patch.object(
            testbench, "POSTLAYOUT_AUDIT", self.dir / "nowhere" / "audit.json"
        ):
            with self.assertRaises(ValueError) as ctx:
                testbench.load(
                    self._write(self._CITES_TEMP_CORE + "v1 out 0 dc {vdd_val}\n",
                                {"netlist_provenance": "extracted",
                                 "netlist_provenance_note": "a note cannot stand in for the audit"})
                )
        self.assertIn("audit.json", str(ctx.exception))

    def test_a_schematic_testbench_never_consults_the_audit(self):
        """Provenance 'schematic' with a citation in the header (a fragment that
        quotes a post-layout netlist for reference) derives nothing."""
        tb = testbench.load(self._write(self._CITES_TEMP_CORE + "v1 out 0 dc {vdd_val}\n"))
        self.assertEqual(tb.netlist_provenance_note, "")

    def test_caveat_renders_ideal_devices_ties_and_substitutions_from_a_synthetic_audit(self):
        """No committed cell has an ideal device today, so the branch that
        names one -- the caveat sim/README.md most insists on -- is exercised
        here against a synthetic audit: ideal devices, partial and full
        coverage, with and without ties."""
        audit = self.dir / "audit.json"
        audit.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "cells": [
                        {
                            "cell": "with_ideal",
                            "device_total": 7,
                            "parasitic_cards": 40,
                            "coverage": {
                                "nets_total": 10,
                                "nets_with_parasitics": 9,
                                "total_resistance_ohm": 1234.56,
                                "total_capacitance_ff": 98.76,
                                "coupling_capacitance_ff": 0.1234,
                            },
                            "ties": {"NW1": "VDD", "vsubs": "VSS"},
                            "ideal_devices": [
                                {
                                    "name": "XCC",
                                    "instance": "xtemp",
                                    "model": "cap_mim_2f0_m3m4_noshield",
                                    "nodes": ["PG", "NZ"],
                                    "units": 1,
                                    "why": "not drawn in this cell's layout -- reserved floor area",
                                }
                            ],
                            "substitutions": [
                                {
                                    "extracted_as": "ppolyf_u_1k",
                                    "emitted_as": "ppolyf_u_3k",
                                    "count": 2,
                                    "why": "klayout-tools#323 -- deck naming only",
                                }
                            ],
                            "provenance": {"klt_version": "9.9.9"},
                        },
                        {
                            "cell": "full_cover",
                            "device_total": 3,
                            "parasitic_cards": 12,
                            "coverage": {
                                "nets_total": 4,
                                "nets_with_parasitics": 4,
                                "total_resistance_ohm": 10.0,
                                "total_capacitance_ff": 1.0,
                                "coupling_capacitance_ff": 0.0,
                            },
                            "ties": {},
                            "ideal_devices": [],
                            "substitutions": [],
                            "provenance": {"klt_version": "9.9.9"},
                        },
                    ],
                }
            )
        )
        note = testbench.postlayout_caveat(["with_ideal", "full_cover"], audit)
        self.assertEqual(
            note,
            "Per layout/postlayout/AUDIT.md: "
            "with_ideal -- 7 drawn devices, 1 ideal; "
            "instance xtemp's XCC (cap_mim_2f0_m3m4_noshield) is not drawn in this cell's "
            "layout -- reserved floor area, so it is spliced in ideal and any claim that "
            "rests on it is a schematic claim, not a post-layout one; "
            "parasitic R/C on 9/10 nets across 40 cards (ΣR 1235 Ω, ΣC 98.8 fF, of which "
            "0.123 fF is net-to-net coupling), the 1 without is a net with no drawn "
            "interconnect of its own; "
            "2 body/well/plate ties (NW1->VDD, vsubs->VSS) tied where the SCHEMATIC puts "
            "them rather than where the extraction found them, because the extraction "
            "deck's connectivity stack does not reach them; "
            "2 ppolyf_u_1k emitted as ppolyf_u_3k (klayout-tools#323 -- deck naming only); "
            "extracted with klt 9.9.9. "
            "full_cover -- 3 drawn devices, 0 ideal; "
            "parasitic R/C on 4/4 nets across 12 cards (ΣR 10 Ω, ΣC 1.0 fF, of which "
            "0.000 fF is net-to-net coupling); "
            "extracted with klt 9.9.9.",
        )
        with self.assertRaises(ValueError) as ctx:
            testbench.postlayout_caveat(["with_ideal", "gone"], audit)
        self.assertIn("gone", str(ctx.exception))

    def test_extracted_provenance_fails_closed_when_the_audit_is_not_an_object(self):
        audit = self.dir / "audit.json"
        audit.write_text("[]")
        with self.assertRaises(ValueError) as ctx:
            testbench.postlayout_caveat(["temp_por_top"], audit)
        self.assertIn("malformed", str(ctx.exception))


class DeckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "tb").mkdir()
        (root / "tb" / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (root / "tb" / "tb.json").write_text(
            json.dumps(
                {
                    "name": "x",
                    "netlist": "x.spice",
                    "measure": {"vout": "v(out)", "iq": "-i(v1)"},
                    "params": {"cload": "1p"},
                    "options": ["reltol=1e-5"],
                }
            )
        )
        self.tb = testbench.load(root / "tb")
        self.pdk = fake_pdk(root / "gf180mcuD")
        self.point = corners.build_grid(corners.resolve_corners(["ss"]), (125,), [3.63])[0]
        self.deck = runner.compose_deck(self.tb, self.pdk, self.point)

    def test_deck_sets_the_pvt_point(self):
        self.assertIn(".param vdd_val=3.63", self.deck)
        self.assertIn(".param vdd_nom=3.3", self.deck)
        self.assertIn(".temp 125", self.deck)

    def test_deck_includes_design_switches_before_model_sections(self):
        design_at = self.deck.index("design.ngspice")
        lib_at = self.deck.index("sm141064.ngspice")
        self.assertLess(design_at, lib_at)

    def test_deck_selects_every_section_of_the_corner(self):
        for section in self.point.corner.sections:
            self.assertIn(f'sm141064.ngspice" {section}', self.deck)

    def test_deck_carries_manifest_params_and_options(self):
        self.assertIn(".param cload=1p", self.deck)
        self.assertIn(".options reltol=1e-5", self.deck)

    def test_deck_emits_one_measurement_vector_per_measure_entry(self):
        self.assertIn("let m_vout = v(out)", self.deck)
        self.assertIn("let m_iq = -i(v1)", self.deck)
        self.assertIn("print m_vout", self.deck)
        self.assertTrue(self.deck.rstrip().endswith(".end"))


class SpiceinitTests(unittest.TestCase):
    """#216: ngspice's own OpenMP team (`num_threads`) fights this harness's
    process-level `-j` parallelism -- 22x slower on an 8-core host,
    bit-identical results. `run_point` forces single-threaded ngspice via a
    per-run `.spiceinit`, carrying forward whatever the host's own
    `$HOME/.spiceinit` sets (ngspice reads one or the other, never both)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_forces_single_threaded_ngspice(self):
        text = runner.spiceinit_text(home_spiceinit=self.root / "no-such-home-spiceinit")
        self.assertIn("set num_threads=1", text)

    def test_absent_home_spiceinit_carries_nothing_forward(self):
        text = runner.spiceinit_text(home_spiceinit=self.root / "no-such-home-spiceinit")
        self.assertNotIn("carried forward", text)

    def test_carries_forward_the_hosts_home_spiceinit(self):
        home = self.root / "home-spiceinit"
        home.write_text("set wnflag=1\n")
        text = runner.spiceinit_text(home_spiceinit=home)
        self.assertIn("set wnflag=1", text)
        self.assertIn("set num_threads=1", text)
        self.assertIn("carried forward", text)

    def test_empty_home_spiceinit_carries_nothing_forward(self):
        home = self.root / "home-spiceinit"
        home.write_text("")
        text = runner.spiceinit_text(home_spiceinit=home)
        self.assertNotIn("carried forward", text)
        self.assertIn("set num_threads=1", text)

    def test_write_run_spiceinit_writes_the_workdir_dotfile(self):
        workdir = self.root / "workdir"
        workdir.mkdir()
        home = self.root / "home-spiceinit"
        home.write_text("set wnflag=1\n")
        path = runner.write_run_spiceinit(workdir, home_spiceinit=home)
        self.assertEqual(path, workdir / ".spiceinit")
        self.assertEqual(path.read_text(), runner.spiceinit_text(home_spiceinit=home))

    def test_init_workdir_creates_the_directory_and_its_startup_file(self):
        home = self.root / "home-spiceinit"
        home.write_text("set wnflag=1\n")
        workdir = self.root / "not-yet" / "workdir"
        self.assertEqual(runner.init_workdir(workdir, home_spiceinit=home), workdir)
        self.assertTrue(workdir.is_dir())
        self.assertEqual(
            (workdir / ".spiceinit").read_text(), runner.spiceinit_text(home_spiceinit=home)
        )

    def _bench(self):
        """A testbench that is both a PVT and a Monte Carlo bench, on a fake
        PDK: the fixture the standalone-point and the sweep tests share."""
        root = self.root
        (root / "tb").mkdir()
        (root / "tb" / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (root / "tb" / "tb.json").write_text(
            json.dumps(
                {
                    "name": "x",
                    "netlist": "x.spice",
                    "measure": {"vout": "v(out)"},
                    "analyses": ["dc temp %(temp_c)g %(temp_c)g 1"],
                    "mc": {
                        "n": 500,
                        "seed_base": 1,
                        "binding_points": [{"label": "a", "corner": "ss", "temp_c": -40, "vdd": 3.63}],
                    },
                }
            )
        )
        return testbench.load(root / "tb"), fake_pdk(root / "gf180mcuD")

    def _fake_ngspice(self, seen):
        """A stand-in for ``subprocess.run`` at the ngspice call site: each
        simulated child reads the ``.spiceinit`` in its ``cwd`` -- a missing
        file raises -- and records it in ``seen``; the run passes."""
        def fake_run(cmd, capture_output, text, timeout, cwd, check):
            seen.append((Path(cwd) / ".spiceinit").read_text())
            proc = mock.Mock()
            proc.stdout = "m_vout = 1.0"
            proc.stderr = ""
            proc.returncode = 0
            return proc

        return fake_run

    def test_run_point_writes_a_spiceinit_alongside_the_deck(self):
        """The actual call site (`run_point`'s `subprocess.run(...,
        cwd=workdir)`) writes `workdir/.spiceinit` before invoking ngspice --
        exercised here without a real ngspice by faking `subprocess.run`.
        Covers both the PVT composer and the Monte Carlo composer (#216/#229,
        #443): the MC grid runs through the same point code with
        `compose=compose_mc_deck`."""
        tb, pdk = self._bench()
        pvt_point = corners.build_grid(corners.resolve_corners(["tt"]), (27,), [3.3])[0]
        mc_point = montecarlo.build_mc_grid(
            montecarlo.load_binding_points(tb), n=500, seed_base=1
        )[0]

        cases = [
            ("pvt", pvt_point, runner.compose_deck),
            ("mc", mc_point, montecarlo.compose_mc_deck),
        ]
        for name, point, compose in cases:
            with self.subTest(composer=name):
                workdir = self.root / f"work-{name}"
                with mock.patch.object(runner.subprocess, "run", side_effect=self._fake_ngspice([])):
                    result = runner.run_point(tb, pdk, point, workdir, compose=compose)

                self.assertEqual(result.status, "ok")
                self.assertTrue((workdir / ".spiceinit").is_file())
                self.assertIn("set num_threads=1", (workdir / ".spiceinit").read_text())

    def test_each_local_sweep_writes_the_startup_file_once_and_every_child_reads_it_whole(self):
        """#896: both local grids dispatch through `run_local_grid`, which
        prepares the shared work directory once before any point starts. So
        a two-worker sweep writes `.spiceinit` exactly once, and every
        simulated child reads the whole file -- the host's own settings
        carried forward *and* the thread override. While each worker rewrote
        it per point, that truncating write could leave a sibling's starting
        child reading an empty file. Result order and callback delivery are
        the same as before."""
        tb, pdk = self._bench()
        home = self.root / "home"
        home.mkdir()
        (home / ".spiceinit").write_text("set wnflag=1\n")
        expected = runner.spiceinit_text(home_spiceinit=home / ".spiceinit")
        self.assertIn("set wnflag=1", expected)
        self.assertIn("set num_threads=1", expected)

        cases = [
            ("pvt", runner.run_grid,
             corners.build_grid(corners.resolve_corners(["tt", "ss"]), (-40, 125), [2.97, 3.63])),
            ("mc", montecarlo.run_mc_grid,
             montecarlo.build_mc_grid(
                 montecarlo.load_binding_points(tb), n=8, seed_base=1, enforce_min=False
             )),
        ]
        for name, grid, points in cases:
            with self.subTest(grid=name):
                self.assertGreater(len(points), 2)
                seen = []
                callbacks = []
                workdir = self.root / f"sweep-{name}"
                with mock.patch.object(Path, "home", return_value=home), \
                     mock.patch.object(runner, "write_run_spiceinit",
                                       wraps=runner.write_run_spiceinit) as writes, \
                     mock.patch.object(runner.subprocess, "run",
                                       side_effect=self._fake_ngspice(seen)):
                    results = grid(tb, pdk, points, workdir, jobs=2, on_result=callbacks.append)

                self.assertEqual(writes.call_count, 1)
                self.assertEqual(seen, [expected] * len(points))
                self.assertEqual([r.point.corner_id for r in results], [p.corner_id for p in points])
                self.assertTrue(all(r.status == "ok" for r in results), [r.message for r in results])
                self.assertCountEqual([c.point.corner_id for c in callbacks], [p.corner_id for p in points])

    def test_an_empty_local_grid_prepares_nothing(self):
        """A sweep with no points dispatches nothing and so prepares nothing:
        no work directory is created and no startup file written, as before
        #896 moved that preparation into the shared local grid runner."""
        tb, pdk = self._bench()
        workdir = self.root / "sweep-empty"
        with mock.patch.object(runner, "write_run_spiceinit", wraps=runner.write_run_spiceinit) as writes:
            self.assertEqual(runner.run_grid(tb, pdk, [], workdir, jobs=2), [])
            self.assertEqual(montecarlo.run_mc_grid(tb, pdk, [], workdir, jobs=2), [])
        self.assertEqual(writes.call_count, 0)
        self.assertFalse(workdir.exists())

    def test_probe_num_threads_parses_the_echoed_value(self):
        with mock.patch.object(runner.shutil, "which", return_value="/usr/bin/ngspice"), \
             mock.patch.object(runner.subprocess, "run") as run_mock:
            proc = mock.Mock()
            proc.stdout = "   echo NUM_THREADS=1\nNUM_THREADS=1\n"
            proc.stderr = ""
            run_mock.return_value = proc
            self.assertEqual(runner.probe_num_threads(), 1)

    def test_probe_num_threads_raises_when_ngspice_is_missing(self):
        with mock.patch.object(runner.shutil, "which", return_value=None):
            with self.assertRaises(runner.NgspiceMissing):
                runner.probe_num_threads()

    def test_probe_num_threads_raises_when_output_is_unparseable(self):
        with mock.patch.object(runner.shutil, "which", return_value="/usr/bin/ngspice"), \
             mock.patch.object(runner.subprocess, "run") as run_mock:
            proc = mock.Mock()
            proc.stdout = "no useful output here"
            proc.stderr = ""
            run_mock.return_value = proc
            with self.assertRaises(RuntimeError):
                runner.probe_num_threads()


class ParseTests(unittest.TestCase):
    def test_parses_print_output(self):
        text = "\n".join(
            [
                "Circuit: * x",
                "m_vout = 1.2003456789e+00",
                "m_iq = -4.5e-05",
                "v(other) = 9.9",
                "m_bad = not_a_number",
            ]
        )
        self.assertEqual(
            runner.parse_measurements(text), {"vout": 1.2003456789, "iq": -4.5e-05}
        )

    def test_unconvertible_value_is_skipped_and_keeps_the_last_valid_one(self):
        # `.` and `1.2.3` use only characters the pattern's numeric token
        # allows, so these lines match and reach float(), which rejects them.
        # Such a line is skipped: it neither raises nor displaces the value
        # already read for that name.
        text = "\n".join(["m_vout = 1.5", "m_vout = .", "m_vout = 1.2.3", "m_iq = ."])
        self.assertEqual(runner.parse_measurements(text), {"vout": 1.5})

    def test_repeated_name_keeps_its_last_value_at_its_first_position(self):
        text = "\n".join(["m_vout = 1.0", "m_iq = 2.0", "m_vout = 3.0"])
        self.assertEqual(
            list(runner.parse_measurements(text).items()), [("vout", 3.0), ("iq", 2.0)]
        )


class LoadPointsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        record = Path(self.tmp.name) / "corners" / "rec"
        record.mkdir(parents=True)
        (record / "a_tt_25c_3.30v_s0000.log").write_text("m_probe = 1.5\n")
        self.record = record

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_each_log_stem_with_its_measurements(self):
        self.assertEqual(
            runner.load_points(self.record.parent, "rec"),
            {"a_tt_25c_3.30v_s0000": {"probe": 1.5}},
        )

    def test_strict_decoding_rejects_a_non_utf8_log(self):
        (self.record / "a_tt_25c_3.30v_s0000.log").write_bytes(b"25\xb0C\nm_probe = 1.5\n")
        with self.assertRaises(UnicodeDecodeError):
            runner.load_points(self.record.parent, "rec")

    def test_replace_decoding_keeps_the_good_sample(self):
        """A non-UTF-8 diagnostic byte -- in the good sample's own log or in
        a foreign notes.log beside it -- must not take the measurement set
        down when the caller passes errors="replace" (the MC breakdown's
        contract)."""
        (self.record / "a_tt_25c_3.30v_s0000.log").write_bytes(b"25\xb0C\nm_probe = 1.5\n")
        (self.record / "notes.log").write_bytes(b"hand note: 25\xb0C\n")
        self.assertEqual(
            runner.load_points(self.record.parent, "rec", errors="replace"),
            {"a_tt_25c_3.30v_s0000": {"probe": 1.5}, "notes": {}},
        )


class ManifestOnlyRecordTests(unittest.TestCase):
    """#765: a record minted under DR-030 keeps its logs in the artifact store,
    so ``load_points`` finds nothing committed and resolves the record through
    its artifact manifest instead -- into scratch, never into the tracked tree.
    #769: ``raw_logs_for`` says which of the two a record is, so a derived
    record cites that manifest rather than the ``corners/`` it never had."""

    RECORD_ID = "20261205-100529-2de05f7"
    CORRECTION_ID = "20261205-100530-3de05f7"
    EXPERIMENT = "an-experiment"
    LOGS = {"tt_27c_3.30v.log": "m_vout = 1.5\n", "ss_-40c_2.97v.log": "m_vout = 1.4\n"}
    POINTS = {"tt_27c_3.30v": {"vout": 1.5}, "ss_-40c_2.97v": {"vout": 1.4}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.corners = self.root / "sim" / self.EXPERIMENT / report.CORNERS_DIR
        self.corners.mkdir(parents=True)
        self.manifest = self.root / evidence_store.manifest_relpath(
            self.EXPERIMENT, self.RECORD_ID
        )
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text(
            stored_manifest(self.EXPERIMENT, self.RECORD_ID, self.LOGS)
        )
        self.scratch = (
            evidence_store.fetch_dir_for(
                self.root / "sim" / ".work", self.EXPERIMENT, self.RECORD_ID
            )
            / evidence_store.STAGE_CORNERS
        )

    def store(self):
        return fake_klt_get(
            {
                f"{self.EXPERIMENT}/{self.RECORD_ID}/corners/{name}": text
                for name, text in self.LOGS.items()
            }
        )

    def load(self, run, env=None, **kwargs):
        with mock.patch.object(
            evidence_store, "fetch_logs", fetch_logs_through(run, env=env)
        ):
            return runner.load_points(self.corners, self.RECORD_ID, **kwargs)

    def write_superseding_record(self, *, correction=True, citation=None):
        records = self.corners.parent / "records"
        records.mkdir(exist_ok=True)
        citation = citation or self.manifest.relative_to(self.root).as_posix()
        note = f"{evidence_store.NO_NEW_SIMULATION}\n" if correction else ""
        (records / f"{self.CORRECTION_ID}.md").write_text(
            f"# Record {self.CORRECTION_ID}\n\n"
            f"{note}- **Links**:\n"
            f"  - Artifact manifest (netlist snapshot + raw logs, stored in the artifact store "
            f"by sha256): `{citation}`\n"
            f"- **Supersedes**: {self.RECORD_ID}\n"
        )

    def test_correction_reads_logs_and_snapshot_under_the_source_object_names(self):
        self.write_superseding_record()
        citation = self.manifest.relative_to(self.root).as_posix()
        self.assertEqual(runner.raw_logs_for(self.corners, self.CORRECTION_ID),
                         runner.RawLogs(citation, stored=True))
        run = self.store()
        with mock.patch.object(evidence_store, "fetch_logs", fetch_logs_through(run)):
            self.assertEqual(runner.log_dir_for(self.corners, self.CORRECTION_ID), self.scratch)
            self.assertEqual(runner.load_points(self.corners, self.CORRECTION_ID), self.POINTS)
        self.assertEqual(
            {cmd[3] for cmd in run.calls if cmd[-1] != "--help"},
            {f"{self.manifest}#{self.EXPERIMENT}/{self.RECORD_ID}/corners/{name}"
             for name in self.LOGS},
        )
        snapshot_name = (f"{self.EXPERIMENT}/{self.RECORD_ID}/netlist-snapshots/"
                         f"{self.RECORD_ID}.spice")
        snapshot = evidence_store.fetch_snapshot(
            self.root, self.root / "sim" / ".work", self.EXPERIMENT, self.CORRECTION_ID,
            klt=sys.executable, env=FAKE_BROKER_ENV, run=fake_klt_get({snapshot_name: "* frozen\n"}),
        )
        self.assertEqual(snapshot, b"* frozen\n")

    def test_supersedes_alone_does_not_redirect_a_simulation(self):
        self.write_superseding_record(correction=False)
        with self.assertRaisesRegex(FileNotFoundError, self.CORRECTION_ID):
            runner.raw_logs_for(self.corners, self.CORRECTION_ID)

    def test_correction_refuses_a_manifest_citation_for_a_different_run(self):
        self.write_superseding_record(citation="manifests/artifacts/another-run.manifest.json")
        with self.assertRaisesRegex(evidence_store.EvidenceStoreError, "expected the artifact manifest"):
            runner.raw_logs_for(self.corners, self.CORRECTION_ID)

    def test_the_logs_are_fetched_into_scratch_and_read_from_there(self):
        self.assertEqual(self.load(self.store()), self.POINTS)
        self.assertEqual(
            {p.name: p.read_text() for p in self.scratch.iterdir()}, self.LOGS
        )
        self.assertEqual(list((self.root / "sim" / self.EXPERIMENT).rglob("*.log")), [])

    def test_a_committed_log_directory_is_read_in_place_even_if_a_manifest_exists(self):
        committed = self.corners / self.RECORD_ID
        committed.mkdir()
        (committed / "tt_27c_3.30v.log").write_text("m_vout = 1.0\n")
        with mock.patch.object(
            evidence_store, "fetch_logs", side_effect=AssertionError("fetched a committed record")
        ):
            self.assertEqual(
                runner.load_points(self.corners, self.RECORD_ID),
                {"tt_27c_3.30v": {"vout": 1.0}},
            )

    def test_without_a_broker_the_record_fails_with_the_fleet_worker_hint(self):
        run = self.store()
        with self.assertRaisesRegex(
            evidence_store.EvidenceStoreError, "KLT_ARTIFACT_BROKER is not set: .*fleet worker"
        ):
            self.load(run, env={})
        self.assertEqual(run.calls, [])
        self.assertFalse((self.root / "sim" / ".work").exists())
        self.assertFalse((self.corners / self.RECORD_ID).exists())

    def test_a_record_with_neither_logs_nor_a_manifest_names_both_places(self):
        missing = "20260101-000000-abcdef0"
        with self.assertRaisesRegex(
            FileNotFoundError,
            rf"no raw logs at .*/an-experiment/corners/{missing}"
            rf" and no artifact manifest at .*/an-experiment-{missing}\.manifest\.json",
        ):
            runner.load_points(self.corners, missing)

    def test_a_stored_record_is_cited_by_its_manifest_without_being_fetched(self):
        with mock.patch.object(
            evidence_store, "fetch_logs", side_effect=AssertionError("fetched to cite")
        ):
            self.assertEqual(
                runner.raw_logs_for(self.corners, self.RECORD_ID),
                runner.RawLogs(
                    "manifests/artifacts/"
                    f"{self.EXPERIMENT}-{self.RECORD_ID}.manifest.json",
                    stored=True,
                ),
            )
        self.assertFalse((self.root / "sim" / ".work").exists())

    def test_a_committed_record_is_cited_by_its_directory_as_it_is_read(self):
        """The reader and the citer agree, manifest or no manifest (#769)."""
        (self.corners / self.RECORD_ID).mkdir()
        with mock.patch.object(
            evidence_store, "fetch_logs", side_effect=AssertionError("fetched a committed record")
        ):
            logs = runner.raw_logs_for(self.corners, self.RECORD_ID)
            self.assertEqual(
                runner.log_dir_for(self.corners, self.RECORD_ID),
                self.corners / self.RECORD_ID,
            )
        self.assertEqual(
            logs,
            runner.RawLogs(
                f"sim/{self.EXPERIMENT}/corners/{self.RECORD_ID}/", stored=False
            ),
        )

    def test_a_record_with_neither_logs_nor_a_manifest_cannot_be_cited(self):
        missing = "20260101-000000-abcdef0"
        with self.assertRaisesRegex(
            FileNotFoundError,
            rf"no raw logs at .*/an-experiment/corners/{missing}"
            rf" and no artifact manifest at .*/an-experiment-{missing}\.manifest\.json",
        ):
            runner.raw_logs_for(self.corners, missing)

    def test_errors_is_passed_through_to_the_fetched_logs(self):
        self.manifest.write_text(
            stored_manifest(
                self.EXPERIMENT, self.RECORD_ID, {"tt_27c_3.30v.log": b"25\xb0C\nm_vout = 1.5\n"}
            )
        )
        run = fake_klt_get(
            {
                f"{self.EXPERIMENT}/{self.RECORD_ID}/corners/tt_27c_3.30v.log":
                    b"25\xb0C\nm_vout = 1.5\n"
            }
        )
        with self.assertRaises(UnicodeDecodeError):
            self.load(run)
        self.assertEqual(
            self.load(run, errors="replace"), {"tt_27c_3.30v": {"vout": 1.5}}
        )


class ParsePrintsTests(unittest.TestCase):
    def test_parses_bare_print_output(self):
        # `print <expr>` (as opposed to `print m_<name>`, which
        # parse_measurements above covers): the raw expression is the key,
        # with no `m_` prefix.
        text = "\n".join(
            [
                "Circuit: * x",
                "@m.xdut.xmoka.m0[id] = 4.728e-09",
                "V(NOKO) = 1.643330117",
                "not a match at all",
                "V(bad) = not_a_number",
            ]
        )
        self.assertEqual(
            runner.parse_prints(text),
            {"@m.xdut.xmoka.m0[id]": 4.728e-09, "V(NOKO)": 1.643330117},
        )

    def test_unconvertible_value_is_skipped_and_keeps_the_last_valid_one(self):
        # Same numeric token as parse_measurements: `.` and `1.2.3` match the
        # pattern and fail in float().
        text = "\n".join(
            ["V(NOKO) = 1.5", "V(NOKO) = .", "V(NOKO) = 1.2.3", "@m.xdut.xmoka.m0[id] = ."]
        )
        self.assertEqual(runner.parse_prints(text), {"V(NOKO)": 1.5})

    def test_repeated_name_keeps_its_last_value_at_its_first_position(self):
        text = "\n".join(["V(NOKO) = 1.0", "@m.xdut.xmoka.m0[id] = 2.0", "V(NOKO) = 3.0"])
        self.assertEqual(
            list(runner.parse_prints(text).items()),
            [("V(NOKO)", 3.0), ("@m.xdut.xmoka.m0[id]", 2.0)],
        )

    def test_empty_text_yields_no_values(self):
        self.assertEqual(runner.parse_prints(""), {})


class RunDeckRawTimeoutTests(unittest.TestCase):
    def _run(self, **kwargs):
        with tempfile.TemporaryDirectory() as tmp:
            control = Path(tmp)
            proc = mock.Mock(stdout="out", stderr="err")
            with mock.patch.object(runner.subprocess, "run", return_value=proc) as run:
                text = runner.run_deck_raw("d", ".end\n", control, **kwargs)
            self.assertEqual(text, "out\nerr")
            self.assertEqual((control / "decks" / "d.spice").read_text(), ".end\n")
            self.assertEqual((control / "logs" / "d.log").read_text(), "out\nerr")
            return run.call_args.kwargs

    def test_default_has_no_timeout(self):
        self.assertIsNone(self._run()["timeout"])

    def test_timeout_is_forwarded(self):
        self.assertEqual(self._run(timeout_s=900)["timeout"], 900)


class RunDeckTraceTests(unittest.TestCase):
    """:func:`runner.run_deck_trace` -- a stale scratch waveform must never
    stand in for the current run's output."""

    GOOD = "0 1 0 2 0 3\n1e-3 1 1e-3 2 1e-3 3\n"

    def _run(self, control, seed=None, write=None, rc=0):
        deck_dir = control / "decks"
        deck_dir.mkdir(parents=True, exist_ok=True)
        if seed is not None:
            (deck_dir / "t.csv").write_text(seed)

        def fake(*a, **kw):
            if write is not None:
                (deck_dir / "t.csv").write_text(write)
            return mock.Mock(stdout="out", stderr="err", returncode=rc)

        with mock.patch.object(runner.subprocess, "run", side_effect=fake):
            return runner.run_deck_trace("d", ".end\n", control, "t.csv", 3)

    def test_fresh_waveform_is_returned_and_scratch_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            control = Path(tmp)
            out, text, rows = self._run(control, write=self.GOOD)
            self.assertEqual(text, self.GOOD)
            self.assertEqual(len(rows), 2)
            self.assertFalse((control / "decks" / "t.csv").exists())

    def test_stale_waveform_is_not_reused_after_failed_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            control = Path(tmp)
            with self.assertRaises(runner.TraceError):
                self._run(control, seed=self.GOOD, rc=1)
            self.assertFalse((control / "decks" / "t.csv").exists())

    def test_unparseable_waveform_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(runner.TraceError):
                self._run(Path(tmp), write="garbage\n")

    def _forwarded(self, **kw):
        """``run_deck_trace(**kw)`` with ``run_deck_raw`` stubbed: what the
        stub received, plus the (output, trace text, rows) the caller got."""
        seen = {}

        def fake(name, text, control_dir, timeout_s=None, backend=None, batch=None):
            seen.update(name=name, timeout_s=timeout_s, backend=backend, batch=batch)
            (control_dir / "decks" / "t.csv").write_text(self.GOOD)
            return "out"

        with tempfile.TemporaryDirectory() as tmp:
            control = Path(tmp)
            (control / "decks").mkdir()
            with mock.patch.object(runner, "run_deck_raw", side_effect=fake):
                result = runner.run_deck_trace("d", ".end\n", control, "t.csv", 3, **kw)
        return seen, result

    def test_default_backend_is_local_with_no_batch_config(self):
        seen, (out, text, rows) = self._forwarded(timeout_s=60)
        self.assertEqual(seen, {"name": "d", "timeout_s": 60,
                                "backend": klt_batch.BACKEND_LOCAL, "batch": None})
        self.assertEqual((out, text, rows), ("out", self.GOOD, [(0.0, 1.0, 2.0, 3.0), (1e-3, 1.0, 2.0, 3.0)]))

    def test_batch_backend_and_config_are_forwarded_to_run_deck_raw(self):
        cfg = klt_batch.BatchConfig(pdk=None, stage_root=Path("/nonexistent/stage"))
        seen, _ = self._forwarded(timeout_s=900, backend=klt_batch.BACKEND_BATCH, batch=cfg)
        self.assertEqual(seen, {"name": "d", "timeout_s": 900,
                                "backend": klt_batch.BACKEND_BATCH, "batch": cfg})


class RunDecksTests(unittest.TestCase):
    """:func:`runner.run_decks` -- the shared thread-pool loop the seven
    control scripts in sim/*/control/ call instead of each redefining it."""

    JOB = ("d_a", "* x\n.end\n")

    def _max_workers(self, n_jobs: int, workers: int) -> int:
        """The ``max_workers`` the helper actually opens its pool with."""
        captured = {}
        real = runner.ThreadPoolExecutor

        def spy(max_workers):
            captured["max_workers"] = max_workers
            return real(max_workers=max_workers)

        jobs = [(f"d{i}", "* x\n.end\n") for i in range(n_jobs)]
        with mock.patch.object(runner, "ThreadPoolExecutor", spy), \
                mock.patch.object(runner, "run_deck", return_value={}):
            runner.run_decks(jobs, Path("/nonexistent"), workers)
        return captured["max_workers"]

    def test_results_are_keyed_by_deck_name_in_jobs_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            control = Path(tmp)
            proc = mock.Mock(stdout="t_rst = 1.0e-06\n", stderr="", returncode=0)
            jobs = [("d_b", "* b\n.end\n"), ("d_a", "* a\n.end\n")]
            with mock.patch.object(runner.subprocess, "run", return_value=proc):
                out = runner.run_decks(jobs, control, 2)
            # Keyed by deck name, in jobs order -- not completion order.
            self.assertEqual(list(out), ["d_b", "d_a"])
            self.assertEqual(out["d_a"], {"t_rst": 1e-06})
            self.assertEqual((control / "decks" / "d_b.spice").read_text(), "* b\n.end\n")

    def test_worker_count_is_clamped_to_the_job_count(self):
        # A caller passing a bare cap of 8 must not open 8 threads for 3 decks.
        self.assertEqual(self._max_workers(3, 8), 3)

    def test_a_cap_below_the_job_count_is_honoured(self):
        self.assertEqual(self._max_workers(10, 4), 4)

    def test_an_empty_job_list_does_not_open_a_zero_worker_pool(self):
        # ThreadPoolExecutor(max_workers=0) raises; the max(1, ...) clamp is
        # what lets every caller pass its cap unconditionally.
        self.assertEqual(self._max_workers(0, 8), 1)

    def test_an_empty_job_list_returns_no_results(self):
        self.assertEqual(runner.run_decks([], Path("/nonexistent"), 8), {})

    def test_the_default_backend_is_local(self):
        with mock.patch.object(runner, "run_deck", return_value={}) as run_deck:
            runner.run_decks([self.JOB], Path("/nonexistent"), 1)
        self.assertEqual(run_deck.call_args.kwargs["backend"], klt_batch.BACKEND_LOCAL)
        self.assertIsNone(run_deck.call_args.kwargs["batch"])

    def test_an_invalid_batch_selection_is_refused_before_any_deck_runs(self):
        # Batch without a config (or an unknown backend) is an error, never a
        # quiet local run -- the same `_require_batch` rule as `run_deck_raw`.
        for kwargs in ({"backend": klt_batch.BACKEND_BATCH, "batch": None},
                       {"backend": "cloud"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(klt_batch.BatchError):
                runner.run_decks([self.JOB], Path("/nonexistent"), 1, **kwargs)


class RunDecksBatchTests(unittest.TestCase):
    """:func:`runner.run_decks` on the batch backend (#810), with the two
    ``klt_batch`` seams stubbed: every deck is translated up front and the
    units are handed to ``klt_batch.run_units`` together, so nothing is
    submitted deck by deck and a deck left without a result is reported."""

    JOBS = (("d_b", "* b\n.end\n"), ("d_a", "* a\n.end\n"), ("d_c", "* c\n.end\n"))
    NAMES = ("d_b", "d_a", "d_c")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.control = Path(tmp.name)
        self.cfg = klt_batch.BatchConfig(pdk=None, stage_root=self.control / "stage")
        self.units = {name: mock.Mock(spec=klt_batch.BatchUnit) for name, _ in self.JOBS}

    def _unit_outcome(self, name, status="ok", message="", log="t_trip = 1.0e-06\n", **kw):
        """A ``UnitOutcome`` for deck ``name``; an ``ok`` one has read a log."""
        log_path = None
        if status == "ok":
            log_path = self.control / "returned-logs" / f"{name}.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(log)
        return klt_batch.UnitOutcome(self.units[name], status, message, log_path=log_path, **kw)

    def _stage(self, group, report=True):
        """A staged request (and, unless ``report`` is False, its kept report)."""
        stage = self.cfg.stage_root / group
        stage.mkdir(parents=True, exist_ok=True)
        (stage / "request.json").write_text(f'{{"group": "{group}"}}')
        kept = stage / "report.json"
        if report:
            kept.write_text('{"corners": []}')
        return stage / "request.json", kept if report else None

    def _run(self, outcomes, workers=2, **kw):
        """``run_decks(self.JOBS, ..., 'batch')``. Returns ``(what the caller
        got -- the result map, or the raised ``DecksFailed`` --, what
        ``run_units`` received, ``translate_deck``'s arguments per deck)``."""
        translated = {}

        def translate(text, **kwargs):
            translated[kwargs["key"]] = (text, kwargs)
            return self.units[kwargs["key"]]

        got = None
        with mock.patch.object(runner.klt_batch, "translate_deck", side_effect=translate), \
                mock.patch.object(runner.klt_batch, "compat_init_lines", return_value=()), \
                mock.patch.object(runner.klt_batch, "run_units", return_value=outcomes) as run_units:
            try:
                got = runner.run_decks(list(self.JOBS), self.control, workers, backend=klt_batch.BACKEND_BATCH,
                                       batch=self.cfg, **kw)
            except runner.DecksFailed as exc:
                got = exc
        return got, run_units.call_args, translated

    def test_every_deck_is_translated_then_all_units_go_to_run_units_together(self):
        request, report = self._stage("g")
        outcomes = [self._unit_outcome(n, request_path=request, report_path=report) for n in self.NAMES]
        result, call, translated = self._run(outcomes)
        # keyed by deck name, in jobs order -- not grouped or completion order
        self.assertEqual(result, {"d_b": {"t_trip": 1e-06}, "d_a": {"t_trip": 1e-06}, "d_c": {"t_trip": 1e-06}})
        # ONE submission for the whole list, units in jobs order, under the
        # control contract (an absent measurement is simply absent), the
        # caller's worker cap and the fleet's whole-job ceiling
        self.assertEqual(call.args[0], [self.units[n] for n in self.NAMES])
        self.assertIs(call.args[1], self.cfg)
        self.assertEqual(call.kwargs, {"tolerate_absent": True, "jobs": 2,
                                       "max_job_seconds": klt_batch.DEFAULT_MAX_JOB_SECONDS,
                                       "copy_group_evidence": True})
        # each deck's own text is written, then translated from the deck directory
        self.assertEqual((self.control / "decks" / "d_a.spice").read_text(), "* a\n.end\n")
        self.assertEqual([text for text, _ in translated.values()], [text for _, text in self.JOBS])
        self.assertEqual([kw["deck_dir"] for _, kw in translated.values()], [self.control / "decks"] * 3)
        log_paths = [kw["log_path"] for _, kw in translated.values()]
        self.assertEqual([path.name for path in log_paths], ["0.log", "1.log", "2.log"])
        self.assertEqual({path.parent.parent for path in log_paths}, {self.control / "logs"})
        self.assertEqual({kw["timeout_s"] for _, kw in translated.values()}, {klt_batch.DEFAULT_TIMEOUT_S})
        self.assertTrue((self.control / "logs" / "d_a.log").is_file())

    def test_the_timeout_is_the_callers_and_the_worker_cap_is_bounded_by_the_deck_count(self):
        outcomes = [self._unit_outcome(n) for n in self.NAMES]
        _, call, translated = self._run(outcomes, workers=8, timeout_s=300)
        self.assertEqual({kw["timeout_s"] for _, kw in translated.values()}, {300})
        self.assertEqual(call.kwargs["jobs"], 3)

    def test_evidence_is_copied_per_deck_from_the_outcome(self):
        request, report = self._stage("g")
        self._run([self._unit_outcome(n, request_path=request, report_path=report) for n in self.NAMES])
        for n in self.NAMES:
            self.assertEqual((self.control / "logs" / f"klt-{n}.request.json").read_text(), '{"group": "g"}')
            self.assertEqual((self.control / "logs" / f"klt-{n}.report.json").read_text(), '{"corners": []}')
            self.assertFalse((self.control / "logs" / f"klt-{n}.refused.txt").exists())

    def test_a_failed_deck_raises_instead_of_returning_a_partial_map(self):
        refused = "klt sim refused or failed for d_a+1 (exit 1): submission refused by the fleet"
        request, _ = self._stage("d_a+1", report=False)
        ok_request, ok_report = self._stage("d_b")
        outcomes = [self._unit_outcome("d_b", request_path=ok_request, report_path=ok_report),
                    self._unit_outcome("d_a", "error", refused, request_path=request),
                    self._unit_outcome("d_c", "error", refused, request_path=request)]
        exc, _, _ = self._run(outcomes)
        self.assertIsInstance(exc, runner.DecksFailed)
        self.assertIsInstance(exc, klt_batch.BatchError)     # what `except BatchError` callers already catch
        self.assertEqual(exc.results, {"d_b": {"t_trip": 1e-06}})
        self.assertEqual(exc.failed, {"d_a": refused, "d_c": refused})
        self.assertEqual(exc.failed_jobs, [("d_a", "* a\n.end\n"), ("d_c", "* c\n.end\n")])
        self.assertIsNone(exc.halted)
        self.assertEqual(
            str(exc).splitlines(),
            [("batch run left 2 of 3 deck(s) without a result (1 came back); resubmit "
              "`failed_jobs` to run only those:"),
             f"  d_a: {refused}",
             f"  d_c: {refused}"],
        )
        # the failed decks keep the request that was refused and a note naming
        # every deck it carried and why; the one that came back has its own pair
        for n in ("d_a", "d_c"):
            self.assertFalse((self.control / "logs" / f"{n}.log").exists())
            self.assertEqual((self.control / "logs" / f"klt-{n}.request.json").read_text(), '{"group": "d_a+1"}')
            self.assertFalse((self.control / "logs" / f"klt-{n}.report.json").exists())
            self.assertEqual(
                (self.control / "logs" / f"klt-{n}.refused.txt").read_text(),
                (f"{n}: no report came back for this deck in this run.\n"
                 "\n"
                 "request: d_a+1 -- decks it carried: d_a, d_c\n"
                 f"why: {refused}\n"),
            )
        self.assertTrue((self.control / "logs" / "d_b.log").is_file())
        self.assertEqual((self.control / "logs" / "klt-d_b.report.json").read_text(), '{"corners": []}')

    def test_a_resubmitted_deck_sheds_its_earlier_refusal_note(self):
        (self.control / "logs").mkdir()
        note = self.control / "logs" / "klt-d_a.refused.txt"
        note.write_text("stale\n")
        request, report = self._stage("g")
        self._run([self._unit_outcome(n, request_path=request, report_path=report) for n in self.NAMES])
        self.assertFalse(note.exists())

    def test_a_deck_never_staged_gets_the_note_and_no_request_copy(self):
        halted = "not submitted: an earlier request in this run was rejected: fleet job j"
        exc, _, _ = self._run([self._unit_outcome(n, "error", halted) for n in self.NAMES])
        self.assertEqual(exc.results, {})
        self.assertEqual(exc.failed_jobs, list(self.JOBS))
        for n in self.NAMES:
            self.assertFalse((self.control / "logs" / f"klt-{n}.request.json").exists())
            self.assertIn("request: none (the deck was never staged)\n", (self.control / "logs" / f"klt-{n}.refused.txt").read_text())

    def test_a_halted_run_is_named_on_the_exception(self):
        fatal = "fleet job j: runner_compatibility='mismatch' (runner klt '0.0.1', client klt '0.0.0')"
        halted = f"an earlier request in this run was rejected: {fatal}"
        self.cfg.halted = halted               # what `_submit` leaves on a run-wide fatal rejection
        exc, _, _ = self._run([self._unit_outcome("d_b", "error", f"not submitted: {halted}"),
                               self._unit_outcome("d_a", "error", fatal),
                               self._unit_outcome("d_c", "error", f"not submitted: {halted}")])
        self.assertEqual(exc.halted, halted)
        self.assertEqual(exc.results, {})
        self.assertEqual(exc.failed_jobs, list(self.JOBS))
        self.assertIn(f"halted on this BatchConfig ({halted}); build a fresh one to resubmit", str(exc))

    def test_the_failure_listing_is_capped_but_every_deck_stays_on_the_exception(self):
        cfg = klt_batch.BatchConfig(pdk=None, stage_root=self.control / "stage")
        units = {f"d{i}": mock.Mock(spec=klt_batch.BatchUnit) for i in range(30)}
        jobs = [(name, "* x\n.end\n") for name in units]
        outcomes = [klt_batch.UnitOutcome(units[f"d{i}"], "error", f"why {i}") for i in range(30)]
        with mock.patch.object(runner.klt_batch, "translate_deck", side_effect=lambda text, key, **kw: units[key]), \
                mock.patch.object(runner.klt_batch, "compat_init_lines", return_value=()), \
                mock.patch.object(runner.klt_batch, "run_units", return_value=outcomes), \
                self.assertRaises(runner.DecksFailed) as caught:
            runner.run_decks(jobs, self.control, 1, backend=klt_batch.BACKEND_BATCH, batch=cfg)
        exc = caught.exception
        self.assertEqual(len(exc.failed), 30)
        self.assertEqual(len(exc.failed_jobs), 30)
        listing = str(exc).splitlines()
        self.assertIn("30 of 30 deck(s) without a result (none came back)", listing[0])
        self.assertEqual([ln[:5] for ln in listing[1:11]], [f"  d{i}:" for i in range(10)])
        self.assertEqual(listing[-1], "  ... and 20 more (every deck is in `failed`)")


class ParseBareMeasurementsTests(unittest.TestCase):
    def test_parses_find_when_output(self):
        # `.measure ... find`/`when` output: "name = value", no `at=` suffix.
        text = "\n".join(["t_vpor = 1.234500e-03", "vref_pre = 1.197791048"])
        self.assertEqual(
            runner.parse_bare_measurements(text),
            {"t_vpor": 1.2345e-03, "vref_pre": 1.197791048},
        )

    def test_parses_min_max_output_with_trailing_at(self):
        # `.measure ... min`/`max` output additionally appends "at= <time>",
        # which must not prevent the value from parsing.
        text = "praw_r_min = 4.500000e-01 at= 2.030000e-03"
        self.assertEqual(runner.parse_bare_measurements(text), {"praw_r_min": 0.45})

    def test_non_matching_and_non_numeric_lines_are_skipped(self):
        text = "\n".join(
            [
                "Circuit: * x",
                "rst_min = not_a_number",
                "t_rst = 5.0e-04",
            ]
        )
        self.assertEqual(runner.parse_bare_measurements(text), {"t_rst": 5.0e-04})

    def test_unconvertible_value_is_skipped_and_keeps_the_last_valid_one(self):
        # This pattern's numeric token is any run of sign, digit, `.` and
        # `e`/`E` characters, so `1e`, `--` and `1.2.3` all match and fail in
        # float() -- unlike `not_a_number` above, which never matches.
        text = "\n".join(
            [
                "t_rst = 5.0e-04",
                "t_rst = 1e",
                "t_rst = --",
                "t_rst = 1.2.3 at= 2.030000e-03",
                "rst_min = e",
            ]
        )
        self.assertEqual(runner.parse_bare_measurements(text), {"t_rst": 5.0e-04})

    def test_repeated_name_keeps_its_last_value_at_its_first_position(self):
        text = "\n".join(["t_rst = 1.0", "rst_min = 2.0 at= 2.030000e-03", "t_rst = 3.0"])
        self.assertEqual(
            list(runner.parse_bare_measurements(text).items()),
            [("t_rst", 3.0), ("rst_min", 2.0)],
        )

    def test_empty_text_yields_no_values(self):
        self.assertEqual(runner.parse_bare_measurements(""), {})


class ReadBareLogsTests(unittest.TestCase):
    def test_reads_sorted_logs_scoped_by_pattern(self):
        with tempfile.TemporaryDirectory() as tmp:
            control = Path(tmp)
            logs = control / "logs"
            logs.mkdir()
            (logs / "na-b.log").write_text("t_rst = 2.0e-03\n")
            (logs / "na-a.log").write_text("t_rst = 1.0e-03\n")
            (logs / "edge-x.log").write_text("t_rst = 9.0e-03\n")
            scoped = runner.read_bare_logs(control, "na-*.log")
            self.assertEqual(list(scoped), ["na-a", "na-b"])
            self.assertEqual(scoped["na-a"], {"t_rst": 1.0e-03})
            self.assertEqual(len(runner.read_bare_logs(control)), 3)

    def test_missing_or_empty_log_dir_yields_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(runner.read_bare_logs(Path(tmp)), {})


class FindCrossingsTests(unittest.TestCase):
    ROWS = [
        (0.0, 0.0),
        (1.0, 0.0),
        (2.0, 2.0),  # rises through thresh=1 between t=1 and t=2
        (3.0, 2.0),
        (4.0, -1.0),  # falls through thresh=1 between t=3 and t=4
    ]

    def test_finds_rise_and_fall_with_no_t0(self):
        # run_chatter_probe.py's call shape: no t0, scan every row.
        self.assertEqual(
            runner.find_crossings(self.ROWS, 1, 1.0),
            [(2.0, "rise"), (4.0, "fall")],
        )

    def test_t0_skips_crossings_before_the_given_timestamp(self):
        # run_glitch_probe.py's call shape: skip until t0.
        self.assertEqual(
            runner.find_crossings(self.ROWS, 1, 1.0, t0=2.5),
            [(4.0, "fall")],
        )

    def test_interpolate_linearly_interpolates_crossing_times(self):
        # run_starved_window.py's call shape: no t0, interpolated times.
        crossings = runner.find_crossings(self.ROWS, 1, 1.0, interpolate=True)
        self.assertEqual([kind for _, kind in crossings], ["rise", "fall"])
        self.assertAlmostEqual(crossings[0][0], 1.5)  # y 0 -> 2 through 1: halfway
        self.assertAlmostEqual(crossings[1][0], 3.0 + 1.0 / 3.0)  # y 2 -> -1 through 1: one third

    def test_interpolate_composes_with_t0(self):
        # run_deglitch_asym_probe.py's call shape: t0 plus interpolated times.
        crossings = runner.find_crossings(self.ROWS, 1, 1.0, t0=2.5, interpolate=True)
        self.assertEqual([kind for _, kind in crossings], ["fall"])
        self.assertAlmostEqual(crossings[0][0], 3.0 + 1.0 / 3.0)


class InterpolateTraceTests(unittest.TestCase):
    ROWS = [
        (0.0, 0.0),
        (1.0, 2.0),
        (1.0, 6.0),  # duplicate timestamp
        (3.0, 8.0),
    ]

    def test_interpolates_between_bracketing_samples(self):
        self.assertAlmostEqual(runner.interpolate_trace(self.ROWS, 1, 0.5), 1.0)
        # Past the duplicate pair the bracket is (1, 6) -> (3, 8).
        self.assertAlmostEqual(runner.interpolate_trace(self.ROWS, 1, 2.0), 7.0)

    def test_clamps_at_both_endpoints(self):
        self.assertEqual(runner.interpolate_trace(self.ROWS, 1, -1.0), 0.0)
        self.assertEqual(runner.interpolate_trace(self.ROWS, 1, 0.0), 0.0)
        self.assertEqual(runner.interpolate_trace(self.ROWS, 1, 3.0), 8.0)
        self.assertEqual(runner.interpolate_trace(self.ROWS, 1, 9.0), 8.0)

    def test_exact_sample_timestamp_returns_that_sample_value(self):
        self.assertEqual(runner.interpolate_trace(self.ROWS, 1, 1.0), 2.0)

    def test_duplicate_timestamps_never_divide_by_a_zero_span(self):
        # rows[1] and rows[2] share t=1; a query at that timestamp resolves to
        # the first row at or after it (rows[1]), including when the duplicate
        # pair sits at the head of the trace.
        self.assertEqual(runner.interpolate_trace(self.ROWS, 1, 1.0), 2.0)
        head_dupes = [(1.0, 2.0), (1.0, 6.0), (3.0, 8.0)]
        self.assertEqual(runner.interpolate_trace(head_dupes, 1, 1.0), 2.0)

    def test_empty_rows_yield_nan(self):
        self.assertTrue(math.isnan(runner.interpolate_trace([], 1, 0.0)))


class ParseWrdataTraceTests(unittest.TestCase):
    def test_parses_a_well_formed_multi_probe_trace(self):
        # wrdata emits "t v0 t v1 t v2 ..." -- one (t, value) pair per probe.
        text = "\n".join(
            [
                "0.000000e+00 1.0 0.000000e+00 2.0 0.000000e+00 3.0",
                "1.000000e-06 1.1 1.000000e-06 2.1 1.000000e-06 3.1",
            ]
        )
        self.assertEqual(
            runner.parse_wrdata_trace(text, 3),
            [(0.0, 1.0, 2.0, 3.0), (1e-6, 1.1, 2.1, 3.1)],
        )

    def test_skips_a_line_with_the_wrong_field_count(self):
        text = "\n".join(
            [
                "0.000000e+00 1.0 0.000000e+00 2.0",  # short: only 1 probe's worth
                "1.000000e-06 1.1 1.000000e-06 2.1 1.000000e-06 3.1",
            ]
        )
        self.assertEqual(runner.parse_wrdata_trace(text, 3), [(1e-6, 1.1, 2.1, 3.1)])

    def test_skips_a_line_with_a_non_numeric_field(self):
        text = "\n".join(
            [
                "0.000000e+00 not_a_number 0.000000e+00 2.0",
                "1.000000e-06 1.1 1.000000e-06 2.1",
            ]
        )
        self.assertEqual(runner.parse_wrdata_trace(text, 2), [(1e-6, 1.1, 2.1)])

    def test_empty_trace_text_yields_no_rows(self):
        self.assertEqual(runner.parse_wrdata_trace("", 3), [])

    def test_n_probes_genuinely_generalizes_arity(self):
        # A 2-probe caller (e.g. run_depth_sweep.py's 6-tuple PROBES) and a
        # 3-probe caller (run_glitch_probe.py / run_chatter_probe.py) must
        # both parse correctly from the same function, driven only by the
        # n_probes argument -- not a hardcoded arity.
        two_probe_line = "0.0 1.0 0.0 2.0"
        three_probe_line = "0.0 1.0 0.0 2.0 0.0 3.0"
        self.assertEqual(runner.parse_wrdata_trace(two_probe_line, 2), [(0.0, 1.0, 2.0)])
        self.assertEqual(
            runner.parse_wrdata_trace(three_probe_line, 3), [(0.0, 1.0, 2.0, 3.0)]
        )
        # Wrong arity for the given text is correctly rejected either way.
        self.assertEqual(runner.parse_wrdata_trace(two_probe_line, 3), [])
        self.assertEqual(runner.parse_wrdata_trace(three_probe_line, 2), [])


class RemoveNetlistDeviceTests(unittest.TestCase):
    # Mirrors the real convention: a device line optionally followed by
    # ngspice '+' continuation lines, embedded among unrelated lines.
    TEXT = (
        "* preamble\n"
        "XOTHER A B C nfet_03v3\n"
        "XMRLK ND1 RESETn VSS VSS nfet_03v3\n"
        "+ l=0.28u w=3u\n"
        "+ m=1\n"
        "XLAST D E F pfet_03v3\n"
    )

    def test_deletes_the_matching_line_and_its_continuations(self):
        self.assertEqual(
            runner.remove_netlist_device(self.TEXT, "XMRLK ND1 RESETn VSS VSS nfet_03v3", "dut.spice"),
            "* preamble\nXOTHER A B C nfet_03v3\nXLAST D E F pfet_03v3\n",
        )

    def test_a_line_with_no_continuations_is_deleted_alone(self):
        text = "A\nXHEAD rest of line\nB\n"
        self.assertEqual(
            runner.remove_netlist_device(text, "XHEAD", "dut.spice"), "A\nB\n"
        )

    def test_no_match_raises_with_the_source_named(self):
        with self.assertRaises(SystemExit) as ctx:
            runner.remove_netlist_device("no such device here\n", "XMRLK", "dut.spice")
        self.assertIn("found 0", str(ctx.exception))
        self.assertIn("dut.spice", str(ctx.exception))

    def test_multiple_matches_raises_with_the_count(self):
        text = "XMRLK one\nXMRLK two\n"
        with self.assertRaises(SystemExit) as ctx:
            runner.remove_netlist_device(text, "XMRLK", "dut.spice")
        self.assertIn("found 2", str(ctx.exception))


class _StubPoint:
    def __init__(self, corner_id):
        self.corner_id = corner_id


class _StubResult:
    def __init__(self, corner_id, measurements, status="ok"):
        self.point = _StubPoint(corner_id)
        self.measurements = measurements
        self.status = status


class ChecksTests(unittest.TestCase):
    def setUp(self):
        self.results = [
            _StubResult("a", {"v": 1.0}),
            _StubResult("b", {"v": 1.2}),
            _StubResult("c", {"v": 0.8}),
        ]
        self.summary = report.summarize(self.results, ["v"])

    def test_summary_finds_the_extremes(self):
        stats = self.summary["v"]
        self.assertEqual((stats["min"], stats["min_at"]), (0.8, "c"))
        self.assertEqual((stats["max"], stats["max_at"]), (1.2, "b"))
        self.assertAlmostEqual(stats["spread_pct"], 40.0)

    def test_min_max_violations_are_reported_with_their_corner(self):
        failures = report.evaluate_checks({"v": {"min": 0.9}}, self.results, self.summary)
        self.assertEqual(len(failures), 1)
        self.assertEqual((failures[0]["kind"], failures[0]["at"]), ("min", "c"))

    def test_current_ceilings_in_harness_and_batch_requests(self):
        tb = testbench.load(SIM_DIR / "temp-accuracy-vt")
        specs = {s.spec_row: s for s in runner.batch_measurement_specs(tb)}
        for row, name, ceiling in (
            ("por-iq", "iq_por_ua", 3.0),
            ("temp-iq", "temp_iq_ua", 20.0),
            ("iq-total", "iq_total_ua", 21.0),
        ):
            with self.subTest(row=row):
                below = math.nextafter(ceiling, -math.inf)
                results = [_StubResult("equal", {name: ceiling}), _StubResult("below", {name: below})]
                failures = report.evaluate_checks({name: tb.checks[name]}, results, {})
                self.assertEqual(failures, [{"measurement": name, "kind": "exclusive_max",
                                             "limit": ceiling, "value": ceiling, "at": "equal"}])
                self.assertEqual(specs[row].limits(), {"max": below})

    def test_max_spread_violation(self):
        failures = report.evaluate_checks(
            {"v": {"max_spread_pct": 10.0}}, self.results, self.summary
        )
        self.assertEqual(failures[0]["kind"], "max_spread_pct")

    def test_min_spread_catches_a_grid_that_never_moved(self):
        flat = [_StubResult("a", {"v": 1.0}), _StubResult("b", {"v": 1.0})]
        summary = report.summarize(flat, ["v"])
        failures = report.evaluate_checks({"v": {"min_spread_pct": 5.0}}, flat, summary)
        self.assertEqual(failures[0]["kind"], "min_spread_pct")

    def test_passing_checks_produce_no_failures(self):
        self.assertEqual(
            report.evaluate_checks(
                {"v": {"min": 0.5, "max": 1.5, "max_spread_pct": 50.0}},
                self.results,
                self.summary,
            ),
            [],
        )


class RecordIdTests(unittest.TestCase):
    def test_record_id_matches_the_ratified_shape(self):
        """sim/README.md: <record-id> is <YYYYMMDD>-<HHMMSS>-<short-git-sha>."""
        when = datetime.datetime(2026, 7, 29, 15, 30, 0, tzinfo=datetime.timezone.utc)
        self.assertEqual(report.format_record_id("1a7ef75", when), "20260729-153000-1a7ef75")
        self.assertRegex(
            report.format_record_id("1a7ef75", when), r"^\d{8}-\d{6}-[0-9a-f]{7}$"
        )

    def test_allocation_never_reuses_an_existing_record_id(self):
        when = datetime.datetime(2026, 7, 29, 15, 30, 0, tzinfo=datetime.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            records = Path(tmp)
            first = report.allocate_record_id(SIM_DIR, records, when)
            (records / f"{first}.md").write_text("# first\n")
            second = report.allocate_record_id(SIM_DIR, records, when)
            self.assertNotEqual(first, second)
            self.assertRegex(second, r"^\d{8}-\d{6}-")
            # the existing record was not touched
            self.assertEqual((records / f"{first}.md").read_text(), "# first\n")

    def _experiment(self, tmp):
        experiment = Path(tmp) / "an-experiment"
        (experiment / report.RECORDS_DIR).mkdir(parents=True)
        return experiment

    def test_provision_claims_ids_exclusively_across_processes(self):
        """`allocate_record_id` reserves nothing, so the exclusive scratch
        directory is what keeps two concurrent runs off one record id."""
        import subprocess
        import sys
        import time

        code = (
            "import sys\n"
            "from pathlib import Path\n"
            f"sys.path.insert(0, {str(SIM_DIR)!r})\n"
            "from harness import cliutil, report\n"
            "while __import__('time').time() < float(sys.argv[3]): pass\n"
            "print(cliutil.provision_record(Path(sys.argv[1]), Path(sys.argv[2]),"
            " Path(sys.argv[1]) / report.RECORDS_DIR, 'an-experiment', True)[0])\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            experiment = self._experiment(tmp)
            go = str(time.time() + 1.5)
            procs = [
                subprocess.Popen(
                    [sys.executable, "-I", "-c", code,
                     str(experiment), str(Path(tmp) / "work"), go],
                    stdout=subprocess.PIPE, text=True,
                )
                for _ in range(2)
            ]
            ids = [p.communicate()[0].strip() for p in procs]
            self.assertEqual(len(set(ids)), 2, ids)
            # ...and no run left anything behind in the tracked evidence tree.
            self.assertFalse((experiment / report.CORNERS_DIR).exists())

    def test_existing_logs_or_snapshot_without_summary_block_reuse(self):
        when = datetime.datetime(2026, 10, 8, 12, 0, 0, tzinfo=datetime.timezone.utc)
        git = {"short": "abcdef0"}
        with tempfile.TemporaryDirectory() as tmp:
            experiment = self._experiment(tmp)
            records = experiment / report.RECORDS_DIR
            (experiment / report.CORNERS_DIR / "20261008-120000-abcdef0").mkdir(parents=True)
            (experiment / report.SNAPSHOT_DIR).mkdir()
            (experiment / report.SNAPSHOT_DIR / "20261008-120001-abcdef0.spice").write_text("x")
            got = report.allocate_record_id(SIM_DIR, records, when, git=git)
            self.assertEqual(got, "20261008-120002-abcdef0")

    def test_provision_no_write_reserves_no_evidence(self):
        from harness import cliutil

        with tempfile.TemporaryDirectory() as tmp:
            experiment = self._experiment(tmp)
            work = Path(tmp) / "work"
            rid, workdir, log_dir, _, _ = cliutil.provision_record(
                SIM_DIR, work, experiment / report.RECORDS_DIR, "an-experiment", True
            )
            self.assertIsNone(log_dir)
            self.assertTrue(workdir.is_dir())
            self.assertFalse((experiment / report.CORNERS_DIR).exists())

    def test_snapshot_and_derived_writes_are_exclusive(self):
        from harness import cliutil

        with tempfile.TemporaryDirectory() as tmp:
            existing = Path(tmp) / "r.md"
            existing.write_bytes(b"keep\n")
            with self.assertRaises(report.RecordExists):
                report.write_exclusive(existing, "new")
            with self.assertRaises(report.RecordExists):
                cliutil.write_derived_record("new", Path(tmp), "r.md")
            self.assertEqual(existing.read_bytes(), b"keep\n")

    def test_write_record_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            experiment = Path(tmp) / "an-experiment"
            (experiment / report.RECORDS_DIR).mkdir(parents=True)
            (experiment / report.RECORDS_DIR / "20260729-153000-abc1234.md").write_text("keep\n")
            with self.assertRaises(report.RecordExists):
                report.write_record(
                    {"record_id": "20260729-153000-abc1234"}, experiment
                )


class MatrixConformanceTests(unittest.TestCase):
    """sim/README.md requires the full mandated matrix, or a stated reason."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tb_dir = Path(self.tmp.name) / "an-experiment" / "testbench"
        tb_dir.mkdir(parents=True)
        (tb_dir / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (tb_dir / "tb.json").write_text(
            json.dumps({"name": "x", "netlist": "x.spice", "measure": {"vout": "v(out)"}})
        )
        self.tb = testbench.load(tb_dir)

    def _grid(self, corner_names, temps, supplies):
        return corners.build_grid(corners.resolve_corners(corner_names), temps, supplies)

    def test_full_matrix_is_recognised(self):
        grid = self._grid(["full"], (-40, 27, 125), corners.supply_points(3.3, 0.10))
        self.assertEqual(report.matrix_conformance(self.tb, grid), {"full": True, "missing": []})

    def test_mos_only_grid_omits_passive_binding_corner(self):
        grid = self._grid(["mos"], (-40, 27, 125), corners.supply_points())
        result = report.matrix_conformance(self.tb, grid)
        self.assertFalse(result["full"])
        self.assertIn("bjt_ff_125c_3.30v", " ".join(result["missing"]))

    def test_missing_combination_with_every_axis_present(self):
        grid = self.tb.required_grid()
        result = report.matrix_conformance(self.tb, grid[:-1])
        self.assertFalse(result["full"])
        self.assertIn(grid[-1].corner_id, " ".join(result["missing"]))

    def test_missing_temperature_is_flagged(self):
        grid = self._grid(["mos"], (27,), corners.supply_points(3.3, 0.10))
        result = report.matrix_conformance(self.tb, grid)
        self.assertFalse(result["full"])
        self.assertTrue(any("temperature" in m for m in result["missing"]))

    def test_missing_supply_and_process_are_flagged(self):
        grid = self._grid(["tt"], (-40, 27, 125), [3.3])
        result = report.matrix_conformance(self.tb, grid)
        self.assertFalse(result["full"])
        self.assertTrue(any("supply" in m for m in result["missing"]))
        self.assertTrue(any("process" in m for m in result["missing"]))

    def test_full_grid_with_every_point_dead_is_still_a_full_matrix(self):
        """matrix_conformance (grid shape) and total_failure (point outcomes)
        are orthogonal -- a full-shaped grid where every point errored is
        still "full" here; it's report.total_failure() that catches it."""
        grid = self._grid(["full"], (-40, 27, 125), corners.supply_points(3.3, 0.10))
        result = report.matrix_conformance(self.tb, grid)
        self.assertTrue(result["full"])


class TotalFailureTests(unittest.TestCase):
    """#193: a run where every point died is an environment problem, not
    simulation evidence -- the same treatment an unjustified PVT subset
    already gets, via a distinct, orthogonal signal."""

    def test_every_point_errored_is_a_total_failure(self):
        results = [
            runner.PointResult(point=_StubPoint("a"), status="error", message="timed out"),
            runner.PointResult(point=_StubPoint("b"), status="error", message="timed out"),
        ]
        self.assertTrue(report.total_failure(results))

    def test_every_point_failed_or_errored_is_a_total_failure(self):
        """"failed" (ran, but no measurement parsed) counts the same as
        "error" (didn't run to completion) -- neither is "ok"."""
        results = [
            runner.PointResult(point=_StubPoint("a"), status="failed", message="no meas"),
            runner.PointResult(point=_StubPoint("b"), status="error", message="timed out"),
        ]
        self.assertTrue(report.total_failure(results))

    def test_one_ok_point_among_many_dead_ones_is_not_a_total_failure(self):
        """0 < points_ok < len(results) is the ordinary, recordable mixed
        case (status "error", exit 2) -- this guard must not over-tighten
        and refuse that too."""
        results = [
            runner.PointResult(point=_StubPoint("a"), status="ok", measurements={"v": 1.0}),
            runner.PointResult(point=_StubPoint("b"), status="error", message="timed out"),
            runner.PointResult(point=_StubPoint("c"), status="error", message="timed out"),
        ]
        self.assertFalse(report.total_failure(results))

    def test_all_points_ok_is_not_a_total_failure(self):
        results = [
            runner.PointResult(point=_StubPoint("a"), status="ok", measurements={"v": 1.0}),
            runner.PointResult(point=_StubPoint("b"), status="ok", measurements={"v": 1.1}),
        ]
        self.assertFalse(report.total_failure(results))

    def test_no_points_at_all_is_not_a_total_failure(self):
        """Nothing to have failed -- distinct from "ran and every point died"."""
        self.assertFalse(report.total_failure([]))


class RecordRenderingTests(unittest.TestCase):
    """The rendered record carries exactly the fields sim/README.md lists."""

    RATIFIED_FIELDS = (
        "Record ID",
        "Claim",
        "Netlist provenance",
        "Corner matrix run",
        "Statistical convention",
        "Result",
        "Links",
        "Timestamp / author",
        "Supersedes",
    )

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        tb_dir = root / "smoke-bias" / "testbench"
        tb_dir.mkdir(parents=True)
        (tb_dir / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (tb_dir / "tb.json").write_text(
            json.dumps(
                {
                    "name": "smoke-bias",
                    "netlist": "x.spice",
                    "measure": {"vout": "v(out)"},
                    "checks": {"vout": {"min": 0.0, "max": 10.0}},
                }
            )
        )
        self.tb = testbench.load(tb_dir)
        self.pdk = fake_pdk(root / "gf180mcuD")
        self.points = self.tb.required_grid()
        self.results = [
            runner.PointResult(point=p, status="ok", measurements={"vout": 1.0 + i * 0.01})
            for i, p in enumerate(self.points)
        ]
        self.record = self._record()

    def _record(self, **extra):
        return published(report.build_record(
            tb=self.tb,
            pdk=self.pdk,
            points=self.points,
            results=self.results,
            ngspice="ngspice-46",
            repo_root=SIM_DIR,
            record_id="20260729-153000-1a7ef75",
            started_utc="2026-07-29T15:30:00+00:00",
            wall_seconds=9.5,
            claim="spec/temp-por.md#example",
            **extra,
        ), "smoke-bias")

    #: What `klt_batch.batch_provenance()` hands the record builder (#468).
    BATCH_PROVENANCE = {
        "backend": "batch",
        "models_lib_sha256": "f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24",
        "models_lib_comparison": "match",
        "jobs": [{
            "job_id": "klt-sim-8613ddc8115a",
            "runner_models_lib_sha256":
                "f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24",
            "models_lib_sha256":
                "f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24",
            "comparison": {"status": "match"},
            "klt_models_lib_comparison": "match",
        }],
    }

    def test_a_local_backend_record_is_unchanged_by_the_batch_provenance_field(self):
        """#468 adds `environment.batch` for a fleet run only: a local record
        must be identical in JSON and in markdown, not merely similar."""
        self.assertNotIn("batch", self.record["environment"])
        explicit_local = self._record(batch=None)
        self.assertEqual(explicit_local, self.record)
        self.assertEqual(report.render_record(explicit_local, "smoke-bias"),
                         report.render_record(self.record, "smoke-bias"))
        self.assertNotIn("fleet runner", report.render_record(self.record, "smoke-bias"))

    def test_public_record_identifies_pdk_without_the_workers_install_path(self):
        pdk = self.record["environment"]["pdk"]
        pdk.update(path="/worker/install/gf180mcuD", discovered_via="search_root:/worker/install")
        text = report.render_record(self.record, "smoke-bias")
        self.assertIn(f"- PDK: {pdk['variant']} @ open_pdks `{pdk['open_pdks_version']}`\n", text)
        self.assertNotIn("/worker/install", text)

    def test_a_batch_record_names_the_pdk_the_fleet_runner_read(self):
        record = self._record(batch=self.BATCH_PROVENANCE)
        self.assertEqual(record["environment"]["batch"], self.BATCH_PROVENANCE)
        # the ONLY JSON difference from the local record is that one key
        env = dict(record["environment"])
        env.pop("batch")
        self.assertEqual(env, self.record["environment"])
        self.assertEqual({k: v for k, v in record.items() if k != "environment"},
                         {k: v for k, v in self.record.items() if k != "environment"})

        text = report.render_record(record, "smoke-bias")
        local_lines = report.render_record(self.record, "smoke-bias").splitlines()
        lines = text.splitlines()
        # the new lines sit directly under `- PDK:`, and nothing else moved
        pdk_at = next(i for i, ln in enumerate(lines) if ln.startswith("- PDK: "))
        added = lines[pdk_at + 1:pdk_at + 4]
        self.assertEqual(lines[:pdk_at + 1] + lines[pdk_at + 4:], local_lines)
        self.assertIn("f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24",
                      added[0])
        self.assertIn("PDK the fleet runner read: match", added[1])
        self.assertIn("klt-sim-8613ddc8115a", added[2])
        self.assertIn("match", added[2])

    def test_a_batch_record_that_could_not_compare_says_so_rather_than_match(self):
        provenance = {
            "backend": "batch",
            "models_lib_sha256": None,
            "models_lib_comparison": "not_comparable",
            "jobs": [{
                "job_id": "klt-sim-older-runner",
                "runner_models_lib_sha256": None,
                "models_lib_sha256": None,
                "comparison": {"status": "not_comparable",
                               "reason": "runner_hash_unavailable"},
                "klt_models_lib_comparison": None,
            }],
        }
        text = report.render_record(self._record(batch=provenance), "smoke-bias")
        self.assertIn("PDK the fleet runner read: not_comparable", text)
        self.assertIn("runner_hash_unavailable", text)
        self.assertIn("not reported", text)
        self.assertIn("- PDK model library sha256 (this host): `unavailable`", text)

    def test_every_ratified_field_is_present_and_in_order(self):
        text = report.render_record(self.record, "smoke-bias")
        positions = []
        for field in self.RATIFIED_FIELDS:
            marker = f"**{field}**"
            self.assertIn(marker, text, f"missing ratified field {field!r}")
            positions.append(text.index(marker))
        self.assertEqual(positions, sorted(positions), "fields are out of ratified order")

    def test_links_point_at_the_ratified_paths(self):
        """Post-DR-030 a record's raw bytes are cited as one artifact
        manifest; the tracked `corners/` and `netlist-snapshots/` paths of a
        pre-DR-030 record are never emitted for a new one."""
        text = report.render_record(self.record, "smoke-bias")
        self.assertIn("sim/smoke-bias/testbench/x.spice", text)
        self.assertIn(
            "manifests/artifacts/smoke-bias-20260729-153000-1a7ef75.manifest.json", text
        )
        self.assertNotIn("sim/smoke-bias/netlist-snapshots/", text)
        self.assertNotIn("sim/smoke-bias/corners/", text)

    def test_rendering_a_record_with_no_published_manifest_is_refused(self):
        """DR-030 leaves no fallback that cites uncommitted tracked-tree
        paths: a record whose bytes were never published must fail loudly."""
        unpublished = dict(self.record)
        del unpublished["evidence_manifest"]
        with self.assertRaises(ValueError) as caught:
            report.render_record(unpublished, "smoke-bias")
        self.assertIn("evidence_manifest", str(caught.exception))

    def test_result_table_uses_corner_ids_and_reports_overall_verdict(self):
        text = report.render_record(self.record, "smoke-bias")
        self.assertIn("`tt_-40c_2.97v`", text)
        self.assertIn("`ff_125c_3.63v`", text)
        self.assertIn("**Overall: PASS**", text)

    def test_a_full_matrix_run_says_so(self):
        text = report.render_record(self.record, "smoke-bias")
        self.assertIn("Full PVT matrix per CLAUDE.md", text)

    def test_environment_section_names_the_real_pdk_provenance(self):
        text = report.render_record(self.record, "smoke-bias")
        provenance = self.pdk.provenance()
        self.assertIn(str(provenance["open_pdks_version"]), text)
        self.assertIn(provenance["variant"], text)
        self.assertNotIn("open_pdks `None`", text)

    def test_git_state_is_taken_from_the_caller_not_resampled(self):
        """The harness dirties the tree by writing logs; provenance is pre-run."""
        pre_run = {"commit": "f" * 40, "short": "fffffff", "branch": "main", "dirty": False}
        env = report.environment(self.pdk, "ngspice-46", SIM_DIR, pre_run)
        self.assertEqual(env["git"], pre_run)

    def test_a_dirty_tree_is_called_out_in_netlist_provenance(self):
        dirty = dict(self.record)
        dirty["environment"] = dict(self.record["environment"])
        dirty["environment"]["git"] = {
            "commit": "f" * 40, "short": "fffffff", "branch": "main", "dirty": True,
        }
        text = report.render_record(dirty, "smoke-bias")
        self.assertIn("dirty working tree", text)

    def test_a_derived_record_quotes_its_source_record_not_a_manifest(self):
        """Since #86 an experiment has two manifests; a derivation has one DUT.

        The source record is append-only, so quoting it is the only answer
        that cannot be retroactively changed by a later manifest.
        """
        experiment = self.tb.experiment_dir
        records = experiment / report.RECORDS_DIR
        records.mkdir(parents=True, exist_ok=True)
        (records / "20260729-153000-1a7ef75.md").write_text(
            "# Record 20260729-153000-1a7ef75\n\n"
            "- **Netlist provenance**: schematic (`sim/smoke-bias/testbench/x.spice`)\n"
        )
        self.assertEqual(
            report.source_provenance(experiment, "20260729-153000-1a7ef75"),
            "schematic (`sim/smoke-bias/testbench/x.spice`)",
        )

    def test_an_extracted_source_records_caveat_is_carried_through(self):
        experiment = self.tb.experiment_dir
        records = experiment / report.RECORDS_DIR
        records.mkdir(parents=True, exist_ok=True)
        (records / "20260811-120000-1a7ef75.md").write_text(
            "# Record\n\n- **Netlist provenance**: extracted "
            "(`sim/smoke-bias/testbench-postlayout/x.spice`) — XCC is IDEAL, "
            "not drawn; 4 body nets tied per AUDIT.md\n"
        )
        got = report.source_provenance(experiment, "20260811-120000-1a7ef75")
        self.assertTrue(got.startswith("extracted"))
        self.assertIn("XCC is IDEAL", got)

    def test_an_unreadable_source_record_is_reported_not_guessed(self):
        got = report.source_provenance(self.tb.experiment_dir, "20260729-000000-nosuch")
        self.assertIn("unknown", got)

    def test_a_source_record_with_no_provenance_field_is_reported(self):
        experiment = self.tb.experiment_dir
        records = experiment / report.RECORDS_DIR
        records.mkdir(parents=True, exist_ok=True)
        (records / "20260729-160000-1a7ef75.md").write_text("# Record\n\nnothing here\n")
        got = report.source_provenance(experiment, "20260729-160000-1a7ef75")
        self.assertIn("states no", got)

    def test_netlist_snapshot_is_frozen_and_append_only(self):
        experiment = self.tb.experiment_dir
        out_dir = experiment / "stage" / "netlist-snapshots"
        path = report.write_netlist_snapshot(
            self.tb, experiment, "20260729-153000-1a7ef75", out_dir=out_dir
        )
        self.assertEqual(path.parent, out_dir)
        self.assertIn("v1 out 0 dc {vdd_val}", path.read_text())
        self.assertIn(self.tb.netlist_sha256, path.read_text())
        with self.assertRaises(report.RecordExists):
            report.write_netlist_snapshot(
                self.tb, experiment, "20260729-153000-1a7ef75", out_dir=out_dir
            )


class ExtractedProvenanceRenderingTests(unittest.TestCase):
    """#86: a post-layout (extracted) record says so, carries its caveat, and
    points at its own (non-"testbench"-named) testbench subdirectory."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        tb_dir = root / "por-output-chain-pulse" / "testbench-postlayout"
        tb_dir.mkdir(parents=True)
        (tb_dir / "y.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (tb_dir / "tb.json").write_text(
            json.dumps(
                {
                    "name": "por-output-chain-pulse",
                    "netlist": "y.spice",
                    "measure": {"vout": "v(out)"},
                    "checks": {"vout": {"min": 0.0, "max": 10.0}},
                    "netlist_provenance": "extracted",
                    "netlist_provenance_note": "0 ideal devices, per layout/postlayout/AUDIT.md",
                }
            )
        )
        self.tb = testbench.load(tb_dir)
        self.pdk = fake_pdk(root / "gf180mcuD")
        points = corners.build_grid(
            corners.resolve_corners(["mos"]), (-40, 27, 125), corners.supply_points(3.3, 0.10)
        )
        results = [
            runner.PointResult(point=p, status="ok", measurements={"vout": 1.0})
            for p in points
        ]
        self.record = published(report.build_record(
            tb=self.tb,
            pdk=self.pdk,
            points=points,
            results=results,
            ngspice="ngspice-46",
            repo_root=SIM_DIR,
            record_id="20260811-000000-1a7ef75",
            started_utc="2026-08-11T00:00:00+00:00",
            wall_seconds=1.0,
            claim="spec/target-spec.md#por-reset-pulse",
            git={"commit": "f" * 40, "short": "fffffff", "branch": "main", "dirty": False},
        ), "por-output-chain-pulse")

    def test_provenance_line_says_extracted_and_carries_the_caveat(self):
        text = report.render_record(self.record, "por-output-chain-pulse")
        self.assertIn(
            "**Netlist provenance**: extracted "
            "(`sim/por-output-chain-pulse/testbench-postlayout/y.spice`)",
            text,
        )
        self.assertIn("0 ideal devices, per layout/postlayout/AUDIT.md", text)

    def test_a_derived_caveat_reaches_the_record_line(self):
        """#709: with no note in the manifest at all, the record's provenance
        line still carries the audit.json-derived caveat for the cited cell."""
        tb_dir = Path(self.tmp.name) / "temp-core-startup" / "testbench-postlayout"
        tb_dir.mkdir(parents=True)
        (tb_dir / "y.spice").write_text(
            "*   layout/postlayout/temp_core.spice  (sha256 "
            "267756ab3bcde0c257a0aa7034b6a66d3ebf38e4c0f7d67d1e8c7bc92842f9e6)\n"
            "v1 out 0 dc {vdd_val}\n"
        )
        (tb_dir / "tb.json").write_text(
            json.dumps(
                {
                    "name": "temp-core-startup",
                    "netlist": "y.spice",
                    "measure": {"vout": "v(out)"},
                    "checks": {"vout": {"min": 0.0, "max": 10.0}},
                    "netlist_provenance": "extracted",
                }
            )
        )
        tb = testbench.load(tb_dir)
        points = corners.build_grid(
            corners.resolve_corners(["mos"]), (-40, 27, 125), corners.supply_points(3.3, 0.10)
        )
        results = [
            runner.PointResult(point=p, status="ok", measurements={"vout": 1.0}) for p in points
        ]
        record = published(report.build_record(
            tb=tb,
            pdk=self.pdk,
            points=points,
            results=results,
            ngspice="ngspice-46",
            repo_root=SIM_DIR,
            record_id="20260811-000000-1a7ef75",
            started_utc="2026-08-11T00:00:00+00:00",
            wall_seconds=1.0,
            claim="spec/target-spec.md#temp-accuracy",
            git={"commit": "f" * 40, "short": "fffffff", "branch": "main", "dirty": False},
        ), "temp-core-startup")
        text = report.render_record(record, "temp-core-startup")
        self.assertIn(
            "**Netlist provenance**: extracted "
            "(`sim/temp-core-startup/testbench-postlayout/y.spice`) "
            "— Per layout/postlayout/AUDIT.md: temp_core -- ",
            text,
        )

    def test_links_use_the_actual_testbench_subdirectory_not_the_schematic_default(self):
        text = report.render_record(self.record, "por-output-chain-pulse")
        self.assertIn("sim/por-output-chain-pulse/testbench-postlayout/y.spice", text)
        self.assertIn("sim/por-output-chain-pulse/testbench-postlayout/tb.json", text)
        self.assertNotIn("testbench/y.spice", text)


class CliTotalFailureRefusalTests(unittest.TestCase):
    """#193: ``cli.run()`` refuses to write evidence -- and cleans up the raw
    per-corner logs ``run_grid`` already wrote before the outcome was known
    -- when every point in the run died, instead of quietly banking a
    total-failure run as if it were simulation evidence."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.experiment_dir = root / "total-failure-tb"
        tb_dir = self.experiment_dir / "testbench"
        tb_dir.mkdir(parents=True)
        (tb_dir / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (tb_dir / "tb.json").write_text(
            json.dumps(
                {"name": "total-failure-tb", "netlist": "x.spice", "measure": {"vout": "v(out)"}}
            )
        )
        self.pdk = fake_pdk(root / "gf180mcuD")
        self.parser = cli.build_parser()

        for obj, name, value in (
            (cli, "WORK_DIR", root / ".work"),
            (cliutil, "find_pdk", lambda: self.pdk),
            (cli.runner, "ngspice_version", lambda: "ngspice-test"),
            # DR-030: never reach the real artifact store from a unit test.
            (cliutil.evidence_store, "preflight", lambda *a, **k: None),
            (cliutil.evidence_store, "publish", self._fake_publish),
        ):
            patcher = mock.patch.object(obj, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def _fake_publish(stage_dir, repo_root, experiment, record_id, **kwargs):
        return repo_root / cliutil.evidence_store.manifest_relpath(experiment, record_id)

    def _run(self, corner_names, statuses, extra_args=()):
        """Run ``cli.run()`` with ``run_grid`` faked to return one
        ``PointResult`` per entry of ``statuses`` (grid-order), replaying
        ``run_point``'s real side effect of writing a log file into
        ``log_dir`` as each point completes -- *before* the caller knows
        whether the run, overall, is a total failure."""
        args = self.parser.parse_args(
            [
                str(self.experiment_dir),
                "--corners", *corner_names,
                "--temps", "27",
                "--supply-tol", "0",
                "--subset-reason", "cli guard test -- not evidence",
                # pinned: a host exporting KLT_SIM_BACKEND=batch must not
                # turn these local-path guard tests into batch runs (#331)
                "--backend", "local",
                *extra_args,
            ]
        )

        def fake_run_grid(tb, pdk, points, workdir, jobs=1, timeout_s=0, on_result=None,
                           log_dir=None):
            results = []
            for point, status in zip(points, statuses):
                if log_dir is not None:
                    log_dir.mkdir(parents=True, exist_ok=True)
                    (log_dir / f"{point.corner_id}.log").write_text("TIMEOUT after 1s\n")
                result = runner.PointResult(
                    point=point,
                    status=status,
                    measurements={"vout": 1.0} if status == "ok" else {},
                    message="" if status == "ok" else "ngspice timed out after 1s",
                )
                results.append(result)
                if on_result is not None:
                    on_result(result)
            return results

        with mock.patch.object(cli.runner, "run_grid", side_effect=fake_run_grid):
            return cli.run(args)

    def test_total_failure_is_refused_and_exits_environment(self):
        exit_code = self._run(["tt"], ["error"])
        self.assertEqual(exit_code, cliutil.EXIT_ENVIRONMENT)

    def test_total_failure_writes_no_record_snapshot_or_corner_logs(self):
        self._run(["tt"], ["error"])
        self.assertFalse((self.experiment_dir / report.RECORDS_DIR).exists())
        self.assertFalse((self.experiment_dir / report.SNAPSHOT_DIR).exists())
        self.assertEqual(list(self.experiment_dir.rglob("*.log")), [])

    def test_supersedes_on_a_total_failure_run_is_also_refused(self):
        """A total-failure run must never be able to supersede a passing
        record -- the guard fires before the snapshot or the record (which
        is what would carry --supersedes) is written at all."""
        exit_code = self._run(
            ["tt"], ["error"], extra_args=["--supersedes", "20260101-000000-abc1234"]
        )
        self.assertEqual(exit_code, cliutil.EXIT_ENVIRONMENT)
        self.assertFalse((self.experiment_dir / report.RECORDS_DIR).exists())

    def test_partial_failure_still_writes_and_exits_sim_error(self):
        """0 < points_ok < len(points) is the ordinary, recordable mixed
        case -- this guard must not over-tighten and refuse that too."""
        exit_code = self._run(["tt", "ff"], ["ok", "error"])
        self.assertEqual(exit_code, cliutil.EXIT_SIM_ERROR)
        records = list((self.experiment_dir / report.RECORDS_DIR).glob("*.md"))
        self.assertEqual(len(records), 1)
        text = records[0].read_text()
        self.assertIn("ERROR", text)
        # DR-030: the record cites the manifest, not committed raw-log paths.
        self.assertIn("manifests/artifacts/total-failure-tb-", text)
        self.assertNotIn("corners/", text)
        self.assertEqual(list(self.experiment_dir.rglob("*.log")), [])
        self.assertFalse((self.experiment_dir / report.SNAPSHOT_DIR).exists())

    def test_no_write_still_runs_without_triggering_the_refusal_path(self):
        """--no-write is the existing debugging escape hatch: it must keep
        working unchanged -- run, report, write nothing -- rather than the
        new guard forcing EXIT_ENVIRONMENT on top of it."""
        exit_code = self._run(["tt"], ["error"], extra_args=["--no-write"])
        self.assertEqual(exit_code, cliutil.EXIT_SIM_ERROR)
        self.assertFalse((self.experiment_dir / report.RECORDS_DIR).exists())


class LocateToolchainTests(unittest.TestCase):
    """cliutil.locate_toolchain: the shared preamble of the control scripts."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pdk = fake_pdk(Path(tmp.name))

    def test_returns_pdk_and_version(self):
        pdk = self.pdk
        with mock.patch.object(cliutil, "find_pdk", return_value=pdk), \
             mock.patch.object(runner, "ngspice_version", return_value="ngspice-45"):
            self.assertEqual(cliutil.locate_toolchain(), (pdk, "ngspice-45"))

    def test_need_ngspice_false_skips_the_version_probe(self):
        pdk = self.pdk
        with mock.patch.object(cliutil, "find_pdk", return_value=pdk), \
             mock.patch.object(
                 runner, "ngspice_version", side_effect=AssertionError("probed")):
            self.assertEqual(cliutil.locate_toolchain(need_ngspice=False), (pdk, None))

    def test_missing_pdk_prints_and_returns_none(self):
        err = io.StringIO()
        with mock.patch.object(cliutil, "find_pdk", side_effect=PdkNotFound("no pdk")), \
             mock.patch.object(sys, "stderr", err):
            self.assertIsNone(cliutil.locate_toolchain())
        self.assertIn("no pdk", err.getvalue())

    def test_missing_ngspice_prints_and_returns_none(self):
        err = io.StringIO()
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
             mock.patch.object(
                 runner, "ngspice_version", side_effect=runner.NgspiceMissing("no ngspice")), \
             mock.patch.object(sys, "stderr", err):
            self.assertIsNone(cliutil.locate_toolchain())
        self.assertIn("no ngspice", err.getvalue())


class LocateBackendToolchainTests(unittest.TestCase):
    """cliutil.locate_backend_toolchain (#699): the batch-aware preamble
    shared by the four entry points that accept ``--backend`` -- ``cli.run()``,
    ``run_mc.run()`` and the control grids that grew a ``klt_batch`` backend.
    Same print-and-return-``None`` contract as ``locate_toolchain`` on a
    missing tool, plus the resolved backend and the engine string a record
    or report cites."""

    PROVENANCE = "batch via klt sim (klt 0.9.3); ngspice runs on the fleet"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pdk = fake_pdk(Path(tmp.name))

    def test_local_backend_returns_pdk_and_ngspice_version(self):
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(runner, "ngspice_version", return_value="ngspice-45"), \
                mock.patch.object(klt_batch, "klt_version", side_effect=AssertionError("probed")):
            self.assertEqual(
                cliutil.locate_backend_toolchain("local", "klt"),
                ("local", self.pdk, "ngspice-45"),
            )

    def test_batch_backend_names_klt_and_never_probes_a_local_ngspice(self):
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(runner, "ngspice_version", side_effect=AssertionError("probed")), \
                mock.patch.object(klt_batch, "klt_version", return_value="klt 0.9.3") as klt_version:
            self.assertEqual(
                cliutil.locate_backend_toolchain("batch", "/opt/klt-fleet"),
                ("batch", self.pdk, self.PROVENANCE),
            )
        klt_version.assert_called_once_with("/opt/klt-fleet")

    def test_need_ngspice_false_skips_both_version_probes(self):
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(runner, "ngspice_version", side_effect=AssertionError("probed")), \
                mock.patch.object(klt_batch, "klt_version", side_effect=AssertionError("probed")):
            for backend in ("local", "batch"):
                with self.subTest(backend=backend):
                    self.assertEqual(
                        cliutil.locate_backend_toolchain(backend, "klt", need_ngspice=False),
                        (backend, self.pdk, None),
                    )

    def test_missing_pdk_prints_the_error_prefix_and_returns_none(self):
        err = io.StringIO()
        with mock.patch.object(cliutil, "find_pdk", side_effect=PdkNotFound("no pdk")), \
                mock.patch.object(sys, "stderr", err):
            self.assertIsNone(
                cliutil.locate_backend_toolchain("local", "klt", error_prefix="error: ")
            )
        self.assertEqual(err.getvalue(), "error: no pdk\n")

    def test_missing_ngspice_prints_bare_and_returns_none(self):
        err = io.StringIO()
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(
                    runner, "ngspice_version", side_effect=runner.NgspiceMissing("no ngspice")), \
                mock.patch.object(sys, "stderr", err):
            self.assertIsNone(cliutil.locate_backend_toolchain("local", "klt"))
        self.assertEqual(err.getvalue(), "no ngspice\n")

    def test_unsupported_backend_is_reported_before_the_pdk_is_consulted(self):
        err = io.StringIO()
        with mock.patch.object(cliutil, "find_pdk", side_effect=AssertionError("looked")), \
                mock.patch.object(sys, "stderr", err):
            self.assertIsNone(cliutil.locate_backend_toolchain("grid", "klt"))
        self.assertIn("unsupported sim backend 'grid'", err.getvalue())

    def test_missing_klt_is_an_environment_error_not_a_local_fallback(self):
        err = io.StringIO()
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(runner, "ngspice_version", side_effect=AssertionError("fell back")), \
                mock.patch.object(
                    klt_batch, "klt_version",
                    side_effect=klt_batch.KltMissing("'klt' not found on PATH")), \
                mock.patch.object(sys, "stderr", err):
            self.assertIsNone(
                cliutil.locate_backend_toolchain("batch", "klt", error_prefix="error: ")
            )
        self.assertEqual(err.getvalue(), "error: 'klt' not found on PATH\n")

    def test_the_batch_provenance_string_has_one_home(self):
        """A record cites this string for a fleet run, so it must mean one
        thing. Three verbatim copies is what #699 removed; a fourth must not
        creep back into an entry point instead of a call to this helper."""
        homes = []
        for path in SIM_DIR.rglob("*.py"):
            rel = path.relative_to(SIM_DIR).parts
            if any(part.startswith(".") or part == "tests" for part in rel):
                continue
            if "batch via klt sim" in path.read_text(encoding="utf-8"):
                homes.append("/".join(rel))
        self.assertEqual(sorted(homes), ["harness/cliutil.py"])


class LocateControlBackendTests(unittest.TestCase):
    """cliutil.locate_control_backend (#945): ``locate_backend_toolchain``
    plus the fleet configuration the control scripts with a stock batch run
    each built for themselves -- staged under the control directory, submitted
    through the ``klt`` the caller named, ``None`` under the local backend.
    Same print-and-return-``None`` contract on an environment error."""

    PROVENANCE = LocateBackendToolchainTests.PROVENANCE

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pdk = fake_pdk(Path(tmp.name) / "pdk")
        self.control = Path(tmp.name) / "control"

    def test_local_backend_returns_the_toolchain_and_no_batch_config(self):
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(runner, "ngspice_version", return_value="ngspice-45"), \
                mock.patch.object(klt_batch, "klt_version", side_effect=AssertionError("probed")):
            self.assertEqual(
                cliutil.locate_control_backend("local", "klt", self.control),
                ("local", self.pdk, "ngspice-45", None),
            )

    def test_batch_backend_stages_under_the_control_directory_through_the_given_klt(self):
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(runner, "ngspice_version", side_effect=AssertionError("probed")), \
                mock.patch.object(klt_batch, "klt_version", return_value="klt 0.9.3"):
            backend, pdk, engine, batch = cliutil.locate_control_backend(
                "batch", "/opt/klt-fleet", self.control
            )
        self.assertEqual((backend, pdk, engine), ("batch", self.pdk, self.PROVENANCE))
        self.assertIs(batch.pdk, self.pdk)
        self.assertEqual(batch.stage_root, self.control / "batch")
        self.assertEqual(batch.klt, "/opt/klt-fleet")
        # Every other setting is the BatchConfig default: this is the config
        # each control script used to spell out for itself.
        self.assertEqual(
            batch,
            klt_batch.BatchConfig(
                pdk=self.pdk, stage_root=self.control / "batch", klt="/opt/klt-fleet"
            ),
        )
        # Locating the toolchain stages nothing; the first submission does.
        self.assertFalse(self.control.exists())

    def test_the_batch_config_follows_the_resolved_backend_not_the_raw_argument(self):
        """A dispatch worker selects the fleet through ``$KLT_SIM_BACKEND``
        with no ``--backend`` on the command line, and an explicit
        ``--backend local`` must still override that environment."""
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(runner, "ngspice_version", return_value="ngspice-45"), \
                mock.patch.object(klt_batch, "klt_version", return_value="klt 0.9.3"), \
                mock.patch.dict("os.environ", {klt_batch.ENV_BACKEND: "batch"}):
            for backend_arg in (None, "auto"):
                with self.subTest(backend_arg=backend_arg):
                    backend, _, engine, batch = cliutil.locate_control_backend(
                        backend_arg, "klt", self.control
                    )
                    self.assertEqual((backend, engine), ("batch", self.PROVENANCE))
                    self.assertEqual(batch.stage_root, self.control / "batch")
            self.assertEqual(
                cliutil.locate_control_backend("local", "klt", self.control),
                ("local", self.pdk, "ngspice-45", None),
            )

    def test_an_environment_error_prints_the_bare_message_and_returns_none(self):
        missing_klt = klt_batch.KltMissing("'klt' not found on PATH")
        cases = (
            # (label, backend_arg, find_pdk, ngspice_version, klt_version, stderr)
            ("missing pdk", "batch", dict(side_effect=PdkNotFound("no pdk")),
             dict(return_value="ngspice-45"), dict(return_value="klt 0.9.3"), "no pdk\n"),
            ("missing ngspice", "local", dict(return_value=self.pdk),
             dict(side_effect=runner.NgspiceMissing("no ngspice")),
             dict(return_value="klt 0.9.3"), "no ngspice\n"),
            ("missing klt", "batch", dict(return_value=self.pdk),
             dict(side_effect=AssertionError("fell back")), dict(side_effect=missing_klt),
             "'klt' not found on PATH\n"),
        )
        for label, backend_arg, find_pdk, ngspice_version, klt_version, expected in cases:
            with self.subTest(label):
                err = io.StringIO()
                with mock.patch.object(cliutil, "find_pdk", **find_pdk), \
                        mock.patch.object(runner, "ngspice_version", **ngspice_version), \
                        mock.patch.object(klt_batch, "klt_version", **klt_version), \
                        mock.patch.object(
                            klt_batch, "BatchConfig", side_effect=AssertionError("built")), \
                        mock.patch.object(sys, "stderr", err):
                    self.assertIsNone(
                        cliutil.locate_control_backend(backend_arg, "klt", self.control)
                    )
                self.assertEqual(err.getvalue(), expected)

    def test_an_unsupported_backend_returns_none_before_the_pdk_is_consulted(self):
        err = io.StringIO()
        with mock.patch.object(cliutil, "find_pdk", side_effect=AssertionError("looked")), \
                mock.patch.object(klt_batch, "BatchConfig", side_effect=AssertionError("built")), \
                mock.patch.object(sys, "stderr", err):
            self.assertIsNone(cliutil.locate_control_backend("grid", "klt", self.control))
        self.assertIn("unsupported sim backend 'grid'", err.getvalue())


class DefaultJobsTests(unittest.TestCase):
    """Issue #184: the -j/--jobs default must leave headroom, not claim every
    core -- and must never regress back to a fixed 8 or to unbounded
    parallelism on a high-core-count host."""

    def test_halves_the_host_core_count(self):
        self.assertEqual(cliutil.default_jobs(cpu_count=8), 4)
        self.assertEqual(cliutil.default_jobs(cpu_count=16), 8)
        self.assertEqual(cliutil.default_jobs(cpu_count=64), 32)

    def test_floors_odd_core_counts(self):
        self.assertEqual(cliutil.default_jobs(cpu_count=9), 4)

    def test_never_drops_below_one(self):
        self.assertEqual(cliutil.default_jobs(cpu_count=1), 1)
        self.assertEqual(cliutil.default_jobs(cpu_count=0), 1)

    def test_does_not_regress_to_the_old_fixed_eight_on_a_small_host(self):
        # The pre-#184 default was min(8, cpu_count) -- on a 2-core host that
        # resolved to 2, the same as the new default; the regression this
        # guards is a *larger* host still capping at a fixed value instead of
        # scaling with available cores.
        self.assertEqual(cliutil.default_jobs(cpu_count=2), 1)

    def test_scales_with_high_core_counts_instead_of_capping_at_eight(self):
        # The old `min(8, os.cpu_count() or 2)` default silently capped at 8
        # regardless of host size. The new default must not reintroduce that
        # cap -- it should keep scaling (with headroom) on a larger host.
        self.assertGreater(cliutil.default_jobs(cpu_count=32), 8)

    def test_falls_back_to_os_cpu_count_when_not_given(self):
        # cpu_count=None resolves via os.cpu_count() (with the pre-existing
        # `or 2` fallback for a host where that returns None) rather than
        # raising or silently defaulting to a fixed number.
        self.assertGreaterEqual(cliutil.default_jobs(), 1)


class CommonRunArgsTests(unittest.TestCase):
    """Issue #521: the four run options shared byte-identically by the two
    CLIs (``-j/--jobs``, ``--no-write``, ``--quiet``, ``--version``) live in
    ``cliutil.add_common_run_args``, so a change to one of them can no longer
    land in one parser and silently miss the other; and ``--timeout``'s
    default must stay pinned to ``runner.DEFAULT_TIMEOUT_S`` rather than a
    shadowing literal, so raising the constant moves both CLIs together."""

    @staticmethod
    def _options(parser):
        return {
            opt: action for action in parser._actions for opt in action.option_strings
        }

    def test_shared_options_are_identical_across_the_two_clis(self):
        corners = self._options(cli.build_parser())
        mc = self._options(run_mc.build_parser())
        for opt in ("-j", "--jobs", "--no-write", "--quiet", "--version"):
            with self.subTest(option=opt):
                corner_action, mc_action = corners[opt], mc[opt]
                self.assertIs(type(corner_action), type(mc_action))
                self.assertEqual(corner_action.dest, mc_action.dest)
                self.assertEqual(corner_action.default, mc_action.default)
                self.assertEqual(corner_action.help, mc_action.help)
        self.assertEqual(corners["--version"].version, mc["--version"].version)
        self.assertIs(corners["--jobs"].type, mc["--jobs"].type)

    def test_timeout_default_tracks_the_named_constant_in_both_clis(self):
        for name, parser in (("run_corners", cli.build_parser()),
                             ("run_mc", run_mc.build_parser())):
            with self.subTest(cli=name):
                self.assertEqual(
                    self._options(parser)["--timeout"].default, runner.DEFAULT_TIMEOUT_S
                )


if __name__ == "__main__":
    unittest.main()
