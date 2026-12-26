#!/usr/bin/env python3
"""Unit tests for the Metal1 ``temp_core`` draws past its contacts (#852).

    python3 -m unittest discover -s layout/tests -v

CO.6a asks 0.06 um of Metal1 beyond the end of a contact that sits on a
Metal1 line no wider than 0.34 um. ``klt``'s curated ``gf180mcu`` deck lists
``CO.6a`` as unmodelled, and the PDK's own deck -- which reported 110 markers
on ``temp_core``, one at the channel end of every source/drain column
(``layout/native-drc-triage.md``) -- runs only under ``make native-drc``,
which needs the PDK. No headless check covered the rule; these do.

Two layers, so that one runs wherever ``layout/tests`` runs:

* :class:`ColumnEndOverlapTest` needs no ``klayout``. It records what
  ``_mos_finger`` draws and reads the Metal1 beyond the outermost contact at
  each end of each source/drain column, for every finger of the row table.
* :class:`Co6aReplayTest` needs the ``klayout`` python module and skips
  without it (the same pattern ``test_tap_coverage.py`` uses). It replays
  CO.6a's selection, step for step, on the ``temp_core`` the generator builds
  in memory, so it also sees a narrow line and contact drawn anywhere else
  in the cell.

Every test bites: each invariant is also read against the 0.15 um column end
these replace, which leaves 0.04 um.
"""

from __future__ import annotations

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

CO6A_END_OVERLAP_UM = 0.06  # CO.6a: Metal1 beyond the end of a contact
#: The column end before #852. Half the 0.22 um contact leaves 0.04 um.
OLD_COL_PAST_CONTACT = 0.15

FINGERS = [entry for entry in bc._TEMP_CORE_ROW if entry[0] != "gap"]
#: Row-table entries whose width puts the in-row contact pitch's last contact
#: exactly 0.3 um from the comp edge. There ``width - 0.15`` alone would leave
#: the same 0.04 um at a column's far end.
TIGHT = [
    ("n", 0.5, 0.6 + pitches * bc._CONTACT_PITCH, "VSS", "VSS", "VSS", None)
    for pitches in (1, 2, 3)
]


class RecordingBuilder:
    """``CellBuilder`` stand-in: records every ``box`` and ``contact``.

    ``_mos_finger`` draws only through these two (plus ``label``, which it
    reaches through the channel), so a recorder with the same surface sees
    the same coordinates -- the contract ``test_sab.py`` sets.
    """

    def __init__(self) -> None:
        self.boxes: list[tuple[tuple[int, int], tuple[float, float, float, float]]] = []
        self.contacts: list[tuple[float, float, float, float]] = []

    def box(self, spec, x0: float, y0: float, x1: float, y1: float) -> None:
        self.boxes.append((spec, (x0, y0, x1, y1)))

    def contact(self, cx: float, cy: float) -> None:
        cx, cy = bc._snap(cx), bc._snap(cy)  # as CellBuilder.contact does
        half = bc.CONTACT_SIDE_UM / 2.0
        self.contacts.append((cx - half, cy - half, cx + half, cy + half))

    def label(self, name: str, x: float, y: float, spec=bc.METAL1_LABEL) -> None:
        pass


def column_end_overlaps(entry: tuple) -> list[float]:
    """Draw one row-table finger; return the Metal1 beyond the outermost
    contact at each end of each of its two source/drain columns."""
    row, length, width, drain, gate, source, _well = entry
    b = RecordingBuilder()
    bc._mos_finger(
        b,
        bc._Channel(b, bc._TEMP_CORE_NETS),
        0.0,
        pmos=row == "p",
        length=length,
        width=width,
        drain=drain,
        gate=gate,
        source=source,
        row_y=0.0,
    )
    gaps = []
    for spec, (x0, y0, x1, y1) in b.boxes:
        if spec != bc.METAL1 or abs((x1 - x0) - 2.0 * bc._COL_HALF) > 1e-9:
            continue  # comp, poly, implant: not a source/drain column
        inside = [
            c
            for c in b.contacts
            if x0 < (c[0] + c[2]) / 2.0 < x1 and y0 <= (c[1] + c[3]) / 2.0 <= y1
        ]
        gaps.append(min(c[1] for c in inside) - y0)
        gaps.append(y1 - max(c[3] for c in inside))
    return gaps


class ColumnEndOverlapTest(unittest.TestCase):
    """Every end of every source/drain column clears CO.6a. No ``klayout``."""

    def short_ends(self) -> list[tuple[tuple, float]]:
        """``(finger, gap)`` for every column end short of CO.6a."""
        return [
            (entry, gap)
            for entry in FINGERS + TIGHT
            for gap in column_end_overlaps(entry)
            if gap < CO6A_END_OVERLAP_UM - 1e-9
        ]

    def test_every_column_end_runs_past_its_contact(self):
        self.assertEqual(self.short_ends(), [])

    def test_a_015_um_column_end_is_short(self):
        # The drawing #852 fixes, read through the same assertion: every
        # finger's two landing ends, and both ends of a tight width's two
        # columns, leave 0.04 um.
        with unittest.mock.patch.object(bc, "_COL_PAST_CONTACT", OLD_COL_PAST_CONTACT):
            short = self.short_ends()
        self.assertEqual(len(short), 2 * len(FINGERS) + 4 * len(TIGHT))
        for _entry, gap in short:
            self.assertAlmostEqual(
                gap, OLD_COL_PAST_CONTACT - bc.CONTACT_SIDE_UM / 2.0, places=6
            )


def _merged(b, spec: tuple[int, int]) -> "kdb.Region":
    return kdb.Region(b.cell.begin_shapes_rec(b.layout.layer(*spec))).merged()


def co6a_markers(metal1: "kdb.Region", contact: "kdb.Region") -> "kdb.EdgePairs":
    """The CO.6a markers ``contact`` draws on ``metal1``, as the PDK deck finds them.

    ``rule_decks/contact.rb`` selects, step for step: the two sides of every
    Metal1 line no wider than 0.34 um, each at least 0.24 um long; the edges
    no longer than 0.34 um that join such a pair, which are a line's ends; and
    every contact edge that faces a line end with less than 0.06 um of Metal1
    between them.
    """
    dbu = 1.0 / bc.DBU_UM
    sides = kdb.EdgePairs()
    for pair in metal1.width_check(int(0.34 * dbu) + 1).each():
        if pair.first.length() >= 0.24 * dbu and pair.second.length() >= 0.24 * dbu:
            sides.insert(pair)
    first, second = sides.first_edges(), sides.second_edges()
    ends = (
        metal1.edges()
        .with_length(None, int(0.34 * dbu))
        .interacting(first)
        .interacting(second)
        .not_(first)
        .not_(second)
    )
    return contact.edges().enclosed_check(
        ends, int(0.06 * dbu), metrics=kdb.Edges.Projection
    )


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class Co6aReplayTest(unittest.TestCase):
    """CO.6a replayed on the ``temp_core`` the generator builds in memory."""

    @staticmethod
    def build() -> tuple["kdb.Region", "kdb.Region"]:
        b = bc.CellBuilder("co6a_replay")
        bc._temp_core_body(b)
        return _merged(b, bc.METAL1), _merged(b, bc.CONTACT)

    def test_temp_core_draws_no_co6a_marker(self):
        self.assertEqual(co6a_markers(*self.build()).count(), 0)

    def test_a_015_um_column_end_is_one_marker_per_column(self):
        # Each marker is the contact's 0.22 um edge and the 0.04 um of Metal1
        # beyond it: the 110 the native deck reported on the old drawing.
        with unittest.mock.patch.object(bc, "_COL_PAST_CONTACT", OLD_COL_PAST_CONTACT):
            metal1, contact = self.build()
        markers = co6a_markers(metal1, contact)
        self.assertEqual(markers.count(), 2 * len(FINGERS))
        self.assertEqual(
            {
                (
                    round(ep.bbox().width() * bc.DBU_UM, 3),
                    round(ep.bbox().height() * bc.DBU_UM, 3),
                )
                for ep in markers.each()
            },
            {(bc.CONTACT_SIDE_UM, 0.04)},
        )

    @staticmethod
    def line_with_contact(line_width: float, end_gap: float):
        """A vertical Metal1 line with one contact whose top edge sits
        ``end_gap`` below the line's top end."""
        b = bc.CellBuilder("co6a_synthetic")
        b.box(bc.METAL1, 1.0 - line_width / 2.0, 0.0, 1.0 + line_width / 2.0, 5.0)
        b.contact(1.0, 5.0 - end_gap - bc.CONTACT_SIDE_UM / 2.0)
        return _merged(b, bc.METAL1), _merged(b, bc.CONTACT)

    def test_the_replay_reports_a_contact_004_um_from_a_line_end(self):
        metal1, contact = self.line_with_contact(2.0 * bc._COL_HALF, 0.04)
        self.assertEqual(co6a_markers(metal1, contact).count(), 1)

    def test_the_replay_passes_the_rule_own_limit(self):
        # 0.06 um is CO.6a's number, and a line wider than 0.34 um is not
        # its business.
        column = 2.0 * bc._COL_HALF
        for line_width, end_gap in ((column, CO6A_END_OVERLAP_UM), (0.36, 0.04)):
            with self.subTest(line_width=line_width, end_gap=end_gap):
                metal1, contact = self.line_with_contact(line_width, end_gap)
                self.assertEqual(co6a_markers(metal1, contact).count(), 0)


if __name__ == "__main__":
    unittest.main()
