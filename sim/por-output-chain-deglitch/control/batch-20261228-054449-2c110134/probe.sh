#!/bin/bash
# Issue #324: the post-layout deglitch grid, --no-write (records nothing), to
# read the figures the corrected manifest's descriptions must quote before the
# real record is minted from a clean tree.
RUN=$(dirname "$(readlink -f "$0")")
cd "$RUN/../../../.." || exit 97
export PYTHONUNBUFFERED=1
date -u +%Y-%m-%dT%H:%M:%SZ > "$RUN/probe.started"
python3 sim/run_corners.py sim/por-output-chain-deglitch/testbench-postlayout --backend batch --klt-pin 0.10.0 --no-write "$@"
echo $? > "$RUN/probe.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$RUN/probe.ended"
