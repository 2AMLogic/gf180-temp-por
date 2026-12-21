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
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

CTRL_REL = Path("sim/por-output-chain-deglitch/control")
SLUG = "por-output-chain-deglitch-dwell"
COMMITTED = ("dwell_results.md", "events.jsonl", "measurements.csv", "jobs.csv", "decks.csv",
             "summary.json", "tables.md", "printed_table_diffs.json")
TOOLS = ("grid_driver.py", "resume_driver.py", "compare_dwell.py", "package_evidence.py",
         "render_report.py", "cross_check_runs.py", "probe_grouping.py", "dryrun_grouping.py",
         "run_smoke.sh", "run_smoke_resume.sh", "run_full.sh", "run_full_resume.sh",
         "run_full_resume2.sh", "fleet_obs.sh")
BATCH = 150


def stage(a) -> int:
    worktree: Path = a.worktree
    evidence = worktree / CTRL_REL / f"batch-{a.id}"
    stage_root = worktree / "sim/.work/evidence-stage" / SLUG / a.id
    if evidence.exists() or stage_root.exists():
        print(f"refusing: {evidence} or {stage_root} already exists", file=sys.stderr)
        return 1
    sys.path.insert(0, str(worktree / "sim"))
    from harness import cliutil, klt_batch  # noqa: E402

    pdk = cliutil.locate_backend_toolchain("local", "klt")[1]
    name_re = re.compile(r"^d_[a-z]+__[a-z]+__[a-z]+(?:_[a-z]+)*_[-0-9]+c_[0-9.]+v(?:__\d+(?:\.\d+)?us)?$")
    files: list[str] = []
    runs = {}

    def keep(src: Path, rel: str) -> None:
        out = stage_root / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
        files.append(rel)

    for spec in a.run:
        label, rest = spec.split("=", 1)
        run_dir, events, cmp_dir, started = rest.split(":")
        run_dir, events, cmp_dir = Path(run_dir), Path(events), Path(cmp_dir)
        t0 = datetime.strptime(Path(started).read_text().strip(), "%Y-%m-%dT%H:%M:%SZ").timestamp()
        dest = evidence / label
        dest.mkdir(parents=True)
        for name in COMMITTED:
            src = (run_dir / CTRL_REL / name) if name == "dwell_results.md" else (
                events if name == "events.jsonl" else cmp_dir / name)
            # The clone starts as a copy of the record: the sweep's own tables are
            # this run's only if it rewrote them after the run started.
            fresh = name != "dwell_results.md" or src.stat().st_mtime >= t0
            if src.is_file() and fresh:
                shutil.copyfile(src, dest / name)
        ctrl = run_dir / CTRL_REL
        # One directory per fleet job: the ones the harness staged (they carry body.spice).
        request_dirs = [d for d in sorted((ctrl / "batch").iterdir()) if (d / "body.spice").is_file()] \
            if (ctrl / "batch").is_dir() else []
        decks = 0
        for deck_path in sorted((ctrl / "decks").glob("d_*.spice")):
            name = deck_path.stem
            if not name_re.match(name):
                continue
            log = ctrl / "logs" / f"{name}.log"
            report_path = ctrl / "batch" / name / "report.json"
            if not (log.is_file() and report_path.is_file()) or log.stat().st_mtime < t0:
                continue  # not accepted by this run (the clone starts as a copy of the record)
            keep(deck_path, f"{label}/decks/{name}.spice")
            keep(log, f"{label}/logs/{name}.log")
            report = json.loads(report_path.read_text())
            unit = klt_batch.translate_deck(
                deck_path.read_text(), key=name, log_path=log, pdk=pdk, deck_dir=ctrl / "decks",
                extra_init=klt_batch.compat_init_lines())
            (corner,) = klt_batch._match(report.get("corners") or [], unit)
            cir = Path(corner["artifacts"]["log"]).parent / "corner.cir"
            if cir.is_file():
                keep(cir, f"{label}/corner/{name}.cir")
            decks += 1
        jobs = 0
        for d in request_dirs:
            if not (d / "report.json").is_file():
                continue  # a request this run never got a report for
            for src, rel in ((d / "request.json", "request.json"),
                             (d / "report.json", "report.json"),
                             (d / "klt" / "batch-receipt.json", "batch-receipt.json")):
                if src.is_file():
                    keep(src, f"{label}/jobs/{d.name}/{rel}")
            jobs += 1
        runs[label] = {"decks": decks, "jobs": jobs,
                       "files": sum(1 for f in files if f.startswith(f"{label}/"))}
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
    (a.out_root / "staged-files.json").write_text(json.dumps(sorted(files), indent=0) + "\n")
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
