"""Testbench manifests.

Testbenches follow the directory convention ratified in ``sim/README.md``:
each experiment gets ``sim/<experiment-slug>/`` and its testbench lives in
that experiment's ``testbench/`` subdirectory:

    sim/<experiment-slug>/testbench/tb.json            the manifest (this module)
    sim/<experiment-slug>/testbench/<something>.spice  a *netlist fragment*

The fragment must NOT contain ``.include`` of models, ``.lib``, ``.temp``,
``.control`` or ``.end``: the harness owns all of those so that one netlist
can be swept across the whole PVT grid without editing. The harness hands
the fragment these parameters:

    vdd_val   the supply for this PVT point (nominal, +tol or -tol)
    vdd_nom   the nominal supply, for ratio-style measurements
    temp_c    the temperature for this PVT point (also set via .temp)

plus anything in the manifest's ``params`` map.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .corners import (
    DEFAULT_CORNER_SET,
    DEFAULT_NOMINAL_SUPPLY_V,
    DEFAULT_SUPPLY_TOLERANCE,
    DEFAULT_TEMPERATURES_C,
    PvtPoint,
    build_grid,
    resolve_corners,
    supply_points,
)

MANIFEST_NAME = "tb.json"

#: Name of the per-experiment subdirectory that holds the testbench, per
#: the directory convention in ``sim/README.md``.
TESTBENCH_DIRNAME = "testbench"

FORBIDDEN_DIRECTIVES = (".control", ".endc", ".end", ".lib", ".temp", ".include")

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The one source an ``"extracted"`` record's caveat is derived from
#: (#709): ``layout/postlayout.py --check`` keeps it equal to the committed
#: extraction, and ``layout/postlayout/AUDIT.md`` is its Markdown rendering.
POSTLAYOUT_AUDIT = REPO_ROOT / "layout" / "postlayout" / "audit.json"

#: The human-readable rendering of :data:`POSTLAYOUT_AUDIT`, which the
#: derived caveat names so a reader knows where to look.
POSTLAYOUT_AUDIT_MD = "layout/postlayout/AUDIT.md"

#: ``layout/postlayout/<cell>.spice  (sha256 <64 hex>)``, in either of the
#: two spellings in use: ``sim/build_tb.py``'s generated "Sources:" block
#: and a hand-maintained fork's "Forked from" line. Matched against the
#: text flattened by :func:`flattened` first, so a digest wrapped across a
#: ``*`` continuation still matches. ``sim/tests/test_postlayout_forks.py``
#: pins every cited digest to the committed netlist with this same pattern.
POSTLAYOUT_CITATION = re.compile(
    r"layout/postlayout/(?P<cell>\S+?\.spice)[^\S\n]*\(sha256\s+(?P<digest>[0-9a-f]{64})"
)


@dataclass
class Testbench:
    directory: Path
    name: str
    netlist: Path
    description: str = ""
    claim: str = ""
    nominal_supply_v: float = DEFAULT_NOMINAL_SUPPLY_V
    supply_tolerance: float = DEFAULT_SUPPLY_TOLERANCE
    temperatures_c: tuple[float, ...] = DEFAULT_TEMPERATURES_C
    corners: tuple[str, ...] = (DEFAULT_CORNER_SET,)
    analyses: tuple[str, ...] = ("op",)
    measure: dict[str, str] = field(default_factory=dict)
    params: dict[str, str | float] = field(default_factory=dict)
    checks: dict[str, dict] = field(default_factory=dict)
    options: tuple[str, ...] = ()
    #: Monte Carlo mismatch config (issue #15), read by ``sim/run_mc.py`` /
    #: ``sim/harness/montecarlo.py``. Absent (``{}``) for every ordinary
    #: corner-sweep testbench; ``sim/run_corners.py`` never looks at this key.
    #: Shape: ``{"n": 500, "seed_base": <int>, "binding_points":
    #: [{"label": str, "corner": str, "temp_c": float, "vdd": float}, ...]}``.
    mc: dict = field(default_factory=dict)
    #: "schematic" (``design/...``) or "extracted" (post-layout,
    #: ``layout/postlayout/<cell>.spice``) -- sim/README.md's "Netlist
    #: provenance" record field (issue #86). Defaults to "schematic" so every
    #: pre-existing manifest is unaffected.
    netlist_provenance: str = "schematic"
    #: The caveat an "extracted" record carries after the provenance sentence
    #: (sim/README.md's "Netlist provenance" field): the per-cell sentence
    #: :func:`postlayout_caveat` renders from ``layout/postlayout/audit.json``
    #: for every ``layout/postlayout/<cell>.spice`` the fragment's header
    #: cites, followed by any experiment-specific addendum the manifest's own
    #: ``netlist_provenance_note`` supplies (#709). Never a hand copy of the
    #: audit. Empty for schematic-provenance testbenches.
    netlist_provenance_note: str = ""

    @property
    def experiment(self) -> str:
        """The ``<experiment-slug>`` this testbench belongs to.

        ``sim/<experiment-slug>/testbench/tb.json`` -> ``<experiment-slug>``.
        """
        return self.directory.parent.name

    @property
    def experiment_dir(self) -> Path:
        """``sim/<experiment-slug>/`` -- where records/corners/snapshots live."""
        return self.directory.parent

    @property
    def netlist_sha256(self) -> str:
        return hashlib.sha256(self.netlist.read_bytes()).hexdigest()

    @property
    def manifest_sha256(self) -> str:
        return hashlib.sha256((self.directory / MANIFEST_NAME).read_bytes()).hexdigest()

    def required_grid(self) -> list[PvtPoint]:
        """The ratified corner-grid plus the experiment's additional axes."""
        experiment_rails = supply_points(self.nominal_supply_v, self.supply_tolerance)
        return build_grid(
            resolve_corners([DEFAULT_CORNER_SET, *self.corners]),
            sorted(set(DEFAULT_TEMPERATURES_C).union(self.temperatures_c)),
            sorted(set(supply_points()).union(experiment_rails)),
        )

    def provenance(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "claim": self.claim,
            "experiment": self.experiment,
            "directory": self.directory.name,
            "netlist": self.netlist.name,
            "netlist_sha256": self.netlist_sha256,
            "manifest_sha256": self.manifest_sha256,
            "nominal_supply_v": self.nominal_supply_v,
            "supply_tolerance": self.supply_tolerance,
            "netlist_provenance": self.netlist_provenance,
            "netlist_provenance_note": self.netlist_provenance_note,
        }


def inclusive_max(check: dict) -> float | None:
    """Translate a strict ceiling into the equivalent inclusive binary64 bound."""
    high = check.get("max")
    if check.get("exclusive_max", False):
        if type(high) not in (int, float) or not math.isfinite(high):
            raise ValueError("exclusive_max requires a finite numeric max")
        return math.nextafter(high, -math.inf)
    return high


def _require(manifest: dict, key: str, path: Path):
    if key not in manifest:
        raise ValueError(f"{path}: missing required key {key!r}")
    return manifest[key]


def _join_continuations(text: str) -> str:
    """``text`` with ``*`` comment continuations joined onto one line."""
    return re.sub(r"\n\*\s*", " ", text)


def flattened(path: Path) -> str:
    """``path``'s text with ``*`` comment continuations joined onto one line."""
    return _join_continuations(path.read_text())


def cited_postlayout_sources(text: str) -> dict[str, str]:
    """Extracted cell names and SHA-256 digests in first-citation order.

    Each ``layout/postlayout/<cell>.spice (sha256 <64 hex>)`` citation
    contributes ``<cell>``; a plain mention of the path without a digest
    (``see layout/postlayout/AUDIT.md``, "if ... is regenerated") is not a
    citation and contributes nothing.
    """
    sources: dict[str, str] = {}
    for match in POSTLAYOUT_CITATION.finditer(_join_continuations(text)):
        cell = match.group("cell")[: -len(".spice")]
        digest = match.group("digest")
        if sources.setdefault(cell, digest) != digest:
            raise ValueError(f"conflicting sha256 citations for {cell}.spice")
    return sources


def cited_postlayout_cells(text: str) -> list[str]:
    """The cells a fragment cites for its audit caveat."""
    return list(cited_postlayout_sources(text))


def _cell_caveat(entry: dict) -> str:
    """One cell's caveat, from its ``audit.json`` entry.

    Mirrors the figures ``layout/postlayout/AUDIT.md`` tabulates for the
    same entry (its device/coverage table, tie list and substitution table)
    so the two can never disagree: both are read off the same record.
    """
    stats = entry["coverage"]
    ideal_units = sum(item["units"] for item in entry["ideal_devices"])
    clauses = [f"{entry['cell']} -- {entry['device_total']} drawn devices, {ideal_units} ideal"]
    for item in entry["ideal_devices"]:
        where = (
            f"instance {item['instance']}'s {item['name']}" if item["instance"] else item["name"]
        )
        units = "" if item["units"] == 1 else f" x{item['units']}"
        clauses.append(
            f"{where} ({item['model']}{units}) is {item['why']}, so it is spliced in "
            "ideal and any claim that rests on it is a schematic claim, not a "
            "post-layout one"
        )
    coverage = (
        f"parasitic R/C on {stats['nets_with_parasitics']}/{stats['nets_total']} nets "
        f"across {entry['parasitic_cards']} cards "
        f"(ΣR {stats['total_resistance_ohm']:.0f} Ω, "
        f"ΣC {stats['total_capacitance_ff']:.1f} fF, of which "
        f"{stats['coupling_capacitance_ff']:.3f} fF is net-to-net coupling)"
    )
    without = stats["nets_total"] - stats["nets_with_parasitics"]
    if without == 1:
        coverage += ", the 1 without is a net with no drawn interconnect of its own"
    elif without:
        coverage += (
            f", the {without} without are nets with no drawn interconnect of "
            "their own"
        )
    clauses.append(coverage)
    ties = entry["ties"]
    if ties:
        clauses.append(
            f"{len(ties)} body/well/plate ties ("
            + ", ".join(f"{net}->{tied}" for net, tied in sorted(ties.items()))
            + ") tied where the SCHEMATIC puts them rather than where the "
            "extraction found them, because the extraction deck's connectivity "
            "stack does not reach them"
        )
    for item in entry["substitutions"]:
        clauses.append(
            f"{item['count']} {item['extracted_as']} emitted as {item['emitted_as']} "
            f"({item['why']})"
        )
    clauses.append(f"extracted with klt {entry['provenance']['klt_version']}")
    return "; ".join(clauses) + "."


def postlayout_caveat(cells: list[str], audit_path: Path | None = None) -> str:
    """The caveat ``cells``' extracted netlists carry, rendered from the audit.

    ``audit_path`` defaults to :data:`POSTLAYOUT_AUDIT`,
    ``layout/postlayout/audit.json``: the one CI-enforced record of every
    extracted cell's devices, parasitic coverage, ties, deck substitutions
    and ``klt`` version (#709). Deriving the caveat from it is what keeps a
    record's **Netlist provenance** line true -- every one of the 21
    hand-written copies it replaced had drifted from the extraction.

    Fails closed: an unreadable audit, or one without an entry for a cited
    cell, raises ``ValueError`` rather than rendering a caveat that omits
    or misstates a cell the netlist actually inlines.
    """
    if audit_path is None:
        audit_path = POSTLAYOUT_AUDIT
    try:
        audit = json.loads(Path(audit_path).read_text())
    except (OSError, ValueError) as error:
        raise ValueError(
            f"{audit_path} could not be read ({error}) -- an 'extracted' record's "
            "caveat is derived from it, so refusing to load without it"
        ) from error
    if not isinstance(audit, dict) or not isinstance(audit.get("cells"), list):
        raise ValueError(
            f"{audit_path} is malformed (expected a JSON object with a 'cells' list) -- "
            "an 'extracted' record's caveat is derived from it, so refusing to load without it"
        )
    by_cell = {
        entry.get("cell"): entry
        for entry in audit["cells"]
        if isinstance(entry, dict)
    }
    missing = [cell for cell in cells if cell not in by_cell]
    if missing:
        raise ValueError(
            f"{audit_path} has no entry for {', '.join(missing)}, which the "
            "fragment cites -- its caveat cannot be derived (regenerate the "
            "audit with `python3 layout/postlayout.py` if the cell is new)"
        )
    return f"Per {POSTLAYOUT_AUDIT_MD}: " + " ".join(
        _cell_caveat(by_cell[cell]) for cell in cells
    )


def load(directory: str | Path) -> Testbench:
    """Load a testbench manifest into a :class:`Testbench`.

    Accepts the experiment directory (``sim/<slug>/``), its ``testbench/``
    subdirectory, or the ``tb.json`` path itself.
    """
    path = Path(directory)
    # A shared tb.json describes the DUT in the directory the caller selected.
    # Resolving the file first would switch experiments for a symlinked manifest.
    if path.is_file():
        manifest = path if path.name == MANIFEST_NAME else path.resolve()
        if manifest.name == MANIFEST_NAME:
            path = manifest.parent
    directory = path.resolve()
    if (directory / TESTBENCH_DIRNAME / MANIFEST_NAME).is_file():
        directory = directory / TESTBENCH_DIRNAME
    manifest_path = directory / MANIFEST_NAME
    if not manifest_path.is_file():
        raise FileNotFoundError(f"no {MANIFEST_NAME} in {directory}")

    manifest = json.loads(manifest_path.read_text())

    netlist = directory / _require(manifest, "netlist", manifest_path)
    if not netlist.is_file():
        raise FileNotFoundError(f"{manifest_path}: netlist {netlist} does not exist")

    measure = dict(_require(manifest, "measure", manifest_path))
    if not measure:
        raise ValueError(f"{manifest_path}: 'measure' must define at least one measurement")
    for key in measure:
        if not key.replace("_", "").isalnum():
            raise ValueError(
                f"{manifest_path}: measurement name {key!r} must be alphanumeric/underscore "
                "(it becomes an ngspice vector name)"
            )

    tb = Testbench(
        directory=directory,
        name=manifest.get("name", directory.parent.name),
        netlist=netlist,
        description=manifest.get("description", ""),
        claim=manifest.get("claim", ""),
        nominal_supply_v=float(manifest.get("nominal_supply_v", DEFAULT_NOMINAL_SUPPLY_V)),
        supply_tolerance=float(manifest.get("supply_tolerance", DEFAULT_SUPPLY_TOLERANCE)),
        temperatures_c=tuple(
            float(t) for t in manifest.get("temperatures_c", DEFAULT_TEMPERATURES_C)
        ),
        corners=tuple(manifest.get("corners", (DEFAULT_CORNER_SET,))),
        analyses=tuple(manifest.get("analyses", ("op",))),
        measure=measure,
        params={k: v for k, v in manifest.get("params", {}).items()},
        checks=dict(manifest.get("checks", {})),
        options=tuple(manifest.get("options", ())),
        mc=dict(manifest.get("mc", {})),
        netlist_provenance=manifest.get("netlist_provenance", "schematic"),
    )
    if tb.netlist_provenance not in ("schematic", "extracted"):
        raise ValueError(
            f"{manifest_path}: netlist_provenance must be 'schematic' or 'extracted', "
            f"got {tb.netlist_provenance!r}"
        )
    if tb.netlist_provenance == "extracted":
        # The caveat is derived from audit.json for the cells the fragment
        # cites (#709); the manifest's own note is only an experiment-specific
        # addendum after it. A fragment that cites no cell (an out-of-tree
        # fixture) must still say something -- fail closed rather than render
        # a bare 'extracted' provenance line.
        addendum = manifest.get("netlist_provenance_note", "")
        cited = cited_postlayout_cells(netlist.read_text())
        caveat = postlayout_caveat(cited) if cited else ""
        if not (caveat or addendum):
            raise ValueError(
                f"{manifest_path}: netlist_provenance 'extracted' requires a non-empty "
                "'netlist_provenance_note' -- sim/README.md requires an extracted record "
                "to carry the caveat its netlist's own header carries "
                f"(see {POSTLAYOUT_AUDIT_MD}), and this fragment cites no "
                "layout/postlayout/<cell>.spice (sha256 ...) to derive it from"
            )
        tb.netlist_provenance_note = " ".join(part for part in (caveat, addendum) if part)
    validate_netlist(tb)
    return tb


def validate_netlist(tb: Testbench) -> None:
    """Reject fragments that try to own what the harness owns.

    Catching this here is much friendlier than debugging a duplicated
    ``.end`` or a hardcoded ``.temp 27`` that silently pins every corner to
    room temperature.
    """
    problems: list[str] = []
    for lineno, raw in enumerate(tb.netlist.read_text().splitlines(), start=1):
        line = raw.strip().lower()
        if not line.startswith("."):
            continue
        directive = line.split()[0]
        if directive in FORBIDDEN_DIRECTIVES:
            problems.append(f"  line {lineno}: {raw.strip()}")
    if problems:
        raise ValueError(
            f"{tb.netlist}: netlist fragments must not contain "
            f"{', '.join(FORBIDDEN_DIRECTIVES)} -- the harness supplies the models, "
            "corner libs, temperature and control block:\n" + "\n".join(problems)
        )


def discover(root: str | Path) -> list[Path]:
    """Every experiment directory under ``root`` that owns a testbench.

    Looks for ``<root>/<experiment-slug>/testbench/tb.json`` and returns the
    ``<experiment-slug>`` directories, sorted.
    """
    root = Path(root)
    return sorted(
        p.parent.parent for p in root.glob(f"*/{TESTBENCH_DIRNAME}/{MANIFEST_NAME}")
    )
