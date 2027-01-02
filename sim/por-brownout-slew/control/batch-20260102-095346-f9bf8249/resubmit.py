#!/usr/bin/env python3
"""Issue #913: resubmit only the decks the fleet refused for capacity.

The shipped control leaves them in `DecksFailed.failed_jobs`; this rebuilds
the same deterministic deck list through the control's own module and runs
exactly those through `runner.run_decks` on the batch backend (never locally).
The fleet's shared vCPU budget was saturated during the first pass, so the
capacity wait is lengthened from the harness default of 600 s: klt keeps
backing off and retrying the launch instead of giving the deck up."""
import importlib.util
import sys

REPO = "/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-913"
WAIT_S = int(sys.argv[1])
WORKERS = int(sys.argv[2])
FAILED = tuple(sys.argv[3:])
assert FAILED, "usage: resubmit.py <wait_for_capacity_s> <workers> <deck name>..."
sys.path.insert(0, f"{REPO}/sim")
spec = importlib.util.spec_from_file_location(
    "run_net_attribution", f"{REPO}/sim/por-brownout-slew/control/run_net_attribution.py")
m = importlib.util.module_from_spec(spec)
sys.modules["run_net_attribution"] = m
spec.loader.exec_module(m)

from harness import cliutil, klt_batch, runner  # noqa: E402

klt = klt_batch.pinned_klt("0.10.15")
backend, pdk, _ = cliutil.locate_backend_toolchain("batch", klt, need_ngspice=False)
assert backend == klt_batch.BACKEND_BATCH
options = cliutil.load_manifest(m.band.MANIFEST)["options"]
jobs = [
    (m.variant_name(v.key, vdd, slew), m.band.deck(pdk, options, vdd, slew, None, v.netlist))
    for v in m.build_variants(m.parasitics_by_net(m.EXTRACTED))
    for slew in m.SLEWS_MVUS for vdd in m.band.SUPPLIES_V
]
assert len(jobs) == 60 and len({j[0] for j in jobs}) == 60
failed = [job for job in jobs if job[0] in FAILED]
assert {j[0] for j in failed} == set(FAILED), sorted(set(FAILED) - {j[0] for j in failed})
assert len(failed) == len(FAILED)
print(f"resubmitting {len(failed)} deck(s) with --wait-for-capacity {WAIT_S}: "
      + ", ".join(j[0] for j in failed), flush=True)
batch = klt_batch.BatchConfig(pdk=pdk, stage_root=m.CONTROL_DIR / "batch", klt=klt,
                              wait_for_capacity_s=WAIT_S)
results = runner.run_decks(failed, m.CONTROL_DIR, WORKERS, backend=backend, batch=batch)
for name, meas in results.items():
    print(name, {k: meas[k] for k in ("rst_r_min", "vsg_min") if k in meas})
print(f"RESUBMIT_OK {len(results)}")
