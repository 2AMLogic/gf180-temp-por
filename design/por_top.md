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
proposed as [`pinout-por-top`](../spec/target-spec.md#pinout-por-top) by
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
reset is asserted, and 91 to 304 nA after release. Removing the sensor leaves the output chain as the main load on
`IBIAS` in both states. A higher released-state current would shorten the
filter dwell, allowing both a qualifying brownout and a shorter `POR_RAW`
glitch to reach `RESETn`. The current and pulse benches measure these
effects. The spec sets no minimum rejected pulse width.

## Benches

Each bench runs the same measurements as the `temp_por_top` bench beside it, on
the `por_top` netlist and without the sensor's loads.

| Spec rows | Bench | `temp_por_top` bench |
|---|---|---|
| `por-vth-rise`, `por-vth-fall`, `por-hysteresis` | `sim/por-top-vth` | `sim/por-vth` |
| `por-ramp-rate`, `por-reset-valid-floor` | `sim/por-top-ramp-rate` | `sim/por-ramp-rate/testbench-floor` |
| `por-brownout` | `sim/por-top-brownout-slew` | `sim/por-brownout-slew` |
| the regenerated `por-reset-pulse`, and `por-brownout` on a 1 µs falling edge, far outside the row's slew limit | `sim/por-top-brownout` | `sim/por-brownout` |
| dips that must not cause a reset | `sim/por-top-brownout-spurious` | `sim/por-brownout-spurious` |
| `POR_RAW` glitches | `sim/por-top-glitch` | `sim/por-glitch` |
| cold release and `por-iq` | `sim/por-top-release` | `sim/temp-por-top-release` |
| `IBIAS` split and 1 µs rejection, reported only | `sim/por-top-ibias-sharing` | `sim/por-output-chain-ibias-sharing` |

Run each grid on a worker with the batch submit profile and artifact broker.
For a klt with configurable launch timeouts, this example allows 1800 seconds
per launch and submits one request at a time. The capacity wait is 600 seconds.

```sh
python3 sim/run_corners.py por-top-vth --backend batch -j 1 --batch-launch-timeout 1800
```

For the five-pin ramp, pass `por-ramp-rate/testbench-floor`. It runs the existing
five-pin ramp deck with the same measurements as the three-pin bench.
Both sample the absolute floor from startup and the ratio above 1 mV.
They include every sample below 2.47 V, the minimum allowed release voltage.
Above that voltage, they check the floor while either input to the release
NAND (`TRIP` or `PGDG`) is below 0.3 of the rail, a clear logic low.
A threshold of half the rail counts the release edge itself as a violation:
the NAND starts to switch with `TRIP` near 0.48 of the rail.

`python3 sim/por_top_compare.py` compares the newest schematic records on
the same PDK build at all 81 coordinates. It reports each check separately
and lists both measurements at every corner that loses a pass. The
`por-iq` comparison uses the strict DR-018 ceiling of 3.0 µA for both tops.

## Results

<!-- results:begin -->
**None recorded yet.** No 81-point grid has run on this netlist, so nothing
here shows that `por_top` meets any reset row. The 81-point records on `por_top`
and the `temp_por_top` baselines on the same PDK build are both still to come.
<!-- results:end -->

The five-pin schematic records identify three existing misses to distinguish
when reading the new runs.

| Five-pin bench | Existing result | Interpretation |
|---|---|---|
| `por-brownout` | 73 FAIL, 8 ERROR | The 1 µs falling edge exceeds the DR-011 falling-slew limit. The qualifying 2.30 mV/µs rung is measured by `por-brownout-slew`. |
| `por-glitch` | 81 FAIL | The 0.2 V dip falls below the depth boundary characterized by DR-014 and DR-017. |
| `por-brownout-spurious` | 76 FAIL, 5 ERROR | DR-013 documents spurious assertions in the falling-slew band. |


## Not covered

- **Layout.** There is none, so there is no area, LVS or post-layout result
  (#836).
- **Mismatch.** The grids are corner sweeps. The Monte Carlo results for
  `temp_por_top` have not been repeated here.
