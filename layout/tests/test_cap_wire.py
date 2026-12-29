#!/usr/bin/env python3
"""Unit tests for ``_cap_wire``'s L-bend (#855).

    python3 -m unittest discover -s layout/tests -v

Metal5 is the top metal on this stack, and the PDK's own deck holds it to
0.44 um (``MT.1``). The pinned ``klt`` deck checks Metal5 at the ordinary
0.28 um and looks for the top metal on a ``53/0`` layer nothing draws, so a
clean ``klt drc`` cannot see a neck there. Only ``make native-drc`` can, and
that needs the PDK, the KLayout application and several minutes. An L whose
legs stop at each other's centreline has one: the legs overlap in a
half-width square, 0.354 um across the diagonal at ``CAP_ROUTE_W_UM``.

``LShapeTest`` needs no klayout: it compares what ``_cap_wire`` draws, cell
by cell, with the filled L it should draw. ``TopMetalWidthTest`` repeats the
native rule's own measurement, ``Region.width_check(0.44, Euclidian)``, on
the L and on the committed cells, and skips where ``klayout`` is missing
(the pattern ``test_tap_coverage.py`` uses).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = LAYOUT_DIR.parent
sys.path.insert(0, str(LAYOUT_DIR))

import build_cells as bc  # noqa: E402  (klayout is imported lazily, per-cell)

try:
    import klayout.db as kdb  # noqa: E402
except ImportError:  # pragma: no cover - exercised on hosts without klayout
    kdb = None

#: gf180mcu DRM "MT.1", 9K/11K MetalTop: minimum width, in um.
METALTOP_MIN_WIDTH_UM = 0.44

#: One L per quadrant: from (10, 20) to a point 13 um over and 7 um up or down.
X0, Y0 = 10.0, 20.0
ELS = [(X0 + 13.0 * dx, Y0 + 7.0 * dy) for dx in (1, -1) for dy in (1, -1)]


def filled_l(x0, y0, x1, y1, width):
    """The rectangles a width-``width`` L from ``(x0, y0)`` to ``(x1, y1)``
    covers: both legs and the square that fills the outside of the bend."""
    h = width / 2.0
    return [
        (x0 - h, min(y0, y1), x0 + h, max(y0, y1)),
        (min(x0, x1), y1 - h, max(x0, x1), y1 + h),
        (x0 - h, y1 - h, x0 + h, y1 + h),
    ]


def coverage(*rect_lists):
    """``covered(rects)``: which cells of a grid over every edge in
    ``rect_lists`` a rectangle list covers.

    Exact set arithmetic on boxes with no klayout: the grid lines are every
    distinct x and y edge, so each cell lies wholly inside or outside every
    rectangle, and the covered set is the union. One shared grid is what
    lets two rectangle lists be compared cell by cell.
    """
    edges = [r for rects in rect_lists for r in rects]
    xs = sorted({v for x0, _, x1, _ in edges for v in (x0, x1)})
    ys = sorted({v for _, y0, _, y1 in edges for v in (y0, y1)})

    def covered(rects) -> set[tuple[int, int]]:
        inside = set()
        for i in range(len(xs) - 1):
            x = (xs[i] + xs[i + 1]) / 2.0
            for j in range(len(ys) - 1):
                y = (ys[j] + ys[j + 1]) / 2.0
                if any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in rects):
                    inside.add((i, j))
        return inside

    return covered


class RecordingBuilder:
    """``CellBuilder`` stand-in that records every ``box`` (as test_sab.py)."""

    def __init__(self) -> None:
        self.boxes: list[tuple[float, float, float, float]] = []

    def box(self, spec, x0: float, y0: float, x1: float, y1: float) -> None:
        self.boxes.append((x0, y0, x1, y1))


def centreline_l(x0, y0, x1, y1, width):
    """The L as drawn before #855: two legs, each stopping at the other's
    centreline."""
    h = width / 2.0
    return [
        (x0 - h, min(y0, y1), x0 + h, max(y0, y1)),
        (min(x0, x1), y1 - h, max(x0, x1), y1 + h),
    ]


def edge_gap(e1, e2) -> float:
    """Euclidean distance between two ``kdb.Edge`` segments, in database
    units. ``Edge#distance`` measures a point against the edge's whole
    line, signed, which is not what ``width_check`` measures."""
    def point_to_segment(p, e):
        dx, dy = e.x2 - e.x1, e.y2 - e.y1
        length2 = dx * dx + dy * dy
        if length2 == 0:
            return ((p.x - e.x1) ** 2 + (p.y - e.y1) ** 2) ** 0.5
        t = max(0.0, min(1.0, ((p.x - e.x1) * dx + (p.y - e.y1) * dy) / length2))
        return ((p.x - e.x1 - t * dx) ** 2 + (p.y - e.y1 - t * dy) ** 2) ** 0.5

    return min(
        [point_to_segment(p, e2) for p in (e1.p1, e1.p2)]
        + [point_to_segment(p, e1) for p in (e2.p1, e2.p2)]
    )


class LShapeTest(unittest.TestCase):
    """``_cap_wire``'s L is the filled one, in all four orientations."""

    def test_l_bend_fills_the_outside_of_its_corner(self):
        for x1, y1 in ELS:
            b = RecordingBuilder()
            bc._cap_wire(b, bc.METAL5, X0, Y0, x1, y1)
            want = filled_l(X0, Y0, x1, y1, bc.CAP_ROUTE_W_UM)
            covered = coverage(b.boxes, want)
            self.assertEqual(covered(b.boxes), covered(want), (x1, y1))

    def test_the_centreline_l_leaves_the_quadrant_empty(self):
        # The same comparison on the two legs alone: what is missing is the
        # width/2 square outside the bend, so the test above can tell the
        # two apart.
        for x1, y1 in ELS:
            necked = centreline_l(X0, Y0, x1, y1, bc.CAP_ROUTE_W_UM)
            want = filled_l(X0, Y0, x1, y1, bc.CAP_ROUTE_W_UM)
            covered = coverage(necked, want)
            self.assertEqual(len(covered(want) - covered(necked)), 1, (x1, y1))


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class TopMetalWidthTest(unittest.TestCase):
    """The native ``MT.1`` measurement: ``top_metal.width(0.44.um, euclidian)``."""

    def necks(self, cell_or_path):
        if isinstance(cell_or_path, (str, Path)):
            ly = kdb.Layout()
            ly.read(str(cell_or_path))
            layer = ly.layer(*bc.METAL5)
            region = kdb.Region(ly.top_cell().begin_shapes_rec(layer))
        else:
            ly = cell_or_path.layout
            region = kdb.Region(
                cell_or_path.cell.begin_shapes_rec(cell_or_path._layer(bc.METAL5))
            )
        limit = round(METALTOP_MIN_WIDTH_UM / ly.dbu)
        return region.merged().width_check(limit, kdb.Region.Euclidian)

    def test_every_l_orientation_meets_mt1(self):
        for x1, y1 in ELS:
            b = bc.CellBuilder("cap_wire_l")
            bc._cap_wire(b, bc.METAL5, X0, Y0, x1, y1)
            self.assertEqual(self.necks(b).count(), 0, (x1, y1))

    def test_the_measurement_sees_the_centreline_l(self):
        # The negative control: the same measurement on the L as drawn
        # before #855 reports the neck, 0.354 um across.
        h = bc.CAP_ROUTE_W_UM / 2.0
        diagonal = (2 * h * h) ** 0.5
        self.assertLess(diagonal, METALTOP_MIN_WIDTH_UM)
        for x1, y1 in ELS:
            b = bc.CellBuilder("cap_wire_necked")
            for x0, y0, xa, ya in centreline_l(X0, Y0, x1, y1, bc.CAP_ROUTE_W_UM):
                b.box(bc.METAL5, x0, y0, xa, ya)
            pairs = list(self.necks(b).each())
            self.assertTrue(pairs, (x1, y1))
            for pair in pairs:
                self.assertAlmostEqual(
                    edge_gap(pair.first, pair.second) * b.layout.dbu, diagonal, places=3
                )

    def test_committed_cells_draw_no_top_metal_neck(self):
        # The end-product guard: any Metal5 drawer, not only _cap_wire.
        for gds in sorted((LAYOUT_DIR / "cells").glob("*.gds")):
            self.assertEqual(self.necks(gds).count(), 0, gds.name)


if __name__ == "__main__":
    unittest.main()
