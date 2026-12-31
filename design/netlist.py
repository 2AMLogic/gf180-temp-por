#!/usr/bin/env python3
"""Export ngspice netlists from the xschem sources in ``design/``.

    python3 design/netlist.py            # regenerate design/netlist/*.spice
    python3 design/netlist.py --check    # verify committed netlists are current
    python3 design/netlist.py --cell bias_core

Every ``design/*.sch`` cell is netlisted **as a ``.subckt``** (never as a flat
deck) into ``design/netlist/<cell>.spice``:

* a top cell's file (``temp_por_top.spice``, ``por_top.spice``) carries its
  whole hierarchy -- the top cell plus every sub-circuit definition it
  instantiates.
* each sub-circuit also gets its own single-``.subckt`` file, so a testbench can
  target one half of the block without dragging in the rest.

The export is deterministic: absolute paths that xschem records in ``sch_path``
/ ``sym_path`` comments are rewritten repo-relative, so the same sources produce
byte-identical netlists on any machine. ``--check`` re-runs the export into a
temporary directory and diffs it against what is committed; it fails if the
committed netlists are stale, if the export is not reproducible, or if a
pinout/port-order invariant is broken.

PDK discovery is delegated to ``sim/harness/pdk.py`` so the repo has exactly one
implementation of "where is gf180mcu".
"""

from __future__ import annotations

import argparse
import difflib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

DESIGN_DIR = Path(__file__).resolve().parent
REPO_ROOT = DESIGN_DIR.parent
NETLIST_DIR = DESIGN_DIR / "netlist"
XSCHEMRC = DESIGN_DIR / "xschemrc"

sys.path.insert(0, str(REPO_ROOT / "sim"))
from harness.pdk import PdkNotFound, find_pdk  # noqa: E402

sys.path.insert(0, str(REPO_ROOT / "layout"))
# needs REPO_ROOT/layout on sys.path
from lvs_reference import ReferenceError as _LvsReferenceError  # noqa: E402
from lvs_reference import subckt_body as _subckt_body  # noqa: E402
from lvs_reference import subckt_ports as _subckt_ports  # noqa: E402

TOP_CELL = "temp_por_top"

# The ratified top-level pinout, in netlist port order. Sourced from the
# decision records; changing it here is not enough -- change the DR first.
#   VDD, VSS  DR-001 (3.3 V core-flavor supply pair)
#   PTAT/CTAT DR-002 (analog-only wave 1, both pads)
#   RESETn    DR-004 (active-low, push-pull)
# DR-003 is the reason there is nothing else: fixed >=1 ms pulse, no config pins.
RATIFIED_TOP_PORTS = ["VDD", "VSS", "PTAT", "CTAT", "RESETn"]

# The reset-only variant (DR-035): the same always-on cells without temp_core,
# so no PTAT or CTAT port. Unlike TOP_CELL, which must instance every
# sub-circuit in design/, it names its cells: one of each, and no others.
RESET_TOP_CELL = "por_top"
RESET_TOP_PORTS = ["VDD", "VSS", "RESETn"]
RESET_TOP_CELLS = ["bias_core", "por_comparator", "por_output_chain"]

#: top cell -> (its port list, the decision records that fix it)
TOP_PINOUTS = {
    TOP_CELL: (
        RATIFIED_TOP_PORTS,
        "DR-001 supply pair, DR-002 PTAT/CTAT, DR-003 no config pins, DR-004 RESETn",
    ),
    RESET_TOP_CELL: (
        RESET_TOP_PORTS,
        "DR-035 three-pad variant; DR-001 supply pair, DR-004 RESETn",
    ),
}

SYM_PIN_RE = re.compile(r"^B\s+\d+\s+\S+\s+\S+\s+\S+\s+\S+\s*\{(.*)\}\s*$")
SCH_PIN_RE = re.compile(r"^C\s+\{devices/(i|o|io)pin\.sym\}\s+.*?\{(.*)\}\s*$")


class ExportError(RuntimeError):
    pass


def cells() -> list[str]:
    """All cells in design/, top levels first then sub-circuits alphabetically."""
    names = sorted(p.stem for p in DESIGN_DIR.glob("*.sch"))
    for top in TOP_PINOUTS:
        if top not in names:
            raise ExportError(f"{DESIGN_DIR}/{top}.sch is missing")
    return list(TOP_PINOUTS) + [n for n in names if n not in TOP_PINOUTS]


def xschem_env() -> dict[str, str]:
    """Environment for xschem: the PDK the sim harness would use."""
    pdk = find_pdk()
    env = dict(os.environ)
    env["PDK_ROOT"] = str(pdk.path.parent)
    env["PDK"] = pdk.variant
    env["GF180_PDK_PATH"] = str(pdk.path)
    # Keep batch runs off the user's ~/.xschem state.
    env.setdefault("XSCHEM_USER_LIBRARY_PATH", str(DESIGN_DIR))
    return env


def normalize(text: str) -> str:
    """Make xschem output machine-independent (and therefore diffable)."""
    text = text.replace(str(REPO_ROOT) + os.sep, "")
    # Trailing whitespace is not load bearing and varies with symbol text.
    text = "\n".join(line.rstrip() for line in text.splitlines())
    return text.rstrip("\n") + "\n"


def export_cell(cell: str, outdir: Path, env: dict[str, str]) -> str:
    """Run ``klt netlist`` on one cell and return its normalized netlist."""
    sch = DESIGN_DIR / f"{cell}.sch"
    if not sch.is_file():
        raise ExportError(f"no such cell: {sch}")
    produced = outdir / f"{cell}.spice"
    # `klt netlist` owns the xschem invocation: forced headless flags, a
    # wall-clock bound, and success judged by a freshly written output file.
    cmd = [
        "klt", "netlist", str(sch),
        "-o", str(produced),
        "--rcfile", str(XSCHEMRC),
    ]
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise ExportError(
            "`klt` not found on PATH; install klayout-tools "
            "(pip install klayout-tools) -- it owns the xschem invocation"
        ) from exc
    if proc.returncode != 0 or not produced.is_file():
        raise ExportError(
            f"klt netlist failed for {cell} (exit {proc.returncode})\n"
            f"--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}"
        )
    text = normalize(produced.read_text())
    header = (
        f"* {cell} -- generated by design/netlist.py from design/{cell}.sch\n"
        f"* Do not edit: edit the schematic and re-run the export.\n"
    )
    return header + text


def symbol_pins(cell: str) -> list[str] | None:
    """Pin names, in order, from design/<cell>.sym (None if there is no symbol)."""
    sym = DESIGN_DIR / f"{cell}.sym"
    if not sym.is_file():
        return None
    pins: list[str] = []
    for line in sym.read_text().splitlines():
        match = SYM_PIN_RE.match(line)
        if not match:
            continue
        attrs = match.group(1)
        name = re.search(r"\bname=(\S+)", attrs)
        if name:
            pins.append(name.group(1))
    return pins


def schematic_ports(cell: str) -> list[str]:
    """Port names, in order, from the ipin/opin/iopin instances in <cell>.sch."""
    ports: list[str] = []
    for line in (DESIGN_DIR / f"{cell}.sch").read_text().splitlines():
        match = SCH_PIN_RE.match(line)
        if not match:
            continue
        lab = re.search(r"\blab=(\S+)", match.group(2))
        if lab:
            ports.append(lab.group(1))
    return ports


def subckt_ports(netlist: str, cell: str) -> list[str]:
    """The formal port list of ``.subckt <cell> ...`` in ``netlist``.

    Thin adapter over ``layout/lvs_reference.py``'s ``subckt_ports`` -- the one
    shared parser for this SPICE primitive, which already handles ``+``
    continuations and comment-stripping that a from-scratch regex here would
    not (see the module docstring of ``layout/lvs_reference.py``). Only the
    exception type is translated, so callers keep seeing this module's own
    ``ExportError``.
    """
    try:
        return _subckt_ports(netlist, cell)
    except _LvsReferenceError as exc:
        raise ExportError(f".subckt {cell} not found in its own netlist") from exc


def instance_lines(netlist: str, cell: str | None = None, top: str = TOP_CELL) -> list[list[str]]:
    """Instance lines inside the ``.subckt <top>`` block, optionally filtered by cell.

    Sits on the same shared parser as :func:`subckt_ports` above --
    ``layout/lvs_reference.py``'s ``subckt_body`` -- so the scan is scoped to
    ``.subckt <top>`` (an ``X`` card inside some other ``.subckt``
    definition in the same file cannot satisfy the instantiation invariant),
    ``+`` continuations are already joined, and ``key=value`` instance
    parameters are stripped: every returned row is ``[instance, *nets, cell]``.
    """
    try:
        body = _subckt_body(netlist, top)
    except _LvsReferenceError as exc:
        raise ExportError(f".subckt {top} not found in its own netlist") from exc
    found: list[list[str]] = []
    for line in body:
        tokens = line.split()
        if len(tokens) < 2 or not tokens[0].lower().startswith("x"):
            continue
        positional = [t for t in tokens[1:] if "=" not in t]
        if positional and (cell is None or positional[-1] == cell):
            found.append([tokens[0], *positional])
    return found


def check_invariants(netlists: dict[str, str]) -> list[str]:
    """Pinout / port-order invariants. Returns a list of failure messages."""
    failures: list[str] = []

    # A dict without a top can only come from a caller that built it by hand:
    # cells() refuses to export when any top's schematic is missing.
    tops = [TOP_CELL] + [t for t in TOP_PINOUTS if t != TOP_CELL and t in netlists]
    for top in tops:
        expected, records = TOP_PINOUTS[top]
        top_ports = subckt_ports(netlists[top], top)
        if top_ports != expected:
            failures.append(
                f"{top}: top-level pinout drifted from the ratified interface:\n"
                f"    expected: {expected}\n"
                f"    netlist:  {top_ports}\n"
                f"  ({records})"
            )

    for cell, netlist in netlists.items():
        ports = subckt_ports(netlist, cell)
        pins = symbol_pins(cell)
        if pins is None:
            failures.append(f"{cell}: no design/{cell}.sym -- cell is not instantiable")
            continue
        # xschem takes the .subckt port list from the *symbol* when one exists,
        # so a symbol whose pins have drifted from the schematic's own pins
        # silently drops or renames a port on every instantiation. Compare the
        # two sources directly rather than trusting the netlist alone.
        sch_pins = schematic_ports(cell)
        if pins != sch_pins:
            failures.append(
                f"{cell}: symbol pins and schematic ports disagree.\n"
                f"    {cell}.sym:  {pins}\n"
                f"    {cell}.sch:  {sch_pins}\n"
                f"  xschem netlists the ports from the symbol, so this silently\n"
                f"  miswires or drops a port on every instantiation of the cell."
            )
        if pins != ports:
            failures.append(
                f"{cell}: symbol pin order does not match the exported .subckt.\n"
                f"    {cell}.sym:  {pins}\n"
                f"    .subckt:    {ports}"
            )

    for top in tops:
        # temp_por_top must instance every sub-circuit in design/, so a cell
        # nobody uses fails here. por_top must instance exactly its own list.
        required = (
            RESET_TOP_CELLS
            if top == RESET_TOP_CELL
            else [c for c in netlists if c not in TOP_PINOUTS]
        )
        if top == RESET_TOP_CELL:
            for card in _subckt_body(netlists[top], top):
                name = card.split()[0]
                if name[0].isalpha() and name[0].lower() != "x":
                    failures.append(f"{top}: unexpected primitive device {name}")
        by_cell: dict[str, list[list[str]]] = {}
        for row in instance_lines(netlists[top], top=top):
            by_cell.setdefault(row[-1], []).append(row)
        for cell in required:
            instances = by_cell.get(cell, [])
            if not instances:
                failures.append(f"{cell}: not instantiated in {top}")
                continue
            if top == RESET_TOP_CELL and len(instances) != 1:
                failures.append(f"{cell}: instantiated {len(instances)} times in {top}, expected 1")
            if cell not in netlists:
                failures.append(f"{cell}: no design netlist for the instance in {top}")
                continue
            width = len(subckt_ports(netlists[cell], cell))
            for tokens in instances:
                nets = tokens[1:-1]
                if len(nets) != width:
                    failures.append(
                        f"{top}: instance {tokens[0]} of {cell} connects "
                        f"{len(nets)} nets, but {cell} has {width} ports"
                    )
        for cell in sorted(by_cell.keys() - set(required)):
            failures.append(f"{cell}: instantiated in {top}, which must not contain it")
    return failures


def run(check: bool, only: str | None, verbose: bool) -> int:
    try:
        env = xschem_env()
    except PdkNotFound as exc:
        print(f"design/netlist.py: {exc}", file=sys.stderr)
        return 2

    wanted = [only] if only else cells()
    netlists: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="gf180-netlist-") as tmp:
        outdir = Path(tmp)
        for cell in wanted:
            netlists[cell] = export_cell(cell, outdir, env)
            if verbose:
                print(f"  netlisted {cell}")

    status = 0
    if only:
        # A single-cell run cannot evaluate the cross-cell invariants.
        failures: list[str] = []
    else:
        failures = check_invariants(netlists)

    if check:
        for cell, text in netlists.items():
            committed = NETLIST_DIR / f"{cell}.spice"
            if not committed.is_file():
                failures.append(f"{committed.relative_to(REPO_ROOT)} is missing")
                continue
            have = committed.read_text()
            if have != text:
                diff = "\n".join(
                    difflib.unified_diff(
                        have.splitlines(),
                        text.splitlines(),
                        fromfile=f"committed/{cell}.spice",
                        tofile=f"regenerated/{cell}.spice",
                        lineterm="",
                    )
                )
                failures.append(
                    f"{cell}: committed netlist is stale or the export is not "
                    f"reproducible:\n{diff}"
                )
    else:
        NETLIST_DIR.mkdir(exist_ok=True)
        for cell, text in netlists.items():
            target = NETLIST_DIR / f"{cell}.spice"
            target.write_text(text)
            print(f"wrote {target.relative_to(REPO_ROOT)}")

    if failures:
        print("\nFAIL:", file=sys.stderr)
        for failure in failures:
            print(f"  - {failure}", file=sys.stderr)
        status = 1
    elif check:
        print(f"OK: {len(netlists)} netlist(s) reproduce byte-for-byte and the "
              f"pinout invariants hold.")
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export ngspice netlists from design/*.sch via xschem.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="do not write; verify the committed netlists are current and the "
             "pinout invariants hold",
    )
    parser.add_argument(
        "--cell",
        help="export a single cell (skips the cross-cell invariant checks)",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    try:
        return run(check=args.check, only=args.cell, verbose=args.verbose)
    except ExportError as exc:
        print(f"design/netlist.py: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
