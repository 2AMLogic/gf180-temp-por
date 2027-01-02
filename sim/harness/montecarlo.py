"""Monte Carlo mismatch sampling (issue #15).

``sim/harness/corners.py`` + ``runner.py`` sweep a *deterministic* PVT grid:
one ``.lib`` section bundle per named process corner, mismatch off
(``sw_stat_mismatch=0``, the default ``design.ngspice`` ships). That answers
"how far does the systematic/corner term move the answer" but not "how far
does device-to-device local mismatch move it" -- the question
``spec/target-spec.md`` section 2 ratifies as **[3σ]**: *process plus local
mismatch, Monte Carlo, N ≥ 500, evaluated at the row's binding corner*.

This module adds that second axis. It deliberately does **not** touch
``corners.py`` / ``runner.py`` / the deterministic PVT grid: an MC run is a
different *kind* of claim (a distribution at a handful of named binding
points, not a pass/fail at every point of an 81-point grid), so it gets its
own point type, its own deck composition, and its own record renderer,
sharing only what is genuinely generic (``report.py``'s git/environment
provenance, record-id allocation, and the append-only netlist-snapshot
writer).

How one MC "sample" works, mechanically (see ``sim/harness/README.md`` for
the deterministic-grid equivalent):

- **Process** is held at the row's own named binding corner -- the same
  deterministic ``.lib`` section bundle ``corners.py`` already defines (e.g.
  ``ss`` for ``por-vth-rise``'s max edge). This is not randomized; the
  deterministic corner-sweep records (#13, #14) already cover the
  process/temperature/rail axis.
- **Local mismatch** is turned on (``sw_stat_mismatch=1``, overriding
  ``design.ngspice``'s default 0) and made reproducible with a per-sample
  ``.option seed=<N>``: gf180mcu's mismatch parameters (``mis_vth``,
  ``mis_k``, ...) are ``.param``s declared *inside* each device's ``.subckt``
  body, so they are re-evaluated -- independently -- for every instantiated
  device every time the netlist is elaborated. One ngspice invocation with
  one seed therefore draws one internally-consistent "die": every mismatched
  device on it gets its own independent random offset, but running the same
  seed twice reproduces the identical die exactly (see the harness tests).
  ``sw_stat_global`` is left at its design.ngspice default of 0: global
  (die-to-die) process spread is exactly what the deterministic corner sweep
  already covers, so this axis adds only the local-mismatch term the
  ``[3σ]`` rows are still missing, rather than double-counting the same
  variation two different ways.
- **Ordering is load-bearing**: the ``.option seed=`` / ``.param
  sw_stat_mismatch=1`` overrides are emitted *after* the corner ``.lib``
  includes. ngspice keeps the *last* declaration of a duplicate ``.param``
  name (verified empirically -- see the harness tests), and
  ``design.ngspice``'s own ``sw_stat_mismatch=0`` default lives inside the
  ``.include`` a few lines above the override, so the override has to come
  after it to win.
- **N ≥ 500 independent samples per binding point**, each its own ngspice
  invocation (own seed, own log), summarized into mean / σ / empirical yield
  / the parametric mean ± 3σ bound spec/target-spec.md's own **[3σ]**
  definition asks be reported.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import NamedTuple

from . import klt_batch
from .corners import CORNERS, Corner
from .pdk import Pdk
from .runner import (
    DEFAULT_TIMEOUT_S,
    PointResult,
    _require_batch,
    deck_control_block,
    init_workdir,
    iter_points,
    run_batch_decks,
    run_local_grid,
    run_point_prepared,
)
from .testbench import Testbench, inclusive_max

#: Floor ratified by spec/target-spec.md section 2: "[3σ] = process plus
#: local mismatch, Monte Carlo, N >= 500". A binding point configured below
#: this is a manifest error, not a silent under-run.
MIN_SAMPLES = 500


class ManifestError(ValueError):
    """The testbench's ``mc`` config is missing or malformed."""


@dataclass(frozen=True)
class BindingPoint:
    """One spec-ratified binding point: a named deterministic corner plus a
    (temperature, rail) pair, per the row's own "binds at" text in
    ``spec/target-spec.md``. Not a grid axis -- each row names its own.
    """

    label: str
    corner: Corner
    temp_c: float
    vdd: float


def load_binding_points(tb: Testbench) -> list[BindingPoint]:
    """Read ``tb.mc["binding_points"]``, resolving each ``corner`` name."""
    if not tb.mc:
        raise ManifestError(
            f"{tb.directory / 'tb.json'}: no 'mc' block -- this is not a "
            "Monte Carlo testbench (see sim/harness/montecarlo.py)"
        )
    raw_points = tb.mc.get("binding_points")
    if not raw_points:
        raise ManifestError("mc.binding_points must list at least one binding point")
    points: list[BindingPoint] = []
    seen_labels: set[str] = set()
    for entry in raw_points:
        label = entry["label"]
        if label in seen_labels:
            raise ManifestError(f"duplicate mc.binding_points label {label!r}")
        seen_labels.add(label)
        corner_name = entry["corner"]
        if corner_name not in CORNERS:
            raise ManifestError(
                f"mc.binding_points[{label!r}]: unknown corner {corner_name!r}; "
                f"known corners: {', '.join(sorted(CORNERS))}"
            )
        points.append(
            BindingPoint(
                label=label,
                corner=CORNERS[corner_name],
                temp_c=float(entry["temp_c"]),
                vdd=float(entry["vdd"]),
            )
        )
    return points


@dataclass(frozen=True)
class McPoint:
    """One Monte Carlo sample: a binding point plus a sample index/seed.

    Mirrors ``corners.PvtPoint`` closely enough to be a drop-in for
    ``report.write_netlist_snapshot`` and friends, but is intentionally a
    separate type: an MC record's grid is (binding point x sample), not
    (process x temperature x supply).
    """

    label: str
    corner: Corner
    temp_c: float
    vdd: float
    sample: int
    seed: int
    index: int = field(default=0, compare=False)

    @property
    def corner_id(self) -> str:
        """``<label>_<process>_<temp>c_<supply>v_s<sample>`` -- extends the
        ``sim/README.md`` ``<corner-id>`` convention with the binding-point
        label and sample index an MC record needs to stay unique and
        traceable across N >= 500 samples per binding point.
        """
        return (
            f"{self.label}_{self.corner.name}_{self.temp_c:g}c_{self.vdd:.2f}v"
            f"_s{self.sample:04d}"
        )

    def as_dict(self) -> dict:
        return {
            "label": self.label,
            "corner": self.corner.name,
            "corner_sections": list(self.corner.sections),
            "temp_c": self.temp_c,
            "vdd": self.vdd,
            "sample": self.sample,
            "seed": self.seed,
            "corner_id": self.corner_id,
        }


#: The inverse of :attr:`McPoint.corner_id`. The harness owns the forward
#: direction of the ``<label>_<process>_<temp>c_<supply>v_s<sample>``
#: naming, so it owns taking it back apart too -- analysis scripts should
#: not each hand-roll their own reverse-parser for the same format (same
#: ruling as ``corners._CORNER_ID_RE``). The temp group accepts the
#: exponent notation ``:g`` emits once the magnitude leaves fixed-point
#: range (``temp_c=1e-5`` is written ``1e-05c``), so the inverse reads
#: back everything the formatter can write. ``_SAMPLE_TAIL_RE`` covers
#: everything after a binding-point label the caller already knows.
#: ``_SAMPLE_ID_RE`` additionally splits the label off when no label list
#: is available: the process part must then name a known corner (it is a
#: ``corners.CORNERS`` key by construction -- ``BindingPoint`` resolves it
#: through that table), and the label is lazy so the split prefers the
#: longest corner name, which keeps ``vth-rise-max`` + ``bjt_ff`` from
#: re-splitting as ``vth-rise-max_bjt`` + ``ff``.
_SAMPLE_TAIL_RE = re.compile(
    r"^(?P<process>[a-z_0-9]+)_(?P<temp>-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)c_"
    r"(?P<supply>\d+\.\d+)v_s(?P<sample>\d+)$"
)
_CORNER_NAME_ALT = "|".join(
    sorted((re.escape(name) for name in CORNERS), key=len, reverse=True)
)
_SAMPLE_ID_RE = re.compile(
    rf"^(?P<label>.+?)_(?P<process>(?:{_CORNER_NAME_ALT}))_"
    r"(?P<temp>-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)c_(?P<supply>\d+\.\d+)v_s(?P<sample>\d+)$"
)


def parse_sample_id(
    stem: str, labels: list[str] | None = None
) -> tuple[str, str, float, str, int] | None:
    """Split an MC sample id back into ``(label, process, temp_c, supply,
    sample)``.

    The inverse of :attr:`McPoint.corner_id`, the same way
    :func:`corners.parse_corner_id` is the inverse of
    :attr:`corners.PvtPoint.corner_id`: analysis scripts that read a
    record's ``corners/<record-id>/<sample-id>.log`` names back off disk
    recover the binding-point coordinates and sample index of each log
    from the id alone.

    Returns ``None`` -- rather than raising -- for anything that is not a
    sample id in this shape, so callers can skip foreign names with a
    plain ``if`` (a caller that treats an unmatched stem as an error
    raises at its own call site; see :func:`load_samples`).

    The supply comes back as the *string* it was written as (``"3.30"``,
    not ``3.3``), matching :func:`corners.parse_corner_id`: the id itself
    carries the two-decimal form. Pass it through ``float()`` when a
    number is wanted.

    ``labels`` -- the binding-point labels from ``mc.binding_points`` in
    ``tb.json`` -- should be passed whenever the caller has them:
    binding-point labels are manifest data, not syntax, so only the
    manifest can break an id whose label and corner names split more than
    one way (``a`` + ``b_tt`` vs ``a_b`` + ``tt``). Each known label
    anchors the split longest-first and the corner name is whatever
    follows it, which is the parse the manifest intended. Without
    ``labels`` the split requires the process part to name a known corner
    and prefers the shortest label, which is exact for every id the
    harness emits from non-adversarial labels but remains a guess on
    paper -- prefer passing ``labels``.
    """
    if labels is not None:
        for label in sorted(labels, key=len, reverse=True):
            if not stem.startswith(label + "_"):
                continue
            match = _SAMPLE_TAIL_RE.match(stem[len(label) + 1 :])
            if match is not None:
                return (
                    label,
                    match.group("process"),
                    float(match.group("temp")),
                    match.group("supply"),
                    int(match.group("sample")),
                )
        return None
    match = _SAMPLE_ID_RE.match(stem)
    if match is None:
        return None
    return (
        match.group("label"),
        match.group("process"),
        float(match.group("temp")),
        match.group("supply"),
        int(match.group("sample")),
    )


def build_mc_grid(
    binding_points: list[BindingPoint],
    n: int,
    seed_base: int,
    enforce_min: bool = True,
) -> list[McPoint]:
    """N samples per binding point, each with a unique, reproducible seed.

    Seeds are assigned ``seed_base + binding_index * 100_000 + sample`` so
    that (a) two different binding points in the same run never collide even
    at N in the tens of thousands, and (b) the seed for a given (binding
    point, sample) is a pure function of the manifest's ``seed_base`` --
    re-running the same manifest with the same ``--seed-base`` reproduces the
    identical sample set, which is what "reproducible per-sample via
    ``.option seed=``" in the record's Statistical convention field means.

    ``enforce_min`` mirrors ``sim/run_corners.py``'s ``--subset-reason`` /
    ``--no-write`` split: a *recorded* run must meet the N>=500 floor
    spec/target-spec.md section 2 sets for a ``[3σ]`` claim, but a
    ``--no-write`` debugging run (``sim/run_mc.py --n 5 --no-write``) is
    allowed to use a small N to iterate on a deck quickly.
    """
    if enforce_min and n < MIN_SAMPLES:
        raise ManifestError(
            f"N={n} is below the spec/target-spec.md section 2 floor of "
            f"N>={MIN_SAMPLES} for a [3sigma] Monte Carlo claim"
        )
    points: list[McPoint] = []
    index = 0
    for bp_index, bp in enumerate(binding_points):
        for sample in range(n):
            points.append(
                McPoint(
                    label=bp.label,
                    corner=bp.corner,
                    temp_c=bp.temp_c,
                    vdd=bp.vdd,
                    sample=sample,
                    seed=seed_base + bp_index * 100_000 + sample,
                    index=index,
                )
            )
            index += 1
    return points


def _format_analysis(line: str, point: McPoint, tb: Testbench) -> str:
    """MC-specific ``%(name)s`` templating for ``tb.analyses`` lines.

    ngspice's own ``{expr}`` netlist substitution (used for ``vdd_val`` etc.
    everywhere else in this harness) is a *netlist-elaboration-time*
    mechanism and does not reach into interactive ``.control`` commands like
    ``dc temp <lo> <hi> <step>`` (verified empirically -- seeĥarness tests):
    a bare ``{temp_c}`` inside an ``analyses`` line would be passed to
    ngspice's ``dc`` command as the literal string ``temp_c`` and fail. So an
    MC testbench that needs the per-binding-point temperature *inside* a
    control command (rather than just via the deck's own ``.temp``) uses
    Python ``%``-style placeholders instead, substituted here, before the
    line ever reaches ngspice.
    """
    subs = {"temp_c": point.temp_c, "vdd": point.vdd, "vdd_nom": tb.nominal_supply_v}
    if "%(" not in line:
        return line
    return line % subs


def _render_mc_deck(
    tb: Testbench, pdk: Pdk, point: McPoint, *,
    design_include: str, model_lib: str, netlist: str,
) -> str:
    """Render one sample using the file paths its ngspice process will see."""
    lines: list[str] = [
        f"* {tb.name} MC @ {point.corner_id} -- GENERATED by sim/harness, do not edit",
        f"* binding point={point.label}  corner={point.corner.name} ({point.corner.description})",
        f"* temp={point.temp_c} C  vdd={point.vdd} V  sample={point.sample}  seed={point.seed}",
        f"* pdk={pdk.variant}@{pdk.version}",
        "",
        "* ---- PVT parameters -------------------------------------------------",
        f".param vdd_nom={tb.nominal_supply_v!r}",
        f".param vdd_val={point.vdd!r}",
        f".param temp_c={point.temp_c!r}",
    ]
    for key, value in tb.params.items():
        lines.append(f".param {key}={value}")

    lines += [
        "",
        "* ---- gf180mcu models ------------------------------------------------",
        f'.include "{design_include}"',
    ]
    for section in point.corner.sections:
        lines.append(f'.lib "{model_lib}" {section}')

    lines += [
        "",
        "* ---- Monte Carlo mismatch (issue #15) --------------------------------",
        "* Process is the deterministic corner above (this row's own named",
        "* binding corner) -- NOT randomized here. Only local (intra-die)",
        "* mismatch is turned on, reproducibly, via a per-sample seed;",
        "* sw_stat_global stays at design.ngspice's default 0 because global",
        "* process spread is already the deterministic corner sweep's job",
        "* (#13/#14). This override MUST come after the .lib includes above:",
        "* ngspice keeps the LAST declaration of a duplicate .param name, and",
        "* design.ngspice's own sw_stat_mismatch=0 default lives inside the",
        "* .include a few lines up.",
        f".option seed={point.seed}",
        ".param sw_stat_mismatch=1",
        "",
        f".temp {point.temp_c!r}",
    ]
    for option in tb.options:
        lines.append(f".options {option}")

    lines += [
        "",
        "* ---- testbench ------------------------------------------------------",
        f'.include "{netlist}"',
        "",
        "* ---- measurement ----------------------------------------------------",
    ]
    body = [f"  {_format_analysis(analysis, point, tb)}" for analysis in tb.analyses]
    for name, expr in tb.measure.items():
        body.append(f"  let m_{name} = {expr}")
    for name in tb.measure:
        body.append(f"  print m_{name}")
    lines += deck_control_block(body)
    return "\n".join(lines)


def compose_mc_deck(tb: Testbench, pdk: Pdk, point: McPoint) -> str:
    """Build the ngspice deck for one Monte Carlo sample on this host."""
    return _render_mc_deck(
        tb, pdk, point,
        design_include=str(pdk.design_include),
        model_lib=str(pdk.model_lib),
        netlist=str(tb.netlist),
    )


def _require_fleet_mc_line(field: str, value: object) -> None:
    text = str(value)
    if "\n" in text or "\r" in text:
        raise klt_batch.BatchIncompatible(f"{field} must fit on one line for fleet Monte Carlo")


def _fleet_mc_paths(tb: Testbench, pdk: Pdk) -> dict[str, str]:
    """Validate inputs shared by the grid and return the worker's deck paths."""
    design = pdk.design_include
    try:
        aliases_design = tb.netlist.samefile(design)
    except FileNotFoundError:
        # The fleet's design include may only be installed on the worker.
        aliases_design = tb.netlist == design
    except OSError as exc:
        raise klt_batch.BatchIncompatible(f"cannot compare {tb.netlist} with {design}: {exc}") from exc
    if aliases_design:
        raise klt_batch.BatchIncompatible(f"testbench is also the PDK design include: {tb.netlist}")

    # Each interpolated manifest value belongs to one deck line. A line break
    # could add a dependency card whose target the harness does not stage.
    _require_fleet_mc_line("name", tb.name)
    _require_fleet_mc_line("netlist basename", tb.netlist.name)
    for index, option in enumerate(tb.options):
        _require_fleet_mc_line(f"options[{index}]", option)
    for key, value in tb.params.items():
        _require_fleet_mc_line(f"params[{key!r}]", f"{key}={value}")
    for index, analysis in enumerate(tb.analyses):
        _require_fleet_mc_line(f"analyses[{index}]", analysis)
    for name, expr in tb.measure.items():
        _require_fleet_mc_line(f"measure[{name!r}]", f"{name} = {expr}")

    root = f"$PDK_ROOT/{pdk.variant}"
    return {
        "design_include": f"{root}/{design.relative_to(pdk.path).as_posix()}",
        "model_lib": f"{root}/{pdk.model_lib.relative_to(pdk.path).as_posix()}",
        "netlist": tb.netlist.name,
    }


def _validate_fleet_mc_point(point: McPoint) -> None:
    _require_fleet_mc_line("mc.binding_points label", point.label)
    sections = point.corner.sections
    if len(set(sections)) != len(sections):
        raise klt_batch.BatchIncompatible(
            f"duplicate model section in {point.corner.name}: {sections}"
        )


def compose_mc_deck_for_fleet(tb: Testbench, pdk: Pdk, point: McPoint) -> str:
    """Render one sample against the worker's PDK and the fragment staged beside the deck."""
    paths = _fleet_mc_paths(tb, pdk)
    _validate_fleet_mc_point(point)
    return _render_mc_deck(tb, pdk, point, **paths)


def check_draws_per_job(draws_per_job: int) -> int:
    """``draws_per_job`` if it is a positive whole number, else ``ManifestError``."""
    if isinstance(draws_per_job, bool) or not isinstance(draws_per_job, int) or draws_per_job < 1:
        raise ManifestError(
            f"draws per fleet job must be a positive whole number, not {draws_per_job!r}"
        )
    return draws_per_job


def batch_group(point: McPoint, draws_per_job: int | None = None) -> str:
    """The deck-list request (one fleet job) a sample is sent in.

    Without ``draws_per_job`` that is the sample's binding point, so a point
    is one job whatever its sample count. With it, a point's samples go out
    ``draws_per_job`` at a time in sample order, as ``<label>-part<k>`` with
    ``k`` counted from 1: samples 0..249 of ``vth-rise-max`` at 250 per job
    are ``vth-rise-max-part01``, samples 250..499 ``vth-rise-max-part02``.
    The name depends only on the sample's own index, so a point is never
    packed differently because another point has more or fewer samples.
    """
    if draws_per_job is None:
        return point.label
    return f"{point.label}-part{point.sample // draws_per_job + 1:02d}"


def run_mc_grid(
    tb: Testbench,
    pdk: Pdk,
    points: list[McPoint],
    workdir: Path,
    jobs: int = 1,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    on_result=None,
    log_dir: Path | None = None,
    backend: str = klt_batch.BACKEND_LOCAL,
    batch: "klt_batch.BatchConfig | None" = None,
    draws_per_job: int | None = None,
) -> list[PointResult]:
    """Run every MC sample; results come back in the order ``points`` was given.

    ``backend="batch"`` (with a ``klt_batch.BatchConfig``) sends the samples to
    the fleet as ``klt sim`` deck-list requests instead -- one request, so one
    fleet job, per binding point (:func:`runner.run_batch_decks`, #767) -- and
    no local ngspice process is started in that mode (#420).

    ``draws_per_job`` (batch only) cuts a binding point's samples into
    requests of at most that many, in sample order (:func:`batch_group`), for
    a deck too slow for all of a point's draws to finish inside the fleet's
    whole-job ceiling. It changes how the draws are packed and nothing about
    them: seeds, decks and log names are those of the unsplit run.
    """
    if draws_per_job is not None:
        check_draws_per_job(draws_per_job)
    if _require_batch(backend, batch):
        # Each sample's deck is complete on its own -- the per-sample seed is
        # written into it -- so no corner request can merge two samples: the
        # corner path (#420) cost one fleet job per sample. A deck-list
        # request ships the decks whole instead: the samples of a binding
        # point are ONE request, so one fleet job, and the seed, the deck
        # text and the record format stay the local path's own, apart from
        # how the deck names its files (#767). The streams klt returns are
        # joined into <log_dir>/<corner_id>.log; a sample klt did not
        # return as a clean engine exit is an error, never an ok.
        compose = compose_mc_deck_for_fleet
        if points:
            paths = _fleet_mc_paths(tb, pdk)
            for point in points:
                _validate_fleet_mc_point(point)
            compose = partial(_render_mc_deck, **paths)
        return run_batch_decks(
            tb, pdk, points, workdir, batch, compose,
            group_by=partial(batch_group, draws_per_job=draws_per_job), includes=(tb.netlist,),
            jobs=jobs, timeout_s=timeout_s, on_result=on_result, log_dir=log_dir,
        )
    return run_local_grid(
        lambda point: run_point_prepared(
            tb, pdk, point, workdir, timeout_s=timeout_s, log_dir=log_dir, compose=compose_mc_deck,
        ),
        points, jobs, on_result, init=lambda: init_workdir(workdir),
    )


# ---------------------------------------------------------------------------
# derived (Python-side) per-sample quantities
# ---------------------------------------------------------------------------

#: design/temp_core.md, "Selectable-trim corner model":
#: assumed selectable gain step as a fraction of R2, taken from the largest
#: measured 32-to-33 step over PVT. Public (no underscore): the trim
#: model's constants are part of the derive hook's contract, and derived
#: analysis (sim/temp-accuracy-mc/analyze_breakdown.py) re-uses them rather
#: than reciting a second copy.
TRIM_LSB_FRAC = 0.002423
TRIM_REFERENCE_K = 298.15  # 25 C


class TempTrimTerms(NamedTuple):
    """The 1-point 25 C gain-trim model's terms for one reading.

    One decomposition of the trimmed-temperature error, shared by
    ``derive_temp_trim`` (which keeps only the totals) and by the
    derived-analysis scripts that need the terms separately.
    """

    #: the trim-referenced gain: the 25 C PTAT reading over 298.15 K (V/K)
    k25: float
    #: residual curvature: the trimmed read minus the true temperature (C)
    curvature_c: float
    #: the model's half-step allowance at the reading's temperature ``t_k`` (C)
    quant_c: float
    #: curvature and quantisation summed in the worse direction (C)
    total_c: float


def temp_trim_terms(
    vptat25_v: float, vptat_v: float, t_k: float
) -> TempTrimTerms | None:
    """The shared 25 C gain-trim model, term by term.

    ``vptat25_v`` is the die's (or corner group's) own pre-trim 25 C PTAT
    reading -- the anchor a one-point 25 C production trim would calibrate
    against -- ``vptat_v`` the reading being trimmed, and ``t_k`` that
    reading's true temperature in Kelvin. Returns ``None`` when
    ``vptat25_v`` is zero (no anchor: nothing can be derived, and callers
    must not divide by zero).
    """
    k25 = vptat25_v / TRIM_REFERENCE_K
    if k25 == 0:
        return None
    curvature_c = vptat_v / k25 - t_k
    quant_c = (TRIM_LSB_FRAC / 2.0) * t_k
    total_c = curvature_c + (quant_c if curvature_c >= 0 else -quant_c)
    return TempTrimTerms(
        k25=k25, curvature_c=curvature_c, quant_c=quant_c, total_c=total_c
    )


def derive_temp_trim(measurements: dict[str, float]) -> dict[str, float]:
    """Per-sample trimmed temperature error from a die's own 25 C anchor.

    This models an ideal per-die trim that wave 1 cannot perform: its ladder
    is metal-strapped at code 32, and the deterministic row is graded on that
    strap instead (DR-037, which also records what this means for the Monte
    Carlo figure). Each die's *own* 25 C reading stands in for the one-point calibration a
    real 25 C production trim would perform on that same die, so
    ``k25`` is per-sample, not the shared nominal constant
    ``terr_untrim_c`` uses. This models selectable per-die trim. Wave-1
    item 6 uses the logged fixed-gain PTAT error at mask code 32.

    Requires ``vptat25_v``, ``vptattgt_v`` and ``vtktgt_k`` in ``measurements``
    (the pre-trim 25 C reading, the binding-temperature reading, and the
    binding temperature in Kelvin, respectively -- see
    ``sim/temp-accuracy-mc/testbench/tb.json``). Returns ``{}`` if any are
    absent so callers can treat this as optional.
    """
    if not {"vptat25_v", "vptattgt_v", "vtktgt_k"} <= measurements.keys():
        return {}
    terms = temp_trim_terms(
        measurements["vptat25_v"], measurements["vptattgt_v"], measurements["vtktgt_k"]
    )
    if terms is None:
        return {}
    return {"terr_trim_c": terms.total_c, "k25_derived_mvk": terms.k25 * 1e3}


DERIVE_HOOKS = {
    "temp_trim": derive_temp_trim,
}


def _resolve_derive_hook(tb: Testbench) -> Callable[[dict[str, float]], dict[str, float]] | None:
    """``tb.mc["derive"]`` -> the hook it names in :data:`DERIVE_HOOKS`, or
    ``None`` when no hook is configured.

    The one place a manifest's hook *name* becomes the hook *function*:
    :func:`apply_derive_hook` (live results) and :func:`load_samples`
    (recorded logs) both dispatch through here, so a re-read record can
    never be derived with a different hook than the run that wrote it --
    or with none. An unknown name is a manifest error, never a silent no-op.
    """
    hook_name = tb.mc.get("derive")
    if not hook_name:
        return None
    hook = DERIVE_HOOKS.get(hook_name)
    if hook is None:
        raise ManifestError(f"unknown mc.derive hook {hook_name!r}; known: {', '.join(DERIVE_HOOKS)}")
    return hook


def apply_derive_hook(tb: Testbench, results: list[PointResult]) -> list[str]:
    """Apply ``tb.mc["derive"]`` (a hook name in :data:`DERIVE_HOOKS`) in place.

    Returns the list of derived measurement names added (empty if no hook is
    configured), so callers can include them in the summary/report tables
    alongside the directly-measured ones.
    """
    hook = _resolve_derive_hook(tb)
    if hook is None:
        return []
    added: set[str] = set()
    for result in results:
        if result.status != "ok":
            continue
        extra = hook(result.measurements)
        result.measurements.update(extra)
        added.update(extra)
    return sorted(added)


class LoadedSample(NamedTuple):
    """One recorded MC sample, read back from its ``corners/<record-id>/
    <sample-id>.log``: the binding point and sample index its stem encodes,
    beside the log's own measurements plus whatever ``mc.derive`` added.
    """

    label: str
    corner: str
    temp_c: float
    supply: str
    sample: int
    measurements: dict[str, float]


def load_samples(
    tb: Testbench,
    record_id: str,
    *,
    corners_dir: Path | None = None,
    errors: str = "strict",
    strict: bool = True,
) -> dict[str, list[LoadedSample]]:
    """Read one record's raw per-sample logs back, grouped by binding point.

    The inverse of the run, through the harness's own pieces:
    :func:`runner.iter_points` reads ``<corners_dir>/<record-id>/*.log``,
    :func:`parse_sample_id` splits each stem back into its binding point and
    sample index -- against ``tb.mc``'s own labels, resolved once rather
    than per sample -- and ``tb.mc["derive"]`` is re-applied to every sample
    through the same :data:`DERIVE_HOOKS` entry the run used, so a derived
    quantity read from a record equals the one the record's own summary was
    computed on.

    Returns ``binding label -> that point's samples ordered by integer
    sample index``, one entry per ``mc.binding_points`` label (empty when
    that point left no readable log). ``corners_dir`` defaults to the
    experiment's own ``corners/`` directory, and a record minted under DR-030,
    whose logs live in the artifact store rather than there, is fetched
    through its manifest (:func:`runner.log_dir_for`); ``errors`` is passed
    through to :func:`runner.iter_points`.

    ``strict`` is the signoff/analysis split. ``True`` (the default) treats
    the directory as evidence: a stem no binding point accounts for, or two
    logs claiming the same ``(label, sample)``, is bad raw data and raises
    :class:`ValueError` rather than being skipped over. ``False`` is for a
    derived analysis re-reading logs that may carry a stray note or a sample
    that produced no measurement: those are skipped. If multiple logs claim
    the same sample, the first nonempty log in filename order wins.
    """
    if corners_dir is None:
        corners_dir = tb.directory.parent / "corners"
    return group_samples(tb, iter_points(corners_dir, record_id, errors=errors), strict=strict)


def group_samples(
    tb: Testbench, points: Iterable[tuple[str, dict[str, float]]], *, strict: bool = True,
) -> dict[str, list[LoadedSample]]:
    """Group parsed log measurements by binding point and apply the run's derive hook."""
    labels = [bp.label for bp in load_binding_points(tb)]
    hook = _resolve_derive_hook(tb)
    by_label: dict[str, dict[int, LoadedSample]] = {label: {} for label in labels}
    for stem, measurements in points:
        parsed = parse_sample_id(stem, labels)
        if parsed is None:
            if strict:
                # A stem no binding point accounts for is bad raw data, not a
                # name to skip silently -- this is signoff evidence.
                raise ValueError(f"log {stem!r} matches no binding point in tb.json")
            continue
        label, corner, temp_c, supply, sample = parsed
        if sample in by_label[label]:
            if strict:
                raise ValueError(
                    f"log {stem!r} repeats sample {sample} of binding point {label!r}"
                )
            continue
        if not measurements and not strict:
            continue
        values = dict(measurements)
        if hook is not None:
            values.update(hook(values))
        by_label[label][sample] = LoadedSample(label, corner, temp_c, supply, sample, values)
    return {
        label: [by_label[label][i] for i in sorted(by_label[label])] for label in labels
    }


# ---------------------------------------------------------------------------
# summarization: mean / sigma / empirical yield / parametric 3-sigma bound
# ---------------------------------------------------------------------------


def summarize_values(values: list[float], low: float | None, high: float | None) -> dict:
    """Distribution statistics for one measurement's values against its limits.

    The one arithmetic behind every Monte Carlo figure this repo quotes. The
    live summary (:func:`summarize_binding_point`) computes a record's Result
    row from it, and the signoff verifier re-derives a control record's row
    from it before accepting the committed sample set
    (``signoff/yield_samples.py``), so the two cannot drift apart and reject
    a reproducible record (#901).

    Reports both the **empirical yield** (fraction of the values landing
    inside ``[low, high]``) and the **parametric [3σ]** bound (``mean ±
    3*stdev`` against the same limits). ``low`` / ``high`` are the limits as
    inclusive bounds, ``None`` meaning unbounded; which bounds those are is
    the caller's to resolve -- the live path passes its check spec through
    :func:`testbench.inclusive_max` (an ``exclusive_max`` ceiling excludes
    its endpoint), signoff its own inclusive sample-set limits.

    Fewer than two values have no sample standard deviation and come back as
    ``{"n": n}``: the caller's cue for a ``no data`` row.
    """
    n = len(values)
    if n < 2:
        return {"n": n}
    mean = statistics.fmean(values)
    stdev = statistics.stdev(values)
    sigma3_lo = mean - 3.0 * stdev
    sigma3_hi = mean + 3.0 * stdev
    in_bounds = [
        v for v in values
        if (low is None or v >= low) and (high is None or v <= high)
    ]
    parametric_pass = (low is None or sigma3_lo >= low) and (high is None or sigma3_hi <= high)
    return {
        "n": n,
        "mean": mean,
        "stdev": stdev,
        "min": min(values),
        "max": max(values),
        "sigma3_lo": sigma3_lo,
        "sigma3_hi": sigma3_hi,
        "spec_min": low,
        "spec_max": high,
        "empirical_yield": len(in_bounds) / n,
        "parametric_3sigma_pass": parametric_pass,
    }


def summarize_binding_point(
    results: list[PointResult],
    measure_names: list[str],
    checks: dict[str, dict],
) -> dict[str, dict]:
    """Per-measurement distribution stats for one binding point's N samples.

    Reports both the **empirical yield** (fraction of the actual N samples
    landing inside the row's ratified [min, max]) and the **parametric [3σ]
    bound** (``mean ± 3*stdev`` compared against the same limits) --
    spec/target-spec.md section 2's own definition of a ``[3σ]`` claim is the
    latter, but N=500-2500 only resolves empirical yield to per-mille
    granularity, so the parametric bound is what actually stands in for "the
    3-sigma point of the fitted distribution" and the empirical figure is a
    sanity cross-check, not the headline number.

    Only ``ok`` draws that measured the name enter its statistics, and the
    arithmetic is :func:`summarize_values` on the check's own bounds.
    """
    summary: dict[str, dict] = {}
    ok = [r for r in results if r.status == "ok"]
    for name in measure_names:
        spec = checks.get(name, {})
        summary[name] = summarize_values(
            [r.measurements[name] for r in ok if name in r.measurements],
            spec.get("min"), inclusive_max(spec),
        )
    return summary


def summarize_mc(
    results: list[PointResult],
    measure_names: list[str],
    checks: dict[str, dict],
) -> dict[str, dict[str, dict]]:
    """``summarize_binding_point`` grouped by binding-point label."""
    by_label: dict[str, list[PointResult]] = {}
    for r in results:
        by_label.setdefault(r.point.label, []).append(r)
    return {
        label: summarize_binding_point(label_results, measure_names, checks)
        for label, label_results in by_label.items()
    }
