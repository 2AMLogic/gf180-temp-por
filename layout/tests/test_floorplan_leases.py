#!/usr/bin/env python3
"""Unit tests for ``temp_por_top``'s whitespace leases (#755).

    python3 -m unittest discover -s layout/tests -v

``build_cells.TOP_LEASES`` bounds every named clearance of the block-level
floorplan and ``_top_assert_leased`` enforces it at build time. These tests
pin the arithmetic without ``klayout`` (the clearances are plain constants
and four bounding boxes), and one gated test binds the hard-coded boxes to
the real build so they cannot go stale unnoticed.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

LAYOUT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAYOUT_DIR))

import build_cells as bc  # noqa: E402  (klayout is imported lazily, per-cell)

try:
    import klayout.db as kdb  # noqa: E402
except ImportError:  # klayout is not importable in this interpreter
    kdb = None

NM = 1000  # DBU per um at the generator's 1 nm database unit


class Box:
    """A bounding box with the four attributes ``_top_clearances`` reads."""

    def __init__(self, left, bottom, right, top):
        self.left, self.bottom = round(left * NM), round(bottom * NM)
        self.right, self.top = round(right * NM), round(top * NM)


#: The four sub-cells as placed by the committed floorplan, in um: each
#: sub-cell GDS's own bounding box moved by its ``TOP_PLACEMENT`` offset.
PLACED_UM = {
    "temp_core": (-3.0, -33.95, 566.25, 179.155),
    "bias_core": (-5.75, -349.95, 431.35, -63.75),
    "por_comparator": (444.25, -229.45, 889.75, -63.75),
    "por_output_chain": (663.95, -349.95, 889.75, -243.55),
}


def placed(**overrides):
    boxes = {name: Box(*um) for name, um in PLACED_UM.items()}
    for name, um in overrides.items():
        boxes[name] = Box(*um)
    return boxes


def failures(boxes):
    try:
        bc._top_assert_leased(boxes)
    except AssertionError as caught:
        return str(caught)
    return ""


class LeaseArithmeticTest(unittest.TestCase):
    def test_every_lease_is_measured_and_named_once(self):
        measured = bc._top_clearances(placed())
        self.assertEqual(set(measured), {name for name, _lo, _hi in bc.TOP_LEASES})
        self.assertEqual(len(bc.TOP_LEASES), len({name for name, _l, _h in bc.TOP_LEASES}))

    def test_the_committed_floorplan_is_inside_every_lease(self):
        measured = bc._top_clearances(placed())
        for name, least, most in bc.TOP_LEASES:
            with self.subTest(lease=name):
                self.assertGreaterEqual(measured[name] + 1e-9, least)
                self.assertLessEqual(measured[name] - 1e-9, most)
        self.assertEqual(failures(placed()), "")

    def test_a_clearance_is_edge_to_edge_and_signed(self):
        measured = bc._top_clearances(placed())
        self.assertAlmostEqual(
            measured["por_comparator beside bias_core"], 444.25 - 431.35
        )
        self.assertAlmostEqual(
            measured["VDD rail above temp_core"],
            bc.TOP_VDD_RAIL_Y - bc.TOP_RAIL_HALF - PLACED_UM["temp_core"][3],
        )

    def test_every_lease_band_leaves_room_for_a_growing_sub_cell(self):
        for name, least, most in bc.TOP_LEASES:
            if least >= 1.0:
                with self.subTest(lease=name):
                    self.assertLessEqual(most - least, 12.0)

    def test_pushing_the_perimeter_out_fails_naming_the_lease(self):
        x0, y0, x1, y1 = bc.TOP_PERIM
        with mock.patch.object(bc, "TOP_PERIM", (x0, y0 - 40.0, x1, y1)):
            message = failures(placed())
        self.assertIn("VSS rail above the ring's bottom edge: 40.500 um, leased", message)
        self.assertIn("ring's bottom segment above the VSS rail", message)


class LeaseBitesOnBothSidesTest(unittest.TestCase):
    def test_a_sub_cell_growing_into_a_gap_fails(self):
        message = failures(placed(temp_core=(-3.0, -41.0, 566.25, 179.155)))
        self.assertIn("domain-seam moat below temp_core: 3.750 um, leased [8, 16]", message)

    def test_comparator_can_cross_its_moat_lease_while_bias_core_stays_put(self):
        for top, gap in ((-55.0, 5.75), (-70.0, 20.75)):
            with self.subTest(top=top):
                message = failures(placed(por_comparator=(444.25, -229.45, 889.75, top)))
                self.assertIn(
                    f"por_comparator below the domain-seam moat: {gap:.3f} um, leased [8, 18]",
                    message,
                )

    def test_a_sub_cell_shrinking_away_fails_too(self):
        message = failures(placed(bias_core=(-5.75, -349.95, 431.35, -75.0)))
        self.assertIn("bias_core below the domain-seam moat: 25.750 um, leased", message)

    def test_an_instance_drifting_along_its_column_fails(self):
        # 63.95 um left of flush: the row's right end keeps por_comparator's
        # edge, so only the alignment lease sees the dead space this opens.
        message = failures(placed(por_output_chain=(600.0, -349.95, 825.8, -243.55)))
        self.assertIn(
            "por_output_chain's right edge beside por_comparator's: "
            "63.950 um, leased [-0.5, 0.5]",
            message,
        )

    def test_an_instance_past_the_rail_end_fails(self):
        message = failures(placed(por_output_chain=(727.9, -349.95, 953.7, -243.55)))
        self.assertIn("POR domain short of the rail's right end: -49.700 um", message)

    def test_the_old_floorplan_fails_several_leases(self):
        old = {
            "TOP_PERIM": (-140.0, -540.0, 1194.0, 254.0),
            "TOP_RAIL_X0": -134.0,
            "TOP_RAIL_X1": 1188.0,
            "TOP_VDD_RAIL_Y": 240.0,
            "TOP_VSS_RAIL_Y": -538.0,
            "TOP_SEAM_Y": -108.0,
            "TOP_TRUNK_Y": {
                "POR_RAW": -420.0,
                "BIAS_OK": -425.0,
                "RESETn": -430.0,
                "VREF": -435.0,
                "IBIAS": -440.0,
                "VDD": -445.0,
            },
        }
        boxes = placed(
            temp_core=(-3.0, -32.3, 566.25, 179.055),
            bias_core=(-5.75, -409.95, 431.35, -123.75),
            por_comparator=(444.25, -409.95, 889.75, -244.25),
            por_output_chain=(914.25, -409.95, 1140.05, -303.55),
        )
        with mock.patch.multiple(bc, **old):
            message = failures(boxes)
        for lease in (
            "temp_core short of the rail's right end: 621.750 um, leased [0, 340]",
            "leftmost instance clear of the rail's left end: 128.250 um, leased [30, 40]",
            "last trunk above the VSS rail: 91.280 um, leased [4, 10]",
            "domain-seam moat below temp_core: 73.450 um, leased [8, 16]",
        ):
            with self.subTest(lease=lease):
                self.assertIn(lease, message)


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class LeaseHoldsOnTheRealBuildTest(unittest.TestCase):
    def test_the_built_floorplan_is_the_one_this_table_pins(self):
        builder = bc.CellBuilder("temp_por_top")
        bc.temp_por_top(builder)
        built = {}
        for _cell, inst_name, dx, dy in bc.TOP_PLACEMENT:
            child = builder.layout.cell(inst_name)
            built[inst_name.removeprefix("temp_por_top_")] = bc._placed_box(
                builder, child, dx, dy
            )
        for name, box in built.items():
            expected = Box(*PLACED_UM[name])
            with self.subTest(instance=name):
                self.assertEqual(
                    (box.left, box.bottom, box.right, box.top),
                    (expected.left, expected.bottom, expected.right, expected.top),
                )
        bc._top_assert_leased(built)


if __name__ == "__main__":
    unittest.main()
