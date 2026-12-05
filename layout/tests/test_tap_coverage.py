#!/usr/bin/env python3
"""Unit tests for build_cells.py's build-time tap/tie assertion (#532).

    python3 -m unittest discover -s layout/tests -v

The assertion under test, ``build_cells._assert_tap_coverage``, is the
mechanical stand-in for the DRM's ``DF.13_LV``/``DF.14_LV`` body-tie distance
rules (``comp.tap_distance.*`` exists only from klt 0.8.0, which #400
pinned, and as a per-polygon transcription it does not measure what this
per-point assertion does -- ``signoff/README.md``, item 3) and for the tie
itself, which the deck has no layer to check at all (klayout-tools#303). A
coverage assertion that can only pass is the same
defect this issue exists to fix -- "a passing check is not evidence the
structure exists" -- so every test here bites: each one builds a deliberately
wrong body and requires the raise, then a correct one and requires the pass.

``klayout`` is imported lazily inside ``CellBuilder``; the whole module skips
without it (the same pattern ``test_check_gds_grid.py`` uses). No PDK, no
klt.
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


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class TapCoverageAssertionTest(unittest.TestCase):
    """The assertion itself, on synthetic bodies small enough to reason about.

    Every body draws one field NMOS and one in-well PMOS, both gated, plus
    whatever taps the individual test wants judged.
    """

    def _body(self):
        b = bc.CellBuilder("tap_coverage_synthetic")
        # A gated field NMOS: comp the gate poly crosses.
        b.box(bc.COMP, 0.0, 0.0, 2.0, 1.0)
        b.box(bc.POLY2, 0.0, 0.4, 2.0, 0.8)
        # A gated in-well PMOS.
        b.box(bc.NWELL, 20.0, -1.0, 30.0, 12.0)
        b.box(bc.COMP, 22.0, 0.0, 24.0, 1.0)
        b.box(bc.POLY2, 22.0, 0.4, 24.0, 0.8)
        return b

    def _sub_tap(self, b, x0, y0, x1, y1, net="VSS", contact=True, label=True):
        b.box(bc.COMP, x0, y0, x1, y1)
        b.blanket(bc.PPLUS, [(x0, y0, x1, y1)], bc.IMPLANT_OVERHANG_UM)
        b.box(bc.METAL1, x0 - 0.05, y0 - 0.05, x1 + 0.05, y1 + 0.05)
        if contact:
            b.contact((x0 + x1) / 2.0, (y0 + y1) / 2.0)
        if label:
            b.label(net, (x0 + x1) / 2.0, (y0 + y1) / 2.0)

    def _well_tap(self, b, x0, y0, x1, y1, net="VDD"):
        b.box(bc.COMP, x0, y0, x1, y1)
        b.blanket(bc.NPLUS, [(x0, y0, x1, y1)], bc.IMPLANT_OVERHANG_UM)
        b.box(bc.METAL1, x0 - 0.05, y0 - 0.05, x1 + 0.05, y1 + 0.05)
        b.contact((x0 + x1) / 2.0, (y0 + y1) / 2.0)
        b.label(net, (x0 + x1) / 2.0, (y0 + y1) / 2.0)

    def test_a_tapped_body_passes(self):
        b = self._body()
        self._sub_tap(b, 0.0, -2.0, 2.0, -1.0)
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        bc._assert_tap_coverage(b, "tap_coverage_synthetic")  # no raise

    def test_a_tap_starved_row_bites(self):
        # The substrate tap 28 um away: DF.14_LV's exact defect shape, the
        # one temp_core's 27 NMOS fingers carried before #532.
        b = self._body()
        self._sub_tap(b, 30.0, 0.0, 32.0, 1.0)
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        with self.assertRaises(AssertionError) as raised:
            bc._assert_tap_coverage(b, "tap_coverage_synthetic")
        self.assertIn("DF.14_LV", str(raised.exception))

    def test_a_well_without_its_own_tap_bites(self):
        # A tie in a *different* well does not serve a PMOS: DF.13_LV is
        # per-well, and two physically separate Nwells do not bridge.
        b = self._body()
        self._sub_tap(b, 0.0, -2.0, 2.0, -1.0)
        b.box(bc.NWELL, 60.0, -1.0, 70.0, 12.0)  # a second, distant well
        self._well_tap(b, 62.0, 0.0, 64.0, 1.0)  # ...whose tap serves only it
        with self.assertRaises(AssertionError) as raised:
            bc._assert_tap_coverage(b, "tap_coverage_synthetic")
        self.assertIn("DF.13_LV", str(raised.exception))

    def test_square_corner_permissiveness_is_rejected(self):
        # The device corner sits 16.5 um over and 16.5 um up from the tap's
        # corner: 23.3 um Euclidean -- outside the 20 um limit -- but inside
        # a sized(20 um) square, so a square-corner check would wave it
        # through. The true-distance assertion must not.
        b = self._body()
        self._sub_tap(b, 17.5, 17.5, 18.5, 18.5)
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        with self.assertRaises(AssertionError) as raised:
            bc._assert_tap_coverage(b, "tap_coverage_synthetic")
        self.assertIn("DF.14_LV", str(raised.exception))

    def _deep_body(self, depth):
        """A field NMOS ``depth`` um deep (gate poly near its foot) plus the
        usual tapped in-well PMOS; the caller adds the substrate tap."""
        b = bc.CellBuilder("tap_coverage_synthetic")
        b.box(bc.COMP, 0.0, 0.0, 2.0, depth)
        b.box(bc.POLY2, 0.0, 0.4, 2.0, 0.8)
        b.box(bc.NWELL, 40.0, -1.0, 50.0, 12.0)
        b.box(bc.COMP, 42.0, 0.0, 44.0, 1.0)
        b.box(bc.POLY2, 42.0, 0.4, 44.0, 0.8)
        self._well_tap(b, 42.0, 2.0, 44.0, 3.0)
        return b

    def test_a_deep_run_with_its_strap_off_one_edge_bites(self):
        # The shape that escaped the nearest-point test: a strap 0.7 um off
        # the run's near edge (so the nearest corner reads 0.7 um) while the
        # run's far corner is 25.7 um away. A per-polygon minimum passes it;
        # the per-point rule must not.
        b = self._deep_body(25.0)
        self._sub_tap(b, 0.0, -1.7, 2.0, -0.7)
        with self.assertRaises(AssertionError) as raised:
            bc._assert_tap_coverage(b, "tap_coverage_synthetic")
        self.assertIn("DF.14_LV", str(raised.exception))
        self.assertIn("per point", str(raised.exception))

    def test_a_deep_run_with_a_post_down_its_end_passes(self):
        # The same run, now with a tap post along its end: every point is
        # within a couple of um of a tap.
        b = self._deep_body(25.0)
        self._sub_tap(b, 0.0, -1.7, 2.0, -0.7)
        self._sub_tap(b, 2.7, -1.7, 3.7, 25.0)
        bc._assert_tap_coverage(b, "tap_coverage_synthetic")  # no raise

    def test_a_run_just_inside_the_limit_passes(self):
        # 19.3 um deep + the 0.7 um standoff = 20.0 um to the far edge: at
        # the limit, not past it.
        b = self._deep_body(19.3)
        self._sub_tap(b, 0.0, -1.7, 2.0, -0.7)
        bc._assert_tap_coverage(b, "tap_coverage_synthetic")  # no raise

    def test_the_post_rule_matches_the_limit(self):
        self.assertFalse(bc._tap_depth_needs_post(19.3))
        self.assertTrue(bc._tap_depth_needs_post(19.4))
        self.assertTrue(bc._tap_depth_needs_post(20.0))

    def test_only_recorded_cells_get_a_ceiling(self):
        self.assertEqual(bc._tap_distance_ceiling_um("temp_core"), 20.0)
        self.assertEqual(bc._tap_distance_ceiling_um("por_comparator"), 20.0)
        self.assertGreater(bc._tap_distance_ceiling_um("bias_core"), 41.2)

    def test_a_floating_tap_bites(self):
        # Contacted, implanted, and metal-covered -- but its metal reaches no
        # labelled net, which is the tie defect the deck cannot see
        # (klayout-tools#303) and LVS only reports as a far-away mismatch.
        b = self._body()
        self._sub_tap(b, 0.0, -2.0, 2.0, -1.0, label=False)
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        with self.assertRaises(AssertionError) as raised:
            bc._assert_tap_coverage(b, "tap_coverage_synthetic")
        self.assertIn("no labelled net", str(raised.exception))

    def test_a_substrate_tap_on_the_wrong_net_bites(self):
        # A substrate tie is the VSS net; one strapped to VDD is a real
        # short the deck's rules never couple.
        b = self._body()
        self._sub_tap(b, 0.0, -2.0, 2.0, -1.0, net="VDD")
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        with self.assertRaises(AssertionError) as raised:
            bc._assert_tap_coverage(b, "tap_coverage_synthetic")
        self.assertIn("other than VSS", str(raised.exception))

    def _riser_tied_sub_tap(self, b, *, via1, riser_net="VSS"):
        """A substrate tap whose Metal1 reaches its label only via a Metal2 riser.

        The tap's own Metal1 is unlabelled; a Metal2 riser labelled
        ``riser_net`` overlies the Metal1 strap's end, and ``via1`` says
        whether the Via1 that joins them is drawn.
        """
        self._sub_tap(b, 0.0, -2.0, 2.0, -1.0, label=False)
        b.box(bc.METAL2, 1.5, -1.8, 3.0, 0.5)
        b.label(riser_net, 2.0, -0.5, spec=bc.METAL2_LABEL)
        if via1:
            b.via(bc.VIA1, 1.75, -1.2)

    def test_a_tap_tied_through_a_via_passes(self):
        # The restored connection the two tests below break.
        b = self._body()
        self._riser_tied_sub_tap(b, via1=True)
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        bc._assert_tap_coverage(b, "tap_coverage_synthetic")  # no raise

    def test_overlapping_metals_without_a_via_are_not_connected(self):
        # Metal1 under a VSS-labelled Metal2 riser with the Via1 dropped:
        # a merged 2-D conductor reads the overlap as a connection, but
        # the tap is floating.
        b = self._body()
        self._riser_tied_sub_tap(b, via1=False)
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        with self.assertRaises(AssertionError) as raised:
            bc._assert_tap_coverage(b, "tap_coverage_synthetic")
        self.assertIn("no labelled net", str(raised.exception))

    def test_a_label_on_one_metal_does_not_name_an_unvia_d_crossing(self):
        # A VDD-labelled Metal1 substrate tap crossed by an unrelated
        # VSS-labelled Metal2 line with no Via1: the tap is on VDD, not VSS.
        b = self._body()
        self._sub_tap(b, 0.0, -2.0, 2.0, -1.0, net="VDD")
        b.box(bc.METAL2, -1.0, -1.8, 3.0, -1.2)
        b.label("VSS", -0.5, -1.5, spec=bc.METAL2_LABEL)
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        with self.assertRaises(AssertionError) as raised:
            bc._assert_tap_coverage(b, "tap_coverage_synthetic")
        self.assertIn("other than VSS", str(raised.exception))

    def test_an_uncontacted_tap_bites(self):
        # COMP + implant alone is an uncontacted junction, not a tap.
        b = self._body()
        self._sub_tap(b, 0.0, -2.0, 2.0, -1.0, contact=False)
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        with self.assertRaises(AssertionError) as raised:
            bc._assert_tap_coverage(b, "tap_coverage_synthetic")
        self.assertIn("no contact", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
