#!/usr/bin/env python3
"""Fill the #336 evidence README template from the comparison outputs.

    python3 render_readme.py --out-root <scratch> --record-id <id> --ref <sha> \\
        --record-ref <sha> --repo <git repo> --full-state complete|partial|failed|none

Every number in the rendered page comes from the landed comparison tool's
outputs (``cmp/<label>/summary.json``, ``measurements.csv``, ``jobs.csv``),
the run timestamp files, the cross-run CSV and the broker verification logs.
Stdlib only. The prose lives in ``README.template.md``; this script only
stamps the ``{{FRAGMENT}}`` slots and refuses to leave one unfilled.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

QTY = ("pgdg_pre", "ndg_pre", "t_trip", "pgdg_min", "ndg_max", "pgdg_end")
SAMPLED = {"pgdg_min", "ndg_max", "pgdg_end"}
OLD_BAR = 1e-4
WIDTHS = [10.0, 15.0, 20.0, 25.0, 30.0, 35.0, 40.0, 50.0]
CTRL = "sim/por-output-chain-deglitch/control"
QTY_HEAD = ("| quantity | compared | identical at the log's 6 significant digits |"
            " largest abs diff | largest rel diff | outside the bar |\n"
            "| --- | ---: | ---: | ---: | ---: | ---: |")


def ts(path: Path) -> str:
    return path.read_text().strip() if path.is_file() else ""


def hm(iso: str) -> str:
    return f"{iso[11:19]}Z" if iso else "(none)"


def t(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def qty_table(by: dict) -> str:
    out = [QTY_HEAD]
    for n in QTY:
        d = by.get(n)
        if d:
            out.append(f"| `{n}` | {d['n']} | {d['identical_at_print_resolution']} | {d['max_abs']} |"
                       f" {d['max_rel']} | {d['outside']} |")
    return "\n".join(out)


def load(root: Path, label: str) -> dict | None:
    d = root / "cmp" / label
    if not (d / "summary.json").is_file():
        return None

    def rows(name: str) -> list[dict]:
        return list(csv.DictReader((d / name).open(newline=""))) if (d / name).is_file() else []

    return {"summary": json.loads((d / "summary.json").read_text()), "meas": rows("measurements.csv"), "jobs": rows("jobs.csv")}


def part_b_sampled(run: dict, variant: str) -> list[dict]:
    return [r for r in run["meas"] if r["part"] == "B" and r["quantity"] in SAMPLED
            and r["rel_diff"] != "" and r["variant"] == variant]


def old_bar_text(run: dict, label: str, variant: str, list_rows: bool = False) -> str:
    allb = part_b_sampled(run, variant)
    old = sorted((r for r in allb if abs(float(r["rel_diff"])) > OLD_BAR), key=lambda r: -abs(float(r["rel_diff"])))
    landed = sum(1 for r in allb if r["within"] == "NO")
    text = (f"Applying that earlier bar to this record's {label} {variant} rows gives **{len(old)} of {len(allb)}**"
            f" Part B sampled-extreme rows outside it, and **{landed}** outside the landed bar")
    if old:
        w = max(old, key=lambda r: abs(float(r["abs_diff"])))
        text += (f"; the largest absolute move is `{w['deck']}` `{w['quantity']}` {float(w['local']):.7g} V"
                 f" to {float(w['batch']):.7g} V ({w['abs_diff']} V)")
    text += "."
    if list_rows and old:
        text += ("\n\n| deck | quantity | local (V) | batch (V) | abs diff | rel diff |\n| --- | --- | ---: | ---: | ---: | ---: |\n"
                 + "\n".join(f"| `{r['deck']}` | `{r['quantity']}` | {float(r['local']):.7g} | {float(r['batch']):.7g} |"
                             f" {r['abs_diff']} | {r['rel_diff']} |" for r in old))
    return text


def timing(run: dict) -> dict:
    rows = [r for r in run["jobs"] if r["accepted"] == "1" and r["submitted_at"] and r["collected_at"]]
    lat = [(t(r["terminal_at"]) - t(r["submitted_at"])).total_seconds() for r in rows if r["terminal_at"]]
    events = []
    for r in rows:
        events += [(t(r["submitted_at"]), 1), (t(r["collected_at"]), -1)]
    peak = cur = 0
    for _, delta in sorted(events, key=lambda e: (e[0], e[1])):
        cur += delta
        peak = max(peak, cur)
    return {
        "n": len(rows), "jobs": len({r["job_id"] for r in rows}),
        "first": min((r["submitted_at"] for r in rows), default=""),
        "last": max((r["terminal_at"] for r in rows), default=""),
        "lat_min": min(lat) if lat else 0, "lat_med": statistics.median(lat) if lat else 0, "lat_max": max(lat) if lat else 0,
        "peak": peak, "instances": sorted({r["instance_type"] for r in rows}),
        "runtime_med": statistics.median(float(r["corner_runtime_s"]) for r in rows if r["corner_runtime_s"]) if rows else 0,
    }


def gate_table(g: dict, run: dict) -> str:
    def u(k):
        v = g.get(k)
        return ", ".join(v) if isinstance(v, list) else str(v)

    rows = [
        ("client klt", f"`{u('client_klt_version')}`"), ("runner klt", f"`{u('runner_klt_version')}`"),
        ("`runner_compatibility`", f"`{u('runner_compatibility')}`"),
        ("`models_lib_comparison`", f"`{u('models_lib_comparison')}`"),
        ("runner model-library sha256", f"`{g['runner_models_lib_sha256'][0]}`"),
        ("submitting host's model-library sha256", f"`{g['client_models_lib_sha256'][0]}`"),
        ("`pdk_stamp_comparison`", f"`{u('pdk_stamp_comparison')}`"),
        ("PDK (`provenance.pdk.version`)", f"`{u('pdk_version')}`"),
        ("PDK install sha256", f"`{u('pdk_install_sha256')}`"),
        ("runner image (`ami_id`)", f"`{u('ami_id')}`"),
        ("engine (`engine_version`)", f"`{u('engine_version')}`"),
        ("engine binary sha256", f"`{u('engine_binary_sha256')}`"),
        ("backend", f"`{u('backend')}`"),
        ("klt git commit", f"`{u('klt_git_commit')}`"),
        ("KLayout", f"`{u('klayout_version')}`"),
        ("job terminal state", f"`{u('job_states')}`"), ("report status", f"`{u('report_status')}`"),
        ("availability zones", f"`{u('az')}`"),
        ("instance type(s)", ", ".join(f"`{i}`" for i in timing(run)["instances"])),
        ("physical cores per instance", f"`{u('physical_cores')}`"),
        ("distinct fleet jobs", str(g["distinct_jobs"])),
    ]
    return "| field | value |\n| --- | --- |\n" + "\n".join(f"| {a} | {b} |" for a, b in rows)


def accepted_outcomes(label: str, jobs: list[dict]) -> str:
    counts = []
    for field in ("state", "report_status"):
        values = Counter(job[field] for job in jobs if job["accepted"] == "1")
        counts.append(", ".join(f"{n} `{value}`" for value, n in sorted(values.items())))
    return f"| {label} | {counts[0]} | {counts[1]} |"


def non_pass_table(g: dict) -> str:
    rows = g.get("non_pass_corners") or []
    if not rows:
        return "None: every accepted corner is `pass`."
    return ("| deck | corner status | engine exit | error codes | absent measurements | local log also lacks it |\n"
            "| --- | --- | ---: | --- | --- | --- |\n" + "\n".join(
                f"| `{n['deck']}` | {n['corner_status']} | {n['engine_exit_code']} | {', '.join(n['error_codes'])} |"
                f" {', '.join(n['absent_measurements'])} | {n['local_also_lacks']} |" for n in rows))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-root", type=Path, required=True)
    ap.add_argument("--record-id", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--record-ref", required=True)
    ap.add_argument("--repo", type=Path, required=True, help="git repo holding the local record")
    ap.add_argument("--full-state", choices=("complete", "partial", "failed", "none"), required=True)
    a = ap.parse_args()
    root = a.out_root
    F: dict[str, str] = {"RECORD_ID": a.record_id, "REF": a.ref, "RECORD_REF": a.record_ref, "FULL_STATE": a.full_state}

    smoke, full = load(root, "smoke"), load(root, "full")
    if smoke is None:
        print("no smoke comparison under", root / "cmp" / "smoke", flush=True)
        return 1

    for label, run in (("smoke", smoke), ("full", full)):
        if run is None:
            continue
        s = run["summary"]
        g, cov, pt, r = s["gate"], s.get("grid_coverage") or {}, s["printed_tables"], s["rows"]
        tm = timing(run)
        st, en = ts(root / f"{label}.started"), ts(root / f"{label}.ended")
        rc = ts(root / f"{label}.rc")
        U = label.upper()
        F[f"{U}_START"], F[f"{U}_END"], F[f"{U}_EXIT"] = st, en or "(not finished)", rc or "(none)"
        mins = (t(en) - t(st)).total_seconds() / 60 if st and en else 0
        pb = (f", {cov.get('part_b_accepted', '?')}/{cov.get('part_b_expected') or '?'} Part B"
              if cov.get("part_b_expected") is not None else "; Part B not reached")
        F[f"{U}_ROW"] = (
            f"| `{label}` | the shipped entry point{', `--smoke`' if label == 'smoke' else ''}, no other arguments |"
            f" {st} | {en or '(not finished)'} | {mins:.1f} min |"
            f" {cov.get('part_a_accepted', '?')}/{cov.get('part_a_expected', '?')} Part A{pb} |"
            f" {g['accepted_decks']}/{s['decks']['in_run']} | {tm['jobs']} | `{rc or '(none)'}` |")
        F[f"{U}_TIMING"] = (
            f"{tm['n']} accepted decks on {tm['jobs']} distinct fleet jobs; first request submitted {hm(tm['first'])},"
            f" last job terminal {hm(tm['last'])}; per-job submit-to-terminal latency {tm['lat_min']:.0f} s minimum,"
            f" {tm['lat_med']:.0f} s median, {tm['lat_max']:.0f} s maximum; at most {tm['peak']} requests in flight at once;"
            f" median engine runtime {tm['runtime_med']:.2f} s.")
        F[f"{U}_QTY"] = qty_table(r["by_quantity"])
        F[f"{U}_GATE"] = gate_table(g, run)
        F[f"{U}_OUTCOMES"] = accepted_outcomes(label, run["jobs"])
        F[f"{U}_NONPASS"] = non_pass_table(g)
        F[f"{U}_OLDBAR"] = old_bar_text(run, label, "schematic", list_rows=(label == "full"))
        F[f"{U}_PRINTED"] = (
            f"{pt['part_a_cells_differing']} of {pt['part_a_cells_compared']} printed Part A cells differ"
            f" ({pt['part_a_cells_differing_beyond_one_last_digit']} of them by more than one unit in the last printed digit);"
            f" {pt['part_b_cells_differing']} printed Part B cell{'s' if pt['part_b_cells_differing'] != 1 else ''}"
            f" differ{'s' if pt['part_b_cells_differing'] == 1 else ''}, {len(pt['part_b_classification_changes'])} of them in"
            f" trips/no-trip classification. Every differing cell is listed in `{label}/printed_table_diffs.json`.")
        F[f"{U}_ROWS"] = (
            f"{r['compared']} measurement rows compared on both sides, {r['outside_tolerance']} outside the bars"
            f" ({r['outside_tolerance_schematic']} schematic, {r['outside_tolerance_postlayout']} post-layout);"
            f" {r['missing_on_one_side']} missing on one side; {r['no_local_counterpart']} without a local counterpart.")
        F[f"{U}_TABLES"] = (root / "cmp" / label / "tables.md").read_text().rstrip()

    if full is not None:
        sf = full["summary"]
        F["FULL_TABLES"] = (root / "cmp" / "full" / "tables.md").read_text().rstrip()
        F["FULL_QTY_POSTLAYOUT"] = qty_table(sf["rows"]["by_quantity_postlayout"])
        F["FULL_OLDBAR_POSTLAYOUT"] = old_bar_text(full, "full", "postlayout")
        ld, bd = sf["derived"]["local"], sf["derived"]["batch"]
        # per-arm coverage of Part A and the derived quantities of each complete arm
        expected = 81
        out = ["| netlist | bias | Part A decks accepted | complete | slowest crossing over the accepted points, local / batch (µs) | Δ rel | bar (rel ≤ 1 %) |",
               "| --- | --- | ---: | --- | ---: | ---: | --- |"]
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
                out.append(f"| `{v}` | {b} | {n} / {expected} | {'yes' if n == expected else 'no'} |"
                           f" {wl * 1e6:.3f} / {wb * 1e6:.3f} | {rel * 100:+.3f} % | {met} |")
        F["ARM_COVERAGE"] = "\n".join(out)
        acc = {v: len({r["deck"] for r in full["meas"] if r["variant"] == v and r["within"] != "NOT ACCEPTED"})
               for v in ("schematic", "postlayout")}
        F["ARMS_SENTENCE"] = f"{acc['schematic']} schematic decks and {acc['postlayout']} post-layout decks."
        bs = [p for v, p in bd["ladder_points"] if v == "schematic"]
        ls = [p for v, p in ld["ladder_points"] if v == "schematic"]
        F["LADDER_POINTS_SCH"] = ("Batch: " + ", ".join(f"`{p}`" for p in bs) + ". Local record, schematic: "
                                  + ", ".join(f"`{p}`" for p in ls) + f". Same three in the same order: {'yes' if bs == ls else '**no**'}.")

        def git(*args: str) -> str:
            return subprocess.run(["git", "-C", str(a.repo), *args], capture_output=True, text=True).stdout

        local_floor = {}
        for n in [n for n in git("ls-tree", "--name-only", a.record_ref, f"{CTRL}/logs/").split() if n.endswith(".log")]:
            m = re.search(r"^pgdg_min\s*=\s*([-+0-9.eE]+)", git("show", f"{a.record_ref}:{n}"), re.M)
            if m:
                local_floor[n.rsplit("/", 1)[1][:-4]] = float(m.group(1))
        rows_by = {(r["deck"], r["quantity"]): r for r in full["meas"]}
        out = ["| netlist | point | Part A crossing local / batch (µs) | first tripping width local / batch | same |",
               "| --- | --- | ---: | --- | --- |"]
        for c in bd.get("cells", []):
            v, p = c["variant"], c["point"]
            lf = next((w for w in WIDTHS if (f := local_floor.get(f"d_{v}__stress__{p}__{w:g}us")) is not None and f <= 1.0), None)
            lc = rows_by.get((f"d_{v}__stress__{p}", "t_trip"), {})
            lcross = (float(lc["local"]) - 2e-3) * 1e6 if lc.get("local") else float("nan")
            bw = c["first_tripping_width_us"]
            fmt = lambda w: "—" if w is None else f"{w:g} µs"  # noqa: E731
            out.append(f"| `{v}` | `{p}` | {lcross:.2f} / {c['crossing_us']:.2f} | {fmt(lf)} / {fmt(bw)} |"
                       f" {'yes' if lf == bw else '**no**'} |")
        F["FIRST_TRIP"] = "\n".join(out)

    obs = root / "fleet-observations.txt"
    if obs.is_file():
        lines = [l for l in obs.read_text().splitlines() if "vCPUs in use" in l
                 and l[:19] <= (ts(root / "full.ended") or "9999")[:19]]
        free = [int(m.group(1)) for m in (re.search(r"vCPUs in use: \d+ of \d+ \((-?\d+) free\)", l) for l in lines) if m]
        if free:
            F["FLEET_RANGE"] = (
                f"{len(free)} once-a-minute readings between {lines[0][:19].replace('T', ' ')}Z and"
                f" {lines[-1][:19].replace('T', ' ')}Z: free vCPU between {min(free)} and {max(free)} of the 224 budget;"
                f" {sum(1 for f in free if f < 16)} of them admitted no 16-vCPU job at all.")
            F["FLEET_SAMPLES"] = "\n".join("  " + l for l in lines[:: max(1, len(lines) // 45)])
            fs, fe = (ts(root / "full.started") or "9999")[:19], (ts(root / "full.ended") or "0000")[:19]
            win = [(l, f) for l, f in zip(lines, free) if fs <= l[:19] <= fe]
            best = cur = None
            run = 0
            for l, f in win:
                run = run + 1 if f <= 0 else 0
                if run == 1:
                    cur = l[:19]
                if best is None or run > best[0]:
                    best = (run, cur, l[:19])
            zero = sum(1 for _, f in win if f <= 0)
            if win and best and best[0]:
                F["FLEET_FULL_WINDOW"] = (
                    f"Within the full command's own window, {zero} of {len(win)} readings showed the fleet at or over its vCPU budget;"
                    f" the longest unbroken stretch of them ran {best[0]} minutes, {best[1].replace('T', ' ')}Z to {best[2].replace('T', ' ')}Z.")
            else:
                F["FLEET_FULL_WINDOW"] = "No reading inside the full command's window showed the fleet at or over its budget."

    if full is not None:
        F["ACCEPTED_TOTAL"] = str(smoke["summary"]["gate"]["accepted_decks"] + full["summary"]["gate"]["accepted_decks"])
        F["NEVER_STAGED"] = str(324 - full["summary"]["decks"]["in_run"])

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
        rc = ts(d / f"{name}.rc")
        if not rc:
            return "not finished"
        r = json.loads((d / f"{name}.stdout.json").read_text())
        ok = sum(1 for e in r["entries"] if e["status"] == "ok")
        return (f"exit {rc}, `{r['status']}`, {ok} of {r['entry_count']} entries ok"
                f" ({ts(d / f'{name}.started')} to {ts(d / f'{name}.ended')})")

    F["VERIFY_OLD"], F["VERIFY_NEW"] = vsum("old"), vsum("new")
    fp = root / "verify" / "first-pass" / "old-without-rc.stdout.json"
    if fp.is_file():
        import os
        d1 = json.loads(fp.read_text())
        ended1 = datetime.fromtimestamp(os.path.getmtime(fp), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        F["VERIFY_OLD_FIRST"] = (f"`{d1['status']}`, {sum(1 for e in d1['entries'] if e['status'] == 'ok')} of {d1['entry_count']} objects ok,"
                                 f" {ts(root / 'verify' / 'first-pass' / 'old-without-rc.started')} to {ended1}, launched without exit-code capture")

    template = (root / "README.template.md").read_text()
    text = re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: F.get(m.group(1), m.group(0)), template)
    left = sorted(set(re.findall(r"\{\{([A-Z_]+)\}\}", text)))
    (root / "README.md").write_text(text)
    print("wrote", root / "README.md", "| fragments:", len(F), "| unfilled slots:", left)
    return 1 if left else 0


if __name__ == "__main__":
    raise SystemExit(main())
