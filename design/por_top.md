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
[DR-035](../spec/decision-records/DR-035-reset-only-top-cell.md).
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
Measured on the fleet on 2026-12-31: schematic netlists, open_pdks `f6eeac7d`
on both tops, 81 PVT points per bench, deterministic corners. `RESETn`
has a 5 pF load and no DC load. In these records, `por-glitch` loses
one passing corner on `por_top`. The local checks below also find a lost
floor pass on the revised 1 V/s ramp.

| Spec row | `por_top` result, 81 points | `temp_por_top`, same build | `por_top` status |
|---|---|---|---|
| `por-vth-rise` (2.47 to 2.73 V) | 2.584 to 2.630 V, 81/81 | 2.584 to 2.630 V, 81/81 | grid passes, [3σ] pending #936 |
| `por-vth-fall` (2.22 to 2.63 V) | 2.407 to 2.453 V, 81/81 | 2.405 to 2.451 V, 81/81 | grid passes, [3σ] pending #936 |
| `por-hysteresis` (100 to 250 mV) | 163 to 205 mV, 81/81 | 165 to 207 mV, 81/81 | grid passes, [3σ] pending #936 |
| `por-ramp-rate` | single release at all four slopes, 81/81 | same, 81/81 | three-pad hold and floor recorded at 81/81; five-pad record pending |
| `por-reset-valid-floor` | earlier input gate: worst ratio above 1 mV 5.99%, peak 23.0 mV | same gate: 6.05%, 23.5 mV | `por_top` full held-low interval recorded at 81/81 (peak 23.0 mV); five-pad record pending |
| `por-brownout`, 1 V dip at 2.30 mV/µs | valid-low reached, 81/81 | valid-low reached, 81/81 | deep dip only. Minimum qualifying dip pending. DR-013 early decision persists on this slew (3.15112 V on `por_top` at TT / −40 °C / 3.30 V) |
| `por-reset-pulse` (≥ 1 ms after qualification) | existing fast-edge record measures pad-low width | same timing reference | recorded startup and 2.30 mV/µs recovery holds pass 81/81 on both tops |
| `por-iq` (< 3.0 µA, DR-018) | 0.657 to 2.384 µA, 81/81 | 0.657 to 2.385 µA, 81/81 | met |

The falling-threshold row measures a quasi-static crossing. On the falling
2.30 mV/µs edge at TT / 25 °C / 3.30 V, the reset pin asserted at **3.101 V**,
471 mV above the 2.63 V upper target. The spurious-assertion bench in the
table above observes the internal comparator decision (`POR_RAW`).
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
At `ss_-40c_2.97v` it found no 0.3 V falling crossing between the start
of the dip at 20 ms and the end of the run at 55 ms. The pad-low width
is unresolved in that window on both tops. The cold-release `t_release_ms`
column likewise measures elapsed time from power-on.

### Qualified hold and floor checks

The timer starts at the **last rising crossing** of
`min(BIAS_OK, POR_RAW) − 0.5 × VDD` through zero. Both conditions of
DR-005 must hold. It stops at the **first** 1 V rising crossing of RESETn.
For regeneration both crossings are searched after the dip starts at
20 ms. The supply falls at 2.30 mV/µs to 1 V, dwells 50 µs and recovers
at the same slew. Extending the transient to 55 ms captures the release.

The earlier local ngspice 47 runs used both schematic assemblies at all 81 PVT
coordinates on open_pdks `f6eeac7d`, with a 5 pF pad load and no DC
load. The table gives the pass count and measured range for each revised
check. Hold is in ms, peak RESETn is in mV, and excess over 0.1 × VDD is
in V. These ramp runs used `trtol=1` and `chgtol=1e-18`. These local
results predate the fleet records, which are in [Every check](#every-check).

| Measurement | Limit | `temp_por_top` passes and range | `por_top` passes and range |
|---|---:|---:|---:|
| `hold_1vs_ms` | ≥ 1.0 | 81/81, 4.099 to 11.172 | 81/81, 4.099 to 11.171 |
| `hold_10vs_ms` | ≥ 1.0 | 81/81, 4.1583 to 11.778 | 81/81, 4.1574 to 11.779 |
| `hold_100kvs_ms` | ≥ 1.0 | 81/81, 4.7054 to 16.186 | 81/81, 4.7048 to 16.183 |
| `hold_1mvs_ms` | ≥ 1.0 | 81/81, 4.7094 to 16.113 | 81/81, 4.7087 to 16.113 |
| `held_max_1vs_mv` | ≤ 300.0 | 81/81, 1.358 to 23.52 | 80/81, 1.5556 to 2594.9 |
| `held_excess_1vs_v` | ≤ 1e-08 | 81/81, 0 to 2.5427e-18 | 80/81, 0 to 2.335 |
| `held_max_10vs_mv` | ≤ 300.0 | 81/81, 1.7125 to 5.9358 | 81/81, 1.7032 to 6.12 |
| `held_excess_10vs_v` | ≤ 1e-08 | 81/81, 0 to 1.5194e-18 | 81/81, 0 to 1.6007e-18 |
| `held_max_100kvs_mv` | ≤ 300.0 | 81/81, 2.5752 to 9.4719 | 81/81, 2.0327 to 9.2697 |
| `held_excess_100kvs_v` | ≤ 1e-08 | 81/81, 0 to 2.2427e-18 | 81/81, 0 to 4.1678e-18 |
| `held_max_1mvs_mv` | ≤ 300.0 | 81/81, 3.0856 to 8.7212 | 81/81, 2.0448 to 9.5991 |
| `held_excess_1mvs_v` | ≤ 1e-08 | 81/81, 0 to 2.4813e-18 | 81/81, 0 to 1.0597e-17 |
| `hold_startup_ms` | ≥ 1.0 | 81/81, 4.7001 to 16.147 | 81/81, 4.6995 to 16.147 |
| `hold_recovery_ms` | ≥ 1.0 | 81/81, 4.6997 to 16.141 | 81/81, 4.699 to 16.141 |

All 324 ramp/corner combinations returned a release NAND crossing on
each assembly. Both floor bounds passed at 324/324 on `temp_por_top`
and 323/324 on `por_top`. At the 323 passing three-pad points the largest
absolute RESETn was 22.953 mV, the largest RESETn − 0.1 × VDD was
1.06 × 10⁻¹⁷ V, and the timestep spanning the end of the interval was
15.6–96.4 ns.

At **SF / 27 °C / 3.63 V, 1 V/s**, the step spanned **65.26 µs**.
Including its far endpoint gave 2.595 V on RESETn and 2.335 V of excess.
On the same ramp and corner, the five-pad step spanned 20.23 ns. RESETn
peaked at 4.592 mV with zero excess. This is the sole corner that lost a
pass on either revised bound. The coarse three-pad step includes the
release transition, leaving the pad voltage at the NAND switch unresolved
in that grid. Two repeats on the three-pad assembly changed only the
transient error controls. Both resolve RESETn low across the switch.

| `trtol` | `chgtol` (C) | Bracketing step | RSTB/VDD before → after | Peak RESETn through far sample |
|---:|---:|---:|---:|---:|
| 1 | 1e-18 | 65.26 µs | 1.00000 → 0.000002 | 2.595 V |
| 0.5 | 1e-19 | 15.81 ns | 0.50475 → 0.49547 | 4.259 mV |
| 0.25 | 1e-19 | 12.21 ns | 0.50185 → 0.49468 | 4.301 mV |

On both finer runs the peak signed excess was zero to solver precision.
At the same SF corner the five-pad repeat with `trtol=0.5` and
`chgtol=1e-19` gave 15.81 ns, 4.256 mV and zero excess. Both assemblies
passed all four holds and both floor limits at that corner and at
TT / 27 °C / 3.30 V.

With `tran 2m 3.7`, the five-pad run stopped at a minimum timestep in the
sensor isolation resistor model at **SF / 125 °C / 2.97 V and 3.30 V**. A
200 µs maximum timestep lets the five-pad bench complete all four slopes at
all three SF / 125 °C supplies, and every check passes there. Both assemblies
also pass at SF / 27 °C / 3.63 V. On the 1 V/s ramp the five-pad and
three-pad runs bracket release in 15.73 ns and 15.71 ns respectively, with
peaks of 4.355 mV and 4.378 mV and zero signed excess. The earlier full-grid
failure stands in the table. The recorded `por_top` ramp grid passes hold
and floor at all 81 points. To
repeat the SF / 27 °C check locally:

```sh
for bench in por-ramp-rate/testbench-floor por-top-ramp-rate; do
  python3 sim/run_corners.py "$bench" --backend local --no-write \
    --corners sf --temps 27 --supply 3.63 --supply-tol 0
done
```

Each ramp has a breakpoint every 100 µV through the first millivolt.
At TT / 27 °C / 3.30 V the three-pad traces contain 85–7,129 samples
through that first millivolt, with a largest rail step of 47.70 µV.
The paired control gives the two RSTB levels bracketing each release and
recomputes the floor maxima from the traces. [Control results](../sim/por-top-ramp-rate/control/results.md)

The five-pad recovery bench has its own fixed 2.30 mV/µs stimulus.
Rebuilding the slew ladder leaves the paired dip and its measurement
windows together. Five of the six fleet records are committed. The
five-pad ramp grid (`por-ramp-rate/testbench-floor`) is still pending.
To record the grids on a worker with the submit profile and artifact
broker, run:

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

The eight blank five-pad `por-brownout` rows in these records had an
unresolved crossing. A missing reading contributes no pass. The current
harness retains independent readings returned by the fleet for the same
transient, so a missing crossing affects only the checks that require it.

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

"Passes there, not here" counts points, using the same limits on both sides.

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
| `por-top-ramp-rate` | `vddrel_1vs_v` | 2.47 to 3.7 | 81/81: 2.57229 to 2.61842 | 81/81: 2.57249 to 2.61842 | 0 |
| `por-top-ramp-rate` | `vddrel_10vs_v` | 2.47 to 3.7 | 81/81: 2.62612 to 2.71359 | 81/81: 2.62612 to 2.71358 | 0 |
| `por-top-ramp-rate` | `vddrel_100kvs_v` | 2.47 to 3.7 | 81/81: 2.97 to 3.63 | 81/81: 2.97 to 3.63 | 0 |
| `por-top-ramp-rate` | `vddrel_1mvs_v` | 2.47 to 3.7 | 81/81: 2.97 to 3.63 | 81/81: 2.97 to 3.63 | 0 |
| `por-top-ramp-rate` | `chatter_1vs_us` | -0.001 to 0.001 | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 |
| `por-top-ramp-rate` | `chatter_10vs_us` | -0.001 to 0.001 | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 |
| `por-top-ramp-rate` | `chatter_100kvs_us` | -0.001 to 0.001 | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 |
| `por-top-ramp-rate` | `chatter_1mvs_us` | -0.001 to 0.001 | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 |
| `por-top-ramp-rate` | `resetn_at_1v_1vs_mv` | ≤ 300 | 81/81: 6.72846e-07 to 4.34118e-06 | 81/81: 6.63471e-07 to 4.3165e-06 | 0 |
| `por-top-ramp-rate` | `resetn_at_2v_1vs_mv` | ≤ 300 | 81/81: 4.61744e-07 to 1.88832e-06 | 81/81: 4.58387e-07 to 1.88247e-06 | 0 |
| `por-top-ramp-rate` | `resetn_at_1v_10vs_mv` | ≤ 300 | 81/81: 9.51469e-07 to 5.07037e-06 | 81/81: 8.57582e-07 to 4.81971e-06 | 0 |
| `por-top-ramp-rate` | `resetn_at_2v_10vs_mv` | ≤ 300 | 81/81: 5.62193e-07 to 2.06339e-06 | 81/81: 5.28614e-07 to 2.00486e-06 | 0 |
| `por-top-ramp-rate` | `resetn_at_1v_100kvs_mv` | ≤ 300 | 81/81: 0.0031045 to 0.0108058 | 81/81: 0.00209087 to 0.00569634 | 0 |
| `por-top-ramp-rate` | `resetn_at_2v_100kvs_mv` | ≤ 300 | 81/81: 0.00110321 to 0.00240961 | 81/81: 0.000760836 to 0.00168276 | 0 |
| `por-top-ramp-rate` | `resetn_at_1v_1mvs_mv` | ≤ 300 | 81/81: 0.0313626 to 3.81787 | 81/81: 0.0216356 to 2.26842 | 0 |
| `por-top-ramp-rate` | `resetn_at_2v_1mvs_mv` | ≤ 300 | 81/81: 0.0110365 to 0.0242066 | 81/81: 0.00760832 to 0.0168353 | 0 |
| `por-top-ramp-rate` | `t_release_1vs_ms` | 1 to 3600 | 81/81: 2572.29 to 2618.42 | 81/81: 2572.49 to 2618.42 | 0 |
| `por-top-ramp-rate` | `t_release_10vs_ms` | 1 to 3600 | 81/81: 262.612 to 271.359 | 81/81: 262.612 to 271.358 | 0 |
| `por-top-ramp-rate` | `t_release_100kvs_ms` | 1 to 3600 | 81/81: 4.74171 to 16.3772 | 81/81: 4.74027 to 16.3751 | 0 |
| `por-top-ramp-rate` | `t_release_1mvs_ms` | 1 to 3600 | 81/81: 4.74931 to 27.2742 | 81/81: 4.74772 to 27.3926 | 0 |
| `por-top-ramp-rate` | `hold_1vs_ms` | ≥ 1 | not measured | 81/81: 4.099 to 11.17 | n/a |
| `por-top-ramp-rate` | `hold_10vs_ms` | ≥ 1 | not measured | 81/81: 4.1573 to 11.7776 | n/a |
| `por-top-ramp-rate` | `hold_100kvs_ms` | ≥ 1 | not measured | 81/81: 4.70463 to 16.1851 | n/a |
| `por-top-ramp-rate` | `hold_1mvs_ms` | ≥ 1 | not measured | 81/81: 4.70854 to 16.1121 | n/a |
| `por-top-ramp-rate` | `held_max_1vs_mv` | ≤ 300 | not measured | 81/81: 1.35096 to 22.9546 | n/a |
| `por-top-ramp-rate` | `held_excess_1vs_v` | ≤ 1e-08 | not measured | 81/81: -0 to 5.13928e-18 | n/a |
| `por-top-ramp-rate` | `held_max_10vs_mv` | ≤ 300 | not measured | 81/81: 1.53733 to 5.8288 | n/a |
| `por-top-ramp-rate` | `held_excess_10vs_v` | ≤ 1e-08 | not measured | 81/81: -0 to 1.60068e-18 | n/a |
| `por-top-ramp-rate` | `held_max_100kvs_mv` | ≤ 300 | not measured | 81/81: 1.91035 to 9.18902 | n/a |
| `por-top-ramp-rate` | `held_excess_100kvs_v` | ≤ 1e-08 | not measured | 81/81: -0 to 4.16777e-18 | n/a |
| `por-top-ramp-rate` | `held_max_1mvs_mv` | ≤ 300 | not measured | 81/81: 2.04502 to 9.18711 | n/a |
| `por-top-ramp-rate` | `held_excess_1mvs_v` | ≤ 1e-08 | not measured | 81/81: -0 to 1.05969e-17 | n/a |
| `por-top-brownout` | `resetn_pre_dip_v` | ≥ 2.8 | 73/81: 2.96999 to 3.63 | 80/81: 2.96999 to 3.63 | 0 |
| `por-top-brownout` | `vdd_dip_v` | ≤ 1.05 | 73/81: 1 to 1 | 80/81: 1 to 1 | 0 |
| `por-top-brownout` | `t_reassert_us` | 0 to 50 | 0/81: 52.01 to 66.15 | 0/81: 52.01 to 61.09 | 0 |
| `por-top-brownout` | `t_pulse_regen_ms` | ≥ 1 | 73/81: 4.7387 to 16.2392 | 80/81: 4.74187 to 16.2848 | 0 |
| `por-top-brownout` | `resetn_floor_in_dip_mv` | ≤ 100 | 0/81: 999.96 to 1000 | 0/81: 999.96 to 1000 | 0 |
| `por-top-brownout` | `release_chatter_us` | -0.01 to 0.01 | 73/81: 0 to 0 | 80/81: 0 to 0 | 0 |
| `por-top-brownout` | `resetn_final_v` | ≥ 2.8 | 73/81: 2.96999 to 3.63 | 80/81: 2.96999 to 3.63 | 0 |
| `por-top-brownout-slew` | `resetn_pre_dip_v` | ≥ 2.8 | 81/81: 2.96999 to 3.63 | 81/81: 2.96999 to 3.63 | 0 |
| `por-top-brownout-slew` | `vdd_dip_v` | ≤ 1.05 | 81/81: 1 to 1 | 81/81: 1 to 1 | 0 |
| `por-top-brownout-slew` | `bias_ok_ratio_min_in_dip` | ≤ 0.5 | 81/81: -2.73741e-05 to -2.97948e-07 | 81/81: -2.76998e-05 to -3.7309e-08 | 0 |
| `por-top-brownout-slew` | `resetn_ratio_min_in_dip` | ≤ 0.1 | 81/81: -7.92278e-07 to -3.63062e-07 | 81/81: -8.86658e-07 to -4.94693e-07 | 0 |
| `por-top-brownout-slew` | `resetn_ratio_min_overall` | ≤ 0.15 | 81/81: -7.92278e-07 to -3.63062e-07 | 81/81: -8.86658e-07 to -4.94693e-07 | 0 |
| `por-top-brownout-slew` | `hold_recovery_ms` | ≥ 1 | 81/81: 4.69974 to 16.1412 | 81/81: 4.69902 to 16.1412 | 0 |
| `por-top-brownout-spurious` | `vdd_at_praw_b1_v` | ≤ 2.73 | 3/81: 2.62212 to 3.44706; 29 no crossing during fall, 5 unmeasured | 3/81: 2.62067 to 3.44737; 29 no crossing during fall, 5 unmeasured | 0 |
| `por-top-brownout-spurious` | `vdd_at_praw_b3_v` | ≤ 2.73 | 2/81: 2.34783 to 3.48184; 0 no crossing during fall, 5 unmeasured | 2/81: 2.35269 to 3.48164; 0 no crossing during fall, 5 unmeasured | 0 |
| `por-top-brownout-spurious` | `vdd_at_praw_b6_v` | ≤ 2.73 | 61/81: 2.34907 to 3.43976; 0 no crossing during fall, 5 unmeasured | 61/81: 2.35317 to 3.43981; 0 no crossing during fall, 5 unmeasured | 0 |
| `por-top-brownout-spurious` | `vdd_at_praw_b1_v` | ≤ 2.63 | 1/81: 2.62212 to 3.44706; 29 no crossing during fall, 5 unmeasured | 1/81: 2.62067 to 3.44737; 29 no crossing during fall, 5 unmeasured | 0 |
| `por-top-brownout-spurious` | `vdd_at_praw_b3_v` | ≤ 2.63 | 2/81: 2.34783 to 3.48184; 0 no crossing during fall, 5 unmeasured | 2/81: 2.35269 to 3.48164; 0 no crossing during fall, 5 unmeasured | 0 |
| `por-top-brownout-spurious` | `vdd_at_praw_b6_v` | ≤ 2.63 | 61/81: 2.34907 to 3.43976; 0 no crossing during fall, 5 unmeasured | 61/81: 2.35317 to 3.43981; 0 no crossing during fall, 5 unmeasured | 0 |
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
- `por-top-ramp-rate` `20261231-112146-6a5e7f9` against `por-ramp-rate` `20261231-060110-4f3473c`, open_pdks `f6eeac7d`
- `por-top-brownout` `20261231-043722-179120c` against `por-brownout` `20261231-050537-179120c`, open_pdks `f6eeac7d`
- `por-top-brownout-slew` `20261231-112146-6a5e7f9` against `por-brownout-slew` `20261231-112146-6a5e7f9`, open_pdks `f6eeac7d`
- `por-top-brownout-spurious` `20261231-043722-179120c` against `por-brownout-spurious` `20261231-050538-179120c`, open_pdks `f6eeac7d`
- `por-top-glitch` `20261231-043723-179120c` against `por-glitch` `20261231-050536-179120c`, open_pdks `f6eeac7d`
- `por-top-release` `20261231-112146-6a5e7f9` against `temp-por-top-release` `20261231-112146-6a5e7f9`, open_pdks `f6eeac7d`
- `por-top-ibias-sharing` `20261231-053254-6387f91` against `por-output-chain-ibias-sharing` `20261231-061026-9f9a898`, open_pdks `f6eeac7d`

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

## Not covered

- **Layout.** There is none, so there is no area, LVS or post-layout result
  (#836).
- **Mismatch.** `por-top-vth` has `sw_stat_mismatch=0`. The
  [comparator campaign](../sim/por-threshold-mc/testbench/tb.json) uses
  ideal bias sources. [#936](https://github.com/2AMLogic/gf180-temp-por/issues/936)
  owns the [assembled Monte Carlo bench](../sim/por-top-vth-mc/testbench/tb.json)
  at the five §2 binding points. It uses one `por_top` per draw and the
  same ramp, crossing guards and limits as `por-top-vth`. The local
  two-draw debug run identified a missing crossing and an extra transition
  on separate draws. The [3σ] verdict awaits the full campaign.
