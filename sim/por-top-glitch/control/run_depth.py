"""Bracket reset regeneration at DR-017's two PVT points on the three-pad DUT."""

import math
import os
import sys
from pathlib import Path

CONTROL = Path(__file__).resolve().parent
SIM = CONTROL.parents[1]
sys.path.insert(0, str(SIM))

from harness import cliutil, corners, runner, testbench  # noqa: E402


def main():
    cliutil.parse_no_options(None, __doc__)
    tools = cliutil.locate_toolchain()
    if tools is None:
        return cliutil.EXIT_ENVIRONMENT
    pdk, version = tools
    os.environ["GF180_PDK_PATH"] = str(pdk.path)
    decks = CONTROL / "decks"
    runner.init_workdir(decks)
    tb = testbench.load(SIM / "por-top-glitch")
    report = [
        "# Three-pad response at the DR-017 valley depths", "",
        f"`{version}`, {pdk.variant} at open_pdks `{pdk.version}`.", "",
        "The assembled schematic drives 5 pF. Each excursion has 100 ns falling and",
        "rising edges and a 100 ns dwell. DR-017 classifies a regenerated reset by",
        "RESETn falling below 1.65 V from 100 µs after rail recovery through 30 ms.", "",
        "| Corner | Pre-dip RESETn (V) | Measured valley (V) | Minimum RESETn in window (V) | Regenerated reset |",
        "|---|---:|---:|---:|---|",
    ]
    for process, temp, rail in (("tt", 27, 3.30), ("ss", 125, 2.97)):
        point = corners.PvtPoint(corners.CORNERS[process], temp, rail)
        for valley in (0.50, 0.65):
            name = f"depth_{point.corner_id}_{valley:.2f}v"
            lines = [f"* {name}", f".param vdd_val={rail} valley={valley}"]
            lines += runner.deck_preamble(pdk, point.corner, temp, tb.options, portable=True)
            lines += runner.deck_includes(decks, CONTROL / "depth.spice",
                                          SIM.parent / "design/netlist/por_top.spice")
            lines += runner.deck_control_block([
                "tran 20u 30m",
                "meas tran pre find v(resetn) at=19.9m",
                "meas tran valley_v find v(vdd) at=20.00015m",
                "meas tran post_min min v(resetn) from=20.1003m to=30m",
                "meas tran final_rail find v(vdd) at=30m",
            ])
            m = runner.run_deck(name, "\n".join(lines), CONTROL)
            if not (m["pre"] >= 2.8 and math.isclose(m["valley_v"], valley, abs_tol=1e-6)
                    and math.isclose(m["final_rail"], rail, abs_tol=1e-6)
                    and math.isfinite(m["post_min"])):
                raise ValueError(f"{name}: incomplete excursion or unreleased baseline")
            asserted = "yes" if m["post_min"] < 1.65 else "no"
            report.append(f"| `{point.corner_id}` | {m['pre']:g} | {m['valley_v']:g} | "
                          f"{m['post_min']:.6g} | {asserted} |")
    (CONTROL / "depth_results.md").write_text("\n".join(report) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
