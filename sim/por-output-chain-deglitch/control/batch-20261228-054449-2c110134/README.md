# The dwell sweep on the current extraction, through the shipped command on the batch fleet (#324)

This directory records how [`../dwell_results.md`](../dwell_results.md) and
the `d_*` decks and logs of the run that wrote it were produced on
2026-12-28: the shipped entry point of
`control/run_dwell_sweep.py` (`--backend batch --klt-pin 0.10.0 --events PATH`),
unmodified, against `layout/postlayout/por_output_chain.spice` @ `7184b52b…`
(the 2026-12-20 `NBTOP`/`NDG` trim, GDS `942e85d7…`). It replaces the rows the
file carried from the pre-#314 extraction (`2722ab83…`, 2026-08-11).

| | |
| --- | --- |
| Source commit of the run | `2c1101349ffaa746b8027cf96e9d4f8c726ff11e` (`origin/main` at the time; [`head`](head)) — the commit the results header's `git:` line names |
| Shipped command | `python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --events full.events.jsonl` — [`run.sh`](run.sh), no `-j`, no `--smoke` |
| Started / ended (UTC) | 05:44:56Z / 06:20:28Z, exit 1 (`DecksFailed`, below) — [stdout](run.stdout.txt), [stderr](run.stderr.txt) |
| Resumption | [`resume.py`](resume.py) through [`resume.sh`](resume.sh): 06:23Z–06:34Z (exit 1, refused again) then 06:44:24Z–07:09:44Z (exit 0) |
| Client / runner klt | `0.10.0` (`--klt-pin`, a throwaway `uvx` environment; the host's own klt is `0.10.15.dev183` and the runner refuses it) against a fleet runner of `0.10.0`; `runner_compatibility: match` and model library `match` on all 84 retained reports |
| Runner image | `ami-001472b34c8e75632`, default version (16) of launch template `eda-batch-runner`, read 2026-12-28T05:47Z |
| Capacity wait | `--wait-for-capacity 600` (the harness's `BatchConfig` default) for the shipped command and the first resubmission; `1800` for the second resubmission and the Part B that followed it, below |
| Deck timeout | the sweep's `BATCH_DECK_TIMEOUT_S` = 120 s, under which the nine process corners of one (netlist, bias, temperature, supply) share one request: Part A 36 requests of 9, Part B 48 requests of 1 |
| Where it ran | a dispatch worker (`KLT_SIM_BACKEND=batch`); no `ngspice` was run locally |
| Fleet jobs | 84 accepted: 36 Part A, 48 Part B; `m6i.4xlarge` × 69, `c7i.4xlarge` × 9, `c6i.4xlarge` × 6 |

## What the shipped command did, and why it needed resuming

Part A submitted its 36 packed requests eight at a time. The fleet's shared
vCPU budget was over-reserved for most of the run (`klt sim --list-jobs` read
between −16 and −336 vCPU remaining); klt waited each refusal out for its
600 s budget and then gave up on nine requests. `run_all` wrote the shipped
ledger ([`full.events.jsonl`](full.events.jsonl), one row per deck) and
`run_decks` raised `DecksFailed`: **243 decks accepted on 27 requests, 81
refused on 9**, every refusal `batch_no_capacity`
(`batch-fleet-provision.sh launch failed (exit 75) … capacity wait budget of
600s exhausted`). The 243 accepted decks had already been published with
their evidence, as the harness's docstring says. `run_sweep` raised before
Part B and `write_results`, so nothing was written to `dwell_results.md`.

The resubmission is the one the harness documents for that case
(`DecksFailed.failed_jobs` handed to `runner.run_decks` on a fresh
`BatchConfig`). [`resume.py`](resume.py) reads the refused decks from the
shipped ledger rather than a typed list, rebuilds their text through
`run_dwell_sweep.part_a_jobs`, resubmits exactly those through the sweep's own
`run_all` with a second ledger, then rebuilds Part A's measurement map over
the whole roster with `runner.replay_decks` (the harness's collector
re-judging every retained report) before running Part B and `write_results`
as `run_sweep` does.

- **First resubmission, 600 s wait** ([`resume.events.jsonl`](resume.events.jsonl), 06:23Z–06:34Z): 27 decks accepted on 3 requests, **54 refused on 6** (`batch_no_capacity` again). `resume.py` stopped before Part B.
- **Second resubmission, 1800 s wait** ([`resume-2.events.jsonl`](resume-2.events.jsonl), [`resume2.stdout.txt`](resume2.stdout.txt), 06:44Z–07:09Z): the only departure from the shipped configuration is `BatchConfig.wait_for_capacity_s = 1800` for those 54 decks. All 54 came back on 6 requests, none refused. Part A replayed from retained evidence: **324 of 324 decks accepted**. Part B then ran its 48 single-deck requests on the same `BatchConfig`, so at the same 1800 s wait: **48 of 48 accepted**. Slowest stress-bias crossing 23.110 µs → `T_dip,min(new)` = 30 µs. Exit 0.

Nothing ran locally, no accepted deck was submitted twice, and the three
ledgers together carry exactly one final `accepted` row per deck: 324 Part A
+ 48 Part B.

## The results file's `git:` line

`write_results` samples `git status` when it writes, and it wrote at 07:09Z,
after the manifest correction and the new record had been committed in the
same working tree and while two documentation files were being edited. The
file as the run wrote it therefore carried `39bd1cd5… (dirty)`; it is kept
as [`dwell_results.as-written-at-run.md`](dwell_results.as-written-at-run.md)
for comparison.

The published [results](../dwell_results.md) were regenerated on the
worker by calling `runner.replay_decks` on the retained Part A and Part B
jobs and rendering them with the sweep's `write_results`. Line 10 identifies
the clean source checkout used for the sweep, `2c110134…`. All other bytes
match the as-written file.

## Replay in a fresh checkout

Run these commands from the root of a checkout of this PR.

```sh
control=sim/por-output-chain-deglitch/control
run=$control/batch-20261228-054449-2c110134
output=$(mktemp)
python3 "$run/regen_results.py" --output "$output" && cmp "$output" "$control/dwell_results.md"
```

The [replay script](regen_results.py) uses Python's standard library and the
files in Git. For each deck it verifies that the final accepted ledger job,
the SHA-256 of the retained report, and the named log's SHA-256 from the
artifact manifest match the three fields in the deck's `.raw.sha256` file.
It checks fleet provenance and selects the process and temperature within
that job's report. The probe measurements determine the ladder roster and
the bound through the same functions as the live sweep. Only the preamble
is taken from the as-written file, with the source revision from [head](head).
Every result from “The pinned value” onward is rendered from measurements.
The expected SHA-256 of the complete output is
`86c8f2a695db6f4a3e2d85848b27b72c2fb191b27e69857d8dabbfa5f9427d48`.

To read the raw log bytes as well, pass `--raw-logs` the directory holding
the 372 restored `<deck>.log` files. The script checks each file's size and
digest, compares its parsed measurements with its report corner (including
absent crossings), and renders from the parsed logs. A checkout with
artifact broker access can fetch the logs and run the same comparison.

```sh
manifest=manifests/artifacts/por-output-chain-deglitch-dwell-20261228-054449-2c110134.manifest.json
raw=$(mktemp -d)
jq -r '.entries[].name | select(contains("/logs/"))' "$manifest" > "$raw/names"
while IFS= read -r name; do
    klt artifact get "$manifest#$name" -o "$raw/${name##*/}" || exit 1
done < "$raw/names"
python3 "$run/regen_results.py" --raw-logs "$raw" --output "$output" && cmp "$output" "$control/dwell_results.md"
```

## Where the decks and raw logs are

Not in git. A deterministic re-run of the sweep's decks on the same fleet
engine reproduces the 2026-12-21 evidence runs' deck and log bytes exactly,
and those bytes are already in the artifact store
(`por-output-chain-deglitch-dwell-20261221-*.manifest.json`); CI's
`scripts/check_artifact_manifests.py` refuses to let the bytes of a stored
object be tracked (DR-030). So, as DR-030 prescribes, this run's 372 decks
and 372 logs are stored under their own manifest,
[`manifests/artifacts/por-output-chain-deglitch-dwell-20261228-054449-2c110134.manifest.json`](../../../../manifests/artifacts/por-output-chain-deglitch-dwell-20261228-054449-2c110134.manifest.json)
(744 objects, put with the harness's `evidence_store.publish` by
[`store_run.py`](store_run.py); the raw-log replay command above fetches them),
and `decks/d_*.spice` and `logs/d_*.log` are no longer tracked for this
control, nor are the per-deck `logs/klt-<deck>.request.json` copies, whose
bytes are the requests those manifests already store. What the tree keeps,
per deck, is `logs/klt-<deck>.report.json` and `.raw.sha256` — 744 files —
the second of which binds the stored log's bytes to the report that carried
it; every report names its fleet job. On the host that ran the
sweep they are on disk as the script writes them; `dwell_results.md`'s own
header still describes that layout.

Eight `d_schematic__stress__ff_125c_3.63v__<width>us` decks and logs that a
`--smoke` run had left under `decks/` and `logs/` belong to no roster of this
run and are removed.

### The netlists the archived decks include

The stored decks include `dut_schematic.spice` and `dut_postlayout.spice`,
the names the sweep wrote when this run was made. The bytes it used are kept
in [`inputs/`](inputs/) (`dut_postlayout.spice` is `7184b52b…`). The files of
those names under `../decks/` belong to the asymmetry probe and hold a
different extraction. To re-simulate a fetched deck, put it in a scratch
directory beside `decks/` with these two inputs, so that its relative
includes resolve:

```sh
scratch=$(mktemp -d "$control/replay.XXXXXX")
cp "$run"/inputs/dut_*.spice "$scratch"/
klt artifact get "$manifest#por-output-chain-deglitch-dwell/20261228-054449-2c110134/decks/<deck>.spice" -o "$scratch/<deck>.spice"
```

The sweep now writes `dut_dwell_<variant>.spice`, so a later run overwrites
no sibling control's input. The copies of that name committed under
`../decks/` hold this run's bytes until then.

## What the regenerated sweep says

| | retired extraction (previous file) | current extraction (this run) | moved |
| --- | ---: | ---: | ---: |
| `postlayout` stress, slowest | 20.77 µs (`ss_-40c_2.97v`) | **19.90 µs** (`ss_-40c_2.97v`) | −0.87 µs (−4.2 %) |
| `postlayout` stress, fastest | 6.14 µs (`ff_125c_3.63v`) | 5.67 µs (`ff_125c_3.63v`) | −0.47 µs (−7.7 %) |
| `postlayout` nominal, range | 4.17–1.28 µs | 3.99–1.18 µs | −4.3 % to −7.8 % |
| `schematic` stress, slowest | 23.110 µs (`ss_-40c_3.63v`) | 23.110 µs (`ss_-40c_3.63v`) | unchanged |
| slowest crossing, both netlists → rule | 23.110 µs → **30 µs** | 23.110 µs → **30 µs** | pinned value unchanged (+29.8 %) |
| points that never trip (600 µs probe) | 0 of 324 | **0 of 324** | DR-027 §5 contingency not triggered |
| `postlayout` ladder, first tripping width | 25 µs at all three `ss_-40c` points | **20 µs** at all three | where 19.90 / 19.57 / 19.18 µs put it |

The extracted netlist is still the faster of the two, by more than before:
its slowest crossing is 3.21 µs (13.9 %) under the schematic's 23.110 µs the
rule cuts from, and would have to pass 27.27 µs to move the rule off 30 µs.
Part B confirms the crossing times are `T_dip,min` values and not numbers
taken under a long dip: at each of the three `postlayout` points the
pass/fail flip lands on the first ladder width at or above that point's
Part A crossing (20 µs), and the schematic's on 25 µs, as before.

## Deck against control

[`compare_record.py`](compare_record.py) reads a deglitch record's
`dwell_pgdg_stress_us` / `dwell_pgdg_1x_us` columns (the parent testbench's
own crossing-time measures, `tpgf2` / `tpgf1` past 12.0 ms) against the
`postlayout` `stress` / `nominal` columns of the regenerated Part A table:

| record | extraction | stress arm: identical at 2 decimals | largest rel diff | slowest |
| --- | --- | ---: | ---: | --- |
| [`20261228-065546-844896f`](../../records/20261228-065546-844896f.md) (minted in the same change) | current, `7184b52b` | **74 of 81** | 0.18 % (`ff_125c_3.63v`, 5.67 vs 5.68) | 19.90 µs in both |
| `20260811-210344-5ea1df3` (retired) | pre-#314 | 57 of 81 (the file before this run) | 0.10 % | 20.77 µs in both |
| `20261002-180956-d4369b3` (the record #324 named) | klt 0.6.0 | 0 of 81 | −10.9 % to −18.9 % | 22.34 vs 19.90 µs |
| `20261205-101551-836d27e` | klt 0.8.0 | 0 of 81 | −10.2 % to −17.7 % | 22.16 vs 19.90 µs |

On the same netlist the deck and the control agree as they did on the
retired one — at the binding point to the printed digit, elsewhere within
the last digit. The issue asked for the comparison against
`20261002-180956-d4369b3` expecting a match; that record is two extractions
behind the netlist this sweep ran on, so the agreement is shown against the
record minted from the same netlist instead, and the two older records are
listed to show the difference is the netlist, not the measurement.

## The record minted from the corrected manifest

The manifest's stale strings were corrected first (commit `844896f9`, from
this sweep's figures and the ones below), and the post-layout deglitch grid
was then minted from a clean detached checkout of that commit with the
shipped runner — [`record.sh`](record.sh), [`record.stdout.txt`](record.stdout.txt):

```
python3 sim/run_corners.py sim/por-output-chain-deglitch/testbench-postlayout \
    --backend batch --klt-pin 0.10.0 --supersedes 20261205-101551-836d27e
```

- **First attempt** (06:42:52Z, [`record-attempt-1/`](record-attempt-1/)): the 27 °C request was refused for capacity after the 600 s wait, so the run wrote a record with 27 errored corners (exit 2). That record was never committed — the append-only rule governs the tracked tree, and it was never in it — and its two files are kept here so the id `20261228-064252-844896f` is accounted for. Its 54 measured corners are identical to the second attempt's.
- **Second attempt** (06:55:44Z–07:01:37Z, exit 1): **81/81 measured** on three fleet jobs, `match` on every report; record [`20261228-065546-844896f`](../../records/20261228-065546-844896f.md), `git: 844896f9… (clean)`, **Manifest sha256 `d5d7e4e6…`** — the corrected `tb.json`.
- **79 PASS, 2 FAIL.** `dwell_pgdg_stress_us` is 5.68–19.90 µs and every corner trips inside the 30 µs dip. The two FAILs are `pgdg_min_during_chatter` (min 2.5 V): **2.394 V at `ff_125c_2.97v` and 2.495 V at `ff_125c_3.30v`**, where the klt 0.8.0 record's grid minimum was 2.680 V. The 1.05 µs burst also leaves `tim_min_during_wide_chatter_v` at 0.267 V (bound 0.25 V) and `tim_loss_wide_pct` at +46.7 % at `ff_125c_3.63v`, against −0.09 % worst before. No check was edited.

The manifest's wide-chatter string ("2.27 V post-layout at ff/125 C/2.97 V")
was read before the sweep finished from a `--no-write` run of the same grid
([`probe.sh`](probe.sh), 06:24Z–06:35Z): its 125 °C request came back
27/27 PASS ([report](probe-tt_125c_2.97v.report.json)), the other two were
refused for capacity. That run records nothing and is superseded by the
record above, which reproduces its figures.

## The current record

Review of #903 corrected the width-margin and nominal-arm strings in the
manifest (commit `a5254e01`), so the record was minted again from a clean
detached checkout of that commit with the same command and
`--supersedes 20261228-065546-844896f`. It is
[`20261228-091433-a5254e0`](../../records/20261228-091433-a5254e0.md): 81/81 measured,
the same two FAILs, and result rows identical to those of `20261228-065546-844896f`. The
comparison table above therefore holds for it unchanged.

## What this run does not say

- DR-027 §3's "the extracted netlist is *faster*, 20.77 µs worst",
  `spec/target-spec.md#por-brownout`'s "6.14–23.11 µs … 20.77 µs worst" and
  `docs/chipalooza/challenge-3-proposal.md`'s "6.14–23.11 µs" still cite the
  retired records. They are ratified text; whether they are annotated is an
  operator decision, surfaced on #324. The combined range across both
  netlists is now **5.67–23.11 µs**; the upper end, the pinned value and
  the +29.8 % margin are unchanged.
- The post-layout `por-output-chain-pulse` and `-floor` grids have no record
  on this extraction.
