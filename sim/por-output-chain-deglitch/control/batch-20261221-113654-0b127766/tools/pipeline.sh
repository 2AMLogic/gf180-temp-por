#!/bin/bash
# Rebuild the comparison outputs and stage the #336 evidence with the landed tools.
set -euo pipefail
W=/home/ubuntu/GitHub/gf180-temp-por/.loom/worktrees/issue-336
O=$W/sim/.work/dwell-336-out
T=$W/sim/por-output-chain-deglitch/control/batch-20261221-074305-11167b1/tools
ID=20261221-113654-0b127766
REF=0b1277664612e6cf03bde9356646c6304f2b2999
REC=2d7a0b19b80474ebab837ff512d13f052f935499
export TMPDIR=$W/sim/.work/tmp

cd "$O" || exit 97
python3 ledger_from_reports.py "$W/sim/.work/dwell-336-run" smoke "$O/smoke.started" "$O/smoke.ended" "$O/smoke.events.jsonl" || exit 1
python3 ledger_from_reports.py "$W/sim/.work/dwell-336-run-full" full "$O/full.started" "$O/full.ended" "$O/full.events.jsonl" "$O/literal-full.stderr.txt" || exit 1

cd "$T" || exit 97
mkdir -p "$O/cmp"
for L in smoke full; do
  R=$W/sim/.work/dwell-336-run
  [ "$L" = full ] && R=$W/sim/.work/dwell-336-run-full
  S=$(cat "$O/$L.started")
  rc=0
  python3 compare_dwell.py --repo "$W" --ref "$REF" --record-ref "$REC" --run-dir "$R" --label "$L" \
    --events "$O/$L.events.jsonl" --out "$O/cmp/$L" --run-start "$S" \
    > "$O/cmp/$L.stdout.txt" 2> "$O/cmp/$L.stderr.txt" || rc=$?
  if (( rc != 0 )); then
    cat "$O/cmp/$L.stderr.txt" >&2
    # The comparator writes its outputs before returning 1 for this recorded refusal.
    expected='full: incomplete grid coverage (Part A 131/324, Part B 0 accepted)'
    if [[ $L != full || $rc != 1 || $(tail -n 1 "$O/cmp/$L.stderr.txt") != "$expected" ]] ||
       ! grep -Fq '"code": "batch_no_capacity"' "$O/literal-full.stderr.txt"; then
      exit "$rc"
    fi
  fi
done
python3 cross_check_runs.py --a "$W/sim/.work/dwell-336-run" --b "$W/sim/.work/dwell-336-run-full" \
  --events-a "$O/smoke.events.jsonl" --events-b "$O/full.events.jsonl" --out "$O/cmp/cross-run.csv"

if [ "${1:-}" = stage ]; then
  python3 package_evidence.py stage --worktree "$W" --id "$ID" --out-root "$O" \
    --run "smoke=$W/sim/.work/dwell-336-run:$O/smoke.events.jsonl:$O/cmp/smoke:$O/smoke.started" \
    --run "full=$W/sim/.work/dwell-336-run-full:$O/full.events.jsonl:$O/cmp/full:$O/full.started"
fi
date -u +%H:%M:%SZ
