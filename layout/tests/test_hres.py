#!/usr/bin/env python3
"""Unit tests for the high-sheet-rho poly resistors' DRM geometry (#849).

    python3 -m unittest discover -s layout/tests -v

``_poly_resistor`` (``bias_core``'s ``XR1``/``XR2``/``XRZ``/``XRT`` strings)
and ``_resistor_string`` (``por_comparator``'s sense divider) draw
``ppolyf_u_3k`` bodies. The gf180mcu DRM (10.3, HRES) fixes that geometry:
the body is the Poly2 between two p+ heads, Pplus overlaps the SAB by
exactly 0.1 um and nowhere covers the body, each head contact sits 0.2 um
inside Pplus, SAB runs 0.28 um past the Poly2 in width, RES_MK ends where
the Pplus does, and the ``Resistor`` layer covers the whole island by
0.4 um. The PDK's native deck checks it (``rule_decks/hres.rb``); the curated
``klt`` deck runs none of ``HRES.*``, and -- because that deck *selects* a
high-sheet resistor by its Pplus -- a body drawn without any Pplus is
skipped by every one of those rules, so a clean run alone proves nothing.
These tests measure each rule against the rule's own number, on every
high-sheet body the golden netlists ask for, with no PDK, ``klt`` or
``klayout``: both constructions only call ``box`` and ``contact``.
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
except ImportError:  # pragma: no cover - headless Python 3.9 leg
    kdb = None

Rect = tuple[float, float, float, float]


class RecordingBuilder:
    """``CellBuilder`` stand-in recording every box, per layer, and contact."""

    def __init__(self) -> None:
        self.boxes: dict[tuple[int, int], list[Rect]] = {}
        self.contacts: list[tuple[float, float]] = []

    def box(self, spec, x0: float, y0: float, x1: float, y1: float) -> None:
        self.boxes.setdefault(spec, []).append((x0, y0, x1, y1))

    def contact(self, x: float, y: float) -> None:
        self.contacts.append((x, y))


def grown(r: Rect, d: float) -> Rect:
    return (r[0] - d, r[1] - d, r[2] + d, r[3] + d)


def bbox(boxes: list[Rect]) -> Rect:
    return (
        min(b[0] for b in boxes), min(b[1] for b in boxes),
        max(b[2] for b in boxes), max(b[3] for b in boxes),
    )


def overlap(a: Rect, b: Rect) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0.0, min(a[3], b[3]) - max(a[1], b[1]))


def gap(a: Rect, b: Rect) -> float:
    """Axis-aligned separation; negative when the two overlap."""
    return max(a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3])


def covered(target: Rect, boxes: list[Rect]) -> bool:
    """``target`` lies inside the union of the axis-aligned ``boxes``."""
    xs = sorted({target[0], target[2]} | {x for b in boxes for x in (b[0], b[2])})
    for x0, x1 in zip(xs, xs[1:]):
        if x0 < target[0] - 1e-9 or x1 > target[2] + 1e-9:
            continue
        spans = sorted((b[1], b[3]) for b in boxes if b[0] <= x0 + 1e-9 and b[2] >= x1 - 1e-9)
        reach = target[1]
        for low, high in spans:
            if reach >= target[3] - 1e-9:
                break
            if low > reach + 1e-9:
                return False
            reach = max(reach, high)
        if reach < target[3] - 1e-9:
            return False
    return True


class Body:
    """One drawn high-sheet resistor, as the recorder saw it."""

    def __init__(self, b: RecordingBuilder) -> None:
        self.builder = b
        self.poly = b.boxes.get(bc.POLY2, [])
        self.sab = b.boxes.get(bc.SAB, [])
        self.resmk = b.boxes.get(bc.RES_MK, [])
        self.res = b.boxes.get(bc.RESISTOR_ID, [])
        self.pplus = b.boxes.get(bc.PPLUS, [])
        self.contacts = list(b.contacts)


def bias_core_bodies(*, hres: bool = True) -> dict[str, Body]:
    """The four ``bias_core`` strings, each drawn as the cell draws it."""
    cards = bc._golden_resistors("bias_core.spice", "bias_core")
    names = sorted(set(bc.BIAS_CORE_RESISTOR_ORDER) | {bc.BIAS_CORE_RELOCATED_RESISTOR})
    out = {}
    for name in names:
        card = cards[name]
        width = bc.lvsref.to_um(card["params"]["r_width"])
        _w, _h, segments = bc._resistor_bank_extent(card)
        b = RecordingBuilder()
        bc._poly_resistor(b, 87.78, 68.3, width, segments[0], len(segments), hres=hres)
        out[f"bias_core.{name}"] = Body(b)
    return out


def divider_bodies(*, hres: bool = True) -> dict[str, Body]:
    """The three sense-divider strings, each drawn as the cell draws it."""
    leg_w, lengths = bc._divider_resistor_lengths()
    out = {}
    for name, length in lengths.items():
        legs, leg_len, tail_extra = bc._resistor_leg_plan(length, leg_w)
        b = RecordingBuilder()
        bc._resistor_string(
            b, 7.213, bc.DIVIDER_BASE_Y_UM,
            leg_w=leg_w, legs=legs, leg_len=leg_len, tail_extra=tail_extra, hres=hres,
        )
        out[f"por_comparator.{name}"] = Body(b)
    return out


ALL_BODIES = {**bias_core_bodies(), **divider_bodies()}


class HresTest(unittest.TestCase):
    """Every rule, on every one of the seven golden high-sheet bodies."""

    def bodies(self):
        return ALL_BODIES.items()

    def test_redraw_preserves_the_pex_assembly_resistor_bodies(self):
        # Compare every segment and turn, including the relocated bias tap
        # and the divider's longer last leg. The parasitics can still change.
        assembly = {**bias_core_bodies(hres=False), **divider_bodies(hres=False)}
        for name, standalone in self.bodies():
            with self.subTest(name=name):
                self.assertEqual(standalone.resmk, assembly[name].resmk)
                self.assertEqual(assembly[name].res, assembly[name].resmk)
                self.assertEqual(len(standalone.res), 1)

    def test_seven_bodies_fourteen_contacts(self):
        self.assertEqual(sorted(ALL_BODIES), [
            "bias_core.XR1", "bias_core.XR2", "bias_core.XRT", "bias_core.XRZ",
            "por_comparator.XRBOT", "por_comparator.XRHYS", "por_comparator.XRTOP",
        ])
        for name, r in self.bodies():
            self.assertEqual(len(r.contacts), 2, name)

    def test_contact_is_02_um_inside_pplus(self):
        # HRES.7: minimum Pplus overlap of contact on Poly2 resistor, 0.2 um.
        h = bc.CONTACT_SIDE_UM / 2.0
        for name, r in self.bodies():
            for cx, cy in r.contacts:
                square = (cx - h, cy - h, cx + h, cy + h)
                self.assertTrue(
                    covered(grown(square, 0.2), r.pplus),
                    f"{name}: contact {(cx, cy)} is not 0.2 um inside Pplus",
                )

    def test_no_pplus_over_a_body(self):
        # HRES.10: the body is the Poly2 *between* the p+ heads.
        for name, r in self.bodies():
            for body in r.resmk:
                for p in r.pplus:
                    self.assertEqual(overlap(body, p), 0.0,
                                     f"{name}: Pplus {p} covers body {body}")

    def test_pplus_overlaps_sab_by_exactly_01_um(self):
        # HRES.10: minimum & maximum Pplus overlap of SAB is 0.1 um. Every
        # Pplus rectangle meets the SAB, and each meeting is a 0.1 um strip.
        ov = bc.HRES_PPLUS_SAB_OVERLAP_UM
        self.assertEqual(ov, 0.1)
        for name, r in self.bodies():
            for p in r.pplus:
                self.assertTrue(any(overlap(p, s) > 0 for s in r.sab),
                                f"{name}: Pplus {p} does not overlap any SAB")
                for s in r.sab:
                    if overlap(p, s) > 0:
                        w = min(p[2], s[2]) - max(p[0], s[0])
                        h = min(p[3], s[3]) - max(p[1], s[1])
                        self.assertAlmostEqual(min(w, h), ov, places=9,
                                               msg=f"{name}: Pplus {p} / SAB {s}")

    def test_res_mk_ends_on_the_pplus_edge(self):
        # HRES.12a: RES_MK length coincides with the resistor length the
        # Pplus space defines. Wherever a body end abuts Poly2, the 0.1 um of
        # Poly2 beyond it is a p+ head running under the SAB -- and no body
        # end abuts a Pplus rectangle any further in.
        ov = bc.HRES_PPLUS_SAB_OVERLAP_UM
        for name, r in self.bodies():
            for body in r.resmk:
                for end, strip in (
                    ("low", (body[0], body[1] - ov, body[2], body[1])),
                    ("high", (body[0], body[3], body[2], body[3] + ov)),
                ):
                    if not covered(strip, r.poly):
                        continue  # a turn: the body runs on through it
                    self.assertTrue(covered(strip, r.sab), f"{name}: {end} strip is not under SAB")
                    self.assertTrue(covered(strip, r.pplus), f"{name}: {end} strip is not Pplus")

    def test_sab_runs_028_um_past_the_poly(self):
        # HRES.9: minimum salicide block overlap of Poly2 resistor in width
        # direction, 0.28 um, on every side a Poly2 edge lies under SAB.
        # Each SAB rectangle sits on the one Poly2 rectangle it mostly covers:
        # laterally it clears that Poly2 by the overhang; and in a serpentine
        # every SAB end that runs past a row line clears it by as much.
        self.assertGreaterEqual(bc.SAB_OVERHANG_UM, 0.28)
        d = bc.SAB_OVERHANG_UM
        for name, r in self.bodies():
            for s in r.sab:
                p = max(r.poly, key=lambda q: overlap(q, s))
                self.assertGreater(overlap(p, s), 0.0, f"{name}: SAB {s} is over no Poly2")
                self.assertLessEqual(s[0], p[0] - d + 1e-9, f"{name}: SAB {s}, left")
                self.assertGreaterEqual(s[2], p[2] + d - 1e-9, f"{name}: SAB {s}, right")
                if not name.startswith("por_comparator."):
                    continue
                if s[1] < p[1] - 1e-9:
                    self.assertLessEqual(s[1], p[1] - d + 1e-9, f"{name}: SAB {s}, below")
                if s[3] > p[3] + 1e-9:
                    self.assertGreaterEqual(s[3], p[3] + d - 1e-9, f"{name}: SAB {s}, above")

    def test_resistor_covers_the_whole_island_by_04_um(self):
        # HRES.4: minimum RESISTOR overlap of Poly2 resistor, 0.4 um -- of
        # the whole island, heads and straps included.
        self.assertGreaterEqual(bc.HRES_RESISTOR_OVERLAP_UM, 0.4)
        want_d = bc.HRES_RESISTOR_OVERLAP_UM
        for name, r in self.bodies():
            want = grown(bbox(r.poly), want_d)
            self.assertEqual(len(r.res), 1, f"{name}: RESISTOR is not one rectangle")
            have = r.res[0]
            self.assertTrue(have[0] <= want[0] + 1e-9 and have[1] <= want[1] + 1e-9
                            and have[2] >= want[2] - 1e-9 and have[3] >= want[3] - 1e-9,
                            f"{name}: RESISTOR {have} does not cover {want}")

    def test_resistor_is_one_rectangle_without_a_narrow_notch(self):
        # HRES.1: RESISTOR space 0.4 um. One rectangle has no notch at all,
        # where a RESISTOR grown 0.4 um per leg would leave 0.2 um between
        # two legs 1.0 um apart.
        for name in ("bias_core.XR2", "por_comparator.XRBOT"):
            self.assertEqual(len(ALL_BODIES[name].builder.boxes[bc.RESISTOR_ID]), 1, name)

    def test_contact_keeps_022_um_from_sab(self):
        # HRES.8: space from salicide block to contact on Poly2 resistor.
        h = bc.CONTACT_SIDE_UM / 2.0
        for name, r in self.bodies():
            for cx, cy in r.contacts:
                square = (cx - h, cy - h, cx + h, cy + h)
                for s in r.sab:
                    self.assertGreaterEqual(gap(square, s), 0.22 - 1e-9,
                                            f"{name}: contact {(cx, cy)} / SAB {s}")

    def test_recognised_body_is_the_res_mk_rectangle(self):
        # The extractor sees Poly2 & SAB & RES_MK & Resistor: that is RES_MK
        # itself, so the heads changed no extracted value.
        for name, r in self.bodies():
            for body in r.resmk:
                for layer_name, layer in (("Poly2", r.poly), ("SAB", r.sab), ("Resistor", r.res)):
                    self.assertTrue(covered(body, layer),
                                    f"{name}: body {body} is not wholly on {layer_name}")

    def test_string_leg_runs_the_pplus_overlap_past_its_body(self):
        # A string's leg is 0.1 um longer than its body at every end, so the
        # body -- not the footprint -- is what stays put when the head is drawn.
        ov = bc.HRES_PPLUS_SAB_OVERLAP_UM
        for name in ("bias_core.XR1", "bias_core.XR2"):
            r = ALL_BODIES[name]
            for body in r.resmk:
                for strip in ((body[0], body[1] - ov, body[2], body[1]),
                              (body[0], body[3], body[2], body[3] + ov)):
                    self.assertTrue(covered(strip, r.poly), f"{name}: Poly2 does not run {ov} past {body}")
                    self.assertTrue(covered(strip, r.sab), f"{name}: SAB does not run {ov} past {body}")


class ResistorBankReturnTest(unittest.TestCase):
    """What ``_draw_resistor_bank`` hands back to the cell placing the bank."""

    def test_draw_returns_its_heads_and_the_extent_it_drew(self):
        # bias_core advances its bank row and sizes its passive block by the
        # width and height the draw returns, while the vacant slot closing
        # that row is sized from _resistor_bank_extent directly. Both are one
        # fold of one card, so they agree exactly -- on all four cards, the
        # relocated tap included.
        cards = bc._golden_resistors("bias_core.spice", "bias_core")
        names = sorted(set(bc.BIAS_CORE_RESISTOR_ORDER) | {bc.BIAS_CORE_RELOCATED_RESISTOR})
        self.assertEqual(len(names), 4)
        for name in names:
            card = cards[name]
            with self.subTest(name=name):
                want_w, want_h, segments = bc._resistor_bank_extent(card)
                heads, bank_w, bank_h = bc._draw_resistor_bank(
                    RecordingBuilder(), 87.78, 68.3, card, hres=True)
                self.assertEqual((bank_w, bank_h), (want_w, want_h))
                width = bc.lvsref.to_um(card["params"]["r_width"])
                self.assertEqual(heads, bc._poly_resistor(
                    RecordingBuilder(), 87.78, 68.3, width, segments[0], len(segments),
                    hres=True))


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class StandaloneBiasGeometryTest(unittest.TestCase):
    def test_committed_bias_core_has_both_layout_redraws(self):
        # The #849 standalone resistor layout and #856 PNP layout must
        # coexist in the same GDS after merging the two branches.
        layout = kdb.Layout()
        layout.read(str(bc.CELLS_DIR / "bias_core.gds"))
        cell = layout.top_cell()

        def region(spec):
            return kdb.Region(cell.begin_shapes_rec(layout.layer(*spec))).merged()

        comp = region(bc.COMP)
        nwell = region(bc.NWELL)
        nplus = region(bc.NPLUS)
        pplus = region(bc.PPLUS)
        pnps = region(bc.DRC_BJT)
        self.assertEqual(pnps.count(), 10)
        for mark in pnps.each():
            unit = kdb.Region(mark)
            well = nwell & unit
            base = comp & well & nplus
            collector = ((comp & unit) - well) & pplus
            with self.subTest(pnp=str(mark.bbox())):
                for ring in (base, collector):
                    self.assertEqual(ring.count(), 1)
                    self.assertEqual(next(ring.each()).holes(), 1)

        resistors = region(bc.RESISTOR_ID)
        contacts = region(bc.CONTACT)
        self.assertEqual(resistors.count(), 4)
        enclosure = round(0.2 / layout.dbu)
        for marker in resistors.each():
            heads = contacts & kdb.Region(marker)
            with self.subTest(resistor=str(marker.bbox())):
                self.assertEqual(heads.count(), 2)
                self.assertTrue((heads.sized(enclosure) - pplus).is_empty())


if __name__ == "__main__":
    unittest.main()
