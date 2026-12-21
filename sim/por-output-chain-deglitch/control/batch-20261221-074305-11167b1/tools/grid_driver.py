#!/usr/bin/env python3
"""Grouped-batch driver around ``run_dwell_sweep.main()`` (issue #336).

    python3 -u grid_driver.py <repo-root> <out-dir> -- <run_dwell_sweep.py args>

Why this exists: the literal ``--backend batch`` command sends every deck to
the fleet as its own ``klt sim`` request (``runner.run_decks`` -> ``run_deck``
-> ``run_single``), and the fleet runs one request per 16-vCPU Spot instance.
This sweep is 372 decks of ~0.4 s each, so that is 372 instance launches;
measured on 2026-12-21 it ran at ~1 job/min while the fleet sat at its vCPU
budget, and no builder step can hold that. The harness already has the
packed form of the same submission -- ``klt_batch.run_units`` groups units
through ``group_units`` into one request per shared body and temperature (a
process x parameter matrix), which is how ``sim/run_corners.py`` mints every
81-point record -- and under it this sweep's Part A decks form 36 requests of
9 process corners each. Part B's ladder decks share nothing and stay one
request apiece. 84 launches instead of 372; each unit is translated,
submitted, gated and judged by the same harness code as in the per-deck
path (``translate_deck`` -> ``_submit`` -> ``_fleet_gate`` -> ``_judge``).

This driver replaces only ``run_dwell_sweep.run_all``. ``main()`` still
composes every deck (byte-identical to the per-deck command), derives Part B
from Part A and writes ``dwell_results.md``. What the driver adds:

* decks already accepted by THIS run are reused only after their retained
  report passes the harness's own collector again (``_collect_group``);
* a unit the fleet refused or failed transiently is re-submitted, never one
  the fleet gate condemned (``BatchRunFatal``), which halts as in the harness;
* a part ends by raising if any deck is still not accepted, so a gap aborts
  the sweep as the literal command would -- nothing is dropped or filled in;
* each deck gets its own copies of the request and the report that carried it
  under ``control/batch/<deck>/`` next to its raw log.

Differences from the literal command, all in the request envelope: the
per-unit wall-clock timeout is ``UNIT_TIMEOUT_S`` (the literal default is
1800 s, under which klt's whole-job ceiling of 3600 s allows one unit per
job; 120 s keeps nine inside it) and several process corners share one job.
No local ngspice is ever run. Decisions are appended to ``<out-dir>/events.jsonl``.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

UNIT_TIMEOUT_S = 120
MAX_ATTEMPTS = 8
BACKOFF_S = 30.0
_LADDER_RE = re.compile(r"__\d+(\.\d+)?us$")
_lock = threading.Lock()

if len(sys.argv) < 4 or sys.argv[3] != "--":
    print(__doc__, file=sys.stderr)
    raise SystemExit(2)

REPO = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(REPO / "sim"))
sys.path.insert(0, str(REPO / "sim/por-output-chain-deglitch/control"))

from dwell_evidence import collect_evidence, read_events
import run_dwell_sweep as sweep  # noqa: E402
from harness import klt_batch, runner  # noqa: E402


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def event(kind: str, deck: str, **fields) -> None:
    row = {"ts": now(), "part": "B" if _LADDER_RE.search(deck) else "A",
           "deck": deck, "event": kind, **fields}
    line = json.dumps(row, sort_keys=True)
    with _lock:
        with open(OUT / "events.jsonl", "a") as fh:
            fh.write(line + "\n")
        print(line, flush=True)


def unit_for(name: str, text: str, batch) -> klt_batch.BatchUnit:
    return klt_batch.translate_deck(
        text, key=name, log_path=sweep.CONTROL_DIR / "logs" / f"{name}.log",
        pdk=batch.pdk, deck_dir=sweep.CONTROL_DIR / "decks",
        extra_init=klt_batch.compat_init_lines(), timeout_s=UNIT_TIMEOUT_S)


def stage_index() -> dict[str, Path]:
    """job id -> stage directory, over every report this run has written."""
    index: dict[str, Path] = {}
    for rpt in (sweep.CONTROL_DIR / "batch").glob("*/report.json"):
        if not (rpt.parent / "body.spice").is_file():
            continue  # per-deck copies are not request staging directories
        try:
            job = json.loads(rpt.read_text())["environment"]["remote"]["job_id"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if str(job) in index:
            raise ValueError(f"multiple staged requests claim fleet job {job}")
        index[str(job)] = rpt.parent
    return index


def keep_per_deck(outs, index: dict[str, Path]) -> None:
    """Copy the request and report that carried each accepted unit beside its log."""
    # Record the complete request before per-deck copies can move to a retry.
    members = {}
    for out in outs:
        if out.job_id in index:
            members.setdefault(out.job_id, []).append(out.unit.key)
    for job, names in members.items():
        path = index[job] / "members.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"job": job, "decks": names}) + "\n")
        tmp.replace(path)

    for out in outs:
        stage = index.get(out.job_id)
        if not out.ok:
            continue
        if stage is None:
            raise ValueError(f"{out.unit.key}: missing staged request for fleet job {out.job_id}")
        dest = sweep.CONTROL_DIR / "batch" / out.unit.key
        dest.mkdir(parents=True, exist_ok=True)
        for name in ("request.json", "report.json"):
            src, dst = stage / name, dest / name
            if src.resolve() != dst.resolve():  # a single-unit request is already its deck's directory
                tmp = dst.with_suffix(".tmp")
                shutil.copyfile(src, tmp)
                tmp.replace(dst)


def grouped_run_all(jobs, workers, backend=klt_batch.BACKEND_LOCAL, batch=None):
    if backend != klt_batch.BACKEND_BATCH or batch is None:
        raise klt_batch.BatchError("grid_driver: the batch backend is required; no local ngspice")
    ledger = OUT / "events.jsonl"
    events = read_events([ledger]) if ledger.is_file() else None
    evidence = collect_evidence(sweep.CONTROL_DIR, events, batch=batch, require_event=False)
    results: dict[str, dict[str, float]] = {}
    pending: list[klt_batch.BatchUnit] = []
    for name, text in jobs:
        unit = unit_for(name, text, batch)
        deck = evidence.get(name)
        if deck and deck.raw_log:
            unit.log_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(deck.raw_log, unit.log_path)
            event("reuse", name, job=deck.report["environment"]["remote"]["job_id"])
            results[name] = runner.parse_bare_measurements(deck.raw_log.read_text(errors="replace"))
            continue
        if deck and deck.report:
            event("retained-rejected", name, message=deck.rejection[:400] or "no matching staged outcome")
        (sweep.CONTROL_DIR / "decks" / f"{name}.spice").write_text(text)
        pending.append(unit)
    groups = klt_batch.group_units(pending) if pending else []
    event("plan", f"{len(jobs)} decks", reused=len(results), to_submit=len(pending),
          requests=len(groups), unit_timeout_s=UNIT_TIMEOUT_S,
          request_sizes=sorted(len(g) for g in groups))

    last_why: dict[str, str] = {}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if not pending:
            break
        if batch.halted:
            for u in pending:
                last_why[u.key] = f"halted: {batch.halted}"
                event("fatal", u.key, attempt=attempt, message=last_why[u.key][:400])
            break
        started = time.monotonic()
        outs = klt_batch.run_units(pending, batch, tolerate_absent=True, jobs=workers)
        index = stage_index()
        keep_per_deck(outs, index)
        still: list[klt_batch.BatchUnit] = []
        for out in outs:
            key = out.unit.key
            if out.ok:
                event("accepted", key, attempt=attempt, job=out.job_id,
                      seconds=round(time.monotonic() - started, 1),
                      absent=list(out.absent), measurement=out.unit.process_name)
                results[key] = runner.parse_bare_measurements(out.text())
                last_why.pop(key, None)
            else:
                last_why[key] = out.message or out.status
                event("retry" if attempt < MAX_ATTEMPTS and not batch.halted else "failed",
                      key, attempt=attempt, job=out.job_id, message=out.message[:400])
                still.append(out.unit)
        pending = still
        if pending and not batch.halted and attempt < MAX_ATTEMPTS:
            time.sleep(min(BACKOFF_S * attempt, 300.0))

    event("part-done", f"{len(jobs)} decks", accepted=len(jobs) - len(pending),
          failed=len(pending), halted=batch.halted)
    if pending:
        names = ", ".join(f"{u.key} ({last_why.get(u.key, '?')[:120]})" for u in pending[:5])
        raise klt_batch.BatchResultError(
            f"{len(pending)} of {len(jobs)} deck(s) not accepted on the batch fleet: {names}")
    return {name: results[name] for name, _ in jobs}


def main() -> int:
    sweep.run_all = grouped_run_all
    sweep_args = sys.argv[4:]
    sys.argv = [sys.argv[0], *sweep_args]
    pin = sweep_args[sweep_args.index("--klt-pin") + 1] if "--klt-pin" in sweep_args else ""
    event("start", "driver", repo=REPO.name, argv=sweep_args, klt_pin=pin,
          unit_timeout_s=UNIT_TIMEOUT_S)
    return sweep.main()


if __name__ == "__main__":
    raise SystemExit(main())
