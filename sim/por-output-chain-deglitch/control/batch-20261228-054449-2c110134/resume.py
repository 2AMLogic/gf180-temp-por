#!/usr/bin/env python3
"""Issue #324: resume the shipped dwell sweep from its own event ledger.

The shipped command (``run.sh``) ended Part A in ``runner.DecksFailed``: the
fleet refused some packed requests for capacity after klt's 600 s wait, so
``run_sweep`` raised before Part B and ``write_results``. This is the
resubmission the harness documents for that case (``DecksFailed.failed_jobs``
handed to ``runner.run_decks`` on a fresh ``BatchConfig``), extended by the
rest of ``run_sweep``:

1. The refused decks are read from the shipped ledger ``full.events.jsonl``
   (``event: failed``), never typed in by hand, and rebuilt through
   ``run_dwell_sweep.part_a_jobs`` so their text is the shipped decks'.
2. Exactly those go to ``runner.run_decks`` on the batch backend, through the
   sweep's own ``run_all`` with a second ledger, ``resume.events.jsonl``.
   Nothing runs locally and no accepted deck is submitted twice.
3. Part A's measurement map is then rebuilt over the WHOLE roster from the
   retained evidence with ``runner.replay_decks`` -- the harness's own
   collector re-judging every retained report -- and must cover all 324
   decks, or this stops.
4. Part B and ``write_results`` run exactly as ``run_sweep`` runs them.

The resumed stage directory is the shipped one; keep it for ``replay_decks``.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

RUN = Path(__file__).resolve().parent
REPO = RUN.parents[3]
sys.path.insert(0, str(REPO / "sim"))

spec = importlib.util.spec_from_file_location(
    "run_dwell_sweep", REPO / "sim/por-output-chain-deglitch/control/run_dwell_sweep.py")
m = importlib.util.module_from_spec(spec)
sys.modules["run_dwell_sweep"] = m
spec.loader.exec_module(m)

from harness import cliutil, corners as corners_mod, klt_batch, runner  # noqa: E402

KLT_PIN = "0.10.0"



def main() -> int:
    # Which Part A decks still have no result: the latest ledger row of every
    # deck across this run's ledgers, in order (full.events.jsonl, then each
    # resume*.events.jsonl). An earlier resume's accepted decks stay accepted.
    ledgers = sorted(RUN.glob("*.events.jsonl"))
    ledger_name = sys.argv[1] if len(sys.argv) > 1 else "resume.events.jsonl"
    wait_s = int(sys.argv[2]) if len(sys.argv) > 2 else 600
    latest: dict[str, dict] = {}
    for path in ledgers:
        for line in path.read_text().splitlines():
            r = json.loads(line)
            if r.get("part") == "A":
                latest[r["deck"]] = r
    failed = sorted(d for d, r in latest.items() if r["event"] == "failed")
    accepted = sorted(d for d, r in latest.items() if r["event"] == "accepted")
    assert len(failed) + len(accepted) == 324, (len(failed), len(accepted))
    print(f"ledgers {[p.name for p in ledgers]}: {len(accepted)} accepted, {len(failed)} still refused")
    print(f"capacity wait: {wait_s} s")

    klt = klt_batch.pinned_klt(KLT_PIN)
    toolchain = cliutil.locate_backend_toolchain(klt_batch.BACKEND_BATCH, klt)
    assert toolchain is not None
    backend, pdk, ngspice_version = toolchain
    assert backend == klt_batch.BACKEND_BATCH
    batch = klt_batch.BatchConfig(pdk=pdk, stage_root=m.CONTROL_DIR / "batch", klt=klt,
                                   wait_for_capacity_s=wait_s)

    manifest = cliutil.load_manifest(m.MANIFEST)
    options = list(manifest.get("options", []))
    supplies = corners_mod.supply_points(manifest["nominal_supply_v"], manifest["supply_tolerance"])
    points = m.grid_points(manifest["temperatures_c"], supplies)
    variants = m.VARIANTS
    workers = cliutil.default_jobs()
    deck_dir = m.CONTROL_DIR / "decks"
    for variant, path in variants:
        assert (deck_dir / f"dut_{variant}.spice").read_text() == path.read_text(), variant

    jobs = m.part_a_jobs(pdk, variants, points, options, deck_dir)
    failed_jobs = [job for job in jobs if job[0] in set(failed)]
    assert len(failed_jobs) == len(failed) and {j[0] for j in failed_jobs} == set(failed), \
        "ledger and shipped deck list disagree"

    with (RUN / ledger_name).open("x", encoding="utf-8") as events:
        print(f"resubmitting {len(failed_jobs)} refused Part A decks ...")
        m.run_all(failed_jobs, workers, backend, batch, events=events)

        outs = runner.replay_decks(jobs, m.CONTROL_DIR, batch, timeout_s=m.BATCH_DECK_TIMEOUT_S)
        probe = {out.unit.key: out.values for out in outs if out.ok}
        bad = [out for out in outs if not out.ok]
        assert not bad and len(probe) == len(jobs), (
            [f"{o.unit.key}: {o.message[:200]}" for o in bad[:5]], len(probe))
        print(f"Part A replayed from retained evidence: {len(probe)} decks accepted")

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
        print(f"Part B: {len(ladder_jobs)} decks (finite-width ladder) ...")
        ladder = m.run_all(ladder_jobs, workers, backend, batch, events=events)

    m.write_results(pdk, ngspice_version, variants, points, probe, ladder,
                    chosen, worst_us, tdip_us, never, False)
    print(f"wrote {m.CONTROL_DIR / 'dwell_results.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
