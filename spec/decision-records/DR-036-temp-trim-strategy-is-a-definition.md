# DR-036: `temp-trim-strategy` is a design definition, not a graded measurement

- **Status**: proposed (needs EE review on the PR that files it)
- **Date**: 2026-12-29
- **Decided by**: Loom Builder agent, issue #879. The direction was
  auto-selected in an attended session (75 % confidence) and recorded on the
  issue; it is **not** an operator ruling.

## Context

The [`temp-trim-strategy`](../target-spec.md#temp-trim-strategy) row states a
choice (1-point trim, at +25 °C, on the PTAT gain,
[DR-005](DR-005-temp-por-architecture-survey.md)) and records the measured
ladder LSB and range, but no tolerance on either. T1 bookkeeping classified it
`measured`, so item 5 required a `klt sim` envelope for a row that has no
pass/fail limit to grade. The `rtrim_lsb_pct` / `rtrim_range_pct` windows in
`sim/temp-core-designer-check/testbench/tb.json` are design intent, not a
ratified target (#879).

## Decision

The row is a **design definition**: `kind: decision`, basis DR-005. No LSB or
range tolerance is ratified. The measured values stay in the row as recorded
characterization of the chosen mechanism. No target or limit of any row
changes, and the design-intent windows in `tb.json` are unchanged.

## Alternatives considered

- **Allocate a trim range and quantisation budget.** The wave-1 mask fixes
  code 32 for every die. A bound on all 63 selectable steps would matter for
  a per-die code selection scheme. For this strap, the performance criterion
  is the temperature error computed from the PTAT pin at the shipped setting,
  with a ±1.5 °C [3σ] stretch. Range and step size alone cannot establish that error.
  The proposed GF180 redesign already sizes the ladder against its error
  budget. It trades range for a finer step (about ±3.9 % range and 0.12 % of
  `R2` per LSB) and calls for checking the revised trim-code distribution.
  Those values apply to the revised ladder. [DR-031 §4](DR-031-temp-core-chopped-amplifier-and-gain-fix.md#4-trim-ladder-re-balance)
- **Leave the row `measured` with a declared gap** — keeps a gap that no
  simulation can close.

## Consequences

- The row leaves `spec_rows."5"`; the trim LSB and range are no longer
  expected to get T1 item 5 grading. A change to the ladder that moved them
  would not fail item 5.
- `temp-core-designer-check` still measures both and still backs
  `temp-vt-transfer`.
- The `temp-accuracy-trimmed` target is unchanged, but its item 5 coverage is
  withdrawn and declared as a gap. Review found that its corner model assumes a
  per-group trim gain and a half-step bound that the ladder sweep does not
  establish for the shipped code-32 strap
  ([#910](https://github.com/2AMLogic/gf180-temp-por/issues/910)). Item 5
  therefore stays `unmet`.
- Item 6 uses the recorded code-32 PTAT error with the published transfer
  for both temperature windows. At the ±1.5 °C stretch, 81–94 of 500 draws
  pass per binding point. The historical per-die calibration result remains
  a model of a different trim operation. [Yield report](../../signoff/evidence/yield/temp-accuracy-mc.yield.json)
- The cell-level post-layout bench drives separate schematic ladder replicas
  in both legs. The extracted ladder's step and span remain unmeasured.
- A later wave that wants the trim step or range guaranteed must ratify a
  limit in a new record.
