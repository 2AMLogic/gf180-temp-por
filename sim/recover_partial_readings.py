#!/usr/bin/env python3
"""Verify partial measurements in a historical batch record.

    python3 sim/recover_partial_readings.py BENCH RECORD_ID

Give the ID of the original run that owns the artifact manifest. For each
missing-measurement ERROR row, read the digest-checked fleet report and
verify the engine exit and bench outputs before writing a superseding record.
The new record fills any recoverable blank cells and identifies each verified
partial row. The overall status stays ERROR.
"""

from __future__ import annotations

import datetime
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from harness import corners, evidence_store, klt_batch, report
from harness.cliutil import fmt

ROOT = Path(__file__).resolve().parents[1]


def fleet_corners(bench: str, record_id: str) -> dict[tuple, dict]:
    """``(sections, temperature, supply)`` -> the corner entry of the reports."""
    rel = evidence_store.manifest_relpath(bench, record_id)
    entries = json.loads((ROOT / rel).read_text())["entries"]
    found: dict[tuple, dict] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for i, entry in enumerate(e for e in entries if e["name"].endswith(".report.json")):
            path = Path(tmp) / f"{i}.json"
            subprocess.run(["klt", "artifact", "get", f"{rel}#{entry['name']}", "-o", str(path)],
                           cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
            for corner in json.loads(path.read_text())["corners"]:
                sections, _, temp, params = corner["corner_id"].split("/")
                key = (sections, float(temp.rstrip("C").replace("n", "-")),
                       float(params.split("vdd_val=")[1]))
                if key in found:
                    raise SystemExit(f"{rel}: two reports hold {corner['corner_id']}")
                found[key] = corner
    return found


def readings(corner: dict, names: list[str], *, partial: bool = True) -> dict[str, float]:
    """Use the record columns as the request, excluding intermediate probes."""
    try:
        values = klt_batch.retained_readings(corner, [f"m_{n}" for n in names], partial=partial)
    except klt_batch.BatchResultError as exc:
        raise SystemExit(f"{corner['corner_id']}: {exc}") from exc
    return {name[2:]: value for name, value in values.items()}


def main(bench: str, record_id: str) -> int:
    records = ROOT / "sim" / bench / "records"
    text = (records / f"{record_id}.md").read_text()
    # Write recovered cells in the precision of the rows beside them.
    render = str if report.POINT_PRECISION_NOTE in text.splitlines() else fmt
    grid = {p.corner_id: p for p in corners.build_grid(
        corners.resolve_corners(["full"]), corners.DEFAULT_TEMPERATURES_C, corners.supply_points())}
    fleet = fleet_corners(bench, record_id)

    now = datetime.datetime.now(datetime.timezone.utc)
    head = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], cwd=ROOT, check=True,
                          capture_output=True, text=True).stdout.strip()
    new_id = f"{now:%Y%m%d-%H%M%S}-{head}"

    names: list[str] = []
    lines, recovered = [], []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] == "corner-id":
            names = cells[1:-1]
            if not names or len(names) != len(set(names)):
                raise SystemExit(f"{record_id}: expected distinct measurement columns")
        elif names and re.fullmatch(r"`\w+_-?\d+c_[\d.]+v`", cells[0]):
            if len(cells) != len(names) + 2:
                raise SystemExit(f"{cells[0]}: malformed measurement row")
            point = grid[cells[0].strip("`")]
            key = ("+".join(point.corner.sections), float(point.temp_c), float(point.vdd))
            partial = report.legacy_missing_measurement_error(cells[-1])
            values = readings(fleet[key], names, partial=partial)
            row = [render(values[name]) if name in values else "n/a" for name in names]
            # A nonblank cell already published must agree with its retained report.
            for name, old, new in zip(names, cells[1:-1], row):
                if old != "n/a" and old != new:
                    raise SystemExit(f"{cells[0]} {name}: record says {old}, report {new}")
            if partial:
                status = report.VERIFIED_PARTIAL_STATUS + cells[-1].removeprefix("ERROR")
                line = "  | " + " | ".join([cells[0], *row, status]) + " |"
                recovered.append(cells[0])
        lines.append(line)
    if not recovered:
        raise SystemExit(f"{record_id}: no affected row")

    out = "\n".join(lines) + "\n"
    note = (f"{evidence_store.NO_NEW_SIMULATION} The readings of {len(recovered)} ERROR row(s) "
            f"({', '.join(recovered)}) were recovered by `sim/recover_partial_readings.py` from the "
            f"fleet reports in the manifest of record {record_id}. The environment, timestamps and "
            "spread table below are that run's; the spread covers completed points only.")
    for pattern, new in (
            (r"^# Record .*$", f"# Record {new_id}"),
            (r"^- \*\*Record ID\*\*: .*$", f"- **Record ID**: {new_id}\n{note}"),
            (r"^- \*\*Supersedes\*\*: .*$", f"- **Supersedes**: {record_id}")):
        out, count = re.subn(pattern, lambda _: new, out, flags=re.M)
        if count != 1:
            raise SystemExit(f"{record_id}: expected one line matching {pattern}")
    report.write_exclusive(records / f"{new_id}.md", out)
    print(f"{bench}: {new_id} supersedes {record_id} ({len(recovered)} rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
