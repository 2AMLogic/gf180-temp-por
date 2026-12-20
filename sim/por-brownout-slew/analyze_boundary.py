#!/usr/bin/env python3
"""Aggregate the #60 falling-slew ladder into a per-corner boundary table.

    python3 sim/por-brownout-slew/analyze_boundary.py
    python3 sim/por-brownout-slew/analyze_boundary.py --use-record <record-id>

Reads every existing ``records/*.md`` full-81-point-grid record under this
experiment directory (each one is a single ladder "rung" -- a fixed falling
slew rate, swept across the full PVT grid by ``sim/run_corners.py``, per
``sim/README.md``), extracts the per-corner PASS/FAIL status and the rung's
own falling-slew rate from each record's ``Claim`` line, and combines them
into ONE bracket per corner: the fastest (highest mV/us) TESTED rung that
corner still PASSED at, and the slowest (lowest mV/us) TESTED rung it FAILED
at. This is a **derived** record per ``sim/README.md``'s worked example
("A derived record reduces an existing record's raw logs without running a
simulation ... cites its source record, makes no measurement of its own"):
it makes no new ngspice measurement, only recombines the ``pass/fail`` column
already written by ``sim/run_corners.py`` into each source record, so no
number here is transcribed by hand -- every cell traces to exactly one
source record's own table.

Writes ``records/<latest-record-id>-boundary.md``, citing every source
record it read. Does not supersede any of them (a derived record is not a
correction). An existing archive is reused only if its sources and report
reproduce byte for byte in its recorded format.

Where a rung and its re-run both sit at one slew, the ladder is refused
until ``--use-record`` names the one to carry (repeat it once per contested
slew) -- an operator's per-run choice, recorded in the output; see
``_rung_record.py`` (#723).

For extracted ladders, the chosen records must name one DUT extraction.
Only rungs on that extraction enter the reduction, and only contests
within that extraction need additional choices. Without a choice, all
available extracted rungs must share the same DUT.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

EXPERIMENT_DIR = Path(__file__).resolve().parent
RECORDS_DIR = EXPERIMENT_DIR / "records"
REPO_ROOT = EXPERIMENT_DIR.parents[1]
EXTRACTED_FRAGMENT = "sim/por-brownout-slew/testbench-postlayout/tb_por_brownout_slew_postlayout.spice"
DUT_SHA = re.compile(
    rb"^\* +layout/postlayout/temp_por_top\.spice +\(sha256 ([0-9a-f]{64})\)$",
    re.MULTILINE,
)
# EXPERIMENT_DIR too, so the sibling _rung_record import below resolves
# however this script was loaded -- sys.path[0] is only this directory when
# it is run directly, and sim/tests/ loads this script by path (#720).
sys.path.insert(0, str(REPO_ROOT / "sim"))
sys.path.insert(0, str(EXPERIMENT_DIR))

from harness import evidence_store  # noqa: E402
from harness.report import RecordExists, write_exclusive  # noqa: E402

from _rung_record import (  # noqa: E402
    PROVENANCES, Rung, add_use_record_argument, band_extent, corner_brackets,
    derived_from_lines, rungs_of, use_record_lines,
)


def recorded_fragment(record_id: str, record: str, expected_sha: str) -> bytes:
    """Recover the measured fragment from legacy evidence, clean Git, or DR-030."""
    snapshot = EXPERIMENT_DIR / "netlist-snapshots" / f"{record_id}.spice"
    manifest = REPO_ROOT / evidence_store.manifest_relpath(EXPERIMENT_DIR.name, record_id)
    if snapshot.is_file() and not manifest.exists():
        data = snapshot.read_bytes()
    else:
        commit = re.search(r"^- git: `([0-9a-f]{40})` on `[^\n]+` \(clean\)$", record, re.M)
        if commit:
            try:
                fragment = subprocess.check_output(
                    ["git", "show", f"{commit[1]}:{EXTRACTED_FRAGMENT}"],
                    cwd=REPO_ROOT, stderr=subprocess.DEVNULL,
                )
            except (FileNotFoundError, subprocess.CalledProcessError):
                pass  # The manifest still identifies the measured snapshot.
            else:
                if hashlib.sha256(fragment).hexdigest() == expected_sha:
                    return fragment
        try:
            data = evidence_store.fetch_snapshot(
                REPO_ROOT, REPO_ROOT / "sim" / ".work", EXPERIMENT_DIR.name, record_id,
            )
        except (evidence_store.EvidenceStoreError, OSError) as exc:
            raise SystemExit(f"{record_id}: cannot recover frozen snapshot: {exc}") from None

    # The frozen snapshot adds four metadata lines to the measured fragment.
    fragment = data.split(b"\n", 4)[-1]
    if hashlib.sha256(fragment).hexdigest() != expected_sha:
        raise SystemExit(f"{record_id}: testbench differs from the recorded sha256")
    return fragment


def extracted_dut_sha(rung: Rung) -> str:
    """Read the DUT source hash from the exact testbench used for this rung."""
    record = (RECORDS_DIR / f"{rung.record_id}.md").read_text()
    expected = re.search(r"^- Testbench netlist sha256: `([0-9a-f]{64})`$", record, re.M)
    if not expected:
        raise SystemExit(f"{rung.record_id}: missing testbench sha256")
    fragment = recorded_fragment(rung.record_id, record, expected[1])
    dut = DUT_SHA.search(fragment)
    if not dut:
        raise SystemExit(f"{rung.record_id}: testbench lacks the extracted DUT sha256")
    return dut[1].decode("ascii")


def archived_source_block(archived: bytes, rungs: list[Rung], sources: list[str],
                          dut_line: str | None) -> list[str]:
    """Render the same ladder with the selection metadata used in the archive."""
    archived_lines = set(archived.split(b"\n"))
    block = [dut_line] if dut_line and dut_line.encode() in archived_lines else []
    block.extend(sources)
    heading, *choices = use_record_lines(rungs, [r.record_id for r in rungs])
    selected = [line for line in choices if line.encode() in archived_lines]
    if selected:
        block.extend([heading, *selected])
    return block


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provenance",
        choices=PROVENANCES,
        default="schematic",
        help="which ladder to reduce -- rungs run against the schematic export "
        "or against the extracted post-layout netlist (#86/#87). A ladder "
        "may not mix the two (#188); the default keeps this script's output "
        "the #60 schematic-level ladder it was written for.",
    )
    add_use_record_argument(parser)
    args = parser.parse_args(argv)

    dut_sha_of = extracted_dut_sha if args.provenance == "extracted" else None
    rungs = rungs_of(RECORDS_DIR, args.provenance, chosen=args.use_record,
                     dut_sha_of=dut_sha_of)
    dut_sha = dut_sha_of(rungs[0]) if dut_sha_of else None
    # Chronologically last source record (record-ids sort lexically the same
    # as chronologically, YYYYMMDD-HHMMSS-<sha>) supplies this derived
    # record's own id suffix -- not the highest-slew rung, which is an
    # unrelated ordering.
    latest_chrono_id = max(r.record_id for r in rungs)

    corner_ids = sorted(rungs[0].status)

    # Per-corner bracket from the shared reduction: fastest (max mV/us)
    # TESTED rung this corner PASSED, slowest (min mV/us) TESTED rung it
    # FAILED, among the rungs actually run, plus the non-monotonic flag for
    # any corner whose PASS/FAIL is not a single step in the tested ladder --
    # observed near the boundary and reported rather than silently smoothed
    # over.
    rows = corner_brackets(rungs)

    # Binding corner: smallest min_fail (earliest/lowest slew at which ANY
    # tested rung failed) -- ties broken by smallest max_pass.
    with_fail = [r for r in rows if r[2] is not None]
    binding = min(
        with_fail, key=lambda r: (r[2], r[1] if r[1] is not None else 0.0), default=None
    )

    # Ratified bound: the fastest rung at which EVERY one of the 81 corners
    # PASSED (a clean full-grid PASS), among all tested rungs.
    clean_pass_rungs = [r.slew_mvus for r in rungs if all(r.status.values())]
    ratified = max(clean_pass_rungs) if clean_pass_rungs else None
    # Confirm tightness: the next-tested rung above the ratified bound that
    # is NOT a clean pass (i.e. the immediate upper bracket).
    tighter_fails = sorted(
        r.slew_mvus for r in rungs if ratified is not None and r.slew_mvus > ratified
    )
    next_fail = tighter_fails[0] if tighter_fails else None

    out_id = f"{latest_chrono_id}-boundary"
    out_path = RECORDS_DIR / f"{out_id}.md"

    lines = []
    lines.append(f"# Record {out_id} (derived)")
    lines.append("")
    lines.append(f"- **Record ID**: {out_id}")
    lines.append(
        "- **Claim**: spec/target-spec.md#por-brownout clause (c) -- "
        "dVDD/dt|fall,max, per-corner boundary bracket and ratified worst-case "
        "bound, derived from the falling-slew ladder below (issue #60 / "
        "DR-011 decision 2)"
    )
    # Emitted only for a non-default ladder, so re-running the script with
    # its default reproduces the committed schematic-level derived record
    # byte for byte -- records/ is append-only evidence (sim/README.md).
    if args.provenance != "schematic":
        lines.append(
            f"- **Netlist provenance**: {args.provenance} -- every rung below "
            f"was run against the {args.provenance} netlist; this ladder does "
            "not mix provenances (#188)."
        )
    sources_start = len(lines)
    sources = derived_from_lines(rungs, "analyze_boundary.py")
    dut_line = f"- **Extracted DUT sha256**: `{dut_sha}`" if dut_sha else None
    selection = args.use_record
    if dut_line and any(r.record_id in selection for r in rungs):
        # Each of these IDs selects the same extraction. Record the full set
        # of carried rungs so equivalent choices reproduce the same archive.
        selection = [r.record_id for r in rungs]
        lines.append(dut_line)
    lines.extend(sources)
    # Only when --use-record carried a rung of this ladder, for the same
    # reason as the provenance line above: a default run renders exactly
    # the committed record.
    lines.extend(use_record_lines(rungs, selection))
    sources_end = len(lines)
    lines.append("")
    if binding is None:
        lines.append("- **Binding corner**: every corner passed every tested rung.")
    elif binding[1] is None:
        tied = [r for r in with_fail if r.min_fail == binding.min_fail and r.max_pass is None]
        names = ", ".join(f"`{r.corner_id}`" for r in tied)
        lines.append(
            f"- **Binding corners**: {names} -- each fails from {binding.min_fail:.6g} "
            "mV/us and has no passing rung in this ladder."
        )
    else:
        prediction = (
            ", confirming `design/bias_core.md`'s SS/-40C architectural prediction "
            "(`spec/target-spec.md#por-brownout`'s own \"Binds at SS / -40 C\" note)"
            if binding.corner_id.startswith("ss_-40c_") else ""
        )
        lines.append(
            f"- **Binding corner**: `{binding.corner_id}` -- the lowest tested slew at "
            f"which ANY corner failed ({binding.min_fail:.6g} mV/us){prediction}. Its own "
            f"bracket: PASS up to {binding.max_pass:.6g} mV/us, FAIL from "
            f"{binding.min_fail:.6g} mV/us."
        )
    if ratified is None:
        # A ladder with no clean 81/81 rung at all (#777: the extracted
        # ladder on the committed netlist fails at its slowest tested rung).
        # Said plainly rather than formatted: there is no number to print.
        lines.append(
            "- **Ratified worst-case bound**: **no tested rung passes 81/81** "
            "-- the slowest tested rung already fails, so this ladder gives no "
            "passing side for a measured bound."
        )
    else:
        lines.append(
            f"- **Ratified worst-case bound**: `dVDD/dt|fall,max` = "
            f"**{ratified:.6g} mV/us** -- the fastest tested rung with a clean "
            f"81/81 PASS"
            + (
                f"; the next-tested rung above it, {next_fail:.6g} mV/us, is NOT "
                "a clean pass, bracketing the bound tightly."
                if next_fail is not None
                else "."
            )
        )
    lines.append("")
    lines.append("## Per-corner bracket")
    lines.append("")
    lines.append(
        "| corner-id | PASS up to (mV/us, tested) | FAIL from (mV/us, tested) | non-monotonic in tested ladder? |"
    )
    lines.append("|---|---|---|---|")
    for cid, max_pass, min_fail, nm in sorted(rows, key=lambda r: (r[2] if r[2] is not None else 1e9, r[0])):
        mp = f"{max_pass:.6g}" if max_pass is not None else "(none tested)"
        mf = f"{min_fail:.6g}" if min_fail is not None else "(none tested -- PASS at every tested rung)"
        lines.append(f"| `{cid}` | {mp} | {mf} | {'YES' if nm else 'no'} |")

    lines.append("")
    lines.append(
        "## Non-monotonic transition zone -- new finding, not resolved here"
    )
    lines.append("")
    nm_rows = [r for r in rows if r[3]]
    nm_corners = sorted({r[0] for r in nm_rows})

    def _corner_family(cid: str) -> str:
        """Process/temp prefix of a corner id, e.g. ``ss_-40c`` from
        ``ss_-40c_3.30v`` -- the trailing supply-voltage component stripped.
        Only used to name a *shared* family in prose when more than one
        non-monotonic corner has the same prefix; falls back to the full
        corner id if it doesn't end in the expected ``<...>v`` suffix.
        """
        prefix, _, suffix = cid.rpartition("_")
        return prefix if prefix and suffix.endswith("v") else cid

    if nm_rows:
        # Band extent: over just the non-monotonic corners' own brackets
        # already computed above -- not re-measured.
        band_lo, band_hi = band_extent(rows)
        families = sorted({_corner_family(c) for c in nm_corners})
        if len(nm_corners) == 1:
            where = f"corner `{nm_corners[0]}`"
        elif len(families) == 1:
            where = f"the `{families[0]}` family"
        else:
            where = "corners " + ", ".join(f"`{c}`" for c in nm_corners)
        band_desc = (
            f". Observed concretely at {where}, whose own per-corner "
            f"bracket(s) in the table above span {band_lo:.6g}.."
            f"{band_hi:.6g} mV/us on the tested ladder -- a non-monotonic "
            "PASS/FAIL pattern in slew rate that plain bisection assumes "
            "away."
        )
    else:
        band_desc = ". No tested rung shows this pattern in the current ladder."
    lines.append(
        f"{len(nm_corners)} corner(s) show a FAIL at a rung numerically "
        "slower (safer, lower mV/us) than a rung they PASSED: "
        + (", ".join(f"`{c}`" for c in nm_corners) if nm_corners else "(none)")
        + band_desc
    )
    if nm_rows:
        total_corners = len(corner_ids)
        lines.append("")
        lines.append(
            "**Interpretive commentary (hand-maintained; re-review if the "
            "ladder or the non-monotonic band above changes):** this is "
            "consistent with `design/bias_core.md`'s starved-loop mechanism "
            "being a nonlinear relaxation dynamic (DR-011): near its own "
            "critical timing, small changes in the falling edge's duration "
            "can shift the phase relationship between the collapsing loop "
            "and the measurement window non-monotonically, similar in kind "
            "(not mechanism) to digital metastability's non-monotonic "
            "resolution time near a decision threshold. The ratified bound "
            "above is chosen on the SAFE side of this transition band "
            + (f"({total_corners}/{total_corners} PASS at {ratified:.6g} "
               "mV/us, with matching robust margins -- see the source record "
               "-- not merely a bisected midpoint one step above a single "
               "FAIL), so it is not undermined by the non-monotonicity. "
               if ratified is not None else
               "(where one exists; this ladder has none), so where one "
               "exists it is not undermined by the non-monotonicity. ")
            + "The "
            "zone's shape has already been characterized in a follow-up "
            "record (issue #74, see `analyze_transition_band.py`), filed "
            "the way DR-011 filed #61 for a distinct finding surfaced by "
            "the same investigation -- if the band above shifts enough that "
            "#74's own characterization no longer covers it, that record "
            "(not this one) is the one to extend."
        )
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(
        "Written by `sim/por-brownout-slew/analyze_boundary.py`. Per "
        "`sim/README.md`'s derived-record convention: makes no new "
        "measurement, cites its sources, and does not supersede any of "
        "them."
    )
    lines.append("")

    report = "\n".join(lines)
    try:
        write_exclusive(out_path, report)
        print(f"wrote {out_path}")
    except RecordExists:
        archived = out_path.read_bytes()
        # Explicit and implicit choices can carry the same sources. Verify the
        # entire report, including every optional line the archive contains.
        block = archived_source_block(archived, rungs, sources, dut_line)
        expected = "\n".join(lines[:sources_start] + block + lines[sources_end:])
        if archived != expected.encode("utf-8"):
            raise SystemExit(f"{out_path}: record ID collision with a different archived boundary") from None
        print(f"reused {out_path}")
    if binding is not None:
        print(f"first corner failure: {binding.min_fail:.6g} mV/us")
    print(f"ratified bound: {ratified:.6g} mV/us" if ratified is not None
          else "ratified bound: (no tested rung passes 81/81)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
