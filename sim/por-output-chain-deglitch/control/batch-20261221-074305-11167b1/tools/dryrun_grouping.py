import sys, json, subprocess
REPO = sys.argv[1]; KLT = sys.argv[2]; STAGE = sys.argv[3]
sys.path.insert(0, f"{REPO}/sim"); sys.path.insert(0, f"{REPO}/sim/por-output-chain-deglitch/control")
import run_dwell_sweep as sweep
from harness import cliutil, corners as cm, klt_batch
from pathlib import Path
pdk = cliutil.locate_backend_toolchain("local", "klt")[1]
man = cliutil.load_manifest(sweep.MANIFEST); opts = list(man.get("options", []))
sup = cm.supply_points(man["nominal_supply_v"], man["supply_tolerance"]); pts = sweep.grid_points(man["temperatures_c"], sup)
dd = Path(STAGE) / "decks"; dd.mkdir(parents=True, exist_ok=True)
(dd / "dut_schematic.spice").write_text(sweep.SCHEMATIC_NETLIST.read_text())
by = {p[0]: p for p in pts}
units = []
for pid, corner, t, vdd in pts:
    if t == -40 and abs(vdd - 2.97) < 1e-9:
        name = f"d_schematic__stress__{pid}"
        units.append(klt_batch.translate_deck(sweep.compose_deck(pdk, "schematic", corner, t, vdd, 91.0251e-9, sweep.PROBE_DIP_S, opts, dd), key=name, log_path=Path(STAGE)/(name+".log"), pdk=pdk, deck_dir=dd, extra_init=klt_batch.compat_init_lines(), timeout_s=120))
_, corner, t, vdd = by["ss_-40c_2.97v"]
units.append(klt_batch.translate_deck(sweep.compose_deck(pdk, "schematic", corner, t, vdd, 91.0251e-9, 10e-6, opts, dd), key="d_schematic__stress__ss_-40c_2.97v__10us", log_path=Path(STAGE)/"l.log", pdk=pdk, deck_dir=dd, extra_init=klt_batch.compat_init_lines(), timeout_s=120))
KLT = klt_batch.pinned_klt("0.10.0", directory=Path(STAGE).resolve())
cfg = klt_batch.BatchConfig(pdk=pdk, stage_root=Path(STAGE)/"batch", klt=KLT)
staged = klt_batch.stage_requests(units, cfg)
print("requests:", len(staged), [len(s.units) for s in staged])
for s in staged:
    proc = subprocess.run([KLT, "sim", str(s.path), "--backend", "batch", "--dry-run", "--format", "json"], capture_output=True, text=True, timeout=300)
    try:
        r = json.loads(proc.stdout)
    except ValueError:
        r = None
    jc = ((r or {}).get("environment") or {}).get("remote", {}).get("job_ceiling") if isinstance(r, dict) else None
    err = (r or {}).get("error") if isinstance(r, dict) else None
    diags = (r or {}).get("diagnostics") if isinstance(r, dict) else None
    print(f" {s.name}: exit {proc.returncode} status={((r or {}).get('status'))} unit_count={(jc or {}).get('unit_count')} bound={(jc or {}).get('job_bound_s')} exceeds={(jc or {}).get('exceeds_ceiling')} max_units={(jc or {}).get('max_units_per_job')} err={json.dumps(err)[:300] if err else None}")
    if diags: print("   diagnostics:", json.dumps(diags)[:500])
    if proc.returncode and not err: print("   stderr tail:", proc.stderr[-500:])
