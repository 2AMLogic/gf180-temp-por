# The packed dwell sweep through the shipped entry point on the batch fleet (#336)

This directory is the evidence for the acceptance criteria of
[#336](https://github.com/2AMLogic/gf180-temp-por/issues/336) after PR #813:
from one recorded source commit that includes #824 (the packed batch path),
the shipped smoke command and then the shipped full-grid command of the
dwell sweep, each run exactly as written with `--events PATH`, on the batch
fleet with the client/runner version check enforced, and compared with the
committed local record. It also carries the outstanding live-verification
criterion of #331.

- **Source commit of both runs**: `{{REF}}` (`origin/main` at the time of the run, the merge of #825; it includes #824. Each command ran in its own disposable detached clone at that commit.)
- **Local record**: the committed `control/decks/d_*` and `control/logs/d_*` at `{{RECORD_REF}}` (2026-08-11, ngspice-46, `gf180mcuD@c6d73a35`) and the `dwell_results.md` generated from them
- **Client / runner**: klt `0.10.0` pinned with `--klt-pin 0.10.0` against a fleet runner of klt `0.10.0`, version check enforced
- **Tolerances and baseline**: recorded in [`tolerances.md`](tolerances.md) at 21:42Z, before the first submission; the bars are the landed ones, reused unchanged
- **Previous records**: [PR #813](../batch-20261221-113654-0b127766/README.md) ran the per-deck shipped commands (the smoke complete, the full command refused on fleet capacity after 131 decks); [PR #809](../batch-20261221-074305-11167b1/README.md) ran the grid through a custom driver

**Outcome in one paragraph.** Both shipped commands completed, in order, each
on its first and only launch. The smoke exited {{SMOKE_EXIT}} with
{{SMOKE_ACCEPTED}}. The full command, started after the smoke's reports had
passed the enforced-match check, exited {{FULL_EXIT}} with {{FULL_ACCEPTED}}
in {{FULL_WALL}}. Every accepted report of both runs was under an enforced
client/runner match ({{FULL_VERSIONS}}). Against the local record the full
command compares {{FULL_SCH_ROWS}} schematic measurement rows with
{{FULL_SCH_OUTSIDE}} outside the bars fixed beforehand; the schematic stress
arm's slowest crossing is {{SCH_WORST}}, and the rule pins `T_dip,min(new)` at
{{BATCH_TDIP}} on the fleet against {{LOCAL_TDIP}} in the record. The
post-layout arm is reported as fresh data; no agreement with the stale record
is claimed (#324). This record's manifest was verified against the broker
({{VERIFY_NEW}}).

## Verdict

| acceptance criterion (#336) | result | where |
| --- | --- | --- |
| From one commit that includes #824, the shipped smoke with `--events PATH`: exit 0, 20/20 decks accepted, version check enforced | **met**: exit {{SMOKE_EXIT}}, {{SMOKE_ACCEPTED}}; `runner_compatibility: match` on every report | §1, §2 |
| The same command without `--smoke` (new `--events` path) to completion: 372 decks, 324 probe and 48 ladder; no custom full-grid driver and no local-ngspice fallback | **met**: exit {{FULL_EXIT}}, {{FULL_ACCEPTED}}; every requested deck has a retained request, report and raw log | §1, §2, §7 |
| Retain per run: command, source commit, start/end, exit status, backend, client/runner versions, PDK/model/engine provenance, job IDs, event ledger, per-deck request, report and raw log, batch receipts | **met** | §1, §2, §7 |
| Tolerances and baseline recorded before submitting; landed bars reused; earlier smoke exceptions disclosed | **met** | `tolerances.md`, §3.5 |
| Both schematic bias arms across the complete PVT grid against input-identical local evidence, with absent measurements, ladder classifications and derived bounds; differences explained per DR-032 | **{{SCHEMATIC_ARMS}}** on both arms; {{FULL_SCH_OUTSIDE}} rows outside the bars; {{CLASS_CHANGES}} ladder classification changes | §3.2–§3.6 |
| Post-layout results as fresh data, equivalence unverified until #324 | **met**: reported, not judged | §3.2, §3.3 |
| Append-only evidence in a new dated directory with its own DR-030 manifest; `klt artifact verify` of that manifest against the broker, retained | **met**: {{VERIFY_NEW}} | §5, §7 |
| Links from #331 and #336; the Judge records the verification marker naming the evidence head | left to the PR and the Judge | — |

## 1. The ordered command sequence

| run | command | started (UTC) | ended (UTC) | wall | decks | accepted | fleet jobs | exit |
| --- | --- | --- | --- | ---: | --- | ---: | --- | --- | ---: |
{{SMOKE_ROW}}
{{FULL_ROW}}

The two commands, in order, with nothing else on the line:

```
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --events smoke.events.jsonl --smoke
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --events full.events.jsonl
```

- **No driver, no retry, no fallback.** Each command is the sweep's own `main()`, submitting through `runner.run_decks` as the harness does: on the batch backend every deck is given the sweep's `BATCH_DECK_TIMEOUT_S` of 120 s, under which the nine process corners of one (netlist, bias, temperature, supply) share one `klt sim --backend batch --wait-for-capacity 600` request, and so one fleet job. Nothing was resubmitted by hand and nothing ran on a local ngspice. The wrappers that ran them are `tools/run_smoke.sh` and `tools/run_full.sh`; their only additions are the start/end timestamps, the exit-status file and the output capture.
- **The ledgers are the shipped ones.** `--events` makes the command write one JSONL row per deck after each phase, from `runner.replay_decks` verifying the retained fleet artifacts. They are committed as [`smoke/events.jsonl`](smoke/events.jsonl) and [`full/events.jsonl`](full/events.jsonl); no ledger was reconstructed after the fact.
- **No `-j`.** The command's own default was used. The largest number of requests in flight at once is measured from the reports and given below.
- **Ordering.** The full command was started at {{FULL_START}}, after the smoke had exited {{SMOKE_EXIT}} at {{SMOKE_END}} and its 20 reports had been checked for the enforced match (§2). The smoke's whole checkout was left untouched; the full command ran in a second clone.
- **Environment.** The host's own environment was used unchanged: no AWS configuration override. Before the run, nine `aws --profile batch-runner-submit` calls on this host succeeded and a tenth was refused by the API for an invalid filter parameter (so it, too, reached the service); none failed on credentials, so the instance-metadata retry settings an earlier session had needed were not applied.
- **Preflight for the pin.** The live launch template `eda-batch-runner` (default version 16, `ami-001472b34c8e75632`, read 2026-12-21T21:41Z) was the image whose runner had reported klt 0.10.0 in every accepted report of PR #813, so the client was pinned to 0.10.0. The run's own enforced check is the acceptance evidence, not that reading. The host's own `klt` is `0.10.11.dev33+gcaa7195755de`, which the runner's check refuses, so it was not used to submit.

Smoke timing: {{SMOKE_TIMING}}

Full command timing: {{FULL_TIMING}}

## 2. What the fleet ran (the enforced match)

Both runs passed the enforced client/runner, model-library and PDK-stamp checks. The job ledgers give the following outcomes for the jobs that carried accepted decks. A Part A job of the full command carried nine decks, a Part B job one; the smoke's jobs carried one deck each. [Smoke jobs](smoke/jobs.csv) · [Full-run jobs](full/jobs.csv)

| Run | Job terminal states | Report statuses |
| --- | --- | --- |
{{SMOKE_OUTCOMES}}
{{FULL_OUTCOMES}}

The control accepts a ladder dip that ends before the output trips. In each of the following jobs the engine exited 0 and only `t_trip` was absent. The corresponding local log also lacks that measurement.

Smoke:

{{SMOKE_NONPASS}}

Full command:

{{FULL_NONPASS}}

The full run's environment and provenance follow. Each summary records the instance types and availability zones for its run. [Smoke summary](smoke/summary.json) · [Full-run summary](full/summary.json)

{{FULL_GATE}}

The runner checks `runner_compatibility` before simulation. The harness requires `match` on each accepted report, and the comparator's `enforced_match_ok` is true for both runs.

## 3. Comparison with the local record

Made with the landed `compare_dwell.py` (unchanged, imported from the PR #809 record's `tools/`), which reads the local record from git at `{{RECORD_REF}}` and replays the harness's own collector on every retained fleet report. Its one layout-dependent call, the evidence reader, is replaced by this record's `tools/packed_evidence.py`, which reads the packed layout through `runner.replay_decks`; every bar, table and derived quantity is the landed one. Per deck, the submitted deck was compared with the committed local deck of the same name (`*/decks.csv`): all identical modulo the PDK install path and the PDK version header.

**Inputs.** `design/netlist/por_output_chain.spice`, `control/dwell_sweep.spice` and `testbench/tb.json` have the same sha256 at `{{REF}}` as at `{{RECORD_REF}}`, as do the 194 committed schematic dwell decks and their logs, so the schematic arm is input-identical. `layout/postlayout/por_output_chain.spice` does not (#324), so the post-layout arm is not, and no post-layout agreement is claimed anywhere in this record.

**Cross-build, cross-engine (DR-032 §3).** The local record is `open_pdks c6d73a35` on ngspice-46; the fleet ran `open_pdks f6eeac7d` on ngspice-47. This is a reproduction check, not a bit-for-bit one.

### 3.1 Smoke: raw measurements, schematic, both bias arms

{{SMOKE_ROWS}}

{{SMOKE_QTY}}

Bars: settled values and Part A extremes abs ≤ 1 mV; Part B sampled extremes abs ≤ 10 mV and on the same side of 1.0 V; crossing time rel ≤ 1 %, taken against the crossing time (`t_trip` − 2 ms). `ndg_pre` sits at the microvolt level, so only its absolute bar is meaningful.

{{SMOKE_TABLES}}

{{SMOKE_PRINTED}} Derived over the two smoke points: slowest stress-bias crossing 22.420 µs and `T_dip,min(new)` 25 µs, on both sides, and every trips/no-trip cell of both ladder points is the same on both sides. The smoke is not a pinned value.

### 3.2 Full command: raw measurements, both netlists

The full command accepted all {{FULL_PROBE}} probe decks and {{FULL_LADDER}} ladder decks.

Schematic, the arm equivalence is claimed for:

{{FULL_SCH_SENTENCE}}

{{FULL_QTY}}

Post-layout, reported as fresh data and not judged, because the DUT is not the record's (#324):

{{FULL_PL_SENTENCE}}

{{FULL_QTY_POSTLAYOUT}}

### 3.3 Coverage by arm, and what each complete arm derives

{{ARM_COVERAGE}}

- **Stress arm, schematic (complete, 81 of 81 points).** This is the arm `T_dip,min(new)` is pinned from. Its slowest crossing is {{SCH_WORST}}, inside the 1 % bar, and its ladder points are compared with the record's below.
- **Nominal arm, schematic (complete, 81 of 81 points).** The arm that measures the 1/I_BIAS scaling the rule argues from; its slowest crossing is compared on the same bar.
- **Derived bounds.** The rule takes the slowest crossing over both netlists, so the batch value below is the batch grid's own, with the post-layout arm that is not the record's:

{{DERIVED}}

Over the schematic arm alone the batch slowest crossing of {{SCH_WORST_BATCH}} would give the bound {{SCHEMATIC_ONLY_BOUND}} under the same rule.

### 3.4 The ladder, at the control's stated resolution

{{LADDER_CELLS}}; {{CLASS_CHANGES}} schematic cells changed trips/no-trip classification, and {{FIRST_TRIP_MISMATCH}} ladder points tripped first at a different width ({{FIRST_TRIP_WHO}}).

{{FIRST_TRIP}}

### 3.5 The earlier smoke exceptions, kept visible

A smoke comparison at 06:14 UTC on 2026-12-21 (an earlier builder step on #336) applied a relative bar of 1e-4 and recorded 11 Part B sampled extremes outside it. That bar was recorded before the landed 10 mV-and-same-side bar (07:51 UTC) and is not this record's criterion; it is reported beside the Part B result so the exceptions are not superseded silently.

- Smoke, schematic: {{SMOKE_OLDBAR}}
- Full command, schematic: {{FULL_OLDBAR}}
- Full command, post-layout (fresh data): {{FULL_OLDBAR_POSTLAYOUT}}

### 3.6 What the differences are

Smoke, schematic:

{{SMOKE_DIFFS}}

Full command, schematic:

{{FULL_DIFFS}}

{{FULL_TABLES}}

## 4. Fleet state during the runs

{{FLEET_RANGE}} A reading of the fleet's own summary once a minute, `klt sim --list-jobs`, from before the smoke started to the end of the full command (every k-th line shown; the full log is `fleet-observations.txt`):

```
{{FLEET_SAMPLES}}
```

The packed path exposed the full command to 84 fleet jobs instead of the 372 the per-deck path launches, each with its own `--wait-for-capacity 600`.

## 5. Artifact verification

**This record's manifest**, `manifests/artifacts/por-output-chain-deglitch-dwell-{{RECORD_ID}}.manifest.json`, against the broker after publication: {{VERIFY_NEW}}

The run's log is under `verify/`. The two earlier manifests (#809, #813) were re-hashed against the broker in PR #813 and are not repeated here.

## 6. Cross-run check

{{CROSSRUN}} The same deck measured twice by different Spot instances is itself a check that the fleet result does not depend on the instance. Rows: `cross-run.csv`.

## 7. Where the raw evidence is

Raw bytes are in the artifact store under [DR-030](../../../../spec/decision-records/DR-030-evidence-artifact-store.md), named by sha256 in the manifest of §5, entry prefix `por-output-chain-deglitch-dwell/{{RECORD_ID}}/`:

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
