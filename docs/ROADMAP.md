# Roadmap

`gf180-temp-por` is a temperature sensor plus power-on-reset pair on the open
gf180mcu PDK, designed, simulated and laid out by AI agents with an
open-source flow (xschem, ngspice, [klayout-tools](https://github.com/2AMLogic/klayout-tools)).
It is a canary block: a real design deliverable, and a forcing function that
finds and reports gaps in klayout-tools ([`README.md`](../README.md),
[`CLAUDE.md`](../CLAUDE.md)). The deliverable it is driving toward is a
machine-graded T1 ("sim-validated") verdict on the klayout-tools evidence
ladder, eleven of eleven checklist items `met` in
[`signoff/tier-report.json`](../signoff/tier-report.json) against the ratified
[`spec/target-spec.md`](../spec/target-spec.md), with no ratified row relaxed
to get there (#386).

Status as of 2026-12-21, `main` @ `fdd696d0`. This file orders the work. It is
not the evidence: the verdict of record is
[`signoff/tier-report.json`](../signoff/tier-report.json), the claim is
[`signoff/block-manifest.json`](../signoff/block-manifest.json), and the
generated queue snapshot is [`WORK_PLAN.md`](../WORK_PLAN.md).

## Where it stands

Read from `signoff/tier-report.json` (grader `klt 0.9.1`, pinned in
[`signoff/toolchain.json`](../signoff/toolchain.json)): **`tier: null`,
`t1_met_count: 8` of 11.** The count has not moved since the previous anchor
of this file (2026-11-16).

| # | Item | Verdict | Evidence or gap |
|---|---|---|---|
| 1 | Design sources | met | 5 schematics + 5 netlists under `design/`, hash-bound (`signoff/evidence/`) |
| 2 | Layout | met | `layout/cells/temp_por_top.gds`, 5 sub-cells + top |
| 3 | DRC clean | met | `layout/reports/temp_por_top/drc.json`; coverage gaps disclosed in [`signoff/README.md`](../signoff/README.md) |
| 4 | LVS clean | met | `layout/reports/temp_por_top/lvs.json`, `status: match`; three `device.geometry_not_compared` warnings disclosed in `signoff/README.md` |
| 5 | Corner verification | unmet, `partial_coverage` | 81-point records exist as Markdown only; 15 rows are declared gaps with no `klt sim` envelope (#383, #388, #389) |
| 6 | Monte Carlo | unmet, `check_failed` | both `klt yield` reports fail: temperature rows miss yield (#415), POR rows under-sampled at N=500 (#416); no negative control (#417) |
| 7 | Post-layout | unmet, `check_failed` | `klt pex` report has 72 errored `por-brownout` rows at 8 corners; cause measured in `sim/por-brownout/control/schematic-nonreassert.md` (#405, closed) |
| 8 | Characterization report | met | `spec/target-spec.md`, 29 rows; two temperature rows recorded not met (DR-029) |
| 9 | Testbenches shipped | met | 24 `sim/` experiments inventoried (`signoff/evidence/inventory-testbenches.json`) |
| 10 | Repo hygiene | met | hash-bound inventory |
| 11 | Power delivery | met | `erc_supply.json`, zero findings |

- The target spec is ratified (DR-008); decisions are in `spec/decision-records/`,
  through DR-033.
- The layout evidence is produced with `klt 0.8.0`
  ([`layout/toolchain.json`](../layout/toolchain.json); pin moved by #400).
- The assembled footprint is 0.575086 mm² (954.5 × 602.5 µm), down from
  1.060 mm² after #755's floorplan compaction (DR-033), against a 0.05 mm²
  planning bound, recorded as not met and not relaxed (DR-022).
- The temperature-accuracy rows miss their `[3σ]` targets (DR-029). DR-031
  chooses the fix: chop the `temp_core` amplifier, widen the gain mirror,
  halve the trim ladder. The first schematic PR (#457) closed unmerged; the
  work is now PR #804, so `main` still carries the pre-DR-031 schematic.
- The sim harness now runs on the batch backend. Since the last anchor it
  learned Monte Carlo campaigns as one request per binding point (#767),
  `.meas`-derived and two-solve decks (#768), conditional control blocks
  (#766) and packed control decks (#810), and the post-layout records were
  re-run on the compacted extraction (#761, #791, #794, #777).
- PR #826 closed #336. The shipped 372-deck batch sweep reproduced the
  input-identical local schematic baseline on both bias arms across all 81
  PVT points, including the ladder classifications and the 30 µs bound.
  [Run and comparison](../sim/por-output-chain-deglitch/control/batch-20261221-214121-fa5f1455/README.md)
- `README.md` §Status still calls the project "early-stage"; it is accurate
  that there is no silicon and no tapeout-ready sign-off.

## Now

In progress today. Each is held on a named run or receipt, not on design work.

1. **#336, batch verification of the dwell control (`loom:very-important`).**
   The shipped smoke passed all 20 decks with the client/runner version
   check enforced. The full run hit the fleet capacity limit after 131 of
   372 decks. Both schematic bias arms agreed with the local record at the
   points reached (81/81 stress, 50/81 nominal). The full run reached no
   ladder decks.
   [PR #813 run verdict](../sim/por-output-chain-deglitch/control/batch-20261221-113654-0b127766/README.md#verdict)

   To close #336, finish the shipped 372-deck command after a successful
   smoke and verify its artifacts against the broker. Across the full PVT
   grid, both schematic bias arms must reproduce the input-identical local
   baseline within the predeclared tolerances. Check crossings, absent
   measurements, ladder classifications and derived bounds. Post-layout
   equivalence remains open until #324 supplies a matching baseline.
   Completing #336 gates #331, #388, #389 and #417.
2. **Re-run the `temp_por_top` PEX grid after the layout redraws.** PR #807
   added the item 7 freshness check and the report for `fec5706f…`, whose
   [batch receipts](../layout/reports/temp_por_top/pex-receipts.md) cover
   that GDS. The high-sheet resistor redraw in #849 moves the top cell to
   `32ff1afa…` and needs a fresh PEX grid on it before merge; the grid was
   started through the batch fleet and did not get enough capacity to
   finish. #850 and #851 move the same GDS, so whichever lands last must
   measure the combined layout.
3. **#452, the DR-031 `temp_core` schematic.** PR #804 is blocked on four
   full-grid PVT records for the revised (two-pole filter) schematic:
   designer check, startup, loop stability and top-level reset release.

## Next

- **Item 5 chain: #388 pilot on `por-vth`, then #389, then #383.** Done when
  every expressible row has a committed, passing `klt sim` envelope cited in
  `signoff/block-manifest.json`.
- **Temperature accuracy: #453 after #452.** Done when `klt yield` regrades
  `temp-accuracy-mc` on the revised schematic; if a row still fails it goes
  to the operator on #415, not to a relaxed row.
- **POR yield at N ≥ 1365 (#416).** Done: the 15-sample fleet probe
  ([#685](https://github.com/2AMLogic/gf180-temp-por/issues/685)) returned rise,
  fall and hysteresis at every binding point, and the N=1400 schematic
  campaign is recorded as `por-threshold-mc` `20261228-190838-71e6e28`
  (7000/7000 draws usable, no sample outside a ratified window). The cited
  `klt yield` report grades every POR measurement's sample size `sufficient`.
  Item 6 stays open on the temperature rows (#415); the post-layout POR
  campaign still runs N=500 and belongs to item 7.
- **Negative control (#417).** Done when sampled known-bad variants make
  `klt yield` report `detected`.
- **Net attribution (#321).** Done: the 60-deck control ran on the batch
  fleet from a dispatch worker through #331's path, and
  `net_attribution_results.md` carries the star-model rows, a generated
  comparison with the dangling-leg rows they replace, and the execution
  record. The per-net ranking did not move (`all` still gives back 1/3 at
  3.4 mV/µs); the 2.5 mV/µs rung is no longer a failure point of the
  extraction at `ss`/−40 °C. #324 no longer waits on this. Still stale:
  `run_por_edge_check.py` (#232) carries 2026-08-11 rows and baselines from
  the dangling-leg rows and has no batch path.
  [Decision on #321](https://github.com/2AMLogic/gf180-temp-por/issues/321#issuecomment-6054107056)
- **Dwell sweep (#324).** Done: the shipped 372-deck sweep ran on the batch
  fleet against the current extraction and `dwell_results.md` is regenerated
  with its `- git:` line (post-layout stress crossing 19.90 µs slowest at
  `ss`/−40 °C/2.97 V, 5.67 µs fastest; the schematic's 23.110 µs still pins
  30 µs and no point fails to trip). The post-layout deglitch record is
  re-minted from the corrected manifest and agrees with the control at the
  binding point. Both benches ran on the batch fleet. Local-versus-batch
  post-layout equivalence still needs a local ngspice run with the same
  extraction and deck inputs. The provenance work in #508 can proceed.
  The new record passes 79/81 points. The 1 µs chatter check
  `pgdg_min_during_chatter` fails at `ff`/125 °C on the 2.97 V and 3.30 V
  rails (#904). The post-layout `por-output-chain-pulse` and `-floor` grids
  still have no record on this extraction.

## Later

Direction, each with the question to answer first.

- **`temp_core` layout for DR-031 (#458).** Follows only if #453 passes;
  DR-031 defers layout, DRC, LVS and PEX for the cell until then.
- **Loop stability after DR-031 (#459).** PR #804's initial single-filter
  schematic lost 11.69–15.30° of phase-1 margin relative to the pre-DR-031
  schematic across 81 matched PVT corners. The corrected two-pole schematic
  still needs a full-grid stability record. The bench's phase check cannot
  flag this drop. #459 needs a ratified requirement to set phase- and
  gain-margin limits.
  [Matched comparison and two-pole status](https://github.com/2AMLogic/gf180-temp-por/blob/ea35dddc79bae2675f7d0337a3254ba8f5d840c2/design/temp_core.md#L725-L758)
- **Area.** DR-033 took floorplan whitespace from 64.3 % to 35.8 % of the
  footprint; the four sub-cells are 59.9 % of it and sum to 0.344 mm², 6.9×
  the budget on their own
  ([`layout/reports/area-breakdown.md`](../layout/reports/area-breakdown.md),
  `spec/target-spec.md#area`). What remains is cell-level density and device
  sizing. No issue is open for it.
- **Cross-domain IR drop and crosstalk.** Unanswered by any record in `sim/`
  (`README.md`). The extraction lacks distributed route resistance and
  lateral coupling; which of these must klayout-tools provide before the
  question can be put?
- **DRC coverage.** The curated deck skips 32 rules and does not model 97
  upstream rule ids (`signoff/README.md`, item 3). The PDK's own deck was run
  for #845 and **does not pass the block**: 10 rules show real defects
  (13 did until #849 cleared the three `HRES` rules on the high-sheet
  resistors; #850-#856 cover the rest), 8 are die-level density and 2 are
  deck artifacts. Of the 97 and 32, only `MSLOT.6` is checked by neither
  deck ([triage](../layout/native-drc-triage.md)). Open: should item 3 cite
  the native report once those are fixed?
- **5.0 V rail.** `docs/chipalooza/challenge-3-proposal.md` marks its rows
  not yet characterized at 5.0 V; DR-001 fixes the 3.3 V flavor.
- **Beyond T1.** The grader reports later tiers as `tier_not_supported`, and
  `measurements/` is empty until there is silicon.

## Blocked and waiting

- **PR #807** (#551): awaiting review with the recovered batch receipts
  (#808).
- **PR #675** (#416): needs the probe in #685 run on a host that can submit
  to the batch backend, or a ruling that it may proceed without; it also
  conflicts with `main`.
- **PR #804** (#452): the four PVT records above.
- **PR #805** (Repo Skills bump): approved, under a merge-risk hold (#295).
- **#338:** audit-host Python/klt capability; blocked until its runtime owner
  is identified.

`WORK_PLAN.md` lists no Ready issue at this anchor. The #685 probe can
proceed on its host; the #321 refresh ran on the fleet.

## Not planned

- Relaxing or re-quoting a ratified spec row to make a result pass
  (`CLAUDE.md`).
- Growing the amplifier input pair and load mirror about 45× to meet
  temperature accuracy (DR-031: not chosen).
- Running the 3.3 V-core devices directly on a 5 V rail (DR-001).

## Open direction questions

1. Item 7's errored rows have no open issue: the `por-brownout` schematic leg never re-asserts at eight corners, and PR #807 reproduces it on the committed GDS. Should those measurements stay in the cited `klt pex` report (item 7 then stays unmet), or does a decision record remove or re-scope them?
2. What phase and gain margin must `temp_core` hold? #459 cannot set a failing limit until a decision record states one.
3. After DR-033, is the 0.05 mm² planning bound still a target to work toward (cell-level density, device sizing), or is "recorded not met" the wave-1 disposition and area work stops here?
4. Is 5.0 V operation required of this block, given DR-001 fixes the 3.3 V flavor and the Chipalooza proposal leaves its 5.0 V column uncharacterized?
5. Once T1 is reached, what is next: is a tapeout (and so `measurements/`) a goal of this repository, and what would T2 require here?
