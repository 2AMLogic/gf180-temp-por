#!/usr/bin/env python3
"""Compare the reset-only benches with their temp_por_top siblings (#835).

    python3 sim/por_top_compare.py

For each ``sim/por-top-*/`` bench, take its newest schematic record and the
newest schematic record of the sibling that runs the same deck on
``temp_por_top``, and print one Markdown row per check: how many of the 81
points pass and the range measured on each top, and how many points pass on
``temp_por_top`` but not on ``por_top``. Exits 1 if there is any such point.

Both sides are judged against the por_top manifest's limits, which are the
ratified ones. A point with no value for a checked measurement does not pass.
The two records must name the same open_pdks build (DR-032); the script stops
if they do not. It reads only committed files and measures nothing itself.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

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
    return max(found)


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
            points[cells[0].strip("`")] = values
        elif names and points:
            break
    return build.group(1), points


def passes(value: float | None, check: dict) -> bool:
    return (value is not None
            and value >= check.get("min", float("-inf"))
            and value <= check.get("max", float("inf")))


def side(points: dict[str, dict[str, float]], name: str, check: dict) -> str:
    values = {c: v[name] for c, v in points.items() if name in v}
    if not values:
        return "not measured"
    good = sum(passes(p.get(name), check) for p in points.values())
    low, high = min(values, key=values.get), max(values, key=values.get)
    return f"{good}/{len(points)}: {values[low]:g} to {values[high]:g}"


def limit(check: dict) -> str:
    low, high = check.get("min"), check.get("max")
    if low is None:
        return f"≤ {high:g}"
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
        if set(new) != set(old):
            raise SystemExit(f"{new_path.name} and {old_path.name} cover different points")
        sources.append((bench, new_path, sibling, old_path, new_build))
        checks = json.loads((SIM / bench / "testbench" / "tb.json").read_text())["checks"]
        for name, check in checks.items():
            compared = any(name in p for p in old.values())
            worse = [c for c in new if passes(old[c].get(name), check)
                     and not passes(new[c].get(name), check)]
            lost += len(worse)
            verdict = ", ".join(worse) or "0" if compared else "n/a"
            print(f"| `{bench}` | `{name}` | {limit(check)} | {side(old, name, check)} "
                  f"| {side(new, name, check)} | {verdict} |")
    print()
    for bench, new_path, sibling, old_path, build in sources:
        print(f"- `{bench}` `{new_path.stem}` against `{sibling}` `{old_path.stem}`, "
              f"open_pdks `{build[:8]}`")
    return 1 if lost else 0


if __name__ == "__main__":
    sys.exit(main())
