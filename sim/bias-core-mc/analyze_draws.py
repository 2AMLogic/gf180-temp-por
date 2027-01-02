#!/usr/bin/env python3
"""Account for every draw of a bias-core-mc record (bias_core alone).

    python3 sim/bias-core-mc/analyze_draws.py <record-id> [--write]

The bench ramps the rail up, holds it, ramps it back down to 2.0 V, then
collapses it (``testbench/stimulus.spice``). This script reads every raw log
of the record and puts each attempted draw in exactly one class, by where
``BIAS_OK`` first crosses the 1.0 V assertion threshold downwards after the
cold start. Tested in this order:

- ``unreadable``: no log, a log that reports an aborted analysis, a log
  without the readings taken at fixed times, or readings that contradict
  each other. Each crossing is read three ways (first time, rail, last
  time), so a crossing with only some of them is a lost reading and not a
  missing edge. One with none of them is a missing edge only if ngspice
  reported that its measurement failed (``mc_draws.lost_reading``).
- ``never asserts``: no upward crossing up to the end of the hold.
- ``drops out before the hold``: asserted, then fell on the rising rail.
  Most fall on the quasi-static ramp, where the crossing is timed. A flag
  that both asserts and falls inside the cold start is in this class too:
  downward crossings are searched only from the end of the cold start, so
  that fall is not timed, and the draw is recognised by the flag being low
  at both hold samples with no upward crossing after the cold start. Such
  draws are counted separately in the derived record.
- ``drops out in the hold``: fell while the rail was held at its value.
- ``drops out on the falling ramp``: fell between the end of the hold and
  the 2.0 V endpoint.
- ``holds through both``: still asserted when the rail reached the 2.0 V
  endpoint of the falling ramp.

The segment boundaries are computed from the ``params`` of
``testbench/tb.json`` and the binding point's supply, the same numbers the
stimulus runs on. A falling-ramp dropout is also binned by the rail it
happened at, against the assert window of ``spec/target-spec.md``
(2.22 to 2.63 V): above the window, inside it, or below it.

``VREF``, ``BIAS_OK`` and the settle detector's input ``V(NBTOP) - V(NA)``
are read in the hold on every draw and summarised over all readable draws
and per class.

It is a derivation from recorded evidence and makes no measurement.

Stdlib only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

EXPERIMENT_DIR = Path(__file__).resolve().parent
RECORDS_DIR = EXPERIMENT_DIR / "records"
REPO_ROOT = EXPERIMENT_DIR.parent.parent

sys.path.insert(0, str(REPO_ROOT / "sim"))

import mc_draws  # noqa: E402
from harness import evidence_store, montecarlo, testbench  # noqa: E402
from harness.cliutil import add_author_arg, now_iso, write_derived_record  # noqa: E402
from harness.report import RecordExists, source_provenance  # noqa: E402
from mc_draws import Campaign, Draw, sample_ranges, share  # noqa: E402

#: Readings taken at a fixed time. Every completed transient has them.
TIME_ANCHORED = (
    "vref_hold_early_v", "vref_hold_late_v", "bias_ok_hold_early_v", "bias_ok_hold_late_v",
    "ok_hold_droop_mv", "ok_hold_early_droop_mv", "dv_settle_early_mv", "dv_settle_late_mv",
)

#: The readings of one crossing. ngspice finds all of them or none.
RISE_READINGS = ("t_ok_rise_ms", "v_ok_rise_v", "t_ok_rise_last_ms")
FALL_READINGS = ("t_ok_fall_ms", "v_ok_fall_v", "t_ok_fall_last_ms")

NEVER = "never asserts"
BEFORE_HOLD = "drops out before the hold"
IN_HOLD = "drops out in the hold"
ON_RAMP = "drops out on the falling ramp"
HOLDS = "holds through both"
UNREADABLE = "unreadable"
CLASSES = (NEVER, BEFORE_HOLD, IN_HOLD, ON_RAMP, HOLDS, UNREADABLE)

#: Detail of a ``drops out before the hold`` draw whose fall is not timed.
COLD_START_FALL = "fell inside the cold start, below 2.0 V, before the crossing search begins"

#: The BIAS_OK level every crossing in ``testbench/tb.json`` is taken at.
ASSERT_THRESHOLD_V = 1.0
#: The rail the falling ramp stops at.
RAMP_ENDPOINT_V = 2.0
#: The start of every quasi-static segment (the stimulus's own 2.0 V knee).
RAMP_START_V = 2.0
#: The assert window of spec/target-spec.md#por-vth-fall, for binning a
#: falling-ramp dropout by the rail it happened at.
FALL_WINDOW_V = (2.22, 2.63)
#: Slack on a segment boundary, in ms: a crossing is interpolated between
#: two solver timepoints.
EDGE_MS = 1e-3

#: Hold readings summarised per class: name -> (heading, decimals).
OBSERVED = {
    "vref_hold_late_v": ("`VREF` at 10.9 ms (V)", 4),
    "dv_settle_late_mv": ("`V(NBTOP) − V(NA)` at 10.9 ms (mV)", 3),
    "ok_hold_droop_mv": ("`VDD − BIAS_OK` at 10.9 ms (mV)", 3),
}

CSV_COLUMNS = [
    "vref_hold_early_v", "vref_hold_late_v", "vref_hold_drift_mv",
    "bias_ok_hold_early_v", "bias_ok_hold_late_v", "ok_hold_early_droop_mv", "ok_hold_droop_mv",
    "dv_settle_early_mv", "dv_settle_late_mv", "noko_hold_v", "ibias_hold_na",
    "v_ok_rise_v", "t_ok_rise_ms", "t_ok_rise_last_ms", "v_ok_fall_v", "t_ok_fall_ms", "t_ok_fall_last_ms",
]


def segments_ms(params: dict, vdd: float) -> dict[str, float]:
    """The stimulus's segment boundaries for one supply, in ms."""
    ramp = (vdd - RAMP_START_V) / float(params["dvdd_dt_v_per_s"])
    t_a = float(params["t_pre_s"])
    t_b = t_a + ramp
    t_c = t_b + float(params["t_hold_s"])
    t_d = t_c + ramp
    return {"t_a": t_a * 1e3, "t_b": t_b * 1e3, "t_c": t_c * 1e3, "t_d": t_d * 1e3}


def partial_crossing(m: dict[str, float]) -> str | None:
    """Why the crossing readings cannot be taken at face value, or ``None``."""
    for edge, names in (("upward", RISE_READINGS), ("downward", FALL_READINGS)):
        absent = [name for name in names if name not in m]
        if absent and len(absent) < len(names):
            return f"{edge} crossing found, but no reading for " + ", ".join(absent)
    if "t_ok_fall_ms" in m and "t_ok_rise_ms" not in m:
        return "downward crossing without an upward crossing"
    return None


def classify(point: montecarlo.McPoint, text: str | None, tb: testbench.Testbench) -> Draw:
    """Put one draw's raw log in exactly one class; see the module docstring."""
    if text is None:
        return Draw(point, UNREADABLE, "no log returned")
    m = mc_draws.readings(text)
    aborted = mc_draws.solver_abort(text)
    if aborted:
        return Draw(point, UNREADABLE, aborted, m)
    absent = [name for name in TIME_ANCHORED if name not in m]
    if absent:
        return Draw(point, UNREADABLE, "no reading for " + ", ".join(absent), m)
    lost = partial_crossing(m) or mc_draws.lost_reading(text, RISE_READINGS + FALL_READINGS, tb)
    if lost:
        return Draw(point, UNREADABLE, lost, m)
    seg = segments_ms(tb.params, point.vdd)
    high_in_hold = min(m["bias_ok_hold_early_v"], m["bias_ok_hold_late_v"]) > ASSERT_THRESHOLD_V
    rise = m.get("t_ok_rise_ms")
    if rise is None or rise > seg["t_c"] + EDGE_MS:
        if m["bias_ok_hold_early_v"] > ASSERT_THRESHOLD_V or m["bias_ok_hold_late_v"] > ASSERT_THRESHOLD_V:
            return Draw(point, UNREADABLE, "BIAS_OK above the threshold in the hold without an upward crossing", m)
        detail = "no upward crossing" if rise is None else f"first upward crossing at {rise:.3f} ms, after the hold"
        return Draw(point, NEVER, detail, m)
    fall = m.get("t_ok_fall_ms")
    if fall is None:
        # No downward crossing from t_a on. If the last upward crossing is in
        # the cold start and the flag is low at both hold samples, it fell
        # inside the cold start, ahead of the search, and stayed low.
        low_in_hold = max(m["bias_ok_hold_early_v"], m["bias_ok_hold_late_v"]) <= ASSERT_THRESHOLD_V
        if low_in_hold and m["t_ok_rise_last_ms"] <= seg["t_a"] + EDGE_MS:
            return Draw(point, BEFORE_HOLD, COLD_START_FALL, m)
        return Draw(point, UNREADABLE, "asserted, but no downward crossing although the rail collapses", m)
    rail = m["v_ok_fall_v"]
    if fall < seg["t_b"] - EDGE_MS:
        return Draw(point, BEFORE_HOLD, f"fell at {rail:.4f} V on the rising ramp", m)
    if fall <= seg["t_c"] + EDGE_MS:
        return Draw(point, IN_HOLD, f"fell {fall - seg['t_b']:.3f} ms into the hold", m)
    if fall <= seg["t_d"] - EDGE_MS and rail > RAMP_ENDPOINT_V:
        return Draw(point, ON_RAMP, f"fell at {rail:.4f} V", m)
    if not high_in_hold:
        return Draw(point, UNREADABLE, "no downward crossing before the endpoint, yet BIAS_OK low in the hold", m)
    return Draw(point, HOLDS, f"fell at {rail:.4f} V, after the endpoint", m)


def summarize_point(draws: list[Draw]) -> dict:
    by_class = {name: [d for d in draws if d.cause == name] for name in CLASSES}
    readable = [d for d in draws if d.cause != UNREADABLE]
    low, high = FALL_WINDOW_V
    ramp = by_class[ON_RAMP]
    observed = {
        name: {
            "all": mc_draws.spread([d.measurements[name] for d in readable]),
            **{
                cls: mc_draws.spread([d.measurements[name] for d in by_class[cls]])
                for cls in CLASSES if cls != UNREADABLE
            },
        }
        for name in OBSERVED
    }
    asserted = [d for d in readable if d.cause != NEVER]
    return {
        "attempted": len(draws),
        "by_class": by_class,
        "cold_start_fall": [d for d in by_class[BEFORE_HOLD] if d.detail == COLD_START_FALL],
        "ramp_above": [d for d in ramp if d.measurements["v_ok_fall_v"] > high],
        "ramp_inside": [d for d in ramp if low <= d.measurements["v_ok_fall_v"] <= high],
        "ramp_below": [d for d in ramp if d.measurements["v_ok_fall_v"] < low],
        "observed": observed,
        "v_ok_rise": mc_draws.spread([d.measurements["v_ok_rise_v"] for d in asserted if "v_ok_rise_v" in d.measurements]),
        "v_ok_fall_ramp": mc_draws.spread([d.measurements["v_ok_fall_v"] for d in ramp]),
        "reasserted": [
            d for d in asserted
            if "t_ok_rise_last_ms" in d.measurements
            and d.measurements["t_ok_rise_last_ms"] - d.measurements["t_ok_rise_ms"] > EDGE_MS
        ],
    }


def derive_record(record_id: str) -> tuple[Campaign, dict[str, dict], list[Draw], dict, list[str]]:
    record_text = mc_draws.read_source_record(EXPERIMENT_DIR, record_id)
    campaign = mc_draws.read_campaign(record_text)
    tb = testbench.load(EXPERIMENT_DIR)
    mc_draws.require_recorded_manifest(record_text, tb)
    draws = [
        classify(point, text, tb)
        for point, text in mc_draws.load_logs(EXPERIMENT_DIR, record_id, campaign)
    ]
    points = {
        label: summarize_point([d for d in draws if d.point.label == label])
        for label in campaign.labels
    }
    return campaign, points, draws, dict(tb.params), mc_draws.bench_as_run(record_text, tb)


def _cell(s: dict, digits: int) -> str:
    if not s.get("n"):
        return "no draws"
    sigma = "n/a" if s["stdev"] is None else f"{s['stdev']:.{digits}f}"
    return f"n={s['n']}, mean {s['mean']:.{digits}f}, σ {sigma}, {s['min']:.{digits}f} to {s['max']:.{digits}f}"


def render(record_id: str, campaign: Campaign, points: dict[str, dict], params: dict,
           when: str, author: str, csv_name: str | None, bench: list[str]) -> str:
    attempted = sum(p["attempted"] for p in points.values())
    by_point = {p.label: p for p in campaign.points}
    out = [
        f"# Record {record_id}-draws (derived)",
        "",
        f"- **Record ID**: {record_id}-draws",
        "- **Claim**: no spec row. Whether `bias_core` alone asserts `BIAS_OK` "
        "and holds it under local mismatch: every attempted draw of "
        f"`sim/bias-core-mc/records/{record_id}.md` put in one class, with the "
        "hold readings of `VREF`, `BIAS_OK` and `V(NBTOP) − V(NA)` per class. "
        "Cell-level evidence beside the five-pad campaign `sim/por-vth-mc/`. "
        "Derived from that record's raw per-sample logs; it makes no new "
        "measurement and replaces no existing one.",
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
        f"below). **Assertion threshold**: `BIAS_OK` = {ASSERT_THRESHOLD_V:g} V. "
        f"**Hold interval**: {float(params['t_hold_s']) * 1e3:g} ms at the "
        "binding point's supply, starting when the "
        f"{float(params['dvdd_dt_v_per_s']):g} V/s rising ramp reaches it "
        "(boundaries per point in the first table). **Falling-ramp endpoint**: "
        f"{RAMP_ENDPOINT_V:g} V, reached at the same rate. Downward crossings "
        f"are searched from the end of the {float(params['t_pre_s']) * 1e3:g} ms "
        "cold start. The classes and the order they are tested in are defined "
        "in this script's module docstring. σ is the sample standard deviation.",
        "- **Bench as run**: IBIAS carries the two diode-connected nfets of the consumer replica through a 0 V ammeter; VREF and BIAS_OK are unloaded. "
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
        "| binding point | hold (ms) | falling ramp (ms) | attempted | " + " | ".join(CLASSES) + " | sum |",
        "|---|---|---|---:|" + "---:|" * (len(CLASSES) + 1),
    ]
    for label, p in points.items():
        seg = segments_ms(params, by_point[label].vdd)
        counts = [len(p["by_class"][name]) for name in CLASSES]
        out.append(
            f"| `{label}` | {seg['t_b']:.3f} to {seg['t_c']:.3f} | {seg['t_c']:.3f} to {seg['t_d']:.3f} | "
            f"{p['attempted']} | " + " | ".join(str(c) for c in counts) + f" | {sum(counts)} |"
        )
    out += [
        "",
        "As a share of the attempted draws:",
        "",
        "| binding point | never asserts | drops out (before, in or after the hold) | holds through both | unreadable |",
        "|---|---:|---:|---:|---:|",
    ]
    for label, p in points.items():
        n = p["attempted"]
        dropped = sum(len(p["by_class"][name]) for name in (BEFORE_HOLD, IN_HOLD, ON_RAMP))
        out.append(
            f"| `{label}` | {share(len(p['by_class'][NEVER]), n)} | {share(dropped, n)} | "
            f"{share(len(p['by_class'][HOLDS]), n)} | {share(len(p['by_class'][UNREADABLE]), n)} |"
        )
    untimed = {label: p["cold_start_fall"] for label, p in points.items() if p["cold_start_fall"]}
    out += [
        "",
        f"Of the draws that drop out before the hold, {sum(len(v) for v in untimed.values())} "
        "assert and fall inside the cold start, below the 2.0 V at which the crossing search "
        "begins. Their fall is not timed: they are recognised by a flag that is low at both "
        "hold samples with no upward crossing after the cold start."
        + ("".join(
            f" `{label}`: samples {sample_ranges(d.point.sample for d in group)}."
            for label, group in untimed.items()
        )),
    ]
    low, high = FALL_WINDOW_V
    out += [
        "",
        "### Falling-ramp dropouts by rail",
        "",
        f"Against the assert window of `spec/target-spec.md#por-vth-fall` ({low:g} to {high:g} V). "
        "A comparator gated by this flag asserts no later than the flag drops.",
        "",
        f"| binding point | on the falling ramp | above {high:g} V | {low:g} to {high:g} V | "
        f"{RAMP_ENDPOINT_V:g} to {low:g} V | dropout rail (V) |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for label, p in points.items():
        out.append(
            f"| `{label}` | {len(p['by_class'][ON_RAMP])} | {len(p['ramp_above'])} | {len(p['ramp_inside'])} | "
            f"{len(p['ramp_below'])} | {_cell(p['v_ok_fall_ramp'], 4)} |"
        )
    out += [
        "",
        "### Assertion",
        "",
        "The rail at which `BIAS_OK` first crosses the threshold upwards, over the draws that "
        "asserted, and the draws whose last upward crossing is later than their first "
        "(the flag dropped out and came back).",
        "",
        "| binding point | assertion rail (V) | re-asserted |",
        "|---|---|---:|",
    ]
    for label, p in points.items():
        out.append(f"| `{label}` | {_cell(p['v_ok_rise'], 4)} | {len(p['reasserted'])} |")
    for name, (heading, digits) in OBSERVED.items():
        out += [
            "",
            f"### {heading}",
            "",
            "| binding point | all readable draws | " + " | ".join(c for c in CLASSES if c != UNREADABLE) + " |",
            "|---|---|" + "---|" * (len(CLASSES) - 1),
        ]
        for label, p in points.items():
            o = p["observed"][name]
            out.append(
                f"| `{label}` | {_cell(o['all'], digits)} | "
                + " | ".join(_cell(o[c], digits) for c in CLASSES if c != UNREADABLE) + " |"
            )
    out += [
        "",
        "### Draws that did not hold, by sample",
        "",
        f"The seed of a sample is `{campaign.seed_base} + binding_index*100000 + sample`.",
        "",
    ]
    for index, (label, p) in enumerate(points.items()):
        out.append(f"- `{label}` (binding_index {index}, seeds from {campaign.seed_base + index * 100_000}):")
        for name in CLASSES:
            if name == HOLDS:
                continue
            group = p["by_class"][name]
            out.append(f"  - {name}: {len(group)} — samples {sample_ranges(d.point.sample for d in group)}")
    out += [
        "",
        "- **Links**:",
        f"  - Source record: `sim/bias-core-mc/records/{record_id}.md`",
        f"  - Raw per-sample logs: {campaign.raw_logs_link(EXPERIMENT_DIR.name, record_id)}",
    ]
    if csv_name:
        out.append(
            f"  - Every attempted draw with its seed, class and readings: `sim/bias-core-mc/records/{csv_name}`"
        )
    out += [
        "  - Derivation: `sim/bias-core-mc/analyze_draws.py`",
        f"- **Timestamp / author**: {when}, {author}",
        "- **Supersedes**: (none)",
        "",
        "---",
        "",
        "Written by `sim/bias-core-mc/analyze_draws.py`. Append-only: never edit or delete this",
        "file — a re-derivation mints a new record (see `sim/README.md`).",
        "",
    ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Account for every draw of a bias-core-mc record.")
    parser.add_argument("record_id", help="the bias-core-mc <record-id> to derive from")
    parser.add_argument("--write", action="store_true",
                        help="write records/<record-id>-draws.md and -draws.csv (default: stdout)")
    add_author_arg(parser)
    args = parser.parse_args(argv)

    try:
        campaign, points, draws, params, bench = derive_record(args.record_id)
    except (FileNotFoundError, ValueError, evidence_store.EvidenceStoreError) as exc:
        print(exc, file=sys.stderr)
        return 2

    csv_name = f"{args.record_id}-draws.csv"
    text = render(args.record_id, campaign, points, params, now_iso(), args.author,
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
