#!/usr/bin/env python3
"""Replay the nominal, triple-bias and historical 4.7x pulse-width comparison.

Run at the DR-009 binding corner with the production 5 pF pulse bench.
The 4.7x point tests an extrapolation made with the older timer plates.
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parents[1]
sys.path.insert(0, str(SIM))
from harness import cliutil, corners, runner, testbench  # noqa: E402

GENERATED = tuple(str((HERE / name).relative_to(SIM.parent))
                  for name in ("decks", "logs", "results.md"))


def main() -> int:
    cliutil.parse_no_options(None, __doc__)
    toolchain = cliutil.locate_toolchain()
    if toolchain is None:
        return cliutil.EXIT_ENVIRONMENT
    pdk, version = toolchain
    os.environ["GF180_PDK_PATH"] = str(pdk.path)
    git = runner.git_describe(SIM.parent, GENERATED)
    decks = runner.init_workdir(HERE / "decks")
    lines = [
        "# Timer pulse width at the high-bias corner", "",
        "FF / −40 °C / 2.97 V, 5 pF. The nominal arm draws 0.5 µA. The stress",
        "arm draws three times that current in the production pulse bench.",
        "For the 4.7× probe, a dependent source adds 1.7 times the measured",
        "nominal current at the stress arm’s bias input. Both arms use the",
        "production release waveform and its 1 V rising crossing.", "",
        f"- ngspice: `{version}`",
        f"- PDK: `{pdk.variant}@{pdk.version}`",
        f"- git: {git}", "",
        "| Netlist | Measured stress bias (µA) | Bias ratio | Nominal pulse (ms) | Stress pulse (ms) |",
        "|---|---:|---:|---:|---:|",
    ]
    passed = True
    for directory in ("testbench", "testbench-postlayout"):
        tb = testbench.load(HERE.parent / directory / "tb.json")
        for ratio in (3.0, 4.7):
            name = f"{tb.netlist_provenance}_{ratio:g}x"
            cards = [f"* {name} timer bias control at ff / -40 C / 2.97 V",
                     ".param vdd_val=2.97"]
            cards += runner.deck_preamble(pdk, corners.CORNERS["ff"], -40.0, tb.options, portable=True)
            cards += runner.deck_includes(decks, tb.netlist)
            cards.append(f"Fextra vdd nib2 vib1 {ratio - 3:.2f}")
            cards += runner.deck_control_block([
                *tb.analyses,
                "meas tran bias1 find i(vib1) at=0.9m",
                "meas tran bias2 find i(vib2) at=0.9m",
                f"let nominal_ms = {tb.measure['tpulse_1x_ms']}",
                f"let stress_ms = {tb.measure['tpulse_3x_ms']}",
                "print nominal_ms stress_ms",
            ])
            readings = runner.run_deck(name, "\n".join(cards), HERE)
            if not math.isclose(readings["bias1"], 0.5e-6, rel_tol=1e-5):
                raise ValueError(f"{name}: expected 0.5 µA in the nominal arm")
            actual_ratio = readings["bias2"] / readings["bias1"]
            if not math.isclose(actual_ratio, ratio, rel_tol=1e-5):
                raise ValueError(f"{name}: measured bias ratio {actual_ratio}, expected {ratio}")
            lines.append(f"| {tb.netlist_provenance} | {readings['bias2'] * 1e6:.3f} | "
                         f"{actual_ratio:.1f}× | {readings['nominal_ms']:.5f} | "
                         f"{readings['stress_ms']:.5f} |")
            passed &= readings["nominal_ms"] >= tb.checks["tpulse_1x_ms"]["min"]
            if ratio == 3.0:
                passed &= readings["stress_ms"] >= tb.checks["tpulse_3x_ms"]["min"]
    (HERE / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
