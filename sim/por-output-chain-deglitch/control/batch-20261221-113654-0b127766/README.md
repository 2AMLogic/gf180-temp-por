# Dwell sweep through the shipped entry point on the batch fleet (#336)

This directory is the evidence for the remaining acceptance criteria of
[#336](https://github.com/2AMLogic/gf180-temp-por/issues/336): the shipped
smoke command of the dwell sweep, then the shipped full-grid command, each
run exactly as written, on the batch fleet with the client/runner version
check enforced, and compared with the committed local record. It also
carries the outstanding live-verification criterion of #331.

- **Source commit of both runs**: `0b1277664612e6cf03bde9356646c6304f2b2999` (`origin/main`, the merge of #809; each command ran in its own disposable detached clone at that commit)
- **Local record**: the committed `control/decks/d_*` and `control/logs/d_*` at `2d7a0b19b80474ebab837ff512d13f052f935499` (2026-08-11, ngspice-46, `gf180mcuD@c6d73a35`) and the `dwell_results.md` generated from them
- **Client / runner**: klt `0.10.0` pinned with `--klt-pin 0.10.0` against a fleet runner of klt `0.10.0`, version check enforced
- **Tolerances and baseline**: recorded in [`tolerances.md`](tolerances.md) at 11:36Z, before the first submission; the bars are the landed ones, reused unchanged
- **Previous record**: [the 2026-12-21 packed run](../batch-20261221-074305-11167b1/README.md) (PR #809), whose full grid went through a custom driver

**Outcome in one paragraph.** The shipped smoke command succeeded on its
first and only launch: exit 0, 20 of 20 decks accepted, every report under an
enforced client/runner match, and every comparison inside the bars fixed
beforehand. The shipped full command, started after it, was **refused by
fleet capacity** after 131 of its 372 decks had been accepted: job
`klt-sim-4a1d83647eea`, `batch_no_capacity`, `BATCH_MAX_VCPU=224`. It exited 1
and did not reach Part B. The 131 accepted decks (the complete 81-point
schematic stress arm and 50 of its nominal points) compare with the record
with nothing outside the bars, and the schematic stress arm reproduces the
record's slowest crossing, 23.110 µs. The full command therefore remains
open in #336; §4 records the refusal for the retry. The landed 1,488-object
manifest and this record's own manifest are both verified against the broker.

## Verdict

| acceptance criterion (#336) | result | where |
| --- | --- | --- |
| Real run of the shipped smoke entry point on a fleet-capable host; successful exit; all requested decks accepted; version checking enforced | **met**: exit 0, 20/20, enforced match on every report | §1, §2, §3.1 |
| The same shipped entry point without `--smoke`, to completion, after the smoke succeeded | **open**: refused on fleet capacity after 131 of 372 decks accepted (job `klt-sim-4a1d83647eea`, `batch_no_capacity`); exit 1 | §1, §4 |
| Tolerances and baseline recorded before submitting; landed bars reused; earlier smoke exceptions disclosed | **met** | `tolerances.md`, §3.4 |
| Both schematic bias arms compared across the complete PVT grid, with absent measurements, ladder classifications and derived bounds | **met for the smoke; partial for the full command**: stress arm 81/81, nominal arm 50/81, no ladder deck reached | §3.2–§3.4 |
| No post-layout agreement claimed against the stale record (#324) | **met**: no post-layout deck was reached, and none is claimed | §3 |
| `klt artifact verify` of the landed manifest against the broker, retained | **met**: 1,488 of 1,488 objects re-hashed, exit 0 | §5 |
| New append-only evidence with its own DR-030 manifest, its objects verified too | **met** | §5, §7 |
| Links from #331 and #336; the Judge records the verification marker naming the evidence head | left to the PR and the Judge | — |

## 1. The ordered command sequence

| run | command | started (UTC) | ended (UTC) | wall | decks | accepted | fleet jobs | exit |
| --- | --- | --- | --- | ---: | --- | ---: | ---: | ---: |
| `smoke` | the shipped entry point, `--smoke`, no other arguments | 2026-12-21T11:36:54Z | 2026-12-21T11:40:50Z | 3.9 min | 4/4 Part A, 16/16 Part B | 20/20 | 20 | `0` |
| `full` | the shipped entry point, no other arguments | 2026-12-21T11:41:50Z | 2026-12-21T12:10:06Z | 28.3 min | 131/324 Part A; Part B not reached | 131/132 | 131 | `1` |

The two commands, in order, with nothing else on the line:

```
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --smoke
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0
```

- **No driver, no retry, no fallback.** Each command is the sweep's own `main()`: every deck is one `klt sim --backend batch --wait-for-capacity 600` through `runner.run_decks`, as the harness submits it. Nothing was resubmitted by hand and nothing ran on a local ngspice. The wrappers that ran them are `tools/run_smoke.sh` and `tools/run_full.sh`; their only additions are the start/end timestamps, the exit-status file and the output capture.
- **No `-j`.** The command's own default was used. The largest number of requests in flight at once is measured from the reports and given below.
- **Ordering.** The full command was started at 2026-12-21T11:41:50Z, after the smoke had exited 0 at 2026-12-21T11:40:50Z and its 20 reports had been checked for the enforced match (§2). The smoke's whole checkout was left untouched; the full command ran in a second clone.
- **Environment.** The host's own environment was used unchanged: no AWS configuration override. Before the run, 72 of 72 `aws --profile batch-runner-submit` calls on this host succeeded, so the instance-metadata retry settings an earlier session had needed were not applied.
- **Preflight for the pin.** The live launch template `eda-batch-runner` (default version 16, `ami-001472b34c8e75632`) was the image whose runner had reported klt 0.10.0 in every accepted report of PR #809, so the client was pinned to 0.10.0. The run's own enforced check is the acceptance evidence, not that reading.

Smoke timing: 20 accepted decks on 20 distinct fleet jobs; first request submitted 11:36:59Z, last job terminal 11:40:49Z; per-job submit-to-terminal latency 52 s minimum, 55 s median, 86 s maximum; at most 8 requests in flight at once; median engine runtime 0.28 s.

Full command timing: 131 accepted decks on 131 distinct fleet jobs; first request submitted 11:41:52Z, last job terminal 12:10:05Z; per-job submit-to-terminal latency 52 s minimum, 55 s median, 684 s maximum; at most 8 requests in flight at once; median engine runtime 0.29 s.

## 2. What the fleet ran (the enforced match)

Both runs passed the enforced client/runner, model-library and PDK-stamp checks. The job ledgers give the following outcomes for accepted decks. Each deck ran as one fleet job. [Smoke jobs](smoke/jobs.csv) · [Full-run jobs](full/jobs.csv)

| Run | Job terminal states | Report statuses |
| --- | --- | --- |
| smoke | 16 `done`, 4 `failed` | 4 `error`, 16 `pass` |
| full | 131 `done` | 131 `pass` |

The control accepts a ladder dip that ends before the output trips. In each of the following smoke jobs, the engine exited 0 and only `t_trip` was absent. The corresponding local log also lacks that measurement.

| deck | corner status | engine exit | error codes | absent measurements | local log also lacks it |
| --- | --- | ---: | --- | --- | --- |
| `d_schematic__stress__ff_125c_3.63v__10us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_2.97v__10us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_2.97v__15us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_2.97v__20us` | error | 0 | measurement | t_trip | True |

The full run's environment and provenance follow. Each summary records the instance types and availability zones for its run. [Smoke summary](smoke/summary.json) · [Full-run summary](full/summary.json)

| field | value |
| --- | --- |
| client klt | `0.10.0` |
| runner klt | `0.10.0` |
| `runner_compatibility` | `match` |
| `models_lib_comparison` | `match` |
| runner model-library sha256 | `f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24` |
| submitting host's model-library sha256 | `f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24` |
| `pdk_stamp_comparison` | `match` |
| PDK (`provenance.pdk.version`) | `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` |
| PDK install sha256 | `307fa030469edc6d1f7b3b8fa42d10dc41d19525bad49cb26a8572bf45fa4918` |
| runner image (`ami_id`) | `ami-001472b34c8e75632` |
| engine (`engine_version`) | `47` |
| engine binary sha256 | `b53a1e335ff21d2f323fcc433dc74e6d3f28f8e1004ed3525c8511c3cf784c9e` |
| backend | `batch` |
| klt git commit | `9152898a2cde84ba0ec2d95b1053ba3274053108` |
| KLayout | `0.30.14` |
| job terminal state | `done` |
| report status | `pass` |
| availability zones | `us-east-1a, us-east-1b, us-east-1c, us-east-1d, us-east-1f` |
| instance type(s) | `c6i.4xlarge`, `c7i.4xlarge`, `m6i.4xlarge`, `m7i.4xlarge` |
| physical cores per instance | `8` |
| distinct fleet jobs | 131 |

The runner checks `runner_compatibility` before simulation. The harness requires `match` on each accepted report.

## 3. Comparison with the local record

Made with the landed `compare_dwell.py` (unchanged, from the previous record's `tools/`), which reads the local record from git at `2d7a0b19b80474ebab837ff512d13f052f935499` and replays the harness's own collector on every retained fleet report. Per deck, the submitted deck was compared with the committed local deck of the same name (`*/decks.csv`): all identical modulo the PDK install path and the PDK version header.

**Inputs.** `design/netlist/por_output_chain.spice`, `control/dwell_sweep.spice` and `testbench/tb.json` have the same sha256 at `0b1277664612e6cf03bde9356646c6304f2b2999` as at `2d7a0b19b80474ebab837ff512d13f052f935499`, so the schematic arm is input-identical. `layout/postlayout/por_output_chain.spice` does not (#324), so the post-layout arm is not, and no post-layout agreement is claimed anywhere in this record.

**Cross-build, cross-engine (DR-032 §3).** The local record is `open_pdks c6d73a35` on ngspice-46; the fleet ran `open_pdks f6eeac7d` on ngspice-47. This is a reproduction check, not a bit-for-bit one.

### 3.1 Smoke: raw measurements, schematic, both bias arms

120 measurement rows compared on both sides, 0 outside the bars (0 schematic, 0 post-layout); 0 missing on one side; 0 without a local counterpart.

| quantity | compared | identical at the log's 6 significant digits | largest abs diff | largest rel diff | outside the bar |
| --- | ---: | ---: | ---: | ---: | ---: |
| `pgdg_pre` | 20 | 20 | 0.000e+00 | 0.000e+00 | 0 |
| `ndg_pre` | 20 | 0 | -1.000e-10 | -9.329e-06 | 0 |
| `t_trip` | 16 | 16 | 0.000e+00 | 0.000e+00 | 0 |
| `pgdg_min` | 20 | 4 | 1.100e-03 | 1.094e-02 | 0 |
| `ndg_max` | 20 | 7 | -3.184e-03 | -3.406e-03 | 0 |
| `pgdg_end` | 20 | 4 | 6.000e-05 | 1.405e-04 | 0 |

Bars: settled values and Part A extremes abs ≤ 1 mV; Part B sampled extremes abs ≤ 10 mV and on the same side of 1.0 V; crossing time rel ≤ 1 %, taken against the crossing time (`t_trip` − 2 ms). `ndg_pre` sits at the microvolt level, so only its absolute bar is meaningful.

### Part A — crossing time at the stress bias (µs), local record vs batch (`smoke`)

| point | schematic local | schematic batch | Δ rel | postlayout local | postlayout batch | Δ rel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `ff_125c_3.63v` | 10.25 | 10.25 | +0.000% | 6.14 | — | — |
| `ss_-40c_2.97v` | 22.42 | 22.42 | +0.000% | 20.77 | — | — |

### Part A — crossing time at the nominal bias (µs)

| point | schematic local | schematic batch | Δ rel | postlayout local | postlayout batch | Δ rel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `ff_125c_3.63v` | 2.01 | 2.01 | +0.000% | 1.28 | — | — |
| `ss_-40c_2.97v` | 4.41 | 4.41 | +0.000% | 4.17 | — | — |

### Part B — finite-width ladder at the stress bias (`trips` = `PGDG` reaches 1.0 V inside the dip)

| netlist | point | Part A crossing local / batch (µs) | 10 µs | 15 µs | 20 µs | 25 µs | 30 µs | 35 µs | 40 µs | 50 µs |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `schematic` | `ss_-40c_2.97v` | 22.42 / 22.42 | 2.97 V / 2.97 V | 2.97 V / 2.97 V | 2.90 V / 2.90 V | **trips** (0.03 V) / **trips** (0.03 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `schematic` | `ff_125c_3.63v` | 10.25 / 10.25 | 2.06 V / 2.06 V | **trips** (0.07 V) / **trips** (0.07 V) | **trips** (0.03 V) / **trips** (0.03 V) | **trips** (0.02 V) / **trips** (0.02 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) |

0 of 4 printed Part A cells differ (0 of them by more than one unit in the last printed digit); 1 printed Part B cell differs, 0 of them in trips/no-trip classification. Every differing cell is listed in `smoke/printed_table_diffs.json`. Derived over the two smoke points: slowest stress-bias crossing 22.420 µs and `T_dip,min(new)` 25 µs, on both sides, and every trips/no-trip cell of both ladder points is the same on both sides. The smoke is not a pinned value.

### 3.2 Full command: the accepted Part A decks, schematic

The full command accepted 131 schematic decks and 0 post-layout decks. Every accepted deck is compared below.

786 measurement rows compared on both sides, 0 outside the bars (0 schematic, 0 post-layout); 0 missing on one side; 0 without a local counterpart.

| quantity | compared | identical at the log's 6 significant digits | largest abs diff | largest rel diff | outside the bar |
| --- | ---: | ---: | ---: | ---: | ---: |
| `pgdg_pre` | 131 | 131 | 0.000e+00 | 0.000e+00 | 0 |
| `ndg_pre` | 131 | 25 | -1.100e-10 | 2.358e-05 | 0 |
| `t_trip` | 131 | 127 | 1.000e-08 | -8.929e-04 | 0 |
| `pgdg_min` | 131 | 39 | -5.000e-12 | -1.400e-03 | 0 |
| `ndg_max` | 131 | 131 | 0.000e+00 | 0.000e+00 | 0 |
| `pgdg_end` | 131 | 41 | 6.000e-14 | 1.498e-05 | 0 |

### 3.3 Coverage by arm, and what each complete arm derives

| netlist | bias | Part A decks accepted | complete | slowest crossing over the accepted points, local / batch (µs) | Δ rel | bar (rel ≤ 1 %) |
| --- | --- | ---: | --- | ---: | ---: | --- |
| `schematic` | stress | 81 / 81 | yes | 23.110 / 23.110 | +0.000 % | met |
| `schematic` | nominal | 50 / 81 | no | 4.590 / 4.590 | +0.000 % | not judged: arm incomplete |
| `postlayout` | stress | 0 / 81 | no | — | — | — |
| `postlayout` | nominal | 0 / 81 | no | — | — | — |

- **Stress arm, schematic (complete, 81 of 81 points).** This is the arm `T_dip,min(new)` is pinned from. Its slowest crossing is the record's to the microsecond, inside the 1 % bar, and its three slowest points are the record's three: Batch: `ss_-40c_3.63v`, `ss_-40c_3.30v`, `ss_-40c_2.97v`. Local record, schematic: `ss_-40c_3.63v`, `ss_-40c_3.30v`, `ss_-40c_2.97v`. Same three in the same order: yes.
- **Nominal arm, schematic (50 of 81 points).** The 50 accepted points are all inside the bars; the arm's slowest crossing over the record's whole grid cannot be checked against a partial set, so it is not judged.
- **`T_dip,min(new)` is not derived from this run.** The rule takes the slowest crossing over both netlists, and no post-layout deck was reached. The packed run of PR #809 remains the batch measurement of the whole grid; this run adds the literal command's own reproduction of the schematic stress arm.
- **Part B (the finite-width ladder) was not reached**, so this run adds no ladder classification beyond the smoke's two points.

The comparison tool renders the retained measurements below and in `full/tables.md`. The full command stopped before writing its results table, so the comparator verified zero printed cells. Both arrays in `full/printed_table_diffs.json` are empty.

### Part A — crossing time at the stress bias (µs), local record vs batch (`full`)

| point | schematic local | schematic batch | Δ rel | postlayout local | postlayout batch | Δ rel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `tt_-40c_2.97v` | 17.78 | 17.78 | +0.000% | 15.59 | — | — |
| `tt_-40c_3.30v` | 18.09 | 18.09 | +0.000% | 15.23 | — | — |
| `tt_-40c_3.63v` | 18.34 | 18.34 | +0.000% | 14.83 | — | — |
| `tt_27c_2.97v` | 15.40 | 15.40 | +0.000% | 12.98 | — | — |
| `tt_27c_3.30v` | 15.78 | 15.78 | +0.000% | 12.74 | — | — |
| `tt_27c_3.63v` | 16.10 | 16.10 | +0.000% | 12.45 | — | — |
| `tt_125c_2.97v` | 12.67 | 12.67 | +0.000% | 9.95 | — | — |
| `tt_125c_3.30v` | 13.09 | 13.09 | +0.000% | 9.81 | — | — |
| `tt_125c_3.63v` | 13.47 | 13.47 | +0.000% | 9.64 | — | — |
| `ff_-40c_2.97v` | 13.73 | 13.74 | +0.073% | 11.08 | — | — |
| `ff_-40c_3.30v` | 13.99 | 13.99 | +0.000% | 10.70 | — | — |
| `ff_-40c_3.63v` | 14.20 | 14.20 | +0.000% | 10.30 | — | — |
| `ff_27c_2.97v` | 11.79 | 11.80 | +0.085% | 8.97 | — | — |
| `ff_27c_3.30v` | 12.10 | 12.11 | +0.083% | 8.70 | — | — |
| `ff_27c_3.63v` | 12.37 | 12.37 | +0.000% | 8.40 | — | — |
| `ff_125c_2.97v` | 9.58 | 9.58 | +0.000% | 6.50 | — | — |
| `ff_125c_3.30v` | 9.93 | 9.93 | +0.000% | 6.33 | — | — |
| `ff_125c_3.63v` | 10.25 | 10.25 | +0.000% | 6.14 | — | — |
| `ss_-40c_2.97v` | 22.42 | 22.42 | +0.000% | 20.77 | — | — |
| `ss_-40c_3.30v` | 22.80 | 22.80 | +0.000% | 20.46 | — | — |
| `ss_-40c_3.63v` | 23.11 | 23.11 | +0.000% | 20.08 | — | — |
| `ss_27c_2.97v` | 19.57 | 19.57 | +0.000% | 17.62 | — | — |
| `ss_27c_3.30v` | 20.02 | 20.02 | +0.000% | 17.43 | — | — |
| `ss_27c_3.63v` | 20.41 | 20.41 | +0.000% | 17.17 | — | — |
| `ss_125c_2.97v` | 16.30 | 16.30 | +0.000% | 13.98 | — | — |
| `ss_125c_3.30v` | 16.80 | 16.80 | +0.000% | 13.89 | — | — |
| `ss_125c_3.63v` | 17.25 | 17.25 | +0.000% | 13.75 | — | — |
| `fs_-40c_2.97v` | 15.69 | 15.69 | +0.000% | 13.52 | — | — |
| `fs_-40c_3.30v` | 15.98 | 15.98 | +0.000% | 13.15 | — | — |
| `fs_-40c_3.63v` | 16.22 | 16.22 | +0.000% | 12.74 | — | — |
| `fs_27c_2.97v` | 13.41 | 13.41 | +0.000% | 11.02 | — | — |
| `fs_27c_3.30v` | 13.75 | 13.75 | +0.000% | 10.77 | — | — |
| `fs_27c_3.63v` | 14.06 | 14.06 | +0.000% | 10.48 | — | — |
| `fs_125c_2.97v` | 10.80 | 10.80 | +0.000% | 8.13 | — | — |
| `fs_125c_3.30v` | 11.20 | 11.19 | -0.089% | 7.98 | — | — |
| `fs_125c_3.63v` | 11.55 | 11.55 | +0.000% | 7.81 | — | — |
| `sf_-40c_2.97v` | 19.91 | 19.91 | +0.000% | 17.72 | — | — |
| `sf_-40c_3.30v` | 20.25 | 20.25 | +0.000% | 17.38 | — | — |
| `sf_-40c_3.63v` | 20.53 | 20.53 | +0.000% | 16.98 | — | — |
| `sf_27c_2.97v` | 17.46 | 17.46 | +0.000% | 15.01 | — | — |
| `sf_27c_3.30v` | 17.86 | 17.86 | +0.000% | 14.78 | — | — |
| `sf_27c_3.63v` | 18.21 | 18.21 | +0.000% | 14.51 | — | — |
| `sf_125c_2.97v` | 14.62 | 14.62 | +0.000% | 11.84 | — | — |
| `sf_125c_3.30v` | 15.06 | 15.06 | +0.000% | 11.72 | — | — |
| `sf_125c_3.63v` | 15.47 | 15.47 | +0.000% | 11.56 | — | — |
| `res_ff_-40c_2.97v` | 17.78 | 17.78 | +0.000% | 15.59 | — | — |
| `res_ff_-40c_3.30v` | 18.09 | 18.09 | +0.000% | 15.23 | — | — |
| `res_ff_-40c_3.63v` | 18.34 | 18.34 | +0.000% | 14.83 | — | — |
| `res_ff_27c_2.97v` | 15.40 | 15.40 | +0.000% | 12.98 | — | — |
| `res_ff_27c_3.30v` | 15.78 | 15.78 | +0.000% | 12.74 | — | — |
| `res_ff_27c_3.63v` | 16.10 | 16.10 | +0.000% | 12.45 | — | — |
| `res_ff_125c_2.97v` | 12.67 | 12.67 | +0.000% | 9.95 | — | — |
| `res_ff_125c_3.30v` | 13.09 | 13.09 | +0.000% | 9.81 | — | — |
| `res_ff_125c_3.63v` | 13.47 | 13.47 | +0.000% | 9.64 | — | — |
| `res_ss_-40c_2.97v` | 17.78 | 17.78 | +0.000% | 15.59 | — | — |
| `res_ss_-40c_3.30v` | 18.09 | 18.09 | +0.000% | 15.23 | — | — |
| `res_ss_-40c_3.63v` | 18.34 | 18.34 | +0.000% | 14.83 | — | — |
| `res_ss_27c_2.97v` | 15.40 | 15.40 | +0.000% | 12.98 | — | — |
| `res_ss_27c_3.30v` | 15.78 | 15.78 | +0.000% | 12.74 | — | — |
| `res_ss_27c_3.63v` | 16.10 | 16.10 | +0.000% | 12.45 | — | — |
| `res_ss_125c_2.97v` | 12.67 | 12.67 | +0.000% | 9.95 | — | — |
| `res_ss_125c_3.30v` | 13.09 | 13.09 | +0.000% | 9.81 | — | — |
| `res_ss_125c_3.63v` | 13.47 | 13.47 | +0.000% | 9.64 | — | — |
| `bjt_ff_-40c_2.97v` | 17.78 | 17.78 | +0.000% | 15.59 | — | — |
| `bjt_ff_-40c_3.30v` | 18.09 | 18.09 | +0.000% | 15.23 | — | — |
| `bjt_ff_-40c_3.63v` | 18.34 | 18.34 | +0.000% | 14.83 | — | — |
| `bjt_ff_27c_2.97v` | 15.40 | 15.40 | +0.000% | 12.98 | — | — |
| `bjt_ff_27c_3.30v` | 15.78 | 15.78 | +0.000% | 12.74 | — | — |
| `bjt_ff_27c_3.63v` | 16.10 | 16.10 | +0.000% | 12.45 | — | — |
| `bjt_ff_125c_2.97v` | 12.67 | 12.67 | +0.000% | 9.95 | — | — |
| `bjt_ff_125c_3.30v` | 13.09 | 13.09 | +0.000% | 9.81 | — | — |
| `bjt_ff_125c_3.63v` | 13.47 | 13.47 | +0.000% | 9.64 | — | — |
| `bjt_ss_-40c_2.97v` | 17.78 | 17.78 | +0.000% | 15.59 | — | — |
| `bjt_ss_-40c_3.30v` | 18.09 | 18.09 | +0.000% | 15.23 | — | — |
| `bjt_ss_-40c_3.63v` | 18.34 | 18.34 | +0.000% | 14.83 | — | — |
| `bjt_ss_27c_2.97v` | 15.40 | 15.40 | +0.000% | 12.98 | — | — |
| `bjt_ss_27c_3.30v` | 15.78 | 15.78 | +0.000% | 12.74 | — | — |
| `bjt_ss_27c_3.63v` | 16.10 | 16.10 | +0.000% | 12.45 | — | — |
| `bjt_ss_125c_2.97v` | 12.67 | 12.67 | +0.000% | 9.95 | — | — |
| `bjt_ss_125c_3.30v` | 13.09 | 13.09 | +0.000% | 9.81 | — | — |
| `bjt_ss_125c_3.63v` | 13.47 | 13.47 | +0.000% | 9.64 | — | — |

### Part A — crossing time at the nominal bias (µs)

| point | schematic local | schematic batch | Δ rel | postlayout local | postlayout batch | Δ rel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `tt_-40c_2.97v` | 3.48 | 3.48 | +0.000% | 3.13 | — | — |
| `tt_-40c_3.30v` | 3.56 | 3.56 | +0.000% | 3.07 | — | — |
| `tt_-40c_3.63v` | 3.63 | 3.63 | +0.000% | 3.00 | — | — |
| `tt_27c_2.97v` | 3.02 | 3.02 | +0.000% | 2.63 | — | — |
| `tt_27c_3.30v` | 3.11 | 3.11 | +0.000% | 2.59 | — | — |
| `tt_27c_3.63v` | 3.19 | 3.19 | +0.000% | 2.55 | — | — |
| `tt_125c_2.97v` | 2.47 | 2.47 | +0.000% | 2.03 | — | — |
| `tt_125c_3.30v` | 2.56 | 2.56 | +0.000% | 2.01 | — | — |
| `tt_125c_3.63v` | 2.65 | 2.65 | +0.000% | 1.99 | — | — |
| `ff_-40c_2.97v` | 2.68 | 2.68 | +0.000% | 2.23 | — | — |
| `ff_-40c_3.30v` | 2.75 | 2.75 | +0.000% | 2.16 | — | — |
| `ff_-40c_3.63v` | 2.80 | 2.80 | +0.000% | 2.10 | — | — |
| `ff_27c_2.97v` | 2.31 | 2.31 | +0.000% | 1.82 | — | — |
| `ff_27c_3.30v` | 2.38 | 2.38 | +0.000% | 1.78 | — | — |
| `ff_27c_3.63v` | 2.45 | 2.45 | +0.000% | 1.73 | — | — |
| `ff_125c_2.97v` | 1.86 | 1.86 | +0.000% | 1.34 | — | — |
| `ff_125c_3.30v` | 1.93 | 1.93 | +0.000% | 1.31 | — | — |
| `ff_125c_3.63v` | 2.01 | — | — | 1.28 | — | — |
| `ss_-40c_2.97v` | 4.41 | 4.41 | +0.000% | 4.17 | — | — |
| `ss_-40c_3.30v` | 4.50 | 4.50 | +0.000% | 4.12 | — | — |
| `ss_-40c_3.63v` | 4.59 | 4.59 | +0.000% | 4.06 | — | — |
| `ss_27c_2.97v` | 3.86 | 3.86 | +0.000% | 3.57 | — | — |
| `ss_27c_3.30v` | 3.96 | 3.96 | +0.000% | 3.54 | — | — |
| `ss_27c_3.63v` | 4.06 | 4.06 | +0.000% | 3.50 | — | — |
| `ss_125c_2.97v` | 3.20 | 3.20 | +0.000% | 2.85 | — | — |
| `ss_125c_3.30v` | 3.30 | 3.30 | +0.000% | 2.84 | — | — |
| `ss_125c_3.63v` | 3.41 | 3.41 | +0.000% | 2.82 | — | — |
| `fs_-40c_2.97v` | 3.07 | 3.07 | +0.000% | 2.72 | — | — |
| `fs_-40c_3.30v` | 3.14 | 3.14 | +0.000% | 2.66 | — | — |
| `fs_-40c_3.63v` | 3.20 | 3.20 | +0.000% | 2.59 | — | — |
| `fs_27c_2.97v` | 2.63 | 2.63 | +0.000% | 2.24 | — | — |
| `fs_27c_3.30v` | 2.71 | 2.71 | +0.000% | 2.20 | — | — |
| `fs_27c_3.63v` | 2.78 | 2.78 | +0.000% | 2.15 | — | — |
| `fs_125c_2.97v` | 2.10 | 2.10 | +0.000% | 1.67 | — | — |
| `fs_125c_3.30v` | 2.19 | 2.19 | +0.000% | 1.65 | — | — |
| `fs_125c_3.63v` | 2.27 | 2.27 | +0.000% | 1.62 | — | — |
| `sf_-40c_2.97v` | 3.91 | 3.91 | +0.000% | 3.55 | — | — |
| `sf_-40c_3.30v` | 3.99 | 3.99 | +0.000% | 3.50 | — | — |
| `sf_-40c_3.63v` | 4.07 | 4.07 | +0.000% | 3.44 | — | — |
| `sf_27c_2.97v` | 3.43 | 3.43 | +0.000% | 3.03 | — | — |
| `sf_27c_3.30v` | 3.53 | 3.53 | +0.000% | 3.00 | — | — |
| `sf_27c_3.63v` | 3.61 | 3.61 | +0.000% | 2.96 | — | — |
| `sf_125c_2.97v` | 2.86 | 2.86 | +0.000% | 2.41 | — | — |
| `sf_125c_3.30v` | 2.96 | 2.96 | +0.000% | 2.39 | — | — |
| `sf_125c_3.63v` | 3.05 | 3.05 | +0.000% | 2.37 | — | — |
| `res_ff_-40c_2.97v` | 3.48 | 3.48 | +0.000% | 3.13 | — | — |
| `res_ff_-40c_3.30v` | 3.56 | 3.56 | +0.000% | 3.07 | — | — |
| `res_ff_-40c_3.63v` | 3.63 | 3.63 | +0.000% | 3.00 | — | — |
| `res_ff_27c_2.97v` | 3.02 | 3.02 | +0.000% | 2.63 | — | — |
| `res_ff_27c_3.30v` | 3.11 | 3.11 | +0.000% | 2.59 | — | — |
| `res_ff_27c_3.63v` | 3.19 | 3.19 | +0.000% | 2.55 | — | — |
| `res_ff_125c_2.97v` | 2.47 | — | — | 2.03 | — | — |
| `res_ff_125c_3.30v` | 2.56 | — | — | 2.01 | — | — |
| `res_ff_125c_3.63v` | 2.65 | — | — | 1.99 | — | — |
| `res_ss_-40c_2.97v` | 3.48 | — | — | 3.13 | — | — |
| `res_ss_-40c_3.30v` | 3.56 | — | — | 3.07 | — | — |
| `res_ss_-40c_3.63v` | 3.63 | — | — | 3.00 | — | — |
| `res_ss_27c_2.97v` | 3.02 | — | — | 2.63 | — | — |
| `res_ss_27c_3.30v` | 3.11 | — | — | 2.59 | — | — |
| `res_ss_27c_3.63v` | 3.19 | — | — | 2.55 | — | — |
| `res_ss_125c_2.97v` | 2.47 | — | — | 2.03 | — | — |
| `res_ss_125c_3.30v` | 2.56 | — | — | 2.01 | — | — |
| `res_ss_125c_3.63v` | 2.65 | — | — | 1.99 | — | — |
| `bjt_ff_-40c_2.97v` | 3.48 | — | — | 3.13 | — | — |
| `bjt_ff_-40c_3.30v` | 3.56 | — | — | 3.07 | — | — |
| `bjt_ff_-40c_3.63v` | 3.63 | — | — | 3.00 | — | — |
| `bjt_ff_27c_2.97v` | 3.02 | — | — | 2.63 | — | — |
| `bjt_ff_27c_3.30v` | 3.11 | — | — | 2.59 | — | — |
| `bjt_ff_27c_3.63v` | 3.19 | — | — | 2.55 | — | — |
| `bjt_ff_125c_2.97v` | 2.47 | — | — | 2.03 | — | — |
| `bjt_ff_125c_3.30v` | 2.56 | — | — | 2.01 | — | — |
| `bjt_ff_125c_3.63v` | 2.65 | — | — | 1.99 | — | — |
| `bjt_ss_-40c_2.97v` | 3.48 | — | — | 3.13 | — | — |
| `bjt_ss_-40c_3.30v` | 3.56 | — | — | 3.07 | — | — |
| `bjt_ss_-40c_3.63v` | 3.63 | — | — | 3.00 | — | — |
| `bjt_ss_27c_2.97v` | 3.02 | — | — | 2.63 | — | — |
| `bjt_ss_27c_3.30v` | 3.11 | — | — | 2.59 | — | — |
| `bjt_ss_27c_3.63v` | 3.19 | — | — | 2.55 | — | — |
| `bjt_ss_125c_2.97v` | 2.47 | — | — | 2.03 | — | — |
| `bjt_ss_125c_3.30v` | 2.56 | — | — | 2.01 | — | — |
| `bjt_ss_125c_3.63v` | 2.65 | — | — | 1.99 | — | — |

### Part B — finite-width ladder at the stress bias (`trips` = `PGDG` reaches 1.0 V inside the dip)

| netlist | point | Part A crossing local / batch (µs) | 10 µs | 15 µs | 20 µs | 25 µs | 30 µs | 35 µs | 40 µs | 50 µs |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `schematic` | `ss_-40c_3.63v` | 23.11 / 23.11 | 3.63 V / — | 3.63 V / — | 3.52 V / — | **trips** (0.08 V) / — | **trips** (0.03 V) / — | **trips** (0.01 V) / — | **trips** (0.01 V) / — | **trips** (0.00 V) / — |
| `schematic` | `ss_-40c_3.30v` | 22.80 / 22.80 | 3.30 V / — | 3.30 V / — | 3.21 V / — | **trips** (0.06 V) / — | **trips** (0.02 V) / — | **trips** (0.01 V) / — | **trips** (0.00 V) / — | **trips** (0.00 V) / — |
| `schematic` | `ss_-40c_2.97v` | 22.42 / 22.42 | 2.97 V / — | 2.97 V / — | 2.90 V / — | **trips** (0.03 V) / — | **trips** (0.01 V) / — | **trips** (0.00 V) / — | **trips** (0.00 V) / — | **trips** (0.00 V) / — |

### 3.4 The earlier smoke exceptions, kept visible

A smoke comparison at 06:14 UTC on 2026-12-21 (an earlier builder step on #336) applied a relative bar of 1e-4 and recorded 11 Part B sampled extremes outside it, the largest of them a relative move of 1.09 %. That bar was recorded before the landed 10 mV-and-same-side bar (07:51 UTC) and is not this record's criterion; it is reported beside the Part B result so the exceptions are not superseded silently. By absolute move, the largest of those 11 is on `ndg_max`:

- Smoke, schematic: Applying that earlier bar to this record's smoke schematic rows gives **11 of 48** Part B sampled-extreme rows outside it, and **0** outside the landed bar; the largest absolute move is `d_schematic__stress__ff_125c_3.63v__15us` `ndg_max` 0.934924 V to 0.93174 V (-3.184e-03 V).
- Full command: no Part B deck was reached, so there is nothing to count under either bar.

### 3.5 What the differences are

- **Crossing times** (`t_trip`) differ in four raw rows of `full/measurements.csv`. Three `ff` points shifted by +0.01 µs and one `fs` point by −0.01 µs. Each relative difference was under 0.1%, within the 1% bar.
- **Part B sampled extremes** (`pgdg_min`, `ndg_max`, `pgdg_end`) depend on the last solver timestep inside the dip window. The largest absolute difference in the smoke was 3.184 mV on `ndg_max`, within the 10 mV limit. All samples stayed on the same side of the 1.0 V threshold as their local counterparts.
- **Settled values** (`pgdg_pre`, `ndg_pre`): DC operating points; they agree to the log's resolution or to 1e-10 V.

## 4. Fleet state and the refusal

33 once-a-minute readings between 2026-12-21 11:36:53Z and 2026-12-21 12:09:53Z: free vCPU between -32 and 144 of the 224 budget; 14 of them admitted no 16-vCPU job at all. Within the full command's own window, 14 of 28 readings showed the fleet at or over its vCPU budget; the longest unbroken stretch of them ran 5 minutes, 2026-12-21 11:57:29Z to 2026-12-21 12:01:37Z.

A reading of the fleet's own summary once a minute, `klt sim --list-jobs`, for the whole of both runs (every k-th line shown; the full log is `fleet-observations.txt`):

```
  2026-12-21T11:36:53Z  Instances: 10 of 50 (40 free) vCPUs in use: 160 of 224 (64 free) 
  2026-12-21T11:37:55Z  Instances: 9 of 50 (41 free) vCPUs in use: 144 of 224 (80 free) 
  2026-12-21T11:38:57Z  Instances: 12 of 50 (38 free) vCPUs in use: 192 of 224 (32 free) 
  2026-12-21T11:39:59Z  Instances: 12 of 50 (38 free) vCPUs in use: 192 of 224 (32 free) 
  2026-12-21T11:41:01Z  Instances: 7 of 50 (43 free) vCPUs in use: 112 of 224 (112 free) 
  2026-12-21T11:42:03Z  Instances: 5 of 50 (45 free) vCPUs in use: 80 of 224 (144 free) 
  2026-12-21T11:43:04Z  Instances: 8 of 50 (42 free) vCPUs in use: 128 of 224 (96 free) 
  2026-12-21T11:44:06Z  Instances: 6 of 50 (44 free) vCPUs in use: 96 of 224 (128 free) 
  2026-12-21T11:45:08Z  Instances: 12 of 50 (38 free) vCPUs in use: 192 of 224 (32 free) 
  2026-12-21T11:46:10Z  Instances: 10 of 50 (40 free) vCPUs in use: 160 of 224 (64 free) 
  2026-12-21T11:47:12Z  Instances: 8 of 50 (42 free) vCPUs in use: 128 of 224 (96 free) 
  2026-12-21T11:48:14Z  Instances: 7 of 50 (43 free) vCPUs in use: 112 of 224 (112 free) 
  2026-12-21T11:49:15Z  Instances: 5 of 50 (45 free) vCPUs in use: 80 of 224 (144 free) 
  2026-12-21T11:50:17Z  Instances: 7 of 50 (43 free) vCPUs in use: 112 of 224 (112 free) 
  2026-12-21T11:51:19Z  Instances: 11 of 50 (39 free) vCPUs in use: 176 of 224 (48 free) 
  2026-12-21T11:52:21Z  Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T11:53:23Z  Instances: 15 of 50 (35 free) vCPUs in use: 240 of 224 (-16 free) 
  2026-12-21T11:54:24Z  Instances: 15 of 50 (35 free) vCPUs in use: 240 of 224 (-16 free) 
  2026-12-21T11:55:26Z  Instances: 16 of 50 (34 free) vCPUs in use: 256 of 224 (-32 free) 
  2026-12-21T11:56:28Z  Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
  2026-12-21T11:57:29Z  Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T11:58:31Z  Instances: 15 of 50 (35 free) vCPUs in use: 240 of 224 (-16 free) 
  2026-12-21T11:59:33Z  Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T12:00:35Z  Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T12:01:37Z  Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T12:02:38Z  Instances: 11 of 50 (39 free) vCPUs in use: 176 of 224 (48 free) 
  2026-12-21T12:03:40Z  Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T12:04:42Z  Instances: 16 of 50 (34 free) vCPUs in use: 256 of 224 (-32 free) 
  2026-12-21T12:05:44Z  Instances: 10 of 50 (40 free) vCPUs in use: 160 of 224 (64 free) 
  2026-12-21T12:06:46Z  Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T12:07:49Z  Instances: 15 of 50 (35 free) vCPUs in use: 240 of 224 (-16 free) 
  2026-12-21T12:08:51Z  Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T12:09:53Z  Instances: 10 of 50 (40 free) vCPUs in use: 160 of 224 (64 free) 
```

**The refusal, as the fleet gave it.** The full command's request for deck #99 of 324 in the sweep's job order, `d_schematic__nominal__ff_125c_3.63v`, was staged at 11:58:39Z. klt submitted it as job `klt-sim-4a1d83647eea`, then waited out its full `--wait-for-capacity 600` budget without a launch and returned (klt exit 1):

```
batch backend failed: batch-fleet-provision.sh launch failed (exit 75): error: 224 vCPU already
running + 1 instance(s) of up to 32 vCPU exceeds BATCH_MAX_VCPU=224, and only 0 type(s) fit the
0 vCPU left (floor 2) — the spot quota is shared with ci-spot (batch-fleet.md §vCPU budget)
(capacity wait budget of 600s exhausted after 6 launch attempt(s))
code: batch_no_capacity
```

The harness raises that as a `BatchResultError` for the deck. `runner.run_decks` hands deck results back in job order, so when its iterator reached deck #99 the run ended: exit 1 at 2026-12-21T12:10:06Z, 131 decks accepted, 1 refused, 192 never staged, Part B never reached. Every other request the command staged was accepted; there was no other refusal, no launch failure and no version or model-library mismatch.

To read the full stderr, run the following from the repository root on a fleet worker configured for the artifact broker.

```sh
manifest=manifests/artifacts/por-output-chain-deglitch-dwell-20261221-113654-0b127766.manifest.json
entry=por-output-chain-deglitch-dwell/20261221-113654-0b127766/full/refused/literal-full.stderr.txt
klt artifact get "$manifest#$entry" -o -
```

**This is a capacity condition, not a client/runner one.** The enforced match held on all 151 accepted reports of both runs. It clears on its own when the fleet is below its vCPU budget; the AC's instruction for this case is to record the job ID and the precise failure and re-park on that prerequisite, which is what the PR carrying this record does.

**Why the literal command is exposed to it.** The shipped per-deck path sends each deck as its own fleet job, sized up to 32 vCPU for a sub-second simulation, and resubmits only on the instance-count cap (`BATCH_MAX_CONCURRENT_INSTANCES`), not on the vCPU cap. A full grid is therefore 372 independent 600-second capacity waits, and one exhausted wait ends the run. Under a fleet held at its budget by other work (first paragraph of this section), that is a matter of how many decks are submitted before one wait runs out: here, the 99th. #810 tracks packing these decks into shared requests, which would cut the number of launches; it had not landed when this ran.

## 5. Artifact verification

- **Landed manifest** (PR #809), `manifests/artifacts/por-output-chain-deglitch-dwell-20261221-074305-11167b1.manifest.json`, 1,488 entries, against the broker: exit 0, `ok`, 1488 of 1488 entries ok (2026-12-21T12:08:23Z to 2026-12-21T12:43:57Z). It was run twice: a first pass gave `ok`, 1488 of 1488 objects ok, 2026-12-21T11:38:26Z to 2026-12-21T12:02:16Z, launched without exit-code capture (summary under `landed_manifest_first_pass` in `verify/summary.json`); the second pass is the retained result, with its exit status.
- **This record's manifest**, `manifests/artifacts/por-output-chain-deglitch-dwell-20261221-113654-0b127766.manifest.json`, against the broker after publication: exit 0, `ok`, 909 of 909 entries ok (2026-12-21T12:35:48Z to 2026-12-21T12:54:56Z)

The verification logs are under `verify/`.

## 6. Cross-run check

3 decks were measured by both runs, each on a different fleet job: 18 measurement pairs, 18 identical at the log's six significant digits, 0 absent on one side. The same deck measured twice by different Spot instances is itself a check that the fleet result does not depend on the instance. Rows: `cross-run.csv`.

## 7. Where the raw evidence is

Raw bytes are in the artifact store under [DR-030](../../../../spec/decision-records/DR-030-evidence-artifact-store.md), named by sha256 in the manifest of §5, entry prefix `por-output-chain-deglitch-dwell/20261221-113654-0b127766/`:

- `<run>/logs/<deck>.log`: the raw ngspice log, byte-exact as klt returned it;
- `<run>/decks/<deck>.spice`: the deck as submitted;
- `<run>/corner/<deck>.cir`: the corner deck the runner executed (PDK lines resolved to the runner's install);
- `<run>/jobs/<deck>/`: `request.json`, `report.json` and klt's `batch-receipt.json` of the deck's fleet job. On the shipped per-deck path each job carries exactly one deck, so a deck's request directory is its own name (`request_dir` in `jobs.csv`);
- `full/refused/`: the refused request (`request.json`, `body.spice`) and the command's captured stderr.

Git holds what git should: the comparison (`*/measurements.csv`, `*/jobs.csv`, `*/decks.csv`, `*/summary.json`, `*/tables.md`, `*/printed_table_diffs.json`), the smoke's verified `dwell_results.md`, stdout and timestamps for both commands, smoke stderr, the fleet log and this page. `*/events.jsonl` is not a driver log, because no driver ran: `tools/ledger_from_reports.py` wrote it after each run from what the run retained on disk (one `accepted` row per deck that has a report, naming that report's job), and the landed packager's three-way check (accepted index = replayed collector = ledger) passed on both runs.

## 8. Tools (`tools/`)

| file | role |
| --- | --- |
| `run_smoke.sh`, `run_full.sh` | the two acceptance commands, each in its own disposable clone, with timestamps and exit-status capture |
| `fleet_obs.sh` | the once-a-minute read-only fleet summary |
| `ledger_from_reports.py` | the per-deck ledger reconstructed from the retained reports and the captured stderr |
| `pipeline.sh`, `collect.sh`, `publish.sh` | rebuild the comparison outputs, stage the evidence through the landed tools, add what the packager does not carry (the refused request, captured output, verification logs), publish it and install the manifest |
| `render_readme.py`, `README.template.md` | stamp every number on this page from the comparison outputs and the run logs; the renderer refuses to leave a slot unfilled |
| `verify_manifest.sh` | `klt artifact verify` with start/end and exit-status capture |

Reused unchanged from the previous record: `compare_dwell.py`, `dwell_evidence.py`, `package_evidence.py`, `cross_check_runs.py` (`../batch-20261221-074305-11167b1/tools/`).
