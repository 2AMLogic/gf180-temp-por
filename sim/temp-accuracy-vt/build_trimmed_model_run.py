#!/usr/bin/env python3
"""Build item 5 temperature model runs from a committed temp-accuracy-vt fleet report.

    python3 sim/temp-accuracy-vt/build_trimmed_model_run.py <record-id> [--row ROW] [--write]

The default row is temp-accuracy-trimmed. Its 81 corner results use the 25 C
gain reference for each process and supply. For temp-supply-sensitivity the
36 process/temperature groups each use all three rails. Both models require
the same 108 distinct PTAT readings and pin the report bytes they consume.
The trim results describe systematic error and ladder quantisation. See the
Monte Carlo record in sim/temp-accuracy-mc/ for local mismatch (DR-029).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

EXPERIMENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = EXPERIMENT_DIR.parent.parent
sys.path.insert(0, str(EXPERIMENT_DIR.parent))

from harness import corners as _corners  # noqa: E402
from harness import klt_batch  # noqa: E402

sys.path.insert(0, str(EXPERIMENT_DIR))
import analyze_derived  # noqa: E402

RECORDS_DIR = EXPERIMENT_DIR / "records"
MODEL_DIR = REPO_ROOT / "signoff" / "evidence" / "model-run"
TRIM_ROW = "temp-accuracy-trimmed"
SUPPLY_ROW = "temp-supply-sensitivity"

# The trim and supply-window models require the 25 C reference plane.
GRID = _corners.build_grid(
    _corners.resolve_corners(["full"]),
    (*_corners.DEFAULT_TEMPERATURES_C, 25),
    _corners.supply_points(),
)


def envelope_points(report: dict) -> dict[str, dict[str, float]]:
    """Validate the complete PVT grid before either cross-corner derivation."""
    try:
        indexed = _corners.index_envelope_corners(report, GRID)
    except (KeyError, TypeError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    points = {}
    for cid, corner in indexed.items():
        readings = [m for m in corner["measurements"] if m["name"] == "s1.raw_m_vptat_v"]
        if corner["status"] != "pass" or len(readings) != 1 or readings[0]["status"] != "pass":
            raise SystemExit(f"{cid}: expected one passing vptat_v measurement at a passing corner")
        value = readings[0]["value"]
        if type(value) not in (int, float) or not math.isfinite(value):
            raise SystemExit(f"{cid}: invalid vptat_v measurement {value!r}")
        points[cid] = {"vptat_v": value}
    return points


def build(record_id: str, row: str = TRIM_ROW) -> dict:
    report_path = RECORDS_DIR / f"{record_id}-envelope" / "report.json"
    if not report_path.is_file():
        raise SystemExit(f"{report_path}: a committed fleet report is required")
    data = report_path.read_bytes()
    report = json.loads(data)
    if report.get("status") != "pass":
        raise SystemExit(f"{report_path}: expected a passing fleet report")
    try:
        job_ids = klt_batch.archived_fleet_job_ids(report)
    except klt_batch.BatchError as exc:
        raise SystemExit(f"{report_path}: {exc}") from exc
    points = envelope_points(report)
    parsed = analyze_derived.parse_corner_ids(points)

    if row == TRIM_ROW:
        method = (
            "sim/temp-accuracy-vt/analyze_derived.py derive_trimmed: for each (process, supply) "
            "group of the source envelope's 108-point grid, K25 = V(PTAT, 25 C) / 298.15 K on that "
            "group's own 25 C point; T_hat(T) = V(PTAT, T) / K25; the trimmed error at every other "
            "temperature is the curvature residual T_hat - T plus the trim ladder's half-LSB "
            "quantisation (harness/montecarlo.py temp_trim_terms, TRIM_LSB_FRAC), summed in the worse "
            "direction. The systematic/corner share of the row; the [3 sigma] local-mismatch share is "
            "sim/temp-accuracy-mc/'s (DR-029). klt does not execute this model."
        )
        limit = analyze_derived.TARGET_TRIMMED_C
        limits = {"min": -limit, "max": limit}
        measurement = "m_terr_trimmed_c"
        corners = []
        for r in analyze_derived.derive_trimmed(points, parsed):
            if "trimmed_error_c" not in r:
                raise SystemExit(f"could not derive trimmed error: {r}")
            corners.append({
                "corner_id": r["corner_id"],
                "status": "pass" if r["status"] == "PASS" else "fail",
                "value": r["trimmed_error_c"],
                "curvature_c": r["curvature_c"],
                "quant_c": r["quant_c"],
                "k25_mvk": r["k25_mvk"],
            })
    elif row == SUPPLY_ROW:
        method = (
            "sim/temp-accuracy-vt/analyze_derived.py derive_supply_window: for each "
            "(process, temperature), divide the span of the three recorded PTAT "
            "voltages at 2.97, 3.30 and 3.63 V by the nominal PTAT slope K0."
        )
        limit = analyze_derived.TARGET_SUPPLY_C
        limits = {"max": limit}
        measurement = "m_terr_supply_pp_c"
        corners = [
            {
                "corner_id": f"{r['process']}_{r['temp_c']:g}c",
                "status": "pass" if r["status"] == "PASS" else "fail",
                "value": r["pp_c"],
                "lo_at": r["lo_at"],
                "hi_at": r["hi_at"],
            }
            for r in analyze_derived.derive_supply_window(points, parsed)
        ]
    else:
        raise ValueError(f"unknown model row: {row}")

    worst = max(corners, key=lambda c: abs(c["value"]))
    low = min(corners, key=lambda c: c["value"])
    high = max(corners, key=lambda c: c["value"])
    passing = all(c["status"] == "pass" for c in corners)
    rel = report_path.relative_to(REPO_ROOT).as_posix()
    return {
        "schema_version": 1,
        "kind": "model-run",
        "status": "pass" if passing else "fail",
        "method": method,
        "source": rel,
        "source_kind": "klt sim envelope " + ", ".join(job_ids),
        "spec_row": row,
        "provenance": {
            "input": {
                "path": {"path": rel, "scope": "repo"},
                "content_hash": "sha256:" + hashlib.sha256(data).hexdigest(),
            }
        },
        "measurements": [
            {
                "name": measurement,
                "limits": limits,
                "unit": "C",
                "spec_row": row,
                "status": "pass" if passing else "fail",
                "worst_case": {
                    "corner_id": worst["corner_id"],
                    "value": worst["value"],
                    "margin": limit - abs(worst["value"]),
                },
                "min": {"corner_id": low["corner_id"], "value": low["value"]},
                "max": {"corner_id": high["corner_id"], "value": high["value"]},
            }
        ],
        "corner_count": len(corners),
        "corners": corners,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("record_id", help="a committed temp-accuracy-vt fleet envelope")
    parser.add_argument("--row", choices=(TRIM_ROW, SUPPLY_ROW), default=TRIM_ROW)
    parser.add_argument("--write", action="store_true", help="write signoff/evidence/model-run/<row>.model-run.json")
    args = parser.parse_args(argv)
    envelope = build(args.record_id.removesuffix("-envelope"), args.row)
    text = json.dumps(envelope, indent=2) + "\n"
    if not args.write:
        sys.stdout.write(text)
        return 0
    output = MODEL_DIR / f"{args.row}.model-run.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    m = envelope["measurements"][0]
    print(f"wrote {output.relative_to(REPO_ROOT)}")
    print(f"  {args.row}: {m['status']}  worst {m['worst_case']['value']} C at {m['worst_case']['corner_id']}"
          f"  (min {m['min']['value']} at {m['min']['corner_id']}, max {m['max']['value']} at {m['max']['corner_id']})")
    return 0 if envelope["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
