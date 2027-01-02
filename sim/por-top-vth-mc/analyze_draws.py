#!/usr/bin/env python3
"""Account for every draw of a por-top-vth-mc record.

    python3 sim/por-top-vth-mc/analyze_draws.py <record-id> [--write]
    python3 sim/por-top-vth-mc/analyze_draws.py <record-id> --revision 2 \
        --correction "what the earlier accounting got wrong" --write

The source record's own table gives the statistics of the draws that
returned a measurement. A draw that returned none is left out of that
table's ``n`` and of its yield. This script reads every raw log of the
record again and puts each attempted draw in exactly one class:

- ``valid pair``: the release and the assert crossing of ``POR_RAW`` were
  both found, the second pair lies on the guard ramps, and every timing and
  integrity check held.
- ``missing crossing``: the release or the assert crossing was not found.
- ``chatter``: both were found, but ``POR_RAW`` crossed again before the
  guard up-ramp started, so the two readings are not one threshold pair.
- ``timing/settling guard``: both were found and no second crossing came
  before the guard up-ramp, but the second release is not on the guard
  up-ramp, the second assert is not on the guard down-ramp, or the
  quasi-static check or one of the ``VREF`` and ``POR_RAW`` integrity checks
  failed or was not measured.
- ``solver error``: no log, a log that reports an aborted analysis, or a
  log without the readings taken at fixed times.

The quasi-static and integrity limits are the ones ``testbench/tb.json``
checks. The guard ramps' start and end depend on the supply, so they are
computed per binding point from the deck's own stimulus parameters
(:func:`guard_segment`). The manifest's fixed 16 ms limit is not enough at
3.63 V, where the guard up-ramp starts at 22.44 ms.

The two guard-segment thresholds are second measurements of the same spec
rows. One outside its window is a result: it is counted and reported and
does not disqualify the pair.

The statistics are ``montecarlo.summarize_values`` on the
valid pairs, graded against the unchanged spec windows. Yield is given
twice: against the valid pairs and against all attempted draws, where a
draw without a valid pair counts as outside the window.

A valid pair outside a window is counted by side, below or above it. A
valid pair whose assert reading is above its release reading is listed by
sample: its hysteresis is negative, so the two readings are not the two
sides of one comparator threshold, although every timing and integrity
check held. It stays a valid pair and stays in the statistics. The
statistics without those pairs are given beside them, ungraded.

The bench reads ``VREF`` on every draw. The release threshold of the valid
pairs is also fitted against it by least squares, so the record shows how
much of the threshold's spread arrives through the reference and how much
is left once that line is removed.

It is a derivation from recorded evidence and makes no measurement. The
logs are the ones listed in the artifact manifest the source record cites.
Each is parsed from bytes that match the manifest's sha256 and size: a local
copy serves only if it matches, and the rest are fetched. A listed log that
cannot be verified stops the derivation. Only a draw the manifest lists no
log for counts as a draw without a log.

Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

EXPERIMENT_DIR = Path(__file__).resolve().parent
CORNERS_DIR = EXPERIMENT_DIR / "corners"
RECORDS_DIR = EXPERIMENT_DIR / "records"
REPO_ROOT = EXPERIMENT_DIR.parent.parent

sys.path.insert(0, str(REPO_ROOT / "sim"))

from harness import evidence_store, montecarlo, testbench  # noqa: E402
from harness.cliutil import add_author_arg, fmt, now_iso, write_derived_record  # noqa: E402
from harness.corners import CORNERS  # noqa: E402
from harness.report import RecordExists, source_provenance  # noqa: E402
from harness.runner import parse_measurements  # noqa: E402
from harness.testbench import inclusive_max  # noqa: E402

#: The three ratified rows, in spec order: measurement -> spec row anchor.
SPEC_ROWS = {
    "vpor_rise_v": "por-vth-rise",
    "vpor_fall_v": "por-vth-fall",
    "v_hys_mv": "por-hysteresis",
}

#: Readings taken at a fixed time. Every completed transient has them, so a
#: log without one did not come from a completed transient.
TIME_ANCHORED = (
    "vref_settle_early_v", "vref_settle_late_v", "vref_settle_drift_mv", "por_raw_hi_droop_mv",
)
#: The times of the second release and the second assert crossing, in ms.
SECOND_RELEASE, SECOND_ASSERT = CHATTER_GUARDS = ("rise_chatter_guard_ms", "fall_chatter_guard_ms")
#: The bench's remaining guards, judged once a pair exists and did not chatter.
SETTLING_GUARDS = (
    "vpor_rise_guard_v", "vpor_fall_guard_v", "v_hys_rate_guard_delta_mv", *TIME_ANCHORED,
)
#: Guards whose limit is a spec window on a second measurement. A reading
#: outside it is a result and does not disqualify the primary pair; only its
#: absence does.
MEASURED_ONLY = ("vpor_rise_guard_v", "vpor_fall_guard_v")

VALID = "valid pair"
MISSING = "missing crossing"
CHATTER = "chatter"
GUARD = "timing/settling guard"
SOLVER = "solver error"
CAUSES = (MISSING, CHATTER, GUARD, SOLVER)

#: The minimum number of valid pairs issue #936 asks for at each binding point.
MIN_VALID = montecarlo.MIN_SAMPLES

_SOLVER_RE = re.compile(
    r"^.*(?:timestep too small|simulation\(s\) aborted|singular matrix|"
    r"stepping failed|iteration limit reached|no convergence|TIMEOUT after).*$",
    re.IGNORECASE | re.MULTILINE,
)
_BINDING_RE = re.compile(
    r"^  - `(?P<label>[^`]+)`: corner `(?P<corner>[^`]+)` \(.*\), "
    r"(?P<temp>-?\d+(?:\.\d+)?(?:e[-+]?\d+)?) °C, (?P<vdd>\d+\.\d+) V -- sections:",
    re.MULTILINE,
)
_COUNT_RE = re.compile(
    r"^  - (?P<n>\d+) samples per binding point x (?P<points>\d+) binding points = "
    r"(?P<total>\d+) ngspice invocations, (?P<completed>\d+) completed\.",
    re.MULTILINE,
)
_SEED_RE = re.compile(r"seed=<(?P<base>\d+) \+ binding_index\*100000 \+ sample>")
_NETLIST_SHA_RE = re.compile(r"^- Testbench netlist sha256: `(?P<sha>[0-9a-f]{64})`", re.MULTILINE)
_PARAM_RE = re.compile(r"^\.param\s+(?P<name>\w+)\s*=\s*(?:'(?P<expr>[^']*)'|(?P<value>\S+))\s*$", re.MULTILINE)
_ARTIFACTS_RE = re.compile(r"^  - Artifact manifest \(.*\): `(?P<path>[^`]+)`$", re.MULTILINE)
_MANIFEST_SHA_RE = re.compile(r"^- Manifest sha256: `(?P<sha>[0-9a-f]{64})`", re.MULTILINE)


@dataclass(frozen=True)
class Campaign:
    """What the source record says it ran."""

    points: list[montecarlo.McPoint]
    labels: list[str]
    n_per_point: int
    seed_base: int
    completed: int
    #: The artifact manifest the record cites for its raw logs.
    artifacts: str


@dataclass(frozen=True)
class GuardSegment:
    """When the half-rate guard ramps run at one supply, in ms."""

    up_start: float
    up_end: float
    down_start: float
    down_end: float

    def second_edges_off_ramp(self, m: dict[str, float]) -> list[str]:
        """The second crossings that are not on the guard ramp of their own direction."""
        ramps = {
            SECOND_RELEASE: (self.up_start, self.up_end, "up"),
            SECOND_ASSERT: (self.down_start, self.down_end, "down"),
        }
        return [
            f"{name}={fmt(m[name])} not on the guard {direction}-ramp"
            for name, (start, end, direction) in ramps.items()
            if name in m and not start <= m[name] <= end
        ]


def guard_segment(tb: testbench.Testbench, vdd: float) -> GuardSegment:
    """The guard ramps' times at one supply, from the deck's stimulus parameters.

    ``t_e`` to ``t_h`` are the corners of the supply waveform's guard half
    (``sim/por-top-vth/testbench/stimulus.spice``). The ramp time follows the
    supply, so the guard segment starts at 17 ms at 2.97 V and at 22.44 ms at
    3.63 V.
    """
    known = {"vdd_val": vdd, "vdd_nom": tb.nominal_supply_v, **{k: float(v) for k, v in tb.params.items()}}
    wanted = ("t_e", "t_f", "t_g", "t_h")
    for m in _PARAM_RE.finditer(tb.netlist.read_text()):
        if all(name in known for name in wanted):
            break
        if m["expr"] is not None:
            # Arithmetic on earlier parameters, from this repository's own deck.
            known[m["name"]] = eval(m["expr"], {"__builtins__": {}}, known)  # noqa: S307
        else:
            value = m["value"]
            known[m["name"]] = float(value[:-1]) * 1e-3 if value.endswith("m") else float(value)
    missing = [name for name in wanted if name not in known]
    if missing:
        raise ValueError(f"{tb.netlist} does not define the guard segment ({', '.join(missing)})")
    return GuardSegment(*(known[name] * 1e3 for name in wanted))


@dataclass
class Draw:
    point: montecarlo.McPoint
    cause: str
    detail: str = ""
    measurements: dict[str, float] = field(default_factory=dict)


def read_campaign(record_text: str) -> Campaign:
    """The attempted grid, rebuilt from the source record's own fields.

    The record is append-only, so its binding points, sample count and seed
    base are the grid that ran, whatever the manifest says today.
    """
    counts = _COUNT_RE.search(record_text)
    seed = _SEED_RE.search(record_text)
    bindings = [
        montecarlo.BindingPoint(
            label=m["label"], corner=CORNERS[m["corner"]],
            temp_c=float(m["temp"]), vdd=float(m["vdd"]),
        )
        for m in _BINDING_RE.finditer(record_text)
    ]
    if not counts or not seed or not bindings:
        raise ValueError("source record does not state its binding points, sample count and seed base")
    artifacts = _ARTIFACTS_RE.search(record_text)
    if not artifacts:
        raise ValueError("source record does not cite an artifact manifest for its raw logs")
    n = int(counts["n"])
    if len(bindings) != int(counts["points"]) or n * len(bindings) != int(counts["total"]):
        raise ValueError("source record's binding points do not add up to its stated draw count")
    points = montecarlo.build_mc_grid(bindings, n, int(seed["base"]), enforce_min=False)
    return Campaign(points, [b.label for b in bindings], n, int(seed["base"]), int(counts["completed"]),
                    artifacts["path"])


def _outside(name: str, value: float, checks: dict[str, dict]) -> bool:
    spec = checks.get(name, {})
    low, high = spec.get("min"), inclusive_max(spec)
    return (low is not None and value < low) or (high is not None and value > high)


def classify(
    point: montecarlo.McPoint, text: str | None, checks: dict[str, dict], guard: GuardSegment,
) -> Draw:
    """Put one draw's raw log in exactly one class; see the module docstring."""
    if text is None:
        return Draw(point, SOLVER, "no log returned")
    m = parse_measurements(text)
    aborted = _SOLVER_RE.search(text)
    if aborted:
        return Draw(point, SOLVER, aborted.group(0).strip(), m)
    absent = [name for name in TIME_ANCHORED if name not in m]
    if absent:
        return Draw(point, SOLVER, "no reading for " + ", ".join(absent), m)
    gone = [edge for edge, name in (("release", "vpor_rise_v"), ("assert", "vpor_fall_v")) if name not in m]
    if gone:
        return Draw(point, MISSING, "no " + " or ".join(gone) + " crossing", m)
    early = [
        f"{name}={fmt(m[name])}" for name in CHATTER_GUARDS
        if name in m and m[name] < guard.up_start
    ]
    if early:
        return Draw(point, CHATTER, ", ".join(early), m)
    failed = guard.second_edges_off_ramp(m)
    for name in (*CHATTER_GUARDS, *SETTLING_GUARDS):
        if name not in m:
            failed.append(f"{name} not measured")
        elif name not in (*MEASURED_ONLY, *CHATTER_GUARDS) and _outside(name, m[name], checks):
            failed.append(f"{name}={fmt(m[name])}")
    if failed:
        return Draw(point, GUARD, ", ".join(failed), m)
    return Draw(point, VALID, measurements=m)


def load_draws(record_id: str, campaign: Campaign, tb: testbench.Testbench) -> list[Draw]:
    """Classify every attempted draw from its manifest-verified log."""
    experiment = EXPERIMENT_DIR.name
    repo_root = CORNERS_DIR.parents[2]
    expected = evidence_store.manifest_relpath(experiment, record_id).as_posix()
    if campaign.artifacts != expected:
        raise ValueError(f"source record cites {campaign.artifacts}, not its own manifest {expected}")
    _, logs = evidence_store.corner_log_manifest(repo_root, experiment, record_id)
    by_log = {f"{point.corner_id}.log": point for point in campaign.points}
    unexpected = logs.keys() - by_log.keys()
    if unexpected:
        raise ValueError(f"{expected}: {min(unexpected)} is not a draw of the source record")
    guards = {vdd: guard_segment(tb, vdd) for vdd in {point.vdd for point in campaign.points}}
    texts = {
        name: data.decode(errors="replace")
        for name, data in evidence_store.verified_log_bytes(
            repo_root, experiment, record_id, logs, CORNERS_DIR / record_id)
    }
    return [
        classify(point, texts.get(name), tb.checks, guards[point.vdd]) for name, point in by_log.items()
    ]


def _limits(name: str, checks: dict[str, dict]) -> tuple[float | None, float | None]:
    spec = checks.get(name, {})
    return spec.get("min"), inclusive_max(spec)


#: ``VREF`` as the bench reads it at the end of the primary hold.
VREF_READING = "vref_settle_late_v"
#: The same-die difference of the two primary readings.
HYSTERESIS = "v_hys_mv"


def vref_fit(valid: list[Draw], name: str = "vpor_rise_v") -> dict | None:
    """Least-squares line of one threshold on ``VREF`` over the valid pairs.

    ``None`` when there are fewer than three pairs or either reading does
    not vary, where a line says nothing.
    """
    x = [d.measurements[VREF_READING] for d in valid]
    y = [d.measurements[name] for d in valid]
    n = len(x)
    if n < 3:
        return None
    mean_x, mean_y = sum(x) / n, sum(y) / n
    sxx = sum((a - mean_x) ** 2 for a in x)
    syy = sum((b - mean_y) ** 2 for b in y)
    sxy = sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y))
    if sxx <= 0 or syy <= 0:
        return None
    slope = sxy / sxx
    residual = sum((b - mean_y - slope * (a - mean_x)) ** 2 for a, b in zip(x, y))
    return {
        "n": n,
        "vref_mean": mean_x,
        "vref_stdev": math.sqrt(sxx / (n - 1)),
        "vref_min": min(x),
        "vref_max": max(x),
        "stdev": math.sqrt(syy / (n - 1)),
        "r": sxy / math.sqrt(sxx * syy),
        "slope": slope,
        "residual_stdev": math.sqrt(residual / (n - 2)),
    }


def summarize_point(draws: list[Draw], checks: dict[str, dict]) -> dict:
    """Counts by class, and the three rows' statistics on the valid pairs."""
    valid = [d for d in draws if d.cause == VALID]
    by_cause = {cause: [d for d in draws if d.cause == cause] for cause in CAUSES}
    rows = {}
    for name in SPEC_ROWS:
        low, high = _limits(name, checks)
        stats = montecarlo.summarize_values([d.measurements[name] for d in valid], low, high)
        inside = [
            d for d in valid
            if (low is None or d.measurements[name] >= low) and (high is None or d.measurements[name] <= high)
        ]
        stats["in_window"] = len(inside)
        stats["below"] = sum(1 for d in valid if low is not None and d.measurements[name] < low)
        stats["above"] = len(valid) - len(inside) - stats["below"]
        stats["excursions"] = []
        if stats.get("n", 0) >= 2 and stats["stdev"] > 0:
            for d in valid:
                z = (d.measurements[name] - stats["mean"]) / stats["stdev"]
                if abs(z) > 3.0:
                    stats["excursions"].append((d, z, d in inside))
        rows[name] = stats
    all_inside = [
        d for d in valid
        if not any(_outside(name, d.measurements[name], checks) for name in SPEC_ROWS)
    ]
    paired = [d for d in valid if d.measurements[HYSTERESIS] >= 0]
    return {
        "attempted": len(draws),
        "valid": len(valid),
        "by_cause": by_cause,
        "rows": rows,
        "all_rows_in_window": len(all_inside),
        "assert_above_release": [d for d in valid if d.measurements[HYSTERESIS] < 0],
        "guard_outside": {
            name: [d for d in valid if _outside(name, d.measurements[name], checks)] for name in MEASURED_ONLY
        },
        "rows_without_negative": {
            name: montecarlo.summarize_values([d.measurements[name] for d in paired], *_limits(name, checks))
            for name in SPEC_ROWS
        },
        "low_at_hold": [
            d for d in draws
            if d.cause not in (MISSING, SOLVER)
            and _outside("por_raw_hi_droop_mv", d.measurements["por_raw_hi_droop_mv"], checks)
        ],
        "vref_fit": vref_fit(valid),
    }


def derive_record(record_id: str) -> tuple[Campaign, dict[str, dict]]:
    record_path = RECORDS_DIR / f"{record_id}.md"
    try:
        record_text = record_path.read_text()
    except OSError as exc:
        raise FileNotFoundError(f"no source record at {record_path}") from exc
    campaign = read_campaign(record_text)
    tb = testbench.load(EXPERIMENT_DIR)
    recorded = _MANIFEST_SHA_RE.search(record_text)
    if not recorded or recorded["sha"] != tb.manifest_sha256:
        raise ValueError(
            "testbench/tb.json is not the manifest the source record ran "
            f"(record: {recorded['sha'] if recorded else 'not stated'}, "
            f"now: {tb.manifest_sha256}); its guard limits may have moved"
        )
    deck = _NETLIST_SHA_RE.search(record_text)
    deck_sha = hashlib.sha256(tb.netlist.read_bytes()).hexdigest()
    if not deck or deck["sha"] != deck_sha:
        raise ValueError(
            f"testbench/{tb.netlist.name} is not the deck the source record ran "
            f"(record: {deck['sha'] if deck else 'not stated'}, now: {deck_sha}); "
            "its guard ramps may have moved"
        )
    draws = load_draws(record_id, campaign, tb)
    points = {
        label: summarize_point([d for d in draws if d.point.label == label], tb.checks)
        for label in campaign.labels
    }
    for label, point in points.items():
        point["checks"] = tb.checks
        vdd = next(p.vdd for p in campaign.points if p.label == label)
        point["guard"] = guard_segment(tb, vdd)
    return campaign, points


def _samples(draws: list[Draw]) -> str:
    """Sample indices as ranges: ``1, 5, 9-11``."""
    out, run = [], []
    for sample in sorted(d.point.sample for d in draws):
        if run and sample == run[-1] + 1:
            run.append(sample)
            continue
        if run:
            out.append(run)
        run = [sample]
    if run:
        out.append(run)
    return ", ".join(str(r[0]) if len(r) == 1 else f"{r[0]}-{r[-1]}" for r in out)


def _share(k: int, n: int) -> str:
    return f"{k}/{n}" + (f" ({100.0 * k / n:.2f} %)" if n else "")


def _window(low: float | None, high: float | None) -> str:
    return f"{fmt(low)} to {fmt(high)}"


def draws_id(record_id: str, revision: int) -> str:
    return f"{record_id}-draws" + (f"-v{revision}" if revision > 1 else "")


def render(record_id: str, campaign: Campaign, points: dict[str, dict], when: str, author: str,
           *, revision: int = 1, correction: str = "") -> str:
    own_id = draws_id(record_id, revision)
    attempted = sum(p["attempted"] for p in points.values())
    valid = sum(p["valid"] for p in points.values())
    out = [
        f"# Record {own_id} (derived)",
        "",
        f"- **Record ID**: {own_id}",
        "- **Claim**: `spec/target-spec.md#por-vth-rise`, `#por-vth-fall`, "
        "`#por-hysteresis` on `por_top` under local mismatch: every attempted "
        f"draw of `sim/por-top-vth-mc/records/{record_id}.md` put in one class, "
        "with the statistics of the valid pairs and the yield against all "
        "attempted draws. Derived from that record's raw per-sample logs; it "
        "makes no new measurement and replaces no existing one.",
        *([f"- **Correction**: {correction}"] if correction else []),
        "- **Netlist provenance**: derived — no simulation of its own. "
        f"Source record `{record_id}`, whose own **Netlist provenance** "
        f"field reads: {source_provenance(EXPERIMENT_DIR, record_id)}",
        "- **Corner matrix run**: none of its own; re-reads every draw of the "
        f"source record's {len(points)} binding points, {campaign.n_per_point} "
        f"attempted at each, {attempted} in all.",
        "- **Statistical convention**: same population as the source record "
        "(process held at each binding point's named corner, local mismatch "
        f"on, seed `{campaign.seed_base} + binding_index*100000 + sample`). "
        "A draw is a valid pair when both primary `POR_RAW` crossings were "
        "found, the second pair of crossings lies on the guard ramps at that "
        "supply, and every timing and integrity check of `testbench/tb.json` "
        "held. The guard segment's own two thresholds are not part of that "
        "test: one outside its window is counted below. The classes are "
        "defined in this script's module docstring. σ is the sample standard "
        "deviation of the valid pairs. Yield is stated as a count over the "
        "valid pairs and over all attempted draws; a draw without a valid "
        "pair counts as outside the window in the second. A 3σ excursion is "
        "a valid pair further than 3σ from its binding point's mean.",
        "- **Result**:",
        "",
        "### Every attempted draw",
        "",
        "| binding point | attempted | valid pairs | " + " | ".join(CAUSES) + " | sum |",
        "|---|---:|---:|" + "---:|" * (len(CAUSES) + 1),
    ]
    for label, p in points.items():
        counts = [len(p["by_cause"][cause]) for cause in CAUSES]
        out.append(
            f"| `{label}` | {p['attempted']} | {p['valid']} | "
            + " | ".join(str(c) for c in counts)
            + f" | {p['valid'] + sum(counts)} |"
        )
    out += [
        "",
        "The guard segment repeats the ramps at half the rate. A second crossing "
        "before its up-ramp is chatter. Its times follow the supply:",
        "",
        "| binding point | guard up-ramp (ms) | guard down-ramp (ms) |",
        "|---|---|---|",
    ]
    for label, p in points.items():
        g = p["guard"]
        out.append(f"| `{label}` | {g.up_start:.4f} to {g.up_end:.4f} | {g.down_start:.4f} to {g.down_end:.4f} |")
    short = [label for label, p in points.items() if p["valid"] < MIN_VALID]
    out += [
        "",
        f"{valid} of {attempted} attempted draws are valid pairs. The source "
        f"record counts {campaign.completed} draws as completed.",
        (
            f"Fewer than {MIN_VALID} valid pairs at: " + ", ".join(f"`{s}`" for s in short) + "."
            if short else f"Every binding point has at least {MIN_VALID} valid pairs."
        ),
        "",
        "### Draws without a valid pair",
        "",
        "Sample indices; the seed of a draw follows from the convention above.",
        "",
    ]
    any_failure = False
    for label, p in points.items():
        for cause in CAUSES:
            draws = p["by_cause"][cause]
            if not draws:
                continue
            any_failure = True
            out.append(f"- `{label}`, {cause} ({len(draws)}): {_samples(draws)}")
            details: dict[str, int] = {}
            for d in draws:
                key = re.sub(r"=[-+0-9.e]+", "", d.detail)
                details[key] = details.get(key, 0) + 1
            for key, count in sorted(details.items(), key=lambda kv: (-kv[1], kv[0])):
                out.append(f"  - {count}: {key}")
    if not any_failure:
        out.append("None.")
    out += [
        "",
        "### `VREF` and `POR_RAW` on the draws with a missing crossing",
        "",
        "Read at 10.9 ms, at the end of the primary hold at full supply.",
        "",
        "| binding point | draws | `VREF` (V) | `VDD − POR_RAW` (mV) |",
        "|---|---:|---|---|",
    ]
    for label, p in points.items():
        draws = p["by_cause"][MISSING]
        if not draws:
            out.append(f"| `{label}` | 0 | n/a | n/a |")
            continue
        vref = [d.measurements["vref_settle_late_v"] for d in draws]
        droop = [d.measurements["por_raw_hi_droop_mv"] for d in draws]
        out.append(
            f"| `{label}` | {len(draws)} | {fmt(min(vref))} to {fmt(max(vref))} | "
            f"{fmt(min(droop))} to {fmt(max(droop))} |"
        )
    limit = next(iter(points.values()))["checks"]["por_raw_hi_droop_mv"]["max"]
    out += [
        "",
        "### Draws with both crossings and `POR_RAW` low at 10.9 ms",
        "",
        "`POR_RAW` crossed in both directions, but at 10.9 ms, at full supply, it "
        f"is more than {fmt(limit)} mV below the supply. These draws are already in "
        "the chatter and timing/settling classes above; this is a second count "
        "of them.",
        "",
        "| binding point | draws | of which chatter | of which timing/settling guard | `VDD − POR_RAW` (mV) |",
        "|---|---:|---:|---:|---|",
    ]
    for label, p in points.items():
        low = p["low_at_hold"]
        droop = [d.measurements["por_raw_hi_droop_mv"] for d in low]
        by = {cause: sum(1 for d in low if d.cause == cause) for cause in (CHATTER, GUARD)}
        out.append(
            f"| `{label}` | {len(low)} | {by[CHATTER]} | {by[GUARD]} | "
            + (f"{fmt(min(droop))} to {fmt(max(droop))} |" if low else "n/a |")
        )
    out += [
        "",
        "### Thresholds and hysteresis on the valid pairs",
        "",
        "| binding point | measurement | valid n | mean | σ | mean−3σ | mean+3σ | min | max | "
        "spec window | in window / valid | in window / attempted | mean±3σ in window |",
        "|---|---|---:|---|---|---|---|---|---|---|---|---|---|",
    ]
    for label, p in points.items():
        for name in SPEC_ROWS:
            s = p["rows"][name]
            if s.get("n", 0) < 2:
                out.append(f"| `{label}` | `{name}` | {s.get('n', 0)} | no data | | | | | | | | | |")
                continue
            out.append(
                f"| `{label}` | `{name}` | {s['n']} | {fmt(s['mean'])} | {fmt(s['stdev'])} | "
                f"{fmt(s['sigma3_lo'])} | {fmt(s['sigma3_hi'])} | {fmt(s['min'])} | {fmt(s['max'])} | "
                f"{_window(s['spec_min'], s['spec_max'])} | {_share(s['in_window'], s['n'])} | "
                f"{_share(s['in_window'], p['attempted'])} | {fmt(bool(s['parametric_3sigma_pass']))} |"
            )
    out += [
        "",
        "Draws with all three readings inside their windows, over attempted draws:",
        "",
    ]
    for label, p in points.items():
        out.append(f"- `{label}`: {_share(p['all_rows_in_window'], p['attempted'])}")
    out += [
        "",
        "### Valid pairs outside a window, by side",
        "",
        "| binding point | measurement | valid n | below the window | in window | above the window |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for label, p in points.items():
        for name in SPEC_ROWS:
            s = p["rows"][name]
            out.append(
                f"| `{label}` | `{name}` | {p['valid']} | {s['below']} | {s['in_window']} | {s['above']} |"
            )
    out += [
        "",
        f"Valid pairs whose assert reading is above their release reading (`{HYSTERESIS}` "
        "below zero). Their timing and integrity checks held, so they are counted "
        "above; sample indices:",
        "",
    ]
    for label, p in points.items():
        draws = p["assert_above_release"]
        out.append(
            f"- `{label}`: {_share(len(draws), p['valid'])}" + (f": {_samples(draws)}" if draws else "")
        )
    out += [
        "",
        "### Guard-segment thresholds outside their window, among the valid pairs",
        "",
        "The guard segment reads both thresholds a second time, against the same "
        "windows. A reading outside is a result and not a timing failure, so the "
        "pair stays in the statistics above.",
        "",
        "| binding point | valid n | `vpor_rise_guard_v` outside | `vpor_fall_guard_v` outside | "
        "negative-hysteresis pairs | of those, `vpor_fall_guard_v` outside |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for label, p in points.items():
        rise, fall = (p["guard_outside"][name] for name in MEASURED_ONLY)
        negative = p["assert_above_release"]
        out.append(
            f"| `{label}` | {p['valid']} | {len(rise)} | {len(fall)} | {len(negative)} | "
            f"{sum(1 for d in negative if d in fall)} |"
        )
    out += [
        "",
        "### The same statistics without the negative-hysteresis pairs",
        "",
        "Not a grade: the rows are graded on every valid pair above. It shows "
        "how much of each spread those pairs carry.",
        "",
        "| binding point | measurement | n | mean | σ | mean−3σ | mean+3σ | spec window | mean±3σ in window |",
        "|---|---|---:|---|---|---|---|---|---|",
    ]
    for label, p in points.items():
        for name, s in p["rows_without_negative"].items():
            if s.get("n", 0) < 2:
                out.append(f"| `{label}` | `{name}` | {s.get('n', 0)} | no data | | | | | |")
                continue
            out.append(
                f"| `{label}` | `{name}` | {s['n']} | {fmt(s['mean'])} | {fmt(s['stdev'])} | "
                f"{fmt(s['sigma3_lo'])} | {fmt(s['sigma3_hi'])} | {_window(s['spec_min'], s['spec_max'])} | "
                f"{fmt(bool(s['parametric_3sigma_pass']))} |"
            )
    out += [
        "",
        "### Release threshold against `VREF` on the valid pairs",
        "",
        "`VREF` is read at 10.9 ms on every draw. The line is the least-squares "
        "fit of `vpor_rise_v` on it. The residual σ is the spread of "
        "`vpor_rise_v` left once the line is removed.",
        "",
        "| binding point | valid n | `VREF` mean (V) | `VREF` σ (mV) | `VREF` min (V) | `VREF` max (V) | "
        "correlation r | slope (V/V) | `vpor_rise_v` σ (mV) | residual σ (mV) |",
        "|---|---:|---|---|---|---|---|---|---|---|",
    ]
    for label, p in points.items():
        fit = p["vref_fit"]
        if fit is None:
            out.append(f"| `{label}` | {p['valid']} | no fit | | | | | | | |")
            continue
        out.append(
            f"| `{label}` | {fit['n']} | {fmt(fit['vref_mean'])} | {fmt(fit['vref_stdev'] * 1e3)} | "
            f"{fmt(fit['vref_min'])} | {fmt(fit['vref_max'])} | {fit['r']:.4f} | {fit['slope']:.4f} | "
            f"{fmt(fit['stdev'] * 1e3)} | {fmt(fit['residual_stdev'] * 1e3)} |"
        )
    out += [
        "",
        "### 3σ excursions among the valid pairs",
        "",
        "| binding point | measurement | sample | seed | value | (value − mean)/σ | inside spec window |",
        "|---|---|---:|---:|---|---:|---|",
    ]
    n_excursions = 0
    for label, p in points.items():
        for name in SPEC_ROWS:
            for d, z, inside in p["rows"][name]["excursions"]:
                n_excursions += 1
                out.append(
                    f"| `{label}` | `{name}` | {d.point.sample} | {d.point.seed} | "
                    f"{fmt(d.measurements[name])} | {z:+.2f} | {fmt(inside)} |"
                )
    if not n_excursions:
        out.append("| none | | | | | | |")
    out += [
        "",
        "- **Links**:",
        f"  - Source record: `sim/por-top-vth-mc/records/{record_id}.md`",
        f"  - Raw per-sample logs: `{campaign.artifacts}` (each log read was "
        "checked against the sha256 and size this manifest gives)",
        "  - Script: `sim/por-top-vth-mc/analyze_draws.py`",
        f"- **Timestamp / author**: {when}, {author}",
        "- **Supersedes**: " + (f"`{draws_id(record_id, revision - 1)}`" if revision > 1 else "none"),
        "",
        "---",
        "",
        "Written by `sim/por-top-vth-mc/analyze_draws.py`. Append-only: never "
        "edit or delete this file — a re-derivation writes a new file (see "
        "`sim/README.md`).",
        "",
    ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Account for every draw of a por-top-vth-mc record.")
    parser.add_argument("record_id", help="the por-top-vth-mc <record-id> to derive from")
    parser.add_argument("--write", action="store_true",
                        help="write records/<record-id>-draws[-vN].md (default: stdout)")
    parser.add_argument("--revision", type=int, default=1,
                        help="write a correction as -vN, superseding the preceding accounting")
    parser.add_argument("--correction", default="",
                        help="what the superseded accounting got wrong (required with --revision > 1)")
    add_author_arg(parser)
    args = parser.parse_args(argv)
    if args.revision < 1:
        parser.error("--revision must be positive")
    if (args.revision > 1) != bool(args.correction):
        parser.error("--correction goes with --revision 2 or later, and is required there")
    if args.revision > 1:
        prior = RECORDS_DIR / f"{draws_id(args.record_id, args.revision - 1)}.md"
        if not prior.is_file():
            parser.error(f"no accounting to supersede at {prior}")

    try:
        campaign, points = derive_record(args.record_id)
    except (FileNotFoundError, ValueError, KeyError, evidence_store.EvidenceStoreError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = render(args.record_id, campaign, points, now_iso(), args.author,
                  revision=args.revision, correction=args.correction)
    if args.write:
        try:
            path = write_derived_record(text, RECORDS_DIR, f"{draws_id(args.record_id, args.revision)}.md")
        except RecordExists as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(f"wrote {path}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
