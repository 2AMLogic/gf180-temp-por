#!/usr/bin/env python3
"""Stage `klt sim` request files that `klt pex` can re-point at an extracted DUT.

    python3 sim/pex/build_requests.py <outdir> <slug> [<slug> ...] [--temps -40 27 125]

WHY THIS EXISTS

`klt pex` re-runs a `klt sim` request twice: once as written (schematic DUT)
and once with only the DUT `.include` re-pointed at the netlist it extracted
from the layout. The harness's own testbenches do not have that shape -- each
`testbench/tb_<slug>.spice` is the stimulus fragment with the schematic
netlist pasted in verbatim -- so this script re-expresses the same
experiment as: stimulus fragment + one `.include "dut.spice"`.

It adds no measurement of its own. The deck is composed by the harness's own
`compose_deck`, taken apart by `klt_batch.translate_deck`, grouped by
`klt_batch.group_units`, built by `klt_batch._build_request` and rendered by
`klt_batch.staged_body`, so the analysis, the
`.meas` cards, the PVT grid and the checks come from the experiment's committed
`tb.json` unchanged. The grouping is the harness's one home for that rule, so
a repeated corner -- `--temps 27 27`, or a bench that lists a temperature
twice -- is refused there, before any request file is written; the CLI prints
that refusal as one `error:` line and exits 3.

Each request group is checked and transformed in memory before anything is
written to its directory: a refused group creates nothing there and leaves a
previous request and body as they were. The body and DUT are written first,
the request JSON last.

MECHANICAL EDITS (all visible in the staged files)

1. The stimulus fragment is inlined into `body.spice` followed by one
   `.include "dut.spice"`; `dut.spice` is `design/netlist/<dut>.spice`
   unchanged (`--dut`, default temp_por_top). `sim/pex/measure.py` swaps that
   file per leg.
2. The supply is NOT a corner axis: one request per (temperature, supply),
   `.param vdd_val` a literal in the body. A literal needs no swept axis at
   all, so this holds whatever a given klt version does with one -- which is
   the point: the two klt axes that could carry a lifted `.param`
   (`corners.supply_v`, `corners.params`) have each been mishandled by some
   klt version, and this path depends on neither. `refuse_swept_axis` below
   fails the run if either axis (or a sparse-grid `exclude`) ever reaches a
   staged request.
3. The harness's derived `let`/`print` rows (`m_<name>`, e.g. `v_hys_mv`) are
   reported under their `tb.json` name. In a request with one `analysis` they
   are re-expressed as `.meas tran <name> param='<expr>'` cards, because there
   a klt `expr` measurement cannot read a `.meas` result; in the stepped form
   (`analysis_steps`) the harness has already bound each one to its step's
   `raw_<name>` vector and the row is left as staged. On an `op` analysis klt
   refuses `.meas`, and a whole-vector reduction such as `maximum(v(vdd))` is
   not a `.meas` parameter, so those stay `expr` measurements.

The grid goes out as `klt sim` requests (one per temperature), never as a
hand-rolled ngspice loop.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "sim"))

from harness import corners as corners_mod  # noqa: E402
from harness import klt_batch, runner, testbench  # noqa: E402
from harness.cliutil import EXIT_ENVIRONMENT  # noqa: E402
from harness.pdk import find_pdk  # noqa: E402

VECTOR_FN = re.compile(r"\b(maximum|minimum|mean|sum|length|vector)\s*\(", re.I)
NETLIST_DIR = REPO / "design" / "netlist"


def stimulus_text(path: Path) -> str:
    return path.read_text() + '\n.include "dut.spice"\n'


def refuse_swept_axis(slug: str, request: dict) -> None:
    """Fail the run if a staged request still carries a swept supply axis.

    `stage()` writes `.param vdd_val` as a literal into each request's body
    and emits one request per (temperature, supply), so no supply/parameter
    axis may survive into the request itself (item 2 above).

    Which key a lifted `.param` lands under is an implementation detail of
    `klt_batch._build_request`, and it has moved: it was `corners.supply_v`,
    it is `corners.params` as of #466. Checking both keeps this guard live
    across that move, and across a move back. `exclude` is a sparse-grid
    carve-out, which only exists when the request has such an axis to carve.

    Empty values pass: `{}` / `[]` carry no sweep (that is the state
    `lift_params=()` produces today).
    """
    corners = request.get("corners") or {}
    swept = [k for k in ("supply_v", "params") if corners.get(k)]
    if request.get("exclude"):
        swept.append("exclude")
    if swept:
        raise SystemExit(
            f"{slug}: unexpected swept axis ({', '.join(swept)}); "
            "vdd_val is a literal per request"
        )


def rewrite_derived_rows(request: dict) -> None:
    """Report each derived `let`/`print` row under its `tb.json` name, in the
    form its staged shape lets `klt sim` evaluate.

    The derived rows arrive as top-level `expr` measurements named with the
    deck's `m_` prefix, which comes off here. What happens to the expression
    depends on the shape `klt_batch._build_request` staged:

    - `analysis_steps` (the deck's `.control` block reads a `.meas` result, or
      has more than one analysis): the step's own `raw_<name>` `expr` already
      reads each `.meas` result in control mode, and the top-level row is just
      `s1.raw_<name>`. It stays an `expr` exactly as staged -- a `.meas param`
      card cannot reach a step's plot.
    - one `analysis`: here an `expr` cannot read a `.meas` result, so a scalar
      `let` becomes a `.meas tran <name> param='<expr>'` card. An `op`
      analysis has no sweep for a `.meas` card to search (klt refuses it),
      and a `.meas param=` cannot evaluate a whole-vector reduction
      (`maximum(v(vdd))`): those stay `expr` measurements.
    """
    stepped = "analysis_steps" in request
    kind = (request.get("analysis") or {}).get("kind")
    for m in request["measurements"]:
        if "expr" not in m:
            continue
        m["name"] = m["name"].removeprefix("m_")
        if stepped or kind == "op" or VECTOR_FN.search(m["expr"]):
            continue
        m["spice"] = f".meas tran {m['name']} param='{m.pop('expr')}'"


def stage(slug: str, outdir: Path, temps: list[float] | None, dut: str) -> list[Path]:
    pdk = find_pdk()
    tb = testbench.load(REPO / "sim" / slug / "testbench")
    exp = outdir / slug
    exp.mkdir(parents=True, exist_ok=True)
    stub = exp / "tb_pex.spice"
    stimulus = stimulus_text(tb.directory / "stimulus.spice")
    stub.write_text(stimulus)
    tb = replace(tb, netlist=stub)

    corner_list = corners_mod.resolve_corners(list(tb.corners))
    supplies = corners_mod.supply_points(tb.nominal_supply_v, tb.supply_tolerance)
    points = corners_mod.build_grid(corner_list, temps or list(tb.temperatures_c), supplies)
    init = klt_batch.compat_init_lines()
    units = []
    for p in points:
        text = runner.compose_deck(tb, pdk, p)
        units.append(klt_batch.translate_deck(
            text, key=p.corner_id, log_path=exp / "unused.log", pdk=pdk, deck_dir=exp,
            lift_params=(), extra_init=init))
    cfg = klt_batch.BatchConfig(pdk=pdk, stage_root=exp / "req", evidence_dir=None)
    out = []
    for indices in klt_batch.group_units(units):
        members = [units[i] for i in indices]
        vdd = corners_mod.parse_corner_id(members[0].key)[2]
        name = f"T{members[0].temp_c:g}C_V{vdd}"
        request = klt_batch._build_request(members, pdk, cfg)
        refuse_swept_axis(slug, request)
        rewrite_derived_rows(request)
        req_dir = cfg.stage_root / name
        req_path = req_dir / "request.json"
        body_path = req_dir / request["netlist"]
        # `klt pex` re-points the DUT `.include` in the request's own netlist,
        # so inline the stimulus stub (which holds that include) into body.spice
        lines = klt_batch.staged_body(members[0].body, req_dir).splitlines()
        hit = [i for i, ln in enumerate(lines) if ln.strip().startswith(".include") and "tb_pex.spice" in ln]
        if len(hit) != 1:
            raise SystemExit(f"{body_path}: expected one include of tb_pex.spice, saw {len(hit)}")
        lines[hit[0]:hit[0] + 1] = stimulus.splitlines()
        dut_text = (NETLIST_DIR / f"{dut}.spice").read_text()
        req_dir.mkdir(parents=True, exist_ok=True)
        body_path.write_text("\n".join(lines) + "\n")
        (req_dir / "dut.spice").write_text(dut_text)
        req_path.write_text(json.dumps(request, indent=2) + "\n")
        out.append(req_path)
        print(f"{slug}: {req_path.relative_to(outdir)} ({len(members)} corners)")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("outdir", type=Path)
    ap.add_argument("slugs", nargs="+")
    ap.add_argument("--temps", type=float, nargs="+")
    ap.add_argument("--dut", default="temp_por_top",
                    help="schematic netlist (design/netlist/<dut>.spice) the stimulus instantiates")
    a = ap.parse_args()
    for s in a.slugs:
        try:
            stage(s, a.outdir.resolve(), a.temps, a.dut)
        except klt_batch.BatchError as exc:
            print(f"error: {s}: {exc}", file=sys.stderr)
            return EXIT_ENVIRONMENT
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
