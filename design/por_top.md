# `por_top`: the reset without the temperature sensor

`por_top` is the power-on reset on its own, for an integrator that does not
need the sensor (#835, part of #834). It has three pads.

| Pin | Dir | Meaning | Source |
|---|---|---|---|
| `VDD` | inout | Supply, 2.97 to 3.63 V | [DR-001](../spec/decision-records/DR-001-supply-flavor.md) |
| `VSS` | inout | Ground | DR-001 |
| `RESETn` | out | Reset, active low, push-pull | [DR-004](../spec/decision-records/DR-004-reset-polarity-drive.md) |

It instances three cells of `temp_por_top` and changes none of them:

| Instance | Cell | Design note |
|---|---|---|
| `xbias` | `bias_core` | [`bias_core.md`](bias_core.md) |
| `xcmp` | `por_comparator` | [`por_comparator.md`](por_comparator.md) |
| `xpor` | `por_output_chain` | [`por_output_chain.md`](por_output_chain.md) |

`design/netlist.py --check` fails if the port list changes, if one of the three
is missing or doubled, or if the cell instances anything else. The pads are
ratified as [`pinout-por-top`](../spec/target-spec.md#pinout-por-top) by
[DR-035](../spec/decision-records/DR-035-reset-only-top-cell.md).

```spice
.include "design/netlist/por_top.spice"
xdut VDD VSS RESETn por_top
```

## What changes without `temp_core`

`temp_core` stays off while reset is asserted (DR-005), so up to the release
the two assemblies differ only by its leakage and its load on the rails.

After release there is one real difference. The shared `IBIAS` net feeds both
`por_output_chain` and, once it is enabled, `temp_core`.
[DR-024](../spec/decision-records/DR-024-por-output-chain-real-ibias-delivery.md)
measured what `por_output_chain` gets in `temp_por_top`: 172 to 577 nA while
reset is asserted, and 91 to 304 nA after release. In `por_top` nothing takes a
share, so the current does not drop at release. The deglitch filter runs on
that current, so after release it is faster than in `temp_por_top`. That has
two effects:

- a real brownout reaches `RESETn` sooner;
- the shortest `POR_RAW` low pulse that gets through is shorter.

No ratified row sets a minimum for the second one, so it is reported and not
graded.

## Benches

Each bench runs the same measurements as the `temp_por_top` bench beside it, on
the `por_top` netlist and without the sensor's loads.

| Spec rows | Bench | `temp_por_top` bench |
|---|---|---|
| `por-vth-rise`, `por-vth-fall`, `por-hysteresis` | `sim/por-top-vth` | `sim/por-vth` |
| `por-ramp-rate`, `por-reset-valid-floor` | `sim/por-top-ramp-rate` | `sim/por-ramp-rate` |
| `por-brownout` | `sim/por-top-brownout-slew` | `sim/por-brownout-slew` |
| the regenerated `por-reset-pulse`, and `por-brownout` on a 1 µs falling edge, far outside the row's slew limit | `sim/por-top-brownout` | `sim/por-brownout` |
| dips that must not cause a reset | `sim/por-top-brownout-spurious` | `sim/por-brownout-spurious` |
| `POR_RAW` glitches | `sim/por-top-glitch` | `sim/por-glitch` |
| `por-reset-pulse`, `por-iq` | `sim/por-top-release` | `sim/temp-por-top-release` |
| `IBIAS` split and 1 µs rejection, reported only | `sim/por-top-ibias-sharing` | `sim/por-output-chain-ibias-sharing` |

`por-top-ramp-rate` adds one measurement its sibling does not have: the ratio
of `RESETn` to `VDD` over the whole ramp, which is how `por-reset-valid-floor`
is written.

`python3 sim/por_top_compare.py` prints the comparison, check by check, from
the newest schematic record on each side. It refuses two records from different
PDK builds (DR-032).

## Results

<!-- results:begin -->
**None recorded yet.** No 81-point grid has run on this netlist, so nothing
here shows that `por_top` meets any reset row. The 81-point records on `por_top`
and the `temp_por_top` baselines on the same PDK build are both still to come.
<!-- results:end -->

## Not covered

- **Layout.** There is none, so there is no area, LVS or post-layout result
  (#836).
- **Mismatch.** The grids are corner sweeps. The Monte Carlo results for
  `temp_por_top` have not been repeated here.
