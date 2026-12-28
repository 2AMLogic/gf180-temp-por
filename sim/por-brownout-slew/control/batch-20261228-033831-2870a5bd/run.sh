#!/bin/bash
# Issue #321: the shipped net-attribution control, batch backend, fleet runner's klt pinned.
cd /home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-321 || exit 97
date -u +%Y-%m-%dT%H:%M:%SZ > /tmp/na321/started
git rev-parse HEAD > /tmp/na321/head
python3 sim/por-brownout-slew/control/run_net_attribution.py --backend batch --klt-pin 0.10.0 "$@"
echo $? > /tmp/na321/rc
date -u +%Y-%m-%dT%H:%M:%SZ > /tmp/na321/ended
