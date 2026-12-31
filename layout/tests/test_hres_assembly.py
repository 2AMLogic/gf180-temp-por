#!/usr/bin/env python3
"""The high-sheet resistor heads and bodies on the *assembled* GDS (#849).

    python3 -m unittest discover -s layout/tests -v

``test_hres.py`` measures the generator's two resistor constructions. This
reads the committed ``temp_por_top.gds`` itself, flattened, so that neither an
assembly-level override nor another cell's Pplus can undo them. A clean native
deck run alone does not show this: the deck selects a high-sheet resistor by
its Pplus, so a head drawn without any is skipped, not reported.

Needs the ``klayout`` python module (no PDK, no ``klt``); skipped without it.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAYOUT_DIR))

import build_cells as bc  # noqa: E402  (klayout is imported lazily, per-cell)

try:
    import klayout.db as kdb
except ImportError:  # the pre-install CI step and a bare host
    kdb = None

GDS = LAYOUT_DIR / "cells" / "temp_por_top.gds"


@unittest.skipUnless(kdb, "needs the klayout python module")
class AssembledHresTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        layout = kdb.Layout()
        layout.read(str(GDS))
        top = layout.cell("temp_por_top")
        cls.dbu = layout.dbu

        def region(spec):
            index = layout.find_layer(*spec)
            r = kdb.Region() if index is None else kdb.Region(top.begin_shapes_rec(index))
            return r.merged()

        cls.pplus = region(bc.PPLUS)
        resistor = region(bc.RESISTOR_ID)
        # A high-sheet island is Poly2 carrying both the Resistor implant mark
        # and RES_MK. Selected without Pplus, unlike the native deck.
        poly = region(bc.POLY2)
        cls.islands = poly.interacting(region(bc.RES_MK)).interacting(resistor)
        cls.bodies = cls.islands & region(bc.RES_MK) & region(bc.SAB) & resistor
        cls.sab = region(bc.SAB)
        cls.contacts = region(bc.CONTACT).interacting(cls.islands)

    def um(self, value: float) -> int:
        return round(value / self.dbu)

    def test_seven_bodies_fourteen_head_contacts(self):
        self.assertEqual(self.islands.count(), 7)
        self.assertEqual(self.contacts.count(), 14)
        for island in self.islands.each():
            own = self.contacts.interacting(kdb.Region(island))
            self.assertEqual(own.count(), 2, island.bbox())

    def test_every_head_contact_is_02_um_inside_pplus(self):
        # HRES.7, corners included: a square-grown contact must be all Pplus.
        for contact in self.contacts.each():
            grown = kdb.Region(contact.bbox().enlarged(self.um(0.2), self.um(0.2)))
            self.assertTrue((grown - self.pplus).is_empty(), contact.bbox())

    def test_no_pplus_over_a_body(self):
        self.assertFalse(self.bodies.is_empty())
        self.assertTrue((self.bodies & self.pplus).is_empty())

    def test_pplus_runs_no_more_than_01_um_under_sab(self):
        # HRES.10: the only Pplus under an island's SAB is the 0.1 um strip at
        # a head or strap. Shrinking by just over half of that leaves nothing,
        # and growing the body by the overlap reaches all of it.
        ov = self.um(bc.HRES_PPLUS_SAB_OVERLAP_UM)
        under_sab = self.islands & self.sab & self.pplus
        self.assertFalse(under_sab.is_empty())
        self.assertTrue(under_sab.sized(-(ov // 2 + 1)).is_empty())
        self.assertTrue((under_sab - self.bodies.sized(ov)).is_empty())


if __name__ == "__main__":
    unittest.main()
