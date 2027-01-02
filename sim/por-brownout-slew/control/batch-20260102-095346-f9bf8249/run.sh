#!/bin/bash
# Issue #913: the net-attribution control re-run on the batch fleet, client pinned to the fleet runner's klt.
cd /home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-913 || exit 97
date -u +%Y-%m-%dT%H:%M:%SZ > started
git rev-parse HEAD > head
python3 sim/por-brownout-slew/control/run_net_attribution.py --backend batch --klt-pin 0.10.15 --previous 837bf6743e80f5cd870f914e6368efa1d3ea7a3e
echo $? > rc
date -u +%Y-%m-%dT%H:%M:%SZ > ended
