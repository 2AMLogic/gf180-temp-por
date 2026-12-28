#!/bin/bash
# Publish the staged #336 evidence to the artifact store and install its
# manifest (landed packager, unchanged), then re-hash it against the broker.
# Start/end and exit status of each half go to $OUT/publish.*.
set -u
W=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336
O=$W/sim/.work/dwell-336-out
T=$W/sim/por-output-chain-deglitch/control/batch-20261221-074305-11167b1/tools
ID=20261221-113654-0b127766
date -u +%Y-%m-%dT%H:%M:%SZ > "$O/publish.started"
cd "$T" || exit 97
python3 package_evidence.py publish --worktree "$W" --id "$ID" --out-root "$O" \
  --commit 0b1277664612e6cf03bde9356646c6304f2b2999 > "$O/publish.stdout.txt" 2> "$O/publish.stderr.txt"
rc=$?
echo $rc > "$O/publish.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$O/publish.ended"
[ $rc -eq 0 ] || exit $rc
"$O/verify_manifest.sh" new "manifests/artifacts/por-output-chain-deglitch-dwell-$ID.manifest.json"
