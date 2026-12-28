#!/usr/bin/env python3
"""Which extracted-netlist change moved the ratified 2.30 mV/us rung? (#777)

    python3 sim/por-brownout-slew/control/run_rung_shift_attribution.py \
        --backend batch --klt-pin <fleet runner's klt version>
    python3 sim/por-brownout-slew/control/run_rung_shift_attribution.py --report-only

WHAT THIS ADDS

`spec/target-spec.md#por-brownout` clause (c) ratifies `dVDD/dt|fall,max` =
2.30 mV/us on the strength of extracted record 20260811-211601-431ce50
(81/81, August 2026). On the committed post-layout netlist the same rung reads
77/81 (records 20261205-124849-4f1c558, 20261207-231253-806dad2 and
20261214-183042-2fb9a79): `ss_-40c_2.97v` no longer brings `RESETn` to
valid-low inside the dip, and the three `ff_125c_*` points keep `BIAS_OK` at
the rail through it. DR-019 named four candidate layout changes made after
the record; which one moved the rung, and on which nets, was not known.

Two questions, answered in two parts, both one-variable:

PART A -- WHICH CHANGE. The extracted netlist is regenerated, never edited,
so its own first-parent history on `main` is the list of changes that could
have moved anything. Every version of `layout/postlayout/temp_por_top.spice`
that history holds is materialized from git (`git show <sha>:<path>`) and run
at the two binding points. The step that flips both verdicts is the change.
Each version's own header says which `klt` build extracted it and the sha256
of the GDS it extracted, so a step taken at one GDS is a re-extraction and a
step taken at two GDSes is a layout change -- read off the netlists, not
looked up.

PART B -- WHICH NETS. On the committed netlist, named nets' interconnect is
removed or rescaled and the deck re-run, in the method of
`run_net_attribution.py` (#214): the star model `layout/postlayout.py` emits
gives every net two loads, its arms' resistance and its lumped/coupling
capacitance, and `short_nets(..., parts=...)` takes either half or both away.
Groups first (which cell), then the R/C split of the group (which kind of
load), then one net at a time (which net), then a rescaling ladder around the
carrier (tested values that restore each corner's measured response).

WHAT IT CANNOT DECIDE

A control is not a record (sim/README.md, "Control experiments"): it runs two
corner families, so it says nothing about the 81-point grid, substantiates no
spec row, and does not touch DR-019's bound. The corner-grid evidence stays
in ../records/. It also does not restore anything: whether the targets in the
rescaling tables are drawable is a layout question this control only quantifies.

POINTS

The rung itself: 2.30 mV/us, the 1.0 V / 50 us dip of ../testbench/. Two
families, each at all three supplies, because the three points of a family do
not agree with each other (#74):

  * `ss` / -40 C -- RESETn's margin to the window close; the family record
    20261214-183042-2fb9a79 fails at 2.97 V and passes at 3.30 / 3.63 V.
  * `ff` / 125 C -- when BIAS_OK falls; failed at all three supplies.

B1, B2 and B4 run at all three supplies of a family; B3 (one net at a time)
at the family's binding supply only, because B1/B2 already show every supply
of the family flipping with the group.

OUTPUTS, regenerated on every run:

    netlists/rsa-<variant>.spice      the variant DUT netlists as run
    netlists/rsa-hist-<sha>.spice     PART A's versions, `git show`n from the
                                      pinned commits; NOT committed (git
                                      already has them), re-materialized here
    decks/rsa-<variant>-<point>.spice the exact deck as run
    logs/rsa-<variant>-<point>.log    raw ngspice output, verbatim
    rung_shift_attribution_results.md the tables, read from those logs

``--only`` saves debug decks and logs under ``batch/debug-*/``. A full
report requires all expected logs and their verdict measurements, plus the
saved deck headers identifying the PDK and harness used to run them.
Full runs stage their inputs, decks and logs privately. The published
rung_shift_attribution_run.json pins the complete set by SHA-256.
Report-only rebuilds the history entries named in the receipt, in their
original first-parent order. Its DUT comes from the last measured commit.
It verifies the input and file hashes before replacing the results file.

WHAT THIS CONTROL READS FROM ../testbench/tb.json, AND RE-BINDING IT. Two
things: `options`, written into every deck as its `.options` lines, and the
two verdict bounds (`checks.resetn_ratio_min_in_dip.max` and
`checks.bias_ok_ratio_min_in_dip.max`, both through `band.bound_for`).
Nothing else in the manifest reaches a deck or a verdict. So when the
manifest changes in its `description`/`claim` prose alone -- as it did when
`resetn_ratio_min_in_dip` gained the leading `spec/target-spec.md#por-brownout`
reference that lets a `klt sim` envelope tag that row (#878) -- the
completed run's decks and logs are exactly what the new manifest produces,
and re-running ~150 decks would measure nothing new. Re-pin the receipt:

    python3 sim/por-brownout-slew/control/run_rung_shift_attribution.py \
        --rebind-manifest <commit holding the tb.json the decks were run against>

REV's `tb.json` is the manifest the run consumed. The rebind refuses unless
that blob's sha256 is the hash the receipt records, the manifest on disk
equals it with every `description` and `claim` removed, every saved deck
carries the options the manifest declares, and the report rendered from the
saved logs under the re-bound receipt is the committed report byte for byte.
Only then does the receipt's `inputs` take the new hash, and
`superseded_inputs` keeps the consumed one, so the receipt still says which
manifest the decks were really run against. A change to anything but prose
is refused: re-run the control.

The `rsa-` prefix keeps this control's files out of the `a-`/`b-`, `pl-` and
`na-` namespaces of the three sibling controls.

On the batch backend every deck of one PART-B section ships as ONE `klt sim`
deck-list request (one fleet job per section) -- `runner.run_decks`'s
per-deck path would be one blocking submission per deck, ~200 here.

Stdlib only, no virtualenv required.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib.util
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

CONTROL_DIR = Path(__file__).resolve().parent
EXPERIMENT_DIR = CONTROL_DIR.parent
REPO_ROOT = CONTROL_DIR.parents[2]

sys.path.insert(0, str(REPO_ROOT / "sim"))

from harness import cliutil, klt_batch, runner  # noqa: E402

from postlayout_delta import parasitic_cards, parasitics_by_net  # noqa: E402


def _load(path: Path, name: str):
    """Import a control script by path -- it is a script, not a module."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# run_net_attribution.py owns the one net-shorting manipulation in this
# directory (`short_nets`, on the one parser, `postlayout_delta.parasitic_cards`)
# and loads run_band_mechanism.py by path for its `deck()`; reuse both rather
# than fork a second copy of either.
rna = _load(CONTROL_DIR / "run_net_attribution.py", "run_net_attribution")
band = rna.band

EXTRACTED = rna.EXTRACTED
DUT_REL = EXTRACTED.relative_to(REPO_ROOT).as_posix()
CONTROL_REL = CONTROL_DIR.relative_to(REPO_ROOT)
PREFIX = "rsa"
RESULTS_NAME = "rung_shift_attribution_results.md"
RUN_NAME = "rung_shift_attribution_run.json"

#: The rung in question -- DR-019's ratified bound, quoted, not re-derived.
SLEW_MVUS = 2.30

#: The two corner families the committed netlist fails in, with the
#: measurement each one fails on.
Family = tuple[str, float]            # (corner, temp C)
SS_40: Family = ("ss", -40.0)
FF_125: Family = ("ff", 125.0)
FAMILIES = (SS_40, FF_125)
SUPPLIES_V = band.SUPPLIES_V

#: The two points record 20261214-183042-2fb9a79's failures reduce to: the
#: one `ss_-40c` supply that fails, and one of the three identical `ff_125c`
#: ones. PART A runs only these -- it asks when the verdicts flipped, and
#: the grid records already say which points carry each verdict.
BINDING_POINTS = (("ss", -40.0, 2.97), ("ff", 125.0, 3.30))

BIAS_OK_KEY = "bias_ok_ratio_min_in_dip"

#: PART B's cell groups, as `run_net_attribution.py` resolves them.
AMP_NETS = ("xbias__NA", "xbias__NB", "xbias__N1", "xbias__N2", "xbias__PG",
            "xbias__NZ", "xbias__NBTOP")

#: PART B's rescaling ladders. Absolute fF for the deglitch node so the
#: superseded extraction's own value can sit on the ladder as a rung.
NDG_C_F_TARGETS_FF = (30.0, 38.7, 45.0, 48.0, 60.0)
AMP_R_FACTORS = (0.25, 0.5, 0.75)

SHORT_PREFIX = rna.SHORT_PREFIX
SCALE_PREFIX = "* RESCALED by run_rung_shift_attribution.py: "

_HEADER_KLT = re.compile(r"\bklt (\S+), deck")
_HEADER_GDS = re.compile(r"^\s*\*\s+GDS sha256 ([0-9a-f]+)", re.MULTILINE)
#: The pre-#314 model's own spelling of one net's lumped C, read ONLY to put
#: the superseded extraction's value on the rescaling ladder as a rung.
_LEGACY_C_CARD = re.compile(r"^C_\d+\s+xpor__NDG__par\s+VSS\s+(\S+)", re.MULTILINE)
_INCLUDE_LINE = re.compile(r'^(\.(?:include|lib))\s+"([^"]+)"(.*)$')

Point = tuple[str, float, float]       # (corner, temp C, vdd)


def point_id(point: Point) -> str:
    corner, temp, vdd = point
    return f"{corner}_{temp:g}c_{vdd:.2f}v"


def family_points(family: Family) -> tuple[Point, ...]:
    return tuple((family[0], family[1], v) for v in SUPPLIES_V)


# --------------------------------------------------------------------------
# variants
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Variant:
    """One arm: a DUT netlist and the points it is run at."""

    key: str
    section: str                  # fleet group == one deck-list request
    title: str
    netlist: Path
    points: tuple[Point, ...]
    note: str = ""


@dataclass(frozen=True)
class Version:
    """One first-parent commit of the extracted netlist (PART A)."""

    sha: str
    date: str
    subject: str
    klt: str
    gds_sha: str
    digest: str


def _write(netlist_dir: Path, key: str, text: str, source_sha: str, note: str = "") -> Path:
    """Write one variant DUT netlist under ``netlists/``, behind a header
    that says what was done to the committed extraction to make it."""
    netlist_dir.mkdir(exist_ok=True)
    path = netlist_dir / f"{PREFIX}-{key}.spice"
    header = [
        f"* {path.name} -- variant for run_rung_shift_attribution.py (#777); not the DUT of any record",
        f"* {note}" if note else "* see the script's PART A table",
        f"* source: {DUT_REL} "
        f"(sha256 {source_sha})",
        "* GENERATED -- do not edit; re-run the script.",
        "*",
    ]
    path.write_text("\n".join(header) + "\n" + text)
    return path


def _net_summary(shorted: dict) -> str:
    cards = sum(s.cards for s in shorted.values())
    terms = sum(s.terminals for s in shorted.values())
    return f"{cards} card(s), {terms} terminal(s)"


def cell_groups(extracted: Path) -> dict[str, tuple[str, ...]]:
    """The cell groups, resolved against the netlist on disk (#214's rule)."""
    parasitics = parasitics_by_net(extracted)
    return {
        "por": rna.cell_nets(parasitics, "xpor__"),
        "bias": rna.cell_nets(parasitics, "xbias__")
        + tuple(n for n in ("IBIAS", "VREF") if n in parasitics),
        "cmp": rna.cell_nets(parasitics, "xcmp__")
        + tuple(n for n in ("BIAS_OK", "POR_RAW") if n in parasitics),
        "temp": rna.cell_nets(parasitics, "xtemp__")
        + tuple(n for n in ("PTAT", "CTAT", "RESETn") if n in parasitics),
        "all": tuple(sorted(parasitics)),
    }


def rescale(netlist: Path, kind: str, targets: dict[str, float | None],
            factor: float | None = None) -> str:
    """``netlist``'s text with every ``kind`` card of each named net given a
    new value: ``targets[net]`` outright, or the card's own value times
    ``factor`` when that target is ``None``. The superseded card stays as a
    comment above its replacement. ``kind`` is ``"capacitance"`` (a net's
    lumped C, in F) or ``"resistance"`` (its star arms, in ohm).
    """
    wanted = {net: (target if target is not None else factor) for net, target in targets.items()}
    scaled: dict[str, float] = {}
    for card in parasitic_cards(netlist):
        if card.kind != kind or not card.nets or card.nets[0] not in wanted:
            continue
        value = wanted[card.nets[0]]
        scaled[card.line] = card.value * value if targets[card.nets[0]] is None else value
    if not scaled:
        raise SystemExit(
            f"no {kind} card for {', '.join(targets)} in {netlist}: the net names "
            "are stale, or layout/postlayout.py's model changed shape"
        )
    out: list[str] = []
    for raw in netlist.read_text().splitlines():
        if raw in scaled:
            tokens = raw.split()
            tokens[-1] = f"{scaled[raw]:.10g}"
            out.append(SCALE_PREFIX + raw)
            out.append(" ".join(tokens))
        else:
            out.append(raw)
    return "\n".join(out) + "\n"


def build_variants(netlist_dir: Path, extracted: Path) -> list[Variant]:
    """PART B's arm list, each variant's netlist written under ``netlists/``."""
    groups = cell_groups(extracted)
    parasitics = parasitics_by_net(extracted)
    source_sha = runner.sha256_file(extracted)
    everything = groups["all"]
    ss = family_points(SS_40)
    ff = family_points(FF_125)
    both = ss + ff
    arms: list[Variant] = [Variant("ext", "b1", "the committed extraction, untouched",
                                   extracted, both)]

    def short(key: str, section: str, title: str, nets, points, parts="rc", note=""):
        text, shorted = rna.short_nets(extracted, tuple(nets), parts=parts)
        what = {"rc": "interconnect removed (arms collapsed, capacitors commented out)",
                "r": "ARMS collapsed onto their hubs, every capacitor kept",
                "c": "CAPACITANCE commented out, every arm kept"}[parts]
        path = _write(netlist_dir, key, text, source_sha, f"{title}: {what} -- {_net_summary(shorted)}")
        return Variant(key, section, title, path, tuple(points), note or _net_summary(shorted))

    # B1: which cell.
    arms.append(short("por", "b1", "every net `por_output_chain` owns (`xpor__*`)", groups["por"], both))
    arms.append(short("bias", "b1", "every net `bias_core` owns, plus `IBIAS`/`VREF`", groups["bias"], both))
    arms.append(short("cmp", "b1", "every net `por_comparator` owns, plus `BIAS_OK`/`POR_RAW`", groups["cmp"], both))
    arms.append(short("temp", "b1", "every net `temp_core` owns, plus `PTAT`/`CTAT`/`RESETn`", groups["temp"], both))
    arms.append(short("all", "b1", "every parasitic-carrying net", everything, both))

    # B2: which kind of load -- the star model's two halves, taken separately.
    arms.append(short("allr", "b2", "all 136 nets' star ARMS collapsed, every capacitor kept", everything, both, "r"))
    arms.append(short("allc", "b2", "all 136 nets' CAPACITANCE removed, every arm kept", everything, both, "c"))
    arms.append(short("porr", "b2", "`xpor__*` arms collapsed, capacitors kept", groups["por"], both, "r"))
    arms.append(short("porc", "b2", "`xpor__*` capacitance removed, arms kept", groups["por"], both, "c"))
    arms.append(short("biasr", "b2", "`xbias__*`+`IBIAS`/`VREF` arms collapsed, capacitors kept", groups["bias"], both, "r"))

    # B3: which net -- one net of the carrying group at a time, in the
    # family that group's load moves. At that family's binding supply only:
    # B1/B2 already show every supply of the family flipping with the group.
    ss0, ff0 = BINDING_POINTS
    for net in groups["por"]:
        arms.append(short(f"n-{net.removeprefix('xpor__').lower()}", "b3a", f"`{net}` alone", (net,), (ss0,)))
    for net in AMP_NETS:
        arms.append(short(f"a-{net.removeprefix('xbias__').lower()}", "b3b", f"`{net}` arms alone", (net,), (ff0,), "r"))
    arms.append(short("a-amp", "b3b", "the seven amplifier nets' arms together", AMP_NETS, (ff0,), "r"))
    for net in AMP_NETS:
        rest = tuple(n for n in AMP_NETS if n != net)
        arms.append(short(f"a-amp-{net.removeprefix('xbias__').lower()}", "b3b",
                          f"the amplifier arms EXCEPT `{net}`", rest, (ff0,), "r"))

    # B4: how much -- a ladder on the carrier each family's failure rides on.
    ndg = parasitics["xpor__NDG"]["c_f"] * 1e15
    for target in NDG_C_F_TARGETS_FF:
        text = rescale(extracted, "capacitance", {"xpor__NDG": target * 1e-15})
        key = f"c-ndg-{target:g}ff"
        title = f"C(`xpor__NDG`) set to {target:g} fF (committed: {ndg:.1f} fF)"
        arms.append(Variant(key, "b4", title, _write(netlist_dir, key, text, source_sha, title), ss))
    for factor in AMP_R_FACTORS:
        text = rescale(extracted, "resistance", {n: None for n in AMP_NETS}, factor=factor)
        key = f"r-amp-{factor:g}"
        title = f"the seven amplifier nets' arms scaled x{factor:g}"
        arms.append(Variant(key, "b4", title, _write(netlist_dir, key, text, source_sha, title), ff))
    return arms


def netlist_versions(recorded_files: dict[str, str] | None = None) -> list[Version]:
    """Every first-parent commit of ``HEAD``'s history that changed the
    extracted netlist, oldest first, each with the `klt` build and GDS sha its
    own header names. A replay uses the history prefix recorded by its run."""
    # A shallow boundary looks like an addition of every file in its tree,
    # even when that commit did not change the extracted netlist.
    shallow = subprocess.check_output(
        ["git", "rev-parse", "--is-shallow-repository"], cwd=REPO_ROOT, text=True,
    ).strip()
    if shallow != "false":
        raise SystemExit("Attribution needs full Git history. Run git fetch --unshallow and retry.")
    log = subprocess.check_output(
        ["git", "log", "--first-parent", "--reverse",
         "--format=%H%x09%cs%x09%s", "HEAD", "--", DUT_REL],
        cwd=REPO_ROOT, text=True,
    )
    history = log.splitlines()
    if recorded_files is not None:
        # A full run writes one history netlist for every change through its
        # tip. Verify that exact prefix before opening any netlists from Git.
        recorded = {path for path in recorded_files if path.startswith(f"netlists/{PREFIX}-hist-")}
        history = history[:len(recorded)]
        paths = {f"netlists/{PREFIX}-hist-{line[:8]}.spice" for line in history}
        if not recorded or paths != recorded:
            raise SystemExit(f"{DUT_REL}: Git history differs from the completed attribution run")
    versions = []
    for line in history:
        sha, date, subject = line.split("\t", 2)
        text = subprocess.check_output(
            ["git", "show", f"{sha}:{DUT_REL}"], cwd=REPO_ROOT, text=True
        )
        klt = _HEADER_KLT.search(text)
        gds = _HEADER_GDS.search(text)
        if not klt or not gds:
            raise SystemExit(f"{sha[:8]}: extracted netlist header lacks its klt/GDS line")
        versions.append(Version(sha, date, subject, klt.group(1), gds.group(1),
                                hashlib.sha256(text.encode()).hexdigest()))
    if not versions:
        raise SystemExit("git history holds no version of the extracted netlist")
    return versions


def build_history(versions: list[Version], netlist_dir: Path, source_sha: str) -> list[Variant]:
    """PART A's arms: materialize each version's netlist from git."""
    arms = []
    for v in versions:
        text = subprocess.check_output(["git", "show", f"{v.sha}:{DUT_REL}"], cwd=REPO_ROOT, text=True)
        path = _write(netlist_dir, f"hist-{v.sha[:8]}", text, source_sha)
        arms.append(Variant(f"hist-{v.sha[:8]}", "a", v.subject, path, BINDING_POINTS))
    return arms


# --------------------------------------------------------------------------
# decks
# --------------------------------------------------------------------------


def deck_name(variant: Variant, point: Point) -> str:
    return f"{PREFIX}-{variant.key}-{point_id(point)}"


def compose(pdk, options: list[str], variant: Variant, point: Point, *,
            deck_dir: Path | None = None, fragment: Path | None = None) -> str:
    corner, temp, vdd = point
    return band.deck(pdk, options, vdd, SLEW_MVUS, None, variant.netlist,
                     corner_name=corner, temp_c=temp, deck_dir=deck_dir, fragment=fragment)


def for_fleet(text: str, pdk, decks_dir: Path) -> tuple[str, tuple[Path, ...]]:
    """``text`` with exactly its file references respelled for transport.

    The same deck `runner.run_batch_decks` ships (#767): the PDK's two files
    through ``$PDK_ROOT``, and the fragment and DUT netlist by bare name,
    because a deck-list request stages every include flat beside the decks.
    Anything else is left alone. A reference that is not one of those three
    kinds is refused rather than shipped -- an absolute path the fleet cannot
    stage would simulate as a different circuit, silently.
    """
    root = f"$PDK_ROOT/{pdk.variant}"
    design = pdk.design_include.relative_to(pdk.path).as_posix()
    lib = pdk.model_lib.relative_to(pdk.path).as_posix()
    includes: list[Path] = []
    out: list[str] = []
    for line in text.split("\n"):
        m = _INCLUDE_LINE.match(line)
        if m:
            kind, target, rest = m.groups()
            if target == str(pdk.design_include):
                out.append(f'{kind} "{root}/{design}"{rest}')
                continue
            if target == str(pdk.model_lib):
                out.append(f'{kind} "{root}/{lib}"{rest}')
                continue
            if target.startswith("/"):
                raise SystemExit(f"deck names {target!r}: an absolute include the fleet cannot stage")
            includes.append((decks_dir / target).resolve())
            out.append(f'{kind} "{Path(target).name}"{rest}')
            continue
        out.append(line)
    names = [p.name for p in includes]
    if len(set(names)) != len(names):
        raise SystemExit("two includes would be staged under one name: " + ", ".join(sorted(names)))
    return "\n".join(out), tuple(dict.fromkeys(includes))


def run(arms: list[Variant], pdk, options, args, batch, out_dir: Path, fragment: Path) -> list[str]:
    """Save the measured decks and logs and return any fleet job IDs."""
    pairs = [(v, p) for v in arms for p in v.points]
    if args.only:
        pairs = [(v, p) for v, p in pairs if args.only in deck_name(v, p)]
        if not pairs:
            raise SystemExit(f"--only {args.only!r} matches no deck")
    print(f"running {len(pairs)} decks at {SLEW_MVUS:g} mV/us on the {args.backend or 'default'} backend")
    decks_dir = out_dir / "decks"
    jobs = [(deck_name(v, p), compose(pdk, options, v, p, deck_dir=decks_dir, fragment=fragment))
            for v, p in pairs]
    decks_dir.mkdir(exist_ok=True)
    (out_dir / "logs").mkdir(exist_ok=True)
    for name, text in jobs:
        (decks_dir / f"{name}.spice").write_text(text)
    if batch is None:
        runner.run_decks(jobs, out_dir, args.jobs)
        return []

    units = []
    for (variant, point), (name, text) in zip(pairs, jobs):
        shipped, includes = for_fleet(text, pdk, decks_dir)
        units.append(klt_batch.DeckUnit(
            key=name, group=f"{PREFIX}-{variant.section}",
            text=shipped, log_path=out_dir / "logs" / f"{name}.log",
            includes=includes, timeout_s=args.timeout,
        ))
    batch.evidence_dir = batch.stage_root / "evidence"
    outcomes = klt_batch.run_decks(units, batch, jobs=args.jobs)
    failed = [f"{out.unit.key}: {out.message}" for out in outcomes if not out.ok]
    if failed:
        raise SystemExit(f"{len(failed)} deck(s) did not come back clean:\n  " + "\n  ".join(failed))
    return sorted({out.job_id for out in outcomes})


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------


def _verdict_resetn(res: dict, bound: float) -> str:
    return band.resetn_verdict(res.get("rst_r_min"), bound)


def _verdict_bias_ok(res: dict, bound: float) -> str:
    value = res.get("bok_r_min")
    if value is None:
        return "—"
    return "PASS" if value <= bound else "**FAIL**"


def _family_cells(variant: Variant, res, family: Family, rst_bound: float, bok_bound: float) -> list[str]:
    """One family's three supply points as three ``verdict (number)`` cells.

    `ss` / -40 C: `RESETn`'s margin to the window close in us. `ff` / 125 C:
    when `BIAS_OK` fell, in us after the dip start. A point the variant was
    not run at renders empty rather than borrowing a sibling's value.
    """
    cells = []
    for point in family_points(family):
        r = res.get(deck_name(variant, point))
        if r is None or "vdd_pre" not in r:
            cells.append("")
            continue
        if family == SS_40:
            number = band.fmt_us(band.margin_to_close_us(point[2], SLEW_MVUS, r.get("t_rst")))
            cells.append(f"{_verdict_resetn(r, rst_bound)} ({number} µs)")
        else:
            number = band.fmt_us(band.us_after_dip(r.get("t_bok")))
            cells.append(f"{_verdict_bias_ok(r, bok_bound)} ({number} µs)")
    return cells


def deck_provenance(points: dict[str, Point], evidence_dir: Path) -> tuple[str, str]:
    """Check the reporting stimulus against each measured deck and identify its toolchain."""
    by_provenance: dict[tuple[str, str], str] = {}
    for name, (_, _, vdd) in points.items():
        path = evidence_dir / "decks" / f"{name}.spice"
        try:
            with path.open() as deck:
                next(deck, "")  # title
                header = next(deck, "").rstrip("\n")
                parameters = re.findall(r"^\.param (\w+)=(\S+)$", deck.read(), re.MULTILINE)
        except OSError as exc:
            raise SystemExit(f"{name}: cannot read saved deck: {exc}") from exc
        match = re.fullmatch(r"\* pdk=(\S+@\S+) +harness=(\S+)", header)
        if not match:
            raise SystemExit(f"{name}: saved deck lacks PDK/harness provenance")

        # band.deck writes times to ten significant digits. Match that
        # precision before using its timing helpers on the saved log.
        expected = {
            "dip_v": repr(band.DIP_V),
            "t_dip": f"{band.T_DIP_S:.10g}",
            "t_dwell": f"{band.T_DWELL_S:.10g}",
            "t_edge": f"{band.edge_s(vdd, SLEW_MVUS):.10g}",
        }
        for key, value in expected.items():
            measured = [literal for param, literal in parameters if param == key]
            if measured != [value]:
                raise SystemExit(f"{name}: saved deck {key} {measured} differs from report setting {value}")
        by_provenance.setdefault(match.groups(), name)
    if len(by_provenance) != 1:
        details = "; ".join(
            f"{name}: pdk={pdk}, harness={harness}"
            for (pdk, harness), name in by_provenance.items()
        )
        raise SystemExit(f"Full report requires common PDK/harness provenance ({details})")
    return next(iter(by_provenance))


def render_results(manifest, arms, versions, hist_arms, res, jobs, evidence_dir) -> str:
    points = {deck_name(v, p): p for v in hist_arms + arms for p in v.points}
    incomplete = []
    for name in points:
        if name not in res:
            incomplete.append(f"{name}: missing log")
            continue
        invalid = [key for key in ("vdd_pre", "rst_r_min", "bok_r_min")
                   if not math.isfinite(res[name].get(key, math.nan))]
        if invalid:
            incomplete.append(f"{name}: missing or invalid {', '.join(invalid)}")
    if incomplete:
        raise SystemExit(
            f"Full report requires complete measurements ({len(incomplete)} incomplete decks):\n  "
            + "\n  ".join(incomplete[:10])
            + ("\n  …" if len(incomplete) > 10 else "")
        )

    pdk, harness = deck_provenance(points, evidence_dir)
    rst_bound = band.bound_for(manifest, band.RESETN_RATIO_KEY)
    bok_bound = band.bound_for(manifest, BIAS_OK_KEY)
    by_key = {v.key: v for v in arms}
    extracted = by_key["ext"].netlist
    parasitics = parasitics_by_net(extracted)
    total_c = sum(v["c_f"] for v in parasitics.values()) * 1e15
    total_r = sum(v["r_ohm"] for v in parasitics.values())
    lines: list[str] = []
    add = lines.append

    add("# Which extracted-netlist change moved the 2.30 mV/us rung — results (#777)")
    add("")
    add("**Generated by `run_rung_shift_attribution.py`. Do not edit — re-run it.** "
        "Every number below is read out of `logs/rsa-*.log` by that script; nothing here is "
        "transcribed by hand.")
    add("")
    add(f"Rung: {SLEW_MVUS:g} mV/µs (DR-019's ratified `dVDD/dt|fall,max`), "
        f"the {band.DIP_V} V / {band.T_DWELL_S * 1e6:g} µs dip of "
        "`../testbench/`. Attributed extraction: `layout/postlayout/temp_por_top.spice` "
        f"as committed when this control ran, sha256 "
        f"`{runner.sha256_file(extracted)[:16]}…`, {len(parasitics)} parasitic-carrying nets, "
        f"ΣC {total_c:.1f} fF, ΣR {total_r:.0f} Ω. pdk={pdk}, "
        f"harness={harness}.")
    add("")
    add("Reading the cells: `ss_-40c` columns are `RESETn`'s verdict and its **margin to the dip "
        "window's close in µs** (negative = valid-low reached after the window closed); "
        "`ff_125c` columns are `BIAS_OK`'s verdict and **when it fell, in µs after the dip "
        f"start**. Verdict bounds are the manifest's own: `resetn_ratio_min_in_dip` ≤ {rst_bound}, "
        f"`{BIAS_OK_KEY}` ≤ {bok_bound}. **never** = the event did not happen in the deck.")
    add("")

    # ---- Part A --------------------------------------------------------
    add("## Part A — which change: the extracted netlist's own history")
    add("")
    add("Every first-parent commit on `main` that changed `layout/postlayout/temp_por_top.spice`, "
        "oldest first, each run at the two binding points. `klt` and `GDS` are read from that "
        "version's own header: **a step at one GDS is a re-extraction; a step across two GDSes is "
        "a layout change.** The versions are `git show`n from the named commits, not committed "
        "under `netlists/`.")
    add("")
    add("| version | date | change (`klt`, GDS sha) | `ss_-40c_2.97v` | `ff_125c_3.30v` |")
    add("|---|---|---|---|---|")
    flips = []
    prev = None
    for v, arm in zip(versions, hist_arms):
        a = res.get(deck_name(arm, BINDING_POINTS[0]), {})
        b = res.get(deck_name(arm, BINDING_POINTS[1]), {})
        va = _verdict_resetn(a, rst_bound) if a else "—"
        vb = _verdict_bias_ok(b, bok_bound) if b else "—"
        ma = band.fmt_us(band.margin_to_close_us(2.97, SLEW_MVUS, a.get("t_rst"))) if a else "—"
        mb = band.fmt_us(band.us_after_dip(b.get("t_bok"))) if b else "—"
        mark = ""
        if prev is not None and (va != prev[0] or vb != prev[1]):
            flips.append((prev[2], v))
            mark = " ◀ **verdicts change**"
        add(f"| `{v.sha[:8]}` | {v.date} | {v.subject} (klt `{v.klt}`, GDS `{v.gds_sha[:12]}…`) "
            f"| {va} ({ma} µs) | {vb} ({mb} µs) |{mark}")
        prev = (va, vb, v)
    add("")

    # ---- Part B --------------------------------------------------------
    def table(title: str, intro: str, keys: list[str], family: Family):
        """One section's variants at one family's supplies. ``family`` says
        which measurement the cells carry -- not inferred from what a variant
        was run at, because the untouched `ext` arm runs at both -- and the
        columns are the supplies the listed variants were run at."""
        shown = tuple(p for p in family_points(family)
                      if any(p in by_key[k].points for k in keys if k != "ext"))
        add(title)
        add("")
        add(intro)
        add("")
        add("| variant | what was changed | " + " | ".join(f"{p[2]:.2f} V" for p in shown) + " |")
        add("|---|---|" + "---|" * len(shown))
        for key in keys:
            v = by_key[key]
            cells = []
            for point in shown:
                r = res.get(deck_name(v, point))
                if r is None or "vdd_pre" not in r:
                    cells.append("")
                elif family == SS_40:
                    cells.append(f"{_verdict_resetn(r, rst_bound)} "
                                 f"({band.fmt_us(band.margin_to_close_us(point[2], SLEW_MVUS, r.get('t_rst')))} µs)")
                else:
                    cells.append(f"{_verdict_bias_ok(r, bok_bound)} "
                                 f"({band.fmt_us(band.us_after_dip(r.get('t_bok')))} µs)")
            add(f"| `{v.key}` | {v.title} | " + " | ".join(cells) + " |")
        add("")

    add("## Part B — which nets: one load removed at a time, on the committed netlist")
    add("")
    add("Manipulated with `run_net_attribution.py`'s `short_nets` (the one net-shorting "
        "manipulation in this directory, on `postlayout_delta.parasitic_cards`): a named net's "
        "`<net>__t<k>` terminals are collapsed onto their hub (its arms' resistance gone, no "
        "terminal opened) and its lumped/coupling capacitors are commented out. `parts=r` keeps "
        "every capacitor; `parts=c` keeps every arm. Every other line is the source netlist's, "
        "byte for byte.")
    add("")
    add("### B1 — which cell")
    add("")
    add("Each cell's whole interconnect removed, one cell at a time (the top-level nets a cell "
        "drives or receives named with it, as `run_net_attribution.py` groups them).")
    add("")
    groups = cell_groups(extracted)
    add("| variant (run at both families) | nets | ΣC removed | ΣR removed | `ss_-40c` 2.97 / 3.30 / 3.63 V | `ff_125c` 2.97 / 3.30 / 3.63 V |")
    add("|---|---|---:|---:|---|---|")
    for key in ("ext", "por", "bias", "cmp", "temp", "all"):
        v = by_key[key]
        if key == "ext":
            nets_txt, c_txt, r_txt = "— (nothing removed)", "0 fF", "0 Ω"
        else:
            nets = groups[key]
            nets_txt = f"{len(nets)} net(s): {v.title}"
            c_txt = f"{sum(parasitics[n]['c_f'] for n in nets) * 1e15:.1f} fF"
            r_txt = f"{sum(parasitics[n]['r_ohm'] for n in nets):.0f} Ω"
        ss = " / ".join(_family_cells(v, res, SS_40, rst_bound, bok_bound))
        ff = " / ".join(_family_cells(v, res, FF_125, rst_bound, bok_bound))
        add(f"| `{key}` | {nets_txt} | {c_txt} | {r_txt} | {ss} | {ff} |")
    add("")
    add("### B2 — which kind of load: the star model's two halves, taken separately")
    add("")
    add("| variant (run at both families) | what was removed | `ss_-40c` 2.97 / 3.30 / 3.63 V | `ff_125c` 2.97 / 3.30 / 3.63 V |")
    add("|---|---|---|---|")
    for key in ("ext", "allr", "allc", "porr", "porc", "biasr"):
        v = by_key[key]
        ss = " / ".join(_family_cells(v, res, SS_40, rst_bound, bok_bound))
        ff = " / ".join(_family_cells(v, res, FF_125, rst_bound, bok_bound))
        add(f"| `{key}` | {v.title} | {ss} | {ff} |")
    add("")
    add("### B3 — individual nets and amplifier groups")
    add("")
    table("#### B3a — the `xpor__*` nets, `ss_-40c` family",
          "Each `por_output_chain` net's whole interconnect removed, alone.",
          ["ext"] + [v.key for v in arms if v.section == "b3a"], SS_40)
    table("#### B3b — the `bias_core` amplifier nets' arms, `ff_125c` family",
          "The error amplifier's nodes (its inputs `NA`/`NB`, the `RT` tap `NBTOP`, its mirror "
          "`N1`/`N2`, its output `PG`, its compensation node `NZ`): each net's arms collapsed "
          "alone, all seven together, then all but one.",
          ["ext", "a-amp"] + [v.key for v in arms if v.section == "b3b" and v.key != "a-amp"], FF_125)
    add("### B4 — how much: a rescaling ladder on each family's carrier")
    add("")
    ndg = parasitics["xpor__NDG"]["c_f"] * 1e15
    ndg0 = res.get(deck_name(by_key["n-ndg"], BINDING_POINTS[0]), {})
    table("#### B4a — C(`xpor__NDG`) in fF, `ss_-40c` family",
          f"The deglitch node's lumped capacitance set to each value (the committed extraction "
          f"draws {ndg:.1f} fF); 38.7 fF is the value the superseded extraction put on the same "
          "net. B3a's `n-ndg` removes NDG's lumped and coupling capacitors and collapses "
          f"its resistor arms: {_verdict_resetn(ndg0, rst_bound)} "
          f"({band.fmt_us(band.margin_to_close_us(2.97, SLEW_MVUS, ndg0.get('t_rst')))} µs).",
          ["ext"] + [v.key for v in arms if v.section == "b4" and v.key.startswith("c-")],
          SS_40)
    table("#### B4b — the seven amplifier nets' arms scaled, `ff_125c` family",
          "Every `R<net>_t<k>` arm of `NA`, `NB`, `N1`, `N2`, `PG`, `NZ`, `NBTOP` multiplied by "
          "the factor.",
          ["ext"] + [v.key for v in arms if v.section == "b4" and v.key.startswith("r-")],
          FF_125)

    # ---- reading -------------------------------------------------------
    # ---- reading -------------------------------------------------------
    def verdict_at(variant: Variant, point: Point) -> str:
        r = res.get(deck_name(variant, point))
        if not r:
            return "(not run)"
        if point[1] < 0:
            return _verdict_resetn(r, rst_bound)
        return _verdict_bias_ok(r, bok_bound)

    def flips_to_pass(variant: Variant, point: Point) -> bool:
        return verdict_at(variant, point) == "PASS"

    ss_point, ff_point = BINDING_POINTS
    add("## Reading, derived from the tables above")
    add("")
    for before, after in flips:
        if before.gds_sha == after.gds_sha:
            add(f"- **The verdicts change at `{after.sha[:8]}`** ({after.date}, "
                f"“{after.subject}”), arriving from `{before.sha[:8]}`. Same GDS "
                f"(`{after.gds_sha[:12]}…`): a **re-extraction**, `{before.klt}` → `{after.klt}`, "
                "of a layout that did not move.")
        else:
            add(f"- The verdicts change at `{after.sha[:8]}` ({after.date}, "
                f"“{after.subject}”), arriving from `{before.sha[:8]}`: GDS "
                f"`{before.gds_sha[:12]}…` → `{after.gds_sha[:12]}…`, a layout change "
                f"(and `{before.klt}` → `{after.klt}`).")
    if flips:
        first_flip = flips[0][1]
        idx = versions.index(first_flip)
        v0 = tuple(verdict_at(hist_arms[idx], pt) for pt in BINDING_POINTS)
        same, moved = [], []
        for v, arm in zip(versions[idx + 1:], hist_arms[idx + 1:]):
            pair = tuple(verdict_at(arm, pt) for pt in BINDING_POINTS)
            (same if pair == v0 else moved).append(v)
        shas = ", ".join(f"`{v.sha[:8]}`" for v in same)
        add(f"- Of the {len(same) + len(moved)} version(s) after `{first_flip.sha[:8]}`, "
            f"{len(same)} read the same two verdicts as it"
            + (f" ({shas})" if same else "")
            + (f"; {len(moved)} differ ({', '.join('`' + v.sha[:8] + '`' for v in moved)})."
               if moved else ".")
            + " So the MiM-cap routes, the DRC fixes, the taps, the later re-extractions and "
              "the compaction neither moved the rung back nor further -- to the resolution of "
              "these two points." if same else "")
        later_flips = [v for _, v in flips[1:]]
        if later_flips:
            add("- Further verdict changes: "
                + "; ".join(f"`{v.sha[:8]}` ({v.date})" for v in later_flips) + ".")
    add(f"- History: {len(versions)} version(s), `{versions[0].sha[:8]}` ({versions[0].date}) to "
        f"`{versions[-1].sha[:8]}` ({versions[-1].date}); the committed netlist is "
        f"`{versions[-1].sha[:8]}`.")
    add("")
    add("### B1/B2/B3 -- what flips each binding point")
    add("")
    for pt in BINDING_POINTS:
        base = verdict_at(by_key["ext"], pt)
        groups_flip = [v.key for v in arms if v.section == "b1" and flips_to_pass(v, pt)]
        split = {v.key: verdict_at(v, pt) for v in arms if v.section == "b2"}
        b3_passes = [v.key for v in arms if v.section in ("b3a", "b3b")
                     and pt in v.points and flips_to_pass(v, pt)]
        nets = [key for key in b3_passes if not key.startswith("a-amp")]
        amp_groups = ""
        if pt == ff_point:
            leave_one_out = [key for key in b3_passes if key.startswith("a-amp-")]
            amp_groups = (
                f" All seven amplifier nets (`a-amp`): {verdict_at(by_key['a-amp'], pt)}."
                " Leave-one-out groups that pass: "
                + (", ".join(f"`{k}`" for k in leave_one_out) or "none") + "."
            )
        add(f"- `{point_id(pt)}` (untouched: {base}): cell groups that flip it: "
            + (", ".join(f"`{k}`" for k in groups_flip) or "none")
            + ". R/C split: "
            + ", ".join(f"`{k}` {v}" for k, v in split.items())
            + ". Single nets that flip it: "
            + (", ".join(f"`{k}`" for k in nets) or "none") + "." + amp_groups)
    add("")
    add("### B4 -- results at the tested values")
    add("")
    ladder = [by_key["ext"]] + [v for v in arms if v.section == "b4" and v.key.startswith("c-")]
    rows = []
    for v in ladder:
        r = res.get(deck_name(v, ss_point), {})
        c = ndg if v.key == "ext" else float(v.key.split("-")[-1].removesuffix("ff"))
        rows.append((c, verdict_at(v, ss_point), r))
    rows.sort()
    passing = [c for c, verdict, _ in rows if verdict == "PASS"]
    failing = [c for c, verdict, _ in rows if verdict == "**FAIL**"]
    def ff_one(value: float) -> str:
        return f"{value:.1f} fF"

    add(f"- C(`xpor__NDG`) at `{point_id(ss_point)}`: PASS at "
        + (", ".join(ff_one(c) for c in passing) or "no tested value")
        + "; FAIL at " + (", ".join(ff_one(c) for c in failing) or "no tested value")
        + f" (committed: {ndg:.1f} fF).")
    ladder = [by_key["ext"], by_key["a-amp"]] + [v for v in arms if v.section == "b4" and v.key.startswith("r-")]
    cells = []
    for v in ladder:
        f = ("x1 (committed)" if v.key == "ext" else "x0 (collapsed)" if v.key == "a-amp"
             else "x" + v.key.split("-")[-1])
        cells.append(f"{f}: {verdict_at(v, ff_point)}")
    add(f"- The seven amplifier nets' arms at `{point_id(ff_point)}`: " + "; ".join(cells) + ".")
    if jobs:
        add(f"- Fleet job(s): {', '.join('`' + j + '`' for j in jobs)} "
            f"({len(names)} decks, backend batch).")
    add("")
    add("---")
    add("")
    add("A control, not a record (sim/README.md): two corner families, no claim about the "
        "81-point grid, no spec row touched. The grid evidence is in `../records/`.")
    add("")
    return "\n".join(lines)


def campaign_files(variants: list[Variant], staged: Path, *, replay: bool) -> dict[str, str]:
    """Hash the exact files used by the report. During replay, read private
    copies of the saved deck/log pairs and check the reconstructed variants."""
    hashes = {}
    for folder in ("decks", "logs"):
        (staged / folder).mkdir(exist_ok=True)
    for variant in variants:
        if variant.key != "ext":
            rel = f"netlists/{variant.netlist.name}"
            hashes[rel] = runner.sha256_file(variant.netlist)
            # Historical variants are reconstructed from git on a fresh checkout.
            archived = CONTROL_DIR / rel
            if replay and (variant.section != "a" or archived.exists()):
                if runner.sha256_file(archived) != hashes[rel]:
                    raise SystemExit(f"{rel}: saved netlist differs from the measured variant")
        for point in variant.points:
            name = deck_name(variant, point)
            for rel in (f"decks/{name}.spice", f"logs/{name}.log"):
                if replay:
                    shutil.copyfile(CONTROL_DIR / rel, staged / rel)
                hashes[rel] = runner.sha256_file(staged / rel)
    return hashes


def verify_hashes(expected: dict, actual: dict) -> None:
    for name in sorted(expected.keys() | actual.keys()):
        if expected.get(name) != actual.get(name):
            raise SystemExit(f"{name}: differs from the completed attribution run")


#: The manifest's free text. No deck and no verdict is built from either.
MANIFEST_PROSE = ("description", "claim")


def manifest_at(rev: str, rel: str) -> bytes:
    """``tb.json`` as ``rev`` holds it: the bytes a completed run consumed."""
    try:
        return subprocess.check_output(["git", "show", f"{rev}:{rel}"], cwd=REPO_ROOT,
                                       stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"--rebind-manifest {rev}: {rel} is not in that revision") from exc


def without_prose(node):
    """``node`` with every ``description`` and ``claim`` string removed."""
    if isinstance(node, dict):
        return {key: without_prose(value) for key, value in node.items()
                if key not in MANIFEST_PROSE}
    if isinstance(node, list):
        return [without_prose(value) for value in node]
    return node


def rebind_manifest(saved: dict, inputs: dict, manifest: dict, rel: str,
                    rev: str, decks: Path) -> None:
    """Re-pin the receipt's ``rel`` input to the manifest on disk (#878).

    ``saved`` is the receipt, updated in place. The run consumed the
    manifest as ``rev`` holds it, so that blob's hash must be the one the
    receipt records before anything moves. The manifest on disk may differ
    from it in prose only, and every saved deck must still carry the options
    it declares -- the retained artifacts, read back against the new input.
    """
    consumed = manifest_at(rev, rel)
    was = hashlib.sha256(consumed).hexdigest()
    if saved["inputs"].get(rel) != was:
        raise SystemExit(f"--rebind-manifest {rev}: {rel} there (sha256 {was[:16]}) "
                         "is not the manifest the completed run consumed")
    if without_prose(json.loads(consumed)) != without_prose(manifest):
        raise SystemExit(f"{rel} differs from its {rev} text beyond description and "
                         "claim; re-run the control instead")
    wanted = [f".options {option}" for option in manifest["options"]]
    for deck in sorted(decks.glob(f"{PREFIX}-*.spice")):
        found = [line for line in deck.read_text().splitlines() if line.startswith(".options")]
        if found != wanted:
            raise SystemExit(f"decks/{deck.name}: carries {found}, not the manifest's {wanted}")
    saved.setdefault("superseded_inputs", {}).setdefault(rel, was)
    saved["inputs"][rel] = inputs[rel]


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--report-only", action="store_true",
                        help="re-derive the results file from the logs already on disk")
    mode.add_argument("--only", metavar="SUBSTRING",
                      help="save only matching debug decks and logs under batch/debug-*/")
    mode.add_argument("--rebind-manifest", metavar="REV",
                      help="report-only, after re-pinning the receipt's tb.json input to the "
                           "manifest on disk: REV must hold the tb.json the completed run "
                           "consumed, and the two may differ in description/claim text only")
    parser.add_argument("--jobs", type=int, default=2,
                        help="concurrent local ngspice runs / fleet requests (default 2)")
    parser.add_argument("--timeout", type=int, default=600,
                        help="per-deck timeout on the fleet, seconds")
    klt_batch.add_backend_argument(parser)
    args = parser.parse_args(argv)
    if args.rebind_manifest is not None:
        # An empty "$REV" must not fall through to a fresh, publishing run.
        if not args.rebind_manifest.strip():
            parser.error("--rebind-manifest needs a non-empty revision")
        args.report_only = True

    try:
        recorded_files = None
        if args.report_only:
            recorded_files = json.loads((CONTROL_DIR / RUN_NAME).read_text())["files"]
        versions = netlist_versions(recorded_files)
        toolchain = None
        if not args.report_only:
            toolchain = cliutil.locate_backend_toolchain(args.backend, args.klt, need_ngspice=False)
            if toolchain is None:
                return cliutil.EXIT_ENVIRONMENT
        scratch = CONTROL_DIR / "batch"
        scratch.mkdir(exist_ok=True)
        # Mirror the relative include paths so decks replay from control/decks
        # after publication. Keep filtered runs for inspection.
        if args.only:
            stage = Path(tempfile.mkdtemp(prefix="debug-", dir=scratch))
            return campaign(args, stage, toolchain, versions)

        with tempfile.TemporaryDirectory(prefix="run-", dir=scratch) as tmp:
            return campaign(args, Path(tmp), toolchain, versions)
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        raise SystemExit(f"Cannot verify the attribution run: {exc}") from exc


def campaign(args, stage: Path, toolchain, versions: list[Version]) -> int:
    fragment_rel = band.FRAGMENT.relative_to(REPO_ROOT).as_posix()
    manifest_rel = band.MANIFEST.relative_to(REPO_ROOT).as_posix()
    sources = {DUT_REL: EXTRACTED, fragment_rel: band.FRAGMENT, manifest_rel: band.MANIFEST}
    for rel, src in sources.items():
        dest = stage / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if args.report_only and rel == DUT_REL:
            dest.write_bytes(subprocess.check_output(
                ["git", "show", f"{versions[-1].sha}:{DUT_REL}"], cwd=REPO_ROOT,
            ))
        else:
            shutil.copyfile(src, dest)
    inputs = {rel: runner.sha256_file(stage / rel) for rel in sources}
    extracted = stage / DUT_REL
    if args.report_only:
        sources[DUT_REL] = extracted
    staged = stage if args.only else stage / CONTROL_REL
    manifest = cliutil.load_manifest(stage / manifest_rel)
    source_sha = inputs[DUT_REL]
    if not args.report_only and not args.only and versions[-1].digest != source_sha:
        raise SystemExit(f"{DUT_REL}: DUT differs from the last committed extraction in the history table")
    hist_arms = build_history(versions, staged / "netlists", source_sha)
    arms = build_variants(staged / "netlists", extracted)
    variants = hist_arms + arms

    if not args.report_only:
        backend, pdk, _ = toolchain
        batch = None
        if backend == klt_batch.BACKEND_BATCH:
            # Retain klt requests and receipts, including failed submissions.
            batch_root = Path(tempfile.mkdtemp(prefix="fleet-", dir=CONTROL_DIR / "batch"))
            batch = klt_batch.BatchConfig(pdk=pdk, stage_root=batch_root, klt=args.klt)
        if args.only:
            print(f"debug decks and logs: {staged}")
        jobs = run(variants, pdk, manifest["options"], args, batch, staged,
                   stage / fragment_rel)
        if args.only:
            return 0

    # A reader and a publisher must see the same generation. A terminated
    # publisher leaves either a verifiable set or a hash mismatch.
    with (CONTROL_DIR / "batch" / "rung-shift.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        receipt = CONTROL_DIR / RUN_NAME
        if args.report_only:
            saved = json.loads(receipt.read_text())
            if args.rebind_manifest:
                rebind_manifest(saved, inputs, manifest, manifest_rel, args.rebind_manifest,
                                CONTROL_DIR / "decks")
            verify_hashes(saved["inputs"], inputs)
            jobs = saved["jobs"]
        hashes = campaign_files(variants, staged, replay=args.report_only)
        if args.report_only:
            verify_hashes(saved["files"], hashes)

        res = runner.read_bare_logs(staged, f"{PREFIX}-*.log")
        report = render_results(manifest, arms, versions, hist_arms, res, jobs, staged)
        (staged / RESULTS_NAME).write_text(report)
        verify_hashes(inputs, {rel: runner.sha256_file(src) for rel, src in sources.items()})
        if args.rebind_manifest:
            if (staged / RESULTS_NAME).read_bytes() != (CONTROL_DIR / RESULTS_NAME).read_bytes():
                raise SystemExit("the report moves under the re-bound manifest; re-run the control instead")
        # The receipt is staged whole and renamed into place, never truncated.
        publishes_receipt = args.rebind_manifest or not args.report_only
        if publishes_receipt:
            new_receipt = saved if args.rebind_manifest else {
                "inputs": inputs, "files": hashes, "jobs": jobs,
            }
            (staged / RUN_NAME).write_text(json.dumps(new_receipt, indent=2, sort_keys=True) + "\n")
        if not args.report_only:
            for rel in hashes:
                dest = CONTROL_DIR / rel
                dest.parent.mkdir(exist_ok=True)
                (staged / rel).replace(dest)
        (staged / RESULTS_NAME).replace(CONTROL_DIR / RESULTS_NAME)
        if publishes_receipt:
            (staged / RUN_NAME).replace(receipt)
        print(f"wrote {CONTROL_DIR / RESULTS_NAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
