#!/usr/bin/env python3
"""Replay two reported draws of por-top-vth-mc and say what each one is.

    python3 sim/por-top-vth-mc/control/run_seed_replay.py [--backend batch]

Issue #936 reported two draws from a debug run of a deck that was not
committed: one with no ``POR_RAW`` crossing, one with an assert reading of
2.945 V and negative hysteresis. This control runs both draws again on the
committed deck, so the question "circuit, solver or measurement?" has a
reproducible answer.

Each draw runs twice on the same die (same seed, so the same mismatch draw):

    campaign  the deck the campaign runs for that draw, unchanged, with
              probes added after its own readings
    tight     the same deck with reltol 1e-6 and a 2 us maximum timestep

The probes read the ``BIAS_OK`` detector (its two inputs ``NA`` and
``NBTOP``, its gain node ``NOKO`` and the flag itself), the comparator's
inputs, and the time and supply of every ``BIAS_OK`` and ``POR_RAW`` edge.

A draw is called ``circuit`` when both solves give the same class and the
same readings, and the ``POR_RAW`` behaviour follows ``BIAS_OK``. Anything
else is left ``unresolved``.

It writes ``decks/``, ``logs/`` and ``results.md``. It is a control: it
runs two draws and substantiates no spec row (``sim/README.md``, "Control
experiments"). ``--backend batch`` (or ``$KLT_SIM_BACKEND=batch``) runs the
four decks as one fleet job. ``--report-only`` simulates nothing and writes
``results.md`` again from the logs already in ``logs/``.
"""

from __future__ import annotations

import argparse
import dataclasses
import importlib.util
import sys
from pathlib import Path

CONTROL = Path(__file__).resolve().parent
EXPERIMENT_DIR = CONTROL.parent
SIM = EXPERIMENT_DIR.parent
REPO_ROOT = SIM.parent
sys.path.insert(0, str(SIM))

from harness import cliutil, klt_batch, montecarlo, runner, testbench  # noqa: E402
from harness.cliutil import fmt  # noqa: E402

#: (binding point, sample, seed as reported in issue #936).
REPORTED = (("vth-rise-max", 1, 20261232), ("vth-fall-max", 0, 20561231))

TIGHT_OPTIONS = {"reltol": "reltol=1e-6"}
TIGHT_MAX_STEP = "2u"
#: The slow variant takes several times the campaign deck's ten seconds.
TIMEOUT_S = 1500

#: Node probes at fixed times: name -> (expression, time). 8.0 ms and 10.9 ms
#: are the bench's own settling samples inside the primary hold; 14.5 ms is
#: inside the primary down-ramp at both supplies.
NODE_PROBES = {
    "d_ok_early": ("v(xdut.bias_ok)", "8.0m"),
    "d_ok_hold": ("v(xdut.bias_ok)", "10.9m"),
    "d_na_hold": ("v(xdut.xbias.na)", "10.9m"),
    "d_nbtop_hold": ("v(xdut.xbias.nbtop)", "10.9m"),
    "d_noko_hold": ("v(xdut.xbias.noko)", "10.9m"),
    "d_nokx_hold": ("v(xdut.xbias.nokx)", "10.9m"),
    "d_vref_hold": ("v(xdut.vref)", "10.9m"),
    "d_sns_hold": ("v(xdut.xcmp.sns)", "10.9m"),
    "d_ok_ramp": ("v(xdut.bias_ok)", "14.5m"),
    "d_na_ramp": ("v(xdut.xbias.na)", "14.5m"),
    "d_nbtop_ramp": ("v(xdut.xbias.nbtop)", "14.5m"),
}
#: Edge probes: signal -> (expression, level). Three of each direction cover
#: the primary segment, an early extra edge and the guard segment.
EDGE_PROBES = {"ok": ("v(xdut.bias_ok)", "1.0"), "praw": ("v(xdut.por_raw)", "1.5")}
EDGES = tuple((kind, i) for kind in ("rise", "fall") for i in (1, 2, 3))
#: For a draw that chatters: the POR_RAW edge and the BIAS_OK edge it is
#: compared with. BIAS_OK rises once at power-up, so its first fall and its
#: second rise are the ones after the hold.
CHATTER_PAIRS = {"fall1": "fall1", "rise2": "rise2"}
#: How close in time a POR_RAW edge has to be to a BIAS_OK edge to be attributed
#: to it. The two are read at different levels (1.5 V and 1.0 V), so their
#: order inside this window says nothing.
FOLLOW_S = 50e-6


def probe_lines() -> list[str]:
    lines = ["  meas tran d_praw_max max v(xdut.por_raw) from=1.5m to=55m"]
    lines += [f"  meas tran {name} find {expr} at={at}" for name, (expr, at) in NODE_PROBES.items()]
    for signal, (expr, level) in EDGE_PROBES.items():
        for kind, i in EDGES:
            lines.append(f"  meas tran d_{signal}_{kind}{i}_s when {expr}={level} {kind}={i}")
            lines.append(f"  meas tran d_{signal}_{kind}{i}_vdd find v(vdd) when {expr}={level} {kind}={i}")
    return lines


def variant_tb(tb: testbench.Testbench, variant: str) -> testbench.Testbench:
    if variant == "campaign":
        return tb
    options = type(tb.options)(
        next((new for key, new in TIGHT_OPTIONS.items() if option.startswith(key + "=")), option)
        for option in tb.options
    )
    analyses = type(tb.analyses)((f"{tb.analyses[0]} 0 {TIGHT_MAX_STEP}", *tb.analyses[1:]))
    return dataclasses.replace(tb, options=options, analyses=analyses)


def load_classifier():
    spec = importlib.util.spec_from_file_location(
        "por_top_vth_mc_analyze_draws", EXPERIMENT_DIR / "analyze_draws.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def replay_points(tb: testbench.Testbench) -> list[tuple[str, montecarlo.McPoint, str]]:
    """``(run name, point, variant)`` for the four runs, seeds checked."""
    bindings = montecarlo.load_binding_points(tb)
    grid = montecarlo.build_mc_grid(
        bindings, max(sample for _, sample, _ in REPORTED) + 1, int(tb.mc["seed_base"]),
        enforce_min=False,
    )
    by_key = {(p.label, p.sample): p for p in grid}
    runs = []
    for label, sample, seed in REPORTED:
        point = by_key[(label, sample)]
        if point.seed != seed:
            raise SystemExit(
                f"{label} sample {sample} is seed {point.seed} under this manifest, "
                f"not the reported {seed}"
            )
        for variant in ("campaign", "tight"):
            # The run name is the deck and log name; the label keeps the two
            # variants of one draw apart in a deck-list request.
            named = dataclasses.replace(point, label=f"{label}.{variant}")
            runs.append((named.corner_id, named, variant))
    return runs


def _with_probes(deck: str) -> str:
    head, tail = deck.rsplit(".endc", 1)
    return head + "\n".join(probe_lines()) + "\n.endc" + tail


def _edges(d: dict[str, float], signal: str, kind: str) -> str:
    found = [
        f"{d[f'd_{signal}_{kind}{i}_s'] * 1e3:.4f} ms at {d[f'd_{signal}_{kind}{i}_vdd']:.4f} V"
        for i in (1, 2, 3) if f"d_{signal}_{kind}{i}_s" in d
    ]
    return "; ".join(found) or "none"


def _gap_us(d: dict[str, float], praw_edge: str, ok_edge: str) -> float | None:
    """Microseconds from a ``BIAS_OK`` edge to a ``POR_RAW`` edge, if both exist."""
    t, t_ok = d.get(f"d_praw_{praw_edge}_s"), d.get(f"d_ok_{ok_edge}_s")
    return None if t is None or t_ok is None else (t - t_ok) * 1e6


def _follows(d: dict[str, float], praw_edge: str, ok_edge: str) -> bool:
    gap = _gap_us(d, praw_edge, ok_edge)
    return gap is not None and abs(gap) <= FOLLOW_S * 1e6


def judge(cause: str, campaign: dict, tight: dict, same: bool, mod) -> tuple[str, str]:
    """``(class, reason)`` for one draw from its two solves."""
    if not same:
        return "unresolved", "the two solves disagree"
    if cause == mod.MISSING:
        low = all(d.get(name, 1.0) < 0.1 for d in (campaign, tight) for name in ("d_ok_early", "d_ok_hold"))
        armed = all(d.get("d_sns_hold", 0.0) > d.get("d_vref_hold", 9.9) for d in (campaign, tight))
        if low and armed:
            return "circuit", (
                "`BIAS_OK` is low through the whole hold while `VREF` is up and the divider tap "
                "is above it, so the comparator is held off by the flag"
            )
        return "unresolved", "`BIAS_OK` is not low through the hold"
    if cause == mod.CHATTER:
        ok = all(
            _follows(d, "fall1", CHATTER_PAIRS["fall1"]) and _follows(d, "rise2", CHATTER_PAIRS["rise2"])
            for d in (campaign, tight)
        )
        if ok:
            return "circuit", (
                "the first `POR_RAW` fall and the early second rise each lie within "
                f"{FOLLOW_S * 1e6:.0f} µs of a `BIAS_OK` edge in the same direction, so the flag "
                "gates the comparator off and on; the readings are real edges but not a "
                "threshold pair"
            )
        return "unresolved", "the extra `POR_RAW` edges do not coincide with `BIAS_OK` edges"
    return "unresolved", f"class `{cause}` is not one this control explains"


def results_md(tb, pdk, engine, backend, runs, logs, mod) -> str:
    out = [
        "# Replay of two reported `por-top-vth-mc` draws",
        "",
        f"`{engine}`, backend `{backend}`, {pdk.variant} at open_pdks `{pdk.version}`.",
        f"Deck revision: `sim/por-top-vth-mc/testbench/{tb.netlist.name}` sha256",
        f"`{tb.netlist_sha256}`, composed by `sim/harness/montecarlo.py` with the",
        f"options and analyses of `testbench/tb.json`. Seed base {tb.mc['seed_base']}",
        "(seed = base + binding_index × 100000 + sample). The decks as run are in `decks/`.",
        "",
        "`campaign` is the campaign's deck for the draw with probes added after its",
        f"readings. `tight` is the same die with `{TIGHT_OPTIONS['reltol']}` and a",
        f"{TIGHT_MAX_STEP.replace('u', ' µ')}s maximum timestep. Class is `analyze_draws.py`'s.",
        "",
    ]
    verdicts = []
    for label, sample, seed in REPORTED:
        pair = {v: (name, point) for name, point, v in runs
                if point.sample == sample and point.label == f"{label}.{v}"}
        parsed, draws = {}, {}
        for variant, (name, point) in pair.items():
            text = logs[name]
            parsed[variant] = runner.parse_bare_measurements(text)
            draws[variant] = mod.classify(point, text, tb.checks, mod.guard_segment(tb, point.vdd))
        c, t = draws["campaign"], draws["tight"]
        primary = ("vpor_rise_v", "vpor_fall_v")
        same = c.cause == t.cause and all(
            (name in c.measurements) == (name in t.measurements)
            and abs(c.measurements.get(name, 0.0) - t.measurements.get(name, 0.0)) <= 1e-3
            for name in primary
        )
        verdict, reason = judge(c.cause, parsed["campaign"], parsed["tight"], same, mod)
        verdicts.append((label, sample, seed, c.cause, verdict, reason))
        bp = pair["campaign"][1]
        out += [
            f"## `{label}` sample {sample}, seed {seed}",
            "",
            f"Corner `{bp.corner.name}`, {bp.temp_c:g} °C, {bp.vdd:.2f} V.",
            "",
            "| Reading | campaign | tight |",
            "|---|---|---|",
        ]

        def row(title, get):
            out.append(f"| {title} | {get('campaign')} | {get('tight')} |")

        def reading(name, scale=1.0):
            return lambda v: fmt(parsed[v][name] * scale) if name in parsed[v] else "not measured"

        row("Class", lambda v: draws[v].cause)
        row("`vpor_rise_v` (V)", lambda v: fmt(draws[v].measurements.get("vpor_rise_v")))
        row("`vpor_fall_v` (V)", lambda v: fmt(draws[v].measurements.get("vpor_fall_v")))
        row("`v_hys_mv` (mV)", lambda v: fmt(draws[v].measurements.get("v_hys_mv")))
        row("`POR_RAW` maximum after 1.5 ms (V)", reading("d_praw_max"))
        row("`BIAS_OK` at 8.0 ms (V)", reading("d_ok_early"))
        row("`BIAS_OK` at 10.9 ms (V)", reading("d_ok_hold"))
        row("`BIAS_OK` at 14.5 ms, on the down-ramp (V)", reading("d_ok_ramp"))
        row("`NBTOP − NA` at 10.9 ms (mV)",
            lambda v: fmt((parsed[v]["d_nbtop_hold"] - parsed[v]["d_na_hold"]) * 1e3))
        row("`NBTOP − NA` at 14.5 ms (mV)",
            lambda v: fmt((parsed[v]["d_nbtop_ramp"] - parsed[v]["d_na_ramp"]) * 1e3))
        row("`NOKO` at 10.9 ms (V)", reading("d_noko_hold"))
        row("`NOKX` at 10.9 ms (V)", reading("d_nokx_hold"))
        row("`VREF` at 10.9 ms (V)", reading("d_vref_hold"))
        row("`SNS` (divider tap) at 10.9 ms (V)", reading("d_sns_hold"))
        for signal, title in (("ok", "`BIAS_OK` through 1.0 V"), ("praw", "`POR_RAW` through 1.5 V")):
            for kind in ("rise", "fall"):
                row(f"{title}, {kind}s", lambda v, s=signal, k=kind: _edges(parsed[v], s, k))
        for praw_edge, ok_edge in CHATTER_PAIRS.items():
            row(f"`POR_RAW` {praw_edge[:-1]} {praw_edge[-1]} after `BIAS_OK` {ok_edge[:-1]} {ok_edge[-1]} (µs)",
                lambda v, a=praw_edge, b=ok_edge: (
                    "n/a" if _gap_us(parsed[v], a, b) is None else f"{_gap_us(parsed[v], a, b):+.2f}"))
        out += ["", f"**{verdict}**: {reason}.", ""]
    out += [
        "## Classification",
        "",
        "| Draw | Seed | Class in the campaign | Cause |",
        "|---|---:|---|---|",
    ]
    for label, sample, seed, cause, verdict, _ in verdicts:
        out.append(f"| `{label}` sample {sample} | {seed} | {cause} | {verdict} |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    klt_batch.add_backend_argument(parser)
    parser.add_argument("--report-only", action="store_true",
                        help="write results.md from the logs already in logs/; run nothing")
    args = parser.parse_args(argv)
    toolchain = cliutil.locate_backend_toolchain(args.backend, args.klt, error_prefix="error: ")
    if toolchain is None:
        return cliutil.EXIT_ENVIRONMENT
    backend, pdk, engine = toolchain

    tb = testbench.load(EXPERIMENT_DIR)
    mod = load_classifier()
    runs = replay_points(tb)
    variant_of = {point.corner_id: variant for _, point, variant in runs}
    points = [point for _, point, _ in runs]
    decks, log_dir = CONTROL / "decks", CONTROL / "logs"
    decks.mkdir(exist_ok=True)
    log_dir.mkdir(exist_ok=True)

    def fleet_deck(_tb, _pdk, point):
        return _with_probes(
            montecarlo.compose_mc_deck_for_fleet(variant_tb(tb, variant_of[point.corner_id]), pdk, point))

    def local_deck(_tb, _pdk, point):
        return _with_probes(
            montecarlo.compose_mc_deck(variant_tb(tb, variant_of[point.corner_id]), pdk, point))

    # The committed deck is the portable one: the PDK through $PDK_ROOT and
    # the fragment by name, whichever backend ran it.
    if not args.report_only:
        for name, point, _ in runs:
            (decks / f"{name}.spice").write_text(fleet_deck(tb, pdk, point))

    work = SIM / ".work" / "por-top-vth-mc-seed-replay"
    if args.report_only:
        results = [runner.PointResult(point=point, status="ok") for point in points
                   if (log_dir / f"{point.corner_id}.log").is_file()]
    elif backend == klt_batch.BACKEND_BATCH:
        batch = klt_batch.BatchConfig(pdk=pdk, stage_root=work / "batch", evidence_dir=work / "evidence",
                                      klt=args.klt)
        try:
            results = runner.run_batch_decks(
                tb, pdk, points, work, batch, fleet_deck, group_by=lambda point: "seed-replay",
                includes=(tb.netlist,), timeout_s=TIMEOUT_S, log_dir=log_dir,
            )
        except klt_batch.BatchError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return cliutil.EXIT_ENVIRONMENT
    else:
        results = runner.run_local_grid(
            lambda point: runner.run_point_prepared(
                tb, pdk, point, work, timeout_s=TIMEOUT_S, log_dir=log_dir, compose=local_deck),
            points, 1, None, init=lambda: runner.init_workdir(work),
        )
    errors = [f"{r.point.corner_id}: {r.message}" for r in results if r.status == "error"]
    if errors or len(results) != len(points):
        print("error: not every replay returned a log\n  " + "\n  ".join(errors), file=sys.stderr)
        return 1
    logs = {name: (log_dir / f"{name}.log").read_text(errors="replace") for name, _, _ in runs}
    text = results_md(tb, pdk, engine, backend, runs, logs, mod)
    (CONTROL / "results.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
