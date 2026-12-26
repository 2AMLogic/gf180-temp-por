# `sim/por-brownout-slew/` — falling-slew boundary characterization (#60)

DR-011 root-caused `por-brownout`'s 0/81 failure to the rail's **falling
slew rate**, not its dip depth or dwell, and added a third qualifying
clause: `(c) falls no faster than dVDD/dt|fall,max`. DR-011 decision 2
forbade ratifying that bound from its own one-corner control evidence and
required a full 81-point characterization — this experiment.

## What varies, what is held fixed

Every rung shares the same 1.0 V dip target and 50 µs dwell as
`sim/por-brownout/`'s own qualifying dip (DR-011 decision 4: depth and
duration are already shown not to be the discriminator; only slew is
isolated here). The **one** free variable is the falling slew rate,
`slew_mvus`, held CONSTANT across the whole 81-point grid per rung by
writing the PWL edge time as an expression in `{vdd_val}` — see
`gen_rung.py`'s module docstring for why a fixed edge DURATION would not do
this (the dip target is a fixed absolute voltage, not a fixed delta below
`vdd_val`, so a fixed duration silently varies the realized slew by supply
corner).

## Workflow: adding a rung

```bash
# 1. Generate the rung's stimulus + BOTH tb.json manifests (overwrites
#    testbench/ and testbench-postlayout/ in place — neither is versioned per
#    record, per sim/README.md; only the frozen
#    netlist-snapshots/<record-id>.spice preserves what actually ran)
python3 sim/por-brownout-slew/testbench/gen_rung.py \
    --slew-mvus 3.40 --label k-slew-3.40mvus \
    --postlayout-supersedes 20260802-120940-3c3e728

# 2. Rebuild the frozen testbench netlists (schematic + post-layout) from the
#    current stimulus
python3 sim/build_tb.py por-brownout-slew

# 3. Run the full 81-point grid, minting a new append-only record
python3 sim/run_corners.py por-brownout-slew -j 16 \
    --claim "spec/target-spec.md#por-brownout clause (c) -- dVDD/dt|fall,max characterization, rung k-slew-3.40mvus"

# 3b. …or the same rung against the EXTRACTED netlist (#86/#87), which reads
#     testbench-postlayout/tb.json rather than testbench/tb.json. The grid
#     goes to the batch fleet (#766): the deck measures all three per-supply
#     window sets and `measure` selects among them, which a `klt sim` request
#     can carry. --klt-pin names the fleet runner's klt build (the harness
#     passes --wait-for-capacity 600 on every submission), and --supersedes
#     names the record that described the previous netlist.
python3 sim/run_corners.py sim/por-brownout-slew/testbench-postlayout \
    --backend batch --klt-pin 0.9.0 \
    --supersedes 20260811-211601-431ce50
```

Each record's own `Claim` line embeds the rung label and slew rate it ran,
so nothing about which rung produced which record is lost even though
`testbench/` itself is overwritten between rungs.

**Why the generator writes the post-layout manifest too (#188).**
`sim/build_tb.py`'s `POSTLAYOUT_FRAGMENTS` builds the extracted-netlist
*fragment* into `testbench-postlayout/`, but `sim/README.md` describes that
directory's `tb.json` as hand-authored — which is fine for an experiment
whose manifest is written once, and wrong for this one, whose manifest is
**regenerated per rung** (every rung shifts the per-supply measurement
windows, because the edge duration that realizes a given slew depends on the
rung). A hand-maintained post-layout copy would silently run the new rung
against the previous rung's windows. `gen_rung.py` therefore emits both from
the same `render_manifest()` output; the only differences are the netlist
name, the two provenance fields `sim/harness/testbench.py` requires for
`"extracted"`, and the appended POST-LAYOUT sentences — exactly the delta #87
landed by hand, which the generator reproduced byte-for-byte for the
`n-slew-3.46mvus` rung it was written against.

One sentence of that delta has since been re-worded, so the byte-for-byte
correspondence holds against #87's manifest as of commit `442ffd9` and not
after it: #87's claim text opened "Post-layout re-run (#87, under #18)",
which is a true sentence about the rung #87 itself ran and a false one about
every later rung the same generator emits (the post-layout ladder below the
ratified bound was run for #188, not #87). It now names the harness — "the
#86/#87 extracted-netlist harness (under #18)" — which stays true whichever
issue commissions the rung.

## Search strategy used (issue #60's design notes)

Sweep the control's own ladder (2300 / 23.00 / 15.33 / 11.50 / 7.67 / 2.30 /
0.77 mV/µs), refined by bisection once a corner's bracket is found. In
practice: `2.30` (81/81 PASS) and `7.667` (51/81 PASS, mostly −40 °C
failures) bracketed the transition; bisecting toward the binding corner (SS
/ −40 °C, matching this row's own architectural prediction) converged in a
handful of further full-grid rungs to a tight bracket: **PASS at 3.40 mV/µs,
FAIL from 3.4795 mV/µs**.

**The transition is not a single clean threshold.** Between roughly
3.48–4.2 mV/µs the SS/−40 °C family's three supply points do not fail in a
monotonic order as slew increases — e.g. 3.4795 mV/µs fails all three
2.97/3.30/3.63 V points, while the numerically faster (less safe) 3.613
mV/µs fails only the 2.97 V point. This knife-edge, non-monotonic behaviour
is consistent with `design/bias_core.md`'s starved-loop mechanism being a
nonlinear relaxation dynamic: near its own critical timing, small changes in
the falling edge's duration can shift the phase relationship between the
collapsing loop and the measurement window non-monotonically. The ratified
bound is chosen on the safe side of the *entire* transition band (a clean
81/81 PASS with robust per-point margins at 3.40 mV/µs — not merely one
bisection step above a single observed FAIL), so it is not undermined by
that non-monotonicity, but the zone itself is flagged as worth a follow-up
characterization rather than resolved here.

**Follow-up (#74).** Three additional full-grid rungs (3.42/3.44/3.46 mV/µs)
and an event-timing control at the `ss`/−40 °C binding family map the band's
shape and its mechanism: it is a race between the shrinking dip window and
`por_output_chain`'s deglitch dwell, realized far past its documented
ceiling because the near-boundary edge has not finished falling when
`POR_RAW` trips — see
[`sim/por-brownout-slew/records/20260802-134958-dd0cd60-transition-band.md`](../records/20260802-134958-dd0cd60-transition-band.md)
and `design/bias_core.md`'s "starved-loop window" section. The earliest
observed FAIL also moved down from 3.4795 to **3.46 mV/µs** (`ss`/−40 °C/
3.30 V); the ratified 3.40 mV/µs bound is unaffected (every PASS margin at or
below it is ≥108.7 µs, well clear of the band).

## The post-layout ladder (#188)

Since #86/#87 a rung can be run against the extracted netlist too, and the
two ladders are **different ladders on the same axis** — `_rung_record.py`
refuses to mix them, and `analyze_boundary.py --provenance extracted` reduces
the second one. The extracted ladder is short because it only had to answer
one question and then bracket the answer:

| Rung | schematic | extracted |
| ---: | ---: | ---: |
| 2.30 mV/µs | 81/81 | **81/81** |
| 2.40 mV/µs | — | **81/81** |
| 2.45 mV/µs | — | **81/81** |
| 2.50 mV/µs | — | 80/81 (`ss_-40c_2.97v`) |
| 3.40 mV/µs (the bound ratified from the schematic ladder) | 81/81 | **76/81** |
| 3.46 mV/µs | 80/81 | 75/81 |

The transition edge moves from 3.44/3.46 to **2.45/2.50 mV/µs**, and
`spec/target-spec.md#por-brownout` clause (c) is re-cost to **2.30 mV/µs** by
[DR-019](../../../spec/decision-records/DR-019-brownout-falling-slew-postlayout-recost.md).
Choosing 2.30 rather than the mechanical bracket 2.45 follows the same rule
the section above states for the schematic bound — the safe side of the whole
transition, not one bisection step below a FAIL — with the margin made
numeric by
[`control/postlayout_margin_results.md`](../control/postlayout_margin_results.md):
+209.8 µs of dip window at 2.30 mV/µs against +29.7 µs at 2.45 mV/µs, read
against the +108.8 µs the outgoing bound carried on the schematic netlist.

The binding corner also shifts inside the same family, from `ss_-40c_3.30v`
to `ss_-40c_2.97v`, so the extracted boundary record's own binding-corner
line is not a transcription of the schematic one.

**The ratified rung on the committed netlist (#766).** The ladder above was
taken on the August 2026 extraction. Record
[`20261205-124849-4f1c558`](../records/20261205-124849-4f1c558.md) re-runs
the 2.30 mV/µs rung on the netlist as committed (klt 0.8.0) and reads
**77/81**: `ss_-40c_2.97v` no longer brings `RESETn` to valid-low inside the
dip (`resetn_ratio_min_in_dip` = 0.9987 against ≤ 0.1), and the three
`ff_125c_*` points keep `BIAS_OK`/VDD at the rail through it (0.9989 against
≤ 0.5). It is the netlist that moved, not the deck or the engine: the
superseded record's deck, run today on that record's own netlist, passes at
all four corners. `dVDD/dt|fall,max = 2.30 mV/µs` remains the ratified
target for the restoration tracked in
[#777](https://github.com/2AMLogic/gf180-temp-por/issues/777). Five extracted
records now sit at 2.30 mV/µs. The `--use-record` flag selects a record
when deriving a boundary.

**The same rung on the post-#733 extraction (#791).** PR #764 tied
`bias_core`'s two Nwells and moved the extraction again. Record
[`20261207-231253-806dad2`](../records/20261207-231253-806dad2.md) re-runs
the 2.30 mV/µs rung on it and reads the same **77/81**: the same four
corners, `resetn_ratio_min_in_dip` = 0.9986 at `ss_-40c_2.97v` and
`bias_ok_ratio_min_in_dip` = 0.9989 at the three `ff_125c_*` points, against
0.9987 and 0.9989 before. Its
[`-postlayout-delta`](../records/20261207-231253-806dad2-postlayout-delta.md)
companion (the first this experiment has carried) names the same two
schematic-to-extracted regressions the #766 record carries against the same
schematic baseline.

**The same rung on the compacted extraction (#794).** PR #762 compacted
`temp_por_top`'s floorplan
([DR-033](../../../spec/decision-records/DR-033-compact-floorplan-and-lease-whitespace.md))
and moved the extraction again: the top cell's ΣC fell 7308.6 → 6795.5 fF and
the comparator's `POR_RAW` escape grew 38.6 → 159.1 µm. Record
[`20261214-183042-2fb9a79`](../records/20261214-183042-2fb9a79.md) re-runs
the 2.30 mV/µs rung on it and reads the same **77/81**: the same four
corners, `resetn_ratio_min_in_dip` = 0.9987 at `ss_-40c_2.97v` and
`bias_ok_ratio_min_in_dip` = 0.9989 at the three `ff_125c_*` points, against
0.9986 and 0.9989 before. Its
[`-postlayout-delta`](../records/20261214-183042-2fb9a79-postlayout-delta.md)
companion names the same two schematic-to-extracted regressions.

**The pre-restoration ladder (#777).** The operator's ruling on #777
was to fix the design before the spec, so the first question was which
change to the extracted netlist moved the ratified rung. The control
[`control/run_rung_shift_attribution.py`](../control/run_rung_shift_attribution.py)
answers it in
[`control/rung_shift_attribution_results.md`](../control/rung_shift_attribution_results.md):
the rung moves at `6573e07c` (#317), the **klt 0.2.0 → 0.6.0 re-extraction
of one and the same GDS**. Every earlier measured version passes the two binding
points and every subsequent version in that run fails them, so the MiM-cap routes, the
DRC fixes, the taps, the 0.8.0 re-extraction and the compaction are not the
cause. The older deck had put each net's interconnect on a dangling R-C leg
on the sub-cells' nets only — no series resistance between a net's
terminals, and nothing at all on `VDD`/`VSS`/`IBIAS`/`VREF`/`BIAS_OK`/
`POR_RAW`/`RESETn` or inside `temp_core`. The two failures ride on different
halves of what it missed: the `ss_-40c` miss on the **capacitance** of the
deglitch node `xpor__NDG` (53.2 fF, against 38.7 fF in the older extraction;
48 fF already passes), the `ff_125c` false-valid on the **series
resistance** of `bias_core`'s error-amplifier nets, `xbias__NBTOP` above all.

The four rungs below were measured before the layout restoration under #777.
A DR-019 re-cost decision was conditional on DRC-clean restoration proving infeasible.

| Rung | August extraction (#188) | Pre-restoration extraction (klt 0.8.0) |
| ---: | ---: | ---: |
| 2.30 mV/µs | 81/81 | 77/81 ([`20261214-183042-2fb9a79`](../records/20261214-183042-2fb9a79.md)) |
| 2.40 mV/µs | 81/81 | 77/81 ([`20261220-001748-3ab4cff`](../records/20261220-001748-3ab4cff.md)) |
| 2.45 mV/µs | 81/81 | 77/81 ([`20261220-002305-8a24156`](../records/20261220-002305-8a24156.md)) |
| 2.50 mV/µs | 80/81 | 77/81 ([`20261220-002606-69ac3e9`](../records/20261220-002606-69ac3e9.md)) |

It is the same four corners at every rung — `ss_-40c_2.97v` with
`resetn_ratio_min_in_dip` ≈ 0.9986 and the three `ff_125c_*` points with
`bias_ok_ratio_min_in_dip` ≈ 0.9989 — so on the pre-restoration netlist the
failure band reaches down to the slowest rung tested and the derived
boundary record
[`20261220-002606-69ac3e9-boundary.md`](../records/20261220-002606-69ac3e9-boundary.md)
reports that no tested rung passes 81/81 on this extraction. The August
3.40 and 3.46 mV/µs results remain in the August ladder.

**The ratified rung restored (#777).** The restoration that baseline was
measured for removed the two loads the attribution isolated:
`bias_core`'s tap `XRT` is drawn beside the gate that reads it and
`por_output_chain` draws `NDG` only between its own risers
([`design/temp_por_top.md`](../../../design/temp_por_top.md), "The ratified
rung restored on a DRC-clean layout"). Record
[`20261220-043415-d865fa6`](../records/20261220-043415-d865fa6.md) re-runs
the 2.30 mV/µs rung on the re-extracted netlist (DUT sha256 `28915254…`) and
reads **81/81**: `resetn_ratio_min_in_dip` = −1.9e-05 at `ss_-40c_2.97v` and
`bias_ok_ratio_min_in_dip` ≤ −1.6e-06 at the three `ff_125c_*` points. It is
the only rung measured on that extraction, so
`analyze_boundary.py --provenance extracted --use-record 20261220-043415-d865fa6`
derives
[`20261220-043415-d865fa6-boundary.md`](../records/20261220-043415-d865fa6-boundary.md)
with every corner passing the one rung and the ratified bound unchanged at
2.30 mV/µs. The table above stays the baseline it was taken on; no other
rung has been run on the restored extraction.

## The `por-brownout` row's `klt sim` envelope (#878)

`resetn_ratio_min_in_dip` is the one check here that substantiates a
ratified row. Its dip is 1.0 V (clause (a): below 2.22 V), it dwells 50 µs
(clause (b): at least 30 µs) and it falls at 2.30 mV/µs (clause (c)), and
the check asks `RESETn` to reach valid-low inside it. The check's
`description` therefore leads with `spec/target-spec.md#por-brownout clause
(c)`: a `klt sim` request is tagged with the rows its measurements evidence
by the **leading** reference of each check's description
(`klt_batch.spec_row_of`, `sim/harness/README.md`), so a row named only
later in the prose is not claimed. The other four checks keep their limits
and carry no tag. `gen_rung.py` writes the prefix only for a rung at or below
2.30 mV/µs: a faster one (the 3.40 mV/µs example above) keeps the same check
for characterization but cannot count toward the row. That prefix is the
whole change to the rung's committed manifests:
the stimulus, the limits and the spec are as they were, and
`sim/tests/test_gen_rung.py` still finds both committed manifests equal to
the generator's output. The envelope it makes possible is
[`records/20261226-202544-db74b2c-envelope/`](../records/20261226-202544-db74b2c-envelope/README.md).

**The rung-shift control's receipt, re-bound rather than re-run.**
`tb.json` is a recorded input of `control/run_rung_shift_attribution.py`
(#777): its receipt pins the manifest by SHA-256 and `--report-only` refuses
a changed input. The control reads two things from the manifest -- its
`options`, written into every deck as the `.options` lines, and the two
verdict bounds -- and neither moved, so the completed run was kept.
`run_rung_shift_attribution.py --rebind-manifest db74b2c` re-pinned the
receipt after checking that the manifest at that commit is the one the run
consumed (sha256 `8f676b22…`), that it equals the committed one once every
`description` and `claim` is removed, that each of the 146 saved decks
carries the manifest's four options, and that the report still renders from
the saved logs byte for byte. The receipt's `superseded_inputs` keeps the
consumed hash, so it still says which manifest the decks were run against.

## Where the result lands

- Per-corner bracket table + binding-corner identification:
  [`sim/por-brownout-slew/analyze_boundary.py`](../analyze_boundary.py)
  (a **derived** record per `sim/README.md` — no new simulation, just
  recombines each rung record's own `pass/fail` column) →
  `sim/por-brownout-slew/records/<latest-record-id>-boundary.md`, one per
  provenance (`--provenance schematic|extracted`, defaulting to the #60
  ladder the script was written for).
- Ratified bound: `spec/target-spec.md#por-brownout` clause (c),
  `dVDD/dt|fall,max = 2.30 mV/µs` (was 3.40 mV/µs from the schematic ladder;
  re-cost against the extracted netlist by DR-019, #188).
- Post-layout margin behind that bound, at the binding family:
  [`control/run_postlayout_margin.py`](../control/run_postlayout_margin.py)
  (a **control**, not a record) → `control/postlayout_margin_results.md`.
- DR-011 decision 2's gate: satisfied by this full-grid characterization;
  `por-brownout`'s `pending #1` status is unchanged pending #1's own overall
  ratification pass.
- Non-monotonic band shape + mechanism (#74):
  [`sim/por-brownout-slew/analyze_transition_band.py`](../analyze_transition_band.py)
  (also derived; reads the rung records above plus
  [`control/results.json`](../control/results.json)) →
  `sim/por-brownout-slew/records/<latest-record-id>-transition-band.md`.

**A rung and its re-run at one slew: `--use-record`.** `_rung_record.py`
refuses a ladder with two rungs at one slew (#217) rather than silently
choosing between a rung and its re-run. Each script takes a repeatable
`--use-record <record-id>` naming the record the ladder carries at a
contested slew, an operator's per-run choice (#723). For an extracted
boundary, the named record also selects the extraction. Only slews with
multiple records on that DUT require further choices. The derived record
cites the selections, which are independent of the records' `Supersedes`
fields:

```bash
python3 sim/por-brownout-slew/analyze_boundary.py \
    --use-record 20260811-211339-551a860
python3 sim/por-brownout-slew/analyze_boundary.py --provenance extracted \
    --use-record 20261214-183042-2fb9a79 \
    --use-record 20261220-001748-3ab4cff \
    --use-record 20261220-002305-8a24156 \
    --use-record 20261220-002606-69ac3e9
python3 sim/por-brownout-slew/analyze_boundary.py --provenance extracted \
    --use-record 20261220-043415-d865fa6
python3 sim/por-brownout-slew/analyze_transition_band.py \
    --use-record 20260811-211339-551a860
```

A record of the other provenance is ignored, so the same values can be
passed for both ladders. An unknown record ID or two IDs at one slew are
refused. For a schematic ladder, choosing a record at an uncontested slew
is also refused. For an extracted boundary, all named extracted records
must share a DUT hash. A single `--use-record 20261205-124849-4f1c558`, for
example, derives the boundary from the 2.30 mV/µs rung measured on that
extraction.
