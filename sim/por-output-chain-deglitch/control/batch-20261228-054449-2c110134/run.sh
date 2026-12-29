#!/bin/bash
# Issue #324: the shipped dwell sweep, batch backend, fleet runner's klt pinned.
# Writes the decks, logs and dwell_results.md in place under control/, and the
# per-deck ledger to full.events.jsonl beside this script. No -j, no retry,
# no local ngspice.
RUN=$(dirname "$(readlink -f "$0")")
cd "$RUN/../../../.." || exit 97
export PYTHONUNBUFFERED=1
date -u +%Y-%m-%dT%H:%M:%SZ > "$RUN/started"
git rev-parse HEAD > "$RUN/head"
python3 sim/por-output-chain-deglitch/control/run_dwell_sweep.py --backend batch --klt-pin 0.10.0 --events "$RUN/full.events.jsonl" "$@"
echo $? > "$RUN/rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$RUN/ended"
