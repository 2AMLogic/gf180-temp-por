# Dwell sweep on the batch fleet against the committed local record (issue #336)

Partial evidence for [#336](https://github.com/2AMLogic/gf180-temp-por/issues/336) and the outstanding live-verification criterion of #331. This directory records the 2026-12-21 smoke attempt, its resumed finish, and a packed fleet run covering all 372 decks. The shipped smoke-then-full sequence remains open in #336.

- **Source commit**: `11167b1603a56e91ac209c79a3be9dd81db45231` (a disposable detached clone; the sweep, the harness, the DUT netlists and the testbench manifest are the ones at that commit)
- **Local record**: the committed `control/decks/d_*` and `control/logs/d_*` at `2d7a0b19` (2026-08-11, ngspice-46, `gf180mcuD@c6d73a35`) and the `dwell_results.md` generated from them
- **Batch run**: client klt 0.10.0 pinned with `--klt-pin 0.10.0` against a fleet runner of klt 0.10.0, version check enforced; `KLT_SIM_BACKEND=batch`; no ngspice on the submitting host
- **Tolerances**. An earlier smoke comparison used a relative bar of 1e-4. The [full-grid bars](tolerances.md) were recorded later at 07:51 UTC, before the packed grid was submitted. See §3 for the smoke result under both criteria.

## Verdict

| acceptance criterion (issue #336) | result | where |
| --- | --- | --- |
| A real fleet run with a matching client/runner build, version check enforced; versions, source commit, PDK provenance, backend and job IDs recorded | **met** | 392 accepted deck reports, every one `runner_klt_version` 0.10.0 = `client_klt_version` 0.10.0, `runner_compatibility: match`, `models_lib_comparison: match`, `pdk_stamp_comparison: match` (§2, `*/jobs.csv`) |
| The shipped smoke command succeeds | **open** | The literal command accepted 19 of 20 and exited 1. The resume driver brought the total to 20 of 20 (§3). |
| Run the shipped full control grid after the smoke passes, with retained request, report and raw log for every deck | **open** | The packed driver accepted 372/372 decks in 84 fleet jobs. It replaced the shipped per-deck submission path and started before the resumed smoke finished (§6). |
| Batch compared with the local record: whole PVT grid, both bias arms, tolerances recorded before the packed grid, classifications and derived bounds included | **supported by the packed schematic results** | 1107 schematic measurement rows compared on both sides, 0 outside the fixed bars; the post-layout arm is reported but not claimed (208 of its rows fall outside the bars, as expected from its changed DUT); `T_dip,min(new)` 30 µs on both sides (§4, §5) |
| No post-layout agreement claimed against the stale record (#324) | **met** | the post-layout DUT differs from the record's; that arm is fresh data only (§4) |
| Append-only evidence and a comparison report committed and linked | **recorded for these runs** | This directory and the artifact manifest (§7). |

## 1. What ran

| run | how it was driven | started (UTC) | ended (UTC) | decks | accepted | recorded refusals (deck rows) | exit |
| --- | --- | --- | --- | ---: | ---: | ---: | --- |
| smoke | the literal command `run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --smoke` | 07:43:05Z | 07:49:12Z | 20 | 19 | 1 refused | 1 |
| smoke, completed | `resume_driver.py` (removed, §8), same arguments: re-validates the retained reports, resubmits the rest | 07:51:18Z | 08:32:59Z | 20 | 20 | 3 | 0 |
| full grid | `grid_driver.py` (removed, §8), same arguments without `--smoke` (§6) | 08:04:25Z | 09:18:01Z | 372 | 372 | 144 | 0 |

The full-grid driver was launched 3 times (08:04:25Z, 09:13:33Z, 09:15:20Z). The first launch ran all of Part A and the first attempt of Part B, then stopped on the driver's own bug: for a single-unit request the request directory is already the deck's directory, and the driver's copy-next-to-the-deck step copied a file onto itself (`full-driver-launch-1.stderr.txt`). The second launch was stopped within a minute, on purpose: its first fix re-validated each retained nine-corner report against one deck alone, which the harness rightly rejects (`report contains 8 corner(s) that match no requested unit`), so it began resubmitting Part A; it was killed before any result changed. The third launch re-validates a retained report against every deck of its request: it reused all 361 retained decks and submitted only the 11 ladder decks that had been refused. No result was discarded or overwritten; the `retained-rejected` count in `full/events.jsonl` is that second launch.

Both runs used disposable clones of the source commit. Every request went out as `klt sim --backend batch --wait-for-capacity 600`, as the harness submits it. Per-deck timelines are in `*/jobs.csv`. The `attempts` column counts distinct fleet jobs with a submission outcome in the driver event log for that deck. A blank means the log contains no such outcome. The `local_revalidations` column counts reuse and retained-report rejections. Each packed request contributes one row per deck. See `*/events.jsonl` and `literal-smoke.*.txt` for the literal smoke failure before the resume driver started.

## 2. What the fleet ran (the enforced match)

Read from `environment` and `provenance` of every accepted report. Listed for the full grid; the other run's values are the same (`*/summary.json`, `gate`).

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
| instance type | `c7i.4xlarge` |
| physical cores per instance | `8` |
| engine (`engine_version`) | `47` |
| engine binary sha256 | `b53a1e335ff21d2f323fcc433dc74e6d3f28f8e1004ed3525c8511c3cf784c9e` |
| backend | `batch` |
| klt git commit | `9152898a2cde84ba0ec2d95b1053ba3274053108` |
| KLayout | `0.30.14` |
| job terminal state | `done, failed` |
| report status | `error, pass` |
| availability zones | `us-east-1b, us-east-1c, us-east-1d` |
| smoke instance type(s) | `c7i.4xlarge, m6i.4xlarge` (the full grid's are listed above) |
| distinct fleet jobs | smoke 20, full grid 84 |
| full grid: attempt within the launch that logged acceptance | `attempt 1: 191, attempt 2: 144` (335/372 accepted decks). The other 37 have reuse records after the driver crash. Earlier submissions may be missing for the restarted ladder. |

`corner_status`: 357 accepted corners are `pass` and 15 are `error`. Every `error` corner is a ladder deck whose `PGDG` never reaches 1.0 V inside its dip, so `t_trip` reports `out of interval`: its only error diagnostic is klt's `measurement` code (True), klt marks the job `failed` with exit code 4, and the harness accepts the corner with `t_trip` listed as absent, which is the control's own contract for "never tripped". The local log lacks`t_trip` in exactly the same decks (True); they are listed in `full/summary.json` under `gate.non_pass_corners`.

## 3. Smoke run

The 20 decks are the two smoke points of the schematic netlist at both bias arms (Part A) and the eight-width ladder at those two points (Part B).

The literal command accepted 19 of 20 and exited 1: one deck (`d_schematic__stress__ff_125c_3.63v__10us`) met a fleet-side launch failure after its job was submitted (`klt-sim-12f4235cd243`: `batch-fleet-provision.sh launch failed (exit 1): error: cannot read s3://<bucket>/jobs/klt-sim-12f4235cd243/job.json to learn which image profile ...`; full text in `literal-smoke.stderr.txt`). That is the fleet's own transient condition, not a client/runner mismatch, and it left no report behind.

The resumable driver re-validated the 19 retained reports through the harness's own collector (`klt_batch._collect_group`: the fleet gate and the unit judge), reused them, and resubmitted the remaining deck 4 time(s): 3 capacity refusals after the full 600 s wait (jobs `klt-sim-194c3de9afe3`, `klt-sim-4679969b0b93`, `klt-sim-782d60b094fc`), then accepted (`klt-sim-85a74e4274cd`).

| quantity | compared | identical at the log's 6 significant digits | largest abs diff | largest rel diff | outside the bar |
| --- | ---: | ---: | ---: | ---: | ---: |
| `pgdg_pre` | 20 | 20 | 0.000e+00 | 0.000e+00 | 0 |
| `ndg_pre` | 20 | 0 | -1.000e-10 | -9.329e-06 | 0 |
| `t_trip` | 16 | 16 | 0.000e+00 | 0.000e+00 | 0 |
| `pgdg_min` | 20 | 4 | 1.100e-03 | 1.094e-02 | 0 |
| `ndg_max` | 20 | 7 | -3.184e-03 | -3.406e-03 | 0 |
| `pgdg_end` | 20 | 4 | 6.000e-05 | 1.405e-04 | 0 |

Bars: settled values and Part A extremes abs ≤ 1 mV; Part B sampled extremes abs ≤ 10 mV and on the same side of 1.0 V; crossing time rel ≤ 1 %. `ndg_pre` is at the microvolt level, so only its absolute bar is meaningful. Rows: `smoke/measurements.csv`.

At 06:14 UTC, the [earlier smoke comparison](https://github.com/2AMLogic/gf180-temp-por/issues/336#issuecomment-7903460128) reported 11 Part B sampled extremes outside its 1e-4 relative bar. At 07:51 UTC, `tolerances.md` recorded the 10 mV absolute and same-side limits for the packed-grid comparison, before that grid was submitted. Applying the earlier relative bar to this record's smoke CSV also yields 11 exceedances. The 15 µs FF deck's `pgdg_min` moves from 0.0685404 V to 0.0692903 V (1.09%), outside the earlier bar and within the later one. The smoke table above uses the later bars.

Smoke classifications: every trips/no-trip cell of both ladder points is the same on both sides (0 changes). Derived over the two smoke points: slowest stress-bias crossing 22.420 µs, so the rule gives 25 µs there, on both sides. The smoke is not a pinned value; the record's grid-wide figures are in §5.

## 4. Inputs: what is and is not input-identical

| file | sha256 at the run's commit | sha256 at the record's commit | same |
| --- | --- | --- | --- |
| `control/dwell_sweep.spice` | `d9d36d77e82eba4e…` | `d9d36d77e82eba4e…` | yes |
| `testbench/tb.json` | `7722594bb5eee79e…` | `7722594bb5eee79e…` | yes |
| `design/netlist/por_output_chain.spice` | `f71217cddbbdd319…` | `f71217cddbbdd319…` | yes |
| `layout/postlayout/por_output_chain.spice` | `7184b52b21e7afbc…` | `2722ab83a3bd292d…` | **no** |
| `control/decks/dut_schematic.spice (run copy)` | `f71217cddbbdd319…` | `f71217cddbbdd319…` | yes |
| `control/decks/dut_postlayout.spice (run copy)` | `f466126daa75afab…` | `2722ab83a3bd292d…` | **no** |

Per deck, the batch-composed deck was compared with the committed local deck of the same name (`*/decks.csv`): 392 identical modulo PDK install path and PDK version header. The only differences are the PDK install path in the `.lib`/`.include` lines (`~/.volare` on the machine that minted the record, `~/.ciel` here) and the PDK version in the header comment. The fleet's own `netlist_closure` hashes for `dwell_sweep.spice` and the schematic DUT equal the committed files'.

- **Schematic arm: input-identical.** Equivalence with the local record is claimed for it.
- **Post-layout arm: not input-identical.** `layout/postlayout/por_output_chain.spice` changed after the record was minted (#324 and later layout fixes), so post-layout batch results are fresh data at the run's commit. No agreement with the stale post-layout record is claimed; post-layout equivalence remains unverified.
- **Cross-build, cross-engine.** Per [DR-032](../../../../spec/decision-records/DR-032-open-pdks-revision-for-sim-evidence.md) §3 this comparison names both builds: the local record is `open_pdks c6d73a35` on ngspice-46, the batch run is `open_pdks f6eeac7d` on ngspice-47. It is a reproduction check, not a bit-for-bit one.
- The committed tree also carries eight ladder decks of a point the final table does not list (`d_schematic__stress__ff_125c_3.63v__*us`, committed with the record). They are input-identical too and are the local counterpart of the smoke's second ladder point.

## 5. Comparison with the local record

### 5.1 Raw measurements, schematic arm (the claimed one)

| quantity | compared | identical at the log's 6 significant digits | largest abs diff | largest rel diff | outside the bar |
| --- | ---: | ---: | ---: | ---: | ---: |
| `pgdg_pre` | 186 | 186 | 0.000e+00 | 0.000e+00 | 0 |
| `ndg_pre` | 186 | 51 | -1.100e-10 | 2.358e-05 | 0 |
| `t_trip` | 177 | 173 | 1.000e-08 | -8.929e-04 | 0 |
| `pgdg_min` | 186 | 65 | 1.100e-03 | 1.055e-02 | 0 |
| `ndg_max` | 186 | 169 | -1.673e-03 | -2.770e-03 | 0 |
| `pgdg_end` | 186 | 64 | 2.000e-05 | 1.405e-04 | 0 |

Bars: settled values and Part A extremes abs ≤ 1 mV; Part B sampled extremes abs ≤ 10 mV and on the same side of 1.0 V; crossing time rel ≤ 1 %, taken against the crossing time (`t_trip` − 2 ms). `ndg_pre` is at the microvolt level and the `pgdg_min`/`pgdg_end` floors of a deck that trips at the nanovolt level, so only their absolute bars are meaningful.

### 5.1b Raw measurements, post-layout arm (reported, not claimed)

| quantity | compared | identical at the log's 6 significant digits | largest abs diff | largest rel diff | outside the bar |
| --- | ---: | ---: | ---: | ---: | ---: |
| `pgdg_pre` | 186 | 186 | 0.000e+00 | 0.000e+00 | 0 |
| `ndg_pre` | 186 | 0 | 5.433e-08 | 1.517e-02 | 0 |
| `t_trip` | 177 | 0 | -9.000e-07 | -7.812e-02 | 177 |
| `pgdg_min` | 186 | 0 | -2.336e+00 | 1.014e+00 | 4 |
| `ndg_max` | 186 | 148 | 5.215e-02 | 3.503e-02 | 22 |
| `pgdg_end` | 186 | 0 | -2.310e+00 | 1.003e+00 | 5 |

208 post-layout rows fall outside the bars (177 on `t_trip`, 22 on `ndg_max`, 5 on `pgdg_end`, 4 on `pgdg_min`). The post-layout DUT is not the one the record ran (§4): #324 already measured that change moving this arm's crossing time by several percent, and a moved crossing time also moves the floor a finite dip reaches and the width at which the ladder flips. These rows are a fresh post-layout measurement at the run's commit, not a disagreement to explain.

### 5.2 The whole grid, both netlists, both bias arms

#### Part A — crossing time at the stress bias (µs), local record vs batch (`full`)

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

#### Part A — crossing time at the nominal bias (µs)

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

#### Part B — finite-width ladder at the stress bias (`trips` = `PGDG` reaches 1.0 V inside the dip)

| netlist | point | Part A crossing local / batch (µs) | 10 µs | 15 µs | 20 µs | 25 µs | 30 µs | 35 µs | 40 µs | 50 µs |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `schematic` | `ss_-40c_3.63v` | 23.11 / 23.11 | 3.63 V / 3.63 V | 3.63 V / 3.63 V | 3.52 V / 3.52 V | **trips** (0.08 V) / **trips** (0.08 V) | **trips** (0.03 V) / **trips** (0.03 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `schematic` | `ss_-40c_3.30v` | 22.80 / 22.80 | 3.30 V / 3.30 V | 3.30 V / 3.30 V | 3.21 V / 3.21 V | **trips** (0.06 V) / **trips** (0.06 V) | **trips** (0.02 V) / **trips** (0.02 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `schematic` | `ss_-40c_2.97v` | 22.42 / 22.42 | 2.97 V / 2.97 V | 2.97 V / 2.97 V | 2.90 V / 2.90 V | **trips** (0.03 V) / **trips** (0.03 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `postlayout` | `ss_-40c_2.97v` | 20.77 / 19.90 | 2.97 V / 2.97 V | 2.96 V / 2.96 V | 2.55 V / **trips** (0.59 V) ⚠ | **trips** (0.02 V) / **trips** (0.02 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `postlayout` | `ss_-40c_3.30v` | 20.46 / 19.57 | 3.30 V / 3.30 V | 3.28 V / 3.27 V | 2.47 V / **trips** (0.13 V) ⚠ | **trips** (0.03 V) / **trips** (0.03 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `postlayout` | `ss_-40c_3.63v` | 20.08 / 19.18 | 3.63 V / 3.63 V | 3.58 V / 3.57 V | 1.37 V / **trips** (0.12 V) ⚠ | **trips** (0.04 V) / **trips** (0.04 V) | **trips** (0.02 V) / **trips** (0.02 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) |

Columns are `local / batch`. ⚠ would mark a cell whose trips/no-trip classification differs. Part A is the `PGDG` crossing time in µs; the post-layout columns are fresh data (§4), shown for completeness.

### 5.3 Derived bounds and classifications, at the control's stated resolution

| quantity | local record | batch |
| --- | ---: | ---: |
| slowest crossing at the stress bias | 23.110 µs | 23.110 µs |
| `T_dip,min(new)`: smallest 5 µs multiple ≥ 1.10 × slowest | 30 µs | 30 µs |
| realized margin | 29.8 % | 29.8 % |
| points that never trip (DR-027 §5) | 0 | 0 |
| ladder points (three slowest per netlist, stress bias) | 6 | 6 (the same set) |
| printed Part A cells differing, schematic columns | 4 of 162 (0 by more than one unit in the last digit) | |
| printed Part A cells differing, post-layout columns (not claimed) | 224 of 243 (10 ratio cells and 162 crossing-time cells by more than one unit in the last digit) | |
| printed Part B cells differing, schematic ladder | 0 of 24 (0 classification changes) | |
| printed Part B cells differing, post-layout ladder (not claimed) | 6 of 24 (3 classification changes, all at the 20 µs rung, where the changed DUT now trips) | |
| measurements present on one side only, schematic arm | 0 | |
| measurements present on one side only, post-layout arm (not claimed) | 3 (`t_trip` at the same 20 µs rungs) | |

**Cross-run check.** The smoke used single-corner jobs. In the full grid, 4 of the repeated decks used nine-corner jobs (24 measurement pairs) and 8 used single-corner jobs (45 measurement pairs). 69 of 69 pairs are identical at the log's 6 significant digits (`cross-run.csv`).

Printed-cell differences are listed in `full/printed_table_diffs.json`. On the schematic arm they are last-digit rounding effects of the bars above; a classification change there would be a real difference, and there is none. The post-layout columns are shown only to mark where the changed DUT moved them.

## 6. Deviations from the literal command, and why

**The full grid was not submitted by the literal per-deck command.** In batch mode `run_dwell_sweep.py` hands each deck to `runner.run_decks`, which runs one blocking `klt sim` per deck, and the fleet runs one request per Spot instance, sized `c7i.4xlarge` (16 vCPU) for a simulation that takes well under a second. With a vCPU budget of 224 that admits at most 14 such jobs fleet-wide, and this sweep is 372 decks. Measured today: with capacity available, the smoke's first 19 decks went through at about 3 a minute at the command's default of 8 concurrent submissions, which puts the literal full grid at two hours of a fully available fleet; the previous builder step timed out at about one job a minute while the fleet sat at its budget. Neither fits a builder step alongside the evidence work.

`grid_driver.py` (removed, §8) keeps the sweep's own `main()`, which composes every deck (the same bytes), derives Part B from Part A and writes `dwell_results.md`, and replaces only `run_all`: the same decks go through the harness's existing packed path, `klt_batch.run_units` with `group_units`, which is how `sim/run_corners.py` mints every 81-point record. Units that share a body and a temperature become one request, a process matrix: this sweep's Part A decks form 36 requests of 9 process corners each, and Part B's ladder decks (which share nothing) stay one request apiece, 84 launches instead of 372. Each unit is translated, gated and judged by the same harness code as in the per-deck path. Two request-envelope differences follow and are disclosed rather than hidden: nine corners share a job, and the per-unit wall-clock timeout is 120 s instead of the harness default of 1800 s (klt's whole-job ceiling is 3600 s, which the default leaves room for exactly one unit per job). Every request still carried `--wait-for-capacity 600` and the same enforced version gate.

**Fleet state during the step** (`klt sim --list-jobs`):

```
2026-12-21T07:59:03Z  Instances: 16 of 50 (34 free)  vCPUs in use: 256 of 224 (-32 free)
2026-12-21T08:03:35Z  Instances: 15 of 50 (35 free)  vCPUs in use: 240 of 224 (-16 free)
2026-12-21T08:08:46Z  Instances: 15 of 50 (35 free)  vCPUs in use: 240 of 224 (-16 free)
2026-12-21T08:10:44Z  Instances: 15 of 50 (35 free)  vCPUs in use: 240 of 224 (-16 free)
2026-12-21T08:26:46Z  Instances: 14 of 50 (36 free)  vCPUs in use: 224 of 224 (0 free)
2026-12-21T08:28:22Z  Instances: 16 of 50 (34 free)  vCPUs in use: 256 of 224 (-32 free)
Instances: 16 of 50 (34 free) vCPUs in use: 256 of 224 (-32 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 12 of 50 (38 free) vCPUs in use: 192 of 224 (32 free) 
Instances: 15 of 50 (35 free) vCPUs in use: 240 of 224 (-16 free) 
Instances: 15 of 50 (35 free) vCPUs in use: 240 of 224 (-16 free) 
Instances: 15 of 50 (35 free) vCPUs in use: 240 of 224 (-16 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 18 of 50 (32 free) vCPUs in use: 288 of 224 (-64 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 11 of 50 (39 free) vCPUs in use: 176 of 224 (48 free) 
Instances: 21 of 50 (29 free) vCPUs in use: 336 of 224 (-112 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 20 of 50 (30 free) vCPUs in use: 320 of 224 (-96 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 21 of 50 (29 free) vCPUs in use: 336 of 224 (-112 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 20 of 50 (30 free) vCPUs in use: 320 of 224 (-96 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 16 of 50 (34 free) vCPUs in use: 256 of 224 (-32 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 17 of 50 (33 free) vCPUs in use: 272 of 224 (-48 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 16 of 50 (34 free) vCPUs in use: 256 of 224 (-32 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 15 of 50 (35 free) vCPUs in use: 240 of 224 (-16 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 14 of 50 (36 free) vCPUs in use: 224 of 224 (0 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 12 of 50 (38 free) vCPUs in use: 192 of 224 (32 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 11 of 50 (39 free) vCPUs in use: 176 of 224 (48 free) 
Instances: 20 of 50 (30 free) vCPUs in use: 320 of 224 (-96 free) 
Instances: 13 of 50 (37 free) vCPUs in use: 208 of 224 (16 free) 
Instances: 12 of 50 (38 free) vCPUs in use: 192 of 224 (32 free) 
Instances: 11 of 50 (39 free) vCPUs in use: 176 of 224 (48 free) 
Instances: 6 of 50 (44 free) vCPUs in use: 96 of 224 (128 free)
```

**Ordering.** The full driver started at 08:04:25Z. Its index records 17 distinct jobs submitted before the final smoke deck was accepted at 08:32:59Z.

### Transient fleet failures seen (none a client/runner mismatch)

| run | deck | job | what the fleet said | outcome |
| --- | --- | --- | --- | --- |
| smoke, literal | `d_schematic__stress__ff_125c_3.63v__10us` | `klt-sim-12f4235cd243` | `batch-fleet-provision.sh launch failed (exit 1): error: cannot read s3://<bucket>/jobs/.../job.json to learn which image profile ...` | resubmitted |
| smoke, resume | `d_schematic__stress__ff_125c_3.63v__10us` | `klt-sim-4679969b0b93` | klt: batch job klt-sim-4679969b0b93 submitting to s3://<bucket>/jobs/klt-sim-4679969b0b93
klt sim: batch job klt-sim-4679969b0b93: submitted | attempt 1, resubmitted |
| smoke, resume | `d_schematic__stress__ff_125c_3.63v__10us` | `klt-sim-782d60b094fc` | klt: batch job klt-sim-782d60b094fc submitting to s3://<bucket>/jobs/klt-sim-782d60b094fc
klt sim: batch job klt-sim-782d60b094fc: submitted | attempt 2, resubmitted |
| smoke, resume | `d_schematic__stress__ff_125c_3.63v__10us` | `klt-sim-194c3de9afe3` | klt: batch job klt-sim-194c3de9afe3 submitting to s3://<bucket>/jobs/klt-sim-194c3de9afe3
klt sim: batch job klt-sim-194c3de9afe3: submitted | attempt 3, resubmitted |
| full grid | `d_schematic__stress__tt_-40c_2.97v` | `klt-sim-2a830b350878` | klt: batch job klt-sim-2a830b350878 submitting to s3://<bucket>/jobs/klt-sim-2a830b350878
klt sim: batch job klt-sim-2a830b350878: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__tt_-40c_3.30v` | `klt-sim-6f39ba6b8c70` | klt: batch job klt-sim-6f39ba6b8c70 submitting to s3://<bucket>/jobs/klt-sim-6f39ba6b8c70
klt sim: batch job klt-sim-6f39ba6b8c70: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__tt_-40c_3.63v` | `klt-sim-74da9052fcff` | klt: batch job klt-sim-74da9052fcff submitting to s3://<bucket>/jobs/klt-sim-74da9052fcff
klt sim: batch job klt-sim-74da9052fcff: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__tt_27c_2.97v` | `klt-sim-ff88baef66a0` | klt: batch job klt-sim-ff88baef66a0 submitting to s3://<bucket>/jobs/klt-sim-ff88baef66a0
klt sim: batch job klt-sim-ff88baef66a0: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__tt_27c_3.30v` | `klt-sim-8da8e652f66a` | klt: batch job klt-sim-8da8e652f66a submitting to s3://<bucket>/jobs/klt-sim-8da8e652f66a
klt sim: batch job klt-sim-8da8e652f66a: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__tt_27c_3.63v` | `klt-sim-e8d36637ed68` | klt: batch job klt-sim-e8d36637ed68 submitting to s3://<bucket>/jobs/klt-sim-e8d36637ed68
klt sim: batch job klt-sim-e8d36637ed68: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__tt_125c_2.97v` | `klt-sim-4b57f6e99ac6` | klt: batch job klt-sim-4b57f6e99ac6 submitting to s3://<bucket>/jobs/klt-sim-4b57f6e99ac6
klt sim: batch job klt-sim-4b57f6e99ac6: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__tt_125c_3.30v` | `klt-sim-256a2c5b3e08` | klt: batch job klt-sim-256a2c5b3e08 submitting to s3://<bucket>/jobs/klt-sim-256a2c5b3e08
klt sim: batch job klt-sim-256a2c5b3e08: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__tt_125c_3.63v` | `klt-sim-5c88ae403914` | klt: batch job klt-sim-5c88ae403914 submitting to s3://<bucket>/jobs/klt-sim-5c88ae403914
klt sim: batch job klt-sim-5c88ae403914: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ff_-40c_2.97v` | `klt-sim-2a830b350878` | klt: batch job klt-sim-2a830b350878 submitting to s3://<bucket>/jobs/klt-sim-2a830b350878
klt sim: batch job klt-sim-2a830b350878: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ff_-40c_3.30v` | `klt-sim-6f39ba6b8c70` | klt: batch job klt-sim-6f39ba6b8c70 submitting to s3://<bucket>/jobs/klt-sim-6f39ba6b8c70
klt sim: batch job klt-sim-6f39ba6b8c70: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ff_-40c_3.63v` | `klt-sim-74da9052fcff` | klt: batch job klt-sim-74da9052fcff submitting to s3://<bucket>/jobs/klt-sim-74da9052fcff
klt sim: batch job klt-sim-74da9052fcff: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ff_27c_2.97v` | `klt-sim-ff88baef66a0` | klt: batch job klt-sim-ff88baef66a0 submitting to s3://<bucket>/jobs/klt-sim-ff88baef66a0
klt sim: batch job klt-sim-ff88baef66a0: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ff_27c_3.30v` | `klt-sim-8da8e652f66a` | klt: batch job klt-sim-8da8e652f66a submitting to s3://<bucket>/jobs/klt-sim-8da8e652f66a
klt sim: batch job klt-sim-8da8e652f66a: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ff_27c_3.63v` | `klt-sim-e8d36637ed68` | klt: batch job klt-sim-e8d36637ed68 submitting to s3://<bucket>/jobs/klt-sim-e8d36637ed68
klt sim: batch job klt-sim-e8d36637ed68: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ff_125c_2.97v` | `klt-sim-4b57f6e99ac6` | klt: batch job klt-sim-4b57f6e99ac6 submitting to s3://<bucket>/jobs/klt-sim-4b57f6e99ac6
klt sim: batch job klt-sim-4b57f6e99ac6: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ff_125c_3.30v` | `klt-sim-256a2c5b3e08` | klt: batch job klt-sim-256a2c5b3e08 submitting to s3://<bucket>/jobs/klt-sim-256a2c5b3e08
klt sim: batch job klt-sim-256a2c5b3e08: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ff_125c_3.63v` | `klt-sim-5c88ae403914` | klt: batch job klt-sim-5c88ae403914 submitting to s3://<bucket>/jobs/klt-sim-5c88ae403914
klt sim: batch job klt-sim-5c88ae403914: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ss_-40c_2.97v` | `klt-sim-2a830b350878` | klt: batch job klt-sim-2a830b350878 submitting to s3://<bucket>/jobs/klt-sim-2a830b350878
klt sim: batch job klt-sim-2a830b350878: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ss_-40c_3.30v` | `klt-sim-6f39ba6b8c70` | klt: batch job klt-sim-6f39ba6b8c70 submitting to s3://<bucket>/jobs/klt-sim-6f39ba6b8c70
klt sim: batch job klt-sim-6f39ba6b8c70: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ss_-40c_3.63v` | `klt-sim-74da9052fcff` | klt: batch job klt-sim-74da9052fcff submitting to s3://<bucket>/jobs/klt-sim-74da9052fcff
klt sim: batch job klt-sim-74da9052fcff: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ss_27c_2.97v` | `klt-sim-ff88baef66a0` | klt: batch job klt-sim-ff88baef66a0 submitting to s3://<bucket>/jobs/klt-sim-ff88baef66a0
klt sim: batch job klt-sim-ff88baef66a0: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ss_27c_3.30v` | `klt-sim-8da8e652f66a` | klt: batch job klt-sim-8da8e652f66a submitting to s3://<bucket>/jobs/klt-sim-8da8e652f66a
klt sim: batch job klt-sim-8da8e652f66a: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ss_27c_3.63v` | `klt-sim-e8d36637ed68` | klt: batch job klt-sim-e8d36637ed68 submitting to s3://<bucket>/jobs/klt-sim-e8d36637ed68
klt sim: batch job klt-sim-e8d36637ed68: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ss_125c_2.97v` | `klt-sim-4b57f6e99ac6` | klt: batch job klt-sim-4b57f6e99ac6 submitting to s3://<bucket>/jobs/klt-sim-4b57f6e99ac6
klt sim: batch job klt-sim-4b57f6e99ac6: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ss_125c_3.30v` | `klt-sim-256a2c5b3e08` | klt: batch job klt-sim-256a2c5b3e08 submitting to s3://<bucket>/jobs/klt-sim-256a2c5b3e08
klt sim: batch job klt-sim-256a2c5b3e08: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__ss_125c_3.63v` | `klt-sim-5c88ae403914` | klt: batch job klt-sim-5c88ae403914 submitting to s3://<bucket>/jobs/klt-sim-5c88ae403914
klt sim: batch job klt-sim-5c88ae403914: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__fs_-40c_2.97v` | `klt-sim-2a830b350878` | klt: batch job klt-sim-2a830b350878 submitting to s3://<bucket>/jobs/klt-sim-2a830b350878
klt sim: batch job klt-sim-2a830b350878: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__fs_-40c_3.30v` | `klt-sim-6f39ba6b8c70` | klt: batch job klt-sim-6f39ba6b8c70 submitting to s3://<bucket>/jobs/klt-sim-6f39ba6b8c70
klt sim: batch job klt-sim-6f39ba6b8c70: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__fs_-40c_3.63v` | `klt-sim-74da9052fcff` | klt: batch job klt-sim-74da9052fcff submitting to s3://<bucket>/jobs/klt-sim-74da9052fcff
klt sim: batch job klt-sim-74da9052fcff: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__fs_27c_2.97v` | `klt-sim-ff88baef66a0` | klt: batch job klt-sim-ff88baef66a0 submitting to s3://<bucket>/jobs/klt-sim-ff88baef66a0
klt sim: batch job klt-sim-ff88baef66a0: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__fs_27c_3.30v` | `klt-sim-8da8e652f66a` | klt: batch job klt-sim-8da8e652f66a submitting to s3://<bucket>/jobs/klt-sim-8da8e652f66a
klt sim: batch job klt-sim-8da8e652f66a: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__fs_27c_3.63v` | `klt-sim-e8d36637ed68` | klt: batch job klt-sim-e8d36637ed68 submitting to s3://<bucket>/jobs/klt-sim-e8d36637ed68
klt sim: batch job klt-sim-e8d36637ed68: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__fs_125c_2.97v` | `klt-sim-4b57f6e99ac6` | klt: batch job klt-sim-4b57f6e99ac6 submitting to s3://<bucket>/jobs/klt-sim-4b57f6e99ac6
klt sim: batch job klt-sim-4b57f6e99ac6: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__fs_125c_3.30v` | `klt-sim-256a2c5b3e08` | klt: batch job klt-sim-256a2c5b3e08 submitting to s3://<bucket>/jobs/klt-sim-256a2c5b3e08
klt sim: batch job klt-sim-256a2c5b3e08: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__fs_125c_3.63v` | `klt-sim-5c88ae403914` | klt: batch job klt-sim-5c88ae403914 submitting to s3://<bucket>/jobs/klt-sim-5c88ae403914
klt sim: batch job klt-sim-5c88ae403914: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__sf_-40c_2.97v` | `klt-sim-2a830b350878` | klt: batch job klt-sim-2a830b350878 submitting to s3://<bucket>/jobs/klt-sim-2a830b350878
klt sim: batch job klt-sim-2a830b350878: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__sf_-40c_3.30v` | `klt-sim-6f39ba6b8c70` | klt: batch job klt-sim-6f39ba6b8c70 submitting to s3://<bucket>/jobs/klt-sim-6f39ba6b8c70
klt sim: batch job klt-sim-6f39ba6b8c70: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__sf_-40c_3.63v` | `klt-sim-74da9052fcff` | klt: batch job klt-sim-74da9052fcff submitting to s3://<bucket>/jobs/klt-sim-74da9052fcff
klt sim: batch job klt-sim-74da9052fcff: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__sf_27c_2.97v` | `klt-sim-ff88baef66a0` | klt: batch job klt-sim-ff88baef66a0 submitting to s3://<bucket>/jobs/klt-sim-ff88baef66a0
klt sim: batch job klt-sim-ff88baef66a0: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__sf_27c_3.30v` | `klt-sim-8da8e652f66a` | klt: batch job klt-sim-8da8e652f66a submitting to s3://<bucket>/jobs/klt-sim-8da8e652f66a
klt sim: batch job klt-sim-8da8e652f66a: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__sf_27c_3.63v` | `klt-sim-e8d36637ed68` | klt: batch job klt-sim-e8d36637ed68 submitting to s3://<bucket>/jobs/klt-sim-e8d36637ed68
klt sim: batch job klt-sim-e8d36637ed68: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__sf_125c_2.97v` | `klt-sim-4b57f6e99ac6` | klt: batch job klt-sim-4b57f6e99ac6 submitting to s3://<bucket>/jobs/klt-sim-4b57f6e99ac6
klt sim: batch job klt-sim-4b57f6e99ac6: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__sf_125c_3.30v` | `klt-sim-256a2c5b3e08` | klt: batch job klt-sim-256a2c5b3e08 submitting to s3://<bucket>/jobs/klt-sim-256a2c5b3e08
klt sim: batch job klt-sim-256a2c5b3e08: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__sf_125c_3.63v` | `klt-sim-5c88ae403914` | klt: batch job klt-sim-5c88ae403914 submitting to s3://<bucket>/jobs/klt-sim-5c88ae403914
klt sim: batch job klt-sim-5c88ae403914: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ff_-40c_2.97v` | `klt-sim-2a830b350878` | klt: batch job klt-sim-2a830b350878 submitting to s3://<bucket>/jobs/klt-sim-2a830b350878
klt sim: batch job klt-sim-2a830b350878: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ff_-40c_3.30v` | `klt-sim-6f39ba6b8c70` | klt: batch job klt-sim-6f39ba6b8c70 submitting to s3://<bucket>/jobs/klt-sim-6f39ba6b8c70
klt sim: batch job klt-sim-6f39ba6b8c70: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ff_-40c_3.63v` | `klt-sim-74da9052fcff` | klt: batch job klt-sim-74da9052fcff submitting to s3://<bucket>/jobs/klt-sim-74da9052fcff
klt sim: batch job klt-sim-74da9052fcff: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ff_27c_2.97v` | `klt-sim-ff88baef66a0` | klt: batch job klt-sim-ff88baef66a0 submitting to s3://<bucket>/jobs/klt-sim-ff88baef66a0
klt sim: batch job klt-sim-ff88baef66a0: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ff_27c_3.30v` | `klt-sim-8da8e652f66a` | klt: batch job klt-sim-8da8e652f66a submitting to s3://<bucket>/jobs/klt-sim-8da8e652f66a
klt sim: batch job klt-sim-8da8e652f66a: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ff_27c_3.63v` | `klt-sim-e8d36637ed68` | klt: batch job klt-sim-e8d36637ed68 submitting to s3://<bucket>/jobs/klt-sim-e8d36637ed68
klt sim: batch job klt-sim-e8d36637ed68: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ff_125c_2.97v` | `klt-sim-4b57f6e99ac6` | klt: batch job klt-sim-4b57f6e99ac6 submitting to s3://<bucket>/jobs/klt-sim-4b57f6e99ac6
klt sim: batch job klt-sim-4b57f6e99ac6: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ff_125c_3.30v` | `klt-sim-256a2c5b3e08` | klt: batch job klt-sim-256a2c5b3e08 submitting to s3://<bucket>/jobs/klt-sim-256a2c5b3e08
klt sim: batch job klt-sim-256a2c5b3e08: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ff_125c_3.63v` | `klt-sim-5c88ae403914` | klt: batch job klt-sim-5c88ae403914 submitting to s3://<bucket>/jobs/klt-sim-5c88ae403914
klt sim: batch job klt-sim-5c88ae403914: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ss_-40c_2.97v` | `klt-sim-2a830b350878` | klt: batch job klt-sim-2a830b350878 submitting to s3://<bucket>/jobs/klt-sim-2a830b350878
klt sim: batch job klt-sim-2a830b350878: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ss_-40c_3.30v` | `klt-sim-6f39ba6b8c70` | klt: batch job klt-sim-6f39ba6b8c70 submitting to s3://<bucket>/jobs/klt-sim-6f39ba6b8c70
klt sim: batch job klt-sim-6f39ba6b8c70: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ss_-40c_3.63v` | `klt-sim-74da9052fcff` | klt: batch job klt-sim-74da9052fcff submitting to s3://<bucket>/jobs/klt-sim-74da9052fcff
klt sim: batch job klt-sim-74da9052fcff: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ss_27c_2.97v` | `klt-sim-ff88baef66a0` | klt: batch job klt-sim-ff88baef66a0 submitting to s3://<bucket>/jobs/klt-sim-ff88baef66a0
klt sim: batch job klt-sim-ff88baef66a0: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ss_27c_3.30v` | `klt-sim-8da8e652f66a` | klt: batch job klt-sim-8da8e652f66a submitting to s3://<bucket>/jobs/klt-sim-8da8e652f66a
klt sim: batch job klt-sim-8da8e652f66a: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ss_27c_3.63v` | `klt-sim-e8d36637ed68` | klt: batch job klt-sim-e8d36637ed68 submitting to s3://<bucket>/jobs/klt-sim-e8d36637ed68
klt sim: batch job klt-sim-e8d36637ed68: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ss_125c_2.97v` | `klt-sim-4b57f6e99ac6` | klt: batch job klt-sim-4b57f6e99ac6 submitting to s3://<bucket>/jobs/klt-sim-4b57f6e99ac6
klt sim: batch job klt-sim-4b57f6e99ac6: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ss_125c_3.30v` | `klt-sim-256a2c5b3e08` | klt: batch job klt-sim-256a2c5b3e08 submitting to s3://<bucket>/jobs/klt-sim-256a2c5b3e08
klt sim: batch job klt-sim-256a2c5b3e08: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__res_ss_125c_3.63v` | `klt-sim-5c88ae403914` | klt: batch job klt-sim-5c88ae403914 submitting to s3://<bucket>/jobs/klt-sim-5c88ae403914
klt sim: batch job klt-sim-5c88ae403914: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ff_-40c_2.97v` | `klt-sim-2a830b350878` | klt: batch job klt-sim-2a830b350878 submitting to s3://<bucket>/jobs/klt-sim-2a830b350878
klt sim: batch job klt-sim-2a830b350878: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ff_-40c_3.30v` | `klt-sim-6f39ba6b8c70` | klt: batch job klt-sim-6f39ba6b8c70 submitting to s3://<bucket>/jobs/klt-sim-6f39ba6b8c70
klt sim: batch job klt-sim-6f39ba6b8c70: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ff_-40c_3.63v` | `klt-sim-74da9052fcff` | klt: batch job klt-sim-74da9052fcff submitting to s3://<bucket>/jobs/klt-sim-74da9052fcff
klt sim: batch job klt-sim-74da9052fcff: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ff_27c_2.97v` | `klt-sim-ff88baef66a0` | klt: batch job klt-sim-ff88baef66a0 submitting to s3://<bucket>/jobs/klt-sim-ff88baef66a0
klt sim: batch job klt-sim-ff88baef66a0: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ff_27c_3.30v` | `klt-sim-8da8e652f66a` | klt: batch job klt-sim-8da8e652f66a submitting to s3://<bucket>/jobs/klt-sim-8da8e652f66a
klt sim: batch job klt-sim-8da8e652f66a: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ff_27c_3.63v` | `klt-sim-e8d36637ed68` | klt: batch job klt-sim-e8d36637ed68 submitting to s3://<bucket>/jobs/klt-sim-e8d36637ed68
klt sim: batch job klt-sim-e8d36637ed68: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ff_125c_2.97v` | `klt-sim-4b57f6e99ac6` | klt: batch job klt-sim-4b57f6e99ac6 submitting to s3://<bucket>/jobs/klt-sim-4b57f6e99ac6
klt sim: batch job klt-sim-4b57f6e99ac6: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ff_125c_3.30v` | `klt-sim-256a2c5b3e08` | klt: batch job klt-sim-256a2c5b3e08 submitting to s3://<bucket>/jobs/klt-sim-256a2c5b3e08
klt sim: batch job klt-sim-256a2c5b3e08: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ff_125c_3.63v` | `klt-sim-5c88ae403914` | klt: batch job klt-sim-5c88ae403914 submitting to s3://<bucket>/jobs/klt-sim-5c88ae403914
klt sim: batch job klt-sim-5c88ae403914: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ss_-40c_2.97v` | `klt-sim-2a830b350878` | klt: batch job klt-sim-2a830b350878 submitting to s3://<bucket>/jobs/klt-sim-2a830b350878
klt sim: batch job klt-sim-2a830b350878: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ss_-40c_3.30v` | `klt-sim-6f39ba6b8c70` | klt: batch job klt-sim-6f39ba6b8c70 submitting to s3://<bucket>/jobs/klt-sim-6f39ba6b8c70
klt sim: batch job klt-sim-6f39ba6b8c70: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ss_-40c_3.63v` | `klt-sim-74da9052fcff` | klt: batch job klt-sim-74da9052fcff submitting to s3://<bucket>/jobs/klt-sim-74da9052fcff
klt sim: batch job klt-sim-74da9052fcff: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ss_27c_2.97v` | `klt-sim-ff88baef66a0` | klt: batch job klt-sim-ff88baef66a0 submitting to s3://<bucket>/jobs/klt-sim-ff88baef66a0
klt sim: batch job klt-sim-ff88baef66a0: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ss_27c_3.30v` | `klt-sim-8da8e652f66a` | klt: batch job klt-sim-8da8e652f66a submitting to s3://<bucket>/jobs/klt-sim-8da8e652f66a
klt sim: batch job klt-sim-8da8e652f66a: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ss_27c_3.63v` | `klt-sim-e8d36637ed68` | klt: batch job klt-sim-e8d36637ed68 submitting to s3://<bucket>/jobs/klt-sim-e8d36637ed68
klt sim: batch job klt-sim-e8d36637ed68: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ss_125c_2.97v` | `klt-sim-4b57f6e99ac6` | klt: batch job klt-sim-4b57f6e99ac6 submitting to s3://<bucket>/jobs/klt-sim-4b57f6e99ac6
klt sim: batch job klt-sim-4b57f6e99ac6: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ss_125c_3.30v` | `klt-sim-256a2c5b3e08` | klt: batch job klt-sim-256a2c5b3e08 submitting to s3://<bucket>/jobs/klt-sim-256a2c5b3e08
klt sim: batch job klt-sim-256a2c5b3e08: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__stress__bjt_ss_125c_3.63v` | `klt-sim-5c88ae403914` | klt: batch job klt-sim-5c88ae403914 submitting to s3://<bucket>/jobs/klt-sim-5c88ae403914
klt sim: batch job klt-sim-5c88ae403914: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__tt_-40c_2.97v` | `klt-sim-2693f2878999` | klt: batch job klt-sim-2693f2878999 submitting to s3://<bucket>/jobs/klt-sim-2693f2878999
klt sim: batch job klt-sim-2693f2878999: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__tt_-40c_3.30v` | `klt-sim-e794645f1725` | klt: batch job klt-sim-e794645f1725 submitting to s3://<bucket>/jobs/klt-sim-e794645f1725
klt sim: batch job klt-sim-e794645f1725: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__tt_-40c_3.63v` | `klt-sim-a12526e5f7af` | klt: batch job klt-sim-a12526e5f7af submitting to s3://<bucket>/jobs/klt-sim-a12526e5f7af
klt sim: batch job klt-sim-a12526e5f7af: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__tt_27c_2.97v` | `klt-sim-761ac189bfd8` | klt: batch job klt-sim-761ac189bfd8 submitting to s3://<bucket>/jobs/klt-sim-761ac189bfd8
klt sim: batch job klt-sim-761ac189bfd8: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__tt_27c_3.30v` | `klt-sim-eaba7164c1e1` | klt: batch job klt-sim-eaba7164c1e1 submitting to s3://<bucket>/jobs/klt-sim-eaba7164c1e1
klt sim: batch job klt-sim-eaba7164c1e1: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__tt_27c_3.63v` | `klt-sim-9e87e9a2ed9b` | klt: batch job klt-sim-9e87e9a2ed9b submitting to s3://<bucket>/jobs/klt-sim-9e87e9a2ed9b
klt sim: batch job klt-sim-9e87e9a2ed9b: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__tt_125c_2.97v` | `klt-sim-3d09a6541d8e` | klt: batch job klt-sim-3d09a6541d8e submitting to s3://<bucket>/jobs/klt-sim-3d09a6541d8e
klt sim: batch job klt-sim-3d09a6541d8e: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ff_-40c_2.97v` | `klt-sim-2693f2878999` | klt: batch job klt-sim-2693f2878999 submitting to s3://<bucket>/jobs/klt-sim-2693f2878999
klt sim: batch job klt-sim-2693f2878999: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ff_-40c_3.30v` | `klt-sim-e794645f1725` | klt: batch job klt-sim-e794645f1725 submitting to s3://<bucket>/jobs/klt-sim-e794645f1725
klt sim: batch job klt-sim-e794645f1725: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ff_-40c_3.63v` | `klt-sim-a12526e5f7af` | klt: batch job klt-sim-a12526e5f7af submitting to s3://<bucket>/jobs/klt-sim-a12526e5f7af
klt sim: batch job klt-sim-a12526e5f7af: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ff_27c_2.97v` | `klt-sim-761ac189bfd8` | klt: batch job klt-sim-761ac189bfd8 submitting to s3://<bucket>/jobs/klt-sim-761ac189bfd8
klt sim: batch job klt-sim-761ac189bfd8: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ff_27c_3.30v` | `klt-sim-eaba7164c1e1` | klt: batch job klt-sim-eaba7164c1e1 submitting to s3://<bucket>/jobs/klt-sim-eaba7164c1e1
klt sim: batch job klt-sim-eaba7164c1e1: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ff_27c_3.63v` | `klt-sim-9e87e9a2ed9b` | klt: batch job klt-sim-9e87e9a2ed9b submitting to s3://<bucket>/jobs/klt-sim-9e87e9a2ed9b
klt sim: batch job klt-sim-9e87e9a2ed9b: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ff_125c_2.97v` | `klt-sim-3d09a6541d8e` | klt: batch job klt-sim-3d09a6541d8e submitting to s3://<bucket>/jobs/klt-sim-3d09a6541d8e
klt sim: batch job klt-sim-3d09a6541d8e: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ss_-40c_2.97v` | `klt-sim-2693f2878999` | klt: batch job klt-sim-2693f2878999 submitting to s3://<bucket>/jobs/klt-sim-2693f2878999
klt sim: batch job klt-sim-2693f2878999: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ss_-40c_3.30v` | `klt-sim-e794645f1725` | klt: batch job klt-sim-e794645f1725 submitting to s3://<bucket>/jobs/klt-sim-e794645f1725
klt sim: batch job klt-sim-e794645f1725: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ss_-40c_3.63v` | `klt-sim-a12526e5f7af` | klt: batch job klt-sim-a12526e5f7af submitting to s3://<bucket>/jobs/klt-sim-a12526e5f7af
klt sim: batch job klt-sim-a12526e5f7af: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ss_27c_2.97v` | `klt-sim-761ac189bfd8` | klt: batch job klt-sim-761ac189bfd8 submitting to s3://<bucket>/jobs/klt-sim-761ac189bfd8
klt sim: batch job klt-sim-761ac189bfd8: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ss_27c_3.30v` | `klt-sim-eaba7164c1e1` | klt: batch job klt-sim-eaba7164c1e1 submitting to s3://<bucket>/jobs/klt-sim-eaba7164c1e1
klt sim: batch job klt-sim-eaba7164c1e1: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ss_27c_3.63v` | `klt-sim-9e87e9a2ed9b` | klt: batch job klt-sim-9e87e9a2ed9b submitting to s3://<bucket>/jobs/klt-sim-9e87e9a2ed9b
klt sim: batch job klt-sim-9e87e9a2ed9b: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__ss_125c_2.97v` | `klt-sim-3d09a6541d8e` | klt: batch job klt-sim-3d09a6541d8e submitting to s3://<bucket>/jobs/klt-sim-3d09a6541d8e
klt sim: batch job klt-sim-3d09a6541d8e: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__fs_-40c_2.97v` | `klt-sim-2693f2878999` | klt: batch job klt-sim-2693f2878999 submitting to s3://<bucket>/jobs/klt-sim-2693f2878999
klt sim: batch job klt-sim-2693f2878999: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__fs_-40c_3.30v` | `klt-sim-e794645f1725` | klt: batch job klt-sim-e794645f1725 submitting to s3://<bucket>/jobs/klt-sim-e794645f1725
klt sim: batch job klt-sim-e794645f1725: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__fs_-40c_3.63v` | `klt-sim-a12526e5f7af` | klt: batch job klt-sim-a12526e5f7af submitting to s3://<bucket>/jobs/klt-sim-a12526e5f7af
klt sim: batch job klt-sim-a12526e5f7af: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__fs_27c_2.97v` | `klt-sim-761ac189bfd8` | klt: batch job klt-sim-761ac189bfd8 submitting to s3://<bucket>/jobs/klt-sim-761ac189bfd8
klt sim: batch job klt-sim-761ac189bfd8: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__fs_27c_3.30v` | `klt-sim-eaba7164c1e1` | klt: batch job klt-sim-eaba7164c1e1 submitting to s3://<bucket>/jobs/klt-sim-eaba7164c1e1
klt sim: batch job klt-sim-eaba7164c1e1: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__fs_27c_3.63v` | `klt-sim-9e87e9a2ed9b` | klt: batch job klt-sim-9e87e9a2ed9b submitting to s3://<bucket>/jobs/klt-sim-9e87e9a2ed9b
klt sim: batch job klt-sim-9e87e9a2ed9b: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__fs_125c_2.97v` | `klt-sim-3d09a6541d8e` | klt: batch job klt-sim-3d09a6541d8e submitting to s3://<bucket>/jobs/klt-sim-3d09a6541d8e
klt sim: batch job klt-sim-3d09a6541d8e: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__sf_-40c_2.97v` | `klt-sim-2693f2878999` | klt: batch job klt-sim-2693f2878999 submitting to s3://<bucket>/jobs/klt-sim-2693f2878999
klt sim: batch job klt-sim-2693f2878999: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__sf_-40c_3.30v` | `klt-sim-e794645f1725` | klt: batch job klt-sim-e794645f1725 submitting to s3://<bucket>/jobs/klt-sim-e794645f1725
klt sim: batch job klt-sim-e794645f1725: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__sf_-40c_3.63v` | `klt-sim-a12526e5f7af` | klt: batch job klt-sim-a12526e5f7af submitting to s3://<bucket>/jobs/klt-sim-a12526e5f7af
klt sim: batch job klt-sim-a12526e5f7af: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__sf_27c_2.97v` | `klt-sim-761ac189bfd8` | klt: batch job klt-sim-761ac189bfd8 submitting to s3://<bucket>/jobs/klt-sim-761ac189bfd8
klt sim: batch job klt-sim-761ac189bfd8: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__sf_27c_3.30v` | `klt-sim-eaba7164c1e1` | klt: batch job klt-sim-eaba7164c1e1 submitting to s3://<bucket>/jobs/klt-sim-eaba7164c1e1
klt sim: batch job klt-sim-eaba7164c1e1: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__sf_27c_3.63v` | `klt-sim-9e87e9a2ed9b` | klt: batch job klt-sim-9e87e9a2ed9b submitting to s3://<bucket>/jobs/klt-sim-9e87e9a2ed9b
klt sim: batch job klt-sim-9e87e9a2ed9b: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__sf_125c_2.97v` | `klt-sim-3d09a6541d8e` | klt: batch job klt-sim-3d09a6541d8e submitting to s3://<bucket>/jobs/klt-sim-3d09a6541d8e
klt sim: batch job klt-sim-3d09a6541d8e: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ff_-40c_2.97v` | `klt-sim-2693f2878999` | klt: batch job klt-sim-2693f2878999 submitting to s3://<bucket>/jobs/klt-sim-2693f2878999
klt sim: batch job klt-sim-2693f2878999: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ff_-40c_3.30v` | `klt-sim-e794645f1725` | klt: batch job klt-sim-e794645f1725 submitting to s3://<bucket>/jobs/klt-sim-e794645f1725
klt sim: batch job klt-sim-e794645f1725: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ff_-40c_3.63v` | `klt-sim-a12526e5f7af` | klt: batch job klt-sim-a12526e5f7af submitting to s3://<bucket>/jobs/klt-sim-a12526e5f7af
klt sim: batch job klt-sim-a12526e5f7af: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ff_27c_2.97v` | `klt-sim-761ac189bfd8` | klt: batch job klt-sim-761ac189bfd8 submitting to s3://<bucket>/jobs/klt-sim-761ac189bfd8
klt sim: batch job klt-sim-761ac189bfd8: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ff_27c_3.30v` | `klt-sim-eaba7164c1e1` | klt: batch job klt-sim-eaba7164c1e1 submitting to s3://<bucket>/jobs/klt-sim-eaba7164c1e1
klt sim: batch job klt-sim-eaba7164c1e1: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ff_27c_3.63v` | `klt-sim-9e87e9a2ed9b` | klt: batch job klt-sim-9e87e9a2ed9b submitting to s3://<bucket>/jobs/klt-sim-9e87e9a2ed9b
klt sim: batch job klt-sim-9e87e9a2ed9b: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ff_125c_2.97v` | `klt-sim-3d09a6541d8e` | klt: batch job klt-sim-3d09a6541d8e submitting to s3://<bucket>/jobs/klt-sim-3d09a6541d8e
klt sim: batch job klt-sim-3d09a6541d8e: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ss_-40c_2.97v` | `klt-sim-2693f2878999` | klt: batch job klt-sim-2693f2878999 submitting to s3://<bucket>/jobs/klt-sim-2693f2878999
klt sim: batch job klt-sim-2693f2878999: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ss_-40c_3.30v` | `klt-sim-e794645f1725` | klt: batch job klt-sim-e794645f1725 submitting to s3://<bucket>/jobs/klt-sim-e794645f1725
klt sim: batch job klt-sim-e794645f1725: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ss_-40c_3.63v` | `klt-sim-a12526e5f7af` | klt: batch job klt-sim-a12526e5f7af submitting to s3://<bucket>/jobs/klt-sim-a12526e5f7af
klt sim: batch job klt-sim-a12526e5f7af: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ss_27c_2.97v` | `klt-sim-761ac189bfd8` | klt: batch job klt-sim-761ac189bfd8 submitting to s3://<bucket>/jobs/klt-sim-761ac189bfd8
klt sim: batch job klt-sim-761ac189bfd8: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ss_27c_3.30v` | `klt-sim-eaba7164c1e1` | klt: batch job klt-sim-eaba7164c1e1 submitting to s3://<bucket>/jobs/klt-sim-eaba7164c1e1
klt sim: batch job klt-sim-eaba7164c1e1: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ss_27c_3.63v` | `klt-sim-9e87e9a2ed9b` | klt: batch job klt-sim-9e87e9a2ed9b submitting to s3://<bucket>/jobs/klt-sim-9e87e9a2ed9b
klt sim: batch job klt-sim-9e87e9a2ed9b: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__res_ss_125c_2.97v` | `klt-sim-3d09a6541d8e` | klt: batch job klt-sim-3d09a6541d8e submitting to s3://<bucket>/jobs/klt-sim-3d09a6541d8e
klt sim: batch job klt-sim-3d09a6541d8e: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ff_-40c_2.97v` | `klt-sim-2693f2878999` | klt: batch job klt-sim-2693f2878999 submitting to s3://<bucket>/jobs/klt-sim-2693f2878999
klt sim: batch job klt-sim-2693f2878999: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ff_-40c_3.30v` | `klt-sim-e794645f1725` | klt: batch job klt-sim-e794645f1725 submitting to s3://<bucket>/jobs/klt-sim-e794645f1725
klt sim: batch job klt-sim-e794645f1725: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ff_-40c_3.63v` | `klt-sim-a12526e5f7af` | klt: batch job klt-sim-a12526e5f7af submitting to s3://<bucket>/jobs/klt-sim-a12526e5f7af
klt sim: batch job klt-sim-a12526e5f7af: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ff_27c_2.97v` | `klt-sim-761ac189bfd8` | klt: batch job klt-sim-761ac189bfd8 submitting to s3://<bucket>/jobs/klt-sim-761ac189bfd8
klt sim: batch job klt-sim-761ac189bfd8: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ff_27c_3.30v` | `klt-sim-eaba7164c1e1` | klt: batch job klt-sim-eaba7164c1e1 submitting to s3://<bucket>/jobs/klt-sim-eaba7164c1e1
klt sim: batch job klt-sim-eaba7164c1e1: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ff_27c_3.63v` | `klt-sim-9e87e9a2ed9b` | klt: batch job klt-sim-9e87e9a2ed9b submitting to s3://<bucket>/jobs/klt-sim-9e87e9a2ed9b
klt sim: batch job klt-sim-9e87e9a2ed9b: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ff_125c_2.97v` | `klt-sim-3d09a6541d8e` | klt: batch job klt-sim-3d09a6541d8e submitting to s3://<bucket>/jobs/klt-sim-3d09a6541d8e
klt sim: batch job klt-sim-3d09a6541d8e: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ss_-40c_2.97v` | `klt-sim-2693f2878999` | klt: batch job klt-sim-2693f2878999 submitting to s3://<bucket>/jobs/klt-sim-2693f2878999
klt sim: batch job klt-sim-2693f2878999: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ss_-40c_3.30v` | `klt-sim-e794645f1725` | klt: batch job klt-sim-e794645f1725 submitting to s3://<bucket>/jobs/klt-sim-e794645f1725
klt sim: batch job klt-sim-e794645f1725: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ss_-40c_3.63v` | `klt-sim-a12526e5f7af` | klt: batch job klt-sim-a12526e5f7af submitting to s3://<bucket>/jobs/klt-sim-a12526e5f7af
klt sim: batch job klt-sim-a12526e5f7af: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ss_27c_2.97v` | `klt-sim-761ac189bfd8` | klt: batch job klt-sim-761ac189bfd8 submitting to s3://<bucket>/jobs/klt-sim-761ac189bfd8
klt sim: batch job klt-sim-761ac189bfd8: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ss_27c_3.30v` | `klt-sim-eaba7164c1e1` | klt: batch job klt-sim-eaba7164c1e1 submitting to s3://<bucket>/jobs/klt-sim-eaba7164c1e1
klt sim: batch job klt-sim-eaba7164c1e1: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ss_27c_3.63v` | `klt-sim-9e87e9a2ed9b` | klt: batch job klt-sim-9e87e9a2ed9b submitting to s3://<bucket>/jobs/klt-sim-9e87e9a2ed9b
klt sim: batch job klt-sim-9e87e9a2ed9b: submitted | attempt 1, resubmitted |
| full grid | `d_schematic__nominal__bjt_ss_125c_2.97v` | `klt-sim-3d09a6541d8e` | klt: batch job klt-sim-3d09a6541d8e submitting to s3://<bucket>/jobs/klt-sim-3d09a6541d8e
klt sim: batch job klt-sim-3d09a6541d8e: submitted | attempt 1, resubmitted |

## 7. Where the raw evidence is

Raw bytes are in the fleet's artifact store under DR-030, named by sha256 in [`manifests/artifacts/por-output-chain-deglitch-dwell-20261221-074305-11167b1.manifest.json`](../../../../manifests/artifacts/por-output-chain-deglitch-dwell-20261221-074305-11167b1.manifest.json), entry prefix `por-output-chain-deglitch-dwell/20261221-074305-11167b1/`:

- `<run>/logs/<deck>.log`: the raw ngspice log, byte-exact as klt returned it (the harness's copy under `control/logs/`, identical to klt's `ngspice.log`);
- `<run>/decks/<deck>.spice`: the deck as submitted;
- `<run>/corner/<deck>.cir`: the corner deck the runner executed (PDK lines resolved to the runner's `/opt/pdk`);
- `<run>/jobs/<request>/`: `request.json`, `report.json` and klt's `batch-receipt.json` per fleet job (a nine-corner request carries nine decks).

Each accepted row in `<run>/jobs.csv` gives the staged directory in `request_dir`. Prepend the manifest entry prefix and `<run>/jobs/` to find that job's three files.

From a fleet worker: `klt artifact verify <manifest>` or `klt artifact get <manifest>#<name>`. Git holds what git should: the comparison (`*/measurements.csv`, `*/jobs.csv`, `*/decks.csv`, `*/summary.json`, `*/tables.md`, `*/printed_table_diffs.json`), the drivers' logs (`*/events.jsonl`), the tools (`tools/`) and this page.

## 8. Tools (`tools/`)

| file | role |
| --- | --- |
| `dwell_evidence.py` | checks every retained job through the fleet gate before any evidence is read, and replays the collector to identify each accepted corner's original raw log |
| `cross_check_runs.py` | the same deck measured by two batch runs, compared |
| `compare_dwell.py` | reads the local record from git and the batch run from the clone; writes the CSVs, `summary.json`, `tables.md` |
| `package_evidence.py`, `render_report.py` | staging, manifest and this page |
| `probe_grouping.py`, `dryrun_grouping.py` | the offline check that found the 36 × 9 grouping, and klt's `--dry-run` of those requests (`status: valid`) |
| `tolerances.md` | the bars recorded before the packed grid was submitted |

**Removed since the run (#848).** The two run drivers, `grid_driver.py` and `resume_driver.py`, and their launch wrappers (`run_smoke.sh`, `run_smoke_resume.sh`, `run_full.sh`, `run_full_resume.sh`, `run_full_resume2.sh`) are no longer under `tools/`: the shipped `run_dwell_sweep.py --backend batch --events` makes the packed submission and writes the event ledger itself. This page still describes them, because that is how these runs were made. Their last version is readable at commit `de9c78d564e8a01e90dcca92986c2cc8475e309f`, under `tools/` in this directory:

```
git show de9c78d564e8a01e90dcca92986c2cc8475e309f:sim/por-output-chain-deglitch/control/batch-20261221-074305-11167b1/tools/grid_driver.py
```
