#!/bin/bash
# Add to the staged #336 evidence what the landed packager does not carry:
# the refused request itself, the two commands' captured output, the
# cross-run CSV, the verification summaries and the tools. Idempotent.
set -u
W=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336
O=$W/sim/.work/dwell-336-out
ID=20261221-113654-0b127766
E=$W/sim/por-output-chain-deglitch/control/batch-$ID
S=$W/sim/.work/evidence-stage/por-output-chain-deglitch-dwell/$ID
R=$W/sim/.work/dwell-336-run-full/sim/por-output-chain-deglitch/control/batch

# 1. the refused request, under its own prefix
mkdir -p "$S/full/refused"
for f in request.json body.spice; do
  cp "$R/d_schematic__nominal__ff_125c_3.63v/$f" "$S/full/refused/$f"
done
cp "$O/literal-full.stderr.txt" "$S/full/refused/literal-full.stderr.txt"
python3 - "$O/staged-files.json" <<'EOF'
import json, sys
p = sys.argv[1]
files = json.loads(open(p).read())
for rel in ("full/refused/request.json", "full/refused/body.spice", "full/refused/literal-full.stderr.txt"):
    if rel not in files:
        files.append(rel)
open(p, "w").write(json.dumps(sorted(files), indent=0) + "\n")
print("staged-files:", len(files))
EOF

# 2. captured output, logs and checks into the committed evidence directory
for f in literal-smoke.stdout.txt literal-smoke.stderr.txt literal-full.stdout.txt literal-full.stderr.txt \
         smoke.started smoke.ended smoke.rc full.started full.ended full.rc smoke.gate.txt \
         tolerances.sha256-at-write tolerances.mtime-at-write; do
  [ -f "$O/$f" ] && cp "$O/$f" "$E/$f"
done
cp "$O/fleet-observations.txt" "$E/fleet-observations.txt"
cp "$O/cmp/cross-run.csv" "$E/cross-run.csv"
mkdir -p "$E/verify" "$E/tools"
for f in render_readme.py ledger_from_reports.py pipeline.sh collect.sh publish.sh verify_manifest.sh \
         run_smoke.sh run_full.sh fleet_obs.sh README.template.md; do
  cp "$O/$f" "$E/tools/$f"
done

# 3. broker verification: one summary per pass (the per-entry lists stay in the scratch logs)
rm -rf "$E/verify"
python3 - "$O" "$E" <<'EOF'
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path
O, E = Path(sys.argv[1]), Path(sys.argv[2])
out = E / "verify"
out.mkdir(exist_ok=True)

def ts(p):
    return p.read_text().strip() if p.is_file() else ""

def summ(json_path, started, ended, rc, note):
    d = json.loads(json_path.read_text())
    ok = sum(1 for e in d["entries"] if e["status"] == "ok")
    s = {"manifest": d["manifest"], "status": d["status"], "entry_count": d["entry_count"], "failed_count": d["failed_count"],
         "entries_ok": ok, "started": started, "ended": ended, "exit_status": rc, "note": note}
    return s

rows = {}
p = O / "verify/first-pass/old-without-rc.stdout.json"
if p.is_file():
    rows["landed_manifest_first_pass"] = summ(
        p, ts(O / "verify/first-pass/old-without-rc.started"),
        datetime.fromtimestamp(os.path.getmtime(p), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), None,
        "launched without exit-code capture; 'ended' is the write time of its output")
p = O / "verify/old.stdout.json"
if p.is_file():
    rows["landed_manifest"] = summ(p, ts(O / "verify/old.started"), ts(O / "verify/old.ended"), ts(O / "verify/old.rc"),
                                   "the retained result: start, end and exit status captured by tools/verify_manifest.sh")
p = O / "verify/new.stdout.json"
if p.is_file():
    rows["this_record_manifest"] = summ(p, ts(O / "verify/new.started"), ts(O / "verify/new.ended"), ts(O / "verify/new.rc"),
                                        "start, end and exit status captured by tools/verify_manifest.sh")
(out / "summary.json").write_text(json.dumps(rows, indent=1) + "\n")
print("verify summaries:", {k: (v["status"], v["entries_ok"], v["exit_status"]) for k, v in rows.items()})
EOF
echo "evidence dir:"; ls "$E"
