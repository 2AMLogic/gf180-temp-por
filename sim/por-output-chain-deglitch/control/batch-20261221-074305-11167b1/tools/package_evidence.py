#!/usr/bin/env python3
"""Stage and publish the #336 evidence (issue: batch-fleet verification of the
dwell sweep control).

    python3 package_evidence.py stage  --worktree <wt> --id <record-id> \
        --run smoke=<run-dir>:<events.jsonl>:<label> [...] --out-root <scratch>
    python3 package_evidence.py publish --worktree <wt> --id <record-id> --out-root <scratch> \
        --commit <sha> [--klt klt]

`stage` builds the committed evidence directory
``sim/por-output-chain-deglitch/control/batch-<record-id>/`` from the
comparison outputs, events and driver scripts, and lays the raw bytes out
under the DR-030 staging area (``sim/.work/evidence-stage/<slug>/<id>/``):
per deck the deck as submitted, the raw ngspice log and the corner deck the
runner executed; per fleet job its request, report and batch receipt.

`publish` puts every staged file through one ``klt artifact put`` per batch
(many files per call), validates the manifest with the harness's own
``validate_manifest`` and installs it under ``manifests/artifacts/`` with an
exclusive create, as ``evidence_store.publish`` does. Nothing staged is ever
committed and nothing committed is ever staged (CI refuses the overlap).
"""

from __future__ import annotations

import argparse
import csv
from contextlib import ExitStack
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from dwell_evidence import collect_evidence, grid_coverage, read_events, sweep_points, verified_table

CTRL_REL = Path("sim/por-output-chain-deglitch/control")
SLUG = "por-output-chain-deglitch-dwell"
COMPARISON_FILES = ("measurements.csv", "jobs.csv", "decks.csv", "summary.json",
                    "tables.md", "printed_table_diffs.json")
TOOLS = ("grid_driver.py", "resume_driver.py", "dwell_evidence.py", "compare_dwell.py", "package_evidence.py",
         "render_report.py", "cross_check_runs.py", "probe_grouping.py", "dryrun_grouping.py",
         "run_smoke.sh", "run_smoke_resume.sh", "run_full.sh", "run_full_resume.sh",
         "run_full_resume2.sh", "fleet_obs.sh")
BATCH = 150


def run_table(ctrl, label, accepted, cmp_dir, started):
    """Retain the verified table, including comparisons written before table digests."""
    summary = json.loads((cmp_dir / "summary.json").read_text())
    printed = summary["printed_tables"]
    if label not in ("smoke", "full") or printed.get("verified") is False:
        return None
    if "grid_coverage" in summary and not (summary["grid_coverage"] or {}).get("complete"):
        return None

    sys.path.insert(0, str(ctrl))
    import run_dwell_sweep as sweep
    from harness import runner
    probe, ladder = {}, {}
    for name, deck in accepted.items():
        measures = ladder if name.endswith("us") else probe
        measures[name] = runner.parse_bare_measurements(deck.raw_log.read_text(errors="replace"))
    points = sweep_points(sweep)
    if not grid_coverage(sweep, label, points, probe, ladder)["complete"]:
        return None
    earliest = max([started] + [deck.raw_log.stat().st_mtime for deck in accepted.values()])
    data = verified_table(ctrl / "dwell_results.md", earliest, sweep, label, points, probe, ladder)
    if data and "source_sha256" in printed and hashlib.sha256(data).hexdigest() != printed["source_sha256"]:
        return None
    return data


def stage(a) -> int:
    worktree: Path = a.worktree
    evidence = worktree / CTRL_REL / f"batch-{a.id}"
    stage_root = worktree / "sim/.work/evidence-stage" / SLUG / a.id
    if evidence.exists() or stage_root.exists():
        print(f"refusing: {evidence} or {stage_root} already exists", file=sys.stderr)
        return 1
    sys.path.insert(0, str(worktree / "sim"))
    files: dict[str, Path] = {}
    runs = {}

    prepared = []
    for spec in a.run:
        label, rest = spec.split("=", 1)
        run_dir, events, cmp_dir, started = rest.split(":")
        run_dir, events, cmp_dir = Path(run_dir), Path(events), Path(cmp_dir)
        started_at = datetime.strptime(Path(started).read_text().strip(), "%Y-%m-%dT%H:%M:%SZ")
        t0 = started_at.replace(tzinfo=timezone.utc).timestamp()
        ctrl = run_dir / CTRL_REL
        for name in COMPARISON_FILES:
            src = cmp_dir / name
            if not src.is_file() or src.stat().st_size == 0:
                print(f"{label}: missing or empty required comparison file {src}", file=sys.stderr)
                return 1
        # Check the accepted index first: a missing report or deck can prevent
        # the collector from rediscovering the very job we must account for.
        with (cmp_dir / "jobs.csv").open(newline="") as fh:
            indexed = {row["deck"]: (row["job_id"], row["request_dir"])
                       for row in csv.DictReader(fh) if row["accepted"] == "1"}
        request_dirs = sorted({directory for _, directory in indexed.values()})
        for directory in request_dirs:
            stage_dir = ctrl / "batch" / directory
            for path in ("request.json", "report.json", "klt/batch-receipt.json"):
                files[f"{label}/jobs/{directory}/{Path(path).name}"] = stage_dir / path
        for name in indexed:
            files[f"{label}/decks/{name}.spice"] = ctrl / "decks" / f"{name}.spice"

        ledger = read_events([events])
        collected = collect_evidence(ctrl, ledger)
        accepted = {name: deck for name, deck in collected.items() if deck.raw_log}
        for name, deck in accepted.items():
            files[f"{label}/logs/{name}.log"] = deck.raw_log
            files[f"{label}/corner/{name}.cir"] = deck.raw_log.parent / "corner.cir"
        # Validate every run before creating either of the published trees.
        for rel, src in files.items():
            if not src.is_file():
                print(f"missing required artifact {rel}: {src}", file=sys.stderr)
                return 1
        actual = {name: (deck.report["environment"]["remote"]["job_id"], deck.request_dir)
                  for name, deck in accepted.items()}
        recorded = {name for name, rows in ledger.items()
                    if any(row["event"] in ("reuse", "accepted") for row in rows)}
        if indexed != actual or recorded - actual.keys():
            for name in sorted(indexed.keys() | actual.keys() | recorded):
                if indexed.get(name) != actual.get(name) or name not in actual:
                    deck = collected.get(name)
                    print(f"{label}/{name}: indexed {indexed.get(name)}, collected {actual.get(name)}"
                          f" {deck.rejection if deck else ''}", file=sys.stderr)
            return 1
        if not accepted:
            print(f"{label}: no accepted fleet decks to stage", file=sys.stderr)
            return 1

        table = run_table(ctrl, label, accepted, cmp_dir, t0) if len(accepted) == len(collected) else None
        if table is None:
            printed = json.loads((cmp_dir / "summary.json").read_text())["printed_tables"]
            if printed.get("source_sha256") or printed["part_a_cells_compared"] or printed["part_b_cells_compared"]:
                print(f"{label}: regenerate the comparison before staging. "
                      "The accepted logs could not verify dwell_results.md.", file=sys.stderr)
                return 1
        prepared.append((label, cmp_dir, events, table))
        runs[label] = {"decks": len(accepted), "jobs": len(request_dirs),
                       "files": sum(1 for rel in files if rel.startswith(f"{label}/"))}

    # Reserve only our own destinations. Roll both back on a copy failure so
    # the operator can restore the input and rerun the same staging command.
    with ExitStack() as rollback:
        for root in (evidence, stage_root):
            root.mkdir(parents=True)
            rollback.callback(shutil.rmtree, root)
        for rel, src in files.items():
            out = stage_root / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, out)
        for label, cmp_dir, events, table_bytes in prepared:
            dest = evidence / label
            dest.mkdir(parents=True)
            for name in COMPARISON_FILES:
                shutil.copyfile(cmp_dir / name, dest / name)
            shutil.copyfile(events, dest / "events.jsonl")
            if table_bytes is not None:
                (dest / "dwell_results.md").write_bytes(table_bytes)
        (evidence / "tools").mkdir()
        for name in TOOLS:
            src = a.out_root / name
            if src.is_file():
                shutil.copyfile(src, evidence / "tools" / name)
        for extra in ("tolerances.md", "fleet-observations.txt"):
            if (a.out_root / extra).is_file():
                shutil.copyfile(a.out_root / extra, evidence / extra)
        for src_name, dest_name in (("smoke.stdout", "literal-smoke.stdout.txt"),
                                    ("smoke.stderr", "literal-smoke.stderr.txt"),
                                    ("smoke-resume.stderr", "resume-driver.stderr.txt"),
                                    ("full.stderr", "full-driver-launch-1.stderr.txt"),
                                    ("full2.stderr", "full-driver-launch-2.stderr.txt"),
                                    ("full3.stderr", "full-driver-launch-3.stderr.txt")):
            if (a.out_root / src_name).is_file() and (a.out_root / src_name).stat().st_size:
                shutil.copyfile(a.out_root / src_name, evidence / dest_name)
        cross = a.out_root / "cmp/cross-run.csv"
        if cross.is_file():
            shutil.copyfile(cross, evidence / "cross-run.csv")
        with NamedTemporaryFile(mode="w", dir=a.out_root, delete=False) as fh:
            index_file = Path(fh.name)
            rollback.callback(index_file.unlink, missing_ok=True)
            fh.write(json.dumps(sorted(files), indent=0) + "\n")
        index_file.replace(a.out_root / "staged-files.json")
        rollback.pop_all()
    print(json.dumps({"evidence": str(evidence), "stage": str(stage_root), "runs": runs,
                      "staged_files": len(files)}, indent=1))
    return 0


def publish(a) -> int:
    sys.path.insert(0, str(a.worktree / "sim"))
    from harness import evidence_store  # noqa: E402

    stage_root = a.worktree / "sim/.work/evidence-stage" / SLUG / a.id
    files = json.loads((a.out_root / "staged-files.json").read_text())
    tmp = a.out_root / f".{a.id}.manifest.tmp"
    if tmp.exists():
        tmp.unlink()
    prefix = f"{SLUG}/{a.id}"
    done = 0
    for i in range(0, len(files), BATCH):
        chunk = [str(stage_root / rel) for rel in files[i:i + BATCH]]
        cmd = [a.klt, "artifact", "put", "--manifest", str(tmp), "--name-prefix", prefix,
               "--name-root", str(stage_root), "--media-type", "text/plain",
               "--producer-tool", "klt", "--commit", a.commit, "--format", "json", *chunk]
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=a.worktree)
        if proc.returncode != 0:
            print(f"klt artifact put failed for batch {i // BATCH} (exit {proc.returncode}): "
                  f"{(proc.stderr or proc.stdout).strip()[:800]}", file=sys.stderr)
            return 1
        done += len(chunk)
        print(f"put {done}/{len(files)}", flush=True)
    text = tmp.read_text()
    dest = a.worktree / evidence_store.manifest_relpath(SLUG, a.id)
    _, errors = evidence_store.validate_manifest(text, dest.name)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "x") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")
    tmp.unlink()
    print(f"installed {dest.relative_to(a.worktree)} ({len(json.loads(text)['entries'])} entries)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("verb", choices=("stage", "publish"))
    ap.add_argument("--worktree", type=Path, required=True)
    ap.add_argument("--id", required=True)
    ap.add_argument("--out-root", type=Path, required=True)
    ap.add_argument("--run", action="append", default=[],
                    help="<label>=<run-dir>:<events.jsonl>:<comparison out dir>:<started-file>")
    ap.add_argument("--commit", default="")
    ap.add_argument("--klt", default="klt")
    a = ap.parse_args()
    return stage(a) if a.verb == "stage" else publish(a)


if __name__ == "__main__":
    raise SystemExit(main())
