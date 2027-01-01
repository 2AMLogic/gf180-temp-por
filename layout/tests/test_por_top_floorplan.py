#!/usr/bin/env python3
"""``por_top``'s floorplan leases reject an out-of-range placement (#836).

    python3 -m unittest discover -s layout/tests -t layout/tests
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

LAYOUT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAYOUT_DIR))

import build_cells as bc  # noqa: E402  (klayout is imported lazily, per-cell)
import lvs_reference as lvsref  # noqa: E402

try:
    import klayout.db as kdb  # noqa: E402
except ImportError:  # klayout is not importable in this interpreter
    kdb = None


def moved(cell: str, dx: float = 0.0, dy: float = 0.0):
    """``POR_TOP_PLACEMENT`` with one sub-circuit shifted."""
    return tuple(
        (name, inst, x + (dx if name == cell else 0), y + (dy if name == cell else 0))
        for name, inst, x, y in bc.POR_TOP_PLACEMENT
    )


class PorTopNetsTest(unittest.TestCase):
    def test_pins_follow_the_schematic_instances(self):
        wired = {}
        for inst, sub_cell, rename in lvsref.instance_renames("por_top"):
            text = (lvsref.NETLIST_DIR / "por_top.spice").read_text()
            for port in lvsref.subckt_ports(text, sub_cell):
                wired.setdefault(rename(port), set()).add((sub_cell, port))
        self.assertEqual(
            {net: set(pins) for net, pins in bc.POR_TOP_NET_PINS.items()}, wired
        )


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class PorTopLeaseTest(unittest.TestCase):
    def build(self):
        builder = bc.CellBuilder("por_top")
        bc.por_top(builder)
        return builder

    def test_committed_placement_builds_and_labels_only_the_ports(self):
        builder = self.build()
        labels = {
            shape.text.string
            for index in builder.layout.layer_indexes()
            for shape in builder.cell.shapes(index).each()
            if shape.is_text()
        }
        self.assertEqual(labels, {"VDD", "VSS", "RESETn"})

    def test_a_gap_opened_past_its_lease_is_rejected(self):
        with mock.patch.object(
            bc, "POR_TOP_PLACEMENT", moved("por_comparator", dx=20.0)
        ):
            with self.assertRaisesRegex(
                AssertionError, r"por_comparator beside bias_core: 32\.900 um"
            ):
                self.build()

    def test_a_gap_closed_below_its_lease_is_rejected(self):
        with mock.patch.object(
            bc, "POR_TOP_PLACEMENT", moved("por_output_chain", dy=10.0)
        ):
            with self.assertRaisesRegex(
                AssertionError, r"por_output_chain below por_comparator: 4\.100 um"
            ):
                self.build()

    def test_a_perimeter_moved_out_is_rejected(self):
        x0, y0, x1, y1 = bc.POR_TOP_PERIM
        with mock.patch.object(bc, "POR_TOP_PERIM", (x0, y0, x1, y1 + 10.0)):
            with self.assertRaisesRegex(
                AssertionError, "perimeter ring above the tallest cell"
            ):
                self.build()


if __name__ == "__main__":
    unittest.main()
