#!/usr/bin/env python3
"""Schematic-vs-extracted delta for a post-layout corner-sweep re-run (#83).

    python3 sim/postlayout_delta.py <experiment-slug> <extracted-record-id> \
        --against <schematic-record-id> [--high-z NET,NET,...] \
        [--from-records] [--revision N] [--write]

WHY THIS EXISTS

``sim/README.md`` says a post-layout extracted re-run carries "a
schematic-vs-extracted delta summary" against the schematic-level record it
supersedes. The corner runner cannot produce that: it writes one record from
one run and never reads a second record. And the append-only rule forbids
going back and editing the delta into either record afterwards.

So the delta is a **derived record**, the idiom ``sim/README.md`` already
ratifies for ``analyze_derived.py`` / ``analyze_breakdown.py``: it cites its
two source records and makes no measurement of its own. A revision supersedes
only the previous delta. Complete points come from the raw logs by default.
Verified partial readings live in the records' per-corner tables even when
no log was published. Use --from-records to read both tables without fetching
logs. Rounded readings at a limit cannot be regraded in this mode.

WHAT IT COMPUTES

1. **Parasitic loading on the high-impedance nodes.** Issue #18's acceptance
   criteria ask for this explicitly. Verify the testbench fragment against
   the extracted record's SHA-256, then each DUT netlist against the digest
   in that fragment. This works for generated and hand-forked benches alike.
   Unverifiable inputs stop the comparison before it writes a record.
   ``layout/postlayout.py`` models each net's interconnect as one resistive
   **star** -- the net's own name is the hub, each device terminal on it
   is a ``<net>__t<k>`` node, and
   the net's single lumped series resistance is split across the arms joining
   them, with the net's lumped C on the hub -- so per-net ΣC and ΣR are
   directly recoverable, and the loading a named high-impedance node actually
   sees is its own row of that table. ``--high-z`` names the nodes
   to call out (they are a property of the *design* -- e.g.
   ``design/temp_core.md``'s ``PTAT`` at R_src ≈ 516 kΩ -- not of the
   extraction, so the tool is told rather than guessing).

2. **Per-measurement delta.** Both records' grids, joined on corner-id: the
   schematic and extracted min/max/mean of every shared measurement, and the
   single worst per-corner delta with the corner it happened at.

3. **The regression verdict.** Each measurement's checks (from the
   experiment's own ``tb.json``) are evaluated against BOTH records' points
   using the harness's own ``report.evaluate_checks`` -- not a
   re-implementation of it -- and classified:

   | transition | meaning |
   |---|---|
   | `ok -> ok` | no regression |
   | `ok -> MISS` | **REGRESSION**: passes on the schematic, fails post-layout |
   | `MISS -> MISS` | a miss the schematic-level record already carried |
   | `MISS -> ok` | improvement (report it; do not celebrate it) |

   A known violation is a MISS even on a partial grid. Otherwise a missing
   reading makes that side incomplete. Exit 1 for a regression, 2 for
   incomplete check coverage or an input error, 0 otherwise.

   ``ok -> MISS`` is the row that matters: per CLAUDE.md the spec is not
   relaxed to make it pass, so it routes back to the owning design issue.

This is generic across experiments on purpose. #83 runs it on the
temp-sensing domain; #87's POR-domain re-runs need the identical comparison,
and neither should own a private copy of it.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path
from typing import NamedTuple

SIM_DIR = Path(__file__).resolve().parent
REPO_ROOT = SIM_DIR.parent

sys.path.insert(0, str(SIM_DIR))

from build_tb import FRAGMENTS, POSTLAYOUT_FRAGMENTS  # noqa: E402
from harness import evidence_store, report  # noqa: E402
from harness.cliutil import add_author_arg, fmt, now_iso, write_derived_record  # noqa: E402
from harness.corners import CORNERS, PvtPoint, parse_corner_id  # noqa: E402
from harness.runner import (  # noqa: E402
    PointResult,
    load_points,
    raw_logs_for,
)
from harness.testbench import TESTBENCH_DIRNAME, cited_postlayout_sources  # noqa: E402
from harness.testbench import load as load_testbench  # noqa: E402

#: Where ``sim/build_tb.py`` writes a post-layout fragment and where its
#: hand-authored manifest lives (issues #86/#84): a sibling of ``testbench/``,
#: never ``testbench/`` itself.
POSTLAYOUT_TESTBENCH_DIRNAME = f"{TESTBENCH_DIRNAME}-postlayout"

#: ``layout/postlayout.py``'s star-model terminal-node suffix. A net ``N`` that
#: carries drawn interconnect becomes a hub node ``N`` plus one ``N__t<k>``
#: node per device terminal on it; see that module's ``TERMINAL_SUFFIX`` and
#: ``layout/postlayout/AUDIT.md`` -> "The parasitic model".
TERMINAL_RE = re.compile(r"^(?P<net>.+)__t\d+$")

#: ``klt``'s own name prefix for a net-to-net coupling capacitor, passed
#: through verbatim by ``layout/postlayout.py``. It is the only thing that
#: separates a coupling card from a net's own ground capacitance card, which
#: have the identical shape -- so :func:`parasitics_by_net`'s own totals are
#: asserted against ``layout/postlayout/audit.json``'s in
#: ``sim/tests/test_postlayout_delta.py``: if klt ever renames these, that test
#: fails rather than the attribution quietly moving.
COUPLING_PREFIX = "CCC"

#: ``klt``'s 1 Tohm substrate DC tie (``Rvsubs_dctie <ground> 0 1e+12``). Not
#: interconnect on any net -- it exists only to give the substrate node a DC
#: path -- and large enough to swamp a cell's whole ΣR if it were summed in.
DCTIE_SUFFIX = "_DCTIE"

_R_CARD = re.compile(r"^(R\S*)\s+(\S+)\s+(\S+)\s+(\S+)\s*$", re.IGNORECASE)
_C_CARD = re.compile(r"^(C\S*)\s+(\S+)\s+(\S+)\s+(\S+)\s*$", re.IGNORECASE)


class ParasiticCardError(Exception):
    """A parasitic card whose shape this reader does not recognise.

    Never downgraded to a skip. The failure this exists to prevent is a model
    change upstream (#314 moved ``layout/postlayout.py`` from a dangling
    ``<net>__par`` leg to a per-net star) silently re-attributing a cell's whole
    capacitance to its ground rail while every number still looked plausible.
    """


def _number(token: str) -> float | None:
    """SPICE value token -> float, or None if it is not a bare number."""
    try:
        return float(token)
    except ValueError:
        return None


# --------------------------------------------------------------------------
# 1. parasitic loading, read out of the extracted netlist
# --------------------------------------------------------------------------


class ParasiticCard(NamedTuple):
    """One parasitic card of a post-layout netlist, and whose load it is."""

    line: str                 # the raw line, unmodified
    kind: str                 # resistance | capacitance | coupling | substrate_tie
    nets: tuple[str, ...]     # the schematic net(s) it loads; () for the tie
    value: float              # ohms or farads


def parasitic_cards(netlist: Path | bytes) -> list[ParasiticCard]:
    """Every parasitic card of ``netlist``, attributed to its net(s).

    The one parser for ``layout/postlayout.py``'s emitted parasitic network, so
    a consumer that *sums* a net's load (:func:`parasitics_by_net`) and one that
    *suppresses* it (``run_net_attribution.py``'s ``short_nets``) can never
    disagree about which cards are that net's. Four shapes, all of them klt's
    own naming passed through unchanged:

    ======================================  ====================================
    ``R<net>_t<k> <net>__t<k> <net> <ohms>``  one arm of the net's star
    ``C<net> <net> <ground> <farads>``        the net's lumped ground C
    ``Ccc__<a>__<b> <a> <b> <farads>``        net-to-net coupling: loads both
    ``R<subs>_dctie <ground> 0 1e+12``        the substrate DC tie: loads none
    ======================================  ====================================

    Raises :class:`ParasiticCardError` on anything else rather than skipping it.
    """
    cards: list[ParasiticCard] = []
    text = netlist.decode() if isinstance(netlist, bytes) else netlist.read_text()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("*", ".")):
            continue
        for pattern, kind in ((_R_CARD, "resistance"), (_C_CARD, "capacitance")):
            match = pattern.match(line)
            if not match:
                continue
            name, a, b, token = match.groups()
            value = _number(token)
            if value is None:
                # Not a parasitic: a device card whose third field happens to
                # be a node (the emitted devices are all X cards, so this is
                # only reachable for a hand-edited fragment).
                break
            if kind == "resistance" and name.upper().endswith(DCTIE_SUFFIX):
                cards.append(ParasiticCard(raw, "substrate_tie", (), value))
                break
            if kind == "resistance":
                # Both nodes are the same net: one is the hub, the other its
                # own terminal node.
                hub = _star_hub(name, a, b)
                cards.append(ParasiticCard(raw, "resistance", (hub,), value))
                break
            if name.upper().startswith(COUPLING_PREFIX):
                cards.append(ParasiticCard(raw, "coupling", (a, b), value))
                break
            # The net's own lumped capacitance; the far node is the ground it
            # returns to, which is not this net's load.
            cards.append(ParasiticCard(raw, "capacitance", (a,), value))
            break
    return cards


def _star_hub(name: str, a: str, b: str) -> str:
    """The net a star arm belongs to: the hub of ``<net>`` / ``<net>__t<k>``."""
    for terminal, hub in ((a, b), (b, a)):
        match = TERMINAL_RE.match(terminal)
        if match and match.group("net") == hub:
            return hub
    raise ParasiticCardError(
        f"{name}: {a!r} and {b!r} are not a star terminal and its own hub, so "
        "this resistor cannot be attributed to one net -- the parasitic model "
        "layout/postlayout.py emits has changed shape"
    )


def parasitics_by_net(netlist: Path | bytes) -> dict[str, dict[str, float]]:
    """Per-net interconnect ΣR / ΣC from an extracted netlist.

    Keyed on the *schematic* net name, because that is the name the design
    documents and the measure expressions use. Per net:

    * ``r_ohm`` -- its star's arms. Summing them gives the net's one lumped
      series resistance, which is the quantity klt reports per net.
    * ``c_f`` -- its own lumped capacitance to ground. Summing over nets
      reproduces the extraction's ``total_capacitance_ff`` exactly.
    * ``c_coupling_f`` -- coupling capacitance to *other* nets. A coupling
      capacitor loads both of its nets, so it is counted on each: summing over
      nets gives twice the extraction's ``total_coupling_capacitance_ff``.

    The substrate DC tie is excluded from ``r_ohm``: it is a 1 Tohm leak giving
    the substrate node a DC path, not interconnect on any net.
    """
    nets: dict[str, dict[str, float]] = {}

    def bucket(name: str) -> dict[str, float]:
        return nets.setdefault(
            name, {"r_ohm": 0.0, "c_f": 0.0, "c_coupling_f": 0.0}
        )

    key = {
        "resistance": "r_ohm",
        "capacitance": "c_f",
        "coupling": "c_coupling_f",
    }
    for card in parasitic_cards(netlist):
        if card.kind == "substrate_tie":
            continue
        for net in card.nets:
            bucket(net)[key[card.kind]] += card.value
    return nets


# --------------------------------------------------------------------------
# 2/3. the two records, joined and re-checked
# --------------------------------------------------------------------------


class Record(NamedTuple):
    path: Path
    text: str
    fragment: Path
    build: str


def read_record(experiment_dir: Path, record_id: str, role: str) -> Record:
    """Check the role and build on the simulation itself before reading any logs."""
    if Path(record_id).name != record_id:
        raise ValueError(f"invalid record id {record_id!r}")
    path = experiment_dir / report.RECORDS_DIR / f"{record_id}.md"
    text = path.read_text()
    provenance = re.search(
        r"^- \*\*Netlist provenance\*\*: (\w+) \(`([^`\n]+)`\)", text, re.MULTILINE
    )
    if not provenance or provenance[1] != role:
        raise ValueError(f"{path}: expected {role} netlist provenance")
    fragment = Path(provenance[2])
    if fragment.parts[:2] != ("sim", experiment_dir.name) or ".." in fragment.parts:
        raise ValueError(f"{path}: testbench {fragment} belongs to a different experiment")
    build = re.search(r"^- PDK: \S+ @ open_pdks `([0-9a-f]{40})`", text, re.MULTILINE)
    if not build:
        raise ValueError(f"{path}: missing open_pdks build")
    return Record(path, text, fragment, build[1])


def recorded_parasitics(record: Record) -> tuple[dict[str, dict[str, float]], dict[Path, str]]:
    """Read only the DUT bytes cited by the measured testbench fragment."""
    expected = re.search(
        r"^- Testbench netlist sha256: `([0-9a-f]{64})`$", record.text, re.MULTILINE
    )
    if not expected:
        raise ValueError(f"{record.path}: missing testbench sha256")
    fragment = report.recorded_bytes(REPO_ROOT, record.text, record.fragment, expected[1])
    if fragment is None:
        raise ValueError(f"{record.path}: cannot verify {record.fragment} sha256 {expected[1]}")
    cited = cited_postlayout_sources(fragment.decode())
    if not cited:
        raise ValueError(f"{record.path}: fragment lacks an extracted DUT sha256")

    bodies = []
    sources = {record.fragment: expected[1]}
    for cell, digest in cited.items():
        relative = Path("layout/postlayout") / f"{cell}.spice"
        data = report.recorded_bytes(REPO_ROOT, record.text, relative, digest)
        if data is None:
            raise ValueError(f"{record.path}: cannot verify {relative} sha256 {digest}")
        bodies.append(data)
        sources[relative] = digest
    netlist = b"\n".join(bodies)
    # Generated fragments append every source verbatim. The hand-forked
    # loop-break bench edits ports inside the cited subcircuit (#298).
    experiment = record.path.parent.parent.name
    if experiment in POSTLAYOUT_FRAGMENTS:
        _, cells = FRAGMENTS[experiment]
        if tuple(cited) != cells or not fragment.endswith(netlist):
            raise ValueError(f"{record.path}: inlined DUTs differ from the cited netlists")
    return parasitics_by_net(netlist), sources


class Source(NamedTuple):
    """The readings and their provenance, captured together for the delta."""

    record_id: str
    points: dict[str, dict[str, float]]
    citation: str
    build: str
    dirty: bool = False


def load_source(record: Record, checks: dict, from_records: bool) -> Source:
    """Only completed points can supply raw logs. Keep verified partial cells."""
    path, text = record.path, record.text
    experiment_dir, record_id = path.parent.parent, path.stem
    corners = experiment_dir / report.CORNERS_DIR
    rel = f"sim/{experiment_dir.name}/records/{path.name}"

    # The log alone cannot establish that the engine completed.
    points, completed, unverified = report.read_point_table(text)
    partial = len(points) - len(completed) - len(unverified)
    exact = report.POINT_PRECISION_NOTE in text.splitlines()
    logs = {}
    if from_records or not completed:
        precision = "round-trip" if exact else "rounded"
        citation = f"[`{rel}`]({path.name}) ({precision} per-corner table)"
    else:
        logs = load_points(corners, record_id)
        origin = raw_logs_for(corners, record_id)
        fetched = ", fetched from the artifact store it names" if origin.stored else ""
        citation = f"`{rel}` (raw logs `{origin.citation}`{fetched})"
    if partial or unverified:
        citation += (f". {len(completed)} complete, {partial} verified partial, "
                     f"{len(unverified)} unverified.")

    for corner, readings in points.items():
        # Some derived outputs live only in the table, even on a complete
        # row. A stray log must never fill an unverified or missing cell.
        raw = logs.get(corner, {}) if corner in completed else {}
        for name, value in readings.items():
            if name in raw:
                readings[name] = raw[name]
                continue
            # A rounded value at a nonzero bound can be on either side of it.
            # A spread also needs unrounded inputs.
            if not exact:
                check = checks.get(name, {})
                bounds = (check.get("min"), check.get("max"))
                if ("min_spread_pct" in check or "max_spread_pct" in check
                        or any(b and value == float(fmt(float(b))) for b in bounds)):
                    raise ValueError(f"{path}: need unrounded {name} at {corner} to grade this check")
    return Source(record_id, points, citation, record.build, report.DIRTY_STAMP in text)


def as_results(points: dict[str, dict[str, float]]) -> list[PointResult]:
    """Raw per-corner measurements -> the harness's own PointResult objects.

    Reconstructed from the ratified corner-id naming so the check evaluation
    below can be `report.evaluate_checks` itself rather than a second
    implementation of the same limits that could drift away from it.
    """
    results: list[PointResult] = []
    for index, (corner_id, measurements) in enumerate(sorted(points.items())):
        fields = parse_corner_id(corner_id)
        if fields is None:
            continue
        process, temp_c, supply = fields
        corner = CORNERS.get(process)
        if corner is None:
            continue
        results.append(
            PointResult(
                point=PvtPoint(corner=corner, temp_c=temp_c, vdd=float(supply), index=index),
                status="ok",
                measurements={n: v for n, v in measurements.items() if math.isfinite(v)},
            )
        )
    return results


def grade(
    results: list[PointResult], names: list[str], checks: dict, expected: int,
) -> tuple[dict, dict]:
    """Apply point limits to every reading and spread limits to complete grids."""
    summary = report.summarize(results, names)
    failures: dict[str, list[dict]] = {name: [] for name in names}
    for failure in report.evaluate_checks(checks, results, summary):
        stats = summary[failure["measurement"]]
        # A subset's spread cannot decide a grid-wide check in either direction.
        if failure["at"] == "grid" and (not expected or stats["n"] != expected):
            continue
        failures[failure["measurement"]].append(failure)
    return summary, failures


def verdict(failures: list[dict], count: int, expected: int) -> str:
    if failures:
        return "MISS"
    return "ok" if expected and count == expected else "incomplete"


def compare(
    schematic_points: dict[str, dict[str, float]],
    extracted_points: dict[str, dict[str, float]],
    checks: dict[str, dict],
    required_corners: set[str] | None = None,
) -> dict:
    schematic_results = as_results(schematic_points)
    extracted_results = as_results(extracted_points)
    schematic = {r.point.corner_id: r.measurements for r in schematic_results}
    extracted = {r.point.corner_id: r.measurements for r in extracted_results}
    names = sorted(set(checks) | {n for r in schematic_results + extracted_results
                                 for n in r.measurements})
    shared_corners = sorted(schematic.keys() & extracted.keys())
    expected = len(schematic.keys() | extracted.keys() | (required_corners or set()))
    schematic_summary, schematic_failures = grade(schematic_results, names, checks, expected)
    extracted_summary, extracted_failures = grade(extracted_results, names, checks, expected)

    rows = []
    for name in names:
        before_stats, after_stats = schematic_summary[name], extracted_summary[name]
        old = verdict(schematic_failures[name], before_stats["n"], expected)
        new = verdict(extracted_failures[name], after_stats["n"], expected)
        worst_abs, worst_at, worst_rel = None, None, None
        paired = 0
        for corner_id in shared_corners:
            before = schematic[corner_id].get(name)
            after = extracted[corner_id].get(name)
            if before is None or after is None:
                continue
            paired += 1
            delta = after - before
            if worst_abs is None or abs(delta) >= abs(worst_abs):
                worst_abs, worst_at = delta, corner_id
                worst_rel = (delta / before * 100.0) if before else None
        rows.append(
            {
                "measurement": name,
                "schematic": before_stats,
                "extracted": after_stats,
                "paired": paired,
                "worst_delta": worst_abs,
                "worst_delta_at": worst_at,
                "worst_delta_pct": worst_rel,
                "checked": name in checks,
                "transition": f"{old} -> {new}",
                "schematic_failures": schematic_failures[name],
                "extracted_failures": extracted_failures[name],
            }
        )
    return {
        "rows": rows,
        "expected": expected,
        "incomplete": [r["measurement"] for r in rows
                       if r["checked"] and (not expected or r["paired"] < expected)],
        "shared_corners": shared_corners,
        "schematic_only": sorted(schematic.keys() - extracted.keys()),
        "extracted_only": sorted(extracted.keys() - schematic.keys()),
    }


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------


def _fmt_f(value: float | None) -> str:
    return "n/a" if value is None else fmt(value)


def delta_id(extracted_id: str, revision: int) -> str:
    return f"{extracted_id}-postlayout-delta" + (f"-v{revision}" if revision > 1 else "")


def render(
    experiment: str,
    extracted: Source,
    schematic: Source,
    delta: dict,
    parasitics: dict[str, dict[str, float]],
    high_z: list[str],
    sources: dict[Path, str],
    when: str,
    author: str,
    argv: list[str],
    from_records: bool = False,
    revision: int = 1,
) -> str:
    regressions = [r for r in delta["rows"] if r["transition"] == "ok -> MISS"]
    carried = [r for r in delta["rows"] if r["transition"] == "MISS -> MISS"]
    improved = [r for r in delta["rows"] if r["transition"] == "MISS -> ok"]
    record_id = delta_id(extracted.record_id, revision)
    prior = delta_id(extracted.record_id, revision - 1)
    dirty = [src.record_id for src in (schematic, extracted) if src.dirty]

    lines = [
        f"# Record {record_id}",
        "",
        f"- **Record ID**: `{record_id}`",
        "- **Claim**: none of its own. This derived record runs no simulation "
        "and makes no independent spec claim.",
        f"- **Netlist provenance**: derived from `{schematic.record_id}` (schematic) and "
        f"`{extracted.record_id}` (extracted). The extraction caveats in that record apply.",
        f"- **open_pdks**: schematic `{schematic.build}`, extracted `{extracted.build}`.",
    ]
    if schematic.build != extracted.build:
        lines.append(
            "- **Cross-build comparison (DR-032)**. Differences can reflect both "
            "the model change and the extraction."
        )
    if dirty:
        lines.append(
            "- **Provisional**. This delta is " + report.DIRTY_STAMP
            + ". Use it for qualitative findings only. The dirty working tree stamp applies to "
            + ", ".join(f"`{rid}`" for rid in dirty) + "."
        )
    lines += [
        f"- **Corner matrix run**: none run here. The comparison covers "
        f"{delta['expected']} expected coordinates. Section 3 counts usable readings "
        "and pairs for each measurement.",
        "- **Statistical convention**: N/A (a difference of two deterministic "
        "corner-matrix records, not a distribution claim).",
        "",
        "## 1. Parasitic loading on the high-impedance nodes",
        "",
        "`layout/postlayout.py` models each net's drawn interconnect as one",
        "resistive star -- the net is the hub, each device terminal on it a",
        "`<net>__t<k>` node, the net's lumped series R split across the arms",
        "joining them and its lumped C on the hub -- so the loading a node sees is",
        "its own row here. `coupling C` is capacitance charged between this net and",
        "a *different* net rather than to ground, and is counted on both of them.",
        "Read out of the extracted netlist, not measured:",
        "",
    ]

    if high_z:
        lines += [
            "| net | ΣC (fF) | coupling C (fF) | ΣR (Ω) | share of cell ΣC |",
            "|---|---|---|---|---|",
        ]
        total_c = sum(v["c_f"] for v in parasitics.values()) or 1.0
        for net in high_z:
            entry = parasitics.get(net)
            if entry is None:
                lines.append(
                    f"| `{net}` | **no drawn interconnect of its own** | — | — | — |"
                )
                continue
            lines.append(
                f"| `{net}` | {entry['c_f'] * 1e15:.2f} | "
                f"{entry['c_coupling_f'] * 1e15:.3f} | {entry['r_ohm']:.1f} | "
                f"{entry['c_f'] / total_c * 100:.1f} % |"
            )
        lines.append("")

    ranked = sorted(parasitics.items(), key=lambda kv: kv[1]["c_f"], reverse=True)[:10]
    lines += [
        "Ten most heavily loaded nets in the same netlist, for scale:",
        "",
        "| net | ΣC (fF) | coupling C (fF) | ΣR (Ω) |",
        "|---|---|---|---|",
    ]
    for net, entry in ranked:
        lines.append(
            f"| `{net}` | {entry['c_f'] * 1e15:.2f} | "
            f"{entry['c_coupling_f'] * 1e15:.3f} | {entry['r_ohm']:.1f} |"
        )
    lines += [
        "",
        f"Cell total: {sum(v['c_f'] for v in parasitics.values()) * 1e15:.1f} fF of "
        f"interconnect capacitance over {len(parasitics)} nets.",
        "",
        "## 2. Verdict transitions",
        "",
        "The harness applies the testbench limits to each side independently.",
        "A verified violation is a `MISS` even with gaps. An `ok` requires a reading",
        "at every expected coordinate. Transitions describe whole checks.",
        "",
        "| measurement | transition | worst extracted violation | corners missing the limit on both sides |",
        "|---|---|---|---:|",
    ]
    for row in delta["rows"]:
        if not row["checked"]:
            continue
        worst = ""
        failures = row["extracted_failures"]
        if failures:
            f0 = max(
                failures,
                key=lambda f: abs((f["value"] or 0) - (f["limit"] or 0)),
            )
            worst = (
                f"`{f0['measurement']}` {f0['kind']}={_fmt_f(f0['limit'])}, "
                f"got {_fmt_f(f0['value'])} at `{f0['at']}` "
                f"({len(failures)} point(s))"
            )
        both = ({f["at"] for f in row["schematic_failures"]}
                & {f["at"] for f in failures}) - {"grid"}
        marker = "**REGRESSION**" if row["transition"] == "ok -> MISS" else row["transition"]
        lines.append(f"| `{row['measurement']}` | {marker} | {worst or '—'} | {len(both)} |")

    if delta["incomplete"]:
        lines += [
            "",
            "**Incomplete coverage** for " +
            ", ".join(f"`{name}`" for name in delta["incomplete"]) + ".",
        ]
    lines += [
        "",
        f"- **Regressions (`ok -> MISS`): {len(regressions)}**"
        + (
            "."
            if not regressions
            else " — "
            + ", ".join(f"`{r['measurement']}`" for r in regressions)
            + ". Per CLAUDE.md the spec is not relaxed to make these pass; each "
            "routes back to its owning design issue."
        ),
        f"- Misses the schematic record already carried (`MISS -> MISS`): "
        f"{len(carried)}"
        + (
            "."
            if not carried
            else " — " + ", ".join(f"`{r['measurement']}`" for r in carried) + "."
        ),
        f"- Improvements (`MISS -> ok`): {len(improved)}"
        + (
            "."
            if not improved
            else " — " + ", ".join(f"`{r['measurement']}`" for r in improved) + "."
        ),
        "",
        "## 3. Per-measurement delta",
        "",
        "Each range includes every verified reading on that side, including finite",
        "outputs of verified partial solves. Unverified rows contribute nothing.",
        "Differences use only coordinates with verified readings on both sides.",
        ("The inputs are the published per-corner tables at their recorded precision."
         if from_records else "Complete rows use raw log values where available. Other readings come from the tables."),
        "",
        "| measurement | schematic min…max | extracted min…max | schematic / extracted / paired | worst per-corner Δ | at |",
        "|---|---|---|---|---|---|",
    ]
    for row in delta["rows"]:
        s, e = row["schematic"], row["extracted"]
        pct = (
            ""
            if row["worst_delta_pct"] is None
            else f" ({row['worst_delta_pct']:+.3g} %)"
        )
        diff = (f"{row['worst_delta']:+.6g}{pct} | `{row['worst_delta_at']}`"
                if row["paired"] else "— | —")
        lines.append(
            f"| `{row['measurement']}` | {_fmt_f(s.get('min'))}…{_fmt_f(s.get('max'))} "
            f"| {_fmt_f(e.get('min'))}…{_fmt_f(e.get('max'))} "
            f"| {s['n']} / {e['n']} / {row['paired']} | {diff} |"
        )

    lines += [
        "",
        "- **Links**:",
        f"  - Schematic-level source record: {schematic.citation}",
        f"  - Extracted source record: {extracted.citation}",
        "  - Verified post-layout fragment and DUT sources (SHA-256)",
        *(f"    - `{path}` — `{digest}`" for path, digest in sources.items()),
        f"  - Current testbench manifest (checks applied to both records): "
        f"`sim/{experiment}/{POSTLAYOUT_TESTBENCH_DIRNAME}/tb.json`",
        f"- **Timestamp / author**: {when}, {author}",
        (f"- **Supersedes**: [`{prior}`]({prior}.md) (derived delta only)"
         if revision > 1 else "- **Supersedes**: (none)"),
        "",
        "---",
        "",
        "Written by `sim/postlayout_delta.py`. Reproduce with:",
        "",
        "```bash",
        "python3 " + " ".join(argv),
        "```",
        "",
        "This command exits 1 for a regression or 2 for incomplete coverage.",
        "For an append-only correction, increment `--revision` and add `--write`.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("experiment", help="experiment slug under sim/")
    parser.add_argument("record_id", help="the post-layout (extracted) <record-id>")
    parser.add_argument(
        "--against",
        required=True,
        metavar="RECORD_ID",
        help="the schematic-level <record-id> it supersedes",
    )
    parser.add_argument(
        "--high-z",
        default="",
        metavar="NET,NET,...",
        help="nets to call out as high-impedance (a design property, so it is "
        "declared here rather than guessed from the extraction)",
    )
    parser.add_argument(
        "--from-records",
        action="store_true",
        help="use the published per-corner tables for both sources without fetching logs",
    )
    parser.add_argument(
        "--revision", type=int, default=1,
        help="write a correction as -vN, superseding the preceding derived delta only",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="write records/<record-id>-postlayout-delta.md (default: stdout only)",
    )
    add_author_arg(parser)
    args = parser.parse_args(argv)

    tb_path = SIM_DIR / args.experiment / POSTLAYOUT_TESTBENCH_DIRNAME
    if not (tb_path / "tb.json").is_file():
        print(
            f"no {tb_path.relative_to(REPO_ROOT)}/tb.json -- "
            f"{args.experiment} has no post-layout sibling testbench. Add it to "
            "sim/build_tb.py's POSTLAYOUT_FRAGMENTS and hand-author that "
            "directory's manifest first (sim/README.md, 'Netlist provenance').",
            file=sys.stderr,
        )
        return 2
    try:
        tb = load_testbench(tb_path)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    experiment_dir = tb.experiment_dir
    records_dir = experiment_dir / report.RECORDS_DIR
    if args.revision < 1:
        parser.error("--revision must be positive")
    if args.revision > 1:
        prior = records_dir / f"{delta_id(args.record_id, args.revision - 1)}.md"
        if not prior.is_file() or f"`{args.against}` (schematic" not in prior.read_text():
            print(f"error: no previous delta for this pair at {prior}", file=sys.stderr)
            return 2

    if tb.mc:
        # A Monte Carlo record's points are per-sample draws
        # (`mc_<corner>_<temp>c_<vdd>v_s<n>`), not PVT grid points: there is
        # no corner-for-corner correspondence to difference, and its checks
        # are `[3 sigma]` bounds on a distribution rather than per-point
        # limits. Differencing them here would silently produce a table with
        # no meaning, so refuse instead. `sim/run_mc.py --supersedes` already
        # ties the post-layout MC record to the schematic-level one, and
        # `analyze_breakdown.py` is where its per-term attribution lives.
        print(
            f"{tb_path}: {tb.experiment} is a Monte Carlo experiment. Its "
            "records are per-sample distributions, not a PVT grid, so a "
            "corner-for-corner delta is not defined. Compare the two records' "
            "own distribution tables (each MC record's Result section), and "
            "use sim/temp-accuracy-mc/analyze_breakdown.py for the per-term "
            "attribution.",
            file=sys.stderr,
        )
        return 2

    if tb.netlist_provenance != "extracted":
        print(
            f"{tb_path}/tb.json: netlist_provenance is "
            f"{tb.netlist_provenance!r}, not 'extracted' -- this tool compares "
            "a post-layout record against a schematic-level one",
            file=sys.stderr,
        )
        return 2

    try:
        after = read_record(experiment_dir, args.record_id, "extracted")
        before = read_record(experiment_dir, args.against, "schematic")
        parasitics, sources = recorded_parasitics(after)
        extracted = load_source(after, tb.checks, args.from_records)
        schematic = load_source(before, tb.checks, args.from_records)
    except (evidence_store.EvidenceStoreError, OSError, ParasiticCardError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    high_z = [n.strip() for n in args.high_z.split(",") if n.strip()]
    delta = compare(schematic.points, extracted.points, tb.checks,
                    {p.corner_id for p in tb.required_grid()})

    text = render(
        experiment=tb.experiment,
        extracted=extracted,
        schematic=schematic,
        delta=delta,
        parasitics=parasitics,
        high_z=high_z,
        sources=sources,
        when=now_iso(),
        author=args.author,
        from_records=args.from_records,
        revision=args.revision,
        argv=["sim/postlayout_delta.py", args.experiment, args.record_id,
              "--against", args.against]
        + (["--high-z", args.high_z] if args.high_z else [])
        + (["--from-records"] if args.from_records else [])
        + (["--revision", str(args.revision)] if args.revision > 1 else []),
    )
    print(text)

    if args.write:
        try:
            out = write_derived_record(
                text,
                records_dir,
                f"{delta_id(args.record_id, args.revision)}.md",
            )
        except report.RecordExists as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(f"\nwrote {out.relative_to(REPO_ROOT)}", file=sys.stderr)

    regressions = [r for r in delta["rows"] if r["transition"] == "ok -> MISS"]
    return 1 if regressions else (2 if delta["incomplete"] else 0)


if __name__ == "__main__":
    sys.exit(main())
