#!/usr/bin/env python3
"""Write the per-deck event ledger of a literal run from its retained reports.

    python3 ledger_from_reports.py <run-dir> <label> <started-file> <ended-file> <out.jsonl>

The shipped entry point has no driver, so it writes no event log; the landed
packager (``package_evidence.py stage``) checks every accepted deck against
one. This reconstructs that ledger after the run, from what the run itself
retained on disk: for every deck directory under ``control/batch/`` that holds
a ``report.json``, one ``accepted`` row naming the fleet job the report
carries; for a deck directory with a request but no report, one ``submit-failed``
row. Nothing here is observed live, and no row is inferred: a deck without a
retained report is never written as accepted.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

CTRL = Path("sim/por-output-chain-deglitch/control")
NAME_RE = re.compile(r"^d_(?P<variant>[a-z]+)__(?P<bias>[a-z]+)__(?P<point>.+?)(?:__(?P<width>\d+(?:\.\d+)?)us)?$")


def main() -> int:
    run_dir, label, started, ended, out = sys.argv[1:6]
    run_dir, started, ended, out = Path(run_dir), Path(started), Path(ended), Path(out)
    rows = [{"deck": "run", "event": "start", "run": label, "ts": Path(started).read_text().strip(),
             "source": "run wrapper's start timestamp"}]
    # What klt said about a failed submit lives only in the run's captured
    # stderr (the harness raises it): an optional sixth argument names that file.
    failures = {}
    if len(sys.argv) > 6:
        text = Path(sys.argv[6]).read_text()
        for m in re.finditer(r"BatchResultError: (\S+): klt sim refused or failed for \S+ \(exit \d+\):"
                             r".*?batch job (klt-sim-[0-9a-f]+) submitting", text, re.S):
            tail = text[m.start():m.start() + 4000]
            code = re.search(r'"code": "([a-z_]+)"', tail)
            failures[m.group(1)] = {"job": m.group(2), "error_code": code.group(1) if code else "",
                                   "source": "the run's captured stderr (the harness's exception for this deck)"}
    stage = run_dir / CTRL / "batch"
    accepted = refused = 0
    for directory in sorted(p for p in stage.iterdir() if p.is_dir() and NAME_RE.match(p.name)):
        report_path = directory / "report.json"
        m = NAME_RE.match(directory.name)
        part = "B" if m.group("width") else "A"
        if report_path.is_file():
            report = json.loads(report_path.read_text())
            job = report["environment"]["remote"]["job_id"]
            rows.append({"deck": directory.name, "event": "accepted", "job": job, "part": part,
                         "ts": report["environment"]["remote"]["client_status_terminal_at"],
                         "source": "reconstructed from the deck's retained report.json"})
            accepted += 1
        elif (directory / "request.json").is_file():
            rows.append({"deck": directory.name, "event": "submit-failed", "part": part,
                         "job": "", "ts": Path(ended).read_text().strip(),
                         "ts_basis": "run end, an upper bound; the request's own klt stderr is not retained by the harness",
                         "source": "a staged request without a report", **failures.get(directory.name, {})})
            refused += 1
    rows.append({"deck": "run", "event": "end", "run": label, "ts": Path(ended).read_text().strip(),
                 "accepted": accepted, "submit-failed": refused})
    Path(out).write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    print(f"{label}: {accepted} accepted, {refused} submit-failed, {len(rows)} rows -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
