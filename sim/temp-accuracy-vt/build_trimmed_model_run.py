#!/usr/bin/env python3
"""Build the `model-run` envelope for spec/target-spec.md#temp-accuracy-trimmed
from a committed `klt sim` envelope of this experiment.

    python3 sim/temp-accuracy-vt/build_trimmed_model_run.py <record-id> [--write]

`<record-id>` names either a committed `klt sim` envelope of this experiment
(`records/<record-id>-envelope/report.json`, the preferred source: fleet-run,
hash-pinned) or, when no envelope exists yet, a record whose raw per-point
logs are committed under `corners/<record-id>/` (pre-DR-030 evidence), read
through the same `harness.runner.load_points` the Markdown derivation uses.

`temp-accuracy-trimmed` is the one measured row no single `klt sim` unit can
express: "error after a one-point 25 C gain trim" relates each point's PTAT
reading to the same (process, supply) group's 25 C reading, and `.temp` is
one global value per ngspice run (sim/temp-accuracy-vt/analyze_derived.py,
"WHY THIS EXISTS"). `klt signoff`'s item 5 accepts a committed `model-run`
envelope for exactly that shape of row -- an analytical model applied to
recorded evidence, which klt does not execute -- under the same per-row,
limits-bearing coverage rule as a `sim` envelope.

This script is that envelope's producer. It reads the per-corner `vptat_v`
values (the 108-point grid: the 81 mandated points plus the 25 C
trim-reference plane), runs `analyze_derived.derive_trimmed`
-- the one copy of the 25 C gain-trim model, shared with the Monte Carlo path
through `harness/montecarlo.temp_trim_terms` -- and writes one `corners[]`
entry per non-25 C point with its pass/fail against the row's +/-1.5 C bound.

The output is byte-reproducible from its inputs (no timestamp is written).
The result is the systematic/corner share of the row plus the trim ladder's
own quantisation. The row is [3 sigma]; its local-mismatch share is the
Monte Carlo record's (sim/temp-accuracy-mc/), which reads far outside the
bound (DR-029). Nothing here changes that verdict.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

EXPERIMENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = EXPERIMENT_DIR.parent.parent
sys.path.insert(0, str(EXPERIMENT_DIR.parent))

from harness import corners as _corners  # noqa: E402
from harness.runner import load_points  # noqa: E402

sys.path.insert(0, str(EXPERIMENT_DIR))
import analyze_derived  # noqa: E402

RECORDS_DIR = EXPERIMENT_DIR / "records"
OUTPUT = REPO_ROOT / "signoff" / "evidence" / "model-run" / "temp-accuracy-trimmed.model-run.json"

SPEC_ROW = "temp-accuracy-trimmed"
MEASUREMENT = "m_terr_trimmed_c"
LIMIT_C = analyze_derived.TARGET_TRIMMED_C

#: klt's corner id -> the harness's `<process>_<temp>c_<supply>v` id, so the
#: derivation groups points exactly as it does over a local record's logs.
_KLT_CORNER_RE = re.compile(
    r"(?P<sections>[a-z_+]+)/novdd/(?P<temp>-?\d+)C/params:temp_c=(?P<t>-?[\d.]+),vdd_val=(?P<v>[\d.]+)"
)
_BUNDLE = {"+".join(_corners.CORNERS[n].sections): n for n in _corners.CORNER_SETS["full"]}


def _sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def harness_corner_id(corner_id: str) -> str | None:
    m = _KLT_CORNER_RE.match(corner_id)
    if not m or m.group("sections") not in _BUNDLE:
        return None
    return f"{_BUNDLE[m.group('sections')]}_{int(m.group('temp'))}c_{float(m.group('v')):.2f}v"


def envelope_points(report: dict) -> dict[str, dict[str, float]]:
    """`{corner_id: {"vptat_v": ...}}` from the report's per-corner values."""
    points: dict[str, dict[str, float]] = {}
    for corner in report.get("corners", []):
        cid = harness_corner_id(corner.get("corner_id", ""))
        if cid is None:
            raise SystemExit(f"unrecognised corner id: {corner.get('corner_id')!r}")
        value = next(
            (m.get("value") for m in corner.get("measurements", []) if m.get("name") == "s1.raw_m_vptat_v"),
            None,
        )
        if value is None:
            raise SystemExit(f"{cid}: the report carries no vptat_v value")
        points[cid] = {"vptat_v": float(value)}
    return points


def log_points(record_id: str) -> dict[str, dict[str, float]]:
    """`{corner_id: {"vptat_v": ...}}` from a record's committed raw logs."""
    points = load_points(analyze_derived.CORNERS_DIR, record_id)
    return {cid: {"vptat_v": p["vptat_v"]} for cid, p in points.items()}


def source_for(record_id: str) -> tuple[dict[str, dict[str, float]], str, Path, str]:
    """``(points, source label, pinned artifact, origin)`` for a record id.

    An envelope report is preferred; a record with committed raw logs is the
    fallback. The pinned artifact is the file whose bytes the model read (the
    envelope report) or, for the logs fallback, the committed Markdown record
    that publishes the same derivation over the same logs -- a single file the
    grader can re-hash, where the logs themselves are a directory.
    """
    report_path = RECORDS_DIR / f"{record_id}-envelope" / "report.json"
    if report_path.is_file():
        report = json.loads(report_path.read_text())
        if report.get("status") != "pass":
            raise SystemExit(
                f"{report_path}: status {report.get('status')!r}; only a passing envelope is derived from"
            )
        return (
            envelope_points(report),
            report_path.relative_to(REPO_ROOT).as_posix(),
            report_path,
            f"klt sim envelope {report['environment']['remote'].get('job_id')}",
        )
    log_dir = analyze_derived.CORNERS_DIR / record_id
    derived = RECORDS_DIR / f"{record_id}-derived.md"
    if not log_dir.is_dir() or not derived.is_file():
        raise SystemExit(
            f"{record_id}: neither records/{record_id}-envelope/report.json nor "
            f"corners/{record_id}/ with records/{record_id}-derived.md exists"
        )
    return (
        log_points(record_id),
        log_dir.relative_to(REPO_ROOT).as_posix(),
        derived,
        "committed raw logs",
    )


def build(record_id: str) -> dict:
    points, rel, pinned, origin = source_for(record_id)
    parsed = analyze_derived.parse_corner_ids(points)
    dropped = sorted(set(points) - set(parsed))
    if dropped:
        raise SystemExit(f"corner ids the harness cannot place on the grid: {dropped}")
    rows = analyze_derived.derive_trimmed(points, parsed)
    unable = [r for r in rows if "trimmed_error_c" not in r]
    if unable:
        raise SystemExit(f"points the model could not derive: {unable}")
    corners = [
        {
            "corner_id": r["corner_id"],
            "status": "pass" if str(r["status"]) == "PASS" else "fail",
            "value": r["trimmed_error_c"],
            "curvature_c": r["curvature_c"],
            "quant_c": r["quant_c"],
            "k25_mvk": r["k25_mvk"],
        }
        for r in rows
    ]
    values = [c["value"] for c in corners]
    worst = max(corners, key=lambda c: abs(c["value"]))
    low = min(corners, key=lambda c: c["value"])
    high = max(corners, key=lambda c: c["value"])
    passing = all(c["status"] == "pass" for c in corners)
    return {
        "schema_version": 1,
        "kind": "model-run",
        "status": "pass" if passing else "fail",
        "method": (
            "sim/temp-accuracy-vt/analyze_derived.py derive_trimmed: for each (process, supply) "
            "group of the source envelope's 108-point grid, K25 = V(PTAT, 25 C) / 298.15 K on that "
            "group's own 25 C point; T_hat(T) = V(PTAT, T) / K25; the trimmed error at every other "
            "temperature is the curvature residual T_hat - T plus the trim ladder's half-LSB "
            "quantisation (harness/montecarlo.py temp_trim_terms, TRIM_LSB_FRAC), summed in the worse "
            "direction. The systematic/corner share of the row; the [3 sigma] local-mismatch share is "
            "sim/temp-accuracy-mc/'s (DR-029). klt does not execute this model."
        ),
        "source": rel,
        "source_kind": origin,
        "spec_row": SPEC_ROW,
        "provenance": {
            "input": {
                "path": {"path": pinned.relative_to(REPO_ROOT).as_posix(), "scope": "repo"},
                "content_hash": _sha256(pinned),
            }
        },
        "measurements": [
            {
                "name": MEASUREMENT,
                "limits": {"min": -LIMIT_C, "max": LIMIT_C},
                "unit": "C",
                "spec_row": SPEC_ROW,
                "status": "pass" if passing else "fail",
                "worst_case": {
                    "corner_id": worst["corner_id"],
                    "value": worst["value"],
                    "margin": LIMIT_C - abs(worst["value"]),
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
    parser.add_argument("record_id", help="a temp-accuracy-vt envelope or a record with committed raw logs")
    parser.add_argument("--write", action="store_true", help=f"write {OUTPUT.relative_to(REPO_ROOT)}")
    args = parser.parse_args(argv)
    envelope = build(args.record_id.removesuffix("-envelope"))
    text = json.dumps(envelope, indent=2) + "\n"
    if not args.write:
        sys.stdout.write(text)
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(text)
    m = envelope["measurements"][0]
    print(f"wrote {OUTPUT.relative_to(REPO_ROOT)}")
    print(f"  {SPEC_ROW}: {m['status']}  worst {m['worst_case']['value']} C at {m['worst_case']['corner_id']}"
          f"  (min {m['min']['value']} at {m['min']['corner_id']}, max {m['max']['value']} at {m['max']['corner_id']})")
    return 0 if envelope["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
