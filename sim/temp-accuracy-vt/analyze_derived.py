#!/usr/bin/env python3
"""Derive spec/target-spec.md#temp-accuracy-trimmed (and the published V(T)
summary) from a `temp-accuracy-vt` record's own raw per-point logs.

    python3 sim/temp-accuracy-vt/analyze_derived.py <record-id> [--write]

WHY THIS EXISTS (read before touching the numbers)

The wave-1 trim is not a runtime knob. `design/temp_core.md` ("Trim: single
25 C gain trim") specifies a 6-bit binary-weighted short-out ladder on `R2`
whose switch gates are **strapped by metal-1 mask option**, code `100000b`,
already baked into `design/netlist/temp_core.spice` (XSW5's gate to VDD,
XSW4..XSW0's to VSS). No 25 C calibration can select another setting, so
`temp-accuracy-trimmed` is graded on the shipped strap: the measured PTAT
reading converted through the one published transfer `V(PTAT) = K0 * T`
(DR-037). Nothing is renormalised per corner and no trim-step allowance is
added. A selectable-code model would first have to show how the circuit
realises the selected code.

This is a DERIVATION FROM RECORDED EVIDENCE, not a substitute for it. The
source record keeps its own checks and its own PASS/FAIL and remains the
primary evidence; this script only re-reads its raw `m_*` measurements. It
is committed and re-runnable so the numbers are reproducible per CLAUDE.md's
"no claim without a testbench" rule: re-running it against the same
record-id reproduces the identical table, and running it against a
superseding record-id re-derives it from fresh data.

WHAT IT COMPUTES

1. **`#temp-accuracy-trimmed`**. At every point of the grid, 25 C included,
   the signed error of the code-32 strap is `V(PTAT,T) / K0 - T`. A common
   gain error therefore appears in the result instead of being divided out.

2. **`#temp-vt-transfer` published summary.** The per-point `ptat_k_mvk` and
   `vptat_v`/`vctat_v` columns are already in the source record; what a
   *published characteristic* additionally needs is the cross-point form of
   them — `K0` at the 25 C reference and its spread over corners, the CTAT
   slope in mV/C from each corner's -40/+125 C endpoints, and the output
   range of both pads over the grid. All are pure cross-point reductions of
   the same data.

3. **`#temp-supply-sensitivity` strict cross-check.** The source record
   measures this per point against an identical DUT held at `vdd_nom` in the
   same run, and checks it at +/-0.33 C. That is the bound as target-spec.md
   parenthesises it ("<=0.33 C across the +/-10 % window") applied to each
   rail extreme separately. The stricter reading of the same row — total
   peak-to-peak across the whole 2.97-3.63 V window at one (corner,
   temperature) — is reported here so the row is judged on both readings and
   neither is quietly the convenient one.

None of the three needs a fresh circuit simulation; all three are reductions
of data the source record already collected. The grid carries 25 C on top of
the three ratified temperature anchors for the K25 summary in item 2.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

EXPERIMENT_DIR = Path(__file__).resolve().parent
CORNERS_DIR = EXPERIMENT_DIR / "corners"
RECORDS_DIR = EXPERIMENT_DIR / "records"

sys.path.insert(0, str(EXPERIMENT_DIR.parent))

from harness import evidence_store  # noqa: E402
from harness.cliutil import add_author_arg, now_iso, write_derived_record  # noqa: E402
from harness.corners import (  # noqa: E402
    DEFAULT_TEMPERATURES_C,
    build_grid,
    parse_corner_id,
    resolve_corners,
    supply_points,
)
from harness.montecarlo import TRIM_REFERENCE_K  # noqa: E402
from harness.report import RecordExists, source_provenance  # noqa: E402
from harness.runner import load_points, raw_logs_for  # noqa: E402

# design/temp_core.md "V(T) transfer and output range": the declared nominal
# transfer constant, K0 = 4.308842 mV/K (tt, 25 C), published as
# spec/target-spec.md#temp-vt-transfer. Used for the fixed-strap error and the
# supply cross-check.
K0 = 4.308842e-3

TARGET_TRIMMED_C = 1.5  # spec/target-spec.md#temp-accuracy-trimmed (stretch)
TARGET_SUPPLY_C = 0.33  # spec/target-spec.md#temp-supply-sensitivity

# The grid every derivation needs: all process corners and supplies at the
# ratified temperatures plus the 25 C plane.
GRID = build_grid(
    resolve_corners(["full"]), (*DEFAULT_TEMPERATURES_C, 25), supply_points()
)

def parse_corner_ids(points: dict[str, dict[str, float]]) -> dict[str, tuple[str, float, str]]:
    """Map each parseable corner id to its ``(process, temp_c, supply)``.

    Ids that are not in the harness's ratified naming are dropped, so the
    derivations below only ever group points they can place on the grid.
    """
    parsed: dict[str, tuple[str, float, str]] = {}
    for corner_id in points:
        fields = parse_corner_id(corner_id)
        if fields is not None:
            parsed[corner_id] = fields
    return parsed


def grid_problems(points: dict[str, dict[str, float]]) -> list[str]:
    """Why ``points`` is not the whole grid with both pad readings, if it is not.

    The derivations only visit the points they are given, so without this an
    absent corner or reading would shrink the tally and still read as PASS.
    """
    expected = {p.corner_id for p in GRID}
    problems = [f"{cid}: missing corner" for cid in sorted(expected - points.keys())]
    problems += [f"{cid}: unexpected corner" for cid in sorted(points.keys() - expected)]
    for cid in sorted(expected & points.keys()):
        for name in ("vptat_v", "vctat_v"):
            if not math.isfinite(points[cid].get(name, math.nan)):
                problems.append(f"{cid}: no finite {name} measurement")
    return problems


# --------------------------------------------------------------------------
# 1. temp-accuracy-trimmed
# --------------------------------------------------------------------------


def derive_trimmed(points, parsed) -> list[dict]:
    """One row per point: the signed error of the shipped code-32 strap."""
    rows: list[dict] = []
    for corner_id, (process, temp_c, supply) in sorted(
        parsed.items(), key=lambda item: (item[1][0], item[1][2], item[1][1])
    ):
        row = {"process": process, "supply": supply, "temp_c": temp_c}
        if "vptat_v" not in points[corner_id]:
            row["status"] = f"{corner_id}: no vptat_v measurement"
        else:
            vptat_v = points[corner_id]["vptat_v"]
            error = vptat_v / K0 - (temp_c + 273.15)
            row.update(
                corner_id=corner_id,
                vptat_v=vptat_v,
                trimmed_error_c=error,
                status="PASS"
                if abs(error) <= TARGET_TRIMMED_C
                else f"FAIL (|{error:.4f}| > {TARGET_TRIMMED_C})",
            )
        rows.append(row)
    return rows


# --------------------------------------------------------------------------
# 2. temp-vt-transfer published summary
# --------------------------------------------------------------------------


def derive_vt(points, parsed) -> dict:
    """Cross-point reductions of the published V(T) characteristic."""
    k25: list[tuple[float, str]] = []
    ctat_slope: list[tuple[float, str]] = []
    ptat_all: list[tuple[float, str]] = []
    ctat_all: list[tuple[float, str]] = []
    ctat_27: list[tuple[float, str]] = []

    for corner_id, (_process, temp_c, _supply) in parsed.items():
        measured = points[corner_id]
        if "vptat_v" in measured:
            ptat_all.append((measured["vptat_v"], corner_id))
        if "vctat_v" in measured:
            ctat_all.append((measured["vctat_v"], corner_id))
        if abs(temp_c - 25.0) < 1e-6 and "vptat_v" in measured:
            k25.append((measured["vptat_v"] / TRIM_REFERENCE_K * 1e3, corner_id))
        if abs(temp_c - 27.0) < 1e-6 and "vctat_v" in measured:
            ctat_27.append((measured["vctat_v"], corner_id))

    groups: dict[tuple[str, str], dict[float, str]] = {}
    for corner_id, (process, temp_c, supply) in parsed.items():
        groups.setdefault((process, supply), {})[temp_c] = corner_id
    for (process, supply), by_temp in sorted(groups.items()):
        cold, hot = by_temp.get(-40.0), by_temp.get(125.0)
        if cold and hot and "vctat_v" in points[cold] and "vctat_v" in points[hot]:
            slope = (points[hot]["vctat_v"] - points[cold]["vctat_v"]) / 165.0 * 1e3
            ctat_slope.append((slope, f"{process}@{supply}V"))

    def span(samples):
        if not samples:
            return None
        lo, hi = min(samples), max(samples)
        return {"min": lo[0], "min_at": lo[1], "max": hi[0], "max_at": hi[1]}

    return {
        "k25_mvk": span(k25),
        "ctat_slope_mvc": span(ctat_slope),
        "ptat_range_v": span(ptat_all),
        "ctat_range_v": span(ctat_all),
        "ctat_27_v": span(ctat_27),
    }


# --------------------------------------------------------------------------
# 3. temp-supply-sensitivity, strict full-window reading
# --------------------------------------------------------------------------


def derive_supply_window(points, parsed) -> list[dict]:
    """Peak-to-peak reported-temperature shift across the whole +/-10 % window."""
    groups: dict[tuple[str, float], list[str]] = {}
    for corner_id, (process, temp_c, _supply) in parsed.items():
        groups.setdefault((process, temp_c), []).append(corner_id)

    rows: list[dict] = []
    for (process, temp_c), corner_ids in sorted(groups.items()):
        values = [
            (points[cid]["vptat_v"], parsed[cid][2])
            for cid in corner_ids
            if "vptat_v" in points[cid]
        ]
        if len(values) < 2:
            continue
        lo, hi = min(values), max(values)
        pp_c = (hi[0] - lo[0]) / K0
        rows.append(
            {
                "process": process,
                "temp_c": temp_c,
                "n_supplies": len(values),
                "pp_c": pp_c,
                "lo_at": lo[1],
                "hi_at": hi[1],
                "status": "PASS"
                if pp_c <= TARGET_SUPPLY_C
                else f"FAIL ({pp_c:.4f} > {TARGET_SUPPLY_C})",
            }
        )
    return rows


# --------------------------------------------------------------------------
# write-up
# --------------------------------------------------------------------------


def _tally(rows: list[dict]) -> tuple[int, int]:
    scored = [r for r in rows if "corner_id" in r or "pp_c" in r]
    failed = [r for r in scored if str(r.get("status", "")).startswith("FAIL")]
    return len(scored), len(failed)


def _extreme(rows: list[dict], key: str):
    scored = [r for r in rows if key in r]
    if not scored:
        return None, None
    return (
        min(scored, key=lambda r: r[key]),
        max(scored, key=lambda r: r[key]),
    )


def render(record_id: str, trimmed, vt, supply, when: str, author: str) -> str:
    n_trim, n_trim_fail = _tally(trimmed)
    n_sup, n_sup_fail = _tally(supply)
    lo, hi = _extreme(trimmed, "trimmed_error_c")
    overall = "PASS" if (n_trim_fail == 0 and n_sup_fail == 0) else "FAIL"
    logs = raw_logs_for(CORNERS_DIR, record_id)
    logs_cited = f"`{logs.citation}`" + (
        ", which names the logs in the artifact store" if logs.stored else ""
    )
    raw_logs_link = f"`{logs.citation}`" + (
        " (fetched from the artifact store it names)" if logs.stored else ""
    )

    out: list[str] = [
        f"# Record {record_id}-derived",
        "",
        f"- **Record ID**: `{record_id}-derived`",
        "- **Claim**: `spec/target-spec.md#temp-accuracy-trimmed` — temperature "
        "error with the wave-1 trim setting "
        "([`temp-trim-strategy`](../../../spec/target-spec.md#temp-trim-strategy), "
        "metal-strapped code `100000b`, DR-037), ±1.5 °C stretch, `[3σ]`. "
        "Also carries the published cross-point reductions of "
        "`spec/target-spec.md#temp-vt-transfer` (K₀ at the 25 °C reference, "
        "CTAT slope, output range) and a stricter full-window reading of "
        "`spec/target-spec.md#temp-supply-sensitivity` than the per-point "
        "check in the source record.",
        f"- **Netlist provenance**: **derivation, not a fresh simulation** — "
        f"computed by `sim/temp-accuracy-vt/analyze_derived.py` from the raw "
        f"per-point `m_*` measurements of record `{record_id}` "
        f"({logs_cited}), whose own **Netlist provenance** field reads: "
        f"{source_provenance(EXPERIMENT_DIR, record_id)} "
        f"The source record keeps its own checks and its own PASS/FAIL and "
        f"remains the primary evidence.",
        "- **Corner matrix run**: inherited verbatim from the source record — "
        "9 process corners × 4 temperatures (−40, **25**, 27, 125 °C) × 3 "
        "supplies (2.97/3.30/3.63 V) = 108 points, i.e. the full 81-point "
        "mandated grid plus the 25 °C plane.",
        "- **Statistical convention**: N/A — deterministic corners only "
        "(`sw_stat_mismatch=0`). `temp-accuracy-trimmed` is a `[3σ]` row, so "
        "this bounds its **systematic/corner share only**; the mismatch share "
        "is #15's Monte Carlo job and target-spec.md marks the row "
        "`conditional #15` for that reason.",
        "- **Result**:",
        "",
        "### `spec/target-spec.md#temp-accuracy-trimmed` — ±1.5 °C (stretch)",
        "",
        "Signed error of the shipped code-32 strap through the published "
        f"transfer, `V(PTAT,T) / K₀ − T` with `K₀ = {K0 * 1e3:.6f} mV/K`. No "
        "per-corner calibration and no trim-step allowance is applied.",
        "",
        "| process | supply (V) | T (°C) | V(PTAT) (V) | error (°C) | status |",
        "|---|---|---|---|---|---|",
    ]
    for row in trimmed:
        if "corner_id" not in row:
            out.append(
                f"| `{row['process']}` | {row['supply']} | {row['temp_c']:g} | — | — | {row['status']} |"
            )
            continue
        out.append(
            f"| `{row['process']}` | {row['supply']} | {row['temp_c']:g} | "
            f"{row['vptat_v']:.6f} | {row['trimmed_error_c']:+.4f} | {row['status']} |"
        )
    out.append("")
    if lo and hi:
        out.append(
            f"**Worst case: {lo['trimmed_error_c']:+.4f} °C (`{lo['corner_id']}`) … "
            f"{hi['trimmed_error_c']:+.4f} °C (`{hi['corner_id']}`)** against the "
            f"±{TARGET_TRIMMED_C} °C stretch — "
            f"{max(abs(lo['trimmed_error_c']), abs(hi['trimmed_error_c'])) / TARGET_TRIMMED_C * 100:.0f} % "
            f"of the budget consumed by the systematic/corner share. The local "
            f"mismatch share is not included (DR-029)."
        )
        out.append("")
    out.append(f"**{n_trim - n_trim_fail}/{n_trim} points within ±{TARGET_TRIMMED_C} °C.**")

    out += [
        "",
        "### `spec/target-spec.md#temp-vt-transfer` — published cross-point reductions",
        "",
        "| Quantity | Min | Max |",
        "|---|---|---|",
    ]
    labels = {
        "k25_mvk": "K₂₅ = V(PTAT)/298.15 K at 25 °C (mV/K)",
        "ctat_slope_mvc": "CTAT slope over −40…125 °C (mV/°C)",
        "ptat_range_v": "PTAT output range over the grid (V)",
        "ctat_range_v": "CTAT output range over the grid (V)",
        "ctat_27_v": "CTAT at 27 °C (V)",
    }
    for key, label in labels.items():
        span = vt.get(key)
        if not span:
            out.append(f"| {label} | — | — |")
            continue
        out.append(
            f"| {label} | {span['min']:.6g} (`{span['min_at']}`) | "
            f"{span['max']:.6g} (`{span['max_at']}`) |"
        )

    out += [
        "",
        "### `spec/target-spec.md#temp-supply-sensitivity` — strict full-window reading",
        "",
        "The source record checks each rail extreme against its own nominal-rail "
        "reference DUT at ±0.33 °C. This is the stricter reading of the same row: "
        "total peak-to-peak across the whole 2.97–3.63 V window at one (corner, "
        "temperature), against the same 0.33 °C figure (= 0.5 °C/V × 0.66 V).",
        "",
        "| process | T (°C) | supplies | peak-to-peak (°C) | min at | max at | status |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in supply:
        out.append(
            f"| `{row['process']}` | {row['temp_c']:g} | {row['n_supplies']} | "
            f"{row['pp_c']:.4f} | {row['lo_at']} V | {row['hi_at']} V | {row['status']} |"
        )
    out += [
        "",
        f"**{n_sup - n_sup_fail}/{n_sup} (corner, temperature) groups within "
        f"±{TARGET_SUPPLY_C} °C peak-to-peak.**",
        "",
        f"  - **Overall: {overall}**",
        "",
        "A miss in either table is recorded and owned, not relaxed to pass — "
        "CLAUDE.md and `spec/target-spec.md` §5, the same convention the "
        "already-owned `por-iq` overrun follows.",
        "",
        "- **Links**:",
        f"  - Source record: `sim/temp-accuracy-vt/records/{record_id}.md`",
        f"  - Raw logs derived from: {raw_logs_link}",
        "  - Derivation script: `sim/temp-accuracy-vt/analyze_derived.py`",
        "  - Testbench: `sim/temp-accuracy-vt/testbench/tb.json`, "
        "`sim/temp-accuracy-vt/testbench/tb_temp_accuracy_vt.spice`",
        f"- **Timestamp / author**: {when}, {author}",
        "- **Supersedes**: (none — first derived record for this claim; the "
        "design-intent curvature figure in `design/temp_core.md` came from "
        "`sim/temp-core-designer-check/`'s idealised-500 nA-source grid and is "
        "not a record this one replaces)",
        "",
    ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Derive temp-accuracy-trimmed from a temp-accuracy-vt record."
    )
    parser.add_argument("record_id", help="the temp-accuracy-vt <record-id> to derive from")
    parser.add_argument(
        "--write",
        action="store_true",
        help="write records/<record-id>-derived.md (default: print to stdout)",
    )
    add_author_arg(parser)
    args = parser.parse_args(argv)

    try:
        points = load_points(CORNERS_DIR, args.record_id)
    except evidence_store.EvidenceStoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    problems = grid_problems(points)
    if problems:
        print(
            f"error: record {args.record_id} is incomplete evidence "
            f"({len(problems)} problems): " + "; ".join(problems[:5]),
            file=sys.stderr,
        )
        return 2
    parsed = parse_corner_ids(points)

    trimmed = derive_trimmed(points, parsed)
    vt = derive_vt(points, parsed)
    supply = derive_supply_window(points, parsed)

    when = now_iso()
    text = render(args.record_id, trimmed, vt, supply, when, args.author)

    if args.write:
        try:
            out_path = write_derived_record(
                text, RECORDS_DIR, f"{args.record_id}-derived.md"
            )
        except RecordExists as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(f"wrote {out_path}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
