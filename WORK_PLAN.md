# Work Plan

Current workflow state, maintained by Guide.

<!-- guide:plan-body:start -->
_Generated: 2026-12-31T17:29:53Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#935**: Reset-only top cell and reset rows *(held: champion ratification hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3)
- **#453**: temp-accuracy-mc: re-run Monte Carlo and klt yield grade on revised temp_core (#415 step 3/3) *(held)*
- **#849**: Draw the high-sheet-rho poly resistors to the DRM's HRES geometry (bias_core, por_comparator)

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

- **#849**: HRES geometry, PR #927 under operator review.

## In Progress

Issues currently being built (`loom:building`).

- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3)
- **#835**: Reset-only top cell: schematic, and re-check the reset rows without temp_core
- **#850**: Space por_comparator's large RES_MK body 20 um from its neighbour (HRES.12b)
- **#852**: temp_core: give Metal1 line ends 0.06 um overlap of contact (CO.6a)
- **#853**: por_comparator_bias_okb_inv: keep diffusion contacts 0.15 um from Poly2 (CO.7)
- **#854**: Remove the Via3 landing on the MiM bottom plate under FuseTop (MIMTM.10)
- **#855**: Widen the Metal5 necks to 0.44 um (MT.1)
- **#938**: Area: bring the macro inside the 0.05 mm2 budget (11.5x over after the PNP redraw)

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#939**: Measure full-macro area limits for ratification

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

- **#935**: Reset-only top cell and reset rows *(held: champion ratification hold)*

## Proposed

- **#386**: Track the gap to T1 sim-validated / bronze (klayout-tools design-evidence tiers), items 5–7
- **#452**: temp_core: implement amplifier chop/auto-zero, gain mirror fix and trim re-balance (#415 step 2/3)
- **#835**: Reset-only top cell: schematic, and re-check the reset rows without temp_core
- **#849**: Draw the high-sheet-rho poly resistors to the DRM's HRES geometry (bias_core, por_comparator)
- **#850**: Space por_comparator's large RES_MK body 20 um from its neighbour (HRES.12b)
- **#852**: temp_core: give Metal1 line ends 0.06 um overlap of contact (CO.6a)
- **#853**: por_comparator_bias_okb_inv: keep diffusion contacts 0.15 um from Poly2 (CO.7)
- **#854**: Remove the Via3 landing on the MiM bottom plate under FuseTop (MIMTM.10)
- **#855**: Widen the Metal5 necks to 0.44 um (MT.1)
- **#873**: Run the four-bench PEX grid for PR #867's MiM routing revision *(held)*
- **#881**: Measure the four-bench PEX grid for PR #865’s CO.6a layout *(held)*
- **#913**: Re-run the net-attribution control: its evidence predates the CO.6a extraction (#865) *(held)*
- **#936**: Verify por_top thresholds and hysteresis under mismatch at the five binding points *(held)*
- **#938**: Area: bring the macro inside the 0.05 mm2 budget (11.5x over after the PNP redraw)

## Proposed (Architect / Hermit)

- **#928**: Share DUT cell lists between schematic and post-layout testbenches
- **#933**: Read the PEX extractor default from layout/toolchain.json
- **#934**: Return GDS grid pitch directly from sweep_file and remove grid_out

## Epics

No labelled epics. Two parent issues still have open dependencies.

- **#415** — #451 closed. #452 is in progress with #804 under operator review. #453 needs the revised netlist.
- **#834** — #837 closed with the supply-monitor refusal. #835 awaits ratification on #935. Layout #836 depends on #835.

## Layout and area

PRs #862 and #912 merged. #938 tracks the full-macro area budget. #913 waits for #865 to resolve before the integrated extraction is tested.

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 1 |
| Very important | 0 |
| Important | 3 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 8 |
| Held, no other bucket | 7 |
| PRs awaiting review | 1 |
| Approved PRs awaiting merge | 1 |
| Curated | 13 |
| Architect / Hermit proposals | 3 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
