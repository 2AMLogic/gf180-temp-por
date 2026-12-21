#!/bin/bash
# Append the fleet's own capacity summary once a minute (read-only).
OUT=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-out
while true; do
  stamp=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  timeout 60 klt sim --list-jobs 2>&1 | sed -n 2,3p | tr '\n' ' ' | sed "s/^/$stamp  /" >> "$OUT/fleet-observations.txt"
  echo >> "$OUT/fleet-observations.txt"
  sleep 60
done
