# DR-034: A 2.80 V supply monitor is refused for wave 1 — its trip window is supported only on slow falls, and the request gives no clearing level or fall rate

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

Everything below is read from committed records at `d9b5905` (2026-12-23).
No simulation was run. Items marked *estimate* are arithmetic on those
records.

### What the evidence says, point by point

**1. The static window is reachable, but by scaling a different circuit.**
[`por-vth-fall`](../target-spec.md#por-vth-fall) spans 2.387–2.481 V about
2.434 V, ±1.9 %. Scaled to 2.80 V that is about 2.75–2.85 V inside a
2.67–2.93 V window. The scaled comparator keeps the reset comparator's
hysteresis, and the monitor cannot (point 2), so this estimate does not
describe the monitor.

**2. The request gives no clearing level, and its own numbers force a new
comparator.** If the flag may trip as high as 2.93 V and must clear by
2.97 V, the hysteresis has to stay under 40 mV. The reset comparator's
static hysteresis is 143.3 mV
([DR-021](DR-021-por-hysteresis-quasi-static-scope.md)). *Estimate*, from the
two-state algebra in
[`design/por_comparator.md`](../../design/por_comparator.md): a divider
re-ratioed for a 2.80 V trip with `RHYS` unchanged (1.19 MΩ) has
V_hys = 1.6 · RHYS/RBOT and clears at about 2.98 V, above the bottom of the
supply range. Forty millivolts needs `RHYS` near 0.26 MΩ, 4.6× smaller than
today's. The monitor is therefore a different comparator from the reset one:
at most 40 mV of hysteresis against 143 mV, and a fifth of the hysteresis
resistor. The reset comparator's measured spread does not transfer to it.
Under 40 mV of hysteresis the flag will also follow rail ripple near 2.80 V,
and this block has no filter to offer it. The clearing level is the
integrator's to give. They were asked for it, and for the fall rate, on #834
on 2026-12-23 and had not answered when this was filed.

**3. On a falling rail the evidence supports the window only up to
0.24 mV/µs. This is the decisive point.** A supply monitor exists to judge a
falling rail, and the block's only comparator is known to trip early on one
([DR-013](DR-013-por-brownout-spurious-assert.md)). `POR_RAW` asserts above
2.73 V at these counts, recounted from the two records:

| netlist, record | 7.67 mV/µs | 2.30 mV/µs | 0.77 mV/µs |
|---|---:|---:|---:|
| schematic, [`20260802-122414-3c3e728`](../../sim/por-brownout-spurious/records/20260802-122414-3c3e728.md) | 45 of 76 with a reading | **79 of 81** | **20 of 81** |
| extracted, [`20261214-183042-2fb9a79`](../../sim/por-brownout-spurious/records/20261214-183042-2fb9a79.md) | 20 of 42 | 13 of 42 | 0 of 42 |

The schematic counts are 45, 79 and 20, not the 45, 74 and 15 in DR-013: the
five `−40 °C` points marked ERROR for the fastest branch have valid readings
on the other two, both above 2.73 V. The extracted record is not a fix. It
has 39 of 81 points in error: every `−40 °C` point except `ff` at 2.97 V, and
thirteen at 27 °C.

- **The assert level follows the rail**, about 160 mV below it at 2.30 mV/µs
  (DR-013), and the mechanism is unidentified.
  [DR-025](DR-025-bias-core-ramp-feedthrough-grid-and-dr013-recheck.md)
  explains most of the `VREF` sag but not why the trip comes early.
- **Slow falls move the trip the other way.** At `ss`/−40 °C/3.63 V on the
  extracted netlist the reset comparator trips at 2.449 V at 0.013 mV/µs,
  2.412 V at 0.24 mV/µs and 2.388 V at 0.41 mV/µs
  ([`sim/por-vth/control/results.md`](../../sim/por-vth/control/results.md)).
- **The full grid is covered only at 0.24 mV/µs**, where the threshold bench
  passes 81/81 on both netlists
  ([`20260811-125410-c8a41a4`](../../sim/por-vth/records/20260811-125410-c8a41a4.md),
  [`20260811-131325-c23be4a`](../../sim/por-vth/records/20260811-131325-c23be4a.md)).
  Nothing covers 0.41–0.77 mV/µs.

The only falling-slew row this evidence supports is therefore ≤ 0.24 mV/µs,
about a tenth of the reset's own 2.30 mV/µs envelope. A 3.3 V rail that
collapses in 1–10 ms falls at 0.33–3.3 mV/µs (*arithmetic*), inside the
unmeasured gap and the early-trip band. In that band the scaled window does
not hold: at 2.30 mV/µs the reset comparator trips about 160 mV into the
fall, near 3.14 V from a 3.30 V supply. A monitor that inherited this
behaviour would flag at that level, not at 2.80 V, and would give no advance
warning over the reset.

**4. Current fits.** [`por-iq`](../target-spec.md#por-iq) is 2.385 µA at its
binding corner against 3.0 µA. A second comparator at 292 nA gives about
2.68 µA, 11 % margin. The monitor is not needed for the reset decision, so
under [§5](../target-spec.md#5-quiescent-current-accounting-amendment-a7) it
would be an incremental row, and [`iq-total`](../target-spec.md#iq-total)
would be re-checked: 18.29 + 0.29 = 18.58 µA against 21 µA. Not a reason to
refuse.

**5. A third `IBIAS` consumer costs the five-pad block a ratified margin.**
Another mirror input takes current from `por_output_chain`, as `temp_core`
does ([DR-024](DR-024-por-output-chain-real-ibias-delivery.md)). At
`ss`/−40 °C/2.97 V on the schematic netlist the core delivers 297 nA:
`por_comparator` takes 125 nA and `por_output_chain` 172 nA with reset
asserted; with reset released `temp_core` takes 143 nA and the other two
halve, to 64 and 91 nA
([`20260811-142426-a9cdd7f`](../../sim/por-output-chain-ibias-sharing/records/20260811-142426-a9cdd7f.md)).
*Estimate*: one more input the size of the comparator's drops the node until
the shares sum to the same 297 nA, which leaves `por_output_chain` about
75 nA in the five-pad block. The deglitch dwell scales as 1/`IBIAS` (the
measured dwell ratio is 4.95× against a 5.49× current ratio,
[`dwell_results.md`](../../sim/por-output-chain-deglitch/control/dwell_results.md)),
so the slowest crossing goes from 23.1 µs to about 28 µs, and the rule that
set `T_dip,min` (the smallest multiple of 5 µs at least 1.10× the slowest
crossing) would now give 35 µs. In the reset-only cell (#835), which has no
`temp_core`, the share would be about 121 nA, higher than today's 91 nA
worst case, so `T_dip,min` would keep its margin. That is where a monitor
would belong if the request returns.

**6. Area is not a reason.** `por_comparator` is 0.074 mm².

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
   - The monitor's defining behaviour, its trip level on a falling supply, is
     supported on the full grid only up to 0.24 mV/µs, because the comparator
     it would copy trips early from 0.77 mV/µs for an unidentified reason.
   - The request gives neither the clearing level that sets the hysteresis
     nor the fall rate that sets the window's range, and its own numbers
     force a hysteresis under 40 mV. That makes the monitor a different
     comparator from the one that was measured.
   - In the five-pad block a third `IBIAS` consumer would, by estimate, move
     `T_dip,min` from 30 to 35 µs under the rule that set it.
   - Accepting would overturn the spec's standing "no dedicated brownout
     detector" value on the strength of a scaling estimate.
3. **Current, area and the static window are not reasons.** All three fit.
   They say the monitor is affordable, not that it is specified.
4. **The reason is posted on #834**, so the integrator can record a separate
   design.

## Alternatives considered

- **Accept, with provisional rows and stated assumptions** (the issue allows
  it) — not chosen. It would put four assumed values into a ratified spec
  (the clearing level, the fall rate, the enable polarity and the output
  state when off), each a number the integrator owns, all derived from a
  circuit that differs from the one measured. Wrong assumptions would need a
  second record to remove the rows, and a circuit issue would be started on
  parameters nobody had confirmed.
- **Accept for the reset-only cell only** — not chosen now. Its `IBIAS`
  arithmetic is favourable, so it is the right home if the request returns,
  but the early trip and the missing parameters are the same there.
- **Accept into the five-pad `temp_por_top`** — not chosen: the `T_dip,min`
  margin above.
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
  1. the integrator states the clearing level and the fall rate on #834;
  2. the early trip of DR-013 is root-caused and shown not to displace a
     low-hysteresis comparator at that fall rate, or is fixed;
  3. #835's schematic exists, so the `IBIAS` effect is measured rather than
     estimated.

  The rows would then be measured on the monitor itself, not scaled.
- **The early trip stays open and unowned.** DR-013 called for a root-cause
  issue; #61 closed on the confirming record and #208 on the narrowing, and
  no open issue carries it. It also costs the reset its own trip level on
  the falls a supply collapse produces. It is named here, not filed from
  this issue.
