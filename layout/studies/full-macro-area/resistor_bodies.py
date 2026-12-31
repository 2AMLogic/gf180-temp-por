"""Compare the marked resistor area in the assembled stream with the schematic."""
import math

import klayout.db as kdb

import build_cells
import lvs_reference


def marked_body_area(layout, cell):
    def shapes(layer):
        return kdb.Region(cell.begin_shapes_rec(layout.layer(*layer)))

    body = shapes(build_cells.POLY2) & shapes(build_cells.SAB) & shapes(build_cells.RES_MK)
    return body.merged().area() * layout.dbu**2


def main():
    layout = kdb.Layout()
    layout.read(str(build_cells.CELLS_DIR / "temp_por_top.gds"))

    total = 0.0
    for source, child, _, _ in build_cells.TOP_PLACEMENT:
        cards = build_cells._golden_resistors(f"{source}.spice", source)
        expected = 0.0
        for card in cards.values():
            params = card["params"]
            width = lvs_reference.to_um(params["r_width"])
            length = lvs_reference.to_um(params["r_length"])
            expected += width * length * float(params["m"])
        measured = marked_body_area(layout, layout.cell(child))
        if not math.isclose(measured, expected, rel_tol=0, abs_tol=1e-6):
            raise ValueError(f"{source}: marked body {measured} µm², schematic {expected} µm²")
        print(f"{source:18s} {measured:12.3f} µm²")
        total += expected

    assembled = marked_body_area(layout, layout.top_cell())
    if not math.isclose(assembled, total, rel_tol=0, abs_tol=1e-6):
        raise ValueError(f"assembled body {assembled} µm², schematic sum {total} µm²")
    print(f"{'assembled':18s} {assembled:12.3f} µm²")


if __name__ == "__main__":
    main()
