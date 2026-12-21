#!/bin/bash
# Literal acceptance command for #336 (smoke, packed path), in the disposable checkout.
# No -j, no environment changes: the shipped entry point exactly as issue #336
# words it. Start/end timestamps and the exit status go to $OUT.
OUT=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-out
RUN=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-run
cd "$RUN" || exit 97
export PYTHONUNBUFFERED=1
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/smoke.started"
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --events "$OUT/smoke.events.jsonl" --smoke > "$OUT/literal-smoke.stdout.txt" 2> "$OUT/literal-smoke.stderr.txt"
rc=$?
echo $rc > "$OUT/smoke.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/smoke.ended"
exit $rc
