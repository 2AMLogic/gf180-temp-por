# The packed dwell sweep through the shipped entry point on the batch fleet (#336)

This directory is the evidence for the acceptance criteria of
[#336](https://github.com/2AMLogic/gf180-temp-por/issues/336) after PR #813:
from one recorded source commit that includes #824 (the packed batch path),
the shipped smoke command and then the shipped full-grid command of the
dwell sweep, each run exactly as written with `--events PATH`, on the batch
fleet with the client/runner version check enforced, and compared with the
committed local record. It also carries the outstanding live-verification
criterion of #331.

- **Source commit of both runs**: `fa5f1455ac7d0de960b798c166cbd10ff6f2c850` (`origin/main` at the time of the run, the merge of #825; it includes #824. Each command ran in its own disposable detached clone at that commit.)
- **Local record**: the committed `control/decks/d_*` and `control/logs/d_*` at `2d7a0b19b80474ebab837ff512d13f052f935499` (2026-08-11, ngspice-46, `gf180mcuD@c6d73a35`) and the `dwell_results.md` generated from them
- **Client / runner**: klt `0.10.0` pinned with `--klt-pin 0.10.0` against a fleet runner of klt `0.10.0`, version check enforced
- **Tolerances and baseline**: recorded in [`tolerances.md`](tolerances.md) at 21:42Z, before the first submission; the bars are the landed ones, reused unchanged
- **Previous records**: [PR #813](../batch-20261221-113654-0b127766/README.md) ran the per-deck shipped commands (the smoke complete, the full command refused on fleet capacity after 131 decks); [PR #809](../batch-20261221-074305-11167b1/README.md) ran the grid through a custom driver

**Outcome in one paragraph.** Both shipped commands completed, in order, each
on its first and only launch. The smoke exited 0 with
20 of 20 decks (4 Part A, 16 Part B) on 20 fleet jobs. The full command, started after the smoke's reports had
passed the enforced-match check, exited 0 with 372 of 372 decks (324 Part A, 48 Part B) on 84 fleet jobs
in 26.0 min. Every accepted report of both runs was under an enforced
client/runner match (runner klt 0.10.0, client klt 0.10.0, `match`). Against the local record the full
command compares 1,107 schematic measurement rows with
0 outside the bars fixed beforehand; the schematic stress
arm's slowest crossing is 23.110 µs locally and 23.110 µs on the fleet, and the rule pins `T_dip,min(new)` at
30 µs on the fleet against 30 µs in the record. The
post-layout arm is reported as fresh data; no agreement with the stale record
is claimed (#324). This record's manifest was verified against the broker
(exit 0, `ok`, 1,488 of 1,488 entries ok (2026-12-21T22:39:30Z to 2026-12-21T23:04:17Z)).

## Verdict

| acceptance criterion (#336) | result | where |
| --- | --- | --- |
| From one commit that includes #824, the shipped smoke with `--events PATH`: exit 0, 20/20 decks accepted, version check enforced | **met**: exit 0, 20 of 20 decks (4 Part A, 16 Part B) on 20 fleet jobs; `runner_compatibility: match` on every report | §1, §2 |
| The same command without `--smoke` (new `--events` path) to completion: 372 decks, 324 probe and 48 ladder; no custom full-grid driver and no local-ngspice fallback | **met**: exit 0, 372 of 372 decks (324 Part A, 48 Part B) on 84 fleet jobs; every requested deck has a retained request, report and raw log | §1, §2, §7 |
| Retain per run: command, source commit, start/end, exit status, backend, client/runner versions, PDK/model/engine provenance, job IDs, event ledger, per-deck request, report and raw log, batch receipts | **met** | §1, §2, §7 |
| Tolerances and baseline recorded before submitting; landed bars reused; earlier smoke exceptions disclosed | **met** | `tolerances.md`, §3.5 |
| Both schematic bias arms across the complete PVT grid against input-identical local evidence, with absent measurements, ladder classifications and derived bounds; differences explained per DR-032 | **met** on both arms; 0 rows outside the bars; 0 ladder classification changes | §3.2–§3.6 |
| Post-layout results as fresh data, equivalence unverified until #324 | **met**: reported, not judged | §3.2, §3.3 |
| Append-only evidence in a new dated directory with its own DR-030 manifest; `klt artifact verify` of that manifest against the broker, retained | **met**: exit 0, `ok`, 1,488 of 1,488 entries ok (2026-12-21T22:39:30Z to 2026-12-21T23:04:17Z) | §5, §7 |
| Links from #331 and #336; the Judge records the verification marker naming the evidence head | left to the PR and the Judge | — |

## 1. The ordered command sequence

| run | command | started (UTC) | ended (UTC) | wall | decks | accepted | fleet jobs | exit |
| --- | --- | --- | --- | ---: | --- | ---: | --- | --- | ---: |
| `smoke` | the shipped entry point, `--backend batch --klt-pin 0.10.0 --events <new path>`, `--smoke`, no other arguments | 2026-12-21T21:43:06Z | 2026-12-21T21:58:25Z | 15.3 min | 4/4 Part A, 16/16 Part B | 20/20 (20 ledger rows) | 20 | `0` |
| `full` | the shipped entry point, `--backend batch --klt-pin 0.10.0 --events <new path>`, no other arguments | 2026-12-21T21:58:59Z | 2026-12-21T22:24:59Z | 26.0 min | 324/324 Part A, 48/48 Part B | 372/372 (372 ledger rows) | 84 | `0` |

The two commands, in order, with nothing else on the line:

```
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --events smoke.events.jsonl --smoke
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --events full.events.jsonl
```

- **No driver, no retry, no fallback.** Each command is the sweep's own `main()`, submitting through `runner.run_decks` as the harness does: on the batch backend every deck is given the sweep's `BATCH_DECK_TIMEOUT_S` of 120 s, under which the nine process corners of one (netlist, bias, temperature, supply) share one `klt sim --backend batch --wait-for-capacity 600` request, and so one fleet job. Nothing was resubmitted by hand and nothing ran on a local ngspice. The wrappers that ran them are `tools/run_smoke.sh` and `tools/run_full.sh`; their only additions are the start/end timestamps, the exit-status file and the output capture.
- **The ledgers are the shipped ones.** `--events` makes the command write one JSONL row per deck after each phase, from `runner.replay_decks` verifying the retained fleet artifacts. They are committed as [`smoke/events.jsonl`](smoke/events.jsonl) and [`full/events.jsonl`](full/events.jsonl); no ledger was reconstructed after the fact.
- **No `-j`.** The command's own default was used. The largest number of requests in flight at once is measured from the reports and given below.
- **Ordering.** The full command was started at 2026-12-21T21:58:59Z, after the smoke had exited 0 at 2026-12-21T21:58:25Z and its 20 reports had been checked for the enforced match (§2). The smoke's whole checkout was left untouched; the full command ran in a second clone.
- **Environment.** The host's own environment was used unchanged: no AWS configuration override. Before the run, nine `aws --profile batch-runner-submit` calls on this host succeeded and a tenth was refused by the API for an invalid filter parameter (so it, too, reached the service); none failed on credentials, so the instance-metadata retry settings an earlier session had needed were not applied.
- **Preflight for the pin.** The live launch template `eda-batch-runner` (default version 16, `ami-001472b34c8e75632`, read 2026-12-21T21:41Z) was the image whose runner had reported klt 0.10.0 in every accepted report of PR #813, so the client was pinned to 0.10.0. The run's own enforced check is the acceptance evidence, not that reading. The host's own `klt` is `0.10.11.dev33+gcaa7195755de`, which the runner's check refuses, so it was not used to submit.

Smoke timing: 20 accepted decks on 20 fleet jobs: Part A 4 jobs of 1 deck each, Part B 16 jobs of 1 deck each; first request submitted 21:43:19Z, last job terminal 21:58:18Z; per-job submit-to-terminal latency 66 s minimum, 122 s median, 567 s maximum; at most 8 requests in flight at once; median engine runtime per deck 0.28 s.

Full command timing: 372 accepted decks on 84 fleet jobs: Part A 36 jobs of 9 decks each, Part B 48 jobs of 1 deck each; first request submitted 21:59:11Z, last job terminal 22:24:55Z; per-job submit-to-terminal latency 55 s minimum, 112 s median, 620 s maximum; at most 8 requests in flight at once; median engine runtime per deck 0.37 s.

## 2. What the fleet ran (the enforced match)

Both runs passed the enforced client/runner, model-library and PDK-stamp checks. The job ledgers give the following outcomes for the jobs that carried accepted decks. A Part A job of the full command carried nine decks, a Part B job one; the smoke's jobs carried one deck each. [Smoke jobs](smoke/jobs.csv) · [Full-run jobs](full/jobs.csv)

| Run | Job terminal states | Report statuses |
| --- | --- | --- |
| smoke | 16 `done`, 4 `failed` | 4 `error`, 16 `pass` |
| full | 69 `done`, 15 `failed` | 15 `error`, 69 `pass` |

The control accepts a ladder dip that ends before the output trips. In each of the following jobs the engine exited 0 and only `t_trip` was absent. The corresponding local log also lacks that measurement.

Smoke:

| deck | corner status | engine exit | error codes | absent measurements | local log also lacks it |
| --- | --- | ---: | --- | --- | --- |
| `d_schematic__stress__ff_125c_3.63v__10us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_2.97v__10us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_2.97v__15us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_2.97v__20us` | error | 0 | measurement | t_trip | True |

Full command:

| deck | corner status | engine exit | error codes | absent measurements | local log also lacks it |
| --- | --- | ---: | --- | --- | --- |
| `d_postlayout__stress__ss_-40c_2.97v__10us` | error | 0 | measurement | t_trip | True |
| `d_postlayout__stress__ss_-40c_2.97v__15us` | error | 0 | measurement | t_trip | True |
| `d_postlayout__stress__ss_-40c_3.30v__10us` | error | 0 | measurement | t_trip | True |
| `d_postlayout__stress__ss_-40c_3.30v__15us` | error | 0 | measurement | t_trip | True |
| `d_postlayout__stress__ss_-40c_3.63v__10us` | error | 0 | measurement | t_trip | True |
| `d_postlayout__stress__ss_-40c_3.63v__15us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_2.97v__10us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_2.97v__15us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_2.97v__20us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_3.30v__10us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_3.30v__15us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_3.30v__20us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_3.63v__10us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_3.63v__15us` | error | 0 | measurement | t_trip | True |
| `d_schematic__stress__ss_-40c_3.63v__20us` | error | 0 | measurement | t_trip | True |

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
| job terminal state | `done, failed` |
| report status | `error, pass` |
| availability zones | `us-east-1a, us-east-1b, us-east-1c, us-east-1d, us-east-1f` |
| instance type(s) | `c6i.4xlarge`, `c7i.4xlarge`, `c7i.8xlarge`, `m6i.4xlarge`, `m7i.4xlarge` |
| physical cores per instance | `16, 8` |
| distinct fleet jobs | 84 |

The runner checks `runner_compatibility` before simulation. The harness requires `match` on each accepted report, and the comparator's `enforced_match_ok` is true for both runs.

## 3. Comparison with the local record

Made with the landed `compare_dwell.py` (unchanged, imported from the PR #809 record's `tools/`), which reads the local record from git at `2d7a0b19b80474ebab837ff512d13f052f935499` and replays the harness's own collector on every retained fleet report. Its one layout-dependent call, the evidence reader, is replaced by this record's `tools/packed_evidence.py`, which reads the packed layout through `runner.replay_decks`; every bar, table and derived quantity is the landed one. Per deck, the submitted deck was compared with the committed local deck of the same name (`*/decks.csv`): all identical modulo the PDK install path and the PDK version header.

**Inputs.** `design/netlist/por_output_chain.spice`, `control/dwell_sweep.spice` and `testbench/tb.json` have the same sha256 at `fa5f1455ac7d0de960b798c166cbd10ff6f2c850` as at `2d7a0b19b80474ebab837ff512d13f052f935499`, as do the 194 committed schematic dwell decks and their logs, so the schematic arm is input-identical. `layout/postlayout/por_output_chain.spice` does not (#324), so the post-layout arm is not, and no post-layout agreement is claimed anywhere in this record.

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

0 printed Part A cells differ (0 of them by more than one unit in the last printed digit); 1 printed Part B cell differs, 0 of them in trips/no-trip classification. Every differing cell is listed in `smoke/printed_table_diffs.json`. Derived over the two smoke points: slowest stress-bias crossing 22.420 µs and `T_dip,min(new)` 25 µs, on both sides, and every trips/no-trip cell of both ladder points is the same on both sides. The smoke is not a pinned value.

### 3.2 Full command: raw measurements, both netlists

The full command accepted all 324 probe decks and 48 ladder decks.

Schematic, the arm equivalence is claimed for:

1,116 schematic measurement rows compared on both sides, 0 outside the bars; 0 missing on one side; 9 `t_trip` rows absent on both sides (ladder dips that end before the output trips).

| quantity | compared | identical at the log's 6 significant digits | largest abs diff | largest rel diff | outside the bar |
| --- | ---: | ---: | ---: | ---: | ---: |
| `pgdg_pre` | 186 | 186 | 0.000e+00 | 0.000e+00 | 0 |
| `ndg_pre` | 186 | 51 | -1.100e-10 | 2.358e-05 | 0 |
| `t_trip` | 177 | 173 | 1.000e-08 | -8.929e-04 | 0 |
| `pgdg_min` | 186 | 65 | 1.100e-03 | 1.055e-02 | 0 |
| `ndg_max` | 186 | 169 | -1.673e-03 | -2.770e-03 | 0 |
| `pgdg_end` | 186 | 64 | 2.000e-05 | 1.405e-04 | 0 |

Post-layout, reported as fresh data and not judged, because the DUT is not the record's (#324):

1,107 post-layout measurement rows compared on both sides, 208 outside the bars; 3 missing on one side. Every crossing time differs, by 4.2 % to 7.8 %:

| quantity | compared | identical at the log's 6 significant digits | largest abs diff | largest rel diff | outside the bar |
| --- | ---: | ---: | ---: | ---: | ---: |
| `pgdg_pre` | 186 | 186 | 0.000e+00 | 0.000e+00 | 0 |
| `ndg_pre` | 186 | 0 | 5.433e-08 | 1.517e-02 | 0 |
| `t_trip` | 177 | 0 | -9.000e-07 | -7.812e-02 | 177 |
| `pgdg_min` | 186 | 0 | -2.336e+00 | 1.014e+00 | 4 |
| `ndg_max` | 186 | 148 | 5.215e-02 | 3.503e-02 | 22 |
| `pgdg_end` | 186 | 0 | -2.310e+00 | 1.003e+00 | 5 |

### 3.3 Coverage by arm, and what each complete arm derives

| netlist | bias | Part A decks accepted | complete | slowest crossing over the accepted points, local / batch (µs) | Δ rel | bar (rel ≤ 1 %) |
| --- | --- | ---: | --- | ---: | ---: | --- |
| `schematic` | stress | 81 / 81 | yes | 23.110 / 23.110 | +0.000 % | met |
| `schematic` | nominal | 81 / 81 | yes | 4.590 / 4.590 | +0.000 % | met |
| `postlayout` | stress | 81 / 81 | yes | 20.770 / 19.900 | -4.189 % | fresh data, not judged |
| `postlayout` | nominal | 81 / 81 | yes | 4.170 / 3.990 | -4.317 % | fresh data, not judged |

- **Stress arm, schematic (complete, 81 of 81 points).** This is the arm `T_dip,min(new)` is pinned from. Its slowest crossing is 23.110 µs locally and 23.110 µs on the fleet, inside the 1 % bar, and its ladder points are compared with the record's below.
- **Nominal arm, schematic (complete, 81 of 81 points).** The arm that measures the 1/I_BIAS scaling the rule argues from; its slowest crossing is compared on the same bar.
- **Derived bounds.** The rule takes the slowest crossing over both netlists, so the batch value below is the batch grid's own, with the post-layout arm that is not the record's:

| quantity | local record | batch (this run) | same |
| --- | ---: | ---: | --- |
| slowest stress-bias crossing, both netlists (µs) | 23.110 | 23.110 | yes |
| `T_dip,min(new)` from it (µs) | 30 | 30 | yes |
| realized margin | 29.81 % | 29.81 % | — |
| schematic ladder points | `ss_-40c_3.63v`, `ss_-40c_3.30v`, `ss_-40c_2.97v` | `ss_-40c_3.63v`, `ss_-40c_3.30v`, `ss_-40c_2.97v` | yes |
| postlayout ladder points | `ss_-40c_2.97v`, `ss_-40c_3.30v`, `ss_-40c_3.63v` | `ss_-40c_2.97v`, `ss_-40c_3.30v`, `ss_-40c_3.63v` | yes |
| points that never trip, schematic | 0 | 0 | yes |
| points that never trip, postlayout | 0 | 0 | yes |

Over the schematic arm alone the batch slowest crossing of 23.110 µs would give the bound 30 µs under the same rule.

### 3.4 The ladder, at the control's stated resolution

48 printed Part B cells, 0 of them schematic and differing; 0 schematic cells changed trips/no-trip classification, and 3 ladder points tripped first at a different width (all of them post-layout).

| netlist | point | Part A crossing local / batch (µs) | first tripping width local / batch | same |
| --- | --- | ---: | ---: | --- |
| `schematic` | `ss_-40c_3.63v` | 23.11 / 23.11 | 25 µs / 25 µs | yes |
| `schematic` | `ss_-40c_3.30v` | 22.80 / 22.80 | 25 µs / 25 µs | yes |
| `schematic` | `ss_-40c_2.97v` | 22.42 / 22.42 | 25 µs / 25 µs | yes |
| `postlayout` | `ss_-40c_2.97v` | 20.77 / 19.90 | 25 µs / 20 µs | **no** |
| `postlayout` | `ss_-40c_3.30v` | 20.46 / 19.57 | 25 µs / 20 µs | **no** |
| `postlayout` | `ss_-40c_3.63v` | 20.08 / 19.18 | 25 µs / 20 µs | **no** |

### 3.5 The earlier smoke exceptions, kept visible

A smoke comparison at 06:14 UTC on 2026-12-21 (an earlier builder step on #336) applied a relative bar of 1e-4 and recorded 11 Part B sampled extremes outside it. That bar was recorded before the landed 10 mV-and-same-side bar (07:51 UTC) and is not this record's criterion; it is reported beside the Part B result so the exceptions are not superseded silently.

- Smoke, schematic: Applying that earlier bar to this record's smoke schematic rows gives **11 of 48** Part B sampled-extreme rows outside it, and **0** outside the landed bar; the largest absolute move is `d_schematic__stress__ff_125c_3.63v__15us` `ndg_max` 0.934924 V to 0.93174 V (-3.184e-03 V).
- Full command, schematic: Applying that earlier bar to this record's full schematic rows gives **11 of 72** Part B sampled-extreme rows outside it, and **0** outside the landed bar; the largest absolute move is `d_schematic__stress__ss_-40c_2.97v__15us` `ndg_max` 0.60403 V to 0.602357 V (-1.673e-03 V).
- Full command, post-layout (fresh data): Applying that earlier bar to this record's full postlayout rows gives **66 of 72** Part B sampled-extreme rows outside it, and **31** outside the landed bar; the largest absolute move is `d_postlayout__stress__ss_-40c_3.30v__20us` `pgdg_min` 2.46635 V to 0.130556 V (-2.336e+00 V).

### 3.6 What the differences are

Smoke, schematic:

- **Crossing times** (`t_trip`, schematic): 16 of 16 rows identical at the log's six significant digits; no row differs.
- **Part B sampled extremes** (`pgdg_min`, `ndg_max`, `pgdg_end`, schematic): 48 rows; the largest absolute difference is 3.184 mV on `d_schematic__stress__ff_125c_3.63v__15us` `ndg_max`, within the 10 mV bar; every sample stayed on the same side of the 1.0 V threshold as its local counterpart.
- **Settled values** (`pgdg_pre`, `ndg_pre`, schematic): the largest absolute difference is 1.0e-10 V on `ndg_pre`; `ndg_pre` sits at the microvolt level, so only its absolute bar is meaningful.

Full command, schematic:

- **Crossing times** (`t_trip`, schematic): 173 of 177 rows identical at the log's six significant digits; the largest relative difference is 0.0893 % (`d_schematic__stress__fs_125c_3.30v`, -1.000e-08 s), within the 1 % bar.
- **Part B sampled extremes** (`pgdg_min`, `ndg_max`, `pgdg_end`, schematic): 72 rows; the largest absolute difference is 1.673 mV on `d_schematic__stress__ss_-40c_2.97v__15us` `ndg_max`, within the 10 mV bar; every sample stayed on the same side of the 1.0 V threshold as its local counterpart.
- **Settled values** (`pgdg_pre`, `ndg_pre`, schematic): the largest absolute difference is 1.1e-10 V on `ndg_pre`; `ndg_pre` sits at the microvolt level, so only its absolute bar is meaningful.

### Part A — crossing time at the stress bias (µs), local record vs batch (`full`)

| point | schematic local | schematic batch | Δ rel | postlayout local | postlayout batch | Δ rel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `tt_-40c_2.97v` | 17.78 | 17.78 | +0.000% | 15.59 | 14.83 | -4.875% |
| `tt_-40c_3.30v` | 18.09 | 18.09 | +0.000% | 15.23 | 14.46 | -5.056% |
| `tt_-40c_3.63v` | 18.34 | 18.34 | +0.000% | 14.83 | 14.05 | -5.260% |
| `tt_27c_2.97v` | 15.40 | 15.40 | +0.000% | 12.98 | 12.33 | -5.008% |
| `tt_27c_3.30v` | 15.78 | 15.78 | +0.000% | 12.74 | 12.07 | -5.259% |
| `tt_27c_3.63v` | 16.10 | 16.10 | +0.000% | 12.45 | 11.77 | -5.462% |
| `tt_125c_2.97v` | 12.67 | 12.67 | +0.000% | 9.95 | 9.41 | -5.427% |
| `tt_125c_3.30v` | 13.09 | 13.09 | +0.000% | 9.81 | 9.26 | -5.607% |
| `tt_125c_3.63v` | 13.47 | 13.47 | +0.000% | 9.64 | 9.07 | -5.913% |
| `ff_-40c_2.97v` | 13.73 | 13.74 | +0.073% | 11.08 | 10.43 | -5.866% |
| `ff_-40c_3.30v` | 13.99 | 13.99 | +0.000% | 10.70 | 10.05 | -6.075% |
| `ff_-40c_3.63v` | 14.20 | 14.20 | +0.000% | 10.30 | 9.63 | -6.505% |
| `ff_27c_2.97v` | 11.79 | 11.80 | +0.085% | 8.97 | 8.42 | -6.132% |
| `ff_27c_3.30v` | 12.10 | 12.11 | +0.083% | 8.70 | 8.14 | -6.437% |
| `ff_27c_3.63v` | 12.37 | 12.37 | +0.000% | 8.40 | 7.83 | -6.786% |
| `ff_125c_2.97v` | 9.58 | 9.58 | +0.000% | 6.50 | 6.06 | -6.769% |
| `ff_125c_3.30v` | 9.93 | 9.93 | +0.000% | 6.33 | 5.87 | -7.267% |
| `ff_125c_3.63v` | 10.25 | 10.25 | +0.000% | 6.14 | 5.67 | -7.655% |
| `ss_-40c_2.97v` | 22.42 | 22.42 | +0.000% | 20.77 | 19.90 | -4.189% |
| `ss_-40c_3.30v` | 22.80 | 22.80 | +0.000% | 20.46 | 19.57 | -4.350% |
| `ss_-40c_3.63v` | 23.11 | 23.11 | +0.000% | 20.08 | 19.18 | -4.482% |
| `ss_27c_2.97v` | 19.57 | 19.57 | +0.000% | 17.62 | 16.87 | -4.257% |
| `ss_27c_3.30v` | 20.02 | 20.02 | +0.000% | 17.43 | 16.65 | -4.475% |
| `ss_27c_3.63v` | 20.41 | 20.41 | +0.000% | 17.17 | 16.38 | -4.601% |
| `ss_125c_2.97v` | 16.30 | 16.30 | +0.000% | 13.98 | 13.35 | -4.506% |
| `ss_125c_3.30v` | 16.80 | 16.80 | +0.000% | 13.89 | 13.24 | -4.680% |
| `ss_125c_3.63v` | 17.25 | 17.25 | +0.000% | 13.75 | 13.09 | -4.800% |
| `fs_-40c_2.97v` | 15.69 | 15.69 | +0.000% | 13.52 | 12.85 | -4.956% |
| `fs_-40c_3.30v` | 15.98 | 15.98 | +0.000% | 13.15 | 12.47 | -5.171% |
| `fs_-40c_3.63v` | 16.22 | 16.22 | +0.000% | 12.74 | 12.05 | -5.416% |
| `fs_27c_2.97v` | 13.41 | 13.41 | +0.000% | 11.02 | 10.45 | -5.172% |
| `fs_27c_3.30v` | 13.75 | 13.75 | +0.000% | 10.77 | 10.18 | -5.478% |
| `fs_27c_3.63v` | 14.06 | 14.06 | +0.000% | 10.48 | 9.88 | -5.725% |
| `fs_125c_2.97v` | 10.80 | 10.80 | +0.000% | 8.13 | 7.68 | -5.535% |
| `fs_125c_3.30v` | 11.20 | 11.19 | -0.089% | 7.98 | 7.52 | -5.764% |
| `fs_125c_3.63v` | 11.55 | 11.55 | +0.000% | 7.81 | 7.33 | -6.146% |
| `sf_-40c_2.97v` | 19.91 | 19.91 | +0.000% | 17.72 | 16.87 | -4.797% |
| `sf_-40c_3.30v` | 20.25 | 20.25 | +0.000% | 17.38 | 16.51 | -5.006% |
| `sf_-40c_3.63v` | 20.53 | 20.53 | +0.000% | 16.98 | 16.11 | -5.124% |
| `sf_27c_2.97v` | 17.46 | 17.46 | +0.000% | 15.01 | 14.27 | -4.930% |
| `sf_27c_3.30v` | 17.86 | 17.86 | +0.000% | 14.78 | 14.02 | -5.142% |
| `sf_27c_3.63v` | 18.21 | 18.21 | +0.000% | 14.51 | 13.74 | -5.307% |
| `sf_125c_2.97v` | 14.62 | 14.62 | +0.000% | 11.84 | 11.23 | -5.152% |
| `sf_125c_3.30v` | 15.06 | 15.06 | +0.000% | 11.72 | 11.09 | -5.375% |
| `sf_125c_3.63v` | 15.47 | 15.47 | +0.000% | 11.56 | 10.91 | -5.623% |
| `res_ff_-40c_2.97v` | 17.78 | 17.78 | +0.000% | 15.59 | 14.83 | -4.875% |
| `res_ff_-40c_3.30v` | 18.09 | 18.09 | +0.000% | 15.23 | 14.46 | -5.056% |
| `res_ff_-40c_3.63v` | 18.34 | 18.34 | +0.000% | 14.83 | 14.05 | -5.260% |
| `res_ff_27c_2.97v` | 15.40 | 15.40 | +0.000% | 12.98 | 12.33 | -5.008% |
| `res_ff_27c_3.30v` | 15.78 | 15.78 | +0.000% | 12.74 | 12.07 | -5.259% |
| `res_ff_27c_3.63v` | 16.10 | 16.10 | +0.000% | 12.45 | 11.77 | -5.462% |
| `res_ff_125c_2.97v` | 12.67 | 12.67 | +0.000% | 9.95 | 9.41 | -5.427% |
| `res_ff_125c_3.30v` | 13.09 | 13.09 | +0.000% | 9.81 | 9.26 | -5.607% |
| `res_ff_125c_3.63v` | 13.47 | 13.47 | +0.000% | 9.64 | 9.07 | -5.913% |
| `res_ss_-40c_2.97v` | 17.78 | 17.78 | +0.000% | 15.59 | 14.83 | -4.875% |
| `res_ss_-40c_3.30v` | 18.09 | 18.09 | +0.000% | 15.23 | 14.46 | -5.056% |
| `res_ss_-40c_3.63v` | 18.34 | 18.34 | +0.000% | 14.83 | 14.05 | -5.260% |
| `res_ss_27c_2.97v` | 15.40 | 15.40 | +0.000% | 12.98 | 12.33 | -5.008% |
| `res_ss_27c_3.30v` | 15.78 | 15.78 | +0.000% | 12.74 | 12.07 | -5.259% |
| `res_ss_27c_3.63v` | 16.10 | 16.10 | +0.000% | 12.45 | 11.77 | -5.462% |
| `res_ss_125c_2.97v` | 12.67 | 12.67 | +0.000% | 9.95 | 9.41 | -5.427% |
| `res_ss_125c_3.30v` | 13.09 | 13.09 | +0.000% | 9.81 | 9.26 | -5.607% |
| `res_ss_125c_3.63v` | 13.47 | 13.47 | +0.000% | 9.64 | 9.07 | -5.913% |
| `bjt_ff_-40c_2.97v` | 17.78 | 17.78 | +0.000% | 15.59 | 14.83 | -4.875% |
| `bjt_ff_-40c_3.30v` | 18.09 | 18.09 | +0.000% | 15.23 | 14.46 | -5.056% |
| `bjt_ff_-40c_3.63v` | 18.34 | 18.34 | +0.000% | 14.83 | 14.05 | -5.260% |
| `bjt_ff_27c_2.97v` | 15.40 | 15.40 | +0.000% | 12.98 | 12.33 | -5.008% |
| `bjt_ff_27c_3.30v` | 15.78 | 15.78 | +0.000% | 12.74 | 12.07 | -5.259% |
| `bjt_ff_27c_3.63v` | 16.10 | 16.10 | +0.000% | 12.45 | 11.77 | -5.462% |
| `bjt_ff_125c_2.97v` | 12.67 | 12.67 | +0.000% | 9.95 | 9.41 | -5.427% |
| `bjt_ff_125c_3.30v` | 13.09 | 13.09 | +0.000% | 9.81 | 9.26 | -5.607% |
| `bjt_ff_125c_3.63v` | 13.47 | 13.47 | +0.000% | 9.64 | 9.07 | -5.913% |
| `bjt_ss_-40c_2.97v` | 17.78 | 17.78 | +0.000% | 15.59 | 14.83 | -4.875% |
| `bjt_ss_-40c_3.30v` | 18.09 | 18.09 | +0.000% | 15.23 | 14.46 | -5.056% |
| `bjt_ss_-40c_3.63v` | 18.34 | 18.34 | +0.000% | 14.83 | 14.05 | -5.260% |
| `bjt_ss_27c_2.97v` | 15.40 | 15.40 | +0.000% | 12.98 | 12.33 | -5.008% |
| `bjt_ss_27c_3.30v` | 15.78 | 15.78 | +0.000% | 12.74 | 12.07 | -5.259% |
| `bjt_ss_27c_3.63v` | 16.10 | 16.10 | +0.000% | 12.45 | 11.77 | -5.462% |
| `bjt_ss_125c_2.97v` | 12.67 | 12.67 | +0.000% | 9.95 | 9.41 | -5.427% |
| `bjt_ss_125c_3.30v` | 13.09 | 13.09 | +0.000% | 9.81 | 9.26 | -5.607% |
| `bjt_ss_125c_3.63v` | 13.47 | 13.47 | +0.000% | 9.64 | 9.07 | -5.913% |

### Part A — crossing time at the nominal bias (µs)

| point | schematic local | schematic batch | Δ rel | postlayout local | postlayout batch | Δ rel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `tt_-40c_2.97v` | 3.48 | 3.48 | +0.000% | 3.13 | 2.97 | -5.112% |
| `tt_-40c_3.30v` | 3.56 | 3.56 | +0.000% | 3.07 | 2.91 | -5.212% |
| `tt_-40c_3.63v` | 3.63 | 3.63 | +0.000% | 3.00 | 2.85 | -5.000% |
| `tt_27c_2.97v` | 3.02 | 3.02 | +0.000% | 2.63 | 2.50 | -4.943% |
| `tt_27c_3.30v` | 3.11 | 3.11 | +0.000% | 2.59 | 2.46 | -5.019% |
| `tt_27c_3.63v` | 3.19 | 3.19 | +0.000% | 2.55 | 2.41 | -5.490% |
| `tt_125c_2.97v` | 2.47 | 2.47 | +0.000% | 2.03 | 1.93 | -4.926% |
| `tt_125c_3.30v` | 2.56 | 2.56 | +0.000% | 2.01 | 1.90 | -5.473% |
| `tt_125c_3.63v` | 2.65 | 2.65 | +0.000% | 1.99 | 1.87 | -6.030% |
| `ff_-40c_2.97v` | 2.68 | 2.68 | +0.000% | 2.23 | 2.10 | -5.830% |
| `ff_-40c_3.30v` | 2.75 | 2.75 | +0.000% | 2.16 | 2.03 | -6.019% |
| `ff_-40c_3.63v` | 2.80 | 2.80 | +0.000% | 2.10 | 1.96 | -6.667% |
| `ff_27c_2.97v` | 2.31 | 2.31 | +0.000% | 1.82 | 1.72 | -5.495% |
| `ff_27c_3.30v` | 2.38 | 2.38 | +0.000% | 1.78 | 1.67 | -6.180% |
| `ff_27c_3.63v` | 2.45 | 2.45 | +0.000% | 1.73 | 1.61 | -6.936% |
| `ff_125c_2.97v` | 1.86 | 1.86 | +0.000% | 1.34 | 1.25 | -6.716% |
| `ff_125c_3.30v` | 1.93 | 1.93 | +0.000% | 1.31 | 1.22 | -6.870% |
| `ff_125c_3.63v` | 2.01 | 2.01 | +0.000% | 1.28 | 1.18 | -7.812% |
| `ss_-40c_2.97v` | 4.41 | 4.41 | +0.000% | 4.17 | 3.99 | -4.317% |
| `ss_-40c_3.30v` | 4.50 | 4.50 | +0.000% | 4.12 | 3.94 | -4.369% |
| `ss_-40c_3.63v` | 4.59 | 4.59 | +0.000% | 4.06 | 3.88 | -4.433% |
| `ss_27c_2.97v` | 3.86 | 3.86 | +0.000% | 3.57 | 3.41 | -4.482% |
| `ss_27c_3.30v` | 3.96 | 3.96 | +0.000% | 3.54 | 3.38 | -4.520% |
| `ss_27c_3.63v` | 4.06 | 4.06 | +0.000% | 3.50 | 3.34 | -4.571% |
| `ss_125c_2.97v` | 3.20 | 3.20 | +0.000% | 2.85 | 2.72 | -4.561% |
| `ss_125c_3.30v` | 3.30 | 3.30 | +0.000% | 2.84 | 2.71 | -4.577% |
| `ss_125c_3.63v` | 3.41 | 3.41 | +0.000% | 2.82 | 2.68 | -4.965% |
| `fs_-40c_2.97v` | 3.07 | 3.07 | +0.000% | 2.72 | 2.58 | -5.147% |
| `fs_-40c_3.30v` | 3.14 | 3.14 | +0.000% | 2.66 | 2.52 | -5.263% |
| `fs_-40c_3.63v` | 3.20 | 3.20 | +0.000% | 2.59 | 2.45 | -5.405% |
| `fs_27c_2.97v` | 2.63 | 2.63 | +0.000% | 2.24 | 2.13 | -4.911% |
| `fs_27c_3.30v` | 2.71 | 2.71 | +0.000% | 2.20 | 2.08 | -5.455% |
| `fs_27c_3.63v` | 2.78 | 2.78 | +0.000% | 2.15 | 2.03 | -5.581% |
| `fs_125c_2.97v` | 2.10 | 2.10 | +0.000% | 1.67 | 1.58 | -5.389% |
| `fs_125c_3.30v` | 2.19 | 2.19 | +0.000% | 1.65 | 1.56 | -5.455% |
| `fs_125c_3.63v` | 2.27 | 2.27 | +0.000% | 1.62 | 1.52 | -6.173% |
| `sf_-40c_2.97v` | 3.91 | 3.91 | +0.000% | 3.55 | 3.38 | -4.789% |
| `sf_-40c_3.30v` | 3.99 | 3.99 | +0.000% | 3.50 | 3.32 | -5.143% |
| `sf_-40c_3.63v` | 4.07 | 4.07 | +0.000% | 3.44 | 3.26 | -5.233% |
| `sf_27c_2.97v` | 3.43 | 3.43 | +0.000% | 3.03 | 2.89 | -4.620% |
| `sf_27c_3.30v` | 3.53 | 3.53 | +0.000% | 3.00 | 2.85 | -5.000% |
| `sf_27c_3.63v` | 3.61 | 3.61 | +0.000% | 2.96 | 2.80 | -5.405% |
| `sf_125c_2.97v` | 2.86 | 2.86 | +0.000% | 2.41 | 2.28 | -5.394% |
| `sf_125c_3.30v` | 2.96 | 2.96 | +0.000% | 2.39 | 2.26 | -5.439% |
| `sf_125c_3.63v` | 3.05 | 3.05 | +0.000% | 2.37 | 2.24 | -5.485% |
| `res_ff_-40c_2.97v` | 3.48 | 3.48 | +0.000% | 3.13 | 2.97 | -5.112% |
| `res_ff_-40c_3.30v` | 3.56 | 3.56 | +0.000% | 3.07 | 2.91 | -5.212% |
| `res_ff_-40c_3.63v` | 3.63 | 3.63 | +0.000% | 3.00 | 2.85 | -5.000% |
| `res_ff_27c_2.97v` | 3.02 | 3.02 | +0.000% | 2.63 | 2.50 | -4.943% |
| `res_ff_27c_3.30v` | 3.11 | 3.11 | +0.000% | 2.59 | 2.46 | -5.019% |
| `res_ff_27c_3.63v` | 3.19 | 3.19 | +0.000% | 2.55 | 2.41 | -5.490% |
| `res_ff_125c_2.97v` | 2.47 | 2.47 | +0.000% | 2.03 | 1.93 | -4.926% |
| `res_ff_125c_3.30v` | 2.56 | 2.56 | +0.000% | 2.01 | 1.90 | -5.473% |
| `res_ff_125c_3.63v` | 2.65 | 2.65 | +0.000% | 1.99 | 1.87 | -6.030% |
| `res_ss_-40c_2.97v` | 3.48 | 3.48 | +0.000% | 3.13 | 2.97 | -5.112% |
| `res_ss_-40c_3.30v` | 3.56 | 3.56 | +0.000% | 3.07 | 2.91 | -5.212% |
| `res_ss_-40c_3.63v` | 3.63 | 3.63 | +0.000% | 3.00 | 2.85 | -5.000% |
| `res_ss_27c_2.97v` | 3.02 | 3.02 | +0.000% | 2.63 | 2.50 | -4.943% |
| `res_ss_27c_3.30v` | 3.11 | 3.11 | +0.000% | 2.59 | 2.46 | -5.019% |
| `res_ss_27c_3.63v` | 3.19 | 3.19 | +0.000% | 2.55 | 2.41 | -5.490% |
| `res_ss_125c_2.97v` | 2.47 | 2.47 | +0.000% | 2.03 | 1.93 | -4.926% |
| `res_ss_125c_3.30v` | 2.56 | 2.56 | +0.000% | 2.01 | 1.90 | -5.473% |
| `res_ss_125c_3.63v` | 2.65 | 2.65 | +0.000% | 1.99 | 1.87 | -6.030% |
| `bjt_ff_-40c_2.97v` | 3.48 | 3.48 | +0.000% | 3.13 | 2.97 | -5.112% |
| `bjt_ff_-40c_3.30v` | 3.56 | 3.56 | +0.000% | 3.07 | 2.91 | -5.212% |
| `bjt_ff_-40c_3.63v` | 3.63 | 3.63 | +0.000% | 3.00 | 2.85 | -5.000% |
| `bjt_ff_27c_2.97v` | 3.02 | 3.02 | +0.000% | 2.63 | 2.50 | -4.943% |
| `bjt_ff_27c_3.30v` | 3.11 | 3.11 | +0.000% | 2.59 | 2.46 | -5.019% |
| `bjt_ff_27c_3.63v` | 3.19 | 3.19 | +0.000% | 2.55 | 2.41 | -5.490% |
| `bjt_ff_125c_2.97v` | 2.47 | 2.47 | +0.000% | 2.03 | 1.93 | -4.926% |
| `bjt_ff_125c_3.30v` | 2.56 | 2.56 | +0.000% | 2.01 | 1.90 | -5.473% |
| `bjt_ff_125c_3.63v` | 2.65 | 2.65 | +0.000% | 1.99 | 1.87 | -6.030% |
| `bjt_ss_-40c_2.97v` | 3.48 | 3.48 | +0.000% | 3.13 | 2.97 | -5.112% |
| `bjt_ss_-40c_3.30v` | 3.56 | 3.56 | +0.000% | 3.07 | 2.91 | -5.212% |
| `bjt_ss_-40c_3.63v` | 3.63 | 3.63 | +0.000% | 3.00 | 2.85 | -5.000% |
| `bjt_ss_27c_2.97v` | 3.02 | 3.02 | +0.000% | 2.63 | 2.50 | -4.943% |
| `bjt_ss_27c_3.30v` | 3.11 | 3.11 | +0.000% | 2.59 | 2.46 | -5.019% |
| `bjt_ss_27c_3.63v` | 3.19 | 3.19 | +0.000% | 2.55 | 2.41 | -5.490% |
| `bjt_ss_125c_2.97v` | 2.47 | 2.47 | +0.000% | 2.03 | 1.93 | -4.926% |
| `bjt_ss_125c_3.30v` | 2.56 | 2.56 | +0.000% | 2.01 | 1.90 | -5.473% |
| `bjt_ss_125c_3.63v` | 2.65 | 2.65 | +0.000% | 1.99 | 1.87 | -6.030% |

### Part B — finite-width ladder at the stress bias (`trips` = `PGDG` reaches 1.0 V inside the dip)

| netlist | point | Part A crossing local / batch (µs) | 10 µs | 15 µs | 20 µs | 25 µs | 30 µs | 35 µs | 40 µs | 50 µs |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `schematic` | `ss_-40c_3.63v` | 23.11 / 23.11 | 3.63 V / 3.63 V | 3.63 V / 3.63 V | 3.52 V / 3.52 V | **trips** (0.08 V) / **trips** (0.08 V) | **trips** (0.03 V) / **trips** (0.03 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `schematic` | `ss_-40c_3.30v` | 22.80 / 22.80 | 3.30 V / 3.30 V | 3.30 V / 3.30 V | 3.21 V / 3.21 V | **trips** (0.06 V) / **trips** (0.06 V) | **trips** (0.02 V) / **trips** (0.02 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `schematic` | `ss_-40c_2.97v` | 22.42 / 22.42 | 2.97 V / 2.97 V | 2.97 V / 2.97 V | 2.90 V / 2.90 V | **trips** (0.03 V) / **trips** (0.03 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `postlayout` | `ss_-40c_2.97v` | 20.77 / 19.90 | 2.97 V / 2.97 V | 2.96 V / 2.96 V | 2.55 V / **trips** (0.59 V) ⚠ | **trips** (0.02 V) / **trips** (0.02 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `postlayout` | `ss_-40c_3.30v` | 20.46 / 19.57 | 3.30 V / 3.30 V | 3.28 V / 3.27 V | 2.47 V / **trips** (0.13 V) ⚠ | **trips** (0.03 V) / **trips** (0.03 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `postlayout` | `ss_-40c_3.63v` | 20.08 / 19.18 | 3.63 V / 3.63 V | 3.58 V / 3.57 V | 1.37 V / **trips** (0.12 V) ⚠ | **trips** (0.04 V) / **trips** (0.04 V) | **trips** (0.02 V) / **trips** (0.02 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) |

## 4. Fleet state during the runs

40 once-a-minute readings between 2026-12-21 21:43:05Z and 2026-12-21 22:24:33Z: free vCPU between -32 and 176 of the 224 budget; 7 of them showed the fleet at or over its budget. A reading of the fleet's own summary once a minute, `klt sim --list-jobs`, from before the smoke started to the end of the full command (every k-th line shown; the full log is `fleet-observations.txt`):

```
  2026-12-21T21:43:05Z  Instances: 6 of 50 (44 free) vCPUs in use: 144 of 224 (80 free) 
  2026-12-21T21:44:11Z  Instances: 9 of 50 (41 free) vCPUs in use: 144 of 224 (80 free) 
  2026-12-21T21:45:14Z  Instances: 6 of 50 (44 free) vCPUs in use: 96 of 224 (128 free) 
  2026-12-21T21:46:19Z  Instances: 7 of 50 (43 free) vCPUs in use: 112 of 224 (112 free) 
  2026-12-21T21:47:25Z  Instances: 13 of 50 (37 free) vCPUs in use: 240 of 224 (-16 free) 
  2026-12-21T21:48:27Z  Instances: 9 of 50 (41 free) vCPUs in use: 160 of 224 (64 free) 
  2026-12-21T21:49:30Z  Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
  2026-12-21T21:50:33Z  Instances: 6 of 50 (44 free) vCPUs in use: 96 of 224 (128 free) 
  2026-12-21T21:51:35Z  Instances: 7 of 50 (43 free) vCPUs in use: 112 of 224 (112 free) 
  2026-12-21T21:52:36Z  Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
  2026-12-21T21:53:39Z  Instances: 9 of 50 (41 free) vCPUs in use: 144 of 224 (80 free) 
  2026-12-21T21:54:41Z  Instances: 10 of 50 (40 free) vCPUs in use: 192 of 224 (32 free) 
  2026-12-21T21:55:43Z  Instances: 6 of 50 (44 free) vCPUs in use: 96 of 224 (128 free) 
  2026-12-21T21:56:46Z  Instances: 9 of 50 (41 free) vCPUs in use: 144 of 224 (80 free) 
  2026-12-21T21:57:49Z  Instances: 13 of 50 (37 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T21:58:51Z  Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T22:00:09Z  Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
  2026-12-21T22:01:11Z  Instances: 11 of 50 (39 free) vCPUs in use: 176 of 224 (48 free) 
  2026-12-21T22:02:14Z  Instances: 9 of 50 (41 free) vCPUs in use: 144 of 224 (80 free) 
  2026-12-21T22:03:24Z  Instances: 8 of 50 (42 free) vCPUs in use: 128 of 224 (96 free) 
  2026-12-21T22:04:39Z  Instances: 6 of 50 (44 free) vCPUs in use: 96 of 224 (128 free) 
  2026-12-21T22:05:42Z  Instances: 8 of 50 (42 free) vCPUs in use: 128 of 224 (96 free) 
  2026-12-21T22:06:44Z  Instances: 7 of 50 (43 free) vCPUs in use: 112 of 224 (112 free) 
  2026-12-21T22:07:46Z  Instances: 6 of 50 (44 free) vCPUs in use: 96 of 224 (128 free) 
  2026-12-21T22:08:49Z  Instances: 11 of 50 (39 free) vCPUs in use: 176 of 224 (48 free) 
  2026-12-21T22:09:54Z  Instances: 10 of 50 (40 free) vCPUs in use: 160 of 224 (64 free) 
  2026-12-21T22:10:57Z  Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T22:12:00Z  Instances: 9 of 50 (41 free) vCPUs in use: 144 of 224 (80 free) 
  2026-12-21T22:13:03Z  Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T22:14:05Z  Instances: 13 of 50 (37 free) vCPUs in use: 224 of 224 (0 free) 
  2026-12-21T22:15:08Z  Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
  2026-12-21T22:16:11Z  Instances: 10 of 50 (40 free) vCPUs in use: 160 of 224 (64 free) 
  2026-12-21T22:17:14Z  Instances: 15 of 50 (35 free) vCPUs in use: 256 of 224 (-32 free) 
  2026-12-21T22:18:18Z  Instances: 7 of 50 (43 free) vCPUs in use: 112 of 224 (112 free) 
  2026-12-21T22:19:21Z  Instances: 6 of 50 (44 free) vCPUs in use: 96 of 224 (128 free) 
  2026-12-21T22:20:24Z  Instances: 6 of 50 (44 free) vCPUs in use: 96 of 224 (128 free) 
  2026-12-21T22:21:27Z  Instances: 8 of 50 (42 free) vCPUs in use: 128 of 224 (96 free) 
  2026-12-21T22:22:29Z  Instances: 6 of 50 (44 free) vCPUs in use: 96 of 224 (128 free) 
  2026-12-21T22:23:31Z  Instances: 8 of 50 (42 free) vCPUs in use: 128 of 224 (96 free) 
  2026-12-21T22:24:33Z  Instances: 3 of 50 (47 free) vCPUs in use: 48 of 224 (176 free) 
```

The packed path exposed the full command to 84 fleet jobs instead of the 372 the per-deck path launches, each with its own `--wait-for-capacity 600`.

## 5. Artifact verification

**This record's manifest**, `manifests/artifacts/por-output-chain-deglitch-dwell-20261221-214121-fa5f1455.manifest.json`, against the broker after publication: exit 0, `ok`, 1,488 of 1,488 entries ok (2026-12-21T22:39:30Z to 2026-12-21T23:04:17Z)

The run's log is under `verify/`. The two earlier manifests (#809, #813) were re-hashed against the broker in PR #813 and are not repeated here.

## 6. Cross-run check

12 decks were measured by both runs, each on a different fleet job: 69 measurement pairs, 69 identical at the log's six significant digits, 0 absent on one side. The same deck measured twice by different Spot instances is itself a check that the fleet result does not depend on the instance. Rows: `cross-run.csv`.

## 7. Where the raw evidence is

Raw bytes are in the artifact store under [DR-030](../../../../spec/decision-records/DR-030-evidence-artifact-store.md), named by sha256 in the manifest of §5, entry prefix `por-output-chain-deglitch-dwell/20261221-214121-fa5f1455/`:

- `<run>/logs/<deck>.log`: the raw ngspice log, byte-exact as klt returned it;
- `<run>/decks/<deck>.spice`: the deck as submitted;
- `<run>/corner/<deck>.cir`: the corner deck the runner executed (PDK lines resolved to the runner's install);
- `<run>/jobs/<request>/`: `request.json`, `report.json` and klt's `batch-receipt.json` of one fleet job. A Part A request directory of the full command is named for its first deck with a `+8` suffix and carries nine decks (`request_dir` in `jobs.csv` names it for every deck it carried); a Part B request carries one.

Git holds what git should: the comparison (`*/measurements.csv`, `*/jobs.csv`, `*/decks.csv`, `*/summary.json`, `*/tables.md`, `*/printed_table_diffs.json`), each run's verified `dwell_results.md`, both shipped event ledgers (`*/events.jsonl`), stdout and timestamps for both commands, the fleet log and this page. The landed packager's three-way check (accepted index = replayed collector = ledger) passed on both runs before anything was staged.

## 8. Tools (`tools/`)

| file | role |
| --- | --- |
| `run_smoke.sh`, `run_full.sh` | the two acceptance commands, each in its own disposable clone, with timestamps and exit-status capture |
| `fleet_obs.sh` | the once-a-minute read-only fleet summary |
| `packed_evidence.py` | the packed-layout evidence reader: rebuilds the run's roster from the sweep module of the commit that ran and replays every deck with `runner.replay_decks` |
| `compare_packed.py`, `cross_check.py`, `package_packed.py` | the landed comparator, cross-run check and packager, imported unchanged from the archived `tools/` with only `collect_evidence` swapped |
| `pipeline.sh`, `collect.sh`, `publish.sh` | rebuild the comparison outputs, stage and publish the evidence, add what the packager does not carry (captured output, verification logs) |
| `render_readme.py`, `README.template.md` | stamp every number on this page from the comparison outputs and the run logs; the renderer refuses to leave a slot unfilled |
| `verify_manifest.sh` | `klt artifact verify` with start/end and exit-status capture |

Reused unchanged: `compare_dwell.py`, `dwell_evidence.py`, `package_evidence.py`, `cross_check_runs.py` (`../batch-20261221-074305-11167b1/tools/`) and the table builders of `../batch-20261221-113654-0b127766/tools/render_readme.py`.
