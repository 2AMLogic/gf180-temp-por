#!/usr/bin/env python3
"""Build the layout cells under ``layout/cells/`` from a deterministic source.

    python3 layout/build_cells.py            # rebuild layout/cells/*.gds
    python3 layout/build_cells.py --check    # verify committed GDS are current
    python3 layout/build_cells.py --cell por_comparator_bias_okb_inv

Needs the ``klayout`` python module (``klt``'s own runtime dependency). If it is
not importable from the interpreter you run this with, use ``klt``'s:

    uv run --with klayout python3 layout/build_cells.py

Geometry is emitted as plain drawn rectangles on the gf180mcu drawn layers, at
coordinates written out in full below rather than produced by a PCell -- this is
the DRC/LVS **flow** bring-up (#16), not the block's real layout (#17/#18). What
matters here is that the cell is a verbatim piece of a real schematic in
``design/`` so the LVS compare has a golden netlist to answer to, and that the
stream is byte-reproducible so a recorded clean run can be re-run and re-checked.

GDS timestamps are suppressed (``gds2_write_timestamps = False``) -- without
that, two builds of identical geometry differ byte-for-byte and no committed
stream can ever be ``--check``ed.

Layers are the gf180mcu drawn layers ``klt``'s curated ``gf180mcu`` deck reads
(see ``layout/README.md`` for the deck's documented coverage limits):

    Nwell 21/0 · Comp 22/0 · Pplus 31/0 · Nplus 32/0 · Poly2 30/0 ·
    Contact 33/0 · Metal1 34/0 · Metal2 36/0
    Metal1 pin/label purpose 34/10 (net names -> extracted pin names)
    Metal4 46/0 · FuseTop 75/0 · CAP_MK 117/5 · MIM_L_MK 117/10
                    (the MiM capacitor stack, ``bias_core`` and
                    ``por_output_chain``)
    Via3 40/0 · Via4 41/0 · Metal5 81/0
                    (the drawn MiM units' plate routing, #264 -- Metal4 is
                    the bottom plate itself; the top plate's only escape is
                    Via4 -> Metal5 -> a second Via4 down a fresh Metal4
                    island, both cells only)
    SAB 49/0 · RES_MK 110/5
                    (the poly-resistor marker pair, ``temp_core``'s R2 ladder
                    only, #93)
    DRC_BJT 127/5
                    (the vertical-bipolar marker, over every drawn PNP in
                     ``temp_core`` and ``bias_core``: one PDK-cell-sized box
                     per device, #856)

Device dimensions are never retyped here. The real sub-circuit cells
(``bias_core``, ``por_comparator``, ``por_output_chain``) read every ``L``/``W``
out of their ``design/netlist/*.spice`` through ``lvs_reference``'s parser --
the same golden netlist the LVS reference is derived from -- so the layout and
the reference cannot drift apart silently: move a size in the schematic and both
``--check`` gates fail together. The same holds for a drawn shape whose own
size is load-bearing: the sense divider's legs are folded from the golden
netlist's own ``r_width`` / ``r_length``, not from a number typed in here.
"""

from __future__ import annotations

import argparse
import math
import sys
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parent
REPO_ROOT = LAYOUT_DIR.parent
CELLS_DIR = LAYOUT_DIR / "cells"

sys.path.insert(0, str(LAYOUT_DIR))

import lvs_reference as lvsref  # noqa: E402  (needs LAYOUT_DIR on sys.path)

DBU_UM = 0.001

#: gf180mcu's manufacturing grid, in um -- the pitch every drawn coordinate
#: must land on (DRM ``*_OFFGRID`` rules; modelled by the ``gf180mcu`` deck's
#: ``*.ongrid.1`` checks from klayout-tools 0.8.0 on). Finer than this only in
#: the sense that the layout DBU (1 nm) can *express* more: a coordinate exact
#: in DBU can still sit between manufacturing-grid lines, which is the defect
#: family #515 clears.
MFG_GRID_UM = 0.005


def _snap(v: float) -> float:
    """Snap ``v`` to the nearest multiple of :data:`MFG_GRID_UM`.

    Snap *centres* (and any other derived scalar) with this, then derive box
    edges from the snapped value -- never snap a box's four corners
    independently. Half-extents in this generator are all whole multiples of
    the grid, so ``snap(c) ± half`` is on-grid *and* exactly the intended
    size; rounding two edges separately is what lets them land closer
    together than the rule width (the ``contact.width.1`` failure
    :meth:`CellBuilder.contact`'s comment recounts).
    """
    return round(v / MFG_GRID_UM) * MFG_GRID_UM


NWELL = (21, 0)
COMP = (22, 0)
POLY2 = (30, 0)
CONTACT = (33, 0)
METAL1 = (34, 0)
METAL1_LABEL = (34, 10)
#: Upper routing layers. Signal routing on these is ``temp_por_top`` (#72)
#: only: every sub-circuit cell below is Metal1-only for its own MOS/passive
#: nets, and stays that way. See ``temp_por_top``'s docstring and
#: ``layout/floorplan.md`` -> "Routing / metal-level note" for why the
#: block-level assembly may use them and the sub-cells do not for *signal*
#: routing. ``bias_core`` and ``por_output_chain`` are the one exception
#: (#264): each drawn MiM unit's two plates use this whole stack -- see
#: :data:`VIA3`/:data:`VIA4`/:data:`METAL5` below -- but only to *escape* a
#: capacitor plate down to that cell's own Metal1/Poly2 nets, never to carry
#: a signal between two ordinary devices.
VIA1 = (35, 0)
METAL2 = (36, 0)
METAL2_LABEL = (36, 10)
VIA2 = (38, 0)
METAL3 = (42, 0)
#: The gf180mcu MiM capacitor stack, drawn by both ``bias_core`` (#90) and
#: ``por_output_chain`` (#92). ``klt``'s curated deck recognises exactly one
#: MiM device class, ``cap_mim_2f0_m4m5_noshield`` -- the DRM's "10.4.2 MIM
#: Option B" 5-metal stack -- as a ``FuseTop`` top plate carrying **both**
#: marker layers over a ``Metal4`` bottom plate. All four layers are read by
#: the extraction deck, and ``Metal4`` by the DRC deck's ``mim.*`` rules; none
#: is an annotation layer.
METAL4 = (46, 0)
FUSETOP = (75, 0)
CAP_MK = (117, 5)
MIM_L_MK = (117, 10)
#: The MiM top plate's only way off ``FuseTop``, per ``klt``'s
#: ``CapacitorDevice`` (klayout-tools#314, fixed in the pinned ``klt 0.2.0``):
#: a ``Via4`` landing on the top plate wires it up to ``Metal5``, and
#: ``Metal5``'s only way back down is a *second* ``Via4`` onto a fresh
#: ``Metal4`` island -- never the bottom plate's own ``Metal4``, which would
#: trip ``mim.space.1`` (#264's "Implementation notes" has the full topology
#: and the DRC rules that switch on once this geometry exists).
#: ``extract._exclude_capacitor_top_via_overlap`` (klayout-tools#364) keeps
#: the first ``Via4`` -- sitting, by the DRM's own ``MIMTM.2``, on top of the
#: bottom plate it is meant to be insulated from -- out of the deck's generic
#: via connectivity, so it does not short the two plates.
VIA3 = (40, 0)
VIA4 = (41, 0)
METAL5 = (81, 0)
#: Implant and device-marker layers -- the drawn poly resistors' and vertical
#: bipolars' own stack, shared by ``temp_core`` (#93) and ``bias_core`` (#90).
#: Only ``DRC_BJT`` carries a rule in ``klt``'s curated ``gf180mcu`` DRC deck
#: (``bjt.separation.comp.1``); the *extraction* deck reads all six.
#:
#: A plain ``ppolyf_u`` body is ``Poly2 & RES_MK & Pplus & SAB``, and the
#: high-sheet-rho family is the same stack plus the ``Resistor`` high-rho ID
#: layer. Either way the recognised body is cut out of the poly connectivity
#: region, so the marked segment is a device and the unmarked poly either side
#: of it stays the device's two terminals. ``Pplus`` is not required for that
#: recognition -- for the plain resistor it is drawn because it is what makes
#: the device *p+* poly rather than n+, and the deck reads it (the
#: ``ppolyf_u`` class's own ``requires``), so leaving it off would be a silent
#: under-description.
#:
#: The high-sheet body is the opposite case, and the DRM decides it (10.3
#: HRES): that body is *not* p+. Pplus belongs on its heads -- enclosing each
#: head contact (``HRES.7``) and overlapping the SAB by exactly 0.1 um
#: (``HRES.10``) -- and nowhere else, and the resistor's length is the
#: Pplus-to-Pplus space. So ``ppolyf_u_3k`` bodies carry Pplus at the head
#: ends only (:func:`_poly_resistor`, :func:`_resistor_string`), and the
#: PDK's own ``HRES`` deck, which selects a high-sheet resistor by its Pplus,
#: checks them (#849).
#:
#: For a vertical bipolar the deck's base region is ``Nwell`` ∩ ``DRC_BJT``, its
#: emitter is the ``Comp`` inside that base less every ``Nplus`` (so the n+ base
#: ring under the same mark stays a tie, klayout-tools#302), and it draws no
#: collector at all (the substrate is the collector). ``DRC_BJT`` being a DRC
#: layer too is why it has to stay clear of every ``Comp`` that is not part of
#: its own device. Each mark covers one unit's emitter, well and rings
#: (:func:`_pnp_shell`).
PPLUS = (31, 0)
NPLUS = (32, 0)
SAB = (49, 0)
RESISTOR_ID = (62, 0)
RES_MK = (110, 5)
DRC_BJT = (127, 5)

#: gf180mcu DRM "NP.5b"/"PP.5b" floor is 0.16 um (implant beyond its own
#: COMP) and the "NP.5a"/"PP.5a" gate-region floor is 0.23 um; the ceiling is
#: set by the measured minimum COMP-to-COMP gap in this block -- 0.50 um in
#: every cell (#516's curation pass, ``Region.space_check`` at 0.50) minus the
#: 0.16 um ``nplus.space.pcomp.1``/``pplus.space.ncomp.1`` clearance the grown
#: implant must keep to opposite-type COMP. Everything in [0.23, 0.34] works;
#: 0.25 um is on the manufacturing grid (50 dbu), which
#: ``nplus.ongrid.1``/``pplus.ongrid.1`` ask for.
IMPLANT_OVERHANG_UM = 0.25

#: The same implant floors/ceilings the deck checks, held here so the
#: build-time implant checks in :func:`_assert_implant_types` read the same
#: numbers the 0.8.0+ deck enforces (``klt deck rules --deck gf180mcu``;
#: gf180mcu DRM 7.8 Nplus / 7.9 Pplus).
IMPLANT_MIN_WIDTH_UM = 0.4  # nplus.width.1 / pplus.width.1 (NP.1 / PP.1)
IMPLANT_MIN_SPACE_UM = 0.4  # nplus.space.1 / pplus.space.1 (NP.2 / PP.2)

#: The DRM's body-tie distance ceiling for 3.3 V devices: DF.14_LV caps an
#: n+ source/drain outside every Nwell at 20 um from the nearest p+
#: substrate tap, DF.13_LV caps a p+ source/drain inside an Nwell at 20 um
#: from the nearest n+ tap **of the same well** -- two physically separate
#: wells do not bridge, so the per-well form is the one both the deck
#: (``comp.tap_distance.psub.lv.1`` / ``comp.tap_distance.nwell.lv.1``,
#: klt 0.8.0+) and :func:`_assert_tap_coverage` measure. The assertion
#: re-derives the invariant at build time, per point (a true Euclidean disc
#: around every tap, not a nearest-corner test), because no deck run replaces
#: it: the 0.6.0 deck this repo pinned until #400 predated the rules, and the
#: 0.8.0 deck's own ``comp.tap_distance.*`` rules are a per-polygon
#: transcription that reads a long source/drain with one end near a tap as
#: legal (``signoff/README.md`` -> item 3, #733).
TAP_DISTANCE_LIMIT_UM = 20.0

#: Golden MOS model -> the implant its source/drain diffusion must carry
#: (#516). ``DEVICE_CLASS`` in ``layout/lvs_reference.py`` is the source of the
#: model names; this is the one place the *drawn doping type* is decided from
#: them -- never from a drawing order or a group index, which do not agree
#: across the three ``_draw_tiles`` callers and which nothing else in the flow
#: checks (the deck cannot: ``comp.coverage.1`` is satisfied by *either*
#: implant, so a type-swapped implant passes both DRC and LVS clean).
DEVICE_IMPLANT = {"nfet_03v3": NPLUS, "pfet_03v3": PPLUS}


def _implant_for_model(model: str) -> tuple[int, int]:
    """The implant layer a golden MOS model's source/drain must carry.

    Raises on a model the deck recognises as a MOS that this table does not
    name: silently skipping one would leave its diffusion implant-free, which
    is exactly the defect this module exists not to reintroduce (#516).
    """
    implant = DEVICE_IMPLANT.get(model)
    if implant is None:
        raise AssertionError(
            f"no implant type known for MOS model {model!r} "
            f"(have: {sorted(DEVICE_IMPLANT)})"
        )
    return implant

#: gf180mcu DRM "CO.1": contact is a fixed 0.22 x 0.22 um square.
CONTACT_SIDE_UM = 0.22
#: gf180mcu DRM "Vn.1" (7.14 Vian): one rule, emitted per level as "V1.1"
#: through "V5.1" -- every via level is the same fixed 0.26 um square. The
#: pinned deck checks each drawn level's minimum width (``via1.width.1`` ...
#: ``via4.width.1``) but approximates the DRM's min/max rule with a
#: minimum-only check, so the "max" half -- an oversized square -- is held to
#: the DRM by construction here.
VIA_SIDE_UM = 0.26


def _via_square(cx: float, cy: float) -> tuple[float, float, float, float]:
    """The DRM-fixed via square centred at ``cx, cy`` -- the same square at
    every level, Via1 through Via4 (DRM "Vn.1"; see :data:`VIA_SIDE_UM`).

    The centre is snapped to the manufacturing grid first (:func:`_snap`,
    #515): callers pass :func:`_span`-derived centres that are arbitrary DBU
    multiples, while ``VIA_SIDE_UM`` is a whole multiple of the grid, so the
    snapped centre keeps the square exactly that size with every edge on-grid.

    The single derivation of that square's edges, and so -- per
    :data:`VIA_SIDE_UM` above, whose max-size half is held by construction --
    the single place that "by construction" is constructed. Every via drawer
    comes through here: :meth:`CellBuilder.via` inserts the square itself,
    while ``_TopRoutes.via1``/``_TopRoutes.via2`` take the coordinates alone,
    because their own net-tagging ``_TopRoutes.box`` has to stay on the
    insertion path.

    Returns ``(x0, y0, x1, y1)``, ready to splat into either ``box``.
    """
    cx = _snap(cx)
    cy = _snap(cy)
    half = VIA_SIDE_UM / 2.0
    return (cx - half, cy - half, cx + half, cy + half)


#: gf180mcu DRM "CO.3": minimum Poly2 overlap of a contact, all round. A Poly2
#: shape that a contact lands on has to extend at least this far past every
#: edge of the contact, so the shortest Poly2 stub that can host a contact
#: centred at ``x`` reaches ``x + CONTACT_SIDE_UM / 2 + POLY2_CONT_ENC_UM``.
POLY2_CONT_ENC_UM = 0.07
#: gf180mcu DRM "CO.6": minimum Metal1 overlap of a contact, all round --
#: 0.005 um, which is what ``klt``'s ``metal1.enclosing.contact.1`` checks.
#: Drawn at 0.04 um here (8x the rule) for the same reason
#: :data:`MIM_ENCLOSURE_UM` is drawn over its DRM value: a landing that only
#: just clears a rule is one grid-rounding away from not clearing it.
METAL1_CONT_ENC_UM = 0.04
#: The historical bottom of a device's source/drain Metal1 riser, in um. Kept
#: as a *ceiling* rather than a fixed value: :func:`_draw_tiles` takes the
#: lower of this and the enclosure line below the riser's own lowest contact,
#: so a narrow device -- whose single contact row sits at ``w / 2``, lower than
#: the inset a wide device's first row gets -- is still enclosed. Drawing this
#: as a flat 0.15 um left every ``w = 0.5 um`` device's contact protruding
#: 0.01 um below its riser: a real ``CO.6`` defect, invisible until a deck
#: carried the rule (#258, the same shape as #102/#103).
RISER_BASE_Y_UM = 0.15


class CellBuilder:
    """Thin wrapper over ``klayout.db`` so a cell body reads as geometry."""

    def __init__(self, name: str) -> None:
        import klayout.db as kdb  # imported late: see the module docstring

        self._kdb = kdb
        self.layout = kdb.Layout()
        self.layout.dbu = DBU_UM
        self.cell = self.layout.create_cell(name)

    def _layer(self, spec: tuple[int, int]) -> int:
        return self.layout.layer(spec[0], spec[1])

    def box(self, spec, x0: float, y0: float, x1: float, y1: float) -> None:
        self.cell.shapes(self._layer(spec)).insert(
            self._kdb.DBox(x0, y0, x1, y1).to_itype(self.layout.dbu)
        )

    def blanket(
        self,
        spec,
        rects: list[tuple[float, float, float, float]],
        grow: float,
    ) -> None:
        """Insert the merged union of ``rects``, each grown by ``grow``.

        This is how implant layers are drawn (#516), and the shape of the
        union matters as much as the growth: two same-type COMP shapes whose
        gap sits in (0.50, 0.90) um -- a pitch this block really contains --
        would grow into two implant boxes *inside* the 0.40 um
        ``nplus.space.1``/``pplus.space.1`` limit if drawn per shape, so any
        caller whose same-type COMP comes in such pairs passes the whole
        region's rectangles here and lets the union carry the gap as implant.
        Same-layer shapes merge freely; separate results are grown edges
        that genuinely are >= the rule space apart.

        Rings are unions too, not bounding boxes: a ring's four overlapping
        segments grow into one annulus, leaving the ring's interior free of
        implant, which a bounding-box blanket would plate across.
        """
        region = self._kdb.Region()
        for x0, y0, x1, y1 in rects:
            region.insert(
                self._kdb.DBox(
                    _snap(x0 - grow), _snap(y0 - grow),
                    _snap(x1 + grow), _snap(y1 + grow),
                ).to_itype(self.layout.dbu)
            )
        region.merge()
        self.cell.shapes(self._layer(spec)).insert(region)

    def contact(self, cx: float, cy: float) -> None:
        # Snap the centre to the PDK's 0.005 um manufacturing grid *before*
        # deriving the two edges: computing them straight from a `cx`/`cy`
        # that is not already grid-exact (e.g. an `_span()`-derived centre,
        # whose step is an arbitrary division and so is not, in general, an
        # exact multiple of the grid) lets the two edges round independently
        # and land 1 DBU closer together than `CONTACT_SIDE_UM` -- a
        # `contact.width.1` violation despite every caller asking for the
        # same fixed size (#91's sense divider first surfaced this on an
        # unrelated, pre-existing `_span()` call it happened to shift).
        # Snapping the centre instead of each edge keeps that guarantee --
        # both edges derive from one snapped centre, so they stay exactly
        # `CONTACT_SIDE_UM` apart -- and additionally puts the whole shape
        # on the manufacturing grid, which the deck's `contact.ongrid.1`
        # rule checks and 1 nm quantisation never satisfied (#515).
        cx = _snap(cx)
        cy = _snap(cy)
        half = CONTACT_SIDE_UM / 2.0
        self.box(CONTACT, cx - half, cy - half, cx + half, cy + half)

    def via(self, spec, cx: float, cy: float) -> None:
        """One DRM-sized via square centred at ``cx, cy`` -- the same
        square at every level, Via1 through Via4.

        The centre is snapped to the manufacturing grid first, for the same
        reason :meth:`contact` snaps its own (:func:`_span`-derived centres
        are arbitrary DBU multiples otherwise; #515). ``VIA_SIDE_UM`` is a
        whole multiple of the grid, so the snapped centre keeps the square
        exactly that size. The snap lives in :func:`_via_square`, the single
        derivation of the square's edges, so every via drawer inherits it.
        """
        self.box(spec, *_via_square(cx, cy))

    def label(self, name: str, x: float, y: float, spec=METAL1_LABEL) -> None:
        self.cell.shapes(self._layer(spec)).insert(
            self._kdb.DText(name, self._kdb.DTrans(self._kdb.DVector(x, y))).to_itype(
                self.layout.dbu
            )
        )

    def labels_in(self, cell, spec=METAL1_LABEL) -> dict[str, list[tuple[float, float]]]:
        """Every label string drawn (recursively) in ``cell``, and where.

        ``temp_por_top`` reads its own instances' pin labels back out of the
        stream it just built, instead of re-deriving each sub-cell's internal
        geometry: a pin label is by construction a point inside a Metal1 shape
        on that net, which is exactly what the assembly needs to land a via on.
        Coordinates are in ``cell``'s own frame; the caller adds the placement
        offset.
        """
        found: dict[str, list[tuple[float, float]]] = {}
        for item in cell.begin_shapes_rec(self._layer(spec)).each():
            text = item.shape().dtext.transformed(item.dtrans())
            found.setdefault(text.string, []).append((text.x, text.y))
        return {name: sorted(points) for name, points in found.items()}

    def instance(self, name: str, body, dx: float, dy: float):
        """Draw ``body`` into a child cell and place one instance at ``dx, dy``.

        The cell hierarchy is real in the stream and flat everywhere it is
        checked: both ``klt drc`` and ``klt extract`` read each layer through
        ``begin_shapes_rec`` on the top cell, i.e. flattened (see
        ``klayout_tools.drc``/``extract``). So an instanced sub-cell's geometry
        -- including its Metal1 labels -- lands in the parent's own flat
        connectivity graph, which is what lets a parent wire abut a sub-cell's
        strap and come out as one net.

        Returns the child cell, so a parent that has just placed a sub-circuit
        can read its pin labels back out (:meth:`labels_in`) rather than
        re-deriving the sub-circuit's internal geometry a second time.
        """
        child = self.layout.create_cell(name)
        parent, self.cell = self.cell, child
        try:
            body(self)
        finally:
            self.cell = parent
        self.cell.insert(
            self._kdb.DCellInstArray(
                child.cell_index(), self._kdb.DTrans(self._kdb.DVector(dx, dy))
            )
        )
        return child

    def write(self, path: Path) -> None:
        options = self._kdb.SaveLayoutOptions()
        options.gds2_write_timestamps = False
        self.layout.write(str(path), options)


def por_comparator_bias_okb_inv(b: CellBuilder) -> None:
    """``por_comparator``'s local ``BIAS_OKB`` inverter (``MENP`` / ``MENN``).

    Two devices, verbatim from ``design/por_comparator.sch``:

        MENP  pfet 2/0.5 um   MENN  nfet 1/0.5 um

    -- the "local inverter producing ``BIAS_OKB``" row of
    ``design/por_comparator.md``'s device table. Both gates are the one drawn
    poly strip (``BIAS_OK``), both drains land on the one Metal1 strap
    (``BIAS_OKB``), sources go to the ``VDD`` / ``VSS`` straps.

    Floorplan (um), source column | gate | drain column::

        y=7.2  +-------------- Nwell ----------------+
        y=6.7  | +--- n+ well tie strap ---+          |  -> VDD
        y=5.6  |                                          |
        y=5.0  |  +----- PMOS Comp -----+                 |  W = 2.0 um
        y=3.0  |  +---------------------+                 |
        y=2.4  +------------------------------------------+
        y=2.0        [gate contact]              -> BIAS_OK
        y=1.0     +----- NMOS Comp -----+           W = 1.0 um
        y=0.0     +---------------------+
        y=-0.7    +-- p+ substrate tap strap --+        -> VSS
        y=-1.7    +-----------------------------+
               x=-0.2 0  0.5  1.0        1.8  2.0
                      |<L>|  L = 0.5 um

    The tap strap and the well tie (#532) put a body-bias contact within a
    couple of um of both devices: the DRM's ``DF.13_LV``/``DF.14_LV`` (20 um
    -- ``comp.tap_distance.*`` in klt 0.8.0+) counted this cell's one NMOS
    and one PMOS as their own only violations inside ``por_comparator``,
    through this very instance. Each tap is contacted and strapped on Metal1
    to the supply its row already carries -- VSS down at the strap, VDD up
    the clear left margin -- and ``_assert_tap_coverage`` checks both ties at
    build time.
    """
    # Active. NMOS on field, PMOS in the well.
    b.box(COMP, 0.0, 0.0, 1.8, 1.0)
    b.box(COMP, 0.0, 3.0, 1.8, 5.0)
    b.box(NWELL, -0.6, 2.4, 2.4, 7.2)
    # Source/drain implants, typed by which side of the well each diffusion
    # sits on: n+ on the field NMOS, p+ on the well PMOS (#516). The blankets
    # stay inside the Nwell edge the COMP already keeps (1.0 um -- the well
    # tie the Nwell tie straps of the drawn cells keep), and 1.75 um clear of
    # the other diffusion, so neither implant's spacing rule sees the other.
    b.blanket(NPLUS, [(0.0, 0.0, 1.8, 1.0)], IMPLANT_OVERHANG_UM)
    b.blanket(PPLUS, [(0.0, 3.0, 1.8, 5.0)], IMPLANT_OVERHANG_UM)

    # One shared gate strip through both channels: L = 0.5 um.
    b.box(POLY2, 0.5, -0.3, 1.0, 5.3)

    b.contact(0.25, 0.5)  # NMOS source
    b.contact(1.40, 0.5)  # NMOS drain
    b.contact(0.25, 4.0)  # PMOS source
    b.contact(1.40, 4.0)  # PMOS drain
    b.contact(0.75, 2.0)  # shared gate

    b.box(METAL1, -0.60, 0.25, 0.45, 0.75)  # VSS strap
    b.box(METAL1, -0.60, 3.75, 0.45, 4.25)  # VDD strap
    b.box(METAL1, -0.60, 1.80, 0.95, 2.20)  # BIAS_OK  (gate)
    b.box(METAL1, 1.20, 0.20, 1.60, 4.30)  # BIAS_OKB (drains)

    # --- substrate tap and Nwell tie (#532) --------------------------------
    # Both follow their row's edge: a p+ strap 0.7 um below the NMOS comp,
    # an n+ strap 0.7 um above the PMOS comp, inside the Nwell this cell now
    # extends to y = 7.2 to enclose. The tie strap is a 1.2 um stub -- one
    # centred contact -- and its Metal1 cover stops at x = 0.85 so the
    # parent's BIAS_OKB riser, which lands at x = 1.2..1.6 in this frame
    # when the cell is instanced, passes 0.35 um clear of it. Each bridge to
    # its supply spans the VSS/VDD strap's own full x band (-0.60..0.45):
    # stopping it short of that band leaves a sliver where it meets the
    # strap cover's inset edge -- a metal1.width.1 neck, which is exactly
    # how the first cut at this drew it.
    _tap_strap(b, -0.2, 2.0, 0.0, above=False, implant=PPLUS)
    b.box(METAL1, -0.60, -0.75, 0.45, 0.25)  # VSS strap down onto the tap
    _tap_strap(b, -0.2, 1.0, 5.0, above=True, implant=NPLUS, metal_x1=0.85)
    b.box(METAL1, -0.60, 4.25, 0.45, 5.70)  # VDD strap up onto the tie

    b.label("VSS", 0.0, 0.5)
    b.label("VDD", 0.0, 4.0)
    b.label("BIAS_OK", 0.0, 2.0)
    b.label("BIAS_OKB", 1.4, 2.0)


# --------------------------------------------------------------------------- #
# bias_core (#68)
# --------------------------------------------------------------------------- #

#: ``bias_core``'s PMOS devices, left to right across the drawn row.
BIAS_CORE_PMOS = (
    # core mirror bank -- the three matched legs plus the 1/4-scale leg
    "XMP1",
    "XMP2",
    "XMP3",
    "XMPBN",
    # secondary bias rail PB and its consumers
    "XMBP",
    "XMPIB",
    "XMPT",
    # error amplifier input pair (matched pair -- adjacent, same orientation)
    "XMI1",
    "XMI2",
    "XMS2P",
    # startup kick replica
    "XKA",
    # settle comparator: tail, then the matched input pair
    "XMPOK",
    "XMOKA",
    "XMOKB",
    # BIAS_OK output stage
    "XMOK2P",
    "XMO1P",
)

#: ``bias_core``'s NMOS devices, left to right across the drawn row.
BIAS_CORE_NMOS = (
    "XMBN",
    "XMBN2",
    # amplifier load mirror (matched pair -- adjacent, same orientation)
    "XML1",
    "XML2",
    "XMS2N",
    # startup kick: the five-deep diode stack, then its pull-down path
    "XKS0",
    "XKS1",
    "XKS2",
    "XKS3",
    "XKS4",
    "XKAN",
    "XKPD",
    "XKICK",
    # settle comparator load mirror (matched pair) and the dead-loop clamp
    "XMOL1",
    "XMOL2",
    "XMOKC",
    "XMOK2",
    "XMO1N",
)

#: One Poly2 routing track per signal net, bottom to top in the channel above
#: the device row. ``VDD``/``VSS`` are not here -- they are Metal1 rails.
BIAS_CORE_TRACKS = (
    "PG",
    "PB",
    "NBG",
    "NA",
    "NB",
    "NBTOP",
    "NT",
    "N1",
    "N2",
    "VREF",
    "IBIAS",
    "NKM",
    "NKG",
    "KS1",
    "KS2",
    "KS3",
    "KS4",
    "TOK",
    "NOKO",
    "NOKL",
    "NOKX",
    "BIAS_OK",
)

#: Metal1 pin labels. A label only becomes an extracted pin if it sits inside a
#: Metal1 shape on that net, so each is dropped on a wire that carries it.
BIAS_CORE_PIN_ON_DRAIN = {"IBIAS": "XMPIB", "VREF": "XMP3", "BIAS_OK": "XMO1P"}

SD_EXT_UM = 0.8  # source/drain extension either side of the gate
CONT_INSET_UM = 0.35  # contact column inset from the COMP edge
RISER_W_UM = 0.4  # Metal1 vertical riser width
TRACK_W_UM = 0.4  # Poly2 horizontal track width
TRACK_PITCH_UM = 0.8
TILE_GAP_UM = 1.0  # spacing between adjacent device tiles
REGION_GAP_UM = 4.0  # spacing between the PMOS and NMOS regions
GUARD_RING_W_UM = 1.5
GUARD_RING_CLEAR_UM = 3.0
TAP_PITCH_UM = 1.0  # contact pitch along guard ring / tap straps
#: A tap strap's COMP height, and its standoff from the device COMP edge it
#: follows (#532). The row edges these straps track are ragged (device widths
#: differ run by run), so each equal-depth run gets its strap at its own
#: edge -- inside the row a horizontal strap would short fingers together,
#: and at one end of the whole row it would be too far from the short runs
#: to satisfy the 20 um tap-distance rules. The standoff keeps the strap's
#: grown implant clear of the gate poly's 0.3 um overhang past the comp edge:
#: the blanket's near edge sits TAP_STANDOFF_UM - IMPLANT_OVERHANG_UM
#: = 0.45 um beyond the comp, 0.15 um past the poly tip.
TAP_STRAP_H_UM = 1.0
TAP_STANDOFF_UM = 0.7
#: How far below the row's COMP edge the PMOS row's Nwell tie strap sits
#: (:func:`_draw_pmos_row_nwell_tie`, the same in every cell with a PMOS
#: row). A tile ``w`` um deep therefore has its far source/drain corners
#: ``w + PMOS_ROW_TIE_STANDOFF_UM`` from its well's only tap, which is the
#: measure :func:`_tile_needs_tie_post` holds against
#: :data:`TAP_DISTANCE_LIMIT_UM` -- a 40 um finger (``bias_core``'s
#: ``XMPIB``) reads 41.2 um, and gets a tie post of its own (#733).
PMOS_ROW_TIE_STANDOFF_UM = 1.2

# --- bias_core's passive/bipolar block (#90) ------------------------------- #
#
# The 16 non-MOS devices used to be a blank 130 x 130 um rectangle on annotation
# layer 200/0, because the deck recognised nfet/pfet only. They are drawn now.
# The block sits to the right of the MOS row, inside the same guard ring, and
# reaches the row the same way everything else in this cell does: **horizontal
# Poly2 tracks, vertical Metal1 risers**. Its own eight tracks sit in a band
# below it (one per net a drawn passive touches); a Metal1 jog in the gap
# between the row and the block carries each of the five nets that exist on both
# sides from its row track down to its block track.

#: x gap between the MOS row's right edge and the passive block, in um. Wide
#: enough for the five Metal1 jog columns below plus clearance either side.
PASSIVE_GAP_UM = 13.0
#: First jog column's x, relative to the MOS row's right edge, and their pitch.
#: Ordered so a jog column's x rises with its row track's y, which is what keeps
#: a jog from ever reaching the y of a row track that extends past it.
PASSIVE_JOG_X0_UM = 3.0
PASSIVE_JOG_PITCH_UM = 2.0
#: Lowest of the block's own Poly2 distribution tracks (they use the row's own
#: :data:`TRACK_PITCH_UM`).
PASSIVE_TRACK_Y0_UM = -3.0
#: The baseline every drawn passive sits on -- clear of the track band below it.
PASSIVE_BASE_Y_UM = 13.0
#: One Poly2 track per net a drawn passive touches, bottom to top. The first
#: four also exist on the MOS row (:data:`BIAS_CORE_TRACKS`) and are jogged
#: across, in the row's own track order; ``EC``/``ER``/``NZ`` exist only here.
#: ``NBTOP`` is not among them: the only passive it reaches, ``XRT``, is drawn
#: up beside the MOS row (:data:`BIAS_CORE_RELOCATED_RESISTOR`).
BIAS_CORE_PASSIVE_TRACKS = ("NA", "NB", "N2", "VREF", "EC", "ER", "NZ")
BIAS_CORE_PASSIVE_CROSSING = ("NA", "NB", "N2", "VREF")
#: The 3x3 common-centroid array the emitter-ratio pair is drawn as: the 1x
#: device (``XQ1``) at the centre, the eight 8x devices on the perimeter, so
#: the 8x leg's centroid *is* the 1x leg's. ``XQR`` -- the VREF branch's own
#: separate 1x device, not part of that ratio -- takes a fourth column beside
#: the middle row. Slots are ``(column, row)``.
BIAS_CORE_PNP_SLOTS = {
    "XQ1": (1, 1),
    "XQ8A": (0, 0),
    "XQ8B": (1, 0),
    "XQ8C": (2, 0),
    "XQ8D": (0, 1),
    "XQ8E": (2, 1),
    "XQ8F": (0, 2),
    "XQ8G": (1, 2),
    "XQ8H": (2, 2),
    "XQR": (3, 1),
}
#: Empty frame kept around the PNP array's emitter bounding box, in um. Each
#: unit reaches :data:`PNP_COLLECTOR_OUTER_UM` past the bounding box; the
#: frame holds the rest of the room the array had as one shared well (#856),
#: so redrawing the devices moves nothing else in the cell -- not the MiM
#: caps above the array, not the resistor banks beside it, not the cell's own
#: extent.
PNP_FRAME_MARGIN_UM = 8.0
#: The array's tie to ``VSS``: one Metal1 riser, ``PNP_TIE_W_UM`` wide and
#: centred this far left of the first column's emitter edge, from the VSS
#: rail up to a bar above the top row; a stub from every column's top unit
#: reaches that bar. Left of the first column's escape riser with
#: ``metal1.space.1`` to spare, on the x the array's old tap ring used.
PNP_TIE_RISER_OFFSET_UM = 4.5
#: The bar's bottom, this far above the top row's base ring; the escape
#: risers end below it.
PNP_TIE_BAR_CLEAR_UM = 0.5
PNP_TIE_BAR_W_UM = 1.0
#: Metal1 escape-riser width in um.
PNP_ESCAPE_W_UM = 0.4
#: The resistor banks drawn in the passive block's bank row, widest first,
#: and the gap between two of them, in um.
BIAS_CORE_RESISTOR_ORDER = ("XR2", "XRZ", "XR1")
RES_BANK_GAP_UM = 5.0
#: The one resistor not in that row: ``XRT``, the settle detector's tap. It
#: used to close the bank row, ~300 um of 0.4 um Poly2 track from the two MOS
#: terminals it feeds, and the extracted netlist priced that track where the
#: current path puts it -- in series with a 27 kohm resistor whose whole job
#: is to be 5 % of ``R1`` (#777). It is now drawn directly above ``XMOKB``
#: (:func:`bias_core`), a micron or two of track from the gate that reads it.
BIAS_CORE_RELOCATED_RESISTOR = "XRT"
#: The net `XRT`'s first terminal lands on -- the settle detector's tap, which
#: is `NBTOP`: `XMP2`'s drain, `XMOKB`'s gate and the resistor's top. The
#: resistor's other terminal is `NB`, a row track too, so both of its heads
#: come straight down to the row's own channel.
BIAS_CORE_SETTLE_TAP_NET = "NBTOP"
#: The MOS device `XRT` is placed above: the one whose gate reads the tap.
SETTLE_TAP_BESIDE = "XMOKB"
#: How far ``XRT``'s head pads clear the top of the VDD rail it sits above.
SETTLE_TAP_RAIL_CLEAR_UM = 1.0


def _resistor_bank_extent(card: dict) -> tuple[float, float, list[float]]:
    """``(width, height, legs)`` the bank :func:`_draw_resistor_bank` draws for
    ``card`` -- the same fold :func:`lvs_reference.resistor_segments` declares
    the device from, so the drawn string and the declared one cannot disagree."""
    width = lvsref.to_um(card["params"]["r_width"])
    segments = lvsref.resistor_segments(
        lvsref.to_um(card["params"]["r_length"]), lvsref.resistor_fold("bias_core")
    )
    bank_w = (len(segments) - 1) * (width + RES_SPACE_UM) + width
    return bank_w, segments[0] + width, segments


def _draw_resistor_bank(
    b: CellBuilder, x0: float, y0: float, card: dict, *, hres: bool
) -> tuple[tuple[float, float], float, float]:
    """One folded poly resistor from ``card``, its lower-left leg corner at
    ``x0, y0``: the body and its two head pads. Returns ``(heads, width,
    height)``: the heads' centre x in the golden card's own ``(a, b)`` node
    order, then the bank's extent exactly as :func:`_resistor_bank_extent`
    gives it, so a caller that places the next thing beside this bank does
    not have to fold the card a second time to learn how big it was."""
    bank_w, bank_h, segments = _resistor_bank_extent(card)
    width = lvsref.to_um(card["params"]["r_width"])
    heads = _poly_resistor(b, x0, y0, width, segments[0], len(segments), hres=hres)
    for x in heads:
        b.box(
            METAL1,
            x - PNP_ESCAPE_W_UM,
            y0 - RES_HEAD_UM + 0.4,
            x + PNP_ESCAPE_W_UM,
            y0 - RES_HEAD_UM / 2.0 + 0.4,
        )
    return heads, bank_w, bank_h


def _golden_devices(source: str, subckt: str) -> dict[str, dict]:
    """Parse ``design/netlist/<source>``'s ``<subckt>`` for its MOS devices."""
    text = (REPO_ROOT / "design" / "netlist" / source).read_text()
    return lvsref.parse_devices(lvsref.subckt_body(text, subckt))


def _golden_caps(source: str, subckt: str) -> dict[str, dict]:
    """Parse ``design/netlist/<source>``'s ``<subckt>`` for its MiM caps."""
    text = (REPO_ROOT / "design" / "netlist" / source).read_text()
    return lvsref.parse_capacitors(lvsref.subckt_body(text, subckt))


def _golden_resistors(source: str, subckt: str) -> dict[str, dict]:
    """Parse ``design/netlist/<source>``'s ``<subckt>`` for its poly resistors."""
    text = (REPO_ROOT / "design" / "netlist" / source).read_text()
    return {name: card for name, card in
            lvsref.parse_passives(lvsref.subckt_body(text, subckt)).items()
            if card["kind"] == "resistor"}


def _golden_bipolars(source: str, subckt: str) -> dict[str, dict]:
    """Parse ``design/netlist/<source>``'s ``<subckt>`` for its vertical PNPs."""
    text = (REPO_ROOT / "design" / "netlist" / source).read_text()
    return {name: card for name, card in
            lvsref.parse_passives(lvsref.subckt_body(text, subckt)).items()
            if card["kind"] == "bipolar"}


#: gf180mcu DRM "10.4.2 MIM Capacitor", Option B, rule ``MIMTM.3``: minimum MiM
#: bottom-plate (Metal4) overlap of the top plate (FuseTop) is 0.6 um. Drawn
#: with margin -- the recognised capacitance is set by the *top* plate's area
#: (the plates' geometric overlap), so an oversized bottom plate costs nothing.
#: ``klt``'s ``mim.enclosing.fusetop.1`` checks this one.
MIM_ENCLOSURE_UM = 0.7
#: DRM rule ``MIMTM.1``: minimum MiM bottom-plate spacing to any bottom-plate
#: metal, 1.2 um. Drawn with the same margin; ``klt``'s ``mim.space.1`` checks
#: it (as a general Metal4-to-Metal4 space, which over-flags rather than under-).
MIM_SPACE_UM = 1.4


def _mim_cap(b: CellBuilder, x0: float, y0: float, w: float, h: float) -> None:
    """One drawn MiM capacitor with its lower-left top-plate corner at x0, y0.

    Three coincident rectangles on ``FuseTop`` + ``CAP_MK`` + ``MIM_L_MK`` --
    the deck's ``top_plate`` and both of its ``top_plate_requires`` markers, all
    three needed before any of the geometry is a capacitor rather than
    unrecognised metal -- over a ``Metal4`` bottom plate enclosing it by
    :data:`MIM_ENCLOSURE_UM` on every side. The extracted capacitance is the two
    plates' overlap area times the deck's 2.0 fF/um^2, i.e. ``w * h`` exactly,
    which is what ``lvs_reference.build_cap_cards`` puts in the reference.
    """
    b.box(FUSETOP, x0, y0, x0 + w, y0 + h)
    b.box(CAP_MK, x0, y0, x0 + w, y0 + h)
    b.box(MIM_L_MK, x0, y0, x0 + w, y0 + h)
    edge = MIM_ENCLOSURE_UM
    b.box(METAL4, x0 - edge, y0 - edge, x0 + w + edge, y0 + h + edge)


def _mim_block(
    caps: dict[str, dict], arrays: dict[str, tuple[int, int]], x0: float, y0: float
) -> tuple[list[tuple[str, float, float, float, float]], float, float]:
    """Place every drawn MiM plate of ``arrays``, left to right from x0, y0.

    ``arrays`` maps a golden MiM card's name to the (columns, rows) array its
    ``m=`` multiplier is drawn as -- one schematic device stays one contiguous
    array, because that is what it is. Plate sizes come out of the golden
    netlist's own ``c_width`` / ``c_length``; nothing is retyped here, so a
    schematic edit that resizes a cap moves this geometry with it and both
    ``--check`` gates fail together if the committed stream is not rebuilt.

    ``x0``/``y0`` are the lower-left corner of the first *bottom* plate.
    Returns ``(rects, x1, y1)`` where ``rects`` are the top plates as
    ``(name, x, y, w, h)`` and ``x1``/``y1`` bound the whole block's Metal4.
    """
    rects: list[tuple[str, float, float, float, float]] = []
    edge, gap = MIM_ENCLOSURE_UM, MIM_SPACE_UM
    cursor = x0
    top = y0
    for name, (columns, rows) in arrays.items():
        cap = caps[name]
        units = lvsref.cap_units(cap)
        if columns * rows != units:
            raise ValueError(
                f"{name}: {columns}x{rows} drawn plates for m={units} in the "
                "golden netlist"
            )
        width = lvsref.to_um(cap["params"]["c_width"])
        height = lvsref.to_um(cap["params"]["c_length"])
        pitch_x = width + 2 * edge + gap
        pitch_y = height + 2 * edge + gap
        for row in range(rows):
            for column in range(columns):
                rects.append(
                    (
                        name,
                        cursor + edge + column * pitch_x,
                        y0 + edge + row * pitch_y,
                        width,
                        height,
                    )
                )
        cursor += columns * pitch_x
        top = max(top, y0 + rows * pitch_y)
    return rects, cursor - gap, top - gap


# --------------------------------------------------------------------------- #
# MiM plate routing (#264): every drawn unit's two plates, connected to the
# schematic nodes their golden card names -- shared by bias_core and
# por_output_chain, the only two cells that draw a MiM cap.
#
# Topology (see :data:`VIA4`'s docstring for why the top plate needs a second
# Metal4 island rather than just landing beside the bottom plate)::
#
#     bottom plate:  Metal4 (the plate itself) -> Via3 -> Metal3 -> Via2 ->
#                     Metal2 -> Via1 -> the target net's own Metal1
#     top plate:      FuseTop -> Via4 -> Metal5 -> Via4 -> a second Metal4
#                     island -> Via3 -> Metal3 -> Via2 -> Metal2 -> Via1 ->
#                     the target net's own Metal1
#
# Every route below ends the same way once it reaches Metal3: one vertical
# leg down to the anchor's own y, then one horizontal leg on Metal2 over to
# the anchor's own x (:func:`_cap_descend`) -- so a caller only ever has to
# say where a plate is and where its net already has a Metal1 point, never
# how to get from one to the other.
# --------------------------------------------------------------------------- #

#: Width of a MiM plate's escape wire on Metal2/Metal3/Metal5, in um. Neither
#: cell routes anything else on these layers, so the only rules in play are
#: each layer's own ``width``/``space`` (0.28 um, per #264's rule survey of
#: the pinned deck) -- drawn with a wide margin over that, and over the
#: `VIA_SIDE_UM` via it always carries centred, so a future deck's
#: ``metalN.enclosing.viaN`` (0.01 um, not live yet) is cleared too without
#: needing to know that check exists.
CAP_ROUTE_W_UM = 0.5
#: Side of the free-standing Metal4 "escape island" a MiM top plate's route
#: lands its second Via4 on (see :data:`VIA4`'s docstring), square. Every
#: caller below keeps it :data:`MIM_SPACE_UM` clear of every bottom plate --
#: `mim.space.1`, live in the pinned deck today -- by choosing where the
#: island sits, not by the island's own size.
CAP_ROUTE_PAD_UM = 0.9
#: How far apart, in um, two different via layers land when they would
#: otherwise coincide exactly: a plate's own Via3 (bottom-plate landing) and
#: Via4 (top-plate escape) when they share one plate's centre, and the escape
#: island's Via3 (down to Metal3) and Via4 (up to Metal5) sharing the
#: island's. Small enough that the offset via stays inside even the smallest
#: drawn plate (XCOK's 6x6 um card, :data:`CAP_ROUTE_PAD_UM`'s island) with
#: room to spare.
CAP_ROUTE_VIA_OFFSET_UM = 0.5
#: How far above a cell's VDD rail the escape lane for every top-plate route
#: in it sits (bias_core and por_output_chain both draw their MiM block only
#: a few um above VDD, per each cell's own docstring diagram) -- clear of the
#: rail (no rule ties Metal4 to Metal1) and, by construction, clear of the
#: MiM block's own bottom plates by more than :data:`MIM_SPACE_UM`.
CAP_ESCAPE_CLEAR_UM = 1.0
#: How far above a Poly2 track's own contact a MiM route's new Metal1 anchor
#: point sits -- a short stub, exactly like a device's own riser, just not
#: owned by any device (see :func:`_cap_track_anchor`).
CAP_ANCHOR_STUB_UM = 0.6
#: ``metal1.space.1``, um: what an anchor has to keep from every other net's
#: riser on the track it lands on (:func:`_assert_track_anchor_clear`).
METAL1_SPACE_UM = 0.23


def _cap_wire(
    b: CellBuilder, spec, x0: float, y0: float, x1: float, y1: float,
    width: float = CAP_ROUTE_W_UM,
) -> None:
    """A Manhattan wire on ``spec`` from ``(x0, y0)`` to ``(x1, y1)`` -- one
    straight box if the two points already share an x or y (a single point,
    if they share both), an "L" (vertical leg then horizontal) otherwise.
    ``width`` is the wire's **full** width, not a half of it, so a
    half-width constant must be doubled before it is handed here.
    This is the file's one fixed-width-wire primitive: the MiM plate routes
    below and ``temp_core``'s field routing alike are short chains of these,
    one per metal level, so a via at either end always lands inside the wire
    that carries it rather than needing its own separate pad.
    """
    half = width / 2.0
    if x0 == x1 and y0 == y1:
        b.box(spec, x0 - half, y0 - half, x0 + half, y0 + half)
    elif x0 == x1:
        b.box(spec, x0 - half, min(y0, y1), x0 + half, max(y0, y1))
    elif y0 == y1:
        b.box(spec, min(x0, x1), y0 - half, max(x0, x1), y0 + half)
    else:
        b.box(spec, x0 - half, min(y0, y1), x0 + half, max(y0, y1))
        b.box(spec, min(x0, x1), y1 - half, max(x0, x1), y1 + half)


def _cap_pad(b: CellBuilder, spec, x: float, y: float, size: float = CAP_ROUTE_W_UM) -> None:
    """A ``size``-square pad on ``spec`` centred at ``(x, y)``.

    Used where a via's enclosure on one of its two layers is already handled
    by a bigger, independently-sized shape (the escape island's own
    :data:`CAP_ROUTE_PAD_UM` square) -- so only the *other* layer needs a
    small pad of its own, sized just for the via, rather than
    :func:`_cap_via`'s matched pair (which would needlessly redraw, and
    potentially oversize, the bigger shape already there).
    """
    half = size / 2.0
    b.box(spec, x - half, y - half, x + half, y + half)


def _cap_via(
    b: CellBuilder, spec, below, above, x: float, y: float,
    pad: float = CAP_ROUTE_W_UM,
) -> None:
    """One via at ``(x, y)``, plus a ``pad``-square on each of the two metal
    layers it connects. ``pad`` is a *full* size, not a half -- a caller
    holding a half-size constant must pass it doubled.

    A wire built by :func:`_cap_wire` stops exactly at the via it lands on,
    so relying on the wire's own edge for enclosure leaves the via uncovered
    on every side the wire does *not* approach from -- a via at the far end
    of a dead-end wire, which every via below is, has no wire on its far
    side at all. Drawing an explicit pad first (harmless where it lands on
    an already-large shape, like a plate) makes every via's enclosure
    independent of which direction its own wire happens to run.
    """
    half = pad / 2.0
    b.box(below, x - half, y - half, x + half, y + half)
    b.box(above, x - half, y - half, x + half, y + half)
    b.via(spec, x, y)


def _cap_track_anchor(
    b: CellBuilder, track_y: dict[str, float], net: str, x: float, y: float,
) -> tuple[float, float]:
    """A minimal new Metal1 point on ``net``'s already-drawn Poly2 track, for
    a MiM plate route's Via1 to land on -- one more terminal on that track,
    exactly like a device's own riser (:func:`_draw_tiles`), just not owned
    by any device. Returns the ``(x, y)`` :func:`_cap_bottom_route` /
    :func:`_cap_top_route` / their strapped counterparts take as an anchor.

    A rail net (``VDD``/``VSS``) needs none of this: both rails are drawn
    wide enough, and far enough across each cell, that a route's Via1 lands
    inside the rail's own existing Metal1 directly -- pass that point as the
    anchor without calling this function at all.
    """
    b.contact(x, track_y[net])
    half = CAP_ROUTE_W_UM / 2.0
    b.box(METAL1, x - half, track_y[net] - 0.3, x + half, y + half)
    return (x, y)


def _cap_descend(
    b: CellBuilder, from_xy: tuple[float, float], anchor_xy: tuple[float, float],
) -> None:
    """Via2 -> Metal2 -> Via1 from a point already on Metal3 down to
    ``anchor_xy`` -- the shared last leg every MiM plate route below ends
    with, single-unit or strapped alike.
    """
    fx, fy = from_xy
    ax, ay = anchor_xy
    _cap_via(b, VIA2, METAL2, METAL3, fx, fy)
    _cap_wire(b, METAL2, fx, fy, ax, ay)
    _cap_via(b, VIA1, METAL1, METAL2, ax, ay)


def _cap_island_descend(
    b: CellBuilder, island_xy: tuple[float, float], anchor_xy: tuple[float, float],
) -> None:
    """The escape island a top plate's route lands on, and the shared descent
    from it to ``anchor_xy`` -- the leg both top-plate routes below end with,
    single-unit or strapped alike. Draws a fresh ``CAP_ROUTE_PAD_UM`` square
    Metal4 island at ``island_xy``, its Via4 up to the Metal5 the caller has
    already drawn onto it and its Via3 down to Metal3 (each via on its own
    landing pad, :data:`CAP_ROUTE_VIA_OFFSET_UM` apart so the two never
    coincide), then one vertical Metal3 leg to the anchor's own y and
    :func:`_cap_descend`. The Metal5 that reaches the island is what tells
    the two routes apart, so each caller draws that itself, first.
    """
    ix, iy = island_xy
    half_off = CAP_ROUTE_VIA_OFFSET_UM / 2.0
    via4_xy = (ix, iy + half_off)
    via3_xy = (ix, iy - half_off)
    pad = CAP_ROUTE_PAD_UM / 2.0
    b.box(METAL4, ix - pad, iy - pad, ix + pad, iy + pad)
    _cap_pad(b, METAL5, *via4_xy)
    b.via(VIA4, *via4_xy)
    _cap_pad(b, METAL3, *via3_xy)
    b.via(VIA3, *via3_xy)
    _ax, ay = anchor_xy
    _cap_wire(b, METAL3, ix, iy - half_off, ix, ay)
    _cap_descend(b, (ix, ay), anchor_xy)


def _cap_bottom_route(
    b: CellBuilder, plate_xy: tuple[float, float], anchor_xy: tuple[float, float],
) -> None:
    """Route one drawn MiM bottom plate (``Metal4``, already drawn by
    :func:`_mim_cap`) up to ``anchor_xy`` through Via3 -> Metal3 -> Via2 ->
    Metal2 -> Via1 (:func:`_cap_descend`). No new Metal4 is drawn beyond a
    landing pad: ``plate_xy`` lands directly on the bottom plate itself, so
    this is an *ordinary* via the deck's generic per-layer connectivity wires
    up on its own -- unlike the top plate's, below, which needs the deck's
    special-cased handling (:data:`VIA4`'s docstring).
    """
    px, py = plate_xy
    ax, ay = anchor_xy
    _cap_via(b, VIA3, METAL3, METAL4, px, py)
    _cap_wire(b, METAL3, px, py, px, ay)
    _cap_descend(b, (px, ay), anchor_xy)


def _cap_top_route(
    b: CellBuilder,
    plate_xy: tuple[float, float],
    anchor_xy: tuple[float, float],
    island_xy: tuple[float, float],
) -> None:
    """Route one drawn MiM top plate (``FuseTop``) up to ``anchor_xy`` the
    same way :func:`_cap_bottom_route` finishes, but starting with the extra
    hop only a top plate needs: Via4 (landing directly on the plate) ->
    Metal5 -> a second Via4, onto the Metal4 "escape island" at ``island_xy``
    (the caller's job to keep :data:`MIM_SPACE_UM` clear of every bottom
    plate), which :func:`_cap_island_descend` draws and then takes down:
    Via3 -> Metal3 -> Via2 -> Metal2 -> Via1 exactly as the bottom plate does.
    """
    px, py = plate_xy
    ix, iy = island_xy
    half_off = CAP_ROUTE_VIA_OFFSET_UM / 2.0
    via4_xy = (ix, iy + half_off)
    _cap_via(b, VIA4, FUSETOP, METAL5, px, py)
    _cap_wire(b, METAL5, px, py, *via4_xy)
    _cap_island_descend(b, island_xy, anchor_xy)


def _cap_strap_bottom_route(
    b: CellBuilder,
    plate_xys: list[tuple[float, float]],
    anchor_xy: tuple[float, float],
) -> None:
    """Like :func:`_cap_bottom_route`, but for several drawn plates of one
    ``m>1`` MiM card that share a node (``XCTIM``'s four): one Via3 per
    plate, tied by a Metal3 "comb" -- one vertical leg per distinct plate x --
    whose legs are joined by a Via2/Metal2 tie at the lowest shared y, not a
    Metal3 one, before the descent to ``anchor_xy`` continues on Metal3 from
    the leftmost leg.

    A same-layer Metal3 tie would run the width of the whole comb (here,
    ``XCTIM``'s two plate columns are ~31 um apart) with no guard against
    whatever a top-level assembly's own Metal3 happens to occupy in between:
    ``temp_por_top`` runs its domain-seam VSS tie down a full-height Metal3
    column at a fixed x inside this cell's own footprint, and
    ``_TopRoutes.check`` (``temp_por_top``'s own short/short-circuit guard)
    cannot see a sub-cell's geometry to catch the crossing -- it surfaced only
    as an LVS mismatch at ``temp_por_top`` (#264), not as a DRC or ``check()``
    failure at either level. Metal2 has no full-height top-level occupant
    anywhere near this cell's y-range (only small pin-escape pads, at ys well
    outside a MiM block's own span), so a tie on Metal2 is not just a fix for
    the one collision found -- it removes the whole class of "this cell's
    y-range is compatible with a top-level Metal3 riser at any x" risk that a
    Metal3 tie carries.
    """
    xs = sorted({px for px, _py in plate_xys})
    ys = [py for _px, py in plate_xys]
    y_lo, y_hi = min(ys), max(ys)
    _ax, ay = anchor_xy
    trunk_x = xs[0]
    for px, py in plate_xys:
        _cap_via(b, VIA3, METAL3, METAL4, px, py)
    for x in xs:
        _cap_wire(b, METAL3, x, y_lo, x, y_hi)
    if len(xs) > 1:
        for x in xs:
            _cap_via(b, VIA2, METAL2, METAL3, x, y_lo)
        _cap_wire(b, METAL2, xs[0], y_lo, xs[-1], y_lo)
    _cap_wire(b, METAL3, trunk_x, y_lo, trunk_x, ay)
    _cap_descend(b, (trunk_x, ay), anchor_xy)


def _cap_strap_top_route(
    b: CellBuilder,
    plate_xys: list[tuple[float, float]],
    anchor_xy: tuple[float, float],
    island_xy: tuple[float, float],
) -> None:
    """Like :func:`_cap_top_route`, but for several drawn plates -- possibly
    spanning more than one ``m>1`` card, as ``por_output_chain``'s ``XCTIM``
    (4 units) and ``XCDG`` (1) both do here, since both cards' top plates
    share the ``VSS`` node -- that share their top-plate node: one Via4 per
    plate, landing inside one Metal5 sheet sized to bound every plate's own
    Via4 and the escape island's. Neither cell this is used from routes
    anything else on Metal5, so one filled rectangle is exactly as much strap
    as a comb would be, with none of a comb's own bookkeeping.
    """
    half = CAP_ROUTE_W_UM / 2.0
    half_off = CAP_ROUTE_VIA_OFFSET_UM / 2.0
    ix, iy = island_xy
    via4_xy = (ix, iy + half_off)
    points = list(plate_xys) + [via4_xy]
    xs = [x for x, _y in points]
    ys = [y for _x, y in points]
    b.box(METAL5, min(xs) - half, min(ys) - half, max(xs) + half, max(ys) + half)
    for px, py in plate_xys:
        _cap_via(b, VIA4, FUSETOP, METAL5, px, py)
    _cap_island_descend(b, island_xy, anchor_xy)


#: Poly space between two adjacent legs of a drawn serpentine resistor, in um
#: (DRM ``PL.3a`` asks 0.24; drawn at 1.0 so the fold is readable and the bend
#: that joins two legs is the same width as a leg).
RES_SPACE_UM = 1.0
#: How far each end of a fold's poly runs past the marked body before its
#: terminal contact, in um. The head is *unmarked* poly -- that is what makes it
#: the device's terminal rather than more resistor -- and it carries exactly one
#: contact, because two or more would trip klayout-tools#288's resistor-body
#: heuristic on the head itself (see ``layout/README.md``).
RES_HEAD_UM = 4.0
#: How far the SAB (salicide block) marker hangs past the marked poly leg,
#: per side, in um (#517). gf180mcu DRM ``SB.10`` asks for 0.22 um of Poly2
#: beyond related SAB; drawing SAB coincident with the leg left every leg
#: side at 0.000 um and fired ``poly2.enclosing.sab.1`` on each. Making SAB
#: the *wider* layer takes the rule out of play instead of satisfying it --
#: where SAB encloses Poly2 there is no "Poly2 beyond SAB" edge for the
#: deck's enclosing check to measure, which is exactly why ``_r_segment()``'s
#: wider-than-poly SAB reports zero. The recognised body is the intersection
#: ``Poly2 & RES_MK & Pplus & SAB``, so an SAB overhang in ``x`` is
#: extraction-neutral: the intersection stays bounded by the unmoved
#: ``RES_MK``/``Pplus`` at the leg rectangle, and the extracted ``L``/``W``
#: -- hence every resistance -- is bit-identical.
#:
#: The overhang's ceiling is ``SB.2`` (deck rule ``sab.space.1``, 0.42 um
#: minimum SAB-to-SAB space): two neighbouring SABs face each other across
#: ``RES_SPACE_UM`` (``_poly_resistor``) and ``DIVIDER_LEG_SPACE_UM``
#: (``_resistor_string``), each overhanging toward the other, so
#: ``space - 2 * SAB_OVERHANG_UM >= 0.42`` caps the overhang at 0.29 um.
#: Both constructions draw high-sheet ``ppolyf_u_3k`` resistors. The native
#: deck measures HRES.9 on every Poly2 edge inside SAB. A 0.28 um overhang
#: meets that rule and leaves 0.44 um of SAB spacing across each 1.0 um gap.
#: The plain resistor bank uses :data:`_R_SAB_OVERLAP_UM` for PRES.6.
SAB_OVERHANG_UM = 0.28
# #851 assembly cited by the top-level PEX report.
_PEX_SAB_OVERHANG_UM = 0.25
#: How far Pplus runs into the SAB at a high-sheet resistor's head, in um:
#: gf180mcu DRM ``HRES.10`` fixes the Pplus overlap of SAB at exactly 0.1
#: um -- minimum *and* maximum. A ``ppolyf_u_3k`` body is the Poly2 between
#: two p+ heads, so Pplus covers the heads and the first 0.1 um of SAB past
#: each head, and nothing else: the resistor's length is the Pplus-to-Pplus
#: space (DRM 10.3), which is why ``RES_MK`` has to end on the same line.
HRES_PPLUS_SAB_OVERLAP_UM = 0.1
#: How far the ``Resistor`` (62/0) high-rho implant mark extends past every
#: edge of a drawn high-sheet resistor's Poly2, in um: DRM ``HRES.4`` asks
#: for 0.4 um of RESISTOR beyond the *whole* Poly2 island, heads and straps
#: included ("``Resistor`` layer must be drawn covering the Poly2").
HRES_RESISTOR_OVERLAP_UM = 0.4
#: Minimum SAB-to-SAB space, in um -- gf180mcu DRM ``SB.2`` (deck rule
#: ``sab.space.1``). Not a drawing dimension: this is the budget the
#: overhang above and ``_r_segment()``'s :data:`_R_SAB_OVERLAP_UM` spend,
#: asserted against all three neighbouring gaps in the three constructions
#: that draw a widened SAB, so a future change to any of the numbers fails
#: at generator time instead of as a DRC violation.
SAB_SPACE_MIN_UM = 0.42


def _poly_resistor(
    b: CellBuilder, x0: float, y0: float, width: float, leg: float, legs: int,
    *,
    hres: bool = True,
) -> tuple[float, float]:
    """One folded poly resistor, its lower-left marked-body corner at ``x0, y0``.

    ``legs`` marked vertical bodies of ``width`` x ``leg`` on a
    ``width + RES_SPACE_UM`` pitch, joined alternately top and bottom by
    *unmarked* poly straps, with an unmarked head running
    :data:`RES_HEAD_UM` below the free end of the first and last leg.
    ``legs`` is always even (:func:`lvs_reference.resistor_segments`), which is
    exactly what puts both heads at the bottom edge so each terminal risers
    straight down to its routing track with nothing to cross.

    Each leg is drawn as the DRM's high-sheet-rho poly resistor
    (gf180mcu DRM 10.3, ``ppolyf_u_3k``), so that the PDK's own ``HRES.*``
    rules pass on it (#849) -- the curated deck runs none of them:

    * ``RES_MK`` is the body rectangle ``width`` x ``leg`` exactly, as
      before, so the recognised body -- and every extracted value -- is
      unchanged. KLayout derives ``L``/``W`` from ``Poly2 & RES_MK & SAB &
      Resistor``.
    * ``SAB`` hangs :data:`SAB_OVERHANG_UM` past the body in ``x``
      (#517) and covers ``HRES_PPLUS_SAB_OVERLAP_UM`` more of the Poly2 at
      each end than the body does.
    * ``PPLUS`` covers the straps and the heads -- which makes them p+ --
      and runs :data:`HRES_PPLUS_SAB_OVERLAP_UM` into the leg at every body
      end, no further: that 0.1 um is the ``HRES.10`` overlap of SAB, and
      the body ends where the Pplus does. The Poly2 therefore runs the same
      0.1 um past the body at each end, taken from the strap or head beside
      it, so the cell's footprint does not move.
    * ``RESISTOR_ID`` covers the whole Poly2 island, grown by
      :data:`HRES_RESISTOR_OVERLAP_UM` (``HRES.4``). It is one rectangle, so
      it has no notch narrow enough for ``HRES.1``'s 0.4 um RESISTOR space.

    It is the Poly2/``RES_MK`` rectangles that must never overshoot into a
    strap -- that would silently lengthen the extracted resistor; an SAB
    ``x``-overhang cannot, because the straps and heads are above/below the
    legs, not beside them.

    Returns the two heads' centre x, in ``(first, last)`` order -- i.e. the
    golden netlist's own ``(a, b)`` node order.

    The origin is snapped to the manufacturing grid first (#515) -- the leg
    pitch and leg length are grid multiples (the latter via
    ``lvs_reference.resistor_segments`` for the current netlist), so the
    snapped origin is what puts every drawn vertex on-grid.
    """
    overhang = SAB_OVERHANG_UM if hres else _PEX_SAB_OVERHANG_UM
    # SB.2 budget (#517): neighbouring legs' SABs face each other across
    # RES_SPACE_UM, each overhanging toward the other. Keep the deck's
    # sab.space.1 minimum between them -- fail here, at generator time,
    # rather than as a DRC violation three constants from now.
    assert RES_SPACE_UM - 2 * overhang >= SAB_SPACE_MIN_UM
    # HRES.9 asks for at least 0.28 um of SAB beyond the Poly2 in width.
    assert not hres or overhang >= 0.28
    x0 = _snap(x0)
    y0 = _snap(y0)
    pitch = width + RES_SPACE_UM
    leg_x = [x0 + index * pitch for index in range(legs)]
    ov = HRES_PPLUS_SAB_OVERLAP_UM if hres else 0.0

    for x in leg_x:
        # The body (RES_MK) is the leg rectangle y0 .. y0 + leg; the Poly2
        # and SAB run ov past it at both ends, into the strap or head there.
        b.box(POLY2, x, y0 - ov, x + width, y0 + leg + ov)
        if not hres:
            b.box(PPLUS, x, y0, x + width, y0 + leg)
            b.box(RESISTOR_ID, x, y0, x + width, y0 + leg)
        b.box(RES_MK, x, y0, x + width, y0 + leg)
        # SAB extends past the Poly2 and RES_MK in x, so each leg
        # side presents SB.10 with SAB as the wider layer instead of a
        # coincident Poly2 edge at 0.000 um extension (the source of all 48
        # bias_core poly2.enclosing.sab.1 violations before #517).
        sab_x0, sab_x1 = x - overhang, x + width + overhang
        assert sab_x0 < x and x + width < sab_x1
        b.box(SAB, sab_x0, y0 - ov, sab_x1, y0 + leg + ov)

    for index in range(legs - 1):
        x = leg_x[index]
        if index % 2 == 0:
            strap_y0, strap_y1 = y0 + leg + ov, y0 + leg + width
            pplus_y0, pplus_y1 = y0 + leg, strap_y1
        else:
            strap_y0, strap_y1 = y0 - width, y0 - ov
            pplus_y0, pplus_y1 = strap_y0, y0
        b.box(POLY2, x, strap_y0, x + pitch + width, strap_y1)
        # The strap is p+ as well. One rectangle from the strap's far edge to
        # the body ends of both legs it joins: it covers the HRES.10 0.1 um
        # under each leg's SAB, and its edge in the gap between the legs sits
        # 0.1 um off the line the two bodies end on. A Pplus edge *on* that
        # line ends at the neighbouring body's SAB corner, which the deck's
        # PP.7 and SB.15b (Pplus to unsalicided Poly2) read as zero space.
        if hres:
            b.box(PPLUS, x, pplus_y0, x + pitch + width, pplus_y1)

    heads = (leg_x[0], leg_x[-1])
    for x in heads:
        b.box(POLY2, x, y0 - RES_HEAD_UM, x + width, y0 - ov)
        # The head is the other p+ region: Pplus from the head's end to the
        # body's end, so it encloses the contact (HRES.7, 0.2 um) and
        # overlaps SAB by exactly the HRES.10 0.1 um.
        if hres:
            b.box(PPLUS, x, y0 - RES_HEAD_UM, x + width, y0)
        b.contact(x + width / 2.0, y0 - RES_HEAD_UM / 2.0)
    if hres:
        b.box(
            RESISTOR_ID,
            leg_x[0] - HRES_RESISTOR_OVERLAP_UM,
            y0 - RES_HEAD_UM - HRES_RESISTOR_OVERLAP_UM,
            leg_x[-1] + width + HRES_RESISTOR_OVERLAP_UM,
            y0 + leg + width + HRES_RESISTOR_OVERLAP_UM,
        )
    return (heads[0] + width / 2.0, heads[1] + width / 2.0)


#: How far apart two drawn PNP units' emitter windows sit, in um (DRM ``DF.3a``
#: asks 0.28 between emitters). With one well per device (:func:`_pnp_shell`)
#: the pitch only has to keep neighbouring devices apart: two marks never
#: merge (every drawn unit keeps its own base region, hence its own
#: ``AB``/``PB``), two collector rings stay clear of each other, and an
#: emitter escape riser fits between them (:func:`_bias_core_passives`).
PNP_GAP_UM = 5.0
PNP_CONT_INSET_UM = 0.5  # contact array inset from the emitter window's edge
PNP_CONT_PITCH_UM = 2.0
PNP_PLATE_INSET_UM = 0.3  # Metal1 emitter plate inset from the same edge

#: The vertical PNP as the PDK draws it, in um from the emitter window's
#: centre: the dimensions of ``pnp_10p00x10p00``'s own cell
#: (``libs.tech/klayout/tech/pymacros/cells/bjt/pnp_10p00x10p00.gds``), which
#: the ``pnp_10p00x10p00`` model every drawn PNP in this block uses is named
#: after. Each active PNP uses the reference well, rings and mark (#856):
#: a 10 x 10 um p+ emitter, an n+ base ring around it inside the device's own
#: Nwell, a p+ collector ring on the substrate outside that well, and one
#: ``DRC_BJT`` box over all of it.
#:
#: The PDK's DRC deck asks two things of a marked device
#: that an emitter-only mark cannot give. ``BJT.2`` wants every ``DRC_BJT``
#: polygon to cover p+ diffusion *outside every Nwell* -- the collector ring
#: -- and ``DF.3c`` wants 0.32 um between the diffusions under a mark. A
#: shared array well cannot carry a collector ring between its devices without
#: splitting, and a mark reaching past the array to a ring outside it runs
#: over other diffusions (``temp_core``'s dummy emitters would extract as
#: sixteen extra devices). One well per device makes both rules local.
#:
#: Every number below is the PDK cell's own, and several sit exactly on a DRM
#: limit the way the cell itself does: the 0.16 um implant extension beyond
#: its COMP (``NP.5di``/``PP.5b``), the 0.16 um from an implant to the
#: opposite-type COMP (``NP.3a``/``PP.3a``) and the 0.32 um between the three
#: diffusions (``DF.3c``). DR-035 lists the layers compared with the
#: reference GDS and the contact and routing differences.
PNP_BASE_RING_INNER_UM = 5.32  # n+ base ring, inner edge from the emitter centre
PNP_RING_WIDTH_UM = 0.42  # base and collector ring COMP width
PNP_IMPLANT_EXTENSION_UM = 0.16  # DRM NP.5b/PP.5b, either side of a ring's COMP
PNP_WELL_HALF_UM = 5.9  # the device's own Nwell, to the base implant's outer edge
PNP_COLLECTOR_INNER_UM = 6.06  # p+ collector ring, inner edge from the centre
PNP_COLLECTOR_OUTER_UM = 6.64  # its implant's outer edge: the mark's edge too
#: Width of the Metal1 that ties every device's base and collector rings to
#: VSS and to each other (straps between units, stubs, the array's own riser).
PNP_TIE_W_UM = 1.0


def _pnp_unit(b: CellBuilder, x0: float, y0: float, width: float, length: float) -> None:
    """One drawn vertical PNP's emitter window at ``x0, y0``.

    The base is the device's own Nwell and the collector the substrate, both
    drawn by :func:`_pnp_shell` around this window's centre, and this is the
    emitter itself: a ``Comp`` window of the size the PDK subcircuit's own
    name declares, its p+ implant at the PDK cell's 0.16 um, and the contact
    array inside it. The Metal1 plate and its escape are the caller's.
    """
    b.box(COMP, x0, y0, x0 + width, y0 + length)
    # The emitter window is p+ inside the base well, same as
    # ``_temp_core_pnp_array()``'s emitters draw (#516) -- the two PNP paths
    # drew the implant on one and not the other before this. The PDK cell's
    # 0.16 um overhang is also what leaves the base ring's n+ implant exactly
    # NP.3a's 0.16 um clear of this p+ COMP.
    b.box(
        PPLUS,
        x0 - PNP_IMPLANT_EXTENSION_UM,
        y0 - PNP_IMPLANT_EXTENSION_UM,
        x0 + width + PNP_IMPLANT_EXTENSION_UM,
        y0 + length + PNP_IMPLANT_EXTENSION_UM,
    )
    for cx in _span(
        x0 + PNP_CONT_INSET_UM, x0 + width - PNP_CONT_INSET_UM, PNP_CONT_PITCH_UM
    ):
        for cy in _span(
            y0 + PNP_CONT_INSET_UM, y0 + length - PNP_CONT_INSET_UM, PNP_CONT_PITCH_UM
        ):
            b.contact(cx, cy)


def _pnp_ring(
    b: CellBuilder,
    spec: tuple[int, int],
    cx: float,
    cy: float,
    inner: float,
    width: float,
    open_side: str | None = None,
) -> None:
    """A square ring of ``width`` from ``inner`` outward, about ``cx, cy``.

    ``open_side`` leaves one band out, which is how a unit whose emitter
    escapes on Metal1 opens its moat toward that escape: the two bands
    either side still run the full width, so the moat stays one connected
    U. Only :func:`_pnp_tie` passes it; a diffusion ring is always closed.
    """
    outer = inner + width
    bands = {
        "S": (-outer, -outer, outer, -inner),
        "N": (-outer, inner, outer, outer),
        "W": (-outer, -inner, -inner, inner),
        "E": (inner, -inner, outer, inner),
    }
    for side in ("S", "N", "W", "E"):
        if side != open_side:
            x0, y0, x1, y1 = bands[side]
            b.box(spec, cx + x0, cy + y0, cx + x1, cy + y1)


def _pnp_shell(b: CellBuilder, cx: float, cy: float, marked: bool = True) -> None:
    """One drawn PNP's well, base ring, collector ring and device mark.

    Everything but the emitter, drawn about the emitter window's centre
    ``cx, cy`` at the PDK cell's dimensions (:data:`PNP_BASE_RING_INNER_UM`
    and the constants beside it), in the order the device is built up: the
    n+ base ring and its implant, the device's own Nwell out to that
    implant's edge, the p+ collector ring on the substrate from the Nwell
    edge outward, and -- on a device, not on a dummy -- the ``DRC_BJT`` box
    over all of it, whose edge is the collector implant's.

    Every unit in an array draws exactly this, whatever its routing: the
    rings are closed on all four sides and identical unit to unit, so the
    silicon the 8:1 emitter ratio has to match across is the same under
    every device. Where an emitter has to leave on Metal1 it is the Metal1
    moat that opens (:func:`_pnp_tie`), never a diffusion.

    A dummy (``marked=False``) is the same silicon without the mark: the
    deck recognises a bipolar only off ``DRC_BJT``, so an unmarked unit adds
    no device to the extracted netlist while giving its neighbours the
    surroundings every unit in the array sees.
    """
    _pnp_ring(b, COMP, cx, cy, PNP_BASE_RING_INNER_UM, PNP_RING_WIDTH_UM)
    _pnp_ring(
        b,
        NPLUS,
        cx,
        cy,
        PNP_BASE_RING_INNER_UM - PNP_IMPLANT_EXTENSION_UM,
        PNP_RING_WIDTH_UM + 2.0 * PNP_IMPLANT_EXTENSION_UM,
    )
    b.box(
        NWELL,
        cx - PNP_WELL_HALF_UM,
        cy - PNP_WELL_HALF_UM,
        cx + PNP_WELL_HALF_UM,
        cy + PNP_WELL_HALF_UM,
    )
    _pnp_ring(b, COMP, cx, cy, PNP_COLLECTOR_INNER_UM, PNP_RING_WIDTH_UM)
    _pnp_ring(
        b,
        PPLUS,
        cx,
        cy,
        PNP_WELL_HALF_UM,
        PNP_COLLECTOR_OUTER_UM - PNP_WELL_HALF_UM,
    )
    if marked:
        half = PNP_COLLECTOR_OUTER_UM
        b.box(DRC_BJT, cx - half, cy - half, cx + half, cy + half)


def _pnp_tie(
    b: CellBuilder, cx: float, cy: float, open_side: str | None = None
) -> None:
    """The Metal1 moat over a unit's two rings, and the contacts on them.

    Every drawn PNP in this block is diode-connected: the schematic puts its
    base and its collector on the same net, ``VSS``, which is also the
    substrate the collector ring sits in. So one moat of Metal1 covers both
    rings -- the base ring's inner edge to the collector ring's outer, over
    the Nwell edge between them -- tying the two as one ``VSS`` shape rather
    than keeping them apart as two terminals, and every ring band carries
    its own contacts at :data:`TAP_PITCH_UM` (the corner ones belong to the
    S/N bands; the W/E bands start a pitch in). The array's straps
    (:func:`_pnp_lattice`) land on the same moat.

    ``open_side`` leaves one band of the *moat* (and its contacts) out: that
    is where the unit's emitter plate leaves on Metal1, over the closed
    diffusion rings and with no contact into them. The diffusion itself is
    never opened -- see :func:`_pnp_shell`.
    """
    _pnp_ring(
        b,
        METAL1,
        cx,
        cy,
        PNP_BASE_RING_INNER_UM,
        PNP_COLLECTOR_INNER_UM + PNP_RING_WIDTH_UM - PNP_BASE_RING_INNER_UM,
        open_side,
    )
    for inner in (PNP_BASE_RING_INNER_UM, PNP_COLLECTOR_INNER_UM):
        mid = inner + PNP_RING_WIDTH_UM / 2.0
        for x in _span(-mid, mid, TAP_PITCH_UM):
            for sign, side in ((-1.0, "S"), (1.0, "N")):
                if side != open_side:
                    b.contact(cx + x, cy + sign * mid)
        for y in _span(-mid + TAP_PITCH_UM, mid - TAP_PITCH_UM, TAP_PITCH_UM):
            for sign, side in ((-1.0, "W"), (1.0, "E")):
                if side != open_side:
                    b.contact(cx + sign * mid, cy + y)


def _pnp_lattice(
    b: CellBuilder,
    xs: list[float],
    ys: list[float],
    occupied: set[tuple[int, int]],
    axes: tuple[str, ...] = ("x", "y"),
) -> None:
    """Metal1 straps joining every neighbouring unit's rings into one tie.

    ``xs`` and ``ys`` are the unit centres' coordinates on the array's two
    axes, ascending, and ``occupied`` the ``(column, row)`` slots that hold a
    unit. Between each neighbouring pair of columns a strap runs along every
    row centre (axis ``"x"``), and between each neighbouring pair of rows
    along every column centre (axis ``"y"``), each from one unit's base-ring
    inner edge to the other's -- so it crosses both units' base and collector
    bands and the gap between them, and the whole array's rings end up one
    ``VSS``-tied sheet. A caller whose gaps carry other Metal1 names the
    axis that would cross them.
    """
    half = PNP_TIE_W_UM / 2.0
    reach = PNP_BASE_RING_INNER_UM
    for i, (x0, x1) in enumerate(zip(xs, xs[1:])):
        if "x" in axes:
            for j, y in enumerate(ys):
                if {(i, j), (i + 1, j)} <= occupied:
                    b.box(METAL1, x0 + reach, y - half, x1 - reach, y + half)
    for j, (y0, y1) in enumerate(zip(ys, ys[1:])):
        if "y" in axes:
            for i, x in enumerate(xs):
                if {(i, j), (i, j + 1)} <= occupied:
                    b.box(METAL1, x - half, y0 + reach, x + half, y1 - reach)


def _contact_rows(width_um: float) -> list[float]:
    """Contact y-centres down a device's source/drain column.

    Kept at >= 0.5 um pitch (DRM ``CO.2a`` asks 0.25) and inset far enough that
    ``CO.4``'s 0.07 um COMP overlap holds at both ends of the diffusion.

    The pitch that fits ``count`` rows into ``high - low`` is an arbitrary
    division, so each centre is snapped to the manufacturing grid (#515) --
    the whole error is in the centre, every half-extent drawn from it is
    already a grid multiple. The snap moves a centre at most half a grid
    pitch (2.5 nm), far inside the insets the rule margins above leave.
    """
    low, high = CONT_INSET_UM, width_um - CONT_INSET_UM
    if high - low < 0.47:
        # Narrow-device fallback: one contact, centred on the column. A
        # width that is an odd multiple of 5 nm would centre it on a 2.5 nm
        # offset -- snap like every other row.
        return [_snap(width_um / 2.0)]
    count = int((high - low) / 0.5) + 1
    step = (high - low) / (count - 1)
    return [_snap(low + index * step) for index in range(count)]


def _poly2_landing_x1(contact_cx: float) -> float:
    """Right edge of a Poly2 track that must host a contact at ``contact_cx``.

    A routing track that simply *ends* on its landing contact's centre covers
    only the contact's west half, which is a ``poly2.enclosing.contact.1``
    (DRM ``CO.3``) violation on the east side -- and one the deck reports
    against Poly2, not against the contact, so it is easy to miss while reading
    the contact's own placement (#102). Deriving the overhang from ``CO.3``
    rather than hand-writing a coordinate keeps the enclosure correct if the
    track pitch or contact size ever moves.

    The overhang is at least half a track width, so a track that ends this way
    gets the same margin east that its own ``TRACK_W_UM`` width already gives
    the contact north and south.
    """
    return contact_cx + max(
        TRACK_W_UM / 2.0, CONTACT_SIDE_UM / 2.0 + POLY2_CONT_ENC_UM
    )


def _span(low: float, high: float, pitch: float) -> list[float]:
    """Evenly spaced centres covering ``[low, high]`` at about ``pitch``.

    The pitch that fits ``count`` centres into the span is an arbitrary
    division, so each centre is snapped to the manufacturing grid (#515);
    see :func:`_contact_rows` for why the error is confined to the centre.
    """
    if high <= low:
        return [_snap((low + high) / 2.0)]
    count = max(1, int((high - low) / pitch))
    step = (high - low) / count
    return [_snap(low + index * step) for index in range(count + 1)]


def _place_tiles(devices: dict[str, dict], groups) -> list[dict]:
    """Fix every device's x across a left-to-right sequence of regions.

    ``groups`` is a sequence of device-name sequences; each becomes one
    contiguous region of the drawn row, separated from the next by
    ``REGION_GAP_UM`` (wide enough for an Nwell edge to fall between an Nwell'd
    region and an adjacent non-Nwell one). ``l``/``w`` come out of the golden
    netlist -- no dimension is retyped here. A PMOS tile too deep for the
    row's tie strap (:func:`_tile_needs_tie_post`) gets one more gap before
    it: room for the tie post :func:`_draw_pmos_row_tie_posts` draws there.
    """
    tiles: list[dict] = []
    cursor = 0.0
    for index, group in enumerate(groups):
        first = True
        for name in group:
            device = devices[name]
            length = lvsref.to_um(device["params"]["l"])
            width = lvsref.to_um(device["params"]["w"])
            drain, gate, source, _body = device["nodes"]
            if first:
                if index:
                    cursor += REGION_GAP_UM
                first = False
            elif _tile_needs_tie_post(device["model"], width):
                cursor += TAP_STANDOFF_UM + TAP_STRAP_H_UM
            # Netlist lengths are exact in DBU, not in general on the 5 nm
            # manufacturing grid -- snap the tile origin so every contact
            # column, gate strip and plate the tile derives from it starts
            # on-grid (#515). The cursor advances from the snapped origin so
            # no drift accumulates across the row; TILE_GAP_UM dwarfs the
            # at-most-2.5 nm shift.
            x0 = _snap(cursor)
            tiles.append(
                {
                    "name": name,
                    "group": index,
                    "x0": x0,
                    "l": length,
                    "w": width,
                    "d": drain,
                    "g": gate,
                    "s": source,
                    # The golden card's own model, carried so the implant type
                    # is decided from the netlist -- the one source of truth
                    # that already fixes every drawn dimension here (#516).
                    "model": device["model"],
                }
            )
            cursor = x0 + 2 * SD_EXT_UM + length + TILE_GAP_UM
    return tiles


def _tile_x1(tile: dict) -> float:
    """Right edge of a tile's drawn active."""
    return tile["x0"] + 2 * SD_EXT_UM + tile["l"]


def _terminal_x(tile: dict, terminal: str) -> float:
    """x of a tile's source / gate / drain riser column."""
    if terminal == "s":
        return tile["x0"] + CONT_INSET_UM
    if terminal == "d":
        return _tile_x1(tile) - CONT_INSET_UM
    if terminal == "g":
        return tile["x0"] + SD_EXT_UM + tile["l"] / 2.0
    raise ValueError(f"unknown terminal {terminal!r}")


def _track_terminals(tiles: list[dict], net: str) -> list[float]:
    """x of every riser column in ``tiles`` that lands on ``net``'s track, low to high."""
    xs = [
        _terminal_x(tile, terminal)
        for tile in tiles
        for terminal, node in (("s", tile["s"]), ("g", tile["g"]), ("d", tile["d"]))
        if node == net
    ]
    if not xs:
        raise ValueError(f"{net}: no terminal on any tile, so it has no track to reach")
    return sorted(xs)


def _assert_track_anchor_clear(
    tiles: list[dict], track_y: dict[str, float], net: str, x: float,
    half: float, spacing: float,
) -> None:
    """Raise unless a landing of half-width ``half`` at ``x`` on ``net``'s
    track touches no riser of any other net.

    A riser rises from its device to its own track's contact and stops there,
    so the ones that cross ``net``'s track are those of every net with a
    higher track plus ``VDD`` (its risers run on up to the rail); ``VSS``
    risers only go down. Checked at build time because the consequence of
    getting it wrong is invisible to DRC: an anchor overlapping another
    net's Metal1 merges into one legal shape and shows up only as an LVS
    mismatch with no indication of where.
    """
    for tile in tiles:
        for terminal, node in (("s", tile["s"]), ("g", tile["g"]), ("d", tile["d"])):
            if node in (net, "VSS"):
                continue
            if node != "VDD" and track_y[node] <= track_y[net]:
                continue
            dx = abs(_terminal_x(tile, terminal) - x)
            if dx < half + RISER_W_UM / 2.0 + spacing:
                raise ValueError(
                    f"{net} anchor at x={x:.3f} is {dx:.3f} um from {tile['name']}.{terminal} "
                    f"({node}), a riser that crosses that track; need "
                    f"{half + RISER_W_UM / 2.0 + spacing:.3f}"
                )


def _make_riser(b: CellBuilder, vdd_y1: float, vss_y0: float, track_y: dict):
    """Build a ``riser(x_centre, net, y_low, y_high)`` closure for one cell frame.

    One Metal1 riser from a device terminal to its rail or track, bound to
    the calling cell's own supply-rail y-coordinates and Poly2 track map.
    """

    def riser(x_centre: float, net: str, y_low: float, y_high: float) -> None:
        if net == "VDD":
            y_high = vdd_y1
        elif net == "VSS":
            y_low = vss_y0
        else:
            y_high = track_y[net] + 0.2
            b.contact(x_centre, track_y[net])
        b.box(
            METAL1,
            x_centre - RISER_W_UM / 2.0,
            y_low,
            x_centre + RISER_W_UM / 2.0,
            y_high,
        )

    return riser


def _draw_tiles(b: CellBuilder, tiles: list[dict], riser) -> None:
    """Draw one single-finger MOS per tile, and riser out its three terminals.

    ``riser(x, net, y_low, y_high)`` is the caller's frame-aware router: it
    knows where that cell's supply rails and Poly2 tracks are.

    Each device group gets one implant blanket, typed from the golden netlist
    model each tile carries -- never from the group index, which does not
    agree across this function's three callers (``bias_core`` and
    ``por_comparator`` put PMOS in group 0, ``por_output_chain`` NMOS) and
    which nothing else in the flow would catch (#516).
    """
    for group in sorted({tile["group"] for tile in tiles}):
        group_tiles = [tile for tile in tiles if tile["group"] == group]
        models = {tile["model"] for tile in group_tiles}
        if len(models) != 1:
            raise AssertionError(
                f"device group {group} mixes models ({sorted(models)}); "
                "one implant blanket cannot type both"
            )
        b.blanket(
            _implant_for_model(group_tiles[0]["model"]),
            [(tile["x0"], 0.0, _tile_x1(tile), tile["w"]) for tile in group_tiles],
            IMPLANT_OVERHANG_UM,
        )
    for tile in tiles:
        x0, length, width = tile["x0"], tile["l"], tile["w"]
        tile_w = 2 * SD_EXT_UM + length
        gate_x0 = x0 + SD_EXT_UM
        gate_cx = gate_x0 + length / 2.0
        x_source = x0 + CONT_INSET_UM
        x_drain = x0 + tile_w - CONT_INSET_UM

        b.box(COMP, x0, 0.0, x0 + tile_w, width)
        # The gate strip runs past the channel at both ends (DRM PL.4) and
        # carries its own landing pad above the diffusion, where nothing else
        # in these cells routes.
        b.box(POLY2, gate_x0, -0.3, gate_x0 + length, width + 1.1)
        b.contact(gate_cx, width + 0.75)
        rows = _contact_rows(width)
        for y in rows:
            b.contact(x_source, y)
            b.contact(x_drain, y)

        # The riser has to enclose every contact in its own column by DRM
        # CO.6, at both ends. The top has always been derived from the last
        # contact row (`rows[-1] + half a contact + the enclosure` *is*
        # `width - 0.2` for a wide device); the bottom used to be a flat
        # 0.15 um, which is below a wide device's first row but *above* a
        # narrow one's single row at `w / 2` -- see RISER_BASE_Y_UM.
        enc = CONTACT_SIDE_UM / 2.0 + METAL1_CONT_ENC_UM
        y_low = min(RISER_BASE_Y_UM, rows[0] - enc)
        y_high = max(0.6, rows[-1] + enc)
        riser(x_source, tile["s"], y_low, y_high)
        riser(x_drain, tile["d"], y_low, y_high)
        riser(gate_cx, tile["g"], width + 0.55, width + 0.95)


def _draw_guard_ring(
    b: CellBuilder,
    gx0: float,
    gy0: float,
    gx1: float,
    gy1: float,
    width: float = GUARD_RING_W_UM,
    box: Callable[..., None] | None = None,
) -> tuple[tuple[float, float, float, float], ...]:
    """A continuous COMP+Metal1 p-substrate guard ring, contacted at 1 um.

    Tied to VSS by the caller abutting the VSS rail to it; no floating segment.
    The deck has no tap/well-label layer, so LVS cannot confirm the tie, and
    nothing in the flow checks the ring's continuity either (filed generically
    as klayout-tools#303) -- what the flow *can* check, ``_assert_tap_coverage``
    (#532), now runs on every cell this module builds and proves each ring
    polygon is contacted and reaches a labelled supply net; the ring's own
    closure stays a per-cell claim (``_top_guard_ring`` asserts it for the
    top cell; ``layout/README.md``). Returns the four ring rectangles, so a
    caller with its own topology check (``_top_guard_ring``) need not rebuild
    them.

    ``box`` overrides how each COMP/Metal1 rectangle is drawn -- the top cell
    passes ``_TopRoutes.box`` so its shapes carry a net tag; the blanket and
    the contacts always go through ``b``.
    """
    ring = (
        (gx0, gy0, gx1, gy0 + width),
        (gx0, gy1 - width, gx1, gy1),
        (gx0, gy0, gx0 + width, gy1),
        (gx1 - width, gy0, gx1, gy1),
    )
    draw = b.box if box is None else box
    for rect in ring:
        draw(COMP, *rect)
        draw(METAL1, *rect)
    # The ring is a p-substrate tie, so its COMP carries p+ (#516). The union
    # of the grown segments is one annulus -- the interior stays implant-free.
    b.blanket(PPLUS, ring, IMPLANT_OVERHANG_UM)
    half = width / 2.0
    for x in _span(gx0 + half, gx1 - half, TAP_PITCH_UM):
        b.contact(x, gy0 + half)
        b.contact(x, gy1 - half)
    inner_low = gy0 + width + half
    inner_high = gy1 - width - half
    for y in _span(inner_low, inner_high, TAP_PITCH_UM):
        b.contact(gx0 + half, y)
        b.contact(gx1 - half, y)
    return ring


def _equal_depth_runs(
    spans: list[tuple[float, float, float]],
) -> list[tuple[float, float, float]]:
    """Merge x-adjacent same-width device spans into one run (#532).

    ``spans`` is a per-finger ``(x0, x1, width)`` list in table (x) order --
    exactly what ``_temp_core_body``'s placement loop collects. Two adjacent
    fingers merge when they abut at the slot pitch and share a width; every
    interruption (a different width, a differently-typed slot inside the row,
    a well split) starts a fresh run. Each run is one ragged-row step, and
    gets one tap strap at its own edge.
    """
    runs: list[list[float]] = []
    for x0, x1, width in spans:
        if (
            runs
            and abs(runs[-1][1] - (x0 - _SLOT_GAP)) < 1e-9
            and abs(runs[-1][2] - width) < 1e-9
        ):
            runs[-1][1] = x1
        else:
            runs.append([x0, x1, width])
    return [(x0, x1, width) for x0, x1, width in runs]


def _tap_strap(
    b: CellBuilder,
    x0: float,
    x1: float,
    edge_y: float,
    *,
    above: bool,
    implant,
    metal_x1: float | None = None,
) -> tuple[float, float, float, float]:
    """One contacted tap strap following a device-row edge (#532).

    A :data:`TAP_STRAP_H_UM`-tall COMP strip :data:`TAP_STANDOFF_UM` beyond
    ``edge_y`` (above or below it), carrying ``implant`` per #516's blanket
    convention, contacted at :data:`TAP_PITCH_UM` under a Metal1 cover.
    Callers pass one strap per equal-depth run (:func:`_equal_depth_runs`);
    below the NMOS row and above the PMOS row no Poly2 ever reaches, so the
    strap's contacts land poly-free and the strap itself extracts as tie
    geometry, never as a parasistic device (a poly crossunder crossing tap
    COMP would). A strap shorter than one pitch plus its two insets gets a
    single centred contact -- :func:`_span` would return two centres closer
    together than ``contact.space.1`` allows. ``metal_x1`` pulls the Metal1
    cover's right edge in from the strap, for the one strap whose parent
    routes a riser past it.

    Returns the strap's COMP rectangle, so the caller's riser can land inside
    its metal.
    """
    if above:
        y0 = edge_y + TAP_STANDOFF_UM
    else:
        y0 = edge_y - TAP_STANDOFF_UM - TAP_STRAP_H_UM
    y1 = y0 + TAP_STRAP_H_UM
    yc = (y0 + y1) / 2.0
    b.box(COMP, x0, y0, x1, y1)
    b.blanket(implant, [(x0, y0, x1, y1)], IMPLANT_OVERHANG_UM)
    mx1 = x1 + 0.05 if metal_x1 is None else metal_x1
    b.box(METAL1, x0 - 0.05, y0 - 0.05, mx1, y1 + 0.05)
    if x1 - x0 < TAP_PITCH_UM + 1.0:
        b.contact((x0 + x1) / 2.0, yc)
    else:
        for x in _span(x0 + 0.5, x1 - 0.5, TAP_PITCH_UM):
            b.contact(x, yc)
    return (x0, y0, x1, y1)


def _tap_depth_needs_post(depth: float, standoff: float = TAP_STANDOFF_UM) -> bool:
    """Whether a run ``depth`` um deep is too deep for one edge strap (#532).

    A strap sits ``standoff`` off one edge of its run, so the run's *far*
    edge is ``depth + standoff`` from the strap -- measured straight across,
    which is the nearest the strap can be to that edge. A run deeper than
    ``TAP_DISTANCE_LIMIT_UM - standoff`` therefore leaves its far corners
    out of reach however the strap is drawn. ``standoff`` defaults to a
    :func:`_tap_strap`'s own; the tile rows pass their tie strap's
    (:data:`PMOS_ROW_TIE_STANDOFF_UM`).
    """
    return depth + standoff > TAP_DISTANCE_LIMIT_UM


def _tile_needs_tie_post(model: str, width: float) -> bool:
    """Whether a single-finger tile is too deep for the PMOS row's tie strap (#733).

    A tile is one finger drawn ``width`` um deep, both source/drain columns
    running that depth, and the row's Nwell tie strap lies
    :data:`PMOS_ROW_TIE_STANDOFF_UM` off the row's lower edge -- so the
    row's deepest corner is ``width + standoff`` from the well's only tap.
    Past the limit no strap drawn along the row's edge can be nearer than
    the finger's own depth, and the tie has to run down the tile's side
    instead (:func:`_draw_pmos_row_tie_posts`); :func:`_place_tiles` opens
    the x room for that post. A field NMOS as deep would miss ``DF.14_LV``
    the same way: no netlist draws one, no post is drawn for it here, and
    :func:`_assert_tap_coverage` fails that build rather than pass it.
    """
    return _implant_for_model(model) == PPLUS and _tap_depth_needs_post(
        width, PMOS_ROW_TIE_STANDOFF_UM
    )


def _tap_side_post(
    b: CellBuilder,
    strap: tuple[float, float, float, float],
    far_y: float,
    *,
    above: bool,
    implant,
) -> float:
    """Extend a run's tap strap into an L that runs down the run's end (#532).

    ``strap`` is the rectangle :func:`_tap_strap` returned; ``far_y`` is the
    run's own far edge (the one the strap is not on). The L adds a
    :data:`TAP_STRAP_H_UM`-wide post :data:`TAP_STANDOFF_UM` beyond the strap's
    right end, running the whole depth of the run and bridged to the strap by
    a COMP/Metal1 tongue, contacted at :data:`TAP_PITCH_UM`. Every point of
    the run is then within the post's standoff plus its own width of a tap,
    not the run's depth. Returns the post's right edge so a caller that draws
    a well around the run can keep it enclosed.
    """
    sx0, sy0, sx1, sy1 = strap
    px0 = sx1 + TAP_STANDOFF_UM
    px1 = px0 + TAP_STRAP_H_UM
    lo, hi = (far_y, sy1) if above else (sy0, far_y)
    b.box(COMP, sx1, sy0, px1, sy1)  # tongue: strap -> post
    b.box(COMP, px0, lo, px1, hi)
    b.blanket(implant, [(sx1, sy0, px1, sy1), (px0, lo, px1, hi)], IMPLANT_OVERHANG_UM)
    b.box(METAL1, sx1, sy0 - 0.05, px1 + 0.05, sy1 + 0.05)
    b.box(METAL1, px0 - 0.05, lo - 0.05, px1 + 0.05, hi + 0.05)
    xc = (px0 + px1) / 2.0
    for y in _span(lo + 0.5, hi - 0.5, TAP_PITCH_UM):
        b.contact(xc, y)
    return px1


def _tap_riser(b: CellBuilder, channel: _Channel, net: str, x: float, y_from: float) -> None:
    """Carry a tap strap's Metal1 to ``net``'s own channel track (#532).

    ``temp_core``'s channel is the mirror of ``bias_core``'s: horizontal
    Metal1 tracks crossed by vertical Poly2, so a tap strap outside the row
    cannot reach a supply track on Metal1 without crossing one. It rises on
    Metal2 instead -- the layer the passive field already reaches the channel
    on -- through a Via1 pair: one off the strap's own metal, one onto the
    track. ``_Channel.anchor`` extends ``net``'s track to cover the landing
    if it did not reach this far, which only ever lengthens a track inside
    its own empty band.
    """
    x = _snap(x)
    y_to = channel.anchor(net, x)[1]
    _m1_to_m2(b, x, y_from)
    _m2_v(b, x, y_from, y_to)
    _m1_to_m2(b, x, y_to)


def _draw_vss_substrate_tap(
    b: CellBuilder, gx0: float, comp_x1: float, vss_y0: float, vss_y1: float
) -> None:
    """Draw the contacted p+ COMP strip under the cell's VSS rail."""
    comp_x0 = gx0 + 2.3
    b.box(COMP, comp_x0, vss_y0, comp_x1, vss_y1)
    # Extend Pplus to the guard ring's inner edge. Separate blankets across
    # the 0.8 um COMP gap would sit 0.3 um apart, below pplus.space.1 (0.40 um).
    b.blanket(
        PPLUS,
        [(gx0 + GUARD_RING_W_UM, vss_y0, comp_x1, vss_y1)],
        IMPLANT_OVERHANG_UM,
    )
    for x in _span(comp_x0 + 0.5, comp_x1 - 0.5, TAP_PITCH_UM):
        b.contact(x, (vss_y0 + vss_y1) / 2.0)


def _draw_pmos_row_nwell_tie(
    b: CellBuilder, p_x0: float, p_x1: float, max_pw: float, vdd_y1: float
) -> None:
    """The Nwell over one PMOS row, and its VDD tie strap.

    The same geometry in every cell with a PMOS row (``bias_core``,
    ``por_output_chain``, ``por_comparator``): the well spans the row's
    tiles, its top set by the widest PMOS (``max_pw``), and below it a tie
    strap of n+ COMP (#516) runs on Metal1, contacts the well at
    ``TAP_PITCH_UM``, and is carried up to the VDD rail at ``vdd_y1`` on
    the row's left edge. The caller owns the placement around it: the
    rail's height and the devices' own risers that vertical piece must
    stay clear of are facts of each cell. A tile too deep for this strap
    alone gets a second tie from :func:`_draw_pmos_row_tie_posts`.
    """
    tie_y1 = -PMOS_ROW_TIE_STANDOFF_UM
    tie_y0 = tie_y1 - TAP_STRAP_H_UM
    b.box(NWELL, p_x0 - 1.0, -2.6, p_x1 + 1.0, max_pw + 1.5)
    b.box(COMP, p_x0 - 0.5, tie_y0, p_x1 + 0.5, tie_y1)
    # A tie into the Nwell is n+ COMP (#516).
    b.blanket(NPLUS, [(p_x0 - 0.5, tie_y0, p_x1 + 0.5, tie_y1)], IMPLANT_OVERHANG_UM)
    b.box(METAL1, p_x0 - 0.6, tie_y0 - 0.05, p_x1 + 0.6, tie_y1 + 0.05)
    for x in _span(p_x0 - 0.1, p_x1 + 0.1, TAP_PITCH_UM):
        b.contact(x, (tie_y0 + tie_y1) / 2.0)
    b.box(METAL1, p_x0 - 0.6, tie_y1, p_x0 - 0.2, vdd_y1)


def _draw_pmos_row_tie_posts(b: CellBuilder, pmos: list[dict], vdd_y1: float) -> None:
    """A contacted n+ tie post down the left side of every PMOS tile too
    deep for the row's strap (#733).

    :func:`_draw_pmos_row_nwell_tie` ties the row's Nwell along its lower
    edge only, so a tile's far source/drain corners are its own depth plus
    the strap's standoff from the well's only tap: 41.2 um for ``bias_core``'s
    40 um ``XMPIB``, against the DRM's 20 um ``DF.13_LV``, and no strap drawn
    along the row's edge can be nearer than the finger's depth. Each tile
    :func:`_tile_needs_tie_post` names therefore gets a second tap of its own
    well: a ``TAP_STRAP_H_UM``-wide n+ strip in the gap :func:`_place_tiles`
    opened before it, ``TAP_STANDOFF_UM`` off its COMP, running the tile's
    full depth under contacts at ``TAP_PITCH_UM``. Every point of the tile
    is then within a few um of one tap or the other, not its depth.

    The post's Metal1 runs on up to the VDD rail at ``vdd_y1`` the way every
    VDD source riser in the row does -- crossing the Poly2 tracks with no
    contact -- and that riser *is* the tie, as the strap's own riser is
    its. ``pmos`` is the row's tiles in x order: a deep tile needs a tile
    of the same row on its left for the post to stand against, and the
    first tile of a row never has one, which raises here rather than
    drawing a post outside the row's Nwell.

    This is the tile-row counterpart of ``temp_core``'s
    :func:`_tap_side_post`, which runs a strap down a too-deep run's end.
    """
    for tile, left in zip(pmos, [None, *pmos[:-1]]):
        if not _tile_needs_tie_post(tile["model"], tile["w"]):
            continue
        if left is None or left["group"] != tile["group"]:
            raise AssertionError(
                f"{tile['name']}: {tile['w']:g} um deep, past what the PMOS "
                "row's tie strap can reach alone, with no tile of its row to "
                "its left for a tie post to stand against"
            )
        x1 = tile["x0"] - TAP_STANDOFF_UM
        x0 = x1 - TAP_STRAP_H_UM
        depth = tile["w"]
        b.box(COMP, x0, 0.0, x1, depth)
        b.blanket(NPLUS, [(x0, 0.0, x1, depth)], IMPLANT_OVERHANG_UM)
        b.box(METAL1, x0 - 0.05, -0.05, x1 + 0.05, vdd_y1)
        xc = (x0 + x1) / 2.0
        for y in _span(0.5, depth - 0.5, TAP_PITCH_UM):
            b.contact(xc, y)


def _bias_core_passives(
    b: CellBuilder, px0: float, track_y: dict[str, float], vss_y1: float,
    *,
    hres: bool,
) -> tuple[list[tuple[str, float, float, float, float]], float, float]:
    """Draw ``bias_core``'s 15 non-MOS devices that live in the passive block;
    return the drawn MiM plates and the block's ``(x1, y1)``.

    The sixteenth, ``XRT``, is the caller's (:data:`BIAS_CORE_RELOCATED_RESISTOR`).

    Three regions, left to right / bottom to top from ``px0``:

    * the **PNP array** -- ten PDK-drawn units, each its own well with its
      base and collector rings (:func:`_pnp_shell`, #856), laid out per
      :data:`BIAS_CORE_PNP_SLOTS`, every ring tied on Metal1 into one
      ``VSS`` sheet, and one Metal1 escape riser per net;
    * the **MiM caps**, above the array -- drawn here, routed by the caller
      (``bias_core``) once the whole frame's own geometry (row tracks, VDD
      rail, passive-block tracks) exists to route them onto (#264: routing a
      cap plate has to reach back across the cell, so it belongs where the
      rest of the frame is in scope, not in here);
    * the **resistor banks**, each a fold from :func:`_poly_resistor` whose leg
      count and length come from ``lvs_reference.resistor_segments`` -- the same
      function the reference netlist declares them from.

    Every terminal risers straight down on Metal1 to its own Poly2 track in
    ``track_y``. Nothing here draws a horizontal Metal1 run below the array's
    top row, so no two nets' Metal1 can meet there: a riser crossing a track
    it does not belong to has no contact, exactly as in the MOS row above.
    """
    resistors = _golden_resistors("bias_core.spice", "bias_core")
    bipolars = _golden_bipolars("bias_core.spice", "bias_core")

    # --- PNP array ----------------------------------------------------------
    # Each unit has the PDK well and closed ring geometry (#856).
    # Each unit's Metal1 moat opens toward the side its emitter plate
    # leaves on, the escape risers run up the gaps between columns (clear
    # of every unit's rings by the gap's spare width), and the rings are
    # tied together on Metal1: a strap between every two units that share a
    # column, a stub from each column's top unit up to a bar above the
    # array, and the bar's own riser down to the VSS rail. No strap crosses
    # a gap, where the escape risers are.
    emitter_w, emitter_l = lvsref.emitter_window_um(bipolars["XQ1"]["model"])
    for name, card in bipolars.items():
        if lvsref.emitter_window_um(card["model"]) != (emitter_w, emitter_l):
            raise ValueError(f"{name}: the array assumes one emitter size")
    pitch = emitter_w + PNP_GAP_UM
    columns = max(column for column, _row in BIAS_CORE_PNP_SLOTS.values()) + 1
    rows = max(row for _column, row in BIAS_CORE_PNP_SLOTS.values()) + 1
    ax = px0 + PNP_FRAME_MARGIN_UM
    ay = PASSIVE_BASE_Y_UM
    array_w = (columns - 1) * pitch + emitter_w
    array_h = (rows - 1) * pitch + emitter_l
    centres_x = [ax + column * pitch + emitter_w / 2.0 for column in range(columns)]
    centres_y = [ay + row * pitch + emitter_l / 2.0 for row in range(rows)]

    # The escape columns, and the side each unit's moat opens on: col 0 out
    # to the left, col 1's EC plates into the first gap and its NA plate into
    # the second, col 2 into the third gap, XQR out to the right.
    gap = PNP_GAP_UM / 2.0
    plate = PNP_PLATE_INSET_UM
    half = PNP_ESCAPE_W_UM / 2.0
    escape_x = {
        "EC": (
            ax - gap + half,  # col 0, out to the left
            ax + emitter_w + gap,  # col 1, the first gap's centre
            ax + 2 * pitch + emitter_w + gap,  # col 2, the third gap's centre
        ),
        "NA": (ax + pitch + emitter_w + gap,),  # XQ1, the second gap's centre
        "ER": (ax + 3 * pitch + emitter_w + gap,),  # XQR, out to the right
    }
    #: Which escape column each drawn emitter's Metal1 plate reaches out to,
    #: and the side its moat opens on to let it.
    plate_reach = {
        (0, 0): (escape_x["EC"][0], "W"), (0, 1): (escape_x["EC"][0], "W"),
        (0, 2): (escape_x["EC"][0], "W"),
        (1, 0): (escape_x["EC"][1], "W"), (1, 2): (escape_x["EC"][1], "W"),
        (2, 0): (escape_x["EC"][2], "E"), (2, 1): (escape_x["EC"][2], "E"),
        (2, 2): (escape_x["EC"][2], "E"),
        (1, 1): (escape_x["NA"][0], "E"),
        (3, 1): (escape_x["ER"][0], "E"),
    }
    for name, (column, row) in BIAS_CORE_PNP_SLOTS.items():
        cx, cy = centres_x[column], centres_y[row]
        _pnp_unit(b, cx - emitter_w / 2.0, cy - emitter_l / 2.0, emitter_w, emitter_l)
        _pnp_shell(b, cx, cy)
        _pnp_tie(b, cx, cy, plate_reach[(column, row)][1])
        del name
    for (column, row), (reach, _side) in plate_reach.items():
        x0 = ax + column * pitch + plate
        x1 = ax + column * pitch + emitter_w - plate
        b.box(
            METAL1,
            min(x0, reach - half),
            ay + row * pitch + plate,
            max(x1, reach + half),
            ay + row * pitch + emitter_l - plate,
        )
    for net, columns_x in escape_x.items():
        top = ay + (rows - 1) * pitch + emitter_l - plate
        if net == "NA" or net == "ER":
            top = ay + pitch + emitter_l - plate
        for x in columns_x:
            b.box(METAL1, x - half, track_y[net] - 0.2, x + half, top)
            b.contact(x, track_y[net])

    # The common tie. Every base ring and collector ring is VSS -- the
    # devices are diode-connected and the collector is the substrate -- so
    # the straps, the bar and the riser join all of them to the rail. As
    # everywhere else in this cell the deck cannot confirm the tie's
    # distance half per point (klayout-tools#303), so `_assert_tap_coverage`
    # checks it at build time instead; with a base ring 0.32 um from every
    # emitter it is now met by construction, where #733's interior stripes
    # once had to reach the inner emitters across a shared well.
    _pnp_lattice(
        b, centres_x, centres_y, set(BIAS_CORE_PNP_SLOTS.values()), axes=("y",)
    )
    tie_half = PNP_TIE_W_UM / 2.0
    bar_y0 = centres_y[-1] + PNP_BASE_RING_INNER_UM + PNP_RING_WIDTH_UM + PNP_TIE_BAR_CLEAR_UM
    bar_y1 = bar_y0 + PNP_TIE_BAR_W_UM
    riser_cx = ax - PNP_TIE_RISER_OFFSET_UM
    b.box(METAL1, riser_cx - tie_half, vss_y1, riser_cx + tie_half, bar_y1)
    b.box(METAL1, riser_cx - tie_half, bar_y0, centres_x[-1] + PNP_COLLECTOR_OUTER_UM, bar_y1)
    for column in range(columns):
        top_row = max(row for c, row in BIAS_CORE_PNP_SLOTS.values() if c == column)
        b.box(
            METAL1,
            centres_x[column] - tie_half,
            centres_y[top_row] + PNP_COLLECTOR_INNER_UM,
            centres_x[column] + tie_half,
            bar_y1,
        )

    array_x1 = ax + array_w + PNP_FRAME_MARGIN_UM
    array_y1 = ay + array_h + PNP_FRAME_MARGIN_UM

    # --- MiM caps, above the array -----------------------------------------
    caps = _golden_caps("bias_core.spice", "bias_core")
    mim_plates, mim_x1, mim_y1 = _mim_block(
        caps, {"XCC": (1, 1), "XCOK": (1, 1)}, px0, array_y1 + 6.0
    )
    for _name, x, y, width, height in mim_plates:
        _mim_cap(b, x, y, width, height)

    # --- resistor banks -----------------------------------------------------
    bank_x = max(array_x1, mim_x1) + RES_BANK_GAP_UM
    block_y1 = max(array_y1, mim_y1)
    for name in BIAS_CORE_RESISTOR_ORDER:
        card = resistors[name]
        heads, bank_w, bank_h = _draw_resistor_bank(
            b, bank_x, PASSIVE_BASE_Y_UM, card, hres=hres
        )
        for x, net in zip(heads, card["nodes"][:2]):
            b.box(
                METAL1,
                x - PNP_ESCAPE_W_UM / 2.0,
                track_y[net] - 0.2,
                x + PNP_ESCAPE_W_UM / 2.0,
                PASSIVE_BASE_Y_UM - RES_HEAD_UM / 2.0 + 0.4,
            )
            b.contact(x, track_y[net])
        bank_x += bank_w + RES_BANK_GAP_UM
        block_y1 = max(block_y1, PASSIVE_BASE_Y_UM + bank_h)

    # `XRT`'s slot at the end of the row stays empty. Nothing needs the space,
    # and closing it up would narrow the cell, which moves the block-level
    # floorplan's leases and the recorded footprint for a change that is
    # about where one resistor sits, not about how much room the cell takes.
    vacant_w, _h, _s = _resistor_bank_extent(resistors[BIAS_CORE_RELOCATED_RESISTOR])
    block_x1 = bank_x - RES_BANK_GAP_UM + vacant_w + RES_BANK_GAP_UM

    return mim_plates, block_x1, block_y1


def bias_core(b: CellBuilder, *, hres: bool = True) -> None:
    """``bias_core`` (``design/bias_core.sch``), drawn -- all 50 devices.

    **What is drawn.** 34 MOS in the device row, and -- as of #90 -- the 16
    non-MOS devices that used to be a blank rectangle on annotation layer 200/0
    beside it: 10 vertical PNPs (``XQ1``, ``XQ8A..H``, ``XQR``), 4 poly
    resistors (``XR1``, ``XR2``, ``XRT``, ``XRZ``) and 2 MiM caps (``XCC``,
    ``XCOK``). They were left out while ``klt``'s curated ``gf180mcu`` deck
    recognised ``nfet``/``pfet`` only, because a drawn-but-unrecognised poly
    resistor body extracts as ordinary *interconnect* and silently shorts its
    own two terminal nets (``NB``-``EC``, ``VREF``-``ER``, ``NBTOP``-``NB``,
    ``NZ``-``N2``). ``klt 0.1.0`` declares ``bjt``, ``ppolyf_u``/``ppolyf_u_1k``
    and ``cap_mim_2f0_m4m5_noshield`` as well, so the geometry that makes each
    of them a *device* rather than interconnect is drawn here and every one of
    those four nets is now a distinct extracted net. See
    :func:`_bias_core_passives`.

    **What the caps are connected to.** As of #264, both: ``XCC``'s plates
    land on ``PG``/``NZ`` and ``XCOK``'s on ``VDD``/``NOKX`` (both cards'
    golden nodes, ``design/netlist/bias_core.spice``), each through the
    ``Metal2``-``Metal5`` escape route ``_cap_bottom_route``/
    ``_cap_top_route`` draw once this function's own frame (row tracks, VDD
    rail, passive-block tracks) exists to route onto -- see the "MiM plate
    routing" section near the end of this function's body, and
    :data:`VIA4`'s docstring for why a top plate's route needs a second
    ``Metal4`` island.

    **Structure** (all dimensions from ``design/netlist/bias_core.spice``)::

        +--- guard ring: COMP + Metal1, VSS-tied, continuous, contacts 1um ---+
        |                          [ XRT ]     [ resistor folds ]            |
        |  VDD rail (Metal1)                                                    |
        |  ..... routing channel: one Poly2 track per signal net ..... |      |
        |  [ PMOS row, one Nwell ]   [ NMOS row ]     [ PNP array  ]   |      |
        |  Nwell tie strap (COMP in Nwell -> VDD)     ... passive tracks ...  |
        |  VSS rail (Metal1) over a p-substrate tap strap (COMP), full width  |
        +---------------------------------------------------------------------+

    Routing is Metal1-only throughout, in both regions and for the same reason:
    the scheme that makes this cell routable on one metal is **horizontal Poly2
    tracks, vertical Metal1 risers**. A riser crosses every track it does not
    belong to with no contact, so the only connections are the ones drawn. The
    passive block has its own seven-track band below it (one per net a drawn
    passive there touches); the four nets that exist in both regions are
    carried across by one Metal1 jog each, in the gap between the two. The MiM
    plate routes above the rail are the one exception, as everywhere in this
    block.

    **`XRT` is drawn above the MOS row, not in the bank.** It is the settle
    detector's tap -- ``RT``, 5 % of ``R1``, whose drop ``I * RT`` is the
    detector's whole input offset, about 3.6 mV at 125 C -- and it used to
    close the bank row, ~300 um of 0.4 um Poly2 from the two MOS terminals it
    feeds. The extracted netlist puts that track where the current path has
    it, in series with the tap: ~4 kohm on a 27 kohm tap, a sixth of it, so
    the detector trips at a sixth more current droop than it was drawn to --
    enough for ``BIAS_OK`` to read valid straight through a brownout at ff /
    125 C (#777; the attribution is
    ``sim/por-brownout-slew/control/rung_shift_attribution_results.md``). It now
    sits directly above ``XMOKB``, the device whose gate reads it, a micron or
    two of track from that gate, with both heads dropping on Metal2 to their
    own row tracks. Its slot at the end of the bank row stays empty so the
    cell's extent -- and the block-level leases and recorded footprint that
    hang off it -- do not move.

    Matched pairs get ordinary matched-pair practice (adjacent placement, same
    orientation, identical drawn geometry, common well): ``XMI1``/``XMI2``,
    ``XML1``/``XML2``, ``XMOKA``/``XMOKB``, ``XMOL1``/``XMOL2``, and the three
    core mirror legs ``XMP1``/``XMP2``/``XMP3``. ``layout/floorplan.md``'s
    ranked common-centroid plan covers ``temp_core`` and ``por_comparator``
    only -- it prescribes nothing for this cell, so nothing is invented for the
    MOS row. The one place this cell *does* use a common centroid is the
    emitter-ratio pair the whole reference depends on: ``XQ1`` sits at the
    centre of the 3x3 array whose perimeter is ``XQ8A..H``
    (:data:`BIAS_CORE_PNP_SLOTS`), so the 8x leg's centroid is the 1x leg's.

    **What the resistors cannot be matched on.** Every leg of every fold is the
    same drawn width (the golden netlist's own ``r_width``), which is the
    first-order matching parameter. Leg *lengths* differ per resistor, and have
    to: the schematic's ``R2/R1`` is 4104/350, whose lowest terms need a unit
    leg of 2 um -- 2227 legs between the two devices. A non-integer design ratio
    is a schematic fact this layout must not silently "fix", so the fold picks
    the closest exact division per device instead (:func:`resistor_segments`).
    """
    devices = _golden_devices("bias_core.spice", "bias_core")
    resistors = _golden_resistors("bias_core.spice", "bias_core")

    # --- placement pass: fix every device's x, then derive the frame -------
    tiles = _place_tiles(devices, (BIAS_CORE_PMOS, BIAS_CORE_NMOS))
    by_name = {tile["name"]: tile for tile in tiles}

    pmos = [tile for tile in tiles if tile["group"] == 0]
    p_x0 = pmos[0]["x0"]
    p_x1 = _tile_x1(pmos[-1])
    row_x1 = _tile_x1(tiles[-1])
    max_w = max(tile["w"] for tile in tiles)
    max_pw = max(tile["w"] for tile in pmos)

    channel_y0 = max_w + 3.0
    track_y = {
        net: channel_y0 + index * TRACK_PITCH_UM
        for index, net in enumerate(BIAS_CORE_TRACKS)
    }
    vdd_y0 = channel_y0 + len(BIAS_CORE_TRACKS) * TRACK_PITCH_UM + 1.5
    vdd_y1 = vdd_y0 + 1.2
    vss_y0, vss_y1 = -5.2, -4.2

    # The passive/bipolar block, and the two things that reach it: one Poly2
    # track per net a drawn passive touches, and one Metal1 jog column per net
    # that also exists on the MOS row.
    passive_x0 = row_x1 + PASSIVE_GAP_UM
    passive_track_y = {
        net: PASSIVE_TRACK_Y0_UM + index * TRACK_PITCH_UM
        for index, net in enumerate(BIAS_CORE_PASSIVE_TRACKS)
    }
    jog_x = {
        net: row_x1 + PASSIVE_JOG_X0_UM + index * PASSIVE_JOG_PITCH_UM
        for index, net in enumerate(BIAS_CORE_PASSIVE_CROSSING)
    }

    riser = _make_riser(b, vdd_y1, vss_y0, track_y)

    # --- devices -----------------------------------------------------------
    _draw_tiles(b, tiles, riser)

    # --- Poly2 routing channel --------------------------------------------
    # A net that also exists in the passive block runs on to its own jog column
    # instead of stopping at the row's edge. The columns rise with their tracks'
    # y, so no jog ever descends across a track that reaches past it.
    for net in BIAS_CORE_TRACKS:
        y = track_y[net]
        half_w = TRACK_W_UM / 2.0
        x0, x1 = p_x0 - 1.0, row_x1 + 1.0
        if net in jog_x:
            x1 = jog_x[net] + 0.6
        elif net == BIAS_CORE_SETTLE_TAP_NET:
            # `NBTOP` reaches neither row edge: its own risers and `XRT`'s
            # anchor below are all it has to connect (#777).
            xs = _track_terminals(tiles, net)
            x0, x1 = xs[0] - 1.0, xs[-1] + 1.0
        b.box(POLY2, x0, y - half_w, x1, y + half_w)

    # --- XRT: the settle detector's tap, above the gate that reads it (#777)
    # The tap only works as RT if the wire between its top terminal and
    # XMOKB's gate carries no branch current, and the branch current is the
    # whole loop current: 100 nA through the ~4 kohm of Poly2 that used to
    # sit there is 0.4 mV on a tap whose entire offset is I * RT, about
    # 3.6 mV at 125 C -- enough to keep BIAS_OK read valid through a brownout
    # at ff / 125 C (sim/por-brownout-slew/control/rung_shift_attribution_results.md).
    # So the resistor sits directly above XMOKB, both heads drop on Metal2
    # to their own row tracks, and each lands where no other net's riser
    # crosses that track -- asserted here, since an anchor on another net's
    # Metal1 is a short DRC cannot see.
    tap = resistors[BIAS_CORE_RELOCATED_RESISTOR]
    tap_body_w = lvsref.to_um(tap["params"]["r_width"])
    beside = by_name[SETTLE_TAP_BESIDE]
    # First head: as near the gate's own riser as it can be with its landing
    # clear of the source riser next to it, plus a quarter-micron to spare.
    tap_x0 = _snap(
        _terminal_x(beside, "s")
        + METAL1_SPACE_UM + CAP_ROUTE_W_UM / 2.0 + RISER_W_UM / 2.0
        + 0.25
        - tap_body_w / 2.0
    )
    tap_y0 = vdd_y1 + SETTLE_TAP_RAIL_CLEAR_UM + RES_HEAD_UM
    tap_heads, _tap_w, _tap_h = _draw_resistor_bank(b, tap_x0, tap_y0, tap, hres=hres)
    if tap["nodes"][0] != BIAS_CORE_SETTLE_TAP_NET:
        raise ValueError(
            f"{BIAS_CORE_RELOCATED_RESISTOR}'s first terminal is {tap['nodes'][0]}, "
            f"not {BIAS_CORE_SETTLE_TAP_NET}: the placement above assumes it"
        )
    for x, net in zip(tap_heads, tap["nodes"][:2]):
        _assert_track_anchor_clear(
            tiles, track_y, net, x, CAP_ROUTE_W_UM / 2.0, METAL1_SPACE_UM
        )
        anchor_y = track_y[net] + CAP_ANCHOR_STUB_UM
        _cap_track_anchor(b, track_y, net, x, anchor_y)
        # The Via1 on the head sits off the head's own Poly2 contact, never
        # stacked on it.
        via_y = tap_y0 - RES_HEAD_UM + 0.4 + CAP_ROUTE_W_UM / 2.0 + 0.35
        _cap_wire(b, METAL2, x, via_y, x, anchor_y)
        _cap_via(b, VIA1, METAL1, METAL2, x, via_y)
        _cap_via(b, VIA1, METAL1, METAL2, x, anchor_y)

    # --- Nwell, and its tie strap -----------------------------------------
    # Carried up to the VDD rail clear of the first device's own risers, and
    # joined by a post beside XMPIB: at 40 um it is deeper than the strap
    # can reach (#733).
    _draw_pmos_row_nwell_tie(b, p_x0, p_x1, max_pw, vdd_y1)
    _draw_pmos_row_tie_posts(b, pmos, vdd_y1)

    # --- the passive/bipolar block, and its own track band ------------------
    mim_plates, block_x1, block_y1 = _bias_core_passives(
        b, passive_x0, passive_track_y, vss_y1, hres=hres
    )
    for net, y in passive_track_y.items():
        half_w = TRACK_W_UM / 2.0
        x0 = jog_x[net] - 0.6 if net in jog_x else passive_x0 - 0.6
        b.box(POLY2, x0, y - half_w, block_x1, y + half_w)
    for net, x in jog_x.items():
        b.box(
            METAL1,
            x - RISER_W_UM / 2.0,
            passive_track_y[net] - 0.2,
            x + RISER_W_UM / 2.0,
            track_y[net] + 0.2,
        )
        b.contact(x, track_y[net])
        b.contact(x, passive_track_y[net])

    clear = GUARD_RING_CLEAR_UM + GUARD_RING_W_UM
    gx0 = p_x0 - 1.0 - clear
    gx1 = block_x1 + clear
    gy0 = vss_y0 - clear
    gy1 = max(vdd_y1, block_y1) + clear

    # --- supply rails ------------------------------------------------------
    # Both run the full cell width: VSS because the passive block's Nwell tap
    # ties to it, VDD because XCOK's routed bottom plate (below) needs a
    # Metal1 landing under the passive block too -- neither reason applied
    # before #90/#264 drew anything out there.
    b.box(METAL1, gx0 + 2.5, vdd_y0, block_x1 + 1.0, vdd_y1)
    b.box(METAL1, gx0 + 1.0, vss_y0, block_x1 + 1.0, vss_y1)
    _draw_vss_substrate_tap(b, gx0, block_x1 + 0.7, vss_y0, vss_y1)

    # --- guard ring: continuous, VSS-tied, contacted at 1 um ---------------
    # Tied to VSS by abutting the VSS rail's left end; no floating segment.
    _draw_guard_ring(b, gx0, gy0, gx1, gy1)

    # --- MiM plate routing (#264) -------------------------------------------
    # Both drawn caps' plates, connected to the schematic nodes their golden
    # cards name (design/netlist/bias_core.spice): ``klt`` registers a
    # capacitor's ``P1``/bottom plate as its ``nodes[0]`` and its ``P2``/top
    # plate as ``nodes[1]``, so XCC is bottom=PG top=NZ and XCOK is
    # bottom=VDD top=NOKX. PG and NOKX are row tracks with no reach into the
    # passive block; NZ already does (it is one of the block's own tracks);
    # VDD now does too, having just been extended above. Every top plate
    # escapes through its own fresh Metal4 island in the gap between the VDD
    # rail and the MiM block's own bottom plates (see
    # :data:`CAP_ESCAPE_CLEAR_UM`).
    mim = {
        name: (x + width / 2.0, y + height / 2.0)
        for name, x, y, width, height in mim_plates
    }
    off = CAP_ROUTE_VIA_OFFSET_UM / 2.0
    escape_y = vdd_y1 + CAP_ESCAPE_CLEAR_UM

    xcc_cx, xcc_cy = mim["XCC"]
    pg_anchor = _cap_track_anchor(
        b, track_y, "PG", row_x1 + 0.6, track_y["PG"] + CAP_ANCHOR_STUB_UM
    )
    _cap_bottom_route(b, (xcc_cx - off, xcc_cy), pg_anchor)
    nz_anchor = _cap_track_anchor(
        b,
        passive_track_y,
        "NZ",
        xcc_cx - 6.0,
        passive_track_y["NZ"] + CAP_ANCHOR_STUB_UM,
    )
    _cap_top_route(b, (xcc_cx + off, xcc_cy), nz_anchor, (xcc_cx - 6.0, escape_y))

    xcok_cx, xcok_cy = mim["XCOK"]
    _cap_bottom_route(
        b, (xcok_cx - off, xcok_cy), (xcok_cx - 3.0, (vdd_y0 + vdd_y1) / 2.0)
    )
    nokx_anchor = _cap_track_anchor(
        b, track_y, "NOKX", row_x1 + 0.6, track_y["NOKX"] + CAP_ANCHOR_STUB_UM
    )
    _cap_top_route(
        b, (xcok_cx + off, xcok_cy), nokx_anchor, (xcok_cx + 3.0, escape_y)
    )

    # --- pins --------------------------------------------------------------
    b.label("VDD", row_x1, (vdd_y0 + vdd_y1) / 2.0)
    b.label("VSS", row_x1, (vss_y0 + vss_y1) / 2.0)
    for net, owner in BIAS_CORE_PIN_ON_DRAIN.items():
        b.label(net, _terminal_x(by_name[owner], "d"), track_y[net])


# --------------------------------------------------------------------------- #
# por_output_chain (#70)
# --------------------------------------------------------------------------- #

#: ``por_output_chain``'s NMOS devices, left to right. ``XMBD`` leads: it is the
#: always-on ``IBIAS`` mirror diode that DR-010 makes load-bearing for the whole
#: shared node, so it sits at the ``IBIAS``-entry (bias_core-facing) edge of the
#: cell with nothing between it and the ``IBIAS`` pin.
POR_OUTPUT_CHAIN_NMOS = (
    "XMBD",
    "XMN1",
    # 10 nA NMOS reference leg, then the two 5x deglitch tails' NMOS half
    "XMND",
    "XMDGNT",
    "XMDGNI",
    # the two restoring inverters' NMOS halves
    "XMG1N",
    "XMG2N",
    "XMDIS",
    # trip detector, then the release latch that holds its stage-A node down
    # once RESETn is high (issue #56 / DR-016) -- adjacent to XMDBNI, whose
    # gate it shares a net with (ND1) and whose geometry it duplicates.
    "XMDANT",
    "XMDBNI",
    "XMRLK",
    # release-NAND series pull-down stack (matched pair -- adjacent, same
    # orientation, identical drawn geometry)
    "XMNAN1",
    "XMNAN2",
)

#: ``por_output_chain``'s PMOS devices, left to right, ending with ``XMOP`` so
#: the push-pull pair lands together at the pad-facing end (see the docstring).
POR_OUTPUT_CHAIN_PMOS = (
    # 10 nA PMOS reference and its copy (matched mirror pair -- adjacent)
    "XMPD",
    "XMP2",
    "XMDGPT",
    # the 1:4 timer leg and the trip stage B source, both off PDN (matched
    # legs -- identical geometry, adjacent, same orientation)
    "XMPT",
    "XMDBPT",
    "XMDGPI",
    "XMG1P",
    "XMG2P",
    "XMTSW",
    "XMDAPI",
    # release-NAND parallel pull-ups (matched pair -- adjacent)
    "XMNAP1",
    "XMNAP2",
    "XMAST",
    # output pull-up: last, so it abuts the driver region
    "XMOP",
)

#: The pad-facing output pull-down. Its own region at the right-hand edge, so
#: ``RESETn`` leaves the cell at the edge nearest the ``RESETn`` pad.
POR_OUTPUT_CHAIN_DRIVER = ("XMON",)

#: One Poly2 routing track per signal net, bottom to top in the channel above
#: the device row. ``VDD``/``VSS`` are Metal1 rails, not tracks.
POR_OUTPUT_CHAIN_TRACKS = (
    "PDN",
    "NDL",
    "IBIAS",
    "POR_RAW",
    "NDGP",
    "NDGN",
    "NDG",
    "PGDG",
    "PGDGB",
    "NTS",
    "TIM",
    "ND1",
    "TRIP",
    "NNAND",
    "RSTB",
    "RESETn",
)

#: Metal1 pin labels: net -> (device, terminal). A label becomes an extracted
#: pin only inside a Metal1 shape on that net, so each is dropped on the riser
#: of a terminal that carries it -- chosen at the edge the signal enters or
#: leaves by.
POR_OUTPUT_CHAIN_PIN_ON = {
    "IBIAS": ("XMBD", "d"),
    "POR_RAW": ("XMDGNI", "g"),
    "RESETn": ("XMON", "d"),
}

#: How the cell's 2 MiM caps are drawn: name -> (columns, rows). ``XCTIM``'s
#: ``m=4`` becomes a 2x2 array of its own 28x28 um plate, kept contiguous
#: because it is one schematic device; ``XCDG`` is a single 11x11 um plate in
#: the column beside it. ``_mim_block`` asserts each array against the golden
#: netlist's own ``m=``, and takes the plate sizes from the same card, so
#: nothing about the caps is retyped here.
#:
#: The whole block lands in the same place the pre-#92 reservation did (above
#: the VDD rail, inside the guard ring) and comes out 74.0 x 60.2 um against the
#: 70 x 62 um that reservation predicted -- the same separate floor area, now
#: drawn. It is still **not** stacked over the device row: MiM sits high enough
#: that stacking is plausible, but that is a DRC call this repo cannot make
#: against a deck carrying two MiM rules and no inter-layer ones, so the
#: pessimistic choice stands (``design/por_output_chain.md`` defers the same
#: question).
POC_MIM_ARRAYS = {"XCTIM": (2, 2), "XCDG": (1, 1)}


def por_output_chain(b: CellBuilder) -> None:
    """All of ``por_output_chain`` (``design/por_output_chain.sch``) -- the 28
    MOS devices and, since #92, both MiM caps, routed since #264.

    **What is drawn.** The cell has 30 devices: 28 single-finger MOS (14
    pfet, 14 nfet) and 2 MiM caps (``XCDG`` 11x11 um, ``XCTIM`` 4 x 28x28 um).
    All 30 are drawn and all 30 are extracted and compared -- 33 extracted
    devices, because ``XCTIM``'s ``m=4`` draws as four units and the deck
    models no multiplier. The 28th MOS, ``XMRLK``, is the release latch issue
    #56 added (DR-016); it is placed beside ``XMDBNI``, whose gate net
    (``ND1``) and drawn geometry it shares.

    The caps were reserved floor area until #92: ``klt``'s curated ``gf180mcu``
    deck used to recognise ``nfet``/``pfet`` only (klayout-tools#219), so drawn
    MiM geometry would have been read as ordinary interconnect and silently
    shorted (klayout-tools#288). ``klt 0.1.0`` declares
    ``cap_mim_2f0_m4m5_noshield`` (#225 landed), so the plates are now real:
    ``FuseTop`` top plate carrying both ``CAP_MK`` and ``MIM_L_MK``, over a
    ``Metal4`` bottom plate -- see :func:`_mim_cap`. Every MOS device's own
    routing is still Metal1-only; the caps' own plate-to-net routing, added by
    #264, is the cell's only Metal2-Metal5 geometry (see the "MiM plate
    routing" section near the end of this function's body, and :data:`VIA4`'s
    docstring for the topology).

    **What the compare now proves.** The extracted capacitance is the drawn
    plates' overlap area times the deck's 2.0 fF/um^2, checked against the
    same golden ``c_width``/``c_length`` the plates are drawn from -- as it
    always was. What #264 adds is **connectivity**: each drawn unit's two
    plates land on the schematic nodes its golden card names (``XCDG`` on
    ``NDG``/``VSS``, ``XCTIM`` on ``TIM``/``VSS``) rather than each extracting
    as its own isolated net pair, closing the gap ``klayout-tools#314``
    (fixed upstream, in the pinned ``klt 0.2.0``) had left open. Both
    ``NDG`` and ``TIM`` also carry MOS terminals, so no net's existence in
    the compare depended on the caps either way -- what changes is that the
    cap terminals now answer to the *same* nets those MOS terminals do,
    instead of to a synthesized stand-in.

    **Placement.** ``layout/floorplan.md`` puts this cell nearest the
    ``RESETn`` pad, "shortest path from the push-pull output driver", and in
    the always-on POR domain. Both are honoured *inside* the cell as well as
    by the block-level slot:

    - ``XMON`` -- the push-pull pull-down -- is its own region at the **right
      (pad-facing) edge**, with ``XMOP`` the last device of the PMOS region
      immediately to its left. The pair is adjacent, and the ``RESETn`` pin
      label sits on ``XMON``'s drain riser, the cell's right-most Metal1 on
      that net. Nothing is placed between the driver and the pad edge.
    - ``XMBD`` leads the NMOS region at the **left (``bias_core``-facing)
      edge**, where ``IBIAS`` arrives. Per
      ``spec/decision-records/DR-010-...``, ``XMBD`` is ungated and always on,
      and is what defines the shared ``IBIAS`` node's operating point. It is
      drawn gate-and-drain on the ``IBIAS`` pin net and source on ``VSS``, with
      **no series device anywhere in that path** -- the pin label is on
      ``XMBD``'s own drain riser, so there is nowhere for a gating element to
      hide. ``layout/tests/test_lvs_reference.py`` asserts that mechanically
      rather than leaving it to this paragraph.

    **Structure** (all dimensions from ``design/netlist/por_output_chain.spice``,
    the same golden netlist the LVS reference is derived from)::

        +--- guard ring: COMP + Metal1, VSS-tied, continuous, contacts 1um ---+
        |  [ MiM block: 4 x XCTIM as 2x2, then XCDG -- Metal4 + FuseTop ]     |
        |  VDD rail (Metal1)                                                  |
        |  ..... routing channel: one Poly2 track per signal net .....        |
        |  [ NMOS row ]  [ PMOS row, one Nwell, ends XMOP ]   [ XMON ]        |
        |                Nwell tie strap (COMP in Nwell -> VDD)     ^ RESETn  |
        |  VSS rail (Metal1) over a p-substrate tap strap (COMP)              |
        +---------------------------------------------------------------------+

    MOS-to-MOS signal routing is Metal1-only -- the scheme this cell was drawn
    with when the extraction deck declared one metal level, kept because it
    works and redrawing a proven cell to use a capability it does not need is
    a regression risk for no gain. The scheme that makes 28 devices routable
    on one metal is ``bias_core``'s: **horizontal Poly2 tracks, one per
    signal net, with vertical Metal1 risers**, so a riser crosses every track
    it does not belong to with no contact. The MiM block's own ``Metal4`` is
    device geometry, not routing; the ``Metal2``-``Metal5`` the caps' plate
    routing (#264) adds is real routing, but it only ever escapes a cap plate
    down to this same Metal1/Poly2 scheme's own tracks and rails -- nothing
    else in the cell ever touches those four layers, so a route on them can
    only ever short two of the caps' own nets to each other, never to a MOS
    device's.

    **Matching.** ``layout/floorplan.md``'s ranked, #15-data-driven
    common-centroid plan covers ``temp_core`` (ranks 1-3) and ``por_comparator``
    (rank 4) only -- it prescribes nothing for this cell, and nothing is
    invented here to fill the gap. The same-polarity matched groups get ordinary
    matched-pair practice instead (adjacent placement, same orientation,
    identical drawn geometry, common well): ``XMPD``/``XMP2`` (the 10 nA PMOS
    reference and its copy), ``XMPT``/``XMDBPT`` (identical 0.5/10 legs off
    ``PDN``), ``XMNAP1``/``XMNAP2`` and ``XMNAN1``/``XMNAN2`` (the release
    NAND's pull-up pair and pull-down stack). **Dummy edge devices are not
    drawn**: a drawn dummy MOS extracts as a real device, and the deck has no
    way to mark one as non-functional, so it would land in the extracted
    netlist as a device the schematic-derived reference does not have and fail
    LVS. That is a tool gap, filed generically upstream, not a matching
    decision -- see ``layout/README.md``.
    """
    devices = _golden_devices("por_output_chain.spice", "por_output_chain")

    # --- placement pass: fix every device's x, then derive the frame -------
    tiles = _place_tiles(
        devices,
        (POR_OUTPUT_CHAIN_NMOS, POR_OUTPUT_CHAIN_PMOS, POR_OUTPUT_CHAIN_DRIVER),
    )
    by_name = {tile["name"]: tile for tile in tiles}

    pmos = [tile for tile in tiles if tile["group"] == 1]
    p_x0 = pmos[0]["x0"]
    p_x1 = _tile_x1(pmos[-1])
    row_x0 = tiles[0]["x0"]
    row_x1 = _tile_x1(tiles[-1])
    max_w = max(tile["w"] for tile in tiles)
    max_pw = max(tile["w"] for tile in pmos)

    channel_y0 = max_w + 3.0
    track_y = {
        net: channel_y0 + index * TRACK_PITCH_UM
        for index, net in enumerate(POR_OUTPUT_CHAIN_TRACKS)
    }
    vdd_y0 = channel_y0 + len(POR_OUTPUT_CHAIN_TRACKS) * TRACK_PITCH_UM + 1.5
    vdd_y1 = vdd_y0 + 1.2
    vss_y0, vss_y1 = -5.2, -4.2

    mim_plates, mim_x1, mim_y1 = _mim_block(
        _golden_caps("por_output_chain.spice", "por_output_chain"),
        POC_MIM_ARRAYS,
        row_x0 + 1.0,
        vdd_y1 + 3.0,
    )

    clear = GUARD_RING_CLEAR_UM + GUARD_RING_W_UM
    gx0 = row_x0 - 1.0 - clear
    gx1 = row_x1 + 2.0 + clear
    gy0 = vss_y0 - clear
    gy1 = mim_y1 + clear
    if mim_x1 + clear > gx1:
        raise ValueError("the drawn MiM block does not fit inside the guard ring")

    riser = _make_riser(b, vdd_y1, vss_y0, track_y)

    # --- devices -----------------------------------------------------------
    _draw_tiles(b, tiles, riser)

    # --- Poly2 routing channel --------------------------------------------
    # One full-row track per net, except `NDG` (#777): the deglitch node is
    # drawn only as far as its own risers reach. Its capacitance is the
    # deglitch dwell's own time constant (dwell = charge / starved tail
    # current), and the stretch past the last riser bought nothing: drawn
    # edge to edge the node read 53.2 fF, between its own four risers 27.9 fF.
    # The MiM escape that used to land there now lands beside the deglitch
    # devices instead (see "MiM plate routing").
    ndg_xs = _track_terminals(tiles, "NDG")
    for net in POR_OUTPUT_CHAIN_TRACKS:
        y = track_y[net]
        half_w = TRACK_W_UM / 2.0
        x0, x1 = row_x0 - 1.0, row_x1 + 1.0
        if net == "NDG":
            x0, x1 = ndg_xs[0] - 1.0, ndg_xs[-1] + 1.0
        b.box(POLY2, x0, y - half_w, x1, y + half_w)

    # --- Nwell over the PMOS row, and its VDD tie strap --------------------
    # XMON's active starts REGION_GAP_UM + TILE_GAP_UM right of XMOP's, so the
    # well edge clears the pad-facing nfet by 4 um. The strap is carried up
    # to the VDD rail in the gap between the two device rows, clear of any
    # device's own risers.
    _draw_pmos_row_nwell_tie(b, p_x0, p_x1, max_pw, vdd_y1)
    _draw_pmos_row_tie_posts(b, pmos, vdd_y1)

    # --- supply rails ------------------------------------------------------
    b.box(METAL1, gx0 + 2.5, vdd_y0, row_x1 + 2.0, vdd_y1)
    b.box(METAL1, gx0 + 1.0, vss_y0, row_x1 + 2.0, vss_y1)
    _draw_vss_substrate_tap(b, gx0, row_x1 + 1.7, vss_y0, vss_y1)

    # --- guard ring: continuous, VSS-tied, contacted at 1 um ---------------
    # This is the cell's edge of the always-on POR domain's ring; it is tied to
    # VSS by abutting the VSS rail's left end, with no floating segment.
    _draw_guard_ring(b, gx0, gy0, gx1, gy1)

    # --- MiM caps: drawn, not reserved (#92) -------------------------------
    for _name, x, y, w, h in mim_plates:
        _mim_cap(b, x, y, w, h)

    # --- MiM plate routing (#264) -------------------------------------------
    # Both cards' plates, connected to the schematic nodes their golden cards
    # name (design/netlist/por_output_chain.spice): ``klt`` registers a
    # capacitor's ``P1``/bottom plate as its ``nodes[0]`` and its ``P2``/top
    # plate as its ``nodes[1]``, so ``XCDG`` is bottom=NDG top=VSS and
    # ``XCTIM`` is bottom=TIM top=VSS -- the two cards share their top-plate
    # node, so all five drawn units' top plates strap onto one route
    # (:func:`_cap_strap_top_route`). ``XCTIM``'s own four bottom plates
    # strap the same way onto ``TIM`` (:func:`_cap_strap_bottom_route`);
    # ``XCDG``'s one bottom plate is a single-unit route
    # (:func:`_cap_bottom_route`) straight onto ``NDG``. A new anchor dropped
    # at an arbitrary x on a row track risks landing on top of one of the 28
    # devices' own risers on that same track packed in below -- exactly what
    # happened here in review (a plate-centred NDG anchor shorted onto
    # XMG2N's own PGDGB drain riser). ``TIM``'s anchor therefore lands past
    # the row's own right edge (:data:`CAP_ANCHOR_STUB_UM`'s x, one past the
    # last riser column), which is clear of every device's Metal1 by
    # construction; ``NDG``'s lands between two of its own risers instead,
    # under the build-time check below, because its track no longer reaches
    # the row's edge (#777). ``VSS`` needs none of this: a point on the
    # rail's own already-continuous Metal1 is never a short, wherever it
    # lands.
    xctim = [
        (x + w / 2.0, y + h / 2.0) for name, x, y, w, h in mim_plates if name == "XCTIM"
    ]
    xcdg_x, xcdg_y, xcdg_w, xcdg_h = next(
        (x, y, w, h) for name, x, y, w, h in mim_plates if name == "XCDG"
    )
    xcdg_c = (xcdg_x + xcdg_w / 2.0, xcdg_y + xcdg_h / 2.0)
    off = CAP_ROUTE_VIA_OFFSET_UM / 2.0

    tim_anchor = _cap_track_anchor(
        b, track_y, "TIM", row_x1 + 0.6, track_y["TIM"] + CAP_ANCHOR_STUB_UM
    )
    _cap_strap_bottom_route(b, [(cx - off, cy) for cx, cy in xctim], tim_anchor)

    # `XCDG`'s plate sits right above the deglitch devices, so its bottom
    # route lands between the two leftmost `NDG` risers -- XMDGPI's drain and
    # XMG1P's gate, both this net's own -- instead of past the row's right
    # edge. That keeps the route off every other net's Metal1 by construction
    # too (both neighbours are `NDG`), and `_assert_track_anchor_clear` holds
    # it to the next riser across at build time. In between the two, the
    # anchor's own Metal1 stub rises from the track clear of the `NDGN`
    # riser's top below it, which stops one track lower.
    ndg_anchor_x = (ndg_xs[0] + ndg_xs[1]) / 2.0
    if ndg_xs[1] - ndg_xs[0] < CAP_ROUTE_W_UM + RISER_W_UM:
        raise ValueError(
            f"NDG risers at {ndg_xs[0]:.3f} and {ndg_xs[1]:.3f} leave no room for an anchor"
        )
    _assert_track_anchor_clear(
        tiles, track_y, "NDG", ndg_anchor_x, CAP_ROUTE_W_UM / 2.0, METAL1_SPACE_UM
    )
    ndg_anchor = _cap_track_anchor(
        b, track_y, "NDG", ndg_anchor_x, track_y["NDG"] + CAP_ANCHOR_STUB_UM
    )
    # Landing a route width inside the plate's left edge, so the Metal3 drop
    # comes down within a micron of the anchor and the Metal2 jog is short.
    xcdg_landing_x = xcdg_x + CAP_ROUTE_PAD_UM
    landing_half = CAP_ROUTE_W_UM / 2.0
    if not (
        xcdg_x < xcdg_landing_x - landing_half
        and xcdg_landing_x + landing_half < xcdg_x + xcdg_w
    ):
        raise ValueError("XCDG landing is not inside its own plate")
    _cap_bottom_route(b, (xcdg_landing_x, xcdg_c[1]), ndg_anchor)

    # The escape island's x sits under XCTIM's second column -- clear (in x)
    # of XCDG's own bottom plate, though only the island's y (below every
    # bottom plate in the block) is what `mim.space.1` actually needs.
    island_xy = (xctim[1][0] + 3.0, vdd_y1 + CAP_ESCAPE_CLEAR_UM)
    vss_anchor = (island_xy[0], (vss_y0 + vss_y1) / 2.0)
    vss_plate_xys = [(cx + off, cy) for cx, cy in xctim] + [
        (xcdg_c[0] + off, xcdg_c[1])
    ]
    _cap_strap_top_route(b, vss_plate_xys, vss_anchor, island_xy)

    # --- pins --------------------------------------------------------------
    b.label("VDD", row_x1, (vdd_y0 + vdd_y1) / 2.0)
    b.label("VSS", row_x1, (vss_y0 + vss_y1) / 2.0)
    for net, (owner, terminal) in POR_OUTPUT_CHAIN_PIN_ON.items():
        b.label(net, _terminal_x(by_name[owner], terminal), track_y[net])


# --------------------------------------------------------------------------- #
# por_comparator (#69)
# --------------------------------------------------------------------------- #

#: ``por_comparator``'s PMOS devices, left to right across the drawn row.
#: ``XMENP`` is absent on purpose -- it comes in with the instanced
#: ``por_comparator_bias_okb_inv`` sub-cell.
POR_COMPARATOR_PMOS = (
    # load mirror (matched pair -- adjacent, same orientation)
    "XMLA",
    "XMLB",
    # VDDA supply gate, then the two output-inverter PMOS
    "XMENSRC",
    "XMI1P",
    "XMI2P",
)

#: ``por_comparator``'s NMOS devices, left to right across the drawn row.
#: ``XMENN`` is absent on purpose (see ``POR_COMPARATOR_PMOS``).
POR_COMPARATOR_NMOS = (
    # comparator input pair, then its tail -- floorplan rank 4: side by side,
    # same orientation, no interleaving (see the cell docstring)
    "XMINA",
    "XMINB",
    "XMTAIL",
    # local bias mirror and its BIAS_OK-gated clamps
    "XMBD",
    "XMPASS",
    "XMDNB",
    "XMDIB",
    # hysteresis switch, CMPO clamp, output inverters
    "XMHSW",
    "XMDCMPO",
    "XMI1N",
    "XMI2N",
)

#: One Poly2 routing track per signal net, bottom to top in the channel above
#: the device row. ``VDD``/``VSS`` are not here -- they are Metal1 rails.
#:
#: Order is not arbitrary: the input pair's two gate nets (``SNS``/``VREF``)
#: are adjacent, and so are its two drain nets (``NA``/``CMPO``), with the
#: shared source (``TN``) directly below both -- so ``XMINA``'s and
#: ``XMINB``'s routing differs by exactly one 0.8 um track pitch, which is the
#: "short and symmetric routing from SNS and VREF" the floorplan asks for.
#: ``SNS`` and ``SNSB`` are the two nets the sense divider taps. The divider
#: is drawn, so neither track may cross it on Poly2 -- that would bridge the
#: folded resistor legs. Both run east to just past the device row instead,
#: escape onto Metal2 there, and reach the divider's terminals on that layer.
POR_COMPARATOR_TRACKS = (
    "TN",
    "SNS",
    "VREF",
    "NA",
    "CMPO",
    "VDDA",
    "N1",
    "POR_RAW",
    "NBG",
    "IBIAS",
    "BIAS_OK",
    "BIAS_OKB",
    "SNSB",
)

#: Metal1 pin labels, dropped on the riser of the named device terminal (a
#: label only becomes an extracted pin if it sits inside a Metal1 shape on that
#: net). ``VDD``/``VSS`` go on the rails; ``BIAS_OK``/``BIAS_OKB`` arrive with
#: the instanced sub-cell, which carries its own labels.
POR_COMPARATOR_PIN_ON_DRAIN = {"IBIAS": "XMBD", "POR_RAW": "XMI2P"}
POR_COMPARATOR_PIN_ON_GATE = {"VREF": "XMINB"}

#: The sense divider, VDD end first (``design/por_comparator.md``, "Sense
#: divider"). Poly resistors -- drawn for real as of #91: ``klt 0.1.0``'s
#: extraction deck models a drawn ``ppolyf_u``/``ppolyf_u_1k`` high-sheet-rho
#: poly resistor (klayout-tools#219/#222/#299), and ``por_comparator``'s
#: docstring explains why marker geometry, not schematic model naming, is
#: what makes each segment a real device instead of a short.
POR_DIVIDER_RESISTORS = ("XRTOP", "XRBOT", "XRHYS")

#: Poly-to-poly space between adjacent legs of a folded divider resistor's
#: serpentine. The DRM minimum (``PL.3a``) is 0.24 um; 1.0 um is ordinary
#: poly-resistor practice.
DIVIDER_LEG_SPACE_UM = 1.0
#: Unmarked Poly2 cap length at each folded resistor's two open (contacted)
#: ends. Kept outside the RES_MK/SAB/Resistor(62,0) body so the deck's own
#: "terminal = Poly2 minus the recognised body" derivation
#: (klayout_tools.decks.gf180mcu's "Drawn resistors" note) finds a real,
#: unmarked cap there for the contact to land on, instead of more body.
DIVIDER_CAP_UM = 0.8
#: Horizontal gap between the divider's three independently-folded strings.
DIVIDER_STRING_GAP_UM = 6.0
#: Baseline y for every string's bottom (open) end -- clear of the VSS rail.
DIVIDER_BASE_Y_UM = -3.5

#: The high-sheet-rho selector, spelled locally for the divider's own code
#: (klayout_tools.decks.gf180mcu, "Drawn resistors"): ``RES_MK`` is the deck's
#: resistor-candidate marker, required for every recognised flavour, and
#: ``SAB`` (salicide block) plus this ``Resistor`` ID layer together select the
#: ``ppolyf_u_1k`` class specifically. All three are the module-level layer
#: constants at the top of this file -- this is an alias, not a second
#: definition. ``Pplus`` is neither required nor excluded for that flavour in
#: the *extraction deck* (unlike the base ``ppolyf_u``), which is why the
#: divider once drew none; the DRM is another matter. It selects a high-sheet
#: body by its Pplus (``HRES.1``-``HRES.10``), fixes that Pplus at the heads
#: and their 0.1 um overlap of SAB, and forbids it over the body -- so since
#: #849 the divider draws exactly that (:func:`_resistor_string`), and the
#: recognised body, ``Poly2 & SAB & RES_MK & Resistor``, is what it was.
DIVIDER_RESISTOR_MK = RESISTOR_ID


def _divider_resistor_lengths() -> tuple[float, dict[str, float]]:
    """``(leg_width_um, {name: r_length_um})`` for the sense divider's three
    segments, read straight from the golden netlist.

    The shared :func:`_golden_resistors` reader recognises the divider's
    ``ppolyf_u_3k`` model (:data:`lvs_reference.RESISTOR_CLASS`), so the cards
    need no second parser here.
    """
    cards = _golden_resistors("por_comparator.spice", "por_comparator")
    missing = [name for name in POR_DIVIDER_RESISTORS if name not in cards]
    if missing:
        raise KeyError(
            f"por_comparator.spice:por_comparator: no resistor card for {missing}"
        )
    cards = {name: cards[name] for name in POR_DIVIDER_RESISTORS}
    widths = {lvsref.to_um(card["params"]["r_width"]) for card in cards.values()}
    if len(widths) != 1:
        # Same-width legs are the premise of the TC/sheet-rho-in-ratio
        # cancellation this divider's accuracy rests on (design/
        # por_comparator.md, "Why the hysteresis is a resistor ratio"), and of
        # the floorplan's rank-4 plan. If the schematic ever stops agreeing,
        # fail here rather than draw a structure that no longer matches the
        # plan.
        raise ValueError(f"sense divider legs are not one width: {sorted(widths)}")
    leg_w = widths.pop()
    lengths = {
        name: lvsref.to_um(card["params"]["r_length"])
        for name, card in cards.items()
    }
    return leg_w, lengths


def _resistor_leg_plan(length_um: float, leg_w: float) -> tuple[int, float, float]:
    """``(legs, leg_len_um, tail_extra_um)`` folding ``length_um`` of a
    ``leg_w``-wide poly resistor into a roughly square zig-zag serpentine
    whose drawn body AREA -- and so the resistance KLayout's native resistor
    extractor computes (``area / width * sheet_rho``, confirmed directly
    against ``klt`` for this exact construction) -- reconstructs
    ``length_um`` at ``leg_w`` to within floating-point noise, not merely
    approximately: every dimension below is chosen as an exact multiple of
    the layout's own 1 nm grid (``DBU_UM``) so no rounding remainder can
    accumulate across the (potentially several dozen) legs a long, thin
    schematic resistor folds into.

    All ``legs`` parallel Poly2 legs share one uniform ``leg_len_um``, joined
    by ``legs - 1`` same-width turns that alternate top/bottom -- each turn
    bridges only the ``DIVIDER_LEG_SPACE_UM`` gap between two adjacent legs
    (touching, not overlapping, either leg's own footprint), contributing
    exactly ``DIVIDER_LEG_SPACE_UM`` to the total electrical length -- except
    the *last* leg, which is ``tail_extra_um`` taller than the rest: the one
    place the exact-nanometre integer division below can leave a remainder
    (at most ``legs`` times one grid pitch -- the pre-#515 bound was ``legs``
    nm, which the grid snapping below loosens), folded entirely into the one
    leg whose far end is already an open (unjogged) terminal, so it costs
    nothing but some of that leg's own length -- not a second, misaligned
    turn. An odd leg count keeps the string's two open ends on opposite sides
    (see :func:`_resistor_string`), convenient for wiring one to each of two
    different nets without doubling back.

    Both leg dimensions are also kept whole multiples of the 0.005 um
    *manufacturing* grid (#515), not merely of the 1 nm DBU grid: the deck's
    ``poly2/sab/res_mk/resistor.ongrid.1`` rules fire on every leg edge
    otherwise (912 markers across ``por_comparator`` and its instantiation in
    ``temp_por_top`` at the 0.8.0 triage). ``leg_len`` is therefore snapped
    *down* to the grid and the per-leg remainder -- ``legs`` times up to one
    grid pitch -- is folded into ``tail_extra_um`` with it, so the identity
    above still holds bit-for-bit and the string's total marked area is
    unchanged. That total is what the deck's resistor extractor solves R from
    (``area / width * sheet_rho``; see :func:`_resistor_string`), so the
    extracted resistance, width and length all move by exactly zero. The one
    input this cannot absorb is an ``r_length`` that is itself not a whole
    multiple of the grid: the identity then has an off-grid remainder no
    redistribution can hide, and the plan fails loudly rather than draw a
    string the newer deck would flag.
    """
    nm = round(1.0 / DBU_UM)  # DBU per micrometre (1000, i.e. a 1 nm grid)
    grid_nm = round(MFG_GRID_UM * nm)  # the manufacturing-grid pitch, in nm
    length_nm = round(length_um * nm)
    space_nm = round(DIVIDER_LEG_SPACE_UM * nm)
    cap_nm = round(DIVIDER_CAP_UM * nm)

    pitch_um = leg_w + DIVIDER_LEG_SPACE_UM
    target_leg_len_um = max(leg_w, math.sqrt(length_um * pitch_um))
    legs = max(1, round(length_um / (target_leg_len_um + DIVIDER_LEG_SPACE_UM)))
    if legs % 2 == 0:
        legs += 1

    # legs * leg_len + tail_extra - 2 * CAP + (legs - 1) * SPACE == length_um
    # (see _resistor_string's marked-area accounting), solved exactly in
    # integer nanometres so the identity holds bit-for-bit, not just to
    # floating-point tolerance. leg_len is floored to the manufacturing grid
    # and tail_extra takes the whole per-leg remainder, so both stay on-grid
    # and the identity is preserved exactly (#515).
    budget_nm = length_nm + 2 * cap_nm - (legs - 1) * space_nm
    if budget_nm % grid_nm:
        raise ValueError(
            f"resistor length {length_um} um folds to a budget of {budget_nm} nm, "
            f"not a whole multiple of the {grid_nm} nm manufacturing grid, so no "
            "on-grid leg plan can draw it exactly; make r_length in the golden "
            "netlist a manufacturing-grid multiple"
        )
    leg_len_nm = budget_nm // legs // grid_nm * grid_nm
    tail_extra_nm = budget_nm - leg_len_nm * legs  # a whole grid multiple too
    return legs, leg_len_nm / nm, tail_extra_nm / nm


def _resistor_string(
    b: CellBuilder,
    x0: float,
    y0: float,
    *,
    leg_w: float,
    legs: int,
    leg_len: float,
    tail_extra: float,
    hres: bool = True,
) -> dict[str, tuple[float, float] | float]:
    """Draw one folded, RES_MK/SAB/Resistor(62,0)-marked poly resistor:
    ``legs`` parallel Poly2 legs of width ``leg_w`` at
    ``leg_w + DIVIDER_LEG_SPACE_UM`` pitch, starting at ``(x0, y0)``, joined
    by same-width turns alternating top/bottom (an ordinary zig-zag
    serpentine) -- see :func:`_resistor_leg_plan` for why ``legs`` is odd,
    every leg but the last shares one uniform ``leg_len``, and the marked
    body's area exactly reconstructs the segment's schematic length. Each
    leg is fully marked except a :data:`DIVIDER_CAP_UM` unmarked cap at the
    string's two open (leg 0's bottom, the last leg's top) ends, where a
    contact lands. ``SAB`` hangs :data:`SAB_OVERHANG_UM` past the other
    marker layers per side in ``x`` (#517, on the legs and on the turns) --
    that makes SAB the wider layer, so ``SB.10`` has no coincident Poly2
    edge to measure on the lateral boundaries, and the recognised body
    (``RES_MK``-bounded) still reconstructs the schematic length exactly.

    The string is drawn as the DRM's high-sheet-rho poly resistor it is in
    the schematic (``ppolyf_u_3k``, DRM 10.3; #849), so the PDK's own
    ``HRES.*`` rules pass on it: the two caps are its p+ heads. ``PPLUS``
    covers each cap and runs :data:`HRES_PPLUS_SAB_OVERLAP_UM` past it into
    the SAB -- the ``HRES.10`` 0.1 um -- and ``RES_MK`` ends where the Pplus
    does, on the body's own end. The Poly2 of the two open ends therefore
    runs that 0.1 um further than the cap, so the marked body -- hence every
    extracted value -- is exactly what it was before the heads were drawn.

    Returns ``{"a": (x, y), "b": (x, y), "x0", "y0", "x1", "y1"}``: the two
    open ends' own contact points (for wiring) and the drawn bounding box.

    The origin is snapped to the manufacturing grid first (#515): the caller
    chains it off device-tile placement, whose steps are exact in DBU but not
    in general on the 5 nm grid. Leg pitches and the leg dimensions out of
    :func:`_resistor_leg_plan` are grid multiples, so a snapped origin puts
    every drawn vertex on-grid.
    """
    overhang = SAB_OVERHANG_UM if hres else _PEX_SAB_OVERHANG_UM
    # SB.2 budget (#517): neighbouring legs' SABs face each other across
    # DIVIDER_LEG_SPACE_UM, each overhanging toward the other -- the same
    # budget _poly_resistor asserts against RES_SPACE_UM. Fail here, at
    # generator time, rather than as a DRC violation three constants from
    # now.
    assert DIVIDER_LEG_SPACE_UM - 2 * overhang >= SAB_SPACE_MIN_UM
    # HRES.9 asks for at least 0.28 um of SAB beyond the Poly2 in width.
    assert not hres or overhang >= 0.28
    # HRES.7/HRES.8 at each head: the contact sits at the centre of the head,
    # which runs ov past the cap. Pplus (the whole head) encloses it by
    # (CAP + ov) / 2 on the Poly2-end side, and it keeps
    # CAP - (CAP + ov) / 2 from the SAB, where the head runs into the body.
    ov = HRES_PPLUS_SAB_OVERLAP_UM if hres else 0.0
    assert (DIVIDER_CAP_UM + ov) / 2.0 - CONTACT_SIDE_UM / 2.0 >= 0.2
    assert (
        DIVIDER_CAP_UM - (DIVIDER_CAP_UM + ov) / 2.0 - CONTACT_SIDE_UM / 2.0
        >= 0.22
    )
    x0 = _snap(x0)
    y0 = _snap(y0)
    pitch = leg_w + DIVIDER_LEG_SPACE_UM
    y1 = y0 + leg_len  # shared top for every leg except the last
    x1 = x0 + (legs - 1) * pitch + leg_w
    body_top = y1 + tail_extra  # the last leg's marked end
    last_top = body_top + ov  # ... and its Poly2 end: the p+ head beyond it
    bottom = y0 - ov  # leg 0's Poly2 end; its marked end is y0

    # #517, row lines first. SB.10 pairs a Poly2 edge with a facing SAB edge
    # and reports the Poly2 edge's points within 0.22 um of it; a SAB edge
    # lying *on* the same line as a Poly2 boundary edge (same side) is
    # therefore a 0.000 um "Poly2 beyond SAB" violation even though SAB
    # touches Poly2 -- and every row line of this serpentine (the legs' and
    # turns' shared top y1 and bottom y0) is exactly such a line. So the SAB
    # must cross both row lines strictly, everywhere except the two capped
    # ends (there the unmarked cap already gives Poly2 0.8 um beyond SAB,
    # and the cap is where the contact lives). The x-overhang on the leg
    # sides (below) removes the lateral-leg-edge violations, which were the
    # bulk of the 454 before #517.
    #
    # The row heights come from _resistor_leg_plan's exact-nanometre
    # arithmetic and are generally NOT on the 0.005 um manufacturing grid
    # (#515's family -- por_comparator's y1 is e.g. 150.402), so a plain
    # 0.25 um row overhang would put new SAB vertices off-grid and mint
    # sab.ongrid.1 violations. Snap each row boundary outward to the next
    # 0.005 um grid point instead: the snap only ever *increases* the
    # overhang, so SB.10 stays inapplicable, and every SAB coordinate this
    # function emits stays on the grid. The bottom row sits at
    # DIVIDER_BASE_Y_UM (grid-exact), so its snap is a no-op; the top row is
    # the one that moves.
    nm = round(1.0 / DBU_UM)
    grid_nm = round(MFG_GRID_UM * nm)  # sab.ongrid.1's manufacturing-grid pitch
    y0_nm = round(y0 * nm)
    y1_nm = round(y1 * nm)
    sab_row_y0 = math.floor((y0_nm - round(overhang * nm)) / grid_nm) * grid_nm / nm
    sab_row_y1 = math.ceil((y1_nm + round(overhang * nm)) / grid_nm) * grid_nm / nm

    for i in range(legs):
        lx0 = x0 + i * pitch
        lx1 = lx0 + leg_w
        first, last = i == 0, i == legs - 1
        leg_top = last_top if last else y1
        leg_bottom = bottom if first else y0
        b.box(POLY2, lx0, leg_bottom, lx1, leg_top)
        mark_y0 = y0 + DIVIDER_CAP_UM if first else y0
        mark_y1 = body_top - DIVIDER_CAP_UM if last else y1
        # The marked body: where the recognised resistor is, so where the
        # extracted L/W/R come from. RES_MK ends on the Pplus edge.
        b.box(RES_MK, lx0, mark_y0, lx1, mark_y1)
        if not hres:
            b.box(DIVIDER_RESISTOR_MK, lx0, mark_y0, lx1, mark_y1)
        # SAB strictly wider than the other marker layers in x (#517), and
        # beyond both row lines it touches (see the row block above) -- but
        # never over a cap, except for the HRES.10 0.1 um the p+ head runs
        # under it: the cap's unmarked poly is the device terminal, and the
        # contact keeps its clearance to SAB (asserted above).
        sab_y0 = mark_y0 - ov if first else sab_row_y0
        sab_y1 = mark_y1 + ov if last else sab_row_y1
        assert sab_y0 <= mark_y0 and sab_y1 >= mark_y1
        assert lx0 - overhang < lx0 and lx1 < lx1 + overhang
        b.box(SAB, lx0 - overhang, sab_y0, lx1 + overhang, sab_y1)
        # The p+ head at each open end: Pplus from the Poly2 end to the
        # body's end, so it covers the full leg width there (the body's end
        # is then one straight edge for HRES.12a) and overlaps the SAB by
        # exactly ov.
        if hres and first:
            b.box(PPLUS, lx0, leg_bottom, lx1, mark_y0)
        if hres and last:
            b.box(PPLUS, lx0, mark_y1, lx1, leg_top)

    for i in range(legs - 1):
        lx0 = x0 + i * pitch
        gx0, gx1 = lx0 + leg_w, lx0 + pitch
        gy0, gy1 = (y1 - leg_w, y1) if i % 2 == 0 else (y0, y0 + leg_w)
        b.box(POLY2, gx0, gy0, gx1, gy1)
        b.box(RES_MK, gx0, gy0, gx1, gy1)
        if not hres:
            b.box(DIVIDER_RESISTOR_MK, gx0, gy0, gx1, gy1)
        # Same x-overhang as the legs, and out past BOTH of the turn's own
        # row lines: a turn's top and bottom Poly2 edges are exposed
        # field-facing boundary, and a SAB edge sitting on either line
        # measures 0.000 um -- the x-only variant left one pair per turn row
        # edge (224 on por_comparator), crossing only the outer line left
        # the inner ones (112). The inner-line overhang snaps outward to the
        # 0.005 um grid like the rows above, for the same reason: the row
        # heights are nm-exact, not grid-exact. Outward is free -- no other
        # SAB lies beyond a turn's outer edge, and the caps/contacts sit
        # inside the legs, x-clear of it. (_r_segment() grows SAB past its
        # poly on all four sides for the same reason -- SB.10 has no edge
        # left to measure.)
        assert gx0 - overhang < gx0 and gx1 < gx1 + overhang
        gy0_nm, gy1_nm = round(gy0 * nm), round(gy1 * nm)
        if i % 2 == 0:
            turn_y0 = (
                math.floor((gy0_nm - round(overhang * nm)) / grid_nm) * grid_nm / nm
            )
            turn_y1 = sab_row_y1
        else:
            turn_y0 = sab_row_y0
            turn_y1 = (
                math.ceil((gy1_nm + round(overhang * nm)) / grid_nm) * grid_nm / nm
            )
        b.box(SAB, gx0 - overhang, turn_y0, gx1 + overhang, turn_y1)

    def terminal(cy0: float, cy1: float, cx: float) -> tuple[float, float]:
        mid = (cy0 + cy1) / 2.0
        b.box(METAL1, cx - leg_w / 2.0, cy0, cx + leg_w / 2.0, cy1)
        b.contact(cx, mid)
        return (cx, mid)

    # Each terminal is the centre of its head: the contact keeps 0.24 um to
    # the SAB and 0.34 um of Pplus to the Poly2 end (asserted above).
    a_point = terminal(bottom, y0 + DIVIDER_CAP_UM, x0 + leg_w / 2.0)
    b_point = terminal(body_top - DIVIDER_CAP_UM, last_top, x1 - leg_w / 2.0)

    # HRES.4: the high-rho implant covers the whole Poly2 island by
    # HRES_RESISTOR_OVERLAP_UM. One rectangle: no notch narrow enough for
    # HRES.1's 0.4 um RESISTOR-to-RESISTOR space can form between the legs.
    if hres:
        b.box(
            DIVIDER_RESISTOR_MK,
            x0 - HRES_RESISTOR_OVERLAP_UM,
            bottom - HRES_RESISTOR_OVERLAP_UM,
            x1 + HRES_RESISTOR_OVERLAP_UM,
            last_top + HRES_RESISTOR_OVERLAP_UM,
        )

    return {"a": a_point, "b": b_point, "x0": x0, "y0": bottom, "x1": x1, "y1": last_top}


def por_comparator(b: CellBuilder, *, hres: bool = True) -> None:
    """``por_comparator`` (``design/por_comparator.sch``): 18 MOS devices plus
    the 3-segment sense divider, all drawn and all in the compare (#91).

    **The sense divider is now drawn for real.** ``XRTOP``/``XRBOT``/``XRHYS``
    are ``ppolyf_u_3k`` poly resistors in the schematic. ``klt 0.1.0``'s
    extraction deck recognises a drawn, RES_MK/SAB-marked poly resistor as a
    real two-terminal device (klayout-tools#219/#222) -- but only two flavours
    of gf180mcu's high-sheet-rho poly family are wired: the base ``ppolyf_u``
    (350 ohm/sq) and the PDK's own default ``ppolyf_u_1k`` (1000 ohm/sq,
    klayout-tools#299). ``_2k``/``_3k`` remain **deliberately unmodelled**
    (#299's "Non-goals": all three flavours are the *same* drawn geometry,
    selected only by a build-time ``POLY_RES`` option no drawn layer
    distinguishes, so wiring one is the PDK's own default, not a guess).
    Filed as a fresh friction issue since the design now actually needs the
    ``_3k`` flavour: klayout-tools#323.

    So each segment is drawn with ``RES_MK``/``SAB``/``Resistor(62,0))`` --
    exactly what a real ``ppolyf_u_3k`` resistor's geometry would carry too,
    since the three flavours are geometrically identical -- and extracts as
    the deck's ``ppolyf_u_1k`` class. ``layout/lvs_reference.py``'s
    ``RESISTOR_CLASS`` therefore compares each segment's *drawn* W/L against
    the deck's modelled 1000 ohm/sq, not the schematic's 3000 ohm/sq: a
    **documented, deliberate fidelity loss**, in the same spirit as the
    NMOS/PMOS body-net rewrites below. It is still a meaningful check for
    *this* divider specifically: all three segments are the same poly flavour
    and width, so the sheet-rho substitution is a common factor across all
    three -- the check still proves each segment's drawn length (so its
    resistance *ratio* against the other two, which is what the hysteresis
    ratio actually depends on -- design/por_comparator.md, "Why the
    hysteresis is a resistor ratio") is exactly what the schematic asks for.
    What it does not prove is the *absolute* resistance at the schematic's
    true 3000 ohm/sq corner; that remains ``sim/``'s claim, unchanged.

    Each segment folds into a roughly-square zig-zag serpentine
    (:func:`_resistor_leg_plan`/:func:`_resistor_string`) whose drawn body
    AREA reconstructs the schematic's own ``r_length`` exactly (to
    floating-point noise, not merely approximately -- the two functions'
    docstrings explain why that identity is load-bearing for LVS, not
    cosmetic), so no dimension here is retyped from the golden netlist.

    **The BIAS_OKB inverter is instanced, not re-drawn.** ``MENP``/``MENN``
    already exist as ``por_comparator_bias_okb_inv`` (#16's proof cell, DRC- and
    LVS-clean in its own right), so this cell places one instance of it rather
    than a second copy of the same two devices. Its ``BIAS_OKB`` Metal1 label
    comes along with it and names that net in the flattened parent, which is
    why ``BIAS_OKB`` is a pin of this cell and not an internal node (see
    ``layout/lvs_reference.py``'s manifest entry).

    **Matching plan** -- ``layout/floorplan.md`` rank 4, followed as
    floorplanned, i.e. **standard practice, not common-centroid**, because
    #15's MC record measures the ratified threshold rows passing at 100 % yield
    regardless of the comparator's own offset:

    * ``XMINA``/``XMINB`` are adjacent, same orientation, identical drawn
      geometry, in the same substrate context, with no finger splitting and no
      interleaving. Their gate nets (``SNS``/``VREF``) sit on adjacent routing
      tracks and their drain nets (``NA``/``CMPO``) on the next adjacent pair,
      so the two halves' routing differs by one 0.8 um track pitch.
    * The sense divider keeps ``W = 2 um`` (the floorplan's explicit
      conclusion; nothing here narrows it) with same-flavor, same-width legs
      and ordinary serpentine folding for area -- exactly what
      :func:`_resistor_leg_plan`'s fold is computed from. No end-of-string
      dummy legs are drawn (a layout-quality nicety, not a tool limit or an
      LVS requirement -- unlike #295's MOS matched-pair dummies, a resistor
      leg needs no contact to serve its process-matching purpose, so this is
      simply out of scope for this bring-up pass).
    * The load mirror ``XMLA``/``XMLB`` gets the same ordinary matched-pair
      practice (adjacent, same orientation, one well) although the floorplan
      names no plan for it.

    **Structure** -- same two-layer scheme as ``bias_core``: horizontal Poly2
    tracks, vertical Metal1 risers, Metal1-only by necessity (the extraction
    deck still declares one metal level at ``klt 0.1.0``)::

        +--- guard ring: COMP + Metal1, VSS-tied, continuous, contacts 1um ----+
        |  VDD rail (Metal1)                                                   |
        |  ..... routing channel: one Poly2 track per signal net .....         |
        |  [ PMOS row, one Nwell ]  [ NMOS row ]  [inv] [ 3 folded resistors ] |
        |  Nwell tie strap (COMP in Nwell -> VDD)                              |
        |  VSS rail (Metal1) over a p-substrate tap strap (COMP)               |
        +----------------------------------------------------------------------+

    Each cell in this file owns its own placement pass rather than sharing one
    emitter: a committed ``.gds`` is recorded evidence with its own DRC/LVS
    reports, and a shared emitter would mean a tweak aimed at one cell silently
    re-streams the other and invalidates reports nobody re-ran.
    """
    devices = _golden_devices("por_comparator.spice", "por_comparator")

    # --- placement pass: fix every device's x, then derive the frame -------
    tiles = _place_tiles(devices, (POR_COMPARATOR_PMOS, POR_COMPARATOR_NMOS))

    pmos = [tile for tile in tiles if tile["group"] == 0]
    p_x0 = pmos[0]["x0"]
    p_x1 = _tile_x1(pmos[-1])
    row_x1 = _tile_x1(tiles[-1])
    max_w = max(tile["w"] for tile in tiles)
    max_pw = max(tile["w"] for tile in pmos)

    channel_y0 = max_w + 3.0
    track_y = {
        net: channel_y0 + index * TRACK_PITCH_UM
        for index, net in enumerate(POR_COMPARATOR_TRACKS)
    }
    vdd_y0 = channel_y0 + len(POR_COMPARATOR_TRACKS) * TRACK_PITCH_UM + 1.5
    vdd_y1 = vdd_y0 + 1.2
    vss_y0, vss_y1 = -5.2, -4.2

    # The instanced BIAS_OKB inverter sits on the row's own baseline, clear of
    # the routing channel: its own Poly2 gate strip tops out at y = 5.3, well
    # below the lowest track, so no track can touch it.
    inv_x, inv_y = row_x1 + 6.0, 0.0
    inv_x1 = inv_x + 2.4  # its Nwell's right edge

    # --- sense divider: 3 independently-folded, RES_MK/SAB/Resistor(62,0)
    # marked poly resistors (#91), side by side starting past the inverter.
    div_leg_w, div_lengths = _divider_resistor_lengths()
    div_terms: dict[str, dict] = {}
    cursor_x = inv_x1 + 6.0
    for name in POR_DIVIDER_RESISTORS:
        legs, leg_len, tail_extra = _resistor_leg_plan(div_lengths[name], div_leg_w)
        div_terms[name] = _resistor_string(
            b,
            cursor_x,
            DIVIDER_BASE_Y_UM,
            leg_w=div_leg_w,
            legs=legs,
            leg_len=leg_len,
            tail_extra=tail_extra,
            hres=hres,
        )
        cursor_x = div_terms[name]["x1"] + DIVIDER_STRING_GAP_UM
    div_x1 = max(term["x1"] for term in div_terms.values())
    div_y1 = max(term["y1"] for term in div_terms.values())

    clear = GUARD_RING_CLEAR_UM + GUARD_RING_W_UM
    gx0 = p_x0 - 1.0 - clear
    # div_x1/div_y1 carry the divider's own exact-nanometre fractional
    # remainder (see _resistor_leg_plan); round the guard ring's outer edges
    # that derive from them up to the nearest 0.5 um (same snapping
    # convention the old reserved-footprint helper used) so the guard ring's
    # own `_span`-placed contacts land on round, DBU-safe centres.
    gx1 = math.ceil((div_x1 + clear) * 2.0) / 2.0
    gy0 = min(vss_y0, DIVIDER_BASE_Y_UM) - clear
    gy1 = math.ceil((max(vdd_y1, div_y1) + clear) * 2.0) / 2.0

    riser = _make_riser(b, vdd_y1, vss_y0, track_y)

    # --- devices -----------------------------------------------------------
    _draw_tiles(b, tiles, riser)

    # --- Poly2 routing channel ---------------------------------------------
    # Every track reaches only as far as the device row / inverter needs (the
    # default `row_x1 + 1.0` fallback below); SNS/SNSB deliberately do NOT
    # reach the divider on Poly2 -- see the Metal2 escape immediately after
    # this loop for why and what replaces it. The instanced inverter's two
    # nets still get their own short custom reach.
    #
    # SNS/SNSB do need an explicit reach even so: their track has to run
    # *past* the escape contact's centre, not stop on it. Both used to fall
    # back to `row_x1 + 1.0`, which is exactly `div_trunk_x0` -- the escape
    # contact's own centre x -- so the Poly2 covered only the contact's west
    # half and left its east half bare: two `poly2.enclosing.contact.1`
    # violations (CO.3), one per net, in a cell whose committed report claimed
    # clean (#102). `_poly2_landing_x1` sizes the overhang from the rule, so
    # the enclosure cannot silently go to zero again if the pitch moves.
    div_trunk_x0 = row_x1 + 1.0
    track_x1 = {
        "BIAS_OK": inv_x - 2.6,
        "BIAS_OKB": inv_x + 1.8,
        "SNS": _poly2_landing_x1(div_trunk_x0),
        "SNSB": _poly2_landing_x1(div_trunk_x0),
    }
    for net in POR_COMPARATOR_TRACKS:
        y = track_y[net]
        half_w = TRACK_W_UM / 2.0
        b.box(POLY2, p_x0 - 1.0, y - half_w, track_x1.get(net, row_x1 + 1.0), y + half_w)

    # --- SNS/SNSB: escape onto Metal2 before the divider, not through it ---
    # A Poly2 track spanning the whole divider width (the first cut at this)
    # physically crosses every leg-to-leg gap of all three folded resistor
    # strings, filling each gap with unmarked-but-touching Poly2 and bridging
    # every leg of a string to its neighbours -- a real short, and why
    # extraction saw each string as "one resistor shape" touched by dozens of
    # spurious contacts (#91 debugging). Two Metal1 vertical risers per net
    # (one per resistor terminal, drawn below in "sense divider wiring")
    # cannot be joined by a single Metal1 trunk either: the far terminal's
    # riser for one net and the near terminal's riser for the *other* net
    # both pass through the same track-height band at different x, and a
    # Metal1 trunk long enough to join its own two terminals would cross
    # them -- a same-layer short between SNS and SNSB. Metal2 has no such
    # conflict: nothing else in this cell draws on it, and crossing over a
    # Metal1 riser on a different layer with no via is not a connection.
    def _via1_pad(cx: float, cy: float) -> None:
        b.via(VIA1, cx, cy)
        _cap_pad(b, METAL2, cx, cy)

    for net in ("SNS", "SNSB"):
        y = track_y[net]
        # One contact just inside where the (now-short) Poly2 track ends -- the
        # track runs on to `_poly2_landing_x1(div_trunk_x0)` so this contact is
        # enclosed on all four sides (see the routing channel above) -- up
        # through a Metal1 landing pad and a Via1, onto Metal2.
        b.contact(div_trunk_x0, y)
        b.box(
            METAL1,
            div_trunk_x0 - RISER_W_UM / 2.0,
            y - RISER_W_UM / 2.0,
            div_trunk_x0 + RISER_W_UM / 2.0,
            y + RISER_W_UM / 2.0,
        )
        _via1_pad(div_trunk_x0, y)
        # The Metal2 trunk itself, all the way across the divider region.
        # Each resistor terminal's own Metal1 riser (below) meets it with its
        # own Via1, not by touching this trunk's Metal1 predecessor.
        _cap_wire(b, METAL2, div_trunk_x0, y, div_x1, y, width=TRACK_W_UM)

    # --- Nwell, and its tie strap ------------------------------------------
    # Carried up to the VDD rail clear of the first device's own risers.
    _draw_pmos_row_nwell_tie(b, p_x0, p_x1, max_pw, vdd_y1)
    _draw_pmos_row_tie_posts(b, pmos, vdd_y1)

    # --- the instanced BIAS_OKB inverter, and its four connections ----------
    b.instance("por_comparator_bias_okb_inv", por_comparator_bias_okb_inv, inv_x, inv_y)
    # VSS / VDD: straight down / up out of the sub-cell's own supply straps,
    # in the x window those straps share and the BIAS_OKB strap does not.
    b.box(METAL1, inv_x + 0.05, vss_y0, inv_x + 0.45, 0.75)
    b.box(METAL1, inv_x + 0.05, 3.75, inv_x + 0.45, vdd_y1)
    # BIAS_OKB: up the right-hand side, onto its own track.
    b.box(METAL1, inv_x + 1.2, 4.3, inv_x + 1.6, track_y["BIAS_OKB"] + 0.2)
    b.contact(inv_x + 1.4, track_y["BIAS_OKB"])
    # BIAS_OK: out to the left at the sub-cell's own gate-strap height (clear
    # of both supply straps in y), then up onto its track.
    b.box(METAL1, inv_x - 3.2, 1.8, inv_x - 0.5, 2.2)
    b.box(METAL1, inv_x - 3.2, 1.8, inv_x - 2.8, track_y["BIAS_OK"] + 0.2)
    b.contact(inv_x - 3.0, track_y["BIAS_OK"])

    # --- supply rails -------------------------------------------------------
    # Each rail reaches only as far as its own divider terminal needs (XRTOP's
    # VDD end / XRHYS's VSS end), NOT all the way to div_x1. A rail spanning
    # the full divider width would cross the *other* two nets' own SNS/SNSB
    # risers -- XRBOT's and XRHYS's far ("b") terminals are well above the
    # rails' own Y-band and travel down through it on their way to the
    # SNS/SNSB Metal2 trunk (see the Metal2 escape above) -- and a Metal1
    # rail is a real short wherever a Metal1 riser passes through its Y-band,
    # regardless of x. This was a real bug here (#91 debugging): both rails
    # used to reach div_x1 and shorted SNS and SNSB to VDD. Stopping each
    # rail just past its own terminal, and nowhere near x=378/434 (XRBOT's
    # and XRHYS's SNS/SNSB risers), removes the crossing entirely.
    b.box(METAL1, gx0 + 2.5, vdd_y0, div_terms["XRTOP"]["x1"] + 1.0, vdd_y1)
    b.box(METAL1, gx0 + 1.0, vss_y0, div_terms["XRHYS"]["a"][0] + 2.0, vss_y1)
    _draw_vss_substrate_tap(b, gx0, inv_x1 + 1.7, vss_y0, vss_y1)

    # --- guard ring: continuous, VSS-tied, contacted at 1 um ----------------
    # Tied to VSS by abutting the VSS rail's left end; no floating segment.
    # This cell sits on the always-on POR domain's side of the block-level
    # domain seam (layout/floorplan.md, "Guard-ring / isolation plan"), whose
    # correctness the deck cannot check -- klayout-tools#303.
    _draw_guard_ring(b, gx0, gy0, gx1, gy1)

    # --- sense divider wiring: VDD -[XRTOP]- SNS -[XRBOT]- SNSB -[XRHYS]- VSS
    # (design/netlist/por_comparator.spice's own node order for each card).
    # Each resistor's third (bulk) node needs no drawn connection at all: the
    # deck's bulk_to_substrate resistor extractor ties it to the same
    # synthetic substrate net every NMOS body already lands on (confirmed
    # directly against klt -- see layout/lvs_reference.py's RESISTOR_CLASS).
    divider_ends = {
        "XRTOP": ("SNS", "VDD"),
        "XRBOT": ("SNSB", "SNS"),
        "XRHYS": ("VSS", "SNSB"),
    }
    for name, (net_a, net_b) in divider_ends.items():
        for net, point in ((net_a, div_terms[name]["a"]), (net_b, div_terms[name]["b"])):
            cx, cy = point
            via_needed = net not in ("VDD", "VSS")
            if net == "VDD":
                y_to = vdd_y1
            elif net == "VSS":
                y_to = vss_y0
            else:
                y_to = track_y[net]
            y_lo, y_hi = sorted((cy, y_to))
            # A Via1 (not a Poly2 contact -- see the Metal2 escape above)
            # needs the riser's own Metal1 to extend slightly past the via,
            # same enclosure margin `riser()` uses for its Poly2 contacts.
            if via_needed:
                if y_to >= cy:
                    y_hi += 0.2
                else:
                    y_lo -= 0.2
            b.box(
                METAL1,
                cx - RISER_W_UM / 2.0,
                y_lo,
                cx + RISER_W_UM / 2.0,
                y_hi,
            )
            if via_needed:
                _via1_pad(cx, y_to)

    # --- pins ---------------------------------------------------------------
    b.label("VDD", row_x1, (vdd_y0 + vdd_y1) / 2.0)
    b.label("VSS", row_x1, (vss_y0 + vss_y1) / 2.0)
    by_name = {tile["name"]: tile for tile in tiles}
    for net, owner in POR_COMPARATOR_PIN_ON_DRAIN.items():
        tile = by_name[owner]
        x = tile["x0"] + 2 * SD_EXT_UM + tile["l"] - CONT_INSET_UM
        b.label(net, x, track_y[net])
    for net, owner in POR_COMPARATOR_PIN_ON_GATE.items():
        tile = by_name[owner]
        b.label(net, tile["x0"] + SD_EXT_UM + tile["l"] / 2.0, track_y[net])


# --------------------------------------------------------------------------- #
# temp_core -- the PTAT/CTAT sensing core (#71)
# --------------------------------------------------------------------------- #
#
# Construction: two device rows (NMOS below, PMOS in Nwell above) facing one
# Metal1 routing channel. Each net owns one horizontal Metal1 track in the
# channel; each device terminal reaches its track on a vertical **poly**
# crossunder with a contact at each end. That is the single-metal-level regime
# layout/floorplan.md commits to ("poly used as the crossunder layer where two
# Metal1 runs must cross") -- klt 0.1.0's gf180mcu extraction deck still
# declares Metal1 only.
#
# Every drawn MOS is one finger. Matched devices are drawn as N identical
# fingers placed on a uniform pitch in the floorplan's common-centroid order,
# with edge dummy fingers; the reference netlist splits the same schematic
# device into the same N parallel devices (see layout/lvs_reference.py's
# ``fingers``/``dummies`` manifest fields and layout/README.md).

_TRACK_Y0 = 3.0  # y of the lowest routing track
_TRACK_PITCH = 1.0
_TRACK_HALF = 0.16  # Metal1 track half-width (0.32 total >= Mn.1's 0.23)
_TRACK_LEFT = -3.0  # every track starts here, so labels share one pin column

_SD_EXT = 0.8  # active from its own edge to the gate edge
_POLY_OVERHANG = 0.3  # gate poly beyond the channel edge (Poly2 over field)
_POLY_HALF = 0.20  # half-width of a poly crossunder (0.40 >= CO.3 0.22+2*0.07)
_COL_HALF = 0.16  # half-width of a Metal1 source/drain column
_LANDING = 0.6  # comp edge -> the poly crossunder's landing contact
#: Metal1 drawn past the centre of the contact nearest each end of a
#: source/drain column. CO.6a asks 0.06 um of Metal1 beyond the end of a
#: contact on a line no wider than 0.34 um, and a column (0.32 um wide) is
#: such a line, so the least that clears it is the contact's 0.11 um
#: half-side plus 0.06 (0.17); the further 0.01 is margin, so 0.07 is drawn.
#: The 0.15 this replaces left 0.04 (#852).
_COL_PAST_CONTACT = 0.18
_SLOT_GAP = 0.5  # x gap between adjacent device slots
_WELL_MARGIN = 0.5  # Nwell beyond the comp it holds (>= DF.4d's 0.12)
_WELL_SPLIT = 2.0  # extra x gap between two differently-biased Nwells
#: Which net each drawn Nwell's own n+ tie strap (#532) carries it to. The
#: two wells hold differently-biased PMOS: ``NW1`` is the VDD-biased bulk of
#: the mirror/cascode/output population, while ``NW2`` holds only the rank-1
#: input pair, whose schematic bulk is the tail node ``NT`` (the pair's
#: sources sit there too). The drawn tie has to follow that bulk: a ``VDD``
#: tie would put the pair's body at a different potential from the one the
#: schematic was simulated with, and strapping both wells to one net would
#: short ``NT`` to ``VDD``. (It is not a junction-polarity argument: with the
#: well at ``VDD`` every p+ in it is reverse-biased; the ``NT`` tie is the
#: one that needs ``N1``/``N2`` to stay at or below ``NT``, which the
#: topology guarantees, including in disable where ``NT`` and ``N2`` are
#: pulled to ``VSS`` together.) The build-time guard below re-derives the
#: ``NW2`` entry from the row table itself, so a table edit that moves the
#: pair's source silently changes the well bias instead of the layout
#: following a stale constant.
_WELL_TIE_NETS = {"NW1": "VDD", "NW2": "NT"}
_CONTACT_PITCH = 1.0  # source/drain contact pitch along the channel width
_ROW_GAP = 3.0  # channel edge -> device row

#: One Metal1 track per net, in this order (bottom of the channel upward).
_TEMP_CORE_NETS = [
    "VSS",
    "VDD",
    "EN",
    "ENB",
    "IBIAS",
    "NBG",
    "PB",
    "PCAS",
    "NT",
    "NA",
    "NB",
    "N1",
    "N2",
    "PG",
    "M1D",
    "M2D",
    "M3D",
    "ND",
    "NR",
    "CTAT",
    "PTAT",
    "T5",
    "T4",
    "T3",
    "T2",
    "T1",
    "T0",
    # #93: the two nets the folded-in passives add. NC joins XR1's far end to
    # the eight XQ8 emitters; NZ joins XRZ's free end to the MiM cap XCC's top
    # plate, drawn and routed here since #259. Appended rather than inserted so
    # every track above keeps the y it already had.
    "NC",
    "NZ",
]


class _Channel:
    """The Metal1 routing channel: one horizontal track per net."""

    def __init__(self, builder: CellBuilder, nets: list[str]) -> None:
        self.b = builder
        self.nets = list(nets)
        self.track_y = {
            net: _TRACK_Y0 + index * _TRACK_PITCH for index, net in enumerate(self.nets)
        }
        self._reach = {net: _TRACK_LEFT for net in self.nets}

    @property
    def top(self) -> float:
        return _TRACK_Y0 + (len(self.nets) - 1) * _TRACK_PITCH

    def land(self, net: str, x_center: float) -> float:
        """Contact a poly crossunder onto ``net``'s track; return the track y."""
        y = self.track_y[net]
        self.b.contact(x_center, y)
        self._reach[net] = max(self._reach[net], x_center + 0.25)
        return y

    def land_via(self, net: str, x_center: float) -> float:
        """Land a Metal2 riser on ``net``'s track; return the track y.

        The passive field (#93) sits beyond the device rows and reaches the
        channel from above on Metal2 rather than on a poly crossunder. That is
        not a style choice: a poly run contacted at both ends is exactly the
        shape klayout-tools#288 flags as an unmodelled resistor body, so
        wiring the *resistors* in on poly would add noise to the one warning
        this cell is trying to read.
        """
        y = self.track_y[net]
        _m1_to_m2(self.b, x_center, y)
        self._reach[net] = max(self._reach[net], x_center + _VIA_PAD_HALF)
        return y

    def anchor(self, net: str, x_center: float) -> tuple[float, float]:
        """Reserve a point on ``net``'s track for a MiM plate route to land on.

        This cell's channel tracks are Metal1, so a plate route's last hop
        (:func:`_cap_descend`'s Via1, which draws its own pad on both levels)
        can land straight on one -- there is no Poly2 track to stub down to,
        which is what ``bias_core``'s :func:`_cap_track_anchor` exists for. All
        that is needed here is that the track's own Metal1 actually reaches the
        landing point, so this widens ``net``'s reach to cover it and hands
        back the ``(x, y)`` the route takes as its anchor. Draws nothing
        itself: the route owns every shape it lands.
        """
        self._reach[net] = max(self._reach[net], x_center + _VIA_PAD_HALF)
        return (x_center, self.track_y[net])

    def draw(self) -> None:
        for net in self.nets:
            y = self.track_y[net]
            self.b.box(METAL1, _TRACK_LEFT, y - _TRACK_HALF, self._reach[net], y + _TRACK_HALF)
            self.b.label(net, _TRACK_LEFT + 1.0, y)


def _mos_finger(
    b: CellBuilder,
    channel: _Channel,
    x: float,
    *,
    pmos: bool,
    length: float,
    width: float,
    drain: str,
    gate: str,
    source: str,
    row_y: float,
) -> float:
    """Draw one MOS finger at ``x``; return the slot width.

    ``row_y`` is the comp edge facing the channel (the NMOS row's comp sits
    below it, the PMOS row's above it). Source/drain/gate each leave the device
    on their own poly crossunder and land on their net's track.
    """
    sign = 1.0 if pmos else -1.0  # direction from the channel into the row

    gate_x0 = x + _SD_EXT
    gate_x1 = gate_x0 + length
    gate_xc = 0.5 * (gate_x0 + gate_x1)
    comp_x1 = gate_x1 + _SD_EXT

    def band(y0: float, y1: float) -> tuple[float, float]:
        """A (low, high) y pair for offsets measured into the row."""
        a, c = row_y + sign * y0, row_y + sign * y1
        return (a, c) if a <= c else (c, a)

    # --- active + gate ------------------------------------------------------
    comp_lo, comp_hi = band(0.0, width)
    b.box(COMP, x, comp_lo, comp_x1, comp_hi)
    # Source/drain implant off the row table's ``p``/``n`` column (#516).
    # Slots sit _SLOT_GAP (0.5 um) apart, so adjacent fingers' grown boxes
    # abut exactly and merge; a well split's _WELL_SPLIT (2.0 um) leaves them
    # 1.5 um apart, above ``pplus.space.1``/``nplus.space.1``'s 0.40 um.
    implant = PPLUS if pmos else NPLUS
    b.box(
        implant,
        x - IMPLANT_OVERHANG_UM,
        comp_lo - IMPLANT_OVERHANG_UM,
        comp_x1 + IMPLANT_OVERHANG_UM,
        comp_hi + IMPLANT_OVERHANG_UM,
    )
    bar_lo, bar_hi = band(-_POLY_OVERHANG, width + _POLY_OVERHANG)
    b.box(POLY2, gate_x0, bar_lo, gate_x1, bar_hi)

    # --- source / drain columns --------------------------------------------
    for terminal_xc, poly_xc, net in (
        (x + 0.25, x + 0.25, source),
        (gate_x1 + 0.55, gate_x1 + 0.55, drain),
    ):
        stop = width - 0.3
        offset = 0.3
        while offset <= stop + 1e-9:
            b.contact(terminal_xc, row_y + sign * offset)
            offset += _CONTACT_PITCH
        last = offset - _CONTACT_PITCH  # the contact drawn furthest into the row
        if width < 0.6:  # too narrow for the loop above: one centred contact
            last = width / 2.0
            b.contact(terminal_xc, row_y + sign * last)

        col_lo, col_hi = band(
            -(_LANDING + _COL_PAST_CONTACT),
            max(width - 0.15, last + _COL_PAST_CONTACT),
        )
        b.box(METAL1, terminal_xc - _COL_HALF, col_lo, terminal_xc + _COL_HALF, col_hi)

        track_y = channel.land(net, poly_xc)
        b.contact(poly_xc, row_y - sign * _LANDING)
        poly_end = track_y - sign * 0.18
        poly_start = row_y - sign * (_LANDING - 0.25)
        lo, hi = (min(poly_start, poly_end), max(poly_start, poly_end))
        b.box(POLY2, poly_xc - _POLY_HALF, lo, poly_xc + _POLY_HALF, hi)

    # --- gate crossunder ----------------------------------------------------
    gate_track = channel.land(gate, gate_xc)
    stub_far = gate_track - sign * 0.18
    stub_near = row_y
    lo, hi = (min(stub_far, stub_near), max(stub_far, stub_near))
    b.box(POLY2, gate_xc - _POLY_HALF, lo, gate_xc + _POLY_HALF, hi)

    return comp_x1 - x


#: The drawn device row, left to right. Each entry is
#: ``(row, length_um, width_um, drain, gate, source, well)``; ``well`` is
#: ``None`` for NMOS. ``"gap"`` entries open extra x for an Nwell split.
#:
#: Ordering is the floorplan's ranked matching plan, not the netlist's order:
#: rank 1's input pair (A-B-B-A) and load mirror (A-B-B-A) and rank 2's
#: cascoded mirror (1-2-3-3-2-1, each cascode finger abutting its own leg's
#: finger) are drawn as contiguous, uniformly pitched arrays with edge dummies.
_TEMP_CORE_ROW: list[tuple] = [
    # -- rank 1: amplifier input pair, common-centroid A-B-B-A in Nwell "NW2"
    ("p", 4.0, 16.0, "NT", "NT", "NT", "NW2"),  # edge dummy
    ("p", 4.0, 16.0, "N1", "NA", "NT", "NW2"),  # XMI1 finger A
    ("p", 4.0, 16.0, "N2", "NB", "NT", "NW2"),  # XMI2 finger B
    ("p", 4.0, 16.0, "N2", "NB", "NT", "NW2"),  # XMI2 finger B
    ("p", 4.0, 16.0, "N1", "NA", "NT", "NW2"),  # XMI1 finger A
    ("p", 4.0, 16.0, "NT", "NT", "NT", "NW2"),  # edge dummy
    ("gap",),
    # -- rank 1: tail device, adjacent to the pair (no centroid budget spent)
    ("p", 4.0, 20.0, "NT", "PB", "VDD", "NW1"),  # XMT
    # -- rank 1: load mirror, common-centroid A-B-B-A
    ("n", 8.0, 4.0, "VSS", "VSS", "VSS", None),  # edge dummy
    ("n", 8.0, 4.0, "N1", "N1", "VSS", None),  # XML1 finger A
    ("n", 8.0, 4.0, "N2", "N1", "VSS", None),  # XML2 finger B
    ("n", 8.0, 4.0, "N2", "N1", "VSS", None),  # XML2 finger B
    ("n", 8.0, 4.0, "N1", "N1", "VSS", None),  # XML1 finger A
    ("n", 8.0, 4.0, "VSS", "VSS", "VSS", None),  # edge dummy
    # -- rank 2: cascoded PMOS mirror, 1-2-3-3-2-1 with abutted cascodes
    ("p", 4.0, 4.0, "VDD", "VDD", "VDD", "NW1"),  # edge dummy
    ("p", 4.0, 4.0, "M1D", "PG", "VDD", "NW1"),  # XMP1 finger 1
    ("p", 1.0, 4.0, "NA", "PCAS", "M1D", "NW1"),  # XMPC1 finger 1
    ("p", 4.0, 4.0, "M2D", "PG", "VDD", "NW1"),  # XMP2 finger 2
    ("p", 1.0, 4.0, "NB", "PCAS", "M2D", "NW1"),  # XMPC2 finger 2
    ("p", 4.0, 4.0, "M3D", "PG", "VDD", "NW1"),  # XMP3 finger 3
    ("p", 1.0, 4.0, "PTAT", "PCAS", "M3D", "NW1"),  # XMPC3 finger 3
    ("p", 1.0, 4.0, "PTAT", "PCAS", "M3D", "NW1"),  # XMPC3 finger 3
    ("p", 4.0, 4.0, "M3D", "PG", "VDD", "NW1"),  # XMP3 finger 3
    ("p", 1.0, 4.0, "NB", "PCAS", "M2D", "NW1"),  # XMPC2 finger 2
    ("p", 4.0, 4.0, "M2D", "PG", "VDD", "NW1"),  # XMP2 finger 2
    ("p", 1.0, 4.0, "NA", "PCAS", "M1D", "NW1"),  # XMPC1 finger 1
    ("p", 4.0, 4.0, "M1D", "PG", "VDD", "NW1"),  # XMP1 finger 1
    ("p", 4.0, 4.0, "VDD", "VDD", "VDD", "NW1"),  # edge dummy
    # -- second stage + compensation (standard practice, per the floorplan)
    ("n", 8.0, 8.0, "PG", "N2", "VSS", None),  # XMS2N
    ("p", 4.0, 10.0, "PG", "PB", "VDD", "NW1"),  # XMS2P
    # -- bias mirror / enable network
    ("n", 2.0, 4.0, "IBIAS", "NBG", "VSS", None),  # XMBD
    ("n", 0.5, 2.0, "IBIAS", "EN", "NBG", None),  # XMPASS
    ("n", 0.5, 2.0, "NBG", "ENB", "VSS", None),  # XMDNB
    ("n", 2.0, 4.0, "PB", "NBG", "VSS", None),  # XMBN1
    ("p", 4.0, 10.0, "PB", "PB", "VDD", "NW1"),  # XMBP
    ("n", 2.0, 4.0, "PCAS", "NBG", "VSS", None),  # XMBN2
    ("p", 8.0, 1.0, "PCAS", "PCAS", "VDD", "NW1"),  # XMCB
    ("p", 0.5, 2.0, "ENB", "EN", "VDD", "NW1"),  # XMINVP
    ("n", 0.5, 1.0, "ENB", "EN", "VSS", None),  # XMINVN
    # -- startup detector
    ("p", 8.0, 1.0, "ND", "PB", "VDD", "NW1"),  # XMSU1
    ("n", 2.0, 2.0, "ND", "NR", "VSS", None),  # XMSU2
    ("n", 1.0, 4.0, "PG", "ND", "VSS", None),  # XMSU3
    ("p", 4.0, 1.0, "NR", "PG", "VDD", "NW1"),  # XMSU4
    ("n", 2.0, 2.0, "NR", "NR", "VSS", None),  # XMSU5
    # -- disable / reset clamps
    ("n", 0.5, 2.0, "ND", "ENB", "VSS", None),  # XMDND
    ("p", 0.5, 4.0, "PG", "EN", "VDD", "NW1"),  # XMENPG
    ("n", 1.0, 1.0, "PTAT", "ENB", "VSS", None),  # XMENPT
    ("n", 1.0, 1.0, "CTAT", "ENB", "VSS", None),  # XMENCT
    ("n", 1.0, 2.0, "N2", "ENB", "VSS", None),  # XMDN2
    ("n", 1.0, 2.0, "NT", "ENB", "VSS", None),  # XMDNT
    # -- rank 2: trim switches, placed symmetric left/right about the ladder
    ("n", 0.5, 32.0, "T5", "VDD", "T4", None),  # XSW5
    ("n", 0.5, 32.0, "T3", "VSS", "T2", None),  # XSW3
    ("n", 0.5, 32.0, "T1", "VSS", "T0", None),  # XSW1
    ("n", 0.5, 32.0, "T0", "VSS", "VSS", None),  # XSW0
    ("n", 0.5, 32.0, "T2", "VSS", "T1", None),  # XSW2
    ("n", 0.5, 32.0, "T4", "VSS", "T3", None),  # XSW4
]


def _assert_row_type_matches_netlist(entries: list[tuple], devices: dict) -> None:
    """Every drawn finger's row type must agree with the golden card's model.

    ``_TEMP_CORE_ROW`` is a hand-kept table: its ``p``/``n`` column decides
    which implant :func:`_mos_finger` draws, and nothing else in the flow
    ties that column back to the netlist the cell claims to implement. This
    assertion is the tie (#516): fingers are matched to golden cards by
    their (drain, gate, source) node triple -- the netlist's own device
    identity, which the row table copies verbatim -- and every triple must
    carry exactly one model class on both sides. A finger drawn on the wrong
    row (and so implanted with the wrong type) fails here, at build time.

    Entries whose three nets are all one net are edge dummies; no golden
    card can share a dummy's triple, and if one ever did, this refuses to
    guess rather than pass it.
    """
    expected: dict[tuple[str, str, str], set[str]] = {}
    for name, card in devices.items():
        drain, gate, source, _body = card["nodes"][:4]
        triple = (drain, gate, source)
        models = expected.setdefault(triple, set())
        models.add(card["model"])
        if len(models) != 1:
            raise AssertionError(
                f"golden cards share node triple {triple} with different "
                f"models ({sorted(models)}): the row table cannot be typed "
                "against it"
            )

    drawn: set[tuple[str, str, str]] = set()
    for entry in entries:
        if entry[0] == "gap":
            continue
        row, _length, _width, drain, gate, source, _well = entry
        triple = (drain, gate, source)
        if drain == gate == source:
            if triple in expected:
                raise AssertionError(
                    f"row-table dummy {triple} is also a golden card's node "
                    "triple; the type check cannot tell them apart"
                )
            continue
        models = expected.get(triple)
        if models is None:
            raise AssertionError(
                f"row-table finger {triple} matches no golden MOS card"
            )
        want = "pfet_03v3" if row == "p" else "nfet_03v3"
        if models != {want}:
            raise AssertionError(
                f"row-table finger {triple} is drawn on the {row!r} row "
                f"(expects {want}) but its golden card(s) are {sorted(models)}"
            )
        drawn.add(triple)

    unmatched = set(expected) - drawn
    if unmatched:
        raise AssertionError(
            f"golden MOS card(s) {sorted(unmatched)} are never matched by a "
            "row-table finger; their implant type is unchecked"
        )


def _assert_well_ties_follow_sources(entries: list[tuple], tie_nets: dict[str, str]) -> None:
    """Every drawn Nwell must be tied the way its own fingers' sources read.

    ``tie_nets`` (``_WELL_TIE_NETS``) is a hand-kept constant, while the row
    table decides where each finger's source actually lands, so the tie is
    re-derived from the table rather than trusted (#532). Two rules, each
    covering the direction the other cannot:

    * a well tied to any net other than ``VDD`` must have **all** of its
      fingers' sources on that one net -- its devices' schematic bulk;
    * a well whose fingers all share one non-``VDD`` source must be tied to
      that source, whatever the table says (#616). Until this rule a
      ``VDD`` entry was never checked, so ``NW2`` -- which holds only the
      rank-1 input pair, all of it sourcing the tail node ``NT`` -- could be
      re-tied to ``VDD`` and the build would pass.

    The second rule is deliberately not ``sources == {tie_net}`` for every
    well: ``NW1`` is a rail well holding cascodes whose sources sit on
    mirror drains, which ``VDD`` biases correctly. A single-source well is
    the one shape whose correct tie the table settles outright, so that is
    the one shape the second rule is asserted for.
    """
    for well, tie_net in tie_nets.items():
        sources = {
            entry[5] for entry in entries if entry[0] != "gap" and entry[6] == well
        }
        if tie_net != "VDD":
            assert sources == {tie_net}, (
                f"well {well} is tied to {tie_net!r} but its fingers' "
                f"sources are {sorted(sources)}: a non-VDD well bias must "
                "follow its devices' own sources (their schematic bulk), or "
                "the drawn tie changes the body bias the circuit was "
                "simulated with"
            )
        if len(sources) == 1 and sources != {"VDD"}:
            assert tie_net in sources, (
                f"well {well} is tied to {tie_net!r} but every one of its "
                f"fingers' sources is {sorted(sources)}: a well whose devices "
                "all share one non-VDD source must be tied to that source "
                "(their schematic bulk), or the drawn tie changes the body "
                "bias the circuit was simulated with"
            )


def temp_core(b: CellBuilder) -> None:
    """``temp_core`` -- one top cell holding every device the deck can model.

    Until #93 this stream carried **three** top cells: ``temp_core`` (the MOS
    network, the only one ``klt extract``/``klt lvs`` ran on) plus
    ``temp_core_r2_ladder`` and ``temp_core_pnp_array``, drawn as siblings so
    that ``klt drc`` -- which checks every top cell in a stream -- would still
    see them. That split existed for exactly one reason: the curated
    ``gf180mcu`` extraction deck had no resistor or bipolar device class, so a
    drawn poly resistor body extracted as ordinary interconnect and would have
    shorted its own two terminals, merging ``PTAT`` into ``VSS`` through the
    trim ladder.

    klayout-tools#222/#223 removed that reason: with ``SAB``/``RES_MK`` on a
    poly body the deck cuts it out of the connectivity graph and extracts a
    ``ppolyf_u``, and with ``DRC_BJT`` over an emitter it extracts a ``bjt``.
    The ladder and the array are therefore **drawn into this cell**, and the
    sibling top cells are gone -- a sibling is DRC-checked but never extracted
    or compared, so keeping the split would have kept 59 real devices
    permanently outside the only check that could answer for their wiring.

    Nothing stays out any more. The MiM cap ``XCC`` -- the last golden device
    this block did not draw -- is drawn and routed onto ``PG``/``NZ`` as of
    #259, executing
    ``spec/decision-records/DR-028-temp-core-xcc-draw-it.md``, so every device
    in ``design/netlist/temp_core.spice`` is in the compare and no post-layout
    netlist of this cell splices anything in ideal. See
    :func:`_temp_core_passives` and :func:`_temp_core_mim_cap`.
    """
    _temp_core_body(b)


def _temp_core_body(b: CellBuilder) -> None:
    """Everything ``temp_core`` draws, as a plain cell body.

    Split out for ``temp_por_top`` (#72), which instances *this* into the
    block-level assembly rather than calling :func:`temp_core` -- a cell body
    handed to :meth:`CellBuilder.instance` must not retarget the builder.
    """
    # The row table decides implant types from its own p/n column (#516);
    # tie it to the netlist before drawing anything from it.
    _assert_row_type_matches_netlist(
        _TEMP_CORE_ROW, _golden_devices("temp_core.spice", "temp_core")
    )
    channel = _Channel(b, _TEMP_CORE_NETS)
    nrow_y = 0.0
    prow_y = channel.top + _ROW_GAP

    x = 0.0
    wells: dict[str, list[tuple[float, float, float]]] = {}
    nspans: list[tuple[float, float, float]] = []
    for entry in _TEMP_CORE_ROW:
        if entry[0] == "gap":
            x += _WELL_SPLIT
            continue
        row, length, width, drain, gate, source, well = entry
        pmos = row == "p"
        slot = _mos_finger(
            b,
            channel,
            x,
            pmos=pmos,
            length=length,
            width=width,
            drain=drain,
            gate=gate,
            source=source,
            row_y=prow_y if pmos else nrow_y,
        )
        if pmos:
            wells.setdefault(well, []).append((x, x + slot, width))
        else:
            nspans.append((x, x + slot, width))
        x += slot + _SLOT_GAP

    # --- the taps and ties (#532) -------------------------------------------
    # The DRM caps every source/drain at 20 um from a body tie of its own
    # side (DF.14_LV on the field, DF.13_LV in an Nwell; the deck's
    # ``comp.tap_distance.*``). The row is 288 um long and ragged -- device
    # widths run 0.5..32 um -- so one strap at either end reaches nothing.
    # Each equal-depth run of fingers therefore gets a contacted tap strap at
    # its own row edge: p+ below the NMOS runs, n+ above the PMOS runs, each
    # tied to the supply its side carries. See :func:`_tap_strap` for the
    # strap geometry and :func:`_assert_tap_coverage` for the check that
    # holds both invariants at build time.
    drawn_wells = {
        entry[6] for entry in _TEMP_CORE_ROW if entry[0] != "gap" and entry[6]
    }
    assert set(_WELL_TIE_NETS) == drawn_wells, (
        f"_WELL_TIE_NETS covers {sorted(_WELL_TIE_NETS)} but the row table "
        f"draws wells {sorted(drawn_wells)}"
    )
    _assert_well_ties_follow_sources(_TEMP_CORE_ROW, _WELL_TIE_NETS)
    for rx0, rx1, rwidth in _equal_depth_runs(nspans):
        rect = _tap_strap(b, rx0, rx1, nrow_y - rwidth, above=False, implant=PPLUS)
        if _tap_depth_needs_post(rwidth):
            _tap_side_post(b, rect, nrow_y, above=False, implant=PPLUS)
        _tap_riser(b, channel, "VSS", rx0 + TAP_PITCH_UM, (rect[1] + rect[3]) / 2.0)

    for well, spans in wells.items():
        tie_net = _WELL_TIE_NETS[well]
        y1 = prow_y + max(span[2] for span in spans) + _WELL_MARGIN
        post_x1 = 0.0
        for rx0, rx1, rwidth in _equal_depth_runs(spans):
            rect = _tap_strap(
                b, rx0, rx1, prow_y + rwidth, above=True, implant=NPLUS
            )
            _tap_riser(b, channel, tie_net, rx0 + TAP_PITCH_UM, (rect[1] + rect[3]) / 2.0)
            if _tap_depth_needs_post(rwidth):
                # A run this deep is out of reach of one edge strap at its
                # far edge: the post puts a tie beside it.
                post_x1 = max(
                    post_x1,
                    _tap_side_post(b, rect, prow_y, above=True, implant=NPLUS),
                )
            # The tie strap rides above the well's own comp, so the well has
            # to clear the tallest run's strap, not just its comp.
            y1 = max(y1, rect[3] + _WELL_MARGIN)
        x0 = min(span[0] for span in spans) - _WELL_MARGIN
        x1 = max(max(span[1] for span in spans), post_x1) + _WELL_MARGIN
        b.box(NWELL, x0, prow_y - _WELL_MARGIN, x1, y1)

    _temp_core_passives(b, channel)
    channel.draw()


#: The passive field: the R2 gain ladder and the PNP centroid array, drawn
#: beyond the right end of the device rows and above the routing channel, so
#: every terminal reaches its own channel track by dropping straight down on
#: Metal2. Nothing here is placed by eye relative to the MOS rows: the field
#: starts clear of the widest drawn row and each structure's own extent is
#: derived below.
_FIELD_X0 = 300.0  # right of the device row (which ends at x = 288)
_FIELD_Y0 = 62.0  # above the PMOS row's Nwell (which tops out at 54.5)
_VIA_PAD_HALF = 0.25  # half-size of a Metal1/Metal2 via landing pad
_M2_HALF = 0.22  # half-width of a Metal2 wire (0.44 >= metal2.width.1's 0.28)

#: One drawn ``ppolyf_u`` segment. ``head`` is the unmarked, contacted poly at
#: each end -- the deck takes a resistor's terminals from ``body minus the
#: recognised segment``, so the head *is* the terminal. Exactly **one** contact
#: per head: a poly island touching contact at two or more separate points is
#: what klayout-tools#288's diagnostic reads as an unmodelled resistor body, so
#: a multi-contact head on a resistor the deck *does* model would be a false
#: positive in the one warning this cell needs to stay readable.
_R_PITCH = 3.0
_R_HEAD = 1.0
_R_DUMMY_LEGS = 2  # unmarked, uncontacted edge legs at each end of the bank

#: The marks of one segment, drawn to the DRM's p+ poly-resistor rules
#: (``PRES.*``, which the native deck runs on all 50 bodies; #851).
#:
#: ``PRES.5`` asks 0.3 um of Pplus beyond the Poly2 on every side, heads
#: included. ``PP.2`` (0.4 um minimum Pplus space) caps it there: neighbouring
#: legs' implants face each other across the ``_R_PITCH - width`` gap, so
#: ``gap - 2 * 0.3`` is exactly 0.4 um. The dummy legs take the same overlap,
#: so an edge body sees the implant its interior neighbours do.
_R_PPLUS_OVERLAP_UM = 0.3
#: ``PRES.6`` asks 0.28 um of SAB beyond the body in width. ``SB.2`` caps it
#: at 0.29 um, again across the ``_R_PITCH - width`` gap; the ``assert`` in
#: :func:`_r_segment` states that budget against :data:`SAB_SPACE_MIN_UM`.
#: It must stay strictly positive, for the reason on
#: :data:`SAB_OVERHANG_UM`: poly left uncovered by SAB is silicided and would
#: shunt the body in parallel.
_R_SAB_OVERLAP_UM = 0.28
#: ``PRES.7``: SAB to a contact on the resistor's Poly2, in um. The SAB ends
#: with the body (``PRES.9a``), so the head contact's clearance is
#: ``_R_HEAD / 2 - CONTACT_SIDE_UM / 2``; asserted at generator time like the
#: ``SB.2`` budget.
_R_SAB_CONTACT_SPACE_MIN_UM = 0.22

#: rank 3's ``pnp_10p00x10p00`` unit emitter, and the 5x5 grid that holds the
#: active 3x3 (``XQ1`` centre + ``XQ8A..H`` around it) inside a ring of
#: dummy unit cells. Every unit has the PDK well and ring geometry
#: (:func:`_pnp_shell`, #856); the pitch keeps neighbouring units' collector
#: implants 0.72 um apart (``PP.2`` asks 0.40) and their marks separate.
_Q_EMITTER = 10.0
_Q_PITCH = 14.0
_Q_GRID = 5
_Q_GAP = 25.0  # x between the resistor bank and the PNP array

#: Where the array's common tie leaves it for the ``VSS`` track: a Metal1
#: stub below the bottom row, running this far down from the emitter edge
#: and ending this far short of it (inside the bottom row's base band, which
#: it crosses the collector band to reach), this far in from the array's
#: right edge and carrying one Via1 at its lower end.
_Q_TIE_STUB_UM = 3.0
_Q_TIE_STUB_TOP_UM = 0.5
_Q_TIE_INSET_UM = 6.0

#: The MiM cap ``XCC`` (#259, executing DR-028): the lower-left corner of its
#: bottom plate. It sits in the band above the PMOS row's Nwell (which tops out
#: at y = 54.5) and left of the passive field's own x0, which is empty in this
#: cell and carries nothing from ``temp_por_top`` either -- that assembly's
#: Metal2 trunks are all below the domain seam and its Metal3 columns are all
#: in the left margin, so nothing this block draws above Metal1 crosses here
#: (the collision #264 hit at ``temp_por_top`` and not at the cell).
#:
#: Both plate routes drop straight down onto their own net's Metal1 track
#: (``PG`` at y = 16, ``NZ`` at y = 31) rather than reaching across the cell,
#: which is what fixes x: the block sits over an x both tracks already run to,
#: so drawing it lengthens neither.
_MIM_X0 = 200.0
_MIM_Y0 = _FIELD_Y0
#: How this cell's one MiM cap is drawn: name -> (columns, rows), the same
#: field ``por_output_chain``'s :data:`POC_MIM_ARRAYS` carries. ``XCC`` is
#: ``m=1``, so one plate; :func:`_mim_block` asserts that against the golden
#: netlist's own ``m=`` rather than trusting this table.
TEMP_CORE_MIM_ARRAYS = {"XCC": (1, 1)}
#: Centre of the ``Metal4`` escape island the top plate's second ``Via4`` lands
#: on (:func:`_cap_top_route`), below the plate rather than beside it: this
#: cell draws one plate, so the free band under it is the nearest place that is
#: :data:`MIM_SPACE_UM` clear of the bottom plate, and putting the island there
#: gives the two routes' Metal3 legs their own x's on the way down.
_MIM_ISLAND_XY = (210.0, 59.5)


def _m2_h(b: CellBuilder, x0: float, x1: float, y: float) -> None:
    _cap_wire(b, METAL2, x0, y, x1, y, width=_M2_HALF * 2.0)


def _m2_v(b: CellBuilder, x: float, y0: float, y1: float) -> None:
    _cap_wire(b, METAL2, x, y0, x, y1, width=_M2_HALF * 2.0)


def _m1_to_m2(b: CellBuilder, x: float, y: float) -> None:
    """One Via1 with its own landing pad on both levels."""
    _cap_via(b, VIA1, METAL1, METAL2, x, y, pad=_VIA_PAD_HALF * 2.0)


def _r_segment(b: CellBuilder, x: float, y: float, width: float, length: float) -> float:
    """One recognised ``ppolyf_u`` body with its two contacted heads.

    Returns the tile's total height. The marker layers overhang the poly in
    ``x`` so the recognised region (``Poly2 & RES_MK & Pplus & SAB``) is
    exactly ``width x length`` -- the extractor computes ``R = L / W * 350``
    from that region and nothing else, so the overhang is what makes the drawn
    resistance equal the one ``lvs_reference.py`` states.

    The marks are drawn to the DRM's p+ poly-resistor rules (#851), four of
    which the native deck reported on every body of this bank as it was
    drawn before:

    * ``PRES.5`` -- Pplus at least :data:`_R_PPLUS_OVERLAP_UM` beyond the
      Poly2 on every side, heads included;
    * ``PRES.6`` -- SAB at least :data:`_R_SAB_OVERLAP_UM` beyond the body in
      width. ``PRES.6`` sets this floor independently of the high-sheet
      :data:`SAB_OVERHANG_UM`, and ``SB.2`` caps it
      at 0.29 um across the ``_R_PITCH`` gap -- the ``assert`` below states
      that budget against :data:`SAB_SPACE_MIN_UM`, like the other two
      constructions do;
    * ``PRES.7`` -- SAB at least :data:`_R_SAB_CONTACT_SPACE_MIN_UM` from the
      head contacts. The SAB ends with the body, which leaves
      ``_R_HEAD / 2 - CONTACT_SIDE_UM / 2`` (0.39 um) to a contact;
    * ``PRES.9a`` -- SAB and RES_MK ends coincide, so the salicide-blocked
      length is the length RES_MK, and with it the extractor, sees. SAB
      ending 0.2 um past RES_MK made the drawn body 0.4 um shorter than the
      unsalicided poly. The two differ only in their ``x`` overhang, and
      neither has an edge inside the Poly2 that the other lacks.

    Any non-negative SAB ``x``-overhang leaves the recognised region bounded
    by Poly2 in ``x`` and by RES_MK in ``y``, so none of this moves the
    extracted ``L``/``W``.
    """
    # Both implants and SABs extend into the gap on each side.
    gap = _R_PITCH - width
    assert gap - 2 * _R_PPLUS_OVERLAP_UM >= IMPLANT_MIN_SPACE_UM, "PP.2 Pplus spacing"
    assert gap - 2 * _R_SAB_OVERLAP_UM >= SAB_SPACE_MIN_UM
    # PRES.7: the SAB ends with the body; a head contact is centred in the
    # half-head nearest it.
    assert _R_HEAD / 2.0 - CONTACT_SIDE_UM / 2.0 >= _R_SAB_CONTACT_SPACE_MIN_UM
    height = length + 2.0 * _R_HEAD
    body_y0, body_y1 = y + _R_HEAD, y + _R_HEAD + length
    b.box(POLY2, x, y, x + width, y + height)
    b.box(PPLUS, x - _R_PPLUS_OVERLAP_UM, y - _R_PPLUS_OVERLAP_UM,
          x + width + _R_PPLUS_OVERLAP_UM, y + height + _R_PPLUS_OVERLAP_UM)
    # PRES.9a: SAB and RES_MK share their ends.
    b.box(SAB, x - _R_SAB_OVERLAP_UM, body_y0,
          x + width + _R_SAB_OVERLAP_UM, body_y1)
    b.box(RES_MK, x - 0.3, body_y0, x + width + 0.3, body_y1)
    for end in (y + _R_HEAD / 2.0, y + height - _R_HEAD / 2.0):
        b.contact(x + width / 2.0, end)
        b.box(METAL1, x + 0.1, end - 0.4, x + width - 0.1, end + 0.4)
    return height


def _temp_core_passives(b: CellBuilder, channel: _Channel) -> None:
    """The R2 gain ladder, the PNP array and the MiM cap ``XCC``, drawn *into*
    ``temp_core`` (#93 for the first two, #259 for the cap).

    The ladder and the array used to be sibling top cells, DRC-checked but
    never extracted. They are here now because the curated deck grew the two
    device classes they need (klayout-tools#222/#223) and this repo owns the
    marker geometry that turns drawn poly and drawn diffusion into those
    devices.

    **``XCC`` is drawn here too, as of #259** -- executing
    ``spec/decision-records/DR-028-temp-core-xcc-draw-it.md``, which found both
    reasons recorded for leaving it out expired. One survives in weakened form
    and one is simply gone:

    * the deck still models exactly one MiM device,
      ``cap_mim_2f0_m4m5_noshield`` (bottom plate ``Metal4``, top plate
      ``FuseTop``), while this block's cap is the ``m3m4`` flavour the
      schematic names (klayout-tools#315). That substitution is real, but it is
      not a reason to single ``XCC`` out: ``lvs_reference.CAP_CLASS`` makes it
      for all four other golden MiM cards this block draws;
    * the claim that a recognised MiM's plate regions are **not** wired into
      the deck's contact/via/metal connectivity stack is **no longer true**.
      klayout-tools#314 is closed and the ``gf180mcu`` deck's
      ``CapacitorDevice`` now carries ``top_plate_via`` (``Via4``) /
      ``top_plate_via_metal`` (``Metal5``), so a *routed* MiM cap's plates
      reach the connectivity graph and can be compared against real schematic
      nets.

    So the plate is drawn *and routed*, not drawn floating: bottom plate onto
    ``PG`` and top plate onto ``NZ``, the two nodes
    ``design/netlist/temp_core.spice``'s own ``XCC`` card names, through the
    ``Via4``/``Metal5`` escape #264 established on this block's other four
    cards (:func:`_cap_bottom_route` / :func:`_cap_top_route`). ``XCC`` is the
    fifth instance of that pattern, and with it drawn nothing in this block's
    post-layout netlists is spliced in ideal any more.
    """
    right = _temp_core_resistor_bank(b, channel, _FIELD_X0, _FIELD_Y0)
    _temp_core_pnp_array(b, channel, right + _Q_GAP, _FIELD_Y0)
    _temp_core_mim_cap(b, channel)


def _temp_core_mim_cap(b: CellBuilder, channel: _Channel) -> None:
    """``XCC``, drawn from its golden card and routed onto ``PG``/``NZ``.

    Plate size comes out of ``design/netlist/temp_core.spice`` through
    :func:`_mim_block` (nothing is retyped, so a schematic edit that resizes
    the cap moves this geometry with it), and the two plate nets come out of
    the same card: ``klt`` registers a capacitor's ``P1``/bottom plate as its
    ``nodes[0]`` and its ``P2``/top plate as ``nodes[1]``, so ``XCC PG NZ`` is
    bottom = ``PG``, top = ``NZ``.

    Both routes land on this cell's own Metal1 channel tracks
    (:meth:`_Channel.anchor`) rather than on a Poly2 track, and each one's
    Metal3 leg drops at the x its anchor sits at, so the Metal2 hop
    :func:`_cap_descend` ends with is a single via pad rather than a run
    across the channel -- the passive field's own Metal2 risers are the only
    other Metal2 in the cell and they are 90 um to the right.
    """
    caps = _golden_caps("temp_core.spice", "temp_core")
    plates, _x1, _y1 = _mim_block(caps, TEMP_CORE_MIM_ARRAYS, _MIM_X0, _MIM_Y0)
    for _name, x, y, width, height in plates:
        _mim_cap(b, x, y, width, height)

    (_name, x, y, width, height), = plates
    cx, cy = x + width / 2.0, y + height / 2.0
    off = CAP_ROUTE_VIA_OFFSET_UM / 2.0
    bottom_net, top_net = caps["XCC"]["nodes"]
    _cap_bottom_route(b, (cx - off, cy), channel.anchor(bottom_net, cx - off))
    _cap_top_route(
        b,
        (cx + off, cy),
        channel.anchor(top_net, _MIM_ISLAND_XY[0]),
        _MIM_ISLAND_XY,
    )


def _temp_core_resistor_bank(
    b: CellBuilder, channel: _Channel, x0: float, y0: float
) -> float:
    """rank 2's gain-ratio bank: every ``ppolyf_u`` of the golden netlist,
    drawn at its own length, as a series string of straight segments.

    Straight, not serpentine, and that is forced: KLayout's resistor extractor
    solves ``L``/``W`` from the recognised body's own area and perimeter, so a
    folded body extracts a length its corners make wrong. A long resistor is
    therefore a *string* of straight bodies strapped end to end -- ordinary
    PDK resistor-array practice, and the same "describe the device the way the
    deck can see it" move ``lvs_reference.py``'s ``fingers`` field already
    makes for a matched MOS pair.

    The bank origin is snapped to the manufacturing grid first (#515): the
    uniform leg pitch is a grid multiple and every segment length
    ``lvs_reference.resistor_segments`` returns for the current netlist is
    one too, so a snapped origin is what puts every drawn vertex on-grid.

    Matching, per ``layout/floorplan.md`` rank 2: every segment of every
    resistor is the same drawn **width**, the same flavour, the same
    orientation and the same end geometry, on one uniform pitch, with unmarked
    dummy legs at both ends of the bank. Segment *lengths* differ between
    devices because the netlist's own values are not commensurate -- a
    uniform-length unit tile cannot build this ladder, and drawing one that
    pretends to would be the decorative array this bank replaces.
    """
    x0 = _snap(x0)
    y0 = _snap(y0)
    devices = lvsref.parse_passives(
        lvsref.subckt_body(
            (REPO_ROOT / "design" / "netlist" / "temp_core.spice").read_text(),
            "temp_core",
        )
    )
    order = lvsref.CELLS["temp_core"]["resistors"]
    width = lvsref.to_um(devices[order[0]]["params"]["r_width"])
    plan = []
    for name in order:
        device = devices[name]
        if lvsref.to_um(device["params"]["r_width"]) != width:
            raise SystemExit(f"{name}: the bank draws one width, not two")
        head, tail, _bulk = device["nodes"]
        plan.append((head, tail, lvsref.resistor_segments(
            lvsref.to_um(device["params"]["r_length"]),
            lvsref.resistor_fold("temp_core"),
        )))
    tallest = max(max(segments) for _h, _t, segments in plan)

    col = 0

    def leg_x(index: int) -> float:
        return x0 + index * _R_PITCH

    for index in range(_R_DUMMY_LEGS):
        # Unmarked and uncontacted: a *marked* dummy would extract as a real
        # ppolyf_u the golden netlist never asked for (klayout-tools#295's gap,
        # met here for resistors), and a contacted unmarked one would be
        # flagged by #288's diagnostic. Uncontacted poly is neither.
        b.box(POLY2, leg_x(index), y0, leg_x(index) + width, y0 + tallest + 2 * _R_HEAD)
        b.box(PPLUS, leg_x(index) - _R_PPLUS_OVERLAP_UM, y0 - _R_PPLUS_OVERLAP_UM,
              leg_x(index) + width + _R_PPLUS_OVERLAP_UM,
              y0 + tallest + 2 * _R_HEAD + _R_PPLUS_OVERLAP_UM)
        col += 1

    for head, tail, segments in plan:
        first = col
        for length in segments:
            _r_segment(b, leg_x(col), y0, width, length)
            col += 1
        last = col - 1
        # Alternating end straps: top between an even-indexed pair, bottom
        # between an odd-indexed pair. An even segment count therefore leaves
        # both free ends at the *bottom*, which is what lets both terminals
        # drop straight down to the channel without crossing the string.
        height = segments[0] + 2.0 * _R_HEAD
        for offset in range(len(segments) - 1):
            y = y0 + (height - _R_HEAD / 2.0 if offset % 2 == 0 else _R_HEAD / 2.0)
            left = leg_x(first + offset) + 0.1
            b.box(METAL1, left, y - 0.4, leg_x(first + offset + 1) + width - 0.1, y + 0.4)
        for net, column in ((head, first), (tail, last)):
            x = leg_x(column) + width / 2.0
            _m1_to_m2(b, x, y0 + _R_HEAD / 2.0)
            track_y = channel.land_via(net, x)
            _m2_v(b, x, track_y, y0 + _R_HEAD / 2.0)

    for index in range(_R_DUMMY_LEGS):
        b.box(POLY2, leg_x(col), y0, leg_x(col) + width, y0 + tallest + 2 * _R_HEAD)
        b.box(PPLUS, leg_x(col) - _R_PPLUS_OVERLAP_UM, y0 - _R_PPLUS_OVERLAP_UM,
              leg_x(col) + width + _R_PPLUS_OVERLAP_UM,
              y0 + tallest + 2 * _R_HEAD + _R_PPLUS_OVERLAP_UM)
        col += 1
        del index

    return leg_x(col - 1) + width


def _temp_core_pnp_array(b: CellBuilder, channel: _Channel, x0: float, y0: float) -> None:
    """rank 3's vertical-PNP centroid array: ``XQ1`` at the centre of the
    active 3x3, the eight ``XQ8`` units around it, and a dummy unit cell on
    the whole perimeter. Each unit, including the sixteen dummies, has its
    own Nwell, n+ base ring and p+ collector ring at the dimensions of
    ``pnp_10p00x10p00`` (:func:`_pnp_shell`, #856). Only the nine active
    units carry ``DRC_BJT`` and enter the extracted netlist.

    Only the nine active units are marked, and each mark covers exactly its
    own unit -- emitter, base ring, well and collector ring. That is what
    keeps the extraction matching the schematic: the deck derives a bipolar
    base as ``Nwell & DRC_BJT`` and an emitter as ``Comp &`` that base less
    every ``Nplus``, so one mark over the whole array would put the sixteen
    dummies into the netlist as sixteen devices no golden netlist asked for.

    The array's rings are one tie: a Metal1 strap between every two
    neighbouring units (:func:`_pnp_lattice`) joins all twenty-five base
    rings and collector rings -- every device is diode-connected, so both are
    ``VSS`` -- and one stub below the array carries the sheet down to the
    ``VSS`` track. ``DF.13_LV`` is met by construction, each emitter's own
    base ring being 0.32 um away, where #519's interior stripes once had to
    reach the centre unit across a shared well.
    """
    span = (_Q_GRID - 1) * _Q_PITCH + _Q_EMITTER
    active = range(1, _Q_GRID - 1)

    def cx(col: int) -> float:
        return x0 + col * _Q_PITCH + _Q_EMITTER / 2.0

    def cy(row: int) -> float:
        return y0 + row * _Q_PITCH + _Q_EMITTER / 2.0

    def lane(gap: int) -> float:
        """y of the Metal2 lane in the gap above row ``gap``."""
        return y0 + gap * _Q_PITCH + _Q_EMITTER + (_Q_PITCH - _Q_EMITTER) / 2.0

    for row in range(_Q_GRID):
        for col in range(_Q_GRID):
            x, y = x0 + col * _Q_PITCH, y0 + row * _Q_PITCH
            b.box(COMP, x, y, x + _Q_EMITTER, y + _Q_EMITTER)
            b.box(
                PPLUS,
                x - PNP_IMPLANT_EXTENSION_UM,
                y - PNP_IMPLANT_EXTENSION_UM,
                x + _Q_EMITTER + PNP_IMPLANT_EXTENSION_UM,
                y + _Q_EMITTER + PNP_IMPLANT_EXTENSION_UM,
            )
            steps = int(_Q_EMITTER - 1.0)
            for i in range(steps):
                for j in range(steps):
                    b.contact(x + 0.5 + i, y + 0.5 + j)
            b.box(METAL1, x + 0.2, y + 0.2, x + _Q_EMITTER - 0.2, y + _Q_EMITTER - 0.2)
            marked = row in active and col in active
            _pnp_shell(b, cx(col), cy(row), marked=marked)
            _pnp_tie(b, cx(col), cy(row))

    _pnp_lattice(
        b,
        [cx(col) for col in range(_Q_GRID)],
        [cy(row) for row in range(_Q_GRID)],
        {(col, row) for col in range(_Q_GRID) for row in range(_Q_GRID)},
    )

    # --- the eight XQ8 emitters, all on NC --------------------------------
    # Every wire below stays out of lane(2), which is XQ1's only way out of
    # the middle of the array; the two lanes NC does use are the ones just
    # outside the active block, joined by one column in the col3/col4 gap.
    low, high = lane(0), lane(_Q_GRID - 2)
    join_x = x0 + (_Q_GRID - 2) * _Q_PITCH + _Q_EMITTER + (_Q_PITCH - _Q_EMITTER) / 2.0
    nc_exit = x0 + span + 14.0
    _m2_h(b, cx(1), nc_exit, low)
    _m2_h(b, cx(1), join_x, high)
    _m2_v(b, join_x, low, high)
    for col in (1, _Q_GRID - 2):
        _m2_v(b, cx(col), low, cy(_Q_GRID - 3))  # rows 1 and 2 of this column
        _m2_v(b, cx(col), cy(_Q_GRID - 2), high)  # row 3
        for row in active:
            _m1_to_m2(b, cx(col), cy(row))
    _m2_v(b, cx(2), low, cy(1))
    _m2_v(b, cx(2), cy(_Q_GRID - 2), high)
    _m1_to_m2(b, cx(2), cy(1))
    _m1_to_m2(b, cx(2), cy(_Q_GRID - 2))
    nc_y = channel.land_via("NC", nc_exit)
    _m2_v(b, nc_exit, nc_y, low)

    # --- XQ1, the centre unit, out through lane(2) on its own -------------
    na_exit = x0 - _Q_GAP / 2.0
    _m1_to_m2(b, cx(2), cy(2))
    _m2_v(b, cx(2), cy(2), lane(2))
    _m2_h(b, na_exit, cx(2), lane(2))
    na_y = channel.land_via("NA", na_exit)
    _m2_v(b, na_exit, na_y, lane(2))

    # --- the whole tie down to VSS -----------------------------------------
    # A stub off the bottom row's collector band carries the rings' sheet
    # to one Via1, and Metal2 takes it from there to the VSS track. LVS
    # confirms the base tie (the deck resolves a drawn Nwell tap), and
    # `_assert_tap_coverage` checks every ring's contacts reach VSS.
    tie_x = x0 + span - _Q_TIE_INSET_UM
    tie_half = PNP_TIE_W_UM / 2.0
    b.box(
        METAL1,
        tie_x - tie_half,
        y0 - _Q_TIE_STUB_UM,
        tie_x + tie_half,
        y0 - _Q_TIE_STUB_TOP_UM,
    )
    _m1_to_m2(b, tie_x, y0 - _Q_TIE_STUB_UM)
    vss_y = channel.land_via("VSS", tie_x)
    _m2_v(b, tie_x, vss_y, y0 - _Q_TIE_STUB_UM)


# --------------------------------------------------------------------------- #
# temp_por_top -- the block-level assembly (#72)
# --------------------------------------------------------------------------- #
#
# Routing regime. layout/floorplan.md's "Routing / metal-level note" recorded
# that the installed klt 0.1.0's gf180mcu EXTRACTION_DECK declared
# ``metals=((34, 0),)`` -- Metal1 only -- and committed the floorplan to a
# single-metal regime "until the local klt install is upgraded past
# klayout-tools#238", with an explicit instruction to re-check before assuming
# the limit still applies. Re-checked for this cell:
#
#     $ klt --version
#     klt 0.1.0
#     >>> EXTRACTION_DECK.metals
#     ((34, 0), (36, 0), (42, 0), (46, 0), (81, 0))
#     >>> EXTRACTION_DECK.vias
#     ((35, 0), (38, 0), (40, 0), (41, 0))
#
# klayout-tools#238's full Metal1-Metal5 / Via1-Via4 stack **is** in the
# installed build, and the DRC deck carries metal2/metal3 width+space rules
# (they showed as `rules_skipped` before only because no stream drew those
# layers). The single-metal constraint is therefore lifted, and this assembly
# uses it: every sub-circuit below keeps its *signal* routing on Metal1, and
# only this cell routes a net between instances above it.
#
# Sub-cells do now draw above Metal1 for their own devices -- #93's Metal2
# risers in temp_core, and the Metal2-Metal5 MiM plate escapes of #264/#259 --
# so "this cell owns Metal2/Metal3" is a statement about *inter*-instance
# routing, not about which layers appear inside an instance. That distinction
# is load-bearing: `_TopRoutes.check()` below sees only this cell's own
# shapes, so a sub-cell's Metal2/Metal3 crossing one of this cell's trunks or
# risers is invisible to it *and* to per-cell DRC (an overlap between two
# unconnected nets breaks no width or spacing rule), and surfaces only as an
# LVS mismatch here. #264 hit exactly that; each sub-cell's own routing is
# therefore placed clear of this cell's trunks (all below TOP_SEAM_Y) and
# margin columns (all at negative x) by construction.
#
# That is not a convenience. Four independently laid-out cells plus rails have
# nets that must cross, and in a one-metal regime every crossing is either a
# poly crossunder (a resistor-shaped poly shape the deck absorbs into
# interconnect) or a break in a guard ring. Routing above Metal1 means **no
# guard ring in this cell has a single notch in it** -- the four columns that
# cross the domain-seam moat (IBIAS and RESETn/EN, plus the VSS and POR-domain
# VDD risers) cross *over* it on Metal3, short and direct, none of them drawn
# on the Metal1/COMP the moat itself is made of, so it stays unbroken end to
# end.
#
# Discipline, held by the build-time checks at the bottom of ``temp_por_top``
# rather than by convention: Metal2 runs horizontally, Metal3 vertically, one
# Metal2 trunk per crossing net at its own y, one Metal3 column per pin escape
# at its own x. Nothing in this cell is drawn on Metal1 except the two guard
# rings.

#: Where each sub-circuit's own origin lands in the assembled block:
#: ``temp_core`` alone on top (the temp-sensor domain), then the always-on POR
#: domain below the seam with ``bias_core`` at its seam-facing left edge and a
#: ``por_comparator`` / ``por_output_chain`` column at its right edge (#755).
#:
#: The POR domain is as wide as ``bias_core`` beside ``por_comparator`` and no
#: wider. ``por_output_chain`` (225.8 um wide, 106.4 tall) sits under the right
#: end of ``por_comparator`` (445.5 um wide), sharing ``bias_core``'s bottom
#: edge, in the 120.5 um ``por_comparator`` leaves below ``bias_core``'s top;
#: the three cells fill one 895.5 x 286.2 um band where they had filled a
#: 1145.8 um row. Every adjacency layout/floorplan.md's ranked plan asks for
#: survives -- ``temp_core`` alone above the seam, ``bias_core`` at the row's
#: seam-facing left edge, ``por_output_chain`` at the right edge beside
#: ``RESETn`` -- and the two cells' pins stay out of each other's way:
#: ``por_comparator``'s six sit at local x = 15.15 .. 72.6, far left of
#: ``por_output_chain``, whose ``RESETn`` / supply pins sit on its right side
#: (local x = 212.95), next to the pad. ``por_output_chain``'s ``dx`` is what
#: right-aligns the two cells: 450 + 439.75 - 220.05.
#:
#: ``por_comparator``'s ``dy`` tops it up with ``bias_core``:
#: -340 + 276.25 - 155.75 = -219.5. Before #755 it shared the row's ``dy`` and
#: ``por_output_chain`` stood in a third column at ``dx = 920`` -- a gap #97
#: widened from 820 when #91 grew ``por_comparator`` from a 313 um placeholder
#: to 445.0 um, pushing the perimeter out by the same +100 um.
TOP_PLACEMENT = (
    ("temp_core", "temp_por_top_temp_core", 0.0, 0.0),
    ("bias_core", "temp_por_top_bias_core", 0.0, -340.0),
    ("por_comparator", "temp_por_top_por_comparator", 450.0, -219.5),
    ("por_output_chain", "temp_por_top_por_output_chain", 669.7, -340.0),
)

#: Which pin of which instance each crossing net has to reach. Names are the
#: sub-circuit's own pin labels; ``temp_core``'s ``EN`` is the ratified
#: top-level ``RESETn`` (``design/netlist/temp_por_top.spice``:
#: ``xtemp VDD VSS IBIAS RESETn PTAT CTAT temp_core``).
TOP_NET_PINS = {
    "VDD": (
        ("temp_core", "VDD"),
        ("bias_core", "VDD"),
        ("por_comparator", "VDD"),
        ("por_output_chain", "VDD"),
    ),
    "VSS": (
        ("temp_core", "VSS"),
        ("bias_core", "VSS"),
        ("por_comparator", "VSS"),
        ("por_output_chain", "VSS"),
    ),
    "IBIAS": (
        ("temp_core", "IBIAS"),
        ("bias_core", "IBIAS"),
        ("por_comparator", "IBIAS"),
        ("por_output_chain", "IBIAS"),
    ),
    "VREF": (("bias_core", "VREF"), ("por_comparator", "VREF")),
    "BIAS_OK": (("bias_core", "BIAS_OK"), ("por_comparator", "BIAS_OK")),
    "POR_RAW": (("por_comparator", "POR_RAW"), ("por_output_chain", "POR_RAW")),
    "RESETn": (("por_output_chain", "RESETn"), ("temp_core", "EN")),
}

#: y of each crossing net's own horizontal Metal2 trunk, in the open band
#: between the POR row's bottom (-349.95) and the VSS rail. ``VSS`` has none:
#: its trunk *is* the bottom rail, which is also the guard-ring tie net
#: (``layout/floorplan.md`` -> "Pin placement").
TOP_TRUNK_Y = {
    "POR_RAW": -360.0,
    "BIAS_OK": -365.0,
    "RESETn": -370.0,
    "VREF": -375.0,
    "IBIAS": -380.0,
    "VDD": -385.0,
}

#: Left-margin Metal3 columns, clear in x of both domains and of the seam
#: moat's taps. ``temp_core``'s four crossing pins reach the POR domain and
#: the rails through here rather than through either domain's footprint. All
#: of these x's sit inside the moat's own x-span, so every column whose two
#: endpoints straddle :data:`TOP_SEAM_Y` -- ``VSS``, ``RESETn``, ``IBIAS``,
#: and the ``VDD_POR`` riser -- passes *over* the moat on Metal3 (``VDD``,
#: which reaches the top rail, is the one that does not). None is drawn on
#: Metal1/COMP, so none of them notches it.
#:
#: 18 um nearer ``temp_core``'s pin column than before #755 (x = -48 .. -64,
#: when the perimeter stood at -140): the jogs at the pins only have to reach
#: the columns, and the columns only have to clear the leftmost instance at
#: x = -5.75. ``_top_assert_leased`` holds that clearance to its lease.
TOP_MARGIN_X = {
    "VSS": -30.0,
    "VDD": -26.0,
    "RESETn": -22.0,
    "IBIAS": -18.0,
    "VDD_POR": -14.0,
}

#: Where the domain-seam moat is strapped down to the VSS rail. Three ties,
#: spread across its length: the moat is one continuous shape, so one tie is
#: electrically sufficient -- the other two exist so a single broken via
#: cannot silently float the whole seam (which no automated check in this flow
#: would catch; see ``layout/README.md`` -> "Known deck limits"). The left one
#: stands between the ring and the margin columns; the other two are 47+ um
#: from every escape column and clear of the Metal2/Metal3 the MiM escapes
#: draw in ``bias_core`` (x <= 295.65) and ``por_output_chain`` (x >= 663.95).
TOP_SEAM_TIE_X = (-34.0, 300.0, 620.0)

TOP_WIRE_W = 0.44  # Metal2/Metal3 route width (>= metal2/3.width.1's 0.28)
TOP_PAD_HALF = 0.22  # half-size of a Metal2/Metal3 via landing pad
TOP_ESCAPE_PITCH = 1.5  # minimum x between two Metal3 pin-escape columns
TOP_RING_W = 4.0  # guard-ring / moat COMP+Metal1 width
TOP_RAIL_HALF = 2.0  # half-height of the VDD rail
TOP_VSS_RAIL_HALF = 1.5  # half-height of the VSS rail (inside the ring)

#: The outer perimeter guard ring, and the VDD/VSS rails it frames. Every edge
#: here is read off what it encloses by :data:`TOP_LEASES` (#755): the top edge
#: is 8 um above the VDD rail, which clears ``temp_core``'s top; the bottom
#: edge is the ring's own width below the VSS rail, which runs along that
#: segment; the left edge carries the pad column and the five margin columns;
#: the right edge clears the POR domain by 16 um. Before #755 the same
#: rectangle was (-140, -540, 1194, 254), 1334 x 794 um: its right edge had
#: followed ``por_output_chain`` into a third column (+100 um, #97) and its
#: bottom edge sat 91 um below the last trunk for no reason any constant
#: records.
TOP_PERIM = (-44.0, -394.0, 910.0, 208.0)
TOP_RAIL_X0, TOP_RAIL_X1 = -38.0, 904.0
TOP_VDD_RAIL_Y = 194.0
TOP_VSS_RAIL_Y = -392.0

#: The domain-seam moat: one continuous VSS-tied p-substrate strip along the
#: full seam between the two domains, unbroken (see the module comment above
#: on why it needs no notch). ``TOP_SEAM_X0`` / ``TOP_SEAM_X1`` are the rails'
#: ends, so the moat stops 2 um short of the ring on either side, as it always
#: has.
TOP_SEAM_Y = -47.0
TOP_SEAM_X0, TOP_SEAM_X1 = -38.0, 904.0

#: ``PTAT``/``CTAT`` leave ``temp_core`` westward on their own Metal2 tracks
#: and stop here, just inside the perimeter ring's left segment.
TOP_LEFT_PAD_X = -36.0
#: ``RESETn``'s pad, just inside the perimeter ring's right segment: the end
#: of its own trunk, 8 um inside the rail edge as before #755.
TOP_RIGHT_PAD_X = 896.0

#: The floorplan's whitespace leases (#755), in um: ``(what is measured,
#: least, most)``. :func:`_top_assert_leased` measures each one on the placed
#: instances at build time and fails outside its band.
#:
#: The band is two-sided on purpose. The *upper* bound is what keeps this
#: floorplan compact: every edge here was once a hand-typed number that only
#: ever moved outward as a sub-cell grew (#97 pushed the perimeter +100 um to
#: keep ``por_output_chain``'s gap; the VSS rail ended up 91 um below the last
#: trunk), which is how 64 % of the footprint came to be empty. A change that
#: widens a gap past its lease has to re-derive the lease, in this table,
#: where a reviewer reads it next to the number. The *lower* bound is the
#: collision guard: a sub-cell that grows into a gap by a few microns is
#: fine, and one that outgrows the band fails here rather than as a DRC
#: violation three constants away.
#:
#: This is the tool gap filed as klayout-tools#8991: ``klt economy``'s
#: AREA-EFF bounds are whole-bbox (each edge's dead margin, utilization, the
#: largest empty region) and cannot hold one interior gap to its band. When
#: the tool can judge a named clearance, that is where these belong.
TOP_LEASES: tuple[tuple[str, float, float], ...] = (
    ("VDD rail above temp_core", 8.0, 16.0),
    ("VDD rail below the perimeter ring", 6.0, 10.0),
    ("domain-seam moat below temp_core", 8.0, 16.0),
    ("bias_core below the domain-seam moat", 8.0, 18.0),
    ("por_comparator below the domain-seam moat", 8.0, 18.0),
    ("por_comparator beside bias_core", 8.0, 18.0),
    ("por_output_chain below por_comparator", 8.0, 18.0),
    ("por_output_chain's right edge beside por_comparator's", -0.5, 0.5),
    ("temp_core short of the rail's right end", 0.0, 340.0),
    ("POR domain short of the rail's right end", 12.0, 20.0),
    ("rail's right end inside the perimeter ring", 1.5, 3.0),
    ("rail's left end inside the perimeter ring", 1.5, 3.0),
    ("leftmost instance clear of the rail's left end", 30.0, 40.0),
    ("POR row above the first trunk", 8.0, 14.0),
    ("last trunk above the VSS rail", 4.0, 10.0),
    ("VSS rail above the ring's bottom edge", 0.25, 1.5),
    ("ring's bottom segment above the VSS rail", 0.25, 1.5),
)

#: The ratified 5-pad pinout, in ``design/netlist/temp_por_top.spice``'s own
#: ``.subckt temp_por_top`` order. ``design/netlist.py --check`` asserts this
#: at the schematic level; ``layout/lvs_reference.py``'s ``temp_por_top``
#: manifest asserts the layout's extracted pin set against the same source.
TOP_PINOUT = ("VDD", "VSS", "PTAT", "CTAT", "RESETn")


class _TopRoutes:
    """Every rectangle ``temp_por_top`` draws itself, tagged with its net.

    Exists for the check at the end of :func:`temp_por_top`. Two same-layer
    rectangles on *different* nets that overlap are an electrical short that
    ``klt drc`` cannot see (two overlapping shapes merge into one legal
    polygon -- no width or spacing rule is broken) and that a reviewer reading
    a floorplan will not see either. In a cell whose whole job is to join four
    already-clean blocks, that is the failure mode worth a mechanical guard,
    so the guard is here and it raises.
    """

    #: layer -> (name, minimum spacing between different nets, um). Metal
    #: thresholds are the curated deck's own (``metal1.space.1`` 0.23,
    #: ``metal2.space.1`` and ``metal3.space.1`` 0.28). Via layers are checked
    #: for overlap only: spacing between different nets is the deck's own
    #: ``viaN.space.1`` rules' job (0.26 um), so this guard does not
    #: duplicate it.
    LIMITS = {
        METAL1: ("Metal1", 0.23),
        METAL2: ("Metal2", 0.28),
        METAL3: ("Metal3", 0.28),
        VIA1: ("Via1", 0.0),
        VIA2: ("Via2", 0.0),
    }

    def __init__(self, builder: CellBuilder, cell: str = "temp_por_top") -> None:
        self.b = builder
        self.cell = cell
        self.rects: list[tuple[tuple[int, int], str, tuple[float, ...]]] = []

    def box(self, spec, net: str, x0: float, y0: float, x1: float, y1: float) -> None:
        self.b.box(spec, x0, y0, x1, y1)
        if spec in self.LIMITS:
            self.rects.append((spec, net, (x0, y0, x1, y1)))

    def hwire(self, net: str, y: float, x0: float, x1: float, spec=METAL2) -> None:
        half = TOP_WIRE_W / 2.0
        # Snap the derived axis to the manufacturing grid (#515); the
        # half-width is a grid multiple, so both edges follow it onto the
        # grid with the width preserved.
        y = _snap(y)
        self.box(spec, net, min(x0, x1), y - half, max(x0, x1), y + half)

    def vwire(self, net: str, x: float, y0: float, y1: float, spec=METAL3) -> None:
        half = TOP_WIRE_W / 2.0
        x = _snap(x)  # see hwire
        self.box(spec, net, x - half, min(y0, y1), x + half, max(y0, y1))

    def pad(self, spec, net: str, x: float, y: float) -> None:
        x = _snap(x)
        y = _snap(y)
        h = TOP_PAD_HALF
        self.box(spec, net, x - h, y - h, x + h, y + h)

    def via1(self, net: str, x: float, y: float) -> None:
        """A Via1 onto an instance's own Metal1 pin strap, with its Metal2 pad.

        The Metal1 side is the sub-circuit's -- untouched, and already at
        least 0.30 um across at every pin label
        (:meth:`CellBuilder.labels_in`), so a 0.26 um via lands inside it.

        The centre is snapped to the manufacturing grid before either shape
        is drawn (#515): pin-label positions read back out of the instance
        stream are exact in DBU, not in general on the 5 nm grid. One snap
        keeps the via square and its landing pad concentric.
        """
        self.box(VIA1, net, *_via_square(x, y))
        self.pad(METAL2, net, x, y)

    def via2(self, net: str, x: float, y: float) -> None:
        """A Via2 with a landing pad on both of its levels."""
        self.box(VIA2, net, *_via_square(x, y))
        self.pad(METAL2, net, x, y)
        self.pad(METAL3, net, x, y)

    #: Which layers a via may bridge, bottom to top. Two rectangles on the
    #: same layer, or on two adjacent entries of this stack, are electrically
    #: one shape where they overlap.
    STACK = (METAL1, VIA1, METAL2, VIA2, METAL3)

    @staticmethod
    def _gap(a: tuple[float, ...], b: tuple[float, ...]) -> float:
        return max(max(a[0] - b[2], b[0] - a[2]), max(a[1] - b[3], b[1] - a[3]))

    def check(self) -> None:
        """Raise unless this cell's own shapes realise exactly its own nets.

        Three properties, all mechanical, none of them things ``klt drc`` or
        ``klt lvs`` can establish here:

        1. **No short.** Two same-layer rectangles on different nets never
           overlap, and never sit closer than the deck's own spacing rule.
           Overlap in particular is invisible to DRC -- two overlapping shapes
           merge into one perfectly legal polygon.
        2. **No via bridges two nets.** Following the via stack, every
           connected group of rectangles carries exactly one net name.
        3. **Every net is one piece.** Each net this cell draws forms exactly
           one connected group -- so the domain-seam moat and the perimeter
           ring are *continuous*, and *are* on ``VSS`` along with the bottom
           rail, rather than being a shape that merely looks like a ring in a
           plot. This is the guard-ring claim klayout-tools#303 records the
           deck cannot make (no tap or well-label layer, and no continuity
           check: a floating or broken ring compares clean), made here
           instead, at build time, from the geometry.
        """
        problems: list[str] = []
        for index, (spec, net, rect) in enumerate(self.rects):
            name, limit = self.LIMITS[spec]
            for other_spec, other_net, other in self.rects[index + 1 :]:
                if other_spec != spec or other_net == net:
                    continue
                gap = self._gap(rect, other)
                if gap < limit - 1e-9:
                    kind = "SHORT" if gap < 0 else f"spacing {gap:.3f} < {limit}"
                    problems.append(
                        f"{name} {kind}: {net} {rect} vs {other_net} {other}"
                    )

        parent = list(range(len(self.rects)))

        def find(node: int) -> int:
            while parent[node] != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            return node

        level = {spec: index for index, spec in enumerate(self.STACK)}
        for index, (spec, _net, rect) in enumerate(self.rects):
            for offset, (other_spec, _other_net, other) in enumerate(
                self.rects[index + 1 :]
            ):
                if abs(level[spec] - level[other_spec]) > 1:
                    continue
                if self._gap(rect, other) < -1e-9:
                    parent[find(index)] = find(index + 1 + offset)

        groups: dict[int, set[str]] = {}
        nets: dict[str, set[int]] = {}
        for index, (_spec, net, _rect) in enumerate(self.rects):
            root = find(index)
            groups.setdefault(root, set()).add(net)
            nets.setdefault(net, set()).add(root)
        for members in groups.values():
            if len(members) > 1:
                problems.append(
                    "one connected group carries more than one net: "
                    + ", ".join(sorted(members))
                )
        for net, roots in sorted(nets.items()):
            if len(roots) > 1:
                problems.append(
                    f"net {net} is drawn as {len(roots)} disconnected pieces"
                )

        if problems:
            raise AssertionError(
                f"{self.cell} routing does not realise its own nets:\n  "
                + "\n  ".join(problems[:20])
            )


def _top_escape_columns(pins: list[dict]) -> None:
    """Give each pin its own Metal3 column, as near its own x as possible.

    Two pins whose Metal3 escapes would overlap in y (``bias_core``'s ``VDD``
    and ``VSS`` labels share an x, as do ``por_output_chain``'s ``VDD``,
    ``VSS`` and ``RESETn``) get pushed apart in ``TOP_ESCAPE_PITCH`` steps.
    Deterministic: ``pins`` arrives in a fixed order and only ever moves right.
    """
    placed: list[tuple[float, float, float]] = []
    for pin in pins:
        low, high = sorted((pin["py"], pin["ty"]))
        x = pin["px"]
        while any(
            abs(x - other_x) < TOP_ESCAPE_PITCH - 1e-9
            and not (high < other_low - 1e-9 or low > other_high + 1e-9)
            for other_x, other_low, other_high in placed
        ):
            x += TOP_ESCAPE_PITCH
        placed.append((x, low, high))
        pin["xe"] = x


def _top_escape(
    routes: _TopRoutes, net: str, px: float, py: float, xe: float, ty: float
) -> None:
    """Route one instance pin onto its net's trunk.

    Metal1 pin strap -> Via1 -> Metal2 jog along the pin's own y out to the
    escape column -> Via2 -> Metal3 down (or up) the column -> Via2 onto the
    Metal2 trunk. This is the only shape this cell ever makes: everything that
    crosses between instances is one of these plus one horizontal trunk.
    """
    routes.via1(net, px, py)
    routes.hwire(net, py, px, xe)
    routes.via2(net, xe, py)
    routes.vwire(net, xe, py, ty)
    routes.via2(net, xe, ty)


def _top_guard_ring(routes: _TopRoutes, x0: float, y0: float, x1: float, y1: float) -> None:
    """A closed COMP+Metal1 p-substrate guard ring, contacted at 1 um.

    Asserts it actually closed. ``_TopRoutes.check``'s connectivity pass
    cannot do this one: a ring is redundant by construction, so a ring with a
    single break in one segment is still one connected shape and still lands
    on ``VSS``. What distinguishes the two is topology -- a closed ring is an
    annulus (one polygon with exactly one hole), a broken one is simply
    connected -- so that is what is checked. Nothing in ``klt``'s curated
    deck checks it: no tap or well-label layer, and no ring-continuity rule,
    so a broken *or* floating ring compares clean on both ``klt drc`` and
    ``klt lvs`` (filed generically as klayout-tools#303).
    """
    import klayout.db as kdb

    # Same construction as the sub-cells' rings (``_draw_guard_ring``), at
    # this cell's wider ring width; drawn through ``routes.box`` so the
    # Metal1 rectangles carry the ``VSS`` tag for ``_TopRoutes.check``. The
    # blanket and the contacts need no tag, so they go through the builder
    # the helper holds.
    segments = _draw_guard_ring(
        routes.b,
        x0,
        y0,
        x1,
        y1,
        width=TOP_RING_W,
        box=lambda spec, *rect: routes.box(spec, "VSS", *rect),
    )

    closed = kdb.Region()
    for rect in segments:
        closed.insert(kdb.DBox(*rect).to_itype(routes.b.layout.dbu))
    closed.merge()
    if closed.count() != 1 or closed.holes().count() != 1:
        raise AssertionError(
            f"guard ring ({x0}, {y0})-({x1}, {y1}) is not a closed annulus: "
            f"{closed.count()} polygon(s), {closed.holes().count()} hole(s)"
        )


def _top_clearances(placed: dict[str, object]) -> dict[str, float]:
    """The whitespace leases of :data:`TOP_LEASES`, measured in um.

    ``placed`` maps each sub-circuit's name to its placed bounding box
    (``left`` / ``bottom`` / ``right`` / ``top`` in DBU, as
    :func:`_placed_box` returns). Returns one value per lease, keyed by its
    name: a clearance edge to edge, positive while the two things are apart.
    Pure arithmetic on the constants, so it reads without ``klayout``.
    """
    um = DBU_UM
    left = {name: box.left * um for name, box in placed.items()}
    right = {name: box.right * um for name, box in placed.items()}
    bottom = {name: box.bottom * um for name, box in placed.items()}
    top = {name: box.top * um for name, box in placed.items()}
    x0, y0, x1, y1 = TOP_PERIM
    trunks = list(TOP_TRUNK_Y.values())
    por = [name for name in placed if name != "temp_core"]
    moat_top = TOP_SEAM_Y + TOP_RING_W / 2.0 + IMPLANT_OVERHANG_UM
    moat_bottom = TOP_SEAM_Y - TOP_RING_W / 2.0 - IMPLANT_OVERHANG_UM
    half = TOP_WIRE_W / 2.0
    return {
        "VDD rail above temp_core": TOP_VDD_RAIL_Y - TOP_RAIL_HALF - top["temp_core"],
        "VDD rail below the perimeter ring": (
            y1 - TOP_RING_W - (TOP_VDD_RAIL_Y + TOP_RAIL_HALF)
        ),
        "domain-seam moat below temp_core": bottom["temp_core"] - moat_top,
        "bias_core below the domain-seam moat": moat_bottom - top["bias_core"],
        "por_comparator below the domain-seam moat": moat_bottom - top["por_comparator"],
        "por_comparator beside bias_core": left["por_comparator"] - right["bias_core"],
        "por_output_chain below por_comparator": (
            bottom["por_comparator"] - top["por_output_chain"]
        ),
        "por_output_chain's right edge beside por_comparator's": (
            right["por_comparator"] - right["por_output_chain"]
        ),
        "temp_core short of the rail's right end": TOP_RAIL_X1 - right["temp_core"],
        "POR domain short of the rail's right end": TOP_RAIL_X1 - max(right[n] for n in por),
        "rail's right end inside the perimeter ring": x1 - TOP_RING_W - TOP_RAIL_X1,
        "rail's left end inside the perimeter ring": TOP_RAIL_X0 - (x0 + TOP_RING_W),
        "leftmost instance clear of the rail's left end": min(left.values()) - TOP_RAIL_X0,
        "POR row above the first trunk": min(bottom[n] for n in por) - (max(trunks) + half),
        "last trunk above the VSS rail": (
            (min(trunks) - half) - (TOP_VSS_RAIL_Y + TOP_VSS_RAIL_HALF)
        ),
        "VSS rail above the ring's bottom edge": TOP_VSS_RAIL_Y - TOP_VSS_RAIL_HALF - y0,
        "ring's bottom segment above the VSS rail": (
            (y0 + TOP_RING_W) - (TOP_VSS_RAIL_Y + TOP_VSS_RAIL_HALF)
        ),
    }


def _top_assert_leased(placed: dict[str, object]) -> None:
    """Fail unless every clearance of :data:`TOP_LEASES` is inside its band.

    The build-time half of the lease table: a gap that has grown past its
    lease, or closed to less than it, is named here with both numbers, at
    generator time, instead of showing up as footprint (``klt stats``) or as
    a DRC violation three constants away. See the table for why the band is
    two-sided.
    """
    measured = _top_clearances(placed)
    problems = []
    for name, least, most in TOP_LEASES:
        value = measured[name]
        if not least - 1e-9 <= value <= most + 1e-9:
            problems.append(f"{name}: {value:.3f} um, leased [{least:g}, {most:g}]")
    if problems:
        raise AssertionError(
            "temp_por_top's floorplan is outside its whitespace leases "
            "(TOP_LEASES):\n  " + "\n  ".join(problems)
        )


def _placed_box(b: CellBuilder, child, dx: float, dy: float):
    """``child``'s bounding box as placed at ``dx, dy``, in DBU."""
    return child.bbox().transformed(
        b._kdb.Trans(round(dx / DBU_UM), round(dy / DBU_UM))
    )


def temp_por_top(
    b: CellBuilder, routes_sink: list[_TopRoutes] | None = None
) -> None:
    """The block-level assembly (#72): the four sub-circuits, wired.

    ``routes_sink`` is an optional out-parameter for readers that need this
    cell's own wires tagged with their nets (``layout/area_breakdown.py``):
    the finished :class:`_TopRoutes` is appended to it after the build-time
    checks pass. A GDS stream carries no net names on its shapes, so this is
    the only place a net tag can be had without re-deriving the routing.

    Instances ``bias_core`` (#68), ``por_comparator`` (#69),
    ``por_output_chain`` (#70) and ``temp_core``'s MOS network (#71)
    with the resistor masks used by the committed PEX grid. The standalone
    bias and comparator cells use the #849 masks. The assembly adds:

    1. the two guard rings (domain-seam moat + outer perimeter),
    2. the ``VDD``/``VSS`` rails,
    3. one Metal2 trunk per net that crosses between instances,
    4. the ratified 5-pad pinout (:data:`TOP_PINOUT`).

    **Floorplan** (``layout/floorplan.md`` -> "Block-level floorplan sketch"),
    as realised in :data:`TOP_PLACEMENT`:

    - ``temp_core`` alone above the seam (the temp-sensor domain), its pin
      column facing the ``PTAT``/``CTAT`` pads on the left edge.
    - ``bias_core``, ``por_comparator``, ``por_output_chain`` below it (the
      always-on POR domain) in a band as wide as ``bias_core`` beside
      ``por_comparator`` (#755): ``bias_core`` at the domain's seam-facing
      left edge -- it is what both domains consume, so the two shared-net
      feedthroughs (``IBIAS`` up to ``temp_core``; ``IBIAS``/``VREF``/
      ``BIAS_OK`` rightward inside the POR domain) start there --
      ``por_comparator`` beside it, topped up with it, and
      ``por_output_chain`` under ``por_comparator``'s right end, at the right
      edge beside ``RESETn``. The ring, rails and moat hug that band:
      :data:`TOP_LEASES` names every clearance and :func:`_top_assert_leased`
      holds the placed instances to it, so the footprint cannot drift back
      out one sub-cell growth at a time.
    - ``VDD`` and ``VSS`` are full-width rails at the top and bottom. Each
      domain taps each rail on its own riser: ``temp_core`` through the left
      margin, the POR row through its own trunk. No domain's supply is
      daisy-chained through the other.
    - The domain-seam moat is one continuous, unbroken, VSS-tied strip along
      the whole seam. Four Metal3 columns in the left margin cross *over* it,
      all within the moat's own x-span: two signals (``IBIAS``, and
      ``RESETn``/``EN``) and two supplies (``VSS`` down to the bottom rail,
      and the POR domain's own ``VDD`` riser up to the top rail).
      ``temp_core``'s ``VDD`` tap is the only left-margin column that does not
      cross, since the top rail is on its own side of the seam. What matters
      for isolation is not the *count* of crossings but that none of them is
      drawn on Metal1/COMP, where the moat lives: every crossing is a Metal3
      wire passing over an unbroken ring, so the moat needs no notch anywhere
      -- which is what ``layout/floorplan.md``'s isolation plan asks for, and
      what the single-metal "one feedthrough through a notch" plan only
      approximated. ``IBIAS`` remains the only *bias* net the floorplan lets
      cross into the temp-sensor domain (``VREF``/``BIAS_OK`` stay
      POR-domain-internal).

    **DR-010's shared-``IBIAS`` contract at the layout level.**
    ``por_output_chain``'s ungated ``XMBD`` is what defines the shared
    ``IBIAS`` node's operating point (see the decision record, and #41's fix).
    Here ``IBIAS`` is one Metal2 trunk that every consumer taps from --
    ``bias_core``'s ``XMPIB`` source, ``por_comparator``'s ``XMBD``,
    ``por_output_chain``'s ``XMBD``, ``temp_core``'s ``XMBD`` -- with no
    series element, switch or gated segment anywhere on it, so no floorplan or
    routing choice here can let a disabled consumer clamp it: the layout
    reproduces the schematic's single shared node exactly, and the LVS compare
    against ``design/netlist/temp_por_top.spice`` is what holds it there.

    **What is checked and what is not.** ``bash layout/run_checks.sh
    temp_por_top`` gives DRC clean, LVS match on the drawn device set, and
    both negative controls detected. It does **not** check the guard rings: the
    curated ``gf180mcu`` deck has no tap or well-label layer, so a ring left
    floating, tied to the wrong net, or physically broken compares clean --
    both defects were built and confirmed clean, and the tool gap is filed
    generically as klayout-tools#303 (**not** #281, which is closed and whose
    resolution, #285's ``device.body_unverified`` warning, says nothing about
    a ring). Two things stand in for that here, and both are mechanical
    rather than a claim in prose: :func:`_top_guard_ring` cannot draw a gap
    (four overlapping rectangles, no gap parameter), and the block-time checks
    at the end of this function assert every Via1/Via2 lands inside metal on
    both sides and that no two different-net shapes this cell draws overlap.
    What remains a design-review claim is the same one every cell in this repo
    carries: that VSS is the right net to tie them to.

    Device coverage: this cell inherits every one of the four sub-circuits'
    drawn devices unchanged, extraction being flat -- ``temp_core``'s PNP
    array and R2 gain ladder (#93) and its MiM cap ``XCC`` (#259),
    ``por_output_chain``'s two MiM caps and its ``XMRLK`` release latch (#92,
    issue #56), ``por_comparator``'s sense divider (#91) and ``bias_core``'s
    PNPs/resistors/MiM caps (#90), reunited with the rest of this assembly by
    #97's floorplan re-derivation. Since #259 there is nothing left over: all
    239 golden devices of the four sub-circuits are drawn and in this compare
    (see ``layout/lvs_reference.py``'s ``temp_por_top`` manifest, and
    ``layout/README.md`` -> "Known deck limits" for what a clean compare here
    still does *not* prove).
    """
    routes = _TopRoutes(b)

    # --- the four sub-circuits, placed --------------------------------------
    # Remove both overrides together when measuring the #849 assembly.
    bodies = {
        "temp_core": _temp_core_body,
        "bias_core": partial(bias_core, hres=False),
        "por_comparator": partial(por_comparator, hres=False),
        "por_output_chain": por_output_chain,
    }
    anchors: dict[str, dict[str, tuple[float, float]]] = {}
    placed: dict[str, object] = {}
    for cell_name, inst_name, dx, dy in TOP_PLACEMENT:
        child = b.instance(inst_name, bodies[cell_name], dx, dy)
        placed[cell_name] = _placed_box(b, child, dx, dy)
        # A pin label is a point inside a Metal1 shape on that net. Where a
        # sub-circuit carries more than one label for a net (por_comparator's
        # VDD/VSS: one on its own rail, one inside the instanced BIAS_OKB
        # inverter), the first in sorted order is its own rail -- the strap
        # this assembly should land on, not the sub-instance's.
        anchors[cell_name] = {
            net: (points[0][0] + dx, points[0][1] + dy)
            for net, points in b.labels_in(child).items()
        }

    # --- pin escapes: Metal1 pin -> Metal2 pad -> Metal3 column -> trunk -----
    pins: list[dict] = []
    for net in sorted(TOP_NET_PINS):
        for cell_name, pin_name in TOP_NET_PINS[net]:
            px, py = anchors[cell_name][pin_name]
            if cell_name == "temp_core":
                # temp_core reaches everything through the left margin, on its
                # own y, so its escape column is fixed rather than allocated.
                continue
            pins.append(
                {
                    "net": net,
                    "cell": cell_name,
                    "px": px,
                    "py": py,
                    "ty": TOP_VSS_RAIL_Y if net == "VSS" else TOP_TRUNK_Y[net],
                }
            )
    _top_escape_columns(pins)

    trunk_x: dict[str, list[float]] = {net: [] for net in TOP_NET_PINS}
    for pin in pins:
        _top_escape(routes, pin["net"], pin["px"], pin["py"], pin["xe"], pin["ty"])
        trunk_x[pin["net"]].append(pin["xe"])

    # --- temp_core's own escapes, up the left margin ------------------------
    for net, pin_name in (
        ("VSS", "VSS"),
        ("VDD", "VDD"),
        ("RESETn", "EN"),
        ("IBIAS", "IBIAS"),
    ):
        px, py = anchors["temp_core"][pin_name]
        xe = TOP_MARGIN_X[net]
        if net == "VSS":
            ty = TOP_VSS_RAIL_Y
        elif net == "VDD":
            ty = TOP_VDD_RAIL_Y  # temp_core taps the top rail directly
        else:
            ty = TOP_TRUNK_Y[net]
        _top_escape(routes, net, px, py, xe, ty)
        if net not in ("VSS", "VDD"):
            trunk_x[net].append(xe)

    # --- the crossing nets' trunks -----------------------------------------
    for net, y in TOP_TRUNK_Y.items():
        xs = trunk_x[net]
        if net == "VDD":
            xs = xs + [TOP_MARGIN_X["VDD_POR"]]
        if net == "RESETn":
            xs = xs + [TOP_RIGHT_PAD_X]
        routes.hwire(net, y, min(xs), max(xs))

    # --- VDD / VSS: full-width top and bottom rails -------------------------
    routes.box(
        METAL2,
        "VDD",
        TOP_RAIL_X0,
        TOP_VDD_RAIL_Y - TOP_RAIL_HALF,
        TOP_RAIL_X1,
        TOP_VDD_RAIL_Y + TOP_RAIL_HALF,
    )
    routes.box(
        METAL2,
        "VSS",
        TOP_RAIL_X0,
        TOP_VSS_RAIL_Y - TOP_VSS_RAIL_HALF,
        TOP_RAIL_X1,
        TOP_VSS_RAIL_Y + TOP_VSS_RAIL_HALF,
    )
    # The POR domain's own VDD riser: rail -> trunk, in the left margin, not
    # through either domain's footprint.
    riser_x = TOP_MARGIN_X["VDD_POR"]
    routes.vwire("VDD", riser_x, TOP_TRUNK_Y["VDD"], TOP_VDD_RAIL_Y)
    for y in (TOP_TRUNK_Y["VDD"], TOP_VDD_RAIL_Y):
        routes.via2("VDD", riser_x, y)

    # --- guard rings: the outer perimeter, and the domain-seam moat ---------
    _top_guard_ring(routes, *TOP_PERIM)
    routes.box(
        COMP,
        "VSS",
        TOP_SEAM_X0,
        TOP_SEAM_Y - TOP_RING_W / 2.0,
        TOP_SEAM_X1,
        TOP_SEAM_Y + TOP_RING_W / 2.0,
    )
    routes.box(
        METAL1,
        "VSS",
        TOP_SEAM_X0,
        TOP_SEAM_Y - TOP_RING_W / 2.0,
        TOP_SEAM_X1,
        TOP_SEAM_Y + TOP_RING_W / 2.0,
    )
    # The moat is the always-on domain's p-substrate tie: p+ COMP (#516),
    # grown off the strip it is drawn from.
    b.blanket(
        PPLUS,
        [
            (
                TOP_SEAM_X0,
                TOP_SEAM_Y - TOP_RING_W / 2.0,
                TOP_SEAM_X1,
                TOP_SEAM_Y + TOP_RING_W / 2.0,
            )
        ],
        IMPLANT_OVERHANG_UM,
    )
    for x in _span(TOP_SEAM_X0 + 1.0, TOP_SEAM_X1 - 1.0, TAP_PITCH_UM):
        b.contact(x, TOP_SEAM_Y)

    # The perimeter ring is tied to VSS by the bottom rail running along its
    # own bottom segment on Metal2, stitched down at a regular pitch; the seam
    # moat is tied by three risers to the same rail. VSS is therefore the
    # guard-ring tie net by construction, exactly as layout/floorplan.md's pin
    # table says ("VSS ... also the guard-ring tie net").
    for x in _span(TOP_RAIL_X0 + 5.0, TOP_RAIL_X1 - 5.0, 25.0):
        routes.via1("VSS", x, TOP_VSS_RAIL_Y)
    for x in TOP_SEAM_TIE_X:
        routes.via1("VSS", x, TOP_SEAM_Y)
        routes.via2("VSS", x, TOP_SEAM_Y)
        routes.vwire("VSS", x, TOP_SEAM_Y, TOP_VSS_RAIL_Y)
        routes.via2("VSS", x, TOP_VSS_RAIL_Y)

    # --- the ratified 5-pad pinout -----------------------------------------
    # PTAT/CTAT leave temp_core westward on their own Metal2 tracks to the
    # left edge; RESETn's pad is the right end of its own trunk. VDD/VSS are
    # labelled on their rails. These five Metal2 labels are the *only* labels
    # drawn directly in this cell, which is what `top_cell_pins` turns into
    # exactly this pin set (klayout-tools#291) -- every sub-circuit's own
    # labels stay below the top cell and stay internal.
    for pad_net in ("CTAT", "PTAT"):
        px, py = anchors["temp_core"][pad_net]
        routes.via1(pad_net, px, py)
        routes.hwire(pad_net, py, TOP_LEFT_PAD_X, px)
        b.label(pad_net, TOP_LEFT_PAD_X + 1.0, py, METAL2_LABEL)
    b.label("RESETn", TOP_RIGHT_PAD_X, TOP_TRUNK_Y["RESETn"], METAL2_LABEL)
    b.label("VDD", 0.0, TOP_VDD_RAIL_Y, METAL2_LABEL)
    b.label("VSS", 0.0, TOP_VSS_RAIL_Y, METAL2_LABEL)

    # --- build-time checks (see this function's docstring) ------------------
    routes.check()
    _top_assert_connected(b)
    _top_assert_leased(placed)
    if routes_sink is not None:
        routes_sink.append(routes)


#: The reset-only assembly (#836): ``bias_core``, ``por_comparator`` and
#: ``por_output_chain`` without ``temp_core``. It is drawn lying down, in the
#: frame below, and turned a quarter turn (R90) as the last step, so the
#: finished cell is tall: the frame's top edge (``RESETn``) becomes the west
#: long edge and its bottom edge (the supplies) the east one. The band is the
#: one ``temp_por_top`` uses for its POR row (``layout/floorplan.md`` ->
#: "Reset-only top cell").
POR_TOP_PLACEMENT = (
    ("bias_core", "por_top_bias_core", 0.0, 0.0),
    ("por_comparator", "por_top_por_comparator", 450.0, 120.5),
    ("por_output_chain", "por_top_por_output_chain", 669.7, 0.0),
)
#: ``(sub-circuit, pin)`` on each net, per ``design/netlist/por_top.spice``.
POR_TOP_NET_PINS = {
    net: tuple(pin for pin in pins if pin[0] != "temp_core")
    for net, pins in TOP_NET_PINS.items()
}
#: Internal nets' horizontal Metal2 trunks, below the cells.
POR_TOP_TRUNK_Y = {
    "POR_RAW": -20.0,
    "BIAS_OK": -23.0,
    "VREF": -26.0,
    "IBIAS": -29.0,
}
#: Perimeter guard ring (outer edges), in the lying-down frame.
POR_TOP_PERIM = (-14.0, -43.0, 898.0, 288.5)
POR_TOP_RAIL_X0, POR_TOP_RAIL_X1 = -8.0, 892.0
POR_TOP_VDD_RAIL_Y = -35.0
POR_TOP_VSS_RAIL_Y = -41.0
#: ``RESETn``'s pad, over the ring's top segment (Metal2 over Metal1).
POR_TOP_PAD_Y = 286.5
POR_TOP_PAD_HALF_X, POR_TOP_PAD_HALF_Y = 2.0, 1.5
#: ``(what is measured, least, most)`` in um, as :data:`TOP_LEASES`.
POR_TOP_LEASES: tuple[tuple[str, float, float], ...] = (
    ("perimeter ring above the tallest cell", 8.0, 10.0),
    ("perimeter ring left of the leftmost cell", 3.0, 6.0),
    ("perimeter ring right of the rightmost cell", 3.0, 6.0),
    ("por_comparator beside bias_core", 8.0, 18.0),
    ("por_output_chain below por_comparator", 8.0, 18.0),
    ("por_comparator's top edge beside bias_core's", -0.5, 0.5),
    ("por_output_chain's right edge beside por_comparator's", -0.5, 0.5),
    ("cells above the first trunk", 8.0, 14.0),
    ("last trunk above the VDD rail", 3.0, 6.0),
    ("VDD rail above the VSS rail", 1.5, 4.0),
    ("VSS rail above the ring's bottom edge", 0.25, 1.5),
    ("ring's bottom segment above the VSS rail", 0.25, 1.5),
    ("rail's left end inside the perimeter ring", 1.5, 3.0),
    ("rail's right end inside the perimeter ring", 1.5, 3.0),
)


def _por_top_clearances(placed: dict[str, object]) -> dict[str, float]:
    """The clearances of :data:`POR_TOP_LEASES`, as :func:`_top_clearances`."""
    um = DBU_UM
    left = {name: box.left * um for name, box in placed.items()}
    right = {name: box.right * um for name, box in placed.items()}
    bottom = {name: box.bottom * um for name, box in placed.items()}
    top = {name: box.top * um for name, box in placed.items()}
    x0, y0, x1, y1 = POR_TOP_PERIM
    trunks = list(POR_TOP_TRUNK_Y.values())
    half = TOP_WIRE_W / 2.0
    return {
        "perimeter ring above the tallest cell": y1 - TOP_RING_W - max(top.values()),
        "perimeter ring left of the leftmost cell": min(left.values()) - (x0 + TOP_RING_W),
        "perimeter ring right of the rightmost cell": x1 - TOP_RING_W - max(right.values()),
        "por_comparator beside bias_core": left["por_comparator"] - right["bias_core"],
        "por_output_chain below por_comparator": (
            bottom["por_comparator"] - top["por_output_chain"]
        ),
        "por_comparator's top edge beside bias_core's": (
            top["bias_core"] - top["por_comparator"]
        ),
        "por_output_chain's right edge beside por_comparator's": (
            right["por_comparator"] - right["por_output_chain"]
        ),
        "cells above the first trunk": min(bottom.values()) - (max(trunks) + half),
        "last trunk above the VDD rail": (
            (min(trunks) - half) - (POR_TOP_VDD_RAIL_Y + TOP_RAIL_HALF)
        ),
        "VDD rail above the VSS rail": (
            (POR_TOP_VDD_RAIL_Y - TOP_RAIL_HALF)
            - (POR_TOP_VSS_RAIL_Y + TOP_VSS_RAIL_HALF)
        ),
        "VSS rail above the ring's bottom edge": (
            POR_TOP_VSS_RAIL_Y - TOP_VSS_RAIL_HALF - y0
        ),
        "ring's bottom segment above the VSS rail": (
            (y0 + TOP_RING_W) - (POR_TOP_VSS_RAIL_Y + TOP_VSS_RAIL_HALF)
        ),
        "rail's left end inside the perimeter ring": POR_TOP_RAIL_X0 - (x0 + TOP_RING_W),
        "rail's right end inside the perimeter ring": x1 - TOP_RING_W - POR_TOP_RAIL_X1,
    }


def _por_top_assert_leased(placed: dict[str, object]) -> None:
    """Fail unless every clearance of :data:`POR_TOP_LEASES` is in its band."""
    measured = _por_top_clearances(placed)
    problems = [
        f"{name}: {measured[name]:.3f} um, leased [{least:g}, {most:g}]"
        for name, least, most in POR_TOP_LEASES
        if not least - 1e-9 <= measured[name] <= most + 1e-9
    ]
    if problems:
        raise AssertionError(
            "por_top's floorplan is outside its whitespace leases "
            "(POR_TOP_LEASES):\n  " + "\n  ".join(problems)
        )


def por_top(b: CellBuilder) -> None:
    """The reset-only assembly (#836), ``design/netlist/por_top.spice``.

    The three sub-circuit generators are used as they stand. Every pin
    escapes on Metal1 -> Via1 -> Metal2 jog -> Via2 -> Metal3 column, as in
    :func:`temp_por_top`. The 900 µm ``VDD`` and ``VSS`` Metal2 rails run
    side by side along one long edge, each pin column landing on
    its rail directly. Guard: one closed p+ ring on ``VSS`` around
    everything. There is no domain-seam moat, because the moat isolates
    ``temp_core``, which this cell does not contain. Only ``VDD``, ``VSS``
    and ``RESETn`` are labelled in this cell.
    """
    routes = _TopRoutes(b, "por_top")
    anchors: dict[str, dict[str, tuple[float, float]]] = {}
    placed: dict[str, object] = {}
    for cell_name, inst_name, dx, dy in POR_TOP_PLACEMENT:
        child = b.instance(inst_name, CELLS[cell_name], dx, dy)
        placed[cell_name] = _placed_box(b, child, dx, dy)
        anchors[cell_name] = {
            net: (points[0][0] + dx, points[0][1] + dy)
            for net, points in b.labels_in(child).items()
        }
    # Checked before routing: a misplaced cell should be reported as that.
    _por_top_assert_leased(placed)

    target = dict(POR_TOP_TRUNK_Y)
    target.update(
        VDD=POR_TOP_VDD_RAIL_Y, VSS=POR_TOP_VSS_RAIL_Y, RESETn=POR_TOP_PAD_Y
    )
    pins: list[dict] = []
    for net in sorted(POR_TOP_NET_PINS):
        for cell_name, pin_name in POR_TOP_NET_PINS[net]:
            px, py = anchors[cell_name][pin_name]
            pins.append({"net": net, "px": px, "py": py, "ty": target[net]})
    _top_escape_columns(pins)
    columns: dict[str, list[float]] = {}
    for pin in pins:
        _top_escape(routes, pin["net"], pin["px"], pin["py"], pin["xe"], pin["ty"])
        columns.setdefault(pin["net"], []).append(pin["xe"])

    for net, y in POR_TOP_TRUNK_Y.items():
        routes.hwire(net, y, min(columns[net]), max(columns[net]))
    for net, y, half in (
        ("VDD", POR_TOP_VDD_RAIL_Y, TOP_RAIL_HALF),
        ("VSS", POR_TOP_VSS_RAIL_Y, TOP_VSS_RAIL_HALF),
    ):
        routes.box(
            METAL2, net, POR_TOP_RAIL_X0, y - half, POR_TOP_RAIL_X1, y + half
        )
    (reset_x,) = columns["RESETn"]
    reset_x = _snap(reset_x)
    routes.box(
        METAL2,
        "RESETn",
        reset_x - POR_TOP_PAD_HALF_X,
        POR_TOP_PAD_Y - POR_TOP_PAD_HALF_Y,
        reset_x + POR_TOP_PAD_HALF_X,
        POR_TOP_PAD_Y + POR_TOP_PAD_HALF_Y,
    )

    _top_guard_ring(routes, *POR_TOP_PERIM)
    for x in _span(POR_TOP_RAIL_X0 + 5.0, POR_TOP_RAIL_X1 - 5.0, 25.0):
        routes.via1("VSS", x, POR_TOP_VSS_RAIL_Y)

    b.label("RESETn", reset_x, POR_TOP_PAD_Y, METAL2_LABEL)
    b.label("VDD", 0.0, POR_TOP_VDD_RAIL_Y, METAL2_LABEL)
    b.label("VSS", 0.0, POR_TOP_VSS_RAIL_Y, METAL2_LABEL)

    routes.check()
    _top_assert_connected(b)
    # The quarter turn: lying-down frame -> the tall finished cell.
    b.cell.transform(b._kdb.Trans(b._kdb.Trans.R90))


def _top_assert_connected(b: CellBuilder) -> None:
    """Every Via1/Via2 this cell's hierarchy drew lands inside metal on both
    of its levels (Via3/Via4 -- the MiM caps' vias -- are not covered; see
    ``layout/README.md`` -> "DRC is a curated subset").

    A via drawn off its landing pad produces an open, not a short. The deck's
    enclosure rules catch the partial case -- ``metal1.enclosing.via1.1``/
    ``metal2.enclosing.via2.1`` fire on a via hanging over its pad's edge
    (measured on the pinned deck) -- but a via landed *wholly* off its metal
    reports clean: those rules' zero-overlap escape term only considers vias
    that touch the pad (klayout-tools#5737, reproduced here). LVS catches
    either case, but only as an unexplained topology mismatch a long way from
    its cause. Checking it here turns both into a build-time failure that
    names the layer.
    """
    import klayout.db as kdb

    top = b.cell
    layers = {
        spec: kdb.Region(top.begin_shapes_rec(b._layer(spec))).merged()
        for spec in (METAL1, METAL2, METAL3, VIA1, VIA2)
    }
    for via, below, above in ((VIA1, METAL1, METAL2), (VIA2, METAL2, METAL3)):
        for level in (below, above):
            stranded = layers[via] - layers[level]
            if not stranded.is_empty():
                raise AssertionError(
                    f"{b.cell.name}: {stranded.count()} via shape(s) on "
                    f"{via} are not covered by {level}"
                )


#: cell name -> body. Add a cell here and it joins ``layout/run_checks.sh``.
def _assert_implant_types(b: CellBuilder, cell: str) -> None:
    """Build-time implant-type assertion (#516).

    ``comp.coverage.1`` is satisfied by *either* implant and no deck rule
    checks the type, so a p+ diffusion over an NMOS passes DRC and LVS clean
    while being wrong in silicon -- ``klt``'s device recognition carries
    ``requires: []`` for the implant layers, so LVS cannot see the swap
    either. This assertion is the check that can, over the cell's own
    flattened geometry:

    * MOS COMP -- any polygon the gate poly crosses -- outside every Nwell
      is inside ``Nplus`` (field NMOS), and inside an Nwell inside
      ``Pplus`` (well PMOS);
    * inside a marked PNP well, the solid emitter is p+ and the closed
      base ring is n+. No marked COMP carries both implants;
    * every ungated COMP polygon on the substrate side, including each
      marked collector ring, is inside ``Pplus``;
    * every other ungated COMP polygon inside an Nwell is inside *either*
      implant. This is the one deliberate weakening: an unmarked in-well
      diffusion can legitimately be p+ -- ``temp_core``'s PNP array draws
      sixteen dummy emitters with no ``DRC_BJT`` patch, because marking
      them would put sixteen devices in the netlist -- and nothing
      geometry-visible distinguishes such a dummy from an n+ well tie, so
      the assertion demands coverage here and the tie *type* stays a
      design-review claim, ring by ring;
    * and the implants obey the same-layer rules among themselves --
      ``nplus.space.1``/``pplus.space.1`` and ``nplus.width.1``/
      ``pplus.width.1``, all 0.40 um -- so a blanket pair an unlucky COMP
      pitch pushes inside the space rule fails here, at build time.

    See "Known deck limits" in ``layout/README.md`` for the rules covered
    by this build-time check.
    """
    import klayout.db as kdb

    def region(spec) -> kdb.Region:
        return kdb.Region(b.cell.begin_shapes_rec(b._layer(spec))).merged()

    def require_covered(covered: kdb.Region, cover: kdb.Region, what: str) -> None:
        missed = covered.not_inside(cover)
        if not missed.is_empty():
            raise AssertionError(
                f"{cell}: {what} is not covered by the required implant "
                f"(first offender near {missed.bbox().to_dtype(b.layout.dbu)})"
            )

    comp = region(COMP)
    poly = region(POLY2)
    nwell = region(NWELL)
    nplus = region(NPLUS)
    pplus = region(PPLUS)

    # A MOS diffusion is one COMP polygon -- gate strip in the middle, bare
    # source/drain either side -- so "gated" is a property of the *polygon*
    # (it interacts with Poly2 somewhere), never of the region intersection:
    # ``comp - poly2`` would classify every MOS's own source/drain as tap
    # COMP. Taps, straps, rings and emitters have no poly over them at all.
    mos_comp = comp.interacting(poly)
    tap_comp = comp - mos_comp

    require_covered(mos_comp - nwell, nplus, "MOS COMP outside every Nwell (NMOS)")
    require_covered(mos_comp & nwell, pplus, "MOS COMP inside an Nwell (PMOS)")

    mark = region(DRC_BJT)
    well_comp = tap_comp & nwell
    marked_well = well_comp & mark
    # The base ring encloses a hole in COMP. The emitter is a solid island
    # inside that hole. Classify both from diffusion before checking implants.
    base_rings = marked_well.with_holes(1, None)
    require_covered(base_rings, nplus, "PNP base ring COMP")
    require_covered(marked_well - base_rings, pplus, "PNP emitter COMP")
    mixed = tap_comp & mark & nplus & pplus
    if not mixed.is_empty():
        raise AssertionError(
            f"{cell}: marked PNP COMP carries both implants "
            f"(first offender near {mixed.bbox().to_dtype(b.layout.dbu)})"
        )
    require_covered(
        tap_comp - nwell,
        pplus,
        "ungated COMP outside every Nwell (collectors and substrate ties)",
    )
    # Coverage only -- see the docstring's fourth bullet for why the *type*
    # of an unmarked in-well diffusion is not build-time assertable.
    require_covered(
        well_comp - mark,
        nplus | pplus,
        "ungated COMP inside an Nwell (well ties and in-well diffusions)",
    )

    for spec, layer_name in ((NPLUS, "nplus"), (PPLUS, "pplus")):
        drawn = region(spec)
        for check, limit in (
            ("space", IMPLANT_MIN_SPACE_UM),
            ("width", IMPLANT_MIN_WIDTH_UM),
        ):
            if sum(1 for _ in getattr(drawn, f"{check}_check")(limit).each()):
                raise AssertionError(
                    f"{cell}: drawn {layer_name} violates the {limit} um "
                    f"{check} rule ({layer_name}.{check}.1)"
                )


def _reach_disc(dbu: float, radius_um: float, sides: int = 512):
    """A circumscribed ``sides``-gon of ``radius_um``, centred on the origin.

    Minkowski-summing a tap with it grows the tap by (at least) the radius in
    every direction, so what a source/drain is *not* inside afterwards is
    definitely farther than the radius: the check can only under-report by
    the polygon's own error, ``radius * (1/cos(pi/sides) - 1)`` -- under half
    a database unit at 512 sides and 20 um.
    """
    import klayout.db as kdb

    r = radius_um / math.cos(math.pi / sides) / dbu
    return kdb.Polygon(
        [
            kdb.Point(
                round(r * math.cos(2 * math.pi * i / sides)),
                round(r * math.sin(2 * math.pi * i / sides)),
            )
            for i in range(sides)
        ]
    )


def _assert_tap_coverage(b: CellBuilder, cell: str) -> None:
    """Build-time tap-distance and tap-tie assertion (#532).

    The deck cannot check the tie half of the body-tie contract: it has no
    tap or well-label layer at all, so LVS cannot confirm a tie either
    (klayout-tools#303). Its distance half is covered by the deck only from
    klt 0.8.0 (#400), and there as a per-polygon transcription that reads a
    long source/drain with one end near a tap as legal. This assertion is
    the stricter, per-point check of both, over the cell's own flattened
    geometry:

    * **distance** -- every point of a field MOS source/drain or ungated
      n+ diffusion in the substrate is within :data:`TAP_DISTANCE_LIMIT_UM`
      of a p+ substrate tap. In an Nwell, every source/drain or p+ emitter
      is within the same distance of an n+ tap **of that well**. The gate
      uses Euclidean distance for both DF.14_LV and DF.13_LV. The in-well
      subject is every p+ diffusion in the well, not only the gated kind: a
      PNP emitter is p+ in a well exactly as a PMOS source/drain is, and is
      the same thing ``klt tap-distance`` measures (its subject is
      ``Comp & Pplus & Nwell - Poly2``). Until #733 this gate read only
      gated diffusion, and ``bias_core``'s PNP array sat 29 um from its
      tap ring without tripping it. No cell carries a ceiling: every one
      is held to the limit. Taps are classified by implant, the way the deck
      classifies them, so an unmarked in-well p+ dummy emitter is not
      mistaken for a well tie;
    * **contacted** -- every tap polygon carries at least one contact;
    * **tied** -- every tap contact lands on metal that is connected,
      through the Metal1/Via1/Metal2 graph, to a labelled net (a floating or
      broken tie fails here), and every substrate tap's cluster is the
      ``VSS`` net. The *named* net a well tap reaches (VDD for a rail well,
      the tail node for a source-following well) is proven one level up: a
      resolved well participates in the LVS net compare, so a mis-tied well
      is a topology mismatch, not a silent pass -- and since #532 every
      well a cell draws carries one, so every well takes part.
    """
    import klayout.db as kdb

    def region(spec) -> kdb.Region:
        return kdb.Region(b.cell.begin_shapes_rec(b._layer(spec))).merged()

    comp = region(COMP)
    poly = region(POLY2)
    mos_comp = comp.interacting(poly)
    tap_comp = comp - mos_comp
    nwell = region(NWELL)
    pplus = region(PPLUS)
    nplus = region(NPLUS)
    sub_taps = (tap_comp - nwell).not_outside(pplus)
    well_taps = (tap_comp & nwell).not_outside(nplus)
    all_taps = sub_taps + well_taps
    contact = region(CONTACT)

    uncontacted = all_taps.not_interacting(contact)
    if not uncontacted.is_empty():
        raise AssertionError(
            f"{cell}: {uncontacted.count()} tap polygon(s) carry no contact "
            f"(first offender near {uncontacted.bbox().to_dtype(b.layout.dbu)})"
        )

    # Per-layer seeds: a label names the net on *its own* layer only. Reading
    # a Metal1 label as naming whatever Metal2 happens to overlay it would
    # connect layers that no via joins.
    seeds: dict[str, dict[str, kdb.Texts]] = {}
    for layer_name, spec in (("m1", METAL1_LABEL), ("m2", METAL2_LABEL)):
        for item in b.cell.begin_shapes_rec(b._layer(spec)).each():
            text = item.shape().text.transformed(item.trans())
            seeds.setdefault(text.string, {}).setdefault(
                layer_name, kdb.Texts()
            ).insert(text)
    # The full stack a tap's Metal1 can ride to a label: sub-cells tie on
    # Metal1 (temp_core's risers land on their track), but temp_por_top's
    # seam moat reaches the VSS rail through Via1 -> Metal2 -> Via2 -> a
    # Metal3 column -> Via2 -> the Metal2 rail, so leaving Metal3/Via2 out
    # would strand exactly the tie the moat exists to make.
    #
    # Connectivity is tracked per metal layer; adjacent metals join only
    # through the via between them (a via joins a net's metal to the other
    # layer's polygon it lands on). Overlapping metals with no via are two
    # nets, as in the fab -- a merged 2-D conductor would count a strap that
    # merely crosses its riser as connected (a dropped Via1 would pass).
    layers = {
        "m1": region(METAL1), "m2": region(METAL2), "m3": region(METAL3),
    }
    vias = {("m1", "m2"): region(VIA1), ("m2", "m3"): region(VIA2)}

    def flood(net_seeds: dict[str, kdb.Texts]) -> dict[str, kdb.Region]:
        net = {
            name: layers[name].interacting(net_seeds[name])
            if name in net_seeds else kdb.Region()
            for name in layers
        }
        while True:
            before = sum(r.count() for r in net.values())
            for (lo, hi), via in vias.items():
                for src, dst in ((lo, hi), (hi, lo)):
                    cut = via.interacting(net[src])
                    net[dst] = net[dst] + layers[dst].interacting(cut)
                    net[dst].merge()
            if sum(r.count() for r in net.values()) == before:
                return net

    # A contact lands on Metal1, so a tap contact is on a net only through
    # that net's *Metal1*: a Metal2 polygon passing over it is not the metal
    # the contact touches.
    net_metal = {
        net_name: flood(net_seeds)["m1"] for net_name, net_seeds in seeds.items()
    }
    labelled_metal = sum(net_metal.values(), kdb.Region())
    tap_contacts = contact.interacting(all_taps)
    stranded = tap_contacts - labelled_metal
    if not stranded.is_empty():
        raise AssertionError(
            f"{cell}: {stranded.count()} tap contact(s) reach no labelled net "
            "-- a floating tie is exactly the defect the deck cannot see"
        )
    off_supply = contact.interacting(sub_taps) - net_metal.get("VSS", kdb.Region())
    if not off_supply.is_empty():
        raise AssertionError(
            f"{cell}: {off_supply.count()} substrate tap contact(s) sit on a "
            "net other than VSS -- the substrate tie is the VSS net"
        )

    # The *per-point* form of the rule: every point of every source/drain
    # (the MOS comp minus its gate poly -- what the deck's own subject is)
    # must lie within ``limit`` of a tap of the matching kind. Not "the
    # nearest corner of each finger": a finger 20.7 um deep with its strap 0.7
    # um off one edge has its near corner at 0.7 um and its far corner at
    # 20.7, and a nearest-point test reads that as 0.7. The test below grows
    # the taps by the limit with a true disc (Minkowski sum, circumscribed so
    # the grown region can only over-cover) and demands nothing of the
    # source/drain is left uncovered -- whatever is left is *definitely*
    # farther than the limit from every tap.
    limit = TAP_DISTANCE_LIMIT_UM
    source_drain = mos_comp - poly
    # A PNP emitter is ungated p+ COMP inside a well: DF.13_LV judges it
    # exactly as it judges a PMOS source/drain (see the docstring).
    emitters = (tap_comp & nwell).not_outside(pplus)

    def uncovered(subject: kdb.Region, taps: kdb.Region) -> kdb.Region:
        if subject.is_empty():
            return kdb.Region()
        if taps.is_empty():
            # A well with no tap of its own is the strongest form of the
            # violation, not the absence of one.
            return subject
        return subject - taps.minkowski_sum(_reach_disc(b.layout.dbu, limit))

    field_diffusion = (source_drain - nwell) + ((tap_comp - nwell) & nplus)
    left = uncovered(field_diffusion, sub_taps)
    if not left.is_empty():
        raise AssertionError(
            f"{cell}: a field diffusion is more than {limit} um from every "
            f"substrate tap (DF.14_LV caps it at {TAP_DISTANCE_LIMIT_UM} um, "
            "per point; offender near "
            f"{left.bbox().to_dtype(b.layout.dbu)})"
        )
    for well_poly in nwell.each():
        well = kdb.Region(well_poly)
        left = uncovered((source_drain + emitters) & well, well_taps & well)
        if not left.is_empty():
            raise AssertionError(
                f"{cell}: a source/drain or emitter is more than {limit} um "
                "from every tap of its own well (DF.13_LV caps it at "
                f"{TAP_DISTANCE_LIMIT_UM} um, per point; offender near "
                f"{left.bbox().to_dtype(b.layout.dbu)})"
            )


CELLS = {
    "bias_core": bias_core,
    "por_comparator": por_comparator,
    "por_comparator_bias_okb_inv": por_comparator_bias_okb_inv,
    "temp_core": temp_core,
    "por_output_chain": por_output_chain,
    "temp_por_top": temp_por_top,
    "por_top": por_top,
}


def build(name: str, out_dir: Path) -> Path:
    builder = CellBuilder(name)
    CELLS[name](builder)
    _assert_implant_types(builder, name)
    _assert_tap_coverage(builder, name)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{name}.gds"
    builder.write(path)
    return path


def run(check: bool, only: str | None) -> int:
    names = [only] if only else sorted(CELLS)
    for name in names:
        if name not in CELLS:
            print(f"unknown cell {name!r} (have: {', '.join(sorted(CELLS))})")
            return 2

    if not check:
        for name in names:
            path = build(name, CELLS_DIR)
            print(
                f"wrote {path.relative_to(REPO_ROOT)}  "
                f"sha256={lvsref.sha256_bytes(path.read_bytes())[:16]}"
            )
        return 0

    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        for name in names:
            committed = CELLS_DIR / f"{name}.gds"
            fresh = build(name, Path(tmp))
            if not committed.exists():
                failures.append(f"{name}: not committed (run without --check)")
                continue
            fresh_sha256 = lvsref.sha256_bytes(fresh.read_bytes())
            committed_sha256 = lvsref.sha256_bytes(committed.read_bytes())
            if fresh_sha256 != committed_sha256:
                failures.append(
                    f"{name}: committed GDS is stale "
                    f"(committed {committed_sha256[:16]}, "
                    f"rebuilt {fresh_sha256[:16]})"
                )
            else:
                print(f"ok {name}.gds  sha256={committed_sha256[:16]}")

    for line in failures:
        print(f"FAIL {line}")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="rebuild into a temp dir and fail if the committed GDS differs",
    )
    parser.add_argument("--cell", help="build/check only this cell")
    args = parser.parse_args(argv)
    return run(args.check, args.cell)


if __name__ == "__main__":
    sys.exit(main())
