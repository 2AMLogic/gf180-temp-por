"""Read a dwell run's fleet reports using the same gates as the submitting harness."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import groupby
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

NAME_RE = re.compile(r"^d_(?P<variant>[a-z]+)__(?P<bias>[a-z]+)__(?P<point>[a-z]+(?:_[a-z]+)*_[-0-9]+c_[0-9.]+v)(?:__(?P<width>\d+(?:\.\d+)?)us)?$")


def check_retained_fleet(batch):
    """Check the whole run before any resume worker can submit or overwrite a job."""
    from harness import klt_batch

    for path in sorted(batch.stage_root.glob("*/report.json")):
        report = json.loads(path.read_text())
        try:
            klt_batch._fleet_gate(report, batch)
        except klt_batch.BatchRunFatal as exc:
            batch.halted = f"retained {path.parent.name}: {exc}"
            raise
        except klt_batch.BatchResultError:
            continue  # An ordinary rejected report can still be retried.


@dataclass
class DeckEvidence:
    report: dict | None = None
    request_dir: str = ""
    corner: dict | None = None
    rejection: str = ""

    @property
    def raw_log(self) -> Path | None:
        return Path(self.corner["artifacts"]["log"]) if self.corner is not None else None


def read_events(paths):
    events = defaultdict(list)
    for path in paths:
        for line in path.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                events[row["deck"]].append(row)
    return events


def collect_evidence(ctrl: Path, events=None, *, batch=None, require_event=True) -> dict[str, DeckEvidence]:
    """Replay original request groups and select each deck's own successful corner.

    Job membership includes failed siblings. The per-deck report selects which
    job supplied that deck, even after a sibling has moved to a retry job.
    """
    from harness import klt_batch
    from harness.pdk import find_pdk

    if batch is None:
        batch = klt_batch.BatchConfig(pdk=find_pdk(), stage_root=ctrl / "batch")
    check_retained_fleet(batch)
    stages = {}
    members = defaultdict(set)
    # Earlier runs recorded group membership in per-deck reports and events.
    decks = {}
    for name, history in (events or {}).items():
        if NAME_RE.fullmatch(name):
            decks[name] = DeckEvidence()
            for row in history:
                if row.get("job") and row["event"] in ("accepted", "reuse", "retry", "failed"):
                    members[row["job"]].add(name)

    for directory in sorted(batch.stage_root.glob("d_*")):
        path = directory / "report.json"
        report = json.loads(path.read_text()) if path.is_file() else None
        job = (report or {}).get("environment", {}).get("remote", {}).get("job_id")
        if job and (directory / "body.spice").is_file():
            if job in stages:
                raise ValueError(f"multiple staged requests claim fleet job {job}")
            stages[job] = (directory, report)
        if NAME_RE.fullmatch(directory.name):
            decks[directory.name] = DeckEvidence(report)
            if job:
                members[job].add(directory.name)

    with TemporaryDirectory() as tmp:
        for job, (directory, report) in stages.items():
            roster = directory / "members.json"
            names = members[job]
            if roster.is_file():
                saved = json.loads(roster.read_text())
                if saved["job"] == job:
                    names = saved["decks"]
            units = []
            for name in sorted(names):
                if not NAME_RE.fullmatch(name):
                    raise ValueError(f"{directory}: invalid dwell deck name {name!r}")
                deck = ctrl / "decks" / f"{name}.spice"
                evidence = decks.get(name)
                if evidence and evidence.report == report:
                    evidence.request_dir = directory.name
                if not deck.is_file():
                    continue
                units.append(klt_batch.translate_deck(
                    deck.read_text(), key=name, log_path=Path(tmp) / f"{name}.log",
                    pdk=batch.pdk, deck_dir=deck.parent, extra_init=klt_batch.compat_init_lines()))
            if len(units) != len(names) or not units:
                continue  # Cannot replay the original request with a missing deck.
            try:
                outcomes = klt_batch._collect_group(units, report, True, batch)
            except klt_batch.BatchRunFatal:
                raise
            except klt_batch.BatchResultError as exc:
                for unit in units:
                    evidence = decks.get(unit.key)
                    if evidence and evidence.report == report:
                        evidence.rejection = str(exc)
                continue
            for out in outcomes:
                name = out.unit.key
                evidence = decks.setdefault(name, DeckEvidence())
                if evidence.report is not None and evidence.report != report:
                    continue  # Its per-deck copy points to a different request.
                if not out.ok:
                    evidence.rejection = out.message
                    continue
                if require_event and events is not None and not any(
                    row["event"] in ("accepted", "reuse") and row.get("job") == job
                    for row in events.get(name, ())
                ):
                    continue
                (corner,) = klt_batch._match(report["corners"], out.unit)
                decks[name] = DeckEvidence(report, directory.name, corner)
    return decks


def sweep_points(sweep):
    manifest = sweep.cliutil.load_manifest(sweep.MANIFEST)
    supplies = sweep.corners_mod.supply_points(manifest["nominal_supply_v"], manifest["supply_tolerance"])
    return [p[0] for p in sweep.grid_points(manifest["temperatures_c"], supplies)]


def ranked_points(sweep, variant, points, probe):
    trips = {p: probe.get(f"d_{variant}__{sweep.PIN_BIAS}__{p}", {}).get("t_trip") for p in points}
    return sorted((p for p in points if trips[p] is not None), key=trips.get, reverse=True)


def run_axes(sweep, label, points):
    if label == "smoke":
        return sweep.VARIANTS[:1], [p for p in points if p in ("ss_-40c_2.97v", "ff_125c_3.63v")]
    return sweep.VARIANTS, points


def grid_coverage(sweep, label, points, probe, ladder):
    """Check deck identities for the shipped Part A grid and its selected ladder."""
    if label not in ("smoke", "full"):
        return None
    variants, points = run_axes(sweep, label, points)
    expected_a = {f"d_{variant}__{bias}__{point}"
                  for variant, _ in variants for bias, _ in sweep.BIASES for point in points}
    ladder_points = [(variant, p) for variant, _ in variants
                     for p in ranked_points(sweep, variant, points, probe)[:sweep.LADDER_POINTS_PER_VARIANT]]
    expected_b = {f"d_{variant}__{sweep.PIN_BIAS}__{point}__{width:g}us"
                  for variant, point in ladder_points for width in sweep.LADDER_WIDTHS_US}
    a_complete = expected_a == probe.keys()
    return {"complete": a_complete and expected_b == ladder.keys(),
            "part_a_expected": len(expected_a), "part_a_accepted": len(probe),
            "part_b_expected": len(expected_b) if a_complete else None,
            "part_b_accepted": len(ladder)}


def verified_table(path, earliest, sweep, label, points, probe, ladder):
    """Return a complete grid's printed table only if its cells reproduce the accepted logs."""
    if not path.is_file() or path.stat().st_mtime < earliest:
        return None
    data = path.read_bytes()
    try:
        lines = data.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return None

    # Keep table boundaries, row order and column count. In particular, a
    # duplicate point or a truncated ladder must not disappear in a dict join.
    actual = [list(block) for is_table, block in groupby(lines, key=lambda line: line.startswith("|"))
              if is_table]
    variants, points = run_axes(sweep, label, points)

    def row(cells):
        return "| " + " | ".join(cells) + " |"

    def crossing(variant, bias, point):
        trip = probe[f"d_{variant}__{bias}__{point}"].get("t_trip")
        return None if trip is None else (trip - sweep.T_DIP_S) * 1e6

    columns = [(v, bias) for bias, _ in sweep.BIASES for v, _ in variants]
    ratio_variant = variants[-1][0]
    part_a = [row(["point", *(f"`{v}` {bias}" for v, bias in columns),
                   f"stress/nominal (`{ratio_variant}`)"]),
              row(["---"] + ["---:"] * (len(columns) + 1))]
    for point in points:
        times = [crossing(v, bias, point) for v, bias in columns]
        stress, nominal = (crossing(ratio_variant, bias, point) for bias in ("stress", "nominal"))
        ratio = f"{stress / nominal:.2f}×" if stress and nominal else "—"
        crossings = ["**never**" if t is None else f"{t:.2f} µs" for t in times]
        part_a.append(row([f"`{point}`", *crossings, ratio]))

    widths = sweep.LADDER_WIDTHS_US
    part_b = [row(["variant", "point", "Part A crossing", *(f"{w:g} µs" for w in widths)]),
              row(["---", "---"] + ["---:"] * (1 + len(widths)))]
    never = []
    for variant, _ in variants:
        ranked = ranked_points(sweep, variant, points, probe)
        for point in points:
            if point not in ranked:
                measures = probe[f"d_{variant}__{sweep.PIN_BIAS}__{point}"]
                floor, peak = measures.get("pgdg_min"), measures.get("ndg_max")
                if floor is None or peak is None:
                    return None
                never.append(row([f"`{variant}`", f"`{point}`", f"{floor:.4f} V", f"{peak:.4f} V"]))
        for point in ranked[:sweep.LADDER_POINTS_PER_VARIANT]:
            cells = [f"`{variant}`", f"`{point}`", f"{crossing(variant, sweep.PIN_BIAS, point):.2f} µs"]
            for width in widths:
                floor = ladder[f"d_{variant}__{sweep.PIN_BIAS}__{point}__{width:g}us"].get("pgdg_min")
                if floor is None:
                    cells.append("—")
                elif floor <= sweep.TRIP_V:
                    cells.append(f"**trips** ({floor:.2f} V)")
                else:
                    cells.append(f"{floor:.2f} V")
            part_b.append(row(cells))

    expected = [part_a]
    if never:
        expected.append(["| variant | point | `PGDG` floor over the probe dip | `NDG` peak |",
                         "| --- | --- | ---: | ---: |", *never])
    expected.append(part_b)
    return data if actual == expected else None
