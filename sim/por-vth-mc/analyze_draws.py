#!/usr/bin/env python3
"""Account for every draw of a por-vth-mc record (five-pad temp_por_top).

    python3 sim/por-vth-mc/analyze_draws.py <record-id> [--write]

The source record's own table gives the statistics of the draws that
returned every reading. This script reads every raw log of the record again
and puts each attempted draw in exactly one class, tested in this order:

- ``solver/measurement error``: no log, a log that reports an aborted
  analysis, a log without the readings taken at fixed times (every
  completed transient has them), or a partial set of crossing readings:
  one that another reading of the same log shows was found
  (``contradiction``), or one that is absent without ngspice reporting
  that its measurement failed (``mc_draws.lost_reading``).
- ``missing crossing``: the release or the assert crossing of ``POR_RAW``
  was not found in the run, and no other reading says it happened.
- ``chatter``: both were found, but ``POR_RAW`` crossed again before the
  half-rate guard ramp started, so the two readings are not one threshold
  pair. The bench's own ``*_chatter_guard_ms`` checks put that boundary at
  a fixed 16 ms. The guard ramp starts later than that and at a time that
  depends on the supply (17.000 ms at 2.97 V, 22.443 ms at 3.63 V), and at
  3.63 V the primary falling ramp runs until 20.443 ms, so a second
  crossing on it passes the fixed check. The boundary used here is the
  guard ramp's start at the draw's own supply, evaluated from the deck's
  ``.param`` cards as run; a draw that fails the bench's fixed check is
  chatter as well.
- ``timing/settling guard``: both were found and there was no early second
  crossing, but the half-rate guard pair was not found, or the
  quasi-static check or one of the ``VREF`` and ``POR_RAW`` integrity
  checks failed.
- ``valid pair``: both primary crossings and their hysteresis were
  measured, the half-rate guard pair was measured, and every guard that
  disqualifies a pair held. The guard pair's own two thresholds
  (``MEASURED_ONLY``) must exist but may be outside the spec windows.

So attempted = valid pairs + missing crossings + chatter + timing/settling
guard failures + solver/measurement errors, at every binding point. The
other guards and their limits are the ones ``testbench/tb.json`` checks;
none is defined here. The two guard-segment thresholds are graded against the spec
windows by the source record, and a reading outside them is a result: only
their absence disqualifies the primary pair.

The statistics are ``montecarlo.summarize_values`` on the valid pairs,
against the unchanged spec windows. In-window counts are given twice: over
the valid pairs and over all attempted draws, where a draw without a valid
pair counts as outside. A valid pair outside a window stays a valid pair
and stays in the statistics, including one whose assert reading is above
its release reading (negative hysteresis).

The bench also reads ``bias_core`` on every draw: ``BIAS_OK`` and the settle
detector's input ``V(NBTOP) - V(NA)`` in the primary hold, ``BIAS_OK`` as
the rail passes each window edge, and ``BIAS_OK`` at the instant of each
``POR_RAW`` crossing. Those readings are tabulated beside each class so a
missing or anomalous edge can be set against what the flag was doing. The
release threshold of the valid pairs is fitted against ``VREF`` by least
squares.

It is a derivation from recorded evidence and makes no measurement.

Stdlib only.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

EXPERIMENT_DIR = Path(__file__).resolve().parent
RECORDS_DIR = EXPERIMENT_DIR / "records"
REPO_ROOT = EXPERIMENT_DIR.parent.parent

sys.path.insert(0, str(REPO_ROOT / "sim"))

import mc_draws  # noqa: E402
from harness import evidence_store, montecarlo, testbench  # noqa: E402
from harness.cliutil import add_author_arg, fmt, now_iso, write_derived_record  # noqa: E402
from harness.report import RecordExists, source_provenance  # noqa: E402
from mc_draws import Campaign, Draw, sample_ranges, share  # noqa: E402

#: The three ratified rows, in spec order: measurement -> spec row anchor.
SPEC_ROWS = {
    "vpor_rise_v": "por-vth-rise",
    "vpor_fall_v": "por-vth-fall",
    "v_hys_mv": "por-hysteresis",
}
UNITS = {"vpor_rise_v": "V", "vpor_fall_v": "V", "v_hys_mv": "mV"}

#: Readings taken at a fixed time. Every completed transient has them, so a
#: log without one did not come from a completed transient.
TIME_ANCHORED = (
    "vref_settle_early_v", "vref_settle_late_v", "vref_settle_drift_mv", "por_raw_hi_droop_mv",
)
#: The bench's anti-chatter checks: the second crossing belongs to the guard segment.
CHATTER_GUARDS = ("rise_chatter_guard_ms", "fall_chatter_guard_ms")
#: The deck parameter at which the supply, back at the ramp's start value
#: after the primary segment, begins the half-rate guard ramp.
GUARD_RAMP_START = "t_e"
#: The parameter the harness sets to each draw's supply.
SUPPLY_PARAM = "vdd_val"
#: The bench's remaining guards, judged once a pair exists and did not chatter.
SETTLING_GUARDS = (
    "vpor_rise_guard_v", "vpor_fall_guard_v", "v_hys_rate_guard_delta_mv", *TIME_ANCHORED,
)
#: Guards whose limit is a spec window on a second measurement: a reading
#: outside it is a result and does not disqualify the primary pair.
MEASURED_ONLY = ("vpor_rise_guard_v", "vpor_fall_guard_v")

#: The four ``POR_RAW`` crossings in the order they can happen, each with the
#: readings taken at it. ngspice finds all readings of a crossing or none.
CROSSINGS = (
    ("release", ("vpor_rise_v", "bias_ok_at_rise_ratio")),
    ("assert", ("vpor_fall_v", "bias_ok_at_fall_ratio")),
    ("second release", ("rise_chatter_guard_ms", "vpor_rise_guard_v")),
    ("second assert", ("fall_chatter_guard_ms", "vpor_fall_guard_v")),
)
#: Readings computed from crossings: present exactly when all of them are.
DERIVED = {
    "v_hys_mv": ("release", "assert"),
    "v_hys_guard_mv": ("second release", "second assert"),
    "v_hys_rate_guard_delta_mv": ("release", "assert", "second release", "second assert"),
}
#: Every reading that is absent when a crossing did not happen.
CROSSING_READINGS = (*(name for _, names in CROSSINGS for name in names), *DERIVED)
#: The ``POR_RAW`` level every crossing in ``testbench/tb.json`` is taken at.
CROSSING_LEVEL_V = 1.5

VALID = "valid pair"
MISSING = "missing crossing"
CHATTER = "chatter"
GUARD = "timing/settling guard"
SOLVER = "solver/measurement error"
CAUSES = (MISSING, CHATTER, GUARD, SOLVER)

#: The number of usable pairs a [3σ] claim needs at a binding point
#: (spec/target-spec.md section 2).
MIN_VALID = montecarlo.MIN_SAMPLES

VREF_READING = "vref_settle_late_v"
HYSTERESIS = "v_hys_mv"
#: ``VDD - BIAS_OK`` in the primary hold, at 8.0 ms and 10.9 ms.
OK_DROOP = ("ok_hold_early_droop_mv", "ok_hold_droop_mv")
DV_SETTLE = "dv_settle_late_mv"
#: The flag counts as asserted at a hold sample when it is within this of
#: the rail. It is the limit the bench puts on POR_RAW's own high level.
OK_AT_RAIL_MV = 50.0
#: ``BIAS_OK / VDD`` at a POR_RAW crossing below which the flag, not the
#: comparator, is taken to have moved first. A comparator decision leaves
#: the flag at the rail, ratio 1.
OK_RATIO_VALID = 0.9

CSV_COLUMNS = [
    "vpor_rise_v", "vpor_fall_v", "v_hys_mv", "rise_chatter_guard_ms", "fall_chatter_guard_ms",
    "vpor_rise_guard_v", "vpor_fall_guard_v", "v_hys_rate_guard_delta_mv",
    "vref_settle_early_v", "vref_settle_late_v", "vref_settle_drift_mv", "por_raw_hi_droop_mv",
    "bias_ok_hold_early_v", "bias_ok_hold_late_v", "ok_hold_early_droop_mv", "ok_hold_droop_mv",
    "dv_settle_early_mv", "dv_settle_late_mv",
    "bias_ok_up_2p47_v", "bias_ok_up_2p73_v", "bias_ok_dn_2p63_v", "bias_ok_dn_2p22_v",
    "por_raw_up_2p73_v", "por_raw_dn_2p22_v", "bias_ok_at_rise_ratio", "bias_ok_at_fall_ratio",
    "bias_ok_rise_v",
]


def guard_ramp_start_ms(bench: list[str], vdd: float) -> float:
    """When the half-rate guard ramp starts at one supply, in ms.

    ``bench`` is the deck as run (``mc_draws.bench_as_run``). Both second
    crossings of a draw without chatter come after this time: the second
    release on the guard's rising ramp, the second assert on its falling one.
    """
    values = mc_draws.deck_params(bench, {SUPPLY_PARAM: vdd})
    if GUARD_RAMP_START not in values:
        raise ValueError(f"the deck as run has no .param {GUARD_RAMP_START} to start the guard ramp at")
    return values[GUARD_RAMP_START] * 1e3


def contradiction(m: dict[str, float], vdd: float) -> str | None:
    """Why an absent crossing reading is a lost reading, or ``None``.

    A crossing that did not happen takes every reading that depends on it
    along, and ``POR_RAW`` starts low, so no later crossing can follow it. A
    log that breaks either rule, or whose ``POR_RAW`` levels need a crossing
    it does not report, lost a reading.
    """
    found = []
    for edge, names in CROSSINGS:
        absent = [name for name in names if name not in m]
        if len(absent) == len(names):
            continue
        if absent:
            return f"{edge} crossing found, but no reading for " + ", ".join(absent)
        found.append(edge)
    for name, edges in DERIVED.items():
        lost = [edge for edge in edges if edge not in found]
        if name in m and lost:
            return f"{name} measured, but no reading for the {' or '.join(lost)} crossing"
        if name not in m and not lost:
            return f"no reading for {name}"
    order = [edge for edge, _ in CROSSINGS]
    if found != order[:len(found)]:
        return f"{found[-1]} crossing found, but no reading for an earlier one"
    # POR_RAW at the three sampled instants, in the order they happen.
    sampled = [
        ("at 2.73 V rising", m.get("por_raw_up_2p73_v")),
        ("in the hold", vdd - m["por_raw_hi_droop_mv"] / 1e3),
        ("at 2.22 V falling", m.get("por_raw_dn_2p22_v")),
    ]
    high = None
    for where, level in sampled:
        if level is None:
            continue
        if level > CROSSING_LEVEL_V:
            high = where
            if "release" not in found:
                return f"POR_RAW high {where}, but no reading for the release crossing"
        elif high and "assert" not in found:
            return f"POR_RAW high {high} and low {where}, but no reading for the assert crossing"
    return None


def classify(point: montecarlo.McPoint, text: str | None, tb: testbench.Testbench,
             guard_start_ms: float) -> Draw:
    """Put one draw's raw log in exactly one class; see the module docstring.

    ``guard_start_ms`` is ``guard_ramp_start_ms`` at the draw's supply.
    """
    if text is None:
        return Draw(point, SOLVER, "no log returned")
    m = mc_draws.readings(text)
    aborted = mc_draws.solver_abort(text)
    if aborted:
        return Draw(point, SOLVER, aborted, m)
    absent = [name for name in TIME_ANCHORED if name not in m]
    if absent:
        return Draw(point, SOLVER, "no reading for " + ", ".join(absent), m)
    lost = contradiction(m, point.vdd) or mc_draws.lost_reading(text, CROSSING_READINGS, tb)
    if lost:
        return Draw(point, SOLVER, lost, m)
    gone = [edge for edge, name in (("release", "vpor_rise_v"), ("assert", "vpor_fall_v")) if name not in m]
    if gone:
        return Draw(point, MISSING, "no " + " or ".join(gone) + " crossing", m)
    early = [
        f"{name}={fmt(m[name])}" for name in CHATTER_GUARDS
        if name in m and (m[name] < guard_start_ms or mc_draws.outside(name, m[name], tb.checks))
    ]
    if early:
        detail = ", ".join(early) + f", guard ramp starts at {guard_start_ms:.3f} ms"
        return Draw(point, CHATTER, detail, m)
    failed = []
    for name in (*CHATTER_GUARDS, *SETTLING_GUARDS):
        if name not in m:
            failed.append(f"{name} not measured")
        elif name not in MEASURED_ONLY and name not in CHATTER_GUARDS and mc_draws.outside(name, m[name], tb.checks):
            failed.append(f"{name}={fmt(m[name])}")
    if failed:
        return Draw(point, GUARD, ", ".join(failed), m)
    return Draw(point, VALID, measurements=m)


def flag_in_hold(d: Draw) -> str:
    """``BIAS_OK`` at the two hold samples: ``high``, ``low``, ``dropped``,
    ``rose`` (low at 8.0 ms, high at 10.9 ms) or ``not read``."""
    if any(name not in d.measurements for name in OK_DROOP):
        return "not read"
    early, late = (d.measurements[name] <= OK_AT_RAIL_MV for name in OK_DROOP)
    if early and late:
        return "high"
    if early:
        return "dropped"
    if late:
        return "rose"
    return "low"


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


def summarize_point(draws: list[Draw], checks: dict[str, dict], guard_start_ms: float) -> dict:
    """Counts by class, the three rows' statistics on the valid pairs, and
    the bias observations beside each class."""
    valid = [d for d in draws if d.cause == VALID]
    by_cause = {cause: [d for d in draws if d.cause == cause] for cause in CAUSES}
    past_fixed_check = [
        d for d in by_cause[CHATTER]
        if not any(
            name in d.measurements and mc_draws.outside(name, d.measurements[name], checks)
            for name in CHATTER_GUARDS
        )
    ]
    rows = {}
    for name in SPEC_ROWS:
        low, high = mc_draws.limits(name, checks)
        rows[name] = mc_draws.window_stats([d.measurements[name] for d in valid], low, high)
    all_inside = [
        d for d in valid
        if not any(mc_draws.outside(name, d.measurements[name], checks) for name in SPEC_ROWS)
    ]
    flag = {
        cause: {
            state: [d for d in group if flag_in_hold(d) == state]
            for state in ("high", "low", "dropped", "rose", "not read")
        }
        for cause, group in ((VALID, valid), *by_cause.items())
    }
    negative = [d for d in valid if d.measurements[HYSTERESIS] < 0]
    fall_by_flag = [
        d for d in valid
        if d.measurements.get("bias_ok_at_fall_ratio", 1.0) < OK_RATIO_VALID
    ]
    rise_by_flag = [
        d for d in valid
        if d.measurements.get("bias_ok_at_rise_ratio", 1.0) < OK_RATIO_VALID
    ]
    read = [d for d in draws if DV_SETTLE in d.measurements and flag_in_hold(d) != "not read"]
    dv = {
        state: mc_draws.spread([d.measurements[DV_SETTLE] for d in read if flag_in_hold(d) == state])
        for state in ("high", "low", "dropped", "rose")
    }
    vref_all = mc_draws.spread([d.measurements[VREF_READING] for d in draws if VREF_READING in d.measurements])
    return {
        "attempted": len(draws),
        "valid": len(valid),
        "by_cause": by_cause,
        "guard_start_ms": guard_start_ms,
        "chatter_past_fixed_check": past_fixed_check,
        "rows": rows,
        "all_rows_in_window": len(all_inside),
        "negative_hysteresis": negative,
        "fall_by_flag": fall_by_flag,
        "rise_by_flag": rise_by_flag,
        "flag": flag,
        "dv": dv,
        "vref_all": vref_all,
        "vref_fit": vref_fit(valid),
        "checks": checks,
    }


def derive_record(record_id: str) -> tuple[Campaign, dict[str, dict], list[Draw], list[str]]:
    record_text = mc_draws.read_source_record(EXPERIMENT_DIR, record_id)
    campaign = mc_draws.read_campaign(record_text)
    tb = testbench.load(EXPERIMENT_DIR)
    # The guard ramp's start comes from the deck, so the deck has to be the
    # one the record ran: bench_as_run refuses any other.
    bench = mc_draws.bench_as_run(record_text, tb)
    starts = {vdd: guard_ramp_start_ms(bench, vdd) for vdd in {p.vdd for p in campaign.points}}
    draws = [
        classify(point, text, tb, starts[point.vdd])
        for point, text in mc_draws.load_logs(EXPERIMENT_DIR, record_id, campaign)
    ]
    points = {}
    for label in campaign.labels:
        mine = [d for d in draws if d.point.label == label]
        points[label] = summarize_point(mine, tb.checks, starts[mine[0].point.vdd])
    return campaign, points, draws, bench


def _num(value, digits: int = 4) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _spread_cell(s: dict, digits: int = 3) -> str:
    if not s.get("n"):
        return "no draws"
    return (
        f"n={s['n']}, mean {_num(s['mean'], digits)}, σ {_num(s['stdev'], digits)}, "
        f"{_num(s['min'], digits)} to {_num(s['max'], digits)}"
    )


def render(record_id: str, campaign: Campaign, points: dict[str, dict], when: str, author: str,
           csv_name: str | None, bench: list[str]) -> str:
    attempted = sum(p["attempted"] for p in points.values())
    valid = sum(p["valid"] for p in points.values())
    out = [
        f"# Record {record_id}-draws (derived)",
        "",
        f"- **Record ID**: {record_id}-draws",
        "- **Claim**: `spec/target-spec.md#por-vth-rise`, `#por-vth-fall`, "
        "`#por-hysteresis` on the five-pad `temp_por_top` under local mismatch: "
        f"every attempted draw of `sim/por-vth-mc/records/{record_id}.md` put in "
        "one class, with the statistics of the valid pairs, the in-window "
        "counts against all attempted draws, and the `bias_core` readings of "
        "each class. Derived from that record's raw per-sample logs; it makes "
        "no new measurement and replaces no existing one.",
        "- **Netlist provenance**: derived — no simulation of its own. "
        f"Source record `{record_id}`, whose own **Netlist provenance** "
        f"field reads: {source_provenance(EXPERIMENT_DIR, record_id)}",
        "- **Corner matrix run**: none of its own; re-reads every draw of the "
        f"source record's {len(points)} binding points, {campaign.n_per_point} "
        f"attempted at each, {attempted} in all.",
        "- **Statistical convention**: same population as the source record "
        "(process held at each binding point's named corner, local mismatch "
        f"on, seed `{campaign.seed_base} + binding_index*100000 + sample`, "
        "binding_index counting the points from 0 in the order of the tables "
        "below). A draw is a valid pair when both primary `POR_RAW` crossings "
        "and their hysteresis were measured, neither second crossing came "
        "before the half-rate guard ramp started at that draw's supply, the "
        "half-rate guard pair was measured, and the quasi-static, `VREF` and "
        "`POR_RAW` guards of `testbench/tb.json` held. The two half-rate "
        "thresholds must exist but may be outside the spec windows: such a "
        "reading is kept as a result and does not disqualify the pair. The classes "
        "and the order they are tested in are defined in this script's module "
        "docstring. σ is the sample standard deviation of the valid pairs. "
        "In-window counts are given over the valid pairs and over all "
        "attempted draws; a draw without a valid pair counts as outside the "
        "window in the second.",
        "- **Bench as run**: PTAT and CTAT each carry 1 pF and 1 TΩ to ground and RESETn 5 pF, the `por-vth` loads. "
        "The cards below are the supply waveform, loads, DUT instance, solver "
        "options and analysis of every draw, read from the fragment and manifest "
        "whose sha256 the source record states. Tool and PDK revisions are in "
        "the source record's Environment section.",
        "",
        "  ```spice",
        *(f"  {card}" for card in bench),
        "  ```",
        "",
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
    short = [label for label, p in points.items() if p["valid"] < MIN_VALID]
    low, _ = mc_draws.limits(CHATTER_GUARDS[0], next(iter(points.values()))["checks"])
    out += [
        "",
        f"{valid} of {attempted} attempted draws are valid pairs. The source "
        f"record counts {campaign.completed} draws as completed (every reading returned).",
        "",
        "A draw is chatter when its second release or second assert crossing "
        f"comes before the half-rate guard ramp starts (`{GUARD_RAMP_START}` of the "
        "cards above, evaluated at the draw's supply), or fails the bench's own "
        f"check, which puts the boundary at a fixed {fmt(low)} ms at every supply. "
        "The guard ramp starts at "
        + ", ".join(f"{p['guard_start_ms']:.3f} ms at `{label}`" for label, p in points.items())
        + ". Chatter draws that pass the bench's fixed check and are found by the "
        "guard ramp's start alone: "
        + ", ".join(f"`{label}` {len(p['chatter_past_fixed_check'])}" for label, p in points.items())
        + ".",
        "",
        (
            f"**Shortfall.** Fewer than {MIN_VALID} valid pairs at: "
            + ", ".join(f"`{s}` ({points[s]['valid']})" for s in short)
            + f". `spec/target-spec.md` section 2 asks N ≥ {MIN_VALID} for a [3σ] "
            "claim, so at those points the mean ± 3σ figures below are reported "
            "but do not support one, in either direction. The counts over "
            "attempted draws do not depend on that."
            if short else f"Every binding point has at least {MIN_VALID} valid pairs."
        ),
        "",
        "### The three rows on the valid pairs",
        "",
        "| binding point | row | window | valid N | mean | σ | mean − 3σ | mean + 3σ | "
        "mean ± 3σ in window | below | above | in window / valid | in window / attempted |",
        "|---|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|",
    ]
    for label, p in points.items():
        for name, anchor in SPEC_ROWS.items():
            s = p["rows"][name]
            low, high = mc_draws.limits(name, p["checks"])
            window = f"{fmt(low)} to {fmt(high)} {UNITS[name]}"
            if s.get("n", 0) < 2:
                out.append(
                    f"| `{label}` | `{anchor}` | {window} | {s.get('n', 0)} | n/a | n/a | n/a | n/a | "
                    f"n/a | {s['below']} | {s['above']} | {share(s['in_window'], p['valid'])} | "
                    f"{share(s['in_window'], p['attempted'])} |"
                )
                continue
            verdict = "yes" if s["parametric_3sigma_pass"] else "no"
            if p["valid"] < MIN_VALID:
                verdict += f" (N < {MIN_VALID}, open)"
            out.append(
                f"| `{label}` | `{anchor}` | {window} | {s['n']} | {fmt(s['mean'])} | {fmt(s['stdev'])} | "
                f"{fmt(s['sigma3_lo'])} | {fmt(s['sigma3_hi'])} | {verdict} | {s['below']} | {s['above']} | "
                f"{share(s['in_window'], p['valid'])} | {share(s['in_window'], p['attempted'])} |"
            )
    out += [
        "",
        "### All three rows at once",
        "",
        "| binding point | attempted | valid pairs | all three in window | of valid | of attempted |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for label, p in points.items():
        k = p["all_rows_in_window"]
        out.append(
            f"| `{label}` | {p['attempted']} | {p['valid']} | {k} | "
            f"{100.0 * k / p['valid'] if p['valid'] else 0.0:.2f} % | "
            f"{100.0 * k / p['attempted'] if p['attempted'] else 0.0:.2f} % |"
        )
    out += [
        "",
        "### Valid pairs with negative hysteresis",
        "",
        "The assert reading is above the release reading. Every guard that "
        "disqualifies a pair held, so these stay valid pairs and stay in the "
        "statistics above.",
        "",
    ]
    for label, p in points.items():
        neg = p["negative_hysteresis"]
        by_flag = [d for d in neg if d in p["fall_by_flag"]]
        out.append(
            f"- `{label}`: {len(neg)} — samples {sample_ranges(d.point.sample for d in neg)}."
            + (
                f" In {len(by_flag)} of them `BIAS_OK` was below {OK_RATIO_VALID:g}·VDD "
                "at the instant `POR_RAW` fell."
                if neg else ""
            )
        )
    out += [
        "",
        "### `bias_core` beside each class",
        "",
        "`BIAS_OK` in the primary hold, read at 8.0 ms and 10.9 ms. `high`: "
        f"within {OK_AT_RAIL_MV:g} mV of the rail at both. `low`: at neither. "
        "`dropped`: at the first only. `rose`: at the second only.",
        "",
        "| binding point | class | draws | high | low | dropped | rose | not read |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for label, p in points.items():
        for cause in (VALID, *CAUSES):
            f = p["flag"][cause]
            total = sum(len(v) for v in f.values())
            if not total:
                continue
            out.append(
                f"| `{label}` | {cause} | {total} | "
                + " | ".join(str(len(f[s])) for s in ("high", "low", "dropped", "rose", "not read"))
                + " |"
            )
    out += [
        "",
        "`BIAS_OK` at the instant of a `POR_RAW` crossing, on the valid pairs. "
        f"Below {OK_RATIO_VALID:g}·VDD the flag, which gates the comparator, "
        "was already moving when `POR_RAW` crossed 1.5 V.",
        "",
        "| binding point | valid pairs | flag low at the assert crossing | of those, assert above 2.63 V | "
        "flag low at the release crossing |",
        "|---|---:|---:|---:|---:|",
    ]
    for label, p in points.items():
        _, fall_high = mc_draws.limits("vpor_fall_v", p["checks"])
        above = sum(1 for d in p["fall_by_flag"] if fall_high is not None and d.measurements["vpor_fall_v"] > fall_high)
        out.append(
            f"| `{label}` | {p['valid']} | {len(p['fall_by_flag'])} | {above} | {len(p['rise_by_flag'])} |"
        )
    out += [
        "",
        "The settle detector's input `V(NBTOP) − V(NA)` at 10.9 ms (mV), by the "
        "state of `BIAS_OK` in the hold, over every draw that returned both. "
        "`design/bias_core.md` gives 2.1 to 3.6 mV without mismatch.",
        "",
        "| binding point | flag high | flag low | flag dropped | flag rose |",
        "|---|---|---|---|---|",
    ]
    for label, p in points.items():
        out.append(
            f"| `{label}` | " + " | ".join(_spread_cell(p["dv"][s]) for s in ("high", "low", "dropped", "rose")) + " |"
        )
    out += [
        "",
        "`VREF` at 10.9 ms (V) over every draw that returned it, and the "
        "least-squares line of the release threshold on it over the valid pairs.",
        "",
        "| binding point | `VREF`, all read draws | valid pairs | `VREF` σ (mV) | release σ (mV) | r | "
        "slope (V/V) | release σ with the line removed (mV) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for label, p in points.items():
        fit = p["vref_fit"]
        cell = _spread_cell(p["vref_all"], 4)
        if fit is None:
            out.append(f"| `{label}` | {cell} | {p['valid']} | n/a | n/a | n/a | n/a | n/a |")
            continue
        out.append(
            f"| `{label}` | {cell} | {fit['n']} | {fit['vref_stdev'] * 1e3:.2f} | {fit['stdev'] * 1e3:.2f} | "
            f"{fit['r']:.3f} | {fit['slope']:.3f} | {fit['residual_stdev'] * 1e3:.2f} |"
        )
    out += [
        "",
        "### Draws without a valid pair, by sample",
        "",
        f"The seed of a sample is `{campaign.seed_base} + binding_index*100000 + sample`.",
        "",
    ]
    for index, (label, p) in enumerate(points.items()):
        out.append(f"- `{label}` (binding_index {index}, seeds from {campaign.seed_base + index * 100_000}):")
        for cause in CAUSES:
            group = p["by_cause"][cause]
            out.append(f"  - {cause}: {len(group)} — samples {sample_ranges(d.point.sample for d in group)}")
            if cause == MISSING and group:
                no_release = [d for d in group if "vpor_rise_v" not in d.measurements]
                out.append(
                    f"    - no release crossing: {len(no_release)}; release found, no assert crossing: "
                    f"{len(group) - len(no_release)}"
                )
    out += [
        "",
        "- **Links**:",
        f"  - Source record: `sim/por-vth-mc/records/{record_id}.md`",
        f"  - Raw per-sample logs: {campaign.raw_logs_link(EXPERIMENT_DIR.name, record_id)}",
    ]
    if csv_name:
        out.append(
            f"  - Every attempted draw with its seed, class and readings: `sim/por-vth-mc/records/{csv_name}`"
        )
    out += [
        "  - Derivation: `sim/por-vth-mc/analyze_draws.py`",
        f"- **Timestamp / author**: {when}, {author}",
        "- **Supersedes**: (none)",
        "",
        "---",
        "",
        "Written by `sim/por-vth-mc/analyze_draws.py`. Append-only: never edit or delete this",
        "file — a re-derivation mints a new record (see `sim/README.md`).",
        "",
    ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Account for every draw of a por-vth-mc record.")
    parser.add_argument("record_id", help="the por-vth-mc <record-id> to derive from")
    parser.add_argument("--write", action="store_true",
                        help="write records/<record-id>-draws.md and -draws.csv (default: stdout)")
    add_author_arg(parser)
    args = parser.parse_args(argv)

    try:
        campaign, points, draws, bench = derive_record(args.record_id)
    except (FileNotFoundError, ValueError, evidence_store.EvidenceStoreError) as exc:
        print(exc, file=sys.stderr)
        return 2

    csv_name = f"{args.record_id}-draws.csv"
    text = render(args.record_id, campaign, points, now_iso(), args.author,
                  csv_name if args.write else None, bench)
    if not args.write:
        print(text)
        return 0
    try:
        csv_path = write_derived_record(mc_draws.draws_csv(draws, CSV_COLUMNS), RECORDS_DIR, csv_name)
        path = write_derived_record(text, RECORDS_DIR, f"{args.record_id}-draws.md")
    except RecordExists as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {path}\nwrote {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
