# Work Plan

Current workflow state, maintained by Guide.

<!-- guide:plan-body:start -->
_Generated: 2026-12-25T15:31:39Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#388**: T1 item 5 phase 2: klt sim envelope with per-row limits over the 81-point grid, piloted on por-vth

## Important

`loom:important`; taken before unlabelled work.

- **#416**: POR threshold rows: N=500 cannot demonstrate the 99.73 % [3σ] yield; need a larger campaign
- **#417**: Item 6: sampled negative control for the Monte Carlo yield campaigns
- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3)
- **#453**: temp-accuracy-mc: re-run Monte Carlo and klt yield grade on revised temp_core (#415 step 3/3) *(held)*
- **#551**: Re-run temp_por_top PEX grid: pex.json still cites the pre-#518 GDS revision
- **#685**: Run the 15-sample POR threshold probe for PR #675 on a batch submit host *(held)*
- **#808**: Recover the original temp_por_top PEX batch receipts for PR #807 *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#831**: Remove the off-pin write path from signoff/check.py --regen: all four off-pin tier reports it wrote were re-rendered
- **#835**: Reset-only top cell: schematic, and re-check the reset rows without temp_core
- **#839**: Remove the untied-cell fallback from layout/lvs_reference.py: every cell has been on its exception list since #532

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

- **#416**: POR threshold rows: N=500 cannot demonstrate the 99.73 % [3σ] yield; need a larger campaign — open PR #675 (held)

## In Progress

Issues currently being built (`loom:building`).

- **#388**: T1 item 5 phase 2: klt sim envelope with per-row limits over the 81-point grid, piloted on por-vth
- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3)
- **#551**: Re-run temp_por_top PEX grid: pex.json still cites the pre-#518 GDS revision
- **#818**: Remove the whole-file README and ci.yml digests from the T1 item 9 and 10 inventories: 39 of 62 inventory commits only re-hash prose
- **#842**: Remove batch-set mode for corner requests from klt_batch.run_units: only run_mc.py uses batch sets, and it submits decks
- **#845**: Run the PDK's native DRC deck on temp_por_top and account for the 97 unmodeled rules

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#832**: fix(signoff): list four doc members by path, not digest

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#847**: refactor(sim): remove unused corner batch-set mode and run_single — closes #842
- **#857**: T1 item 5 phase 2: limit-graded klt sim envelope over the 81-point grid, piloted on por-vth — closes #388
- **#858**: layout: run the PDK's native DRC deck on temp_por_top and account for the unmodeled rules — closes #845

## Proposed

Issues carrying `loom:curated`.

- **#321**: run_net_attribution.py's 60-deck grid has no off-host execution path, so the post-#314 re-run cannot be taken from a dispatch worker *(curated)* *(held)*
- **#324**: Regenerate the deglitch dwell sweep against the star extraction: the post-layout slowest crossing moved from 20.77 to 22.34 µs *(curated)* *(held)*
- **#386**: Track the gap to T1 sim-validated / bronze (klayout-tools design-evidence tiers), items 5–7 *(curated)*
- **#388**: T1 item 5 phase 2: klt sim envelope with per-row limits over the 81-point grid, piloted on por-vth *(curated)*
- **#416**: POR threshold rows: N=500 cannot demonstrate the 99.73 % [3σ] yield; need a larger campaign *(curated)*
- **#417**: Item 6: sampled negative control for the Monte Carlo yield campaigns *(curated)*
- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3) *(curated)*
- **#551**: Re-run temp_por_top PEX grid: pex.json still cites the pre-#518 GDS revision *(curated)*
- **#835**: Reset-only top cell: schematic, and re-check the reset rows without temp_core *(curated)*
- **#845**: Run the PDK's native DRC deck on temp_por_top and account for the 97 unmodeled rules *(curated)*
- **#849**: Draw the high-sheet-rho poly resistors to the DRM's HRES geometry (bias_core, por_comparator) *(curated)* *(held)*
- **#850**: Space por_comparator's large RES_MK body 20 um from its neighbour (HRES.12b) *(curated)* *(held)*
- **#852**: temp_core: give Metal1 line ends 0.06 um overlap of contact (CO.6a) *(curated)* *(held)*
- **#856**: Draw the vertical PNPs like the PDK device: DRC_BJT over a p+ collector ring (BJT.2) *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#848**: Remove the superseded grid_driver.py and resume_driver.py dwell drivers and their tests *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 1 |
| Important | 7 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 3 |
| In Progress (`loom:building`) | 6 |
| Held, no other bucket | 9 |
| PRs awaiting review | 1 |
| Approved PRs awaiting merge | 3 |
| Curated | 14 |
| Architect / Hermit proposals | 1 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
