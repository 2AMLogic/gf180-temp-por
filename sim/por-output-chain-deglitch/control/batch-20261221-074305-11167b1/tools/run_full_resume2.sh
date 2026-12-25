#!/bin/bash
# Relaunch of the full grid for #336 after the driver crash on a same-file copy (resume), in its own disposable checkout, through the
# harness's grouped batch path (see grid_driver.py). Same sweep arguments as
# the literal command; run_all is replaced by the grouped submission.
OUT=/home/ubuntu/loom-scratch/dwell-336-out
cd /home/ubuntu/loom-scratch/dwell-336-run-full || exit 97
export PYTHONUNBUFFERED=1
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/full3.started"
python3 -u "$OUT/grid_driver.py" /home/ubuntu/loom-scratch/dwell-336-run-full "$OUT/full" -- --backend batch --klt-pin 0.10.0
rc=$?
echo $rc > "$OUT/full3.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/full3.ended"
exit $rc
