#!/bin/bash
# Add to the staged evidence what the landed packager does not carry: the two
# commands' captured output, timestamps and exit statuses, the smoke gate, the
# cross-run CSV and the verification summary; once the broker verification has
# run, render README.md from the template and copy it in. Idempotent.
set -euo pipefail
W=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336
O=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-out
T=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/por-output-chain-deglitch/control/batch-20261221-214121-fa5f1455/tools
E=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/por-output-chain-deglitch/control/batch-20261221-214121-fa5f1455
ID=20261221-214121-fa5f1455
REF=fa5f1455ac7d0de960b798c166cbd10ff6f2c850
REC=2d7a0b19b80474ebab837ff512d13f052f935499

for f in literal-smoke.stdout.txt literal-smoke.stderr.txt literal-full.stdout.txt literal-full.stderr.txt \
         smoke.started smoke.ended smoke.rc smoke.gate.txt full.started full.ended full.rc \
         tolerances.sha256-at-write tolerances.mtime-at-write; do
  cp "$O/$f" "$E/$f"
done
cp "$O/cmp/cross-run.csv" "$E/cross-run.csv"

mkdir -p "$E/verify"
if [ ! -e "$O/verify/new.stdout.json" ]; then
  echo "Run outputs collected. Collect again after publishing and verifying the manifest."
  exit 0
fi
summary_tmp=$(mktemp "$E/verify/summary.json.XXXXXX")
trap 'rm -f "$summary_tmp"' EXIT
python3 - "$O" > "$summary_tmp" <<'EOF'
import json, sys
from pathlib import Path
O = Path(sys.argv[1])

def ts(p):
    value = p.read_text().strip()
    if not value:
        raise ValueError(f"empty verification metadata: {p}")
    return value

d = json.loads((O / "verify/new.stdout.json").read_text())
ok = sum(1 for e in d["entries"] if e["status"] == "ok")
print(json.dumps({"this_record_manifest": {
    "manifest": d["manifest"], "status": d["status"], "entry_count": d["entry_count"], "failed_count": d["failed_count"],
    "entries_ok": ok, "started": ts(O / "verify/new.started"), "ended": ts(O / "verify/new.ended"),
    "exit_status": ts(O / "verify/new.rc"),
    "note": "the retained result: start, end and exit status captured by tools/verify_manifest.sh"}}, indent=1))
EOF
mv -- "$summary_tmp" "$E/verify/summary.json"
cp "$T/README.template.md" "$O/README.template.md"
python3 "$T/render_readme.py" --out-root "$O" --record-id "$ID" --ref "$REF" --record-ref "$REC" --repo "$W"
cp "$O/README.md" "$E/README.md"
