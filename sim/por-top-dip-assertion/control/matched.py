"""Replay the GF180 brownout in ratification/market-key/comps/compare_por_dips.py.

Pass the baseline and candidate por_top SPICE exports. Add --plot FILE to
save the measured waveforms (matplotlib required only for that option).
"""

import argparse
import math
import sys
import tempfile
from pathlib import Path

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM))
from harness import cliutil, corners, runner  # noqa: E402


def measure(netlist, work, pdk):
    decks = runner.init_workdir(work / "decks")
    lines = [
        "* Matched GF180 brownout control, TT / 25 C, 5 pF, no DC load",
        *runner.deck_preamble(pdk, corners.CORNERS["tt"], 25, ["method=gear", "itl4=250"]),
        *runner.deck_includes(decks, netlist),
        "xdut vdd 0 resetn por_top",
        "vsup vdd 0 PWL(0 0 1m 3.3 400m 3.3 401m 1 401.05m 1 402.05m 3.3)",
        "cload resetn 0 5p",
    ]
    cards = [
        "tran 10u 680m",
        "let pad = v(resetn)-0.5*v(vdd)",
        "let raw = v(xdut.por_raw)-0.5*v(vdd)",
        "let bok = v(xdut.bias_ok)-0.5*v(vdd)",
        "let joint = (raw+bok-abs(raw-bok))/2",
        "let cmp = v(xdut.xcmp.sns)-v(xdut.vref)",
        "let bias = v(xdut.xbias.nbtop)-v(xdut.xbias.na)",
        "meas tran pre find v(resetn) at=399.9m",
        "meas tran final_v find v(resetn) at=675m",
        "meas tran valley find v(vdd) at=401.025m",
        "meas tran during min pad from=400m to=401.05m",
        "meas tran initial_bias find bias at=399.9m",
        "meas tran cmp_at_raw find cmp when raw=0 fall=1 td=400m",
        "meas tran bias_at_raw find bias when raw=0 fall=1 td=400m",
        "meas tran t_ok when bok=0 fall=1 td=400m",
        "meas tran rail_ok find v(vdd) when bok=0 fall=1 td=400m",
        "meas tran t_raw when raw=0 fall=1 td=400m",
        "meas tran rail_raw find v(vdd) when raw=0 fall=1 td=400m",
        "meas tran t_pad when pad=0 fall=1 td=400m",
        "meas tran rail_pad find v(vdd) when pad=0 fall=1 td=400m",
        "meas tran qualified when joint=0 rise=last td=400m",
        "meas tran released when v(resetn)=1 rise=1 td=400m",
        "wrdata trace.dat v(vdd) v(resetn) v(xdut.por_raw) v(xdut.bias_ok)",
    ]
    output, _, rows = runner.run_deck_trace(
        "matched", "\n".join(lines + runner.deck_control_block(cards)),
        work, decks, "trace.dat", 4, timeout_s=300,
    )
    m = runner.parse_bare_measurements(output)
    required = [card.split()[2] for card in cards if card.startswith("meas tran")]
    missing = [name for name in required if not math.isfinite(m.get(name, math.nan))]
    if missing:
        raise ValueError(f"Unmeasured matched control quantities: {missing}")
    if (rows[-1][0] < 0.68 or min(m["pre"], m["final_v"]) < 2.8
            or abs(m["valley"] - 1) > 1e-5 or m["during"] >= 0
            or not 0.4 <= m["t_pad"] <= 0.40105):
        raise ValueError("Incomplete transient, unreleased pad, or missing in-dip assertion")
    m["hold_ms"] = (m["released"] - m["qualified"]) * 1e3
    return m, [r for r in rows if 0.3999 <= r[0] <= 0.414]


def plot_waveforms(path, runs):
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 2, figsize=(9, 5.4), sharey=True, layout="constrained")
    for (label, (m, rows)), (edge, hold) in zip(runs.items(), axes):
        times = [(r[0] - 0.4) * 1e3 for r in rows]
        for ax in (edge, hold):
            for index, name, color in [(1, "VDD", "#636363"), (4, "BIAS_OK", "#18896c"),
                                       (3, "POR_RAW", "#bd6900"), (2, "RESETn", "#235db1")]:
                ax.plot(times, [r[index] for r in rows], label=name, color=color, lw=1.3)
            ax.grid(alpha=0.18)
            ax.set_ylim(-0.2, 3.6)
        edge.set_xlim(-0.05, 1.08)
        edge.plot((m["t_pad"] - 0.4) * 1e3, m["rail_pad"] / 2, "o", color="#235db1", ms=4)
        edge.set_title(f"{label} pad crosses at {m['rail_pad']:.5f} V")
        edge.set_ylabel("Voltage (V)")
        hold.set_xlim(-0.1, 14)
        hold.set_title(f"{m['hold_ms']:.2f} ms from qualification to release")
    axes[0, 1].legend(ncol=2, loc="center right", fontsize=8)
    fig.supxlabel("Time from start of supply dip (ms)")
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--plot", type=Path)
    args = parser.parse_args()
    toolchain = cliutil.locate_toolchain()
    if toolchain is None:
        return cliutil.EXIT_ENVIRONMENT
    pdk, version = toolchain
    print(version, pdk.variant, pdk.version, runner.sha256_file(pdk.model_lib))
    runs = {}
    for label, path in [("Baseline", args.baseline), ("Candidate", args.candidate)]:
        with tempfile.TemporaryDirectory() as work:
            runs[label] = measure(path.resolve(strict=True), Path(work), pdk)
        m, _ = runs[label]
        print(label, runner.sha256_file(path))
        print(" ".join(f"{name}={value:.10g}" for name, value in m.items()))
    if args.plot:
        plot_waveforms(args.plot, runs)
    candidate, _ = runs["Candidate"]
    return int(candidate["rail_pad"] > 2.63 or candidate["hold_ms"] < 1)


if __name__ == "__main__":
    sys.exit(main())
