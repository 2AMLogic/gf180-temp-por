# Work Plan

Current workflow state, maintained by Guide.

<!-- guide:plan-body:start -->
_Generated: 2026-12-30T11:27:34Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#912**: layout: draw every vertical PNP as one PDK cell, its mark over its own collector ring *(held: champion ratification hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3)
- **#453**: temp-accuracy-mc: re-run Monte Carlo and klt yield grade on revised temp_core (#415 step 3/3) *(held)*
- **#861**: Re-run temp_por_top PEX grid: pex.json cites the pre-#856 GDS revision

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

- **#861**: Re-run temp_por_top PEX grid: pex.json cites the pre-#856 GDS revision — open PR #912 (held)

## In Progress

Issues currently being built (`loom:building`).

- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3)
- **#849**: Draw the high-sheet-rho poly resistors to the DRM's HRES geometry (bias_core, por_comparator)
- **#850**: Space por_comparator's large RES_MK body 20 um from its neighbour (HRES.12b)
- **#852**: temp_core: give Metal1 line ends 0.06 um overlap of contact (CO.6a)
- **#853**: por_comparator_bias_okb_inv: keep diffusion contacts 0.15 um from Poly2 (CO.7)
- **#854**: Remove the Via3 landing on the MiM bottom plate under FuseTop (MIMTM.10)
- **#855**: Widen the Metal5 necks to 0.44 um (MT.1)
- **#856**: Draw the vertical PNPs like the PDK device: DRC_BJT over a p+ collector ring (BJT.2)

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#862**: layout: use PDK well and ring geometry for each active PNP (BJT.2) *(held)*

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

- **#912**: layout: draw every vertical PNP as one PDK cell, its mark over its own collector ring *(held: champion ratification hold)*

## Proposed

Issues carrying `loom:curated`.

- **#386**: Track the gap to T1 sim-validated / bronze (klayout-tools design-evidence tiers), items 5–7 *(curated)*
- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3) *(curated)*
- **#835**: Reset-only top cell: schematic, and re-check the reset rows without temp_core *(curated)* *(held)*
- **#849**: Draw the high-sheet-rho poly resistors to the DRM's HRES geometry (bias_core, por_comparator) *(curated)*
- **#850**: Space por_comparator's large RES_MK body 20 um from its neighbour (HRES.12b) *(curated)*
- **#852**: temp_core: give Metal1 line ends 0.06 um overlap of contact (CO.6a) *(curated)*
- **#853**: por_comparator_bias_okb_inv: keep diffusion contacts 0.15 um from Poly2 (CO.7) *(curated)*
- **#854**: Remove the Via3 landing on the MiM bottom plate under FuseTop (MIMTM.10) *(curated)*
- **#855**: Widen the Metal5 necks to 0.44 um (MT.1) *(curated)*
- **#856**: Draw the vertical PNPs like the PDK device: DRC_BJT over a p+ collector ring (BJT.2) *(curated)*
- **#861**: Re-run temp_por_top PEX grid: pex.json cites the pre-#856 GDS revision *(curated)*
- **#873**: Run the four-bench PEX grid for PR #867's MiM routing revision *(curated)* *(held)*
- **#881**: Measure the four-bench PEX grid for PR #865’s CO.6a layout *(curated)* *(held)*
- **#913**: Re-run the net-attribution control: its evidence predates the CO.6a extraction (#865) *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#884**: Render Monte Carlo deck paths once for local and fleet runs *(hermit)* *(held)*
- **#892**: Remove the sim/devchar/run_devchar.sh wrapper and read NGSPICE in run_devchar.py *(hermit)* *(held)*
- **#900**: Reuse the harness launcher for signoff's pinned klt *(hermit)* *(held)*
- **#906**: Run layout test discovery once per CI matrix entry *(hermit)* *(held)*
- **#914**: Remove the retired worktree:return npm script *(hermit)*
- **#915**: Write each PEX request and deck once after validation *(hermit)*
- **#916**: Use one spec-row anchor parser for signoff and simulation requests *(hermit)*
- **#917**: Share the offline verifier for committed yield sample sets *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 1 |
| Very important | 0 |
| Important | 3 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 8 |
| Held, no other bucket | 8 |
| PRs awaiting review | 1 |
| Approved PRs awaiting merge | 1 |
| Curated | 14 |
| Architect / Hermit proposals | 8 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
