#!/usr/bin/env python3
"""Cross-check the regenerated dwell sweep against a deglitch record (#324).

    python3 compare_record.py <record-id> [<record-id> ...]

For each record: its ``dwell_pgdg_stress_us`` and ``dwell_pgdg_1x_us`` columns
(the parent testbench's own crossing-time measures, ``tpgf2`` / ``tpgf1`` past
12.0 ms) against the ``postlayout`` ``stress`` and ``nominal`` columns of
``control/dwell_results.md``'s Part A table (``t_trip`` past the dip start,
under the 600 us probe dip). Both read the same crossing at the same bias on
the same netlist, so they are expected to agree at the table's two decimals.

Reads committed files only; writes nothing. Stdlib only.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPERIMENT = Path(os.environ["DWELL_EXPERIMENT_DIR"]) if os.environ.get("DWELL_EXPERIMENT_DIR") \
    else next(p for p in HERE.parents if (p / "control" / "dwell_results.md").is_file())
RESULTS = EXPERIMENT / "control" / "dwell_results.md"
ROW = re.compile(r"^\|\s*`([a-z_]+_-?\d+c_\d+\.\d+v)`\s*\|(.*)\|\s*$")


def sweep_columns() -> dict[str, dict[str, float]]:
    cols: dict[str, dict[str, float]] = {}
    header: list[str] = []
    for line in RESULTS.read_text().splitlines():
        if line.startswith("| point |"):
            header = [c.strip() for c in line.strip("|").split("|")]
            continue
        if not header or not line.startswith("|"):
            continue
        m = ROW.match(line)
        if not m:
            continue
        cells = [c.strip() for c in m.group(2).split("|")]
        if len(cells) != len(header) - 1:
            continue
        row: dict[str, float] = {}
        for name, cell in zip(header[1:], cells):
            v = re.match(r"^(\d+\.\d+) µs$", cell)
            if v:
                row[name] = float(v.group(1))
        cols[m.group(1)] = row
    return cols


def record_columns(record_id: str) -> tuple[dict[str, str], list[str], str]:
    text = (EXPERIMENT / "records" / f"{record_id}.md").read_text()
    prov = next((l for l in text.splitlines() if "Netlist provenance" in l), "")
    header: list[str] = []
    rows: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("| corner-id |"):
            header = [c.strip() for c in line.strip("|").split("|")]
            continue
        if header and line.startswith("| `"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) == len(header):
                rows[cells[0].strip("`")] = dict(zip(header, cells))
    return rows, header, prov


def main(argv: list[str]) -> int:
    sweep = sweep_columns()
    want = {
        "dwell_pgdg_stress_us": "`postlayout` stress",
        "dwell_pgdg_1x_us": "`postlayout` nominal",
    }
    for record_id in argv:
        rows, header, prov = record_columns(record_id)
        print(f"== {record_id}  ({len(rows)} corners)")
        m = re.search(r"sha256 ([0-9a-f]{8})[0-9a-f]*", prov) or re.search(
            r"klt (\d+\.\d+\.\d+)", prov)
        print(f"   provenance: {prov[:160]}")
        for meas, col in want.items():
            if meas not in header:
                print(f"   {meas}: absent from record")
                continue
            diffs: list[tuple[float, str, float, float]] = []
            missing = 0
            for point, cells in rows.items():
                v = cells.get(meas, "")
                try:
                    r = float(v)
                except ValueError:
                    missing += 1
                    continue
                s = sweep.get(point, {}).get(col)
                if s is None:
                    missing += 1
                    continue
                diffs.append(((s - r) / r * 100, point, s, r))
            if not diffs:
                print(f"   {meas}: no comparable rows ({missing} missing)")
                continue
            by_abs = sorted(diffs, key=lambda d: (abs(d[0]), d[1]))
            same = sum(1 for d in diffs if round(d[2], 2) == round(d[3], 2))
            lo, hi = by_abs[0], by_abs[-1]
            print(f"   {meas} vs sweep {col}: {len(diffs)} compared,"
                  f" {same} identical at 2 decimals, {missing} missing;"
                  f" rel diff {lo[0]:+.3f} % ({lo[1]}) .. {hi[0]:+.3f} % ({hi[1]})")
            worst_s = max(diffs, key=lambda d: d[2])
            worst_r = max(rows.items(), key=lambda kv: float(kv[1][meas]) if kv[1][meas] not in ("", "ERROR") else -1)
            print(f"      slowest: sweep {worst_s[2]:.2f} us ({worst_s[1]});"
                  f" record {worst_r[1][meas]} us ({worst_r[0]})")
            fast_s = min(diffs, key=lambda d: d[2])
            fast_r = min(rows.items(), key=lambda kv: float(kv[1][meas]) if kv[1][meas] not in ("", "ERROR") else 1e9)
            print(f"      fastest: sweep {fast_s[2]:.2f} us ({fast_s[1]});"
                  f" record {fast_r[1][meas]} us ({fast_r[0]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
