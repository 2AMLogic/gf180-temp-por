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
| 7 | Post-layout | unmet, `check_failed` | `klt pex` report has 48 errored `por-brownout` rows of 9153, and still describes a GDS revision no longer in the tree (#551) |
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
- `README.md` §Status still calls the project "early-stage"; it is accurate
  that there is no silicon and no tapeout-ready sign-off.

## Now

In progress today. Each is held on a named run or receipt, not on design work.

1. **#336, batch verification of the dwell control (`loom:very-important`).**
   The shipped smoke ran on the batch backend under an enforced client/runner
   match and reproduced the local record; the full 372-deck command was
   refused on capacity after 131 decks (PR #813). Done when the full command
   completes and its artifacts re-hash. It gates #331, #388, #389 and #417.
2. **#551, re-run the `temp_por_top` PEX grid on the committed GDS.** PR #807
   carries the regenerated report and an input-freshness guard for item 7;
   item 7 stays unmet under it, with the same eight `por-brownout` corners
   errored. Held for the original batch receipts (#808).
3. **#452, the DR-031 `temp_core` schematic.** PR #804 is blocked on four
   full-grid PVT records for the revised (two-pole filter) schematic:
   designer check, startup, loop stability and top-level reset release.

## Next

Each waits on a named item above.

- **Item 5 chain: #388 pilot on `por-vth`, then #389, then #383.** Done when
  every expressible row has a committed, passing `klt sim` envelope cited in
  `signoff/block-manifest.json`. Needs #336.
- **Temperature accuracy: #453 after #452.** Done when `klt yield` regrades
  `temp-accuracy-mc` on the revised schematic; if a row still fails it goes
  to the operator on #415, not to a relaxed row.
- **POR yield at N ≥ 1365 (#416).** PR #675 changes the bench to take both
  thresholds from one transient; the operator asked for a 15-sample probe
  first (#685). Done when a new `por-threshold-mc` record and regenerated
  yield report exist.
- **Negative control (#417).** Done when sampled known-bad variants make
  `klt yield` report `detected`. Needs #336.
- **Post-layout control refresh (#321, #324, #508).** Done when the
  net-attribution and dwell-sweep results are regenerated on the current
  extraction with a `- git:` provenance line. Needs #331 and #336.

## Later

Direction, each with the question to answer first.

- **`temp_core` layout for DR-031 (#458).** Follows only if #453 passes;
  DR-031 defers layout, DRC, LVS and PEX for the cell until then.
- **Loop stability after DR-031 (#459).** A single-point probe measured a
  lower phase margin on the revised schematic, and the bench's phase check
  cannot fail. No ratified margin exists, so the limit needs a decision
  record first.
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
- **DRC coverage.** The deck skips 32 rules for lack of applicable geometry
  and does not model 97 upstream rule ids (`signoff/README.md`, item 3).
  Which matter for this block, and which need a second engine?
- **5.0 V rail.** `docs/chipalooza/challenge-3-proposal.md` marks its rows
  not yet characterized at 5.0 V; DR-001 fixes the 3.3 V flavor.
- **Beyond T1.** The grader reports later tiers as `tier_not_supported`, and
  `measurements/` is empty until there is silicon.

## Blocked and waiting

- **Batch backend capacity** (#336): the full dwell command was refused with
  131 of 372 decks run. Everything under item 5 and #417 waits behind it.
- **PR #807** (#551): held for an operator decision and the batch receipts
  tracked in #808.
- **PR #675** (#416): needs the probe in #685 run on a host that can submit
  to the batch backend, or a ruling that it may proceed without; it also
  conflicts with `main`.
- **PR #804** (#452): the four PVT records above.
- **PR #805** (Repo Skills bump): approved, under a merge-risk hold (#295).
- **#338:** audit-host Python/klt capability; blocked until its runtime owner
  is identified.

Nothing is filed as startable at this anchor: `WORK_PLAN.md` lists no Ready
issue, and every open issue is in progress, parked, or waiting on a run.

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
