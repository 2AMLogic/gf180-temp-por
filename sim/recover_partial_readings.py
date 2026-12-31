#!/usr/bin/env python3
"""Supersede a batch record that blanked the readings beside a missing crossing.

    python3 sim/recover_partial_readings.py BENCH RECORD_ID

The grader once treated klt's ``derived_input_unavailable`` follow-on code as
an engine failure and discarded every reading of the corner (#835). This reads
the fleet reports pinned by the record's artifact manifest (``klt artifact
get`` verifies each sha256), fills the blank cells of the affected rows and
writes a new record naming the old one under **Supersedes**. It simulates
nothing, and every recovered corner stays an ERROR.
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
_ERROR_STATUS = "ERROR — klt corner status 'error' [derived_input_unavailable, measurement]"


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


def checked_values(corner: dict) -> tuple[dict[str, float | None], list[str]]:
    """The live grader's value checks, applied to a retained corner."""
    try:
        return klt_batch.checked_report_values(corner)
    except klt_batch.BatchResultError as exc:
        raise SystemExit(f"{corner['corner_id']}: {exc}") from exc


def readings(corner: dict) -> dict[str, float]:
    """The finite named outputs of a corner that only lacks measurements."""
    values, absent = checked_values(corner)
    errors = [d for d in corner["diagnostics"] if d.get("severity") == "error"]
    codes = {d.get("code", "?") for d in errors}
    if (corner["status"] != "error" or not klt_batch.only_missing_measurements(codes)
            or not klt_batch.corner_engine_completed(corner, errors)):
        raise SystemExit(f"{corner['corner_id']}: not a completed run with only missing measurements")
    if not absent or len(absent) == len(values):
        raise SystemExit(f"{corner['corner_id']}: needs both a missing measurement and a reading")
    return {n[2:]: v for n, v in values.items() if n.startswith("m_") and v is not None}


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
        elif names and cells[-1].startswith(_ERROR_STATUS):
            point = grid[cells[0].strip("`")]
            key = ("+".join(point.corner.sections), float(point.temp_c), float(point.vdd))
            values = readings(fleet[key])
            row = [render(values[n]) if n in values else "n/a" for n in names]
            if any(old != "n/a" for old in cells[1:-1]) or all(v == "n/a" for v in row):
                raise SystemExit(f"{cells[0]}: row is not blank, or the report has no reading")
            line = "  | " + " | ".join([cells[0], *row, cells[-1]]) + " |"
            recovered.append(cells[0])
        elif names and re.fullmatch(r"`\w+_-?\d+c_[\d.]+v`", cells[0]):
            # A completed row must be what these reports say, or they are not its evidence.
            point = grid[cells[0].strip("`")]
            key = ("+".join(point.corner.sections), float(point.temp_c), float(point.vdd))
            values = {n[2:]: v for n, v in checked_values(fleet[key])[0].items()
                      if n.startswith("m_")}
            for name, cell in zip(names, cells[1:]):
                if cell != "n/a" and (values.get(name) is None or render(values[name]) != cell):
                    raise SystemExit(f"{cells[0]} {name}: record says {cell}, report {values.get(name)}")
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
