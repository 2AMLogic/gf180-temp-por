# sim/harness — the PVT corner runner

Reproducible ngspice simulation against the gf180mcu PDK. This document covers
**how to run** the harness and **how to write a testbench**.

The *output* of a run — directory layout, record-id format, the summary record
field set, and the append-only rule — is defined by
[`sim/README.md`](../README.md), not here. That convention is authoritative;
this harness exists to produce records that conform to it.

Ported from the `2AMLogic/gf180-bandgap` sister repo (their issue #2 / PR #23)
per CLAUDE.md's harness-bootstrap rule. Deliberate divergences are recorded in
[`spec/decision-records/DR-006-sim-harness-port.md`](../../spec/decision-records/DR-006-sim-harness-port.md)
— the notable one being that **`full` is this repo's default corner set**,
not `mos`.

```
sim/
  run_corners.py            CLI entry point (stdlib python3, no venv)
  run_mc.py                 Monte Carlo mismatch entry point (see "Monte Carlo" below)
  env.sh                    `source sim/env.sh` to export the same PDK to your shell
  selftest.sh               harness acceptance test (unit tests + end-to-end PVT run)
  pdk.json                  committed PDK defaults (variant, extra search roots)
  harness/                  the runner itself (this directory)
  tests/                    harness unit tests (no PDK, no ngspice required)
  .work/                    generated ngspice decks (git-ignored, disposable)

  <experiment-slug>/        one per claim under test -- see sim/README.md
    testbench/              tb.json + netlist fragment      <- you write these
    netlist-snapshots/      frozen netlist per record       <- the harness writes these
    corners/<record-id>/    raw <corner-id>.log per PVT point
    records/<record-id>.md  append-only summary record
```

## Quick start

```bash
python3 sim/run_corners.py --check-env     # is ngspice + the PDK present?
python3 sim/run_corners.py --list          # experiments, corners, corner sets
python3 sim/run_corners.py smoke-bias      # run the full PVT grid, mint a record
bash sim/selftest.sh                       # prove the harness works (writes nothing)

python3 sim/run_mc.py --list               # Monte Carlo experiments + binding points
python3 sim/run_mc.py temp-accuracy-mc     # N samples per binding point, mint a record
```

## Prerequisites

| Tool | Why | Install |
|---|---|---|
| `ngspice` | simulation | `brew install ngspice` / `apt-get install ngspice` |
| gf180mcu PDK | device models | `pip install ciel && ciel enable --pdk gf180mcu <hash>` — `<hash>` is the pinned revision named in the [root README](../../README.md) prerequisites row (don't restate it here); a `volare`-provisioned install works too |
| `xschem` | schematic capture (optional for simulation) | `brew install xschem` / distro package |
| python3 ≥ 3.9 | the harness | stdlib only, no packages |

The harness never hardcodes a PDK path. It resolves one, in order:

1. `GF180_PDK_PATH` — the *variant* directory, e.g. `~/.volare/gf180mcuD`
   (the one containing `libs.tech/`).
2. `PDK_ROOT` (+ `PDK`, default `gf180mcuD`) — the open_pdks / OpenLane convention.
3. `sim/pdk.local.json` — machine-local, git-ignored.
4. `sim/pdk.json` — committed defaults.
5. Built-in search roots: `~/.volare`, `~/.ciel`, `/usr/share/pdk`,
   `/usr/local/share/pdk`, `~/share/pdk`, `/opt/pdk`.

If nothing is found the runner exits 3 with install instructions rather than
producing a misleading result. `sim/run_corners.py --print-env` emits the
resolved paths as shell exports; `source sim/env.sh` applies them so that an
interactive ngspice or xschem session uses the identical PDK.

## The PVT grid

`CLAUDE.md` requires PVT corners on every recorded result. The defaults are
baked into `corners.py` and are what a testbench gets unless its manifest says
otherwise:

- **Temperature**: −40, 27, 125 °C (the README spec table's rated range)
- **Voltage**: nominal ±10 % — 3.3 V flavor per DR-001, so 2.97 / 3.3 / 3.63 V
- **Process**: see below

gf180mcu has no single global corner switch — each device family carries its
own `.lib` section in `sm141064.ngspice`, so a named corner here is a bundle of
six sections (MOS, resistor, BJT, diode, MOS cap, MIM cap):

| Corner | Meaning |
|---|---|
| `tt` | everything typical |
| `ff` / `ss` | every device family fast / slow |
| `fs` / `sf` | fast-N/slow-P and slow-N/fast-P, passives typical |
| `res_ff` / `res_ss` | resistor sheet rho skewed, rest typical |
| `bjt_ff` / `bjt_ss` | BJT skewed, rest typical |

Corner sets: `tt` (1), `mos` (5), `full` (9 — **the default in this repo**).
`full` × 3 temperatures × 3 supplies = 81 operating points, about half a
minute at full host parallelism (`-j` matched to the host's logical core
count — see "Job parallelism (`-j`/`--jobs`)" below for what the default
actually resolves to).

`full` is the default here because both circuits in this block ride on
passives, not just on the MOS skew: the sensing core is a vertical-PNP
VBE/ΔVBE pair scaled by a resistor ratio (so `bjt_ff`/`bjt_ss` and
`res_ff`/`res_ss` move the answer directly), and the POR threshold is a
resistor-divided VDD tap compared against that same reference. A `mos`-only
sweep would look green while never touching the devices that set the spec.
`--corner-set mos` remains available for a quick MOS-only iteration, but a
recorded claim should use the default.

Each point becomes one `<corner-id>` — `<process>_<temp>c_<supply>v`, the
naming `sim/README.md` ratifies — and one raw log under
`corners/<record-id>/`.

Override any axis from the command line:

```bash
python3 sim/run_corners.py smoke-bias --corner-set mos -j 4 --no-write
python3 sim/run_corners.py smoke-bias --corners tt res_ss --temps -40 125 --no-write
python3 sim/run_corners.py smoke-bias --supply 5.0 --supply-tol 0.10 --no-write   # 5 V flavor
```

### Job parallelism (`-j`/`--jobs`)

Leave `-j` unset unless you have a specific reason to override it. Both entry
points (`run_corners.py` via `harness/cli.py`, and `run_mc.py`) default to
`sim/harness/cliutil.py`'s `default_jobs()`: half the host's logical cores
(floor), minimum 1 — headroom, not a claim on every core.

**This is a per-process default.** It cannot see other `run_corners.py` /
`run_mc.py` invocations running concurrently on the same host — a second
worktree's designer-check sweep, a third agent's Monte Carlo run, and so on.
N concurrent invocations each independently pick this same per-process
number, so host load still scales with N; halving the per-process default
only buys headroom for a handful of concurrent agents, not an unbounded
number. A host-wide budget shared *across* concurrently running agents is a
fleet-orchestration concern this repo cannot implement on its own — see
[rjwalters/loom#5979](https://github.com/rjwalters/loom/issues/5979).

If you do need to override it (e.g. a known-idle host, or a shared host
where even the default is too much), pass `-j N` explicitly — an explicit
value always wins over the default.

### ngspice's own thread parallelism (and why it must stay off)

A locally-built ngspice can link `libgomp` and, by default, open an OpenMP
team sized to the host's logical core count for device-model loading. That is
a **second, nested** layer of parallelism underneath this harness's own
process-level `-j` — one that only adds contention, since `-j` already runs
one ngspice process per point. Measured on one post-layout point (21.6 ms
transient, 8-core host, #216): 83.9 s wall with ngspice's default thread team
vs. **3.7 s** with `set num_threads=1` — 22x slower, bit-identical results
either way. Across a full grid the effect compounds badly enough to blow past
`--timeout` on every point (`DEFAULT_TIMEOUT_S = 300`) without producing a
single measurement.

**`OMP_NUM_THREADS` does not fix this.** ngspice's own `num_threads` control
variable calls `omp_set_num_threads()` itself at startup, overriding whatever
the environment set. The only lever that works is `set num_threads=1` inside
a `.spiceinit` ngspice reads at startup (or a deck's own `.control` block).

`run_point()` (`sim/harness/runner.py`) handles this for you by writing a
`.spiceinit` forcing `set num_threads=1` into the run's work directory before
any ngspice is invoked there. A standalone `run_point()` call prepares the
directory itself; a local sweep — the deterministic grid's `run_grid()` and
the Monte Carlo grid's `-j`-parallel `run_mc_grid()` in
`sim/harness/montecarlo.py` — does it **once per sweep**: both dispatch
through the shared local loop, `run_local_grid()`, which creates the work
directory and writes its `.spiceinit` (`init_workdir()`, #896) before the
first point starts, and every worker then runs the same point code with that
file already in place. The Monte Carlo path does so with its own deck
composer (`compose_mc_deck`, #443), so both sweeps get the identical startup
file and are exposed to the same nested-OpenMP contention, since they run
under the same process/thread `-j` model. The file is not rewritten per point
on purpose: the write truncates it before refilling it, and a ngspice child
another worker is starting in that window would read it empty — no host
settings, no thread override. Because ngspice reads *either* a project-local
`./.spiceinit` *or* `$HOME/.spiceinit` at startup — never both — that per-run
file also carries forward whatever your own `$HOME/.spiceinit` sets verbatim
(the host that surfaced #216 needs `set wnflag=1` there for gf180mcu model
binning; losing it silently would abort every deck). Generated decks
(`sim/.work/<slug>/<record-id>/<corner-id>.spice`) are unaffected — this is a
process-level override, not a deck-text change, so reproducing a failing
corner by hand still needs the same `.spiceinit` alongside it if your
`$HOME/.spiceinit` carries settings the deck depends on.

`sim/run_corners.py --check-env` reports whether this override is actually
taking effect on your host (`threads : OK ... num_threads=1`); a `WARN` there
— on a genuinely broken host, or if you're invoking ngspice by some other
path that bypasses `run_point()` — is the one-call diagnostic for a grid that
would otherwise silently blow through `--timeout` on every point.

**Subsets need a reason.** `sim/README.md` requires every record's *Corner
matrix run* field to be the full mandated matrix "unless the record states why
a subset was used". A full record covers every combination of the nine process
corners (including the four passive corners), the mandated temperatures and supply
rails, and any additional planes declared by the testbench. If a point is
missing, give the reason with `--subset-reason '<why>'` to record the subset,
or use `--no-write` for a debugging run. A submitted `--envelope` requires
the exact full grid.

```bash
# debugging: runs, records nothing
python3 sim/run_corners.py smoke-bias --corners tt --temps 27 --supply-tol 0 --no-write

# a deliberate, justified subset: runs and records, with the reason on the record
python3 sim/run_corners.py smoke-bias --corners tt --temps 27 \
    --subset-reason "nominal-only mismatch sweep; distribution claim, see Statistical convention"
```

## Writing a testbench

Create `sim/<experiment-slug>/testbench/` with a manifest and a netlist
fragment. The slug is the experiment directory from `sim/README.md`: one per
distinct claim under test, kebab-case.

`tb.json`:

```json
{
  "name": "my-experiment",
  "description": "one line, shows up in --list and in the record",
  "claim": "spec/target-spec.md#temp-accuracy-untrimmed",
  "netlist": "my_tb.spice",
  "nominal_supply_v": 3.3,
  "supply_tolerance": 0.1,
  "temperatures_c": [-40, 27, 125],
  "corners": ["full"],
  "analyses": ["op"],
  "params": {"ibias": "5u"},
  "options": ["reltol=1e-5"],
  "measure": {"vptat": "v(vptat)", "iq_ua": "-i(vsup)*1e6"},
  "checks": {"iq_ua": {"max": 20.0}}
}
```

`claim` is the default for the record's **Claim** field — the ratified spec
line this experiment substantiates. `--claim` overrides it per run.

`netlist_provenance` (optional, default `"schematic"`) sets the record's
**Netlist provenance** field. For `"extracted"` the loader derives the
field's caveat from `layout/postlayout/audit.json` — one sentence per
`layout/postlayout/<cell>.spice (sha256 …)` the fragment's header cites — and
refuses to load (`ValueError`) when that audit is unreadable or has no entry
for a cited cell. `netlist_provenance_note` (optional) is an
experiment-specific addendum appended after the derived caveat; it is required
only when the fragment cites no `layout/postlayout/<cell>.spice` at all (an
out-of-tree fixture), so that no `"extracted"` record ever renders without a
caveat — see `sim/README.md`'s "Netlist provenance" for the convention. A
post-layout re-run of an existing testbench (issues #86, #84) lives in a
sibling `<experiment-slug>/testbench-postlayout/` directory rather than editing
`testbench/` in place — a `POSTLAYOUT_FRAGMENTS` entry in `sim/build_tb.py`
builds its fragment from `layout/postlayout/<cell>.spice` (sharing the
schematic sibling's `testbench/stimulus.spice`), and
`sim/run_corners.py sim/<slug>/testbench-postlayout` (a testbench *directory*
argument, not the bare slug, since `--list`/`discover()` only walk
`testbench/`) runs it.

The netlist is a **fragment**, not a complete deck. It must not contain
`.include`, `.lib`, `.temp`, `.control`, `.endc` or `.end` — the harness owns
all of those, which is what lets one netlist sweep the whole grid unedited.
The loader rejects fragments that break this rule instead of silently pinning
every corner to 27 °C. The harness hands the fragment:

| Parameter | Value |
|---|---|
| `vdd_val` | supply for this PVT point |
| `vdd_nom` | nominal supply, for ratio measurements |
| `temp_c` | temperature for this PVT point (also applied via `.temp`) |

Each `measure` entry becomes `let m_<name> = <expr>` followed by `print` inside
the control block, so the expression must reduce to a **scalar**: fine for
`op`; for `tran`/`ac` reduce with `maximum()`, `mean()`, `v(out)[0]`, etc.
POR work is inherently transient (ramp, brownout dip, reset pulse width), so
expect `"analyses": ["tran 10u 5m"]` plus reducing measure expressions there.

`checks` are evaluated after the sweep:

| Key | Applies to | Meaning |
|---|---|---|
| `min` / `max` | every point | inclusive lower and upper limits |
| `exclusive_max: true` | every point | requires the reading to be strictly below `max` |
| `max_spread_pct` | the grid | `(max−min)/\|mean\|` must stay under the limit |
| `min_spread_pct` | the grid | must *exceed* it — asserts the sweep really moved |

`min_spread_pct` is a harness-integrity check: if `.temp` or a `.lib` section
silently failed to apply, a strongly PVT-sensitive measurement would come back
flat, and this catches that instead of reporting a suspiciously perfect result.
For a temperature sensor that check is doing real work — a PTAT output that
does not move with temperature is broken, not perfect.

## What a run writes

One run mints one `<record-id>` (`<YYYYMMDD>-<HHMMSS>-<short-git-sha>`). Per
[DR-030](../../spec/decision-records/DR-030-evidence-artifact-store.md) the raw
bytes are **not** committed: the runner stages them under the git-ignored
`sim/.work/evidence-stage/`, stores them with `klt artifact put`, and commits
only the manifest and the summary record. One run therefore writes:

| Path | Contents |
|---|---|
| `sim/<experiment-slug>/records/<record-id>.md` | the append-only summary record (the nine fields from `sim/README.md`, plus an Environment section with PDK / ngspice / harness / git provenance and the per-corner model sections); its **Links** field cites the manifest below |
| `manifests/artifacts/<experiment-slug>-<record-id>.manifest.json` | each stored object by name, size, sha256 and `artifact:` URI — the netlist snapshot (`<record-id>.spice`, a verbatim frozen copy of the testbench fragment) and the raw ngspice output, one `<corner-id>.log` per PVT point |

The store is checked before anything is simulated and the bytes are published
before the record is written, so a worker that cannot publish records nothing:
there is no fallback that commits the bytes. Fetch or check a record's raw
bytes with `klt artifact get` / `klt artifact verify` — see "New records" in
`sim/README.md`. `runner.load_points` — and so every derived-record tool —
reads a stored record's logs by fetching them into the git-ignored
`sim/.work/evidence-fetch/`, never into the tracked `corners/`.

Nothing is ever overwritten: the runner refuses to write over an existing
record or manifest, and mints a later record-id if one is somehow already
taken (an id is occupied by a record, or by a pre-DR-030 snapshot or raw-log
directory). Corrections and re-runs get a new record-id and reference the
prior one with `--supersedes <record-id>`. Do not edit or delete anything
under `records/`, `manifests/artifacts/`, or the pre-DR-030
`netlist-snapshots/` and `corners/` directories — see the append-only rule in
`sim/README.md`.

**A run where every point failed writes nothing.** If not one point in the
grid produced a measurement — most often because `--timeout` was too short
for the deck's own transient span, so every point died from the same
environmental cause rather than from anything about the circuit — the runner
refuses to publish or record anything at all — no record, no manifest,
including any `--supersedes` the run was asked to record — and exits `3`. That
mirrors the unjustified-subset gate above: a wall-clock timeout is a property
of the machine and the flags, not of the circuit, so it is closer to an
environment problem than to simulation evidence, and it must never be able to
supersede a passing record. `--no-write` (debugging) still runs and reports
normally; it just never had anything to refuse. A record with *some* passing
points and some failed/errored ones is unaffected by this — it still writes,
still reports `status: ERROR`, still exits `2`; only the total-failure case is
refused.

A run taken against a dirty working tree says so in the record's **Netlist
provenance** field and is not citable as a clean-tree result.

Exit codes: `0` pass · `1` a check failed · `2` a simulation failed or did not
converge (including a partial failure — some points ok, some not) · `3`
environment problem (no ngspice, no PDK, bad manifest, unjustified PVT
subset, or every point in the grid failed).

Generated decks land in `sim/.work/<experiment-slug>/<record-id>/` and are
git-ignored, so a failing corner can be reproduced by hand with
`ngspice -b sim/.work/<slug>/<record-id>/<corner-id>.spice`.

## Monte Carlo mismatch (`sim/run_mc.py`)

Everything above sweeps a **deterministic** PVT grid with mismatch off
(`sw_stat_mismatch=0`, the default `design.ngspice` ships). That answers *how
far does the systematic/corner term move the answer*. `spec/target-spec.md` §2
additionally ratifies a **[3σ]** basis for the accuracy and threshold rows —
*process plus local mismatch, Monte Carlo, N ≥ 500, evaluated at the row's
binding corner* — which is a different question and gets a different entry
point:

```bash
python3 sim/run_mc.py --list                    # MC experiments + their binding points
python3 sim/run_mc.py temp-accuracy-mc -j 12    # N per binding point, mint a record
python3 sim/run_mc.py por-threshold-mc --n 20 --no-write   # fast deck iteration
```

| | `run_corners.py` | `run_mc.py` |
|---|---|---|
| grid | process × temperature × supply (81 points, `full`) | binding point × sample (N ≥ 500 each) |
| process | swept, mismatch off | **held** at each row's own named binding corner |
| mismatch | off | **on** (`sw_stat_mismatch=1`) + per-sample `.option seed=` |
| verdict | per-corner pass/fail | per-(binding point, measurement) distribution: mean, σ, empirical yield, parametric mean ± 3σ vs the ratified limits |
| record | `report.py` | `mc_report.py` — same nine `sim/README.md` fields, distribution-shaped Result |

`sw_stat_global` stays at `design.ngspice`'s default `0` on purpose: global
die-to-die spread is exactly what the deterministic corner sweep already
covers, so randomizing it too would double-count the same variation. The two
records compose — the corner sweep owns the process/temperature/rail axis, the
MC record adds the local-mismatch axis on top of it, at the same binding
points.

A testbench opts in by adding an `mc` block to its `tb.json`; `run_corners.py`
ignores the key entirely.

```json
"mc": {
  "n": 500,
  "seed_base": 20260802,
  "derive": "temp_trim",
  "binding_points": [
    {"label": "vth-rise-max", "corner": "ss", "temp_c": -40, "vdd": 3.63}
  ]
}
```

- **`binding_points`** — named, not a grid. Each entry is one row's own "binds
  at" text from `spec/target-spec.md` §4, resolved against the same `CORNERS`
  table `corners.py` defines. A row whose min and max edges bind at different
  corners contributes two entries.
- **`n`** — samples per binding point. A **recorded** run enforces the N ≥ 500
  floor §2 ratifies; `--no-write` lifts it so a deck can be iterated on
  quickly (the same split `run_corners.py --no-write` / `--subset-reason`
  uses).
- **`seed_base`** — seeds are `seed_base + binding_index*100000 + sample`, so
  the sample set is a pure function of the manifest and re-running reproduces
  it exactly.
- **`derive`** *(optional)* — a hook in `montecarlo.DERIVE_HOOKS` that adds
  per-sample computed quantities to each sample's measurements before
  summarization (e.g. `temp_trim`, which renormalizes each die against *its
  own* 25 °C reading to model a one-point production trim).
- `analyses` lines additionally accept Python `%(temp_c)g` / `%(vdd)g`
  placeholders, substituted before the line reaches ngspice — needed because
  ngspice's own `{expr}` substitution is netlist-elaboration-time and does not
  reach into `.control` commands like `dc temp <lo> <hi> <step>`.

One MC sample is one ngspice invocation with its own seed and its own log
under `corners/<record-id>/<label>_<corner>_<temp>c_<vdd>v_s<NNNN>.log`, so a
2000-sample distribution is reproducible from the repository rather than
transcribed into a summary table.

### Accounting for every draw (`analyze_draws.py`)

A record's Result table is computed on the draws that returned every
reading: a draw that returned fewer is left out of its `n` and its yield. On
a deck whose reading can legitimately be absent (a threshold crossing that
never happens) that table cannot say how many attempted draws lie behind a
row. `sim/por-vth-mc/analyze_draws.py` and `sim/bias-core-mc/analyze_draws.py`
re-read every raw log of a record and put each attempted draw in exactly one
class, so the classes add up to the draws attempted. They write
`records/<record-id>-draws.md` and, beside it, `-draws.csv`: one line per
attempted draw with its seed, class and readings.

`sim/mc_draws.py` holds what the two share. It rebuilds the attempted grid
from the source record itself (binding points, draws per point, seed base),
and refuses to classify against a `tb.json` whose sha256 is not the one the
record ran, because the guard limits and stimulus timing a classification
uses live there.

For a stored campaign, the source record's artifact manifest identifies
the logs to parse. The scripts check each log's size and SHA-256 before
parsing those bytes, including copies in a partial local restore. They
fetch any listed log without a matching copy and stop if verification
fails. An attempt absent from the manifest counts as a draw with no log.
On the five-pad bench, a log with both primary crossings but no hysteresis
reading counts as a measurement error.

An absent crossing reading is taken as an edge that did not happen only when
ngspice reported that a `meas` card behind it failed (`mc_draws.lost_reading`).
Without that report the log is incomplete, and the draw counts as a
measurement error on the five-pad bench and as unreadable on the `bias_core`
bench.

The five-pad script counts a draw as chatter when a second `POR_RAW` crossing
comes before the deck's half-rate guard ramp starts at that draw's supply:
17.000 ms at 2.97 V, 22.443 ms at 3.63 V. `mc_draws.deck_params` evaluates
that time from the `.param` cards of the fragment the record ran. The bench's
own `*_chatter_guard_ms` checks use a fixed 16 ms at every supply, and at
3.63 V the primary falling ramp runs until 20.443 ms, so a second crossing on
it passes them; the derived record counts those draws separately.

The two benches' seed bases differ by one (`bias-core-mc` 20270102,
`por-vth-mc` 20270103), and both seed draw `s` of binding point `b` with
`seed_base + 100000*b + s`. Five-pad draw `s` and `bias_core` draw `s + 1`
therefore run on one seed. `sim/por-vth-mc/pair_bias_draws.py` joins the two
`-draws.csv` files on that seed and writes `records/<record-id>-bias-pairs.md`:
how far the two benches' hold readings of `bias_core` agree on a shared seed,
and the class of the cell alone against the class of the assembly. It does
not assume that a shared seed means the same cell; it counts the seeds on
which the readings differ.

## Batch backend (`--backend batch`)

Local `ngspice -b` stays the default. `klt_batch.py` adds an explicit, fail-closed
path that submits decks through `klt sim --backend batch` (the Spot batch fleet)
instead, for hosts that must not run SPICE grids themselves.

```bash
python3 sim/run_corners.py <testbench> --backend batch
python3 sim/por-brownout-slew/control/run_net_attribution.py --backend batch
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch
python3 sim/por-glitch/control/run_glitch_probe.py --backend batch   # any wrdata trace control
python3 sim/run_mc.py <mc-testbench> --backend batch
```

`run_mc.py` (#420) sends each binding point's samples to the fleet as ONE `klt
sim` deck-list request (`decks[]`, #767) — one request, so one fleet job, per
binding point. A sample's deck is complete on its own: its seed
(`seed_base + binding_index*100000 + sample`) is written into it, so no corner
request can merge two samples, and before #767 that made one request — one
fleet job — per sample, 2,500 launches for a 5 × 500 campaign. The seed, the
deck and the record format are the local ones: the deck ships byte-for-byte as
the local backend composes it, apart from how it names its files ("Deck-list
requests" below), and the record's `ngspice` field names the batch backend and
klt version instead of a local ngspice.

* Selection: `--backend local|batch|auto`. `auto` (the default) reads
  `$KLT_SIM_BACKEND` (`local` or `batch`; anything else is an error) and
  otherwise means local. Library calls (`runner.run_grid`, `run_deck`,
  `run_deck_raw`, `run_deck_trace`) are local unless called with
  `backend="batch"` and a `klt_batch.BatchConfig`, so importing the harness
  never changes a caller.
* Trace decks (#721): the four controls that trace internal nodes through
  `runner.run_deck_trace` (`run_glitch_probe.py`, `run_depth_sweep.py`,
  `run_chatter_probe.py`, `run_deglitch_asym_probe.py`) compose a `wrdata`
  deck. `wrdata` cannot run on the fleet -- `klt sim` owns the one `.control`
  block and its `analysis.post_commands` is a `linearize`/`fft` allowlist --
  so `translate_deck` re-expresses it: the request keeps exactly the probed
  `v(node)` vectors in the corner rawfile (`options.waveforms` +
  `options.save_vectors`, under the `keep_artifacts` every request sets), and
  `klt_batch.wrdata_text` recovers the trace from the returned rawfile into
  `<control_dir>/decks/<file>`, in `wrdata`'s own text format at the deck's
  `set numdgt`. `run_deck_trace`'s existence check, parser and scratch cleanup
  are therefore the local ones, unchanged, and the control writes the same
  `traces/*.csv` either way. A rawfile that is missing, malformed or lacks a
  probed vector is an error (a `BatchError` out of `run_deck_trace`),
  never a partial trace. Equivalence, measured on one `run_deglitch_asym_probe`
  deck (schematic, tt/27 C/2.97 V, 51 350 rows) run both ways: identical time
  grid, 308 099 of 308 100 values identical at `numdgt=10`, the one
  difference in the 11th significant digit (max relative 7.7e-11).
* Deck-list requests (#767): a deck that cannot be taken apart into a corner
  request — a Monte Carlo sample's, whose `.option seed=<n>` makes every body
  distinct — is shipped whole. `klt sim`'s `decks[]` runs each deck verbatim
  with `ngspice -b` in its own directory and returns the engine's two
  streams; it composes, parses and grades nothing. The deck must therefore be
  transportable: `montecarlo.compose_mc_deck_for_fleet` is `compose_mc_deck`
  with only its file references respelled — the PDK's design include and
  model library through `$PDK_ROOT/<variant>/…` (the runner expands it against
  its own PDK image), the testbench fragment by its bare name (the request
  stages it beside the decks). Each unit also gets the local run's own
  `.spiceinit` as a deck input, so the fleet's ngspice reads `set
  num_threads=1` (#216) where it runs. That is a staged input and not
  `options.ngspice_init` on purpose: the fleet image in service (klt `0.9.0`,
  2026-12-05) predates that option on deck requests and ignores it silently
  — reproduced and reported as klayout-tools#9024 — and a client that does
  know it refuses the two together.
  `klt_batch.group_decks` groups by binding point and `klt_batch.run_decks`
  submits through the same seam as the corner path — one `klt sim
  --batch-set` per run, a `klt-<binding-point>.request.json` / `.report.json`
  pair per request next to the record's logs, the same runner and PDK gates,
  the same halting — and a unit is `ok` only when klt ran the very deck this
  harness composed (`deck_sha256`) to a clean engine exit and returned both
  streams. Its log is those two byte-exact streams joined as a local run joins
  ngspice's own stdout and stderr (`stdout + "\n" + stderr`), at the
  `corners/<record>/…_sNNNN.log` the local backend writes. klt grades nothing
  here, so a returned log without every measurement is a `failed` sample and
  an aborted analysis an `error`, exactly as a local run of the same deck
  would judge it. Equivalence, measured on `por-threshold-mc` binding point
  `vth-rise-max` (2026-12-05, client and runner klt `0.9.0`, three samples):
  the 7 `m_*` lines and the 6 `.meas` results of every sample are identical
  run locally and on the fleet, which took one fleet job. The whole log is not
  guaranteed byte-identical: one `\r`-terminated ngspice line (`Reference
  value : …`) turns up in some runs of a deck and not others — it was absent
  from six consecutive local re-runs of the same deck — with a different value
  in the local and the fleet run that printed it, and the fleet's byte-exact
  stream keeps that `\r` where a local text-mode capture drops it.
* Report shapes the collector reads (#895). The client that submits a
  request also writes its report, and a current client writes two fields of
  a deck-list run differently from an older one; the collector reads both,
  so the default command needs no client pin for either:
  - a `klt sim --batch-set` member entry names its report by `report` (the
    file the client wrote) or by `dir` (the member's directory, which holds
    it as `report.json` in the set manifest). Each submission gets a fresh
    output directory, `<stage>/klt-set/` on the first run and a
    `<stage>/klt-set-*/` sibling when that directory already exists. The
    collector accepts member reports only from the current submission.
    A refusal or missing report fails that member's samples. A completed
    report with mixed outcomes is judged one unit at a time.
  - a deck-list report's `outdir` is a plain path (klt 0.10.0 and earlier)
    or a scoped path (klt 0.10.1 and later, klayout-tools 727dc0cea).
    The `external` and `absent` scopes require `"path": null`. The `repo`
    scope requires a nonempty path relative to the checkout. For these
    scoped values the collector reads each unit's `stdout` and `stderr`
    beside the original report, under `<member>/<deck id>/` for a set or
    under the single request's `-o` directory. A malformed `outdir`
    rejects the report. A missing stream fails only its unit.
  The client itself is unchanged: the default is the host's `klt` on
  `PATH`, and `--klt` / `--klt-pin` (next bullet) select another only when
  the fleet runner refuses that build.
* Once batch is selected there is no local fallback: a missing `klt`, refused
  submission, invalid report, timeout, missing/duplicate/unrequested corner
  or deck, non-`pass` corner, deck the engine did not exit 0 from, missing log
  or missing measurement is an `error` result (or an exception for
  `run_deck*`), never `ok`. A report without
  `environment.remote.job_id` is rejected as "not executed on the fleet".
* Runner/client skew: a report whose `environment.remote.runner_compatibility`
  is anything but `match` is rejected, and every later request in the same run
  is refused without being submitted, so a grid does not burn one fleet job
  per deck on a runner that cannot run it. `--klt EXE` selects the `klt`
  client used for submission (default `klt` on `PATH`); point it at a client
  that matches the fleet runner when they differ. `--klt-pin VERSION` does it
  without any install: it submits with `uvx --from klayout-tools==VERSION klt`
  (a throwaway environment; the host's `klt` is untouched) and is exclusive
  with `--klt`. `sim/selftest.sh` forwards both, e.g.
  `bash sim/selftest.sh --klt-pin 0.5.0` on a `KLT_SIM_BACKEND=batch` host
  whose runner is on 0.5.0. A pin that still disagrees with the runner is
  refused exactly as before; the full PVT smoke grid is unchanged. Measured
  for #767 (2026-12-05): the fleet image runs klt `0.9.0`, so from a host
  whose `klt` is `0.10.1.dev` a submit needs `--klt-pin 0.9.0`. Measured for
  #895 (2026-12-27, `--no-write` probe): the fleet image runs klt `0.10.0`
  and accepted a host client of `0.10.14.dev1248` with
  `runner_compatibility: match` -- `python3 sim/run_mc.py temp-accuracy-mc
  --backend batch --n 2 --no-write` with no `--klt`/`--klt-pin` returned 8/8
  samples ok on four fleet jobs (`klt-sim-6dcc54bd7784`, `-c8abb3af0af7`,
  `-e0a4d6e28252`, `-5624beb94421`), every report carrying `outdir` as
  `{"path": null, "scope": "external"}` and its streams beside the member's
  `report.json`. A pin is for a runner that refuses the host's build, not
  for the report shapes.
* PDK skew (#468): on batch the device models come from the **fleet runner's
  own PDK image**, not from the install `harness.pdk.find_pdk()` resolved on
  this host — and the two can differ (two `gf180mcuD` installs on the same
  worker, different open_pdks builds). A report is accepted only when the
  model library the runner executed is the one this host resolved: the
  SHA-256 of `pdk.model_lib` is compared with
  `environment.remote.runner_models_lib_sha256`, and klt's own
  client-vs-runner verdict `models_lib_comparison: "mismatch"` is refused
  too. Either way the whole run halts — later requests are refused without
  being submitted, like a `runner_compatibility` mismatch — and the error
  names both digests, the local path, and the fix: point `PDK_ROOT` (or
  `sim/pdk.local.json`) at the install the runner uses. A report that carries
  no usable runner digest (an older runner, staged models, a model library
  this host cannot read) is **accepted and recorded as not comparable**,
  never as a match. The `0.9.0` fleet image is such a runner: on 2026-12-05
  its reports carried no runner digest, so a run submitted to it records
  every job as `not_comparable`. The gate is in the one seam every batch path
  passes through, so the ~20 control scripts that write their own `pdk=` line
  from the local `Pdk` object are true without being edited: a batch result
  can only be accepted when the local model library is the runner's. Not
  covered: `design.ngspice`, which `translate_deck` inlines from the local
  install and klt reports no digest for — and which a deck-list request
  (#767) reads from the runner's own image instead, since its deck names it
  through `$PDK_ROOT`.
* Record fields (#468): a batch-backend record carries
  `environment.batch` — `{backend, models_lib_sha256, models_lib_comparison,
  jobs[]}`, one `jobs[]` entry per accepted fleet job with its `job_id`, the
  runner's digest and the per-job comparison (`match` /
  `not_comparable` + reason; `mismatch` cannot appear, such a report is never
  recorded). The rendered record shows them directly under its `- PDK:` line,
  so a reader sees both the install this host resolved and the build the
  simulation actually read. A **local**-backend record is byte-for-byte
  unchanged: the key is absent, not empty. `klt_batch.batch_provenance(cfg)`
  builds the block; `run_corners.py` / `run_mc.py` pass it to the record
  builders.
* An aborted analysis is never an absent measurement: a corner whose raw log
  carries ngspice's `simulation(s) aborted` trailer, or for which no requested
  measurement produced a value at all, is an `error` even where an absent
  measurement is otherwise tolerated (below).
* Raw logs: each returned ngspice log is copied byte-for-byte to the path the
  local run would have written (`corners/<record>/<corner>.log`,
  `control/logs/<deck>.log`) and parsed by the existing parsers; a deck-list
  unit's is its two byte-exact streams joined as described above.
* `klt sim` owns the `.control` block, `.lib`/`.temp` and the analysis, so a
  composed deck is taken apart by `klt_batch.translate_deck()`: the design
  include is inlined, `.lib` sections become a process bundle, `.temp` the
  temperature axis, the analysis and `.meas`/`let`/`print` become the request's
  analysis and measurements (a `let` vector used by a `meas` command is inlined
  as `par('...')`). Anything else in a `.control` block (`write`, `wrdata`,
  `alter`, ...), an include that does not resolve on the host, or a foreign
  `.lib` is rejected before submission.
* A printed `let` that reads a `.meas` result — `let m_pulse_ms =
  (trel1-1.001e-3)*1e3` where `trel1` is a `meas` line, which is how most
  `tb.json` manifests derive a measurement — cannot ride a scalar request: klt
  places a `spice` measurement at file scope, where ngspice runs it only after
  the whole `.control` block, so the `expr` lets cannot see it (on the fleet
  every such `let` failed with `RHS "<name>" invalid` while the card itself
  printed a value; found by #761). `translate_deck` emits such a deck as a
  one-step `analysis_steps[]` request instead: klt runs the cards as `meas`
  control commands right after the step's analysis, the step's `expr` lets read
  them by bare name exactly as the local deck does, and each printed name comes
  back as a klt-derived top-level measurement (`s1.raw_<name>`), so the
  returned log still carries the `m_<name> = <value>` line the parsers read.
  Measured on `por-output-chain-pulse` post-layout at `tt_27c_3.30v`: the eight
  `m_*` lines of the batch log and of a local `ngspice -b` run of the same deck
  are byte-for-byte identical.
* A deck that solves more than once and measures a later solve with `meas`
  lines — `sim/temp-core-loop-stability`, `op` then `ac dec 30 1 10g` — is an
  `analysis_steps[]` request in which every control-block line rides the solve
  it follows (#768; before that, `translate_deck` refused the deck and the
  bench could not run on the fleet). A `meas` card is its own step's `spice`
  measurement, a helper `let` nobody prints is an `intermediate` of its own
  step, and a printed `let` is that step's `expr`. ngspice resolves a bare
  name in the current plot alone, so the deck reaches the first solve's
  helpers only plot-qualified (`op1.dc_vptat`); that reference is rewritten to
  the step (`s1.dc_vptat`), which klt binds to the plot it captured for the
  step. A later solve that reads an earlier solve's vector by bare name, a
  `print` after a further solve, a name defined twice, a file-scope card and
  a card whose `.meas` type differs from the solve it follows are rejected
  before submission rather than inlined: the local deck fails the same way
  (`RHS "<name>" invalid`), where the inlining would silently re-evaluate the
  expression in the later solve's plot. Measured on the post-layout bench's
  81-point grid (record `20261205-125404-ec9477f`, client and runner klt
  `0.9.0`): at `tt_27c_3.30v` the ten `m_*` lines of the fleet log and of a
  local `ngspice -b` run of the byte-identical deck are byte-for-byte
  identical.
* A `.control` `if`/`else`/`end` is not expressible either: a request has no
  control flow. `por-brownout-slew` branched on a measured value to run one of
  three per-supply measurement window sets, which kept it off the fleet (#766);
  its generator now measures all three window sets unconditionally under
  distinct names and the manifest's `measure` expression selects among them.
  A `measure` expression is an ngspice `let`, so it can select with ngspice's
  ternary (`vdd_settled gt 3.465 ? x_hi : x_lo`). Spell the comparison
  `gt`/`lt`/`ge`/`le`/`eq`/`ne`: klt refuses a bare `<`/`>` in a request
  expression (I/O redirection in the control language). None of the window
  sets comes back absent -- every card is a `min` over a window or a `find` at
  an instant inside the transient -- so `run_grid`'s strictness about absent
  measurements is unchanged. Measured on the 2.30 mV/µs rung post-layout
  (2026-12-05, client and runner klt `0.9.0`, three fleet jobs): the seven
  `m_*` lines of the batch log, of a local run of the same deck, and of a
  local run of the deck that carried the `if` are byte-for-byte identical at
  all 81 corners.
* `klt sim` runs the analysis as a `.control` command, where ngspice does not
  expand `.param` braces (`tran 2e-06 {stop_s}` is a TSTOP of zero there). A
  `{name}` in the analysis line is therefore replaced with the deck's own
  plain-number `.param` text; an expression, an unknown name or a lifted
  per-corner parameter is rejected before submission.
* The control scripts treat an absent measurement as "never happened" (for
  example `t_trip`), so for `run_deck*` a corner whose only error diagnostics
  are `measurement`/`no_such_vector` stays `ok` with the value absent;
  `run_grid` is strict and requires every measurement.
* Scratch (staged body, `request.json`, klt artifacts) goes under
  `control/batch/` (git-ignored) or `<workdir>/batch/`; `run_grid` and
  `run_mc.py` also copy `klt-*.request.json` / `klt-*.report.json` next to
  the record's logs, named after the group (`run_mc.py`: the binding point).
* Control decks that share a body and a temperature go out as one request
  when their caller bounds them: `runner.run_decks(timeout_s=)` sets the
  per-unit timeout, klt bounds a job by `units x timeout_s + 120 s` against
  the fleet's 3600 s ceiling, and each request is cut to
  `klt_batch.max_units_per_job(timeout_s)` units — one deck per job at the
  default 1800 s, twenty-nine at 120 s. `run_dwell_sweep.py` runs at 120 s,
  so its 324 Part A decks are 36 jobs of nine process corners; a fleet
  concurrency-cap refusal is retried with bounded jittered backoff. Each deck
  keeps its own evidence under `control/logs/`: the byte-exact `<deck>.log`
  and a copy of the request and report that carried it
  (`klt-<deck>.request.json` / `.report.json`, identical for the decks of one
  request). An accepted deck keeps a `klt-<deck>.raw.sha256` file binding its
  fleet job, report and raw log bytes. A request refused before any report
  leaves a `klt-<deck>.refused.txt` naming every deck it carried and why.
  `runner.replay_decks` takes the original `jobs`, batch stage root and
  `timeout_s`. It checks the planned requests against the retained copies
  and returns each deck's acceptance, job ID and verified fleet log without
  submitting a job or modifying the evidence. A reused stage directory or
  a missing log binding yields a per-deck error. For a new dwell sweep,
  pass `--backend batch --events PATH` to write the ledger consumed by
  `compare_dwell.py --events PATH` and `package_evidence.py stage`.

### Building a request without submitting it (`--emit-request DIR`)

`python3 sim/run_corners.py <testbench> --emit-request DIR` builds the `klt
sim` request(s) for the experiment's corner grid, writes them under `DIR`, and
stops. Nothing is submitted, no evidence record is minted, and the path needs
no `klt`, no fleet and no local ngspice — only the PDK, because the design
include is inlined and the `.lib` sections are resolved against it.

```bash
python3 sim/run_corners.py por-vth --emit-request /tmp/por-vth-req
# DIR/requests/<group>/<group>.json   the request, plus its body.spice
# DIR/decks/<corner-id>.spice         the local-equivalent deck per point

klt sim /tmp/por-vth-req/requests/<group>/<group>.json --dry-run --format json
# -> {"status": "valid", "unit_count": 27, "warnings": []}
```

* The request format is always the batch backend's, whatever `--backend`
  says: it is written in the `klt sim` request schema `--backend batch`
  submits, and nothing is submitted. `--corners` / `--corner-set` / `--temps`
  / `--supply` / `--supply-tol` select the grid exactly as they do for a run;
  a grid narrower than the mandated PVT matrix is reported (`subset :`)
  rather than refused, because nothing is recorded.
* Packaging is the submit path's, not a second one: `klt_batch.group_units()`
  and `klt_batch.stage_requests()` do the grouping and staging for both, so
  decks, corner axes and grouping cannot drift between them. For `por-vth`
  that is **81 units in 3 request files** — one request per temperature (a
  `klt sim` request carries one `corners.temperature_c`), each a 9-process ×
  3-supply matrix. The staged file is **not** the request an ordinary
  `--backend batch` run sends: it carries the `limits` and `spec_row` the
  next two bullets describe, and a submit attaches neither. Who grades each
  path is the paragraph after this list.
* Each staged request's `measurements[]` carries the ratified bounds the
  manifest's `checks` declare as `limits` (`min`/`max`, each present only
  where `tb.json` declares it — never a `null`): submitted as-is, klt would
  grade every corner against them, returning a per-corner `status` plus a
  signed `margin`, and in the rollup the binding corner
  (`worst_case.corner_id`) and the true `min`/`max` extremes. A check with
  neither bound (a grid-level `max_spread_pct`) contributes no `limits` at
  all — an empty `limits` would read as "never fails".
  For a strict ceiling (`exclusive_max: true`), the request's inclusive
  `limits.max` is the largest representable float below the ceiling. This
  preserves the strict comparison in klt versions with inclusive limits.
* A measurement that substantiates a ratified spec row also carries
  `spec_row`, which klt consumes for row coverage. The row id is read from the
  **leading** `spec/target-spec.md#<row-id>` reference of the check's
  `description` — there is no structured field for it. A row cited in prose
  further in ("at the fast end of `spec/target-spec.md#por-ramp-rate`") is not
  tagged: that check does not measure that row's bound. For `por-vth` exactly
  three measurements are tagged (`vpor_rise_v` → `por-vth-rise`, `vpor_fall_v`
  → `por-vth-fall`, `v_hys_mv` → `por-hysteresis`); the nine guard/integrity
  checks carry `limits` and no `spec_row`, which is the correct outcome. A
  `description` naming a row `spec/target-spec.md` does not ratify is an
  error, not a request claiming a row that does not exist.
* A deck `translate_deck` cannot express **fails the whole emit** rather than
  producing a request set with a hole in it — a 2-request set for a 3-request
  grid looks like a complete one. (On the submit path the same deck is an
  `error` result for that point, because the other points' results are still
  evidence.)
* A `DIR/requests` that already holds a request set is refused: a leftover
  request from a wider grid is indistinguishable from part of the new one once
  both are in the directory.

The **submit** path (`--backend batch`) deliberately sends no `limits`. A
klt-graded `fail` corner is an error outcome there whose measured values are
dropped (`klt_batch._judge` treats any non-`pass` corner status as a run
failure), so attaching the bounds would record every out-of-spec corner as a
simulation error — including the checks whose own manifests document them as
expected to fail — and, in a Monte Carlo campaign, would remove the
out-of-bounds samples from the yield denominator entirely: a yield that reads
100% by construction. The harness's own `checks` (`report.evaluate_checks`)
remain the only grading of a fleet run; whether the fleet's grade should join
them, and what a graded `fail` should then be recorded as, is the submit
half's open decision. The bounds stay on `--emit-request`: a request file
states what the fleet would be asked to grade. (`--envelope`, below, is the
one path that submits them.)

### A committed, limit-graded report (`--envelope`)

`python3 sim/run_corners.py <testbench> --envelope` runs the full PVT grid as
**one** `klt sim` request on the batch fleet and keeps what came back under
`sim/<testbench>/records/<record-id>-envelope/`:

| File | Content |
|------|---------|
| `request.json` | the submitted request, with every ratified limit and `spec_row` |
| `body.spice` | the deck body, including the submitting host's ngspice initialization for replay |
| `report.json` | klt's report: per-corner values, `status` and `margin`, and per measurement `worst_case` (the binding corner) |

```bash
# dry run: build the request, submit nothing
python3 sim/run_corners.py por-vth --envelope --emit-request /tmp/por-vth-env
# submit (add --klt / --klt-pin as for any batch run)
python3 sim/run_corners.py por-vth --envelope
```

* One request rather than one per temperature, so `worst_case` covers the whole
  grid: `corners.temperature_c` lists the temperatures and
  `corners.temperature_param` rebinds the deck's `.param temp_c`. A grid that is
  not a full process x supply x temperature product, or whose decks differ in
  anything else, is refused.
* klt grades this report against the limits. The harness's own `checks` are not
  re-evaluated, and no `.md` record is written.
* A corner that misses a limit is a result: the report is kept and the command
  exits 1. A refused submit, a runner or PDK mismatch, or a missing, errored or
  valueless corner keeps nothing and exits 3. There is no local fallback.
* By default, an envelope stages every coordinate of the full PVT matrix.
  This includes all nine process corners, the ratified 2.97, 3.30 and
  3.63 V rails, and any additional rails or temperatures in the manifest,
  such as the 25 °C trim reference. Submission requires every coordinate
  exactly once. Use axis overrides with a dry run to stage a subset.
* The per-job ceiling warning klt prints is a serial worst case
  (`timeout x units`), not a runtime estimate.

Reuse `klt_batch.translate_deck()` / `run_units()` for other `run_deck*`
callers rather than re-implementing request staging, and
`klt_batch.stage_requests()` when you need the request without the run.

Before a full grid goes to the fleet, submit one deck first (for example
`run_dwell_sweep.py --backend batch --smoke`) and compare it with the
committed local log of the same deck. A runner/client mismatch, a runner whose
PDK image is not the install this host resolved, or a request shape that does
not translate then shows up after one job instead of 324.

## smoke-bias

`sim/smoke-bias/` is the harness acceptance test, not a circuit deliverable and
not a spec claim. Three independent branches, each proving a different part of
the plumbing and each using a device family this block genuinely depends on:

1. an ideal resistor divider — must read exactly 0.5·vdd at all 81 points,
   proving parameter substitution and measurement parsing (and standing in for
   the POR threshold tap, which is a divider off VDD);
2. a PDK `ppolyf_u` resistor into a diode-connected `nfet_03v3` — proves the
   MOS and resistor `.lib` sections load and actually change between corners;
3. a diode-connected vertical `pnp_10p00x10p00` at 10 µA — V_EB is strongly
   CTAT (~ −2 mV/°C), so it proves `.temp` and the BJT corner take effect. This
   is the same device the sensing core's CTAT leg is built from (DR-005).

Run it end to end with `bash sim/selftest.sh` (no evidence written) or
`bash sim/selftest.sh --record` (mints a record under
`sim/smoke-bias/records/`).

## xschem

`source sim/env.sh` exports `PDK_ROOT`, `PDK`, `GF180_PDK_PATH`,
`GF180_MODELS` and an `XSCHEM_USER_LIBRARY_PATH` covering `design/` and every
`sim/<experiment-slug>/testbench/`, so an interactive xschem or ngspice
session resolves exactly the PDK the corner runner picked:

```bash
source sim/env.sh
cd design && xschem
```

Schematic entry (#8) owns `design/xschemrc` and the netlist-export flow; this
harness does not require xschem at all. To simulate a schematic, strip its
export to a fragment (or netlist a testbench schematic without its
`.control`/`.end` block) and point a `tb.json` at it — the corner runner is
agnostic about whether the fragment was typed or generated.

### `sim/build_tb.py` — inlining an exported cell into a fragment

A fragment may not `.include` anything, so simulating a `design/` cell means
inlining its `.subckt` export into the fragment. Doing that by hand lets the
evidence trail drift silently away from the schematic, so it is generated
instead:

```bash
python3 sim/build_tb.py           # regenerate every experiment's fragment
python3 sim/build_tb.py --check   # fail if any committed fragment is stale
```

Each participating experiment keeps a hand-written
`testbench/stimulus.spice` (sources, loads, probes) and a **generated**
`testbench/<name>.spice` = stimulus + a verbatim copy of one or more
`design/netlist/<cell>.spice`, with each source's sha256 in the header. Add an
experiment by adding a row to `FRAGMENTS` in `sim/build_tb.py`.

`build_tb.py --check` needs neither xschem nor the PDK, so it runs in the
headless CI job; `design/netlist.py --check` (which does need both) closes the
other half of the chain by proving the export reproduces from the `.sch`.
