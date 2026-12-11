#!/usr/bin/env python3
"""Per-contributor breakdown of the block's footprint, from the committed GDS.

    python3 layout/area_breakdown.py             # (re)write the committed report
    python3 layout/area_breakdown.py --check     # exit 1 if that report is stale
    python3 layout/area_breakdown.py --format json
    python3 layout/area_breakdown.py --budget-um2  # print the budget, for run_checks.sh

`layout/reports/temp_por_top/stats.json` says how big the assembled block's
bounding box is; this says what fills it. It partitions that box -- the number
`spec/target-spec.md#area` records, per DR-022 -- into disjoint contributors
that sum to exactly 100 % of it, so an area-reduction effort can be pointed at
the largest contributors rather than at a single total:

* **instance** -- each sub-circuit's own placed bounding box;
* **guard** -- the top cell's own perimeter ring and domain-seam moat;
* **rail** -- the VDD and VSS rails;
* **route** -- every other wire the top cell draws, per net;
* **whitespace** -- everything else: floorplan slack.

Each sub-circuit's box is then broken down the same way, by the layers the PDK
marks its devices with:

* **mos / resistor / pnp / mim** -- device geometry;
* **tap** -- ungated diffusion: taps, well ties and guard rings;
* **route** -- the remaining interconnect;
* **well/implant** -- Nwell, Pplus and Nplus drawn outside every class above:
  the enclosure a well or implant extends past its active region, which is
  drawn geometry and not empty space;
* **spacing** -- everything else inside the cell's own box: what no layer
  above draws on, i.e. design-rule keep-out between shapes and the cell's own
  placement slack.

Two things here are the tools' own, quoted rather than re-derived:
``klt economy``'s verdict on the area budget and its coverage of the bounding
box, read from ``layout/reports/temp_por_top/economy.json``, which
``layout/run_checks.sh`` writes; and ``klt stats``' layer-summed area, read
from ``stats.json``. The economy report has to name the committed GDS and
agree with the partition on the size of the box before it is quoted.

Geometry is read from the committed GDS. A GDS stream carries no net names on
its shapes, so the top cell is also rebuilt in memory from the generator and
required to reproduce the committed stream byte for byte before its net tags
are used: a stale stream fails here rather than being described by tags that
no longer match it.

Needs the ``klayout`` python module, like ``layout/build_cells.py``. It does
not run ``klt`` itself: a fresh ``economy.json`` is ``run_checks.sh``'s job.

What ``klt`` would have done itself. The top-level partition mirrors ``klt
economy --attribute``, which partitions a parent's bounding box into child
instances and labelled gap components but is not in the pinned ``klt 0.8.0``;
run beside it on a newer build, the two agree to the um^2. The sub-cell
partition has no tool equivalent at any version: a leaf cell's area by device
class is filed as klayout-tools#8990.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parent
REPO_ROOT = LAYOUT_DIR.parent
sys.path.insert(0, str(LAYOUT_DIR))

import build_cells as bc  # noqa: E402  (klayout is imported lazily, per-cell)

TOP = "temp_por_top"
REPORT = LAYOUT_DIR / "reports" / "area-breakdown.md"
STATS = LAYOUT_DIR / "reports" / TOP / "stats.json"
#: ``klt economy``'s report on the same GDS, written by ``run_checks.sh``. The
#: budget verdict and the coverage figures quoted here are the tool's own.
ECONOMY = LAYOUT_DIR / "reports" / TOP / "economy.json"

#: The ``area`` row's planning budget in mm^2. The spec row is its home and
#: the only place a change to it can be recorded; it is read here solely to
#: state the gap, and ``layout/tests/test_area_breakdown.py`` holds the two
#: together.
AREA_BUDGET_MM2 = 0.05

#: Sub-cell contributor -> the layers that mark it. Order is priority: where
#: two markers overlap, the earlier class owns the area. The resistor class
#: takes the salicide block as well as both body markers because the block is
#: what outlines the whole structure -- legs, heads and dummy legs alike --
#: where the body markers cover the recognised legs alone.
DEVICE_LAYERS = (
    ("mim", (bc.METAL4, bc.FUSETOP)),
    ("resistor", (bc.RES_MK, bc.RESISTOR_ID, bc.SAB)),
    ("pnp", (bc.DRC_BJT,)),
)

#: Sub-cell interconnect layers, after the device classes have claimed theirs.
WIRE_LAYERS = (bc.POLY2, bc.METAL1, bc.METAL2, bc.METAL3, bc.METAL5)

#: Wells and implants. They enclose the diffusion they serve and so extend
#: past it; the part outside every device, tap and wire class is drawn, so it
#: is reported on its own instead of being counted as ``spacing``.
WELL_LAYERS = (bc.NWELL, bc.PPLUS, bc.NPLUS)

#: One character per decile of a tile's coverage by drawn geometry, least
#: covered first: a tile under 10 % covered reads as a blank, one at 90 % or
#: above reads as ``@``.
COVERAGE_RAMP = " .:-=+*#%@"

LABELS = {
    ("instance", "temp_core"): "instance -- ``temp_core`` (temp-sensor domain)",
    ("instance", "bias_core"): "instance -- ``bias_core`` (POR domain)",
    ("instance", "por_comparator"): "instance -- ``por_comparator`` (POR domain)",
    ("instance", "por_output_chain"): "instance -- ``por_output_chain`` (POR domain)",
    ("guard", "perimeter ring"): "guard -- perimeter ring",
    ("guard", "domain-seam moat"): "guard -- domain-seam moat",
    ("rail", "VDD"): "rail -- ``VDD``",
    ("rail", "VSS"): "rail -- ``VSS``",
    ("whitespace", "floorplan slack"): "whitespace -- floorplan slack",
}


def _read(path: Path):
    """Load a GDS into a fresh ``klayout.db`` layout."""
    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(str(path))
    return layout


def _bbox(layout, cell):
    """The cell's bounding box over every layer, instances included."""
    import klayout.db as kdb

    box = kdb.Box()
    for index in range(layout.layers()):
        box += kdb.Region(cell.begin_shapes_rec(index)).bbox()
    return box


def _region(layout, cell, spec, own=False):
    """The merged region of one layer in ``cell``; only its own shapes if ``own``."""
    import klayout.db as kdb

    index = layout.layer(*spec)
    shapes = cell.shapes(index) if own else cell.begin_shapes_rec(index)
    return kdb.Region(shapes).merged()


def _rect(layout, x0: float, y0: float, x1: float, y1: float):
    """A one-rectangle region given in um."""
    import klayout.db as kdb

    return kdb.Region(kdb.DBox(x0, y0, x1, y1).to_itype(layout.dbu))


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _shown(path: Path) -> str:
    """A path as a reader of this repo's output expects to see it."""
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def rebuilt_top():
    """``temp_por_top`` built in memory: ``(builder, routes)``.

    The routes carry this cell's own rectangles tagged with their nets.
    """
    sink: list[bc._TopRoutes] = []
    builder = bc.CellBuilder(TOP)
    bc.temp_por_top(builder, sink)
    return builder, sink[0]


def _stream_digest(builder) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"{TOP}.gds"
        builder.write(path)
        return _digest(path)


def _partition(classes):
    """Attribute area to each class in priority order.

    ``classes`` is ``[(key, region)]``, first has priority. Returns
    ``[(key, drawn, owned)]`` in DBU^2: the class's own area, and what is
    left of it after everything before it has taken its share. The ``owned``
    column sums to the bounding box's area exactly.
    """
    import klayout.db as kdb

    taken = kdb.Region()
    rows = []
    for key, region in classes:
        owned = (region - taken).area()
        rows.append((key, region.area(), owned))
        taken |= region
    return rows


def top_partition(layout, routes):
    """Split the top cell's footprint into its contributors.

    Returns ``(box, classes)``. The box is the footprint DR-022 defines; the
    classes follow the module docstring, each as a region, in priority order.
    """
    import klayout.db as kdb

    top = layout.top_cell()
    box = _bbox(layout, top)
    classes = []

    order = {name: rank for rank, (_cell, name, _dx, _dy) in enumerate(bc.TOP_PLACEMENT)}
    for inst in sorted(top.each_inst(), key=lambda i: order[i.cell.name]):
        name = inst.cell.name.removeprefix(f"{TOP}_")
        classes.append((("instance", name), kdb.Region(inst.bbox())))

    metal2 = _region(layout, top, bc.METAL2, own=True)
    for net, y, rail_half in (
        ("VDD", bc.TOP_VDD_RAIL_Y, bc.TOP_RAIL_HALF),
        ("VSS", bc.TOP_VSS_RAIL_Y, bc.TOP_VSS_RAIL_HALF),
    ):
        classes.append(
            (
                ("rail", net),
                metal2 & _rect(
                    layout,
                    box.left * layout.dbu,
                    y - rail_half,
                    box.right * layout.dbu,
                    y + rail_half,
                ),
            )
        )

    overhang = bc.IMPLANT_OVERHANG_UM
    half = bc.TOP_RING_W / 2.0 + overhang
    pplus = _region(layout, top, bc.PPLUS, own=True)
    moat = pplus & _rect(
        layout,
        bc.TOP_SEAM_X0 - overhang,
        bc.TOP_SEAM_Y - half,
        bc.TOP_SEAM_X1 + overhang,
        bc.TOP_SEAM_Y + half,
    )
    classes.append((("guard", "domain-seam moat"), moat))
    classes.append((("guard", "perimeter ring"), pplus - moat))

    wires: dict[str, list] = {}
    for spec, net, rect in routes.rects:
        if spec in (bc.METAL2, bc.METAL3):
            wires.setdefault(net, []).append(rect)
    for net in sorted(wires):
        region = kdb.Region()
        for rect in wires[net]:
            region.insert(kdb.DBox(*rect).to_itype(layout.dbu))
        classes.append((("route", net), region.merged()))

    taken = kdb.Region()
    for _key, region in classes:
        taken |= region
    classes.append((("whitespace", "floorplan slack"), kdb.Region(box) - taken))
    return box, classes


def cell_partition(layout):
    """Split one sub-circuit's own bounding box into its contributors.

    Returns ``(box, classes)`` with ``classes`` as ``[(name, region)]`` in
    priority order; see the module docstring for what each name covers.
    """
    import klayout.db as kdb

    top = layout.top_cell()
    box = _bbox(layout, top)
    classes = []
    for name, specs in DEVICE_LAYERS:
        region = kdb.Region()
        for spec in specs:
            region |= _region(layout, top, spec)
        classes.append((name, region.merged()))
    claimed = kdb.Region()
    for _name, region in classes:
        claimed |= region

    comp = _region(layout, top, bc.COMP)
    gated = comp.interacting(_region(layout, top, bc.POLY2))
    classes.append(("mos", (gated - claimed).merged()))
    classes.append(("tap", ((comp - gated) - claimed).merged()))

    wires = kdb.Region()
    for spec in WIRE_LAYERS:
        wires |= _region(layout, top, spec)
    classes.append(("route", (wires - comp - claimed).merged()))

    wells = kdb.Region()
    for spec in WELL_LAYERS:
        wells |= _region(layout, top, spec)
    classes.append(("well/implant", (wells - comp - wires - claimed).merged()))

    taken = kdb.Region()
    for _name, region in classes:
        taken |= region
    classes.append(("spacing", kdb.Region(box) - taken))
    return box, classes


def load_economy(digest: str, area_um2: float) -> dict:
    """``klt economy``'s report on the committed top cell, checked before use.

    It is the tool's verdict this report quotes -- the area budget and the
    coverage of the bounding box -- so it has to describe the same GDS as the
    partition beside it. A report that names another GDS, or that disagrees
    with the partition on the size of the bounding box, is refused rather than
    quoted.
    """
    try:
        data = json.loads(ECONOMY.read_text())
    except (OSError, ValueError) as error:
        raise SystemExit(
            f"{_shown(ECONOMY)} is missing or unreadable ({error}): regenerate "
            "it with `bash layout/run_checks.sh temp_por_top` before measuring "
            "the breakdown"
        ) from error
    recorded = (data.get("provenance") or {}).get("input", {}).get("content_hash")
    if recorded != f"sha256:{digest}":
        raise SystemExit(
            f"{_shown(ECONOMY)} names GDS {str(recorded)[:23]} but the committed "
            f"{_shown(bc.CELLS_DIR / f'{TOP}.gds')} is sha256:{digest[:16]}: "
            "regenerate it with `bash layout/run_checks.sh temp_por_top`"
        )
    if abs(data["bbox_area_um2"] - area_um2) > 1e-6 * max(1.0, area_um2):
        raise SystemExit(
            f"{_shown(ECONOMY)} measures the footprint as "
            f"{data['bbox_area_um2']} um2, this partition as {area_um2} um2"
        )
    if not isinstance(data.get("budget"), dict):
        raise SystemExit(
            f"{_shown(ECONOMY)} carries no `budget` block: run_checks.sh must "
            f"pass `--budget-um2 {AREA_BUDGET_MM2 * 1e6:g}`"
        )
    recorded_budget = data["budget"].get("budget_um2")
    expected_budget = AREA_BUDGET_MM2 * 1e6
    if recorded_budget != expected_budget:
        raise SystemExit(
            f"{_shown(ECONOMY)} judged the footprint against a budget of "
            f"{recorded_budget} um2, not the {expected_budget:g} um2 this report "
            f"states: regenerate it with `bash layout/run_checks.sh {TOP}`"
        )
    return data


def coverage_map(grid: dict) -> list[str]:
    """Render ``klt economy``'s whitespace grid, top row first.

    ``grid`` is the report's ``whitespace_grid``: ``cells`` each carry a
    ``row`` (0 at the bottom), a ``col`` and a ``whitespace_fraction``. Each
    tile prints as the tenth of its coverage that it falls in.
    """
    rows: dict[int, dict[int, float]] = {}
    for cell in grid["cells"]:
        rows.setdefault(cell["row"], {})[cell["col"]] = cell["whitespace_fraction"]
    top = len(COVERAGE_RAMP) - 1
    lines = []
    for row in sorted(rows, reverse=True):
        symbols = []
        for col in range(grid["cols"]):
            covered = 1.0 - rows[row].get(col, 1.0)
            tenth = int(covered * 10 + 1e-9)
            symbols.append(COVERAGE_RAMP[min(top, tenth)])
        lines.append("".join(symbols))
    return lines


def _measure_top():
    """The top cell's footprint partition, after proving the GDS is current."""
    top_path = bc.CELLS_DIR / f"{TOP}.gds"
    builder, routes = rebuilt_top()
    committed = _digest(top_path)
    fresh = _stream_digest(builder)
    if committed != fresh:
        raise SystemExit(
            f"{_shown(top_path)} is stale against its generator "
            f"(committed {committed[:16]}, rebuilt {fresh[:16]}): rebuild it with "
            f"`python3 layout/build_cells.py --cell {TOP}` before measuring it"
        )

    layout = _read(top_path)
    box, classes = top_partition(layout, routes)
    scale = layout.dbu * layout.dbu
    contributors = [
        {"kind": kind, "name": name, "um2": owned * scale}
        for (kind, name), _drawn, owned in _partition(classes)
    ]
    instance_boxes = {}
    for inst in layout.top_cell().each_inst():
        name = inst.cell.name.removeprefix(f"{TOP}_")
        b = inst.bbox()
        instance_boxes[name] = (
            inst.cell.bbox(),
            [v * layout.dbu for v in (b.left, b.bottom, b.right, b.top)],
        )
    return {
        "gds_sha256": committed,
        "bbox_um": [v * layout.dbu for v in (box.left, box.bottom, box.right, box.top)],
        "width_um": box.width() * layout.dbu,
        "height_um": box.height() * layout.dbu,
        "area_um2": box.area() * scale,
        "contributors": contributors,
        "route_inside_instances_um2": _route_inside_instances(classes) * scale,
        "instance_boxes": instance_boxes,
    }


def _route_inside_instances(classes) -> int:
    """Area of the top cell's wiring that falls inside an instance box, DBU^2."""
    import klayout.db as kdb

    placed = kdb.Region()
    wires = kdb.Region()
    for (kind, _name), region in classes:
        if kind == "instance":
            placed |= region
        elif kind == "route":
            wires |= region
    return (wires & placed).area()


def measure():
    """Everything the report states, as plain numbers in um and um^2."""
    top = _measure_top()
    cells = {}
    for name, (placed, placed_um) in sorted(top["instance_boxes"].items()):
        path = bc.CELLS_DIR / f"{name}.gds"
        layout = _read(path)
        box, classes = cell_partition(layout)
        if box != placed:
            raise SystemExit(
                f"{_shown(path)} does not match its instance in "
                f"{TOP}: standalone {box}, placed {placed}"
            )
        scale = layout.dbu * layout.dbu
        cells[name] = {
            "gds_sha256": _digest(path),
            "bbox_um": placed_um,
            "width_um": box.width() * layout.dbu,
            "height_um": box.height() * layout.dbu,
            "area_um2": box.area() * scale,
            "classes": {key: owned * scale for key, _drawn, owned in _partition(classes)},
        }

    total = top["area_um2"]
    budget = AREA_BUDGET_MM2 * 1e6
    economy = load_economy(top["gds_sha256"], total)
    return {
        "gds_sha256": top["gds_sha256"],
        "bbox_um": top["bbox_um"],
        "width_um": top["width_um"],
        "height_um": top["height_um"],
        "area_um2": total,
        "budget_um2": budget,
        "over_budget": total / budget,
        "klt_stats_area_um2": json.loads(STATS.read_text())["total"]["area_um2"],
        "economy": {
            "budget_status": economy["budget"]["status"],
            "budget_margin_um2": economy["budget"]["margin_um2"],
            "drawn_union_um2": economy["drawn_area_um2"],
            "utilization": economy["utilization"],
            "whitespace_fraction": economy["whitespace_fraction"],
            "empty_regions": [
                {
                    "bbox_um": [region["bbox_um"][k] for k in ("left", "bottom", "right", "top")],
                    "area_um2": region["area_um2"],
                    "fill_fraction": region["fill_fraction"],
                }
                for region in economy["largest_empty_regions"]
            ],
            "map": coverage_map(economy["whitespace_grid"]),
        },
        "contributors": top["contributors"],
        "route_inside_instances_um2": top["route_inside_instances_um2"],
        "subcells": cells,
    }


def _n(value: float) -> str:
    return f"{value:,.1f}"


def _mm(value: float) -> str:
    return f"{value / 1e6:.4f}"


def _pct(value: float, total: float) -> str:
    return f"{100.0 * value / total:.1f} %"


def _label(kind: str, name: str) -> str:
    if kind == "route":
        return f"route -- ``{name}``"
    return LABELS[(kind, name)]


def _bbox_text(bbox: list[float]) -> str:
    return f"({bbox[0]:g}, {bbox[1]:g}) - ({bbox[2]:g}, {bbox[3]:g})"


def render(data: dict) -> str:
    total = data["area_um2"]
    tool = data["economy"]
    out = [
        f"# Area breakdown -- ``{TOP}``",
        "",
        "Generated by `python3 layout/area_breakdown.py` from the committed GDS.",
        "`layout/run_checks.sh` regenerates it after `klt stats` and `klt economy`.",
        "Do not edit.",
        "",
        "Footprint (`temp_por_top.gds`; DR-022's convention, the top cell's own",
        f"bounding box): {_bbox_text(data['bbox_um'])} µm,",
        f"{data['width_um']:.2f} x {data['height_um']:.2f} µm = **{_n(total)} µm²",
        f"= {_mm(total)} mm²**.",
        "",
        f"Against the ≤ {AREA_BUDGET_MM2:g} mm² planning budget",
        f"(`spec/target-spec.md#area`): **{data['over_budget']:.1f}× over**.",
        f"`klt economy --budget-um2 {data['budget_um2']:g}` judges it",
        f"**{tool['budget_status']}**, margin {_n(tool['budget_margin_um2'])} µm²",
        "(`layout/reports/temp_por_top/economy.json`).",
        "",
        f"GDS sha256: `{data['gds_sha256']}`",
        "",
        "## Footprint by contributor",
        "",
        "Disjoint: each row is what is left of its class after the rows above it",
        "have taken theirs, so the column sums to exactly the footprint.",
        "",
        "| Contributor | µm² | % of footprint | mm² |",
        "| --- | ---: | ---: | ---: |",
    ]
    for row in data["contributors"]:
        out.append(
            f"| {_label(row['kind'], row['name'])} | {_n(row['um2'])} |"
            f" {_pct(row['um2'], total)} | {_mm(row['um2'])} |"
        )
    out += [
        f"| **total** | **{_n(total)}** | **100.0 %** | **{_mm(total)}** |",
        "",
        f"{_n(data['route_inside_instances_um2'])} µm² of top-level wiring lies inside",
        "the `instance` rows (the jogs at their pins) and is counted under them.",
        "",
        "## Where the footprint is empty",
        "",
        "`klt economy`'s `largest_empty_regions`: the largest rectangles by empty",
        "area. `fill` is the empty area over the rectangle's own bounding box, so",
        "1.000 is a rectangle that is empty corner to corner and anything less has",
        "drawn shapes inside it.",
        "",
        "| Rectangle (µm) | µm² | fill |",
        "| --- | ---: | ---: |",
    ]
    for region in tool["empty_regions"]:
        out.append(
            f"| {_bbox_text(region['bbox_um'])} | {_n(region['area_um2'])} |"
            f" {region['fill_fraction']:.3f} |"
        )
    out += [
        "",
        "The same tool's whitespace grid, top row first: one character per tile",
        "for the share of it covered by drawn geometry, in steps of a tenth --",
        "a blank under 10 %, then `.` `:` `-` `=` `+` `*` `#` `%` `@` at 90 % and",
        "above. A structure thinner than a tile -- the ring, the rails, any",
        "wire -- barely moves its tile.",
        "",
        "```",
        *tool["map"],
        "```",
        "",
        "## Inside each sub-circuit's own box",
        "",
        "The same kind of partition one level down, over each committed sub-cell",
        "GDS (classes are defined in `layout/area_breakdown.py`'s docstring). Each",
        "cell reads *µm² (% of that sub-cell's box)*; every row of percentages",
        "sums to 100 %.",
        "",
    ]
    names = list(data["subcells"])
    header = ["Class", *[f"``{name}``" for name in names], "all four"]
    out.append("| " + " | ".join(header) + " |")
    out.append("|" + "|".join([" --- "] * len(header)) + "|")
    for cls in data["subcells"][names[0]]["classes"]:
        values = [data["subcells"][name]["classes"][cls] for name in names]
        parts = [f"`{cls}`"]
        for name, value in zip(names, values):
            parts.append(f"{_n(value)} ({_pct(value, data['subcells'][name]['area_um2'])})")
        parts.append(_n(sum(values)))
        out.append("| " + " | ".join(parts) + " |")
    boxes = ["box µm² (w x h µm)"]
    for name in names:
        cell = data["subcells"][name]
        boxes.append(f"{_n(cell['area_um2'])} ({cell['width_um']:.2f} x {cell['height_um']:.3f})")
    boxes.append(_n(sum(data["subcells"][n]["area_um2"] for n in names)))
    out.append("| " + " | ".join(boxes) + " |")
    drawn = tool["drawn_union_um2"]
    out += [
        "",
        "## Reading the numbers",
        "",
        "- The footprint is the top cell's bounding box, which is what the `area`",
        "  row records (DR-022). It is not a sum of drawn shapes: moving one",
        "  instance changes it without changing a single polygon.",
        "- `klt economy` measures what is drawn. The union of every drawn layer is",
        f"  {_n(drawn)} µm² ({_pct(drawn, total)} of the footprint, its",
        f"  `utilization`), and the other {100 * tool['whitespace_fraction']:.1f} % is",
        "  empty. That emptiness counts the spacing *inside* sub-cells too, where",
        "  the `whitespace` row above counts only the assembly's own.",
        f"- `klt stats`' `total.area_um2` ({_n(data['klt_stats_area_um2'])} µm²) is a",
        "  third quantity: every layer's own area added up, stacked layers counted",
        "  once each. The `density` it reports is that sum over the footprint, not",
        "  the fraction of the block that is covered.",
        "- The budget covers everything in this footprint. `spec/target-spec.md#area`",
        "  reads \"Total block area (both sub-blocks, excluding pads)\": both domains,",
        "  their taps and guard rings, all routing and the rails. No contributor",
        "  above is outside it, and none is a pad -- the five pins are labels on",
        "  routing, no pad cell is drawn.",
        "- A sub-cell's `spacing` is decided inside that cell's own generator and",
        "  moves only when the cell is re-laid out. What the assembly controls is",
        "  the `whitespace` row above and the gaps between the `instance` rows.",
        "",
    ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 if the committed report differs from a fresh render",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="json prints the measurements; text (default) writes the report",
    )
    parser.add_argument(
        "--budget-um2",
        action="store_true",
        help="print the area budget in um^2 and exit (run_checks.sh passes it to klt economy)",
    )
    args = parser.parse_args(argv)
    if args.budget_um2:
        print(f"{AREA_BUDGET_MM2 * 1e6:g}")
        return 0

    data = measure()
    if args.format == "json":
        json.dump(data, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    fresh = render(data)
    if args.check:
        committed = REPORT.read_text() if REPORT.exists() else ""
        if committed != fresh:
            print(
                f"FAIL {_shown(REPORT)} is stale: regenerate it with"
                " `python3 layout/area_breakdown.py`"
            )
            return 1
        print(f"ok {_shown(REPORT)}")
        return 0

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(fresh)
    print(f"wrote {_shown(REPORT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
