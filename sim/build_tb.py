#!/usr/bin/env python3
"""Assemble testbench netlist fragments from committed sources.

    python3 sim/build_tb.py            # (re)generate every fragment
    python3 sim/build_tb.py --check    # verify each is current; write nothing

A generated fragment is ``<experiment>/testbench/stimulus.spice`` followed by a
verbatim copy of one or more ``design/netlist/<cell>.spice`` exports.

Why generate instead of ``.include``: the corner runner rejects ``.include``
inside a fragment (``sim/harness/README.md``), so the device under test has to
be *inlined*. Inlining by hand would let the evidence trail drift silently away
from the schematic -- exactly the failure the append-only convention exists to
prevent. So the fragment is generated, carries each source's sha256 in its
header, and ``--check`` fails if it is stale.

``design/netlist.py --check`` already guarantees the exported netlist matches
the schematic, so the two checks together tie a record back to its ``.sch``.
Unlike ``netlist.py``, this script needs neither xschem nor the PDK, so it is
safe to run in the headless CI job.

Some experiments also have a POSTLAYOUT_FRAGMENTS entry (#86): a second,
extracted-netlist fragment generated into ``<experiment>/testbench-postlayout/``
from ``layout/postlayout/<cell>.spice`` instead of the schematic export, for a
post-layout re-run against the same stimulus. Both kinds are (re)generated and
``--check``'d by the same invocation above; see POSTLAYOUT_FRAGMENTS' own
docstring for the manifest half of that pairing.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SIM = REPO_ROOT / "sim"
NETLIST_DIR = REPO_ROOT / "design" / "netlist"
POSTLAYOUT_DIR = REPO_ROOT / "layout" / "postlayout"

#: experiment slug -> (generated fragment name, DUT cells inlined after the stimulus)
FRAGMENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "temp-core-designer-check": ("tb_temp_core.spice", ("temp_core",)),
    "temp-core-startup": ("tb_temp_core_startup.spice", ("temp_core",)),
    "por-comparator-designer-check": ("tb_por_comparator.spice", ("por_comparator",)),
    "por-output-chain-pulse": ("tb_por_pulse.spice", ("por_output_chain",)),
    "por-output-chain-deglitch": ("tb_por_deglitch.spice", ("por_output_chain",)),
    "por-output-chain-floor": ("tb_por_floor.spice", ("por_output_chain",)),
    "bias-core-designer-check": ("tb_bias_core.spice", ("bias_core",)),
    "bias-core-startup": ("tb_bias_core_startup.spice", ("bias_core",)),
    "bias-core-ibias-sharing": (
        "tb_ibias_sharing.spice",
        ("bias_core", "temp_core", "por_comparator"),
    ),
    # #221: the sibling of bias-core-ibias-sharing above that also
    # instantiates por_output_chain, so the current IT actually receives
    # from the shared IBIAS net can be metered directly rather than
    # inferred from the shared node's voltage alone.
    "por-output-chain-ibias-sharing": (
        "tb_por_ibias_sharing.spice",
        ("bias_core", "temp_core", "por_comparator", "por_output_chain"),
    ),
    # temp_por_top.spice already carries every sub-circuit definition the top
    # level instantiates, so one cell here is the whole four-cell assembly.
    "temp-por-top-release": ("tb_temp_por_top.spice", ("temp_por_top",)),
    "temp-accuracy-vt": ("tb_temp_accuracy_vt.spice", ("temp_por_top",)),
    # #14's full-assembly POR testbench suite -- all against the same
    # four-cell assembly, nothing idealised.
    "por-vth": ("tb_por_vth.spice", ("temp_por_top",)),
    "por-ramp-rate": ("tb_por_ramp_rate.spice", ("temp_por_top",)),
    "por-brownout": ("tb_por_brownout.spice", ("temp_por_top",)),
    "por-brownout-spurious": ("tb_por_brownout_spurious.spice", ("temp_por_top",)),
    "por-glitch": ("tb_por_glitch.spice", ("temp_por_top",)),
    # #60's falling-slew boundary characterization: same 1.0 V / 50 us
    # qualifying dip as por-brownout, with the falling EDGE duration as the
    # one variable. testbench/stimulus.spice is regenerated per rung by
    # testbench/gen_rung.py (see sim/por-brownout-slew/testbench/README.md);
    # each rung's netlist snapshot freezes the exact fragment that ran.
    "por-brownout-slew": ("tb_por_brownout_slew.spice", ("temp_por_top",)),
    # #835's reset-only assembly, por_top: the same benches on the three
    # always-on cells, without temp_core. sim/tests/test_por_top_benches.py
    # holds each one to its temp_por_top sibling above. The last one instances
    # the three cells directly so each IBIAS pin can carry an ammeter.
    "por-top-vth": ("tb_por_top_vth.spice", ("por_top",)),
    "por-top-ramp-rate": ("tb_por_ramp_rate.spice", ("por_top",)),
    "por-top-brownout": ("tb_por_top_brownout.spice", ("por_top",)),
    "por-top-brownout-slew": ("tb_por_top_brownout_slew.spice", ("por_top",)),
    "por-top-brownout-spurious": ("tb_por_top_brownout_spurious.spice", ("por_top",)),
    "por-top-glitch": ("tb_por_top_glitch.spice", ("por_top",)),
    "por-top-release": ("tb_por_top_release.spice", ("por_top",)),
    "por-top-ibias-sharing": (
        "tb_por_top_ibias_sharing.spice",
        ("bias_core", "por_comparator", "por_output_chain"),
    ),
    # #15's Monte Carlo local-mismatch testbenches -- cell-level idealised-bias
    # DUTs (same cells temp-core-designer-check / por-comparator-designer-check
    # use), not the full four-cell assembly: mismatch is a property of these
    # cells' own devices, not of bias_core's startup dynamics, and the
    # idealised-bias level is cheap enough to run N=500+ ngspice invocations
    # per binding point at.
    "temp-accuracy-mc": ("tb_temp_accuracy_mc.spice", ("temp_core",)),
    "por-threshold-mc": ("tb_por_threshold_mc.spice", ("por_comparator",)),
    # #417's seeded known-bad variants (the negative control of T1 item 6):
    # the nominal stimulus plus one top-level shunt resistor, same DUT cell.
    "temp-accuracy-mc-defect": ("tb_temp_accuracy_mc_defect.spice", ("temp_core",)),
    "por-threshold-mc-defect": ("tb_por_threshold_mc_defect.spice", ("por_comparator",)),
    # NOTE: sim/por-iq/ is deliberately absent here -- it has no netlist
    # fragment of its own. It PUBLISHES spec/target-spec.md#por-iq/#iq-total
    # as a derivation from sim/temp-accuracy-vt/'s already-run raw logs (see
    # sim/por-iq/analyze_por_iq.py), the same "derivation, not a fresh
    # simulation" idiom sim/temp-accuracy-vt/analyze_derived.py established.
}

#: Paired schematic controls have their own stimuli and share the reset-only
#: manifest. Keep the original ramp and the mutable slew ladder independent.
MATCHED_BENCHES = {
    "por-ramp-rate": ("testbench-floor", "por-top-ramp-rate"),
    "por-brownout-slew": ("testbench-hold", "por-top-brownout-slew"),
}

#: experiment slug -> (generated fragment name, DUT cells inlined after the
#: stimulus) for the POST-LAYOUT (extracted, #86) sibling of a FRAGMENTS
#: entry. Written to a separate ``testbench-postlayout/`` subdirectory of
#: the same experiment (never ``testbench/``, which stays the schematic
#: fragment FRAGMENTS builds) so a schematic-level re-run and an
#: extracted-level re-run can both be re-generated and --check'd without
#: either overwriting the other -- see sim/README.md's "Netlist provenance"
#: field and issue #86. Each entry here also needs a hand-written
#: ``testbench-postlayout/tb.json`` (this script only assembles the netlist
#: fragment, not the manifest): set ``"netlist_provenance": "extracted"`` and
#: ``"netlist"`` naming the fragment below. No provenance note: the harness
#: derives the record's caveat from layout/postlayout/audit.json for the
#: cells the generated "Sources:" header cites (#709).
#: The stimulus is shared with the schematic sibling (same DUT ports), read
#: from FRAGMENTS' own ``testbench/stimulus.spice`` rather than duplicated.
POSTLAYOUT_FRAGMENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "por-output-chain-pulse": ("tb_por_pulse_postlayout.spice", ("por_output_chain",)),
    "por-output-chain-deglitch": ("tb_por_deglitch_postlayout.spice", ("por_output_chain",)),
    "por-output-chain-floor": ("tb_por_floor_postlayout.spice", ("por_output_chain",)),
    # #84's bias_core-domain post-layout re-runs. These three fragment names
    # deliberately do NOT carry the ``_postlayout`` suffix the por-output-chain
    # rows above use: their records under sim/bias-core-*/records/ (and the
    # frozen sim/bias-core-*/netlist-snapshots/*.spice those records cite) were
    # written against these exact paths, and a record is append-only evidence
    # -- renaming the fragment would leave a committed record pointing at a
    # file that does not exist. The ``testbench-postlayout/`` directory is
    # what distinguishes the two fragments, not the file name; the suffix on
    # the #86 rows is belt-and-braces, not a load-bearing convention.
    "bias-core-designer-check": ("tb_bias_core.spice", ("bias_core",)),
    "bias-core-startup": ("tb_bias_core_startup.spice", ("bias_core",)),
    "bias-core-ibias-sharing": (
        "tb_ibias_sharing.spice",
        ("bias_core", "temp_core", "por_comparator"),
    ),
    # #221's post-layout re-run of the four-way splice above.
    "por-output-chain-ibias-sharing": (
        "tb_por_ibias_sharing.spice",
        ("bias_core", "temp_core", "por_comparator", "por_output_chain"),
    ),
    # #85's por_comparator/threshold-domain post-layout re-runs.
    "por-comparator-designer-check": (
        "tb_por_comparator_postlayout.spice",
        ("por_comparator",),
    ),
    "por-threshold-mc": ("tb_por_threshold_mc_postlayout.spice", ("por_comparator",)),
    "por-vth": ("tb_por_vth_postlayout.spice", ("temp_por_top",)),
    # #83's temp-sensing-domain post-layout re-runs. temp-accuracy-vt is the
    # whole four-cell assembly (temp_por_top.spice already carries every
    # sub-circuit definition it instantiates); the other three are the
    # temp_core cell on its own. temp-accuracy-mc is a Monte Carlo experiment
    # -- sim/run_mc.py, not sim/run_corners.py -- but the fragment it sweeps
    # is assembled here exactly like any other.
    "temp-core-designer-check": ("tb_temp_core_postlayout.spice", ("temp_core",)),
    "temp-core-startup": ("tb_temp_core_startup_postlayout.spice", ("temp_core",)),
    "temp-accuracy-vt": ("tb_temp_accuracy_vt_postlayout.spice", ("temp_por_top",)),
    "temp-accuracy-mc": ("tb_temp_accuracy_mc_postlayout.spice", ("temp_core",)),
    # #87's full-assembly POR dynamic-behaviour suite. One cell each, because
    # layout/postlayout/temp_por_top.spice is a FLAT extraction of the whole
    # four-cell assembly -- it carries no sub-.subckt to inline separately, and
    # its internal net names are the schematic's (xbias__*, xcmp__*, xpor__*,
    # xtemp__*) restored through klt lvs's net correspondence.
    "por-ramp-rate": ("tb_por_ramp_rate_postlayout.spice", ("temp_por_top",)),
    "por-brownout": ("tb_por_brownout_postlayout.spice", ("temp_por_top",)),
    "por-brownout-slew": ("tb_por_brownout_slew_postlayout.spice", ("temp_por_top",)),
    "por-brownout-spurious": ("tb_por_brownout_spurious_postlayout.spice", ("temp_por_top",)),
    "por-glitch": ("tb_por_glitch_postlayout.spice", ("temp_por_top",)),
    "temp-por-top-release": ("tb_temp_por_top_postlayout.spice", ("temp_por_top",)),
    # #836's reset-only layout: the seven #835 schematic benches on the flat
    # extraction of layout/cells/por_top.gds.
    "por-top-vth": ("tb_por_top_vth_postlayout.spice", ("por_top",)),
    "por-top-ramp-rate": ("tb_por_ramp_rate_postlayout.spice", ("por_top",)),
    "por-top-brownout": ("tb_por_top_brownout_postlayout.spice", ("por_top",)),
    "por-top-brownout-slew": ("tb_por_top_brownout_slew_postlayout.spice", ("por_top",)),
    "por-top-brownout-spurious": (
        "tb_por_top_brownout_spurious_postlayout.spice",
        ("por_top",),
    ),
    "por-top-glitch": ("tb_por_top_glitch_postlayout.spice", ("por_top",)),
    "por-top-release": ("tb_por_top_release_postlayout.spice", ("por_top",)),
}


def _assemble(
    slug: str,
    fragment: tuple[str, tuple[str, ...]],
    source_dir: Path,
    source_label: str,
    stimulus_dir: str = "testbench",
) -> str:
    """Shared body of :func:`build` and :func:`build_postlayout`: read the
    stimulus fragment and each DUT cell netlist under ``source_dir``, and
    stitch them into one GENERATED fragment with a provenance header (each
    source's path -- prefixed with ``source_label`` -- and sha256).
    """
    fragment_name, cells = fragment
    stimulus = SIM / slug / stimulus_dir / "stimulus.spice"
    header = [
        f"* {fragment_name.removesuffix('.spice')} -- GENERATED by sim/build_tb.py",
        "* Do not edit. Sources:",
        f"*   sim/{slug}/{stimulus_dir}/stimulus.spice",
    ]
    bodies = []
    for cell in cells:
        text = (source_dir / f"{cell}.spice").read_text()
        digest = hashlib.sha256(text.encode()).hexdigest()
        header.append(f"*   {source_label}/{cell}.spice  (sha256 {digest})")
        bodies.append(text)
    header += ["* Regenerate with:", "*   python3 sim/build_tb.py", "", ""]
    return "\n".join(header) + stimulus.read_text() + "\n" + "\n".join(bodies)


def build(slug: str) -> str:
    return _assemble(slug, FRAGMENTS[slug], NETLIST_DIR, "design/netlist")


def build_postlayout(slug: str) -> str:
    """Like :func:`build`, but inlines ``layout/postlayout/<cell>.spice``
    (the klt-extracted netlist, #82) instead of ``design/netlist/<cell>.spice``.
    The stimulus is the schematic sibling's -- same DUT port list, so the
    same stimulus fragment drives either DUT unchanged.
    """
    return _assemble(slug, POSTLAYOUT_FRAGMENTS[slug], POSTLAYOUT_DIR, "layout/postlayout")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the committed fragments match their sources; do not write",
    )
    parser.add_argument(
        "experiments",
        nargs="*",
        default=None,
        help="experiment slugs to build (default: all of "
        f"{', '.join(sorted(set(FRAGMENTS) | set(POSTLAYOUT_FRAGMENTS)))})",
    )
    args = parser.parse_args(argv)

    all_slugs = sorted(set(FRAGMENTS) | set(POSTLAYOUT_FRAGMENTS))
    slugs = args.experiments or all_slugs
    unknown = [s for s in slugs if s not in FRAGMENTS and s not in POSTLAYOUT_FRAGMENTS]
    if unknown:
        print(f"unknown experiment(s): {', '.join(unknown)}", file=sys.stderr)
        return 2

    jobs: list[tuple[Path, str]] = []
    for slug in slugs:
        if slug in FRAGMENTS:
            fragment_name, _ = FRAGMENTS[slug]
            jobs.append((SIM / slug / "testbench" / fragment_name, build(slug)))
        if slug in MATCHED_BENCHES:
            directory, variant = MATCHED_BENCHES[slug]
            fragment_name, _ = FRAGMENTS[variant]
            _, cells = FRAGMENTS[slug]
            jobs.append((
                SIM / slug / directory / fragment_name,
                _assemble(slug, (fragment_name, cells), NETLIST_DIR, "design/netlist", directory),
            ))
        if slug in POSTLAYOUT_FRAGMENTS:
            fragment_name, _ = POSTLAYOUT_FRAGMENTS[slug]
            jobs.append(
                (SIM / slug / "testbench-postlayout" / fragment_name, build_postlayout(slug))
            )

    failures = 0
    for path, text in jobs:
        rel = path.relative_to(REPO_ROOT)
        if args.check:
            if not path.is_file():
                print(f"FAIL {rel}: missing", file=sys.stderr)
                failures += 1
            elif path.read_text() != text:
                print(
                    f"FAIL {rel}: stale -- re-run 'python3 sim/build_tb.py' "
                    "(the stimulus or the exported DUT netlist changed)",
                    file=sys.stderr,
                )
                failures += 1
            else:
                print(f"OK   {rel}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            print(f"wrote {rel}")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
