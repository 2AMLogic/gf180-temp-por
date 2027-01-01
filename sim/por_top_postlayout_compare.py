#!/usr/bin/env python3
"""Compare ``por_top``'s post-layout records with its schematic records (#836).

    python3 sim/por_top_postlayout_compare.py > design/por_top_postlayout.md

For each of the seven reset-row benches, take the schematic record #836 names
as the baseline and the newest extracted record, and grade both with the
bench manifest's limits at the same 81 PVT coordinates. Prints a Markdown
table of pass counts and ranges, then every miss and lost pass with both
readings. It reads only committed files and measures nothing itself.

Record reading and grading are ``sim/por_top_compare.py``'s. Exits 1 if a
pass was lost, 2 if the comparison is incomplete (an unmeasured or unverified
point) and no pass was lost.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import por_top_compare as ptc

SIM = Path(__file__).resolve().parent

#: bench -> the schematic record the post-layout run is compared against.
BASELINES = {
    "por-top-vth": "20261231-042601-8f229ee",
    "por-top-ramp-rate": "20261231-112146-6a5e7f9",
    "por-top-brownout-slew": "20261231-112146-6a5e7f9",
    "por-top-release": "20261231-112146-6a5e7f9",
    "por-top-brownout": "20261231-124224-2b7ab6c",
    "por-top-brownout-spurious": "20261231-124245-2b7ab6c",
    "por-top-glitch": "20261231-043723-179120c",
}

UNITS = (
    ("_mv", "mV"), ("_ua", "µA"), ("_na", "nA"), ("_us", "µs"), ("_ms", "ms"),
    ("_ns", "ns"), ("_v", "V"),
)


def unit(name: str) -> str:
    for suffix, label in UNITS:
        if name.endswith(suffix):
            return label
    return ""


def newest_extracted(slug: str) -> Path:
    found = [
        path for path in (SIM / slug / "records").glob("*.md")
        if "**Netlist provenance**: extracted" in path.read_text()
    ]
    if not found:
        raise SystemExit(f"sim/{slug}/records: no extracted record")
    return max(found)


def reading(record: ptc.Record, corner: str, name: str) -> str:
    if corner in record.unverified_rows:
        return "unverified"
    value = record.points[corner].get(name)
    text = "not measured" if value is None else f"{value:g}"
    if name in ptc.FALL_WINDOWS and record.falling(corner, name) == "after":
        text += " (crossing after the falling edge)"
    return text


def main() -> int:
    lost_any = False
    incomplete = False
    rows, details, sources = [], [], []
    provisional = []
    for bench, baseline in BASELINES.items():
        old_path = SIM / bench / "records" / f"{baseline}.md"
        new_path = newest_extracted(bench)
        old, new = ptc.read_record(old_path), ptc.read_record(new_path)
        if old.build != new.build:
            raise SystemExit(f"{bench}: open_pdks {old.build[:8]} against {new.build[:8]}")
        if not (old.verified and new.verified):
            raise SystemExit(f"{bench}: fleet runner models unverified")
        if old.models and new.models and old.models != new.models:
            raise SystemExit(f"{bench}: different model libraries")
        for side, record, path in (("schematic", old, old_path), ("extracted", new, new_path)):
            if record.dirty:
                provisional.append(f"- `{bench}` {side} `{path.stem}`")
        sources.append(
            f"| `{bench}` | `{old_path.stem}` | `{new_path.stem}` | `{new.build}` "
            f"| {len(old.unverified_rows)} | {len(new.unverified_rows)} |"
        )
        checks = json.loads((SIM / bench / "testbench" / "tb.json").read_text())["checks"]
        graded = list(checks.items())
        graded += [
            (name, {**check, "max": ptc.FALLING_CEILING_V})
            for name, check in checks.items() if name in ptc.FALL_WINDOWS
        ]
        for name, check in graded:
            before = {c: old.grade(c, name, check) for c in old.points}
            after = {c: new.grade(c, name, check) for c in new.points}
            lost = [c for c in sorted(before) if before[c] and after[c] is False]
            existing = [c for c in sorted(before) if before[c] is False and after[c] is False]
            gained = [c for c in sorted(before) if before[c] is False and after[c]]
            unknown = [c for c in sorted(before) if before[c] is None or after[c] is None]
            missing = [
                c for c in sorted(before)
                if c not in old.unverified_rows | new.unverified_rows
                and (name not in old.points[c] or name not in new.points[c])
            ]
            unmeasured = "/".join(
                str(sum(1 for c in record.points
                        if c not in record.unverified_rows
                        and name not in record.points[c]))
                for record in (old, new)
            )
            lost_any |= bool(lost)
            incomplete |= bool(unknown or missing)
            bound = f"{ptc.limit(check)} {unit(name)}".strip()
            rows.append(
                f"| `{bench}` | `{name}` | {bound} | {ptc.side(old, name, before)} "
                f"| {ptc.side(new, name, after)} | {len(lost)} | {len(existing)} "
                f"| {len(gained)} | {len(unknown)} | {unmeasured} |"
            )
            for title, corners in (
                ("Lost pass", lost), ("Existing miss", existing),
                ("Miss on the schematic only", gained), ("Not comparable", unknown),
            ):
                if corners:
                    details.append(
                        f"\n**{title}** — `{bench}` `{name}`, limit {bound}, "
                        f"{len(corners)} point(s). Schematic → extracted:\n"
                    )
                    details.append("; ".join(
                        f"`{c}` {reading(old, c, name)} → {reading(new, c, name)}"
                        for c in corners
                    ))
    print("""# `por_top` post-layout comparison

Generated by `python3 sim/por_top_postlayout_compare.py` (#836).
See the [summary](por_top.md#post-layout-results) for the interpretation.
"Lost" counts points that pass on the schematic and miss on the extracted
netlist. "Existing miss" counts points that miss on both. "No reading"
counts verified points without the measurement on each side.
""")
    if provisional:
        print("**Provisional results and deltas.** The following runs were taken against a")
        print("dirty working tree. Use their results and comparisons for qualitative")
        print("findings only. They are not citable as clean-tree results.\n")
        print("\n".join(provisional))
        print()
    print("| Bench | Schematic record | Extracted record | open_pdks "
          "| Unverified, schematic | Unverified, extracted |")
    print("|---|---|---|---|---:|---:|")
    print("\n".join(sources))
    print()
    print("| Bench | Check | Limit | Schematic | Extracted | Lost | Existing miss "
          "| Gained | Not comparable | No reading (sch./ext.) |")
    print("|---|---|---|---|---|---:|---:|---:|---:|---:|")
    print("\n".join(rows))
    print("\n".join(details))
    return 1 if lost_any else (2 if incomplete else 0)


if __name__ == "__main__":
    sys.exit(main())
