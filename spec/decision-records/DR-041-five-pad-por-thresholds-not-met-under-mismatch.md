# DR-041: Record the three threshold rows as measured and not met on `temp_por_top` under local mismatch

- **Status**: proposed
- **Date**: 2027-01-02
- **Decided by**: Loom Builder, on
  [#971](https://github.com/2AMLogic/gf180-temp-por/issues/971)

## Context

§2 of the target spec marks [`por-vth-rise`](../target-spec.md#por-vth-rise),
[`por-vth-fall`](../target-spec.md#por-vth-fall) and
[`por-hysteresis`](../target-spec.md#por-hysteresis) as met at **[3σ]** on
#15's Monte Carlo run. That run, `sim/por-threshold-mc`, drives
`por_comparator` alone from an ideal 1.2 V reference and an ideal 500 nA
bias, with `BIAS_OK` held high. The five-pad block `temp_por_top` takes all
three from `bias_core`, and no run had put `bias_core` under local mismatch,
alone or in the assembly.

Two campaigns now do, at §2's five binding points, with process held at each
point's corner, local mismatch on and 500 draws per point:

- **`bias_core` alone**:
  [`sim/bias-core-mc/records/20270102-024757-b1ede12.md`](../../sim/bias-core-mc/records/20270102-024757-b1ede12.md),
  with every draw classified in its
  [draw accounting](../../sim/bias-core-mc/records/20270102-024757-b1ede12-draws.md).
  The rail ramps to the supply, holds for 6 ms and ramps back to 2.0 V.
- **The five-pad assembly**:
  [`sim/por-vth-mc/records/20270102-033120-b33ed04.md`](../../sim/por-vth-mc/records/20270102-033120-b33ed04.md)
  and its
  [draw accounting](../../sim/por-vth-mc/records/20270102-033120-b33ed04-draws.md).
  It runs the `sim/por-vth` deck unchanged: real `bias_core`, `temp_core` and
  output chain, the same loads, stimulus and guards. Both `POR_RAW` edges are
  read on the same die in each draw.

All 5000 draws returned a completed transient. None is a solver error.

### The five-pad assembly

Each attempted draw is in exactly one class.

| Binding point | Attempted | Valid pairs | Missing crossing | Chatter | Timing/settling guard | Solver or measurement error | All three readings in window / attempted |
|---|---:|---:|---:|---:|---:|---:|---:|
| `vth-rise-max` (SS / −40 °C / 3.63 V) | 500 | 293 | 74 | 74 | 59 | 0 | 274/500 |
| `vth-rise-min` (BJT FF / 125 °C / 2.97 V) | 500 | 416 | 49 | 15 | 20 | 0 | 402/500 |
| `vth-fall-min` (RES SS / −40 °C / 3.63 V) | 500 | 338 | 84 | 36 | 42 | 0 | 316/500 |
| `vth-fall-max` (BJT SS / 125 °C / 2.97 V) | 500 | 407 | 63 | 15 | 15 | 0 | 387/500 |
| `hysteresis-min` (FF / 125 °C / 2.97 V) | 500 | 413 | 68 | 5 | 14 | 0 | 402/500 |

**No binding point has 500 valid pairs.** The **[3σ]** basis asks for N ≥ 500,
so every mean ± 3σ below is on fewer samples than the basis requires. The
ranges are over the five points.

| Row | Window | Valid pairs per point | σ on valid pairs | Mean ± 3σ, widest over the five points | In window / valid pairs | In window / attempted | Points with mean ± 3σ outside the window |
|---|---|---|---|---|---|---|---|
| `por-vth-rise` | 2.47 to 2.73 V | 293 to 416 | 54.0 to 57.9 mV | 2.421 to 2.802 V | 93.5 to 97.8 % | 54.8 to 81.4 % | 5 of 5 |
| `por-vth-fall` | 2.22 to 2.63 V | 293 to 416 | 52.8 to 179.3 mV | 1.913 to 2.988 V | 97.6 to 100 % | 58.6 to 82.2 % | 4 of 5 |
| `por-hysteresis` | 100 to 250 mV | 293 to 416 | 6.2 to 169.6 mV | −333.5 to 684.3 mV | 97.9 to 100 % | 58.6 to 82.2 % | 4 of 5 |

There are too few valid pairs to support a **[3σ]** claim in either
direction. The yield over all attempts supports the measured misses.
For a single Gaussian measurement, a window containing the mean ± 3σ
covers at least 99.73 % of the distribution. Across the five points,
54.8 to 81.4 % of attempts met the rise window, 58.6 to 82.2 % met the
fall window and 58.6 to 82.2 % met the hysteresis window. The joint yield
counts draws that met all three windows together and ranged from 54.8 to
80.4 %.

At `vth-rise-max`, mean ± 3σ of the fall and hysteresis rows is inside the
window (2.272 to 2.588 V and 189.3 to 226.3 mV), on 293 pairs.

The campaign reads `BIAS_OK` on every draw, so the link to the flag is
measured and not inferred:

1. **A low flag accounts for every missing crossing.** In all 338 draws with
   no `POR_RAW` crossing, `BIAS_OK` is more than 50 mV below the rail at both
   hold samples, while `VREF` is between 1.116 and 1.307 V on every draw. In
   all 1867 valid pairs the flag is within 50 mV of the rail at both.
2. **A falling flag sets the 3σ misses of the fall and hysteresis rows.**
   18 valid pairs read an assert above their release (negative hysteresis),
   at 2.955 to 2.964 V on a 2.97 V rail and 3.619 to 3.621 V on a 3.63 V
   rail. In all 18, `BIAS_OK` is at 1.240 to 1.501 V (41 to 44 % of the
   rail) when `POR_RAW` falls. The flag had already begun falling, but had
   not yet reached the 1.0 V level at which the `bias_core` bench reads a
   dropout. Without those 18, mean ± 3σ of both rows is inside the window at
   all five points. They are all of the pairs outside the hysteresis window,
   but not all of those outside the fall window: 20 valid pairs assert above
   2.63 V. The other two keep the flag at the rail and their hysteresis in
   window:

   | Point | Seed | VPOR↑ | VPOR↓ | V_hys | `VREF` in the hold |
   |---|---:|---:|---:|---:|---:|
   | `vth-fall-min` | 20470261 | 2.8466 V | 2.6341 V | 212.5 mV | 1.303 V |
   | `vth-fall-max` | 20570427 | 2.8501 V | 2.6632 V | 186.9 mV | 1.307 V |

   Both also release above the 2.73 V limit, and theirs are the two highest
   `VREF` readings of the 2500 draws. These two go with finding 3 and not
   with the flag.
3. **The reference sets the release miss.** On the valid pairs `VREF` has
   σ = 24.4 to 26.1 mV. The release threshold follows it with r = 0.969 to
   0.973 and a slope of 2.12 to 2.17 V/V. With that line removed, 13.2 to
   13.3 mV is left, against 12.2 to 14.3 mV for the comparator alone.

### `bias_core` alone

| Binding point | Attempted | Never asserts | Drops out before the hold | Drops out in the hold | Drops out on the falling ramp | Holds through both | Unreadable |
|---|---:|---:|---:|---:|---:|---:|---:|
| `vth-rise-max` | 500 | 2 | 83 | 48 | 64 | 303 | 0 |
| `vth-rise-min` | 500 | 1 | 48 | 17 | 23 | 411 | 0 |
| `vth-fall-min` | 500 | 1 | 85 | 37 | 45 | 332 | 0 |
| `vth-fall-max` | 500 | 1 | 62 | 13 | 20 | 404 | 0 |
| `hysteresis-min` | 500 | 5 | 64 | 13 | 8 | 410 | 0 |

The flag holds from its assertion through the hold and the falling ramp in
60.6 to 82.2 % of draws. The five-pad campaign has a valid pair in 58.6 to
83.2 %.

**The two campaigns run the same `bias_core` on 2495 seeds.** Their seed
bases differ by one, so five-pad draw `s` and `bias_core` draw `s + 1` share
a seed at every binding point. On those seeds the two benches read the same
`VREF` in the hold to within 2 µV on all but two draws, which differ by
26 µV and 0.64 mV. The
[pairing](../../sim/por-vth-mc/records/20270102-033120-b33ed04-bias-pairs.md)
sets the class of the cell alone against the class of the assembly, seed by
seed:

| `bias_core` alone | Five-pad: valid pair | Missing crossing | Chatter | Timing/settling guard | Sum |
|---|---:|---:|---:|---:|---:|
| Never asserts | 0 | 10 | 0 | 0 | 10 |
| Drops out before the hold | 0 | 327 | 0 | 14 | 341 |
| Drops out in the hold | 0 | 0 | 4 | 124 | 128 |
| Drops out on the falling ramp | 18 | 0 | 132 | 10 | 160 |
| Holds through both | 1847 | 0 | 9 | 0 | 1856 |
| Sum | 1865 | 337 | 145 | 148 | 2495 |

Of the 630 shared seeds without a valid five-pad pair, 621 are seeds on
which the cell alone drops the flag or never asserts it. The other 9 are
chatter at `vth-rise-max` with the flag held. The 18 valid pairs on a seed
where the cell alone drops the flag are the 18 that read an assert above
their release, and the assembly's assert rail is within 0.04 mV of the
cell's dropout rail on each.

`VREF` in the hold has σ = 24.9 to 26.9 mV, with every draw between 1.116
and 1.307 V. The settle detector's input `V(NBTOP) − V(NA)` has a mean of
2.11 to 3.67 mV and σ = 1.49 to 1.52 mV, against the 2.1 to 3.6 mV
[`bias_core.md`](../../design/bias_core.md) designs it for. Its ranges
overlap across the classes: draws that hold read −2.695 to 8.261 mV and
draws that drop out read −2.243 to 7.655 mV. The input alone does not
decide the flag. The detector's own offset is not measured here.

## Decision

1. **No limit changes.** The three rows keep their ratified windows and the
   **[3σ]** basis.
2. **On the five-pad assembly the three rows are recorded as measured and
   not met under local mismatch.** Their status moves from `ratifiable` to
   `pending #1`, the tag the spec already uses for a measured miss
   ([DR-029](DR-029-temp-accuracy-mismatch-not-met.md)). Per row:
   - `por-vth-rise`: not met at all five binding points.
   - `por-vth-fall` and `por-hysteresis`: mean ± 3σ of the valid pairs is
     outside the window at four binding points. At `vth-rise-max` it is
     inside, on 293 pairs. That is fewer than 500, so the claim at that
     point stays open. The yield over attempted draws is short at all five
     points, 58.6 to 82.2 % for either row.
3. **A draw without a valid pair counts against the row.** Yield is stated
   over attempted draws as well as over valid pairs. A die whose `POR_RAW`
   never rises does not release reset.
4. **The comparator-only result keeps its scope.** `sim/por-threshold-mc`
   still shows the comparator's offset and the divider's mismatch inside
   the windows with an ideal reference and bias. §2 and the three rows now
   say that it covers the comparator alone.
5. **The reset-only assembly `por_top` is not graded here.** It has no
   Monte Carlo record on `main`.
   [#936](https://github.com/2AMLogic/gf180-temp-por/issues/936) owns it.
6. **The remedy is not chosen here.** It is a change to `bias_core` or a
   re-cost of the rows, and either is the operator's to direct.

## Alternatives considered

- **Grade the valid pairs only.** Rejected. It drops 633 of 2500 draws, and
  the release row misses at 3σ on the valid pairs alone.
- **Treat the two campaigns as independent samples.** Rejected. They share
  2495 of their 2500 seeds, so their agreement is one set of dice read
  twice and is reported as a pairing.
- **Treat the draws without a pair as bench or solver faults.** Rejected.
  Every draw completed its transient, and the flag reading explains each
  missing crossing.
- **Widen the windows to the measured spread.** Rejected. Agents do not
  relax a ratified row to make a result pass.
- **Keep `ratifiable` and add a caveat.** Rejected. The spec defines
  `pending` for evidence showing a row is not met, and the five-pad block
  is the product the rows describe.
- **Change `bias_core` here.** Out of scope for #971, which asks for a
  measurement.

## Consequences

- `temp_por_top` cannot be offered with the three threshold rows at
  **[3σ]**. Between 19.6 and 45.2 % of draws, by binding point, do not have
  all three readings inside their windows.
- A later run that claims these rows are met needs at least 500 valid pairs
  at each point. At the valid shares measured here, 58.6 to 83.2 %, that is
  601 to 854 attempted draws per point before any margin.
- The five-pad bench does not probe `RESETn` or the sensor outputs. By the
  netlist, a `POR_RAW` that never rises keeps `RESETn` low, and `RESETn`
  enables `temp_core`. Whether the sensor is held off on those draws is
  implied by the connectivity and not measured.
- Item 6 of the T1 verdict is unchanged: it was already unmet on the
  temperature rows, and its POR citation is the comparator-only yield
  report. `signoff/README.md` states the five-pad result beside it.
- The draw accountings refuse a record whose bench manifest has since
  changed, so a later change to either bench needs a new campaign.
