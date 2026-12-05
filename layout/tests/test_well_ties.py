#!/usr/bin/env python3
"""Unit tests for build_cells.py's build-time well-tie guard (#532, #616).

    python3 -m unittest discover -s layout/tests -v

    ``build_cells._assert_well_ties_follow_sources`` is what stands between
    the hand-kept ``_WELL_TIE_NETS`` constant and the row table that decides
    where each finger's source actually lands. A guard that can only pass is
    the same defect it exists to fix, so every test here bites: each one
    feeds the guard a deliberately wrong table or tie and requires the raise,
    then a correct one and requires the pass (the convention
    ``test_tap_coverage.py`` sets).

    The guard is a pure function of its two arguments, so most of these run
    without ``klayout``. The last class proves ``_temp_core_body`` actually
    calls it -- a guard nobody calls guards nothing -- and that one needs
    the ``klayout`` python module, which ``CellBuilder`` imports; the whole
    class skips without it (the same pattern ``test_tap_coverage.py`` uses).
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

#: The committed ``_WELL_TIE_NETS`` with the pair's well mis-tied to the rail:
#: the edit #616 reports as building ``temp_core`` without a word.
MIS_TIED = {"NW1": "VDD", "NW2": "VDD"}


def finger(well: str, source: str) -> tuple:
    """One row-table entry: a PMOS finger in ``well`` whose source is ``source``."""
    return ("p", 1.0, 1.0, "D", "G", source, well)


def sources_of(entries: list[tuple], well: str) -> set[str]:
    return {entry[5] for entry in entries if entry[0] != "gap" and entry[6] == well}


class WellTieGuardTest(unittest.TestCase):
    """The guard's two rules, on the committed row table and on synthetic ones."""

    def assert_bites(self, entries, tie_nets, *named):
        with self.assertRaises(AssertionError) as raised:
            bc._assert_well_ties_follow_sources(entries, tie_nets)
        message = str(raised.exception)
        for name in named:
            self.assertIn(name, message)

    def test_the_committed_table_passes(self):
        # The two shapes the rules exist for, read from the table rather
        # than retyped: NW1 is the mixed-source rail well and NW2 the
        # single-source pair well.
        rail = sources_of(bc._TEMP_CORE_ROW, "NW1")
        pair = sources_of(bc._TEMP_CORE_ROW, "NW2")
        self.assertEqual(bc._WELL_TIE_NETS["NW1"], "VDD")
        self.assertIn("VDD", rail)
        self.assertGreater(len(rail), 1)
        self.assertEqual(bc._WELL_TIE_NETS["NW2"], "NT")
        self.assertEqual(pair, {"NT"})
        bc._assert_well_ties_follow_sources(bc._TEMP_CORE_ROW, bc._WELL_TIE_NETS)

    def test_a_vdd_tie_on_the_single_source_pair_well_bites(self):
        self.assert_bites(bc._TEMP_CORE_ROW, MIS_TIED, "NW2", "VDD", "NT")

    def test_a_mixed_source_rail_well_tied_to_vdd_passes(self):
        # NW1's shape: cascode fingers whose sources sit on mirror drains,
        # beside fingers sourcing VDD. A blanket ``sources == {tie_net}``
        # would reject this well, which is why the carve-out exists.
        row = [finger("NW", "VDD"), finger("NW", "M1D"), finger("NW", "M3D")]
        bc._assert_well_ties_follow_sources(row, {"NW": "VDD"})

    def test_a_well_whose_only_source_is_vdd_ties_to_vdd(self):
        # The one single-source well a VDD tie is right for: its devices'
        # bulk is VDD, so this is not the shape the second rule rejects.
        row = [finger("NW", "VDD"), ("gap",), finger("NW", "VDD")]
        bc._assert_well_ties_follow_sources(row, {"NW": "VDD"})

    def test_a_non_vdd_tie_off_a_single_source_well_bites(self):
        # Either the tie or the table moved: a well of NT-sourced fingers
        # cannot be tied to another non-VDD net.
        row = [finger("NW", "NT"), finger("NW", "NT")]
        self.assert_bites(row, {"NW": "PB"}, "NW", "PB", "NT")

    def test_a_multi_source_well_on_a_non_vdd_tie_still_bites(self):
        # A mixed-source well cannot follow any one of its sources, so a
        # non-VDD tie stays rejected for it.
        row = [finger("NW", "NT"), finger("NW", "NA")]
        self.assert_bites(row, {"NW": "NT"}, "NW", "NT")

    def test_a_tie_entry_with_no_fingers_of_its_own_does_not_trip(self):
        # Zero sources is not "one source". Which wells exist is the
        # coverage assert's business in _temp_core_body, not this rule's.
        row = [finger("NW1", "VDD")]
        bc._assert_well_ties_follow_sources(row, {"NW1": "VDD", "NW2": "VDD"})


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class WellTieWiringTest(unittest.TestCase):
    """``_temp_core_body`` runs the guard on its own table and constant."""

    def test_the_temp_core_body_raises_on_a_mis_tied_well(self):
        # The build path itself, with the constant one edit away from what
        # is committed: nothing is drawn past the guard.
        with unittest.mock.patch.object(bc, "_WELL_TIE_NETS", MIS_TIED):
            with self.assertRaises(AssertionError) as raised:
                bc._temp_core_body(bc.CellBuilder("well_tie_wiring"))
        message = str(raised.exception)
        for name in ("NW2", "VDD", "NT"):
            self.assertIn(name, message)

    def test_the_temp_core_body_passes_on_the_committed_table(self):
        # NW1's mixed-source VDD entry still builds: the whole body, guard
        # and tap-coverage assertion included.
        bc._temp_core_body(bc.CellBuilder("well_tie_wiring"))


if __name__ == "__main__":
    unittest.main()
