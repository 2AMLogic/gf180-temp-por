# DR-037: Grade `temp-accuracy-trimmed` on the shipped code-32 strap

- **Status**: proposed
- **Date**: 2026-12-29
- **Decided by**: Loom Builder agent, issue #910

## Context

The corner evidence for
[`temp-accuracy-trimmed`](../target-spec.md#temp-accuracy-trimmed) divided
each process/supply group's PTAT readings by that group's own 25 °C gain and
added half a step of 0.2423 %. Wave 1 cannot do the first: the trim ladder is
metal-strapped at code 32 (`design/netlist/temp_core.spice`), the same for
every die. The second is not established either. The bench measures the 32→33
step and the 0→63 span only, and even the minimum span (15.6082 %) makes the
mean step 0.247749 %, so at least one step exceeds 0.2423 %. A 0.6 % gain
error on every reading left that model's results unchanged.

## Decision

The deterministic (item 5) figure for the row is the signed error of the
shipped strap, `V(PTAT, T) / K₀ − T` with the published
`K₀ = 4.308842 mV/K` ([`temp-vt-transfer`](../target-spec.md#temp-vt-transfer)),
at every point of the 9-process × 3-rail × {−40, 25, 27, 125 °C} grid. No
per-corner calibration and no step allowance. The 25 °C plane is graded like
the others, since it calibrates nothing. The ±1.5 °C **[3σ]** target is
unchanged.

From fleet record `20261226-083410-8dd4e76-envelope` this reads
**−0.3347 … +0.0990 °C** (`ff_25c_2.97v` / `bjt_ss_125c_3.63v`), 108/108
within ±1.5 °C. A common gain of 1.006 on every reading gives +2.4885 °C,
which fails.

## Alternatives considered

- **Model the code a 25 °C calibration would select.** Needs a circuit
  that realises the selected code, measurements at the binary carries, and
  behaviour for requests beyond codes 0 and 63. Wave 1 has none of these.
- **Keep the renormalised model with a larger allowance.** It still removes
  gain error that the shipped part keeps.

## Consequences

- With one fixed code this figure equals the systematic share of
  [`temp-accuracy-untrimmed`](../target-spec.md#temp-accuracy-untrimmed). It
  says nothing about what trimming would gain, and `design/temp_core.md`'s
  curvature-plus-quantisation budget remains a design estimate.
- A later wave with a selectable code (fuse/OTP or mask option per lot) needs
  its own decision record and the evidence listed above.
- This decision covers deterministic corners. The separate item 6
  [yield report](../../signoff/evidence/yield/temp-accuracy-mc.yield.json)
  grades both windows on the recorded code-32 draws. Its worst mean ± 3σ
  interval is −19.23 … +19.63 °C. The `temp_trim` derive hook models a
  selectable per-die gain and gives −7.08 … +7.70 °C at that point.
  Both accuracy rows remain unmet. [DR-029](DR-029-temp-accuracy-mismatch-not-met.md)
  [#453](https://github.com/2AMLogic/gf180-temp-por/issues/453) tracks the
  Monte Carlo rerun on the revised temperature core.
