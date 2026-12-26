#!/usr/bin/env python3
"""Unit tests for the space ``por_comparator_bias_okb_inv`` keeps between its
diffusion contacts and its gate (#853).

    python3 -m unittest discover -s layout/tests -v

CO.7 asks 0.15 um between a contact on COMP and the gate Poly2 crossing
that COMP. ``klt``'s curated ``gf180mcu`` deck neither runs nor lists
``CO.7``, and the PDK's own deck -- which reported two markers on this
cell's two source contacts, 0.14 um from the gate
(``layout/native-drc-triage.md``) -- runs only under ``make native-drc``,
which needs the PDK. No headless check covered the rule; these do.

Two layers, so that one runs wherever ``layout/tests`` runs:

* :class:`SourceContactTest` needs no ``klayout``. It records what
  ``por_comparator_bias_okb_inv`` draws and reads, for every contact on a
  diffusion, its distance to the gate Poly2 over that diffusion and its
  COMP overlap (CO.4).
* :class:`Co7ReplayTest` needs the ``klayout`` python module and skips
  without it (the same pattern ``test_tap_coverage.py`` uses). It replays
  CO.7's selection, step for step, on every cell the generator builds in
  memory.

Every test bites: each invariant is also read against the centred source
contact these replace, which leaves 0.14 um.
"""

from __future__ import annotations

import math
import sys
import unittest
import unittest.mock
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAYOUT_DIR))

import build_cells as bc  # noqa: E402  (klayout is imported lazily, per-cell)

try:
    import klayout.db as kdb  # noqa: E402
except ImportError:  # pragma: no cover - exercised on hosts without klayout
    kdb = None

CO7_SPACE_UM = 0.15  # CO.7: contact on COMP to the gate Poly2 over it
CO4_OVERLAP_UM = 0.07  # CO.4: COMP overlap of a contact
#: The COMP overlap that centres the source contact in its column again: the
#: drawing before #853. The column is 0.5 um wide, COMP edge to gate edge.
CENTRED_SOURCE_OVERLAP = 0.15
CENTRED_SOURCE_GAP = 0.14


class RecordingBuilder:
    """``CellBuilder`` stand-in: records every ``box``, ``blanket`` and
    ``contact`` as drawn rectangles.

    ``por_comparator_bias_okb_inv`` and ``_tap_strap`` draw only through
    these (plus ``label``), so a recorder with the same surface sees the
    same coordinates -- the contract ``test_sab.py`` sets.
    """

    def __init__(self) -> None:
        self.boxes: list[tuple[tuple[int, int], tuple[float, float, float, float]]] = []
        self.contacts: list[tuple[float, float, float, float]] = []

    def box(self, spec, x0: float, y0: float, x1: float, y1: float) -> None:
        self.boxes.append((spec, (x0, y0, x1, y1)))

    def blanket(self, spec, rects, grow: float) -> None:
        for x0, y0, x1, y1 in rects:
            self.boxes.append((spec, (x0 - grow, y0 - grow, x1 + grow, y1 + grow)))

    def contact(self, cx: float, cy: float) -> None:
        cx, cy = bc._snap(cx), bc._snap(cy)  # as CellBuilder.contact does
        half = bc.CONTACT_SIDE_UM / 2.0
        self.contacts.append((cx - half, cy - half, cx + half, cy + half))

    def label(self, name: str, x: float, y: float, spec=bc.METAL1_LABEL) -> None:
        pass


def _rect_gap(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    """Distance between two axis-aligned rectangles; 0 if they overlap."""
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def diffusion_contacts(b: RecordingBuilder) -> list[tuple[tuple, float, float]]:
    """``(contact, COMP overlap, gate gap)`` for every contact on a COMP.

    The overlap is the least of the contact's four insets from its COMP's
    edges (CO.4). The gap is to the nearest Poly2 rectangle crossing that
    same COMP -- the gate, which is what CO.7 measures against -- and is
    ``inf`` for a contact whose COMP no Poly2 crosses, a tap strap's.
    """
    comp = [rect for spec, rect in b.boxes if spec == bc.COMP]
    gates = [rect for spec, rect in b.boxes if spec == bc.POLY2]
    found = []
    for contact in b.contacts:
        for diffusion in comp:
            if _rect_gap(contact, diffusion) > 0.0:
                continue
            overlap = min(
                contact[0] - diffusion[0], diffusion[2] - contact[2],
                contact[1] - diffusion[1], diffusion[3] - contact[3],
            )
            over = [g for g in gates if _rect_gap(g, diffusion) == 0.0]
            gap = min((_rect_gap(contact, g) for g in over), default=math.inf)
            found.append((contact, overlap, gap))
    return found


def draw(overlap: float | None = None) -> list[tuple[tuple, float, float]]:
    """``por_comparator_bias_okb_inv`` as drawn today, or with the source
    contact's COMP overlap forced to ``overlap``."""
    if overlap is None:
        return diffusion_contacts(_draw_cell())
    with unittest.mock.patch.object(bc, "COMP_CONT_ENC_UM", overlap):
        return diffusion_contacts(_draw_cell())


def _draw_cell() -> RecordingBuilder:
    b = RecordingBuilder()
    bc.por_comparator_bias_okb_inv(b)
    return b


class SourceContactTest(unittest.TestCase):
    """Every contact on a diffusion clears CO.7 and keeps CO.4. No ``klayout``."""

    def test_the_generator_holds_the_drm_s_numbers(self):
        self.assertEqual(bc.CONTACT_GATE_SPACE_UM, CO7_SPACE_UM)
        self.assertEqual(bc.COMP_CONT_ENC_UM, CO4_OVERLAP_UM)

    def test_no_contact_is_closer_to_a_gate_than_co7_allows(self):
        short = [c for c, _o, gap in draw() if gap < CO7_SPACE_UM - 1e-9]
        self.assertEqual(short, [])

    def test_every_contact_keeps_co4_inside_its_diffusion(self):
        thin = [c for c, overlap, _g in draw() if overlap < CO4_OVERLAP_UM - 1e-9]
        self.assertEqual(thin, [])

    def test_source_contacts_split_their_margin_evenly(self):
        # The source column is 0.5 um wide and cannot centre a contact
        # legally, so the contact takes the middle of what is left once
        # both rules are kept: as far past CO.4 as past CO.7.
        drawn = draw()
        sources = [
            (overlap, gap) for c, overlap, gap in drawn
            if c[0] < 0.5 and gap < math.inf
        ]
        self.assertEqual(len(sources), 2)
        for overlap, gap in sources:
            self.assertAlmostEqual(
                overlap - CO4_OVERLAP_UM, gap - CO7_SPACE_UM, places=6
            )

    def test_a_centred_source_contact_is_short(self):
        # The drawing #853 fixes, read through the same assertion: both
        # source contacts 0.14 um from the gate, the native deck's two
        # markers. Every other contact is where it is today.
        centred = draw(CENTRED_SOURCE_OVERLAP)
        short = [c for c, _o, gap in centred if gap < CO7_SPACE_UM - 1e-9]
        self.assertEqual(len(short), 2)
        for contact, _o, gap in centred:
            if contact in short:
                self.assertAlmostEqual(gap, CENTRED_SOURCE_GAP, places=6)


def _merged(b, spec: tuple[int, int]) -> "kdb.Region":
    return kdb.Region(b.cell.begin_shapes_rec(b.layout.layer(*spec))).merged()


def co7_markers(b) -> "kdb.EdgePairs":
    """The CO.7 markers ``b`` draws, as the PDK deck finds them.

    ``rule_decks/contact.rb`` selects, step for step: the contacts on COMP,
    and the gate -- Poly2 over COMP, less the resistor marks -- and reports
    every pair less than 0.15 um apart, Euclidian. No cell draws the OTP
    mark the deck also excludes.
    """
    dbu = 1.0 / bc.DBU_UM
    comp = _merged(b, bc.COMP)
    tgate = (_merged(b, bc.POLY2) & comp) - _merged(b, bc.RES_MK)
    return (_merged(b, bc.CONTACT) & comp).separation_check(
        tgate, int(CO7_SPACE_UM * dbu), False, metrics=kdb.Region.Euclidian
    )


def build(name: str) -> bc.CellBuilder:
    b = bc.CellBuilder(name)
    bc.CELLS[name](b)
    return b


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class Co7ReplayTest(unittest.TestCase):
    """CO.7 replayed on the cells the generator builds in memory."""

    def test_no_cell_draws_a_co7_marker(self):
        for name in sorted(bc.CELLS):
            with self.subTest(cell=name):
                self.assertEqual(co7_markers(build(name)).count(), 0)

    def test_a_centred_source_contact_is_the_native_deck_s_two_markers(self):
        # Each marker spans the 0.14 um between the contact's edge and the
        # gate's, on the two devices; the cell's three parents see the same
        # two through its instance.
        expected = {"por_comparator_bias_okb_inv": 2, "por_comparator": 2,
                    "temp_por_top": 2}
        for name, count in expected.items():
            with self.subTest(cell=name):
                with unittest.mock.patch.object(
                    bc, "COMP_CONT_ENC_UM", CENTRED_SOURCE_OVERLAP
                ):
                    markers = co7_markers(build(name))
                self.assertEqual(markers.count(), count)
                self.assertEqual(
                    {round(ep.bbox().width() * bc.DBU_UM, 3)
                     for ep in markers.each()},
                    {CENTRED_SOURCE_GAP},
                )

    @staticmethod
    def diffusion_with_contact(gap: float) -> bc.CellBuilder:
        """A gated diffusion whose contact sits ``gap`` from the gate."""
        b = bc.CellBuilder("co7_synthetic")
        b.box(bc.COMP, 0.0, 0.0, 1.2, 1.0)
        b.box(bc.POLY2, 0.6, -0.3, 1.0, 1.3)
        b.contact(0.6 - gap - bc.CONTACT_SIDE_UM / 2.0, 0.5)
        return b

    def test_the_replay_reports_a_contact_014_um_from_a_gate(self):
        self.assertEqual(
            co7_markers(self.diffusion_with_contact(CENTRED_SOURCE_GAP)).count(), 1
        )

    def test_the_replay_passes_the_rule_own_limit(self):
        self.assertEqual(co7_markers(self.diffusion_with_contact(CO7_SPACE_UM)).count(), 0)


if __name__ == "__main__":
    unittest.main()
