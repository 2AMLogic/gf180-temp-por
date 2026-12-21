# Tolerances fixed before the full-grid results were read (issue #336)

> **Review clarification.** The original 07:51 UTC note below records the bars
> for the packed-grid comparison and the planned per-deck command. An earlier
> smoke comparison already used a relative bar of 1e-4 and recorded 11
> exceedances at 06:14 UTC. The packed grid used grouped requests. The
> [report](README.md#3-smoke-run) gives the chronology and
> the smoke outcome under both criteria.

Written 2026-12-21T07:51Z, after the smoke run's reports had been looked at
for their *structure* (version, job and provenance fields) but before any
batch measurement had been compared with a local one and before the full grid
was submitted. Nothing below was changed afterwards; where the results fall
outside a bar, the report says so rather than moving the bar.

## What is compared

- **Batch**: `run_dwell_sweep.py --backend batch --klt-pin 0.10.0` on the
  fleet (`environment.backend.resolved = batch`), one `klt sim` request per
  deck, client klt 0.10.0 against the runner's klt 0.10.0 with the version
  check enforced (`runner_compatibility: match` is required for acceptance;
  anything else is a failure, never downgraded).
- **Local record**: the committed decks and raw ngspice logs of the control
  (`sim/por-output-chain-deglitch/control/{decks,logs}/d_*`, commit
  `2d7a0b19`, 2026-08-11) and the `dwell_results.md` generated from them.
- This is a **cross-build, cross-engine** comparison (DR-032 §3): the local
  record is `gf180mcuD@c6d73a35` on ngspice-46; the fleet runs
  `gf180mcuD` `open_pdks f6eeac7d` on ngspice-47. It is therefore a
  reproduction check, not a bit-for-bit one.

## Per-deck raw measurements (the six `.meas` of every deck)

| quantity | tolerance | why this bar |
| --- | --- | --- |
| `pgdg_pre`, `ndg_pre` (settled 1 µs before the dip) | abs ≤ 1 mV | settled DC points; timestep-independent |
| Part A `pgdg_min`, `ndg_max`, `pgdg_end` (600 µs probe dip) | abs ≤ 1 mV | the filter has settled long before the window closes |
| `t_trip` crossing time (`t_trip` − 2 ms) | rel ≤ 1 % of the local value | an integrated C·ΔV/I quantity; 1 % is far inside the rule's 10 % margin and far outside solver noise |
| Part B `pgdg_min`, `ndg_max`, `pgdg_end` (10–50 µs dips) | abs ≤ 10 mV **and** same side of the 1.0 V trip threshold | sampled on a still-moving waveform at the solver's own timesteps; 10 mV is the resolution of the control's Part B cells (two decimals in volts) |

A measurement absent on one side and present on the other is a difference,
whatever its value.

## Classifications and derived bounds, at the control's stated resolution

| quantity | tolerance |
| --- | --- |
| Part B cell: `trips` (`pgdg_min` ≤ 1.0 V) vs no-trip, per (netlist, point, width) | identical in every cell |
| first tripping width per ladder point | identical |
| ladder points (three slowest per netlist at the stress bias) | identical sets; order differences reported |
| slowest stress-bias crossing | rel ≤ 1 % |
| `T_dip,min(new)` = smallest 5 µs multiple ≥ 1.10 × slowest crossing | identical |
| realized margin (derived from the two rows above) | reported; expected abs ≤ 0.5 percentage points |
| points that never trip (DR-027 §5 contingency) | identical set (expected empty) |
| printed Part A cell (two decimals in µs) | differs by at most one unit in the last printed digit; every differing cell listed |

Rounding boundary, stated in advance: the local slowest crossing is 23.110 µs,
so 1.10 × is 25.421 µs and the rule pins 30 µs. The pinned value would change
only if the batch slowest crossing fell below 22.727 µs (−1.8 %), which the
1 % bar above already excludes.

## Scope

Equivalence is claimed for the **schematic arm only**. The post-layout DUT
changed after the local record (#324), so the post-layout arm is not
input-identical: its batch results are reported as fresh data and no
agreement with the stale record is claimed.
