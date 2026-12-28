#!/usr/bin/env python3
"""Issue #324: regenerate dwell_results.md from the run's retained evidence.

Run from the root of a checkout of the sweep's source commit that holds, under
``sim/por-output-chain-deglitch/control/``, the ``decks/``, ``logs/`` and
``batch/`` evidence of the completed run (the shipped command plus
``resume.py``). Replays every Part A and Part B deck through
``runner.replay_decks`` -- the harness's own collector re-judging each
retained fleet report, submitting nothing -- and calls the sweep's own
``write_results`` with what it returns, exactly as ``run_sweep`` does. The
tables come out as the run wrote them; what this changes is only the header's
``git:`` line, which ``write_results`` samples at write time.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO = Path.cwd()
sys.path.insert(0, str(REPO / "sim"))
spec = importlib.util.spec_from_file_location(
    "run_dwell_sweep", REPO / "sim/por-output-chain-deglitch/control/run_dwell_sweep.py")
m = importlib.util.module_from_spec(spec)
sys.modules["run_dwell_sweep"] = m
spec.loader.exec_module(m)

from harness import cliutil, corners as corners_mod, klt_batch, runner  # noqa: E402


def replay(jobs, batch):
    outs = runner.replay_decks(jobs, m.CONTROL_DIR, batch, timeout_s=m.BATCH_DECK_TIMEOUT_S)
    bad = [f"{o.unit.key}: {o.message[:200]}" for o in outs if not o.ok]
    values = {o.unit.key: o.values for o in outs if o.ok}
    assert not bad and len(values) == len(jobs), (bad[:5], len(values), len(jobs))
    return values


def main() -> int:
    klt = klt_batch.pinned_klt("0.10.0")
    toolchain = cliutil.locate_backend_toolchain(klt_batch.BACKEND_BATCH, klt)
    assert toolchain is not None
    backend, pdk, engine = toolchain
    assert backend == klt_batch.BACKEND_BATCH
    batch = klt_batch.BatchConfig(pdk=pdk, stage_root=m.CONTROL_DIR / "batch", klt=klt)

    manifest = cliutil.load_manifest(m.MANIFEST)
    options = list(manifest.get("options", []))
    supplies = corners_mod.supply_points(manifest["nominal_supply_v"], manifest["supply_tolerance"])
    points = m.grid_points(manifest["temperatures_c"], supplies)
    variants = m.VARIANTS
    deck_dir = m.CONTROL_DIR / "decks"
    for variant, path in variants:
        assert (deck_dir / f"dut_{variant}.spice").read_text() == path.read_text(), variant

    jobs = m.part_a_jobs(pdk, variants, points, options, deck_dir)
    print(f"replaying Part A: {len(jobs)} decks ...")
    probe = replay(jobs, batch)
    worst_us = 0.0
    never: list[tuple[str, str]] = []
    for variant, _ in variants:
        for point_id, *_ in points:
            us = m.crossing_us(probe, variant, m.PIN_BIAS, point_id)
            if us is None:
                never.append((variant, point_id))
            else:
                worst_us = max(worst_us, us)
    tdip_us = m.pin_tdip_us(worst_us)
    print(f"  slowest crossing at the {m.PIN_BIAS} bias: {worst_us:.3f} us"
          f" -> T_dip,min(new) = {tdip_us:g} us")
    if never:
        print(f"  !! {len(never)} point(s) never tripped: {never}", file=sys.stderr)

    chosen = m.ladder_points(probe, variants, points)
    ladder_jobs = m.part_b_jobs(pdk, chosen, points, options, deck_dir)
    print(f"replaying Part B: {len(ladder_jobs)} decks ...")
    ladder = replay(ladder_jobs, batch)

    m.write_results(pdk, engine, variants, points, probe, ladder,
                    chosen, worst_us, tdip_us, never, False)
    print(f"wrote {(m.CONTROL_DIR / 'dwell_results.md').relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
