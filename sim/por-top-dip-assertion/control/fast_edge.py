"""Replay the 0.3 ms edge of sim/por-top-brownout-spurious on two por_top exports.

One PVT point per call. The stimulus is that bench's b1 branch: a 1 ms
power ramp, a dip at 20 ms falling to 1.00 V in 0.3 ms, a 50 us valley and
a 0.3 ms recovery, with 5 pF on the pad. The edge is 6.57 to 8.77 mV/us,
outside the 2.30 mV/us brownout envelope, so every reading is a diagnostic.

Times are in us from the start of the dip. A crossing is the first fall of
the signal through half the instantaneous supply.
"""

import argparse
import math
import sys
import tempfile
from pathlib import Path

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM))
from harness import cliutil, corners, runner  # noqa: E402

T0, FALL, VALLEY = 20e-3, 0.3e-3, 50e-6
T_VALLEY_END = T0 + FALL + VALLEY
T_END = T_VALLEY_END + FALL + 14e-3
SIGNALS = ["v(vdd)", "v(resetn)", "v(xdut.por_raw)", "v(xdut.bias_ok)", "v(xdut.vref)"]


def measure(netlist, corner, temp_c, supply_v, work, pdk):
    decks = runner.init_workdir(work / "decks")
    lines = [
        "* 0.3 ms edge diagnostic, one point",
        *runner.deck_preamble(pdk, corners.CORNERS[corner], temp_c,
                              ["reltol=1e-4", "abstol=1e-13", "vntol=1e-8", "method=gear"]),
        *runner.deck_includes(decks, netlist),
        "xdut vdd 0 resetn por_top",
        f"vsup vdd 0 PWL(0 0 1m {supply_v} {T0} {supply_v} {T0 + FALL} 1 "
        f"{T_VALLEY_END} 1 {T_VALLEY_END + FALL} {supply_v})",
        "cload resetn 0 5p",
    ]
    cards = [
        f"tran 5u {T_END}",
        "let pad = v(resetn)-0.5*v(vdd)",
        "let raw = v(xdut.por_raw)-0.5*v(vdd)",
        "let bok = v(xdut.bias_ok)-0.5*v(vdd)",
        f"meas tran pre_pad find v(resetn) at={T0 - 1e-4}",
        f"meas tran vref_pre find v(xdut.vref) at={T0 - 1e-4}",
        f"meas tran vref_valley find v(xdut.vref) at={T_VALLEY_END}",
        f"meas tran bok_min_in_dip min bok from={T0} to={T_VALLEY_END}",
        f"meas tran pad_min_in_dip min pad from={T0} to={T_VALLEY_END}",
        f"meas tran pad_min_after min pad from={T_VALLEY_END} to={T_END}",
        f"meas tran t_bok when bok=0 fall=1 td={T0}",
        f"meas tran rail_bok find v(vdd) when bok=0 fall=1 td={T0}",
        f"meas tran t_raw when raw=0 fall=1 td={T0}",
        f"meas tran rail_raw find v(vdd) when raw=0 fall=1 td={T0}",
        f"meas tran t_raw_back when raw=0 rise=1 td={T0}",
        f"meas tran t_pad when pad=0 fall=1 td={T0}",
        f"meas tran rail_pad find v(vdd) when pad=0 fall=1 td={T0}",
        f"meas tran t_pad_back when pad=0 rise=1 td={T_VALLEY_END}",
        "wrdata trace.dat " + " ".join(SIGNALS),
    ]
    output, _, rows = runner.run_deck_trace(
        "fast_edge", "\n".join(lines + runner.deck_control_block(cards)),
        work, decks, "trace.dat", len(SIGNALS), timeout_s=300,
    )
    if rows[-1][0] < T_END * 0.999:
        raise ValueError("Incomplete transient")
    m = runner.parse_bare_measurements(output)
    names = [card.split()[2] for card in cards if card.startswith("meas tran")]
    m = {name: m.get(name, math.nan) for name in names}
    if abs(m["pre_pad"] - supply_v) > 1e-3:
        raise ValueError("The pad was not released before the dip")
    return m


def describe(m):
    def us(name):
        return (m[name] - T0) * 1e6

    def crossing(t_name, rail_name):
        if not math.isfinite(m[t_name]):
            return "none"
        where = "dip" if m[t_name] <= T_VALLEY_END else "recovery"
        return f"{us(t_name):.1f} us at {m[rail_name]:.3f} V ({where})"

    raw_width = (m["t_raw_back"] - m["t_raw"]) * 1e6
    pad_low = (m["t_pad_back"] - m["t_pad"]) * 1e3
    return {
        "VREF before dip / at valley end": f"{m['vref_pre']:.3f} / {m['vref_valley']:.3f} V",
        "BIAS_OK below half rail during the dip": "yes" if m["bok_min_in_dip"] < 0 else "no",
        "First BIAS_OK crossing": crossing("t_bok", "rail_bok"),
        "First POR_RAW crossing": crossing("t_raw", "rail_raw"),
        "POR_RAW low for": f"{raw_width:.1f} us" if math.isfinite(raw_width) else "n/a",
        "RESETn below half rail during the dip": "yes" if m["pad_min_in_dip"] < 0 else "no",
        "First RESETn crossing": crossing("t_pad", "rail_pad"),
        "RESETn low for": f"{pad_low:.2f} ms" if math.isfinite(pad_low) else (
            "no reset pulse" if m["pad_min_after"] >= 0 else "n/a"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--corner", default="tt", choices=sorted(corners.CORNERS))
    parser.add_argument("--temp", type=float, default=27)
    parser.add_argument("--supply", type=float, default=3.63)
    args = parser.parse_args()
    toolchain = cliutil.locate_toolchain()
    if toolchain is None:
        return cliutil.EXIT_ENVIRONMENT
    pdk, version = toolchain
    print(version, pdk.variant, pdk.version, runner.sha256_file(pdk.model_lib))
    print(f"{args.corner} / {args.temp:g} C / {args.supply:.2f} V, "
          f"{(args.supply - 1) / FALL * 1e-3:.2f} mV/us")
    columns = {}
    for label, path in [("Baseline", args.baseline), ("Candidate", args.candidate)]:
        path = path.resolve(strict=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as work:
            m = measure(path, args.corner, args.temp, args.supply, Path(work), pdk)
        print(label, runner.sha256_file(path))
        columns[label] = describe(m)
    print("| Measurement | Baseline | Candidate |")
    print("|---|---|---|")
    for key in columns["Baseline"]:
        print(f"| {key} | {columns['Baseline'][key]} | {columns['Candidate'][key]} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
