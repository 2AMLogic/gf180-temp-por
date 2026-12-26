#!/usr/bin/env python3
"""Geometry-invariant guards for layout/build_cells.py. The committed-GDS
spacing check runs when the KLayout Python module is installed.

    python3 -m unittest discover -s layout/tests -v

The ``klt`` build this repo pinned until #400 could not run the ``sab.*``
rule family at all (``layout/drc-newer-klt-triage.md`` records why), so the
drawn-geometry invariants the DRC run now also exercises are asserted here
directly from the module constants as well, naming the rule each one serves.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = LAYOUT_DIR.parent
sys.path.insert(0, str(LAYOUT_DIR))

import build_cells as bc  # noqa: E402  (klayout is imported lazily, per-cell)
import lvs_reference as lr  # noqa: E402

POLY2_SPACE_1 = 0.24  # minimum poly-to-poly spacing, um


class TempCoreResistorBankTest(unittest.TestCase):
    """The temp_core resistor bank's SAB geometry (#518).

    ``width`` is read through ``parse_passives`` from the golden netlist's own
    ``r_width`` -- the same path ``_temp_core_resistor_bank`` takes -- so the
    guard breaks if the schematic ever changes size, instead of silently
    passing against a number retyped here.
    """

    @classmethod
    def setUpClass(cls):
        golden = (REPO_ROOT / "design" / "netlist" / "temp_core.spice").read_text()
        devices = lr.parse_passives(lr.subckt_body(golden, "temp_core"))
        widths = {
            lr.to_um(d["params"]["r_width"])
            for d in devices.values()
            if d["kind"] == "resistor"
        }
        assert len(widths) == 1, f"the bank draws one width, saw {sorted(widths)}"
        cls.width = widths.pop()

    def test_sab_overhang_is_strictly_positive(self):
        # No deck rule bounds this from below: poly left uncovered by SAB is
        # silicided, so an inset (or a coincident, o = 0) SAB would shunt the
        # ~350 ohm/sq body with two low-sheet strips neither DRC nor the
        # extractor can see.
        self.assertGreater(bc.SAB_OVERHANG_UM, 0.0)

    def test_neighbouring_sab_markers_keep_sab_space_1(self):
        # sab.space.1 (SB.2): segments sit _R_PITCH apart and each overhangs
        # SAB_OVERHANG_UM toward its neighbour, so the SAB-to-SAB gap is
        # _R_PITCH - width - 2*SAB_OVERHANG_UM. 49 adjacent pairs fired on
        # temp_core before #518 (0.200 um against 0.420). The budget itself
        # is read through bc.SAB_SPACE_MIN_UM (#607) -- the same constant the
        # generator asserts against -- rather than retyped here.
        gap = bc._R_PITCH - self.width - 2.0 * bc.SAB_OVERHANG_UM
        self.assertGreaterEqual(gap, bc.SAB_SPACE_MIN_UM)

    def test_poly_gap_keeps_poly2_space_1(self):
        # poly2.space.1: the drawn poly gap between segments is
        # _R_PITCH - width, independent of the SAB overhang.
        gap = bc._R_PITCH - self.width
        self.assertGreaterEqual(gap, POLY2_SPACE_1)


def marked_length(plan: tuple[int, float, float]) -> float:
    """The schematic length a leg plan's marked body reconstructs
    (``_resistor_leg_plan``'s identity)."""
    legs, leg_len, tail_extra = plan
    return (
        legs * leg_len + tail_extra - 2 * bc.DIVIDER_CAP_UM
        + (legs - 1) * bc.DIVIDER_LEG_SPACE_UM
    )


class DividerFoldTest(unittest.TestCase):
    """How ``por_comparator``'s sense divider is folded and spaced (#850).

    ``HRES.12b`` asks 20 um between a ``RES_MK`` mark over 15000 um2 and any
    other ``RES_MK`` edge. ``XRTOP`` is the one string over that area, and
    ``XRBOT`` began 6 um from it: 15 markers on the native deck. The lengths
    and width are read from the golden netlist, as the generator reads them.
    """

    @classmethod
    def setUpClass(cls):
        cls.leg_w, cls.lengths = bc._divider_resistor_lengths()
        cls.fold = bc._divider_fold(cls.lengths, cls.leg_w)

    def right_edge(self, name: str) -> float:
        plan, x = self.fold[name]
        return x + bc._string_width(plan[0], self.leg_w)

    def test_xrtop_is_the_string_hres12b_applies_to(self):
        # The premise of every other test here: XRTOP's mark is over the
        # rule's area, the other two are under it.
        for name, over in (("XRTOP", True), ("XRBOT", False), ("XRHYS", False)):
            self.assertEqual(
                bc._hres12b_applies(self.lengths[name], self.leg_w), over, name
            )

    def test_large_mark_keeps_hres12b_space_from_its_neighbour(self):
        # XRTOP -> XRBOT is the one pair the rule holds to 20 um. It was
        # DIVIDER_STRING_GAP_UM (6 um) before #850.
        self.assertAlmostEqual(
            self.fold["XRBOT"][1] - self.right_edge("XRTOP"), bc.HRES12B_SPACE_UM
        )

    def test_other_pairs_keep_the_string_gap(self):
        # XRBOT -> XRHYS: neither mark is large, so the rule does not apply.
        # It is wider than the gap only because XRHYS closes the span.
        gap = self.fold["XRHYS"][1] - self.right_edge("XRBOT")
        self.assertGreaterEqual(gap, bc.DIVIDER_STRING_GAP_UM)

    def test_strings_close_the_span_without_overlapping(self):
        # The span is what held the cell's extent before #850; the last
        # string's right edge is its right edge, and nothing starts before
        # its neighbour ends.
        self.assertEqual(self.fold["XRTOP"][1], 0.0)
        self.assertAlmostEqual(self.right_edge("XRHYS"), bc.DIVIDER_SPAN_UM)
        for left, right in zip(bc.POR_DIVIDER_RESISTORS, bc.POR_DIVIDER_RESISTORS[1:]):
            self.assertLessEqual(self.right_edge(left), self.fold[right][1], right)

    def test_every_fold_reconstructs_its_schematic_length(self):
        # The extracted resistance comes from the marked area, so a string
        # folded to fit must read as the same resistor as a roughly square
        # one: XRHYS is 11 legs here against the 17 it folds to unhindered.
        self.assertEqual(bc._resistor_leg_plan(self.lengths["XRHYS"], self.leg_w)[0], 17)
        for name, (plan, _) in self.fold.items():
            self.assertAlmostEqual(marked_length(plan), self.lengths[name], places=6)
            self.assertEqual(plan[0] % 2, 1, name)

    def test_capped_plan_fits_and_refuses_what_holds_no_leg(self):
        # One leg at a time: the widest odd fold under a cap fits it, an odd
        # number of legs (both open ends on opposite sides), and a cap too
        # narrow for a single leg is an error, not a silently wider string.
        for cap in (2.0, 7.9, 8.0, 8.1, 20.0):
            plan = bc._resistor_leg_plan(self.lengths["XRHYS"], self.leg_w, max_width_um=cap)
            self.assertLessEqual(bc._string_width(plan[0], self.leg_w), cap)
            self.assertEqual(plan[0] % 2, 1)
            self.assertAlmostEqual(marked_length(plan), self.lengths["XRHYS"], places=6)
        with self.assertRaises(ValueError):
            bc._resistor_leg_plan(self.lengths["XRHYS"], self.leg_w, max_width_um=1.9)


class CommittedDividerTest(unittest.TestCase):
    def test_hres12b_between_distinct_marks(self):
        try:
            import klayout.db as kdb
        except ImportError:
            self.skipTest("requires klayout.db to read the committed GDS")

        layout = kdb.Layout()
        layout.read(str(LAYOUT_DIR / "cells" / "temp_por_top.gds"))
        cell = layout.cell("temp_por_top_por_comparator")
        marks = kdb.Region(cell.begin_shapes_rec(layout.layer(*bc.RES_MK))).merged()
        self.assertEqual(marks.count(), 3)

        # Apply the native deck's area and edge-length cuts. Comparing each
        # qualifying mark with the other marks excludes internal leg pairs.
        for mark in marks.each():
            if mark.area() * layout.dbu**2 <= 15_000:
                continue
            body = kdb.Region(mark)
            long_edges = body.edges().with_length(round(80 / layout.dbu) + 1, None, False)
            others = (marks - body).edges()
            pairs = long_edges.separation_check(others, round(20 / layout.dbu))
            self.assertEqual(pairs.count(), 0, f"HRES.12b at {mark.bbox()}")


if __name__ == "__main__":
    unittest.main()
