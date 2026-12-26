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

import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAYOUT_DIR))

import build_cells as bc  # noqa: E402  (klayout is imported lazily, per-cell)
import native_drc  # noqa: E402

try:
    import klayout.db as kdb  # noqa: E402
except ImportError:  # pragma: no cover - exercised on hosts without klayout
    kdb = None


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class TapCoverageAssertionTest(unittest.TestCase):
    """The assertion itself, on synthetic bodies small enough to reason about.

    Every body draws one field NMOS and one in-well PMOS, both gated, plus
    whatever taps the individual test wants judged. The last group covers
    the single-finger tile rows' own tie rule, which is pure arithmetic.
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

    def test_the_post_rule_takes_the_straps_own_standoff(self):
        # The strap's standoff is part of the reach: the same 19.3 um run is
        # inside the limit behind a 0.7 um standoff and past it behind the
        # tile row's 1.2 um one.
        self.assertFalse(bc._tap_depth_needs_post(19.3, bc.TAP_STANDOFF_UM))
        self.assertTrue(bc._tap_depth_needs_post(19.3, bc.PMOS_ROW_TIE_STANDOFF_UM))
        self.assertFalse(bc._tap_depth_needs_post(18.8, bc.PMOS_ROW_TIE_STANDOFF_UM))

    def test_an_emitter_out_of_reach_of_its_well_tap_bites(self):
        # A PNP emitter is p+ diffusion in a well exactly as a PMOS
        # source/drain is, and DF.13_LV caps *that*: `klt tap-distance`'s
        # own subject is `Comp & Pplus & Nwell - Poly2`. bias_core's PNP
        # array sat 29 um from its tap ring while this gate read it clean,
        # because the only subject it knew was gated diffusion (#733).
        b = self._body()
        self._sub_tap(b, 0.0, -2.0, 2.0, -1.0)
        b.box(bc.NWELL, 20.0, -1.0, 70.0, 12.0)  # the well, run out to the right
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        # An ungated p+ emitter, 31 um past the well's only tap.
        b.box(bc.COMP, 55.0, 0.0, 65.0, 10.0)
        b.box(bc.PPLUS, 54.75, -0.25, 65.25, 10.25)
        with self.assertRaises(AssertionError) as raised:
            bc._assert_tap_coverage(b, "tap_coverage_synthetic")
        self.assertIn("DF.13_LV", str(raised.exception))

    def test_an_emitter_within_reach_of_a_well_tap_passes(self):
        # The same emitter, with a tie of its own well beside it.
        b = self._body()
        self._sub_tap(b, 0.0, -2.0, 2.0, -1.0)
        b.box(bc.NWELL, 20.0, -1.0, 70.0, 12.0)
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        b.box(bc.COMP, 55.0, 0.0, 65.0, 10.0)
        b.box(bc.PPLUS, 54.75, -0.25, 65.25, 10.25)
        self._well_tap(b, 56.0, 11.0, 64.0, 11.8)
        bc._assert_tap_coverage(b, "tap_coverage_synthetic")  # no raise

    def test_ungated_field_nplus_requires_a_substrate_tap_in_reach(self):
        b = self._body()
        self._sub_tap(b, 0.0, -2.0, 2.0, -1.0)
        self._well_tap(b, 22.0, 2.0, 24.0, 3.0)
        b.box(bc.COMP, 55.0, 0.0, 65.0, 10.0)
        b.box(bc.NPLUS, 54.75, -0.25, 65.25, 10.25)
        with self.assertRaisesRegex(AssertionError, "DF.14_LV"):
            bc._assert_tap_coverage(b, "tap_coverage_synthetic")
        self._sub_tap(b, 56.0, 11.0, 64.0, 12.0)
        bc._assert_tap_coverage(b, "tap_coverage_synthetic")

    def test_the_tile_post_rule_matches_the_limit(self):
        # A PMOS tile is one finger ``w`` um deep and its row's tie strap
        # sits PMOS_ROW_TIE_STANDOFF_UM below it: 18.8 um puts the far
        # source/drain corner exactly 20 um from the well's only tap, 18.9
        # is past it. bias_core's 40 um XMPIB is the tile that needs one.
        self.assertFalse(bc._tile_needs_tie_post("pfet_03v3", 18.8))
        self.assertTrue(bc._tile_needs_tie_post("pfet_03v3", 18.9))
        self.assertTrue(bc._tile_needs_tie_post("pfet_03v3", 40.0))

    def test_the_tile_post_rule_is_for_well_devices_only(self):
        # A field NMOS as deep misses DF.14_LV the same way, but no netlist
        # draws one and no post is drawn for it: _assert_tap_coverage fails
        # that build instead of this rule quietly claiming a tie.
        self.assertFalse(bc._tile_needs_tie_post("nfet_03v3", 40.0))

    def test_placement_opens_room_for_a_deep_tiles_tie_post(self):
        # Only the post's own tile gets the wider gap, and it gets exactly
        # the post's standoff and width on top of the ordinary tile gap.
        tiles = bc._place_tiles(
            bc._golden_devices("bias_core.spice", "bias_core"),
            (bc.BIAS_CORE_PMOS, bc.BIAS_CORE_NMOS),
        )
        deep = [
            tile["name"]
            for tile in tiles
            if bc._tile_needs_tie_post(tile["model"], tile["w"])
        ]
        self.assertEqual(deep, ["XMPIB"])
        by_name = {tile["name"]: tile for tile in tiles}
        self.assertAlmostEqual(
            by_name["XMPIB"]["x0"] - bc._tile_x1(by_name["XMBP"]),
            bc.TILE_GAP_UM + bc.TAP_STANDOFF_UM + bc.TAP_STRAP_H_UM,
        )
        self.assertAlmostEqual(
            by_name["XMBP"]["x0"] - bc._tile_x1(by_name["XMPBN"]), bc.TILE_GAP_UM
        )

    def _deep_well_body(self, depth):
        """One gated in-well PMOS ``depth`` um deep, its well's only tap a
        strap :data:`TAP_STANDOFF_UM` below it."""
        b = bc.CellBuilder("tap_coverage_synthetic")
        b.box(bc.NWELL, 40.0, -3.0, 50.0, depth + 1.0)
        b.box(bc.COMP, 42.0, 0.0, 44.0, depth)
        b.box(bc.POLY2, 42.0, 0.4, 44.0, 0.8)
        self._well_tap(b, 42.0, -1.7, 44.0, -0.7)
        return b

    def test_no_cell_is_exempt_from_the_limit(self):
        # bias_core and the top cell were held to a recorded 41.25 um
        # ceiling until #733 drew their taps, and a ceiling is what let a
        # 41 um miss stand. A well device whose far corner is 21.7 um from
        # its well's only tap now bites under those names as it always did
        # under every other cell's.
        for cell in bc.CELLS:
            with self.assertRaises(AssertionError) as raised:
                bc._assert_tap_coverage(self._deep_well_body(21.0), cell)
            self.assertIn("DF.13_LV", str(raised.exception))
        # 19.3 um deep + the 0.7 um standoff = 20.0 um: at the limit.
        bc._assert_tap_coverage(self._deep_well_body(19.3), "bias_core")  # no raise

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


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class BiasCoreTapWiringTest(unittest.TestCase):
    """``bias_core`` clears the limit only because it draws the taps (#733).

    Until #733 the cell was held to a recorded ceiling: its 40 um ``XMPIB``
    put one source/drain corner 41.2 um from the PMOS row's only tie, and
    its PNP array's inner emitters 29.0 um from the base tub's ring. The
    PMOS fix is a helper the cell body calls, so it is removed here and the
    build has to fail -- a tap nobody draws is the defect itself. The PNP
    half is now met by every unit's own base ring (#856, the ring 0.32 um
    from its emitter). Removing that ring must fail the build.
    """

    def build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bc.build("bias_core", Path(tmp))

    def assert_bites(self, helper: str, *named: str) -> None:
        with unittest.mock.patch.object(bc, helper, lambda *args: None):
            with self.assertRaises(AssertionError) as raised:
                self.build()
        message = str(raised.exception)
        for name in named:
            self.assertIn(name, message)

    def test_bias_core_builds_at_the_limit(self):
        # Both Nwells, emitters included, inside the DRM's 20 um per point.
        self.build()

    def test_each_pnp_has_its_own_well_and_rings_and_the_array_mirrors_about_xq1(self):
        b = bc.CellBuilder("bias_core")
        bc.bias_core(b)

        def region(layer):
            return kdb.Region(b.cell.begin_shapes_rec(b._layer(layer))).merged()

        marks = region(bc.DRC_BJT)
        wells = region(bc.NWELL)
        comp = region(bc.COMP)
        self.assertEqual(marks.count(), 10)
        for mark in marks.each():
            box = kdb.Region(mark)
            # BJT.2 requires the marked p+ collector on the substrate.
            # The same mark also encloses the whole well and its n+ base ring.
            well = wells.interacting(box)
            self.assertEqual(well.count(), 1)
            self.assertTrue((well - box).is_empty())
            base = comp & region(bc.NPLUS) & well
            self.assertFalse(base.is_empty())
            collector = (comp & region(bc.PPLUS) - wells).interacting(box)
            self.assertFalse(collector.is_empty())
            self.assertTrue((collector - box).is_empty())
        # The 1:8 array is the first three columns; its silicon -- the n+ base
        # ring of every unit and the p+ collector ring outside every well --
        # is mirror-symmetric about XQ1's column, which is what the
        # common-centroid matching rests on. (The Metal1 is not: a unit's
        # moat opens toward whichever side its emitter leaves on, exactly as
        # the emitter plates themselves always reached W or E. XQR, not part
        # of the ratio, takes a fourth column.)
        columns = sorted({mark.bbox().left for mark in marks.each()})
        mark_width = next(marks.each()).bbox().width()
        block = kdb.Region(
            kdb.Box(columns[0], marks.bbox().bottom,
                    columns[2] + mark_width, marks.bbox().top)
        )
        mirror = kdb.Trans(kdb.Trans.M90, 2 * columns[1] + mark_width, 0)
        taps = comp & region(bc.NPLUS)
        collectors = comp & region(bc.PPLUS) - wells
        for shapes in (taps, collectors):
            left = shapes & block
            right = shapes & block.transformed(mirror)
            self.assertFalse(left.is_empty())
            self.assertTrue((left.transformed(mirror) ^ right).is_empty())

    def test_without_the_deep_tiles_tie_post_it_bites(self):
        self.assert_bites("_draw_pmos_row_tie_posts", "DF.13_LV", "bias_core")

    def test_swapping_one_pnp_ring_implant_fails_the_build(self):
        draw_ring = bc._pnp_ring
        for original, replacement, message in (
            (bc.PPLUS, bc.NPLUS, "ungated COMP outside every Nwell"),
            (bc.NPLUS, bc.PPLUS, "PNP base ring COMP"),
        ):
            with self.subTest(implant=original):
                swapped = False

                def swap_first_ring(b, spec, cx, cy, inner, width, open_side=None):
                    nonlocal swapped
                    if spec == original and not swapped:
                        spec = replacement
                        swapped = True
                    draw_ring(b, spec, cx, cy, inner, width, open_side)

                with unittest.mock.patch.object(bc, "_pnp_ring", swap_first_ring):
                    with self.assertRaisesRegex(AssertionError, message):
                        self.build()
                self.assertTrue(swapped)

    def test_without_a_units_base_ring_it_bites(self):
        # The case the gate once missed: an emitter is not gated diffusion.
        # A unit with its well but no base ring has no tap of its own.
        def well_only(b, cx, cy, marked=True):
            h = bc.PNP_WELL_HALF_UM
            b.box(bc.NWELL, cx - h, cy - h, cx + h, cy + h)

        with unittest.mock.patch.object(bc, "_pnp_shell", well_only):
            with self.assertRaises(AssertionError) as raised:
                self.build()
        self.assertIn("DF.13_LV", str(raised.exception))


@unittest.skipUnless(kdb is not None, "klayout python module not available")
class PnpReferenceGeometryTest(unittest.TestCase):
    def test_marked_units_match_the_pinned_pdk_cell(self):
        direct = os.environ.get("GF180_PDK_PATH")
        pdk_root = Path(os.environ.get("PDK_ROOT") or Path.home() / ".ciel")
        pdk = Path(direct) if direct else pdk_root / "gf180mcuD"
        sources = pdk / "SOURCES"
        if not sources.is_file() or sources.read_text().strip() != (
            f"open_pdks {native_drc.OPEN_PDKS_REV}"
        ):
            self.skipTest("pinned open_pdks build is not installed")

        pnp_gds = pdk / "libs.tech/klayout/tech/pymacros/cells/bjt/pnp_10p00x10p00.gds"
        self.assertEqual(
            native_drc.sha256(pnp_gds),
            "sha256:7bd08a2c0ca61a59108bc26c1ebc1d00d3fb339e3d00d19262eb08bb62fd3733",
        )

        reference = kdb.Layout()
        reference.read(str(pnp_gds))
        block = kdb.Layout()
        block.read(str(LAYOUT_DIR / "cells/temp_por_top.gds"))
        self.assertEqual(block.dbu, reference.dbu)

        def region(layout, spec):
            cell = layout.top_cell()
            return kdb.Region(cell.begin_shapes_rec(layout.layer(*spec))).merged()

        marks = region(block, bc.DRC_BJT)
        self.assertEqual(marks.count(), 19)
        reference_mark = region(reference, bc.DRC_BJT)
        self.assertEqual(reference_mark.count(), 1)
        reference_center = reference_mark.bbox().center()
        for layer in (bc.NWELL, bc.COMP, bc.PPLUS, bc.NPLUS, bc.DRC_BJT):
            expected = region(reference, layer)
            self.assertFalse(expected.is_empty())
            actual = region(block, layer)
            for mark in marks.each():
                center = mark.bbox().center()
                with self.subTest(layer=layer, center=str(center)):
                    offset = center - reference_center
                    unit = actual & kdb.Region(mark)
                    self.assertTrue((unit ^ expected.transformed(kdb.Trans(offset))).is_empty())


if __name__ == "__main__":
    unittest.main()
