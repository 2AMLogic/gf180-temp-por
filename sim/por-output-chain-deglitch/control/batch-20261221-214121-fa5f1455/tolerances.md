# Tolerances and baseline, recorded before this run's submissions (#336)

Written 2026-12-21T21:43Z, before the smoke command of this record was
started and before any batch measurement of this run was read. The bars are
the justified ones of the landed
[`tolerances.md`](../batch-20261221-074305-11167b1/tolerances.md) (PR #809),
reused unchanged by PR #813 and here; they are reproduced so this record
stands alone. Nothing below is changed after a result is read; where a
result falls outside a bar, the report says so rather than moving the bar.

## Baseline and run under test

| | |
| --- | --- |
| source commit of the run | `fa5f1455ac7d0de960b798c166cbd10ff6f2c850` (`origin/main`, the merge of #825; it includes #824, the packed batch path; each command runs in its own disposable detached clone at that commit) |
| entry point | `python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --events PATH --smoke`, then the same without `--smoke` and with a new `--events` path; no other arguments |
| local record (baseline) | committed `control/decks/d_*` and `control/logs/d_*` at `2d7a0b19` (2026-08-11, ngspice-46, `gf180mcuD@c6d73a35`) and the `dwell_results.md` generated from them |
| client | klt 0.10.0 from a throwaway `uvx` environment (`--klt-pin 0.10.0`). The host's own `klt` is `0.10.11.dev33+gcaa7195755de`, a development build the runner's check refuses |
| runner, pre-flight | launch template `eda-batch-runner` default version 16, `ami-001472b34c8e75632` (read 2026-12-21T21:41Z) — the image whose runner reported klt 0.10.0 in every accepted report of PR #813; the run's own enforced check (`runner_compatibility: match`) is the acceptance evidence, not this reading |
| inputs, schematic arm | `design/netlist/por_output_chain.spice` `f71217cddbbdd319…`, `control/dwell_sweep.spice` `d9d36d77e82eba4e…`, `testbench/tb.json` `7722594bb5eee79e…`: unchanged between `2d7a0b19` and `fa5f1455` (`git diff` empty), as are the 194 committed schematic dwell decks, their 194 logs and `dwell_results.md` |
| inputs, post-layout arm | `layout/postlayout/por_output_chain.spice` `7184b52b21e7afbc…` differs from the record's `2722ab83a3bd292d…` (#324) |

This is a **cross-build, cross-engine** comparison per
[DR-032](../../../../spec/decision-records/DR-032-open-pdks-revision-for-sim-evidence.md):
the local record is `open_pdks c6d73a35` on ngspice-46, the fleet runs
`open_pdks f6eeac7d` on ngspice-47. It is a reproduction check, not a
bit-for-bit one.

## What counts as a requested deck's result

Stated in advance because this is the first run through the packed path:

- A deck **succeeded** only if the shipped command's own event ledger marks
  it `accepted` and the harness's replay (`runner.replay_decks`) confirms it
  against the original fleet request and report retained under `batch/`.
- A deck whose fleet job was refused, failed or returned without its
  measurement is a **failure of that deck**, never a success, whatever a
  local run would have produced. There is no local fallback.
- A ladder deck whose dip ends before the output trips has no `t_trip`. The
  control's existing contract accepts it (engine exit 0, `t_trip` absent,
  the other five measurements present), and the local log of the same deck
  lacks the same measurement. That is an expected unreachable measurement,
  not a failure.
- The run's exit status is the command's own. The full command succeeds
  only with exit 0, 372 decks requested and 372 accepted.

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

## Smoke against the full run

The full run repeats the smoke's 20 decks. The same per-deck bars apply
between the two fleet runs, and every trips/no-trip cell and derived bound
must be the same in both. Differences are reported; they do not fail the
full run, which is judged against the local record.

## Disclosure: the earlier smoke exceptions

A smoke comparison at 06:14 UTC on 2026-12-21 (an earlier builder step, issue
#336) applied a relative bar of 1e-4 and recorded 11 Part B sampled extremes
(`pgdg_min` / `ndg_max` / `pgdg_end`) outside it, the largest 0.75 mV on a
69 mV floor. Those rows are within the 10 mV-and-same-side bar above, which
was recorded later, at 07:51 UTC, before the packed grid was submitted. This
run keeps the landed bars as its criterion **and** reports, beside every
Part B table, how many rows would exceed the earlier 1e-4 relative bar, so
the earlier exceptions stay visible instead of being superseded silently.

## Scope

Equivalence is claimed for the **schematic arm only**. The post-layout DUT
changed after the local record (#324), so the post-layout arm is not
input-identical: its batch results are reported as fresh data and no
agreement with the stale record is claimed. Because the rule for
`T_dip,min(new)` takes the slowest crossing over both netlists, the batch
value of the full run is reported as the batch grid's own, and the
schematic-only bound is given beside it.
