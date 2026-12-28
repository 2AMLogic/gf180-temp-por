#!/usr/bin/env python3
"""Read a packed dwell run's evidence through the harness's own replay.

A drop-in for ``dwell_evidence.collect_evidence`` (PR #809's ``tools/``) that
reads the layout the shipped entry point writes since #824. In a packed run
one stage directory and one report carry the nine process corners of a
(netlist, bias, temperature, supply), so a reader that walks
``batch/d_*/report.json`` finds one deck per directory and misses eight of
every nine. This one rebuilds the run's roster from the sweep module of the
commit that ran, replays every deck with ``runner.replay_decks`` -- the same
call the shipped ``--events`` ledger is written from -- and selects each
deck's own corner from the report its per-deck copy names.

Nothing is inferred from a measurement. A deck is accepted only if all of
these hold:

* the ledger the shipped command wrote marks it ``accepted`` for a fleet job;
* ``replay_decks`` accepts it: the retained per-deck request copy is the
  request its group forms, the staged report equals the per-deck copy, the
  fleet gate passed, and the staged raw log still matches the digest bound at
  submission (``logs/klt-<name>.raw.sha256``);
* the raw log the run published under ``logs/<name>.log`` is byte-identical
  to the staged log that binding names;
* the stage directory the report's own artifact paths name holds that report.

The returned objects are the landed ``DeckEvidence``: ``report`` is the
deck's report, ``request_dir`` the stage directory that carried it, ``corner``
the deck's own corner of that report (so ``raw_log`` is the staged raw log,
beside its ``corner.cir``), and ``rejection`` why a deck is not accepted.

    python3 packed_evidence.py <run-dir> <label> <events.jsonl>
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import sys

CTRL = Path("sim/por-output-chain-deglitch/control")
LANDED_TOOLS = Path(__file__).resolve().parents[2] / "batch-20261221-074305-11167b1" / "tools"


def _harness(ctrl: Path):
    """The sweep module and harness of the checkout that ran, never another.

    The sweep module is loaded from the run's own file on every call, never
    from ``sys.modules``: its fragment path is derived from its own
    ``__file__``, so a module shared between two checkouts would rebuild the
    decks against the other checkout's fragment and the staged bodies would
    no longer match. The harness modules may already be imported from another
    checkout (the cross-run check reads two in one process); they are accepted
    only if their files are byte-identical to this checkout's.
    """
    run_dir = ctrl.resolve().parents[2]
    for entry in (run_dir / "sim", ctrl):
        if str(entry) not in sys.path:
            sys.path.insert(0, str(entry))
    from harness import klt_batch, runner
    for module, mine in ((runner, run_dir / "sim/harness/runner.py"), (klt_batch, run_dir / "sim/harness/klt_batch.py")):
        mine, theirs = mine.resolve(), Path(module.__file__).resolve()
        if theirs != mine and theirs.read_bytes() != mine.read_bytes():
            raise RuntimeError(f"{module.__name__} imported from {theirs}, which differs from the run's checkout {mine}")
    spec = importlib.util.spec_from_file_location("packed_run_dwell_sweep", ctrl / "run_dwell_sweep.py")
    sweep = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sweep)
    return sweep, runner, klt_batch


def roster(sweep, ctrl: Path, ledger: dict) -> list[tuple[str, str]]:
    """The ``(name, text)`` decks the run submitted, composed as it composed them.

    Part A is the sweep's own grid, kept to the decks the ledger names. Part B
    is selected from the accepted Part A logs by the sweep's own rule, exactly
    as ``run_sweep`` does between its two phases, and must equal the ledger's
    Part B roster. The PDK and the deck includes come from the run's checkout.
    """
    from harness import runner
    from harness.pdk import find_pdk

    named_a = [n for n, rows in ledger.items() if any(r.get("part") == "A" for r in rows)]
    named_b = {n for n, rows in ledger.items() if any(r.get("part") == "B" for r in rows)}
    manifest = sweep.cliutil.load_manifest(sweep.MANIFEST)
    options = list(manifest.get("options", []))
    supplies = sweep.corners_mod.supply_points(manifest["nominal_supply_v"], manifest["supply_tolerance"])
    points = sweep.grid_points(manifest["temperatures_c"], supplies)
    deck_dir = ctrl / "decks"

    jobs_a = [(n, t) for n, t in sweep.part_a_jobs(find_pdk(), sweep.VARIANTS, points, options, deck_dir)
              if n in named_a]
    missing = sorted(set(named_a) - {n for n, _ in jobs_a})
    if missing:
        raise ValueError(f"the ledger names Part A decks outside the sweep's grid: {missing[:5]}")
    if not named_b:
        return jobs_a
    probe = {}
    for name, _ in jobs_a:
        if any(r["event"] == "accepted" for r in ledger[name]):
            probe[name] = runner.parse_bare_measurements((ctrl / "logs" / f"{name}.log").read_text(errors="replace"))
    variants = [v for v in sweep.VARIANTS if any(n.startswith(f"d_{v[0]}__") for n in probe)]
    chosen = sweep.ladder_points(probe, variants, points)
    jobs_b = sweep.part_b_jobs(find_pdk(), chosen, points, options, deck_dir)
    if {n for n, _ in jobs_b} != named_b:
        raise ValueError("the sweep's own ladder rule does not select the ledger's Part B roster: "
                         f"{sorted({n for n, _ in jobs_b} ^ named_b)[:6]}")
    return jobs_a + jobs_b


def collect_evidence(ctrl: Path, events=None, *, batch=None, require_event: bool = True) -> dict:
    """``{deck name: DeckEvidence}`` for every deck the run's ledger names."""
    from dwell_evidence import DeckEvidence

    sweep, runner, klt_batch = _harness(ctrl)
    from harness.pdk import find_pdk

    ledger = {name: rows for name, rows in (events or {}).items()}
    if not ledger:
        raise ValueError("a packed run is read through the ledger its shipped command wrote; none was given")
    if batch is None:
        batch = klt_batch.BatchConfig(pdk=find_pdk(), stage_root=ctrl / "batch")
    jobs = roster(sweep, ctrl, ledger)
    outcomes = runner.replay_decks(jobs, ctrl, batch, timeout_s=sweep.BATCH_DECK_TIMEOUT_S)
    accepted_jobs = {name: {r.get("job") for r in rows if r["event"] in ("accepted", "reuse")}
                     for name, rows in ledger.items()}

    decks: dict[str, object] = {}
    for (name, _), out in zip(jobs, outcomes):
        report = None
        if out.report_path is not None and out.report_path.is_file():
            report = json.loads(out.report_path.read_bytes())
        if not out.ok:
            decks[name] = DeckEvidence(report, "", None, out.message)
            continue
        if require_event and out.job_id not in accepted_jobs.get(name, set()):
            decks[name] = DeckEvidence(report, "", None, "the ledger does not record this deck as accepted on its job")
            continue
        hits = klt_batch._match(report["corners"], out.unit)
        if len(hits) != 1:
            decks[name] = DeckEvidence(report, "", None, f"{len(hits)} corners of the report match this deck")
            continue
        corner = hits[0]
        staged_log = Path(corner["artifacts"]["log"])
        try:
            stage_name = staged_log.resolve().relative_to((ctrl / "batch").resolve()).parts[0]
        except ValueError as exc:
            raise ValueError(f"{name}: its report's raw log is not under the run's batch/ stage") from exc
        published = ctrl / "logs" / f"{name}.log"
        problems = []
        if (ctrl / "batch" / stage_name / "report.json").read_bytes() != out.report_path.read_bytes():
            problems.append(f"the staged report {stage_name}/report.json differs from the deck's copy")
        if not published.is_file() or hashlib.sha256(published.read_bytes()).digest() != hashlib.sha256(staged_log.read_bytes()).digest():
            problems.append(f"logs/{name}.log is not byte-identical to the staged raw log its report names")
        if problems:
            decks[name] = DeckEvidence(report, stage_name, None, "; ".join(problems))
            continue
        decks[name] = DeckEvidence(report, stage_name, corner)
    for name in sorted(set(ledger) - set(decks)):
        decks[name] = DeckEvidence(None, "", None, "the ledger names a deck outside the roster this reader composes")
    return decks


def main() -> int:
    run_dir, label, events = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    sys.path.insert(0, str(LANDED_TOOLS))
    from dwell_evidence import read_events
    decks = collect_evidence(run_dir / CTRL, read_events([events]))
    accepted = {n: d for n, d in decks.items() if d.raw_log}
    jobs = {d.report["environment"]["remote"]["job_id"] for d in accepted.values()}
    stages = {d.request_dir for d in accepted.values()}
    print(json.dumps({"label": label, "decks": len(decks), "accepted": len(accepted), "jobs": len(jobs),
                      "stage_directories": len(stages),
                      "rejected": {n: d.rejection for n, d in decks.items() if not d.raw_log}}, indent=1))
    return 0 if len(accepted) == len(decks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
