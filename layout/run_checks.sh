#!/usr/bin/env bash
#
# layout/run_checks.sh -- the repeatable DRC/LVS invocation for this block.
#
#     bash layout/run_checks.sh              # every cell in layout/cells/
#     bash layout/run_checks.sh <cell>       # one cell
#     bash layout/run_checks.sh --check-env  # just report the toolchain
#     bash layout/run_checks.sh --regen-all  # re-stamp every cell
#                                            # onto one deck (see "deck-hash
#                                            # consistency gate" below)
#
# For each cell it:
#   1. re-checks that the committed GDS and reference netlist are current,
#   2. runs `klt drc   --deck gf180mcu`  and requires a clean verdict,
#   3. runs `klt extract --deck gf180mcu` and records the layout netlist,
#   4. runs `klt lvs` against the schematic-derived reference and requires
#      a match,
#   5. runs `klt stats` and records the cell's bounding-box footprint and
#      total polygon area summed over every layer -- the regenerable source
#      of truth for spec/target-spec.md#area, so that row's number can never
#      drift from the committed GDS the way a hand-typed one would,
#   6. re-runs LVS against deliberately-corrupted references (one topology
#      defect, one MOS device-parameter defect, and -- on a cell that has
#      passives -- one resistor/bipolar parameter defect) and requires every
#      applicable one to be reported as a mismatch.
#
# For temp_por_top alone, step 5 is followed by `klt economy`, which records
# the tool's own verdict on the area budget (layout/reports/temp_por_top/
# economy.json). A run whose scope includes temp_por_top then re-renders, after
# the loop, layout/reports/area-breakdown.md (layout/area_breakdown.py): the
# top cell's footprint -- the number step 5 records -- split by contributor and
# quoted beside that verdict, so an area figure can never drift from the GDS it
# describes any further than that number can.
#
# Step 6 is not decoration. A mis-wired LVS invocation that silently compares
# nothing also reports "match", so a clean run on its own is not evidence; the
# two controls fail independently (klayout-tools docs/cli/lvs.md, "Negative
# controls"), so passing all three is what makes the clean run mean something.
#
# One downstream gate lives outside layout/: every
# sim/*/testbench-postlayout/ fragment inlines a layout/postlayout/<cell>.spice
# verbatim (source sha256 in its header), so once a regenerated layout moves
# those exports, finish with `python3 sim/build_tb.py` — CI's
# `sim/build_tb.py --check` step fails on the stale fragments otherwise.
#
# Every JSON report is written under layout/reports/ and committed as evidence.
# The script is the single source of truth for the invocation -- prose in
# layout/README.md describes it, but this file is what gets run.

set -euo pipefail

LAYOUT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$LAYOUT_DIR")"
cd "$REPO_ROOT"

REPORTS="layout/reports"

# --- the pinned toolchain ----------------------------------------------------
#
# Declared once, in layout/toolchain.json, and read here rather than retyped:
# which `klt` build (and therefore which `gf180mcu` deck revision) every report
# under layout/reports/ is evidence for. `load_pin` is called once the
# arguments are known (a usage error should not depend on the pin being
# readable); the gate that enforces it is `toolchain_gate` below.
DECK=""

load_pin() {
  eval "$(python3 layout/lvs_reference.py --pinned-toolchain)"
  DECK="$PIN_DECK"
}

red() { printf '\033[0;31m%s\033[0m\n' "$*"; }
green() { printf '\033[0;32m%s\033[0m\n' "$*"; }
info() { printf '\033[0;34m%s\033[0m\n' "$*"; }

# splice_gds_hash <gds> <report.json> -- inject sha256(<gds>) as
# provenance.gds_sha256 into a just-written drc.json/extract.json.
#
# `klt drc`/`klt extract` write neither report with anything tying it to the
# GDS stream it describes (unlike `klt lvs`, whose own `environment.
# layout_sha256` already does this) -- see #106. Splicing it in here, right
# after each report is written and before it is ever treated as committed
# evidence, means `lvs_reference.py --check-gds-hash` can catch a report that
# has drifted from its own GDS the same way `--check-deck-hash` catches
# reports that have drifted from each other (#102/#103).
splice_gds_hash() {
  local gds="$1" report="$2"
  python3 - "$gds" "$report" <<'PY'
import hashlib
import json
import sys

gds_path, report_path = sys.argv[1:3]
digest = hashlib.sha256(open(gds_path, "rb").read()).hexdigest()
with open(report_path) as f:
    data = json.load(f)
data.setdefault("provenance", {})["gds_sha256"] = digest
with open(report_path, "w") as f:
    json.dump(data, f, indent=2)
    f.write("\n")
PY
}

# --- toolchain ---------------------------------------------------------------

if ! command -v klt >/dev/null 2>&1; then
  red "klt not found on PATH -- install klayout-tools (2AMLogic/klayout-tools)"
  exit 127
fi

# layout/build_cells.py needs the `klayout` python module (klt's own runtime
# dependency). Prefer a plain python3 that already has it; otherwise borrow
# klt's interpreter, or fall back to `uv run --with klayout`.
KLAYOUT_PY=""
if python3 -c "import klayout.db" >/dev/null 2>&1; then
  KLAYOUT_PY="python3"
else
  klt_bin="$(command -v klt)"
  klt_py="$(dirname "$(readlink "$klt_bin" 2>/dev/null || echo "$klt_bin")")/python"
  if [ -x "$klt_py" ] && "$klt_py" -c "import klayout.db" >/dev/null 2>&1; then
    KLAYOUT_PY="$klt_py"
  elif command -v uv >/dev/null 2>&1; then
    KLAYOUT_PY="uv run --quiet --with klayout python3"
  fi
fi

KLT_VERSION="$(klt --version 2>&1)"

# --- live-toolchain gate (#258) ----------------------------------------------
#
# `klt --version` is not an identity. A source build of klayout-tools made
# *after* a tag still carries that tag's package version, so a post-tag build
# and the release it was built after both self-report the same `klt <version>`
# string while shipping different decks. That is how this repo's whole
# committed evidence base came to name a `gf180mcu` deck content hash no
# release ships (#258): every report agreed with every other report, and
# nothing compared any of them against a *released* deck.
#
# So the identity that matters is the deck content hash, and it is checked two
# ways here, before any report is written:
#
#   1. the `klt` on PATH must actually produce the pinned deck hash. That is a
#      live probe (a throwaway `klt drc` on a committed cell, read back out of
#      the report's own `provenance.deck.content_hash`) rather than a
#      version-string comparison, because a version string cannot tell the two
#      builds apart. This is the half with teeth, and it always runs;
#   2. where the `klt` on PATH has a `deck resolve` subcommand, the pinned hash
#      is also resolved back to a klayout-tools release, which is the strongest
#      available statement that the pin names something installable. That
#      subcommand postdates the pinned release itself (`klt 0.2.0` does not
#      have it), so its absence is reported, not failed: `layout/toolchain.json`
#      records the release the pin resolves to, checked out of band against a
#      build that does have the resolver.
#
# The probe reads the smallest committed GDS and writes into a temp file, so it
# never touches layout/reports/.

PROBE_DECK_HASH=""

toolchain_gate() {
  info "==> checking the klt on PATH is the pinned one ($PIN_RELEASE)"

  local probe_gds probe_report
  probe_gds="$(ls -S layout/cells/*.gds 2>/dev/null | tail -1)"
  if [ -z "$probe_gds" ]; then
    red "    no layout/cells/*.gds to probe the deck with"
    return 1
  fi
  probe_report="$(mktemp)"
  klt drc "$probe_gds" --deck "$DECK" --format json >"$probe_report" 2>/dev/null || true
  PROBE_DECK_HASH="$(
    python3 - "$probe_report" <<'PY'
import json
import sys

try:
    data = json.load(open(sys.argv[1]))
except Exception:
    print("")
else:
    print(data.get("provenance", {}).get("deck", {}).get("content_hash") or "")
PY
  )"
  rm -f "$probe_report"

  if [ -z "$PROBE_DECK_HASH" ]; then
    red "    could not read a deck content hash out of \`klt drc\` on $probe_gds"
    red "    (klt: $KLT_VERSION at $(command -v klt))"
    return 1
  fi

  if [ "$PROBE_DECK_HASH" != "$PIN_DECK_HASH" ]; then
    red "    the klt on PATH does not ship the pinned $DECK deck."
    red "      on PATH: $KLT_VERSION at $(command -v klt)"
    red "               ships $PROBE_DECK_HASH"
    red "      pinned:  $PIN_KLT_VERSION -- $PIN_RELEASE"
    red "               ships $PIN_DECK_HASH"
    red "    Both builds may report the same \`klt --version\` string; the deck"
    red "    hash is what tells them apart. Install the pinned release:"
    red "      $PIN_INSTALL"
    return 1
  fi

  green "    klt on PATH ships the pinned deck ($PIN_DECK_HASH)"

  # The second, weaker half: resolve the pin back to a release where the tool
  # can. Never fails the run -- see this section's header.
  if klt deck resolve --deck "$DECK" --content-hash "$PIN_DECK_HASH" \
    >/dev/null 2>&1; then
    green "    and \`klt deck resolve\` names a released version for it"
  else
    info "    (this klt has no \`deck resolve\` -- the subcommand postdates the"
    info "     pinned release; layout/toolchain.json records which release the"
    info "     pinned hash belongs to: $PIN_RELEASE)"
  fi
  return 0
}

# --- argument handling -------------------------------------------------------
#
# `--regen-all` is the deck-hash gate's *bootstrap* mode, not a bypass: see the
# gate's own section below for what it moves and why that does not weaken it.

REGEN_ALL=0
ARGS=()
for arg in "$@"; do
  case "$arg" in
  --regen-all) REGEN_ALL=1 ;;
  *) ARGS+=("$arg") ;;
  esac
done
set -- "${ARGS[@]+"${ARGS[@]}"}"

if [ "$REGEN_ALL" -eq 1 ] && [ "$#" -gt 0 ]; then
  red "--regen-all regenerates every cell and takes no cell argument"
  red "(got: $*) -- a partial regeneration is what produces the drift it exists to fix"
  exit 2
fi

load_pin

# The area budget `klt economy` judges the top cell against, in um^2. Read
# from layout/area_breakdown.py, and only where it is used, so that the
# report a run quotes and the breakdown it re-renders state one number -- and
# so --check-env does not depend on the breakdown module.
area_budget_um2() {
  python3 layout/area_breakdown.py --budget-um2
}

if [ "${1:-}" = "--check-env" ]; then
  echo "klt:        $KLT_VERSION ($(command -v klt))"
  echo "deck:       $DECK"
  echo "pinned:     $PIN_KLT_VERSION -- $PIN_RELEASE"
  echo "pinned deck hash: $PIN_DECK_HASH"
  echo "klayout py: ${KLAYOUT_PY:-<not available -- cannot rebuild GDS>}"
  echo
  toolchain_gate || true
  echo
  klt pdk find || true
  exit 0
fi

if ! toolchain_gate; then
  red "refusing to produce evidence against an unpinned toolchain -- see"
  red "layout/toolchain.json and layout/README.md -> \"The pinned toolchain\""
  exit 1
fi

# --- cell selection ----------------------------------------------------------
#
# `--regen-all` takes no cell argument (rejected above), so it falls through
# to the no-argument arm and regenerates every cell in layout/cells/.

if [ "$#" -gt 0 ]; then
  CELLS=("$@")
else
  CELLS=()
  for gds in layout/cells/*.gds; do
    CELLS+=("$(basename "$gds" .gds)")
  done
fi

# One scratch root for the whole run: every cell's negative-control workspace.
SCRATCH="$(mktemp -d)"
trap 'rm -rf "$SCRATCH"' EXIT

mkdir -p "$REPORTS"
cat >"$REPORTS/environment.json" <<EOF
{
  "klt_version": "$KLT_VERSION",
  "deck": "$DECK",
  "deck_content_hash": "$PROBE_DECK_HASH",
  "klt_release": "$PIN_RELEASE",
  "pinned_by": "layout/toolchain.json",
  "note": "regenerate with: bash layout/run_checks.sh"
}
EOF

# --- staleness gates ---------------------------------------------------------
#
# The gate is scoped to the cells actually being checked. A whole-repo run
# (no cell argument) still gates on every cell, so nothing is relaxed; but a
# single-cell run is no longer blocked by an unrelated cell's known staleness.
# That keeps one cell's known staleness from blocking a check of any *other*
# cell with this script.

stale_gate() {
  local scope=("$@")
  if [ "${#scope[@]}" -gt 0 ]; then
    local cell
    for cell in "${scope[@]}"; do
      if [ -n "$KLAYOUT_PY" ]; then
        $KLAYOUT_PY layout/build_cells.py --check --cell "$cell"
      fi
      python3 layout/lvs_reference.py --check --cell "$cell"
    done
  else
    if [ -n "$KLAYOUT_PY" ]; then
      $KLAYOUT_PY layout/build_cells.py --check
    fi
    python3 layout/lvs_reference.py --check
  fi
}

info "==> checking committed sources are current"
if [ -z "$KLAYOUT_PY" ]; then
  red "no interpreter with the klayout module -- skipping the GDS staleness check"
  red "(install it, or run: uv run --with klayout python3 layout/build_cells.py --check)"
fi
stale_gate "$@"

# --- deck-hash consistency gate -----------------------------------------------
#
# Unscoped by design, even for a single-cell run: this checks an invariant
# across the whole `layout/reports/` directory (every committed drc.json
# describes the same klt deck), not a property of any one cell, so scoping it
# to `$@` would let a single-cell run stay blind to drift a full run would
# catch.
#
# `--regen-all` *defers* this gate to after the per-cell loop instead of
# skipping it (see the assertion at the end of this script). That exists because
# the gate's own remediation -- "regenerate every cell's reports
# against one deck (bash layout/run_checks.sh)" -- was unreachable: the gate
# aborted the very run that was supposed to perform the regeneration, so a
# directory that had legitimately drifted onto two decks (two correct
# single-cell PRs landing under different klt builds) could not be repaired with
# the documented command (#108).
#
# Deferring is not weakening, on three counts:
#   * it is opt-in and never the default -- a plain run and a single-cell run
#     still gate before touching anything, exactly as before;
#   * `--regen-all` cannot be pointed at a subset (it rejects cell arguments),
#     so it can only ever *establish* one shared deck, never hide a split;
#   * the same check still has to pass on the result, and a failure there is a
#     non-zero exit like any other. Nothing in this script can waive it.

if [ "$REGEN_ALL" -eq 0 ]; then
  info "==> checking layout/reports/ agree on one deck (provenance.deck.content_hash)"
  python3 layout/lvs_reference.py --check-deck-hash
else
  info "==> --regen-all: deck-hash gate deferred until after regeneration"
  info "    (this run rewrites every cell against the deck below, so"
  info "     the gate is asserted on the result instead of on the pre-run state)"
fi

# --- GDS-hash gate -------------------------------------------------------------
#
# Also unscoped, for the same reason as the deck-hash gate above, and for the
# same reason it runs *before* the per-cell loop overwrites this run's own
# reports: this checks the invariant #106 added -- every already-committed
# report's recorded digest still matches the already-committed GDS it claims
# to describe -- so a stale/false-clean report (#102) is caught before this
# run's fresh reports replace the evidence of it.
#
# `--regen-all` defers it to after the per-cell loop, exactly as it defers the
# deck-hash gate above and for exactly the same reason (#108, restated for this
# gate by #258): a whole-repo regeneration is the documented repair for a
# committed report that no longer matches its own GDS -- which is the state
# every cell is in the moment a deliberate geometry fix lands -- and gating
# before the loop aborted the run that was supposed to perform it. The same
# three reasons deferral is not weakening apply unchanged: it is opt-in, it
# cannot be pointed at a subset, and the assertion at the end of this script
# still has to pass.

if [ "$REGEN_ALL" -eq 0 ]; then
  info "==> checking layout/reports/ agree with layout/cells/ (gds_sha256 / layout_sha256)"
  python3 layout/lvs_reference.py --check-gds-hash
else
  info "==> --regen-all: GDS-hash gate deferred until after regeneration"
  info "    (this run rewrites every cell's reports from the"
  info "     committed GDS, so the gate is asserted on the result)"
fi

# --- manufacturing-grid vertex sweep (#553) -------------------------------------
#
# The end-product guard the staleness gates above cannot give: every vertex
# of every committed GDS must be a whole multiple of the manufacturing grid.
# The generator-level tests (layout/tests/test_grid.py) pin the coordinate
# *producers*; this pins what they produced, reading the committed GDS
# directly (layer- and deck-version-agnostic -- the deck has no
# metal2/metal3 ongrid rule, and _TopRoutes.box/hwire/vwire snap only part
# of what they draw). Unscoped and never deferred: it reads layout/cells/,
# which this script never rewrites, so there is nothing a --regen-all run
# would need to defer it past.

if [ -n "$KLAYOUT_PY" ]; then
  info "==> sweeping every committed GDS vertex onto the manufacturing grid"
  $KLAYOUT_PY layout/check_gds_grid.py
else
  red "no interpreter with the klayout module -- skipping the grid vertex sweep"
  red "(install it, or run: uv run --with klayout python3 layout/check_gds_grid.py)"
fi

# --- per-cell checks ---------------------------------------------------------

status=0

for cell in "${CELLS[@]}"; do
  gds="layout/cells/${cell}.gds"
  request="layout/cells/${cell}.lvs.json"
  out="$REPORTS/${cell}"
  mkdir -p "$out"

  info "==> $cell"
  # 1. DRC ---------------------------------------------------------------
  if klt drc "$gds" --deck "$DECK" --format json >"$out/drc.json"; then
    splice_gds_hash "$gds" "$out/drc.json"
    green "    DRC   clean   ($out/drc.json)"
  else
    red "    DRC   FAILED  ($out/drc.json)"
    status=1
    continue
  fi

  # 2. extraction --------------------------------------------------------
  # Extraction is flat, so by default every net named by a label anywhere in
  # the hierarchy becomes a top-level pin -- including the ones an instanced
  # sub-cell names, which are internal nodes once instanced (klayout-tools
  # #291). A cell that instances others therefore sets `layout.top_cell_pins`
  # in its own request; this mirrors it onto the recorded extraction so the
  # committed extract.json and the compare see the same pin set.
  extract_flags=()
  if python3 -c "
import json,sys
print(json.load(open(sys.argv[1]))['layout'].get('top_cell_pins', False))
" "$request" | grep -q True; then
    extract_flags+=(--top-cell-pins)
  fi
  if klt extract "$gds" --deck "$DECK" \
    -o "$out/extracted.spice" --top "$cell" \
    "${extract_flags[@]+"${extract_flags[@]}"}" \
    --format json >"$out/extract.json"; then
    splice_gds_hash "$gds" "$out/extract.json"
    green "    EXTR  ok      ($out/extracted.spice)"
  else
    red "    EXTR  FAILED  ($out/extract.json)"
    status=1
    continue
  fi

  # 3. LVS ---------------------------------------------------------------
  if klt lvs "$request" --format json >"$out/lvs.json"; then
    green "    LVS   match   ($out/lvs.json)"
  else
    red "    LVS   FAILED  ($out/lvs.json)"
    status=1
    continue
  fi

  # 5. footprint / drawn-area stats ---------------------------------------
  # `klt stats` needs no `--deck` (it reads geometry only, not device
  # recognition), so it carries no `provenance.deck` block and is outside
  # the deck-hash consistency gate above -- only the GDS-hash drift gate
  # applies to it (see GDS_HASH_FIELDS in layout/lvs_reference.py).
  if klt stats "$gds" --format json >"$out/stats.json"; then
    splice_gds_hash "$gds" "$out/stats.json"
    green "    STATS ok      ($out/stats.json)"
  else
    red "    STATS FAILED  ($out/stats.json)"
    status=1
    continue
  fi

  # 5b. The area budget, as klt economy judges it (top cell only) ----------
  # `klt economy` exits 0 whether the budget passes or fails -- the verdict
  # is in the report's `budget` block -- and 1 only when it cannot run. The
  # grid is sized to the footprint so its tiles stay near square.
  if [ "$cell" = "temp_por_top" ]; then
    economy_rows="$(python3 - "$out/stats.json" <<'PY'
import json
import sys

GRID_COLS = 40  # the --grid-cols this step passes
bbox = json.load(open(sys.argv[1]))["bbox_um"]
print(max(1, round(GRID_COLS * bbox["height"] / bbox["width"])))
PY
)"
    if klt economy "$gds" --top "$cell" --budget-um2 "$(area_budget_um2)" \
      --grid-cols 40 --grid-rows "$economy_rows" --max-empty-regions 8 \
      --format json >"$out/economy.json"; then
      green "    ECON  ok      ($out/economy.json)"
    else
      red "    ECON  FAILED  ($out/economy.json)"
      status=1
      continue
    fi
  fi

  # 6. negative controls -------------------------------------------------
  # Under $SCRATCH rather than its own mktemp -d, so the run has exactly one
  # cleanup trap.
  control_dir="$SCRATCH/controls/${cell}"
  rm -rf "$control_dir"
  mkdir -p "$control_dir"
  for corruption in topology device-param passive-param; do
    ref="$control_dir/${cell}.${corruption}.spice"
    req="$control_dir/${cell}.${corruption}.request.json"
    # `passive-param` needs a resistor or a bipolar to perturb; on a cell that
    # has none the generator says so and the control is recorded as not
    # applicable rather than silently skipped.
    if ! python3 layout/lvs_reference.py --cell "$cell" \
      --corrupt "$corruption" -o "$ref" >/dev/null 2>"$control_dir/${corruption}.why"; then
      echo "-1" >"$control_dir/${corruption}.exit"
      info "    CTRL  $corruption -> n/a ($(cat "$control_dir/${corruption}.why"))"
      continue
    fi
    # Derived from the cell's own committed request, with *only* the reference
    # netlist swapped: a control that quietly dropped an option the real run
    # uses (`top_cell_pins`, hints, ...) would still exit 3, so it would still
    # look like a passing control while no longer controlling the same compare.
    python3 - "$request" "$PWD/$gds" "$ref" >"$req" <<'PY'
import json, os, sys
committed, gds, ref = sys.argv[1:4]
request = json.load(open(committed))
request["layout"]["file"] = gds
request["reference"]["netlist"] = ref
json.dump(request, sys.stdout, indent=2)
PY
    code=0
    klt lvs "$req" --format json >"$control_dir/${corruption}.report.json" || code=$?
    echo "$code" >"$control_dir/${corruption}.exit"
    # 3 == "ran successfully, mismatches found" (klt lvs exit-code contract)
    if [ "$code" -eq 3 ]; then
      green "    CTRL  $corruption -> mismatch (expected)"
    else
      red "    CTRL  $corruption -> exit $code, expected 3 (mismatch)"
      status=1
    fi
  done
  python3 - "$cell" "$control_dir" topology device-param passive-param \
    >"$out/negative-controls.json" <<'PY'
import json, sys
from pathlib import Path

cell, control_dir, *corruptions = sys.argv[1:]
controls = []
for name in corruptions:
    code = int(Path(control_dir, f"{name}.exit").read_text().strip())
    try:
        report = json.loads(Path(control_dir, f"{name}.report.json").read_text())
    except Exception:
        report = {}
    entry = {
        "corruption": name,
        # -1 is this script's own marker for "the reference generator has no
        # such defect to inject in this cell" (today: passive-param on a cell
        # with no resistor or bipolar), which is not a failed control.
        "applicable": code != -1,
        "detected": code == 3,
        "exit_code": code,
        "status": report.get("status"),
        "category_counts": report.get("category_counts", {}),
    }
    if not entry["applicable"]:
        entry["why"] = Path(control_dir, f"{name}.why").read_text().strip()
    controls.append(entry)
json.dump({
    "cell": cell,
    "all_controls_detected": all(
        c["detected"] for c in controls if c["applicable"]
    ),
    "controls": controls,
}, sys.stdout, indent=2)
sys.stdout.write("\n")
PY
  rm -rf "$control_dir"
done

# --- per-contributor area breakdown ------------------------------------------
# Scoped like the staleness gate: it describes temp_por_top.gds, so it is
# re-rendered only when that cell is in this run's scope.

if [ -n "$KLAYOUT_PY" ] && printf '%s\n' "${CELLS[@]}" | grep -qx temp_por_top; then
  info "==> area breakdown"
  if $KLAYOUT_PY layout/area_breakdown.py; then
    green "    AREA  ok      ($REPORTS/area-breakdown.md)"
  else
    red "    AREA  FAILED  (python3 layout/area_breakdown.py)"
    status=1
  fi
fi

# --- deferred deck-hash assertion, and the GDS-hash one beside it -------------
#     (--regen-all only)
#
# The other half of both deferrals above. `--regen-all` moved the two gates;
# this is where they land. If regenerating every cell did not leave
# them on one deck -- the pinned one -- or left a report disagreeing with the
# GDS it was just generated from, that is a real finding (klt handing out
# different decks inside a single run, or a cell whose report was skipped) and
# it fails the run.

if [ "$REGEN_ALL" -eq 1 ]; then
  echo
  info "==> asserting layout/reports/ now agree on one deck (deferred gate)"
  if python3 layout/lvs_reference.py --check-deck-hash; then
    green "    deck hash consistent across every cell, and pinned"
  else
    red "    deck-hash gate still fails after regenerating every cell"
    red "    (--regen-all defers this gate; it does not waive it)"
    status=1
  fi
  info "==> asserting layout/reports/ agree with layout/cells/ (deferred gate)"
  if python3 layout/lvs_reference.py --check-gds-hash; then
    green "    every report's recorded digest matches its own committed GDS"
  else
    red "    GDS-hash gate still fails after regenerating every cell"
    red "    (--regen-all defers this gate; it does not waive it)"
    status=1
  fi
fi

echo
if [ "$status" -eq 0 ]; then
  green "all cells: DRC clean, LVS match, every applicable negative control detected"
else
  red "one or more checks failed -- see $REPORTS"
fi
exit "$status"
