"""Compare the reset pin on identical supply excursions, using TI's public model.

Usage: python3 compare_por_dips.py /path/to/TPS3839K33_TRANS.lib
The model is supplied separately. See por-top-dips.md for its source and scope.
"""

import argparse
import math
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "sim"))

from harness import cliutil, corners, runner  # noqa: E402


@dataclass(frozen=True)
class Dip:
    rail: float
    valley: float
    edge: float
    dwell: float
    temp: int
    process: str


# 2.344 V is 20% below the K33's typical 2.93 V falling threshold.
DIPS = {
    "brownout": Dip(3.30, 1.0, 1e-3, 50e-6, 25, "tt"),
    "glitch": Dip(2.97, 0.2, 100e-9, 100e-9, -40, "ff"),
    "20 µs": Dip(3.30, 2.344, 100e-9, 20e-6, 25, "tt"),
    "45 µs": Dip(3.30, 2.344, 100e-9, 45e-6, 25, "tt"),
}


def simulate(work, model, pdk, case, vendor):
    # Allow both devices to release at steady supply before applying the dip.
    dip = DIPS[case]
    start = 0.4
    nadir = start + dip.edge
    back = nadir + dip.dwell + dip.edge
    lines = [f"* {case}: {'TPS3839K33' if vendor else 'por_top'}"]
    options = ["method=gear", "itl4=250"]
    deck_dir = work / "decks"
    runner.init_workdir(deck_dir)
    if vendor:
        with (deck_dir / ".spiceinit").open("a") as init:
            init.write("\nset ngbehavior=psa\n")
        lines += [f'.include "{model}"', f".temp {dip.temp}", ".options " + " ".join(options),
                  "xdut 0 resetn vdd TPS3839K33_TRANS"]
    else:
        lines += runner.deck_preamble(pdk, corners.CORNERS[dip.process], dip.temp, options)
        lines += runner.deck_includes(deck_dir, ROOT / "design/netlist/por_top.spice")
        lines.append("xdut vdd 0 resetn por_top")
    lines += [
        f"vsup vdd 0 PWL(0 0 1m {dip.rail} {start} {dip.rail} {nadir:.10g} {dip.valley} "
        f"{nadir+dip.dwell:.10g} {dip.valley} {back:.10g} {dip.rail})",
        "cload resetn 0 5p",
    ]
    cards = [
        "tran 10u 680m",
        "meas tran pre find v(resetn) at=399.9m",
        f"meas tran nadir_v find v(vdd) at={nadir + dip.dwell/2:.10g}",
        "let half = v(resetn)-0.5*v(vdd)",
        f"meas tran min_margin min half from={start} to={back+0.0054997:.10g}",
        f"meas tran post_min min v(resetn) from={back+1e-7:.10g} to={back+0.0054997:.10g}",
        f"meas tran sample find v(resetn) at={back+0.0054997:.10g}",
        "meas tran final_v find v(resetn) at=675m",
    ]
    if case == "brownout":
        cards.append("meas tran assert_vdd find v(vdd) when half=0 fall=1 td=400m")
    deck = "\n".join(lines + runner.deck_control_block(cards))
    output = runner.run_deck_raw(case, deck, work)
    m = runner.parse_bare_measurements(output)
    # An aborted transient can still print extrema from its first few samples.
    if (not all(math.isfinite(m[key]) for key in ("pre", "final_v", "nadir_v", "min_margin", "post_min", "sample"))
            or min(m["pre"], m["final_v"]) < 2.8 or abs(m["nadir_v"] - dip.valley) > 1e-5):
        raise ValueError(f"{case}: incomplete excursion or unreleased baseline")
    return m


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, help="TI's unmodified TPS3839K33_TRANS.lib")
    model = parser.parse_args().model.resolve(strict=True)
    env = cliutil.locate_toolchain()
    if env is None:
        return cliutil.EXIT_ENVIRONMENT
    pdk, version = env
    print(f"{version}; {pdk.variant}@{pdk.version}; TI library SHA-256 {runner.sha256_file(model)}")
    print("| Excursion | DUT | Pre (V) | Nadir (V) | VDD at assertion (V) | Min RESETn − VDD/2 (V) | Post min (V) | Sample (V) | Final (V) |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for case in DIPS:
        for vendor in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                m = simulate(Path(tmp), model, pdk, case, vendor)
            assertion = f"{m['assert_vdd']:.6g}" if case == "brownout" else "—"
            name = "TPS3839K33" if vendor else "por_top"
            print(f"| {case} | {name} | {m['pre']:.6g} | {m['nadir_v']:.6g} | {assertion} "
                  f"| {m['min_margin']:.6g} | {m['post_min']:.6g} | {m['sample']:.6g} | {m['final_v']:.6g} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
