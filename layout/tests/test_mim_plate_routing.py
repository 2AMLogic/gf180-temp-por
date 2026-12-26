#!/usr/bin/env python3
"""No ``Via3`` may touch a MiM bottom plate (DRM ``MIMTM.10``, #854).

    python3 -m unittest discover -s layout/tests -v

``build_cells._mim_bottom_plate_offenders`` is the check; the generator runs
it on every cell before writing a stream. The pinned ``klt`` deck neither
runs nor lists the rule, and the PDK's own deck looks for the via only under
``FuseTop``, so this module is what holds the wider reading: the via is a
defect anywhere on the bottom plate's ``Metal4``, an extension outside
``FuseTop`` included.

The first group reads the geometry the generator draws for the three cells
that have a MiM cap, then the committed streams; the second makes the check
bite on small layouts written to order; the third reads the tab that
replaced the Via3.

``klayout`` is imported lazily; the module skips without it, as
``test_tap_coverage.py`` does. No PDK, no klt.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAYOUT_DIR))

import build_cells as bc  # noqa: E402  (klayout is imported lazily, per-cell)

try:
    import klayout.db as kdb  # noqa: E402
except ImportError:  # pragma: no cover - exercised on hosts without klayout
    kdb = None

MIM_CELLS = ("bias_core", "por_output_chain", "temp_core")
ALL_CELLS = MIM_CELLS + ("temp_por_top",)


def _offenders(cell, layer_index) -> int:
    return bc._mim_bottom_plate_offenders(cell, layer_index).count()


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class DrawnCellsKeepVia3OffEveryBottomPlate(unittest.TestCase):
    def test_generated_cells_draw_contacted_bottom_plates_and_pass(self):
        # Built in memory, exactly as ``build_cells.build`` does before its
        # own assertions run: the geometry the generator draws today. Each
        # cell is also required to draw a bottom plate at all, since a check
        # that reads no plate checks nothing.
        for name in MIM_CELLS:
            with self.subTest(cell=name):
                b = bc.CellBuilder(name)
                bc.CELLS[name](b)
                fuse = kdb.Region(b.cell.begin_shapes_rec(b._layer(bc.FUSETOP)))
                metal4 = kdb.Region(b.cell.begin_shapes_rec(b._layer(bc.METAL4)))
                self.assertFalse((metal4 & fuse).is_empty())
                self.assertEqual(_offenders(b.cell, b._layer), 0)

    def test_por_output_chain_bottom_plates_are_drawn_once(self):
        b = bc.CellBuilder("por_output_chain")
        bc.por_output_chain(b)
        fuse = kdb.Region(b.cell.begin_shapes_rec(b._layer(bc.FUSETOP))).merged()
        metal4 = kdb.Region(b.cell.begin_shapes_rec(b._layer(bc.METAL4)))
        self.assertEqual(fuse.count(), 5)  # four XCTIM units and one XCDG
        self.assertTrue((fuse - metal4).is_empty())
        # min_wc=2 selects the area covered by at least two raw polygons.
        self.assertTrue((fuse & metal4.merged(False, 2)).is_empty())

    def test_committed_streams_pass(self):
        # The streams the reports and the post-layout netlists are taken from.
        for name in ALL_CELLS:
            with self.subTest(cell=name):
                layout = kdb.Layout()
                layout.read(str(LAYOUT_DIR / "cells" / f"{name}.gds"))
                self.assertEqual(
                    _offenders(layout.cell(name), lambda spec: layout.layer(*spec)), 0
                )


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class OffenderCheckBites(unittest.TestCase):
    """One 20 x 20 um MiM at (10, 10), one escape island, a via to order."""

    def _builder(self):
        b = bc.CellBuilder("t")
        # FuseTop over a Metal4 plate that encloses it by 0.7 um.
        b.box(bc.FUSETOP, 10.0, 10.0, 30.0, 30.0)
        b.box(bc.METAL4, 9.3, 9.3, 30.7, 30.7)
        # The free-standing Metal4 island a route lands its second Via4 on.
        b.box(bc.METAL4, 40.0, 2.0, 40.9, 2.9)
        return b

    @staticmethod
    def _via3(b, x0, y0, x1, y1):
        b.cell.shapes(b._layer(bc.VIA3)).insert(kdb.Box(x0, y0, x1, y1))
        return _offenders(b.cell, b._layer)

    def test_the_old_drawing_is_flagged(self):
        # Through #264 every bottom plate took its Via3 at the plate's
        # centre: the 8 `MIMTM.10` markers of the first native run.
        b = self._builder()
        self.assertEqual(self._via3(b, 19_870, 19_870, 20_130, 20_130), 1)

    def test_a_via_on_an_extension_outside_fusetop_is_flagged(self):
        # The case the PDK's own deck misses: the via sits on the plate's
        # metal but outside the top plate, so nothing is under ``FuseTop``.
        b = self._builder()
        # The plate's whole lower rim, widened 1.3 um further down.
        b.cell.shapes(b._layer(bc.METAL4)).insert(kdb.Box(9_300, 8_000, 30_700, 9_300))
        self.assertEqual(self._via3(b, 19_870, 8_500, 20_130, 8_760), 1)

    def test_a_via_on_a_tab_is_flagged(self):
        # The same, on a tab hanging off the plate rather than its rim.
        b = self._builder()
        b.cell.shapes(b._layer(bc.METAL4)).insert(kdb.Box(19_370, 7_740, 20_630, 9_300))
        self.assertEqual(self._via3(b, 19_870, 8_500, 20_130, 8_760), 1)

    def test_a_via_sharing_only_an_edge_with_the_plate_is_flagged(self):
        b = self._builder()
        self.assertEqual(self._via3(b, 19_870, 8_500, 20_130, 9_300), 1)

    def test_the_escape_island_s_via_is_not_flagged(self):
        # The island is routing metal, not a bottom plate: its own Via3 is
        # how every plate route comes back down.
        b = self._builder()
        self.assertEqual(self._via3(b, 40_320, 2_070, 40_580, 2_330), 0)

    def test_no_mim_at_all_is_clean(self):
        b = bc.CellBuilder("plain")
        b.box(bc.METAL4, 0.0, 0.0, 1.0, 1.0)
        b.box(bc.VIA3, 0.2, 0.2, 0.46, 0.46)
        self.assertEqual(_offenders(b.cell, b._layer), 0)

    def test_the_build_time_assertion_raises(self):
        b = self._builder()
        self._via3(b, 19_870, 19_870, 20_130, 20_130)
        with self.assertRaisesRegex(AssertionError, "MIMTM.10"):
            bc._assert_mim_bottom_plates(b, "t")


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class BottomPlateContactPlacement(unittest.TestCase):
    """The tab that replaces the Via3 is drawn where the DRM allows a Via4."""

    PLATE = ("XCC", 10.0, 10.0, 20.0, 20.0)

    def _tab(self, tab_x=15.0):
        b = bc.CellBuilder("tab")
        bc._mim_cap(b, *self.PLATE[1:])
        bc._mim_bottom_tab(b, self.PLATE, tab_x)
        return b

    def _region(self, b, spec):
        return kdb.Region(b.cell.begin_shapes_rec(b._layer(spec))).merged()

    def test_the_via_is_off_fusetop_and_inside_the_tab(self):
        # MIMTM.5 asks 0.4 um between the top plate and a via that connects
        # the bottom plate, and the tab encloses the via by 0.4 um on every
        # side that is not the plate (MIMTM.2's figure).
        b = self._tab()
        via = self._region(b, bc.VIA4)
        fuse = self._region(b, bc.FUSETOP)
        self.assertEqual(via.count(), 1)
        self.assertEqual(fuse.count(), 1)
        clearance = round(0.4 / b.layout.dbu)
        self.assertTrue((via & fuse.sized(clearance)).is_empty())
        self.assertTrue((via.sized(clearance) - self._region(b, bc.METAL4)).is_empty())
        self.assertTrue((via - self._region(b, bc.METAL5)).is_empty())

    def test_the_tab_is_one_metal4_polygon_with_the_plate(self):
        b = self._tab()
        self.assertEqual(self._region(b, bc.METAL4).count(), 1)

    def test_a_tab_outside_its_top_plate_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not under its top plate"):
            self._tab(tab_x=29.5)

    def test_an_island_that_reaches_its_tab_is_refused(self):
        with self.assertRaisesRegex(ValueError, "reaches the bottom-plate tab"):
            bc._assert_island_clear_of_tab(
                self.PLATE, 15.0, (15.0, bc._mim_tab_via_y(10.0))
            )

    def test_an_island_beside_its_tab_is_accepted(self):
        bc._assert_island_clear_of_tab(
            self.PLATE, 15.0, (15.0 + bc.CAP_ISLAND_BESIDE_TAB_UM, bc._mim_tab_via_y(10.0))
        )


if __name__ == "__main__":
    unittest.main()
