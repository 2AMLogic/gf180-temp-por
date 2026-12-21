#!/usr/bin/env python3
"""Resumable driver around ``run_dwell_sweep.main()`` (issue #336).

    python3 -u resume_driver.py <repo-root> <out-dir> -- <run_dwell_sweep.py args>

The sweep's own ``main()`` composes every deck, derives Part B from Part A and
writes ``dwell_results.md``. This driver replaces only
``run_dwell_sweep.run_all`` -- the function that hands a deck list to
``harness.runner.run_decks`` -- with one that:

* re-validates the artifacts a deck of THIS run already retained (its
  request/report under ``control/batch/<deck>/`` and its log under
  ``control/logs/``) through the harness's own collector
  (``klt_batch._collect_group``: the fleet gate plus unit judge that
  ``run_single`` applies to a fresh report) and reuses the deck only when that
  accepts it;
* submits every other deck through ``harness.runner.run_deck`` exactly as
  ``runner.run_decks`` does, re-submitting a deck whose submission failed for
  a transient reason (``BatchSubmitError`` / ``BatchResultError``) and never
  one the fleet gate condemned (``BatchRunFatal``: runner/client mismatch or
  PDK mismatch), which halts later submissions as the harness itself does;
* raises at the end of a part if any deck is still not accepted, so a gap
  aborts the sweep the way the literal command would -- nothing is dropped or
  filled in.

No local ngspice is ever run: the batch backend is required, or the driver
refuses to start. Every decision is appended to ``<out-dir>/events.jsonl``.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

MAX_ATTEMPTS = 6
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

from dwell_evidence import check_retained_fleet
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


def retained(name: str, text: str, batch) -> tuple[str, object]:
    """``("ok", UnitOutcome)`` if this run's retained artifacts for ``name``
    pass the harness's own collector; ``("rejected", why)`` / ``("absent",)``
    otherwise."""
    report_path = sweep.CONTROL_DIR / "batch" / name / "report.json"
    log_path = sweep.CONTROL_DIR / "logs" / f"{name}.log"
    if not report_path.is_file():
        return "absent", None
    try:
        unit = klt_batch.translate_deck(
            text, key=name, log_path=log_path, pdk=batch.pdk,
            deck_dir=sweep.CONTROL_DIR / "decks",
            extra_init=klt_batch.compat_init_lines())
        (out,) = klt_batch._collect_group(
            [unit], json.loads(report_path.read_text()), True, batch)
    except klt_batch.BatchRunFatal as exc:
        if not batch.halted:
            batch.halted = f"an earlier request in this run was rejected: {exc}"
        raise
    except (klt_batch.BatchError, ValueError, OSError, TypeError) as exc:
        return "rejected", f"{type(exc).__name__}: {exc}"
    return ("ok", out) if out.ok else ("rejected", out.message)


def job_id_of(name: str) -> str:
    try:
        report = json.loads((sweep.CONTROL_DIR / "batch" / name / "report.json").read_text())
        return str(report["environment"]["remote"]["job_id"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def resumable_run_all(jobs, workers, backend=klt_batch.BACKEND_LOCAL, batch=None):
    if backend != klt_batch.BACKEND_BATCH or batch is None:
        raise klt_batch.BatchError("resume_driver: the batch backend is required; no local ngspice")
    check_retained_fleet(batch)
    failures: list[tuple[str, str]] = []

    def one(job):
        name, text = job
        state, payload = retained(name, text, batch)
        if state == "ok":
            event("reuse", name, job=payload.job_id)
            return name, runner.parse_bare_measurements(payload.text())
        if state == "rejected":
            event("retained-rejected", name, message=str(payload)[:400])
        last = "not submitted"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if batch.halted:
                last = f"halted: {batch.halted}"
                break
            started = time.monotonic()
            try:
                meas = runner.run_deck(name, text, sweep.CONTROL_DIR, backend=backend, batch=batch)
            except klt_batch.BatchRunFatal as exc:
                last = f"{type(exc).__name__}: {exc}"
                event("fatal", name, attempt=attempt, message=last[:400])
                break
            except klt_batch.BatchError as exc:
                last = f"{type(exc).__name__}: {exc}"
                event("retry" if attempt < MAX_ATTEMPTS else "submit-failed", name,
                      attempt=attempt, seconds=round(time.monotonic() - started, 1),
                      message=last[:400])
                time.sleep(min(BACKOFF_S * attempt, 300.0))
                continue
            event("accepted", name, attempt=attempt, job=job_id_of(name),
                  seconds=round(time.monotonic() - started, 1))
            return name, meas
        with _lock:
            failures.append((name, last))
        event("failed", name, message=last[:400])
        return name, {}

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(jobs)))) as pool:
        results = list(pool.map(one, jobs))
    event("part-done", f"{len(jobs)} decks", accepted=len(jobs) - len(failures),
          failed=len(failures), halted=batch.halted)
    if failures:
        names = ", ".join(n for n, _ in failures[:8])
        raise klt_batch.BatchResultError(
            f"{len(failures)} of {len(jobs)} deck(s) not accepted on the batch fleet: {names}")
    return dict(results)


def main() -> int:
    sweep.run_all = resumable_run_all
    sweep_args = sys.argv[4:]
    sys.argv = [sys.argv[0], *sweep_args]
    event("start", "driver", repo=REPO.name, argv=sweep_args,
          klt_pin=sweep_args[sweep_args.index("--klt-pin") + 1] if "--klt-pin" in sweep_args else "")
    return sweep.main()


if __name__ == "__main__":
    raise SystemExit(main())
