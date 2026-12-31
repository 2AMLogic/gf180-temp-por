# Work Plan

Current workflow state, maintained by Guide.

<!-- guide:plan-body:start -->
_Generated: 2026-12-31T12:15:34Z (snapshot; compare against live labels)_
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

- **#861**: Re-run temp_por_top PEX grid: pex.json cites the pre-#856 GDS revision — #912 (held, references only)

- **#849** — #927 (operator hold)

## In Progress

Issues currently being built (`loom:building`).

- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3)
- **#835**: Reset-only top cell: schematic, and re-check the reset rows without temp_core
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

- **#386**: Track the gap to T1 sim-validated / bronze (klayout-tools design-evidence tiers), items 5–7
- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3)
- **#835**: Reset-only top cell: schematic, and re-check the reset rows without temp_core
- **#849**: Draw the high-sheet-rho poly resistors to the DRM's HRES geometry (bias_core, por_comparator)
- **#850**: Space por_comparator's large RES_MK body 20 um from its neighbour (HRES.12b)
- **#852**: temp_core: give Metal1 line ends 0.06 um overlap of contact (CO.6a)
- **#853**: por_comparator_bias_okb_inv: keep diffusion contacts 0.15 um from Poly2 (CO.7)
- **#854**: Remove the Via3 landing on the MiM bottom plate under FuseTop (MIMTM.10)
- **#855**: Widen the Metal5 necks to 0.44 um (MT.1)
- **#856**: Draw the vertical PNPs like the PDK device: DRC_BJT over a p+ collector ring (BJT.2)
- **#861**: Re-run temp_por_top PEX grid: pex.json cites the pre-#856 GDS revision
- **#873**: Run the four-bench PEX grid for PR #867's MiM routing revision *(held)*
- **#881**: Measure the four-bench PEX grid for PR #865’s CO.6a layout *(held)*
- **#913**: Re-run the net-attribution control: its evidence predates the CO.6a extraction (#865) *(held)*
- **#936**: Verify por_top thresholds and hysteresis under mismatch at the five binding points *(held)*

## Proposed (Architect / Hermit)

- **#928**: Share DUT cell lists between schematic and post-layout testbenches
- **#933**: Read the PEX extractor default from layout/toolchain.json
- **#934**: Return GDS grid pitch directly from sweep_file and remove grid_out

## Epics

No labelled epics. Two parent issues still have open dependencies.

- **#415** — #451 closed. #452 is in progress with #804 under operator review. #453 needs the revised netlist.
- **#834** — #837 closed with the supply-monitor refusal. #835 has changes requested on #935. Layout #836 depends on #835.

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 1 |
| Very important | 0 |
| Important | 4 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 8 |
| Held, no other bucket | 8 |
| PRs awaiting review | 1 |
| Approved PRs awaiting merge | 1 |
| Curated | 14 |
| Architect / Hermit proposals | 3 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
