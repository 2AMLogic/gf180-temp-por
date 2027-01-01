"""Fail-closed ``klt sim`` batch execution backend for the sim harness (#331).

Why this exists. ``runner`` runs every deck as a local ``ngspice -b``
subprocess. On a shared dispatch worker a multi-corner grid must not run
locally: it has to be expressed as a ``klt sim`` request, which the batch
backend (``--backend batch``) submits to the Spot fleet. This module is the
seam that does that for decks the harness already composes, without changing
those decks, their measurements or their limits.

Public surface (the follow-up work for the other ``run_deck*`` callers should
reuse it instead of re-implementing request staging):

* :func:`resolve_backend` -- ``--backend`` / ``KLT_SIM_BACKEND`` -> ``"local"``
  or ``"batch"``. Local is the default; anything unrecognised is an error.
* :func:`translate_deck` -- a harness-composed ngspice deck -> a
  :class:`BatchUnit` (circuit body + analysis + measurements + corner values).
  Raises :class:`BatchIncompatible` for any construct it cannot express.
* :func:`stage_requests` -- group units and write one ``klt sim`` request
  per group, submitting nothing (``--emit-request``, #496). The grouping and
  staging rules live here only; :func:`run_units` uses the same two.
* :func:`run_units` -- stage, submit via ``klt sim --backend batch``, validate
  the report and copy each corner's raw log byte-for-byte to the unit's
  destination. Returns one :class:`UnitOutcome` per unit, in input order.
  ``max_job_seconds`` cuts every group to the units one fleet job may hold
  under its whole-job ceiling (:func:`max_units_per_job`).
* :func:`run_decks` -- the deck-list counterpart of :func:`run_units`
  (#767): pre-composed decks (:class:`DeckUnit`) shipped byte-for-byte, one
  request -- one fleet job -- per group.
* :func:`measurement_specs` -- a testbench manifest's ``checks`` -> the
  per-measurement ``limits`` / ``spec_row`` klt grades each corner against.

Invariants (all covered by ``sim/tests/test_klt_batch.py``):

* Once batch is selected nothing in this module ever runs ``ngspice``. A
  missing ``klt``, a refused submission, a malformed report, a timeout, a
  missing / duplicate corner, a non-``pass`` corner, a missing log or a
  missing measurement is an error outcome (or an exception), never an ``ok``.
  So is a corner whose analysis aborted or that produced no measurement value
  at all, even where an absent measurement is otherwise tolerated.
* A corner must agree with itself to be ``ok``: an error-level diagnostic
  under a ``pass`` label, a requested measurement value that is not a finite
  number (string, boolean, NaN, infinity), or a malformed ``measurements`` /
  ``diagnostics`` / ``artifacts`` / ``runtime_s`` field is an error outcome,
  decided before the raw log is copied.
* A report from a fleet runner whose ``klt`` is not the client's build
  (``environment.remote.runner_compatibility`` other than ``match``) is
  rejected, and the rest of that run is refused without being submitted.
* So is a report whose fleet runner read a different PDK model library than
  the one this host resolved (``environment.remote.runner_models_lib_sha256``
  against the SHA-256 of ``cfg.pdk.model_lib``, or klt's own
  ``models_lib_comparison: mismatch``): on batch the models come from the
  runner's image, so an accepted result must have been simulated against the
  build the record is about to name. A report that carries no usable runner
  hash is accepted and recorded as *not comparable* -- never as a match.
  What the runner did read is carried out on :attr:`BatchConfig.provenance`
  for the evidence record (:func:`batch_provenance`).
* ``--backend batch`` is always passed explicitly. ``klt`` otherwise steps
  back to ``local`` for a single-unit run when the backend came from
  ``$KLT_SIM_BACKEND``; the report must also carry ``environment.remote``
  (the fleet job record), otherwise the run is rejected as "not executed on
  the fleet".
* Raw logs are copied (``shutil.copyfile``), never synthesised, and the caller
  parses the copy with the existing parsers.
* An outcome names the request that carried its unit and the report kept
  beside it (:attr:`UnitOutcome.request_path` /
  :attr:`UnitOutcome.report_path`), so a caller can copy per-unit evidence
  from one request several units shared. A request refused before any report
  leaves the second unset, and a ``report.json`` an earlier run left in the
  stage directory is never offered as this run's.

Deck compatibility. ``klt sim`` owns the single ``.control`` block, the
``.lib``/``.temp`` cards and the analysis, so a composed deck is *taken
apart* and re-expressed rather than passed through. The recognised shape is
exactly what ``runner.compose_deck()`` and the control scripts emit:
``.param``/``.options``/``.include`` cards, ``deck_preamble()`` (design
include, ``.lib`` bundle, ``.temp``), one analysis (file-scope ``.tran`` or a
``.control`` ``tran``), file-scope ``.meas`` cards, and a ``.control`` block of
``set``/``let``/``print``/``meas``. ``let`` vectors used by ``meas`` commands
are inlined as ``par('...')`` expressions (a ``.control`` ``let`` is invisible
to a file-scope ``.meas`` card); this is a text transform whose numerical
equivalence to the local run is verified out-of-band, not here. Any other
control command (``write``, ``alter`` ...) is rejected.

A ``print``ed ``let`` that reads the result of a ``meas`` line is the one
shape a scalar request cannot carry. klt places a ``spice`` measurement at
file scope, where ngspice runs it only after the whole ``.control`` block, so
the ``expr`` lets cannot see it: on the fleet every such ``let`` failed with
``RHS "<name>" invalid`` while the card itself printed a value. Such a deck
becomes a one-step ``analysis_steps[]`` request instead. klt runs a
step-scoped card as a ``meas`` control command right after the step's
analysis, the step's ``expr`` lets then read it by bare name exactly as the
local deck does, and the printed names come back as klt-derived top-level
``expr`` measurements (``s1.raw_<name>``). The step keeps the control block's
own line order, so a helper ``let`` a card reads is sent as an ``intermediate``
and the card keeps the text the deck wrote: control mode reads the scalar
route's ``par('...')`` inlining as a vector name. Every testbench whose
``measure`` block derives a quantity from ``.meas`` results -- most of this
repo's -- takes that route; before it existed the batch backend could run
only ``let``/``print``-only testbenches (found by #761's post-layout re-run).
File-scope cards are refused in step requests: klt accepts only derived
expressions at the top level and runs step cards inside its control block.

Several solves with ``.meas`` cards (#768). A deck that solves more than once
and measures a later solve with ``meas`` lines --
``sim/temp-core-loop-stability``, ``op`` then ``ac`` -- takes both step routes
at once: every control-block line rides the solve it follows. A card is its
own step's ``spice`` measurement, a helper ``let`` nobody prints is an
``intermediate`` of its own step, and a printed ``let`` is that step's
``expr``. ngspice resolves a bare name in the current plot alone, so a later
solve reaches an earlier solve's ``let`` only plot-qualified
(``op1.dc_vptat``); that becomes the step's own reference (``s1.dc_vptat``),
which klt rewrites to the plot it captured for that step. A later solve that
reads an earlier solve's vector by bare name is refused rather than inlined:
the local deck fails the same way (``RHS "<name>" invalid``), whereas the
inlining would silently re-evaluate the expression in the later solve's plot.

Trace decks (#721). The one further shape is the ``wrdata`` deck the
``runner.run_deck_trace`` controls compose: a file-scope analysis, then ``run``
and ``wrdata <file> <vectors>``. ``wrdata`` cannot run on the fleet (klt owns
the ``.control`` block and ``analysis.post_commands`` is a ``linearize``/``fft``
allowlist), so the deck is re-expressed instead: the request keeps exactly the
probed vectors in the corner's ASCII rawfile (``options.waveforms`` +
``options.save_vectors``, under the ``keep_artifacts`` every request already
sets), and on return :func:`wrdata_text` recovers the trace from that rawfile
-- under the name the deck wrote, in ``wrdata``'s own text format at the deck's
own ``set numdgt`` -- so ``run_deck_trace``'s existence check and
``parse_wrdata_trace`` work unchanged. Only plain ``v(node)``/``i(source)``
vectors are accepted (a derived expression is not a saved vector); a rawfile
that is missing, malformed, or lacks a probed vector is an error outcome.
The rawfile carries the solver's full-precision values where ``wrdata`` rounds
to ``numdgt`` digits, so the recovered trace differs from a local one only by
that rounding (measured out-of-band, see #721).

Deck-list requests (#767). Some decks cannot share a corner request: a Monte
Carlo sample's seed is written into its own deck (``.option seed=<n>``), so
every body is distinct and :func:`group_units` cannot merge two of them --
on the fleet that was one job per sample. A deck-list request (``decks[]``)
transports them instead: klt composes, parses and grades nothing, it runs
each deck verbatim with ``ngspice -b`` in its own directory and returns the
engine's two streams. :class:`DeckUnit` is such a deck, :func:`run_decks`
submits them, and both stand on the same staging, submission and fleet-gate
seam as the corner path, so every invariant above holds for a deck unit too.
A deck unit's log is klt's two byte-exact stream files joined exactly as the
local runner joins ngspice's own stdout and stderr; a unit is ``ok`` only
when klt ran the very deck this harness composed (``deck_sha256``) to a
clean engine exit.
"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Collection, Sequence
from urllib.parse import quote

from .pdk import Pdk
from .testbench import inclusive_max

KLT = "klt"
BACKEND_LOCAL = "local"
BACKEND_BATCH = "batch"
ENV_BACKEND = "KLT_SIM_BACKEND"
DEFAULT_TIMEOUT_S = 1800
#: Slack added to the fleet poll timeout when bounding the local ``klt``
#: process (Spot acquisition + boot + artifact download).
_CLIENT_SLACK_S = 600

#: The value a lifted ``.param`` is declared with in the staged body. klt's
#: parameter axis rewrites it per corner (``alterparam`` + ``reset``), so this
#: default is never simulated -- but the declaration must exist, because klt
#: refuses a ``corners.params`` name no top-level ``.param`` declares. Zero
#: rather than the nominal on purpose: if the rewrite ever failed to land, a
#: corner would simulate a 0 V supply and fail loudly, instead of silently
#: returning the nominal point three times (#464).
_LIFTED_DEFAULT = "0"

_CAP_REFUSAL = "exceeds BATCH_MAX_CONCURRENT_INSTANCES"
#: Corner error diagnostics that, for callers whose local contract is "an
#: absent measurement is simply absent from the log" (the control scripts'
#: ``parse_bare_measurements`` consumers), do not by themselves make a corner
#: a failure. Every other error diagnostic (timeout, netlist, unknown,
#: batch_*, ...) always does.
ABSENT_MEASUREMENT_CODES = frozenset({"measurement", "no_such_vector"})
#: klt's follow-on diagnostic for an expression whose input has no value.
_DERIVED_ABSENT = "derived_input_unavailable"
#: ngspice's own marker for an analysis that stopped before completing.
_ABORTED = "simulation(s) aborted"
#: A SHA-256 digest as klt reports it (lowercase hex).
_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")
#: The ratified spec row a ``tb.json`` ``checks`` entry substantiates, read
#: from the *leading* reference of its free-text ``description`` (there is no
#: structured field for it). Deliberately narrower than "mentions a row
#: anywhere": across this repo's manifests a check that merely cites a row in
#: prose ("at the fast end of spec/target-spec.md#por-ramp-rate", "(spec/
#: target-spec.md#supply-voltage)") is *not* evidence for it, and tagging it
#: as such would claim a bound it does not measure. A check that is evidence
#: names its row first -- which is what every one of the rows this repo
#: actually cites does.
_SPEC_ROW_RE = re.compile(r"\A`?spec/target-spec\.md#([a-z0-9-]+)")
#: A ratified row id as ``spec/target-spec.md`` anchors it. Same anchors
#: ``signoff/inventories.py:spec_row_ids`` audits, read here from text rather
#: than a path: the sim harness is importable on its own and must not depend
#: on the signoff package.
_SPEC_ANCHOR_RE = re.compile(r'<a id="([a-z0-9-]+)"></a>`')
#: A deck-list request's report discriminator (klt #2804), the two byte-exact
#: engine streams every unit directory holds, and the ``.spiceinit`` a
#: request stages beside its decks (#767).
DECK_MODE = "decks"
_DECK_STDOUT = "stdout.bin"
_DECK_STDERR = "stderr.bin"
_DECK_SPICEINIT = ".spiceinit"
#: klt's own allowance on top of a job's serial bound (the sum of its units'
#: timeouts): what the fleet gives the job, so what the client waits for a
#: deck-list job -- and the ``+ 120 s`` of the corner request's whole-job
#: bound below.
_JOB_SLACK_S = 120
#: The fleet's whole-job ceiling, in seconds: the age at which it kills a
#: batch job and loses every unit of it, finished or not. klt's own fallback
#: (its ``batch.max_job_seconds``, the fleet's ``BATCH_MAX_JOB_SECONDS`` when
#: the runner image states one). A corner request is bound by
#: ``timeout_s x units + 120 s`` before submit; klt only warns when that
#: exceeds the ceiling, so a caller that packs units keeps within it here.
DEFAULT_MAX_JOB_SECONDS = 3600


class BatchError(RuntimeError):
    """Base class: batch execution could not produce a trustworthy result."""


class KltMissing(BatchError):
    """``klt`` is not on PATH (environment problem; no local fallback)."""


class BatchIncompatible(BatchError):
    """A deck uses a construct the klt request cannot express (pre-submit)."""


class BatchSubmitError(BatchError):
    """klt could not be run, refused the request, timed out, or returned
    something that is not a valid report."""


class BatchResultError(BatchError):
    """The report is valid JSON but does not account for the requested units."""


class BatchRunFatal(BatchResultError):
    """A rejection that condemns the whole run, not just one report: every
    later request would reach the same fleet runner, so it is refused without
    being submitted (:attr:`BatchConfig.halted`)."""


class BatchRunnerMismatch(BatchRunFatal):
    """The fleet runner's ``klt`` is not the submitting client's build, so the
    request may have been run with options ignored (or not run at all). Fatal
    for the whole run: later submissions would hit the same runner."""


class BatchPdkMismatch(BatchRunFatal):
    """The fleet runner read a different PDK model library than the one this
    host resolved, so a record naming the local install would name a build the
    simulation never used. Fatal for the whole run: the runner's image does
    not change between requests."""


# --------------------------------------------------------------------------
# backend selection
# --------------------------------------------------------------------------


def resolve_backend(cli_value: str | None = None, environ=None) -> str:
    """``--backend`` value (or ``None``/``"auto"``) -> ``"local"``/``"batch"``.

    Precedence: explicit CLI value, then ``$KLT_SIM_BACKEND``, then local.
    Library entry points (``runner.run_deck*``, ``run_grid``) never read the
    environment themselves -- only the CLI entry points call this -- so
    importing the harness on a ``KLT_SIM_BACKEND=batch`` host does not change
    any existing caller. ``klt``'s other backend names are refused rather than
    guessed at.
    """
    environ = os.environ if environ is None else environ
    value = cli_value if cli_value not in (None, "", "auto") else environ.get(ENV_BACKEND, "")
    value = (value or BACKEND_LOCAL).strip().lower()
    if value in (BACKEND_LOCAL, BACKEND_BATCH):
        return value
    raise BatchError(
        f"unsupported sim backend {value!r}: this harness supports "
        f"'{BACKEND_LOCAL}' and '{BACKEND_BATCH}' only"
    )


def add_backend_argument(parser) -> None:
    parser.add_argument(
        "--backend",
        choices=("auto", BACKEND_LOCAL, BACKEND_BATCH),
        default="auto",
        help="execution backend: 'local' runs ngspice here; 'batch' submits "
        "through `klt sim --backend batch` and never falls back to local; "
        f"'auto' (default) uses ${ENV_BACKEND} if set to local/batch, else local",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--klt",
        default=KLT,
        metavar="EXE",
        help="klt executable used for batch submission (default: %(default)s on PATH). "
        "The fleet refuses a request whose runner klt differs from the client's, "
        "so point this at a client matching the runner when they differ",
    )
    group.add_argument(
        "--klt-pin",
        action=_PinAction,
        default=None,
        metavar="VERSION",
        help="submit with klayout-tools==VERSION from a throwaway `uvx` environment "
        "(for when the fleet runner's klt differs from the host's); the host's klt "
        "is not touched. Mutually exclusive with --klt",
    )


_PIN_RE = re.compile(r"^[0-9]+(\.[0-9]+)*([.+-]?[0-9A-Za-z.]+)?$")


def pinned_klt(version: str, directory: Path | None = None) -> str:
    """Path of a wrapper that runs ``klt`` at exactly ``version``.

    The wrapper is ``uvx --from klayout-tools==<version> klt``: a throwaway
    environment resolved by uv's cache, so the host's installed ``klt`` is
    neither read nor modified. The path is usable anywhere a ``--klt`` value is.
    """
    if not _PIN_RE.match(version):
        raise BatchError(f"--klt-pin {version!r} is not a plain klayout-tools version (e.g. 0.5.0)")
    base = Path(directory) if directory else Path(tempfile.mkdtemp(prefix="klt-pin-"))
    if directory is None:
        atexit.register(shutil.rmtree, base, ignore_errors=True)
    wrapper = base / "klt"
    wrapper.write_text(
        f'#!/bin/sh\nexec uvx --from "klayout-tools=={version}" klt "$@"\n'
    )
    wrapper.chmod(0o755)
    return str(wrapper)


class _PinAction(argparse.Action):
    """``--klt-pin VER``: set ``klt`` to a pinned-version wrapper (see
    :func:`pinned_klt`). Exclusion with ``--klt`` is enforced by the argparse
    group in :func:`add_backend_argument`, so it holds in either order."""

    def __call__(self, parser, namespace, values, option_string=None):
        try:
            namespace.klt = pinned_klt(values)
        except BatchError as exc:
            parser.error(str(exc))
        namespace.klt_pin = values


def klt_version(klt: str = KLT) -> str:
    exe = shutil.which(klt)
    if not exe:
        raise KltMissing(f"'{klt}' not found on PATH; the batch backend needs klayout-tools")
    try:
        proc = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BatchSubmitError(f"could not run '{klt} --version': {exc}") from exc
    return (proc.stdout.strip() or proc.stderr.strip() or "unknown").splitlines()[0]


# --------------------------------------------------------------------------
# deck -> unit translation
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class MeasurementSpec:
    """One measurement's ratified pass/fail envelope, as ``klt sim`` grades it.

    ``klt`` reads these as ``measurements[].limits`` (``min`` and ``max``
    each independently optional -- a measurement with no ``limits`` is
    reported but can never fail) and grades every corner against them,
    returning a per-corner ``status`` plus a signed ``margin`` and, in the
    rollup, the binding corner (``worst_case.corner_id``) and the true
    ``min``/``max`` extremes. ``spec_row`` is the ratified
    ``spec/target-spec.md`` row id this measurement is evidence for, carried
    as ``measurements[].spec_row`` for klt's own row-coverage derivation;
    empty for a measurement that is not a spec row of its own (a guard or
    integrity check), which klt accepts and ignores.

    Frozen and hashable so a unit's specs can be part of
    :func:`_unit_group_key` -- two units graded against different bounds must
    not share a request, because the request carries one ``measurements[]``
    block for the whole group.
    """

    #: The name the *request's* measurement carries, not necessarily the
    #: manifest's own check key -- see :func:`measurement_specs`.
    name: str
    minimum: float | None = None
    maximum: float | None = None
    spec_row: str = ""

    def limits(self) -> dict:
        """``measurements[].limits``, with an undeclared bound simply absent
        (never a ``null``, which klt would have to interpret)."""
        out: dict = {}
        if self.minimum is not None:
            out["min"] = self.minimum
        if self.maximum is not None:
            out["max"] = self.maximum
        return out


def spec_row_ids(spec_text: str) -> frozenset[str]:
    """Every row id ``spec/target-spec.md``'s text ratifies (its ``<a id=>``
    anchors), for cross-checking what a testbench check claims to be evidence
    for."""
    return frozenset(_SPEC_ANCHOR_RE.findall(spec_text))


def spec_row_of(description: str) -> str:
    """The ratified row id a ``checks`` entry's ``description`` declares, or
    ``""``. See :data:`_SPEC_ROW_RE` for why only a leading reference counts.
    """
    m = _SPEC_ROW_RE.match(description.strip())
    return m.group(1) if m else ""


def measurement_specs(
    checks: dict[str, dict],
    *,
    request_names: dict[str, str],
    known_rows: frozenset[str] | None = None,
) -> tuple[MeasurementSpec, ...]:
    """A testbench manifest's ``checks`` -> the specs klt should grade against.

    One :class:`MeasurementSpec` per entry that declares a ``min`` and/or a
    ``max``, sorted by request-side name. An entry declaring neither (a
    grid-level ``max_spread_pct``/``min_spread_pct`` check) contributes
    nothing: there is no bound for klt to grade a single corner against, and
    an empty ``limits`` would say "never fails" in a way the manifest does
    not.

    ``request_names`` maps a check's name to the name the request's own
    measurement carries, and *selects*: a check with no entry there is not a
    request measurement at all -- a Python-derived quantity such as the Monte
    Carlo benches' ``terr_trim_c``, computed from other measurements after
    the run -- so klt has nothing to attach a bound to and it is skipped.

    ``known_rows`` (from :func:`spec_row_ids`) turns a row id no longer in
    the ratified spec into an error rather than a ``spec_row`` naming a row
    that does not exist. ``None`` skips that cross-check.
    """
    specs: list[MeasurementSpec] = []
    for name, spec in checks.items():
        request_name = request_names.get(name)
        if request_name is None:
            continue
        low, high = spec.get("min"), inclusive_max(spec)
        if low is None and high is None:
            continue
        row = spec_row_of(spec.get("description", ""))
        if row and known_rows is not None and row not in known_rows:
            raise BatchIncompatible(
                f"check {name!r} names spec row {row!r}, which spec/target-spec.md "
                "does not ratify; a request must not claim a row that does not exist"
            )
        specs.append(MeasurementSpec(
            name=request_name,
            minimum=None if low is None else float(low),
            maximum=None if high is None else float(high),
            spec_row=row,
        ))
    return tuple(sorted(specs, key=lambda s: s.name))


@dataclass(frozen=True)
class TraceSpec:
    """A deck's ``wrdata <file> <vectors>``: the waveform the fleet must
    return (#721).

    ``path`` is where the local deck would have written the file (``<deck_dir>/
    <file>``, ngspice's cwd for the local run), so the batch path lands the
    recovered trace exactly where ``runner.run_deck_trace`` looks for it.
    ``vectors`` are the probed ``v(...)``/``i(...)`` names in column order --
    what the request asks klt to keep in the rawfile. ``numdgt`` is the deck's
    ``set numdgt`` (ngspice's default 8 when it sets none): ``wrdata`` prints
    that many decimals, and so does the recovered text.
    """

    path: Path
    vectors: tuple[str, ...]
    numdgt: int = 8


@dataclass(frozen=True)
class BatchUnit:
    """One requested simulation: one deck at one corner/temperature/supply."""

    key: str                       # result key (deck name / corner id)
    log_path: Path                 # where the raw log must land
    body: str                      # circuit body (no control block / lib / temp)
    process: tuple[str, ...] | None  # ordered .lib sections (None: no process axis)
    temp_c: float
    #: Lifted per-corner ``.param`` values, sorted by name. These ride klt's
    #: ``corners.params`` axis (``alterparam`` + ``reset``), NOT ``corners.supply_v``:
    #: ``supply_v`` is an ``alter`` on a voltage *source*, so a ``.param`` name on
    #: it addresses nothing and klt refuses the request (#464).
    lifted: tuple[tuple[str, float], ...]
    analysis: tuple[str, str]      # (kind, args)
    measurements: tuple[tuple[str, str, str], ...]  # (name, "spice"|"expr", text)
    init: tuple[str, ...]          # .spiceinit lines
    timeout_s: int = DEFAULT_TIMEOUT_S
    #: Several solves of one corner (route (a), #440), or one solve whose
    #: ``meas`` results are read back by ``let``s (route (c)): ordered
    #: ``(step name, (kind, args), step measurements)`` rows sent as klt's
    #: ``analysis_steps[]``. Empty for the ordinary single-analysis unit. In a
    #: stepped unit ``measurements`` are the *derived* top-level entries
    #: (``expr`` over ``<step>.<measurement>``), named as the deck's own
    #: ``print``ed vectors, so callers read the same names either way. A step
    #: measurement's form is ``spice``, ``expr`` or ``intermediate``.
    steps: tuple[tuple[str, tuple[str, str], tuple[tuple[str, str, str], ...]], ...] = ()
    #: Ratified pass/fail envelopes for this unit's measurements, sorted by
    #: name (#496): what ``measurements[].limits`` / ``.spec_row`` carry, so
    #: the fleet grades each corner against the spec instead of returning
    #: ungraded numbers. Empty by default -- a caller that attaches none gets
    #: byte-for-byte the request it got before.
    specs: tuple[MeasurementSpec, ...] = ()
    #: The deck's ``wrdata`` (#721): set for a trace deck, whose result is the
    #: corner rawfile rather than scalar ``measurements`` (empty then). None
    #: for every other deck.
    trace: TraceSpec | None = None
    #: The host input to the first-occurrence merge that produced init.
    host_init: tuple[str, ...] = ()

    @property
    def process_name(self) -> str | None:
        return None if self.process is None else "+".join(self.process)


@dataclass(frozen=True)
class DeckUnit:
    """One pre-composed deck in a ``klt sim`` deck-list request (#767).

    Where a corner request takes a deck apart (:func:`translate_deck`), a
    deck-list request ships it whole: ``text`` is the deck exactly as the
    engine reads it -- klt composes, parses and grades nothing. So it must
    already be transportable: a PDK file named through ``$PDK_ROOT`` (the
    executing host expands it), anything else by a path relative to the deck
    and listed in ``includes``.

    ``key`` doubles as the unit's ``decks[].id``, so it must be one path
    segment (:func:`group_decks` refuses any other before staging).
    """

    key: str
    #: Units sharing a group share one request, and a deck-list request is
    #: one fleet job: the Monte Carlo path groups by binding point.
    group: str
    text: str                       # the deck, shipped byte-for-byte
    log_path: Path                  # where the joined raw log must land
    #: Files the deck names by a *relative* ``.include``/``.lib`` path (the
    #: testbench fragment): copied beside the decks, so klt's own scan of
    #: each deck's include closure resolves and stages them.
    includes: tuple[Path, ...] = ()
    timeout_s: int = DEFAULT_TIMEOUT_S


_INCLUDE_RE = re.compile(r'^\.(?:include|inc)\s+(?:"([^"]+)"|\'([^\']+)\'|(\S+))\s*$', re.IGNORECASE)
_LIB_RE = re.compile(r'^\.lib\s+(?:"([^"]+)"|(\S+))\s+(\S+)\s*$', re.IGNORECASE)
_PARAM_RE = re.compile(r"^\.param\s+(\w+)\s*=\s*(\S+)\s*$", re.IGNORECASE)
_LET_RE = re.compile(r"^let\s+(\w+)\s*=\s*(.+)$", re.IGNORECASE)
_ANALYSIS_RE = re.compile(r"^\.?(tran|op|dc|ac)\b(.*)$", re.IGNORECASE)
_MEAS_RE = re.compile(r"^\.?meas(?:ure)?\s+(tran|ac|dc|sp|op)\s+(\w+)\b", re.IGNORECASE)
# `wrdata <file> <vector>...` (#721). The file is a bare name relative to the
# deck's own directory (ngspice's cwd); a vector is a plain `v(node)` /
# `i(source)` reference, which is what a rawfile holds under that same name.
_WRDATA_RE = re.compile(r"^wrdata\s+(\S+)\s+(.+?)\s*$", re.IGNORECASE)
_RAW_VECTOR_RE = re.compile(r"^[vi]\([a-z0-9_.]+\)$", re.IGNORECASE)
#: ``set numdgt`` among the ``.spiceinit`` lines: the precision ``wrdata``
#: prints with. ngspice's own default when no line sets it.
_NUMDGT_RE = re.compile(r"^set\s+numdgt\s*=\s*(\d+)\s*$", re.IGNORECASE)
_NUMDGT_DEFAULT = 8


def _logical_lines(text: str) -> list[str]:
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("+") and out:
            out[-1] = out[-1] + " " + line[1:].strip()
        else:
            out.append(line)
    return out


def _inline(expr: str, lets: dict[str, str], wrap: Callable[[str], str]) -> str:
    """Replace every ``let`` vector name in ``expr`` with its expansion."""
    for name, expansion in lets.items():
        expr = re.sub(
            rf"(?<![\w.]){re.escape(name)}(?![\w.(])",
            lambda _m, e=expansion: wrap(e),
            expr,
        )
    return expr


# An i(source) probe reads source#branch. Consume the whole probe before
# looking for names. Voltage probes can read a bare vector via v(name).
_MEAS_REF_RE = re.compile(
    r"(?<![\w#])i\s*\(\s*[^\s(),]+\s*\)|(?<![\w.#])(?P<name>\w+)(?![\w.#]|\s*\()",
    re.IGNORECASE,
)


def _bind_measurements(expr: str, names: Collection[str]) -> tuple[str, list[str]]:
    """Resolve bare references using ngspice's case-insensitive names.

    Use the card's spelling in the step expression and in the order check.
    Function names, current probes and plot-qualified names stay as written.
    """
    if not names:
        return expr, []
    declared = {name.lower(): name for name in names}
    reads: set[str] = set()

    def resolve(match: re.Match[str]) -> str:
        token = match.group("name")
        name = declared.get(token.lower()) if token is not None else None
        if name is None:
            return match.group()
        reads.add(name)
        return name

    return _MEAS_REF_RE.sub(resolve, expr), sorted(reads)


def _requalify(expr: str, refs: dict[str, str]) -> str:
    """Rewrite every ``<plot>.<name>`` key of ``refs`` in ``expr`` to its value.

    A deck reads an earlier solve's vector as ngspice's plot-qualified
    ``op1.dc_vptat``; a stepped request names that solve by its step
    (``s1.dc_vptat``). The plot name must start its own token and the vector
    name must end it, so ``op1.dc_vpg`` does not match inside
    ``op1.dc_vpgfb``.
    """
    if not refs:
        return expr
    pattern = re.compile(
        r"(?<![\w.@$])(" + "|".join(sorted(map(re.escape, refs), key=len, reverse=True)) + r")(?!\w)"
    )
    return pattern.sub(lambda m: refs[m.group(1)], expr)


_BRACE_RE = re.compile(r"\{([^{}]*)\}")


def _resolve_analysis_args(
    args: str, params: dict[str, str], lift_params: tuple[str, ...], key: str
) -> str:
    """Substitute ``{name}`` tokens in an analysis line with the deck's own
    plain-number ``.param`` value.

    ``klt sim`` runs the analysis as a ``.control`` command, and ngspice does
    not expand ``.param`` braces in control-mode commands: ``tran 2e-06
    {stop_s}`` there is a TSTOP of zero and the analysis aborts (observed on
    the fleet, #331). A local ``ngspice -b`` run of the same deck evaluates the
    file-scope ``.tran`` card with the parameter, so substituting the deck's
    own literal (text, unrounded) keeps the analysis identical. Anything that
    is not a bare reference to such a parameter -- an expression, an unknown
    name, a lifted per-corner parameter -- is refused before submission.
    """
    def sub(m: re.Match) -> str:
        name = m.group(1).strip()
        if name in lift_params:
            raise BatchIncompatible(
                f"{key}: analysis uses lifted per-corner parameter {{{name}}}; "
                "a klt request has one analysis line for every corner"
            )
        if name not in params:
            raise BatchIncompatible(
                f"{key}: analysis argument {{{m.group(1)}}} is not a plain-number .param "
                "of this deck; klt runs the analysis as a control command, where "
                ".param braces are not expanded"
            )
        return params[name]

    out = _BRACE_RE.sub(sub, args)
    if "{" in out or "}" in out:
        raise BatchIncompatible(f"{key}: unbalanced or nested braces in analysis: {args}")
    return out


_HOST_INIT_PREFIX = "* envelope host ngspice_init: "
_REQUEST_HASH_PREFIX = "* envelope request sha256: "
_DESIGN_PREFIX = "* ---- design.ngspice inlined from the PDK"
_DESIGN_END = "* ---- end design.ngspice ----"


def envelope_host_init(body: str) -> tuple[str, ...] | None:
    """Read the host input bound to the deck, if the envelope recorded it."""
    header = body.partition("\n")[0]
    if not header.startswith(_HOST_INIT_PREFIX):
        return None
    lines = json.loads(header[len(_HOST_INIT_PREFIX):])
    if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
        raise BatchIncompatible("invalid envelope host ngspice_init")
    return tuple(lines)


def archived_design_include(body: str) -> str:
    """Recover the external design.ngspice text embedded by translate_deck."""
    blocks = re.findall(
        rf"^{re.escape(_DESIGN_PREFIX)} \(sha256 [0-9a-f]{{16}}\.\.\.\) ----\n"
        rf"(.*?)^{re.escape(_DESIGN_END)}$", body, re.MULTILINE | re.DOTALL,
    )
    if len(blocks) != 1:
        raise BatchIncompatible("body.spice: expected one archived design.ngspice include")
    return blocks[0]


def translate_deck(
    text: str,
    *,
    key: str,
    log_path: Path,
    pdk: Pdk | None,
    deck_dir: Path,
    lift_params: tuple[str, ...] = (),
    extra_init: tuple[str, ...] = (),
    timeout_s: int = DEFAULT_TIMEOUT_S,
    specs: tuple[MeasurementSpec, ...] = (),
) -> BatchUnit:
    """Take a harness-composed deck apart into a :class:`BatchUnit`.

    ``deck_dir`` is where relative ``.include`` targets resolve (the local
    run's working directory). ``lift_params`` names ``.param`` cards whose
    value is swept through klt's ``corners.params`` axis instead of being
    fixed in the body (lets PVT points that differ only in those values share
    one request). The card itself stays, rewritten to the
    :data:`_LIFTED_DEFAULT` sentinel: klt's parameter axis is an
    ``alterparam``, which refuses a name no top-level ``.param`` declares.

    ``specs`` attaches ratified bounds to the unit's measurements (#496).
    Each :class:`MeasurementSpec` must name a measurement this deck actually
    produces -- a bound on something the deck never measures is a mismatch
    between manifest and deck, not a bound to drop silently.

    A ``wrdata <file> <vectors>`` control line (#721) makes the unit a trace
    deck: :attr:`BatchUnit.trace` records where the deck wrote the file and
    which vectors it probed, ``measurements`` is empty, and the request asks
    klt for the rawfile instead (see the module docstring). ``run`` beside it
    is dropped -- klt runs the analysis itself. ``extra_init`` and the deck's
    own ``set`` lines are scanned, in that order, for the ``set numdgt`` the
    recovered trace is printed with.
    """
    body: list[str] = ["* gf180-temp-por batch body -- GENERATED by sim/harness/klt_batch.py"]
    sections: list[str] = []
    temp_c: float | None = None
    analysis: tuple[str, str] | None = None
    extra_analyses: list[tuple[str, str]] = []   # 2nd.. control-block analyses
    init: list[str] = []
    lets: dict[str, str] = {}          # name -> fully expanded expression
    printed: list[tuple[str, int]] = []   # (let name, index of the solve it follows)
    meas: list[tuple[str, str, str]] = []
    order: dict[str, int] = {}         # control-block `meas` / `let` name -> line position
    cards: dict[str, str] = {}         # control-block `meas` name -> its card as the deck wrote it
    card_types: dict[str, str] = {}    # control-block `meas` name -> the `.meas` type it names
    control_order: list[tuple[str, str, int]] = []   # ("meas" | "let", name, index of the solve it follows)
    solve_of: dict[str, int] = {}      # control-block `meas` / `let` name -> index of the solve it follows
    file_scope_meas: str | None = None # the first file-scope `.meas` card's name, if any
    lifted: dict[str, float] = {}
    params: dict[str, str] = {}        # plain-number .param cards kept in the body
    trace_file: str | None = None
    trace_vectors: tuple[str, ...] = ()
    in_control = False
    position = -1            # control-block line counter: `meas` before `let` or after

    def add_meas(name: str, form: str, text_: str) -> None:
        if any(m[0] == name for m in meas):
            raise BatchIncompatible(f"{key}: duplicate measurement name {name!r}")
        meas.append((name, form, text_))

    def refuse_earlier_solve(expr: str, what: str) -> None:
        # ngspice resolves a bare name in the current plot alone. Once a
        # further solve has run, a vector of an earlier solve is reachable
        # only through that plot's name (`op1.dc_vptat`); the local deck
        # fails here with `RHS "<name>" invalid`. Inlining the earlier `let`
        # instead would re-evaluate its expression in the later solve's plot
        # and report a wrong value.
        at = len(extra_analyses)
        earlier = {n for n, i in solve_of.items() if i < at}
        _, hit = _bind_measurements(expr, earlier)
        if hit:
            raise BatchIncompatible(
                f"{key}: {what} reads {', '.join(hit)} from an earlier solve by bare name; "
                "qualify it with that solve's plot name (e.g. `op1.<name>`)"
            )

    def set_analysis(kind: str, args: str, *, control: bool = False) -> None:
        nonlocal analysis
        if analysis is not None:
            if not control:
                raise BatchIncompatible(
                    f"{key}: more than one analysis ({analysis[0]!r} and {kind!r}); "
                    "klt sim runs exactly one per corner"
                )
            # Control-block solves run in order, each followed by its own
            # lets/prints: that is klt's analysis_steps[] (route (a), #440).
            extra_analyses.append((kind.lower(), args.strip()))
            return
        analysis = (kind.lower(), args.strip())

    for line in _logical_lines(text):
        stripped = line.strip()
        if not stripped or stripped.startswith("*"):
            continue
        low = stripped.lower()

        if in_control:
            position += 1
            if low == ".endc":
                in_control = False
            elif low == "run":
                # The deck's own way of running its file-scope analysis; klt's
                # control block runs it, so there is nothing to carry.
                continue
            elif _WRDATA_RE.match(stripped):
                m = _WRDATA_RE.match(stripped)
                if trace_file is not None:
                    raise BatchIncompatible(f"{key}: more than one wrdata in the deck")
                name = m.group(1)
                if name != Path(name).name or name in (".", ".."):
                    raise BatchIncompatible(
                        f"{key}: wrdata must name a file in the deck's own directory, "
                        f"not {name!r}: the trace is recovered to <deck_dir>/<file>"
                    )
                vectors = tuple(m.group(2).split())
                bad = [v for v in vectors if not _RAW_VECTOR_RE.match(v)]
                if not vectors:
                    raise BatchIncompatible(f"{key}: wrdata names no vectors: {stripped}")
                if bad:
                    raise BatchIncompatible(
                        f"{key}: wrdata of {bad[0]!r} is not a saved vector: only plain "
                        "v(node)/i(source) probes can be recovered from the fleet rawfile "
                        "(declare a derived quantity as a `let`/`print` or `meas` instead)"
                    )
                trace_file, trace_vectors = name, vectors
            elif low.startswith("set "):
                init.append(stripped)
            elif _ANALYSIS_RE.match(stripped) and not low.startswith("."):
                m = _ANALYSIS_RE.match(stripped)
                set_analysis(m.group(1), m.group(2), control=True)
            elif _LET_RE.match(stripped):
                m = _LET_RE.match(stripped)
                refuse_earlier_solve(m.group(2), f"`let {m.group(1)}`")
                lets[m.group(1)] = _inline(m.group(2).strip(), lets, lambda e: f"({e})")
                order.setdefault(m.group(1), position)
                control_order.append(("let", m.group(1), len(extra_analyses)))
                solve_of[m.group(1)] = len(extra_analyses)
            elif low.startswith("print "):
                for name in stripped.split()[1:]:
                    if name not in lets:
                        raise BatchIncompatible(
                            f"{key}: `print {name}` of something that is not a `let` vector"
                        )
                    # ngspice prints from the current plot: after a further
                    # solve the vector sits in an earlier one and nothing
                    # prints.
                    if solve_of[name] != len(extra_analyses):
                        raise BatchIncompatible(
                            f"{key}: `print {name}` is not in the solve that defined it; "
                            "move it next to its `let`"
                        )
                    printed.append((name, len(extra_analyses)))
            elif low.startswith("meas"):
                m = _MEAS_RE.match(stripped)
                if not m or m.group(1).lower() == "op":
                    raise BatchIncompatible(f"{key}: unsupported measurement command: {stripped}")
                head = stripped.split(None, 3)
                tail = head[3] if len(head) > 3 else ""
                refuse_earlier_solve(tail, f"`meas {m.group(2)}`")
                card = f".meas {m.group(1).lower()} {m.group(2)} {tail}".rstrip()
                tail = _inline(tail, lets, lambda e: f"par('{e}')")
                add_meas(m.group(2), "spice", f".meas {m.group(1).lower()} {m.group(2)} {tail}".rstrip())
                # The step form (below) runs the card in control mode, where
                # the deck's own `let` names are vectors and `par('...')` is
                # not: there the card keeps the text the deck wrote.
                cards[m.group(2)] = card
                card_types[m.group(2)] = m.group(1).lower()
                order.setdefault(m.group(2), position)
                control_order.append(("meas", m.group(2), len(extra_analyses)))
                solve_of[m.group(2)] = len(extra_analyses)
            else:
                raise BatchIncompatible(
                    f"{key}: control command not expressible in a klt sim request: {stripped}"
                )
            continue

        if low == ".control":
            in_control = True
        elif low == ".end":
            continue
        elif low == ".endc":
            raise BatchIncompatible(f"{key}: .endc without .control")
        elif _MEAS_RE.match(stripped) and low.startswith(".meas"):
            m = _MEAS_RE.match(stripped)
            if m.group(1).lower() == "op":
                raise BatchIncompatible(f"{key}: `.meas op` is not supported by ngspice/klt")
            if file_scope_meas is None:
                file_scope_meas = m.group(2)
            add_meas(m.group(2), "spice", stripped)
        elif low.startswith((".tran", ".op", ".dc", ".ac")) and _ANALYSIS_RE.match(stripped):
            m = _ANALYSIS_RE.match(stripped)
            set_analysis(m.group(1), m.group(2))
        elif low.startswith(".temp"):
            if temp_c is not None:
                raise BatchIncompatible(f"{key}: more than one .temp card")
            try:
                temp_c = float(stripped.split()[1])
            except (IndexError, ValueError) as exc:
                raise BatchIncompatible(f"{key}: unparseable .temp card: {stripped}") from exc
        elif pdk is None and low.startswith((".inc", ".lib")):
            raise BatchIncompatible(f"{key}: model and netlist includes require a PDK")
        elif low.startswith(".lib"):
            m = _LIB_RE.match(stripped)
            if not m:
                raise BatchIncompatible(f"{key}: unparseable .lib card: {stripped}")
            lib = Path(m.group(1) or m.group(2))
            if lib != pdk.model_lib:
                raise BatchIncompatible(
                    f"{key}: .lib names {lib}, which is not the PDK model library "
                    f"{pdk.model_lib}; only that library is resolvable on the fleet"
                )
            sections.append(m.group(3))
        elif low.startswith((".include", ".inc")):
            m = _INCLUDE_RE.match(stripped)
            if not m:
                raise BatchIncompatible(f"{key}: unparseable include: {stripped}")
            target = Path(m.group(1) or m.group(2) or m.group(3))
            if "$" in str(target):
                raise BatchIncompatible(f"{key}: environment-variable include not staged: {stripped}")
            resolved = target if target.is_absolute() else (deck_dir / target)
            if resolved == pdk.design_include:
                if not resolved.is_file():
                    raise BatchIncompatible(f"{key}: PDK design include missing: {resolved}")
                content = resolved.read_text()
                digest = hashlib.sha256(content.encode()).hexdigest()[:16]
                body.append(f"{_DESIGN_PREFIX} (sha256 {digest}...) ----")
                body.append(content.rstrip("\n"))
                body.append(_DESIGN_END)
                continue
            if not resolved.is_file():
                raise BatchIncompatible(
                    f"{key}: include does not resolve to a file on this host: {stripped} "
                    f"(looked for {resolved})"
                )
            try:
                resolved.resolve().relative_to(pdk.path.resolve())
            except ValueError:
                pass
            else:
                raise BatchIncompatible(
                    f"{key}: include under the PDK tree other than design.ngspice "
                    f"is not staged: {resolved}"
                )
            body.append(f'.include "{resolved.resolve()}"')
        else:
            pm = _PARAM_RE.match(stripped)
            if pm and pm.group(1) in lift_params:
                name = pm.group(1)
                if name in lifted:
                    raise BatchIncompatible(f"{key}: .param {name} defined twice")
                try:
                    lifted[name] = float(pm.group(2))
                except ValueError as exc:
                    raise BatchIncompatible(
                        f"{key}: lifted .param {name} is not a plain number: {stripped}"
                    ) from exc
                # Keep a top-level declaration in place of the deck's own card.
                # klt's parameter axis is `alterparam <name>=<value>` + `reset`,
                # which refuses a name no top-level `.param` declares; the value
                # here is a sentinel every corner overwrites (see _LIFTED_DEFAULT).
                # It is constant across units so points differing only in the
                # lifted value still share one body, and so one request.
                body.append(f".param {name}={_LIFTED_DEFAULT}")
                continue
            if pm:
                try:
                    float(pm.group(2))
                except ValueError:
                    pass
                else:
                    params[pm.group(1)] = pm.group(2)
            body.append(stripped)

    if in_control:
        raise BatchIncompatible(f"{key}: .control block never closed")
    if analysis is None:
        raise BatchIncompatible(f"{key}: no analysis found (need exactly one)")
    analysis = (analysis[0], _resolve_analysis_args(analysis[1], params, lift_params, key))
    if temp_c is None:
        raise BatchIncompatible(f"{key}: no .temp card; the temperature axis would be undefined")
    reads_measurement = False
    for name, _ in printed:
        lets[name], read = _bind_measurements(lets[name], cards.keys())
        if read:
            reads_measurement = True
        ahead = [n for n in read if order[n] > order[name]]
        if ahead:
            # ngspice would refuse the local deck the same way (`let` runs
            # before the `meas` leaves a vector), so it is refused here rather
            # than silently succeeding on the fleet, where every card runs first.
            raise BatchIncompatible(
                f"{key}: `let {name}` reads `meas` result(s) {', '.join(ahead)} before "
                "that `meas` runs"
            )
    if file_scope_meas is not None and (extra_analyses or reads_measurement):
        raise BatchIncompatible(
            f"{key}: file-scope `.meas` card `{file_scope_meas}` cannot be exported with "
            "analysis_steps: ngspice evaluates it after the control block, and klt "
            "runs step measurements inside that block"
        )
    steps: list = []
    if extra_analyses:
        if trace_file is not None:
            raise BatchIncompatible(
                f"{key}: wrdata in a deck with more than one solve: klt refuses "
                "`options.waveforms` for `analysis_steps`, so no rawfile would come back"
            )
        defined: dict[str, int] = {}
        for _, name, at in control_order:
            if name in defined:
                raise BatchIncompatible(
                    f"{key}: `{name}` is defined more than once in a deck with more than one "
                    "solve; a plot-qualified read could not tell which definition it names"
                )
            defined[name] = at
        every = [analysis, *((k, _resolve_analysis_args(a, params, lift_params, key))
                             for k, a in extra_analyses)]
        # ngspice names a solve's plot `<kind><n>`, n counting that kind's
        # solves (`op1`, `ac1`). A later solve reaches an earlier solve's
        # `let` only through that name (`op1.dc_vptat`); the request names
        # the solve by its step instead, and klt rewrites the reference to
        # the plot it captured for that step (#768).
        plot_name: dict[int, str] = {}
        nth: dict[str, int] = {}
        for i, (kind, _) in enumerate(every):
            nth[kind] = nth.get(kind, 0) + 1
            plot_name[i] = f"{kind}{nth[kind]}"
        printed_names = {name for name, _ in printed}
        # a printed `let` is its step's `raw_<name>` vector
        local = {name: (f"raw_{name}" if name in printed_names else name) for name in defined}
        meas = []   # the cards ride their step; the top-level entries are derived
        for i, (kind, args) in enumerate(every):
            refs = {f"{plot_name[j]}.{name}": f"s{j + 1}.{local[name]}"
                    for name, j in defined.items() if j < i}
            step_meas = []
            for entry, name, at in control_order:
                if at != i:
                    continue
                if entry == "meas":
                    if card_types[name] != kind:
                        # klt refuses it: a step-scoped card measures its own step's analysis
                        raise BatchIncompatible(
                            f"{key}: `.meas {card_types[name]}` card `{name}` follows the `{kind}` "
                            "solve; a step-scoped card measures the analysis it follows"
                        )
                    # the card keeps the text the deck wrote, as in the one-step form
                    step_meas.append((name, "spice", cards[name]))
                elif name in printed_names:
                    step_meas.append((local[name], "expr", _requalify(lets[name], refs)))
                else:
                    # a helper vector nobody prints, bound in its own solve's plot
                    step_meas.append((name, "intermediate", _requalify(lets[name], refs)))
            steps.append((f"s{i + 1}", (kind, args), tuple(step_meas)))
        for name, at in printed:
            add_meas(name, "expr", f"s{at + 1}.raw_{name}")
    elif reads_measurement:
        # A `let` that reads the result of a control-block `meas` line (route
        # (c)): the deck runs that `meas` in control mode, where its result
        # stays in the current plot under its own name, so a later `let` can
        # read it. As a file-scope `.meas` card it would only run after the
        # whole `.control` block, from which no `expr` can reach it (observed
        # on the fleet: every such `let` failed with `RHS "<name>" invalid`
        # while the card itself printed a value). A one-step
        # `analysis_steps[]` restores the deck's own order: klt runs a
        # step-scoped card "as a `meas` control command right after that
        # step's analysis", and the step's `expr`s then read it by bare name
        # -- the same semantics the local deck has. That also rules out the
        # `par('...')` inlining of the scalar route here: control mode reads
        # `par(...)` as a vector name (`no such vector as 'par(...)'`, every
        # card of por-brownout-spurious on the fleet), so each helper `let`
        # a card reads is sent as an `intermediate` and the card keeps the
        # text the deck wrote.
        step_meas = []
        printed_names = {name for name, _ in printed}
        for kind, name, _ in control_order:
            if kind == "meas":
                step_meas.append((name, "spice", cards[name]))
            elif name in printed_names:
                step_meas.append((f"raw_{name}", "expr", lets[name]))
            else:
                # a helper vector a `meas` reads: `let` only, as in the deck
                step_meas.append((name, "intermediate", lets[name]))
        steps = (("s1", analysis, tuple(step_meas)),)
        meas = []
        for name, _ in printed:
            add_meas(name, "expr", f"s1.raw_{name}")
    else:
        for name, _ in printed:
            add_meas(name, "expr", lets[name])
    if not meas and trace_file is None:
        raise BatchIncompatible(f"{key}: no measurements and no wrdata; nothing to return from the fleet")
    for name in lift_params:
        lifted.setdefault(name, math.nan)
    missing_lift = [n for n, v in lifted.items() if math.isnan(v)]
    if missing_lift:
        raise BatchIncompatible(f"{key}: lifted .param {', '.join(missing_lift)} not found")
    measured = {n for n, _, _ in meas}
    unmeasured = sorted(s.name for s in specs if s.name not in measured)
    if unmeasured:
        raise BatchIncompatible(
            f"{key}: spec limits name measurement(s) {', '.join(unmeasured[:5])} "
            f"that this deck does not measure (it measures "
            f"{', '.join(sorted(measured)[:8])})"
        )

    init_lines = tuple(dict.fromkeys([*extra_init, *init]))
    trace = None
    if trace_file is not None:
        # The .spiceinit the local run reads, then the deck's own `set` lines:
        # whichever `set numdgt` comes last is the one wrdata printed with.
        numdgt = _NUMDGT_DEFAULT
        for line in init_lines:
            m = _NUMDGT_RE.match(line)
            if m:
                numdgt = int(m.group(1))
        trace = TraceSpec(path=Path(deck_dir) / trace_file, vectors=trace_vectors, numdgt=numdgt)

    return BatchUnit(
        key=key,
        log_path=Path(log_path),
        body="\n".join(body) + "\n",
        process=tuple(sections) if sections else None,
        temp_c=temp_c,
        lifted=tuple(sorted(lifted.items())),
        analysis=analysis,
        measurements=tuple(meas),
        init=init_lines,
        host_init=extra_init,
        timeout_s=timeout_s,
        steps=tuple(steps),
        specs=tuple(sorted(specs, key=lambda s: s.name)),
        trace=trace,
    )


def compat_init_lines(home_spiceinit: Path | None = None) -> tuple[str, ...]:
    """The ``.spiceinit`` lines the local runner writes (``set num_threads=1``
    plus the host's own carried-forward settings, e.g. ``set wnflag=1``), as
    klt ``options.ngspice_init`` entries."""
    from .runner import spiceinit_text

    return tuple(
        ln.strip()
        for ln in spiceinit_text(home_spiceinit).splitlines()
        if ln.strip() and not ln.lstrip().startswith("*")
    )


def deck_spiceinit_text() -> str:
    """The ``.spiceinit`` staged beside the decks of a deck-list request.

    The very file :func:`runner.write_run_spiceinit` writes into a local
    run's working directory (``set num_threads=1``, #216, plus whatever the
    host's own ``$HOME/.spiceinit`` sets): klt runs each deck with its unit
    directory as ``cwd``, so there ngspice reads it exactly as a local run
    does. It goes as a deck *input* rather than as ``options.ngspice_init``
    on purpose: a runner that predates that option on deck requests (klt
    #5738; 0.9.0, the fleet image measured for #767) ignores it silently,
    while a staged file is honoured by every runner -- and a client that
    does know the option refuses the two together, so it is one or the other.
    klayout-tools#9024 records the silent drop.
    """
    from .runner import spiceinit_text

    return spiceinit_text()


# --------------------------------------------------------------------------
# request staging
# --------------------------------------------------------------------------


def launch_timeout_seconds(value: str | float) -> float:
    """Parse the optional klt per-launch budget, in seconds."""
    seconds = _finite(float(value) if isinstance(value, str) else value)
    if seconds is None or not 0 < seconds <= 86400:
        raise ValueError("batch.launch_timeout_s must be a positive number up to 86400 seconds")
    return seconds


@dataclass
class BatchConfig:
    pdk: Pdk
    stage_root: Path
    klt: str = KLT
    #: Extra seconds-of-grace bounds; ``poll_timeout_s=None`` lets klt derive it.
    poll_timeout_s: int | None = None
    client_slack_s: float = _CLIENT_SLACK_S
    max_cap_wait_s: float = 4 * 3600
    sleep: Callable[[float], None] = time.sleep
    log: Callable[[str], None] = print
    #: Where to also copy request.json / report.json (evidence), if anywhere.
    evidence_dir: Path | None = None
    #: Deck-list requests (:func:`run_decks`) only; corner requests
    #: (:func:`run_units`) ignore it. Submit every request of a run through ONE
    #: ``klt sim --batch-set`` call (#440) instead of one blocking ``klt sim``
    #: per request. ``max_in_flight`` and ``capacity_retries`` are forwarded as
    #: ``--max-in-flight`` / ``--capacity-retries`` on that path only (klt
    #: documents both as ``--batch-set``-specific).
    batch_set: bool = False
    max_in_flight: int = 4
    #: Forwarded as ``--wait-for-capacity`` on BOTH paths (#467): how long klt
    #: waits out a ``batch_no_capacity`` / ``batch_concurrency_cap`` launch
    #: refusal before giving up. 0 means one attempt. Also added to the
    #: client-side subprocess bound, since klt does not charge this wait to
    #: the poll timeout.
    wait_for_capacity_s: int = 600
    capacity_retries: int = 3
    #: Bounds one fleet launch call on clients that support batch.launch_timeout_s.
    launch_timeout_s: float | None = None
    #: Set once a run-wide fatal condition (runner/client ``klt`` mismatch, a
    #: runner PDK that is not the local one) is seen; every later request in
    #: the same run is then refused without being submitted, so a grid does
    #: not burn one fleet job per deck on a runner that cannot run it.
    halted: str | None = field(default=None, init=False)
    #: One row per accepted report, naming what the fleet actually simulated:
    #: ``{job_id, runner_models_lib_sha256, models_lib_sha256, comparison}``.
    #: :func:`batch_provenance` turns it into the evidence record's
    #: ``environment.batch`` block.
    provenance: list[dict] = field(default_factory=list, init=False)
    #: Memo for :meth:`local_model_lib_sha256`; ``""`` means "tried, could
    #: not read it" (distinct from "not computed yet").
    _model_lib_sha256: str | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.launch_timeout_s is not None:
            self.launch_timeout_s = launch_timeout_seconds(self.launch_timeout_s)

    def apply_request_timeouts(self, request: dict) -> None:
        if self.poll_timeout_s is not None:
            request.setdefault("batch", {})["poll_timeout_s"] = self.poll_timeout_s
        if self.launch_timeout_s is not None:
            request.setdefault("batch", {})["launch_timeout_s"] = self.launch_timeout_s

    def client_timeout(self, poll: float, waves: int = 1) -> float:
        """Allow time for admission and launch before each polling window."""
        per_wave = self.wait_for_capacity_s + (self.launch_timeout_s or 0) + poll
        return per_wave * waves + self.client_slack_s

    def local_model_lib_sha256(self) -> str | None:
        """SHA-256 of ``pdk.model_lib``, hashed once per run, or ``None`` if
        it cannot be read. This is the digest the fleet runner's own hash is
        compared against -- not klt's `models_lib_comparison`, which compares
        the runner against the install *klt* resolved, which need not be the
        one ``harness.pdk.find_pdk()`` resolved (#468)."""
        if self._model_lib_sha256 is None:
            # A benign race between group threads recomputes the same digest.
            self._model_lib_sha256 = _sha256_file(self.pdk.model_lib) or ""
        return self._model_lib_sha256 or None


@dataclass
class UnitOutcome:
    unit: BatchUnit | DeckUnit
    status: str                       # "ok" | "error"
    message: str = ""
    log_path: Path | None = None      # the byte-exact copy, when one exists
    values: dict[str, float | None] = field(default_factory=dict)
    absent: list[str] = field(default_factory=list)
    seconds: float = 0.0
    job_id: str = ""
    #: The staged request that carried this unit, and the report this
    #: submission kept beside it -- the same two files for every unit of one
    #: request, so a caller can copy per-unit evidence (#810). The report is
    #: ``None`` when klt refused or failed before returning one, or when the
    #: report was rejected before it was kept; the request is ``None`` when
    #: nothing was staged for this unit at all (a halted run).
    request_path: Path | None = None
    report_path: Path | None = None
    #: The engine finished and the only error was a missing measurement.
    #: Its finite readings can still be cited from the retained fleet report.
    missing_measurements_only: bool = False

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def text(self) -> str:
        return self.log_path.read_text(errors="replace") if self.log_path else ""


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._+-]", "_", name)


def _unit_group_key(u: BatchUnit) -> tuple:
    # `specs` belongs here for the same reason `measurements` does (#496):
    # `_build_request` emits one `measurements[]` block for the whole group,
    # read from its first member, so two units graded against different
    # bounds that grouped together would silently inherit the first unit's.
    # Limits are constant per experiment today, so this cannot currently
    # bite -- which is exactly why leaving it out would go unnoticed.
    # `trace.vectors` likewise: it is the group's one `options.save_vectors`
    # (#721). The trace *file name* is per unit (its own `trace.path`) and
    # does not keep two units apart, exactly as `log_path` does not.
    return (u.body, u.temp_c, u.analysis, u.measurements, u.init, u.timeout_s,
            tuple(n for n, _ in u.lifted), u.process is None, u.steps, u.specs,
            u.trace.vectors if u.trace is not None else None)


def _same(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def _same_row(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    """Do two parameter rows name the same point of the parameter axis?"""
    return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))


def request_measurements(unit: BatchUnit) -> list[dict]:
    """``measurements[]`` for a request: each measurement plus the ratified
    bounds (and spec row) klt should grade it against, where there are any."""
    by_name = {s.name: s for s in unit.specs}
    out = []
    for name, form, text in unit.measurements:
        entry = {"name": name, form: text}
        spec = by_name.get(name)
        if spec is not None:
            limits = spec.limits()
            if limits:
                entry["limits"] = limits
            if spec.spec_row:
                entry["spec_row"] = spec.spec_row
        out.append(entry)
    return out


def _step_measurement(name: str, form: str, text: str) -> dict:
    # One `analysis_steps[].measurements[]` entry. `form` is `spice` (a .meas
    # card klt runs as a control-mode `meas` right after the step's analysis),
    # `expr`, or `intermediate`: a helper vector the deck `let` and a later
    # card or `expr` reads by name, which klt `let`s into the step's plot
    # without printing, grading or reporting it.
    if form == "intermediate":
        return {"name": name, "expr": text, "intermediate": True}
    return {"name": name, form: text}


def request_analysis(unit: BatchUnit) -> dict:
    """The solve(s) and ordered step measurements executed at every corner."""
    if unit.steps:
        steps = [
            {"name": sname, "analysis": {"kind": kind, "args": args},
             "measurements": [_step_measurement(n, form, txt) for n, form, txt in smeas]}
            for sname, (kind, args), smeas in unit.steps
        ]
        return {"analysis_steps": steps}
    return {"analysis": {"kind": unit.analysis[0], "args": unit.analysis[1]}}


def _build_request(units: list[BatchUnit], pdk: Pdk, cfg: BatchConfig) -> dict:
    first = units[0]
    # One pass over the units. `bundles` is the process axis: each process's
    # sections, in first-seen order. `param_rows` is the parameter axis:
    # first-seen rows, nearly equal ones folded into the first. `wanted` keeps
    # every unit's row as it asked for it, under its own process (`None` for
    # a deck without a process axis).
    bundles: dict[str, tuple[str, ...]] = {}
    param_rows: list[tuple[float, ...]] = []
    wanted: dict[str | None, list[tuple[float, ...]]] = {}
    for u in units:
        name = u.process_name
        if name is not None:
            bundles.setdefault(name, u.process)
        row = tuple(v for _, v in u.lifted)
        wanted.setdefault(name, []).append(row)
        if not any(_same_row(row, r) for r in param_rows):
            param_rows.append(row)

    corners: dict = {"temperature_c": [first.temp_c]}
    if bundles:
        corners["process"] = [{"name": n, "sections": list(s)} for n, s in bundles.items()]
    # The lifted values ride klt's parameter axis, not its supply axis: a
    # `.param` name on `corners.supply_v` is an `alter` of a voltage source
    # that does not exist, which klt refuses outright (#464).
    param_keys = [k for k, _ in first.lifted]
    if param_keys:
        corners["params"] = {k: [r[i] for r in param_rows] for i, k in enumerate(param_keys)}

    # Sparse grids: exclude every (process, params) combination not requested.
    # A cell is tested against the rows its own process asked for, not the
    # folded axis: `_same` is not transitive, so a row can match an axis point
    # other than the one it was folded into.
    exclude = []
    for n in list(bundles) or [None]:
        for row in param_rows:
            if not any(_same_row(row, r) for r in wanted[n]):
                spec: dict = {}
                if n is not None:
                    spec["process"] = n
                if param_keys:
                    spec["params"] = dict(zip(param_keys, row))
                exclude.append(spec)

    options: dict = {
        "timeout_s": first.timeout_s,
        "keep_artifacts": True,
        "ngspice_init": list(first.init),
    }
    if first.trace is not None:
        # A trace deck's result is the rawfile (#721): `waveforms` makes klt
        # `write` it after the analysis, `save_vectors` keeps only the probed
        # signals resident (a `save all` of a whole DUT is that much more to
        # ship home than the handful of probed signals), and `keep_artifacts`
        # above is what brings it back from the fleet.
        options["waveforms"] = True
        options["save_vectors"] = list(first.trace.vectors)

    request: dict = {
        "netlist": "body.spice",
        "engine": "ngspice",
        "backend": BACKEND_BATCH,
        "netlist_source": "schematic",
        "corners": corners,
        "measurements": request_measurements(first),
        "options": options,
        **request_analysis(first),
    }
    if bundles:
        # No `models.pdk_root` here, deliberately (#464). Pinning the root the
        # harness resolved is what klt's own multiple-installs warning asks
        # for, but on this backend klt refuses it: the field is forwarded to
        # the fleet runner verbatim, where a submitter-local path does not
        # exist, so `_validate_batch_pdk_root` rejects any `pdk_root` that is
        # a real directory here (`models_pdk_root_host_path`, klt #4097). It
        # is refused at submit time, which `--dry-run` never reaches -- so a
        # dry run would validate and every real submit would die.
        #
        # It would not record the right thing either: on batch the models come
        # from the runner's own PDK image, not this host's install, so the
        # submitter's root is not the provenance of the simulation. klt
        # reports the honest comparison itself, in
        # `environment.remote.models_lib_comparison` (klt #5321: the runner's
        # executed model-card hash against the client's).
        request["models"] = {
            "pdk": pdk.variant,
            "lib": str(pdk.model_lib.relative_to(pdk.path)),
        }
    if exclude:
        request["exclude"] = exclude
    cfg.apply_request_timeouts(request)
    return request


def staged_body(body: str, stage: Path) -> str:
    """Render a translated body with includes relative to its final record directory."""
    lines = []
    for line in body.splitlines():
        m = _INCLUDE_RE.match(line.strip())
        if m and m.group(1) and Path(m.group(1)).is_absolute():
            rel = os.path.relpath(m.group(1), stage.resolve())
            line = f'.include "{rel}"'
        lines.append(line)
    return "\n".join(lines) + "\n"


def _write_staged_request(
    body: str, request: dict, stage: Path, request_name: str = "request.json",
    *, host_init: tuple[str, ...] | None = None,
) -> Path:
    data = (json.dumps(request, indent=2) + "\n").encode("utf-8")
    deck = staged_body(body, stage)
    if host_init is not None:
        # The report hashes this deck. Include the final request's digest so
        # its analysis, sampling, options and grid are bound to that report.
        deck = (_HOST_INIT_PREFIX + json.dumps(host_init) + "\n"
                + _REQUEST_HASH_PREFIX + hashlib.sha256(data).hexdigest() + "\n"
                + deck)
    stage.mkdir(parents=True, exist_ok=True)
    (stage / request["netlist"]).write_text(deck)
    path = stage / request_name
    path.write_bytes(data)
    return path


def _stage(units: list[BatchUnit], pdk: Pdk, cfg: BatchConfig, name: str,
           request_name: str = "request.json") -> tuple[Path, dict]:
    request = _build_request(units, pdk, cfg)
    path = _write_staged_request(units[0].body, request, cfg.stage_root / name, request_name)
    return path, request


@dataclass(frozen=True)
class StagedRequest:
    """One ``klt sim`` request written to disk, and the units it covers."""

    #: Group name: the stage subdirectory, and the ``klt-<name>.request.json``
    #: evidence filename when the request is submitted.
    name: str
    #: The written request JSON. Its ``netlist`` (or, for a deck-list
    #: request, its ``decks[].deck``) is relative to this path's own
    #: directory, so ``klt sim <path> --dry-run`` resolves from anywhere.
    path: Path
    request: dict
    units: tuple[BatchUnit | DeckUnit, ...]
    #: Positions of :attr:`units` in the list they were grouped from.
    indices: tuple[int, ...] = ()

    @property
    def unit_count(self) -> int:
        """Units this request holds -- the corners it expands to, not
        counting the sparse-grid cells ``exclude`` carves back out, or the
        decks of a deck-list request."""
        return len(self.units)

    @property
    def temperature_c(self) -> float:
        return self.units[0].temp_c

    @property
    def report_path(self) -> Path:
        """Where :func:`_submit` keeps the report of a submitted request:
        beside the request, once klt returned one that passed validation."""
        return self.path.parent / "report.json"


def _group_name(members: list[BatchUnit]) -> str:
    """Encode the first key, reserving literal '+' for packed group sizes."""
    key = members[0].key
    name = quote(key, safe="")
    # Leave room for the count and extensions. Reserved names would alias
    # the stage root, report.json or klt's batch-set outputs.
    reserved = {"", ".", "..", "report", "klt-set", "set-manifest.json"}
    if name.lower() in reserved or len(name) > 200:
        name = "%group-" + hashlib.sha256(key.encode()).hexdigest()
    return name + (f"+{len(members) - 1}" if len(members) > 1 else "")


#: The ``.param`` line carrying the grid temperature in a composed deck's
#: body; ``corners.temperature_param`` rebinds it per corner.
_TEMP_PARAM = "temp_c"
_TEMP_PARAM_RE = re.compile(rf"(?m)^\.param {_TEMP_PARAM}=(\S+)$")


def stage_envelope(units: list[BatchUnit], cfg: BatchConfig, name: str) -> StagedRequest:
    """Stage ONE request covering a whole PVT grid, temperatures included
    (#388), as ``cfg.stage_root/name/{request.json,body.spice}``.

    :func:`stage_requests` cuts a grid into one request per temperature, so no
    single report rolls up the grid. Here the temperatures share a request --
    ``corners.temperature_c`` lists them and ``corners.temperature_param``
    rebinds the deck's ``.param temp_c`` -- so klt's
    ``measurements[].worst_case`` is the binding corner of the whole grid.

    Raises :class:`BatchIncompatible` unless the units differ only in process,
    lifted parameters and temperature, and form the full cross product: one
    request cannot express anything else, and nothing is dropped to fit.
    """
    if not units:
        raise BatchIncompatible("no units to stage")
    _refuse_duplicate_keys([u.key for u in units])
    shapes = set()
    for u in units:
        found = _TEMP_PARAM_RE.findall(u.body)
        if len(found) != 1 or not _same(float(found[0]), u.temp_c):
            raise BatchIncompatible(
                f"{u.key}: the body does not carry exactly one '.param {_TEMP_PARAM}=' "
                "line matching the unit's temperature")
        shapes.add(_unit_group_key(replace(
            u, body=_TEMP_PARAM_RE.sub(f".param {_TEMP_PARAM}=", u.body), temp_c=0.0)))
    if len(shapes) != 1:
        raise BatchIncompatible(
            "units differ in more than process, supply and temperature; "
            "one request cannot express them")
    points = {(u.process_name, u.lifted) for u in units}
    temps = sorted({u.temp_c for u in units})
    cells = {(u.process_name, u.lifted, u.temp_c) for u in units}
    if not len(units) == len(cells) == len(points) * len(temps):
        raise BatchIncompatible("units are not a full process x supply x temperature grid")

    request = _build_request(units, cfg.pdk, cfg)
    request["corners"]["temperature_c"] = temps
    request["corners"]["temperature_param"] = _TEMP_PARAM
    # Preserve the host settings before deduplication with deck commands.
    path = _write_staged_request(
        units[0].body, request, cfg.stage_root / name, host_init=units[0].host_init)
    return StagedRequest(name, path, request, tuple(units), tuple(range(len(units))))


def check_envelope_input(report: dict, body: bytes, request: bytes) -> None:
    """Verify both links from the fleet report to the exact submitted request."""
    try:
        recorded = report["provenance"]["input"]["content_hash"]
    except (KeyError, TypeError) as exc:
        raise BatchResultError("report is missing provenance.input.content_hash") from exc
    if recorded != "sha256:" + hashlib.sha256(body).hexdigest():
        raise BatchResultError("report provenance.input.content_hash disagrees with body.spice")
    header = _REQUEST_HASH_PREFIX + hashlib.sha256(request).hexdigest()
    if body.splitlines()[1:2] != [header.encode("ascii")]:
        raise BatchResultError("body.spice is missing or disagrees with the executed request.json digest")


def check_envelope(report: dict, staged: StagedRequest, cfg: BatchConfig | None) -> None:
    """Refuse a report that is not a complete fleet result for ``staged``.

    A corner that ran and missed a limit (``fail``) is a result and passes
    this check. A corner that is missing, duplicated, errored or lacks a
    finite value for any requested measurement is not one. During offline
    replay, pass cfg=None to compare with the archived client PDK digest.
    """
    _fleet_gate(report, cfg)
    corners = report.get("corners")
    if not isinstance(corners, list) or not all(isinstance(c, dict) for c in corners):
        raise BatchResultError("report is not a corner report")
    if len(corners) != len(staged.units):
        raise BatchResultError(
            f"report has {len(corners)} corners, the request {len(staged.units)}")
    for u in staged.units:
        hits = _match(corners, u)
        if len(hits) != 1:
            raise BatchResultError(f"{u.key}: {len(hits)} matching corners in the report")
        _, _, diags, meas, _ = _corner_fields(hits[0])
        status = hits[0].get("status")
        if status not in ("pass", "fail"):
            why = "; ".join(str(d.get("message", "")) for d in diags)
            raise BatchResultError(f"{u.key}: corner status {status!r}: {why[:400]}")
        values = {m["name"]: _finite(m.get("value")) for m in meas}
        absent = [n for n, _, _ in u.measurements if values.get(n) is None]
        if absent:
            raise BatchResultError(f"{u.key}: no finite value for {', '.join(absent)}")


def submit_envelope(staged: StagedRequest, cfg: BatchConfig, workdir: Path) -> dict:
    """Submit a :func:`stage_envelope` request and, once the report passes
    :func:`check_envelope`, keep it as ``report.json`` beside the request.
    Raises :class:`BatchError` otherwise; there is no local fallback."""
    poll = cfg.poll_timeout_s or _corner_bound(staged)
    report = invoke_klt(staged.path, workdir, cfg,
                        cfg.client_timeout(poll),
                        extra_args=("--portable-paths",))
    check_envelope(report, staged, cfg)
    body = staged.path.with_name(staged.request["netlist"])
    check_envelope_input(report, body.read_bytes(), staged.path.read_bytes())
    staged.report_path.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    return report


def _refuse_duplicate_keys(keys: Sequence[str]) -> None:
    """A result keyed by a name two units share could not be attributed
    back (and a deck-list request's ids are its unit directory names)."""
    if len(set(keys)) != len(keys):
        dup = sorted({k for k in keys if keys.count(k) > 1})
        raise BatchIncompatible(f"duplicate unit keys in one submission: {', '.join(dup[:5])}")


def group_units(units: list[BatchUnit]) -> list[list[int]]:
    """Indices of ``units``, grouped into one ``klt sim`` request each.

    Units that share body/analysis/measurements/specs/temperature become one
    request (a process x parameter matrix, sparse cells excluded); every
    other unit is its own. The one home for that rule: both
    :func:`stage_requests` and :func:`run_units` group through here, so a
    staged request set and a submitted one can never be packaged differently.
    Duplicate keys are refused -- a result keyed by a name two units share
    could not be attributed back.
    """
    _refuse_duplicate_keys([u.key for u in units])
    groups: dict[tuple, list[int]] = {}
    for i, u in enumerate(units):
        groups.setdefault(_unit_group_key(u), []).append(i)
    return list(groups.values())


def max_units_per_job(timeout_s: int, max_job_seconds: int = DEFAULT_MAX_JOB_SECONDS) -> int:
    """How many units at ``timeout_s`` apiece one fleet job may hold.

    klt bounds a corner request's job before submit by its serial worst case,
    ``timeout_s x units + 120 s``, against the fleet's whole-job ceiling
    ``max_job_seconds`` (a bound equal to the ceiling passes), and only warns
    when it is over: the job still goes out, and a job the fleet kills at the
    ceiling takes every unit of it with it. So this is the packing limit a
    caller enforces itself. At klt's default ``timeout_s`` of 1800 s it is 1
    -- one unit per job, no packing; at 300 s it is 11.

    Raises :class:`BatchError` for a timeout that is not a positive whole
    number of seconds, or that not even one unit fits under.
    """
    if isinstance(timeout_s, bool) or not isinstance(timeout_s, int) or timeout_s <= 0:
        raise BatchError(
            f"per-unit timeout_s must be a positive whole number of seconds, not {timeout_s!r}"
        )
    fit = (max_job_seconds - _JOB_SLACK_S) // timeout_s
    if fit < 1:
        raise BatchError(
            f"per-unit timeout_s={timeout_s} fits no unit under the fleet's whole-job ceiling of "
            f"{max_job_seconds} s (units x timeout_s + {_JOB_SLACK_S} s must stay within it); "
            f"lower it to at most {max_job_seconds - _JOB_SLACK_S} s"
        )
    return fit


def _distinct_corners(a: BatchUnit, b: BatchUnit) -> bool:
    """Can one process × parameter matrix represent both executions exactly?

    The group key already matches temperature and parameter names. klt gets
    one execution per process and parameter row. Request construction folds
    nearly equal rows together, so keep those apart too.
    """
    if a.lifted == b.lifted:
        return a.process_name != b.process_name
    return any(not _same(av, bv) for (_, av), (_, bv) in zip(a.lifted, b.lifted))


def _within_job_ceiling(units: Sequence[BatchUnit], groups: list[list[int]],
                        max_job_seconds: int | None) -> list[list[int]]:
    """Pack each bounded request with at most one execution per matrix cell.

    Units of one group share a timeout. Allocate them in input order to the
    first compatible request with space. A timeout that fits no unit refuses
    the run before staging. Unbounded grid callers keep their original groups.
    """
    if max_job_seconds is None:
        return groups
    batches: list[list[int]] = []
    for indices in groups:
        fit = max_units_per_job(units[indices[0]].timeout_s, max_job_seconds)
        open_batches: list[list[int]] = []
        for i in indices:
            for batch in open_batches:
                if all(_distinct_corners(units[i], units[j]) for j in batch):
                    break
            else:
                batch = []
                batches.append(batch)
                open_batches.append(batch)
            batch.append(i)
            if len(batch) == fit:
                open_batches.remove(batch)
    return batches


def plan_requests(units: list[BatchUnit], max_job_seconds: int | None = None) -> list[list[int]]:
    """Indices of ``units``, one list per ``klt sim`` request :func:`run_units`
    submits for them: :func:`group_units`, then :func:`_within_job_ceiling`
    under ``max_job_seconds``. The one home for that pairing, so a caller
    reading back what a run submitted (``runner.replay_decks``) plans the
    same requests the run did. Nothing is staged and ``klt`` is not needed."""
    return _within_job_ceiling(units, group_units(units), max_job_seconds)


def _stage_group(units: list[BatchUnit], cfg: BatchConfig, indices: list[int],
                 *, named: bool = False) -> StagedRequest:
    members = [units[i] for i in indices]
    name = _group_name(members)
    req_path, request = _stage(members, cfg.pdk, cfg, name,
                               request_name=f"{name}.json" if named else "request.json")
    return StagedRequest(name=name, path=req_path, request=request,
                         units=tuple(members), indices=tuple(indices))


def stage_requests(units: list[BatchUnit], cfg: BatchConfig,
                   *, named: bool = True) -> list[StagedRequest]:
    """Group ``units`` and write one ``klt sim`` request per group, submitting
    nothing (#496).

    The request-building half of :func:`run_units`: same grouping
    (:func:`group_units`), same staging (:func:`_stage_group`), same request
    shape -- it simply stops before ``klt`` is invoked, so it needs neither
    ``klt`` on PATH nor a reachable fleet. ``named`` writes each request as
    ``<group>.json`` rather than ``request.json``, so a whole set is
    distinguishable in one listing and can be passed to ``klt sim
    --batch-set`` or validated one-by-one with ``klt sim <request>
    --dry-run``.
    """
    return [_stage_group(units, cfg, indices, named=named)
            for indices in group_units(units)]


# --------------------------------------------------------------------------
# deck-list request staging (#767)
# --------------------------------------------------------------------------


def _deck_id_problem(key) -> str | None:
    """Why ``key`` cannot be a ``decks[].id``, else ``None``: klt uses the
    id as the unit's directory name, so it must be one safe path segment."""
    if not isinstance(key, str) or not key.strip():
        return "is not a non-empty string"
    if any(ch in key for ch in ("/", "\\", "\x00")) or key in (".", ".."):
        return "is not a single path segment"
    return None


def check_deck_keys(keys: Sequence[str]) -> None:
    """Refuse a key klt would reject as a ``decks[].id``, or that is shared.

    An id doubles as its unit's directory name on the fleet, so it must be
    one safe path segment. Called on the keys alone, before a deck is even
    composed (:func:`runner.run_batch_decks`), so an unusable id costs
    neither composition nor staging.
    """
    _refuse_duplicate_keys(keys)
    for key in keys:
        problem = _deck_id_problem(key)
        if problem:
            raise BatchIncompatible(f"deck id {key!r} {problem}")


def group_decks(units: list[DeckUnit]) -> list[list[int]]:
    """Indices of ``units``, grouped into one deck-list request each.

    Units that share :attr:`DeckUnit.group` become one request -- and a
    deck-list request is one fleet job -- in order of first appearance. The
    deck-list counterpart of :func:`group_units`, and likewise the one home
    for the rule: :func:`run_decks` groups through here and stages each
    group with :func:`_stage_deck_group`. Keys are checked first
    (:func:`check_deck_keys`).
    """
    check_deck_keys([u.key for u in units])
    groups: dict[str, list[int]] = {}
    for i, u in enumerate(units):
        groups.setdefault(u.group, []).append(i)
    return list(groups.values())


def _build_deck_request(units: list[DeckUnit], cfg: BatchConfig) -> dict:
    """The ``klt sim`` deck-list request for a group: one ``decks[]`` entry
    per unit, each the deck itself plus the run ``.spiceinit`` and its own
    timeout. It declares no corner axis, analysis or measurement -- klt
    composes and grades nothing here -- and names the PDK only to select the
    image (``models``): the decks say which of its files to read."""
    first = units[0]
    request: dict = {
        "backend": BACKEND_BATCH,
        "engine": "ngspice",
        "models": {
            "pdk": cfg.pdk.variant,
            "lib": str(cfg.pdk.model_lib.relative_to(cfg.pdk.path)),
        },
        "decks": [
            {"id": u.key, "deck": f"{u.key}.spice", "inputs": [_DECK_SPICEINIT],
             "timeout_s": u.timeout_s}
            for u in units
        ],
        "options": {"timeout_s": first.timeout_s},
    }
    cfg.apply_request_timeouts(request)
    return request


def _stage_decks(members: list[DeckUnit], cfg: BatchConfig, name: str,
                 request_name: str = "request.json") -> tuple[Path, dict]:
    """Write one group's decks, their includes, the run ``.spiceinit`` and
    the request into ``<stage_root>/<name>``.

    Everything sits in one directory because klt resolves a deck's relative
    include targets, and the request's own deck paths, against the deck's
    real directory on this host.
    """
    stage = cfg.stage_root / name
    stage.mkdir(parents=True, exist_ok=True)
    for u in members:
        (stage / f"{u.key}.spice").write_bytes(u.text.encode("utf-8"))
    claimed: dict[str, Path] = {}
    for source in dict.fromkeys(p for u in members for p in u.includes):
        if source.name in claimed and claimed[source.name] != source:
            raise BatchIncompatible(
                f"two different includes are both staged as {source.name!r}: "
                f"{claimed[source.name]} and {source}"
            )
        claimed[source.name] = source
        shutil.copyfile(source, stage / source.name)
    (stage / _DECK_SPICEINIT).write_text(deck_spiceinit_text())
    request = _build_deck_request(members, cfg)
    req_path = stage / request_name
    req_path.write_text(json.dumps(request, indent=2) + "\n")
    return req_path, request


def _stage_deck_group(units: list[DeckUnit], cfg: BatchConfig, indices: list[int],
                      *, named: bool = False) -> StagedRequest:
    members = [units[i] for i in indices]
    name = _safe(members[0].group)
    req_path, request = _stage_decks(members, cfg, name,
                                     request_name=f"{name}.json" if named else "request.json")
    return StagedRequest(name=name, path=req_path, request=request,
                         units=tuple(members), indices=tuple(indices))


# --------------------------------------------------------------------------
# invocation
# --------------------------------------------------------------------------


def invoke_klt(req: Path, outdir: Path, cfg: BatchConfig, timeout_s: float,
               *, extra_args: tuple[str, ...] = ()) -> dict:
    """Run ``klt sim`` on ``req`` with the batch backend forced; return the
    parsed report.

    ``--wait-for-capacity cfg.wait_for_capacity_s`` is always passed (#467):
    the fleet is vCPU-budgeted, so a burst is refused routinely, and klt waits
    the refusal out with backoff instead of failing the submit. Without it a
    single-request run got one launch attempt. ``--capacity-retries`` is NOT
    passed -- ``klt sim --help`` documents it as applying with ``--batch-set``
    only.

    ``timeout_s`` must therefore already include the capacity wait; see
    :func:`run_units`. klt measures that wait on its own clock and does not
    charge it to the request's ``batch.poll_timeout_s``, whose clock starts
    once a launch succeeds.

    Re-submits only on the fleet concurrency-cap refusal, within
    ``cfg.max_cap_wait_s``; every other failure raises."""
    exe = shutil.which(cfg.klt)
    if not exe:
        raise KltMissing(
            f"'{cfg.klt}' not found on PATH; batch mode never falls back to a local ngspice run"
        )
    cmd = [exe, "sim", str(req), "-o", str(outdir), "--format", "json",
           "--wait-for-capacity", str(cfg.wait_for_capacity_s),
           "--backend", BACKEND_BATCH, *extra_args]
    deadline = time.monotonic() + cfg.max_cap_wait_s
    delay = 60.0
    while True:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            raise BatchSubmitError(
                f"klt sim for {req.parent.name} did not finish within {timeout_s:.0f}s "
                "(the fleet job may still be running)"
            ) from exc
        except OSError as exc:
            raise BatchSubmitError(f"could not execute klt: {exc}") from exc
        try:
            report = json.loads(proc.stdout) if proc.stdout.strip() else None
        except json.JSONDecodeError:
            report = None
        # A corner report, or a deck-list one (#767): enough to tell a report
        # from an error envelope; the submit path's own checks decide the rest.
        if (isinstance(report, dict) and "error" not in report
                and ("corners" in report or report.get("mode") == DECK_MODE)):
            return report
        message = _failure_text(report, proc.stderr)
        if (_CAP_REFUSAL in message or _CAP_REFUSAL in proc.stderr) and time.monotonic() + delay < deadline:
            wait = delay * random.uniform(0.5, 1.0)
            cfg.log(f"  fleet at its concurrency cap; re-submitting {req.parent.name} in {wait:.0f}s")
            cfg.sleep(wait)
            delay = min(delay * 2, 600.0)
            continue
        what = "refused or failed"
        if report is None and proc.returncode == 0:
            what = ("returned no JSON report" if not proc.stdout.strip()
                    else "returned output that is not a JSON report")
        raise BatchSubmitError(
            f"klt sim {what} for {req.parent.name} (exit {proc.returncode}): "
            f"{message or proc.stdout[:400] or 'no output'}"
        )


def _failure_text(report, stderr: str, limit: int = 800) -> str:
    """What klt said when it refused or failed, for an error message.

    klt's own error (the JSON ``error.message``) comes first. stderr follows,
    but only its TAIL is kept: klt prints advisory warnings (multi-install PDK
    resolution, job-bound notices) at the start of stderr and the actual
    failure last, so truncating the head would fill the budget with warnings
    and drop the refusal reason (#555)."""
    message = ""
    if isinstance(report, dict) and isinstance(report.get("error"), dict):
        message = str(report["error"].get("message", "")).strip()
    tail = (stderr or "").strip()
    if len(tail) > limit:
        tail = "..." + tail[-limit:]
    return (message + " " + tail).strip()


def invoke_klt_set(reqs: list[Path], outdir: Path, cfg: BatchConfig, timeout_s: float) -> dict:
    """Run ONE ``klt sim --batch-set`` over ``reqs``; return the aggregate
    envelope. Exit codes 0/3/4 carry an envelope on stdout (4 = some member
    errored or was refused: reported per member, not raised); anything else,
    or output that is not an envelope, raises :class:`BatchSubmitError`."""
    exe = shutil.which(cfg.klt)
    if not exe:
        raise KltMissing(
            f"'{cfg.klt}' not found on PATH; batch mode never falls back to a local ngspice run"
        )
    cmd = [exe, "sim", "--batch-set", *map(str, reqs),
           "--max-in-flight", str(cfg.max_in_flight),
           "--wait-for-capacity", str(cfg.wait_for_capacity_s),
           "--capacity-retries", str(cfg.capacity_retries),
           "-o", str(outdir), "--format", "json", "--backend", BACKEND_BATCH]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        raise BatchSubmitError(
            f"klt sim --batch-set ({len(reqs)} requests) did not finish within {timeout_s:.0f}s "
            "(the fleet jobs may still be running)"
        ) from exc
    except OSError as exc:
        raise BatchSubmitError(f"could not execute klt: {exc}") from exc
    try:
        env = json.loads(proc.stdout) if proc.stdout.strip() else None
    except json.JSONDecodeError:
        env = None
    if proc.returncode in (0, 3, 4) and isinstance(env, dict) and isinstance(env.get("requests"), list):
        return env
    message = _failure_text(env, proc.stderr)
    raise BatchSubmitError(
        f"klt sim --batch-set failed (exit {proc.returncode}): "
        f"{message or proc.stdout[:400] or 'no output'}"
    )


def _sha256_file(path: Path) -> str | None:
    """``path``'s SHA-256 as lowercase hex, or ``None`` if it cannot be read.

    Unreadable is not an error here: it makes the runner comparison *not
    comparable*, which is recorded as such rather than passed off as a match.
    """
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _hex64(value) -> str | None:
    """``value`` as a lowercase 64-hex digest, else ``None``.

    Absent, JSON ``null``, a non-string or anything that is not a SHA-256
    digest all mean "no usable hash" -- never guessed at, and never allowed to
    compare equal to a real digest.
    """
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    return text if _SHA256_RE.match(text) else None


def _remote_jobs(remote: dict) -> list[dict]:
    """The per-fleet-job records in ``environment.remote``.

    A single-job report carries ``job_id`` / ``runner_models_lib_sha256`` /
    ``models_lib_comparison`` on ``remote`` itself; a submission that fanned
    out to several jobs carries one entry per member under ``remote.fleet``
    (klt 0.9.2). Both shapes are gated and recorded the same way.
    """
    jobs = remote.get("fleet", [remote])
    if not isinstance(jobs, list) or not jobs or any(
        not isinstance(job, dict) or not isinstance(job.get("job_id"), str)
        or not job["job_id"].strip() for job in jobs
    ):
        raise BatchResultError(
            "report has no valid fleet job identity: this run was not executed on the "
            "batch fleet, or a shard has no job_id"
        )
    ids = [job["job_id"] for job in jobs]
    if len(set(ids)) != len(ids):
        raise BatchResultError("report contains duplicate fleet job IDs")
    if "job_ids" in remote and remote["job_ids"] != ids:
        raise BatchResultError("report's environment.remote.job_ids differ from its fleet members")
    return jobs


def _klt_comparison(value) -> tuple[str | None, str]:
    """klt's own ``models_lib_comparison`` -> ``(status, reason)``.

    ``status`` is ``None`` for a field that is absent or not an object, so a
    malformed comparison is never read as a verdict either way.
    """
    if not isinstance(value, dict):
        return None, ""
    status = value.get("status")
    reason = value.get("reason") or value.get("warning") or ""
    return (status if isinstance(status, str) else None), str(reason)[:300]


def _models_lib_rows(
    jobs: list[dict], client_hash: str | None, source: str, remedy: str,
) -> list[dict]:
    """Compare each runner's model digest with the client's and record the result.

    A missing digest leaves the job's comparison unavailable. An explicit
    mismatch invalidates the report.
    """
    rows: list[dict] = []
    for job_rec in jobs:
        job = job_rec["job_id"]
        runner_hash = _hex64(job_rec.get("runner_models_lib_sha256"))
        if runner_hash is not None and client_hash is not None and runner_hash != client_hash:
            raise BatchPdkMismatch(
                f"fleet job {job}: the runner read model library sha256 {runner_hash}. "
                f"Expected {client_hash} from {source}. To resolve the PDK mismatch, {remedy}."
            )
        if runner_hash is None:
            comparison = {"status": "not_comparable", "reason": "runner_hash_unavailable"}
        elif client_hash is None:
            comparison = {"status": "not_comparable", "reason": "client_hash_unavailable"}
        else:
            comparison = {"status": "match"}
        rows.append({
            "job_id": job,
            "runner_models_lib_sha256": runner_hash,
            "models_lib_sha256": client_hash,
            "comparison": comparison,
            "klt_models_lib_comparison": _klt_comparison(job_rec.get("models_lib_comparison"))[0],
        })
    return rows


def batch_provenance(cfg: BatchConfig) -> dict:
    """What the fleet actually simulated, for the evidence record (#468).

    One entry per accepted report in ``cfg.provenance`` plus an aggregate
    verdict: ``match`` only when every job's runner digest was compared and
    equal, otherwise ``not_comparable`` (``mismatch`` cannot appear -- such a
    report is rejected before it is recorded). ``no_accepted_report`` when the
    run accepted none, so an all-failed batch run does not render as a local
    one. Callers pass the result to ``report.build_record`` /
    ``mc_report.build_mc_record`` as ``batch=``.
    """
    jobs = list(cfg.provenance)
    statuses = {str(j.get("comparison", {}).get("status")) for j in jobs}
    if not jobs:
        overall = "no_accepted_report"
    elif statuses == {"match"}:
        overall = "match"
    else:
        overall = "not_comparable"
    return {
        "backend": BACKEND_BATCH,
        "models_lib_sha256": cfg.local_model_lib_sha256(),
        "models_lib_comparison": overall,
        "jobs": jobs,
    }


def _finite(value) -> float | None:
    """``value`` as a float if it is a finite JSON number, else ``None``.
    Booleans (a JSON ``true`` is a Python ``int``) and strings are refused."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def _match(report_corners: list[dict], unit: BatchUnit) -> list[dict]:
    hits = []
    for c in report_corners:
        if unit.process_name is not None and c.get("process") != unit.process_name:
            continue
        t = _finite(c.get("temperature_c"))
        if t is None or not _same(t, unit.temp_c):
            continue
        if unit.lifted:
            # klt reports a parameter-axis point under `params` (present only
            # when the request had such an axis), not under `supply_v`.
            pv = c.get("params")
            if not isinstance(pv, dict):
                continue
            if any(_finite(pv.get(k)) is None or not _same(_finite(pv[k]), v)
                   for k, v in unit.lifted):
                continue
        hits.append(c)
    return hits


def _archived_model_lib_sha256(report: dict) -> str | None:
    """Recover the submitting client's model digest from the two klt provenance fields."""
    client = _hex64(report["environment"].get("models_lib_sha256"))
    deck = report.get("provenance", {}).get("deck") or {}
    pin = deck.get("content_hash")
    recorded = _hex64(pin.removeprefix("sha256:")) if isinstance(pin, str) else None
    if client and recorded and client != recorded:
        raise BatchPdkMismatch("environment.models_lib_sha256 disagrees with provenance.deck.content_hash")
    return client or recorded


def _fleet_gate(report: dict, cfg: BatchConfig | None) -> tuple[str, list[dict]]:
    """Gate a report's fleet job before any unit of it is judged, and name
    what its runner read -- the seam every batch path passes through, corner
    and deck-list alike.

    Fail closed on a missing fleet identity, an incompatible runner or a
    different model library. Split reports carry one identity and model
    comparison per shard in ``environment.remote.fleet``; the aggregate
    ``job_ids`` and compatibility roll-ups are checked against those members.
    Returns ``(job_id, provenance rows)``, with all IDs joined for split jobs.
    """
    if not isinstance(report, dict) or "error" in report:
        raise BatchResultError("retained report is not a simulation report object")
    environment = report.get("environment")
    if not isinstance(environment, dict):
        raise BatchResultError("report 'environment' is not an object")
    remote = environment.get("remote")
    if not isinstance(remote, dict):
        raise BatchResultError(
            "report has no environment.remote: this run was not executed on the "
            "batch fleet, so it is rejected (no local result is accepted in batch mode)"
        )
    jobs = _remote_jobs(remote)
    job_id = remote.get("job_id") or ", ".join(job["job_id"] for job in jobs)
    if cfg is None:
        client_hash = _archived_model_lib_sha256(report)
        source = "the archived client environment"
        remedy = "check the PDK recorded by the submitting client and the fleet runner"
    else:
        client_hash = cfg.local_model_lib_sha256()
        source = str(cfg.pdk.model_lib)
        remedy = ("point PDK_ROOT (or sim/pdk.local.json) at the install the fleet runner uses, "
                  f"instead of {cfg.pdk.path} (found via {cfg.pdk.source})")
    # Older single-job reports may omit compatibility. Split reports must
    # establish it for every shard; older reports with a top-level job ID
    # already carried the overall compatibility.
    for record in [remote, *jobs] if "fleet" in remote else jobs:
        compat = record.get("runner_compatibility")
        required = record is not remote and not remote.get("job_id")
        if (compat is not None or required) and compat != "match":
            raise BatchRunnerMismatch(
                f"fleet job {record.get('job_id') or job_id}: runner_compatibility={compat!r} "
                f"(runner klt {record.get('runner_klt_version')!r}, client klt "
                f"{record.get('client_klt_version')!r}); its result is not accepted -- "
                "submit with a klt client that matches the fleet runner (--klt), or "
                "update the runner image"
            )
        klt_status, klt_reason = _klt_comparison(record.get("models_lib_comparison"))
        if klt_status == "mismatch":
            raise BatchPdkMismatch(
                f"fleet job {record.get('job_id') or job_id}: klt reports models_lib_comparison='mismatch'. "
                + (f"{klt_reason}. " if klt_reason else "")
                + f"To resolve the PDK mismatch, {remedy}."
            )
    return job_id, _models_lib_rows(jobs, client_hash, source, remedy)


def archived_fleet_job_ids(report: dict) -> list[str]:
    """Validate archived fleet provenance and return its member IDs in report order."""
    _, jobs = _fleet_gate(report, cfg=None)
    return [job["job_id"] for job in jobs]


def _collect_group(
    units: Sequence[BatchUnit], report: dict, tolerate_absent: bool, cfg: BatchConfig
) -> list[UnitOutcome]:
    job_id, provenance = _fleet_gate(report, cfg)
    corners = report.get("corners")
    if not isinstance(corners, list):
        raise BatchResultError("report 'corners' is not a list")
    if not all(isinstance(c, dict) for c in corners):
        raise BatchResultError("report contains malformed corner entries")

    outcomes: list[UnitOutcome] = []
    for u in units:
        hits = _match(corners, u)
        if not hits:
            outcomes.append(UnitOutcome(u, "error", "no result returned for this unit "
                                        f"(process={u.process_name}, temp={u.temp_c:g}, "
                                        f"params={dict(u.lifted)})", job_id=job_id))
            continue
        if len(hits) > 1:
            outcomes.append(UnitOutcome(u, "error", f"{len(hits)} results returned for this unit "
                                        "(expected exactly one)", job_id=job_id))
            continue
        outcomes.append(_judge(u, hits[0], tolerate_absent, job_id))
    unmatched = [c for c in corners if not any(any(c is h for h in _match(corners, u)) for u in units)]
    if unmatched:
        # Extra corners nobody asked for: the report does not match the request.
        raise BatchResultError(
            f"report contains {len(unmatched)} corner(s) that match no requested unit "
            f"(e.g. {unmatched[0].get('corner_id')!r})"
        )
    # Accepted: record what the fleet read. `list.append` from the group
    # threads needs no lock; the rows are only read once the run is over.
    cfg.provenance.extend(provenance)
    return outcomes


def replay_group(
    units: Sequence[BatchUnit], report: dict, cfg: BatchConfig, *, tolerate_absent: bool
) -> list[UnitOutcome]:
    """Judge a kept report for ``units`` as :func:`run_units` judged it when
    it came back -- :func:`_collect_group`: the fleet gate, then one
    :func:`_judge` per corner -- without submitting anything.

    ``units`` must be every unit of the request the report answers: a corner
    that matches none of them is a report that does not match its request,
    and the collector condemns it. Each unit's ``log_path`` is where the
    collector puts its copy of the corner's raw log; an ``ok`` outcome then
    names the fleet's own file instead (the report's ``artifacts.log``), so a
    caller reading a run back takes measurements from the artifact the job
    wrote and never from a copy a later local run could have replaced.

    A report the fleet gate condemns (:class:`BatchRunFatal`), or that does
    not account for these units, is an error outcome for every unit with the
    reason -- never an exception, and never ``ok``. ``cfg.halted`` is left as
    it was: nothing is submitted, so nothing is refused later.
    """
    try:
        outcomes = _collect_group(units, report, tolerate_absent, cfg)
    except BatchError as exc:
        return [UnitOutcome(u, "error", str(exc)) for u in units]
    corners = report["corners"]
    for out in outcomes:
        if out.ok:
            (corner,) = _match(corners, out.unit)
            out.log_path = Path(corner["artifacts"]["log"])
    return outcomes


def wrdata_text(raw_path: Path, vectors: tuple[str, ...], numdgt: int = _NUMDGT_DEFAULT) -> str:
    """The ``wrdata`` text a local run of the deck would have written, recovered
    from the corner's ASCII rawfile (#721).

    The rawfile as ``klt sim`` writes it (``set filetype=ascii`` before the
    analysis, ``write`` after it) is a header, a ``Variables:`` table of
    ``<index> <name> <type>`` rows, and a ``Values:`` section of one value per
    line, each point opened by its own index. Every probe is looked up by name
    (ngspice folds node names, so the match is case-insensitive) and the
    columns follow ``vectors``, not the rawfile. Each line is ``t v0 t v1 ...``
    in ``wrdata``'s own layout at ``numdgt`` decimals: what the local deck
    wrote, and what ``runner.parse_wrdata_trace`` reads.

    Raises :class:`BatchResultError` -- never a partial trace -- for a file
    that is missing, is not a real-valued ASCII plot, does not account for
    its own declared shape, or lacks a probed vector.
    """
    try:
        text = Path(raw_path).read_text()
    except OSError as exc:
        raise BatchResultError(f"rawfile unreadable: {exc}") from exc
    flags = re.search(r"^Flags:\s*(\S+)", text, re.M)
    if flags is None or flags.group(1) != "real":
        raise BatchResultError(
            "rawfile is not a real-valued ASCII plot "
            f"(Flags: {flags.group(1) if flags else 'absent'})"
        )
    head, sep, values = text.partition("\nValues:\n")
    if not sep or "\nVariables:\n" not in head:
        raise BatchResultError("not an ngspice ASCII rawfile: no Variables:/Values: sections")
    names: list[str] = []
    for row in head.rsplit("\nVariables:\n", 1)[1].splitlines():
        parts = row.split()
        if not parts:
            continue
        if len(parts) < 2 or parts[0] != str(len(names)):
            raise BatchResultError(f"malformed Variables: row in rawfile: {row.strip()!r}")
        names.append(parts[1])
    if not names:
        raise BatchResultError("rawfile declares no variables")
    declared = re.search(r"^No\. Points:\s*(\d+)", head, re.M)
    if declared is None:
        raise BatchResultError("rawfile declares no No. Points")
    points = int(declared.group(1))
    tokens = values.split()
    if len(tokens) != points * (len(names) + 1):
        raise BatchResultError(
            f"rawfile holds {len(tokens)} value token(s) for {points} declared "
            f"point(s) of {len(names)} variable(s)"
        )
    folded = [n.lower() for n in names]
    columns = []
    for vector in ("time", *vectors):
        try:
            columns.append(folded.index(vector.lower()))
        except ValueError:
            raise BatchResultError(
                f"rawfile holds no vector {vector!r} (it holds {', '.join(names[:8])})"
            ) from None
    rows: list[list[float]] = []
    i = 0
    for p in range(points):
        if tokens[i] != str(p):
            raise BatchResultError(f"rawfile point {p} opens with index {tokens[i]!r}")
        i += 1
        point = []
        for _ in names:
            try:
                point.append(float(tokens[i]))
            except ValueError:
                raise BatchResultError(f"rawfile value {tokens[i]!r} is not a number") from None
            i += 1
        rows.append(point)
    if not rows:
        raise BatchResultError("rawfile holds no points")
    return "".join(
        " " + "  ".join(f"{point[columns[0]]:.{numdgt}e}  {point[c]:.{numdgt}e}"
                        for c in columns[1:]) + " \n"
        for point in rows
    )


def _deck_outdir(report: dict, report_dir: Path) -> Path:
    """Locate the streams for either klt deck-list report format (#895).

    Older clients write the stream directory as a path. A scoped path is
    relative to the client's checkout or redacted. In both cases klt writes
    the streams beside the original report in ``report_dir``.
    """
    outdir = report.get("outdir")
    if isinstance(outdir, str) and outdir:
        return Path(outdir)
    if isinstance(outdir, dict) and "path" in outdir:
        scope, path = outdir.get("scope"), outdir["path"]
        if scope in ("external", "absent") and path is None:
            return report_dir
        if scope == "repo" and isinstance(path, str) and path and "\x00" not in path:
            relative = Path(path)
            if not relative.is_absolute() and ".." not in relative.parts:
                return report_dir
    raise BatchResultError("report 'outdir' is not a path: the units' streams cannot be located")


def _member_report(entry: dict, outdir: Path) -> Path | None:
    """Locate a completed member's report in this invocation's fresh output directory.

    An error *report* can contain passing units. A submission error or an empty
    job list, however, means the member has no fleet report to collect.
    """
    if (entry.get("error") is not None or entry.get("job_ids") == []
            or entry.get("status") in ("pending", "running", "dry_run", "refused")):
        return None
    for key in ("report", "dir"):
        value = entry.get(key)
        if isinstance(value, str) and value:
            path = Path(value)
            if key == "dir":
                path = path / "report.json"
            if path.is_file() and path.resolve().is_relative_to(outdir.resolve()):
                return path
    return None


def _collect_decks(units: Sequence[DeckUnit], report: dict, cfg: BatchConfig,
                   report_dir: Path) -> list[UnitOutcome]:
    """Deck-list counterpart of :func:`_collect_group`: the same fleet gate
    (:func:`_fleet_gate`), then one :func:`_judge_deck` per unit, matched by
    ``decks[].id``. A unit the report does not account for is an error
    outcome; a duplicate id, or a unit nobody requested, condemns the whole
    report; and what the runner read is recorded only once every unit is
    judged. ``report_dir`` is the directory klt wrote ``report`` in, where
    the streams sit when the report's ``outdir`` names no path
    (:func:`_deck_outdir`)."""
    job_id, provenance = _fleet_gate(report, cfg)
    outdir = _deck_outdir(report, report_dir)
    entries = report.get("units")
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise BatchResultError("report 'units' is not a list of objects")
    by_id: dict[str, dict] = {}
    for entry in entries:
        uid = entry.get("id")
        if not isinstance(uid, str) or not uid:
            raise BatchResultError("report contains a unit entry without a string id")
        if uid in by_id:
            raise BatchResultError(f"report contains unit {uid!r} more than once")
        by_id[uid] = entry
    outcomes = [_judge_deck(u, by_id.pop(u.key, None), outdir, job_id) for u in units]
    if by_id:
        # Extra units nobody asked for: the report does not match the request.
        raise BatchResultError(
            f"report contains {len(by_id)} unit(s) that match no requested unit "
            f"(e.g. {sorted(by_id)[0]!r})"
        )
    cfg.provenance.extend(provenance)
    return outcomes


def _judge_deck(u: DeckUnit, entry: dict | None, outdir: Path, job_id: str) -> UnitOutcome:
    """One deck-list unit -> ``ok`` only if the fleet ran *this* deck to a
    clean engine exit and returned both of its streams.

    klt grades nothing on this path -- a unit is ``pass`` when ``ngspice -b``
    exited 0 -- so the unit must agree with itself before its log is
    accepted: no error diagnostic under ``pass``, exit code 0, and the deck
    digest klt hashed on the runner equal to the digest of the deck this
    harness composed (a seed that did not survive transport would otherwise
    simulate silently as a different die). The log is then the unit's two
    streams joined as the local runner joins them, written after every check
    -- a unit that fails any of them leaves no log behind.
    """
    if entry is None:
        return UnitOutcome(u, "error", "no result returned for this unit", job_id=job_id)

    def malformed(what: str) -> UnitOutcome:
        return UnitOutcome(u, "error", f"malformed klt result for this unit: {what}", job_id=job_id)

    runtime = entry.get("duration_s")
    seconds = 0.0 if runtime is None else _finite(runtime)
    if seconds is None:
        return malformed(f"duration_s is not a finite number: {runtime!r}")
    diags = entry.get("diagnostics")
    if diags is None:
        diags = []
    if not isinstance(diags, list) or not all(isinstance(d, dict) for d in diags):
        return malformed("diagnostics is not a list of objects")

    def fail(msg: str) -> UnitOutcome:
        return UnitOutcome(u, "error", msg, seconds=seconds, job_id=job_id)

    errors = [d for d in diags if d.get("severity") == "error"]
    detail = "; ".join(f"{d.get('code')}: {d.get('message', '')}".strip() for d in errors)[:600]
    status = entry.get("status")
    if status != "pass":
        return fail(f"klt unit status {status!r}" + (f": {detail}" if detail else ""))
    if errors:
        return fail(f"klt unit status 'pass' contradicts its error diagnostic(s): {detail}")
    code = entry.get("exit_code")
    if isinstance(code, bool) or code != 0:
        return fail(f"klt unit status 'pass' but the engine exited {code!r}")
    digest = _hex64(entry.get("deck_sha256"))
    if digest != hashlib.sha256(u.text.encode("utf-8")).hexdigest():
        return fail("the deck the fleet ran is not the deck this harness composed "
                    f"(klt hashed {entry.get('deck_sha256')!r})")
    streams: list[bytes] = []
    for stream, filename in (("stdout", _DECK_STDOUT), ("stderr", _DECK_STDERR)):
        rel = entry.get(stream)
        path = outdir / rel if isinstance(rel, str) and rel else None
        if path is None or not path.is_file():
            return fail(f"klt returned no raw {filename} stream for this unit")
        streams.append(path.read_bytes())
    log = streams[0] + b"\n" + streams[1]
    if _ABORTED in log.decode("utf-8", errors="replace"):
        return fail(f"the analysis aborted on the fleet (ngspice: '{_ABORTED}'); "
                    f"see {outdir / entry['stdout']}")
    u.log_path.parent.mkdir(parents=True, exist_ok=True)
    u.log_path.write_bytes(log)
    return UnitOutcome(u, "ok", log_path=u.log_path, seconds=seconds, job_id=job_id)


def _corner_fields(c: dict) -> tuple[float, str | None, list[dict], list[dict], str | None]:
    """The nested fields ``_judge`` consumes, type-checked. Raises
    :class:`BatchResultError` (with the offending field named) for a corner
    whose containers are not the shape of a klt report, so a malformed report
    is an error outcome rather than a ``TypeError``/``ValueError`` escaping
    from deep inside the judgement -- or, worse, being silently skipped.

    Returns ``(runtime_s, log path | None, diagnostics, measurements, raw
    path | None)``."""
    runtime = c.get("runtime_s")
    seconds = 0.0 if runtime is None else _finite(runtime)
    if seconds is None:
        raise BatchResultError(f"corner field runtime_s is not a finite number: {runtime!r}")

    artifacts = c.get("artifacts")
    if artifacts is None:
        artifacts = {}
    if not isinstance(artifacts, dict):
        raise BatchResultError(f"corner field artifacts is not an object: {type(artifacts).__name__}")
    log = artifacts.get("log")
    if log is not None and not isinstance(log, str):
        raise BatchResultError(f"corner field artifacts.log is not a path string: {log!r}")
    raw = artifacts.get("raw")
    if raw is not None and not isinstance(raw, str):
        raise BatchResultError(f"corner field artifacts.raw is not a path string: {raw!r}")

    diags = c.get("diagnostics")
    if diags is None:
        diags = []
    if not isinstance(diags, list) or not all(isinstance(d, dict) for d in diags):
        raise BatchResultError("corner field diagnostics is not a list of objects")
    if any("code" in d and not isinstance(d["code"], str) for d in diags):
        raise BatchResultError("corner field diagnostics contains a non-string code")

    meas = c.get("measurements")
    if meas is None:
        meas = []
    if not isinstance(meas, list) or not all(isinstance(m, dict) for m in meas):
        raise BatchResultError("corner field measurements is not a list of objects")
    if not all(isinstance(m.get("name"), str) and m["name"] for m in meas):
        raise BatchResultError("corner field measurements has an entry without a string name")
    names = [m["name"] for m in meas]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise BatchResultError(
            f"corner field measurements names {', '.join(dup)} more than once")
    return seconds, log or None, diags, meas, raw or None


def measurement_values(
    meas: Sequence[dict], wanted: Sequence[str],
) -> tuple[dict[str, float | None], list[str], list[str]]:
    """``(values, absent, malformed)`` of a corner's reported measurements.

    A requested value must be ``null`` or a finite number; anything else is
    listed in ``malformed`` as ``name=value``. ``meas`` must already have
    unique string names (:func:`_corner_fields`).
    """
    raw = {m["name"]: m.get("value") for m in meas}
    values = {n: (None if v is None else _finite(v)) for n, v in raw.items()}
    malformed = [f"{n}={raw[n]!r}" for n in wanted
                 if raw.get(n) is not None and values[n] is None]
    return values, [n for n in wanted if values.get(n) is None], malformed


def only_missing_measurements(codes: Collection[str]) -> bool:
    """Include follow-on expression errors only alongside a missing input."""
    return (bool(ABSENT_MEASUREMENT_CODES.intersection(codes))
            and set(codes) <= ABSENT_MEASUREMENT_CODES | {_DERIVED_ABSENT})


def corner_engine_completed(
    corner: dict, errors: Sequence[dict], *, log_text: str | None = None,
) -> bool:
    """Require a clean engine exit for a corner with missing measurements.

    A live run has a readable raw log. For recovery from a retained report
    alone, require klt to say the solve completed for each missing measurement.
    """
    code = corner.get("engine_exit_code")
    if type(code) is not int or code != 0:
        return False
    if log_text is not None:
        return _ABORTED not in log_text
    missing = [d for d in errors if d.get("code") in ABSENT_MEASUREMENT_CODES]
    return bool(missing) and all(
        re.search(r"\bstep '[^']+' completed\b", str(d.get("message", ""))) for d in missing
    )


def verify_partial_measurements(
    corner: dict, errors: Sequence[dict], wanted: Sequence[str], absent: Sequence[str],
    *, log_text: str | None = None,
) -> None:
    """Require a missing and a finite *requested* output from a completed solve."""
    if not absent:
        raise BatchResultError("no requested measurement is absent")
    if len(absent) == len(wanted):
        raise BatchResultError("no requested measurement produced a value")
    if not corner_engine_completed(corner, errors, log_text=log_text):
        raise BatchResultError("not a completed run "
                               f"(engine_exit_code={corner.get('engine_exit_code')!r})")


def retained_readings(corner: dict, wanted: Sequence[str], *, partial: bool) -> dict[str, float]:
    """Read the named bench outputs from a retained report, as the live grader does."""
    _, _, diags, meas, _ = _corner_fields(corner)
    values, absent, malformed = measurement_values(meas, wanted)
    if malformed:
        raise BatchResultError("requested measurement value(s) not a finite number: "
                               + ", ".join(malformed)[:600])
    if partial:
        errors = [d for d in diags if d.get("severity") == "error"]
        if corner.get("status") != "error" or not only_missing_measurements(
                {d.get("code", "?") for d in errors}):
            raise BatchResultError("not a completed run with only missing measurements")
        verify_partial_measurements(corner, errors, wanted, absent)
    return {name: values[name] for name in wanted if values.get(name) is not None}


def _judge(u: BatchUnit, c: dict, tolerate_absent: bool, job_id: str) -> UnitOutcome:
    """One matched corner -> ``ok`` only if every field agrees it succeeded.

    Checked before the raw log is copied: the containers are well formed;
    every requested measurement is either absent (``null``) or a finite
    number (not a string, boolean, NaN or infinity); an error-level
    diagnostic is never accepted under a ``pass`` label; and the
    absent-measurement exception (``tolerate_absent``) applies only to a corner
    klt itself labelled ``error`` whose engine completed, whose error
    diagnostics are all absence codes and that has an absent requested
    measurement.

    For a trace unit (:attr:`BatchUnit.trace`, #721) the corner's rawfile is
    the measurement: it must exist, account for its own declared shape and
    hold every probed vector (:func:`wrdata_text`), and the recovered trace is
    written to ``trace.path`` -- after the log copy, so a corner that fails
    any check above leaves neither behind.
    """
    try:
        seconds, log, diags, meas, raw = _corner_fields(c)
    except BatchResultError as exc:
        return UnitOutcome(u, "error", f"malformed klt result for this unit: {exc}", job_id=job_id)
    errors = [d for d in diags if d.get("severity") == "error"]
    codes = sorted({str(d.get("code", "?")) for d in errors})
    detail = "; ".join(f"{d.get('code')}: {d.get('message', '')}".strip() for d in errors)[:600]
    wanted = [n for n, _, _ in u.measurements]
    values, absent, malformed = measurement_values(meas, wanted)
    status = c.get("status")

    def fail(msg: str) -> UnitOutcome:
        return UnitOutcome(u, "error", msg, values=values, absent=absent, seconds=seconds, job_id=job_id)

    if malformed:
        return fail("requested measurement value(s) not a finite number: "
                    + ", ".join(malformed)[:600])
    if status == "pass" and errors:
        return fail(f"klt corner status 'pass' contradicts its error diagnostic(s) "
                    f"[{', '.join(codes)}]: {detail}")
    missing_measurements_only = status == "error" and only_missing_measurements(codes)

    if not log or not Path(log).is_file():
        return fail(f"klt returned no raw log for this unit (status={status!r}"
                    f"{', ' + detail if detail else ''})")

    try:
        log_text = Path(log).read_text(errors="replace")
    except OSError as exc:
        return fail(f"klt raw log is unreadable: {exc}")
    if _ABORTED in log_text:
        return fail(f"the analysis aborted on the fleet (ngspice: '{_ABORTED}'); "
                    f"see {log}" + (f" [{', '.join(codes)}]" if codes else ""))
    if missing_measurements_only or (status == "pass" and tolerate_absent and absent):
        try:
            verify_partial_measurements(c, errors, wanted, absent, log_text=log_text)
        except BatchResultError as exc:
            return fail(f"{exc}" + (f" [{', '.join(codes)}]: {detail}" if codes else ""))
    elif wanted and len(absent) == len(wanted):
        return fail(f"no requested measurement produced a value (status={status!r}"
                    + (f" [{', '.join(codes)}]" if codes else "")
                    + f"); the analysis most likely did not run -- see {log}")

    tolerated = tolerate_absent and missing_measurements_only and _DERIVED_ABSENT not in codes
    if status != "pass" and not tolerated:
        outcome = fail(f"klt corner status {status!r}" + (f" [{', '.join(codes)}]" if codes else "")
                       + (f": {detail}" if detail else "")
                       + (f" (measurement(s) without a value: {', '.join(absent)})" if absent else ""))
        # The unit stays an error; this only lets a caller keep its finite readings.
        outcome.missing_measurements_only = missing_measurements_only and u.trace is None
        return outcome
    if absent and not tolerate_absent:
        return fail(f"requested measurement(s) missing from the result: {', '.join(absent)}")

    trace = ""
    if u.trace is not None:
        # A corner with no rawfile did not produce its waveform, exactly as a
        # corner with no value at all did not run: never ok, never a stale file.
        u.trace.path.unlink(missing_ok=True)
        if not raw or not Path(raw).is_file():
            return fail(f"klt returned no rawfile for this trace unit (status={status!r}"
                        f"{', ' + detail if detail else ''})")
        try:
            trace = wrdata_text(raw, u.trace.vectors, u.trace.numdgt)
        except BatchResultError as exc:
            return fail(f"klt rawfile holds no usable trace for this unit: {exc}")

    u.log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(log, u.log_path)  # byte-for-byte; never rewritten
    except OSError as exc:
        return fail(f"could not copy the klt raw log: {exc}")
    if u.trace is not None:
        try:
            u.trace.path.parent.mkdir(parents=True, exist_ok=True)
            u.trace.path.write_text(trace)
        except OSError as exc:
            return fail(f"could not write the recovered trace to {u.trace.path}: {exc}")
    return UnitOutcome(u, "ok", values=values, absent=absent, log_path=u.log_path,
                       seconds=seconds, job_id=job_id)


@dataclass(frozen=True)
class _RequestKind:
    """What differs between a corner request and a deck-list request inside
    :func:`_submit`: how one group is staged (``named`` for ``--batch-set``),
    how its report is recognised and collected, and the serial bound its
    fleet job is given."""

    stage: Callable[[list[int], bool], StagedRequest]
    #: Raises on a report that is not this kind's -- before any evidence of
    #: it is kept.
    validate: Callable[[StagedRequest, dict], None]
    #: ``collect(staged, report, report_dir)``: ``report_dir`` is the
    #: directory klt wrote ``report`` in -- the original, never the staged
    #: evidence copy -- where a deck-list report's unit streams sit when its
    #: own ``outdir`` names no path (#895).
    collect: Callable[[StagedRequest, dict, Path], list[UnitOutcome]]
    bound: Callable[[StagedRequest], float]


def _corner_bound(staged: StagedRequest) -> float:
    """klt's own poll bound for a corner request: every corner it expands
    to -- the sparse cells ``exclude`` carves back out included -- at the
    deck's timeout, plus klt's allowance."""
    return staged.units[0].timeout_s * (
        len(staged.units) + len(staged.request.get("exclude", []))) + 1800 + 120


def _deck_bound(staged: StagedRequest) -> float:
    """The fleet's own bound on a deck-list job: the fully serial sum of its
    units' timeouts, plus klt's allowance."""
    return sum(u.timeout_s for u in staged.units) + _JOB_SLACK_S


def _submit(
    units: Sequence[BatchUnit | DeckUnit],
    batches: list[list[int]],
    cfg: BatchConfig,
    kind: _RequestKind,
    *,
    jobs: int,
    on_outcome: Callable[[UnitOutcome], None] | None,
    evidence_dir: Path | None,
    batch_set: bool = False,
) -> list[UnitOutcome]:
    """Stage, submit, judge and deliver ``batches`` (index lists into
    ``units``) -- the submission half :func:`run_units` and
    :func:`run_decks` share, so a corner request and a deck-list request
    cannot be submitted differently.

    Each group goes out as one request: one blocking ``klt sim`` apiece
    (``jobs`` bound how many are in flight), or, with ``batch_set``, every
    request of the run through ONE ``klt sim --batch-set`` (#440).
    A refused request or malformed report is an error outcome for that
    request's units only -- never a dropped or ``ok`` one -- and a run-wide
    fatal rejection (:class:`BatchRunFatal`) halts every later request on
    this config. A missing ``klt`` raises :class:`KltMissing`.

    Every outcome cites the request that was staged for it and, when klt
    returned a report that was kept, that report (:func:`_cite`).
    """
    if not shutil.which(cfg.klt):
        raise KltMissing(
            f"'{cfg.klt}' not found on PATH; batch mode never falls back to a local ngspice run"
        )

    results: list[UnitOutcome | None] = [None] * len(units)

    def keep(staged: StagedRequest, report: dict) -> None:
        """Write the report beside its request, and into the evidence dir."""
        staged.report_path.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
        if evidence_dir is not None:
            evidence_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(staged.path, evidence_dir / f"klt-{staged.name}.request.json")
            shutil.copyfile(staged.report_path,
                            evidence_dir / f"klt-{staged.name}.report.json")

    def cite(staged: StagedRequest | None, outs: list[UnitOutcome], kept: Path | None) -> None:
        """Name on each outcome the request staged for its unit, and the report
        this submission kept for it (``kept``: the file :func:`keep` wrote in
        THIS call, never whatever an earlier run left in the stage dir)."""
        for out in outs:
            out.request_path = staged.path if staged is not None else None
            out.report_path = kept

    def deliver(indices: Sequence[int], outs: list[UnitOutcome]) -> None:
        for i, out in zip(indices, outs):
            results[i] = out
            if on_outcome is not None:
                on_outcome(out)

    def do_group(indices: list[int]) -> None:
        members = [units[i] for i in indices]
        staged: StagedRequest | None = None
        kept: Path | None = None
        try:
            if cfg.halted:
                raise BatchRunFatal(f"not submitted: {cfg.halted}")
            staged = kind.stage(indices, False)
            poll = cfg.poll_timeout_s or kind.bound(staged)
            # klt writes the report -- and, for a deck list, the units'
            # streams -- into `report_dir`; `keep` below copies the report
            # beside the request, so the streams are read from here (#895).
            report_dir = staged.path.parent / "klt"
            # The capacity wait is additive, not part of ``poll`` (#467): klt
            # runs it on its own clock before the poll clock starts, so a
            # submit that waits out a full refusal window and then runs must
            # not be killed by our own subprocess bound.
            report = invoke_klt(staged.path, report_dir, cfg, cfg.client_timeout(poll))
            kind.validate(staged, report)
            keep(staged, report)
            kept = staged.report_path
            outs = kind.collect(staged, report, report_dir)
        except KltMissing:
            raise
        except BatchRunFatal as exc:
            if not cfg.halted:
                cfg.halted = f"an earlier request in this run was rejected: {exc}"
            outs = [UnitOutcome(u, "error", str(exc)) for u in members]
        except BatchError as exc:
            outs = [UnitOutcome(u, "error", str(exc)) for u in members]
        cite(staged, outs, kept)
        deliver(indices, outs)

    def do_set(batches: list[list[int]]) -> None:
        """Submit these requests together through ``klt sim --batch-set`` (#440).
        A member klt refused, or whose report is missing/malformed, is an error
        outcome for that member's units only -- never dropped, never ok.

        Each member's report is read from the file its entry names -- by
        ``report`` or by ``dir`` (:func:`_member_report`) -- and that file's
        directory is where its unit streams sit when the report's ``outdir``
        names no path (#895)."""
        if cfg.halted:
            for b in batches:
                deliver(b, [UnitOutcome(units[i], "error", f"not submitted: {cfg.halted}") for i in b])
            return
        staged: list[StagedRequest] = [kind.stage(b, True) for b in batches]
        longest = max(kind.bound(s) for s in staged)
        waves = -(-len(staged) // max(1, cfg.max_in_flight))
        timeout = cfg.client_timeout(cfg.poll_timeout_s or longest, waves)
        outdir = cfg.stage_root.resolve() / "klt-set"
        try:
            # klt leaves a refused member's old report and streams in place.
            # Reserve an empty output tree for this invocation, including retries.
            try:
                outdir.mkdir()
            except FileExistsError:
                outdir = Path(tempfile.mkdtemp(prefix="klt-set-", dir=outdir.parent))
            env = invoke_klt_set([s.path for s in staged], outdir, cfg, timeout)
        except KltMissing:
            raise
        except (BatchError, OSError) as exc:
            for s in staged:
                outs = [UnitOutcome(u, "error", str(exc)) for u in s.units]
                cite(s, outs, None)
                deliver(s.indices, outs)
            return
        by_request = {}
        for entry in env["requests"]:
            if isinstance(entry, dict) and isinstance(entry.get("request"), str):
                by_request[Path(entry["request"]).resolve()] = entry
        for s in staged:
            entry = by_request.get(s.path.resolve())
            kept: Path | None = None
            try:
                if entry is None:
                    raise BatchResultError("klt returned no entry for this request")
                rpt = _member_report(entry, outdir)
                if rpt is None:
                    err = entry.get("error") if isinstance(entry.get("error"), dict) else {}
                    raise BatchSubmitError(
                        f"klt sim --batch-set: request {s.path.name} {entry.get('status')!r} with no "
                        f"report ({err.get('code', '?')}: {str(err.get('message', ''))[:600]})")
                report = json.loads(rpt.read_text())
                kind.validate(s, report)
                keep(s, report)
                kept = s.report_path
                outs = kind.collect(s, report, rpt.parent)
            except (BatchError, OSError, json.JSONDecodeError) as exc:
                # The whole set was already submitted in one klt call, so
                # halting cannot un-submit a member -- but it still refuses a
                # later `run_units` on this config, as `do_group` does.
                if isinstance(exc, BatchRunFatal) and not cfg.halted:
                    cfg.halted = f"an earlier request in this run was rejected: {exc}"
                outs = [UnitOutcome(u, "error", str(exc)) for u in s.units]
            cite(s, outs, kept)
            deliver(s.indices, outs)

    if batch_set and batches:
        do_set(batches)
    elif jobs <= 1 or len(batches) == 1:
        for b in batches:
            do_group(b)
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            for fut in [pool.submit(do_group, b) for b in batches]:
                fut.result()
    return [r for r in results if r is not None]


def run_units(
    units: list[BatchUnit],
    cfg: BatchConfig,
    *,
    tolerate_absent: bool = False,
    jobs: int = 1,
    on_outcome: Callable[[UnitOutcome], None] | None = None,
    max_job_seconds: int | None = None,
    copy_group_evidence: bool = True,
) -> list[UnitOutcome]:
    """Submit ``units`` through ``klt sim --backend batch``; one outcome each,
    in input order.

    Units are grouped and staged by the same :func:`group_units` /
    :func:`_stage_group` pair :func:`stage_requests` uses, so a submitted
    request is packaged exactly as ``--emit-request`` would have written it.

    ``tolerate_absent`` keeps a corner whose only error diagnostics are an
    absent ``.meas`` (see :data:`ABSENT_MEASUREMENT_CODES`) as ``ok`` with
    the gap listed in ``absent`` -- the contract of the control scripts,
    where an absent measurement means "never happened". Request-level
    failures become error outcomes for that request's units; a missing
    ``klt`` raises :class:`KltMissing`. Pre-composed decks go through
    :func:`run_decks`, which shares this function's submission half.

    ``max_job_seconds`` (the fleet's whole-job ceiling,
    :data:`DEFAULT_MAX_JOB_SECONDS`) cuts each group, in input order, into
    requests of distinct corners with at most :func:`max_units_per_job` units.
    Each request's bound ``units x timeout_s + 120 s`` stays within the ceiling.
    ``None`` -- the default, and what every grid and Monte Carlo caller gets
    -- submits each group whole, as before, whatever its bound (klt then
    only warns). A timeout that fits no unit raises :class:`BatchError`
    before anything is staged.

    Each request is one blocking ``klt sim``, at most ``jobs`` in flight;
    ``cfg.batch_set`` does not apply here.
    A caller writing its own evidence into ``cfg.evidence_dir`` can disable
    the extra per-group copies there with ``copy_group_evidence=False``.
    The staged request and report remain available on each outcome.
    """

    def validate(staged: StagedRequest, report: dict) -> None:
        if not isinstance(report, dict) or "corners" not in report or "error" in report:
            raise BatchResultError(f"request {staged.path.name}: report is not a corner report")

    return _submit(
        units, plan_requests(units, max_job_seconds), cfg,
        _RequestKind(
            stage=lambda indices, named: _stage_group(units, cfg, indices, named=named),
            validate=validate,
            collect=lambda staged, report, report_dir: _collect_group(
                list(staged.units), report, tolerate_absent, cfg),
            bound=_corner_bound,
        ),
        jobs=jobs, on_outcome=on_outcome,
        evidence_dir=cfg.evidence_dir if copy_group_evidence else None,
    )


def run_decks(
    units: list[DeckUnit],
    cfg: BatchConfig,
    *,
    jobs: int = 1,
    on_outcome: Callable[[UnitOutcome], None] | None = None,
) -> list[UnitOutcome]:
    """Submit pre-composed decks as ``klt sim`` deck-list requests; one
    outcome each, in input order (#767).

    Units are grouped by :func:`group_decks` -- one request, so one fleet
    job, per group -- and staged by :func:`_stage_deck_group` into
    ``<stage_root>/<group>/``. Submission, evidence, halting and delivery are
    :func:`run_units`' own; what a deck unit must satisfy to be ``ok`` is
    :func:`_judge_deck`, and there is no ``tolerate_absent``: klt parses
    nothing on this path, so a measurement the log lacks is judged by the
    caller against the log, as a local run would be. A group id klt cannot
    use raises :class:`BatchIncompatible` before anything is staged; a
    missing ``klt`` raises :class:`KltMissing`.

    The report of each request is read in either shape a client writes
    (#895): a ``--batch-set`` member entry names its report by ``report`` or
    by ``dir``, and a report whose ``outdir`` is a committable ``{path,
    scope}`` entry with no path has its streams resolved in the directory
    klt wrote it in.
    """

    def validate(staged: StagedRequest, report: dict) -> None:
        if not isinstance(report, dict) or report.get("mode") != DECK_MODE or "error" in report:
            raise BatchResultError(f"request {staged.path.name}: report is not a deck-list report")

    return _submit(
        units, group_decks(units), cfg,
        _RequestKind(
            stage=lambda indices, named: _stage_deck_group(units, cfg, indices, named=named),
            validate=validate,
            collect=lambda staged, report, report_dir: _collect_decks(
                list(staged.units), report, cfg, report_dir),
            bound=_deck_bound,
        ),
        jobs=jobs, on_outcome=on_outcome, evidence_dir=cfg.evidence_dir, batch_set=cfg.batch_set,
    )
