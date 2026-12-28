#!/bin/bash
# Rebuild this record's comparison outputs with the landed tools, reading the
# packed layout, then stage the evidence (argument: stage).
#   pipeline.sh          compare both runs and write the cross-run CSV
#   pipeline.sh stage    the above, then stage both runs through the landed packager
# The landed packager refuses an existing evidence directory, so for the staging
# step the directory as it stands (tolerances.md and tools/) is parked beside its
# place under a .prestage suffix and the packager recreates it: tools/ from the
# copies in $O, tolerances.md from $O. The staged tolerances.md is checked
# against the hash taken at write, the parked tools against the staged ones,
# and the parked copy is then removed.
set -euo pipefail
W=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336
O=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-out
T=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/por-output-chain-deglitch/control/batch-20261221-214121-fa5f1455/tools
E=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/por-output-chain-deglitch/control/batch-20261221-214121-fa5f1455
P=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/por-output-chain-deglitch/control/batch-20261221-214121-fa5f1455.prestage
ID=20261221-214121-fa5f1455
REF=fa5f1455ac7d0de960b798c166cbd10ff6f2c850
REC=2d7a0b19b80474ebab837ff512d13f052f935499
export TMPDIR=$W/sim/.work/tmp

for L in smoke full; do
  R=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-run
  [ "$L" = full ] && R=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-run-full
  mkdir -p "$O/cmp/$L"
  python3 "$T/compare_packed.py" --repo "$W" --ref "$REF" --record-ref "$REC" --run-dir "$R" --label "$L" \
    --events "$O/$L.events.jsonl" --out "$O/cmp/$L" --run-start "$(cat "$O/$L.started")" \
    > "$O/cmp/$L.stdout.txt" 2> "$O/cmp/$L.stderr.txt"
done
python3 "$T/cross_check.py" --a /home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-run \
  --b /home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-run-full \
  --events-a "$O/smoke.events.jsonl" --events-b "$O/full.events.jsonl" --out "$O/cmp/cross-run.csv"

if [ "${1:-}" = stage ]; then
  find "$T" -maxdepth 1 -type f -exec cp -t "$O/" {} +
  cp "$E/tolerances.md" "$O/tolerances.md"
  mv /home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/por-output-chain-deglitch/control/batch-20261221-214121-fa5f1455 \
     /home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/por-output-chain-deglitch/control/batch-20261221-214121-fa5f1455.prestage
  cd "$P/tools" && python3 package_packed.py stage --worktree "$W" --id "$ID" --out-root "$O" \
    --run "smoke=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-run:$O/smoke.events.jsonl:$O/cmp/smoke:$O/smoke.started" \
    --run "full=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/.work/dwell-336-run-full:$O/full.events.jsonl:$O/cmp/full:$O/full.started"
  sha256sum -c <(sed "s# .*#  $E/tolerances.md#" "$O/tolerances.sha256-at-write")
  diff -r -x __pycache__ "$P/tools" "$E/tools"
  rm -rf /home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336/sim/por-output-chain-deglitch/control/batch-20261221-214121-fa5f1455.prestage
fi
date -u +%H:%M:%SZ
