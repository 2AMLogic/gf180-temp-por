#!/usr/bin/env python3
"""Cross-run check: the same deck measured by two batch runs of this session.

    python3 cross_check_runs.py --a <run-dir-A> --b <run-dir-B> --out <csv>
        [--events-a <run-A.jsonl> --events-b <run-B.jsonl>]

Decks that both runs accepted were executed by different fleet jobs (the
smoke used one corner per request; the full grid packed nine corners for
Part A and kept one corner per request for Part B). This writes one row per
(deck, quantity) with both values and their difference, and prints a summary.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from dwell_evidence import collect_evidence, read_events

CTRL = Path("sim/por-output-chain-deglitch/control")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--a", type=Path, required=True)
    ap.add_argument("--b", type=Path, required=True)
    ap.add_argument("--events-a", type=Path, action="append", help="driver events for run A")
    ap.add_argument("--events-b", type=Path, action="append", help="driver events for run B")
    ap.add_argument("--label-a", default="smoke")
    ap.add_argument("--label-b", default="full")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    sys.path.insert(0, str(args.a / "sim"))
    from harness import runner  # noqa: E402

    def load(root: Path, paths) -> dict[str, dict]:
        events = read_events(paths) if paths else None
        return {name: runner.parse_bare_measurements(evidence.raw_log.read_text(errors="replace"))
                for name, evidence in collect_evidence(root / CTRL, events).items() if evidence.raw_log}

    a, b = load(args.a, args.events_a), load(args.b, args.events_b)
    rows, identical, total = [], 0, 0
    for name in sorted(set(a) & set(b)):
        for q in sorted(set(a[name]) | set(b[name])):
            va, vb = a[name].get(q), b[name].get(q)
            if va is None or vb is None:
                rows.append({"deck": name, "quantity": q, args.label_a: va, args.label_b: vb,
                             "diff": "", "identical": "absent on one side"})
                continue
            total += 1
            same = va == vb
            identical += same
            rows.append({"deck": name, "quantity": q, args.label_a: repr(va), args.label_b: repr(vb),
                         "diff": f"{vb - va:.3e}", "identical": same})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["deck", "quantity", args.label_a, args.label_b, "diff", "identical"])
        w.writeheader()
        w.writerows(rows)
    print(f"{len(set(a) & set(b))} decks in both runs, {total} measurement pairs, "
          f"{identical} identical at the log's 6 significant digits")
    return 0 if total else 1


if __name__ == "__main__":
    raise SystemExit(main())
