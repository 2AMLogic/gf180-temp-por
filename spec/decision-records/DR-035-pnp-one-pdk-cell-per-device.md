# DR-035: PDK well and ring geometry per active vertical PNP

- **Status**: proposed
- **Date**: 2026-12-25
- **Decided by**: Loom Builder, on the measurements in "Context" below,
  dispatched onto [#856](https://github.com/2AMLogic/gf180-temp-por/issues/856).
- **Relates to**: #93 and #90 (the two PNP arrays as first drawn), #519 and
  #733 (the interior tap stripes this record retires), #845 / PR #858 (the
  PDK-native DRC run that found the defect), #458 (`temp_core`'s pending
  redraw, which touches the same array).

## Context

The block contains 19 active `pnp_10p00x10p00` devices. The top netlist
instantiates `bias_core` (ten) and `temp_core` (nine) once each. Its
embedded leaf definitions repeat the 19 cards in the standalone leaf
netlists. The layout adds 16 unmarked dummy units around the nine in
`temp_core`. The PDK draws the reference device as one cell
(`libs.tech/klayout/tech/pymacros/cells/bjt/pnp_10p00x10p00.gds`): a 10 µm
p+ emitter, an n+ base ring 0.32 µm away, the device's own Nwell out to that
ring's implant, a p+ collector ring on the substrate outside the well, and a
`DRC_BJT` box over all of it. Before the redraw, each array shared an
Nwell. The square marks around the active emitters measured 13 µm on a
side in `bias_core` and 12 µm in `temp_core`. Neither array had substrate
p+ under any mark. The n+ tap ring and two interior tap stripes per array
(#519/#733) kept the emitters within the DRM's 20 µm body-tie distance.

The PDK's own DRC deck ([#845](https://github.com/2AMLogic/gf180-temp-por/issues/845),
`make native-drc`) reports this as 19 `BJT.2` markers: "Min. DRC_BJT overlap
of PCOM in Psub is 0 µm" — every `DRC_BJT` polygon must cover p+ diffusion
outside every Nwell, and none did. Measured from each mark's edge to the
nearest substrate p+ (`klayout.db`): 15.7 to 45.7 µm in `bias_core`, 21.0
to 35.0 µm in `temp_core`.

In the pre-redraw leaf GDS files at `b2461cb2`, the shortest distance
from the centre of each emitter to the edge of a contact cut on n+ COMP
in the same well was 6.89 µm for all nine `temp_core` devices and
7.20–9.40 µm for the ten in `bias_core`. Measured from the emitter edge
to the nearest cut, the distances were 1.89 µm and 2.19–4.39 µm,
respectively. The reference cell puts the inner edge of the base-ring
COMP 0.32 µm from the emitter COMP edge and puts a collector ring under
each mark. This ring geometry addresses the 19 measured `BJT.2` violations.

The pinned `sm141064.ngspice` model for `pnp_10p00x10p00` uses nominal
coefficients of 27.88 Ω for `rb`, 10 Ω for `rc`, and 4.69e-14 F for `cjc`.
Each expression multiplies its coefficient by a scale factor and a statistical
term. The resistance of the redrawn device has not been measured.

## Decision

`layout/build_cells.py` draws 35 units — nineteen vertical PNP devices and
`temp_core`'s sixteen dummy units — using the well, diffusion, implant and
`DRC_BJT` dimensions of `pnp_10p00x10p00` (`_pnp_shell`, `PNP_*`). The
PDK's native LVS deck requires the separate `LVS_BJT` marker, which this
drawing omits. The details are below.

The reference is the gf180mcuD GDS at DR-032's open_pdks revision
`f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` with SHA-256
`7bd08a2c0ca61a59108bc26c1ebc1d00d3fb339e3d00d19262eb08bb62fd3733`.
`PnpReferenceGeometryTest` checks the reference file and compares its
geometry to each of the 19 marked units in the committed top cell when the
pinned PDK is installed.

1. **One well per device.** Each unit draws its own Nwell (±5.9 µm about the
   emitter centre), its n+ base ring inside it (5.32–5.74 µm) and its p+
   collector ring outside it (6.06–6.48 µm), implants at the DRM's 0.16 µm.
   The two arrays' shared wells, tap rings and interior tap stripes are
   gone.
2. **One `DRC_BJT` box per device**, the PDK cell's (±6.64 µm, the collector
   implant's outer edge): it covers that unit's emitter, base ring, well
   and collector ring and nothing else. `lvs_reference.BIPOLAR_BASE_MARGIN_UM`
   is 1.64 µm, the emitter half plus which is the mark's edge. A dummy unit
   carries no mark, so the extraction still reads nine and ten devices, not
   twenty-five and ten.
3. **Silicon identical unit to unit; Metal1 by escape.** Every ring is
   closed on all four sides. Where a `bias_core` emitter has to leave on
   Metal1 it is the Metal1 moat over the two rings that opens toward the
   escape, never a diffusion, so the 1:8 ratio's units keep the same
   surroundings.
4. **Every ring on VSS.** Every PNP in this block is diode-connected (base
   and collector both `VSS`, which is the substrate), so one Metal1 moat
   covers each unit's base and collector rings. The arrays join those moats
   differently (`_pnp_lattice`). `temp_core` straps every neighbouring pair
   of units, along both axes. `bias_core` straps only vertical neighbours,
   within a column, and a common Metal1 bar above the array joins the
   columns. Each array has one tie to its `VSS` rail or track. The reference generator
   `layout/lvs_reference.py:build_passive_cards` preserves the schematic
   collector and base as distinct terminals. All 19 `Q` cards in
   [the extracted netlist](../../layout/reports/temp_por_top/extracted.spice)
   have `VSS` in both positions.
5. **Nothing else moves.** The arrays keep their pitch, slots and emitter
   positions, and the empty frame the shared wells occupied stays as the
   envelope the MiM caps and resistor banks are placed from
   (`PNP_FRAME_MARGIN_UM`): `temp_por_top.gds`'s bounding box, every
   sub-cell's bounding box and every floorplan lease are unchanged.

### What the drawn unit does not reproduce

The unit matches the PDK cell on Nwell (21/0), COMP (22/0), Pplus (31/0),
Nplus (32/0) and `DRC_BJT` (127/5). It is not the whole cell:

- **`LVS_BJT` (118/5)** — the PDK cell draws it over the emitter; this build
  draws none. The PDK's own LVS runset derives the vertical PNP emitter as
  `pcomp.and(nwell).and(lvs_bjt)` (`bjt_derivations.lvs`), so that runset
  would extract no `pnp_10p00x10p00` from this layout. The `klt lvs` match
  recorded here recognises the devices off `DRC_BJT` and says nothing about
  the PDK runset.
- **Contacts (33/0)** — the PDK cell fills 594 (400 on the emitter, 194 on
  the rings). A `temp_core` unit draws 173 (81 and 92); a `bias_core` unit
  draws 96 (25 and 71). Emitter and ring contact resistance is therefore
  higher than the PDK cell's; no run here quantifies the effect.
- **Metal1 (34/0) and pin labels (34/10)** — routing is this block's own,
  and the cell's labels are not drawn.

## Alternatives considered

- **Keep the old geometry and document it** (the route #856 left open).
  Every active mark would still lack substrate p+ and need a `BJT.2`
  waiver. Drawing a well and collector ring per unit clears all 19
  violations at the existing array pitches. With `LVS_BJT` omitted, the
  native DRC deck reports zero `BJT.*` and `LVS_BJT.*` markers. The
  consequence for native LVS is documented above.
- **Keep the shared well and extend each mark to a ring outside the array**
  — declined. The extensions would cross the base rings, interior stripes
  or dummy emitters and would no longer describe the footprint of one
  device. `BJT.3` checks spacing to COMP outside the mark; it does not
  establish that a mark cannot cross COMP.
- **Split the wells but keep the interior stripes** — declined. The stripes
  existed because a shared well's ring could not reach an inner emitter;
  with a base ring 0.32 µm from every emitter they have no job, and in a
  5 µm or 4 µm gap there is no longer room for both.
- **Generate the array with `klt gen bjt_array`** — declined for the current
  gf180mcu generator. It creates one shared base well and an optional
  array-level collector ring. The individual `DRC_BJT` marks cover the
  emitter pads, leaving the collector outside them and failing native
  `BJT.2`.
- **Close up the empty frame** (`bias_core` shrinks by roughly 13 µm in
  each direction) — deferred. It moves the cell's bounding box, hence the
  floorplan leases and the recorded footprint, which is a change about
  area, not about the device; #856 is about the device.

## Consequences

- `make native-drc` reports no `BJT.2` marker (19 → 0), no new `BJT.*` or
  `LVS_BJT.*` marker, and no other rule count changed: 2248 markers in 19
  rules on the #851 resistor redraw, 2229 in 18 after adding the PNP redraw
  ([`layout/native-drc-triage.md`](../../layout/native-drc-triage.md)).
- The extracted base is the device's own well: `AB=139.24P PB=47.2U`
  (an 11.8 µm square). The old emitter-only marks gave `AB=144P PB=48U`
  in `temp_core` and `AB=169P PB=52U` in `bias_core`. The LVS comparison
  omits base area and perimeter.
- `DF.13_LV` is met by construction: `klt tap-distance` measures each PNP
  unit at 5.321 µm (an emitter's centre to its own ring) where the two
  shared wells measured 14.001 µm and 12.001 µm. The per-point build gate
  (`_assert_tap_coverage`) and the DRM's rule now agree on every well.
- Drawn area falls: `klt stats` sums 398 414.8 µm² of polygons across
  layers, 4 612.9 µm² less, inside the same footprint. The `area` row's
  evidence is re-stamped; its value and budget are not touched.
- The substrate between units is real substrate again: 35 small Nwell
  islands (41 in the top cell, from 8), each with its own tap. The ERC
  supply spec gains two tie classes for them (`pnp_dummy_tubs`,
  `pnp_collector_rings`) and its `pnp_base_tubs` tap becomes a boolean (the
  n+ ring) instead of nine hand-kept boxes. `pnp_collector_rings` declares
  140 boxes in top-cell coordinates, four bands per collector ring. The
  boxes must be updated if the arrays move or the ring dimensions change.
- Sixteen post-layout testbench fragments are rebuilt from the new
  extraction. The retained top-level `pex.json` measured the #851
  resistor layout (`7e5ca12d…`). The combined GDS (`029d3c25…`) differs
  from that measurement. `signoff/owed-pex-rerun.json` declares the exact
  stale pair under [#861](https://github.com/2AMLogic/gf180-temp-por/issues/861).
  Item 7 remains unmet while the four-bench PEX grid is owed.
- The 60 retained net-attribution runs in `sim/por-brownout-slew/control/`
  comprise six schematic runs, six unmodified extraction runs and 48
  modified arms. Their extracted anchor is `289152546834…`. Plain
  `--report-only` recovers the
  measured netlist from Git history and verifies each retained closure.
  The merged extraction is `13a7639d4f04…`. The freshness test binds this
  pair of digests to the pending fleet rerun under #913.
- Post-layout records that depend on a changed extraction or fragment
  describe the previous extraction. They stay valid for the netlists they
  were run on, per `sim/`'s append-only rule, but the netlist is no longer at
  the recorded path in the tree: recover it from git history, starting from
  the commit the record ID ends with (e.g. `f608aa5`). Records whose
  netlist this redraw leaves byte-identical are unaffected. The standalone
  #849 resistor redraw also changes the bias and comparator extractions;
  recover the corresponding historical netlists for their retained records.
- Tool versions: `layout/reports/` is produced by the klt build pinned in
  `layout/toolchain.json` (0.8.0). The KLayout module beneath it is not
  pinned. The original #856 reports record 0.30.12; the combined standalone
  bias-cell reports record 0.30.14, as do the #849 standalone comparator
  reports.
- The interconnect parasitics the extraction carries on `NC`, `NA`, `EC`
  and `ER` move with the redrawn rings (more Metal1 around each emitter),
  so a post-layout re-run should be read as its own record, not as a
  confirmation of the pre-#856 numbers.
- #458's `temp_core` redraw will find a different array: 25 self-contained
  unit cells on a 14 µm pitch that can be moved as units, not a shared well
  with stripes threaded through it.
