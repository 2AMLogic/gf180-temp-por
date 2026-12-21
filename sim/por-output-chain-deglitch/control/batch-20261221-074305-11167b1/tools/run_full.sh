#!/bin/bash
# Full control grid for #336, in its own disposable checkout, through the
# harness's grouped batch path (see grid_driver.py). Same sweep arguments as
# the literal command; run_all is replaced by the grouped submission.
OUT=/home/ubuntu/loom-scratch/dwell-336-out
cd /home/ubuntu/loom-scratch/dwell-336-run-full || exit 97
export PYTHONUNBUFFERED=1
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/full.started"
python3 -u "$OUT/grid_driver.py" /home/ubuntu/loom-scratch/dwell-336-run-full "$OUT/full" -- --backend batch --klt-pin 0.10.0
rc=$?
echo $rc > "$OUT/full.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/full.ended"
exit $rc
