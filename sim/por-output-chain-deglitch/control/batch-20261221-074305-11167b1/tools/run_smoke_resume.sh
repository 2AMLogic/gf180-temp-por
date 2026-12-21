#!/bin/bash
# Completes the smoke run after the literal command exited 1 on one transient
# fleet launch failure: re-validates the 19 retained reports, resubmits the rest.
OUT=/home/ubuntu/loom-scratch/dwell-336-out
export PYTHONUNBUFFERED=1
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/smoke-resume.started"
python3 -u "$OUT/resume_driver.py" /home/ubuntu/loom-scratch/dwell-336-run "$OUT/smoke-resume" -- --backend batch --klt-pin 0.10.0 --smoke
rc=$?
echo $rc > "$OUT/smoke-resume.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$OUT/smoke-resume.ended"
exit $rc
