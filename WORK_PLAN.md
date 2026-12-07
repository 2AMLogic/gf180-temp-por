# Work Plan

Current workflow state, maintained by Guide.

<!-- guide:plan-body:start -->
_Generated: 2026-12-07T04:48:10Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#762**: layout: compact temp_por_top to 0.575 mm2, lease the whitespace, and record the footprint by contributor *(held: champion ratification hold)*
- **#764**: fix(layout): tie bias_core's two Nwells within 20 um and drop the ceiling *(held: champion ratification hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#336**: Live batch-fleet verification of a control grid via klt_batch (blocked: fleet runner klt 0.5.0 vs client 0.6.0) *(held)*

## Important

`loom:important`; taken before unlabelled work.

- **#388**: T1 item 5 phase 2: klt sim envelope with per-row limits over the 81-point grid, piloted on por-vth *(held)*
- **#416**: POR threshold rows: N=500 cannot demonstrate the 99.73 % [3σ] yield; need a larger campaign
- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3) *(held)*
- **#453**: temp-accuracy-mc: re-run Monte Carlo and klt yield grade on revised temp_core (#415 step 3/3) *(held)*
- **#685**: Run the 15-sample POR threshold probe for PR #675 on a batch submit host *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

- **#416**: POR threshold rows: N=500 cannot demonstrate the 99.73 % [3σ] yield; need a larger campaign — open PR #675 (held)

## In Progress

Issues currently being built (`loom:building`).

- **#733**: bias_core: Nwell source/drain points exceed the 20 um tap distance (DF.13_LV, per-point form)
- **#755**: Compact the layout toward the 0.05 mm2 area budget (measured 1.06 mm2, 21x over)
- **#784**: ci.yml: drop stale self-check inventory header (duplicates per-step comments)
- **#786**: Drop hand-copied make-target and experiment counts from README.md and the Chipalooza proposal; cite the commands that print them

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#787**: ci: drop the stale self-check inventory header from ci.yml
- **#788**: docs: drop hand-copied make-target and experiment counts from README and proposal

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#762**: layout: compact temp_por_top to 0.575 mm2, lease the whitespace, and record the footprint by contributor — closes #755 *(held: champion ratification hold)*
- **#764**: fix(layout): tie bias_core's two Nwells within 20 um and drop the ceiling — closes #733 *(held: champion ratification hold)*

## Proposed

Issues carrying `loom:curated`.

- **#321**: run_net_attribution.py's 60-deck grid has no off-host execution path, so the post-#314 re-run cannot be taken from a dispatch worker *(curated)* *(held)*
- **#324**: Regenerate the deglitch dwell sweep against the star extraction: the post-layout slowest crossing moved from 20.77 to 22.34 µs *(curated)* *(held)*
- **#331**: sim/harness/runner.py: batch (klt sim) execution path so control grids can run off dispatch workers (mechanism question from #321) *(curated)* *(held)*
- **#336**: Live batch-fleet verification of a control grid via klt_batch (blocked: fleet runner klt 0.5.0 vs client 0.6.0) *(curated)* *(held)*
- **#386**: Track the gap to T1 sim-validated / bronze (klayout-tools design-evidence tiers), items 5–7 *(curated)*
- **#388**: T1 item 5 phase 2: klt sim envelope with per-row limits over the 81-point grid, piloted on por-vth *(curated)* *(held)*
- **#416**: POR threshold rows: N=500 cannot demonstrate the 99.73 % [3σ] yield; need a larger campaign *(curated)*
- **#417**: Item 6: sampled negative control for the Monte Carlo yield campaigns *(curated)* *(held)*
- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3) *(curated)* *(held)*
- **#508**: run_dwell_sweep.py's dwell_results.md carries no `- git:` provenance line (the fleet-scale fourth of the deglitch control set) *(curated)* *(held)*
- **#551**: Re-run temp_por_top PEX grid: pex.json still cites the pre-#518 GDS revision *(curated)* *(held)*
- **#673**: Cite the archived brownout interpretation instead of reprinting its measurements *(curated)* *(held)*
- **#733**: bias_core: Nwell source/drain points exceed the 20 um tap distance (DF.13_LV, per-point form) *(curated)*
- **#755**: Compact the layout toward the 0.05 mm2 area budget (measured 1.06 mm2, 21x over) *(curated)*

## Proposed (Architect / Hermit)

- **#633**: Drop the unused native yield dependency from headless CI *(hermit)* *(held)*
- **#785**: Remove the uncalled klt_batch.stage_deck_requests (deck-list dry-run staging nothing exposes) *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 2 |
| Very important | 1 |
| Important | 5 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 4 |
| Held, no other bucket | 8 |
| PRs awaiting review | 2 |
| Approved PRs awaiting merge | 2 |
| Curated | 14 |
| Architect / Hermit proposals | 2 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
