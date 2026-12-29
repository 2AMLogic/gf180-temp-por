#!/bin/bash
# Issue #324: the post-layout deglitch grid, minted as a record from the clean
# tree at the commit that corrected the manifest. Supersedes the klt 0.8.0 record.
cd /home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-324/sim/.work/record-324 || exit 97
export PYTHONUNBUFFERED=1
OUT=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-324/sim/.work/dwell-324
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/record2.started"
python3 sim/run_corners.py sim/por-output-chain-deglitch/testbench-postlayout --backend batch --klt-pin 0.10.0 --supersedes 20261205-101551-836d27e "$@"
echo $? > "$OUT/record2.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/record2.ended"
