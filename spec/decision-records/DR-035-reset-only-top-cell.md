# DR-035: A reset-only top cell, `por_top`, with three pads

- **Status**: proposed
- **Date**: 2026-12-23
- **Decided by**: Loom Builder, on
  [#835](https://github.com/2AMLogic/gf180-temp-por/issues/835) (part of
  [#834](https://github.com/2AMLogic/gf180-temp-por/issues/834))

## Context

An integrator that needs only the power-on reset has to take the whole block
today, temperature sensor included: 0.575 mm² and two analog pads it does not
use. The three cells that make the reset already work without the sensor,
because DR-005 keeps `temp_core` off until the reset releases. What was
missing is a top cell that leaves it out, and a spec row for that cell's pads.
[`pinout`](../target-spec.md#pinout) fixes five.

## Decision

1. **Add a row, [`pinout-por-top`](../target-spec.md#pinout-por-top), beside
   `pinout`.** The reset-only variant has three pads: `VDD`, `VSS` and
   `RESETn`. The supply pair is DR-001's and `RESETn` is DR-004's, unchanged.
   `pinout` and every other existing row stay as they are.
2. **The cell is `por_top`.** It instances `bias_core`, `por_comparator` and
   `por_output_chain`, one each, unmodified, and nothing else.
   `design/netlist.py --check` fails if that or the port list changes.
3. **The reset rows apply to it at the ratified limits.** No limit is added,
   relaxed or tightened. The temperature rows and `temp-iq` do not apply. The
   whole supply current of `por_top` is `por-iq`.
4. **The variant keeps DR-010's rule** that one always-on device holds the
   shared `IBIAS` net. That device is `XMBD` inside `por_output_chain`.

## Alternatives considered

- **Give the integrator `temp_por_top` with the sensor pads left open.** It
  works today, but it costs the full area and the sensor turns on after every
  release.
- **Add an enable pin that keeps `temp_core` off.** This saves the current but
  not the area, and it changes the ratified five-pad interface.
- **Re-size `por_output_chain` for the variant**, because it receives more
  bias current without `temp_core`. Rejected: a second version of a proven
  cell needs its own evidence, and every ratified row can be checked on the
  cell as it is.

## Consequences

- The reset rows are measured on `por_top` itself, not argued across from
  `temp_por_top`. [`design/por_top.md`](../../design/por_top.md) has the
  results and the comparison.
- `por_output_chain` gets more bias current after release than it does in
  `temp_por_top`, so its deglitch filter is faster there. A qualifying dip
  gets through sooner, and the shortest `POR_RAW` pulse it lets through is
  also shorter. No ratified row sets a minimum for that second number.
- A change to any of the three shared cells now has to be re-checked on two
  assemblies.
- `por_top` has no layout, so it has no area figure and no post-layout
  evidence. Both belong to #836.
