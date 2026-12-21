# Dwell sweep through the shipped entry point on the batch fleet (#336)

This directory is the evidence for the remaining acceptance criteria of
[#336](https://github.com/2AMLogic/gf180-temp-por/issues/336): the shipped
smoke command of the dwell sweep, then the shipped full-grid command, each
run exactly as written, on the batch fleet with the client/runner version
check enforced, and compared with the committed local record. It also
carries the outstanding live-verification criterion of #331.

- **Source commit of both runs**: `{{REF}}` (`origin/main`, the merge of #809; each command ran in its own disposable detached clone at that commit)
- **Local record**: the committed `control/decks/d_*` and `control/logs/d_*` at `{{RECORD_REF}}` (2026-08-11, ngspice-46, `gf180mcuD@c6d73a35`) and the `dwell_results.md` generated from them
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
{{SMOKE_ROW}}
{{FULL_ROW}}

The two commands, in order, with nothing else on the line:

```
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --smoke
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0
```

- **No driver, no retry, no fallback.** Each command is the sweep's own `main()`: every deck is one `klt sim --backend batch --wait-for-capacity 600` through `runner.run_decks`, as the harness submits it. Nothing was resubmitted by hand and nothing ran on a local ngspice. The wrappers that ran them are `tools/run_smoke.sh` and `tools/run_full.sh`; their only additions are the start/end timestamps, the exit-status file and the output capture.
- **No `-j`.** The command's own default was used. The largest number of requests in flight at once is measured from the reports and given below.
- **Ordering.** The full command was started at {{FULL_START}}, after the smoke had exited {{SMOKE_EXIT}} at {{SMOKE_END}} and its 20 reports had been checked for the enforced match (§2). The smoke's whole checkout was left untouched; the full command ran in a second clone.
- **Environment.** The host's own environment was used unchanged: no AWS configuration override. Before the run, 72 of 72 `aws --profile batch-runner-submit` calls on this host succeeded, so the instance-metadata retry settings an earlier session had needed were not applied.
- **Preflight for the pin.** The live launch template `eda-batch-runner` (default version 16, `ami-001472b34c8e75632`) was the image whose runner had reported klt 0.10.0 in every accepted report of PR #809, so the client was pinned to 0.10.0. The run's own enforced check is the acceptance evidence, not that reading.

Smoke timing: {{SMOKE_TIMING}}

Full command timing: {{FULL_TIMING}}

## 2. What the fleet ran (the enforced match)

Both runs passed the enforced client/runner, model-library and PDK-stamp checks. The job ledgers give the following outcomes for accepted decks. Each deck ran as one fleet job. [Smoke jobs](smoke/jobs.csv) · [Full-run jobs](full/jobs.csv)

| Run | Job terminal states | Report statuses |
| --- | --- | --- |
{{SMOKE_OUTCOMES}}
{{FULL_OUTCOMES}}

The control accepts a ladder dip that ends before the output trips. In each of the following smoke jobs, the engine exited 0 and only `t_trip` was absent. The corresponding local log also lacks that measurement.

{{SMOKE_NONPASS}}

The full run's environment and provenance follow. Each summary records the instance types and availability zones for its run. [Smoke summary](smoke/summary.json) · [Full-run summary](full/summary.json)

{{FULL_GATE}}

The runner checks `runner_compatibility` before simulation. The harness requires `match` on each accepted report.

## 3. Comparison with the local record

Made with the landed `compare_dwell.py` (unchanged, from the previous record's `tools/`), which reads the local record from git at `{{RECORD_REF}}` and replays the harness's own collector on every retained fleet report. Per deck, the submitted deck was compared with the committed local deck of the same name (`*/decks.csv`): all identical modulo the PDK install path and the PDK version header.

**Inputs.** `design/netlist/por_output_chain.spice`, `control/dwell_sweep.spice` and `testbench/tb.json` have the same sha256 at `{{REF}}` as at `{{RECORD_REF}}`, so the schematic arm is input-identical. `layout/postlayout/por_output_chain.spice` does not (#324), so the post-layout arm is not, and no post-layout agreement is claimed anywhere in this record.

**Cross-build, cross-engine (DR-032 §3).** The local record is `open_pdks c6d73a35` on ngspice-46; the fleet ran `open_pdks f6eeac7d` on ngspice-47. This is a reproduction check, not a bit-for-bit one.

### 3.1 Smoke: raw measurements, schematic, both bias arms

{{SMOKE_ROWS}}

{{SMOKE_QTY}}

Bars: settled values and Part A extremes abs ≤ 1 mV; Part B sampled extremes abs ≤ 10 mV and on the same side of 1.0 V; crossing time rel ≤ 1 %, taken against the crossing time (`t_trip` − 2 ms). `ndg_pre` sits at the microvolt level, so only its absolute bar is meaningful.

{{SMOKE_TABLES}}

{{SMOKE_PRINTED}} Derived over the two smoke points: slowest stress-bias crossing 22.420 µs and `T_dip,min(new)` 25 µs, on both sides, and every trips/no-trip cell of both ladder points is the same on both sides. The smoke is not a pinned value.

### 3.2 Full command: the accepted Part A decks, schematic

The full command accepted {{ARMS_SENTENCE}} Every accepted deck is compared below.

{{FULL_ROWS}}

{{FULL_QTY}}

### 3.3 Coverage by arm, and what each complete arm derives

{{ARM_COVERAGE}}

- **Stress arm, schematic (complete, 81 of 81 points).** This is the arm `T_dip,min(new)` is pinned from. Its slowest crossing is the record's to the microsecond, inside the 1 % bar, and its three slowest points are the record's three: {{LADDER_POINTS_SCH}}
- **Nominal arm, schematic (50 of 81 points).** The 50 accepted points are all inside the bars; the arm's slowest crossing over the record's whole grid cannot be checked against a partial set, so it is not judged.
- **`T_dip,min(new)` is not derived from this run.** The rule takes the slowest crossing over both netlists, and no post-layout deck was reached. The packed run of PR #809 remains the batch measurement of the whole grid; this run adds the literal command's own reproduction of the schematic stress arm.
- **Part B (the finite-width ladder) was not reached**, so this run adds no ladder classification beyond the smoke's two points.

The comparison tool renders the retained measurements below and in `full/tables.md`. The full command stopped before writing its results table, so the comparator verified zero printed cells. Both arrays in `full/printed_table_diffs.json` are empty.

{{FULL_TABLES}}

### 3.4 The earlier smoke exceptions, kept visible

A smoke comparison at 06:14 UTC on 2026-12-21 (an earlier builder step on #336) applied a relative bar of 1e-4 and recorded 11 Part B sampled extremes outside it, the largest of them a relative move of 1.09 %. That bar was recorded before the landed 10 mV-and-same-side bar (07:51 UTC) and is not this record's criterion; it is reported beside the Part B result so the exceptions are not superseded silently. By absolute move, the largest of those 11 is on `ndg_max`:

- Smoke, schematic: {{SMOKE_OLDBAR}}
- Full command: no Part B deck was reached, so there is nothing to count under either bar.

### 3.5 What the differences are

- **Crossing times** (`t_trip`) differ in four raw rows of `full/measurements.csv`. Three `ff` points shifted by +0.01 µs and one `fs` point by −0.01 µs. Each relative difference was under 0.1%, within the 1% bar.
- **Part B sampled extremes** (`pgdg_min`, `ndg_max`, `pgdg_end`) depend on the last solver timestep inside the dip window. The largest absolute difference in the smoke was 3.184 mV on `ndg_max`, within the 10 mV limit. All samples stayed on the same side of the 1.0 V threshold as their local counterparts.
- **Settled values** (`pgdg_pre`, `ndg_pre`): DC operating points; they agree to the log's resolution or to 1e-10 V.

## 4. Fleet state and the refusal

{{FLEET_RANGE}} {{FLEET_FULL_WINDOW}}

A reading of the fleet's own summary once a minute, `klt sim --list-jobs`, for the whole of both runs (every k-th line shown; the full log is `fleet-observations.txt`):

```
{{FLEET_SAMPLES}}
```

**The refusal, as the fleet gave it.** The full command's request for deck #99 of 324 in the sweep's job order, `d_schematic__nominal__ff_125c_3.63v`, was staged at 11:58:39Z. klt submitted it as job `klt-sim-4a1d83647eea`, then waited out its full `--wait-for-capacity 600` budget without a launch and returned (klt exit 1):

```
batch backend failed: batch-fleet-provision.sh launch failed (exit 75): error: 224 vCPU already
running + 1 instance(s) of up to 32 vCPU exceeds BATCH_MAX_VCPU=224, and only 0 type(s) fit the
0 vCPU left (floor 2) — the spot quota is shared with ci-spot (batch-fleet.md §vCPU budget)
(capacity wait budget of 600s exhausted after 6 launch attempt(s))
code: batch_no_capacity
```

The harness raises that as a `BatchResultError` for the deck. `runner.run_decks` hands deck results back in job order, so when its iterator reached deck #99 the run ended: exit 1 at {{FULL_END}}, 131 decks accepted, 1 refused, {{NEVER_STAGED}} never staged, Part B never reached. Every other request the command staged was accepted; there was no other refusal, no launch failure and no version or model-library mismatch.

To read the full stderr, run the following from the repository root on a fleet worker configured for the artifact broker.

```sh
manifest=manifests/artifacts/por-output-chain-deglitch-dwell-{{RECORD_ID}}.manifest.json
entry=por-output-chain-deglitch-dwell/{{RECORD_ID}}/full/refused/literal-full.stderr.txt
klt artifact get "$manifest#$entry" -o -
```

**This is a capacity condition, not a client/runner one.** The enforced match held on all {{ACCEPTED_TOTAL}} accepted reports of both runs. It clears on its own when the fleet is below its vCPU budget; the AC's instruction for this case is to record the job ID and the precise failure and re-park on that prerequisite, which is what the PR carrying this record does.

**Why the literal command is exposed to it.** The shipped per-deck path sends each deck as its own fleet job, sized up to 32 vCPU for a sub-second simulation, and resubmits only on the instance-count cap (`BATCH_MAX_CONCURRENT_INSTANCES`), not on the vCPU cap. A full grid is therefore 372 independent 600-second capacity waits, and one exhausted wait ends the run. Under a fleet held at its budget by other work (first paragraph of this section), that is a matter of how many decks are submitted before one wait runs out: here, the 99th. #810 tracks packing these decks into shared requests, which would cut the number of launches; it had not landed when this ran.

## 5. Artifact verification

- **Landed manifest** (PR #809), `manifests/artifacts/por-output-chain-deglitch-dwell-20261221-074305-11167b1.manifest.json`, 1,488 entries, against the broker: {{VERIFY_OLD}}. It was run twice: a first pass gave {{VERIFY_OLD_FIRST}} (summary under `landed_manifest_first_pass` in `verify/summary.json`); the second pass is the retained result, with its exit status.
- **This record's manifest**, `manifests/artifacts/por-output-chain-deglitch-dwell-{{RECORD_ID}}.manifest.json`, against the broker after publication: {{VERIFY_NEW}}

The verification logs are under `verify/`.

## 6. Cross-run check

{{CROSSRUN}} The same deck measured twice by different Spot instances is itself a check that the fleet result does not depend on the instance. Rows: `cross-run.csv`.

## 7. Where the raw evidence is

Raw bytes are in the artifact store under [DR-030](../../../../spec/decision-records/DR-030-evidence-artifact-store.md), named by sha256 in the manifest of §5, entry prefix `por-output-chain-deglitch-dwell/{{RECORD_ID}}/`:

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
