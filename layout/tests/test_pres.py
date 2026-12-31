#!/usr/bin/env python3
"""The ``temp_core`` ``ppolyf_u`` ladder's marks against the DRM's ``PRES.*``.

    python3 -m unittest discover -s layout/tests -v

No PDK, no klayout, no klt: ``_r_segment`` and ``_temp_core_resistor_bank``
only ever call ``CellBuilder.box``/``contact``/``via``, so a recorder with the
same surface sees the same coordinates (the contract ``test_sab.py`` explains).

What these tests pin is #851: the PDK's own ``gf180mcu.drc`` runs the p+ poly
resistor rules the curated deck does not, and all four of them fired on every
one of the bank's 50 bodies as it was drawn before -- Pplus 0.2 um past the
Poly2 where ``PRES.5`` asks 0.3, SAB 0.25 um past it in width where ``PRES.6``
asks 0.28, SAB 0.19 um from the head contact where ``PRES.7`` asks 0.22, and
SAB running 0.2 um past RES_MK at each end where ``PRES.9a`` wants the two to
coincide. Each test below measures the drawn rectangles against the rule's own
number (held here, not read from the generator, so a constant that drifts
fails), first on ``_r_segment`` alone and then on the bank as ``temp_core``
draws it, body by body.

The extracted body must not move while any of this does: the recognised
region is ``Poly2 & RES_MK & Pplus & SAB``, so ``PRES.9a`` is met by ending
the SAB with RES_MK, never by shortening the drawn resistor. The
recognised-body test of each class intersects the four layers and requires
the leg rectangle exactly.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

LAYOUT_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = LAYOUT_DIR.parent
sys.path.insert(0, str(LAYOUT_DIR))

import build_cells as bc  # noqa: E402  (klayout is imported lazily, per-cell)
import lvs_reference as lr  # noqa: E402

#: gf180mcu DRM "P+ poly resistor" (``PRES``), the numbers the PDK's own
#: ``rule_decks/pres.rb`` checks. Rule floors, not drawing dimensions.
PRES5_PPLUS_OVERLAP_UM = 0.30
PRES6_SAB_OVERLAP_WIDTH_UM = 0.28
PRES7_SAB_TO_CONTACT_UM = 0.22
#: The floors' own ceilings, from the rules the neighbouring legs face each
#: other across: ``PP.2`` between implants, ``SB.2`` between SABs.
PP2_PPLUS_SPACE_UM = 0.40

Box = tuple[float, float, float, float]


class RecordingBuilder:
    """``CellBuilder`` stand-in: records every ``box`` per layer, every
    contact centre and every via centre."""

    def __init__(self) -> None:
        self.boxes: dict[tuple[int, int], list[Box]] = {}
        self.contacts: list[tuple[float, float]] = []
        self.vias: list[tuple[tuple[int, int], float, float]] = []

    def box(self, spec, x0: float, y0: float, x1: float, y1: float) -> None:
        self.boxes.setdefault(spec, []).append((x0, y0, x1, y1))

    def contact(self, x: float, y: float) -> None:
        self.contacts.append((x, y))

    def via(self, spec, x: float, y: float) -> None:
        self.vias.append((spec, x, y))


class StubChannel:
    """The one thing the bank asks of its routing channel: a track to land on."""

    def land_via(self, net: str, x_center: float) -> float:
        return bc._FIELD_Y0 - 10.0


def at_least(value: float, floor: float) -> bool:
    """``value >= floor`` to within float noise, far below the 1 nm database
    unit the GDS rounds to (the bank's snapped origin carries ~1e-14 um)."""
    return round(value - floor, 9) >= 0.0


def overlap(outer: Box, inner: Box, side: str) -> float:
    """How far ``outer`` extends beyond ``inner`` on one named side."""
    if side == "left":
        return inner[0] - outer[0]
    if side == "right":
        return outer[2] - inner[2]
    if side == "bottom":
        return inner[1] - outer[1]
    if side == "top":
        return outer[3] - inner[3]
    raise ValueError(side)


def gap(a: Box, b: Box) -> float:
    """Distance between two axis-aligned rectangles (0.0 if they meet)."""
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return (dx * dx + dy * dy) ** 0.5


def intersect(boxes: list[Box]) -> Box | None:
    """The intersection of the rectangles, or ``None`` if it is empty."""
    x0 = max(b[0] for b in boxes)
    y0 = max(b[1] for b in boxes)
    x1 = min(b[2] for b in boxes)
    y1 = min(b[3] for b in boxes)
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def contact_square(centre: tuple[float, float]) -> Box:
    half = bc.CONTACT_SIDE_UM / 2.0
    return (centre[0] - half, centre[1] - half, centre[0] + half, centre[1] + half)


def golden_width() -> float:
    """The bank's drawn body width, read the way the bank reads it."""
    golden = (REPO_ROOT / "design" / "netlist" / "temp_core.spice").read_text()
    devices = lr.parse_passives(lr.subckt_body(golden, "temp_core"))
    widths = {
        lr.to_um(d["params"]["r_width"]) for d in devices.values()
        if d["kind"] == "resistor"
    }
    assert len(widths) == 1, f"the bank draws one width, saw {sorted(widths)}"
    return widths.pop()


def golden_lengths() -> list[float]:
    """Every segment length the bank draws, off the golden netlist."""
    golden = (REPO_ROOT / "design" / "netlist" / "temp_core.spice").read_text()
    devices = lr.parse_passives(lr.subckt_body(golden, "temp_core"))
    lengths = []
    for name in lr.CELLS["temp_core"]["resistors"]:
        device = devices[name]
        lengths += list(lr.resistor_segments(
            lr.to_um(device["params"]["r_length"]),
            lr.resistor_fold("temp_core"),
        ))
    return lengths


class MarkChecks:
    """The four ``PRES`` measurements, shared by the tile and the bank tests.

    Each takes one body's own rectangles -- the Poly2 stripe (heads included),
    the Pplus under it, its SAB, its RES_MK and the contacts on its heads --
    so the bank test can hand it the same shapes the real drawing produces.
    """

    def assert_pplus_overlap(self, poly: Box, pplus: Box, body: str) -> None:
        # PRES.5: Pplus at least 0.3 um beyond the Poly2, sides and ends.
        for side in ("left", "right", "bottom", "top"):
            self.assertTrue(
                at_least(overlap(pplus, poly, side), PRES5_PPLUS_OVERLAP_UM),
                f"{body}: Pplus is {overlap(pplus, poly, side):.3f} um beyond "
                f"the Poly2 on the {side} (PRES.5 asks 0.30)",
            )

    def assert_sab_width(self, poly: Box, sab: Box, body: str) -> None:
        # PRES.6: SAB at least 0.28 um beyond the resistor in width. The SAB
        # ends with the body, so it is the body's Poly2 span this measures --
        # the stripe's own x bounds, which are the same rectangle's.
        for side in ("left", "right"):
            self.assertTrue(
                at_least(overlap(sab, poly, side), PRES6_SAB_OVERLAP_WIDTH_UM),
                f"{body}: SAB is {overlap(sab, poly, side):.3f} um beyond the "
                f"Poly2 in width on the {side} (PRES.6 asks 0.28)",
            )

    def assert_sab_clears_contacts(
        self, sab: Box, contacts: list[tuple[float, float]], body: str
    ) -> None:
        # PRES.7: SAB at least 0.22 um from every contact on the Poly2.
        self.assertEqual(len(contacts), 2, f"{body}: expected two head contacts")
        for centre in contacts:
            self.assertTrue(
                at_least(gap(sab, contact_square(centre)), PRES7_SAB_TO_CONTACT_UM),
                f"{body}: SAB is {gap(sab, contact_square(centre)):.3f} um "
                f"from the head contact at {centre} (PRES.7 asks 0.22)",
            )

    def assert_ends_coincide(self, sab: Box, res_mk: Box, body: str) -> None:
        # PRES.9a: the RES_MK length is the SAB length.
        self.assertAlmostEqual(
            sab[1], res_mk[1], places=6,
            msg=f"{body}: SAB starts at y={sab[1]} but RES_MK at y={res_mk[1]}",
        )
        self.assertAlmostEqual(
            sab[3], res_mk[3], places=6,
            msg=f"{body}: SAB ends at y={sab[3]} but RES_MK at y={res_mk[3]}",
        )

    def assert_recognised_body(
        self, poly: Box, pplus: Box, sab: Box, res_mk: Box,
        width: float, length: float, body: str,
    ) -> None:
        # ``Poly2 & RES_MK & Pplus & SAB`` is what the extractor measures: it
        # must be the leg rectangle, whatever the marks do around it.
        region = intersect([poly, pplus, sab, res_mk])
        self.assertIsNotNone(region, f"{body}: the four layers do not overlap")
        self.assertAlmostEqual(region[0], poly[0], places=6, msg=body)
        self.assertAlmostEqual(region[2], poly[2], places=6, msg=body)
        self.assertAlmostEqual(region[3] - region[1], length, places=6, msg=body)
        self.assertAlmostEqual(region[2] - region[0], width, places=6, msg=body)
        self.assertAlmostEqual(region[1], res_mk[1], places=6, msg=body)


class RSegmentMarksTest(MarkChecks, unittest.TestCase):
    """``_r_segment`` on its own: the bank's width at every length it draws,
    and other sizes that fit the pitch."""

    #: (width, length): the golden width at every golden length, plus sizes
    #: the bank does not draw today. PP.2 limits the width to 2 um at this pitch.
    SIZES = (
        [(golden_width(), length) for length in sorted(set(golden_lengths()))]
        + [(1.0, 0.8), (1.6, 3.2), (2.0, 0.8), (1.0, 61.735)]
    )

    def one(self, b: RecordingBuilder, spec) -> Box:
        boxes = b.boxes.get(spec, [])
        self.assertEqual(len(boxes), 1, f"expected one box on {spec}, saw {boxes}")
        return boxes[0]

    def draw(self, width: float, length: float) -> dict:
        b = RecordingBuilder()
        bc._r_segment(b, 306.0, 62.0, width, length)
        poly = self.one(b, bc.POLY2)
        self.assertEqual(
            poly, (306.0, 62.0, 306.0 + width, 62.0 + length + 2 * bc._R_HEAD),
            "the Poly2 stripe is the body plus one head at each end",
        )
        return {
            "poly": poly,
            "pplus": self.one(b, bc.PPLUS),
            "sab": self.one(b, bc.SAB),
            "res_mk": self.one(b, bc.RES_MK),
            "contacts": b.contacts,
            "width": width,
            "length": length,
        }

    def each(self, check) -> None:
        for width, length in self.SIZES:
            with self.subTest(width=width, length=length):
                leg = self.draw(width, length)
                check(leg, f"_r_segment(width={width}, length={length})")

    def test_pres5_pplus_beyond_the_poly2_on_every_side(self):
        self.each(lambda leg, body: self.assert_pplus_overlap(leg["poly"], leg["pplus"], body))

    def test_rejects_width_one_grid_step_over_the_pplus_spacing_limit(self):
        # 2.005 um leaves 0.395 um between implants and a legal 0.435 um between SABs.
        with self.assertRaisesRegex(AssertionError, r"PP\.2"):
            bc._r_segment(RecordingBuilder(), 0, 0, 2.005, 3.2)

    def test_pres6_sab_beyond_the_body_in_width(self):
        self.each(lambda leg, body: self.assert_sab_width(leg["poly"], leg["sab"], body))

    def test_pres6_geometry_uses_its_own_sab_overhang(self):
        baseline = self.draw(2.0, 3.2)
        # This is a legal increase for the high-sheet resistors under HRES.9
        # and SB.2. The plain bank is sized independently under PRES.6.
        with patch.object(bc, "SAB_OVERHANG_UM", 0.285):
            self.assertEqual(self.draw(2.0, 3.2)["sab"], baseline["sab"])

    def test_pres7_sab_clear_of_the_head_contacts(self):
        self.each(lambda leg, body: self.assert_sab_clears_contacts(leg["sab"], leg["contacts"], body))

    def test_pres9a_sab_ends_coincide_with_res_mk(self):
        self.each(lambda leg, body: self.assert_ends_coincide(leg["sab"], leg["res_mk"], body))

    def test_recognised_body_is_the_leg_rectangle(self):
        def check(leg, body):
            # The body the netlist asked for is the RES_MK rectangle, and
            # ``Poly2 & RES_MK & Pplus & SAB`` is what the extractor measures.
            self.assertAlmostEqual(
                leg["res_mk"][3] - leg["res_mk"][1], leg["length"], places=6, msg=body)
            self.assert_recognised_body(
                leg["poly"], leg["pplus"], leg["sab"], leg["res_mk"],
                leg["width"], leg["length"], body)
        self.each(check)


class TempCoreBankMarksTest(MarkChecks, unittest.TestCase):
    """The bank as ``temp_core`` draws it: every marked body, in place."""

    @classmethod
    def setUpClass(cls):
        cls.b = RecordingBuilder()
        bc._temp_core_resistor_bank(cls.b, StubChannel(), bc._FIELD_X0, bc._FIELD_Y0)
        cls.bodies = sorted(cls.b.boxes[bc.RES_MK], key=lambda r: r[0])
        cls.legs = [cls.leg_of(cls.b, res_mk) for res_mk in cls.bodies]

    @staticmethod
    def leg_of(b: RecordingBuilder, res_mk: Box) -> dict:
        """The rectangles of the leg a RES_MK sits on, found by geometry.

        RES_MK is wider than the leg's Poly2 in ``x`` and shorter than the
        Poly2 stripe in ``y`` (the heads run past it), which is what picks the
        stripe out; its Pplus is the shape covering that stripe, its SAB the
        shape meeting the mark, its contacts the two inside the stripe.
        """
        polys = [p for p in b.boxes[bc.POLY2]
                 if res_mk[0] < p[0] and p[2] < res_mk[2] and p[1] <= res_mk[1] and res_mk[3] <= p[3]]
        assert len(polys) == 1, f"no Poly2 stripe under RES_MK {res_mk}"
        poly = polys[0]
        pplus = [p for p in b.boxes[bc.PPLUS]
                 if p[0] <= poly[0] and poly[2] <= p[2] and p[1] <= poly[1] and poly[3] <= p[3]]
        assert len(pplus) == 1, f"no Pplus around the leg at x={poly[0]}"
        sabs = [s for s in b.boxes[bc.SAB] if gap(s, res_mk) == 0.0]
        assert len(sabs) == 1, f"no SAB on RES_MK {res_mk}"
        contacts = [c for c in b.contacts if poly[0] < c[0] < poly[2] and poly[1] < c[1] < poly[3]]
        return {"poly": poly, "pplus": pplus[0], "sab": sabs[0], "contacts": contacts, "res_mk": res_mk}

    def test_every_golden_body_is_drawn_and_marked(self):
        self.assertEqual(len(self.bodies), len(golden_lengths()))

    def each(self, check) -> None:
        for leg in self.legs:
            with self.subTest(res_mk=leg["res_mk"]):
                check(leg, f"body with RES_MK {leg['res_mk']}")

    def test_pres5_pplus_beyond_the_poly2_on_every_side(self):
        self.each(lambda leg, body: self.assert_pplus_overlap(leg["poly"], leg["pplus"], body))

    def test_pres6_sab_beyond_the_body_in_width(self):
        self.each(lambda leg, body: self.assert_sab_width(leg["poly"], leg["sab"], body))

    def test_pres7_sab_clear_of_the_head_contacts(self):
        self.each(lambda leg, body: self.assert_sab_clears_contacts(leg["sab"], leg["contacts"], body))

    def test_pres9a_sab_ends_coincide_with_res_mk(self):
        self.each(lambda leg, body: self.assert_ends_coincide(leg["sab"], leg["res_mk"], body))

    def test_recognised_body_is_the_leg_rectangle(self):
        def check(leg, body):
            self.assert_recognised_body(
                leg["poly"], leg["pplus"], leg["sab"], leg["res_mk"],
                golden_width(), leg["res_mk"][3] - leg["res_mk"][1], body)
        self.each(check)

    def test_neighbouring_legs_keep_the_implant_and_sab_spaces(self):
        # The floors above are also ceilings: with Pplus 0.3 um past a 2 um
        # body on a 3 um pitch the implants sit at exactly PP.2's 0.4 um, and
        # the dummies' implants are drawn the same way.
        pplus = sorted(self.b.boxes[bc.PPLUS], key=lambda r: r[0])
        self.assertEqual(len(pplus), len(self.bodies) + 2 * bc._R_DUMMY_LEGS)
        for left, right in zip(pplus, pplus[1:]):
            with self.subTest(pplus=(left, right)):
                self.assertTrue(
                    at_least(right[0] - left[2], PP2_PPLUS_SPACE_UM),
                    f"Pplus at x={left[0]} and x={right[0]} are {right[0] - left[2]:.3f} um apart (PP.2 asks 0.40)",
                )
        sab = sorted(self.b.boxes[bc.SAB], key=lambda r: r[0])
        for left, right in zip(sab, sab[1:]):
            with self.subTest(sab=(left, right)):
                self.assertTrue(
                    at_least(right[0] - left[2], bc.SAB_SPACE_MIN_UM),
                    f"SAB at x={left[0]} and x={right[0]} are {right[0] - left[2]:.3f} um apart (SB.2 asks 0.42)",
                )


if __name__ == "__main__":
    unittest.main()
