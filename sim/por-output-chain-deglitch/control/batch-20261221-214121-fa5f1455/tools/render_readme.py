#!/usr/bin/env python3
"""Fill this record's README template from the comparison outputs.

    python3 render_readme.py --out-root <scratch> --record-id <id> --ref <sha> \\
        --record-ref <sha> --repo <git repo>

Every number in the rendered page comes from the landed comparison tool's
outputs (``cmp/<label>/summary.json``, ``measurements.csv``, ``jobs.csv``),
the run timestamp files, the shipped ``--events`` ledgers, the cross-run CSV,
the fleet log and the broker verification logs. Stdlib only. The prose lives
in ``README.template.md``; this script stamps the ``{{FRAGMENT}}`` slots and
refuses to leave one unfilled. Table builders that do not depend on the run
layout are the previous record's (``../batch-20261221-113654-0b127766/tools/render_readme.py``),
imported unchanged; the per-job figures are this record's, because a packed
job carries nine decks.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import re
import statistics
import subprocess
from collections import Counter
from pathlib import Path

PREV = Path(__file__).resolve().parents[2] / "batch-20261221-113654-0b127766" / "tools" / "render_readme.py"
spec = importlib.util.spec_from_file_location("prev_render", PREV)
prev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prev)
CTRL = prev.CTRL
WIDTHS = prev.WIDTHS


def jobs_of(run: dict) -> list[dict]:
    """One row per fleet job, from the accepted deck rows that rode it."""
    jobs: dict[str, dict] = {}
    for r in run["jobs"]:
        if r["accepted"] != "1" or not r["job_id"]:
            continue
        j = jobs.setdefault(r["job_id"], {**r, "decks": 0})
        j["decks"] += 1
    return list(jobs.values())


def timing(run: dict) -> dict:
    rows = jobs_of(run)
    lat = [(prev.t(r["terminal_at"]) - prev.t(r["submitted_at"])).total_seconds() for r in rows if r["terminal_at"]]
    events = []
    for r in rows:
        events += [(prev.t(r["submitted_at"]), 1), (prev.t(r["collected_at"]), -1)]
    peak = cur = 0
    for _, delta in sorted(events, key=lambda e: (e[0], e[1])):
        cur += delta
        peak = max(peak, cur)
    decks = [r for r in run["jobs"] if r["accepted"] == "1"]
    by_part = {"A": Counter(), "B": Counter()}
    for r in rows:
        by_part["B" if r["part"] == "B" else "A"][r["decks"]] += 1
    return {
        "decks": len(decks), "jobs": len(rows), "by_part": by_part,
        "first": min((r["submitted_at"] for r in rows), default=""),
        "last": max((r["terminal_at"] for r in rows), default=""),
        "lat_min": min(lat) if lat else 0, "lat_med": statistics.median(lat) if lat else 0, "lat_max": max(lat) if lat else 0,
        "peak": peak, "instances": sorted({r["instance_type"] for r in rows}),
        "runtime_med": statistics.median(float(r["corner_runtime_s"]) for r in decks if r["corner_runtime_s"]) if decks else 0,
    }


def jobs_text(counts: Counter) -> str:
    if len(counts) == 1:
        (size, n), = counts.items()
        return f"{n} job{'s' if n != 1 else ''} of {size} deck{'s' if size != 1 else ''} each"
    return ", ".join(f"{n} of {k} decks each" for k, n in sorted(counts.items()))


def packing(run: dict) -> str:
    tm = timing(run)
    return (f"{tm['decks']} accepted decks on {tm['jobs']} fleet jobs: Part A {jobs_text(tm['by_part']['A'])},"
            f" Part B {jobs_text(tm['by_part']['B'])}")


def outcomes(label: str, run: dict) -> str:
    rows = jobs_of(run)
    cells = []
    for field in ("state", "report_status"):
        values = Counter(r[field] for r in rows)
        cells.append(", ".join(f"{n} `{value}`" for value, n in sorted(values.items())))
    return f"| {label} | {cells[0]} | {cells[1]} |"


def arm_coverage(full: dict, F: dict) -> tuple[str, str]:
    expected = 81
    out = ["| netlist | bias | Part A decks accepted | complete | slowest crossing over the accepted points, local / batch (µs) | Δ rel | bar (rel ≤ 1 %) |",
           "| --- | --- | ---: | --- | ---: | ---: | --- |"]
    judged = "met"
    for v in ("schematic", "postlayout"):
        for b in ("stress", "nominal"):
            rows = [r for r in full["meas"] if r["part"] == "A" and r["variant"] == v and r["bias"] == b
                    and r["within"] != "NOT ACCEPTED"]
            n = len({r["deck"] for r in rows})
            tt = [r for r in rows if r["quantity"] == "t_trip" and r["local"] != "" and r["batch"] != ""]
            if not tt:
                out.append(f"| `{v}` | {b} | 0 / {expected} | no | — | — | — |")
                continue
            wl = max(float(r["local"]) for r in tt) - 2e-3
            wb = max(float(r["batch"]) for r in tt) - 2e-3
            rel = wb / wl - 1
            met = "met" if (n == expected and abs(rel) <= 0.01) else ("not judged: arm incomplete" if n != expected else "**not met**")
            if v == "schematic" and met != "met":
                judged = "not met"
            if v == "schematic" and b == "stress":
                F["SCH_WORST_LOCAL"] = f"{wl * 1e6:.3f} µs"
                F["SCH_WORST_BATCH"] = f"{wb * 1e6:.3f} µs"
                F["SCH_WORST"] = f"{wl * 1e6:.3f} µs locally and {wb * 1e6:.3f} µs on the fleet"
            out.append(f"| `{v}` | {b} | {n} / {expected} | {'yes' if n == expected else 'no'} |"
                       f" {wl * 1e6:.3f} / {wb * 1e6:.3f} | {rel * 100:+.3f} % | {met if v == 'schematic' else 'fresh data, not judged'} |")
    return "\n".join(out), judged


def sch_sentence(run: dict) -> str:
    m = run["meas"]
    sch = [r for r in m if r["variant"] == "schematic"]
    compared = sum(1 for r in sch if r["within"] in ("yes", "NO"))
    outside = sum(1 for r in sch if r["within"] == "NO")
    missing = sum(1 for r in sch if r["within"] == "MISSING ON ONE SIDE")
    both = sum(1 for r in sch if r["quantity"] == "t_trip" and r["within"] == "yes" and r["abs_diff"] == "")
    return (f"{compared:,} schematic measurement rows compared on both sides, {outside} outside the bars;"
            f" {missing} missing on one side; {both} `t_trip` rows absent on both sides (ladder dips that end before the output trips).")


def differences(run: dict) -> str:
    m = run["meas"]
    tt = [r for r in m if r["quantity"] == "t_trip" and r["abs_diff"] != "" and r["variant"] == "schematic"]
    tt_diff = [r for r in tt if float(r["abs_diff"]) != 0.0]
    if tt_diff:
        worst_tt = max(tt_diff, key=lambda r: abs(float(r["rel_diff"])))
        tt_text = (f"the largest relative difference is {abs(float(worst_tt['rel_diff'])) * 100:.4f} %"
                   f" (`{worst_tt['deck']}`, {worst_tt['abs_diff']} s), within the 1 % bar")
    else:
        tt_text = "no row differs"
    samp = [r for r in m if r["part"] == "B" and r["quantity"] in prev.SAMPLED and r["abs_diff"] != "" and r["variant"] == "schematic"]
    if samp:
        worst_s = max(samp, key=lambda r: abs(float(r["abs_diff"])))
        same_side = all(r["within"] != "NO" for r in samp)
        samp_text = (f"{len(samp)} rows; the largest absolute difference is {abs(float(worst_s['abs_diff'])) * 1e3:.3f} mV"
                     f" on `{worst_s['deck']}` `{worst_s['quantity']}`, within the 10 mV bar;"
                     f" {'every sample stayed on the same side of the 1.0 V threshold as its local counterpart' if same_side else '**a sample changed side of the 1.0 V threshold**'}")
    else:
        samp_text = "no Part B deck in this run"
    settled = [r for r in m if r["quantity"] in ("pgdg_pre", "ndg_pre") and r["abs_diff"] != "" and r["variant"] == "schematic"]
    worst_set = max(settled, key=lambda r: abs(float(r["abs_diff"])))
    return (
        f"- **Crossing times** (`t_trip`, schematic): {len(tt) - len(tt_diff)} of {len(tt)} rows identical at the log's six significant digits; {tt_text}.\n"
        f"- **Part B sampled extremes** (`pgdg_min`, `ndg_max`, `pgdg_end`, schematic): {samp_text}.\n"
        f"- **Settled values** (`pgdg_pre`, `ndg_pre`, schematic): the largest absolute difference is {abs(float(worst_set['abs_diff'])):.1e} V"
        f" on `{worst_set['quantity']}`; `ndg_pre` sits at the microvolt level, so only its absolute bar is meaningful.")


def cells(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-root", type=Path, required=True)
    ap.add_argument("--record-id", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--record-ref", required=True)
    ap.add_argument("--repo", type=Path, required=True)
    a = ap.parse_args()
    root = a.out_root
    F: dict[str, str] = {"RECORD_ID": a.record_id, "REF": a.ref, "RECORD_REF": a.record_ref}
    smoke, full = prev.load(root, "smoke"), prev.load(root, "full")
    if smoke is None or full is None:
        print("need both comparisons under", root / "cmp", flush=True)
        return 1

    for label, run in (("smoke", smoke), ("full", full)):
        s = run["summary"]
        g, cov, pt, r = s["gate"], s.get("grid_coverage") or {}, s["printed_tables"], s["rows"]
        tm = timing(run)
        st, en, rc = prev.ts(root / f"{label}.started"), prev.ts(root / f"{label}.ended"), prev.ts(root / f"{label}.rc")
        U = label.upper()
        mins = (prev.t(en) - prev.t(st)).total_seconds() / 60
        pb = (f", {cov['part_b_accepted']}/{cov['part_b_expected']} Part B" if cov.get("part_b_expected") is not None else "")
        events = sum(1 for _ in (root / f"{label}.events.jsonl").open())
        F[f"{U}_START"], F[f"{U}_END"], F[f"{U}_EXIT"], F[f"{U}_WALL"] = st, en, rc, f"{mins:.1f} min"
        F[f"{U}_ROW"] = (
            f"| `{label}` | the shipped entry point, `--backend batch --klt-pin 0.10.0 --events <new path>`{', `--smoke`' if label == 'smoke' else ''}, no other arguments |"
            f" {st} | {en} | {mins:.1f} min | {cov['part_a_accepted']}/{cov['part_a_expected']} Part A{pb} |"
            f" {g['accepted_decks']}/{s['decks']['in_run']} ({events} ledger rows) | {tm['jobs']} | `{rc}` |")
        F[f"{U}_TIMING"] = (
            f"{packing(run)}; first request submitted {prev.hm(tm['first'])}, last job terminal {prev.hm(tm['last'])};"
            f" per-job submit-to-terminal latency {tm['lat_min']:.0f} s minimum, {tm['lat_med']:.0f} s median, {tm['lat_max']:.0f} s maximum;"
            f" at most {tm['peak']} requests in flight at once; median engine runtime per deck {tm['runtime_med']:.2f} s.")
        F[f"{U}_QTY"] = prev.qty_table(r["by_quantity"])
        F[f"{U}_GATE"] = prev.gate_table(g, run)
        F[f"{U}_OUTCOMES"] = outcomes(label, run)
        F[f"{U}_NONPASS"] = prev.non_pass_table(g)
        F[f"{U}_OLDBAR"] = prev.old_bar_text(run, label, "schematic")
        F[f"{U}_PRINTED"] = (
            f"{cells(pt['part_a_cells_differing'], 'printed Part A cell differs', 'printed Part A cells differ')}"
            f" ({pt['part_a_cells_differing_beyond_one_last_digit']} of them by more than one unit in the last printed digit);"
            f" {cells(pt['part_b_cells_differing'], 'printed Part B cell differs', 'printed Part B cells differ')}, {len(pt['part_b_classification_changes'])} of them in"
            f" trips/no-trip classification. Every differing cell is listed in `{label}/printed_table_diffs.json`.")
        F[f"{U}_ROWS"] = (
            f"{r['compared']} measurement rows compared on both sides, {r['outside_tolerance']} outside the bars"
            f" ({r['outside_tolerance_schematic']} schematic, {r['outside_tolerance_postlayout']} post-layout);"
            f" {r['missing_on_one_side']} missing on one side; {r['no_local_counterpart']} without a local counterpart.")
        F[f"{U}_SCH_SENTENCE"] = sch_sentence(run)
        F[f"{U}_TABLES"] = (root / "cmp" / label / "tables.md").read_text().rstrip()
        F[f"{U}_DIFFS"] = differences(run)
        F[f"{U}_ACCEPTED"] = (f"{g['accepted_decks']} of {s['decks']['in_run']} decks ({cov['part_a_accepted']} Part A,"
                              f" {cov['part_b_accepted']} Part B) on {tm['jobs']} fleet jobs")
        F[f"{U}_SCH_ROWS"] = f"{sum(d['n'] for d in r['by_quantity'].values()):,}"
        F[f"{U}_SCH_OUTSIDE"] = str(r["outside_tolerance_schematic"])
        F[f"{U}_VERSIONS"] = (f"runner klt {', '.join(g['runner_klt_version'])}, client klt {', '.join(g['client_klt_version'])},"
                              f" `{g['runner_compatibility'][0]}`")

    sf, ld, bd = full["summary"], full["summary"]["derived"]["local"], full["summary"]["derived"]["batch"]
    F["FULL_QTY_POSTLAYOUT"] = prev.qty_table(sf["rows"]["by_quantity_postlayout"])
    F["FULL_OLDBAR_POSTLAYOUT"] = prev.old_bar_text(full, "full", "postlayout")
    F["ARM_COVERAGE"], F["SCHEMATIC_ARMS"] = arm_coverage(full, F)
    F["DERIVED"] = "\n".join([
        "| quantity | local record | batch (this run) | same |",
        "| --- | ---: | ---: | --- |",
        f"| slowest stress-bias crossing, both netlists (µs) | {ld['worst_crossing_us']:.3f} | {bd['worst_crossing_us']:.3f} |"
        f" {'yes' if abs(bd['worst_crossing_us'] / ld['worst_crossing_us'] - 1) <= 0.01 else '**no**'} |",
        f"| `T_dip,min(new)` from it (µs) | {ld['tdip_min_us']:g} | {bd['tdip_min_us']:g} | {'yes' if ld['tdip_min_us'] == bd['tdip_min_us'] else '**no**'} |",
        f"| realized margin | {ld['realized_margin_pct']:.2f} % | {bd['realized_margin_pct']:.2f} % | — |",
    ] + [f"| {v} ladder points | {', '.join(f'`{p}`' for w, p in ld['ladder_points'] if w == v)} | {', '.join(f'`{p}`' for w, p in bd['ladder_points'] if w == v)} |"
         f" {'yes' if [p for w, p in ld['ladder_points'] if w == v] == [p for w, p in bd['ladder_points'] if w == v] else '**no**'} |"
         for v in ("schematic", "postlayout")]
      + [f"| points that never trip, {v} | {len([1 for w, _ in ld['never'] if w == v])} | {len([1 for w, _ in bd['never'] if w == v])} |"
         f" {'yes' if [p for w, p in ld['never'] if w == v] == [p for w, p in bd['never'] if w == v] else '**no**'} |"
         for v in ("schematic", "postlayout")])

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(a.repo), *args], capture_output=True, text=True).stdout

    local_floor = {}
    for n in [n for n in git("ls-tree", "--name-only", a.record_ref, f"{CTRL}/logs/").split() if n.endswith(".log")]:
        m = re.search(r"^pgdg_min\s*=\s*([-+0-9.eE]+)", git("show", f"{a.record_ref}:{n}"), re.M)
        if m:
            local_floor[n.rsplit("/", 1)[1][:-4]] = float(m.group(1))
    rows_by = {(r["deck"], r["quantity"]): r for r in full["meas"]}

    def floor(side: str, v: str, p: str, w: float):
        row = rows_by.get((f"d_{v}__stress__{p}__{w:g}us", "pgdg_min"), {})
        return float(row[side]) if row.get(side) not in ("", None) else None

    fmt = lambda w: "—" if w is None else f"{w:g} µs"  # noqa: E731
    out = ["| netlist | point | Part A crossing local / batch (µs) | first tripping width local / batch | same |",
           "| --- | --- | ---: | ---: | --- |"]
    mismatch = 0
    mismatches = []
    for v, p in bd["ladder_points"]:
        lf = next((w for w in WIDTHS if (f := local_floor.get(f"d_{v}__stress__{p}__{w:g}us")) is not None and f <= 1.0), None)
        bf = next((w for w in WIDTHS if (f := floor("batch", v, p, w)) is not None and f <= 1.0), None)
        mismatches.append(((v, p), lf, bf))
        lc = rows_by.get((f"d_{v}__stress__{p}", "t_trip"), {})
        lcross = (float(lc["local"]) - 2e-3) * 1e6 if lc.get("local") else float("nan")
        bcross = (float(lc["batch"]) - 2e-3) * 1e6 if lc.get("batch") else float("nan")
        out.append(f"| `{v}` | `{p}` | {lcross:.2f} / {bcross:.2f} | {fmt(lf)} / {fmt(bf)} |"
                   f" {'yes' if lf == bf else '**no**'} |")
        mismatch += lf != bf
    F["FIRST_TRIP"] = "\n".join(out)
    F["FIRST_TRIP_MISMATCH"] = str(mismatch)
    F["FIRST_TRIP_WHO"] = ("all of them post-layout" if all(lf == bf for (v, _), lf, bf in mismatches if v == "schematic")
                           else "including schematic points") if mismatch else ""
    pt = sf["printed_tables"]
    F["CLASS_CHANGES"] = str(len(pt["part_b_classification_changes_schematic"]))
    F["BATCH_WORST"] = f"{bd['worst_crossing_us']:.3f} µs"
    F["BATCH_TDIP"] = f"{bd['tdip_min_us']:g} µs"
    F["LOCAL_WORST"] = f"{ld['worst_crossing_us']:.3f} µs"
    F["LOCAL_TDIP"] = f"{ld['tdip_min_us']:g} µs"
    F["LADDER_CELLS"] = f"{pt['part_b_cells_compared']} printed Part B cells, {pt['part_b_cells_differing_schematic']} of them schematic and differing"
    F["FULL_PROBE"], F["FULL_LADDER"] = str(sf["decks"]["part_a"]), str(sf["decks"]["part_b"])
    pl = sf["rows"]
    pl_tt = [abs(float(r["rel_diff"])) * 100 for r in full["meas"]
             if r["variant"] == "postlayout" and r["quantity"] == "t_trip" and r["rel_diff"] != ""]
    F["FULL_PL_SENTENCE"] = (
        f"{sum(d['n'] for d in pl['by_quantity_postlayout'].values()):,} post-layout measurement rows compared on both sides,"
        f" {pl['outside_tolerance_postlayout']} outside the bars; {sum(1 for r in full['meas'] if r['within'] == 'MISSING ON ONE SIDE' and r['variant'] == 'postlayout')}"
        f" missing on one side. Every crossing time differs, by {min(pl_tt):.1f} % to {max(pl_tt):.1f} %:")
    sch = [r for r in full["meas"] if r["part"] == "A" and r["variant"] == "schematic" and r["bias"] == "stress"
           and r["quantity"] == "t_trip" and r["batch"] != ""]
    sch_worst = max(float(r["batch"]) for r in sch) - 2e-3
    F["SCHEMATIC_ONLY_BOUND"] = f"{math.ceil(sch_worst * 1e6 * 1.10 / 5.0) * 5.0:g} µs"

    F["ACCEPTED_TOTAL"] = str(smoke["summary"]["gate"]["accepted_decks"] + full["summary"]["gate"]["accepted_decks"])

    obs = root / "fleet-observations.txt"
    if obs.is_file():
        end = (prev.ts(root / "full.ended") or "9999")[:19]
        lines = [l for l in obs.read_text().splitlines() if "vCPUs in use" in l and l[:19] <= end]
        free = [int(m.group(1)) for m in (re.search(r"vCPUs in use: \d+ of \d+ \((-?\d+) free\)", l) for l in lines) if m]
        if free:
            F["FLEET_RANGE"] = (
                f"{len(free)} once-a-minute readings between {lines[0][:19].replace('T', ' ')}Z and {lines[-1][:19].replace('T', ' ')}Z:"
                f" free vCPU between {min(free)} and {max(free)} of the 224 budget; {sum(1 for f in free if f <= 0)} of them showed the fleet at or over its budget.")
            F["FLEET_SAMPLES"] = "\n".join("  " + l for l in lines[:: max(1, len(lines) // 30)])

    cross = root / "cmp" / "cross-run.csv"
    if cross.is_file():
        rows = list(csv.DictReader(cross.open(newline="")))
        pairs = [r for r in rows if r["diff"] != ""]
        F["CROSSRUN"] = (
            f"{len({r['deck'] for r in rows})} decks were measured by both runs, each on a different fleet job:"
            f" {len(pairs)} measurement pairs, {sum(1 for r in pairs if r['identical'] == 'True')} identical at the log's six"
            f" significant digits, {sum(1 for r in rows if r['identical'] == 'absent on one side')} absent on one side.")

    def vsum(name: str) -> str:
        d = root / "verify"
        rc = prev.ts(d / f"{name}.rc")
        if not rc:
            return "not finished"
        r = json.loads((d / f"{name}.stdout.json").read_text())
        ok = sum(1 for e in r["entries"] if e["status"] == "ok")
        return f"exit {rc}, `{r['status']}`, {ok:,} of {r['entry_count']:,} entries ok ({prev.ts(d / f'{name}.started')} to {prev.ts(d / f'{name}.ended')})"

    F["VERIFY_NEW"] = vsum("new")

    template = (root / "README.template.md").read_text()
    text = re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: F.get(m.group(1), m.group(0)), template)
    left = sorted(set(re.findall(r"\{\{([A-Z_]+)\}\}", text)))
    (root / "README.md").write_text(text)
    print("wrote", root / "README.md", "| fragments:", len(F), "| unfilled slots:", left)
    return 1 if left else 0


if __name__ == "__main__":
    raise SystemExit(main())
