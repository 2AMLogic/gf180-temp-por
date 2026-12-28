# DR-034: A 2.80 V supply monitor is refused for wave 1 — its trip window is unverified at every fall rate, and the request gives no clearing level or fall rate

- **Status**: proposed
- **Date**: 2026-12-23
- **Decided by**: Loom Builder agent, issue #837
- **Changes**: nothing in [`spec/target-spec.md`](../target-spec.md).

## Context

Issue #834 (item 2) asks for a second comparator output that flags a falling
supply between 2.67 V and 2.93 V, nominally 2.80 V, with an enable. That is
above the highest reset assert level (2.63 V) and below the lowest supply
(2.97 V). #834 says a recorded refusal is acceptable.
[`por-brownout`](../target-spec.md#por-brownout) already says there is no
dedicated brownout detector in wave 1, so either answer needs a record. This
one refuses.

**No monitor has been designed or simulated.** Every measurement below is of
the existing reset comparator, and every statement about a monitor is an
extrapolation from it. The figures are read from committed records at
`d9b5905` (2026-12-23), and no simulation was run. Items marked *estimate* are
arithmetic on those records.

### Working assumptions

The integrator was asked for the clearing level and the fall rate on #834 on
2026-12-23 and had not answered when this was filed. This record assumes:

- the flag must clear by 2.97 V, the lowest supply, as the supply recovers;
- the trip may fall anywhere in 2.67–2.93 V;
- no maximum fall rate. None was specified, so the window is treated as
  required at any rate, and none is chosen here on the integrator's behalf.

### Which records describe the present design

| record | netlist | what it can support |
|---|---|---|
| [`20260802-122414-3c3e728`](../../sim/por-brownout-spurious/records/20260802-122414-3c3e728.md), early trips | schematic, from a dirty tree, before `XMRLK` was added to `por_output_chain` | **historical**: the only early-trip run with a reading at all 81 points on the 1 ms and 3 ms edges |
| [`20260811-071019-9aaf2b8`](../../sim/por-brownout-spurious/records/20260811-071019-9aaf2b8.md), early trips | extracted, with `XMRLK`, 238 devices, earlier PDK pin | **historical**; 30 of 81 points have no reading on those two edges |
| [`20261214-183042-2fb9a79`](../../sim/por-brownout-spurious/records/20261214-183042-2fb9a79.md), early trips | extracted, all 239 devices of the present schematic, current PDK pin | the latest run; 39 of 81 points have no reading |
| [`20261214-184457-f608aa5`](../../sim/por-vth/records/20261214-184457-f608aa5.md), reset threshold | the same extraction and PDK pin | the latest run, 81 of 81 points |

Both December records predate the layout trim of 2026-12-20 (`d865fa6f`),
which changed wiring parasitics in `bias_core` and `por_output_chain` but not
the 239-device count. Neither bench has been re-run on the extraction
committed now.

### What the evidence says, point by point

**1. The static window looks reachable. This is a feasibility estimate.**
[`por-vth-fall`](../target-spec.md#por-vth-fall) carries two separate ranges
for the reset comparator: 2.387–2.451 V over the deterministic corner grid,
and 2.400–2.481 V for mean ± 3σ of local mismatch at five binding points.
*Estimate*: scaled by 2.80/2.42 (2.42 V is the `tt`/27 °C/3.30 V reading), the
two together would span about 2.76–2.87 V, inside 2.67–2.93 V. That assumes
the spread scales with the divider ratio. It also keeps the reset
comparator's hysteresis, which the monitor cannot (point 2).

**2. The request gives no clearing level, and the reset comparator's
hysteresis does not meet the assumed one.** At each corner the hysteresis has
to satisfy H ≤ 2.97 V − V_trip: 40 mV for a trip at 2.93 V, about 100 mV at
2.87 V and 170 mV at 2.80 V. A uniform 40 mV budget is therefore sufficient
anywhere in the window, but not necessary for a monitor with a tighter trip
spread. The reset comparator's static hysteresis is 143.3 mV
([DR-021](DR-021-por-hysteresis-quasi-static-scope.md)). *Estimate*, from the
two-state algebra in
[`design/por_comparator.md`](../../design/por_comparator.md): raising `RTOP`
for a 2.80 V trip with `RBOT` and `RHYS` unchanged gives
V_hys = 1.6 V · `RHYS`/`RBOT` = 183 mV, which clears at about 2.98 V. A copy
misses the assumed clearing level even with its trip exactly at 2.80 V. The
monitor needs a smaller `RHYS` than today's 1.19 MΩ, down to about 0.26 MΩ for
the uniform 40 mV budget, and it would have to be measured as its own circuit.
Whether ripple near the trip re-triggers the flag depends on the ripple's
excursion against that hysteresis, and neither is specified. The clearing
level is the integrator's to give.

**3. The monitor's window is unverified at every fall rate. This is the
decisive point.** A supply monitor exists to judge a falling rail. Nothing
has measured a monitor on one, and the nearest evidence, the reset
comparator, holds its own threshold on slow falls and is known to trip early
on faster ones
([DR-013](DR-013-por-brownout-spurious-assert.md)).

*Slow falls, reset comparator.* The latest threshold run passes 81/81 against
the reset's own 2.22–2.63 V limits, not against 2.67–2.93 V. It measures the
trip at 2.403–2.451 V at 0.2425 mV/µs and at 2.417–2.461 V on its guard ramp
at half that rate. The trip falls as the rate rises: in an earlier control at
`ss`/−40 °C/3.63 V it is 2.449, 2.412 and 2.388 V at 0.013, 0.24 and
0.41 mV/µs
([`sim/por-vth/control/results.md`](../../sim/por-vth/control/results.md)).

*Faster falls, reset comparator.* The brownout bench takes every supply down
to 1.0 V in a fixed time, so each edge duration covers three fall rates, one
per supply. Corners where `POR_RAW` asserts above 2.73 V, out of those with a
reading:

| record | fall to 1.0 V in | from 2.97 V | from 3.30 V (nominal) | from 3.63 V | all |
|---|---|---:|---:|---:|---:|
| historical schematic | 0.3 ms | 17 of 26 at 6.57 mV/µs | 17 of 25 at 7.67 | 11 of 25 at 8.77 | 45 of 76 |
| historical schematic | 1 ms | 25 of 27 at 1.97 mV/µs | 27 of 27 at 2.30 | 27 of 27 at 2.63 | **79 of 81** |
| historical schematic | 3 ms | 2 of 27 at 0.657 mV/µs | 8 of 27 at 0.767 | 10 of 27 at 0.877 | **20 of 81** |
| historical extracted | 0.3 ms | 1 of 11 at 6.57 mV/µs | 7 of 8 at 7.67 | 5 of 6 at 8.77 | 13 of 25 |
| historical extracted | 1 ms | 0 of 17 at 1.97 mV/µs | 16 of 17 at 2.30 | 17 of 17 at 2.63 | 33 of 51 |
| historical extracted | 3 ms | 0 of 17 at 0.657 mV/µs | 1 of 17 at 0.767 | 6 of 17 at 0.877 | 7 of 51 |
| latest extracted | 0.3 ms | 2 of 19 at 6.57 mV/µs | 10 of 12 at 7.67 | 8 of 11 at 8.77 | 20 of 42 |
| latest extracted | 1 ms | 0 of 19 at 1.97 mV/µs | 4 of 12 at 2.30 | 9 of 11 at 2.63 | 13 of 42 |
| latest extracted | 3 ms | 0 of 19 at 0.657 mV/µs | 0 of 12 at 0.767 | 0 of 11 at 0.877 | 0 of 42 |

- **The schematic totals are 45, 79 and 20**, not the 45, 74 and 15 in DR-013:
  the five `−40 °C` points marked ERROR for the 0.3 ms edge have valid
  readings on the other two, both above 2.73 V.
- **The latest run's zeros do not clear the 3 ms edge.** It is missing every
  `−40 °C` point except `ff` at 2.97 V, and thirteen at 27 °C. None of the 20
  corners that tripped early on that edge in the schematic record has a
  reading in it. The earlier extracted run does read some of them, and seven
  of the 20 trip early there too.
- **The slowest fall with a recorded early trip is 0.657 mV/µs**, in the
  schematic record: 2.818 V at `ss`/−40 °C/2.97 V and 2.776 V at
  `res_ss`/−40 °C/2.97 V. On an extracted netlist it is 0.767 mV/µs. These are
  measured points, not an onset. In this bench supply and rate change
  together, so the counts cannot separate them.
- **Coverage is missing, not clean, between the two benches.** The full grid
  of corners and supplies is read only at 0.2425 mV/µs and half that. An
  earlier threshold run at a fixed ramp time
  ([`20260801-233802-32fbaa0`](../../sim/por-vth/records/20260801-233802-32fbaa0.md))
  reads 0.325 and 0.4075 mV/µs at one supply each. Neither bench has a grid
  reading between 0.4075 and 0.657 mV/µs.
- **The mechanism is unidentified.** In the schematic record the trip follows
  the rail, about 160 mV below it on the 1 ms edge at `tt`/27 °C.
  [DR-025](DR-025-bias-core-ramp-feedthrough-grid-and-dr013-recheck.md)
  explains most of the `VREF` sag but not why the trip comes early.

A 3.3 V rail that collapses in 1–10 ms falls at 0.33–3.3 mV/µs (*arithmetic*),
which spans both the missing coverage and the rates with early trips. A
monitor that inherited the early trip could flag well above 2.93 V: the reset
comparator crossed at 3.139 V on the 1 ms edge at `tt`/27 °C/3.30 V in the
schematic record. That crossing is at `POR_RAW`, ahead of the deglitch
filter, so it gives neither the time of a monitor's flag nor that of
`RESETn`. **How much warning a flag would give before reset is therefore open.**
It needs both crossings measured on the same dip.

**4. Current: the enabled estimate has headroom, but the enable would not
remove most of the draw.**

- *Enabled, estimate.* [`por-iq`](../target-spec.md#por-iq) is 2.385 µA at its
  binding corner against 3.0 µA. Adding a second comparator at the existing
  one's 292 nA gives about 2.68 µA, 11 % margin. The monitor is not needed for
  the reset decision, so under
  [§5](../target-spec.md#5-quiescent-current-accounting-amendment-a7) it would
  be an incremental row, and [`iq-total`](../target-spec.md#iq-total) would be
  re-checked: 18.29 + 0.29 = 18.58 µA against 21 µA. The monitor's own draw
  depends on its divider and has not been measured.
- *Disabled.* The sense divider sits straight across the rail, and the enable
  does not switch it. At `ff`/125 °C/3.63 V it is about 235 nA of the 292 nA
  ([current breakdown](../../design/por_comparator.md#iq-budget)). Disabling
  the existing comparator leaves 247 nA: 747 nA measured with `BIAS_OK` low,
  less the 500 nA bias the bench supplies
  ([`20261205-100529-2de05f7`](../../sim/por-comparator-designer-check/records/20261205-100529-2de05f7.md)).
  The divider then draws slightly more than when enabled, because the disabled
  state shorts out `RHYS`. At that corner a monitor built the same way
  would save only about 45 nA when switched off. *Estimate*: re-ratioed for 2.80 V, its divider
  would still draw roughly 0.2 µA.
- *What that means for #834*, which wants the monitor off in low-power states:
  the divider needs its own switch, whose resistance and leakage then enter
  the trip accuracy. The request gives no off-state current limit. The enable
  could not reuse the existing `BIAS_OK` gating either, because `XMDIB` clamps
  the shared `IBIAS` pin to `VSS` while it is off
  ([DR-010](DR-010-shared-ibias-disabled-consumer-contract.md)).

**5. A third `IBIAS` consumer would erode the five-pad block's dwell
reserve.** Another mirror input takes current from `por_output_chain`, as
`temp_core` does ([DR-024](DR-024-por-output-chain-real-ibias-delivery.md)). At
`ss`/−40 °C/2.97 V on the schematic netlist the core delivers 297 nA:
`por_comparator` takes 125 nA and `por_output_chain` 172 nA with reset
asserted; with reset released `temp_core` takes 143 nA and the other two
halve, to 64 and 91 nA
([`20260811-142426-a9cdd7f`](../../sim/por-output-chain-ibias-sharing/records/20260811-142426-a9cdd7f.md)).
*Estimate*, assuming the mirrors share in proportion and the deglitch dwell
goes as 1/`IBIAS` (the measured dwell ratio is 4.95× against a 5.49× current
ratio,
[`dwell_results.md`](../../sim/por-output-chain-deglitch/control/dwell_results.md)):
one more input the size of the comparator's leaves `por_output_chain` about
75 nA, and the slowest crossing goes from 23.1 µs to about 28 µs. That still
fits inside the ratified `T_dip,min` of 30 µs, but with about 7 % to spare.
The reserve at risk is the 10 % in the rule that set the value
([DR-027](DR-027-por-brownout-tdip-recost.md) §3: the smallest multiple of
5 µs at least 1.10× the slowest crossing), which would now give 35 µs.

In the reset-only cell (#835), which has no `temp_core`, the same arithmetic
gives a share of about 121 nA, higher than today's 91 nA worst case. That is
why it would be the better home if the request returns, but the margin there is
unproven until the monitor's enabled load is measured in that cell.

**6. Area fit is unverified.** `por_comparator`'s cell box is 0.074 mm². That
is a cell size, not a placement: the block already measures 0.575 mm² against
a 0.05 mm² budget
([DR-033](DR-033-compact-floorplan-and-lease-whitespace.md)), and no floorplan
has been tried with a second comparator in either top cell.

**The spec's standing position points the same way.**
[`por-brownout`](../target-spec.md#por-brownout) carries "no dedicated
brownout detector in wave 1", and
[DR-027](DR-027-por-brownout-tdip-recost.md) §7, ratified by the operator,
describes the block as a best-effort brownout re-assert and says an
integrator requiring fast brownout detection adds a dedicated supervisor. A
2.80 V supply monitor is a brownout detector.

## Decision

1. **Refused.** This block does not take the 2.80 V supply monitor in wave 1.
   `spec/target-spec.md` gains no row, and no existing row changes its
   value, bound or status.
2. **The reasons, in order of weight:**
   - The monitor's defining behaviour, tripping at 2.67–2.93 V on a falling
     supply, is unverified at every fall rate. The slow-fall results are the
     reset comparator's, against its own 2.22–2.63 V limits, and that
     comparator has tripped early on faster falls for an unidentified reason.
   - The request gives neither the clearing level that sets the hysteresis nor
     the maximum fall rate over which the window must hold. On the working
     assumption that the flag clears by 2.97 V, a copy of the reset comparator
     does not qualify, so the monitor would be a new circuit.
   - In the five-pad block a third `IBIAS` consumer would, by estimate, use up
     part of the 10 % dwell reserve behind `T_dip,min` = 30 µs.
   - Accepting would overturn the spec's standing "no dedicated brownout
     detector" value on the strength of a scaling estimate.
3. **Enabled current, area and the static window do not decide it.** By
   estimate the first and the last have room. Area fit is unverified. The
   current left with the enable off is an open requirement, not a pass.
4. **The reason is posted on #834**, so the integrator can record a separate
   design.

## Alternatives considered

- **Accept, with provisional rows and stated assumptions** (the issue allows
  it) — not chosen. It would put five assumed values into a ratified spec
  (the clearing level, the fall rate, the enable polarity, and the output
  state and current when off), each the integrator's to give, for a circuit
  that differs from the one measured. Wrong assumptions would need a
  second record to remove the rows, and a circuit issue would be started on
  parameters nobody had confirmed.
- **Accept for the reset-only cell only** — not chosen now. Its `IBIAS`
  estimate is favourable, so it is the better home if the request returns,
  but the early trip and the missing parameters are the same there.
- **Accept into the five-pad `temp_por_top`** — not chosen: the dwell reserve
  behind `T_dip,min` above.
- **Park until the integrator answers** — not chosen. #834 says a refusal is
  acceptable, and a refusal that states the conditions for acceptance lets
  the integrator proceed now.

## Consequences

- No spec change, no new testbench, no change to any reset row's evidence.
  The `signoff/` inventories do not move, because the spec file is untouched.
- The integrator records a separate design for the supply monitor, or asks
  again.
- **What would change the answer.** A later record can accept the monitor
  into the reset-only cell once:
  1. the integrator states the clearing level, the maximum fall rate and the
     off-state current limit on #834;
  2. the early trip of DR-013 is root-caused and shown not to displace a
     low-hysteresis comparator at that fall rate, or is fixed;
  3. #835's schematic exists, so the `IBIAS` effect is measured rather than
     estimated.

  The trip and clearing levels would then be measured on the monitor itself,
  at the stated fall rate, not scaled from the reset comparator.
- **The early trip stays open and unowned.** DR-013 called for a root-cause
  issue; #61 closed on the confirming record and #208 on the narrowing, and
  no open issue carries it. It also costs the reset its own trip level on
  the falls a supply collapse produces. It is named here, not filed from
  this issue.
