# The net-attribution control on the batch fleet (#321)

This directory records how the rows in
[`../net_attribution_results.md`](../net_attribution_results.md) were produced
on 2026-12-28: the first batch run of `run_net_attribution.py`, and the first
time its 60 decks were measured against the star-model extraction
`layout/postlayout/temp_por_top.spice` @ `289152546834…`. It replaces the
"attended session on the build box" route the 2026-10-08 decision on #321
picked, because #331 has since given the control a batch path and #826 showed
the fleet running a control grid of this harness.

Everything the results file says about the path is read from the evidence
`runner.run_decks` left beside each log (`../logs/klt-na-*.request.json`,
`.report.json`, `.raw.sha256`) and reproduced by `--report-only`; this file
adds only what those reports cannot show: the commands, the wall-clock
sequence, and one refusal.

| | |
| --- | --- |
| Source commit of the run | `2870a5bdefaf8361776448fbd4684b8c20ecafe0` (`origin/main` at the time; the script was loaded unmodified) |
| Command | `python3 sim/por-brownout-slew/control/run_net_attribution.py --backend batch --klt-pin 0.10.0` — [`run.sh`](run.sh) |
| Started / ended (UTC) | 2026-12-28T03:38:31Z / 2026-12-28T04:22:27Z, exit status 1 (two decks refused, below) |
| Client / runner klt | `0.10.0` (pinned with `--klt-pin`, a throwaway `uvx` environment; the host's own klt is `0.10.15.dev36` and the runner refuses it) against a fleet runner of `0.10.0`; `runner_compatibility: match` on all 60 reports |
| Runner image | `ami-001472b34c8e75632`, the default version (16) of launch template `eda-batch-runner`, read on 2026-12-28 while the run was in flight with `aws --profile batch-runner-submit ec2 describe-launch-template-versions` — the image #826's reports had named |
| Capacity wait | `--wait-for-capacity 600`, passed by the harness (`klt_batch.BatchConfig.wait_for_capacity_s`) |
| Deck timeout | the harness default of 1800 s per deck, which makes `max_units_per_job` 1: one fleet job per deck, 60 jobs |
| Where it ran | a dispatch worker (`KLT_SIM_BACKEND=batch`); no `ngspice` was run locally |

## Sequence

1. **03:38:31Z – 04:22:27Z, the shipped command.** 58 of 60 decks came back,
   each on its own Spot job (`m6i.4xlarge`), engine runtime 5.5 s median and
   6.5 s max per deck. Two were refused before any job existed:
   `na-sch-2.5mvus-3.30v` and `na-all-3.4mvus-3.30v`, with
   `batch-fleet-provision.sh launch failed (exit 75)` — the fleet's vCPU
   budget was full (`256 vCPU already running + 416 vCPU in flight …`). klt
   does not treat that refusal as a capacity wait, and neither does the
   harness, so the run ended in `runner.DecksFailed` with those two decks in
   `failed_jobs` ([`run.stderr.txt`](run.stderr.txt); its displayed source
   lines are from the script as edited after the run started, not the code
   that ran). The 58 accepted decks had already been published with their
   evidence, as the harness's docstring says.
2. **04:24:03Z – 04:31:01Z, the two refused decks alone.**
   [`resubmit.py`](resubmit.py) rebuilds the control's deterministic deck
   list through the control's own module, takes exactly the two names
   `DecksFailed` reported, and hands them to `runner.run_decks` on a fresh
   `BatchConfig` — the resubmission the harness documents. Same backend, same
   pin, two more jobs (`klt-sim-16a921e1ce0b`, `klt-sim-ff12fcd76e2b`), both
   accepted. Nothing was re-run locally and no accepted deck was submitted
   twice.
3. **Results regenerated from the tree:**
   `python3 sim/por-brownout-slew/control/run_net_attribution.py --report-only --previous 2870a5bd`.
   The run itself never reached `write_results` (it raised first), so the
   committed results file is this command's output over the 60 committed
   logs. `--previous` names the commit holding the rows being replaced, so
   section 7 of the results file reads the dangling-leg logs out of git there.
   Plain `--report-only` reuses the full revision recorded in section 7.
   Replay reads the saved deck settings and checks the DUT and stimulus
   against each bound fleet report. The replay digest also identifies the
   complete set of decks, logs and input files if fleet metadata is lost.

Net: 60 fleet jobs, first request submitted 03:38:35Z, last job terminal
04:30:59Z. All 60 `../logs/na-*.log` are bound to a retained report by
`../logs/klt-na-*.raw.sha256`.

## What the run does not say

- At 3.4 mV/µs, all 24 corners with klt status `error` fail the electrical
  discriminator: their measured minimum RESETn/VDD exceeds 0.1 in the dip
  window. In 21 of those corners `t_rst` is absent. At 3.63 V the `pg`,
  `loop` and `bias` arms reach valid-low after the window closes.
  The separate klt diagnostics identify unavailable measurements. All 24
  lack `t_pgdg` (the only missing measurement for `pg` at 3.63 V), 21 lack
  `t_rst` and `vdd_at_rst`, and 15 lack `t_bok`, `t_praw`, `vdd_at_praw`
  and `vsg_at_praw`.
- The script has no built-in way to resubmit a refused subset; `resubmit.py`
  here is a one-off driver for the harness's documented `failed_jobs` path,
  not part of the control.
