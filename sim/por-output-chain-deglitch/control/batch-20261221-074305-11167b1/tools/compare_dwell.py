#!/usr/bin/env python3
"""Compare a batch-fleet run of the dwell sweep with the committed local record.

    python3 compare_dwell.py --repo <git repo> --ref <commit> --run-dir <disposable checkout> \\
        --label <smoke|full> --events <events.jsonl> ... --out <dir>

Reads the local record straight from git at ``--ref`` (never from the run
directory, whose ``logs/`` starts as a copy of it) and the batch run from the
run directory's staged reports and the original corner logs accepted by the collector. Re-derives
the control's derived quantities for both sides with the sweep module's own
constants and rule, evaluates the bars fixed in ``tolerances.md``, and writes
``measurements.csv``, ``jobs.csv``, ``decks.csv``, ``tables.md`` and
``summary.json`` into ``--out``. Stdlib only.
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from dwell_evidence import (
    NAME_RE, collect_evidence, grid_coverage, ranked_points, read_events, sweep_points, verified_table,
)

TOL = {
    "settled_abs_v": 1e-3,       # pgdg_pre, ndg_pre, Part A extremes
    "partb_abs_v": 1e-2,         # Part B sampled extremes: the table cell resolution
    "crossing_rel": 1e-2,        # t_trip crossing time
}
MEASURES = ["pgdg_pre", "ndg_pre", "t_trip", "pgdg_min", "ndg_max", "pgdg_end"]
SAMPLED_EXTREMES = {"pgdg_min", "ndg_max", "pgdg_end"}
CTRL = "sim/por-output-chain-deglitch/control"
PDK_LINE = re.compile(r'"[^"]*/gf180mcuD/')


def git(repo: Path, *args) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalise(deck: str) -> str:
    out = []
    for line in deck.splitlines():
        if line.startswith("* pdk="):
            continue
        out.append(PDK_LINE.sub('"<PDK>/', line))
    return "\n".join(out)


def deck_identity(local: str | None, batch_text: str) -> str:
    if local is None:
        return "no local deck"
    if local == batch_text:
        return "identical"
    if normalise(local) == normalise(batch_text):
        return "identical modulo PDK install path and PDK version header"
    return f"differs ({sum(a != b for a, b in zip(local.splitlines(), batch_text.splitlines()))} lines)"


def parse_name(name: str):
    m = NAME_RE.match(name)
    if not m:
        raise SystemExit(f"unrecognised deck name {name}")
    d = m.groupdict()
    d["part"] = "B" if d["width"] else "A"
    d["width_us"] = float(d["width"]) if d["width"] else None
    return d


def remote(report: dict) -> dict:
    env = report.get("environment") or {}
    rem = env.get("remote") or {}
    we = rem.get("worker_environment") or {}
    prov = report.get("provenance") or {}
    pdk = prov.get("pdk") or {}
    inst = pdk.get("install") or {}
    closure = {e.get("path", "").split("/")[-1]: e.get("sha256") for e in env.get("netlist_closure") or []}
    corners = report.get("corners") or []
    return {
        "job_id": rem.get("job_id"), "state": rem.get("state"), "lifecycle": rem.get("lifecycle"),
        "runner_klt_version": rem.get("runner_klt_version"),
        "client_klt_version": rem.get("client_klt_version"),
        "runner_compatibility": rem.get("runner_compatibility"),
        "models_lib_comparison": (rem.get("models_lib_comparison") or {}).get("status"),
        "runner_models_lib_sha256": rem.get("runner_models_lib_sha256"),
        "client_models_lib_sha256": env.get("models_lib_sha256"),
        "pdk_stamp_comparison": (we.get("pdk_stamp_comparison") or {}).get("status"),
        "pdk_stamp_sha256": (we.get("pdk") or {}).get("stamp_sha256"),
        "engine_version": env.get("engine_version"),
        "engine_binary_sha256": (env.get("engine_build") or {}).get("binary_sha256"),
        "backend": (env.get("backend") or {}).get("resolved"),
        "ami_id": rem.get("ami_id"), "instance_type": rem.get("instance_type"),
        "az": rem.get("availability_zone"), "region": rem.get("region"),
        "physical_cores": rem.get("physical_cores"),
        "submitted_at": rem.get("client_submitted_at"), "launched_at": rem.get("client_launched_at"),
        "terminal_at": rem.get("client_status_terminal_at"), "collected_at": rem.get("client_collected_at"),
        "elapsed_s": rem.get("elapsed_seconds"),
        "report_status": report.get("status"), "passed": report.get("passed"),
        "failed": report.get("failed"), "errored": report.get("errored"),
        "klt_version": prov.get("klt_version"), "klt_git_commit": prov.get("klt_git_commit"),
        "klayout_version": prov.get("klayout_version"),
        "pdk_version": pdk.get("version"), "pdk_install_version": inst.get("version"),
        "pdk_install_sha256": inst.get("sha256"),
        "closure": closure,
        "corner_count": len(corners),
    }


def voltage_within_tolerance(part: str, quantity: str, local: float, batch: float,
                             trip_v: float) -> bool:
    if part == "B" and quantity in SAMPLED_EXTREMES:
        return (abs(batch - local) <= TOL["partb_abs_v"]
                and (local <= trip_v) == (batch <= trip_v))
    return abs(batch - local) <= TOL["settled_abs_v"]


def submission_history(events: list[dict], job_id: str | None) -> dict:
    """Count distinct fleet jobs with a recorded submission outcome for this deck."""
    submissions = set()
    failures = []
    validations = 0
    how = ""
    for row in events:
        kind = row["event"]
        job = row.get("job")
        if kind in ("reuse", "retained-rejected"):
            validations += 1
        if job and job == job_id and kind in ("reuse", "accepted"):
            how = "reuse" if kind == "reuse" else "submitted"
        if kind == "accepted" and job:
            submissions.add(job)
        elif kind in ("retry", "submit-failed", "failed", "fatal") and "attempt" in row:
            message = row.get("message", "")
            if "not submitted" in message or message.startswith("halted:"):
                continue
            match = re.search(r"\bklt-sim-[0-9a-f]{12}\b", message)
            if job or match:
                submissions.add(job or match.group())
                failures.append(message[:200])
    return {"attempts": len(submissions) or "", "local_revalidations": validations,
            "how": how, "retry_messages": " || ".join(failures)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--record-ref", default=None, help="commit the local record was minted at")
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--events", type=Path, action="append", default=[])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--run-start", default=None, help="ISO timestamp the run started")
    args = ap.parse_args()

    sys.path.insert(0, str(args.run_dir / "sim"))
    sys.path.insert(0, str(args.run_dir / CTRL))
    import run_dwell_sweep as sweep  # noqa: E402
    from harness import runner  # noqa: E402

    ctrl = args.run_dir / CTRL
    args.out.mkdir(parents=True, exist_ok=True)

    # ---- local record, straight from git -------------------------------------
    record_paths = [CTRL, "design/netlist/por_output_chain.spice",
                    "layout/postlayout/por_output_chain.spice",
                    "sim/por-output-chain-deglitch/testbench/tb.json"]
    tmp = tempfile.mkdtemp(prefix="dwell-local-")
    subprocess.run(["tar", "-x", "-C", tmp], input=git(args.repo, "archive", args.ref, *record_paths),
                   check=True)
    local_root = Path(tmp)
    local_ctrl = local_root / CTRL
    local_results_text = (local_ctrl / "dwell_results.md").read_text()

    inputs = []
    record_ref = args.record_ref or args.ref
    for label, rel in [
        ("control/dwell_sweep.spice", f"{CTRL}/dwell_sweep.spice"),
        ("testbench/tb.json", "sim/por-output-chain-deglitch/testbench/tb.json"),
        ("design/netlist/por_output_chain.spice", "design/netlist/por_output_chain.spice"),
        ("layout/postlayout/por_output_chain.spice", "layout/postlayout/por_output_chain.spice"),
        ("control/decks/dut_schematic.spice (run copy)", f"{CTRL}/decks/dut_schematic.spice"),
        ("control/decks/dut_postlayout.spice (run copy)", f"{CTRL}/decks/dut_postlayout.spice"),
    ]:
        now_sha = sha256(git(args.repo, "show", f"{args.ref}:{rel}"))
        then_sha = sha256(git(args.repo, "show", f"{record_ref}:{rel}"))
        inputs.append({"file": label, "path": rel, "sha256_at_ref": now_sha, "sha256_at_record": then_sha,
                       "same": now_sha == then_sha})

    # ---- events ---------------------------------------------------------------
    events = read_events(args.events)

    # ---- batch decks ----------------------------------------------------------
    batch: dict[str, dict] = {}
    for name, evidence in collect_evidence(ctrl, events if args.events else None).items():
        info = parse_name(name)
        log = evidence.raw_log
        info["accepted"] = log is not None
        info["report"] = evidence.report
        info["corner"] = evidence.corner
        info["request_dir"] = evidence.request_dir
        info["meas"] = runner.parse_bare_measurements(log.read_text(errors="replace")) if log else {}
        info["log_bytes"] = log.stat().st_size if log else 0
        deck = ctrl / "decks" / f"{name}.spice"
        info["deck_text"] = deck.read_text() if deck.is_file() else None
        info["events"] = events.get(name, [])
        batch[name] = info

    local_probe: dict[str, dict] = {}
    local_ladder: dict[str, dict] = {}
    for log in sorted((local_ctrl / "logs").glob("d_*.log")):
        info = parse_name(log.stem)
        (local_ladder if info["part"] == "B" else local_probe)[log.stem] = runner.parse_bare_measurements(log.read_text())

    # ---- per-deck rows --------------------------------------------------------
    meas_rows, job_rows, deck_rows = [], [], []
    for name, info in sorted(batch.items()):
        rem = remote(info["report"]) if info["report"] else {}
        ev = info["events"]
        job_rows.append({
            "label": args.label, "deck": name, "part": info["part"], "variant": info["variant"],
            "bias": info["bias"], "point": info["point"], "width_us": info["width_us"] or "",
            "accepted": int(info["accepted"]),
            "request_dir": info.get("request_dir", ""), "corner_status": (info["corner"] or {}).get("status"),
            "corner_runtime_s": (info["corner"] or {}).get("runtime_s"),
            "corner_engine_exit_code": (info["corner"] or {}).get("engine_exit_code"),
            **rem,
            **submission_history(ev, rem.get("job_id")),
            "log_bytes": info["log_bytes"],
        })
        local_deck = local_ctrl / "decks" / f"{name}.spice"
        local_text = local_deck.read_text() if local_deck.is_file() else None
        ident = deck_identity(local_text, info["deck_text"]) if info["deck_text"] else "no batch deck"
        deck_rows.append({"label": args.label, "deck": name, "variant": info["variant"], "part": info["part"],
                          "identity": ident,
                          "batch_deck_sha256": sha256(info["deck_text"].encode()) if info["deck_text"] else "",
                          "local_deck_sha256": sha256(local_text.encode()) if local_text is not None else ""})
        local_meas = (local_probe | local_ladder).get(name)
        if not info["accepted"]:
            meas_rows.append({"label": args.label, "deck": name, "part": info["part"], "variant": info["variant"],
                              "bias": info["bias"], "point": info["point"], "width_us": info["width_us"] or "",
                              "quantity": "", "local": "", "batch": "", "abs_diff": "", "rel_diff": "",
                              "within": "NOT ACCEPTED", "note": ""})
            continue
        if local_meas is None:
            for q in MEASURES:
                meas_rows.append({"label": args.label, "deck": name, "part": info["part"], "variant": info["variant"],
                                  "bias": info["bias"], "point": info["point"], "width_us": info["width_us"] or "",
                                  "quantity": q, "local": "", "batch": info["meas"].get(q, ""),
                                  "abs_diff": "", "rel_diff": "", "within": "NO LOCAL COUNTERPART",
                                  "note": "the local record has no deck of this name" if info["part"] == "B" else ""})
            continue
        for q in MEASURES:
            a, b = local_meas.get(q), info["meas"].get(q)
            row = {"label": args.label, "deck": name, "part": info["part"], "variant": info["variant"],
                   "bias": info["bias"], "point": info["point"], "width_us": info["width_us"] or "",
                   "quantity": q, "local": "" if a is None else repr(a), "batch": "" if b is None else repr(b),
                   "abs_diff": "", "rel_diff": "", "within": "", "note": ""}
            if a is None and b is None:
                row["within"], row["note"] = "yes", "absent on both sides"
                meas_rows.append(row)
                continue
            if a is None or b is None:
                row["within"] = "MISSING ON ONE SIDE"
                row["note"] = "local" if a is None else "batch"
                meas_rows.append(row)
                continue
            if q == "t_trip":
                la, lb = a - sweep.T_DIP_S, b - sweep.T_DIP_S
                diff, rel = lb - la, (lb - la) / la
                row["abs_diff"], row["rel_diff"] = f"{diff:.3e}", f"{rel:.3e}"
                row["within"] = "yes" if abs(rel) <= TOL["crossing_rel"] else "NO"
            else:
                diff = b - a
                rel = diff / a if a else float("nan")
                row["abs_diff"], row["rel_diff"] = f"{diff:.3e}", f"{rel:.3e}"
                ok = voltage_within_tolerance(info["part"], q, a, b, sweep.TRIP_V)
                row["within"] = "yes" if ok else "NO"
            meas_rows.append(row)

    def write_csv(name: str, rows: list[dict]) -> None:
        if not rows:
            return
        keys: list[str] = []
        for r in rows:
            keys += [k for k in r if k not in keys]
        with open(args.out / name, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys)
            w.writeheader()
            for r in rows:
                w.writerow({k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in r.items()})

    write_csv("measurements.csv", meas_rows)
    write_csv("jobs.csv", job_rows)
    write_csv("decks.csv", deck_rows)

    # ---- derived quantities, both sides --------------------------------------
    def derive(probe: dict, ladder: dict, points: list[str]) -> dict:
        def cross(v, b, p):
            t = probe.get(f"d_{v}__{b}__{p}", {}).get("t_trip")
            return None if t is None else (t - sweep.T_DIP_S) * 1e6
        worst, never, ranked, cells, ladder_pts = 0.0, [], {}, [], []
        for v, _ in sweep.VARIANTS:
            if not any(k.startswith(f"d_{v}__") for k in probe):
                continue  # a variant this run did not request (the smoke is schematic only)
            ok = ranked_points(sweep, v, points, probe)
            never += [(v, p) for p in points if f"d_{v}__{sweep.PIN_BIAS}__{p}" in probe and p not in ok]
            ranked[v] = ok
            ladder_pts += [(v, p) for p in ranked[v][:sweep.LADDER_POINTS_PER_VARIANT]]
            worst = max([worst] + [cross(v, sweep.PIN_BIAS, p) for p in ok])
        for v, p in ladder_pts:
            floors = {}
            for w in sweep.LADDER_WIDTHS_US:
                m = ladder.get(f"d_{v}__{sweep.PIN_BIAS}__{p}__{w:g}us", {})
                f = m.get("pgdg_min")
                floors[w] = None if f is None else ("trips" if f <= sweep.TRIP_V else "no-trip", f)
            first = next((w for w in sweep.LADDER_WIDTHS_US if floors[w] and floors[w][0] == "trips"), None)
            cells.append({"variant": v, "point": p, "crossing_us": cross(v, sweep.PIN_BIAS, p), "cells": floors,
                          "first_tripping_width_us": first})
        return {"probe_decks": len(probe), "ladder_decks": len(ladder), "worst_crossing_us": worst,
                "tdip_min_us": sweep.pin_tdip_us(worst) if probe else None,
                "realized_margin_pct": (sweep.pin_tdip_us(worst) / worst - 1) * 100 if worst else None,
                "never": never, "ranked": ranked, "ladder_points": ladder_pts, "cells": cells,
                "crossing": cross}

    points = sweep_points(sweep)
    b_probe = {n: i["meas"] for n, i in batch.items() if i["accepted"] and i["part"] == "A"}
    b_ladder = {n: i["meas"] for n, i in batch.items() if i["accepted"] and i["part"] == "B"}
    b_pts = sorted({i["point"] for i in batch.values() if i["part"] == "A"}, key=points.index)
    batch_d = derive(b_probe, b_ladder, b_pts)
    local_d = derive(local_probe, local_ladder, points)

    # ---- printed-table comparison ---------------------------------------------
    def md_rows(text: str, header_first_cell: str):
        """(header cells after the first, {row key: cells after the first}) of the
        markdown table whose header starts with ``header_first_cell``."""
        rows, headers, capture = {}, [], False
        for line in text.splitlines():
            if line.startswith("| " + header_first_cell):
                capture, headers = True, [c.strip() for c in line.strip().strip("|").split("|")][1:]
                continue
            if capture:
                if not line.startswith("|"):
                    if rows:
                        break
                    continue
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if all(set(c) <= set("-: ") for c in cells):
                    continue
                if headers[:1] == ["point"]:      # Part B: one row per netlist AND point
                    rows[f"{cells[0].strip('`')}|{cells[1].strip('`')}"] = cells[2:]
                else:
                    rows[cells[0].strip("`")] = cells[1:]
        return headers, rows

    accepted_all = bool(batch) and all(i["accepted"] for i in batch.values())
    results_file = ctrl / "dwell_results.md"
    coverage = grid_coverage(sweep, args.label, points, b_probe, b_ladder)
    batch_results = None
    if accepted_all and coverage and coverage["complete"] and results_file.is_file():
        # write_results runs after the last accepted corner. Its inherited
        # baseline predates the run, even when no start event was recorded.
        earliest = max(Path(i["corner"]["artifacts"]["log"]).stat().st_mtime for i in batch.values())
        if args.run_start:
            start = datetime.fromisoformat(args.run_start.replace("Z", "+00:00"))
            earliest = max(earliest, (start if start.tzinfo else start.replace(tzinfo=timezone.utc)).timestamp())
        batch_results = verified_table(results_file, earliest, sweep, args.label, points, b_probe, b_ladder)
    batch_results_text = batch_results.decode() if batch_results else ""
    ha, la = md_rows(local_results_text, "point")
    hb, ba = md_rows(batch_results_text, "point")
    pa_diffs = []
    for p, cells in ba.items():
        local_cells = la.get(p)
        if local_cells is None:
            pa_diffs.append({"point": p, "column": "", "local": "", "batch": " | ".join(cells),
                             "note": "no local row", "within_one_last_digit": None})
            continue
        for h in hb:
            if h not in ha:
                continue
            lv, bv = local_cells[ha.index(h)], cells[hb.index(h)]
            if lv != bv:
                nums = re.findall(r"[-+]?\d+(?:\.\d+)?", lv), re.findall(r"[-+]?\d+(?:\.\d+)?", bv)
                last_digit = (abs(float(nums[0][0]) - float(nums[1][0])) <= 0.0100001
                              if nums[0] and nums[1] and len(nums[0]) == len(nums[1]) else None)
                pa_diffs.append({"point": p, "column": h, "local": lv, "batch": bv,
                                 "within_one_last_digit": last_digit})
    hlb, lb = md_rows(local_results_text, "variant | point | Part A crossing")
    hbb, bb = md_rows(batch_results_text, "variant | point | Part A crossing")
    width_cols = [h for h in hbb[1:] if h.endswith("µs")]
    pb_diffs, class_diffs, pb_compared = [], [], 0
    for row_key, cells in bb.items():
        lv = lb.get(row_key)
        if lv is None:
            pb_diffs.append({"row": row_key.replace("|", " / "), "width": "", "local": "",
                             "batch": " | ".join(cells[1:]), "same_classification": None,
                             "note": "no local ladder row for this netlist/point"})
            continue
        for h in width_cols:
            ci = hbb.index(h) - 1
            li = hlb.index(h) - 1
            lc, bc = lv[li], cells[ci]
            pb_compared += 1
            if lc != bc:
                same_class = lc.startswith("**trips") == bc.startswith("**trips")
                pb_diffs.append({"row": row_key.replace("|", " / "), "width": h, "local": lc,
                                 "batch": bc, "same_classification": same_class})
                if not same_class:
                    class_diffs.append((row_key, h))
    pa_compared = 0
    for p, cells in ba.items():
        if la.get(p) is not None:
            pa_compared += sum(1 for h in hb if h in ha)

    # ---- gate consistency over every accepted report -------------------------
    remotes = [remote(i["report"]) for i in batch.values() if i["accepted"]]
    def uniq(field): return sorted({str(r[field]) for r in remotes})
    gate = {
        "accepted_decks": sum(1 for i in batch.values() if i["accepted"]),
        "decks_in_run": len(batch),
        "runner_klt_version": uniq("runner_klt_version"), "client_klt_version": uniq("client_klt_version"),
        "runner_compatibility": uniq("runner_compatibility"),
        "models_lib_comparison": uniq("models_lib_comparison"),
        "pdk_stamp_comparison": uniq("pdk_stamp_comparison"),
        "runner_models_lib_sha256": uniq("runner_models_lib_sha256"),
        "client_models_lib_sha256": uniq("client_models_lib_sha256"),
        "engine_version": uniq("engine_version"), "engine_binary_sha256": uniq("engine_binary_sha256"),
        "backend": uniq("backend"), "ami_id": uniq("ami_id"), "instance_type": uniq("instance_type"),
        "physical_cores": uniq("physical_cores"), "lifecycle": uniq("lifecycle"),
        "az": uniq("az"), "pdk_version": uniq("pdk_version"),
        "pdk_install_version": uniq("pdk_install_version"),
        "pdk_install_sha256": uniq("pdk_install_sha256"),
        "klt_version": uniq("klt_version"), "klt_git_commit": uniq("klt_git_commit"),
        "klayout_version": uniq("klayout_version"),
        "report_status": uniq("report_status"), "job_states": uniq("state"),
        "distinct_jobs": len({r["job_id"] for r in remotes}),
        "closure": {k: sorted({str(r["closure"].get(k)) for r in remotes}) for k in ("dwell_sweep.spice", "dut_schematic.spice", "dut_postlayout.spice")},
    }
    non_pass = []
    for name, i in sorted(batch.items()):
        c = i.get("corner")
        if i["accepted"] and c is not None and c.get("status") != "pass":
            errs = sorted({str(d.get("code")) for d in c.get("diagnostics") or [] if d.get("severity") == "error"})
            absent = sorted(q for q in MEASURES if q not in i["meas"])
            local_meas = (local_probe | local_ladder).get(name) or {}
            non_pass.append({"deck": name, "corner_status": c.get("status"),
                             "engine_exit_code": c.get("engine_exit_code"),
                             "error_codes": errs, "absent_measurements": absent,
                             "local_also_lacks": all(q not in local_meas for q in absent) if local_meas else None})
    gate["corner_status"] = dict(sorted(Counter(str((i.get("corner") or {}).get("status")) for i in batch.values() if i["accepted"]).items()))
    gate["non_pass_corners"] = non_pass
    gate["non_pass_corners_are_only_unreached_measurements"] = all(
        n["error_codes"] == ["measurement"] for n in non_pass)
    gate["non_pass_corners_absent_on_both_sides"] = all(n["local_also_lacks"] for n in non_pass if n["local_also_lacks"] is not None)
    gate["klt_report_status_note"] = ("klt marks a corner 'error' and the job 'failed' (exit 4) when a .meas "
                                      "target is never reached inside its window (diagnostic code 'measurement'); "
                                      "the harness accepts such a corner with that measurement listed as absent, "
                                      "which is the control's own contract for 'never happened'")
    gate["enforced_match_ok"] = (
        gate["runner_klt_version"] == gate["client_klt_version"] == ["0.10.0"]
        and gate["runner_compatibility"] == ["match"] and gate["models_lib_comparison"] == ["match"]
        and gate["pdk_stamp_comparison"] == ["match"] and gate["backend"] == ["batch"]
        and gate["runner_models_lib_sha256"] == gate["client_models_lib_sha256"]
        and all(r["job_id"] for r in remotes))

    within = [r for r in meas_rows if r["within"] in ("yes", "NO")]

    def stats(select) -> dict:
        out = {}
        for q in MEASURES:
            rows = [r for r in within if r["quantity"] == q and r["abs_diff"] != "" and select(r)]
            if not rows:
                continue
            out[q] = {
                "n": len(rows),
                "outside": sum(1 for r in rows if r["within"] == "NO"),
                "max_abs": max(rows, key=lambda r: abs(float(r["abs_diff"])))["abs_diff"],
                "max_rel": max(rows, key=lambda r: abs(float(r["rel_diff"])))["rel_diff"],
                "identical_at_print_resolution": sum(1 for r in rows if float(r["abs_diff"]) == 0.0),
            }
        return out

    def outside(select) -> int:
        return sum(1 for r in within if r["within"] == "NO" and select(r))

    # The schematic arm is the one equivalence is claimed for; the post-layout
    # DUT changed after the record (#324), so its rows are reported, not judged.
    schematic = lambda r: r["variant"] == "schematic"  # noqa: E731
    postlayout = lambda r: r["variant"] == "postlayout"  # noqa: E731
    summary = {
        "label": args.label, "ref": args.ref, "record_ref": record_ref,
        "tolerances": TOL, "gate": gate, "inputs": inputs, "grid_coverage": coverage,
        "decks": {"in_run": len(batch), "accepted": gate["accepted_decks"],
                  "part_a": sum(1 for i in batch.values() if i["part"] == "A"),
                  "part_b": sum(1 for i in batch.values() if i["part"] == "B"),
                  "identity": {k: sum(1 for d in deck_rows if d["identity"] == k)
                               for k in sorted({d["identity"] for d in deck_rows})}},
        "rows": {"compared": len(within), "outside_tolerance": outside(lambda r: True),
                 "outside_tolerance_schematic": outside(schematic),
                 "outside_tolerance_postlayout": outside(postlayout),
                 "missing_on_one_side": sum(1 for r in meas_rows if r["within"] == "MISSING ON ONE SIDE"),
                 "no_local_counterpart": sum(1 for r in meas_rows if r["within"] == "NO LOCAL COUNTERPART"),
                 "not_accepted": sum(1 for r in meas_rows if r["within"] == "NOT ACCEPTED"),
                 "by_quantity": stats(schematic), "by_quantity_postlayout": stats(postlayout)},
        "derived": {"local": {"worst_crossing_us": local_d["worst_crossing_us"], "tdip_min_us": local_d["tdip_min_us"],
                              "realized_margin_pct": local_d["realized_margin_pct"], "never": local_d["never"],
                              "ladder_points": [list(x) for x in local_d["ladder_points"]],
                              "probe_decks": local_d["probe_decks"], "ladder_decks": local_d["ladder_decks"]},
                    "batch": {"worst_crossing_us": batch_d["worst_crossing_us"], "tdip_min_us": batch_d["tdip_min_us"],
                              "realized_margin_pct": batch_d["realized_margin_pct"], "never": batch_d["never"],
                              "ladder_points": [list(x) for x in batch_d["ladder_points"]],
                              "probe_decks": batch_d["probe_decks"], "ladder_decks": batch_d["ladder_decks"],
                              "points": b_pts}},
        "printed_tables": {"verified": batch_results is not None,
                           "source_sha256": sha256(batch_results) if batch_results else None,
                           "part_a_cells_compared": pa_compared, "part_b_cells_compared": pb_compared,
                           "part_a_cells_differing_schematic": sum(1 for x in pa_diffs if "`schematic`" in str(x.get("column"))),
                           "part_a_cells_differing_postlayout": sum(1 for x in pa_diffs if "`schematic`" not in str(x.get("column"))),
                           "part_b_cells_differing_schematic": sum(1 for x in pb_diffs if str(x.get("row", "")).startswith("schematic")),
                           "part_b_classification_changes_schematic": [c for c in class_diffs if str(c[0]).startswith("schematic")],
                           "part_b_classification_changes_postlayout": [c for c in class_diffs if not str(c[0]).startswith("schematic")],
                           "part_a_cells_differing_beyond_one_last_digit_schematic": sum(1 for d in pa_diffs if d["within_one_last_digit"] is False and "`schematic`" in str(d.get("column"))),
                           "missing_on_one_side_schematic": sum(1 for r in meas_rows if r["within"] == "MISSING ON ONE SIDE" and r["variant"] == "schematic"),
                           "part_a_cells_differing": len(pa_diffs),
                           "part_a_cells_differing_beyond_one_last_digit": sum(1 for d in pa_diffs if d["within_one_last_digit"] is False),
                           "part_b_cells_differing": len(pb_diffs),
                           "part_b_classification_changes": class_diffs},
        "events": {k: sum(1 for v in events.values() for e in v if e.get("event") == k)
                   for k in ("accepted", "reuse", "retry", "submit-failed", "failed", "fatal", "retained-rejected")},
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True, default=str) + "\n")
    (args.out / "printed_table_diffs.json").write_text(json.dumps({"part_a": pa_diffs, "part_b": pb_diffs}, indent=1, default=str) + "\n")

    # ---- tables.md: the full grid, both sides, schematic claimed only ---------
    L = []
    L.append(f"### Part A — crossing time at the stress bias (µs), local record vs batch (`{args.label}`)\n")
    L.append("| point | schematic local | schematic batch | Δ rel | postlayout local | postlayout batch | Δ rel |")
    L.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for p in b_pts:
        cells = []
        for v in ("schematic", "postlayout"):
            a, b = local_d["crossing"](v, sweep.PIN_BIAS, p), batch_d["crossing"](v, sweep.PIN_BIAS, p)
            cells += ["—" if a is None else f"{a:.2f}", "—" if b is None else f"{b:.2f}",
                      "—" if a is None or b is None else f"{(b - a) / a * 100:+.3f}%"]
        L.append(f"| `{p}` | " + " | ".join(cells) + " |")
    L.append("")
    L.append("### Part A — crossing time at the nominal bias (µs)\n")
    L.append("| point | schematic local | schematic batch | Δ rel | postlayout local | postlayout batch | Δ rel |")
    L.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for p in b_pts:
        cells = []
        for v in ("schematic", "postlayout"):
            a, b = local_d["crossing"](v, "nominal", p), batch_d["crossing"](v, "nominal", p)
            cells += ["—" if a is None else f"{a:.2f}", "—" if b is None else f"{b:.2f}",
                      "—" if a is None or b is None else f"{(b - a) / a * 100:+.3f}%"]
        L.append(f"| `{p}` | " + " | ".join(cells) + " |")
    L.append("")
    L.append("### Part B — finite-width ladder at the stress bias (`trips` = `PGDG` reaches 1.0 V inside the dip)\n")
    L.append("| netlist | point | Part A crossing local / batch (µs) | " + " | ".join(f"{w:g} µs" for w in sweep.LADDER_WIDTHS_US) + " |")
    L.append("| --- | --- | ---: |" + " ---: |" * len(sweep.LADDER_WIDTHS_US))
    for c in batch_d["cells"]:
        v, p = c["variant"], c["point"]
        la = local_d["crossing"](v, sweep.PIN_BIAS, p)
        row = []
        for w in sweep.LADDER_WIDTHS_US:
            b = c["cells"][w]
            lm = local_ladder.get(f"d_{v}__{sweep.PIN_BIAS}__{p}__{w:g}us", {})
            lf = lm.get("pgdg_min")
            ltxt = "—" if lf is None else (f"**trips** ({lf:.2f} V)" if lf <= sweep.TRIP_V else f"{lf:.2f} V")
            btxt = "—" if b is None else (f"**trips** ({b[1]:.2f} V)" if b[0] == "trips" else f"{b[1]:.2f} V")
            flag = "" if (lf is None or b is None) else ("" if (lf <= sweep.TRIP_V) == (b[0] == "trips") else " ⚠")
            row.append(f"{ltxt} / {btxt}{flag}")
        L.append(f"| `{v}` | `{p}` | " + ("—" if la is None else f"{la:.2f}") + f" / {c['crossing_us']:.2f} | " + " | ".join(row) + " |")
    L.append("")
    (args.out / "tables.md").write_text("\n".join(L) + "\n")
    print(json.dumps({k: summary[k] for k in ("decks", "rows", "derived", "printed_tables", "events")}, indent=1, default=str)[:6000])
    print("gate:", json.dumps({k: gate[k] for k in ("enforced_match_ok", "runner_klt_version", "client_klt_version", "runner_compatibility", "models_lib_comparison", "pdk_stamp_comparison", "engine_version", "ami_id", "instance_type", "distinct_jobs", "report_status", "job_states")}, default=str))
    if coverage and not coverage["complete"]:
        print(f"{args.label}: incomplete grid coverage "
              f"(Part A {coverage['part_a_accepted']}/{coverage['part_a_expected']}, "
              f"Part B {coverage['part_b_accepted']} accepted)", file=sys.stderr)
        return 1
    if coverage and not batch_results:
        print(f"{args.label}: no results table verified for this run", file=sys.stderr)
        return 1
    return 0 if accepted_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
