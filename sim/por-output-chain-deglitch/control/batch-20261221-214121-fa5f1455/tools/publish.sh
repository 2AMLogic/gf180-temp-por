#!/bin/bash
# Publish the staged evidence of this record to the artifact store and install
# its manifest (landed packager, publish verb unchanged), then re-hash it
# against the broker. Start/end and exit status of each half go to $OUT.
set -u
W=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336
O=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-out
T=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/por-output-chain-deglitch/control/batch-20261221-214121-fa5f1455/tools
ID=20261221-214121-fa5f1455
REF=fa5f1455ac7d0de960b798c166cbd10ff6f2c850
date -u +%Y-%m-%dT%H:%M:%SZ > "$O/publish.started"
cd "$T" || exit 97
python3 package_packed.py publish --worktree "$W" --id "$ID" --out-root "$O" \
  --commit "$REF" > "$O/publish.stdout.txt" 2> "$O/publish.stderr.txt"
rc=$?
echo $rc > "$O/publish.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$O/publish.ended"
[ $rc -eq 0 ] || exit $rc
"$O/verify_manifest.sh" new "manifests/artifacts/por-output-chain-deglitch-dwell-$ID.manifest.json"
