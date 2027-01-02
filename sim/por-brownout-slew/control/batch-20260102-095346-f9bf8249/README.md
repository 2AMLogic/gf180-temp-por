# The net-attribution control on the batch fleet (#913)

This directory records how the rows in
[`../net_attribution_results.md`](../net_attribution_results.md) were
produced on 2027-01-02: the 60-deck control re-run on the integrated
extraction `layout/postlayout/temp_por_top.spice` @ `179303f775cde…` (GDS
`91f1e968…`), after #865 and #912 merged. It replaces the run recorded in
[`../batch-20261228-033831-2870a5bd/`](../batch-20261228-033831-2870a5bd/README.md).

Everything the results file says about the path is read from the evidence
`runner.run_decks` left beside each log (`../logs/klt-na-*.request.json`,
`.report.json`, `.raw.sha256`) and reproduced by `--report-only`; this file
adds only what those reports cannot show: the commands, the wall-clock
sequence, and the capacity refusals.

| | |
| --- | --- |
| Source commit of the run | `f9bf82493e11f4cb900c975b6a53cec826183f90` (`origin/main` at the time). The script ran unmodified; its deck-identity check was widened afterwards for the current runner's report shape (below), which affects replay only |
| Command | `python3 sim/por-brownout-slew/control/run_net_attribution.py --backend batch --klt-pin 0.10.15 --previous 837bf6743e80f5cd870f914e6368efa1d3ea7a3e` — [`run.sh`](run.sh) |
| Started / ended (UTC) | 2027-01-02T09:53:46Z / 11:10:29Z, exit status 1 (17 decks refused, below) |
| Client / runner klt | `0.10.15` (pinned with `--klt-pin`, a throwaway `uvx` environment; the host's own klt is `0.10.19.dev357`) against a fleet runner of `0.10.15`; `runner_compatibility: match` on all 60 reports |
| Runner image | the fleet's default runner image at the time (its launch template's default version 22, read on 2027-01-02 while the run was in flight). Its image id is not recorded: batch reports no longer carry cloud image or instance ids, so the results file's section 8 prints `AMI —`, and this record follows the same rule |
| Capacity wait | `--wait-for-capacity 600`, passed by the harness (`klt_batch.BatchConfig.wait_for_capacity_s`) on the first pass; 1800 s on the resubmission |
| Deck timeout | the harness default of 1800 s per deck, which makes `max_units_per_job` 1: one fleet job per deck, 60 jobs |
| Where it ran | a dispatch worker (`KLT_SIM_BACKEND=batch`); no `ngspice` was run locally |

## Sequence

1. **09:53:46Z – 11:10:29Z, the shipped command.** 43 of 60 decks came back,
   each on its own Spot job (`c7i.4xlarge`, `m6i.4xlarge`), engine runtime
   4.8 s median and 6.4 s max per deck. The fleet's shared vCPU budget
   (`BATCH_MAX_VCPU=1024`) was saturated by other work for the whole pass —
   its refusals read `320 vCPU already running + 640 vCPU in flight …` — and
   17 decks exhausted the 600 s capacity wait:
   `batch-fleet-provision.sh launch failed (exit 75)`, `batch_no_capacity`.
   klt does not treat that refusal as a capacity wait beyond the budget, and
   neither does the harness, so the run ended in `runner.DecksFailed` with
   those 17 decks in `failed_jobs` ([`run.stderr.txt`](run.stderr.txt)). The
   43 accepted decks had already been published with their evidence.
2. **11:17Z – 11:24Z, the 17 refused decks alone.** [`resubmit.py`](resubmit.py)
   rebuilds the control's deterministic deck list through the control's own
   module, takes exactly the names `DecksFailed` reported, and hands them to
   `runner.run_decks` on a fresh `BatchConfig` whose `wait_for_capacity_s`
   is 1800 — the resubmission the harness documents, never a local run. A
   shell quoting slip split the list, so it went out as two invocations
   ([`resubmit-1.stdout.txt`](resubmit-1.stdout.txt), one deck, and
   [`resubmit-2.stdout.txt`](resubmit-2.stdout.txt), sixteen) running
   concurrently on disjoint decks; the stray lines in
   [`resubmit-1.stderr.txt`](resubmit-1.stderr.txt) are that slip, not a
   fleet message. All 17 were accepted on their first launch attempt
   (capacity waits of at most 27 s). Nothing was re-run locally and no
   accepted deck was submitted twice.
3. **Results regenerated from the tree:**
   `python3 sim/por-brownout-slew/control/run_net_attribution.py --report-only --previous 837bf6743e80f5cd870f914e6368efa1d3ea7a3e`.
   The run itself never reached `write_results` (it raised first), so the
   committed results file is this command's output over the 60 committed
   logs. `--previous` names the commit holding the rows being replaced, so
   section 7 reads the previous star-model run's logs out of git there.
   Plain `--report-only` reuses the full revision recorded in section 7 and
   reproduces the file byte for byte.

Net: 60 fleet jobs, first request submitted 09:53:48Z, last job terminal
11:24:37Z. All 60 `../logs/na-*.log` are bound to a retained report by
`../logs/klt-na-*.raw.sha256`.

## What the run does not say

- At 3.4 mV/µs, all 24 corners with klt status `error` fail the electrical
  discriminator: their measured minimum RESETn/VDD exceeds 0.1 in the dip
  window. In 21 of those corners `t_rst` is absent. At 3.63 V the `pg`,
  `loop` and `bias` arms reach valid-low after the window closes. These are
  the same counts and the same decks as the run this one replaces.
- **Report shape.** klt's committable-evidence rule records a file Git
  ignores — the deck body the harness stages under `control/batch/` — as
  `{"path": null, "scope": "external"}`, where the 0.10.0 runner named its
  path. The control's "fleet report names a different deck" check read that
  path, so replay refused every report with
  `invalid retained fleet report`. `check_fleet_inputs` now checks the name
  when a path is present and otherwise accepts only that external shape
  with the report's two records of its own deck-body digest in agreement;
  the harness had bound that digest to this deck's staged body and request
  (`klt_batch.check_envelope_input`) before writing each binding. Every
  digest in the closure is unchanged from the 0.10.0 shape.
- The script has no built-in way to resubmit a refused subset or to wait
  out a saturated fleet across a whole grid; `resubmit.py` here is a one-off
  driver for the harness's documented `failed_jobs` path, not part of the
  control. On a busy fleet the 600 s per-request wait cost 17 of 60 decks a
  second pass.
