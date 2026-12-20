#!/usr/bin/env python3
"""Derive ``klt lvs`` reference netlists from the layout's golden schematic exports.

    python3 layout/lvs_reference.py            # regenerate layout/cells/*.reference.spice
    python3 layout/lvs_reference.py --check    # verify committed references are current
    python3 layout/lvs_reference.py --cell por_comparator_bias_okb_inv
    python3 layout/lvs_reference.py --cell <name> --corrupt device-param -o /tmp/bad.spice
    python3 layout/lvs_reference.py --check-deck-hash  # committed drc.json all one deck?
    python3 layout/lvs_reference.py --check-gds-hash   # committed reports match their .gds?

stdlib only; no PDK, no klayout, no ngspice.

Why this exists
---------------
``klt lvs``'s reference side must be in KLayout's **schematic-equivalent,
plain-element** form (``M1 d g s b nfet L=0.5U W=1U``). ``design/netlist.py``
exports the **ngspice simulation** form, where a gf180mcu device is a subcircuit
call (``XMENP d g s b pfet_03v3 L=0.5u W=2u nf=1 ...``). Handing the simulation
form to ``klt lvs`` does not error -- ``NetlistSpiceReader`` reads each ``X``
card as an instance of an undefined subcircuit, the circuit collapses toward one
merged net, and the compare reports net/topology mismatches that read like a
layout bug. So the transform below is mandatory, and it is done here, once,
mechanically, from the committed golden netlist rather than by hand-typing device
sizes into a second copy of the truth.

Several deck-imposed rewrites happen alongside the form change, forced by
documented limits of ``klt``'s curated ``gf180mcu`` extraction deck (see
``layout/README.md`` -> "Known deck limits"). Three of them -- NMOS body, BJT
collector/base, and poly-resistor bulk -- are **conditional on the compared
cell**, not universal, since #312: the v0.2.0 deck drew no substrate/pwell tap
layer at all, so they applied everywhere; the v0.6.0 deck resolves a *drawn*
tap, and :data:`BODY_TIES_RESOLVED_CELLS` names the cells whose own drawn taps
(or, for the one assembled block, its own seam-ring tie) resolve them for
real -- which, since #516 drew the taps' implants, is every always-on cell
with a ring or strap. The fourth -- the PMOS body -- was unconditional until
#516 gave some cells a drawn Nwell tie; it is now conditional per *well*
(see its own bullet below). On every cell and well the rewrites still apply
exactly as before.

* **NMOS body** -- on a cell *not* in :data:`BODY_TIES_RESOLVED_CELLS`, the
  deck finds no substrate/pwell tap, so every extracted NMOS body lands on the
  global substrate net and the schematic's body node (``VSS``) is rewritten to
  match. On a cell *in* :data:`BODY_TIES_RESOLVED_CELLS`, the layout's own
  drawn tap resolves the body to the real ``VSS`` net already, so no rewrite
  happens at all -- the schematic's own body node is declared verbatim.
* **PMOS body** -- was **unconditional, on every cell** through #515: the
  deck has no well-*label* layer, so an untied drawn Nwell still extracts as
  an anonymous net carrying only the body terminals inside it, and the
  schematic's body node (``VDD``) was rewritten to a per-well net named by
  the manifest. What a drawn well *can* have since #516 is a tie the deck
  recognises: an ``Nplus``-covered COMP strap inside the well (#516's own
  subject) connects the well to its rail through the deck's n-type
  connectivity, and the well then resolves to the real net. Each manifest
  therefore names its own resolved wells in ``resolved_wells`` -- a
  per-well fact, because one cell can draw ties into some of its wells and
  not others. Through #515 that was every cell's state somewhere; as of #532
  every drawn well in this block carries its own tie -- the two rail wells
  since #516, and since #532 the instanced inverter's well (inside
  ``por_comparator``) plus both of ``temp_core``'s wells, whose NW2 rides
  the input pair's tail node ``NT`` rather than VDD (see ``well_ties``).
  A pfet in a well named there gets its schematic body node verbatim; any
  other pfet body is still rewritten to the anonymous per-well net.
* **Poly resistor bulk** -- parallel to the NMOS body rewrite above and
  conditional the same way: unresolved, the deck ties a drawn resistor's bulk
  to the substrate global and the schematic's ``VSS`` bulk node is rewritten
  to match; resolved, the layout's own tap carries it to the real ``VSS`` net
  and the schematic's own node is declared verbatim.
* **Bipolar collector and base** -- the deck recognises a vertical bipolar as
  ``Nwell`` ∩ ``DRC_BJT`` (base) with a ``Comp`` emitter inside it and *no
  drawn collector*: the collector is the substrate. Unresolved, that lands the
  collector on the same global substrate net the NMOS body rewrite uses, and
  the anonymous base well has no tap or label either, so the base is rewritten
  to the manifest's ``bjt_well`` net -- a clean compare then proves the
  emitter's connectivity and both devices' drawn areas, **not** that the base
  is tied to the rail the schematic puts it on. Resolved, the layout's own
  taps (or seam-ring tie) carry *both* the collector and the base to the same
  real ``VSS`` net the schematic already names for each, so neither is
  rewritten -- which for this block's diode-connected substrate PNPs
  (collector and base schematic nodes already identical) also dissolves the
  manifest's ``bjt_well`` net into ``VSS``, a real topology change the compare
  now has to see as a net merge rather than two still-separate nets.

Two further rewrites apply to the non-MOS device classes the deck now models,
independent of :data:`BODY_TIES_RESOLVED_CELLS` -- the drawn vertical bipolar
(``bipolars``) and the drawn poly resistor (``resistors``) in the manifest
below; the drawn MiM capacitor (``caps``) needs none any more, and the first
bullet below records why:

* **MiM plates** -- no rewrite any more, and that is the point. ``klt`` used to
  register a recognised capacitor's two plate regions as their own
  self-connected connectivity nodes, *not* as part of the deck's metal/via
  stack, with the top plate's layer (``FuseTop``) outside that stack
  altogether, so however the plates were wired in the drawn layout each
  extracted as an isolated two-terminal net pair and the reference had to name
  them after per-instance isolated nets (``XCDG.NDG`` / ``XCDG.VSS``). Filed
  generically as klayout-tools#314, **since closed and fixed upstream** (the
  deck now declares ``top_plate_via`` / ``top_plate_via_metal``, so a *routed*
  plate does reach the stack), and every MiM card in this block is now drawn
  routed onto the schematic nodes it names -- the other four by #264, and
  ``temp_core``'s ``XCC`` by #259. So :func:`cap_plate_nets` returns each
  card's own declared nodes and a clean compare answers for plate
  *connectivity* as well as plate area. #312 additionally transcribed the
  deck's current two-term capacitance law (see :data:`MIM_AREA_CAP_F_UM2`)
  and started declaring each card's own extracted ``A``/``P`` geometry
  parameters (see :func:`build_cap_cards`), both of which the v0.6.0 deck
  checks and the v0.2.0 deck did not.
* **Poly resistor sheet resistance and folding** -- see :data:`RESISTOR_CLASS`
  and :func:`resistor_segments`: for the high-rho family the deck models the
  PDK's ``POLY_RES='1k'`` default only, and a resistor drawn as a string of
  legs extracts as one device per leg.

All of these are *deliberate fidelity loss*: they make the reference describe
what the deck can actually see. A clean LVS here therefore proves device
count, device sizing, MiM plate area and geometry (hence capacitance) and the
nets both of a MiM's plates land on, drawn resistor and bipolar geometry, and
signal-net topology -- on a cell in :data:`BODY_TIES_RESOLVED_CELLS`, it also
proves the NMOS body, BJT collector/base and resistor-bulk ties are correct,
for real, because the layout's own drawn geometry (not a deck-synthesized
stand-in) is what the compare now runs against; on every other cell it still
does **not** prove any of that -- wells are never proven on any cell in this
block. Filed upstream as tool friction; tracked in ``layout/README.md``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import NamedTuple

LAYOUT_DIR = Path(__file__).resolve().parent
REPO_ROOT = LAYOUT_DIR.parent
NETLIST_DIR = REPO_ROOT / "design" / "netlist"
CELLS_DIR = LAYOUT_DIR / "cells"
REPORTS_DIR = LAYOUT_DIR / "reports"

# DR-031 changes the electrical design before the physical redraw (#458).
# Pin the exact export that the existing temp_core GDS was generated from.
# The assembly uses this same leaf source, with its own current port mapping.
# Remove this entry when #458 updates the manifest and redraws the cell.
LAYOUT_SOURCE_REVISIONS = {
    "temp_core.spice": {
        "path": "layout/netlist/pre-dr031/temp_core.spice",
        "commit": "ed6f00b887610c21eaaeb8aacffbd121cea361cb",
        "sha256": "c017e15399812a21ff04ac037d785e3c6b1fa77b5b0c45080fcacf6b9a5e64d4",
    },
}


def golden_path(source: str) -> Path:
    revision = LAYOUT_SOURCE_REVISIONS.get(source)
    return REPO_ROOT / revision["path"] if revision else NETLIST_DIR / source


def golden_text(source: str) -> str:
    """Read the schematic export corresponding to the layout being checked."""
    path = golden_path(source)
    revision = LAYOUT_SOURCE_REVISIONS.get(source)
    if revision:
        data = path.read_bytes()
        if sha256_bytes(data) != revision["sha256"]:
            raise ReferenceError(f"{path}: pinned layout source digest differs")
        return data.decode()
    return path.read_text()


def layout_source_revisions(cell: str) -> list[dict]:
    """Pinned schematic exports used by the cell, including assembly leaves."""
    spec = CELLS[cell]
    sources = [spec["source"]] + [
        CELLS[sub]["source"] for _inst, sub in spec.get("assembly", [])
    ]
    return [
        LAYOUT_SOURCE_REVISIONS[source]
        for source in dict.fromkeys(sources)
        if source in LAYOUT_SOURCE_REVISIONS
    ]

#: The pinned toolchain: which ``klt`` build (and therefore which ``gf180mcu``
#: deck revision) every report under ``layout/reports/`` is evidence for. See
#: :func:`toolchain` and ``layout/toolchain.json`` itself.
TOOLCHAIN_PATH = LAYOUT_DIR / "toolchain.json"


def toolchain(path: Path = TOOLCHAIN_PATH) -> dict:
    """Read ``layout/toolchain.json`` -- the pinned ``klt`` build and deck.

    Split out (rather than read inline at each call site) because three
    separate gates have to agree on it and none of them may carry its own
    copy: ``run_checks.sh``'s live-toolchain gate, this module's
    :func:`check_deck_hash_consistency`, and the ``environment.json`` each
    run writes.
    """
    return json.loads(path.read_text())


def pinned_deck_hash(path: Path = TOOLCHAIN_PATH) -> str:
    """The ``provenance.deck.content_hash`` every committed report must name."""
    return toolchain(path)["deck"]["content_hash"]


#: The deck ties every extracted NMOS body to this global net -- except on a
#: cell in :data:`BODY_TIES_RESOLVED_CELLS`, where it ties to nothing at all
#: any more (see that data's own docstring).
SUBSTRATE_NET = "vsubs"

#: Cells whose own ``build(cell)`` compare proves NMOS body ties, BJT
#: **collector** ties and poly-resistor bulk ties **for real**, because this
#: compared GDS's own drawn substrate taps (or, for an assembled block, its
#: enclosing seam-ring tie) carry every one of those terminals to the real
#: ``VSS`` net instead of the deck's synthetic substrate global (``vsubs``).
#: #312: at ``klt`` 0.2.0 the deck drew no tap layer at all, so this rewrite
#: applied unconditionally to every cell; the 0.6.0 deck resolves a *drawn*
#: tap, and whether one is drawn is a fact about the GDS, not about the device
#: class, so the declaration below is per compared cell, not a global switch.
#:
#: **This flag is about the shared P+ substrate tie only -- not about the BJT
#: base.** A vertical bipolar's base sits in its own local Nwell, tied to VSS
#: (if at all) by a *separate*, local Nwell-to-tap connection that has nothing
#: to do with the substrate ring this flag names; see
#: :data:`BJT_WELL_RESOLVED_CELLS` for that one, declared independently
#: because the two are checked differently (per built sub-cell vs per
#: top-level ``build`` call) and have moved independently before. The
#: measured proof of that split, pre-#516: ``bias_core`` instanced inside
#: ``temp_por_top`` had its BJT **collector** resolve to the real ``VSS``
#: (the assembly's seam ring reaches it, like every other substrate-tied
#: terminal) while its BJT **base** stayed the anonymous, deck-synthesized
#: well net -- ``layout/reports/temp_por_top/extracted.spice``'s
#: ``Q$136 VSS $52 ...`` was collector-then-base-then-emitter, collector
#: real, base still ``$52``. Collapsing the two into one flag reproduced
#: that finding as a false ``device.unmatched`` x10 / ``net.split`` pair
#: the first time it was tested end to end against ``klt lvs`` -- caught by
#: that live run, not by the stdlib unit suite, which has no way to know a
#: geometric fact like this one. #516 redrew the implant layer the deck's
#: tap recognition needs, so more cells resolve from their own drawn
#: geometry now (see below); the two flags still name their cells
#: independently, on separate evidence.
#:
#: This is a property of **this build's own compared layout**, not of a
#: sub-cell's identity. #312's split -- cells resolving only inside the
#: assembly vs cells resolving standalone -- was load-bearing while the
#: deck could only see ``temp_core``'s collector ring (#93) and the
#: assembly's seam-ring tie: ``bias_core``, ``por_comparator`` and
#: ``por_output_chain`` drew guard rings and substrate straps all along,
#: but with no implant on them the deck recognised no tap, so standalone
#: their NMOS bodies/BJT collectors/resistor bulks still landed on the
#: synthetic net (confirmed then, empirically: zero ``VSS`` substitutions,
#: nonzero ``device.body_unverified``, in ``layout/reports/bias_core/
#: lvs.json``) and only the assembly's compare resolved them. #516 put
#: ``Pplus`` on those rings and straps, and each cell's own drawn tie is
#: now a recognised one -- all five resolve standalone, which is why they
#: are all named here. The one cell still rewritten is
#: ``por_comparator_bias_okb_inv``: two MOS and no tap structure at all, so
#: its NMOS body stays on ``vsubs`` standalone and resolves only inside
#: ``por_comparator``'s own compare -- :func:`build` and
#: :func:`build_assembly` pass one ``resolve_body`` value for *everything*
#: a given top-level ``build(cell)`` call emits (every sub-cell it composes,
#: not each sub-cell's own standalone declaration), which is what keeps
#: that distinction possible without a second, disagreeing flag on each
#: sub-cell's own manifest entry.
#:
#: PMOS wells are **not** affected and are not what this flag is about: the
#: deck still has no well-label or tap layer for an Nwell body tie, drawn or
#: not, so every PMOS body is an anonymous well net on every cell in this
#: block, resolved cell included -- confirmed by ``device.body_unverified``
#: still naming every drawn ``pfet`` on ``temp_core``/``temp_por_top``, same
#: as before #312, while the ``nfet`` entry that used to sit beside it is
#: simply gone. A clean LVS on a cell named here therefore proves NMOS body,
#: BJT collector and resistor-bulk ties for real, on top of everything a
#: clean LVS already proved before #312 (device count, sizing, MiM
#: capacitance/connectivity, signal-net topology) -- it still does not prove a
#: PMOS well tie (stays a design-review claim on every cell in this block)
#: and, on its own, does not prove a BJT base tie either -- see
#: :data:`BJT_WELL_RESOLVED_CELLS`.
BODY_TIES_RESOLVED_CELLS = frozenset(
    {
        "temp_core",
        "temp_por_top",
        "bias_core",
        "por_comparator",
        "por_output_chain",
        # #532: the smallest cell in the block joined last -- its own drawn
        # p+ substrate tap (below the NMOS comp) resolves MENN's body to the
        # real VSS standalone, where before #532 it was the one cell left
        # on the anonymous VSUBS rewrite.
        "por_comparator_bias_okb_inv",
    }
)

#: Cells whose own **bipolar array** draws a local Nwell-to-tap connection
#: resolving its shared base to the real ``VSS`` net, independent of
#: :data:`BODY_TIES_RESOLVED_CELLS` above (the substrate/collector tie) and
#: independent of assembly context -- checked against the sub-cell actually
#: being built (``build_passive_cards``'s own ``cell`` argument, the same one
#: in every call site whether standalone or from inside
#: :func:`build_assembly`), never against the top-level cell the way
#: :data:`BODY_TIES_RESOLVED_CELLS` is. ``temp_core`` draws this tap (#93) and
#: its base resolves everywhere it is built, standalone or as
#: ``temp_por_top``'s ``xtemp`` instance. ``bias_core`` joined with #516:
#: its PNP array's Nwell tap ring was COMP+metal all along, but only once
#: #516 put ``Nplus`` on it did the deck recognise the Nwell-to-tap
#: connection -- its ten PNPs' shared base now resolves to the real
#: ``VSS`` standalone, and the manifest's anonymous ``bjt_well`` net
#: (``NWQ``) dissolves into ``VSS`` in its own compare, the same net merge
#: ``temp_core``'s compare has shown since #312. A cell with no
#: ``bipolars`` at all is vacuously excluded.
BJT_WELL_RESOLVED_CELLS = frozenset({"temp_core", "bias_core"})

#: gf180mcu PDK device subcircuit -> the curated deck's device class. The deck
#: draws one generic ``nfet``/``pfet`` class per polarity with no voltage-flavor
#: distinction, so every ``*_03v3`` core device maps onto the same pair.
DEVICE_CLASS = {
    "nfet_03v3": ("M", "nfet"),
    "pfet_03v3": ("M", "pfet"),
}

#: gf180mcu PDK MiM-capacitor subcircuit -> the curated deck's device class.
#:
#: The mapping is not the identity, and the difference is load-bearing. The
#: schematics instantiate the PDK's **4-metal-level** MiM (``..._m3m4_...``,
#: bottom plate on metal 3); ``klt``'s curated deck transcribes only the DRM's
#: "10.4.2 MIM Option B" **5-metal-level** stack (``..._m4m5_...``, bottom plate
#: on Metal4/``FuseTop`` top plate) and declares no other MiM device class, so
#: that is the only variant a drawn cell can be recognised as. Both are the same
#: 2.0 fF/um^2 device with the same drawn plate geometry -- only the metal pair
#: the stack sits on differs -- so the extracted capacitance is unaffected, but
#: the *stack level* the layout draws is the deck's, not the schematic's. Filed
#: generically as klayout-tools#315 (``layout/README.md`` -> "Known deck limits").
CAP_CLASS = {"cap_mim_2f0_m3m4_noshield": "cap_mim_2f0_m4m5_noshield"}

#: The MiM capacitance law, transcribed from the **pinned** deck (see
#: ``layout/toolchain.json``). ``klt``'s ``CapacitorDevice`` computes
#:
#:     C = area_cap_f_um2 * A + perim_cap_f_um * P
#:
#: over the recognised plate overlap's area ``A`` and perimeter ``P``, which
#: its native ``DeviceClassCapacitor`` measures and exposes as the device's
#: own ``A``/``P`` parameters (see :func:`build_cap_cards`, which now declares
#: them on every MiM card for exactly that reason). Both coefficients are
#: properties of the *deck*, not of this block, so both are pinned here
#: alongside the deck hash that fixes them:
#:
#: * :data:`MIM_AREA_CAP_F_UM2` -- the pinned deck's own ``area_cap_f_um2``
#:   for ``cap_mim_2f0_m4m5_noshield``: 1.99 fF/um^2, transcribed from
#:   gf180mcu's ``sm141064.ngspice`` model card (``cap_mim_2f0fF``'s
#:   ``c_cox``), still the PDK's ``MIM_CAP='2'`` default density and the
#:   ``2f0`` in the device name.
#: * :data:`MIM_PERIM_CAP_F_UM` -- the pinned deck's own ``perim_cap_f_um``:
#:   2.383e-16 F/um, the same ``sm141064.ngspice`` model card's ``c_capsw``
#:   fringe term.
#:
#:   **History.** At ``klayout-tools`` v0.2.0 (this block's previous pin) the
#:   deck modelled the official LVS runset's single-term, area-only call --
#:   ``area_cap_f_um2=2.0e-15``, ``perim_cap_f_um=0.0`` -- and this module
#:   pinned exactly that. #312 moved the pin to v0.6.0, whose deck
#:   (``klayout_tools/decks/gf180mcu.py``) carries the ngspice model's full
#:   two-term law instead; both constants below changed with it, read
#:   straight out of that release rather than re-derived. A MiM capacitance
#:   claim made anywhere else in this repo (``spec/``, ``sim/``,
#:   ``layout/postlayout.py``'s ``side_um`` reconstruction) must track
#:   whichever law is pinned here -- #312 audited every such consumer and
#:   found one, :func:`postlayout.emit_cards`'s inverse area solve, which
#:   this change updates to the two-term quadratic inverse (see its own
#:   docstring).
#:
#: This module is stdlib-only by design (no PDK, no klayout, no klt import),
#: so both numbers are transcribed with their provenance rather than read out
#: of the deck; the extracted capacitance is exactly the expression above, so
#: a wrong value here shows up immediately as a ``device.property`` LVS
#: mismatch, not as silence.
MIM_AREA_CAP_F_UM2 = 1.99e-15
MIM_PERIM_CAP_F_UM = 2.383e-16

#: gf180mcu PDK resistor subcircuit -> (extracted device class, sheet rho in
#: ohms per square). One table for **both** poly-resistor families this block
#: draws, because both extract through the same deck device and differ only in
#: the two numbers here:
#:
#: * ``ppolyf_u`` -- the plain unsalicided p+ poly resistor (``Poly2`` +
#:   ``SAB`` + ``RES_MK``, no ``Resistor`` high-rho ID layer). 350 ohm/square
#:   is the curated deck's own value, transcribed there from the PDK's
#:   ``res_extraction.lvs`` / ``gf180mcuD.tech``.
#: * ``ppolyf_u_3k`` -> ``ppolyf_u_1k`` -- the high-sheet-rho family (the same
#:   stack *plus* the ``Resistor`` ID layer). Here the mapping is not the
#:   identity, and the difference is load-bearing: ``_1k``/``_2k``/``_3k`` are
#:   one geometrically identical drawn device that the official LVS runset
#:   resolves through a **deck-level** ``POLY_RES`` option rather than through
#:   any drawn geometry, and ``klt``'s curated deck models only the PDK's own
#:   default for that option (``POLY_RES='1k'``, confirmed by open_pdks' own
#:   variant string "2fF MiM + 1k high sheet rho poly"). So the *drawn* device
#:   is the schematic's, at the schematic's own ``r_width``/``r_length``; only
#:   the sheet resistance the deck attributes to it is the PDK default rather
#:   than the 3k option -- a deliberate fidelity loss in the same spirit as the
#:   NMOS/PMOS body rewrites above. Known and documented in
#:   klayout-tools#299's own non-goals and filed as klayout-tools#323;
#:   ``layout/README.md`` -> "Known deck limits" carries it.
#:
#: This module imports neither ``klt`` nor the PDK, so both sheet rhos are
#: transcribed here with their provenance for the same reason
#: :data:`MIM_AREA_CAP_F_UM2` is. The reference has to state the same
#: resistance the extractor computes from the drawn geometry
#: (``R = rho * L / W``), so a wrong value fails LVS loudly rather than
#: silently.
#:
#: What is deliberately **not** here is how a cell *draws* the thing. Both
#: schematic models are drawn both ways in this block (``bias_core`` strings
#: its ``ppolyf_u_3k`` resistors, ``por_comparator`` serpentines them), so the
#: drawn style is a per-cell layout decision and lives in that cell's own
#: manifest entry as :data:`ResistorFold` -- see :func:`resistor_segments`.
RESISTOR_CLASS = {
    "ppolyf_u": ("ppolyf_u", 350.0),
    "ppolyf_u_3k": ("ppolyf_u_1k", 1000.0),
}


class ResistorFold(NamedTuple):
    """How one cell cuts a long drawn resistor into *recognised bodies*.

    ``klt`` recognises a resistor body as the marker-covered part of the poly
    and solves its ``L``/``W`` from that region's own area and perimeter, which
    leaves a cell two honest ways to draw a resistor far longer than it is
    wide, and this block uses both:

    * ``style="string"`` -- a series string of straight marked segments
      strapped end to end, which extracts as **one device per segment**. The
      strapping nodes are anonymous. ``max_um`` is the hard ceiling on one
      segment (it is what bounds the drawn bank's height) and ``target_um`` is
      the length the split aims for when several counts are legal; ``None``
      means "as long as the ceiling allows", i.e. the fewest segments.
    * ``style="serpentine"`` -- one continuous marked body zig-zagged, which
      extracts as **one device** whose area alone reconstructs the schematic's
      ``r_length`` (``build_cells.py``'s ``_resistor_leg_plan`` draws it and
      owns the corner bookkeeping that makes the area come out exact).

    Either way :func:`resistor_segments` returns the drawn bodies' lengths and
    the reference emits one card each, so the two sides cannot disagree about
    how many devices the layout contains.
    """

    style: str = "string"
    max_um: float = 120.0
    target_um: float | None = None


#: The fold a cell gets when its manifest entry names no ``resistor_fold``.
#: 120 um is ``temp_core``'s rank-2 bank, the first one drawn.
DEFAULT_RESISTOR_FOLD = ResistorFold()

#: The extraction deck recognises one generic ``bjt`` class off the DRM's
#: ``DRC_BJT`` mark layer -- it models no Nplus/Pplus implant, so it cannot
#: tell an NPN from a PNP and does not try (see the deck's own note). The
#: PDK's device name carries the drawn emitter window, which is what fixes the
#: ``AE``/``PE`` the reference declares, so it is read from the name rather
#: than retyped: ``pnp_10p00x10p00`` -> 10.00 x 10.00 um. A schematic that
#: swaps to a different emitter size therefore moves the drawn geometry and the
#: declared parameters together.
BIPOLAR_CLASS = "bjt"
BIPOLAR_NAME_RE = re.compile(r"^(?:npn|pnp)_(\d+)p(\d+)x(\d+)p(\d+)$")

#: How far the drawn ``DRC_BJT`` mark extends beyond the emitter window on every
#: side, in um. The deck's bipolar base region is ``Nwell`` ∩ ``DRC_BJT``, so
#: this margin is exactly what fixes the extracted ``AB``/``PB`` (and, with no
#: drawn collector layer, ``AC``/``PC``). It lives here rather than in
#: ``build_cells.py`` because it is a *device* dimension, not a floorplan one:
#: it has to stay small enough that two neighbouring marks in an array never
#: merge (which would give both devices one shared base region) and large enough
#: to clear the deck's ``bjt.separation.comp.1`` against the array's well tap.
BIPOLAR_BASE_MARGIN_UM = 1.5

#: Layout cell -> how to build its reference netlist from a golden netlist.
#:
#: ``devices`` is in emission order and fixes ``M1``, ``M2``, ... numbering.
#: ``ports`` must match the layout's own extracted pin set (a labelled Metal1
#: net becomes a pin; the substrate net is always one). ``internal`` declares
#: the cell's remaining nets -- unlabelled in the layout, so anonymous in the
#: extracted netlist and matched by topology alone, but still spelled out here
#: so the undeclared-net guard below stays a real check rather than a rubber
#: stamp. ``wells`` groups the PMOS devices that share one drawn Nwell onto one
#: body net. ``caps`` (optional) lists the drawn MiM capacitors, in emission
#: order; their plate nets are the golden card's own two nodes, because every
#: drawn plate in this block is routed onto them (see :func:`cap_plate_nets`).
#:
#: The two remaining drawn classes follow the same pattern. ``resistors`` and
#: ``bipolars`` (both optional) list the cell's poly resistors and vertical
#: bipolars in emission order; ``bjt_well`` names the one drawn Nwell every
#: bipolar's base lands on (anonymous in the extraction, exactly like
#: ``wells``); ``resistor_fold`` (optional, default :data:`DEFAULT_RESISTOR_FOLD`)
#: is how that cell draws a long resistor -- serpentined into one body, or cut
#: into a string of legs at its own ceiling/target (:func:`resistor_segments`).
#: Every
#: card of every class is numbered in one emission sequence, MOS first, so the
#: MOS-only negative controls below can always assume ``cards[0]``/``cards[1]``.
#:
#: ``devices[0]`` and ``devices[1]`` must not share a source net: the
#: ``topology`` negative control re-ties the first device's source to the
#: second's, and if they already agree the "corrupted" reference is identical
#: to the clean one and the control silently stops controlling anything.
CELLS = {
    "por_comparator_bias_okb_inv": {
        "source": "por_comparator.spice",
        "subckt": "por_comparator",
        # design/por_comparator.md, device table: "MENP / MENN -- local
        # inverter producing BIAS_OKB".
        "devices": ["XMENN", "XMENP"],
        # #532: SUBSTRATE_NET is NOT declared any more. The cell's own p+
        # substrate tap strap resolves every body to the real VSS, so
        # `klt extract`'s pin list has no `vsubs` pin -- see temp_core's
        # #312 note above for why a card-less formal port must not be
        # declared.
        "ports": ["BIAS_OK", "BIAS_OKB", "VDD", "VSS"],
        "wells": {"NW1": ["XMENP"]},
        # #532 drew the cell's own n+ well tie strap (to the VDD strap)
        # inside the Nwell it extended to hold it, so the well resolves
        # and the pfet body declares verbatim.
        "resolved_wells": ["NW1"],
    },
    "por_comparator": {
        "source": "por_comparator.spice",
        "subckt": "por_comparator",
        # Every MOS device in design/por_comparator.sch -- 6 pfet + 12 nfet.
        # XMENN/XMENP lead so the topology control has two different sources to
        # work with (see the note above CELLS); they are also the pair the
        # por_comparator_bias_okb_inv sub-cell instance contributes, so the
        # control's defect lands inside the instanced geometry rather than in
        # the parent row.
        #
        # The cell's other three devices -- the sense divider XRTOP/XRBOT/
        # XRHYS (schematic ``ppolyf_u_3k`` poly resistors) -- are drawn for
        # real as of #91 (RES_MK/SAB/Resistor(62,0) marker geometry; see
        # layout/build_cells.py's por_comparator docstring) and extract as
        # the curated deck's ``ppolyf_u_1k`` class (the deck wires only the
        # base + ``_1k`` sheet-rho flavors, not ``_3k`` -- see
        # RESISTOR_CLASS's ``ppolyf_u_3k`` entry above). Their reference
        # cards are listed separately below, in the manifest's own
        # "resistors" key (folded, per that same entry's third element -- see
        # build_passive_cards).
        "devices": [
            "XMENN",
            "XMENP",
            "XMLA",
            "XMLB",
            "XMENSRC",
            "XMI1P",
            "XMI2P",
            "XMINA",
            "XMINB",
            "XMTAIL",
            "XMBD",
            "XMPASS",
            "XMDNB",
            "XMDIB",
            "XMHSW",
            "XMDCMPO",
            "XMI1N",
            "XMI2N",
        ],
        "ports": [
            "BIAS_OK",
            # BIAS_OKB is an internal node of the schematic, but the reused
            # por_comparator_bias_okb_inv sub-cell carries its own Metal1
            # "BIAS_OKB" label, which flattens into this cell and names the net
            # -- and a named top-level net becomes a pin. Declared here so the
            # compare stays exact rather than being papered over by deleting a
            # label from the already-proven sub-cell.
            "BIAS_OKB",
            "IBIAS",
            "POR_RAW",
            "VDD",
            "VREF",
            "VSS",
            # #516: NOT declared any more. This cell's own guard ring and
            # substrate strap carry p+ now, so the deck resolves every body
            # and bulk to the real VSS and `klt extract`'s pin list has no
            # `vsubs` pin -- see temp_core's #312 note above for why a
            # card-less formal port must not be declared.
        ],
        # SNS and SNSB are the sense divider's taps -- internal nets, unlabeled
        # in the layout, matched by topology alone: each now has two device
        # terminals (one MOS -- XMINA's gate / XMHSW's drain -- and one
        # resistor terminal, per the schematic's own node order below) instead
        # of one, now that the divider is drawn for real (#91).
        "internal": ["NBG", "SNS", "SNSB", "N1", "TN", "NA", "CMPO", "VDDA"],
        # Two drawn Nwells: one holds the parent cell's whole PMOS row, the
        # other is the one inside the instanced por_comparator_bias_okb_inv.
        "wells": {
            "NW1": ["XMLA", "XMLB", "XMENSRC", "XMI1P", "XMI2P"],
            "NW2": ["XMENP"],
        },
        # NW1 is tied to VDD by the cell's own drawn n+ tie strap (#516), so
        # its pfet bodies resolve to the real net; NW2 -- the well inside the
        # instanced por_comparator_bias_okb_inv -- carries its own drawn tie
        # since #532 (the inverter draws an n+ strap to its VDD rail inside
        # the well it extends to hold it), so its one pfet resolves too.
        "resolved_wells": ["NW1", "NW2"],
        # design/netlist/por_comparator.spice's own node order for each card
        # (VDD end first, design/por_comparator.md "Sense divider"): XRTOP
        # SNS VDD VSS, XRBOT SNSB SNS VSS, XRHYS VSS SNSB VSS. The third
        # (bulk) node resolves to the schematic's own VSS now that this
        # cell's drawn substrate tie is a recognised p+ tap (#516; see
        # build_passive_cards' bulk_net), and only rewrites to
        # SUBSTRATE_NET where the compared cell has no resolving tap.
        "resistors": ["XRTOP", "XRBOT", "XRHYS"],
        # ...each drawn as one continuous serpentined body rather than a
        # string of separate ones, so each is a single extracted device (#91;
        # build_cells.py's _resistor_leg_plan owns the corner bookkeeping that
        # makes the marked area reconstruct r_length exactly).
        "resistor_fold": ResistorFold(style="serpentine"),
    },
    "bias_core": {
        "source": "bias_core.spice",
        "subckt": "bias_core",
        # Every MOS device in design/bias_core.sch -- 16 pfet + 18 nfet. The
        # cell's other 16 devices are drawn and compared too, as of #90: the 10
        # vertical PNPs in `bipolars`, the 4 poly resistors in `resistors`
        # (folded, so 24 drawn legs) and the 2 MiM caps in `caps` below.
        "devices": [
            # XMBN/XMP1 lead so the topology control has two different sources
            # to work with (see the note above CELLS).
            "XMBN",
            "XMP1",
            "XMP2",
            "XMP3",
            "XMPBN",
            "XMBP",
            "XMPIB",
            "XMPT",
            "XMI1",
            "XMI2",
            "XMS2P",
            "XKA",
            "XMPOK",
            "XMOKA",
            "XMOKB",
            "XMOK2P",
            "XMO1P",
            "XMBN2",
            "XML1",
            "XML2",
            "XMS2N",
            "XKS0",
            "XKS1",
            "XKS2",
            "XKS3",
            "XKS4",
            "XKAN",
            "XKPD",
            "XKICK",
            "XMOL1",
            "XMOL2",
            "XMOKC",
            "XMOK2",
            "XMO1N",
        ],
        # The 10 vertical PNPs, in emission order. XQ1 is the 1x leg and
        # XQ8A..H the 8x leg of the emitter-ratio pair; the layout draws them
        # as a 3x3 common-centroid array with XQ1 at the centre. XQR is the
        # VREF branch's own 1x device.
        "bipolars": ["XQ1", "XQ8A", "XQ8B", "XQ8C", "XQ8D", "XQ8E", "XQ8F",
                     "XQ8G", "XQ8H", "XQR"],
        # The Nwell every drawn PNP's base lands on. All ten share one drawn
        # well (their bases are one node in the schematic), and gf180mcu's
        # curated deck has no well-label layer, so it is anonymous in the
        # extraction and matched by topology -- exactly like `wells` below.
        "bjt_well": "NWQ",
        # The 4 poly resistors, in emission order. Each is drawn as a folded
        # string, so each contributes `resistor_segments()` legs in series
        # joined by anonymous internal nets (XR2.1 ...) -- 24 legs in all.
        "resistors": ["XRT", "XR1", "XR2", "XRZ"],
        # This bank's legs are drawn vertically beside the PMOS row, so they
        # can be much longer than temp_core's rank-2 bank before they set the
        # cell height; 250 um of target keeps XR2's 4104 um to 16 legs rather
        # than the 36 the default ceiling would force.
        "resistor_fold": ResistorFold(
            style="string", max_um=300.0, target_um=250.0
        ),
        # The 2 MiM caps. Both plates of both are routed onto the nodes their
        # golden cards name (#264), so they prove connectivity as well as
        # capacitance -- see `cap_plate_nets`.
        "caps": ["XCC", "XCOK"],
        # #516: NOT declared any more -- see por_comparator's own ports note.
        # This cell's guard ring and substrate strap carry p+ now, so every
        # body/bulk resolves to the real VSS and the extraction has no
        # `vsubs` pin.
        "ports": ["BIAS_OK", "IBIAS", "VDD", "VREF", "VSS"],
        "internal": [
            "PG",
            "PB",
            "NBG",
            "NA",
            "NB",
            "NBTOP",
            "NT",
            "N1",
            "N2",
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
            # The three nets that exist only through a drawn passive. Before
            # #90 they were absent from both sides of the compare because the
            # devices that own them were not drawn: EC ties XR1 to the 8x PNP
            # leg, ER ties XR2 to XQR, NZ ties XRZ to the XCC plate.
            "EC",
            "ER",
            "NZ",
        ],
        # One drawn Nwell holds the whole PMOS row, so every pfet body lands on
        # the same anonymous well net.
        "wells": {
            "NW1": [
                "XMP1",
                "XMP2",
                "XMP3",
                "XMPBN",
                "XMBP",
                "XMPIB",
                "XMPT",
                "XMI1",
                "XMI2",
                "XMS2P",
                "XKA",
                "XMPOK",
                "XMOKA",
                "XMOKB",
                "XMOK2P",
                "XMO1P",
            ]
        },
        # The one drawn Nwell holds every pfet and is tied to VDD by the
        # cell's own drawn n+ tie strap (#516), so the pfet bodies resolve
        # to the real net.
        "resolved_wells": ["NW1"],
    },
    # temp_core: every device of design/netlist/temp_core.spice. The vertical
    # PNPs (XQ1/XQ8A..H) and the poly resistors (XR1/XR2*/XRISO/XRZ) used to be
    # drawn as sibling top cells, outside this compare, because the curated
    # deck could not model them; #93 folded them back in once
    # klayout-tools#222/#223 landed and the marker geometry was drawn. The MiM
    # cap XCC was the last one out, and it is in as of #259 (the "caps" field
    # below), which executes DR-028
    # (spec/decision-records/DR-028-temp-core-xcc-draw-it.md) on the via-stack
    # pattern #264 established for this block's other four MiM cards. Of the
    # two reasons once recorded for leaving it out, only the m3m4 -> m4m5 stack
    # substitution survives (CAP_CLASS below makes it for every golden card
    # here); klayout-tools#314 is closed and a routed MiM plate now does reach
    # the deck's connectivity stack -- see layout/README.md -> "Known deck
    # limits".
    "temp_core": {
        "source": "temp_core.spice",
        "subckt": "temp_core",
        "devices": [
            "XMBD",
            "XMPASS",
            "XMDNB",
            "XMBN1",
            "XMBP",
            "XMBN2",
            "XMCB",
            "XMINVP",
            "XMINVN",
            "XMT",
            "XMI1",
            "XMI2",
            "XML1",
            "XML2",
            "XMS2N",
            "XMS2P",
            "XMP1",
            "XMPC1",
            "XMP2",
            "XMPC2",
            "XMP3",
            "XMPC3",
            "XMSU1",
            "XMSU2",
            "XMSU3",
            "XMDND",
            "XMENPG",
            "XMENPT",
            "XMENCT",
            "XMSU4",
            "XMSU5",
            "XMDN2",
            "XMDNT",
            "XSW5",
            "XSW4",
            "XSW3",
            "XSW2",
            "XSW1",
            "XSW0",
        ],
        # Devices drawn as N interleaved unit fingers (layout/floorplan.md's
        # rank-1 input pair / load mirror and rank-2 cascoded mirror).
        "fingers": {
            "XMI1": 2,
            "XMI2": 2,
            "XML1": 2,
            "XML2": 2,
            "XMP1": 2,
            "XMPC1": 2,
            "XMP2": 2,
            "XMPC2": 2,
            "XMP3": 2,
            "XMPC3": 2,
        },
        # Edge dummy fingers. Drawn-only: they are not in the schematic, so
        # they are declared here rather than derived, and they are the reason
        # LVS still accounts for *every* drawn device.
        "dummies": [
            {"class": "pfet", "l": 4.0, "w": 16.0, "nets": ["NT", "NT", "NT"],
             "well": "NW2"},
            {"class": "pfet", "l": 4.0, "w": 16.0, "nets": ["NT", "NT", "NT"],
             "well": "NW2"},
            {"class": "nfet", "l": 8.0, "w": 4.0, "nets": ["VSS", "VSS", "VSS"]},
            {"class": "nfet", "l": 8.0, "w": 4.0, "nets": ["VSS", "VSS", "VSS"]},
            {"class": "pfet", "l": 4.0, "w": 4.0, "nets": ["VDD", "VDD", "VDD"],
             "well": "NW1"},
            {"class": "pfet", "l": 4.0, "w": 4.0, "nets": ["VDD", "VDD", "VDD"],
             "well": "NW1"},
        ],
        # The R2 gain ladder, the isolation/zero resistors and the PNP array,
        # in the order layout/build_cells.py draws them left to right.
        "resistors": [
            "XR1",
            "XRISO",
            "XRZ",
            "XR2F",
            "XR2T5",
            "XR2T4",
            "XR2T3",
            "XR2T2",
            "XR2T1",
            "XR2T0",
        ],
        # rank 3's centroid array: XQ1 at the centre, the 8 XQ8 units around
        # it. Every one of them is a 10x10 um emitter, which is the whole
        # point of the 8:1 ratio and the one parameter the compare checks.
        "bipolars": [
            "XQ1",
            "XQ8A",
            "XQ8B",
            "XQ8C",
            "XQ8D",
            "XQ8E",
            "XQ8F",
            "XQ8G",
            "XQ8H",
        ],
        # #312: vestigial. temp_core is in BODY_TIES_RESOLVED_CELLS -- its own
        # drawn p+ taps resolve the base ring's VSS tie for real (the base and
        # VSS collapse into one net in a fresh extraction: see
        # BODY_TIES_RESOLVED_CELLS's own docstring), so build_passive_cards no
        # longer rewrites the base to this name at all. Left declared (rather
        # than deleted) as the historical name of the net this cell's base
        # ring collapses into under the v0.2.0 deck's synthetic rewrite, which
        # layout/postlayout.py's leaf_body_ties() still reads for cells whose
        # own committed extracted-parasitics.spice predates this pin move.
        "bjt_well": "NWQ",
        # The cell's one MiM cap, drawn and routed onto its own golden nodes
        # (PG/NZ) since #259 -- see the note above this manifest.
        "caps": ["XCC"],
        "ports": [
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
            # Drawn as routing tracks (and so labelled, and so pins) only
            # since #93 folded the passives in: NC joins XR1 to the eight
            # XQ8 emitters, NZ joins XRZ's free end to XCC's top plate --
            # two device terminals since #259 drew the cap and routed that
            # plate onto it, one before.
            "NC",
            "NZ",
            # #312: NOT declared here, deliberately. temp_core is in
            # BODY_TIES_RESOLVED_CELLS -- no card this cell builds ever emits
            # SUBSTRATE_NET any more (every NMOS body, BJT collector/base and
            # resistor bulk resolves to the schematic's own real net
            # instead), and the real extracted netlist confirms it: `klt
            # extract`'s own pin list for this cell's committed GDS has no
            # `vsubs` pin at all. Declaring it anyway -- true of every other
            # cell in this manifest, all unresolved -- produced a reference
            # with one formal port no card inside it ever touches, which
            # `klt lvs` paired against an unrelated isolated layout net and
            # reported as a name conflict once this cell was itself instanced
            # inside temp_por_top's bigger net graph (never reproduced at
            # this cell's own, much simpler, standalone scale).
        ],
        # Two drawn Nwells: the input pair's own well is biased to the tail
        # node NT, every other PMOS sits in the VDD well.
        "wells": {
            "NW1": [
                "XMBP",
                "XMCB",
                "XMINVP",
                "XMT",
                "XMS2P",
                "XMP1",
                "XMPC1",
                "XMP2",
                "XMPC2",
                "XMP3",
                "XMPC3",
                "XMSU1",
                "XMENPG",
                "XMSU4",
            ],
            "NW2": ["XMI1", "XMI2"],
        },
        # NOT in resolved_wells before #532: temp_core drew no Nwell tie at
        # all (#516's curation measured this -- no guard ring, no tap strap,
        # no well tie; filed as #532), so its drawn wells stayed anonymous
        # and its pfet bodies stayed the per-well rewrite. #532 drew one n+
        # tie strap per equal-depth run above the PMOS row, inside each
        # well, each carried to that well's own bias net -- so both wells
        # now resolve, and the compare proves the tie for real: NW2's strap
        # lands on the NT track, so a strap that reached VDD instead would
        # surface as an NT/VDD topology mismatch, not a silent pass.
        "resolved_wells": ["NW1", "NW2"],
        # Which net each resolved well's tie reaches -- the body a *drawn
        # dummy* finger declares, whose well-biased body has no schematic
        # card to read it from. NW1 rides the VDD rail like every pfet
        # bulk in this block; NW2 rides NT, the input pair's tail node,
        # because the schematic bulk of the pair is NT (design/netlist/
        # temp_core.spice declares it so) and the drawn tie must follow the
        # bulk the circuit was simulated with; a VDD tie would change the
        # pair's body bias, not just its name.
        "well_ties": {"NW1": "VDD", "NW2": "NT"},
    },
    "por_output_chain": {
        "source": "por_output_chain.spice",
        "subckt": "por_output_chain",
        # Every MOS device in design/por_output_chain.sch -- 14 pfet + 14 nfet.
        # The cell's other 2 devices are the MiM caps XCDG/XCTIM, now drawn and
        # compared as well -- see this manifest's own `caps` field below.
        "devices": [
            # XMBD/XMPD lead so the topology control has two different sources
            # to work with (see the note above CELLS). XMBD first is not
            # incidental: it is DR-010's always-on IBIAS mirror diode, so it is
            # also the device the device-param control perturbs.
            "XMBD",
            "XMPD",
            "XMN1",
            "XMND",
            "XMDGNT",
            "XMDGNI",
            "XMG1N",
            "XMG2N",
            "XMDIS",
            "XMDANT",
            "XMDBNI",
            # XMRLK -- the issue #56 / DR-016 release latch on ND1.
            "XMRLK",
            "XMNAN1",
            "XMNAN2",
            "XMON",
            "XMP2",
            "XMDGPT",
            "XMPT",
            "XMDBPT",
            "XMDGPI",
            "XMG1P",
            "XMG2P",
            "XMTSW",
            "XMDAPI",
            "XMNAP1",
            "XMNAP2",
            "XMAST",
            "XMOP",
        ],
        # The cell's 2 MiM caps, in emission order (fixes C1..C5 numbering).
        # XCTIM is m=4, so it contributes 4 drawn units; the layout draws the
        # same 5 plates from the same golden c_width/c_length. Every plate is
        # routed onto the node its own card names (#264; see `cap_plate_nets`),
        # so they prove connectivity as well as capacitance. Both schematic
        # plate nodes (NDG, TIM) also carry MOS terminals, so no net depends on
        # them.
        "caps": ["XCDG", "XCTIM"],
        # #516: NOT declared any more -- see por_comparator's own ports note.
        "ports": ["IBIAS", "POR_RAW", "RESETn", "VDD", "VSS"],
        "internal": [
            "PDN",
            "NDL",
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
        ],
        # One drawn Nwell holds the whole PMOS row, XMOP included.
        "wells": {
            "NW1": [
                "XMPD",
                "XMP2",
                "XMDGPT",
                "XMPT",
                "XMDBPT",
                "XMDGPI",
                "XMG1P",
                "XMG2P",
                "XMTSW",
                "XMDAPI",
                "XMNAP1",
                "XMNAP2",
                "XMAST",
                "XMOP",
            ]
        },
        # Tied to VDD by the cell's own drawn n+ tie strap (#516), so its
        # pfet bodies resolve to the real net.
        "resolved_wells": ["NW1"],
    },
}

#: temp_por_top: the block-level assembly (#72). Unlike every entry above, it
#: lists no devices of its own -- it is *composed* from the four sub-cell
#: manifests, with each instance's nets renamed through the golden top-level
#: netlist's own port mapping (``build_assembly`` below). That is the point:
#: the assembled reference cannot drift from the four cells it assembles,
#: because it is generated from them and from
#: ``design/netlist/temp_por_top.spice``'s own instance lines, not retyped.
#:
#: Everything the four cells leave outside the curated deck's device coverage
#: (klayout-tools#219/#222) is still outside it here, and now all of it at once
#: -- ``layout/README.md`` -> "Known deck limits" carries the list. What the
#: cells *do* draw comes through unchanged, including ``por_output_chain``'s 5
#: drawn MiM units: extraction is flat, so they land in this cell's compare too.
CELLS["temp_por_top"] = {
    "source": "temp_por_top.spice",
    "subckt": "temp_por_top",
    #: instance name in design/temp_por_top.sch -> the cell it instances.
    "assembly": [
        ("xbias", "bias_core"),
        ("xcmp", "por_comparator"),
        ("xpor", "por_output_chain"),
        ("xtemp", "temp_core"),
    ],
    # The ratified 5-pad pinout, in the ratified order (spec/target-spec.md
    # § "Electrical interface"). Checked against design/netlist/
    # temp_por_top.spice's own .subckt line by build_assembly -- the same
    # assertion design/netlist.py --check makes at the schematic level -- so
    # this list cannot silently drift from the spec.
    #
    # #312: no SUBSTRATE_NET entry here, deliberately -- see temp_core's own
    # "ports" list for the full explanation. temp_por_top is in
    # BODY_TIES_RESOLVED_CELLS too (its own seam-ring tie resolves every
    # instanced sub-cell's NMOS bodies/BJT ties/resistor bulks the same way,
    # confirmed by `klt extract`'s own pin list on the committed GDS: no
    # `vsubs` pin), and this is the one cell where declaring a card-less
    # formal port actually broke `klt lvs` (a false topology conflict against
    # an unrelated isolated layout net), not merely a cosmetic mismatch from
    # the single-cell case.
    "ports": ["VDD", "VSS", "PTAT", "CTAT", "RESETn"],
    # The four nets that cross between instances and stay inside the block.
    "internal": ["IBIAS", "VREF", "BIAS_OK", "POR_RAW"],
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _display_path(path: Path) -> Path:
    """``path`` relative to the repo root when it is inside it, else as given."""
    try:
        return path.relative_to(REPO_ROOT)
    except ValueError:
        return path


SUBCKT_RE = re.compile(r"^\.subckt\s+(\S+)\s+(.*)$", re.IGNORECASE)
ENDS_RE = re.compile(r"^\.ends\b", re.IGNORECASE)
UNIT_RE = re.compile(r"^([0-9.eE+-]+)\s*([a-zA-Z]*)$")

SI_SUFFIX = {"": 1.0, "u": 1e-6, "um": 1e-6, "n": 1e-9, "m": 1e-3, "p": 1e-12}


class ReferenceError(Exception):
    pass


def logical_lines(text: str) -> list[str]:
    """Join SPICE ``+`` continuations; drop comments and blanks."""
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("*"):
            continue
        if line.lstrip().startswith("+"):
            if not out:
                raise ReferenceError("continuation line with nothing to continue")
            out[-1] = f"{out[-1]} {line.lstrip()[1:].strip()}"
        else:
            out.append(line.strip())
    return out


def subckt_body(text: str, name: str) -> list[str]:
    body: list[str] = []
    inside = False
    for line in logical_lines(text):
        match = SUBCKT_RE.match(line)
        if match:
            inside = match.group(1) == name
            continue
        if ENDS_RE.match(line):
            if inside:
                return body
            inside = False
            continue
        if inside:
            body.append(line)
    raise ReferenceError(f"subcircuit {name!r} not found")


def to_um(value: str) -> float:
    match = UNIT_RE.match(value)
    if not match:
        raise ReferenceError(f"cannot parse dimension {value!r}")
    number, suffix = match.groups()
    scale = SI_SUFFIX.get(suffix.lower())
    if scale is None:
        raise ReferenceError(f"unsupported unit suffix in {value!r}")
    return float(number) * scale * 1e6


def format_um(value_um: float) -> str:
    text = f"{value_um:.4f}".rstrip("0").rstrip(".")
    return f"{text or '0'}U"


def resistor_fold(cell: str) -> ResistorFold:
    """The fold policy ``cell``'s manifest asks for (see :data:`ResistorFold`).

    One lookup for both sides of the compare: ``build_cells.py`` draws the legs
    this returns and :func:`build_passive_cards` declares them, so a cell can
    never draw one fold and declare another.
    """
    return CELLS[cell].get("resistor_fold", DEFAULT_RESISTOR_FOLD)


def resistor_segments(
    length_um: float, fold: ResistorFold = DEFAULT_RESISTOR_FOLD
) -> list[float]:
    """The drawn recognised bodies one schematic resistor becomes, in um.

    A long resistor need not be one extracted device, and in this block it is
    one or several depending on how its cell draws it (:data:`ResistorFold`):

    * ``style="serpentine"`` -- one continuous marked body. The extractor
      solves ``L``/``W`` from the region's own area and perimeter, and
      ``build_cells.py``'s ``_resistor_leg_plan`` draws the zig-zag so that
      area reconstructs ``r_length`` exactly, corners included. One body, so
      this returns ``[length_um]`` and the reference emits one card.
    * ``style="string"`` -- a series string of straight marked legs strapped
      end to end (exactly as a real PDK resistor array is), each of which
      extracts as its own two-terminal device, with the split below. It is the
      same "describe the device the way the deck can see it" move ``fingers``
      already makes for a matched MOS pair.

    Three constraints pick a *string*'s split, and this is the single place
    they are applied -- ``build_cells.py`` draws what this returns:

    * **an even leg count**, so the string's two free ends come out at the same
      end of the array (leg *i* is strapped to *i+1* alternately at the top and
      the bottom) and both terminals escape to the routing channel without
      crossing it;
    * **an exact whole number of database units per leg** -- the drawn leg and
      the declared resistance are the same number, not a rounding of one. A leg
      that did not round-trip on the 1 nm grid would make the drawn resistance
      differ from the stated one, which LVS reports as a ``device.property``
      mismatch nobody could act on. Raises rather than rounding silently;
    * no leg longer than ``fold.max_um``, and as close to ``fold.target_um`` as
      the first two allow. With no target the fewest legs win, which is the
      longest legs the ceiling permits.

    Leg length falls monotonically as the leg count rises, so the first
    candidate at or below the target is the last one worth considering.
    """
    if length_um <= 0.0:
        raise ReferenceError(f"resistor length {length_um} is not positive")
    if fold.style == "serpentine":
        return [length_um]
    if fold.style != "string":
        raise ReferenceError(f"unknown resistor fold style {fold.style!r}")
    total_nm = round(length_um * 1000.0)
    if abs(total_nm - length_um * 1000.0) > 1e-6:
        raise ReferenceError(
            f"resistor length {length_um} um is not a whole number of nm"
        )
    target_um = fold.max_um if fold.target_um is None else fold.target_um
    best: tuple[float, int, float] | None = None
    for legs in range(2, total_nm + 1, 2):
        if total_nm % legs:
            continue
        leg_um = total_nm / legs / 1000.0
        if leg_um > fold.max_um:
            continue
        distance = abs(leg_um - target_um)
        if best is None or distance < best[0]:
            best = (distance, legs, leg_um)
        if leg_um <= target_um:
            break
    if best is None:
        raise ReferenceError(
            f"cannot fold {length_um} um into an even number of legs of "
            f"<= {fold.max_um} um each on the 1nm grid -- the length has no "
            "even divisor that small"
        )
    return [best[2]] * best[1]


def _parse_cards(
    body: list[str], classify: Callable[[str], str | None]
) -> dict[str, dict]:
    """Shared ``X<name> node... <model> k=v ...`` SPICE X-card parsing loop.

    Splits each line's whitespace-separated fields, partitions ``key=value``
    params (lowercased key, quote-stripped value) into ``params``, and calls
    ``classify(field)`` on each remaining field until it returns non-``None``
    -- that field becomes ``model`` and everything collected before it
    becomes ``nodes``. Fields after ``model`` is found (other than further
    ``k=v`` params) are dropped. A line whose fields never satisfy
    ``classify`` is skipped entirely (not a card this deck can model).
    """
    cards: dict[str, dict] = {}
    for line in body:
        fields = line.split()
        if not fields[0].upper().startswith("X"):
            continue
        params: dict[str, str] = {}
        nodes: list[str] = []
        model: str | None = None
        for field in fields[1:]:
            if "=" in field:
                key, _, value = field.partition("=")
                params[key.lower()] = value.strip("'\"")
            elif model is None and classify(field) is not None:
                model = field
            elif model is None:
                nodes.append(field)
        if model is None:
            continue
        cards[fields[0]] = {"nodes": nodes, "model": model, "params": params}
    return cards


def parse_devices(body: list[str]) -> dict[str, dict]:
    """Parse ``X<name> d g s b <model> k=v ...`` MOS cards into a dict by name."""
    return _parse_cards(body, lambda field: field if field in DEVICE_CLASS else None)


def parse_capacitors(body: list[str]) -> dict[str, dict]:
    """Parse ``X<name> p1 p2 <model> c_width=.. c_length=.. m=..`` MiM cap cards.

    Same shape as :func:`parse_devices`, scoped to :data:`CAP_CLASS` instead of
    :data:`DEVICE_CLASS` -- the one other device class the curated deck now
    recognises that this repo draws as more than one instance per manifest
    entry (``m=`` -- see :func:`cap_units`).
    """
    return _parse_cards(body, lambda field: field if field in CAP_CLASS else None)


def parse_passives(body: list[str]) -> dict[str, dict]:
    """Parse the golden netlist's resistor and bipolar cards.

    Same shape as :func:`parse_devices`, for the two non-MOS device classes
    the curated deck grew recognition for (klayout-tools#222/#223): a
    ``ppolyf_u`` poly resistor (``X<name> a b bulk ppolyf_u r_width= r_length=``)
    and a vertical bipolar (``X<name> c b e pnp_WWpWWxHHpHH``). Everything
    else -- notably the MiM cap, whose model has no counterpart in the deck --
    is skipped here and picked up by nothing, which is exactly what
    ``layout/README.md`` records as still outside the compare.
    """

    def classify(field: str) -> str | None:
        if field in RESISTOR_CLASS or BIPOLAR_NAME_RE.match(field):
            return field
        return None

    passives = _parse_cards(body, classify)
    for name, device in passives.items():
        kind = "resistor" if device["model"] in RESISTOR_CLASS else "bipolar"
        passives[name] = {
            "kind": kind,
            "nodes": device["nodes"],
            "model": device["model"],
            "params": device["params"],
        }
    return passives


def emitter_window_um(model: str) -> tuple[float, float]:
    """The drawn emitter window a gf180mcu bipolar's device name states, in um.

    ``pnp_10p00x10p00`` -> ``(10.0, 10.0)``. Both the drawn geometry
    (``build_cells.py``) and the declared ``AE``/``PE``
    (:func:`build_passive_cards`) come from here, so a schematic that swaps to
    a different emitter size moves them together.
    """
    match = BIPOLAR_NAME_RE.match(model)
    if not match:
        raise ReferenceError(f"cannot read an emitter size out of {model!r}")
    whole_w, frac_w, whole_l, frac_l = match.groups()
    return float(f"{whole_w}.{frac_w}"), float(f"{whole_l}.{frac_l}")


def emitter_area_um2(model: str) -> float:
    """The drawn emitter area a gf180mcu bipolar's device name states."""
    width, length = emitter_window_um(model)
    return width * length


def subckt_ports(text: str, name: str) -> list[str]:
    """The formal port list of ``.subckt <name> ...`` in ``text``.

    ``key=value`` default parameters on the header are not ports and are
    dropped, the same way :func:`_parse_cards` drops them on an ``X`` card.
    """
    for line in logical_lines(text):
        match = SUBCKT_RE.match(line)
        if match and match.group(1) == name:
            return [t for t in match.group(2).split() if "=" not in t]
    raise ReferenceError(f"subcircuit {name!r} not found")


class Card(NamedTuple):
    """One plain-element card, before it is numbered and formatted.

    ``prefix`` is the SPICE element letter the emitted card gets (``M`` for a
    schematic MOS, ``MD`` for a drawn-only dummy finger, ``R``, ``Q``).
    ``value`` is the positional value a SPICE ``R``/``C`` card carries between
    its nodes and its model token (``R1 a b w 3500 ppolyf_u``); ``None`` for
    an element whose value is entirely in ``params`` (``M``, ``Q``).

    A ``Q`` card **must** carry at least one ``key=value`` parameter: with a
    bare model token and nothing after it, ``NetlistSpiceReader`` reads the
    model name as a fourth (substrate) node and falls back to its built-in
    ``BJT`` device class, which then fails to pair with the extracted ``bjt``
    class for a reason no mismatch entry explains. ``AE`` is emitted for
    every bipolar, which is also the one parameter the compare checks.
    """

    prefix: str
    klass: str
    nodes: list[str]
    value: str | None = None
    params: tuple[tuple[str, str], ...] = ()


def mos_card(prefix: str, klass: str, nodes: list[str], length_um: float, width_um: float) -> Card:
    return Card(
        prefix,
        klass,
        nodes,
        None,
        (("L", format_um(length_um)), ("W", format_um(width_um))),
    )


def build_cards(cell: str, rename=None, resolve_body: bool = False) -> list[Card]:
    """Every device card one manifest entry contributes, before numbering.

    ``rename`` (used only by :func:`build_assembly`) maps this cell's own net
    names into the enclosing cell's. It is applied *after* the undeclared-net
    guard below, so a sub-cell's manifest still has to declare every net its
    own devices touch -- assembling it cannot launder an undeclared net.

    ``resolve_body`` (see :data:`BODY_TIES_RESOLVED_CELLS`) is a property of
    the *top-level* ``build(cell)`` call this one serves, not of this
    particular ``cell`` argument's own identity -- :func:`build_assembly`
    passes its own caller's value straight through to every sub-cell it
    composes, so ``bias_core`` built standalone and ``bias_core`` built as
    ``temp_por_top``'s ``xbias`` instance can answer this differently without
    either one's manifest entry disagreeing with itself.
    """
    spec = CELLS[cell]
    devices = parse_devices(subckt_body(golden_text(spec["source"]), spec["subckt"]))

    # Wells whose drawn n+ tie (#516) resolves their pfet bodies to the real
    # schematic net. Unlike the substrate tie this is always the cell's own
    # drawn geometry -- a well is local, an enclosing assembly cannot tie it
    # -- so it needs no build()-call parameter, only this per-manifest
    # declaration. See the PMOS-body bullet in this module's header.
    resolved_wells = set(spec.get("resolved_wells", ()))
    # The net each resolved well's tie reaches, for dummy fingers (below) --
    # a source-following well like temp_core's NW2 rides its devices' own
    # source net, not VDD (#532). Wells absent here tie to VDD, which every
    # other resolved well in this block does.
    well_ties = spec.get("well_ties", {})

    well_of: dict[str, str] = {}
    for well, members in spec.get("wells", {}).items():
        for member in members:
            well_of[member] = well

    ports = list(spec["ports"])
    known_nets = declared_nets(spec)

    fingers = spec.get("fingers", {})

    def out(net: str) -> str:
        return net if rename is None else rename(net)

    cards: list[Card] = []
    for name in spec["devices"]:
        if name not in devices:
            raise ReferenceError(f"{cell}: device {name!r} not in {spec['source']}")
        device = devices[name]
        if len(device["nodes"]) != 4:
            raise ReferenceError(f"{cell}: {name} is not a 4-terminal device")
        letter, klass = DEVICE_CLASS[device["model"]]

        # The curated deck extracts one drawn device per drawn gate: it models
        # neither multi-finger (nf) nor multiplied (m) devices, so a reference
        # that quietly carried either would compare against a layout that
        # cannot represent it.
        for param in ("nf", "m"):
            value = device["params"].get(param, "1")
            if float(value) != 1.0:
                raise ReferenceError(
                    f"{cell}: {name} has {param}={value}; the curated gf180mcu "
                    "deck models only single-finger, unmultiplied devices"
                )

        drain, gate, source_node, body = device["nodes"]
        if klass == "nfet":
            # schematic `body` is already the right net to declare once this
            # cell's own drawn taps resolve it for real (resolve_body) --
            # leave it as the golden netlist wrote it rather than rewriting
            # to the deck's synthetic substrate global. See
            # BODY_TIES_RESOLVED_CELLS for why this is a build()-call
            # parameter, not a property of `cell` alone.
            if not resolve_body:
                body = SUBSTRATE_NET
        else:
            if name not in well_of:
                raise ReferenceError(f"{cell}: {name} is not assigned to a well")
            # Same shape as the nfet branch, per well instead of per cell:
            # a well named in the manifest's `resolved_wells` has a drawn
            # n+ tie (#516) that carries it to the real schematic net, so
            # the golden body node declares verbatim; every other well is
            # still an anonymous, deck-synthesized net (see the PMOS-body
            # bullet in this module's header).
            body = (
                device["nodes"][3]
                if well_of[name] in resolved_wells
                else well_of[name]
            )

        nodes = [drain, gate, source_node, body]
        require_declared_nets(cell, name, nodes, known_nets)

        # A matched device drawn as N interleaved unit fingers extracts as N
        # devices: the curated deck runs no device-combination step, so N
        # parallel fingers never fold back into one W. The reference therefore
        # emits the same N parallel devices of W/N -- the same electrical
        # device, described the way the deck can see it. Filed upstream as
        # tool friction; see layout/README.md -> "Known deck limits".
        count = int(fingers.get(name, 1))
        for finger in range(count):
            cards.append(
                mos_card(
                    letter,
                    klass,
                    [out(net) for net in nodes],
                    to_um(device["params"]["l"]),
                    to_um(device["params"]["w"]) / count,
                )
            )
            del finger

    for dummy in spec.get("dummies", []):
        klass = dummy["class"]
        drain, gate, source_node = dummy["nets"]
        if klass == "nfet":
            # A dummy finger is drawn-only -- there is no schematic device to
            # read a body node from -- but it shares the same local tap
            # geometry as every real NMOS in this cell, so on a resolved cell
            # (see BODY_TIES_RESOLVED_CELLS) it resolves the same way every
            # other NMOS body here does: to the real "VSS" every schematic
            # instance in this block ties its own body to.
            body = "VSS" if resolve_body else SUBSTRATE_NET
        elif dummy["well"] in resolved_wells:
            # Same story in a resolved well: to the net the well's own tie
            # strap reaches -- VDD for every rail well, and the pair's tail
            # node for temp_core's source-following NW2 (#532's well_ties).
            body = well_ties.get(dummy["well"], "VDD")
        else:
            body = dummy["well"]
        nodes = [drain, gate, source_node, body]
        cards.append(
            mos_card(
                "MD",
                klass,
                [out(net) for net in nodes],
                float(dummy["l"]),
                float(dummy["w"]),
            )
        )

    cards.extend(build_passive_cards(cell, known_nets, out, resolve_body))
    cards.extend(build_cap_cards(cell, out, known_nets))
    return cards


def build_passive_cards(
    cell: str, known_nets: set[str], out, resolve_body: bool = False
) -> list[Card]:
    """The resistor and bipolar cards one manifest entry contributes.

    Both device classes were outside the curated deck when these cells were
    first drawn and are inside it now (klayout-tools#222/#223/#225); what the
    layout owns, and what this function mirrors, is the *marker* geometry that
    makes the deck recognise them.

    Two deck-imposed rewrites used to happen here unconditionally, exactly
    parallel to the MOS body rewrite at the top of this module -- and, like
    that one, now conditional on ``resolve_body`` (see
    :data:`BODY_TIES_RESOLVED_CELLS`):

    * a poly resistor's bulk terminal goes to the substrate global, because the
      deck extracts it with ``'W' => sub`` and there was no drawn tap to derive
      anything else from;
    * a vertical bipolar's **collector** goes to the same global (the DRM's
      vertical device has no drawn collector layer -- its collector *is* the
      substrate), and its **base** goes to the anonymous net of the drawn
      Nwell it sits in, because the deck never joined ``Nwell`` to ``Contact``
      and so could not see the base ring's tie.

    The schematic ties both to ``VSS``, and on a resolved cell the layout now
    does too, for real -- a drawn tap (or, for an assembled block, its own
    seam-ring tie) carries the resistor bulk, the bipolar collector *and* the
    bipolar base to the same real ``VSS`` net the schematic names, so
    ``resolve_body=True`` simply declares the schematic's own nodes verbatim
    instead of rewriting them. On an unresolved cell nothing has changed: the
    layout still ties both to a global no check in this flow proves, and the
    rewrite below still describes that.

    A resistor is drawn one of two ways, and the cell's own
    :data:`ResistorFold` decides which (not the schematic model -- both models
    are drawn both ways in this block): a **series string** of straight marked
    segments strapped end to end, which ``klt`` extracts as one device per
    segment with anonymous intermediate nodes, or one continuous body
    **serpentined**, which it extracts as a single device whose marked area
    alone reconstructs the schematic's ``r_length``
    (``build_cells.py``'s ``_resistor_leg_plan``). Both are real
    single-source-of-truth translations of the same golden
    ``r_length``/``r_width``: :func:`resistor_segments` returns the drawn
    bodies either way and one card is emitted per body.

    ``AE`` -- the drawn emitter window's area -- is declared on every ``Q``
    card and is not optional: KLayout treats it as the bipolar class's
    *primary* parameter, and a card that omits it defaults it to zero, which
    does not pair against the extracted device at all. Worse, on the circuit
    sizes this repo compares it does not surface as ``device.property``: it
    degrades into ``device.unmatched`` plus a ``net.merged``/``net.split``
    cascade, the same mis-localisation klayout-tools#282 records for a MOS
    parameter defect. It comes out of the PDK subcircuit's own name
    (:func:`emitter_window_um`), so the reference stays derived from the
    schematic.

    ``PE``/``AB``/``PB``/``AC``/``PC``/``NE`` are deliberately **not**
    declared. The extractor measures them off the drawn geometry -- the
    emitter's perimeter, and the base region ``Nwell`` ∩ ``DRC_BJT`` -- and the
    comparer does not treat any of them as primary, so declaring them would put
    drawn-geometry constants into a schematic-derived reference for no checking
    benefit. That last part is measured, not assumed: a reference built with a
    deliberately wrong ``PE`` on one bipolar still reports **match**, so a
    declared ``PE`` would be a number no check answers for. If a later ``klt``
    starts comparing them, LVS fails loudly and this is where the fix goes;
    :data:`BIPOLAR_BASE_MARGIN_UM` is what fixes the base values today.
    """
    spec = CELLS[cell]
    passives = parse_passives(
        subckt_body(golden_text(spec["source"]), spec["subckt"])
    )
    cards: list[Card] = []

    for name in spec.get("resistors", []):
        if name not in passives or passives[name]["kind"] != "resistor":
            raise ReferenceError(f"{cell}: resistor {name!r} not in {spec['source']}")
        device = passives[name]
        klass, sheet_rho = RESISTOR_CLASS[device["model"]]
        if len(device["nodes"]) != 3:
            raise ReferenceError(f"{cell}: {name} is not a 3-terminal resistor")
        require_unit_multiplier(cell, name, device)
        head, tail, bulk = device["nodes"]
        require_declared_nets(cell, name, (head, tail), known_nets)
        if bulk != "VSS":
            raise ReferenceError(
                f"{cell}: {name}'s bulk node is {bulk!r}; the deck ties every "
                "drawn resistor's bulk to its substrate global"
            )
        bulk_net = bulk if resolve_body else SUBSTRATE_NET
        width = to_um(device["params"]["r_width"])
        length_um = to_um(device["params"]["r_length"])
        # One card per drawn recognised body: a serpentine is one body, a
        # string is one per segment. The series nodes between segments are
        # unlabelled straps in the layout, so they are anonymous in the
        # extracted netlist and matched by topology alone. They are *derived*
        # from the split, not declared, so a manifest can never disagree with
        # the drawn string about how many there are.
        segments = resistor_segments(length_um, resistor_fold(cell))
        nets = [head] + [f"{name}.{i}" for i in range(1, len(segments))] + [tail]
        for index, length in enumerate(segments):
            cards.append(
                Card(
                    "R",
                    klass,
                    [out(nets[index]), out(nets[index + 1]), out(bulk_net)],
                    f"{length / width * sheet_rho:.10g}",
                )
            )

    for name in spec.get("bipolars", []):
        if name not in passives or passives[name]["kind"] != "bipolar":
            raise ReferenceError(f"{cell}: bipolar {name!r} not in {spec['source']}")
        device = passives[name]
        if len(device["nodes"]) != 3:
            raise ReferenceError(f"{cell}: {name} is not a 3-terminal bipolar")
        require_unit_multiplier(cell, name, device)
        collector, base, emitter = device["nodes"]
        require_declared_nets(cell, name, (emitter,), known_nets)
        # Collector (substrate tie) and base (local Nwell tie) resolve
        # independently of each other -- two different pieces of drawn
        # geometry, two different flags. See BODY_TIES_RESOLVED_CELLS's own
        # docstring for the measured case (bias_core inside temp_por_top,
        # pre-#516) where one resolved and the other did not.
        if resolve_body:
            collector_net = collector
        else:
            if collector != "VSS":
                raise ReferenceError(
                    f"{cell}: {name}'s collector is {collector!r}; the deck "
                    "draws no collector layer and ties every bipolar's "
                    "collector to its substrate global"
                )
            collector_net = SUBSTRATE_NET
        if cell in BJT_WELL_RESOLVED_CELLS:
            base_net = base
        else:
            well = spec.get("bjt_well")
            if well is None:
                raise ReferenceError(
                    f"{cell}: {name} needs a bjt_well in the manifest"
                )
            base_net = well
        area = emitter_area_um2(device["model"])
        cards.append(
            Card(
                "Q",
                BIPOLAR_CLASS,
                [out(collector_net), out(base_net), out(emitter)],
                None,
                (("AE", f"{area:.10g}P"),),
            )
        )

    return cards


def require_unit_multiplier(cell: str, name: str, device: dict) -> None:
    """Reject a golden card with ``m=`` > 1 on a class drawn one-per-card.

    The curated deck runs no device-combination step and models no multiplier,
    so a multiplied resistor or bipolar would have to be drawn as *m* separate
    devices. Nothing in this block needs that yet, and guessing at it silently
    would be a drawn/declared divergence; :func:`cap_units` is where the MiM
    caps' equivalent is handled explicitly.
    """
    value = float(device["params"].get("m", "1"))
    if value != 1.0:
        raise ReferenceError(
            f"{cell}: {name} has m={device['params']['m']}; the curated "
            "gf180mcu deck models no device multiplier"
        )


def declared_nets(spec: dict) -> set[str]:
    """Every net a manifest entry declares: ports | wells | internal | bjt_well.

    The one place this set is built (the ``CELLS`` comment explains what
    belongs in each list), so every :func:`require_declared_nets` guard in a
    build answers the same manifest. A future manifest key that declares a net
    belongs here. :func:`build_renames`' block-net check is deliberately a
    separate guard over a narrower set (ratified ports | ``internal``), not a
    site this helper missed.
    """
    nets = set(spec["ports"]) | set(spec.get("wells", {}))
    nets |= set(spec.get("internal", []))
    if spec.get("bjt_well"):
        nets.add(spec["bjt_well"])
    return nets


def require_declared_nets(
    cell: str, name: str, nets: Iterable[str], known_nets: set[str]
) -> None:
    """Reject a device that touches a net the manifest never declared.

    Every net any emitted card names has to be spelled out in the manifest --
    ``ports``, ``wells``, ``internal`` or ``bjt_well`` -- so that, per the
    ``CELLS`` comment above, ``internal`` stays "a real check rather than a
    rubber stamp": a card naming an undeclared net emits a reference the
    layout can never match, which reads as a layout bug. Guards only raise;
    they never contribute a card.
    """
    unknown = [net for net in nets if net not in known_nets]
    if unknown:
        raise ReferenceError(
            f"{cell}: {name} touches undeclared net(s) {', '.join(unknown)} "
            "-- add them to the manifest's ports/wells/internal/bjt_well"
        )


def cap_units(cap: dict) -> int:
    """How many drawn devices one golden MiM card's ``m=`` multiplier is.

    The curated deck runs no device-combination step and models no multiplier,
    so ``m=4`` is four drawn capacitors of the card's own ``c_width`` x
    ``c_length`` -- the same treatment ``fingers`` gives a multi-finger MOS.
    """
    value = float(cap["params"].get("m", "1"))
    if value != int(value) or value < 1:
        raise ReferenceError(f"MiM multiplier m={value} is not a positive integer")
    return int(value)


def cap_plate_nets(cap: dict) -> list[str]:
    """The two schematic nets one drawn MiM card's plates land on.

    Before #264 this synthesized a per-instance isolated net pair
    (``XCDG.NDG``, ``XCTIM.3.VSS``): the ``klt`` revision these cells were
    first drawn against registered a recognised capacitor's plates as their
    own self-connected connectivity nodes, with the top plate's layer outside
    the deck's metal stack entirely, so *no* drawn routing could put either
    plate on a schematic net (klayout-tools#314). That limitation is fixed
    upstream (closed; the deck's ``CapacitorDevice`` now carries
    ``top_plate_via`` / ``top_plate_via_metal``, i.e. ``Via4`` up to
    ``Metal5``) **and** the plates in ``bias_core``/``por_output_chain`` are
    now drawn routed onto them (``build_cells.py``'s ``_cap_bottom_route`` /
    ``_cap_top_route`` and their strapped counterparts), so the reference can
    simply name the card's own two nodes -- ``klt`` registers ``P1`` as
    ``nodes[0]`` (the bottom plate) and ``P2`` as ``nodes[1]`` (the top), and
    every drawn unit of one card's ``m>1`` multiplier shares both nodes
    (``XCTIM``'s four units all land on the same ``TIM``/``VSS`` pair), so
    there is nothing left to disambiguate per instance.

    ``temp_core``'s own ``XCC`` followed in #259, executing DR-028
    (``spec/decision-records/DR-028-temp-core-xcc-draw-it.md``): it is drawn
    and routed the same way, so no card in this block is synthesized any more.
    """
    return list(cap["nodes"])


def mim_capacitance_f(width_um: float, length_um: float) -> float:
    """One drawn MiM unit's extracted capacitance, in Farads.

    The pinned deck's own law over the plates' rectangular overlap: area times
    :data:`MIM_AREA_CAP_F_UM2` plus perimeter times
    :data:`MIM_PERIM_CAP_F_UM`. Both plates are drawn as concentric rectangles
    (``build_cells._mim_cap``) with the bottom one strictly larger, so the
    overlap *is* the top plate and its area/perimeter are the golden card's own
    ``c_width``/``c_length``.
    """
    return (
        width_um * length_um * MIM_AREA_CAP_F_UM2
        + 2.0 * (width_um + length_um) * MIM_PERIM_CAP_F_UM
    )


def mim_side_um(
    capacitance_f: float,
    area_cap_f_um2: float = MIM_AREA_CAP_F_UM2,
    perim_cap_f_um: float = MIM_PERIM_CAP_F_UM,
) -> float:
    """The square MiM plate side, in um, that extracts to ``capacitance_f``.

    The inverse of :func:`mim_capacitance_f` for a *square* plate
    (``width_um == length_um == side_um``, true of every drawn MiM in this
    block): with area ``side_um**2`` and perimeter ``4 * side_um``,
    :func:`mim_capacitance_f`'s law is the quadratic

        area_cap_f_um2 * side_um**2 + 4 * perim_cap_f_um * side_um
            - capacitance_f == 0

    solved here for its one positive root.

    ``area_cap_f_um2``/``perim_cap_f_um`` default to this module's own
    *currently pinned* :data:`MIM_AREA_CAP_F_UM2`/:data:`MIM_PERIM_CAP_F_UM`,
    but a caller reconstructing a plate size from a capacitance **recorded
    under an older law** must pass that law's own pair explicitly rather than
    rely on the default -- the two are not interchangeable, and plugging a
    newer deck's coefficients into an older deck's capacitance silently
    reconstructs the wrong plate size instead of failing loudly. This is not
    hypothetical, and the reason is structural rather than historical:
    ``layout/postlayout.py``'s own committed evidence
    (``layout/reports/*/extracted-parasitics.*``, ``layout/postlayout/*.spice``)
    is produced out-of-band by a separate ``postlayout.py --extract``/(no-arg)
    cycle, not gated by ``layout/toolchain.json``'s pin (the same
    independently-versioned-evidence precedent ``signoff/toolchain.json``
    documents against ``layout/toolchain.json``, and
    ``layout/reports/temp_por_top/erc_supply.json``'s own out-of-band
    provenance) -- so a pin move here does **not** move that evidence with it,
    and between the two there is a window in which the default is the wrong
    law for it. #312 opened exactly that window and #314 closed it by
    regenerating the evidence; ``postlayout.py`` passes no coefficients today
    because its evidence and this default are once again the same deck's. A
    future pin move reopens the window, and the caller that reconstructs a
    plate size from an older recording is the one that has to say so.
    """
    if capacitance_f <= 0.0:
        raise ReferenceError(f"capacitance {capacitance_f} is not positive")
    a = area_cap_f_um2
    b = 4.0 * perim_cap_f_um
    return (-b + (b * b + 4.0 * a * capacitance_f) ** 0.5) / (2.0 * a)


def build_cap_cards(
    cell: str, rename=None, known_nets: set[str] | None = None
) -> list[Card]:
    """Every drawn-MiM card one manifest entry contributes, before numbering.

    Plate dimensions are read out of the golden netlist's own ``c_width`` /
    ``c_length`` -- the same source ``build_cells.py`` draws the plates from --
    and the capacitance is :func:`mim_capacitance_f` of that overlap, which is
    exactly what ``klt extract`` computes from the drawn geometry. So a plate
    drawn at the wrong size fails LVS on the value rather than passing against
    a number typed to agree with it. ``rename`` follows the same convention as
    :func:`build_cards` -- used only by :func:`build_assembly`, and applied
    *after* the plate-net guard below, so assembling a cell cannot launder an
    undeclared plate net either. ``known_nets`` is the declared-net set the
    plate nets are checked against (:func:`require_declared_nets`):
    :func:`build_cards` threads the set :func:`declared_nets` gives it, so the
    cap guard can never see a different manifest than the rest of the build;
    called without one (the per-cell tests are) the same helper derives it from
    this cell's own manifest -- one derivation on both paths, by construction.

    Every card also declares ``A``/``P`` -- the recognised plate overlap's
    area (um^2) and perimeter (um) -- because the pinned deck's
    ``DeviceClassCapacitor`` measures both directly off the drawn geometry and
    exposes them as the device's own primary parameters (see
    :data:`MIM_AREA_CAP_F_UM2`'s docstring); a reference that declared neither
    defaulted them to zero and failed LVS with a ``device.property`` mismatch
    naming each one, on every MiM in the block, the moment the pinned deck
    grew them (#312). They are derived from the same ``c_width``/``c_length``
    the capacitance value already is, so the two can never disagree with each
    other the way a separately hand-typed pair could.
    """
    spec = CELLS[cell]
    names = spec.get("caps", [])
    if not names:
        return []
    if known_nets is None:
        known_nets = declared_nets(spec)
    caps = parse_capacitors(subckt_body(golden_text(spec["source"]), spec["subckt"]))

    cards: list[Card] = []
    for name in names:
        if name not in caps:
            raise ReferenceError(f"{cell}: MiM cap {name!r} not in {spec['source']}")
        cap = caps[name]
        if len(cap["nodes"]) != 2:
            raise ReferenceError(f"{cell}: {name} is not a 2-terminal capacitor")
        klass = CAP_CLASS[cap["model"]]
        width_um = to_um(cap["params"]["c_width"])
        length_um = to_um(cap["params"]["c_length"])
        units = cap_units(cap)
        value_f = mim_capacitance_f(width_um, length_um)
        area_um2 = width_um * length_um
        perim_um = 2.0 * (width_um + length_um)
        nets = cap_plate_nets(cap)
        require_declared_nets(cell, name, nets, known_nets)
        plates = [net if rename is None else rename(net) for net in nets]
        for _unit in range(1, units + 1):
            cards.append(
                Card(
                    "C",
                    klass,
                    plates,
                    f"{value_f:.10g}",
                    (
                        ("A", f"{area_um2:.10g}P"),
                        ("P", f"{perim_um:.10g}U"),
                    ),
                )
            )
    return cards


def instance_renames(cell: str) -> list[tuple[str, str, Callable[[str], str]]]:
    """``(instance, sub-cell, rename)`` for every instance an assembly holds.

    The renaming is taken from the golden top-level netlist itself:

    * a sub-circuit's formal port maps to whatever the top-level instance line
      wires it to (``xbias VDD VSS IBIAS VREF BIAS_OK bias_core`` ->
      ``bias_core``'s ``IBIAS`` *is* the block's ``IBIAS``),
    * every other net of that sub-circuit -- internal nodes, and the
      per-drawn-well body nets -- is prefixed with the instance name, so two
      instances that both have a net called ``PG`` keep two distinct nets,
    * the deck's substrate global is never renamed; it is global.

    Also asserts the assembled cell's own pin list against the golden
    netlist's ``.subckt`` line -- the same ratified-pinout check
    ``design/netlist.py --check`` makes at the schematic level, restated here
    because this is the artifact the layout is compared against.

    ``key=value`` instance parameters on an instance line are not nets and
    are dropped, the same way :func:`subckt_ports` drops default parameters
    on a header.

    Split out of :func:`build_assembly` because the same renaming answers a
    second question: which *schematic* net an assembled cell's synthetic
    body/well/plate net stands for (``layout/postlayout.py``). Deriving it
    twice would let the two answers drift.
    """
    spec = CELLS[cell]
    text = golden_text(spec["source"])

    ratified = subckt_ports(text, spec["subckt"])
    declared = [port for port in spec["ports"] if port != SUBSTRATE_NET]
    if declared != ratified:
        raise ReferenceError(
            f"{cell}: manifest ports {declared} do not match the ratified "
            f"pinout {ratified} in design/netlist/{spec['source']}"
        )
    top_nets = set(ratified) | set(spec.get("internal", []))

    instances: dict[str, list[str]] = {}
    for line in subckt_body(text, spec["subckt"]):
        fields = line.split()
        if fields[0].lower().startswith("x"):
            # A key=value token is an instance parameter, not a net (#657) --
            # dropped the same way subckt_ports() drops a header's default
            # parameters, so the trailing token is the sub-cell name and the
            # net count matches the formal port list.
            instances[fields[0].lower()] = [f for f in fields[1:] if "=" not in f]

    renames: list[tuple[str, str, Callable[[str], str]]] = []
    for inst, sub_cell in spec["assembly"]:
        if inst not in instances:
            raise ReferenceError(f"{cell}: no instance {inst!r} in {spec['source']}")
        *actual, model = instances[inst]
        if model != sub_cell:
            raise ReferenceError(
                f"{cell}: instance {inst} is a {model}, manifest says {sub_cell}"
            )
        formal = subckt_ports(text, sub_cell)
        source = CELLS[sub_cell]["source"]
        if source in LAYOUT_SOURCE_REVISIONS:
            layout_ports = subckt_ports(golden_text(source), sub_cell)
            if formal != layout_ports:
                raise ReferenceError(
                    f"{cell}: {inst} pinout {formal} differs from the pinned "
                    f"layout pinout {layout_ports}"
                )
        if len(formal) != len(actual):
            raise ReferenceError(
                f"{cell}: {inst} passes {len(actual)} nets to {sub_cell}'s "
                f"{len(formal)} ports"
            )
        unknown = [net for net in actual if net not in top_nets]
        if unknown:
            raise ReferenceError(
                f"{cell}: {inst} wires undeclared block net(s) "
                f"{', '.join(unknown)} -- add them to the manifest's "
                "ports/internal"
            )
        mapping = dict(zip(formal, actual))

        def rename(net: str, mapping=mapping, inst=inst) -> str:
            if net == SUBSTRATE_NET:
                return net
            return mapping.get(net, f"{inst}.{net}")

        renames.append((inst, sub_cell, rename))
    return renames


def build_assembly(cell: str, resolve_body: bool = False) -> list[Card]:
    """Compose an assembly cell's cards from the cells it instances.

    Each sub-cell's own manifest supplies its devices, sizes, wells,
    dummy fingers and drawn MiM caps unchanged; the only thing this adds is
    the net renaming :func:`instance_renames` derives.

    ``resolve_body`` is the *assembly's own* declaration (see
    :data:`BODY_TIES_RESOLVED_CELLS`), passed straight through to every
    sub-cell's own :func:`build_cards` -- never each sub-cell's own standalone
    value, which may disagree (``por_comparator_bias_okb_inv`` built on its
    own never resolves -- it draws no tap of its own (#516); built inside
    ``por_comparator``'s compare it always does).
    """
    cards: list[Card] = []
    for _inst, sub_cell, rename in instance_renames(cell):
        cards.extend(build_cards(sub_cell, rename=rename, resolve_body=resolve_body))
    return cards


def build(cell: str, corrupt: str | None = None) -> str:
    spec = CELLS[cell]
    ports = list(spec["ports"])
    resolve_body = cell in BODY_TIES_RESOLVED_CELLS
    if "assembly" in spec:
        cards = build_assembly(cell, resolve_body=resolve_body)
    else:
        cards = build_cards(cell, resolve_body=resolve_body)

    # Both controls perturb the first two cards, which are always MOS: every
    # manifest lists its schematic MOS devices first and the passives are
    # appended after them (see build_cards). That keeps the two controls
    # comparable across cells and across this change.
    if corrupt == "device-param":
        params = dict(cards[0].params)
        params["W"] = format_um(to_um(params["W"]) * 2.0)
        cards[0] = cards[0]._replace(params=tuple(params.items()))
    elif corrupt == "topology":
        if len(cards) < 2:
            raise ReferenceError(f"{cell}: topology control needs >= 2 devices")
        nodes = list(cards[0].nodes)
        nodes[2] = cards[1].nodes[2]  # re-tie device 1's source to device 2's
        cards[0] = cards[0]._replace(nodes=nodes)
    elif corrupt == "passive-param":
        # The MOS controls above say nothing about the resistor and bipolar
        # classes #93 folded in: a compare that paired them by topology and
        # never looked at a resistance or an emitter area would pass both.
        # This one doubles the first resistor's value and halves the first
        # bipolar's emitter area, so a clean run is evidence that the drawn
        # *sizes* of the passives are compared too, not just their wiring.
        first = {}
        for index, card in enumerate(cards):
            if card.prefix in ("R", "Q"):
                first.setdefault(card.prefix, index)
        if not first:
            raise ReferenceError(f"{cell}: no passive device to corrupt")
        if "R" in first:
            card = cards[first["R"]]
            cards[first["R"]] = card._replace(
                value=f"{float(card.value) * 2.0:.10g}"
            )
        if "Q" in first:
            card = cards[first["Q"]]
            params = dict(card.params)
            params["AE"] = f"{float(params['AE'].rstrip('P')) / 2.0:.10g}P"
            cards[first["Q"]] = card._replace(params=tuple(params.items()))
    elif corrupt is not None:
        raise ReferenceError(f"unknown corruption {corrupt!r}")

    lines = [
        f"* {cell} -- klt lvs reference netlist"
        + (f" [NEGATIVE CONTROL: {corrupt}]" if corrupt else ""),
        # Preserve the original export path in this header so a pinned
        # reference retains the exact digest recorded in the LVS evidence.
        # The layout's source revision is disclosed in the post-layout audit.
        f"* generated by layout/lvs_reference.py from design/netlist/{spec['source']}",
        "* Do not edit: edit the schematic, re-run design/netlist.py, re-run this.",
        f".SUBCKT {cell} {' '.join(ports)}",
    ]
    for index, card in enumerate(cards):
        fields = [f"{card.prefix}{index + 1}", *card.nodes]
        if card.value is not None:
            fields.append(card.value)
        fields.append(card.klass)
        fields.extend(f"{key}={value}" for key, value in card.params)
        lines.append(" ".join(fields))
    lines.append(f".ENDS {cell}")
    return "\n".join(lines) + "\n"


def check_deck_hash_consistency(
    reports_dir: Path = REPORTS_DIR, toolchain_path: Path = TOOLCHAIN_PATH
) -> list[str]:
    """Fail loudly if committed ``layout/reports/*/drc.json`` disagree on
    ``provenance.deck.content_hash``, **or** agree on a hash that is not the
    one ``layout/toolchain.json`` pins.

    ``layout/reports/`` is append-only evidence (repo ``CLAUDE.md``,
    "Verification is the product"): every committed report is supposed to
    describe a run of the *same* ``klt`` deck, so a DRC-clean verdict recorded
    for one cell means something about every other cell's report too. Nothing
    else in this flow checked that invariant, so two cells' reports could (and
    did, see #103) silently drift onto two different deck revisions with no
    error anywhere.

    Agreement alone turned out not to be enough (#258). Every report can agree
    perfectly on a deck hash that **no released** ``klt`` ships -- which is
    exactly what happened: an unreleased, post-tag source build of
    ``klayout-tools`` reports the same ``klt <version>`` string as the release
    it was built after, so nothing in the flow could tell the two apart and
    the whole evidence base was recorded against a deck nobody could install.
    So the agreed hash is also compared against ``layout/toolchain.json``'s
    pin, which is a hash ``klt deck resolve`` can name a release for (the
    ``run_checks.sh`` toolchain gate asserts that half, live, before any
    report is written).

    Returns a list of human-readable failure strings; empty means consistent.
    """
    hashes: dict[str, str] = {}
    failures: list[str] = []
    for drc_path in sorted(reports_dir.glob("*/drc.json")):
        cell = drc_path.parent.name
        try:
            data = json.loads(drc_path.read_text())
        except (OSError, json.JSONDecodeError) as error:
            failures.append(f"{cell}: could not read {drc_path}: {error}")
            continue
        content_hash = data.get("provenance", {}).get("deck", {}).get("content_hash")
        if not content_hash:
            failures.append(
                f"{cell}: {drc_path} has no provenance.deck.content_hash"
            )
            continue
        hashes[cell] = content_hash

    distinct = sorted(set(hashes.values()))
    if len(distinct) > 1:
        by_hash: dict[str, list[str]] = {}
        for cell, content_hash in hashes.items():
            by_hash.setdefault(content_hash, []).append(cell)
        detail = "; ".join(
            f"{content_hash} -> {', '.join(sorted(cells))}"
            for content_hash, cells in sorted(by_hash.items())
        )
        failures.append(
            "committed layout/reports/*/drc.json disagree on "
            f"provenance.deck.content_hash: {detail}. Regenerate every "
            "cell's reports against one deck (bash "
            "layout/run_checks.sh) before committing."
        )

    # ... and the one deck they agree on has to be the pinned one (#258).
    try:
        pinned = pinned_deck_hash(toolchain_path)
    except (OSError, json.JSONDecodeError, KeyError) as error:
        failures.append(
            f"could not read the pinned deck hash from {toolchain_path}: {error}"
        )
        return failures
    for content_hash in distinct:
        if content_hash != pinned:
            offenders = sorted(
                cell for cell, value in hashes.items() if value == content_hash
            )
            failures.append(
                f"committed layout/reports/*/drc.json name deck "
                f"{content_hash} ({', '.join(offenders)}), but "
                f"{toolchain_path.name} pins {pinned}. Either install the "
                "pinned klt and regenerate (bash layout/run_checks.sh "
                f"--regen-all), or move the pin in {toolchain_path.name} to a "
                "hash `klt deck resolve` can name a release for and regenerate "
                "against that."
            )
    return failures


#: For each report file under ``layout/reports/<cell>/``, the JSON path (as a
#: key tuple) to the field recording the sha256 of the ``.gds`` stream it was
#: generated from. ``lvs.json``'s ``environment.layout_sha256`` is ``klt
#: lvs``'s own output and was already correct; ``drc.json`` and
#: ``extract.json`` gained ``provenance.gds_sha256`` under #106, spliced in by
#: ``run_checks.sh`` right after ``klt drc``/``klt extract`` write the file,
#: since neither writes it itself.
#: ``extracted-parasitics.json`` is ``layout/postlayout.py --extract``'s own
#: record and writes the digest itself; it is listed here so the post-layout
#: netlist derived from it is held to the same drift gate as the DRC/LVS
#: reports -- a cell whose GDS moves without its extraction being re-run fails
#: here rather than shipping a post-layout netlist of a layout that no longer
#: exists.
#: ``stats.json`` (``klt stats``, #211 -- spec/target-spec.md#area's evidence)
#: gained the same spliced ``provenance.gds_sha256`` for the same reason: a
#: footprint/area number that no longer matches the committed GDS is exactly
#: the kind of silent drift this gate exists to catch.
GDS_HASH_FIELDS: dict[str, tuple[str, ...]] = {
    "drc.json": ("provenance", "gds_sha256"),
    "extract.json": ("provenance", "gds_sha256"),
    "extracted-parasitics.json": ("provenance", "gds_sha256"),
    "lvs.json": ("environment", "layout_sha256"),
    "stats.json": ("provenance", "gds_sha256"),
    # `klt economy` writes its own, prefixed form of the same digest (#755).
    "economy.json": ("provenance", "input", "content_hash"),
}


def _dig(data: object, field_path: tuple[str, ...]) -> str | None:
    """Walk ``field_path`` through nested dicts; ``None`` on any miss."""
    for key in field_path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data if isinstance(data, str) else None


def check_gds_hash(
    reports_dir: Path = REPORTS_DIR, cells_dir: Path = CELLS_DIR
) -> list[str]:
    """Fail loudly if a committed report's recorded GDS digest disagrees with
    the GDS it actually describes.

    This is the guard #106 added after #102: `por_comparator`'s false-clean
    ``drc.json`` (``status: clean``, ``violation_count: 0``) was textually
    indistinguishable from a genuine clean report, because nothing in the
    report recorded which GDS bytes it was generated against -- only manual
    inspection against a rebuilt stream caught it. Every committed
    ``layout/reports/<cell>/{drc,extract,lvs}.json`` now pins a digest of its
    source GDS (see :data:`GDS_HASH_FIELDS`); this recomputes
    ``sha256(layout/cells/<cell>.gds)`` and compares it against every report
    that names that cell, for every cell.

    Returns a list of human-readable failure strings; empty means every
    committed report's recorded digest matches its committed GDS.
    """
    failures: list[str] = []
    for cell_dir in sorted(p for p in reports_dir.iterdir() if p.is_dir()):
        cell = cell_dir.name
        gds_path = cells_dir / f"{cell}.gds"
        if not gds_path.exists():
            # No matching committed GDS for this report directory is not this
            # check's invariant -- build_cells.py --check / lvs_reference.py
            # --check own "is there a committed GDS at all".
            continue
        actual = sha256_bytes(gds_path.read_bytes())
        for report_name, field_path in GDS_HASH_FIELDS.items():
            report_path = cell_dir / report_name
            if not report_path.exists():
                continue
            try:
                data = json.loads(report_path.read_text())
            except (OSError, json.JSONDecodeError) as error:
                failures.append(f"{cell}: could not read {report_path}: {error}")
                continue
            recorded = _dig(data, field_path)
            field_name = ".".join(field_path)
            if not recorded:
                failures.append(f"{cell}: {report_path} has no {field_name}")
                continue
            if recorded.removeprefix("sha256:") != actual:
                failures.append(
                    f"{cell}: {report_path} records {field_name}="
                    f"{recorded[:16]}... but {_display_path(gds_path)} is "
                    f"{actual[:16]}... -- report is stale (or false-clean); "
                    "regenerate with bash layout/run_checks.sh"
                )
    return failures


def run(check: bool, only: str | None, corrupt: str | None, out: str | None) -> int:
    names = [only] if only else sorted(CELLS)
    for name in names:
        if name not in CELLS:
            print(f"unknown cell {name!r} (have: {', '.join(sorted(CELLS))})")
            return 2

    if corrupt:
        if len(names) != 1 or out is None:
            print("--corrupt requires exactly one --cell and an -o/--output path")
            return 2
        Path(out).write_text(build(names[0], corrupt))
        print(f"wrote {out} [negative control: {corrupt}]")
        return 0

    failures = []
    for name in names:
        path = CELLS_DIR / f"{name}.reference.spice"
        text = build(name)
        if check:
            if not path.exists():
                failures.append(f"{name}: not committed (run without --check)")
            elif path.read_text() != text:
                failures.append(f"{name}: committed reference netlist is stale")
            else:
                print(f"ok {_display_path(path)}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            print(f"wrote {_display_path(path)}")

    for line in failures:
        print(f"FAIL {line}")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="regenerate in memory and fail if the committed reference differs",
    )
    parser.add_argument("--cell", help="build/check only this cell")
    parser.add_argument(
        "--corrupt",
        choices=["device-param", "topology", "passive-param"],
        help="emit a deliberately wrong reference (LVS negative control)",
    )
    parser.add_argument("-o", "--output", help="where to write a --corrupt reference")
    parser.add_argument(
        "--check-deck-hash",
        action="store_true",
        help=(
            "fail if committed layout/reports/*/drc.json disagree on "
            "provenance.deck.content_hash (ignores --cell/--corrupt/--output)"
        ),
    )
    parser.add_argument(
        "--check-gds-hash",
        action="store_true",
        help=(
            "fail if a committed layout/reports/<cell>/{drc,extract,lvs}.json "
            "records a GDS digest that disagrees with the committed "
            "layout/cells/<cell>.gds it describes (ignores "
            "--cell/--corrupt/--output)"
        ),
    )
    parser.add_argument(
        "--pinned-toolchain",
        action="store_true",
        help=(
            "print layout/toolchain.json's pin as shell-assignable "
            "KEY=VALUE lines (PIN_KLT_VERSION, PIN_DECK, PIN_DECK_HASH, "
            "PIN_INSTALL, PIN_RELEASE). Read by layout/run_checks.sh so the "
            "pin is declared exactly once, in the JSON"
        ),
    )
    args = parser.parse_args(argv)
    if args.pinned_toolchain:
        pin = toolchain()
        release = pin["klt"]["release"]
        for key, value in (
            ("PIN_KLT_VERSION", pin["klt"]["version"]),
            ("PIN_DECK", pin["deck"]["name"]),
            ("PIN_DECK_HASH", pin["deck"]["content_hash"]),
            ("PIN_INSTALL", pin["klt"]["install"]),
            (
                "PIN_RELEASE",
                f"klayout-tools {release['package_version']} "
                f"({release['git_tag']}, {release['git_commit']})",
            ),
        ):
            # Shell-quoted: run_checks.sh `eval`s these, and every value here
            # contains spaces.
            print(f"{key}={shlex.quote(value)}")
        return 0
    if args.check_deck_hash:
        failures = check_deck_hash_consistency()
        for line in failures:
            print(f"FAIL {line}")
        if not failures:
            print(f"ok {REPORTS_DIR.relative_to(REPO_ROOT)}/*/drc.json: one deck hash")
        return 1 if failures else 0
    if args.check_gds_hash:
        failures = check_gds_hash()
        for line in failures:
            print(f"FAIL {line}")
        if not failures:
            print(
                f"ok {REPORTS_DIR.relative_to(REPO_ROOT)}/*/*.json: "
                "GDS digests match their committed .gds"
            )
        return 1 if failures else 0
    try:
        return run(args.check, args.cell, args.corrupt, args.output)
    except ReferenceError as error:
        print(f"lvs_reference: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
