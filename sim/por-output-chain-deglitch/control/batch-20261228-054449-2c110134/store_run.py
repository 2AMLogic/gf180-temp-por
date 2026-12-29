#!/usr/bin/env python3
"""Issue #324: put the regenerated sweep's decks and raw logs in the artifact store.

A deterministic re-run of the 2026-12-21 decks on the same engine reproduces
those runs' logs byte for byte, and `scripts/check_artifact_manifests.py`
keeps the bytes of a stored object out of git (DR-030). The 372 decks and
their 372 logs are therefore stored under this run's own manifest -- the
harness's own `evidence_store.publish`, one `klt artifact put` per file --
and the tree keeps, per deck, the `klt-<deck>.raw.sha256` that binds the
stored log to its retained report. Run from the repo root.
"""
import json, shutil, sys
from pathlib import Path
REPO = Path.cwd()
sys.path.insert(0, str(REPO / "sim"))
from harness import evidence_store, klt_batch

CONTROL = REPO / "sim/por-output-chain-deglitch/control"
RUN_ID = "20261228-054449-2c110134"
roster = set()
for ledger in sorted((CONTROL / "batch-20261228-054449-2c110134").glob("*.events.jsonl")):
    for line in ledger.read_text().splitlines():
        roster.add(json.loads(line)["deck"])
assert len(roster) == 372, len(roster)
logs = sorted(CONTROL / "logs" / f"{name}.log" for name in roster)
for p in logs:
    assert p.is_file(), p
assert len(logs) == 372, len(logs)
stage = REPO / "sim/.work/evidence-stage/por-output-chain-deglitch-dwell" / RUN_ID
if stage.exists():
    shutil.rmtree(stage)
(stage / "logs").mkdir(parents=True)
(stage / "decks").mkdir()
for p in logs:
    shutil.copyfile(p, stage / "logs" / p.name)
    shutil.copyfile(CONTROL / "decks" / f"{p.stem}.spice", stage / "decks" / f"{p.stem}.spice")
klt = klt_batch.pinned_klt("0.10.0")
evidence_store.preflight(klt)
dest = evidence_store.publish(stage, REPO, "por-output-chain-deglitch-dwell", RUN_ID, klt=klt)
print("manifest:", dest.relative_to(REPO))
