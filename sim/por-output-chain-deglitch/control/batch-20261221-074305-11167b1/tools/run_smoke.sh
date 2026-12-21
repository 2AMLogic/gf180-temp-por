#!/bin/bash
# Literal acceptance command for #336, run in the disposable checkout.
OUT=/home/ubuntu/loom-scratch/dwell-336-out
cd /home/ubuntu/loom-scratch/dwell-336-run || exit 97
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/smoke.started"
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --smoke
rc=$?
echo $rc > "$OUT/smoke.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/smoke.ended"
exit $rc
