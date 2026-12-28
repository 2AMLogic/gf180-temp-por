#!/usr/bin/env python3
"""Rebuild the #324 dwell table from its published fleet evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

RUN = Path(__file__).resolve().parent
CONTROL = RUN.parent
sys.path.insert(0, str(CONTROL))
import run_dwell_sweep as sweep

from harness import corners, evidence_store, klt_batch, runner

EXPERIMENT = "por-output-chain-deglitch-dwell"
RUN_ID = "20261228-054449-2c110134"
LEDGERS = ("full.events.jsonl", "resume.events.jsonl", "resume-2.events.jsonl")


def accepted_jobs():
    """A failure can be retried. Each deck must end with one acceptance."""
    last = {}
    for ledger in LEDGERS:
        for line in (RUN / ledger).read_text().splitlines():
            row = json.loads(line)
            deck = row["deck"]
            if row["event"] not in ("failed", "accepted") or row["part"] not in ("A", "B"):
                raise ValueError(f"{deck}: invalid ledger row in {ledger}")
            if deck in last and last[deck]["event"] == "accepted":
                raise ValueError(f"{deck}: another event follows acceptance")
            last[deck] = row
    for deck, row in last.items():
        if row["event"] != "accepted" or not row["job"]:
            raise ValueError(f"{deck}: no final accepted job")
    return last


def log_entries(decks):
    path = sweep.REPO_ROOT / evidence_store.manifest_relpath(EXPERIMENT, RUN_ID)
    entries, errors = evidence_store.validate_manifest(path.read_text(), str(path))
    if errors:
        raise ValueError("\n".join(errors))
    by_name = {entry["name"]: entry for entry in entries}
    prefix = f"{EXPERIMENT}/{RUN_ID}"
    expected = {f"{prefix}/{kind}/{deck}.{ext}" for deck in decks
                for kind, ext in (("decks", "spice"), ("logs", "log"))}
    if len(by_name) != len(entries) or by_name.keys() != expected:
        raise ValueError("artifact manifest differs from the accepted deck and log roster")
    return {deck: by_name[f"{prefix}/logs/{deck}.log"] for deck in decks}


def measurements(deck, job, log_entry, reports, raw_logs):
    """Resolve this deck's corner in the report bound to its ledger and raw log."""
    report_bytes = (reports / f"klt-{deck}.report.json").read_bytes()
    report_sha = hashlib.sha256(report_bytes).hexdigest()
    binding = (reports / f"klt-{deck}.raw.sha256").read_text().split()
    if binding != [report_sha, log_entry["sha256"], job]:
        raise ValueError(f"{deck}: report, log or accepted job differs from raw binding")
    report = json.loads(report_bytes)
    if klt_batch.archived_fleet_job_ids(report) != [job]:
        raise ValueError(f"{deck}: report does not belong to accepted job {job}")

    process, temp, _ = corners.parse_corner_id(deck.split("__")[2])
    bundle = "+".join(corners.CORNERS[process].sections)
    hits = [c for c in report["corners"] if c["process"] == bundle and c["temperature_c"] == temp]
    if len(hits) != 1:
        raise ValueError(f"{deck}: expected one matching corner in job {job}, found {len(hits)}")
    readings = {m["name"]: m["value"] for m in hits[0]["measurements"]}
    if raw_logs is not None:
        raw = (raw_logs / f"{deck}.log").read_bytes()
        if len(raw) != log_entry["size"] or hashlib.sha256(raw).hexdigest() != log_entry["sha256"]:
            raise ValueError(f"{deck}: restored log differs from its artifact manifest")
        parsed = runner.parse_bare_measurements(raw.decode(errors="replace"))
        if any(parsed.get(key) != value for key, value in readings.items()):
            raise ValueError(f"{deck}: raw log measurements differ from its report corner")
        return parsed
    return {key: value for key, value in readings.items() if value is not None}


def regenerate(raw_logs=None):
    jobs = accepted_jobs()
    logs = log_entries(jobs)
    manifest = sweep.cliutil.load_manifest(sweep.MANIFEST)
    supplies = corners.supply_points(manifest["nominal_supply_v"], manifest["supply_tolerance"])
    points = sweep.grid_points(manifest["temperatures_c"], supplies)
    variants = sweep.VARIANTS

    def replay(names, part):
        names = set(names)
        if {deck for deck, row in jobs.items() if row["part"] == part} != names:
            raise ValueError(f"accepted Part {part} decks differ from the sweep grid")
        return {deck: measurements(deck, jobs[deck]["job"], logs[deck], CONTROL / "logs", raw_logs)
                for deck in sorted(names)}

    probe = replay((f"d_{variant}__{bias}__{point}" for variant, _ in variants
                    for bias, _ in sweep.BIASES for point, *_ in points), "A")
    chosen = sweep.ladder_points(probe, variants, points)
    ladder = replay((f"d_{variant}__{sweep.PIN_BIAS}__{point}__{width:g}us"
                     for variant, point in chosen for width in sweep.LADDER_WIDTHS_US), "B")
    bounds = sweep.probe_bounds(probe, variants, points)

    # Only the run preamble comes from the as-written file. Report the sweep's
    # recorded source checkout, independent of the checkout performing replay.
    preamble, heading, _ = (RUN / "dwell_results.as-written-at-run.md").read_text().partition(
        "## The pinned value\n")
    lines = preamble.splitlines()
    if not heading or sum(line.startswith("- git:") for line in lines) != 1:
        raise ValueError("invalid run preamble")
    head = (RUN / "head").read_text().strip()
    git_line = f"- git: `{head} (clean apart from this experiment's own outputs)`"
    lines = [git_line if line.startswith("- git:") else line for line in lines]
    lines += sweep.result_lines(variants, points, probe, ladder, chosen, *bounds)
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=CONTROL / "dwell_results.md")
    parser.add_argument("--raw-logs", type=Path,
                        help="read and verify all restored <deck>.log files in this directory")
    args = parser.parse_args()
    args.output.write_text(regenerate(args.raw_logs))


if __name__ == "__main__":
    main()
