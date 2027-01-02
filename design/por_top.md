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
is missing or doubled, or if a primitive device or another subcircuit appears in the wrapper. The pads are
proposed as [`pinout-por-top`](../spec/target-spec.md#pinout-por-top) by
[DR-038](../spec/decision-records/DR-038-reset-only-top-cell.md).
The downstream logic must operate down to 2.22 V or lower
([`por-digital-min-vdd`](../spec/target-spec.md#por-digital-min-vdd)).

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
measured 172 to 577 nA into `por_output_chain` with the sensor disabled and
91 to 304 nA with the sensor enabled. Its bench forces the enable pin in two
copies of the five-pad circuit. Removing the sensor leaves the output chain as the main load on
`IBIAS` in both states. A higher released-state current would shorten the
filter dwell, allowing both a qualifying brownout and a shorter `POR_RAW`
glitch to reach `RESETn`. The current and pulse benches measure these
effects. The spec sets no minimum rejected pulse width.

## Benches

The paired benches drive the same rails and RESETn loads. Both assemblies measure the cold-start and recovery holds after the final joint decision.

| Spec rows | Bench | `temp_por_top` bench |
|---|---|---|
| `por-vth-rise`, `por-vth-fall`, `por-hysteresis` | `sim/por-top-vth` | `sim/por-vth` |
| the same three rows under [local mismatch](#local-mismatch) | `sim/por-top-vth-mc` | none with the bias core in the loop ([#971](https://github.com/2AMLogic/gf180-temp-por/issues/971)). `sim/por-threshold-mc` is the comparator alone |
| `por-ramp-rate`, `por-reset-valid-floor` | `sim/por-top-ramp-rate` | `sim/por-ramp-rate/testbench-floor` |
| `por-brownout` re-assertion and qualified regenerated hold | `sim/por-top-brownout-slew` | `sim/por-brownout-slew/testbench-hold` |
| pad-low width on a 1 µs falling edge outside the guaranteed slew | `sim/por-top-brownout` | `sim/por-brownout` |
| early comparator assertion on a falling rail | `sim/por-top-brownout-spurious` | `sim/por-brownout-spurious` |
| 300 ns supply excursion to 0.20 V | `sim/por-top-glitch` | `sim/por-glitch` |
| qualified cold-start hold and `por-iq` | `sim/por-top-release` | `sim/temp-por-top-release` |
| `IBIAS` split on both assemblies, 1 µs pulse rejection on `por_top` | `sim/por-top-ibias-sharing` | `sim/por-output-chain-ibias-sharing` (sensor enable forced) |

Run each grid on a worker with the batch submit profile and artifact broker.
For a klt with configurable launch timeouts, this example allows 1800 seconds
per launch and submits one request at a time. The capacity wait is 600 seconds.

```sh
python3 sim/run_corners.py por-top-vth --backend batch -j 1 --batch-launch-timeout 1800
```

For the five-pin ramp, pass `por-ramp-rate/testbench-floor`. Both decks use
the same four supply slopes, 5 pF on RESETn and collinear breakpoints through
the first millivolt. They check both limbs of the valid-low limit from zero
supply. The absolute ceiling is 0.3 V. The proportional check measures
RESETn − 0.1 × VDD with 10 nV numerical tolerance (one solver `vntol`).

The held-low interval ends when the release NAND output (`RSTB`), which
drives the pad inverter, makes its final falling crossing of half the local
rail. The floor also applies whenever VDD is below 2.47 V. For each ramp the
bench grades every accepted sample from startup through the **first sample
past both conditions**. This includes the far side of the crossing even
when the solver steps over it. It records the rail at the crossing and the
width of the bracketing timestep. Each endpoint expression includes
`0*swrail`, so ngspice requires the crossing to exist while preserving the
original accepted sample times. A missing crossing leaves the two floor
readings and the timestep unresolved on that ramp. On the nominal three-pad
10 V/s ramp the original solver settings stepped across the edge in 87.3 µs.
A tighter control bracketed it in 17.88 ns. The paired benches use
`trtol=0.5`, `chgtol=1e-19` and a 200 µs maximum timestep.
[Ramp manifest](../sim/por-top-ramp-rate/testbench/tb.json)

The earlier 0.3 × VDD gate on the NAND inputs ended before the output
switched. On the nominal 1 V/s ramp, TRIP reached about 0.472 × VDD at
switching. The [paired control](../sim/por-top-ramp-rate/control/results.md)
checks the revised measurements against the rail, RSTB and pad samples on
both sides of the edge at TT / 27 °C / 3.30 V.

`python3 sim/por_top_compare.py` compares the newest schematic records on
the same PDK build at all 81 coordinates. It reports each check separately
and lists both measurements at every corner that loses a pass. New records
preserve the full precision of the harness readings. At a rounded boundary
in an older record, the comparator uses the per-check decision if it can
verify the original bound against the pinned manifest. A changed or
unverifiable bound that the printed value cannot resolve is marked
unresolved and gives a nonzero exit. A check missing on either assembly
also gives a nonzero exit. The
`por-iq` comparison uses the strict DR-018 ceiling of 3.0 µA for both tops.
The release bench averages the whole supply current from 1.5 to 1.9 ms
with `RESETn` asserted. The released-state `IBIAS` measurement below is
one branch current. The sensor-enabled `iq-total` row does not apply to
`por_top`, and §5 gives it no released-state ceiling.

## Results

<!-- results:begin -->
Measured on the fleet on 2026-12-31: schematic netlists (the [extracted re-run](#post-layout-results) is below), open_pdks `f6eeac7d`
on both tops, 81 PVT points per bench, deterministic corners. `RESETn`
has a 5 pF load and no DC load. In these records, `por-glitch` loses
one passing corner on `por_top`.

| Spec row | `por_top` result, 81 points | `temp_por_top`, same build | `por_top` status |
|---|---|---|---|
| `por-vth-rise` (2.47 to 2.73 V) | 2.584 to 2.630 V, 81/81 | 2.584 to 2.630 V, 81/81 | grid passes. [3σ] [not met under local mismatch](#local-mismatch) |
| `por-vth-fall` (2.22 to 2.63 V) | 2.407 to 2.453 V, 81/81 | 2.405 to 2.451 V, 81/81 | grid passes. [3σ] [not met under local mismatch](#local-mismatch) |
| `por-hysteresis` (100 to 250 mV) | 163 to 205 mV, 81/81 | 165 to 207 mV, 81/81 | grid passes. [3σ] [not met under local mismatch](#local-mismatch) |
| `por-ramp-rate` | single release at all four slopes, 81/81 | same, 81/81 | hold and floor recorded at 81/81 on both tops |
| `por-reset-valid-floor` | earlier input gate: worst ratio above 1 mV 5.99%, peak 23.0 mV | same gate: 6.05%, 23.5 mV | full held-low interval recorded at 81/81 on both tops (peak 23.0 mV on `por_top`, 23.5 mV on `temp_por_top`) |
| `por-brownout`, 1 V dip at 2.30 mV/µs | valid-low reached, 81/81 | valid-low reached, 81/81 | deep dip only. Minimum qualifying dip pending. DR-013 early decision persists on this slew (3.15112 V on `por_top` at TT / −40 °C / 3.30 V) |
| `por-reset-pulse` (≥ 1 ms after qualification) | existing fast-edge record measures pad-low width | same timing reference | recorded startup and 2.30 mV/µs recovery holds pass 81/81 on both tops |
| `por-iq` (< 3.0 µA, DR-018) | 0.657 to 2.384 µA, 81/81 | 0.657 to 2.385 µA, 81/81 | met |

The falling-threshold row measures a quasi-static crossing. An off-grid
diagnostic at TT / 25 °C / 3.30 V on a 2.30 mV/µs falling edge measured
reset-pin assertion at **3.101 V**, 471 mV above the 2.63 V upper target.
The grid's spurious-assertion bench observes the internal comparator
decision (`POR_RAW`).
[Matched reset-pin waveform](../ratification/market-key/comps/por-top-dips.md)

### Minimum qualifying brownout

The deep-dip grid spends about 1,111 µs below 2.22 V, including the
50 µs dwell at 1 V. The separate filter measurement drives `POR_RAW`
directly at steady supply. Qualification of the **30 µs brownout
guarantee on `por_top` remains open**.

The [shallow-dip control](../sim/por-top-brownout-slew/control/results.md)
drives the complete assembly to 2.219 V with 2.30 mV/µs edges. It measures
30 µs below 2.22 V, including both edges, at TT / 27 °C / 3.30 V and
res_ss / 125 °C / 2.97 V (the lowest quasi-static falling threshold).
At both points RESETn reaches valid low before VDD crosses 2.22 V and
stays low throughout the interval. It reaches valid low at 3.09344 V
and 2.79793 V respectively. Both early assertions are above 2.63 V.
The two points diagnose the timing and leave the full grid pending.

### Fast-edge diagnostic

The fast-edge diagnostic measured the pad from the 0.3 V falling crossing
to the 1 V rising crossing, 4.74–16.28 ms at 80 points on `por_top`.
At `ss_-40c_2.97v` the record has no resolved 0.3 V falling crossing in
the 20–55 ms measurement window. Engine completion at that corner awaits
verification on both tops. The cold-release `t_release_ms`
column likewise measures elapsed time from power-on.

### Qualified hold and floor checks

The timer starts at the **last rising crossing** of
`min(BIAS_OK, POR_RAW) − 0.5 × VDD` through zero. Both conditions of
DR-005 must hold. It stops at the **first** 1 V rising crossing of RESETn.
For regeneration both crossings are searched after the dip starts at
20 ms. The supply falls at 2.30 mV/µs to 1 V, dwells 50 µs and recovers
at the same slew. Extending the transient to 55 ms captures the release.

All 14 `hold_*`, `held_max_*` and `held_excess_*` checks pass 81/81
on each assembly. Their ranges are in [Every check](#every-check).

| Qualification | `por_top` record | `temp_por_top` record |
|---|---|---|
| Ramp hold and valid-low floor at four rates, 5 pF on RESETn | [por-top-ramp-rate](../sim/por-top-ramp-rate/records/20261231-112146-6a5e7f9.md) | [por-ramp-rate](../sim/por-ramp-rate/records/20261231-115956-5b825b4.md) |
| Cold-start hold | [por-top-release](../sim/por-top-release/records/20261231-112146-6a5e7f9.md) | [temp-por-top-release](../sim/temp-por-top-release/records/20261231-112146-6a5e7f9.md) |
| Recovery hold after the 1 V dip | [por-top-brownout-slew](../sim/por-top-brownout-slew/records/20261231-112146-6a5e7f9.md) | [por-brownout-slew](../sim/por-brownout-slew/records/20261231-112146-6a5e7f9.md) |

Both ramp assemblies use a 200 µs maximum timestep, `trtol=0.5` and
`chgtol=1e-19`, so the floor interval is bracketed closely at the release
edge.

Each ramp has a breakpoint every 100 µV through the first millivolt.
At TT / 27 °C / 3.30 V the three-pad traces contain 85–7,129 samples
through that first millivolt, with a largest rail step of 47.70 µV.
The paired control gives the two RSTB levels bracketing each release and
recomputes the floor maxima from the traces. [Control results](../sim/por-top-ramp-rate/control/results.md)

The five-pad recovery bench has its own fixed 2.30 mV/µs stimulus.
Rebuilding the slew ladder leaves the paired dip and its measurement
windows together. To record the grids on a worker with the submit profile
and artifact broker, run:

```sh
for bench in por-ramp-rate/testbench-floor por-top-ramp-rate \
             temp-por-top-release por-top-release \
             por-brownout-slew/testbench-hold por-top-brownout-slew; do
  python3 sim/run_corners.py "$bench" --backend batch -j 1 --batch-launch-timeout 1800
done
python3 sim/por_top_compare.py
```

Check each run for 81 returned points and its artifact manifest. The
comparison names any lost passes, including the existing glitch miss.

### The point that got worse

`por-glitch`, `ff_-40c_2.97v`, check `resetn_post_glitch_v` (≥ 2.8 V):
`temp_por_top` reads 2.97 V and `por_top` reads 5.5e-10 V when sampled.
`POR_RAW` stays at 2.97 V from 20.1 to 26 ms, and `RESETn` asserted on
both. The [paired recovery control](../sim/por-top-glitch/control/results.md)
extends the same 300 ns excursion to 0.2 V through a 45 ms observation
window. On `por_top`, `PGDGB` rises to 2.97 V and `XMDIS` discharges
`TIM` to nearly zero. On `temp_por_top`, `PGDGB` peaks at 27 mV and
`TIM` retains 1.03 V. The timer on `por_top` takes longer to recharge.
`RESETn` reaches 2.8 V 3.94 ms after VDD returns on `temp_por_top` and
6.88 ms after on `por_top`. The bench samples 5.50 ms after the return.

[DR-017](../spec/decision-records/DR-017-por-glitch-representative-depth.md)
swept the five-pad assembly at two PVT points. Both regenerated reset at
a 0.50 V valley and rode through 0.65 V on the 300 ns excursion. The
three-pad grid tested only 0.20 V, where all 81 points failed rejection.
At the same two PVT points as DR-017 (TT / 27 °C / 3.30 V and SS / 125 °C /
2.97 V), a separate three-pad control also found a regenerated reset at
0.50 V and a released output at 0.65 V. The other 79 points have only
the 0.20 V measurement. [Three-pad depth control](../sim/por-top-glitch/control/depth_results.md)

Across the grid the post-glitch check
passes at 21 points on `temp_por_top` and 20 on `por_top`. The matched-waveform
comparison and the outstanding operator disposition are documented in the
[ratification evidence](../ratification/market-key/comps/por-top-dips.md).

### Existing misses

These fail on `temp_por_top` too, on the same build.

| Bench | `temp_por_top` | `por_top` | Cause |
|---|---|---|---|
| `por-brownout` | 73 FAIL, 8 ERROR | 80 FAIL, 1 ERROR | 1 µs falling edge, outside the row's slew limit (DR-011). `t_reassert_us` 52 to 66 µs and 52 to 61 µs against 50 µs. |
| `por-glitch` | 81 FAIL | 81 FAIL | 0.2 V dip (DR-014, DR-017). |
| `por-brownout-spurious` | 76 FAIL, 5 ERROR | 76 FAIL, 5 ERROR | The falling-slew band of DR-013. |

The four superseding brownout records contain 19 ERROR rows with recovered
readings. Their diagnostics identify missing crossings, but the records omit
the engine exit codes. The comparison excludes these rows from the ranges and
pass counts and names the affected corners below. For the fast-edge final
RESETn check, the five-pad assembly has 73 verified passes and the three-pad
assembly has 80.

To verify an older row against the retained report, run
`python3 sim/recover_partial_readings.py BENCH SOURCE_RECORD_ID` on a worker
with artifact access. Use the original run ID from the correction's
**Supersedes** field. The command writes a new record only after checking
the report, including a zero engine exit and both a missing and a finite
bench output for each partial row.


### `IBIAS` without the sensor

| Assembly | Condition at sample | Current into `por_output_chain`, 81 points |
|---|---|---:|
| `por_top` | RESETn asserted, 1.9 ms | 172 to 577 nA |
| `por_top` | RESETn released, 25 ms | 172 to 577 nA |
| Five-pad circuit (DR-024) | Sensor disabled (EN = VSS), 590 µs | 172 to 577 nA |
| Five-pad circuit (DR-024) | Sensor enabled (EN = VDD), 590 µs | 91 to 304 nA |

Without `temp_core` the released state keeps the asserted current, as expected.
With `POR_RAW` driven low at steady supply, filter dwell after release is
1.7 to 12.3 µs. Three 1 µs `POR_RAW` lows are still rejected at all 81 points:
the filter output never falls below 2.92 V (it trips at 1.0 V) and `RESETn`
stays at the rail. The faster filter leaves less rejection margin, and no
bench here searches for the widest rejected pulse. No ratified row sets one.

The 1.0 V `PGDG` level is a timing reference, not a rejection bound:
`RESETn` can fall before it (at SS / −40 °C / 3.30 V it had reached 0.3 V by
12.20 µs, against 12.25 µs for `PGDG`). Rejection is measured only for the
three-pulse 1 µs burst. The bench's stimulus header overstates this.

The 220 nA floor that the current benches check is a design figure from before
DR-027. It is missed at the same 11 points with three-pad reset asserted
and with the five-pad sensor disabled. At the five-pad sensor-enabled
sample, RESETn is within 50 nV of zero across the grid. The five-pad bench
measures branch currents in two fixed enable states. Only the three-pad
bench exercises the released filter with pulses.

### Every check

"Passes there, not here" counts lost passes at corners verified on both
assemblies. Each assembly's denominator includes all 81 requested corners.

| Bench | Check | Limit | `temp_por_top` | `por_top` | Passes there, not here |
|---|---|---|---|---|---|
| `por-top-vth` | `vpor_rise_v` | 2.47 to 2.73 | 81/81: 2.58384 to 2.63001 | 81/81: 2.58384 to 2.63001 | 0 |
| `por-top-vth` | `vpor_fall_v` | 2.22 to 2.63 | 81/81: 2.40536 to 2.45092 | 81/81: 2.40723 to 2.45257 | 0 |
| `por-top-vth` | `v_hys_mv` | 100 to 250 | 81/81: 164.633 to 206.847 | 81/81: 163.294 to 204.589 | 0 |
| `por-top-vth` | `rise_chatter_guard_ms` | ≥ 16 | 81/81: 21.746 to 27.5671 | 81/81: 21.746 to 27.5671 | 0 |
| `por-top-vth` | `fall_chatter_guard_ms` | ≥ 16 | 81/81: 31.2049 to 47.8942 | 81/81: 31.1961 to 47.8843 | 0 |
| `por-top-vth` | `v_hys_rate_guard_delta_mv` | -70 to 70 | 81/81: 12.52 to 31.304 | 81/81: 12.053 to 30.366 | 0 |
| `por-top-vth` | `vpor_rise_guard_v` | 2.47 to 2.73 | 81/81: 2.57545 to 2.62126 | 81/81: 2.57545 to 2.62126 | 0 |
| `por-top-vth` | `vpor_fall_guard_v` | 2.22 to 2.63 | 81/81: 2.41658 to 2.46015 | 81/81: 2.41778 to 2.46122 | 0 |
| `por-top-vth` | `vref_settle_early_v` | 1 to 1.35 | 81/81: 1.18759 to 1.21024 | 81/81: 1.18759 to 1.21024 | 0 |
| `por-top-vth` | `vref_settle_late_v` | 1 to 1.35 | 81/81: 1.18759 to 1.21024 | 81/81: 1.18759 to 1.21024 | 0 |
| `por-top-vth` | `vref_settle_drift_mv` | -2 to 2 | 81/81: -0.001 to 0.002 | 81/81: -0.001 to 0.002 | 0 |
| `por-top-vth` | `por_raw_hi_droop_mv` | ≤ 50 | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 |
| `por-top-ramp-rate` | `vddrel_1vs_v` | 2.47 to 3.7 | 81/81: 2.57249 to 2.61842 | 81/81: 2.57249 to 2.61842 | 0 |
| `por-top-ramp-rate` | `vddrel_10vs_v` | 2.47 to 3.7 | 81/81: 2.62612 to 2.71358 | 81/81: 2.62612 to 2.71358 | 0 |
| `por-top-ramp-rate` | `vddrel_100kvs_v` | 2.47 to 3.7 | 81/81: 2.97 to 3.63 | 81/81: 2.97 to 3.63 | 0 |
| `por-top-ramp-rate` | `vddrel_1mvs_v` | 2.47 to 3.7 | 81/81: 2.97 to 3.63 | 81/81: 2.97 to 3.63 | 0 |
| `por-top-ramp-rate` | `chatter_1vs_us` | -0.001 to 0.001 | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 |
| `por-top-ramp-rate` | `chatter_10vs_us` | -0.001 to 0.001 | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 |
| `por-top-ramp-rate` | `chatter_100kvs_us` | -0.001 to 0.001 | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 |
| `por-top-ramp-rate` | `chatter_1mvs_us` | -0.001 to 0.001 | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 |
| `por-top-ramp-rate` | `resetn_at_1v_1vs_mv` | ≤ 300 | 81/81: 6.72846e-07 to 4.34115e-06 | 81/81: 6.63471e-07 to 4.3165e-06 | 0 |
| `por-top-ramp-rate` | `resetn_at_2v_1vs_mv` | ≤ 300 | 81/81: 4.61744e-07 to 1.88832e-06 | 81/81: 4.58387e-07 to 1.88247e-06 | 0 |
| `por-top-ramp-rate` | `resetn_at_1v_10vs_mv` | ≤ 300 | 81/81: 9.51297e-07 to 5.0662e-06 | 81/81: 8.57582e-07 to 4.81971e-06 | 0 |
| `por-top-ramp-rate` | `resetn_at_2v_10vs_mv` | ≤ 300 | 81/81: 5.62187e-07 to 2.06335e-06 | 81/81: 5.28614e-07 to 2.00486e-06 | 0 |
| `por-top-ramp-rate` | `resetn_at_1v_100kvs_mv` | ≤ 300 | 81/81: 0.00309789 to 0.0110616 | 81/81: 0.00209087 to 0.00569634 | 0 |
| `por-top-ramp-rate` | `resetn_at_2v_100kvs_mv` | ≤ 300 | 81/81: 0.00110317 to 0.00240928 | 81/81: 0.000760836 to 0.00168276 | 0 |
| `por-top-ramp-rate` | `resetn_at_1v_1mvs_mv` | ≤ 300 | 81/81: 0.03133 to 3.81842 | 81/81: 0.0216356 to 2.26842 | 0 |
| `por-top-ramp-rate` | `resetn_at_2v_1mvs_mv` | ≤ 300 | 81/81: 0.0110364 to 0.0242054 | 81/81: 0.00760832 to 0.0168353 | 0 |
| `por-top-ramp-rate` | `t_release_1vs_ms` | 1 to 3600 | 81/81: 2572.49 to 2618.42 | 81/81: 2572.49 to 2618.42 | 0 |
| `por-top-ramp-rate` | `t_release_10vs_ms` | 1 to 3600 | 81/81: 262.612 to 271.358 | 81/81: 262.612 to 271.358 | 0 |
| `por-top-ramp-rate` | `t_release_100kvs_ms` | 1 to 3600 | 81/81: 4.74088 to 16.3752 | 81/81: 4.74027 to 16.3751 | 0 |
| `por-top-ramp-rate` | `t_release_1mvs_ms` | 1 to 3600 | 81/81: 4.74833 to 27.3942 | 81/81: 4.74772 to 27.3926 | 0 |
| `por-top-ramp-rate` | `hold_1vs_ms` | ≥ 1 | 81/81: 4.099 to 11.17 | 81/81: 4.099 to 11.17 | 0 |
| `por-top-ramp-rate` | `hold_10vs_ms` | ≥ 1 | 81/81: 4.1579 to 11.7777 | 81/81: 4.1573 to 11.7776 | 0 |
| `por-top-ramp-rate` | `hold_100kvs_ms` | ≥ 1 | 81/81: 4.70525 to 16.1852 | 81/81: 4.70463 to 16.1851 | 0 |
| `por-top-ramp-rate` | `hold_1mvs_ms` | ≥ 1 | 81/81: 4.70915 to 16.1122 | 81/81: 4.70854 to 16.1121 | 0 |
| `por-top-ramp-rate` | `held_max_1vs_mv` | ≤ 300 | 81/81: 1.35143 to 23.5223 | 81/81: 1.35096 to 22.9546 | 0 |
| `por-top-ramp-rate` | `held_excess_1vs_v` | ≤ 1e-08 | 81/81: -0 to 2.54273e-18 | 81/81: -0 to 5.13928e-18 | 0 |
| `por-top-ramp-rate` | `held_max_10vs_mv` | ≤ 300 | 81/81: 1.58655 to 5.76673 | 81/81: 1.53733 to 5.8288 | 0 |
| `por-top-ramp-rate` | `held_excess_10vs_v` | ≤ 1e-08 | 81/81: 0 to 1.51936e-18 | 81/81: -0 to 1.60068e-18 | 0 |
| `por-top-ramp-rate` | `held_max_100kvs_mv` | ≤ 300 | 81/81: 2.57555 to 9.41545 | 81/81: 1.91035 to 9.18902 | 0 |
| `por-top-ramp-rate` | `held_excess_100kvs_v` | ≤ 1e-08 | 81/81: -0 to 2.24274e-18 | 81/81: -0 to 4.16777e-18 | 0 |
| `por-top-ramp-rate` | `held_max_1mvs_mv` | ≤ 300 | 81/81: 3.01103 to 9.18992 | 81/81: 2.04502 to 9.18711 | 0 |
| `por-top-ramp-rate` | `held_excess_1mvs_v` | ≤ 1e-08 | 81/81: -0 to 2.48135e-18 | 81/81: -0 to 1.05969e-17 | 0 |
| `por-top-brownout` | `resetn_pre_dip_v` | ≥ 2.8 | 73/81: 2.96999 to 3.63 (8 unverified) | 80/81: 2.96999 to 3.63 (1 unverified) | 0 (8 unverified) |
| `por-top-brownout` | `vdd_dip_v` | ≤ 1.05 | 73/81: 1 to 1 (8 unverified) | 80/81: 1 to 1 (1 unverified) | 0 (8 unverified) |
| `por-top-brownout` | `t_reassert_us` | 0 to 50 | 0/81: 52.01 to 66.15 (8 unverified) | 0/81: 52.01 to 61.09 (1 unverified) | 0 (8 unverified) |
| `por-top-brownout` | `t_pulse_regen_ms` | ≥ 1 | 73/81: 4.7387 to 16.2392 (8 unverified) | 80/81: 4.74187 to 16.2848 (1 unverified) | 0 (8 unverified) |
| `por-top-brownout` | `resetn_floor_in_dip_mv` | ≤ 100 | 0/81: 999.96 to 1000 (8 unverified) | 0/81: 999.96 to 1000 (1 unverified) | 0 (8 unverified) |
| `por-top-brownout` | `release_chatter_us` | -0.01 to 0.01 | 73/81: 0 to 0 (8 unverified) | 80/81: 0 to 0 (1 unverified) | 0 (8 unverified) |
| `por-top-brownout` | `resetn_final_v` | ≥ 2.8 | 73/81: 2.96999 to 3.63 (8 unverified) | 80/81: 2.96999 to 3.63 (1 unverified) | 0 (8 unverified) |
| `por-top-brownout-slew` | `resetn_pre_dip_v` | ≥ 2.8 | 81/81: 2.96999 to 3.63 | 81/81: 2.96999 to 3.63 | 0 |
| `por-top-brownout-slew` | `vdd_dip_v` | ≤ 1.05 | 81/81: 1 to 1 | 81/81: 1 to 1 | 0 |
| `por-top-brownout-slew` | `bias_ok_ratio_min_in_dip` | ≤ 0.5 | 81/81: -2.73741e-05 to -2.97948e-07 | 81/81: -2.76998e-05 to -3.7309e-08 | 0 |
| `por-top-brownout-slew` | `resetn_ratio_min_in_dip` | ≤ 0.1 | 81/81: -7.92278e-07 to -3.63062e-07 | 81/81: -8.86658e-07 to -4.94693e-07 | 0 |
| `por-top-brownout-slew` | `resetn_ratio_min_overall` | ≤ 0.15 | 81/81: -7.92278e-07 to -3.63062e-07 | 81/81: -8.86658e-07 to -4.94693e-07 | 0 |
| `por-top-brownout-slew` | `hold_recovery_ms` | ≥ 1 | 81/81: 4.69974 to 16.1412 | 81/81: 4.69902 to 16.1412 | 0 |
| `por-top-brownout-spurious` | `vdd_at_praw_b1_v` | ≤ 2.73 | 3/81: 2.62212 to 3.44706; 29 no crossing during fall, 0 unmeasured (5 unverified) | 3/81: 2.62067 to 3.44737; 29 no crossing during fall, 0 unmeasured (5 unverified) | 0 (5 unverified) |
| `por-top-brownout-spurious` | `vdd_at_praw_b3_v` | ≤ 2.73 | 2/81: 2.34783 to 3.48184; 0 no crossing during fall, 0 unmeasured (5 unverified) | 2/81: 2.35269 to 3.48164; 0 no crossing during fall, 0 unmeasured (5 unverified) | 0 (5 unverified) |
| `por-top-brownout-spurious` | `vdd_at_praw_b6_v` | ≤ 2.73 | 61/81: 2.34907 to 3.43976; 0 no crossing during fall, 0 unmeasured (5 unverified) | 61/81: 2.35317 to 3.43981; 0 no crossing during fall, 0 unmeasured (5 unverified) | 0 (5 unverified) |
| `por-top-brownout-spurious` | `vdd_at_praw_b1_v` | ≤ 2.63 | 1/81: 2.62212 to 3.44706; 29 no crossing during fall, 0 unmeasured (5 unverified) | 1/81: 2.62067 to 3.44737; 29 no crossing during fall, 0 unmeasured (5 unverified) | 0 (5 unverified) |
| `por-top-brownout-spurious` | `vdd_at_praw_b3_v` | ≤ 2.63 | 2/81: 2.34783 to 3.48184; 0 no crossing during fall, 0 unmeasured (5 unverified) | 2/81: 2.35269 to 3.48164; 0 no crossing during fall, 0 unmeasured (5 unverified) | 0 (5 unverified) |
| `por-top-brownout-spurious` | `vdd_at_praw_b6_v` | ≤ 2.63 | 61/81: 2.34907 to 3.43976; 0 no crossing during fall, 0 unmeasured (5 unverified) | 61/81: 2.35317 to 3.43981; 0 no crossing during fall, 0 unmeasured (5 unverified) | 0 (5 unverified) |
| `por-top-glitch` | `resetn_pre_glitch_v` | ≥ 2.8 | 81/81: 2.96999 to 3.63 | 81/81: 2.96999 to 3.63 | 0 |
| `por-top-glitch` | `vdd_glitch_v` | ≤ 1 | 81/81: 0.2 to 0.2 | 81/81: 0.2 to 0.2 | 0 |
| `por-top-glitch` | `resetn_min_after_glitch_v` | ≥ 2.5 | 0/81: -2.56932e-05 to 1.56212e-09 | 0/81: -5.33528e-06 to 1.57726e-09 | 0 |
| `por-top-glitch` | `resetn_post_glitch_v` | ≥ 2.8 | 21/81: 5.76268e-10 to 3.3 | 20/81: 5.46017e-10 to 3.3 | `ff_-40c_2.97v` (2.97 → 5.46017e-10) |
| `por-top-release` | `vibias_asserted_v` | ≥ 0.3 | 81/81: 0.506965 to 0.820909 | 81/81: 0.506975 to 0.820909 | 0 |
| `por-top-release` | `resetn_asserted_mv` | ≤ 300 | 81/81: 4.54181e-07 to 1.95442e-06 | 81/81: 5.01365e-07 to 1.97992e-06 | 0 |
| `por-top-release` | `t_release_ms` | 1 to 29 | 81/81: 5.61461 to 16.9584 | 81/81: 5.614 to 16.9584 | 0 |
| `por-top-release` | `resetn_released_v` | ≥ 2.8 | 81/81: 2.96999 to 3.63 | 81/81: 2.96999 to 3.63 | 0 |
| `por-top-release` | `vref_asserted_v` | 1.14 to 1.26 | 81/81: 1.18759 to 1.21024 | 81/81: 1.18759 to 1.21024 | 0 |
| `por-top-release` | `iq_por_ua` | < 3 | 81/81: 0.656669 to 2.38469 | 81/81: 0.656638 to 2.38402 | 0 |
| `por-top-release` | `hold_startup_ms` | ≥ 1 | 81/81: 4.70012 to 16.1469 | 81/81: 4.69951 to 16.1468 | 0 |
| `por-top-ibias-sharing` | `ibias_por_asserted_na` | ≥ 220 | 70/81: 172.247 to 577.376 | 70/81: 172.248 to 577.453 | 0 |
| `por-top-ibias-sharing` | `ibias_por_released_na` | ≥ 220 | 20/81: 91.076 to 304.144 | 70/81: 172.248 to 577.453 | 0 |
| `por-top-ibias-sharing` | `vibias_asserted_v` | ≥ 0.3 | 81/81: 0.506965 to 0.820909 | 81/81: 0.506976 to 0.820909 | 0 |
| `por-top-ibias-sharing` | `vibias_released_v` | ≥ 0.3 | 81/81: 0.460264 to 0.793125 | 81/81: 0.506976 to 0.820909 | 0 |
| `por-top-ibias-sharing` | `resetn_asserted_mv` | ≤ 300 | — | 81/81: 4.88508e-07 to 1.97618e-06 | n/a |
| `por-top-ibias-sharing` | `resetn_released_v` | ≥ 2.8 | 81/81 measured: -4.9581e-08 to 4.53497e-08 | 81/81: 2.96999 to 3.63 | n/a |
| `por-top-ibias-sharing` | `dwell_released_us` | ≤ 30 | — | 81/81: 1.67 to 12.25 | n/a |
| `por-top-ibias-sharing` | `pgdg_min_1us_burst_v` | reported | not measured | 81/81 measured: 2.91737 to 3.6298 | n/a |
| `por-top-ibias-sharing` | `resetn_min_1us_burst_v` | reported | not measured | 81/81 measured: 2.96999 to 3.63 | n/a |

In the five-pad IBIAS bench, `asserted` and `released` denote sensor disabled and sensor enabled. RESETn is low at both samples. Only the three-pad bench samples an actual release and applies the 1 µs pulses.

- `por-top-vth` `20261231-042601-8f229ee` against `por-vth` `20261231-043721-179120c`, open_pdks `f6eeac7d`
- `por-top-ramp-rate` `20261231-112146-6a5e7f9` against `por-ramp-rate` `20261231-115956-5b825b4`, open_pdks `f6eeac7d`
- `por-top-brownout` `20261231-124224-2b7ab6c` against `por-brownout` `20261231-124239-2b7ab6c`, open_pdks `f6eeac7d`
- `por-top-brownout-slew` `20261231-112146-6a5e7f9` against `por-brownout-slew` `20261231-112146-6a5e7f9`, open_pdks `f6eeac7d`
- `por-top-brownout-spurious` `20261231-124245-2b7ab6c` against `por-brownout-spurious` `20261231-124252-2b7ab6c`, open_pdks `f6eeac7d`
- `por-top-glitch` `20261231-043723-179120c` against `por-glitch` `20261231-050536-179120c`, open_pdks `f6eeac7d`
- `por-top-release` `20261231-112146-6a5e7f9` against `temp-por-top-release` `20261231-112146-6a5e7f9`, open_pdks `f6eeac7d`
- `por-top-ibias-sharing` `20261231-053254-6387f91` against `por-output-chain-ibias-sharing` `20261231-061026-9f9a898`, open_pdks `f6eeac7d`

- `por-top-brownout` has unverified engine completion at `ss_-40c_2.97v`.
- `por-brownout` has unverified engine completion at `bjt_ff_-40c_2.97v`, `bjt_ss_-40c_2.97v`, `res_ff_-40c_2.97v`, `res_ss_-40c_2.97v`, `ss_-40c_2.97v`, `ss_-40c_3.30v`, `ss_27c_2.97v`, `tt_-40c_2.97v`.
- `por-top-brownout-spurious` has unverified engine completion at `res_ss_-40c_3.30v`, `res_ss_-40c_3.63v`, `ss_-40c_2.97v`, `ss_-40c_3.30v`, `ss_-40c_3.63v`.
- `por-brownout-spurious` has unverified engine completion at `res_ss_-40c_3.30v`, `res_ss_-40c_3.63v`, `ss_-40c_2.97v`, `ss_-40c_3.30v`, `ss_-40c_3.63v`.

The `por-top-brownout-spurious` rows count only crossings during the falling
edge (0.3, 1.0 and 3.0 ms). A later crossing does not pass and is counted
separately. Each reading appears twice: against the 2.73 V rising ceiling
that the bench manifest checks, and against the 2.63 V `por-vth-fall` max.
The records' own PASS/FAIL column applies neither rule.

The first `por-top-ramp-rate` record (`20261231-043721-179120c`) included
the release edge in its floor maximum. The superseding paired records
used the narrower 0.3 × VDD input gate. The new `held_max_*` and
`held_excess_*` measurements use the NAND output crossing and have
distinct names so those records cannot supply a pass for the new interval.
<!-- results:end -->

## Post-layout results

The reset-only cell has a layout, `layout/cells/por_top.gds` (#836,
[floorplan](../layout/floorplan.md#reset-only-top-cell-por_top-836), area in
[`area-por-top`](../spec/target-spec.md#area-por-top)). The seven reset-row
benches were re-run on its extracted netlist,
[`layout/postlayout/por_top.spice`](../layout/postlayout/por_top.spice), with
the same stimulus, loads and limits, at the same 81 PVT points, on open_pdks
`f6eeac7d`. What is drawn and what is tied from the schematic is in the
[extraction audit](../layout/postlayout/AUDIT.md). The one change to a bench
is a probe name: the ramp bench reads the release NAND output as `xpor__RSTB`.

The [comparison](por_top_postlayout.md) gives the record IDs of each pair, the
pass counts of every check, and every miss and lost pass with both readings.
Regenerate it with `python3 sim/por_top_postlayout_compare.py`.

**Provisional results and deltas.** The extracted ramp-rate, brownout-slew
and brownout-spurious runs at `e3ffd9f` were taken against a dirty working tree
while earlier records were uncommitted. The testbenches, extracted netlist
and layout are unchanged since that commit. No clean-tree run has replaced
these records. Use the marked rows for qualitative findings only, as described in
[the evidence policy](../sim/README.md#citing-a-taken-against-a-dirty-working-tree-record).

| Bench | Post-layout result, against the schematic record |
|---|---|
| `por-top-vth` | Every check passes at 81/81 on both. Rise 2.582 to 2.629 V, fall 2.401 to 2.446 V, hysteresis 167 to 211 mV. |
| `por-top-ramp-rate` **(provisional)** | Every check passes at 81/81 on both. Release on the 1 V/s and 10 V/s ramps 2.569 to 2.716 V. Hold at least 4.26 ms. Held-low peak 27.3 mV (23.0 mV on the schematic). The latest release time on the 100 kV/s ramp is 23.89 ms, from 16.38 ms. |
| `por-top-brownout-slew` **(provisional)** | Every check passes at 81/81 on both. Hold after recovery 4.89 to 16.67 ms. |
| `por-top-release` | Every check passes at 81/81 on both. `por-iq` 0.655 to 2.374 µA against < 3.0 µA. Cold-start hold 4.89 to 16.67 ms. |
| `por-top-brownout` (diagnostic, 1 µs edge outside the guaranteed slew) | No lost pass. `t_reassert_us` (51.6 to 52.0 µs, limit 50 µs) and the in-dip floor miss as they did on the schematic. Pad-low width 4.91 to 17.19 ms at 81 points. The schematic record's one unverified completion, `ss_-40c_2.97v`, stays not comparable. |
| `por-top-brownout-spurious` (diagnostic, **provisional**) | All **3 lost passes** against 2.73 V occurred on the 300 µs fall (`vdd_at_praw_b1_v`). `POR_RAW` asserted after the fall at two of those corners. The third had no recorded crossing. One of the late assertions also accounts for the only lost pass against 2.63 V. Early assertions decreased on all three edges. |
| `por-top-glitch` (300 ns to 0.20 V) | `resetn_min_after_glitch_v` misses at 81/81 on both. `resetn_post_glitch_v` passes at 9/81, from 20/81: **11 lost passes**. |

The 300 µs fall spans 6.6–8.8 mV/µs, faster than the
[guaranteed maximum of 2.30 mV/µs](../spec/target-spec.md#por-brownout).
Of 81 extracted corners, 12 had a late crossing and 39 had no recorded
crossing on this branch. The provisional comparison excludes five unverified
schematic completions. Among the 76 verified pairs,
[early assertions](../spec/decision-records/DR-013-por-brownout-spurious-assert.md)
(`POR_RAW` asserting above 2.73 V during the fall) decreased from 44 to 18
at 300 µs, 74 to 46 at 1 ms and 15 to 6 at 3 ms.

The [corrected spurious-crossing delta](../sim/por-top-brownout-spurious/records/20270101-035956-e3ffd9f-postlayout-delta-v2.md)
applies the 2.73 V limit to every verified reading regardless of timing.
Of the 19 extracted readings above 2.73 V on the 300 µs branch, one came
after the fall (`ss_27c_2.97v` at 626 µs). The 1 ms and 3 ms checks include
all 39 verified solves missing the 300 µs crossing. Across all 81 provisional
extracted points, 50 readings at 1 ms and 10 at 3 ms exceed 2.73 V.
The 3 ms check is `MISS -> MISS`. Of the 76 verified pairs, six exceed
the limit on both sides. The
[corrected fast-brownout delta](../sim/por-top-brownout/records/20270101-032942-e6314ac-postlayout-delta-v2.md)
uses the 80 verified pairs for differences. These deltas apply the
manifest limits. The comparison also checks the falling-edge timing window
and 2.63 V ceiling.

The lost glitch points are findings and are not fixed here. At each, `RESETn`
is still low at the sample 5.5 ms after the excursion. The schematic record
already had this check close to the release time (see
[the point that got worse](#the-point-that-got-worse)), and the other benches
measure post-layout holds 3 to 4 % longer. The glitch run itself does not
measure when `RESETn` releases, so that cause is an inference.

The deep dip still leaves the minimum 30 µs qualification open, and no
minimum-dip or glitch-depth sweep was run on the extracted netlist. The
schematic-only controls above (shallow dip, glitch depth, `IBIAS` split) have
not been repeated.

Some first submissions were refused in part by the fleet's shared vCPU budget.
Their incomplete records are committed and are not used; the comparison takes
the newest extracted record of each bench.

## Local mismatch

`sim/por-top-vth-mc` is the `por-top-vth` deck with local mismatch on. Each
draw is one `por_top` with its own `bias_core` and output chain, 5 pF on
`RESETn`, and process held at the binding point's corner. Both `POR_RAW`
edges are read on that die. The campaign attempts 1000 draws at each of the
five §2 binding points (schematic netlist, open_pdks `f6eeac7d`, seed
20261231 + binding index × 100000 + sample, run on the fleet on 2027-01-01).

- [Campaign record](../sim/por-top-vth-mc/records/20270101-223606-fb5cc6d.md). Its own
  table takes the 4258 draws on which every reading was found, whether or
  not the guards held.
- [Draw accounting](../sim/por-top-vth-mc/records/20270101-223606-fb5cc6d-draws-v2.md), derived
  from the same logs. It puts each attempted draw in one class, and its
  statistics use the valid pairs only. The numbers below are from it. It
  supersedes a [first accounting](../sim/por-top-vth-mc/records/20270101-223606-fb5cc6d-draws.md)
  that missed chatter at the two 3.63 V points.

**The three [3σ] rows are not met on `por_top`**
([DR-040](../spec/decision-records/DR-040-por-top-thresholds-not-met-under-mismatch.md)).
The limits are unchanged.

| Binding point | Attempted | Valid pairs | Missing crossing | Chatter | Timing/settling guard | Solver error | All three readings in window / attempted |
|---|---:|---:|---:|---:|---:|---:|---:|
| `vth-rise-max`, SS / −40 °C / 3.63 V | 1000 | 576 | 128 | 163 | 133 | 0 | 544/1000 |
| `vth-rise-min`, BJT FF / 125 °C / 2.97 V | 1000 | 847 | 91 | 28 | 34 | 0 | 802/1000 |
| `vth-fall-min`, RES SS / −40 °C / 3.63 V | 1000 | 655 | 178 | 94 | 73 | 0 | 620/1000 |
| `vth-fall-max`, BJT SS / 125 °C / 2.97 V | 1000 | 842 | 89 | 27 | 42 | 0 | 785/1000 |
| `hysteresis-min`, FF / 125 °C / 2.97 V | 1000 | 833 | 119 | 15 | 33 | 0 | 810/1000 |

A valid pair has both primary crossings, a second release and a second
assert that each lie on their own half-rate guard ramp, and passing
quasi-static, `VREF` settling and `POR_RAW` level checks. A second crossing
before the guard up-ramp is chatter. That ramp starts at 17.00 ms at 2.97 V
and at 22.44 ms at 3.63 V, so the manifest's fixed 16 ms limit does not
separate the two at 3.63 V, and the accounting takes the time from the
stimulus. The guard segment's own two thresholds are not part of the test.
One outside its window is a result and is counted in the record.

Statistics of the valid pairs, and the yield with both denominators:

| Binding point | Row | Mean | σ | Mean ± 3σ | In window / valid pairs | In window / attempted |
|---|---|---|---|---|---|---|
| `vth-rise-max` | `por-vth-rise` | 2.63578 V | 0.0559413 V | 2.46796 to 2.8036 V | 548/576 (95.14 %) | 548/1000 (54.80 %) |
| `vth-rise-max` | `por-vth-fall` | 2.43969 V | 0.112481 V | 2.10225 to 2.77714 V | 572/576 (99.31 %) | 572/1000 (57.20 %) |
| `vth-rise-max` | `por-hysteresis` | 196.086 mV | 102.541 mV | -111.537 to 503.709 mV | 572/576 (99.31 %) | 572/1000 (57.20 %) |
| `vth-rise-min` | `por-vth-rise` | 2.58994 V | 0.058778 V | 2.41361 to 2.76628 V | 818/847 (96.58 %) | 818/1000 (81.80 %) |
| `vth-rise-min` | `por-vth-fall` | 2.42822 V | 0.0976081 V | 2.1354 to 2.72104 V | 828/847 (97.76 %) | 828/1000 (82.80 %) |
| `vth-rise-min` | `por-hysteresis` | 161.724 mV | 88.1377 mV | -102.689 to 426.137 mV | 828/847 (97.76 %) | 828/1000 (82.80 %) |
| `vth-fall-min` | `por-vth-rise` | 2.61581 V | 0.0577333 V | 2.44261 to 2.78901 V | 628/655 (95.88 %) | 628/1000 (62.80 %) |
| `vth-fall-min` | `por-vth-fall` | 2.43294 V | 0.143157 V | 2.00347 to 2.86242 V | 647/655 (98.78 %) | 647/1000 (64.70 %) |
| `vth-fall-min` | `por-hysteresis` | 182.868 mV | 129.025 mV | -204.207 to 569.943 mV | 647/655 (98.78 %) | 647/1000 (64.70 %) |
| `vth-fall-max` | `por-vth-rise` | 2.63664 V | 0.055141 V | 2.47121 to 2.80206 V | 801/842 (95.13 %) | 801/1000 (80.10 %) |
| `vth-fall-max` | `por-vth-fall` | 2.46908 V | 0.0860586 V | 2.2109 to 2.72725 V | 826/842 (98.10 %) | 826/1000 (82.60 %) |
| `vth-fall-max` | `por-hysteresis` | 167.559 mV | 71.5438 mV | -47.0726 to 382.19 mV | 826/842 (98.10 %) | 826/1000 (82.60 %) |
| `hysteresis-min` | `por-vth-rise` | 2.6059 V | 0.0552366 V | 2.44019 to 2.77161 V | 818/833 (98.20 %) | 818/1000 (81.80 %) |
| `hysteresis-min` | `por-vth-fall` | 2.44772 V | 0.0729039 V | 2.22901 to 2.66643 V | 825/833 (99.04 %) | 825/1000 (82.50 %) |
| `hysteresis-min` | `por-hysteresis` | 158.174 mV | 56.268 mV | -10.6303 to 326.978 mV | 825/833 (99.04 %) | 825/1000 (82.50 %) |

Mean ± 3σ is outside the window for all three rows at all five points. The
accounting record lists every valid pair beyond 3σ with its seed, and the
sample index of every draw without a valid pair.

Two effects produce the result. The
[comparator-only campaign](../sim/por-threshold-mc/records/20261228-190838-71e6e28.md),
with ideal reference and bias, shows neither.

**The bias-settled flag.** 605 of the 5000 draws have no `POR_RAW` crossing.
On all of them `VREF` is up at the end of the hold (1.105 to 1.254 V) and
`POR_RAW` is at ground at full supply. The
[replay control](../sim/por-top-vth-mc/control/results.md) runs two reported
draws again with probes, each at the campaign's solver settings and at
`reltol=1e-6` with a 2 µs maximum step. Both solves agree on both draws:

- `vth-rise-max` sample 1: `BIAS_OK` stays low through the hold, so the
  comparator is held off. The settle detector's input, `NBTOP − NA`, is
  1.96 mV.
- `vth-fall-max` sample 0: `BIAS_OK` drops at 2.945 V on the falling ramp and
  `POR_RAW` follows it.

On another 279 draws `POR_RAW` does cross both ways, but at 10.9 ms it is at
ground at full supply (129, 32, 60, 30 and 28 by binding point, in the order
above). Those draws are in the chatter and timing/settling classes. `BIAS_OK`
was probed on the two replayed draws only. The flag is the likely cause on
the others and has not been measured there.

[`bias_core.md`](bias_core.md#bias_ok) gives that detector a designed input
of 2.1 to 3.6 mV. 55 valid pairs read an assert above their release
(4, 19, 8, 16 and 8 by binding point, in the order above). The accounting
record lists them by sample. Their timing and integrity checks pass, and the
hysteresis of the half-rate segment is within 70 mV of the primary one. Their
guard-segment assert threshold, `vpor_fall_guard_v`, is above the 2.63 V
limit on all 55, as the primary one is. They repeat at half the rate and are
genuine out-of-window results, so they stay in the statistics. The fall
reading reaches 2.966 to 3.624 V by binding point. The campaign deck does not
probe `BIAS_OK`, so these pairs are not attributed to the flag by measurement.

These 55 pairs set the fall and hysteresis misses at 3σ. Without them, mean ±
3σ of both rows is inside its window at all five points (fall 2.249 to
2.618 V, hysteresis 154.9 to 221.4 mV at the widest). The release row still
misses at all five, through the reference. This split is for diagnosis. The
rows are graded on every valid pair.

**The reference.** On the valid pairs the release threshold follows `VREF`:

| Binding point | `VREF` σ (mV) | Correlation r | Slope (V/V) | `vpor_rise_v` σ (mV) | Residual σ (mV) |
|---|---|---|---|---|---|
| `vth-rise-max` | 25.3115 | 0.9726 | 2.1495 | 55.9413 | 13.0193 |
| `vth-rise-min` | 26.4782 | 0.9748 | 2.1639 | 58.778 | 13.1271 |
| `vth-fall-min` | 26.0319 | 0.9703 | 2.1520 | 57.7333 | 13.9674 |
| `vth-fall-max` | 24.7866 | 0.9672 | 2.1516 | 55.141 | 14.0231 |
| `hysteresis-min` | 24.8514 | 0.9692 | 2.1543 | 55.2366 | 13.6082 |

The slope is within 1 % of the comparator's divider ratio, 2.16667. A threshold σ of 55 to
59 mV is ±165 to ±176 mV at 3σ, against a window of ±130 mV. The residual is
what the [comparator-only campaign](../sim/por-threshold-mc/records/20261228-190838-71e6e28.md)
measures with an ideal 1.2 V reference and 500 nA bias: 13.3 to 14.1 mV, all
draws inside all three windows. Those results are for the comparator alone
and are not restated for `por_top`.

`temp_por_top` uses the same `bias_core`. Its threshold rows have not been
run under mismatch with the bias core in the loop
([#971](https://github.com/2AMLogic/gf180-temp-por/issues/971)).

```sh
python3 sim/run_mc.py por-top-vth-mc --backend batch --max-in-flight 1 --wait-for-capacity 600
python3 sim/por-top-vth-mc/analyze_draws.py <record-id> --write
# a correction: add --revision N --correction "what the earlier one got wrong"
```

## Not covered

- **LEF.** The layout has no LEF abstract.
- **Mismatch after layout.** The [campaign above](#local-mismatch) uses the
  schematic netlist. No Monte Carlo has been run on the extracted `por_top`.
- **Mismatch on the other benches.** Only the threshold bench has been run
  with mismatch on. The hold, floor, brownout and glitch grids above are
  deterministic.
