#!/usr/bin/env python3
"""Compare the reset-only benches with their temp_por_top siblings (#835).

    python3 sim/por_top_compare.py

For each ``sim/por-top-*/`` bench, take its newest schematic record and the
newest schematic record of the sibling that runs the same deck on
``temp_por_top``, and print one Markdown row per check: how many of the 81
points pass and the range measured on each top, and how many points pass on
``temp_por_top`` but not on ``por_top``. Exits 1 for a lost pass or a failed
three-pad-only check.

Paired checks use the por_top manifest's limits. The IBIAS bench also
checks reset state and pulse response on the three-pad circuit alone.
A missing measurement does not pass. If a paired check lacks measurements
on either top, or a three-pad-only check has an unmeasured point, the
comparison is incomplete and exits 2 unless a failure already requires exit 1.
At a rounded boundary in an older record, use the recorded decision if
the original bound matches. Report uncertain regradings and exit nonzero.
The two records must name the same open_pdks build (DR-032); the script stops
if they do not. That name is the submitting host's. A batch record must also
report that the fleet runner's model library matched it. Otherwise the pair
gets ranges but no pass counts, and the comparison is incomplete.

The brownout-spurious decisions are regraded over the falling edge only.
A POR_RAW crossing after the edge ends is reported separately and does not
pass, whatever rail voltage it was read at. Each is shown against both the
rising ceiling in the manifest and the falling-threshold ceiling.

A partial ERROR row contributes readings only when its record explicitly
confirms engine completion. Older missing-measurement diagnostics alone leave
that corner unverified and the comparison incomplete.

It reads only committed files and measures nothing itself.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from harness import corners, report
from harness.cliutil import fmt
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

# The five-pad IBIAS bench forces EN and samples both branches before reset
# releases. Its reset voltages describe the load conditions. It applies no pulses.
THREE_PAD_IBIAS_CHECKS = {"resetn_asserted_mv", "resetn_released_v", "dwell_released_us"}

#: rail measurement -> (crossing time, falling-edge length in us), from the
#: PWL sources in the brownout-spurious stimulus.
FALL_WINDOWS = {
    "vdd_at_praw_b1_v": ("t_praw_b1_us", 300.0),
    "vdd_at_praw_b3_v": ("t_praw_b3_us", 1000.0),
    "vdd_at_praw_b6_v": ("t_praw_b6_us", 3000.0),
}
#: spec/target-spec.md#por-vth-fall max. The manifest checks the rising one.
FALLING_CEILING_V = 2.63


def newest_schematic_record(slug: str) -> Path:
    records = {path: path.read_text() for path in (SIM / slug / "records").glob("*.md")}
    schematic = {p: text for p, text in records.items() if "**Netlist provenance**: schematic" in text}
    if slug == "por-ramp-rate":
        candidates = [p for p, text in schematic.items() if "/testbench-floor/" in text]
    elif slug == "por-brownout-slew":
        # A newer run elsewhere in the slew ladder need not have the paired
        # waveform. Before the first matched hold record, the 2.30 mV/us
        # source rung supplies only the original dip readings.
        candidates = [p for p, text in schematic.items() if "/testbench-hold/" in text]
        if not candidates:
            candidates = [p for p, text in schematic.items()
                          if re.search(r"^- \*\*Claim\*\*:.*rung 'e-slew-2\.30mvus'", text, re.M)]
    else:
        candidates = list(schematic)
    if not candidates:
        raise SystemExit(f"sim/{slug}/records: no matching schematic record")
    return max(candidates)


def recorded_checks(text: str) -> dict:
    """Recover the exact limits of a rounded record from its pinned manifest."""
    source = re.search(r"^  - Testbench: .*?, `(sim/[\w./-]+/tb\.json)`$", text, re.M)
    digest = re.search(r"^- Manifest sha256: `([0-9a-f]{64})`$", text, re.M)
    if not (source and digest) or ".." in Path(source[1]).parts:
        return {}
    root = SIM.parent
    manifest = root / source[1]
    data = manifest.read_bytes() if manifest.is_file() else b""
    if hashlib.sha256(data).hexdigest() != digest[1]:
        commit = re.search(r"^- git: `([0-9a-f]{40})`", text, re.M)
        if not commit:
            return {}
        # A shallow checkout or a dirty recorded tree may lack these bytes.
        blob = subprocess.run(["git", "show", f"{commit[1]}:{source[1]}"], cwd=root,
                              capture_output=True)
        if blob.returncode or hashlib.sha256(blob.stdout).hexdigest() != digest[1]:
            return {}
        data = blob.stdout
    return json.loads(data)["checks"]


@dataclass
class Record:
    build: str
    points: dict[str, dict[str, float]]
    exact: bool
    checks: dict
    # Only completed rows were graded by the harness. An ERROR row can still
    # have individual values, but has no recorded per-check decisions.
    failures: dict[str, set[tuple[str, str]]]
    # Legacy measurement-error rows have no verified engine exit. Their point
    # remains in the grid, with no usable readings or per-check decisions.
    unverified_rows: set[str]
    # False for a batch record whose runner models were not shown to match.
    verified: bool = True
    models: str | None = None

    def falling(self, corner: str, name: str) -> str:
        """Classify the crossing time, or report missing or unverified evidence."""
        if corner in self.unverified_rows:
            return "unverified"
        time, end = FALL_WINDOWS[name]
        point = self.points[corner]
        if name not in point or time not in point:
            return "unmeasured"
        return "during" if point[time] <= end else "after"

    def grade(self, corner: str, name: str, check: dict) -> bool | None:
        if corner in self.unverified_rows:
            return None
        value = self.points[corner].get(name)
        if name in FALL_WINDOWS and self.falling(corner, name) != "during":
            return False
        if self.exact or value is None:
            return passes(value, check)
        original = self.checks.get(name, {})
        uncertain = False
        for key in ("min", "max"):
            if key not in check:
                continue
            bound = check[key]
            strict = key == "max" and check.get("exclusive_max", False)
            kind = "exclusive_max" if strict else key
            same_bound = original.get(key) == bound and (
                key == "min" or bool(original.get("exclusive_max")) == strict)
            if same_bound and corner in self.failures:
                if (name, kind) in self.failures[corner]:
                    return False
            elif bound != 0 and value == float(fmt(float(bound))):
                # The legacy format preserves ordering between distinct
                # printed values and never rounds a nonzero reading to zero.
                uncertain = True
            elif not passes(value, {key: bound, "exclusive_max": strict}):
                return False
        return None if uncertain else True


def read_record(path: Path) -> Record:
    text = path.read_text()
    build = re.search(r"open_pdks `([0-9a-f]{40})`", text)
    if not build:
        raise SystemExit(f"{path}: names no open_pdks build")
    names: list[str] = []
    points: dict[str, dict[str, float]] = {}
    failures = {}
    unverified_rows = set()
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] == "corner-id":
            names = cells[1:-1]
            if len(names) != len(set(names)):
                raise SystemExit(f"{path}: duplicate measurement column")
        elif names and re.fullmatch(r"`\w+_-?\d+c_[\d.]+v`", cells[0]):
            corner = cells[0].strip("`")
            if corner in points:
                raise SystemExit(f"{path}: duplicate corner {corner}")
            if len(cells) != len(names) + 2:
                raise SystemExit(f"{path}: malformed measurement row for {corner}")
            values = {}
            for name, cell in zip(names, cells[1:-1]):
                try:
                    value = float(cell)
                    if math.isfinite(value):
                        values[name] = value
                except ValueError:
                    pass  # "n/a": the measurement did not resolve
            status = cells[-1]
            if status == "PASS" or status.startswith("FAIL — "):
                failures[corner] = set(re.findall(r"(\w+) (min|max|exclusive_max)=", status))
            elif status.startswith(report.VERIFIED_PARTIAL_STATUS + " — "):
                missing = cells[1:-1].count("n/a")
                if not values or not missing or len(values) + missing != len(names):
                    raise SystemExit(f"{path}: invalid verified partial measurements for {corner}")
            elif report.legacy_missing_measurement_error(status):
                unverified_rows.add(corner)
                values.clear()
            else:
                raise SystemExit(f"{path}: unverified error row, no completed run for {corner}")
            # Older masks could emit a numeric floor without ever seeing
            # the switch. Neither that bound nor its timestep is evidence.
            for rate in ("1vs", "10vs", "100kvs", "1mvs"):
                if f"switch_rail_{rate}_v" not in values:
                    for key in (f"held_max_{rate}_mv", f"held_excess_{rate}_v", f"edge_step_{rate}_ns"):
                        values.pop(key, None)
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
    exact = report.POINT_PRECISION_NOTE in text.splitlines()
    batch = re.search(r"^- ngspice: batch\b|^- PDK the fleet runner read:", text, re.M)
    matched = re.search(r"^- PDK the fleet runner read: match \(", text, re.M)
    models = re.search(r"^- PDK model library sha256 \(this host\): `([0-9a-f]{64})`", text, re.M)
    return Record(build[1], points, exact, {} if exact else recorded_checks(text), failures,
                  unverified_rows, not batch or bool(matched), models and models[1])


def passes(value: float | None, check: dict) -> bool:
    high = inclusive_max(check)
    return (value is not None
            and value >= check.get("min", float("-inf"))
            and (high is None or value <= high))


def side(record: Record, name: str, grades: dict | None) -> str:
    fall = ({c: record.falling(c, name) for c in record.points}
            if name in FALL_WINDOWS else {})
    values = [p[name] for c, p in record.points.items()
              if name in p and fall.get(c, "during") == "during"]
    absent = ""
    if fall:
        after = sum(v == "after" for v in fall.values())
        unmeasured = sum(v == "unmeasured" for v in fall.values())
        absent = f"; {after} no crossing during fall, {unmeasured} unmeasured"
    if record.unverified_rows:
        absent += f" ({len(record.unverified_rows)} unverified)"
    if not values:
        if grades is not None and fall:
            return f"0/{len(record.points)}{absent}"
        return "not measured" + absent
    span = f"{min(values):g} to {max(values):g}"
    if grades is None:
        return f"{len(values)}/{len(record.points)} measured: {span}{absent}"
    good = sum(v is True for v in grades.values())
    uncertain = sum(v is None and c not in record.unverified_rows for c, v in grades.items())
    note = f" ({uncertain} unresolved at limit)" if uncertain else ""
    return f"{good}/{len(grades)}: {span}{note}{absent}"


def limit(check: dict) -> str:
    low, high = check.get("min"), check.get("max")
    if low is None:
        return f"{'<' if check.get('exclusive_max') else '≤'} {high:g}"
    return f"≥ {low:g}" if high is None else f"{low:g} to {high:g}"


def main() -> int:
    failed = False
    incomplete = False
    print("| Bench | Check | Limit | `temp_por_top` | `por_top` | Passes there, not here |")
    print("|---|---|---|---|---|---|")
    sources = []
    unverified_sources = []
    for bench, sibling in PAIRS.items():
        new_path, old_path = newest_schematic_record(bench), newest_schematic_record(sibling)
        new, old = read_record(new_path), read_record(old_path)
        if new.build != old.build:
            raise SystemExit(f"{new_path.name} is on open_pdks {new.build[:8]} and "
                             f"{old_path.name} on {old.build[:8]}: not comparable (DR-032)")
        if old.models and new.models and old.models != new.models:
            raise SystemExit(f"{new_path.name} and {old_path.name} used different model "
                             "libraries: not comparable (DR-032)")
        sources.append((bench, new_path, sibling, old_path, new.build))
        excluded = new.unverified_rows | old.unverified_rows
        if excluded:
            incomplete = True
            for slug, record in ((bench, new), (sibling, old)):
                if record.unverified_rows:
                    names = ", ".join(f"`{c}`" for c in sorted(record.unverified_rows))
                    unverified_sources.append(f"- `{slug}` has unverified engine completion at {names}.")
        unverified = [top for top, record in (("temp_por_top", old), ("por_top", new))
                      if not record.verified]
        checks = json.loads((SIM / bench / "testbench" / "tb.json").read_text())["checks"]
        rows = [(name, check) for name, check in checks.items()]
        rows += [(name, {**check, "max": FALLING_CEILING_V})
                 for name, check in checks.items() if name in FALL_WINDOWS]
        for name, check in rows:
            if unverified:
                incomplete = True
                print(f"| `{bench}` | `{name}` | {limit(check)} | {side(old, name, None)} "
                      f"| {side(new, name, None)} | not compared: runner models unverified for "
                      f"{' and '.join(unverified)} |")
                continue
            after = {c: new.grade(c, name, check) for c in new.points}
            if bench == "por-top-ibias-sharing" and name in THREE_PAD_IBIAS_CHECKS:
                observed = [after[c] for c, point in new.points.items() if name in point]
                if len(observed) != len(after) or None in observed:
                    incomplete = True
                if False in observed:
                    failed = True
                # A low five-pad RESETn at the forced-EN sample is expected.
                # Show its reading, without grading it as a failed release.
                reference = side(old, name, None) if name == "resetn_released_v" else "—"
                print(f"| `{bench}` | `{name}` | {limit(check)} | {reference} "
                      f"| {side(new, name, after)} | n/a |")
                continue
            before = {c: old.grade(c, name, check) for c in old.points}
            notes = []
            for corner in before:
                if corner in excluded:
                    continue
                if before[corner] is None or after[corner] is None:
                    which = [top for top, grades in (("temp_por_top", before), ("por_top", after))
                             if grades[corner] is None]
                    notes.append(f"`{corner}` (rounded {' and '.join(which)} value at limit, unresolved)")
                    incomplete = True
                elif before[corner] and not after[corner]:
                    v1, v2 = old.points[corner][name], new.points[corner].get(name)
                    pair = f"{v1:g} → " + ("n/a" if v2 is None else f"{v2:g}")
                    if v2 is not None and f"{v1:g}" == f"{v2:g}":
                        pair = f"{v1} (pass) → {v2} (fail)"
                    notes.append(f"`{corner}` ({pair})")
                    failed = True
            if name in FALL_WINDOWS and any(
                    record.falling(c, name) == "unmeasured"
                    for record in (old, new) for c in record.points):
                incomplete = True
            measured = all(any(name in p for p in record.points.values()) for record in (old, new))
            if not measured:
                incomplete = True
            verdict = ", ".join(notes) or ("0" if measured else "n/a")
            if excluded:
                verdict += f" ({len(excluded)} unverified)"
            print(f"| `{bench}` | `{name}` | {limit(check)} | {side(old, name, before)} "
                  f"| {side(new, name, after)} | {verdict} |")
        if bench == "por-top-ibias-sharing":
            for name in ("pgdg_min_1us_burst_v", "resetn_min_1us_burst_v"):
                print(f"| `{bench}` | `{name}` | reported | {side(old, name, None)} "
                      f"| {side(new, name, None)} | n/a |")
    print()
    if "por-top-ibias-sharing" in PAIRS:
        print("In the five-pad IBIAS bench, `asserted` and `released` denote sensor disabled "
              "and sensor enabled. RESETn is low at both samples. "
              "Only the three-pad bench samples an actual release and applies the 1 µs pulses.")
        print()
    for bench, new_path, sibling, old_path, build in sources:
        print(f"- `{bench}` `{new_path.stem}` against `{sibling}` `{old_path.stem}`, "
              f"open_pdks `{build[:8]}`")
    if unverified_sources:
        print()
        print("\n".join(unverified_sources))
    return 1 if failed else (2 if incomplete else 0)


if __name__ == "__main__":
    sys.exit(main())
