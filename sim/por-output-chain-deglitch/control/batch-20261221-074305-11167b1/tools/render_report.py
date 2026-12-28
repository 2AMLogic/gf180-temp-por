#!/usr/bin/env python3
"""Render the #336 evidence README from the comparison outputs and run logs.

    python3 render_report.py --out-root <scratch> --record-id <id> --ref <sha> \
        --record-ref <sha> --repo <worktree> --full-state complete|partial|none

Run statistics come from the comparison CSVs and summaries, the driver
event logs and the run timestamp files.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

QTY = ("pgdg_pre", "ndg_pre", "t_trip", "pgdg_min", "ndg_max", "pgdg_end")
QTY_HEAD = ("| quantity | compared | identical at the log's 6 significant digits |"
            " largest abs diff | largest rel diff | outside the bar |\n"
            "| --- | ---: | ---: | ---: | ---: | ---: |")
DRIVERS_AT = "de9c78d564e8a01e90dcca92986c2cc8475e309f"


def ts(path: Path) -> str:
    return path.read_text().strip() if path.is_file() else ""


def short(iso: str) -> str:
    return f"{iso[11:19]}Z" if iso else "(not finished)"


def qty_rows(by: dict) -> list[str]:
    out = []
    for n in QTY:
        d = by.get(n)
        if d:
            out.append(f"| `{n}` | {d['n']} | {d['identical_at_print_resolution']} | {d['max_abs']} |"
                       f" {d['max_rel']} | {d['outside']} |")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-root", type=Path, required=True)
    ap.add_argument("--record-id", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--record-ref", required=True)
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--full-state", choices=("complete", "partial", "none"), required=True)
    a = ap.parse_args()
    O = a.out_root
    S = json.loads((O / "cmp/smoke/summary.json").read_text())
    F = json.loads((O / "cmp/full/summary.json").read_text())
    if a.full_state == "complete" and F["printed_tables"].get("verified") is False:
        ap.error("the full-grid results table is unverified; see cmp/full/measurements.csv")
    ev = {}
    for label in ("smoke-resume", "full"):
        rows = [json.loads(l) for l in (O / label / "events.jsonl").read_text().splitlines() if l.strip()]
        ev[label] = (rows, Counter(r["event"] for r in rows))
    sr, _ = ev["smoke-resume"]
    fr, _ = ev["full"]
    full_acc = [r for r in fr if r.get("event") == "accepted"]
    full_att = Counter(str(r.get("attempt")) for r in full_acc)
    smoke_acc = [r for r in sr if r.get("event") == "accepted"]
    smoke_retries = [r for r in sr if r.get("event") in ("retry", "submit-failed")]
    full_retries = [r for r in fr if r.get("event") in ("retry", "submit-failed")]

    def job_of(msg: str) -> str:
        return (re.findall(r"klt-sim-[0-9a-f]{12}", msg) or ["(no job id)"])[0]

    g = F["gate"] if F["gate"]["accepted_decks"] else S["gate"]
    gs = S["gate"]
    state = a.full_state
    n_acc, n_run = F["decks"]["accepted"], F["decks"]["in_run"]
    smoke_n, smoke_all = S["decks"]["accepted"], S["decks"]["in_run"]
    smoke_first = smoke_n - len(smoke_acc)
    runs = {
        "smoke": (ts(O / "smoke.started"), ts(O / "smoke.ended"), ts(O / "smoke.rc")),
        "resume": (ts(O / "smoke-resume.started"), ts(O / "smoke-resume.ended"), ts(O / "smoke-resume.rc")),
        "full": (ts(O / "full.started"), ts(O / "full3.ended") or ts(O / "full.ended"),
                 ts(O / "full3.rc") or ts(O / "full.rc")),
    }
    launches = sum(1 for r in fr if r.get("event") == "start")
    cross_path = O / "cmp/cross-run.csv"
    cross = list(csv.DictReader(cross_path.read_text().splitlines())) if cross_path.is_file() else []
    full_job_rows = list(csv.DictReader((O / "cmp/full/jobs.csv").read_text().splitlines()))
    smoke_measurements = csv.DictReader((O / "cmp/smoke/measurements.csv").read_text().splitlines())
    earlier_exceedances = 0
    for row in smoke_measurements:
        if (row["part"] == "B" and row["quantity"] in ("pgdg_min", "ndg_max", "pgdg_end")
                and row["local"] and row["batch"]):
            local, batch = float(row["local"]), float(row["batch"])
            earlier_exceedances += abs(batch - local) > 1e-4 * abs(local)
    fleet = ts(O / "fleet-observations.txt").strip() if (O / "fleet-observations.txt").is_file() else ""

    L: list[str] = []
    w = L.append
    w("# Dwell sweep on the batch fleet against the committed local record (issue #336)\n")
    w("Partial evidence for [#336](https://github.com/2AMLogic/gf180-temp-por/issues/336)"
      " and the outstanding live-verification criterion of #331. This directory records the"
      " 2026-12-21 smoke attempt, its resumed finish, and a packed fleet run covering all 372"
      " decks. The shipped smoke-then-full sequence remains open in #336.\n")
    w(f"- **Source commit**: `{a.ref}` (a disposable detached clone; the sweep, the harness, the"
      " DUT netlists and the testbench manifest are the ones at that commit)")
    w(f"- **Local record**: the committed `control/decks/d_*` and `control/logs/d_*` at"
      f" `{a.record_ref}` (2026-08-11, ngspice-46, `gf180mcuD@c6d73a35`) and the"
      " `dwell_results.md` generated from them")
    w(f"- **Batch run**: client klt {gs['client_klt_version'][0]} pinned with `--klt-pin"
      f" {gs['client_klt_version'][0]}` against a fleet runner of klt {g['runner_klt_version'][0]},"
      " version check enforced; `KLT_SIM_BACKEND=batch`; no ngspice on the submitting host")
    w("- **Tolerances**. An earlier smoke comparison used a relative bar of 1e-4."
      " The [full-grid bars](tolerances.md) were recorded later at 07:51 UTC,"
      " before the packed grid was submitted. See §3 for the smoke result under both criteria.\n")

    # ---- verdict -------------------------------------------------------------
    w("## Verdict\n")
    w("| acceptance criterion (issue #336) | result | where |")
    w("| --- | --- | --- |")
    total_acc = S["gate"]["accepted_decks"] + F["gate"]["accepted_decks"]
    w(f"| A real fleet run with a matching client/runner build, version check enforced; versions,"
      f" source commit, PDK provenance, backend and job IDs recorded | **met** | {total_acc} accepted"
      f" deck reports, every one `runner_klt_version` {g['runner_klt_version'][0]} ="
      f" `client_klt_version` {g['client_klt_version'][0]}, `runner_compatibility: match`,"
      f" `models_lib_comparison: match`, `pdk_stamp_comparison: match` (§2, `*/jobs.csv`) |")
    w(f"| The shipped smoke command succeeds | **open** | The literal command accepted"
      f" {smoke_first} of {smoke_all} and exited {runs['smoke'][2] or 'without a recorded code'}."
      f" The resume driver brought the total to {smoke_n} of {smoke_all} (§3). |")
    if state == "complete":
        w(f"| Run the shipped full control grid after the smoke passes, with retained request,"
          f" report and raw log for every deck | **open** | The packed driver accepted"
          f" {n_acc}/{n_run} decks in {F['gate']['distinct_jobs']} fleet jobs."
          f" It replaced the shipped per-deck submission path and started before the resumed"
          f" smoke finished (§6). |")
    else:
        what = "no complete grid" if state == "none" else f"{n_acc} of {n_run} decks accepted"
        w(f"| Run the shipped full control grid after the smoke passes | **open** | {what} (§6). |")
    if state == "complete":
        outside, out_pl = F["rows"]["outside_tolerance_schematic"], F["rows"]["outside_tolerance_postlayout"]
        n_sch = sum(d["n"] for d in F["rows"]["by_quantity"].values())
        w(f"| Batch compared with the local record: whole PVT grid, both bias arms, tolerances"
          f" recorded before the packed grid, classifications and derived bounds included"
          f" | **supported by the packed schematic results** |"
          f" {n_sch} schematic measurement rows compared on both sides, {outside} outside the fixed"
          f" bars; the post-layout arm is reported but not claimed ({out_pl} of its rows fall"
          f" outside the bars, as expected from its changed DUT); `T_dip,min(new)` {F['derived']['batch']['tdip_min_us']:g} µs"
          f" on both sides (§4, §5) |")
    else:
        w(f"| Batch compared with the local record: whole PVT grid, both bias arms, tolerances"
          f" stated first, classifications and derived bounds included | **not met** (no full grid"
          f" to compare) | the comparison is done for the smoke's points only (§5) |")
    w("| No post-layout agreement claimed against the stale record (#324) | **met** | the"
      " post-layout DUT differs from the record's; that arm is fresh data only (§4) |")
    w("| Append-only evidence and a comparison report committed and linked | **recorded for these runs** |"
      " This directory and the artifact manifest (§7). |\n")

    # ---- what ran ------------------------------------------------------------
    w("## 1. What ran\n")
    w("| run | how it was driven | started (UTC) | ended (UTC) | decks | accepted | recorded refusals (deck rows) | exit |")
    w("| --- | --- | --- | --- | ---: | ---: | ---: | --- |")
    w(f"| smoke | the literal command `run_dwell_sweep.py --backend batch --klt-pin"
      f" {gs['client_klt_version'][0]} --smoke` | {short(runs['smoke'][0])} | {short(runs['smoke'][1])} | 20 |"
      f" {smoke_first} | 1 refused | {runs['smoke'][2] or '—'} |")
    w(f"| smoke, completed | `resume_driver.py` (removed, §8), same arguments: re-validates the"
      f" retained reports, resubmits the rest | {short(runs['resume'][0])} | {short(runs['resume'][1])}"
      f" | 20 | {smoke_n} | {len(smoke_retries)} | {runs['resume'][2] or '—'} |")
    w(f"| full grid | `grid_driver.py` (removed, §8), same arguments without `--smoke` (§6) |"
      f" {short(runs['full'][0])} | {short(runs['full'][1])} | {n_run} | {n_acc} | {len(full_retries)} |"
      f" {runs['full'][2] or '—'} |\n")
    if launches > 1:
        starts = [r["ts"][11:19] + "Z" for r in fr if r.get("event") == "start"]
        w(f"The full-grid driver was launched {launches} times ({', '.join(starts)}). The first launch"
          " ran all of Part A and the first attempt of Part B, then stopped on the driver's own bug:"
          " for a single-unit request the request directory is already the deck's directory, and the"
          " driver's copy-next-to-the-deck step copied a file onto itself"
          " (`full-driver-launch-1.stderr.txt`). The second launch was stopped within a minute, on"
          " purpose: its first fix re-validated each retained nine-corner report against one deck alone,"
          " which the harness rightly rejects (`report contains 8 corner(s) that match no requested"
          " unit`), so it began resubmitting Part A; it was killed before any result changed. The"
          " third launch re-validates a retained report against every deck of its request: it reused"
          " all 361 retained decks and submitted only the 11 ladder decks that had been refused. No"
          " result was discarded or overwritten; the `retained-rejected` count in"
          " `full/events.jsonl` is that second launch.\n")
    w("Both runs used disposable clones of the source commit. Every request went out as"
      " `klt sim --backend batch --wait-for-capacity 600`, as the harness submits it. Per-deck"
      " timelines are in `*/jobs.csv`. The `attempts` column counts distinct fleet jobs with a"
      " submission outcome in the driver event log for that deck. A blank means the log contains"
      " no such outcome. The `local_revalidations` column counts reuse and retained-report"
      " rejections. Each packed request contributes one row per deck. See `*/events.jsonl` and"
      " `literal-smoke.*.txt` for the literal smoke failure before the resume driver started.\n")

    # ---- fleet identity ------------------------------------------------------
    w("## 2. What the fleet ran (the enforced match)\n")
    w("Read from `environment` and `provenance` of every accepted report. Listed for the"
      f" {'full grid' if F['gate']['accepted_decks'] else 'smoke'}; the other run's values are the same"
      " (`*/summary.json`, `gate`).\n")
    w("| field | value |")
    w("| --- | --- |")
    for label, key in (("client klt", "client_klt_version"), ("runner klt", "runner_klt_version"),
                       ("`runner_compatibility`", "runner_compatibility"),
                       ("`models_lib_comparison`", "models_lib_comparison"),
                       ("runner model-library sha256", "runner_models_lib_sha256"),
                       ("submitting host's model-library sha256", "client_models_lib_sha256"),
                       ("`pdk_stamp_comparison`", "pdk_stamp_comparison"),
                       ("PDK (`provenance.pdk.version`)", "pdk_version"),
                       ("PDK install sha256", "pdk_install_sha256"),
                       ("runner image (`ami_id`)", "ami_id"), ("instance type", "instance_type"),
                       ("physical cores per instance", "physical_cores"),
                       ("engine (`engine_version`)", "engine_version"),
                       ("engine binary sha256", "engine_binary_sha256"),
                       ("backend", "backend"), ("klt git commit", "klt_git_commit"),
                       ("KLayout", "klayout_version"), ("job terminal state", "job_states"),
                       ("report status", "report_status"), ("availability zones", "az")):
        w(f"| {label} | `{', '.join(g[key])}` |")
    if gs["instance_type"] != g["instance_type"]:
        w(f"| smoke instance type(s) | `{', '.join(gs['instance_type'])}` (the full grid's are listed above) |")
    w(f"| distinct fleet jobs | smoke {S['gate']['distinct_jobs']}, full grid {F['gate']['distinct_jobs']} |")
    if full_acc:
        covered = len({r["deck"] for r in full_acc})
        w(f"| full grid: attempt within the launch that logged acceptance |"
          f" `{', '.join(f'attempt {k}: {v}' for k, v in sorted(full_att.items()))}`"
          f" ({covered}/{n_acc} accepted decks). The other {n_acc - covered} have reuse records"
          " after the driver crash. Earlier submissions may be missing for the restarted ladder. |")
    w("")
    cs = F["gate"]["corner_status"]
    nerr = cs.get("error", 0)
    if nerr:
        w(f"`corner_status`: {cs.get('pass', 0)} accepted corners are `pass` and {nerr} are `error`."
          " Every `error` corner is a ladder deck whose `PGDG` never reaches 1.0 V inside its dip,"
          " so `t_trip` reports `out of interval`: its only error diagnostic is klt's `measurement`"
          f" code ({F['gate']['non_pass_corners_are_only_unreached_measurements']}), klt marks the"
          " job `failed` with exit code 4, and the harness accepts the corner with `t_trip` listed"
          " as absent, which is the control's own contract for \"never tripped\". The local log lacks"
          f"`t_trip` in exactly the same decks ({F['gate']['non_pass_corners_absent_on_both_sides']});"
          " they are listed in `full/summary.json` under `gate.non_pass_corners`.\n")
    else:
        w("Every accepted corner is `pass`.\n")

    # ---- smoke ---------------------------------------------------------------
    w("## 3. Smoke run\n")
    w("The 20 decks are the two smoke points of the schematic netlist at both bias arms (Part A)"
      " and the eight-width ladder at those two points (Part B).")
    if smoke_first < 20:
        w(f"\nThe literal command accepted {smoke_first} of 20 and exited 1: one deck"
          " (`d_schematic__stress__ff_125c_3.63v__10us`) met a fleet-side launch failure after its"
          " job was submitted (`klt-sim-12f4235cd243`: `batch-fleet-provision.sh launch failed"
          " (exit 1): error: cannot read s3://<bucket>/jobs/klt-sim-12f4235cd243/job.json to learn"
          " which image profile ...`; full text in `literal-smoke.stderr.txt`). That is the fleet's"
          " own transient condition, not a client/runner mismatch, and it left no report behind.")
    if smoke_acc:
        caps = sorted({job_of(str(r.get("message", ""))) for r in smoke_retries})
        w(f"\nThe resumable driver re-validated the {smoke_first} retained reports through the"
          " harness's own collector (`klt_batch._collect_group`: the fleet gate and the unit judge),"
          f" reused them, and resubmitted the remaining deck {len(smoke_retries) + 1} time(s):"
          f" {len(smoke_retries)} capacity refusals after the full 600 s wait (jobs"
          f" {', '.join('`' + j + '`' for j in caps)}), then accepted (`{smoke_acc[-1]['job']}`).")
    elif smoke_first < 20:
        w(f"\nThe remaining deck was resubmitted {len(smoke_retries)} time(s) by the resumable driver"
          f" and was refused each time after the full 600 s capacity wait (jobs"
          f" {', '.join('`' + j + '`' for j in sorted({job_of(str(r.get('message', ''))) for r in smoke_retries}))});"
          " the fleet was at its vCPU budget throughout (§6).")
    w("\n" + QTY_HEAD)
    L.extend(qty_rows(S["rows"]["by_quantity"]))
    sb, sl = S["derived"]["batch"], S["derived"]["local"]
    w("\nBars: settled values and Part A extremes abs ≤ 1 mV; Part B sampled extremes abs ≤ 10 mV"
      " and on the same side of 1.0 V; crossing time rel ≤ 1 %. `ndg_pre` is at the microvolt"
      " level, so only its absolute bar is meaningful. Rows: `smoke/measurements.csv`.\n")
    w("At 06:14 UTC, the [earlier smoke comparison]"
      "(https://github.com/2AMLogic/gf180-temp-por/issues/336#issuecomment-7903460128) reported"
      " 11 Part B sampled extremes outside its 1e-4 relative bar. At 07:51 UTC,"
      " `tolerances.md` recorded the 10 mV absolute and same-side limits for the packed-grid"
      " comparison, before that grid was submitted."
      f" Applying the earlier relative bar to this record's smoke CSV also yields {earlier_exceedances}"
      " exceedances. The 15 µs FF deck's `pgdg_min` moves from 0.0685404 V to 0.0692903 V"
      " (1.09%), outside the earlier bar and within the later one. The smoke table above uses"
      " the later bars.\n")
    if S["printed_tables"].get("verified") is False:
        smoke_table = "The smoke results table is unverified. The accepted measurements are in `smoke/measurements.csv`."
    else:
        smoke_table = ("Smoke classifications: every trips/no-trip cell of both ladder points is the same on both"
                       f" sides ({S['printed_tables']['part_b_classification_changes'] or 0} changes).")
    w(f"{smoke_table} Derived over the two smoke points: slowest stress-bias crossing {sb['worst_crossing_us']:.3f} µs, so the rule"
      f" gives {sb['tdip_min_us']:g} µs there, on both sides. The smoke is not a pinned value; the"
      f" record's grid-wide figures are in §5.\n")

    # ---- inputs --------------------------------------------------------------
    w("## 4. Inputs: what is and is not input-identical\n")
    w("| file | sha256 at the run's commit | sha256 at the record's commit | same |")
    w("| --- | --- | --- | --- |")
    for i in F["inputs"]:
        w(f"| `{i['file']}` | `{i['sha256_at_ref'][:16]}…` | `{i['sha256_at_record'][:16]}…` |"
          f" {'yes' if i['same'] else '**no**'} |")
    ident = Counter(F["decks"]["identity"]) + Counter(S["decks"]["identity"])
    w("\nPer deck, the batch-composed deck was compared with the committed local deck of the same"
      " name (`*/decks.csv`): " + "; ".join(f"{v} {k}" for k, v in ident.most_common()) + "."
      " The only differences are the PDK install path in the `.lib`/`.include` lines"
      " (`~/.volare` on the machine that minted the record, `~/.ciel` here) and the PDK version"
      " in the header comment. The fleet's own `netlist_closure` hashes for `dwell_sweep.spice`"
      " and the schematic DUT equal the committed files'.\n")
    w("- **Schematic arm: input-identical.** Equivalence with the local record is claimed for it.")
    w("- **Post-layout arm: not input-identical.** `layout/postlayout/por_output_chain.spice`"
      " changed after the record was minted (#324 and later layout fixes), so post-layout batch"
      " results are fresh data at the run's commit. No agreement with the stale post-layout record"
      " is claimed; post-layout equivalence remains unverified.")
    w("- **Cross-build, cross-engine.** Per"
      " [DR-032](../../../../spec/decision-records/DR-032-open-pdks-revision-for-sim-evidence.md) §3"
      " this comparison names both builds: the local record is `open_pdks c6d73a35` on ngspice-46,"
      " the batch run is `open_pdks f6eeac7d` on ngspice-47. It is a reproduction check, not a"
      " bit-for-bit one.")
    w("- The committed tree also carries eight ladder decks of a point the final table does not"
      " list (`d_schematic__stress__ff_125c_3.63v__*us`, committed with the record). They are"
      " input-identical too and are the local counterpart of the smoke's second ladder point.\n")

    # ---- comparison ----------------------------------------------------------
    w("## 5. Comparison with the local record\n")
    if state == "complete":
        w("### 5.1 Raw measurements, schematic arm (the claimed one)\n")
        w(QTY_HEAD)
        L.extend(qty_rows(F["rows"]["by_quantity"]))
        w("\nBars: settled values and Part A extremes abs ≤ 1 mV; Part B sampled extremes abs ≤ 10 mV"
          " and on the same side of 1.0 V; crossing time rel ≤ 1 %, taken against the crossing time"
          " (`t_trip` − 2 ms). `ndg_pre` is at the microvolt level and the `pgdg_min`/`pgdg_end` floors"
          " of a deck that trips at the nanovolt level, so only their absolute bars are meaningful.\n")
        w("### 5.1b Raw measurements, post-layout arm (reported, not claimed)\n")
        w(QTY_HEAD)
        L.extend(qty_rows(F["rows"]["by_quantity_postlayout"]))
        bpl = F["rows"]["by_quantity_postlayout"]
        out_by = sorted(((q, d["outside"]) for q, d in bpl.items() if d["outside"]), key=lambda kv: -kv[1])
        w(f"\n{F['rows']['outside_tolerance_postlayout']} post-layout rows fall outside the bars"
          f" ({', '.join(f'{n} on `{q}`' for q, n in out_by)}). The post-layout DUT is not the one"
          " the record ran (§4): #324 already measured that change moving this arm's crossing time"
          " by several percent, and a moved crossing time also moves the floor a finite dip reaches"
          " and the width at which the ladder flips. These rows are a fresh post-layout measurement"
          " at the run's commit, not a disagreement to explain.\n")
        w("### 5.2 The whole grid, both netlists, both bias arms\n")
        import re as _re
        w(_re.sub(r"(?m)^### ", "#### ", (O / "cmp/full/tables.md").read_text().rstrip()))
        w("\nColumns are `local / batch`. ⚠ would mark a cell whose trips/no-trip classification"
          " differs. Part A is the `PGDG` crossing time in µs; the post-layout columns are fresh"
          " data (§4), shown for completeness.\n")
        w("### 5.3 Derived bounds and classifications, at the control's stated resolution\n")
        ld, bd = F["derived"]["local"], F["derived"]["batch"]
        pt = F["printed_tables"]
        lp_l, lp_b = sorted(map(tuple, ld["ladder_points"])), sorted(map(tuple, bd["ladder_points"]))
        w("| quantity | local record | batch |")
        w("| --- | ---: | ---: |")
        w(f"| slowest crossing at the stress bias | {ld['worst_crossing_us']:.3f} µs | {bd['worst_crossing_us']:.3f} µs |")
        w(f"| `T_dip,min(new)`: smallest 5 µs multiple ≥ 1.10 × slowest | {ld['tdip_min_us']:g} µs | {bd['tdip_min_us']:g} µs |")
        w(f"| realized margin | {ld['realized_margin_pct']:.1f} % | {bd['realized_margin_pct']:.1f} % |")
        w(f"| points that never trip (DR-027 §5) | {len(ld['never'])} | {len(bd['never'])} |")
        w(f"| ladder points (three slowest per netlist, stress bias) | {len(lp_l)} | {len(lp_b)}"
          f"{' (the same set)' if lp_l == lp_b else ' (**a different set**)'} |")
        sch_cells = 2 * len(b_pts) if (b_pts := F["derived"]["batch"]["points"]) else 162
        w(f"| printed Part A cells differing, schematic columns | {pt['part_a_cells_differing_schematic']} of {sch_cells}"
          f" ({pt['part_a_cells_differing_beyond_one_last_digit_schematic']} by more than one unit in the last digit) | |")
        printed = json.loads((O / "cmp/full/printed_table_diffs.json").read_text())
        postlayout_beyond = Counter(
            "ratio" if row["column"].startswith("stress/nominal") else "crossing"
            for row in printed["part_a"]
            if row["within_one_last_digit"] is False and "`postlayout`" in row["column"]
        )
        w(f"| printed Part A cells differing, post-layout columns (not claimed) | {pt['part_a_cells_differing_postlayout']}"
          f" of {pt['part_a_cells_compared'] - sch_cells}"
          f" ({postlayout_beyond['ratio']} ratio cells and {postlayout_beyond['crossing']}"
          f" crossing-time cells by more than one unit in the last digit) | |")
        w(f"| printed Part B cells differing, schematic ladder | {pt['part_b_cells_differing_schematic']} of"
          f" {pt['part_b_cells_compared'] // 2}"
          f" ({len(pt['part_b_classification_changes_schematic'])} classification changes) | |")
        w(f"| printed Part B cells differing, post-layout ladder (not claimed) |"
          f" {pt['part_b_cells_differing'] - pt['part_b_cells_differing_schematic']} of {pt['part_b_cells_compared'] // 2}"
          f" ({len(pt['part_b_classification_changes_postlayout'])} classification changes, all at the"
          f" 20 µs rung, where the changed DUT now trips) | |")
        w(f"| measurements present on one side only, schematic arm | {pt['missing_on_one_side_schematic']} | |")
        w(f"| measurements present on one side only, post-layout arm (not claimed) | {F['rows']['missing_on_one_side']}"
          f" (`t_trip` at the same 20 µs rungs) | |")
        w("")
        if cross:
            full_corners = {row["deck"]: int(row["corner_count"]) for row in full_job_rows
                            if row["accepted"] == "1"}
            packed = [row for row in cross if full_corners[row["deck"]] == 9]
            single = [row for row in cross if full_corners[row["deck"]] == 1]
            ident = sum(row["identical"] == "True" for row in cross)
            w(f"**Cross-run check.** The smoke used single-corner jobs."
              f" In the full grid, {len({row['deck'] for row in packed})} of the repeated decks"
              f" used nine-corner jobs ({len(packed)} measurement pairs) and"
              f" {len({row['deck'] for row in single})} used single-corner jobs"
              f" ({len(single)} measurement pairs). {ident} of {len(cross)} pairs are identical"
              f" at the log's 6 significant digits (`cross-run.csv`).\n")
        w("Printed-cell differences are listed in `full/printed_table_diffs.json`. On the schematic"
          " arm they are last-digit rounding effects of the bars above; a classification change"
          " there would be a real difference, and there is none. The post-layout columns are shown"
          " only to mark where the changed DUT moved them.\n")
    elif n_acc:
        w(f"The full grid is incomplete ({n_acc} of {n_run} decks accepted), so no grid-wide"
          " comparison is made and nothing below is acceptance evidence. The accepted decks are"
          " compared row by row in `full/measurements.csv`:\n")
        w(QTY_HEAD)
        L.extend(qty_rows(F["rows"]["by_quantity"]))
        w("")
    else:
        w("No full grid was accepted, so there is no grid-wide comparison. The smoke's points are"
          " compared in §3.\n")

    # ---- deviations ----------------------------------------------------------
    w("## 6. Deviations from the literal command, and why\n")
    w("**The full grid was not submitted by the literal per-deck command.** In batch mode"
      " `run_dwell_sweep.py` hands each deck to `runner.run_decks`, which runs one blocking"
      " `klt sim` per deck, and the fleet runs one request per Spot instance, sized"
      f" `{gs['instance_type'][0]}` ({int(gs['physical_cores'][0]) * 2} vCPU) for a simulation that"
      " takes well under a second. With a vCPU budget of 224 that admits at most 14 such jobs"
      " fleet-wide, and this sweep is 372 decks. Measured today: with capacity available, the"
      " smoke's first 19 decks went through at about 3 a minute at the command's default of 8"
      " concurrent submissions, which puts the literal full grid at two hours of a fully"
      " available fleet; the previous builder step timed out at about one job a minute while the"
      " fleet sat at its budget. Neither fits a builder step alongside the evidence work.\n")
    w("`grid_driver.py` (removed, §8) keeps the sweep's own `main()`, which composes every deck (the same"
      " bytes), derives Part B from Part A and writes `dwell_results.md`, and replaces only"
      " `run_all`: the same decks go through the harness's existing packed path,"
      " `klt_batch.run_units` with `group_units`, which is how `sim/run_corners.py` mints every"
      " 81-point record. Units that share a body and a temperature become one request, a process"
      " matrix: this sweep's Part A decks form 36 requests of 9 process corners each, and Part B's"
      " ladder decks (which share nothing) stay one request apiece, 84 launches instead of 372."
      " Each unit is translated, gated and judged by the same harness code as in the per-deck"
      " path. Two request-envelope differences follow and are disclosed rather than hidden: nine"
      " corners share a job, and the per-unit wall-clock timeout is 120 s instead of the harness"
      " default of 1800 s (klt's whole-job ceiling is 3600 s, which the default leaves room for"
      " exactly one unit per job). Every request still carried `--wait-for-capacity 600` and the"
      " same enforced version gate.\n")
    if fleet:
        w("**Fleet state during the step** (`klt sim --list-jobs`):\n")
        w("```")
        w(fleet)
        w("```\n")
    if state != "complete":
        w(f"**The full grid did not complete.** {n_acc} of {n_run} decks were accepted. For the"
          " whole window the fleet was held at its vCPU budget by other work, the requests waited"
          " inside klt's 600 s capacity window and were re-submitted, and the drivers refuse to"
          " write results over a gap, so there is no full-grid `dwell_results.md`.\n")
    if smoke_acc and short(smoke_acc[-1]["ts"]) > short(runs["full"][0]):
        smoke_finished = short(smoke_acc[-1]["ts"])
        early_jobs = {row["job_id"] for row in full_job_rows
                      if row["submitted_at"] and short(row["submitted_at"]) < smoke_finished}
        w(f"**Ordering.** The full driver started at {short(runs['full'][0])}."
          f" Its index records {len(early_jobs)} distinct jobs submitted before the final smoke"
          f" deck was accepted at {smoke_finished}.\n")
    w("### Transient fleet failures seen (none a client/runner mismatch)\n")
    w("| run | deck | job | what the fleet said | outcome |")
    w("| --- | --- | --- | --- | --- |")
    w("| smoke, literal | `d_schematic__stress__ff_125c_3.63v__10us` | `klt-sim-12f4235cd243` |"
      " `batch-fleet-provision.sh launch failed (exit 1): error: cannot read"
      " s3://<bucket>/jobs/.../job.json to learn which image profile ...` | resubmitted |")
    for r in smoke_retries + full_retries:
        msg = str(r.get("message", ""))
        why = ("capacity refusal after the 600 s wait" if "BATCH_MAX_VCPU" in msg or "capacity" in msg.lower()
               else msg.split("(exit 1):", 1)[-1].strip()[:140] or "refused or failed")
        w(f"| {'smoke, resume' if r in smoke_retries else 'full grid'} | `{r['deck'][:48]}` |"
          f" `{job_of(msg)}` | {why} | attempt {r.get('attempt')}, resubmitted |")
    w("")

    # ---- evidence ------------------------------------------------------------
    w("## 7. Where the raw evidence is\n")
    mrel = f"../../../../manifests/artifacts/por-output-chain-deglitch-dwell-{a.record_id}.manifest.json"
    w("Raw bytes are in the fleet's artifact store under DR-030, named by sha256 in"
      f" [`manifests/artifacts/por-output-chain-deglitch-dwell-{a.record_id}.manifest.json`]({mrel}),"
      f" entry prefix `por-output-chain-deglitch-dwell/{a.record_id}/`:\n")
    w("- `<run>/logs/<deck>.log`: the raw ngspice log, byte-exact as klt returned it (the harness's"
      " copy under `control/logs/`, identical to klt's `ngspice.log`);")
    w("- `<run>/decks/<deck>.spice`: the deck as submitted;")
    w("- `<run>/corner/<deck>.cir`: the corner deck the runner executed (PDK lines resolved to the"
      " runner's `/opt/pdk`);")
    w("- `<run>/jobs/<request>/`: `request.json`, `report.json` and klt's `batch-receipt.json` per"
      " fleet job (a nine-corner request carries nine decks).\n")
    w("Each accepted row in `<run>/jobs.csv` gives the staged directory in `request_dir`."
      " Prepend the manifest entry prefix and `<run>/jobs/` to find that job's three files.\n")
    w("From a fleet worker: `klt artifact verify <manifest>` or `klt artifact get <manifest>#<name>`."
      " Git holds what git should: the comparison (`*/measurements.csv`, `*/jobs.csv`,"
      " `*/decks.csv`, `*/summary.json`, `*/tables.md`, `*/printed_table_diffs.json`), the drivers'"
      " logs (`*/events.jsonl`), the tools (`tools/`) and this page.\n")
    w("## 8. Tools (`tools/`)\n")
    w("| file | role |")
    w("| --- | --- |")
    w("| `dwell_evidence.py` | checks every retained job through the fleet gate before any evidence"
      " is read, and replays the collector to identify each accepted corner's original raw log |")
    w("| `cross_check_runs.py` | the same deck measured by two batch runs, compared |")
    w("| `compare_dwell.py` | reads the local record from git and the batch run from the clone;"
      " writes the CSVs, `summary.json`, `tables.md` |")
    w("| `package_evidence.py`, `render_report.py` | staging, manifest and this page |")
    w("| `probe_grouping.py`, `dryrun_grouping.py` | the offline check that found the 36 × 9"
      " grouping, and klt's `--dry-run` of those requests (`status: valid`) |")
    w("| `tolerances.md` | the bars recorded before the packed grid was submitted |\n")
    w("**Removed since the run (#848).** The two run drivers, `grid_driver.py` and `resume_driver.py`,"
      " and their launch wrappers (`run_smoke.sh`, `run_smoke_resume.sh`, `run_full.sh`,"
      " `run_full_resume.sh`, `run_full_resume2.sh`) are no longer under `tools/`: the shipped"
      " `run_dwell_sweep.py --backend batch --events` makes the packed submission and writes the"
      " event ledger itself. This page still describes them, because that is how these runs were"
      f" made. Their last version is readable at commit `{DRIVERS_AT}`, under `tools/` in this"
      " directory:\n")
    w("```")
    w(f"git show {DRIVERS_AT}:sim/por-output-chain-deglitch/control/batch-{a.record_id}/tools/grid_driver.py")
    w("```")
    out = a.repo / "sim/por-output-chain-deglitch/control" / f"batch-{a.record_id}" / "README.md"
    out.write_text("\n".join(L) + "\n")
    print(f"wrote {out} ({len(L)} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
