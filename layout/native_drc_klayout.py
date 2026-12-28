"""KLayout-side helpers for ``native_drc.py`` (run with ``klayout -b -r``).

``-rd mode=empty -rd out=X.gds``
    Write a layout with one empty cell (the category-count baseline).
``-rd mode=plant -rd gds=IN.gds -rd out=X.gds``
    Copy ``IN.gds`` and add one M2.2b violation well outside the block: a
    20 um x 20 um Metal2 plate with a Metal2 line 0.29 um from it. M2.2b asks
    0.30 um next to metal wider and longer than 10 um; the ordinary Metal2
    space rule (M2.2a, 0.28 um) is met, so only M2.2b can see it.
``-rd mode=layers -rd gds=IN.gds -rd out=X.json``
    List the ``layer/datatype`` pairs that carry at least one shape.
"""

import json

import pya

if mode == "empty":  # noqa: F821 -- ``mode``/``out``/``gds`` come from -rd
    ly = pya.Layout()
    ly.dbu = 0.001
    ly.create_cell("empty")
    ly.write(out)  # noqa: F821
elif mode == "plant":  # noqa: F821
    ly = pya.Layout()
    ly.read(gds)  # noqa: F821
    top = ly.top_cell()
    m2 = ly.layer(36, 0)
    x = top.bbox().right + 100_000  # DBU (nm): 100 um clear of the block
    top.shapes(m2).insert(pya.Box(x, 0, x + 20_000, 20_000))
    top.shapes(m2).insert(pya.Box(x + 20_290, 0, x + 20_790, 20_000))
    ly.write(out)  # noqa: F821
elif mode == "layers":  # noqa: F821
    ly = pya.Layout()
    ly.read(gds)  # noqa: F821
    top = ly.top_cell()
    drawn = []
    for index in ly.layer_indexes():
        if not top.begin_shapes_rec(index).at_end():
            info = ly.get_info(index)
            drawn.append(f"{info.layer}/{info.datatype}")
    with open(out, "w") as handle:  # noqa: F821
        json.dump(sorted(drawn), handle)
else:
    raise ValueError(f"unknown mode {mode!r}")  # noqa: F821
