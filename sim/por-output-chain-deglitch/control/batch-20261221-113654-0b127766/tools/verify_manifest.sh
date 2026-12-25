#!/bin/bash
# Broker-side re-hash of one artifact manifest, with start/end and exit status.
#   verify_manifest.sh <name> <manifest path relative to the worktree>
# Writes verify/<name>.{started,ended,rc,stdout.json,stderr.txt} beside this file.
OUT=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-out
WT=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336
name=$1
manifest=$2
cd "$WT" || exit 97
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/verify/$name.started"
klt artifact verify "$manifest" --format json > "$OUT/verify/$name.stdout.json" 2> "$OUT/verify/$name.stderr.txt"
rc=$?
echo $rc > "$OUT/verify/$name.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/verify/$name.ended"
exit $rc
