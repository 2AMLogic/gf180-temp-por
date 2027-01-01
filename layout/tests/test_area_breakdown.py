#!/usr/bin/env python3
"""Unit tests for layout/area_breakdown.py (#755).

    python3 -m unittest discover -s layout/tests -v

The tests that need geometry are gated on the ``klayout`` python module, the
way ``layout/tests/test_check_gds_grid.py`` gates its own: CI runs this suite
once per matrix entry, without it on 3.9 and with it on 3.11. The
synthetic-layout cases assert hand-computed areas, so a class that starts
swallowing its neighbour's geometry fails here rather than in a committed
report.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = LAYOUT_DIR.parent
sys.path.insert(0, str(LAYOUT_DIR))

import area_breakdown as ab  # noqa: E402  (klayout is imported lazily)
import build_cells as bc  # noqa: E402

try:
    import klayout.db as kdb  # noqa: E402
except ImportError:  # klayout is not importable in this interpreter
    kdb = None

NM = 1000  # the DBU these tests build geometry in (dbu = 0.001 um)


def run_quiet(argv):
    """Run ``area_breakdown.main(argv)`` with its stdout captured."""
    with contextlib.redirect_stdout(io.StringIO()):
        return ab.main(argv)


class BudgetTest(unittest.TestCase):
    """The breakdown states its gap against the ``area`` row's own budget."""

    def test_budget_constant_matches_the_spec_row(self):
        spec = (REPO_ROOT / "spec" / "target-spec.md").read_text()
        row = next(line for line in spec.splitlines() if '<a id="area"></a>' in line)
        self.assertRegex(row, r"≤\s*" + re.escape(f"{ab.AREA_BUDGET_MM2:g}") + r" mm²")

    def test_every_class_the_partition_emits_has_a_label(self):
        kinds = {
            ("guard", "perimeter ring"),
            ("guard", "domain-seam moat"),
            ("rail", "VDD"),
            ("rail", "VSS"),
            ("whitespace", "floorplan slack"),
        }
        kinds |= {("instance", cell) for cell, *_ in bc.TOP_PLACEMENT}
        self.assertEqual(set(ab.LABELS), kinds)

    def test_report_path_is_under_layout_reports(self):
        self.assertEqual(ab.REPORT, LAYOUT_DIR / "reports" / "area-breakdown.md")

    def test_budget_um2_flag_prints_the_budget_without_klayout(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ab.main(["--budget-um2"]), 0)
        self.assertEqual(out.getvalue().strip(), f"{ab.AREA_BUDGET_MM2 * 1e6:g}")


class DrawnAreaFiguresTest(unittest.TestCase):
    """The drawn area quoted in prose is the one ``stats.json`` records.

    A metal-only edit leaves the bounding box alone, so these figures are the
    only ones in the ``area`` write-ups that it makes stale (#852).
    """

    def setUp(self):
        stats = LAYOUT_DIR / "reports" / "temp_por_top" / "stats.json"
        self.total = json.loads(stats.read_text())["total"]
        self.mm2 = f"{self.total['area_um2'] / 1e6:.6f} mm²"

    def test_layout_readme_quotes_the_recorded_stats(self):
        readme = (LAYOUT_DIR / "README.md").read_text()
        um2 = f"{self.total['area_um2']:,.1f}".replace(",", " ")
        for quoted in (
            f"\narea_um2: {self.total['area_um2']}\n",
            f"\ndensity: {self.total['density']}\n",
            f"| {um2} µm² ≈ {self.mm2} |",
        ):
            self.assertIn(quoted, readme)

    def test_area_row_quotes_the_recorded_drawn_area(self):
        spec = (REPO_ROOT / "spec" / "target-spec.md").read_text()
        row = next(line for line in spec.splitlines() if '<a id="area"></a>' in line)
        self.assertIn(f"`klt stats` reports {self.mm2} of polygon area", row)


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class CellPartitionTest(unittest.TestCase):
    """``cell_partition`` on a synthetic sub-cell with one of each class."""

    def setUp(self):
        self.layout = kdb.Layout()
        self.layout.dbu = 0.001
        cell = self.layout.create_cell("synthetic")

        def rect(spec, x0, y0, x1, y1):
            cell.shapes(self.layout.layer(*spec)).insert(
                kdb.Box(round(x0 * NM), round(y0 * NM), round(x1 * NM), round(y1 * NM))
            )

        rect(bc.COMP, 0, 0, 10, 2)  # a MOS: diffusion a gate crosses
        rect(bc.POLY2, 4, -1, 6, 3)
        rect(bc.COMP, 20, 0, 30, 2)  # a tap: diffusion with no poly over it
        rect(bc.POLY2, 40, 0, 42, 20)  # a poly-resistor leg
        rect(bc.RES_MK, 40, 0, 42, 20)
        rect(bc.SAB, 39.75, 0, 42.25, 20)
        rect(bc.COMP, 50, 0, 60, 10)  # a PNP emitter inside its base mark
        rect(bc.DRC_BJT, 49, -1, 61, 11)
        rect(bc.METAL4, 70, 0, 80, 10)  # a MiM bottom plate under its top plate
        rect(bc.FUSETOP, 70.7, 0.7, 79.3, 9.3)
        rect(bc.METAL1, 0, 30, 100, 31)  # a wire over bare field
        rect(bc.METAL1, 0, 0, 10, 2)  # the MOS's own strap, over its diffusion
        rect(bc.NWELL, 18, -1, 32, 4)  # a well past its tap: 14x5 less the 10x2 tap
        rect(bc.PPLUS, 90, 20, 95, 24)  # an implant over bare field, nothing under it

    def partition(self):
        box, classes = ab.cell_partition(self.layout)
        areas = {key: owned for key, _drawn, owned in ab._partition(classes)}
        return box, areas

    def test_box_spans_every_layer(self):
        box, _areas = self.partition()
        self.assertEqual(
            (box.left, box.bottom, box.right, box.top),
            (0, -1 * NM, 100 * NM, 31 * NM),
        )

    def test_each_class_takes_exactly_its_own_geometry(self):
        _box, areas = self.partition()
        self.assertEqual(
            {key: value / NM**2 for key, value in areas.items()},
            {
                "mim": 100.0,  # the Metal4 plate, FuseTop inside it
                "resistor": 50.0,  # the SAB outline, wider than the leg
                "pnp": 144.0,  # the DRC_BJT mark, emitter inside it
                "mos": 20.0,  # the gated diffusion
                "tap": 20.0,
                "route": 104.0,  # the field wire plus the gate's field overhang
                "well/implant": 70.0,  # the well's rim plus the stray implant
                "spacing": 2692.0,
            },
        )

    def test_classes_sum_to_the_box_exactly(self):
        box, areas = self.partition()
        self.assertEqual(sum(areas.values()), box.area())

    def test_class_regions_are_pairwise_disjoint(self):
        _box, classes = ab.cell_partition(self.layout)
        for index, (name, region) in enumerate(classes):
            for other_name, other in classes[index + 1 :]:
                with self.subTest(pair=(name, other_name)):
                    self.assertEqual((region & other).area(), 0)


class CoverageMapTest(unittest.TestCase):
    """The map is a rendering of ``klt economy``'s grid, not a second measurement."""

    def grid(self, rows, cols, fractions):
        cells = [
            {"row": row, "col": col, "whitespace_fraction": fractions[row][col]}
            for row in range(rows)
            for col in range(cols)
        ]
        return {"rows": rows, "cols": cols, "cells": cells}

    def test_top_row_first_and_one_symbol_per_tenth(self):
        grid = self.grid(2, 4, [[1.0, 0.95, 0.5, 0.0], [0.75, 0.25, 0.05, 1.0]])
        # Coverage: bottom row 0 %, 5 %, 50 %, 100 %; top row 25 %, 75 %,
        # 95 %, 0 %. A tile under 10 % covered is a blank whatever is below
        # that, and 90 % and above is `@`. Top row prints first.
        self.assertEqual(ab.coverage_map(grid), [":#@ ", "  +@"])

    def test_float_noise_on_a_tenth_boundary_does_not_demote_a_tile(self):
        # 1 - 0.8 is 0.1999... and 1 - 0.7 is 0.3000...: both are the tenth
        # they look like, not the one below it.
        grid = self.grid(1, 2, [[0.8, 0.7]])
        self.assertEqual(ab.coverage_map(grid), [":-"])

    def test_a_missing_tile_reads_as_empty(self):
        grid = {"rows": 1, "cols": 3, "cells": [{"row": 0, "col": 1, "whitespace_fraction": 0.0}]}
        self.assertEqual(ab.coverage_map(grid), [" @ "])

    def test_the_committed_map_is_the_shape_of_the_committed_grid(self):
        economy = json.loads(ab.ECONOMY.read_text())
        grid = economy["whitespace_grid"]
        lines = ab.coverage_map(grid)
        self.assertEqual(len(lines), grid["rows"])
        self.assertEqual({len(line) for line in lines}, {grid["cols"]})
        self.assertIn("\n".join(lines), ab.REPORT.read_text())


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class CommittedLayoutTest(unittest.TestCase):
    """The committed top cell, and the two guards that keep the report honest."""

    @classmethod
    def setUpClass(cls):
        cls.top_path = bc.CELLS_DIR / f"{ab.TOP}.gds"
        cls.layout = ab._read(cls.top_path)
        _builder, cls.routes = ab.rebuilt_top()
        cls.box, cls.classes = ab.top_partition(cls.layout, cls.routes)

    def test_footprint_partition_sums_to_the_box_exactly(self):
        owned = [owned for _key, _drawn, owned in ab._partition(self.classes)]
        self.assertEqual(sum(owned), self.box.area())
        self.assertTrue(all(area >= 0 for area in owned))

    def test_instance_rows_are_the_placed_boxes_in_floorplan_order(self):
        top = self.layout.top_cell()
        placed = {
            inst.cell.name.removeprefix(f"{ab.TOP}_"): inst.bbox()
            for inst in top.each_inst()
        }
        rows = [(name, region) for (kind, name), region in self.classes if kind == "instance"]
        self.assertEqual([name for name, _region in rows], [c for c, *_ in bc.TOP_PLACEMENT])
        for name, region in rows:
            with self.subTest(instance=name):
                self.assertEqual(region.bbox(), placed[name])

    def test_guard_rows_split_the_top_cells_own_implant(self):
        own_pplus = ab._region(self.layout, self.layout.top_cell(), bc.PPLUS, own=True)
        moat, ring = [region for (kind, _n), region in self.classes if kind == "guard"]
        self.assertEqual(moat.area() + ring.area(), own_pplus.area())
        self.assertEqual((moat & ring).area(), 0)

    def test_rails_win_over_the_ring_they_run_along(self):
        owned = {key: area for key, _drawn, area in ab._partition(self.classes)}
        span = bc.TOP_RAIL_X1 - bc.TOP_RAIL_X0
        self.assertAlmostEqual(
            owned[("rail", "VSS")] * self.layout.dbu**2,
            span * 2 * bc.TOP_VSS_RAIL_HALF,
        )
        self.assertAlmostEqual(
            owned[("rail", "VDD")] * self.layout.dbu**2,
            span * 2 * bc.TOP_RAIL_HALF,
        )

    def test_committed_report_is_current(self):
        self.assertEqual(run_quiet(["--check"]), 0)

    def test_report_names_the_gds_it_describes(self):
        digest = hashlib.sha256(self.top_path.read_bytes()).hexdigest()
        self.assertIn(f"GDS sha256: `{digest}`", ab.REPORT.read_text())

    def test_check_rejects_a_stale_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            stale = Path(tmp) / "area-breakdown.md"
            stale.write_text(ab.REPORT.read_text() + "\nhand edit\n")
            original, ab.REPORT = ab.REPORT, stale
            try:
                self.assertEqual(run_quiet(["--check"]), 1)
            finally:
                ab.REPORT = original

    def test_writing_the_report_makes_check_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "area-breakdown.md"
            original, ab.REPORT = ab.REPORT, fresh
            try:
                self.assertEqual(run_quiet(["--check"]), 1)
                self.assertEqual(run_quiet([]), 0)
                self.assertEqual(fresh.read_text(), ab.render(ab.measure()))
                self.assertEqual(run_quiet(["--check"]), 0)
            finally:
                ab.REPORT = original

    def economy(self, tmp, **changes):
        report = json.loads(ab.ECONOMY.read_text())
        report.update(changes)
        path = Path(tmp) / "economy.json"
        path.write_text(json.dumps(report))
        return path

    def test_the_committed_economy_report_is_quoted_verbatim(self):
        data = ab.measure()
        economy = json.loads(ab.ECONOMY.read_text())
        self.assertEqual(data["economy"]["budget_status"], economy["budget"]["status"])
        self.assertEqual(data["economy"]["budget_margin_um2"], economy["budget"]["margin_um2"])
        self.assertEqual(data["economy"]["drawn_union_um2"], economy["drawn_area_um2"])
        self.assertIn(
            f"`klt economy --budget-um2 {ab.AREA_BUDGET_MM2 * 1e6:g}` judges it",
            ab.REPORT.read_text(),
        )

    def test_an_economy_report_for_another_gds_is_refused(self):
        original = ab.ECONOMY
        with tempfile.TemporaryDirectory() as tmp:
            other = self.economy(
                tmp,
                provenance={"input": {"content_hash": "sha256:" + "0" * 64, "role": "layout"}},
            )
            ab.ECONOMY = other
            try:
                with self.assertRaisesRegex(SystemExit, "names GDS"):
                    ab.measure()
            finally:
                ab.ECONOMY = original

    def test_an_economy_report_disagreeing_on_the_footprint_is_refused(self):
        original = ab.ECONOMY
        with tempfile.TemporaryDirectory() as tmp:
            other = self.economy(tmp, bbox_area_um2=1.0)
            ab.ECONOMY = other
            try:
                with self.assertRaisesRegex(SystemExit, "measures the footprint as"):
                    ab.measure()
            finally:
                ab.ECONOMY = original

    def test_an_economy_report_for_another_budget_is_refused(self):
        original = ab.ECONOMY
        report = json.loads(ab.ECONOMY.read_text())
        other_budget = dict(report["budget"], budget_um2=1_000_000.0, status="pass")
        with tempfile.TemporaryDirectory() as tmp:
            ab.ECONOMY = self.economy(tmp, budget=other_budget)
            try:
                with self.assertRaisesRegex(SystemExit, "judged the footprint against"):
                    ab.measure()
            finally:
                ab.ECONOMY = original

    def test_an_economy_report_run_without_a_budget_is_refused(self):
        original = ab.ECONOMY
        with tempfile.TemporaryDirectory() as tmp:
            other = self.economy(tmp, budget=None)
            ab.ECONOMY = other
            try:
                with self.assertRaisesRegex(SystemExit, "no `budget` block"):
                    ab.measure()
            finally:
                ab.ECONOMY = original

    def test_stale_gds_is_refused_before_it_is_described(self):
        original = bc.CELLS_DIR
        with tempfile.TemporaryDirectory() as tmp:
            tampered = Path(tmp) / f"{ab.TOP}.gds"
            tampered.write_bytes(self.top_path.read_bytes() + b"\0")
            bc.CELLS_DIR = Path(tmp)
            try:
                with self.assertRaisesRegex(SystemExit, "stale against its generator"):
                    ab.measure()
            finally:
                bc.CELLS_DIR = original


if __name__ == "__main__":
    unittest.main()
