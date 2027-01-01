#!/usr/bin/env python3
"""Paired timer recovery and valley-depth control for issue #942.

Runs the merged baseline netlist (por_top_base_1f91a7b5.spice, CDG 11 um) and
design/netlist/por_top.spice with (1) the por-top-glitch 300 ns dip to 0.2 V at
ff / -40 C / 2.97 V and (2) the DR-017 valley depths of ../depth.spice.
Check both SF / 2.97 V pulse regressions with the five-pad brownout bench.
Writes decks/, logs/ and results.md next to this file. A control, not a record.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parents[2]
sys.path.insert(0, str(SIM))

from harness import cliutil, corners, runner, testbench  # noqa: E402

NETLISTS = {
    "base": HERE / "por_top_base_1f91a7b5.spice",
    "repaired": SIM.parent / "design" / "netlist" / "por_top.spice",
}
RECOVERY = [
    "tran 20u 45m",
    "meas tran ndg_pk max v(xdut.xpor.ndg) from=20.0004m to=20.05m",
    "meas tran dis_peak max v(xdut.xpor.pgdgb) from=20m to=20.01m",
    "meas tran tim_min min v(xdut.xpor.tim) from=20m to=20.01m",
    "meas tran post find v(resetn) at=25.5m",
    "meas tran recovery when v(resetn)=2.8 rise=1 td=20.1m",
    "let delay_ms = (recovery-20.0003m)*1e3",
    "print delay_ms",
]
BROWNOUT_CHECKS = ("t_pulse_regen_ms", "release_chatter_us")

# (corner, temperature, supply, valley voltages)
DEPTHS = (("tt", 27.0, 3.30, (0.5, 0.65)), ("ss", 125.0, 2.97, (0.5, 0.65)),
          ("ff", -40.0, 2.97, (0.5, 0.65)))


def deck(pdk, tb, corner, temp, vdd, includes, control, valley=None, deck_dir=HERE / "decks"):
    lines = [f"* #942 control, {corner} / {temp:g} C / {vdd} V, {pdk.variant}@{pdk.version}",
             f".param vdd_val={vdd}"]
    if valley is not None:
        lines.append(f".param valley={valley}")
    lines += runner.deck_preamble(pdk, corners.CORNERS[corner], temp, tb.options, portable=True)
    lines += runner.deck_includes(deck_dir, *includes)
    lines += runner.deck_control_block(control)
    return "\n".join(lines)


def recovery_grid(pdk, bench):
    """Compare delays and the original voltage sample corner by corner."""
    scratch = SIM / ".work" / "recovery942"
    decks = scratch / "decks"
    runner.init_workdir(decks)
    points = bench.required_grid()
    jobs = [
        (f"{name}_{point.corner_id}", deck(
            pdk, bench, point.corner.name, point.temp_c, point.vdd,
            [bench.directory / "stimulus.spice", path], RECOVERY, deck_dir=decks))
        for name, path in NETLISTS.items() for point in points
    ]
    readings = runner.run_decks(jobs, scratch, workers=cliutil.default_jobs())
    lines = [
        "", "## Reset-only recovery across the 81 schematic corners", "",
        "Both columns use the unchanged 5 pF load and rail waveform. The delay is",
        "from rail return at 20.0003 ms to the 2.8 V rising crossing searched from",
        "20.1 ms through 45 ms. Sample voltages are taken separately at 25.5 ms.", "",
        "| Corner | Base delay (ms) | Revised delay (ms) | Base sample (V) | Revised sample (V) |",
        "|---|---:|---:|---:|---:|",
    ]
    limit = bench.checks["resetn_post_glitch_v"]["min"]
    preserved = True
    for point in points:
        old = readings[f"base_{point.corner_id}"]
        new = readings[f"repaired_{point.corner_id}"]
        preserved &= old["post"] < limit or new["post"] >= limit
        lines.append(f"| `{point.corner_id}` | {old['delay_ms']:.4f} | {new['delay_ms']:.4f} "
                     f"| {old['post']:.6g} | {new['post']:.6g} |")
    return lines, preserved


def main() -> int:
    cliutil.parse_no_options(None, __doc__)
    toolchain = cliutil.locate_toolchain()
    if toolchain is None:
        return cliutil.EXIT_ENVIRONMENT
    pdk, version = toolchain
    os.environ["GF180_PDK_PATH"] = str(pdk.path)
    runner.init_workdir(HERE / "decks")
    glitch = testbench.load(SIM / "por-top-glitch")
    brownout = testbench.load(SIM / "por-brownout")
    jobs = []
    for name, path in NETLISTS.items():
        jobs.append((f"rec_{name}", deck(
            pdk, glitch, "ff", -40.0, 2.97, [glitch.directory / "stimulus.spice", path], RECOVERY)))
        for corner, temp, vdd, valleys in DEPTHS:
            for valley in valleys:
                jobs.append((f"depth_{name}_{corner}_{valley}", deck(
                    pdk, glitch, corner, temp, vdd, [HERE.parent / "depth.spice", path], [
                        "tran 20u 30m",
                        "meas tran low min v(resetn) from=20.1003m to=30m",
                    ], valley=valley)))
    for temp in (-40, 27):
        jobs.append((f"brownout_sf_{temp}c", deck(
            pdk, brownout, "sf", temp, 2.97, [brownout.netlist],
            [*brownout.analyses,
             *[f"let {name} = {brownout.measure[name]}" for name in BROWNOUT_CHECKS],
             *[f"print {name}" for name in BROWNOUT_CHECKS]],
        )))
    results = runner.run_decks(jobs, HERE, workers=2)
    out = [
        "# Issue #942 timer recovery, depth and brownout controls", "",
        "Generated by `run.py`. Baseline is the netlist at `1f91a7b5`.",
        f"`{version}`, `{pdk.variant}` at open_pdks `{pdk.version}`.", "",
        "## 300 ns dip to 0.2 V, ff / −40 °C / 2.97 V, 5 pF", "",
        "Delay is from the return of VDD (20.0003 ms) to the first 2.8 V rise of RESETn.", "",
        "| Netlist | Peak NDG (V) | Peak PGDGB (V) | Min TIM (V) | RESETn at 25.5 ms (V) | Delay (ms) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name in NETLISTS:
        m = results[f"rec_{name}"]
        out.append(f"| {name} | {m['ndg_pk']:.4g} | {m['dis_peak']:.4g} | {m['tim_min']:.4g} | "
                   f"{m['post']:.4g} | {m['delay_ms']:.4f} |")
    out += ["", "## DR-017 valley depths", "",
            "Reset regenerated means RESETn falls below 1.65 V from 100 µs after rail recovery to 30 ms.", "",
            "| Corner | Valley (V) | baseline: regenerated | repaired: regenerated |",
            "|---|---:|---|---|"]
    depth_matches = True
    for corner, temp, vdd, valleys in DEPTHS:
        for valley in valleys:
            flags = ["yes" if results[f"depth_{n}_{corner}_{valley}"]["low"] < 1.65 else "no"
                     for n in NETLISTS]
            depth_matches &= flags[0] == flags[1]
            out.append(f"| {corner} / {temp:g} °C / {vdd:.2f} V | {valley} | {flags[0]} | {flags[1]} |")
    out += ["", "## Five-pad brownout at SF / 2.97 V", "",
            "The 50 µs dip to 1 V uses the production brownout bench and its 5 pF load.", "",
            "| Temperature (°C) | Reassertion (µs) | Regenerated pulse (ms) | Release chatter (µs) |",
            "|---:|---:|---:|---:|"]
    recovered = results["rec_repaired"]
    passed = (depth_matches and recovered["delay_ms"] <= 5.50
              and recovered["post"] >= glitch.checks["resetn_post_glitch_v"]["min"])
    for temp in (-40, 27):
        m = results[f"brownout_sf_{temp}c"]
        out.append(f"| {temp} | {(m['treassert'] - 0.020) * 1e6:.2f} | "
                   f"{m['t_pulse_regen_ms']:.4f} | {m['release_chatter_us']:.3f} |")
        for name in BROWNOUT_CHECKS:
            check = brownout.checks[name]
            passed &= check.get("min", -float("inf")) <= m[name] <= check.get("max", float("inf"))
    grid, preserved = recovery_grid(pdk, glitch)
    out.extend(grid)
    (HERE / "results.md").write_text("\n".join(out) + "\n")
    return 0 if passed and preserved else 1


if __name__ == "__main__":
    sys.exit(main())
