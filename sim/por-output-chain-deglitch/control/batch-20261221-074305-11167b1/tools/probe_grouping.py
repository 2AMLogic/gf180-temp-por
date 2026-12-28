#!/usr/bin/env python3
"""Local (no fleet) probe: how do the sweep's own decks group under the
harness's translation? Prints group sizes and the shape of one request."""
import collections
import sys

REPO = sys.argv[1]
sys.path.insert(0, f"{REPO}/sim")
sys.path.insert(0, f"{REPO}/sim/por-output-chain-deglitch/control")

import run_dwell_sweep as sweep  # noqa: E402
from harness import cliutil, corners as cm, klt_batch  # noqa: E402

pdk = cliutil.locate_backend_toolchain("local", "klt")[1]
man = cliutil.load_manifest(sweep.MANIFEST)
opts = list(man.get("options", []))
sup = cm.supply_points(man["nominal_supply_v"], man["supply_tolerance"])
pts = sweep.grid_points(man["temperatures_c"], sup)
deck_dir = sweep.CONTROL_DIR / "decks"
units = []
for variant, _ in sweep.VARIANTS:
    for bias, ib in sweep.BIASES:
        for pid, corner, t, vdd in pts:
            name = f"d_{variant}__{bias}__{pid}"
            text = sweep.compose_deck(pdk, variant, corner, t, vdd, ib, sweep.PROBE_DIP_S, opts, deck_dir)
            units.append(klt_batch.translate_deck(
                text, key=name, log_path=sweep.CONTROL_DIR / "logs" / f"{name}.log",
                pdk=pdk, deck_dir=deck_dir, extra_init=klt_batch.compat_init_lines(),
                timeout_s=60))
groups = klt_batch.group_units(units)
print("Part A units:", len(units), "groups:", len(groups),
      "sizes:", dict(collections.Counter(len(g) for g in groups)))
for g in groups:
    mem = [units[i] for i in g]
    print(f"  group temp={mem[0].temp_c:g}C n={len(mem)} first={mem[0].key}")
mem = [units[i] for i in groups[0]]
print(" lifted names:", [n for n, _ in mem[0].lifted])
req = klt_batch._build_request(mem, pdk, klt_batch.BatchConfig(pdk=pdk, stage_root=sweep.CONTROL_DIR / "batch"))
print(" request keys:", list(req.keys()))
print(" corners:", {k: (len(v) if isinstance(v, list) else v) for k, v in req["corners"].items()})
print(" body non-blank lines:")
print("\n".join(l for l in mem[0].body.splitlines() if l.strip())[:1200])
