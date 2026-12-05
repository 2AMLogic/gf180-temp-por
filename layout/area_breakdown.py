#!/usr/bin/env python3
"""Per-contributor breakdown of the block's footprint, from the committed GDS.

    python3 layout/area_breakdown.py             # (re)write the committed report
    python3 layout/area_breakdown.py --check     # exit 1 if that report is stale
    python3 layout/area_breakdown.py --format json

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
* **spacing** -- everything else inside the cell's own box: design-rule
  keep-out between drawn shapes, and the cell's own placement slack.

Geometry is read from the committed GDS. A GDS stream carries no net names on
its shapes, so the top cell is also rebuilt in memory from the generator and
required to reproduce the committed stream byte for byte before its net tags
are used: a stale stream fails here rather than being described by tags that
no longer match it.

Needs the ``klayout`` python module, like ``layout/build_cells.py``.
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

#: Everything a current flows in horizontally. Used only for the coverage
#: cross-check against ``klt stats``, never for the partition.
CONDUCTING_LAYERS = (
    bc.COMP,
    bc.POLY2,
    bc.METAL1,
    bc.METAL2,
    bc.METAL3,
    bc.METAL4,
    bc.METAL5,
)

MAP_COLUMNS = 40
MAP_SYMBOLS = {
    "temp_core": "T",
    "bias_core": "B",
    "por_comparator": "C",
    "por_output_chain": "O",
    "guard": "#",
    "rail": "=",
    "route": "+",
    "whitespace": ".",
}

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

    taken = kdb.Region()
    for _name, region in classes:
        taken |= region
    classes.append(("spacing", kdb.Region(box) - taken))
    return box, classes


def _coverage(layout) -> tuple[int, int]:
    """Union areas over the top cell: ``(every layer, conducting layers)``, DBU^2."""
    import klayout.db as kdb

    top = layout.top_cell()
    every = kdb.Region()
    conducting = kdb.Region()
    conducting_set = set(CONDUCTING_LAYERS)
    for index in range(layout.layers()):
        info = layout.get_info(index)
        region = kdb.Region(top.begin_shapes_rec(index)).merged()
        every |= region
        if (info.layer, info.datatype) in conducting_set:
            conducting |= region
    return every.area(), conducting.area()


def occupancy_map(box, classes, columns=MAP_COLUMNS):
    """A character grid of the footprint, one symbol per dominant contributor.

    Exact: a tile is credited to the class holding the most area inside it.
    """
    import klayout.db as kdb

    merged: list[tuple[str, object]] = []
    for (kind, name), region in classes:
        symbol = MAP_SYMBOLS.get(name, MAP_SYMBOLS.get(kind))
        if symbol is None:
            raise KeyError(f"no map symbol for {(kind, name)}")
        if merged and merged[-1][0] == symbol:
            merged[-1] = (symbol, merged[-1][1] | region)
        else:
            merged.append((symbol, region))

    step = max(1, box.width() // columns)
    lines = []
    for top_y in range(box.top, box.bottom, -step):
        low_y = max(box.bottom, top_y - step)
        line = []
        for left in range(box.left, box.right, step):
            right = min(box.right, left + step)
            tile = kdb.Region(kdb.Box(left, low_y, right, top_y))
            best, best_area = None, -1
            for symbol, region in merged:
                area = (region & tile).area()
                if area > best_area:
                    best, best_area = symbol, area
            line.append(best)
        lines.append("".join(line))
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
        "map": occupancy_map(box, classes),
        "instance_boxes": instance_boxes,
        "coverage_um2": [a * scale for a in _coverage(layout)],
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
    any_layer, conducting = top["coverage_um2"]
    return {
        "gds_sha256": top["gds_sha256"],
        "bbox_um": top["bbox_um"],
        "width_um": top["width_um"],
        "height_um": top["height_um"],
        "area_um2": total,
        "budget_um2": budget,
        "over_budget": total / budget,
        "klt_stats_area_um2": json.loads(STATS.read_text())["total"]["area_um2"],
        "any_layer_union_um2": any_layer,
        "conducting_union_um2": conducting,
        "contributors": top["contributors"],
        "route_inside_instances_um2": top["route_inside_instances_um2"],
        "map": top["map"],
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


def render(data: dict) -> str:
    total = data["area_um2"]
    left, bottom, right, top = data["bbox_um"]
    out = [
        f"# Area breakdown -- ``{TOP}``",
        "",
        "Generated by `python3 layout/area_breakdown.py` from the committed GDS;",
        "`layout/run_checks.sh` regenerates it after `klt stats`. Do not edit.",
        "",
        "Footprint (`temp_por_top.gds`; DR-022's convention, the top cell's own",
        f"bounding box): ({left:g}, {bottom:g}) - ({right:g}, {top:g}) µm,",
        f"{data['width_um']:.2f} x {data['height_um']:.2f} µm = **{_n(total)} µm²",
        f"= {_mm(total)} mm²**.",
        "",
        f"Against the ≤ {AREA_BUDGET_MM2:g} mm² planning budget",
        f"(`spec/target-spec.md#area`): **{data['over_budget']:.1f}× over**.",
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
        f" {_n(data['route_inside_instances_um2'])} µm² of top-level wiring lies inside"
        " the `instance` rows (the jogs at their pins) and is counted under them.",
        "",
        "## Where the footprint is empty",
        "",
        "One character per tile, credited to the class holding the most area in",
        "it: `T` `B` `C` `O` the four instances, `#` guard ring or moat, `=` rail,",
        "`+` top-level routing, `.` whitespace. A structure thinner than a tile --",
        "the ring, the rails, any wire -- does not show unless it dominates its tile.",
        "",
        "```",
        *data["map"],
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
    header = ["Class", *[f"``{name}``" for name in data["subcells"]], "all four"]
    out.append("| " + " | ".join(header) + " |")
    out.append("|" + "|".join([" --- "] * len(header)) + "|")
    names = list(data["subcells"])
    class_names = list(data["subcells"][names[0]]["classes"])
    for cls in class_names:
        parts = [f"`{cls}`"]
        values = [data["subcells"][name]["classes"][cls] for name in names]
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
    out += [
        "",
        "## Reading the numbers",
        "",
        "- The footprint is the top cell's bounding box, which is what the `area`",
        "  row records (DR-022). It is not a sum of drawn shapes: moving one",
        "  instance changes it without changing a single polygon.",
        "- `klt stats`' `total.area_um2` is a different quantity: every layer's own",
        "  area added up, so stacked layers are counted once each. Here it reads",
        f"  {_n(data['klt_stats_area_um2'])} µm² ({_pct(data['klt_stats_area_um2'], total)}",
        "  of the footprint), the union of every drawn layer is",
        f"  {_n(data['any_layer_union_um2'])} µm²",
        f"  ({_pct(data['any_layer_union_um2'], total)}), and the union of the",
        f"  conducting layers alone is {_n(data['conducting_union_um2'])} µm²",
        f"  ({_pct(data['conducting_union_um2'], total)}). The `density` `klt stats`",
        "  reports is the first of these over the footprint, not the fraction of",
        "  the block that is covered.",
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
    args = parser.parse_args(argv)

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
