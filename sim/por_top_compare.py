#!/usr/bin/env python3
"""Compare the reset-only benches with their temp_por_top siblings (#835).

    python3 sim/por_top_compare.py

For each ``sim/por-top-*/`` bench, take its newest schematic record and the
newest schematic record of the sibling that runs the same deck on
``temp_por_top``, and print one Markdown row per check: how many of the 81
points pass and the range measured on each top, and how many points pass on
``temp_por_top`` but not on ``por_top``. Exits 1 if there is any such point.

Both sides use the por_top manifest's limits for each check. A point with no value for a checked measurement does not pass.
The two records must name the same open_pdks build (DR-032); the script stops
if they do not. It reads only committed files and measures nothing itself.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from harness import corners
from harness.testbench import inclusive_max

SIM = Path(__file__).resolve().parent

#: reset-only bench -> the bench that runs the same measurements on temp_por_top
PAIRS = {
    "por-top-vth": "por-vth",
    "por-top-ramp-rate": "por-ramp-rate",
    "por-top-brownout": "por-brownout",
    "por-top-brownout-slew": "por-brownout-slew",
    "por-top-brownout-spurious": "por-brownout-spurious",
    "por-top-glitch": "por-glitch",
    "por-top-release": "temp-por-top-release",
    "por-top-ibias-sharing": "por-output-chain-ibias-sharing",
}


def newest_schematic_record(slug: str) -> Path:
    found = [p for p in (SIM / slug / "records").glob("*.md")
             if "**Netlist provenance**: schematic" in p.read_text()]
    if not found:
        raise SystemExit(f"sim/{slug}/records: no schematic record")
    latest = max(found)
    if slug == "por-ramp-rate" and "/testbench-floor/" not in latest.read_text():
        raise SystemExit(f"{latest}: rerun por-ramp-rate/testbench-floor for the matched floor readings")
    return latest


def read_record(path: Path) -> tuple[str, dict[str, dict[str, float]]]:
    """``(open_pdks commit, {corner-id: {measurement: value}})`` of a record."""
    text = path.read_text()
    build = re.search(r"open_pdks `([0-9a-f]{40})`", text)
    if not build:
        raise SystemExit(f"{path}: names no open_pdks build")
    names: list[str] = []
    points: dict[str, dict[str, float]] = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] == "corner-id":
            names = cells[1:-1]
        elif names and re.fullmatch(r"`\w+_-?\d+c_[\d.]+v`", cells[0]):
            values = {}
            for name, cell in zip(names, cells[1:]):
                try:
                    values[name] = float(cell)
                except ValueError:
                    pass  # "n/a": the measurement did not resolve
            corner = cells[0].strip("`")
            status = cells[-1]
            # The harness blanks the whole row when one .meas of a completed
            # run does not resolve. That is a measurement miss (counted as not
            # passing), not a lost submission.
            unresolved = status.startswith(
                "ERROR — klt corner status 'error' [derived_input_unavailable, measurement]")
            if (status.startswith("ERROR") and not values and not unresolved) or status.startswith((
                "ERROR — klt sim refused or failed", "ERROR — klt sim returned no JSON",
                "ERROR — klt sim returned output that is not a JSON report",
                "ERROR — batch run returned no outcome", "ERROR — not expressible as a klt sim request",
            )):
                raise SystemExit(f"{path}: fleet returned no measurement report for {corner}")
            if corner in points:
                raise SystemExit(f"{path}: duplicate corner {corner}")
            points[corner] = values
        elif names and points:
            break
    required = {p.corner_id for p in corners.build_grid(
        corners.resolve_corners(["full"]), corners.DEFAULT_TEMPERATURES_C, corners.supply_points()
    )}
    if points.keys() != required:
        missing = ", ".join(sorted(required - points.keys())) or "none"
        extra = ", ".join(sorted(points.keys() - required)) or "none"
        raise SystemExit(f"{path}: expected the full 81-point grid (missing: {missing}, extra: {extra})")
    return build.group(1), points


def passes(value: float | None, check: dict) -> bool:
    high = inclusive_max(check)
    return (value is not None
            and value >= check.get("min", float("-inf"))
            and (high is None or value <= high))


def side(points: dict[str, dict[str, float]], name: str, check: dict | None) -> str:
    values = {c: v[name] for c, v in points.items() if name in v}
    if not values:
        return "not measured"
    span = f"{min(values.values()):g} to {max(values.values()):g}"
    if check is None:
        return f"{len(values)}/{len(points)} measured: {span}"
    good = sum(passes(p.get(name), check) for p in points.values())
    return f"{good}/{len(points)}: {span}"


def limit(check: dict) -> str:
    low, high = check.get("min"), check.get("max")
    if low is None:
        return f"{'<' if check.get('exclusive_max') else '≤'} {high:g}"
    return f"≥ {low:g}" if high is None else f"{low:g} to {high:g}"


def main() -> int:
    lost = 0
    print("| Bench | Check | Limit | `temp_por_top` | `por_top` | Passes there, not here |")
    print("|---|---|---|---|---|---|")
    sources = []
    for bench, sibling in PAIRS.items():
        new_path, old_path = newest_schematic_record(bench), newest_schematic_record(sibling)
        (new_build, new), (old_build, old) = read_record(new_path), read_record(old_path)
        if new_build != old_build:
            raise SystemExit(f"{new_path.name} is on open_pdks {new_build[:8]} and "
                             f"{old_path.name} on {old_build[:8]}: not comparable (DR-032)")
        sources.append((bench, new_path, sibling, old_path, new_build))
        checks = json.loads((SIM / bench / "testbench" / "tb.json").read_text())["checks"]
        for name, check in checks.items():
            compared = any(name in p for p in old.values())
            worse = []
            for corner, readings in new.items():
                before = old[corner].get(name)
                after = readings.get(name)
                if passes(before, check) and not passes(after, check):
                    value = "n/a" if after is None else f"{after:g}"
                    worse.append(f"`{corner}` ({before:g} → {value})")
            lost += len(worse)
            verdict = ", ".join(worse) or ("0" if compared else "n/a")
            print(f"| `{bench}` | `{name}` | {limit(check)} | {side(old, name, check)} "
                  f"| {side(new, name, check)} | {verdict} |")
        if bench == "por-top-ibias-sharing":
            for name in ("pgdg_min_1us_burst_v", "resetn_min_1us_burst_v"):
                print(f"| `{bench}` | `{name}` | reported | {side(old, name, None)} "
                      f"| {side(new, name, None)} | n/a |")
    print()
    for bench, new_path, sibling, old_path, build in sources:
        print(f"- `{bench}` `{new_path.stem}` against `{sibling}` `{old_path.stem}`, "
              f"open_pdks `{build[:8]}`")
    return 1 if lost else 0


if __name__ == "__main__":
    sys.exit(main())
