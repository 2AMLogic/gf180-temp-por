"""Check reset assertion at the shallow edge of a qualifying dip.

Run python3 sim/por-top-brownout-slew/control/run_shallow.py with ngspice
and gf180mcuD. The control writes decks/, logs/ and results.md.
"""

import os
import sys
from pathlib import Path

CONTROL = Path(__file__).resolve().parent
SIM = CONTROL.parents[1]
sys.path.insert(0, str(SIM))

from harness import cliutil, corners, runner, testbench  # noqa: E402


def deck(pdk, tb, point):
    # The two short segments between 2.220 and 2.219 V count toward the
    # 30 us below threshold. Shorten the flat portion by their duration.
    slew = 2300  # V/s
    low = 2.219
    edge = (point.vdd - low) / slew
    dwell = 30e-6 - 2 * (2.22 - low) / slew
    start = 0.020
    lines = [f"* por_top shallow dip, {point.corner_id}, {pdk.variant}@{pdk.version}"]
    lines += runner.deck_preamble(pdk, point.corner, point.temp_c, tb.options, portable=True)
    lines += runner.deck_includes(CONTROL / "decks", SIM.parent / "design/netlist/por_top.spice")
    lines += [
        "xdut vdd 0 resetn por_top",
        "Crn resetn 0 5p",
        f"vsup vdd 0 PWL(0 0 1m {point.vdd} 20m {point.vdd}",
        f"+ {start + edge:.15g} {low} {start + edge + dwell:.15g} {low}",
        f"+ {start + 2 * edge + dwell:.15g} {point.vdd})",
    ]
    lines += runner.deck_control_block([
        tb.analyses[0],
        "meas tran pre find v(resetn) at=19.9m",
        "meas tran valley min v(vdd) from=20m to=22m",
        "meas tran entry when v(vdd)=2.22 fall=1 td=20m",
        "meas tran exit_time when v(vdd)=2.22 rise=1 td=20m",
        "let below_us = (exit_time-entry)*1e6",
        "print below_us",
        "let limit = (0.1*v(vdd)+0.3-abs(0.1*v(vdd)-0.3))/2",
        "let margin = v(resetn)-limit",
        "meas tran valid_low when margin=0 fall=1 td=20m",
        "meas tran rail_at_low find v(vdd) when margin=0 fall=1 td=20m",
        "meas tran max_margin max margin from=$&entry to=$&exit_time",
        "meas tran final_v find v(resetn) at=55m",
    ])
    return "\n".join(lines)


def main():
    cliutil.parse_no_options(None, __doc__)
    toolchain = cliutil.locate_toolchain()
    if toolchain is None:
        return cliutil.EXIT_ENVIRONMENT
    pdk, version = toolchain
    os.environ["GF180_PDK_PATH"] = str(pdk.path)
    tb = testbench.load(SIM / "por-top-brownout-slew")
    points = [
        corners.PvtPoint(corners.CORNERS["tt"], 27, 3.30),
        corners.PvtPoint(corners.CORNERS["res_ss"], 125, 2.97),
    ]
    runner.init_workdir(CONTROL / "decks")
    jobs = [(point.corner_id, deck(pdk, tb, point)) for point in points]
    results = runner.run_decks(jobs, CONTROL, workers=2)
    lines = [
        "# Shallow supply dip on `por_top`",
        "",
        f"`{version}`, {pdk.variant} at open_pdks `{pdk.version}`.",
        "The schematic drives 5 pF on RESETn. Both edges have magnitude 2.30 mV/µs.",
        "The delay is the first falling crossing of min(0.1 × VDD, 0.3 V) on",
        "RESETn relative to the falling 2.22 V crossing on VDD. Negative values",
        "mean reset asserted early. Excess is RESETn minus that limit.",
        "",
        "| Corner | Pre-dip RESETn (V) | Valley (V) | Time below 2.22 V (µs) | VDD at valid low (V) | Delay (µs) | Peak excess below 2.22 V (V) | Final RESETn (V) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, m in results.items():
        delay = (m["valid_low"] - m["entry"]) * 1e6
        lines.append(f"| `{name}` | {m['pre']:g} | {m['valley']:g} | {m['below_us']:g} | "
                     f"{m['rail_at_low']:g} | {delay:.2f} | {m['max_margin']:.4g} | {m['final_v']:g} |")
    (CONTROL / "results.md").write_text("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
