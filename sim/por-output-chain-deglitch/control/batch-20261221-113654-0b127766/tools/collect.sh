#!/bin/bash
# Add to the staged #336 evidence what the landed packager does not carry:
# the refused request itself, the two commands' captured output, the
# cross-run CSV, the verification summaries and the tools. Idempotent.
set -euo pipefail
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

# 2. captured output, logs and checks into the committed evidence directory
for f in literal-smoke.stdout.txt literal-smoke.stderr.txt literal-full.stdout.txt \
         smoke.started smoke.ended smoke.rc full.started full.ended full.rc smoke.gate.txt \
         tolerances.sha256-at-write tolerances.mtime-at-write; do
  cp "$O/$f" "$E/$f"
done
cp "$O/fleet-observations.txt" "$E/fleet-observations.txt"
cp "$O/cmp/cross-run.csv" "$E/cross-run.csv"
mkdir -p "$E/verify" "$E/tools"
for f in render_readme.py ledger_from_reports.py pipeline.sh collect.sh publish.sh verify_manifest.sh \
         run_smoke.sh run_full.sh fleet_obs.sh README.template.md; do
  cp "$O/$f" "$E/tools/$f"
done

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

# 3. broker verification: one summary per pass (the per-entry lists stay in the scratch logs)
# Collection runs once before publish to stage the refused request, then again
# after verification. Only the latter pass has a replacement for summary.json.
manifest="$W/manifests/artifacts/por-output-chain-deglitch-dwell-$ID.manifest.json"
if [[ ! -e "$manifest" && ! -e "$O/verify/new.stdout.json" && ! -e "$E/verify/summary.json" ]]; then
  echo "Evidence staged. Collect again after publishing and verifying the manifest."
  exit 0
fi
summary_tmp=$(mktemp "$E/verify/summary.json.XXXXXX")
trap 'rm -f "$summary_tmp"' EXIT
python3 - "$O" > "$summary_tmp" <<'EOF'
import json, sys
from datetime import datetime, timezone
from pathlib import Path
O = Path(sys.argv[1])

def ts(p):
    value = p.read_text().strip()
    if not value:
        raise ValueError(f"empty verification metadata: {p}")
    return value

def summ(json_path, started, ended, rc, note):
    d = json.loads(json_path.read_text())
    ok = sum(1 for e in d["entries"] if e["status"] == "ok")
    s = {"manifest": d["manifest"], "status": d["status"], "entry_count": d["entry_count"], "failed_count": d["failed_count"],
         "entries_ok": ok, "started": started, "ended": ended, "exit_status": rc, "note": note}
    return s

rows = {}
p = O / "verify/first-pass/old-without-rc.stdout.json"
rows["landed_manifest_first_pass"] = summ(
    p, ts(O / "verify/first-pass/old-without-rc.started"),
    datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), None,
    "launched without exit-code capture; 'ended' is the write time of its output")
rows["landed_manifest"] = summ(
    O / "verify/old.stdout.json", ts(O / "verify/old.started"), ts(O / "verify/old.ended"), ts(O / "verify/old.rc"),
    "the retained result: start, end and exit status captured by tools/verify_manifest.sh")
rows["this_record_manifest"] = summ(
    O / "verify/new.stdout.json", ts(O / "verify/new.started"), ts(O / "verify/new.ended"), ts(O / "verify/new.rc"),
    "start, end and exit status captured by tools/verify_manifest.sh")
print(json.dumps(rows, indent=1))
EOF
mv -- "$summary_tmp" "$E/verify/summary.json"
