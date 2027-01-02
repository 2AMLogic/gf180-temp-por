# DR-038: A reset-only top cell, `por_top`, with three pads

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
   `design/netlist.py --check` checks the port list, instance types and
   counts, connection widths and absence of primitive devices in the wrapper.
   The netlist regression test compares the shared cell bodies on both tops.
3. **Use the §4 limits and statistical bases as targets.** The three
   threshold rows are pending [#936](https://github.com/2AMLogic/gf180-temp-por/issues/936)
   for [3σ] evidence on `por_top`. (Measured since and not met:
   [DR-040](DR-040-por-top-thresholds-not-met-under-mismatch.md).) The integrator must supply a digital
   minimum operating voltage at or below 2.22 V (`por-digital-min-vdd`).
   Under §5 rule 1, `por-iq` covers the whole supply current **with RESETn
   asserted**. The temperature rows, `temp-iq` and `iq-total` require the
   sensor. §5 sets no released-state current limit for `por_top`.
   [DR-017](DR-017-por-glitch-representative-depth.md) measured its
   0.50–0.65 V bracket for a 300 ns supply dip on the five-pad assembly
   at TT / 27 °C / 3.30 V and SS / 125 °C / 2.97 V. The three-pad
   circuit regenerated reset at 0.50 V and rode through 0.65 V in an
   independent control at those two points. The three-pad grid covers a
   0.20 V valley. Its grid-wide boundary remains open.
   [Three-pad depth control](../../sim/por-top-glitch/control/depth_results.md)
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

- [`design/por_top.md`](../../design/por_top.md) compares the two assemblies
  at 81 deterministic corners. `por-top-vth` runs with mismatch off. The
  [#15 comparator experiment](../../sim/por-threshold-mc/testbench/tb.json)
  isolates input offset and divider mismatch with ideal VREF and IBIAS.
  It leaves out variation in the bias core and the change in released IBIAS
  loading when the sensor is removed. The falling threshold already shifts
  between the two assemblies on the deterministic grid. [#936](https://github.com/2AMLogic/gf180-temp-por/issues/936)
  owns the [`por-top-vth-mc`](../../sim/por-top-vth-mc/testbench/tb.json)
  campaign, at least 500 draws at each of §2's five binding points. Until
  then, the three [3σ] targets lack assembly-level mismatch evidence.
  [DR-040](DR-040-por-top-thresholds-not-met-under-mismatch.md) records the campaign's result.
- The [matched schematic grids](../../design/por_top.md#qualified-hold-and-floor-checks)
  pass all 14 hold and floor checks at 81/81 points on both assemblies.
  Hold is measured from the DR-005 joint decision at cold startup, at
  four ramp rates and on recovery from a 1 V dip at 2.30 mV/µs. The
  four ramps check both valid-low limits from zero supply through the
  release NAND switching point with a 5 pF load on RESETn.
- **Brownout qualification remains open on `por_top`.** The 81-point
  grid reaches 1 V for 50 µs. The
  [shallow-dip control](../../sim/por-top-brownout-slew/control/results.md)
  measures 30 µs below 2.22 V on the assembled circuit at two corners.
  RESETn reaches valid low at both, with early assertion above 2.63 V.
  The minimum qualifying dip still needs a full grid. The early assertions
  carry the DR-013 failure into the operator's disposition.
- The three-pad output chain receives 172–577 nA both before and after
  reset releases. The five-pad bench measures 91–304 nA with the sensor
  enabled by a forced high on EN and RESETn still low. Only the three-pad
  bench applies three 1 µs `POR_RAW` pulses after actual release. RESETn
  stayed high at all 81 points. [Bias and pulse measurements](../../design/por_top.md#ibias-without-the-sensor)
  No ratified row sets a minimum rejected pulse width.
- A supply dip acts directly on the output chain (DR-014). The recovery
  mechanism was traced at one corner, FF / −40 °C / 2.97 V. There the
  300 ns excursion to 0.2 V drives `PGDGB` high on `por_top`,
  turning on `XMDIS` and discharging the timer almost completely. The
  [paired recovery control](../../sim/por-top-glitch/control/results.md)
  shows `RESETn` returning to 2.8 V after 6.88 ms, beyond the 5.50 ms
  observation delay. The five-pad timer retains charge and recovers in
  3.94 ms. Both tops fail the glitch rejection check at this depth.
- A change to any of the three shared cells now has to be re-checked on two
  assemblies.
- `por_top` has no layout, so it has no area figure and no post-layout
  evidence. Both belong to #836.
