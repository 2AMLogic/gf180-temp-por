# T1 signoff — the verdict of record

This directory is **this block's machine-readable claim about its own
evidence**, graded mechanically rather than read by hand.

| File | What it is |
|---|---|
| [`block-manifest.json`](block-manifest.json) | The claim. Declares the block's `kind` and, per T1 checklist item, the evidence envelope that backs it. This is the file the fleet roll-up (`klt signoff --fleet`) consumes. |
| [`tier-report.json`](tier-report.json) | The verdict. `klt signoff --manifest block-manifest.json --format json` output, committed as an append-only evidence record. |
| [`evidence/`](evidence/) | Hand-rolled *generic* evidence envelopes — the opt-in wrapper for a record no `klt` verb produces. T1 item 8 accepts one; items 1, 2, 9 and 10 accept one only when it is bound to an audited artifact. Also holds the three audited inventories those envelopes bind to. |
| [`inventories.py`](inventories.py) | Builds and verifies those inventories (member-file hashes, text assertions on four documentation members, spec-row to testbench audit). Imported by `check.py`. |
| [`toolchain.json`](toolchain.json) | The `klt` build that **grades** this block, pinned separately from `layout/toolchain.json`'s pin on the build that **produced** the DRC/LVS evidence. |
| [`check.py`](check.py) | The gate CI runs. Re-grades the tree and fails on any drift from the committed verdict. |

Checklist: [`klayout-tools/docs/design-evidence-tiers.md`](https://github.com/2AMLogic/klayout-tools/blob/main/docs/design-evidence-tiers.md).
Grader contract: [`klayout-tools/docs/cli/signoff.md`](https://github.com/2AMLogic/klayout-tools/blob/main/docs/cli/signoff.md).

## Why this replaced a prose checklist

Issue [#145](https://github.com/2AMLogic/gf180-temp-por/issues/145) tracked
the gap to T1 as a hand-maintained checkbox list, re-read by hand on
2026-08-09, 2026-08-15 and 2026-08-21, and closing at **10/10 pass**. A
hand-read goes stale the moment either the evidence or the checklist moves,
and both have: the checklist grew an eleventh item on 2026-09-17
([klayout-tools#2025](https://github.com/2AMLogic/klayout-tools/issues/2025)),
which invalidated every prior hand-read in the fleet at a stroke.

**`tier-report.json` is now this repo's verdict of record.** Where it and any
prose disagree — including #145's checkboxes — the report wins, and the prose
is the thing that is wrong.

## The current verdict

Rendered by `klt 0.9.1` against its bundled `docs/design-evidence-tiers.md`.
Block `kind` is **`analog`**: a single analog partition with no synthesized
or placed-and-routed digital sub-block. The POR output chain is logic, but it
is hand-captured as schematics and hand-drawn as layout — no RTL, no
synthesis, no P&R — so nothing in this repo produces a Digital-column
artifact, and there is no partition boundary to declare.

| # | Item | Verdict | What actually backs it |
|---|---|---|---|
| 1 | Design sources | **`met`** | `evidence/t1-item-1-design-sources.json`, a generic envelope bound (`artifact_binding.input_verified: true`) to `evidence/inventory-design-sources.json`: the 6 xschem schematics under `design/` and the 6 derived `design/netlist/*.spice`, each with its sha256, plus the regeneration gate `design/netlist.py --check`. **Binding limits below.** |
| 2 | Layout | **`met`** | `evidence/t1-item-2-layout.json`, a generic envelope bound directly to `layout/cells/temp_por_top.gds` (`sha256:91f1e968…`, the hash items 3, 4 and 11 pin). Its summary names the other 6 GDS under `layout/cells/` and the gate `layout/build_cells.py --check`. **Binding limits below.** |
| 3 | DRC clean | **`met`** | `layout/reports/temp_por_top/drc.json` — `status: clean`, deck `gf180mcu`, pinned to `sha256:91f1e968…` which is the sha256 of the committed `layout/cells/temp_por_top.gds`. **Coverage gaps disclosed below, together with the Nwell tap distance (`DF.13_LV`) measured in the same GDS — passing since [#733](https://github.com/2AMLogic/gf180-temp-por/issues/733).** |
| 4 | LVS clean | **`met`** | `layout/reports/temp_por_top/lvs.json` — `status: match`, engine `klayout` 0.30.12, 136/136 nets, 239/239 devices, 5/5 pins, no mismatch in any category (`mismatch_count: 3` counts three `device.geometry_not_compared` warnings, disclosed below), `body_verification.status: verified`. **A freshness caveat is disclosed below.** |
| 5 | Full corner verification vs a ratified spec | **`met`** | Six `klt sim` envelopes and two `model-run` envelopes cover all 14 measured or derived rows on the cited five-pad assembly and constituent-cell configurations. The DR-037 fixed-strap check covers the systematic share of `temp-accuracy-trimmed` at 108 corners. Item 8 reports the three-pad characterization and open qualifications. |
| 6 | Statistical claims carry Monte Carlo evidence | **`unmet` / `check_failed`** | Two committed `klt yield` reports, one per row set, declared under `spec_rows."6"` with one citation each: `evidence/yield/temp-accuracy-mc.yield.json` (`temp-accuracy-untrimmed`, `temp-accuracy-trimmed`) and `evidence/yield/por-threshold-mc.yield.json` (`por-vth-rise`, `por-vth-fall`, `por-hysteresis`). No row is `uncovered`. The POR citation grades `met` since the N=1400 re-run ([#416](https://github.com/2AMLogic/gf180-temp-por/issues/416)); the fixed code-32 PTAT samples miss both temperature windows (33.4–40.4 % within ±3 °C and 16.2–18.8 % within ±1.5 °C). See "Item 6" below. |
| 7 | Post-layout verification | **`unmet` / `check_failed`** | `layout/reports/temp_por_top/pex.json`, a `klt pex` report (`--measure-command` mode) on the committed `layout/cells/temp_por_top.gds` (`sha256:91f1e968…`, the hash the report records and the manifest pins; measured for [#881](https://github.com/2AMLogic/gf180-temp-por/issues/881) after the #852 Metal1 extension) against `design/netlist/temp_por_top.spice`: four `temp_por_top` experiments (`por-vth`, `por-brownout`, `por-ramp-rate`, `temp-accuracy-vt`) over 351 corner decks, 13959 `delta[]` rows, **72 errored** (all `por-brownout`: the schematic leg yields no value for the `s1.treassert`, `s1.trel2` and `s1.trel2_last` cards and for every row derived from them, at 8 corners, which the extracted leg does measure). Covers 11 spec rows (`por-vth-rise`, `por-vth-fall`, `por-hysteresis`, `por-brownout`, `por-ramp-rate`, `iq-total`, `por-iq`, `temp-accuracy-untrimmed`, `temp-iq`, `temp-supply-sensitivity`, `temp-vt-transfer`). The separate `layout/reports/por_output_chain/pex.json` covers `por-reset-pulse` and `por-reset-valid-floor` (162 decks, 1944 delta rows, 0 errored). Item 7 accepts a single PEX citation. The top-level report has no separate result for the ±1.5 °C code-32 stretch, the declared `temp-accuracy-trimmed` gap ([#391](https://github.com/2AMLogic/gf180-temp-por/issues/391)). The extracted trim ladder's step and span are unmeasured. **`body_bias.status` is `biased`** (0 unbiased devices: the well taps are drawn); see the item 7 section below. |
| 8 | Characterization report | **`met`** | The [characterization envelope](evidence/characterization-report.json) records the SHA-256 of [the target spec](../spec/target-spec.md). **Disclosed exceptions below.** |
| 9 | Testbenches shipped | **`met`** | `evidence/t1-item-9-testbenches.json`, bound to `evidence/inventory-testbenches.json`: all 31 spec rows classified, every measured row mapped to the committed `testbench*/` files of 35 `sim/` experiments (each deck, `tb.json` and script hashed, the one testbench `README.md` listed by path, with the testbench's own PVT settings from its `tb.json`), the cold-start invocations from `sim/harness/README.md`, and the PDK pin from `.github/workflows/ci.yml`. **Binding limits below.** |
| 10 | Repo hygiene | **`met`** | `evidence/t1-item-10-repo-hygiene.json`, bound to `evidence/inventory-repo-hygiene.json`: `LICENSE` and `spec/target-spec.md`, each hashed, and `README.md` and `.github/workflows/ci.yml`, listed by path, with four stated assertions re-checked on every run. **Binding limits below.** |
| 11 | Power delivery (structural) | **`met`** | `layout/reports/temp_por_top/erc_supply.json` (a `klt erc` supply-spec run) plus `layout/reports/temp_por_top/lvs.json`, whose `net_correspondence` carries both supplies ([#300](https://github.com/2AMLogic/gf180-temp-por/issues/300), `ties[]` added by [#310](https://github.com/2AMLogic/gf180-temp-por/issues/310)). The report has `erc_finding_count: 0` — zero `erc.supply_short`, zero `erc.unconnected_net`, and zero `erc.missing_tie`, with all six declared `ties[]` entries graded `checked` (none `skipped`/degenerate) — pinned to `sha256:91f1e968…` (the committed GDS) and `sha256:ad967752…` (the committed spec). The grader reports three ties as caller-asserted by `tap_boxes` (`ties_checked_by_assertion`) and five as resting on a well-side box assertion (`ties_checked_by_well_assertion`) — this is provenance, not a weaker bar; see `layout/README.md`'s "Item 11" section. **Produced with the released `klt 0.8.0`** (the layout pin since #400; PR #351's operator ruling had first declined to grade item 11 on an unreleased-build run and moved the report onto the released `klt 0.7.0` — see below), with the spec's own declared coverage disclosed below. |

**This report grades fewer items `met` than #145's 10/10, and both are
honest reads of different questions.** #145 asked "does this repo contain the
artifact the item describes?" and largely, it does. This report asks "is there
a passing, fresh, machine-readable envelope of the kind this item accepts?"
and for some items there is not — the table above names which, and
`tier-report.json` is the answer of record for how many. Nothing regressed
between the two reads; the second question is simply stricter, and it is the
one a downstream consumer of this block can actually verify without taking our
word for it.

## Disclosures that travel with the `met` verdicts

A `met` verdict is not a statement that the check had no blind spots. The
checklist requires the blind spots to be enumerated in the claim, and `klt
0.7.0`'s report quotes the DRC envelope's `coverage` block into item 3's
citation (klayout-tools#2002), but quoting is not grading — `klt signoff`
grades item 3 on `status: "clean"` alone. So they are stated here, and must
agree with that quoted block.

### Item 3 — DRC coverage gaps, and the body-tie distance this repo measures itself

From `layout/reports/temp_por_top/drc.json`'s own `coverage` block, as the
`klt 0.8.0` report regenerated in #400 states it (the `klt 0.6.0` report it
replaces listed five skipped rules, left three deck layers out of
`layers_checked` and had no rule at all for the implant, salicide-block and
resistor/MiM-marker layers; that is the record in `git history`):

- **`rules_skipped`** (32, each `no_applicable_geometry`): the medium-voltage
  comp rules (4), dual gate (3), the ESD family (7), guard-ring-marker
  separations (9), pad rules (2), top-metal width/space/grid (3) and
  `ongrid.1` for four marker/well layers this block does not draw. None of
  those is **checked** by this deck run.
- **No drawn deck layer goes unchecked**: all 22 deck layers the stream draws
  are in `layers_checked`.
- **2 layers present in the stream with no rules at all**
  (`layers_in_stream_without_rules`): `34/10`, `36/10` — the two label
  layers.
- **`unmodeled_rules`**: 97 upstream DRM rule ids the deck does not model
  (`CO.6a`, `DF.15a_MV`, ...), a disclosure `klt 0.8.0` added.
- **The `comp.tap_distance.*` rules pass without measuring the DRM's rule.**
  The 0.8.0 deck carries them, as a per-polygon transcription that reads a
  long source/drain with one end near a tap as legal (see `klt tap-distance`'s
  documentation); the per-point measurement below is what this repo holds
  itself to.
- **`deck_scope`** (the only DRM chapters the deck transcribes): 7.4 Nwell,
  7.5 Comp, 7.7 Poly2, 7.8 Nplus, 7.9 Pplus, 7.12 Contact, 7.13 Metaln,
  7.14 Vian, 7.15 MetalTop, 9.1 Bond Pad, 10.4.2 MIM Option B, 10.7 DRC_BJT
  Mark Layer, ESD, GR, OFFGRID, SB.

`status: clean` means "no violation of the rules this deck actually ran".
It does not mean the geometry on those unchecked layers, or under those skipped rules, is correct.

The native PDK deck reports seven rules with real defects on this GDS
(#849, #850 and #853–#855). [`layout/native-drc-triage.md`](../layout/native-drc-triage.md)
classifies every rule that fires; item 3 here still grades the curated report
only.

**One of those gaps is covered by a measurement of this repo's own.** The
gaps above say "unchecked, therefore unknown", and the deck's own
`comp.tap_distance.*` rules pass without measuring the DRM's rule. The
0.6.0 deck could not check the distance at all — until #400 pinned `klt
0.8.0` the implant layers that mark a tap, `31/0` and `32/0`, were among the
rule-less layers. The committed per-point report measures Nwell diffusion
under `DF.13_LV`. The substrate rule, `DF.14_LV`, is checked by the build-time
gate in `layout/build_cells.py`.
The invocation, exactly as the committed report was produced:

```
klt tap-distance layout/cells/temp_por_top.gds \
  --subject '22/0 & 31/0 & 21/0 - 30/0' --taps '22/0 & 32/0 & 21/0' \
  --island '21/0' --max-distance-um 20 --format json
```

It exits `0` with `status: pass` and 0 violations. Across all 41 Nwell
islands, the greatest distance from a point of p+ diffusion outside Poly2 to
an n+ tap in the same well is 17.201 µm (island 8), within the 20 µm
`DF.13_LV` limit. This is the `bias_core` PMOS-row Nwell. It failed this
measurement before [#733](https://github.com/2AMLogic/gf180-temp-por/issues/733)
added a tie post beside the cell's deepest PMOS finger. Of the 41 islands,
35 belong to the vertical PNPs, one well each since
[#856](https://github.com/2AMLogic/gf180-temp-por/issues/856) gave all 19
active PNPs and 16 dummies the `pnp_10p00x10p00` well and ring geometry. Each
measures 5.321 µm from emitter centre to base ring. The two shared array
wells previously needed #733's and #519's
interior stripes to pass at all. The
measurement errs on the safe
side (an inscribed-polygon Minkowski sum with an explicit error bound), so a
pass is not an artefact of it. It is geometric — it counts every qualifying
tap that touches an island, whatever its net; which net each tie reaches is
item 11's `ties[]` and LVS's resolved wells to say.

The committed report is
`signoff/evidence/tap-distance/temp_por_top.tap-distance.json`, run with the
pinned grader (`uvx --from "klayout-tools[yield]==0.9.1" klt tap-distance …`;
the output is byte-reproducible). Its `input_hash` is the sha256 of the
committed `layout/cells/temp_por_top.gds` — the hash items 3, 4, 7 and 11 pin —
and `check.py`'s `check_tap_distance_disclosure` keeps it that way. It fails
if the report stops describing the committed GDS, if a distance, a status, a
violation count or the invocation in this section drifts from the report, or
if the report fails without a row per failing island here.

**The verdict of record does not move.** `klt signoff` grades item 3 on
`status: "clean"` alone, so `met` means the pinned deck's rules pass; this
section is where the package says how the DRM's own rule is checked beyond
them. Moving the deck pin to 0.8.0 in #400 did not make the deck say it: the
deck's own `comp.tap_distance.*` rules are a per-polygon transcription, which
reads a long source/drain with one end near a tap as legal (see
`klt tap-distance`'s documentation), so `klt drc` passing is not the per-point
rule held. The Nwell rule (`DF.13_LV`) is held twice — by this report on the
committed GDS, and by the build-time gate `_assert_tap_coverage` in
`layout/build_cells.py`, which reads every cell, `bias_core` and the top
cell included, at the same 20 µm limit and, since #733, with no recorded
ceiling for any of them.

### Item 4 — body connectivity now verified, and a freshness gap the grader closes for one report only

- `mismatch_count: 3`, every entry a `device.geometry_not_compared` warning
  (`category_counts: {"device.geometry_not_compared": 3}`) and none a
  mismatch, and `body_verification` reports `status: verified` with
  `device_count: 0` and no findings. Before #532 the
  committed report carried one `device.body_unverified` warning covering 29 PMOS
  body terminals that sat on anonymous, KLayout-synthesized well nets; #532 drew
  the well taps and ties, so every body terminal now resolves to a real net and
  that warning is gone. Body connectivity is therefore verified by this compare
  (for the extraction; item 7's `body_bias` figures are a separate matter).
- **The three `mismatch_count` entries are warnings, not mismatches.** Since
  the #400 pin move `klt 0.8.0` reports `device.geometry_not_compared` once
  per passive class the top cell draws — the MiM and the two poly-resistor
  classes — because KLayout's comparer takes a class's primary parameter only
  (`C`, `R`) and never compares `L`, `W`, `A` or `P`. Under 0.6.0 the same
  compare ran with nothing recorded. `status` stays `match`, and
  `layout/README.md` → "Known deck limits" says what backstops a resistor's
  drawn `L`/`W`.
- Single engine only. No second independent engine's concurring verdict
  (which the checklist marks as strengthening, not required).
- **The citation now carries a `content_hash` pin.** Through `klt 0.5.0`,
  `klt lvs` populated no `provenance.input` block, so item 4 could not be
  pinned and the layout hash lived only in `environment.layout_sha256`, which
  the grader's staleness gate does not read
  ([klayout-tools#1969](https://github.com/2AMLogic/klayout-tools/issues/1969)).
  The committed `lvs.json` was produced by `klt 0.8.0`, whose
  `provenance.input.content_hash` is `91f1e968…` — byte-identical to the
  committed `layout/cells/temp_por_top.gds` — and the grader now
  quotes it in item 4's citation. Against this `klt 0.8.0` report the grader
  also reports `input_verified: true`, so it re-hashes the GDS itself (it
  reported `null` against the 0.6.0 report #400 replaced). `check.py` keeps
  the repo-side gate (`layout/lvs_reference.py --check-gds-hash`) that
  re-hashes the committed GDS against every committed report on every CI
  run — the grader reads only the reports the manifest cites
  (`temp_por_top`'s `drc.json`, `lvs.json` and `erc_supply.json`), not the
  other cells' reports nor `extract.json`, `stats.json` or
  `extracted-parasitics.json`.

### Item 8 — what the generic envelope does and does not assert

`evidence/characterization-report.json` attests that the pinned
`spec/target-spec.md` summarizes characterization across 31 anchored rows.
The 14 measured or derived rows report results from schematic simulations
and identify the supporting records and conditions. The other rows document
operating conditions, design decisions, the pinout checks for both assemblies, analytical bounds,
layout area, and the open TBD for the downstream digital domain's minimum
operating voltage.
The `temp-trim-strategy` decision records the observed 32→33 step and end-to-end span.
Their extrema come from the [clean-tree schematic trim sweep](../sim/temp-core-designer-check/records/20260731-230435-80f0981.md).
Item 5 grades neither quantity.

The spec also records performance misses and pending decisions.

- The three [3σ] threshold targets on `por_top` await [#936](https://github.com/2AMLogic/gf180-temp-por/issues/936).
  The 81-point `por-top-vth` record covers deterministic corners. Item 9
  inventories the assembly's `por-top-vth-mc` bench for the pending campaign.
- DR-017's 0.50–0.65 V immunity bracket for a 300 ns supply excursion comes
  from two five-pad corners. The three-pad depth control measured the
  same bracket at those two corners. On the 0.20 V grid, the 5.5 ms
  recovery check passes at 20/81 schematic and 9/81 extracted points.
  Its grid-wide immunity boundary remains open.
  [Post-layout results and provisional runs](../design/por_top.md#post-layout-results)
  [Three-pad depth control](../sim/por-top-glitch/control/depth_results.md)
- The `por_top` brownout grid reached valid low on the 1 V dip. The
  30 µs guarantee below 2.22 V remains open. The two-point control
  shows early assertion above 2.63 V at both points. [Shallow dip](../sim/por-top-brownout-slew/control/results.md)
- Both assemblies pass all 14 matched schematic hold and floor checks at
  81/81 corners. The hold is measured after joint bias/comparator
  qualification at startup, at four ramp rates and after recovery from
  a 1 V dip with 2.30 mV/µs falling slew. The ramp grids cover both
  valid-low bounds from zero supply through the release NAND switch with
  a 5 pF RESETn load. [Six fleet records](../design/por_top.md#qualified-hold-and-floor-checks)
- `por-vth-rise`, `por-vth-fall` and `por-hysteresis` are recorded
  **measured-and-not-met** on the five-pad assembly under local mismatch,
  with `bias_core` in the loop. Of 500 draws at each binding point, 293 to
  416 give a valid threshold pair and 274 to 402 have all three readings
  in window. The comparator-only campaign that item 6 grades is met and
  covers the comparator alone. [DR-041](../spec/decision-records/DR-041-five-pad-por-thresholds-not-met-under-mismatch.md)
- `temp-accuracy-untrimmed` / `temp-accuracy-trimmed` are recorded
  **measured-and-not-met**. Monte Carlo mean ±3σ spans −19.23…+19.63 °C
  at code 32 at the worst binding point, exceeding both the ±3 °C untrimmed
  window and the ±1.5 °C stretch. The per-die correction model in DR-029
  gives −7.08…+7.70 °C at that point. [DR-029](../spec/decision-records/DR-029-temp-accuracy-mismatch-not-met.md)
- The measured layout area exceeds the planning bound. Rows tagged
  `pending #1` await operator disposition.

A generic envelope is a hand-written assertion; `klt signoff` reads its
`status` and nothing else. The one thing that makes it checkable is the
pinned hash. On every run, `check.py` hashes `spec/target-spec.md` and
checks the envelope's pin against those bytes. The item 8 table links to
the envelope for the digest.

## Items 1, 2, 9, 10 — bound to audited artifacts

Items 1, 2, 9 and 10 are claims about what a repository *contains*, and no
`klt` verb backs them. Until `klt 0.7.0` the grader's rule for them was blunt:
**any** passing native envelope rendered them `met`, regardless of topical
relevance, so this manifest left all four uncited rather than have a DRC
report say something it never checked. That gap was closed upstream
([klayout-tools#2718](https://github.com/2AMLogic/klayout-tools/issues/2718),
resolved by klayout-tools#2843, in the released `klt 0.7.0`): a `kind:
generic` envelope is accepted for these four items when it declares
`"t1_item": <n>`, names the audited artifact in `provenance.input.path`
(here always `{"path": ..., "scope": "repo"}`) with its `content_hash`, the
manifest pins the same hash, and the grader re-hashes the artifact. Each
`met` citation then carries `artifact_binding` with `input_verified: true`.

| Item | Envelope | Bound artifact |
|---|---|---|
| 1 | `evidence/t1-item-1-design-sources.json` | `evidence/inventory-design-sources.json` |
| 2 | `evidence/t1-item-2-layout.json` | `layout/cells/temp_por_top.gds` |
| 9 | `evidence/t1-item-9-testbenches.json` | `evidence/inventory-testbenches.json` |
| 10 | `evidence/t1-item-10-repo-hygiene.json` | `evidence/inventory-repo-hygiene.json` |

No native (`drc`, `lvs`, `erc`) envelope is cited for any of the four.

### What the binding does and does not prove

**Binding proves the artifact's bytes are the ones the envelope audited. It
does not prove the artifact is complete or that the files it describes are
unchanged** — a modified schematic leaves the inventory's own bytes alone. So
the inventories list **every member file**, and
`signoff/inventories.py` rebuilds each from the live tree on every
`check.py` run and fails, naming the file, on a changed hashed member, a
deleted member, or a relevant file the inventory does not list. The envelopes
themselves are generated, not written: `check.py` fails on a hand-edited
summary or provenance. `check.py --regen` rebuilds the inventories,
envelopes and manifest pins together, and **refuses to write anything when
the audit fails**, so a `pass` is never recorded over a claim the tree does
not support. It also refuses unless the grader is the one
`signoff/toolchain.json` pins (see "Running it").

A member is recorded one of two ways
([#818](https://github.com/2AMLogic/gf180-temp-por/issues/818)):

| Recorded as | Members | What fails the gate |
|---|---|---|
| **Hashed** (`path` + `sha256`) | Schematics, netlists, testbench decks, `tb.json` files, testbench scripts, `sim/pdk.json`, `LICENSE`, `spec/target-spec.md` | Any byte change, until `--regen`. |
| **Path-only** (`path`, no digest) | `README.md`, `.github/workflows/ci.yml`, `sim/harness/README.md`, `sim/por-brownout-slew/testbench/README.md` | Deleting the file, or removing text the inventory quotes from it: a cold-start command, a required `README.md` heading or the spec link, the `ci.yml` `run:` line that invokes a named command (`signoff/check.py`, `design/netlist.py --check`, `sim/selftest.sh --require-pdk`; a step name or comment does not count, and step `if:` conditions are not evaluated), the PDK pin (stored as an extracted value, so moving it fails too). |

The four path-only members are documentation whose wording changes often.
What the inventories claim about them is their presence and the text quoted
from them, re-derived on every run; a digest on top of that forced a
regeneration after each wording edit (measured in #818). **What this gives
up:** an edit to one of them that keeps the asserted text — for example a
`ci.yml` change that removes a CI step other than `signoff/check.py` — no
longer fails this gate and no longer prompts a `--regen`. Reading that diff
is left to review of the change itself. The set is closed
(`PATH_ONLY_MEMBERS` in `signoff/inventories.py`): a document added under a
testbench directory is hashed like any other member.

The audits behind each `pass`:

- **Item 1.** Every `design/*.sch` has a `design/netlist/*.spice` of the same
  name and vice versa. The regeneration gate (`design/netlist.py --check`)
  needs xschem and the PDK, so it runs in the `pdk-checks` CI job, **not**
  here: this item attests the netlists are committed alongside their
  schematics and unchanged, not that they were re-derived today.
- **Item 2.** Bound to the assembled top cell only; the other five GDS are
  named in the envelope's summary, and `check.py` fails if a `.gds` is added
  to or removed from `layout/cells/` without the summary moving.
  `layout/build_cells.py --check` is named, not re-run (it needs the PDK).
- **Item 9.** Every spec row (an `<a id>` anchor in `spec/target-spec.md`)
  must be classified. All 14 `measured`/`derived` rows name `sim/`
  experiments that ship a committed `testbench/`. Two evidence directories
  have separate roles. `sim/por-iq/` is a derivation
  over `temp-accuracy-vt`'s raw logs (`por-iq` and `iq-total` list that
  testbench), and `sim/devchar/` is cited only as an informative physics
  anchor. The remaining rows are listed by their basis, including design
  decisions such as `temp-trim-strategy`, the analytic self-heating bound,
  `area` from `layout/reports/temp_por_top/stats.json`, and the
  `[TBD]` `por-digital-min-vdd`.
  **It does not re-run a testbench or re-derive any measured value**, and it
  does not assert any row passes — the disclosed exceptions under item 8
  still apply. `sim/harness/README.md` is a path-only member: each
  cold-start command must still appear in it, and its other prose is not
  bound. So is `sim/por-brownout-slew/testbench/README.md`, a narrative file
  no harness code reads: it must exist, and nothing more is claimed of it.
- **Item 10.** `LICENSE` contains the Apache License text; `README.md` states
  what the block is, links the spec, has a reproduction section and a
  license section; the spec has anchored rows; CI runs `signoff/check.py`.
  `LICENSE` and the spec are hashed members, so editing either requires
  `--regen` and a look at the diff. `README.md` and `ci.yml` are path-only
  members: those assertions, and the PDK pin item 9 extracts from `ci.yml`,
  are what is checked, and an edit that keeps them needs no `--regen`.

Consequence for the fleet roll-up
([2AMLogic/2am#956](https://github.com/2AMLogic/2am/issues/956)): `klt
signoff --fleet` consumes `block-manifest.json` and names one unmet T1
item per block as its own `blocks[].blocking_item` — a field of that
roll-up's output, not of this block's `tier-report.json`. It prefers an
item with a real check behind it over the structurally ungradeable
items 1, 2, 9 and 10, so this block is reported against a substantive
gap. Which items are unmet is the per-item table above; the verdict of
record is `tier-report.json`.
The items the table above still grades `unmet` are what stand
between this block and T1.

## Item 7 — `klt pex` evidence, its `body_bias` status, and what was patched

The report, receipts and manifest pin identify `sha256:91f1e968…`: the #864
resistor redraw, the #856 PNP redraw and the #852 Metal1 extension, measured for
[#881](https://github.com/2AMLogic/gf180-temp-por/issues/881). Item 7 passes the GDS freshness check.
The errored rows described below keep it `unmet`.

`layout/reports/temp_por_top/pex.json` is `klt pex 0.8.0` run with
`--measure-command` (`sim/pex/run_pex.sh` reproduces it; the staged requests are
committed under `layout/reports/temp_por_top/pex-requests/`;
`run_pex.sh --cell temp_core|por_output_chain` does the same for the two
cell-level reports, whose benches instantiate the cell rather than the top). The grader quotes
the report's `body_bias` on the citation and does not grade on it, so the
claim states it:

- **`body_bias.status: "biased"`**, `unbiased_device_count: 0`: on
  the measured GDS (`91f1e968…`) the deck finds a tie for every well. Each of the 64 PMOS
  bodies sits on a deck-synthesized tie net off `VDD` (58) or `xtemp.NT`
  (6). All 71 NMOS bodies and all 19 bipolar bases tie to `VSS`. The previous
  report was taken on GDS `sha256:a119a12b…` before #532 drew the taps and
  graded `unbiased` with `unbiased_device_count: 64` on six deck-synthesized
  well nets: that figure tracked the drawn layout, not the deck, and moved
  with the layout. The two reports are not the same measurement of the same
  netlist -- here nothing is tied after extraction, there six wells were.

The separate [temp_core PEX report](../layout/reports/temp_core/pex.json)
covers 216 decks and reports 4320 delta rows with zero errors. Its
`rtrim_nom_k`, `rtrim_lsb_pct` and `rtrim_range_pct` channels each report a rounded 0.000 % delta for all 216 decks. Both legs
drive the same four standalone
schematic ladders (`xL00/32/33/63`) at 2.5 µA. Replacing the DUT leaves
these stimulus nodes untouched. The step and span in DR-036 therefore have
schematic characterization only. [Stimulus](../sim/temp-core-designer-check/testbench/stimulus.spice) · [Measurement expressions](../sim/temp-core-designer-check/testbench/tb.json)

The extracted leg is still **patched before it is simulated**;
`sim/pex/measure.py` prints each patch on stderr and keeps
`extracted-patched.spice`:

1. Each of the 19 extracted `Q… bjt` cards becomes `XQ… pnp_10p00x10p00` (the
   deck has one generic bipolar class), after checking `AE=100P`.
2. The `.SUBCKT` header lists the same pins in the schematic's order.
3. No well source is added on this GDS. `layout/postlayout.py:body_ties()`
   names the net the schematic puts each well on, and a well the
   `klt lvs 0.8.0` correspondence shows as a net of its own gets a 0 V source
   to that net. On the layout measured here the compare merged every well
   into its target -- `xbias.NW1`, `xcmp.NW1`, `xcmp.NW2`, `xpor.NW1` and
   `xtemp.NW1` into `VDD`; `xbias.NWQ` and `xtemp.NWQ` into `VSS`;
   `xtemp.NW2` into `xtemp.NT` -- which is the drawn taps doing the tying, so
   `measure.py` reports each merge and adds nothing.

`klt pex` therefore reports `body_bias` for the *unpatched* extraction, and
the numbers were measured on the patched one.

Settings that decide the numbers, all in `sim/pex/run_pex.sh`:
`--deck-option poly_res=3k` (the schematic's resistor flavour; the default `1k`
shifts the divider) and `--substrate-tie-ohms 0` (the default leaves the
synthesized substrate floating at 1e12 ohm, so every ground capacitance hangs
off a floating node and couples nets to each other: with it, VREF's 127.5 fF
to `vsubs` removed the comparator's hysteresis entirely. Dropping that single
capacitor, or tying the substrate, restores 190 mV).

Errored rows (reported, not relaxed): 72 of 13959 `delta[]` rows are `status: error`,
all `por-brownout` at 8 corners (`V2.97` at `-40C`/`27C` with a slow or fast
process split, plus `V3.30 ss -40C` -- the same eight corners as the report
this replaces). `sim/pex/measure.py` passes a `.meas` that yields no value on
as `value: null`, and a derived row left ungraded because such a measurement
is its input the same way; on these rows the schematic leg never re-asserts
reset while the extracted leg does (e.g. `treassert` 20 us), so the report
grades `error` and item 7 grades `unmet`/`check_failed`. Each of the three
cards errors at a corner, and so do its step-level vector (`s1.raw_m_…`) and
its top-level row: nine rows a corner where the report this replaces carried
six. The row count grew for the same reason in every slug: the harness now
stages each bench as a one-step `analysis_steps` request, so a `.meas` card is
reported under its step as `s1.<name>` and every derived row is reported twice
more, as the step's `s1.raw_m_<name>` vector and as its own top-level row.
That is a change in how the harness reports, not in the circuit. This is the
result of the run; no threshold or bench was changed. The cause is measured
([#405](https://github.com/2AMLogic/gf180-temp-por/issues/405),
`sim/por-brownout/control/schematic-nonreassert.md`): the deck's 1 us dip edge
leaves RESETn tracking the rail, and the single post-recovery POR_RAW pulse
(about 16 us at `ss V2.97 -40C`) is shorter than the deglitch dwell, so the
schematic never re-asserts while the extracted leg does. The same eight corners
already error in the schematic-only records. It is not a `.meas` window
problem, and `set wnflag=1` changes nothing. The grade stands.

Measured result: thresholds agree within 0.35 % (`vpor_rise_v`, `vpor_fall_v`),
`v_hys_mv` within 4.3 % (190.0 mV extracted against 183.6 mV on the schematic
at the typical corner, in line with the repo's own post-layout record), and the
large relative deltas are on near-zero rows (`vref_settle_drift_mv`,
`por_raw_hi_droop_mv`, `v_hys_rate_guard_delta_mv`), where the absolute values
are millivolts or less.

For new runs, `sim/pex/run_pex.sh` defaults to `SIM_KLT_VERSION=0.10.9`.
The report cache requires an exact version match between the simulation
client and every fleet runner. On a mismatch the launcher prints one line per
submitted request to stderr, and a re-run submits that request again.

The committed `temp_por_top/pex.json` was collected with the `klt 0.10.9`
simulation client. It records 351 corners on each leg, extraction with
`klt 0.8.0` and KLayout 0.30.14, and the extraction PDK build. The staged
grid contains 39 requests per leg. [`pex-receipts.md`](../layout/reports/temp_por_top/pex-receipts.md)
is written from the per-request reports the driver retained on the builder
host, one job ID for each of the 78 requests (351 of 351 corners per leg),
with client `klt 0.10.9`, runner `klt 0.10.9` on 17 jobs and `0.10.15` on 61,
and `runner_compatibility: match` and runner model library SHA-256
`f6f4a96e…` on every job. All 78 jobs were launched for this GDS on
2027-01-01 and 2027-01-02 with `klt sim --submit-only` and collected with
`klt sim --attach`. Each job's uploaded netlist and DUT are byte-identical
to the files the measured commit stages. The receipts give the
matching and the checks for each job. Measured result against the previous report (GDS `029d3c25…`):
13,887 pass, 0 fail, 72 error, unchanged and on the same rows. The #852
Metal1 extension changed the extraction netlist (`c7ea664d…` to `b4a882c5…`, still
239 devices on 136 nets). The extracted value moved in 4,805 rows, by at
most 1 µV on the two thresholds and 0.001 mV on `v_hys_mv`; the schematic
values are identical. The largest move is one `t_reassert_us` row (`fs`,
2.97 V, −40 °C): 52.33 µs in the previous report and 62.71 µs now, against
61.09 µs on the schematic.

Each request supplies one literal `.param vdd_val`. `build_requests.py` refuses
a swept supply axis, and `measure.py` checks the returned corner count. With
DR-032 the extraction moved to the packaged `open_pdks f6eeac7d…` build. The
previous report recorded KLayout 0.30.12 and `open_pdks c6d73a35…` with a
`mismatch` against the packaged build. The earlier report gave 0.24 % and 4.3 % for the two figures
above; the two builds are not otherwise compared number-for-number here.

## Item 11 — graded `met` on released-tool evidence (`klt 0.7.0`)

[klayout-tools#2025/#2057](https://github.com/2AMLogic/klayout-tools/issues/2025)
added T1 item 11, "Power delivery (structural)", on 2026-09-19. It first
shipped in a published release in `klt 0.6.0`. Until [#342](https://github.com/2AMLogic/gf180-temp-por/issues/342)
moved the grader pin there, the pinned `klt 0.5.0` bundled a tiers doc that
stopped at item 10, so `tier-report.json` rendered `t1_item_count: 10` and
this item had no row at all. Moving the pin re-graded existing evidence and
produced none: `block-manifest.json` is unchanged, and items 3, 4 and 8 stay
`met` (item 3's citation now also quotes the DRC `coverage` block, which
changes no verdict).

The pin has since moved again, to `klt 0.7.0`. The operator ruling on
[PR #351](https://github.com/2AMLogic/gf180-temp-por/pull/351) declined to
accept item 11 as `met` on evidence produced by an unreleased build — the
one report under `layout/reports/` that answered to a `main` build rather
than a release — so the report was regenerated with the released `klt 0.7.0`
(which carries every `klt erc` capability the spec's `ties[]` declarations
need; see below) and the verdict re-graded: unchanged. `block-manifest.json`
is still unchanged, and items 3, 4 and 8 still grade `met`.

The report has since been regenerated once more, on the released `klt 0.8.0`
that `layout/toolchain.json` has pinned since #400 (the build the DRC/LVS
evidence is produced with). The verdict re-graded unchanged again, and the
manifest's item 11 entry is still unchanged: its pin is the GDS hash the
report's `provenance.input.content_hash` names, which did not move.

For an analog block, item 11 wants a `klt erc` supply-spec run (every declared
supply resolving to exactly one electrical island, zero `erc.missing_tie`)
plus an LVS report whose reference carried the supply nets.

**#300 produced both, and both are now clean.**

- `layout/reports/temp_por_top/lvs.json` is a SPICE-reference compare
  (`status: match`) with `VDD`/`VSS` both present in `net_correspondence`,
  which is what item 11's analog column asks for by construction.
- `layout/reports/temp_por_top/erc_supply.json` (regenerated with the
  released `klt 0.8.0` in #400, and with the released `klt 0.7.0` before
  that) reports
  `erc_finding_count: 0` — zero `erc.supply_short` and zero
  `erc.unconnected_net`, so each declared supply resolves to exactly one
  electrical island — with `provenance.input.content_hash` matching the
  committed GDS and `provenance.spec.content_hash` matching the committed
  spec.

**Freshness is gated repo-side.** The grader reports
`input_verified: true` for the GDS, but does not check the supply spec's hash
against the report, so `signoff/check.py` (`check_erc_supply_freshness`) re-hashes the GDS and
the supply spec the report names and requires them to equal
`provenance.input.content_hash` / `provenance.spec.content_hash`. A missing or
unreadable report, input or recorded hash is a failure, not a skip. It needs no
PDK and runs no `klt erc`; on failure, re-run the ERC and commit the
regenerated report rather than editing hashes. Unit tests:
`python3 -m unittest discover -s signoff/tests -t signoff/tests`.

It took two passes to get there, and the first one is the more useful
record. #300's first pass (PR #303) reported one `erc.supply_short` naming
`VDD`/`VSS`, root-caused to `klt erc`'s connectivity model registering no
device extraction, so this block's real poly-resistor bias/reference network
and its supply-sensing sense divider read as plain wires bridging the two
rails. Rather than tune the spec until it passed — every spec-side
workaround tried (dropping the `Contact` via, downgrading the nets to `kind:
"signal"`, omitting `Poly2` from the stackup) was strictly worse than the
finding itself — it was filed upstream, generically, as
[klayout-tools#2183](https://github.com/2AMLogic/klayout-tools/issues/2183)
and the honest `unmet` was committed. Upstream then fixed it
([klayout-tools#2205](https://github.com/2AMLogic/klayout-tools/pull/2205),
commit `ddf47e78`) by adding a `devices[]` spec array that subtracts a
declared device-body marker layer from a conductor role before connectivity
is registered. The spec now declares one such entry (`RES_MK` `110/5` on
the `poly2` role) and the finding is gone. `layout/README.md`'s "Item 11"
section has the full account, including why `RES_MK` and not the `Resistor`
`62/0` ID layer, and the measured over-coverage cross-check showing the
carve-out removes no gate region.

**The unreleased-build caveat is retired; the spec-declaration gap it hid
behind is now disclosed in its place.** The #310 caveat — that the report
was produced by a post-`v0.6.0` `main` build because the
released `v0.6.0` lacked `well_requires`/`well_excludes`
([klayout-tools#2339](https://github.com/2AMLogic/klayout-tools/issues/2339))
and `well_requires_boxes`/`well_excludes_boxes`
([klayout-tools#2540](https://github.com/2AMLogic/klayout-tools/issues/2540))
— no longer applies: `klt 0.7.0` shipped both, and the committed report names
`provenance.klt_version: "0.8.0"` with no build suffix. Per PR #351's
operator ruling, item 11 counts as `met` only on this released-tool
evidence, and it passes on it: same zero findings, same four `checked` ties,
same `input`/`spec` hash pins as the run it replaces (the grader's rendered
verdict is byte-for-byte the same verdict modulo the checklist text and
`build` block).

Two things did change with the regeneration, both recorded here rather than
papered over:

- **The spec file lost its inline `_comment` block.** `klt 0.7.0` enforces
  strict spec-key validation
  ([klayout-tools#2243](https://github.com/2AMLogic/klayout-tools/issues/2243)):
  any key outside the erc spec schema is a hard error, and the schema has no
  comment convention, so the 291-line justification block that used to travel
  inside the spec as a top-level `_comment` key moved verbatim to
  [`layout/cells/temp_por_top.erc-supply-spec-NOTES.md`](../layout/cells/temp_por_top.erc-supply-spec-NOTES.md).
  The spec's content hash moved with it — `provenance.spec.content_hash` is
  now `sha256:ad967752…` (it was `sha256:7d95fad8…` before #856 rebuilt the spec's PNP tie classes on the per-device cells, `sha256:fbbcb281…` before #755 moved the spec's absolute boxes with the floorplan, `sha256:efb62a55…` before #733 re-stamped it, `sha256:773047b1…` before #532 did, and `sha256:88b908db…` before that) — and `check.py`'s
  freshness gate re-derives the pair on every run.
- **The spec declares seven layers the stream draws and it declares
  nowhere** — `erc_coverage.layers_in_stream_without_declaration` is
  non-empty, and the tiers doc `klt 0.7.0` bundles
  ([klayout-tools#2389](https://github.com/2AMLogic/klayout-tools/issues/2389))
  makes quoting it part of the claim: `31/0`, `32/0`, `49/0`, `62/0`, `75/0`,
  `117/5`, `117/10`. Named from the curated `gf180mcu` deck's own layer
  table (which cites the PDK's LVS deck): Pplus (31/0), Nplus (32/0), SAB
  salicide block (49/0), the `Resistor` high-sheet-rho poly mark (62/0),
  FuseTop (75/0), CAP_MK (117/5) and MIM_L_MK (117/10) — every one an
  implant, marker or ID layer. None is a conductor level the supply could
  route on: this block's entire drawn interconnect stack (Poly2, Comp,
  Metal1–Metal5, Contact, Via1–Via4) plus both label layers is declared in
  the spec's `stackup`/`label_layer`, so a rail that moved or grew on any
  routable level would still be inside the model the clean read ran on.

**`erc.missing_tie` is now computed, resolved by #310.** The spec declared no
`ties[]` until then, because on every `klt` build this repo could reach at
the time, declaring one collapsed a real design into a single island and
reported a *different* false `erc.supply_short`
([klayout-tools#2169](https://github.com/2AMLogic/klayout-tools/issues/2169)).
That bug is fixed upstream (the fix predates even `v0.6.0`), so the spec now
declares six `ties[]` entries covering the substrate and well ties in the
design. The committed report shows zero `erc.missing_tie` findings with
all six graded `checked` — see `layout/README.md`'s "`erc.missing_tie`: now
computed" section for the full per-entry account and the falsifiability
checks run against this GDS before any of it was committed.

A third, smaller tool gap surfaced while verifying the carve-out and was
filed generically as
[klayout-tools#2226](https://github.com/2AMLogic/klayout-tools/issues/2226):
`provenance.devices[].body_area_um2` reports the marker layer's own area
rather than the area actually subtracted from the declared role, so the
report cannot by itself distinguish a carve-out that bit from one declared
on the wrong role. It does not affect this verdict — the areas were measured
independently — but it is why they had to be.

## Running it

```bash
# Install the pinned grader (separate from layout/toolchain.json's pin --
# see toolchain.json for why)
uv tool install --force 'klayout-tools[yield]==0.9.1'

# The gate CI runs: re-grade the tree, fail on any drift from the committed verdict
python3 signoff/check.py

# Rebuild the item 1/2/9/10 inventories + envelopes + manifest pins and rewrite
# tier-report.json, after evidence or the checklist legitimately moves.
# Refuses (writes nothing) unless the grader is the pinned one, or if the
# inventory audit fails.
python3 signoff/check.py --regen
```

Item 3's tap-distance report is not written by `--regen`. It is the committed
output of one `klt tap-distance` run on the committed GDS — the invocation
quoted under "Item 3" — so regenerate it the same way whenever
`layout/cells/temp_por_top.gds` moves, and re-read the disclosure against it:

```bash
uvx --from "klayout-tools[yield]==0.9.1" klt tap-distance layout/cells/temp_por_top.gds \
  --subject '22/0 & 31/0 & 21/0 - 30/0' --taps '22/0 & 32/0 & 21/0' \
  --island '21/0' --max-distance-um 20 --format json \
  > signoff/evidence/tap-distance/temp_por_top.tap-distance.json
```

An exit status of `0` is the measurement passing (`status: pass`). An exit
status of `3` is also a measurement, not a failed run — an island is over
the limit — and its output is not committed until item 3 discloses every
failing island with a table row, which `check_tap_distance_disclosure`
enforces.

### On a host that must not install the pinned grader

`check.py` runs whatever `klt` is first on `PATH`. A shared dispatch host must
not install the pinned build, so use the throwaway form, which resolves
`signoff/toolchain.json`'s pin through `uvx` and installs nothing host-wide:

```bash
python3 signoff/check.py --klt-pin           # grade with the pinned klt
python3 signoff/check.py --klt-pin --regen   # re-anchor with the pinned klt
python3 signoff/check.py --klt EXE           # or point at any grader executable
```

With it, `check.py` prints `ok   grader is the pinned klt 0.9.1`. Without it,
the read-only gate runs on the unpinned grader and only produces the
`warn grader is ...` line, which does not change its exit code and does not
make it unusable. What the mismatch does and does not affect:

- **A drift-only failure is real and re-anchorable on any host.** Citation-hash
  drift is computed from file digests, not by the grader. Measured with an
  unpinned dev build against a report rendered by the pinned one, the two
  renders differed at 9 leaf paths, none a verdict (six `build.*` fields, two
  tiers-doc prose fields, `source_doc_content_hash`), with 0 stale citation
  hashes and an equal verdict projection.
- **`--regen` refuses an unpinned grader.** A report it wrote would carry
  those same `build.*` fields, the tiers-doc prose and
  `source_doc_content_hash`, stamping the verdict of record with an
  unreleased build (`is_release: false`) — and because the drift check
  compares a projection that leaves out `build`, nothing else would catch
  it. So `--regen` writes nothing, exits non-zero and prints
  `python3 signoff/check.py --klt-pin --regen`. Regenerate with that.

No PDK, no xschem, no ngspice — `klt signoff --manifest` only reads committed
JSON envelopes, so this runs in the headless `checks` CI job on every push and
PR.

**`--regen` is not a way to make a failure go away.** It rewrites the verdict
of record. If it changes a `met` row to `unmet`, the claim genuinely got
weaker and the table above has to be corrected in the same commit.

## Item 5 — `klt sim` envelopes per ratified row

Item 5 grades the cited five-pad assembly and constituent-cell
configurations. Its row coverage applies to those citations. The
three-pad minimum qualifying brownout and grid-wide 300 ns dip-immunity
boundary are open in the variant characterization under item 8.

`spec_rows."5"` declares the fourteen rows that
`evidence/inventory-testbenches.json` classifies `measured` or `derived`.
The gate compares the declarations with the row classification used to build
that inventory. `evidence."5"` names the rows claimed for each citation.
Both gate modes reject aliases such as `"5.analog"` or `"05"` before grading
or rewriting evidence. They also reject missing, unexpected or duplicate row
IDs. The pinned grader credits a named row when the envelope has a passing, limits-bearing
measurement tagged with that row. For simulation reports it compares the
manifest pin to the report's `provenance.input.content_hash`.
`signoff/check.py` re-hashes the staged `body.spice` and every included
testbench in `environment.netlist_closure` against the recorded digests.
Each direct simulation citation pins the sibling `request.json` bytes in
`request_content_hash`. New envelopes also embed the finalized request's
SHA-256 in `body.spice`, binding the request to the deck digest in the fleet
report. The four records listed below predate this format. The gate checks
them against the reviewed request/report pairs using independent byte
digests. The gate rebuilds the envelope from the live `tb.json`
with the same harness code as `--envelope` and the PDK settings embedded
in the archived deck. Both the read-only gate and `--regen` compare the
executable SPICE cards, including stimulus parameters and solver options,
and the request's solves, sampling cards and measurement expressions.
New envelopes record the submitting host's ngspice initialization in a
comment in the hash-bound deck, before the producer combines it with the
bench commands and removes duplicates. Older envelopes with ambiguous
host settings can supply the original list in the citation's
`host_ngspice_init` field.

The gate matches the distinct coordinates in each report to the full process,
temperature and supply grid, including the four passive corners, the ratified
2.97, 3.30 and 3.63 V rails, and any additional rails or temperature planes
the experiment declares. Every requested output and published step
measurement must have one finite reading per
coordinate. Its limits and extrema must agree with the request and readings.
For each limited measurement, the reported binding corner must have the
recorded value and attain the smallest signed margin in the grid. Any tied
corner is valid. Signoff applies the harness's grid-wide spread bounds
to those readings, including the pulse, PTAT and CTAT spread floors. It
also runs the producer's fleet acceptance checks using the archived client
model-library digest for the comparison with each runner.

For the four untagged ramp-rate chatter checks, the first and last RESETn
release crossings must agree within 1 ns at every rate and at each of the
81 corners. For each current row the gate checks the readings against the
strict µA ceiling in the spec's Target column, including reports produced
with inclusive limits.
It also compares item 5's per-citation rows, coverage, declared gaps and
each listed evidence file and digest with the committed tier report, even
when the overall verdict stays the same.

Each simulation envelope is one request over the whole grid, taken with
`python3 sim/run_corners.py <testbench> --envelope` on the batch backend and
committed under `sim/<experiment>/records/<record-id>-envelope/` as
`request.json`, `body.spice` and klt's `report.json`, with a README that
records the command, the fleet job and the binding corner of each tagged
measurement. All are schematic netlists.

| Envelope | Grid | Rows covered |
|---|---|---|
| `sim/por-vth/records/20261225-132634-9a4235b-envelope/` (the [#388](https://github.com/2AMLogic/gf180-temp-por/issues/388) pilot) | 9 × 3 × 3 | `por-vth-rise`, `por-vth-fall`, `por-hysteresis` |
| `sim/por-ramp-rate/records/20261226-070002-6a24478-envelope/` | 9 × 3 × 3 | `por-ramp-rate` |
| `sim/temp-accuracy-vt/records/20261226-083410-8dd4e76-envelope/` | 9 × 3 × 4 (the 81 points plus the 25 °C plane) | `iq-total`, `por-iq`, `temp-accuracy-untrimmed`, `temp-iq`, `temp-vt-transfer` |
| `sim/por-output-chain-pulse/records/20261226-082618-8dd4e76-envelope/` | 9 × 3 × 3 | `por-reset-pulse` |
| `sim/por-brownout-slew/records/20261226-202544-db74b2c-envelope/` | 9 × 3 × 3 | `por-brownout` |
| `sim/por-output-chain-floor/records/20261226-214406-af01374-envelope/` | 9 × 3 × 3 | `por-reset-valid-floor` |
| `signoff/evidence/model-run/temp-accuracy-trimmed.model-run.json` | 108 | `temp-accuracy-trimmed` |
| `signoff/evidence/model-run/temp-supply-sensitivity.model-run.json` | 36 process/temperature groups × 3 rails | `temp-supply-sensitivity` |

Both cited model runs read and hash the same fleet report. The producer requires
one PTAT reading at each of the 108 expected coordinates, including all
27 points at 25 °C. The gate checks each model's source digest and verifies
the source deck and request against the live testbench, including when the
fleet report is cited only through a model. These commands reproduce the files.

```bash
python3 sim/temp-accuracy-vt/build_trimmed_model_run.py 20261226-083410-8dd4e76 --write
python3 sim/temp-accuracy-vt/build_trimmed_model_run.py 20261226-083410-8dd4e76 --row temp-supply-sensitivity --write
```

For `temp-accuracy-trimmed`, `analyze_derived.derive_trimmed` grades the
shipped code-32 strap, `V(PTAT)/K0 - T`, at all 108 points (DR-037). All
fall inside ±1.5 °C. The range is −0.335…+0.099 °C, with extrema at
`ff_25c_2.97v` and `bjt_ss_125c_3.63v`.

For `temp-supply-sensitivity`, `analyze_derived.derive_supply_window` uses
the peak-to-peak PTAT span across 2.97, 3.30 and 3.63 V. All 36 groups meet
the 0.33 °C limit. The largest span is 0.1216104 °C at `res_ss`, 125 °C,
between 2.97 and 3.63 V. The fleet report also records a per-point shift
from nominal. Only the full-window model is cited for this row.

What the envelopes do and do not say:

- **The corner share only.** `temp-accuracy-untrimmed` and
  `temp-accuracy-trimmed` are `[3σ]` rows; whatever item 5 cites for them
  bounds the systematic/corner term against the ratified target and says
  nothing about local mismatch, which is item 6's Monte Carlo evidence and
  reads far outside the target (DR-029). A passing citation here does not make
  either row met.
- **`por-iq` and `iq-total` bounds.** `por-iq` is graded against the spec
  table's current target, <3.0 µA (DR-018's re-cost from the withdrawn
  1.0 µA); the two decks that measure it carried the withdrawn 1.0 µA until
  #389. `iq-total` is an independently ratified ceiling since DR-018, and
  `temp-accuracy-vt` now bounds its direct released-state measurement at
  <21 µA, a reading the manifest had reported unchecked.
- **Retained failures no envelope cites.** `sim/por-brownout/` (0/81: its
  1 µs dip edge is outside clause (c), DR-011), `sim/por-brownout-spurious/`
  (0/81, DR-013) and `sim/por-glitch/` (0/81, DR-014) stand as Markdown
  records. A failing envelope cannot be a coverage citation -- it would grade
  the whole item `check_failed` -- and none of them measures a ratified bound
  the row claims.

**`por-reset-valid-floor`: the below-floor pull-down, on the schematic cell
([#880](https://github.com/2AMLogic/gf180-temp-por/issues/880)).** The
envelope is `sim/por-output-chain-floor/`: `RESETn` against a slow 0 V → VDD
ramp with `POR_RAW` held low, into the 5 pF reset-pulse load. All 81 corners
pass the row's valid-low bound, V(`RESETn`) ≤ min(0.1 × VDD, 0.3 V), over
this measured range: the 0.3 V half over the whole ramp, the 0.1 × VDD half
only where VDD > 1 mV. The deck masks the ratio at and below 1 mV, so the
envelope is no evidence for that half there. The report also carries two
run-level warnings, `batch_ngspice_init_unverified` and `process_leg_check`
(the resistor and BJT legs read identically to typical); the envelope's
README describes both. The ratio half binds at `sf`, +125 °C, 2.97 V (0.551 % against
10 %) and the absolute half at `ss`, −40 °C, 2.97 V (1.74 mV against
300 mV): the two binding corners the row names, each reproduced from the
row's August schematic record, 20260802-205904-bdc077d. The ratio maximum
is tied across the three `sf` / 125 °C supplies. This is the corner share
of one cell on a schematic netlist. Re-assertion after a brownout dip is
`por-brownout`'s (DR-011), and post-layout verification of the row is
item 7's.

**`por-brownout`: qualifying-dip re-assertion only
([#878](https://github.com/2AMLogic/gf180-temp-por/issues/878)).** The
envelope is the 2.30 mV/µs rung of `sim/por-brownout-slew/`: a 1.0 V dip
held 50 µs, meeting the row's clauses (a) to (c), with
`m_resetn_ratio_min_in_dip` ≤ 0.1 tagged for the row. All 81 corners pass;
the maximum binds at `fs`, −40 °C, 3.63 V (−3.63e-07 against 0.1). It says
that `RESETn` reaches valid-low inside such a dip at every corner, and
nothing more. DR-013's spurious-assert findings are about the voltage
`POR_RAW` asserts at during the dip and recovery -- 74 of 81 corners above
`VPOR↑,max` at 2.30 mV/µs -- and DR-014's about `VDD`-level glitch
rejection on a 300 ns excursion. Both stand as recorded and neither is
relaxed by this citation; post-layout verification of the row is item 7's.
Tagging the check changed only the `description` of the rung's manifest, a
recorded input of the rung-shift attribution control. That control's
receipt was re-bound rather than re-run
(`run_rung_shift_attribution.py --rebind-manifest`), after checking that
every saved deck still carries the manifest's options and that its report
reproduces byte for byte.

**`temp-trim-strategy` is not one of these rows.** It states a trim
mechanism with its measured LSB and range and no pass/fail limit, so it is
classified as a design definition
([DR-036](../spec/decision-records/DR-036-temp-trim-strategy-is-a-definition.md),
[#879](https://github.com/2AMLogic/gf180-temp-por/issues/879)). Item 5 does
not grade the LSB or range.

## Item 6 — statistical rows, graded against the ratified `[3σ]` basis

The two `klt yield` reports cover the five `[3σ]` rows for the original
block. The POR report uses the comparator with ideal VREF and IBIAS.
The reset-only assembly's distribution remains open in [#936](https://github.com/2AMLogic/gf180-temp-por/issues/936).
On the five-pad assembly, with `bias_core` in the loop, the three POR rows
are measured and not met under local mismatch
([DR-041](../spec/decision-records/DR-041-five-pad-por-thresholds-not-met-under-mismatch.md),
[record](../sim/por-vth-mc/records/20270102-033120-b33ed04.md),
[draw accounting](../sim/por-vth-mc/records/20270102-033120-b33ed04-draws.md)).
That campaign is not a `klt yield` citation: the POR citation graded here
is still the comparator-only report, so its `met` is the comparator's and
not the assembled block's.
The temperature report is built from the raw ngspice logs committed under
`sim/temp-accuracy-mc/corners/` (that campaign was not re-run); the POR one
from the N=1400 re-run of `por-threshold-mc` on the batch fleet
([#416](https://github.com/2AMLogic/gf180-temp-por/issues/416)), whose logs are
DR-030 evidence in the artifact store. `signoff/yield_samples.py` reads the
logs through the harness's parser and writes `evidence/yield/<experiment>.samples.json`.
CI checks the sample sets with `python3 signoff/yield_samples.py --check`.

The temperature experiment models the cell at 500 nA ideal bias with code 32
strapped on every draw. The logged `terr_untrim_c` is the PTAT pin voltage
divided by 4.308842 mV/K minus the fixture temperature in kelvin. Item 6
grades that error twice, as `terr_untrim_c` at ±3 °C and `terr_code32_c` at
±1.5 °C. Both the nominal and defect campaigns use this rule. The original
`terr_trim_c` result (37.2–65.8 % in range) models per-die 25 °C gain
correction and a signed half-step. [Archived DUT](../sim/temp-accuracy-mc/netlist-snapshots/20260802-082345-989ce7a.spice) · [Testbench](../sim/temp-accuracy-mc/testbench/tb.json) · [MC record](../sim/temp-accuracy-mc/records/20260802-082345-989ce7a.md)

Regenerate each yield report with

```
klt yield signoff/evidence/yield/<experiment>.samples.json --target-ci-halfwidth 0.05 --format json \
    > signoff/evidence/yield/<experiment>.yield.json
```

Run with `klayout-tools[yield]==0.9.1` (the `klt-yield-native` wheel resolves
on that release; `uvx --from "klayout-tools[yield]==0.9.1" klt yield --help`
runs). Output is byte-reproducible.

- **Records**: the schematic-level `20260802-082345-989ce7a` (temperature) and
  `20261228-190838-71e6e28` (POR; supersedes `20260802-083749-3b9b414` as the
  cited POR campaign); the `-postlayout` re-runs belong to item 7. The POR
  record's raw logs and netlist snapshot are named by
  `manifests/artifacts/por-threshold-mc-20261228-190838-71e6e28.manifest.json`.
- **Seed / N / corners**: temperature — seed base 20260802, N=500 per binding
  point; POR — seed base 42000000, N=1400 per binding point (7000 draws on
  five `klt sim --batch-set` fleet jobs, one per binding point; seeds
  42000000–42401399, disjoint from the temperature campaign, the #685 probe at
  41000000 and both negative controls). Per-sample
  `.option seed = base + binding_index*100000 + sample`, local mismatch only at
  each row's own binding corner; the corner combination is in each report's
  `source.provenance.corner_matrix`. `tb.json`'s `mc.n`/`mc.seed_base` are the
  testbench's run defaults, not what either cited record ran: the sample set
  takes both from the record.
- **Limits** are the rows' ratified windows from each `tb.json`; unchanged.
- **`target_yield` = 0.9973**: the Gaussian mass inside mean ± 3σ, which is
  what spec section 2's `[3σ]` basis stands for.
- **`--target-ci-halfwidth 0.05`**: the resolution the spec's own N ≥ 500 floor
  supports in the worst case (±4.4 points at 50 % yield). The tool default
  (±1 point) would need ≈ 8 500 samples per point and would mark every row
  undersized regardless of what it measures.

Results (see the reports for per-binding-point numbers):

| row set | verdict | why |
|---|---|---|
| `temp-accuracy-untrimmed`, `temp-accuracy-trimmed` | `fail`, sample size `sufficient` | At code 32, 33.4–40.4 % fall within ±3 °C and 16.2–18.8 % within ±1.5 °C, against the 99.73 % target. |
| `por-vth-rise`, `por-vth-fall`, `por-hysteresis` | `pass`, sample size `sufficient` | 1400/1400 samples inside the window at every one of the 15 (row, binding point) combinations, with zero errored or unmeasurable draws; N = 1400 clears the 1 365 the tool asks for, so 0 failures bounds yield to ≥ 99.7369 % at 95 % confidence, above the 99.73 % target. Cpk 2.9–23, in line with the superseded N=500 record. [#416](https://github.com/2AMLogic/gf180-temp-por/issues/416) |

**Negative control: detected on every measurement
([#417](https://github.com/2AMLogic/gf180-temp-por/issues/417)).** A yield
statistic that has never been shown to notice a bad design is an assumption,
so each measurement in both sample sets carries the samples of a seeded,
known-bad variant of its own campaign (`negative_control`). `klt yield` reads
`detected` when the variant's empirical yield is lower **and** its exact
Clopper-Pearson interval does not overlap the nominal's. The variants are
separate testbenches, each the nominal stimulus plus declared defect cards,
run at the same binding points with the unchanged row limits and an
independent seed base (30261106; the nominal's 20260802 range cannot overlap
it) — `sim/tests/test_defect_variants.py` holds them to exactly that:

| control | defects | record | fleet jobs |
|---|---|---|---|
| `sim/temp-accuracy-mc-defect/` | a 6.8 MΩ leak from temp_core's NB node to VSS | `20261227-201633-19f87ee` | `klt-sim-106040f80a97`, `klt-sim-4ccdc179c75e`, `klt-sim-e24d78524fd3`, `klt-sim-c4f466856152` |
| `sim/por-threshold-mc-defect/` | a 56 MΩ leak from the divider tap SNS to VSS, and a 560 kΩ shunt across the switched hysteresis segment (SNSB-VSS) | `20261227-201827-19f87ee` | `klt-sim-212f57c67339`, `klt-sim-7448c45f12b7`, `klt-sim-ef71a52b430b`, `klt-sim-4294166291f8`, `klt-sim-b4bcd9aec33d` |

Both control campaigns ran 500 samples per binding point on the batch fleet
with `klt sim --batch-set` deck-list requests and klt 0.10.0. All 4,500 samples
returned. The POR control keeps that N=500 while its nominal campaign is now
N=1400; `klt yield` grades the control as its own population with its own
denominator, so the comparison below does not depend on the nominal's size.
Fleet probes of 4–8 seeds per point informed the defect sizes. The initial
10 MΩ NB leak left untrimmed yield within about 10 percentage points of
nominal at one binding point. The initial 100 MΩ SNS leak shifted both POR
edges together, leaving too little change in hysteresis. The second POR shunt
loads the switched hysteresis segment directly.

**PDK builds behind each pair.** Both control records identify
`open_pdks f6eeac7d` on the submitting host. The temperature nominal record
identifies `open_pdks c6d73a35`, so that pair straddles two PDK builds and
cannot isolate the effect of the defect from a change in device models
([DR-032](../spec/decision-records/DR-032-open-pdks-revision-for-sim-evidence.md)).
The POR nominal record (`20261228-190838-71e6e28`) also reports `f6eeac7d` on
its submitting host, so the POR pair's host revisions match. The model library
the fleet runners read is unknown: they reported no model-library hash for
either campaign, and both records class that comparison `not_comparable`. Each
control job and each POR nominal job reported `runner_compatibility: match`,
which compares the klt client and runner, not the models.

| Measurement | Nominal empirical yield | Control empirical yield |
|---|---:|---:|
| Temperature, untrimmed | 33.4–40.4 % | 0–6.8 % |
| Temperature, code 32 (±1.5 °C) | 16.2–18.8 % | 0–2.4 % |
| POR rise | 100 % | 0–2 % |
| POR fall and hysteresis | 100 % | 0 % |

All 8 temperature and 15 POR comparisons read
`negative_control.verdict: detected`, with zero errored or unmeasurable draws.
Item 6 still grades `unmet / check_failed` against the nominal row requirements.

The control records cite their DR-030 manifests under `manifests/artifacts/`.
`python3 signoff/yield_samples.py --control` checks the testbench and netlist
hashes against each record and uses the seed and draw count recorded for the
run. It verifies the size and SHA-256 of each listed log before parsing it,
fetching missing objects from the artifact store. An unavailable listed log
stops extraction. Only a draw absent from the manifest counts as `errored`.

CI runs `python3 signoff/yield_samples.py --check` offline. For each binding
point it checks the source measurements against the recorded count, mean,
standard deviation, three-sigma bounds and empirical yield at the record's
original limits and printed precision. It rebuilds the tighter code-32 row
from the verified PTAT error samples. It also checks draw accounting
against the manifest before attaching the control to the nominal samples.
The nominal POR set gets the same treatment, since its logs are in the
artifact store: `--check` verifies the committed samples against the record's
Result table and the manifest's log list, and the provenance (record, seed,
draw count, manifest digest, fleet jobs) against the record itself. The
temperature set, whose logs are committed, is still re-derived from them byte
for byte. Nothing in `--check` needs the broker.

Follow-up: [#415](https://github.com/2AMLogic/gf180-temp-por/issues/415)
(temperature design gap). [#416](https://github.com/2AMLogic/gf180-temp-por/issues/416)
(POR at N ≥ 1 365) is closed by the record cited above; the post-layout POR
campaign (`20261205-175315-8956644`) still runs N=500 and belongs to item 7.
