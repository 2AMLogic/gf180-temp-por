#!/bin/bash
# Literal acceptance command for #336 (full grid, packed path), in its own
# disposable checkout. The same shipped entry point as run_smoke.sh without
# --smoke and with a new --events path; no -j and no environment changes.
# Start/end timestamps and the exit status go to $OUT.
OUT=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-out
RUN=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-run-full
cd "$RUN" || exit 97
export PYTHONUNBUFFERED=1
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/full.started"
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --events "$OUT/full.events.jsonl" > "$OUT/literal-full.stdout.txt" 2> "$OUT/literal-full.stderr.txt"
rc=$?
echo $rc > "$OUT/full.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/full.ended"
exit $rc
