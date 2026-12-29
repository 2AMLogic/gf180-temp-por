#!/usr/bin/env python3
"""Issue #321: resubmit only the two decks the fleet refused for capacity.

The shipped control left them in `DecksFailed.failed_jobs`; this rebuilds the
same deterministic deck list through the control's own module and runs exactly
those two through `runner.run_decks` on the batch backend (never locally)."""
import importlib.util
import sys

REPO = "/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-321"
sys.path.insert(0, f"{REPO}/sim")
spec = importlib.util.spec_from_file_location(
    "run_net_attribution", f"{REPO}/sim/por-brownout-slew/control/run_net_attribution.py")
m = importlib.util.module_from_spec(spec)
sys.modules["run_net_attribution"] = m
spec.loader.exec_module(m)

from harness import cliutil, klt_batch, runner  # noqa: E402

FAILED = ("na-sch-2.5mvus-3.30v", "na-all-3.4mvus-3.30v")
klt = klt_batch.pinned_klt("0.10.0")
backend, pdk, _ = cliutil.locate_backend_toolchain("batch", klt, need_ngspice=False)
assert backend == klt_batch.BACKEND_BATCH
options = cliutil.load_manifest(m.band.MANIFEST)["options"]
jobs = [
    (m.variant_name(v.key, vdd, slew), m.band.deck(pdk, options, vdd, slew, None, v.netlist))
    for v in m.build_variants(m.parasitics_by_net(m.EXTRACTED))
    for slew in m.SLEWS_MVUS for vdd in m.band.SUPPLIES_V
]
failed = [job for job in jobs if job[0] in FAILED]
assert [j[0] for j in failed] == list(FAILED), [j[0] for j in failed]
batch = klt_batch.BatchConfig(pdk=pdk, stage_root=m.CONTROL_DIR / "batch", klt=klt)
results = runner.run_decks(failed, m.CONTROL_DIR, 8, backend=backend, batch=batch)
for name, meas in results.items():
    print(name, {k: meas[k] for k in ("rst_r_min", "vsg_min") if k in meas})
