#!/usr/bin/env bash
# Rebuild one #938 trial in a fresh directory from its measured revision.
set -euo pipefail

if [[ $# != 2 ]]; then
  echo "usage: $0 {baseline|sensor-fold|divider|high-sheet} NEW_DIRECTORY" >&2
  exit 2
fi
trial=$1
out=$2
case "$trial" in
  baseline)    patches=() ;;
  sensor-fold) patches=(sensor-fold) ;;
  divider)     patches=(sensor-fold divider) ;;
  high-sheet)  patches=(sensor-fold divider bias) ;;
  *) echo "unknown trial: $trial" >&2; exit 2 ;;
esac

inputs=$(cd "$(dirname "$0")" && pwd)
repo=$(git -C "$inputs" rev-parse --show-toplevel)
base=86a0badfe6c9bb8ab310084ce3fb00ded60ec237
mkdir -- "$out"
git -C "$repo" archive "$base" design layout sim spec | tar -x -C "$out"
cd "$out"

for name in "${patches[@]}"; do
  patch --batch --fuzz=0 -p1 < "$inputs/$name.patch"
done
if [[ $trial == baseline ]]; then
  bash layout/run_checks.sh temp_por_top
else
  python3 design/netlist.py
  python3 layout/build_cells.py
  python3 layout/lvs_reference.py
  # Refresh the GDS-bound parasitic extracts before the all-cell hash gate.
  # 'divider' has two widths of the same high-sheet model. Its physical
  # extraction works, but postlayout.py cannot emit that mixed-width top.
  PYTHONPATH=layout python3 - <<'PY'
import postlayout

for cell in postlayout.CELLS:
    postlayout.run_extraction(cell)
PY
  bash layout/run_checks.sh --regen-all
fi

sha256sum layout/cells/temp_por_top.gds
jq '{bbox_um, budget, provenance}' layout/reports/temp_por_top/economy.json
PYTHONPATH=layout python3 "$inputs/resistor_bodies.py"
