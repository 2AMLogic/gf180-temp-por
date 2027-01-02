# DR-040: Record the three threshold rows as measured and not met on `por_top` under local mismatch

- **Status**: proposed
- **Date**: 2027-01-01
- **Decided by**: Loom Builder, on
  [#936](https://github.com/2AMLogic/gf180-temp-por/issues/936)

## Context

[DR-038](DR-038-reset-only-top-cell.md) gave the reset-only cell `por_top`
the §4 limits and statistical bases as targets, and left the three **[3σ]**
rows ([`por-vth-rise`](../target-spec.md#por-vth-rise),
[`por-vth-fall`](../target-spec.md#por-vth-fall),
[`por-hysteresis`](../target-spec.md#por-hysteresis)) pending a Monte Carlo
run on the assembly. The run the five-pad rows cite,
`sim/por-threshold-mc`, drives `por_comparator` with an ideal 1.2 V
reference and an ideal 500 nA bias. It does not contain `bias_core`.

That run now exists for `por_top`:
[`sim/por-top-vth-mc/records/20270101-223606-fb5cc6d.md`](../../sim/por-top-vth-mc/records/20270101-223606-fb5cc6d.md).
It attempts 1000 local-mismatch draws at each of §2's five binding points,
with process held at each point's own corner, one `por_top` per draw and both
`POR_RAW` edges read on the same die. The
[draw accounting](../../sim/por-top-vth-mc/records/20270101-223606-fb5cc6d-draws-v2.md)
puts each of the 5000 draws in one class. None is a solver error. It
supersedes a first accounting that took the bench's fixed 16 ms limit for the
start of the guard segment and so missed 233 chattering draws at 3.63 V.

| Binding point | Attempted | Valid pairs | Missing crossing | Chatter | Timing/settling guard | All three readings in window / attempted |
|---|---:|---:|---:|---:|---:|---:|
| `vth-rise-max` (SS / −40 °C / 3.63 V) | 1000 | 576 | 128 | 163 | 133 | 544/1000 |
| `vth-rise-min` (BJT FF / 125 °C / 2.97 V) | 1000 | 847 | 91 | 28 | 34 | 802/1000 |
| `vth-fall-min` (RES SS / −40 °C / 3.63 V) | 1000 | 655 | 178 | 94 | 73 | 620/1000 |
| `vth-fall-max` (BJT SS / 125 °C / 2.97 V) | 1000 | 842 | 89 | 27 | 42 | 785/1000 |
| `hysteresis-min` (FF / 125 °C / 2.97 V) | 1000 | 833 | 119 | 15 | 33 | 810/1000 |

On the valid pairs alone, mean ± 3σ is outside the ratified window for every
row at every binding point:

| Row | Window | Mean ± 3σ, widest over the five points | In window / valid pairs | In window / attempted |
|---|---|---|---|---|
| `por-vth-rise` | 2.47 to 2.73 V | 2.414 to 2.804 V | 95.13 to 98.20 % | 54.80 to 81.80 % |
| `por-vth-fall` | 2.22 to 2.63 V | 2.003 to 2.862 V | 97.76 to 99.31 % | 57.20 to 82.80 % |
| `por-hysteresis` | 100 to 250 mV | −204.2 to 569.9 mV | 97.76 to 99.31 % | 57.20 to 82.80 % |

The record shows two separate effects. The comparator-only run, with ideal
reference and bias, shows neither. The negative-hysteresis pairs under 1 set
the 3σ misses of the fall and hysteresis rows. The reference spread under 2
sets the release row's.

1. **The bias-settled flag.** 605 draws have no `POR_RAW` crossing: the
   reference is up and `POR_RAW` stays at ground at full supply. The
   [replay of two draws](../../sim/por-top-vth-mc/control/results.md) finds
   `BIAS_OK` low through the hold on one and dropping on the falling ramp on
   the other, with the same result at a ten times tighter `reltol`. The
   flag's detector has a designed input of 2.1 to 3.6 mV
   ([`bias_core.md`](../../design/bias_core.md)). On another 279 draws
   `POR_RAW` crosses both ways but is at ground at 10.9 ms, at full supply:
   reset is asserted on a good rail. 55 valid pairs read an assert above their
   release, up to 3.62 V. Without those 55, mean ± 3σ of the fall and
   hysteresis rows is inside the window at all five points. `BIAS_OK` was
   probed on the two replayed draws only, so the flag is inferred, not
   measured, on all the others. #971 covers the `bias_core` run.
2. **The reference.** On the valid pairs `VREF` has σ = 24.8 to 26.5 mV. The
   release threshold follows it with r = 0.967 to 0.975 and a slope of 2.15
   to 2.16 V/V, which gives it σ = 55.1 to 58.8 mV against a window of
   ±130 mV. With that line removed, 13.0 to 14.0 mV is left. The
   comparator-only run measures 13.3 to 14.1 mV
   ([record](../../sim/por-threshold-mc/records/20261228-190838-71e6e28.md)).

## Decision

1. **No limit changes.** The three rows keep their ratified windows and the
   **[3σ]** basis, on both assemblies.
2. **On `por_top` the three rows are recorded as measured and not met under
   local mismatch.** [`pinout-por-top`](../target-spec.md#pinout-por-top)
   says so in place of "pending #936". The deterministic 81-point result
   stands beside it.
3. **A draw without a valid pair counts against the row.** Yield is stated
   over attempted draws as well as over valid pairs. A die whose `POR_RAW`
   never rises does not release reset.
4. **The five-pad rows are not re-graded here.** Their Monte Carlo evidence
   is the comparator with ideal reference and bias, and §2 now says so.
   `temp_por_top` uses the same `bias_core`; measuring it under mismatch with
   the bias core in the loop is
   [#971](https://github.com/2AMLogic/gf180-temp-por/issues/971).
5. **The remedy is not chosen here.** It is a change to a shared cell or a
   re-cost of the rows, and either is the operator's to direct.

## Alternatives considered

- **Grade the valid pairs only.** Rejected. It drops 1247 of 5000 draws, and
  the valid pairs miss at 3σ on their own.
- **Treat the draws without a pair as bench or solver faults.** Rejected. No
  draw is a solver error, and the two replayed draws give the same readings
  at `reltol=1e-6` with a 2 µs maximum step.
- **Widen the windows to the measured spread.** Rejected. Agents do not relax
  a ratified row to make a result pass, and the lower edge of `por-vth-fall`
  is tied to [`por-digital-min-vdd`](../target-spec.md#por-digital-min-vdd).
- **Draw new seeds, or stop at the first 500 valid pairs.** Rejected. Every
  attempted draw is kept. The seed of each is fixed by the bench.
- **Change `bias_core` here.** Out of scope for #936, which asks for a
  measurement and no change to the three shared cells.

## Consequences

- `por_top` cannot be offered with the three threshold rows at **[3σ]**.
  Between 19 and 46 % of draws, by binding point, do not have all three
  readings inside their windows.
- The five binding points are §2's, set for the five-pad assembly. On the
  [deterministic grid](../../sim/por-top-vth/records/20261231-042601-8f229ee.md)
  `por_top` has its highest release threshold at BJT SS / 27 °C / 2.97 V and
  its lowest assert threshold at RES SS / 125 °C / 2.97 V. The campaign ran
  neither point, so a later run that claims these rows are met has to add both.
- The finding is in a cell that `temp_por_top` shares. Until #971 runs,
  the five-pad rows' mismatch evidence covers the comparator and not the
  assembled bias path.
- Item 6 of the T1 verdict is unchanged: its POR citation is the
  comparator-only yield report. `signoff/README.md` states the `por_top`
  result beside it.
- The campaign attempts 1000 draws per point so that each point has at least
  500 valid pairs. `analyze_draws.py` refuses a record whose manifest has
  since moved, so a later change to the bench needs a new campaign.
