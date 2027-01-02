#!/usr/bin/env python3
"""Read every draw of a Monte Carlo record back, one raw log at a time.

A Monte Carlo record's Result table (``sim/harness/mc_report.py``) gives the
statistics of the draws that returned every reading. A draw that returned
fewer is left out of that table's ``n`` and of its yield, so the table alone
cannot say how many attempted draws lie behind it, or why the others are
missing. The per-experiment ``analyze_draws.py`` scripts answer that: each
puts every attempted draw in exactly one class. This module holds what they
share and defines no class of its own:

- the attempted grid, rebuilt from the append-only source record (binding
  points, draws per point, seed base), never from today's manifest;
- the raw log of each attempted draw, or ``None`` when none came back;
- the test for a solve that did not complete;
- the test for a reading that was lost rather than never taken;
- the statistics and the compact sample lists the derived records print.

It makes no measurement. For a stored campaign the source record's artifact
manifest determines which logs exist and which bytes to parse.

Stdlib only.
"""

from __future__ import annotations

import ast
import operator
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

SIM_DIR = Path(__file__).resolve().parent
if str(SIM_DIR) not in sys.path:
    sys.path.insert(0, str(SIM_DIR))

from harness import evidence_store, montecarlo  # noqa: E402
from harness.corners import CORNERS  # noqa: E402
from harness.runner import parse_bare_measurements, parse_measurements  # noqa: E402
from harness.testbench import Testbench, inclusive_max  # noqa: E402

_SOLVER_RE = re.compile(
    r"^.*(?:timestep too small|simulation\(s\) aborted|singular matrix|"
    r"stepping failed|iteration limit reached|no convergence|TIMEOUT after).*$",
    re.IGNORECASE | re.MULTILINE,
)
#: ngspice echoes the card of every ``meas`` that found nothing.
_FAILED_MEAS_RE = re.compile(r"^\s*meas\s+tran\s+(\w+)\s.*failed!\s*$", re.MULTILINE)
_BINDING_RE = re.compile(
    r"^  - `(?P<label>[^`]+)`: corner `(?P<corner>[^`]+)` \(.*\), "
    r"(?P<temp>-?\d+(?:\.\d+)?(?:e[-+]?\d+)?) °C, (?P<vdd>\d+\.\d+) V -- sections:",
    re.MULTILINE,
)
_COUNT_RE = re.compile(
    r"^  - (?P<n>\d+) samples per binding point x (?P<points>\d+) binding points = "
    r"(?P<total>\d+) ngspice invocations, (?P<completed>\d+) completed\.",
    re.MULTILINE,
)
_SEED_RE = re.compile(r"seed=<(?P<base>\d+) \+ binding_index\*100000 \+ sample>")
_MANIFEST_SHA_RE = re.compile(r"^- Manifest sha256: `(?P<sha>[0-9a-f]{64})`", re.MULTILINE)


@dataclass(frozen=True)
class Campaign:
    """What the source record says it ran."""

    points: list[montecarlo.McPoint]
    labels: list[str]
    n_per_point: int
    seed_base: int
    completed: int
    artifact_manifest: str | None = None

    def raw_logs_link(self, experiment: str, record_id: str) -> str:
        """Cite the same log source used for classification, even after a partial restore."""
        if self.artifact_manifest is not None:
            return f"`{self.artifact_manifest}` (log sizes and SHA-256 hashes verified)"
        return f"`sim/{experiment}/corners/{record_id}/`"


@dataclass
class Draw:
    """One attempted draw: its grid point (label, sample, seed), the one
    class it was put in, why, and whatever readings its log printed."""

    point: montecarlo.McPoint
    cause: str
    detail: str = ""
    measurements: dict[str, float] = field(default_factory=dict)


def read_campaign(record_text: str) -> Campaign:
    """The attempted grid, rebuilt from the source record's own fields.

    The record is append-only, so its binding points, sample count and seed
    base are the grid that ran, whatever the manifest says today.
    """
    counts = _COUNT_RE.search(record_text)
    seed = _SEED_RE.search(record_text)
    bindings = [
        montecarlo.BindingPoint(
            label=m["label"], corner=CORNERS[m["corner"]],
            temp_c=float(m["temp"]), vdd=float(m["vdd"]),
        )
        for m in _BINDING_RE.finditer(record_text)
    ]
    if not counts or not seed or not bindings:
        raise ValueError("source record does not state its binding points, sample count and seed base")
    n = int(counts["n"])
    if len(bindings) != int(counts["points"]) or n * len(bindings) != int(counts["total"]):
        raise ValueError("source record's binding points do not add up to its stated draw count")
    points = montecarlo.build_mc_grid(bindings, n, int(seed["base"]), enforce_min=False)
    links = [line for line in record_text.splitlines() if line.lstrip().startswith("- Artifact manifest")]
    manifest = None
    if links:
        match = re.search(r": `([^`]+)`$", links[0])
        if len(links) != 1 or not match:
            raise ValueError("source record must cite exactly one artifact manifest")
        manifest = match[1]
    return Campaign(points, [b.label for b in bindings], n, int(seed["base"]), int(counts["completed"]), manifest)


def require_recorded_manifest(record_text: str, tb: Testbench) -> None:
    """Refuse to classify against a manifest the source record did not run.

    The guard limits and the stimulus timing a classification uses live in
    ``testbench/tb.json``; if that file has changed since the record was
    written, today's limits are not the ones the draws were taken under.
    """
    recorded = _MANIFEST_SHA_RE.search(record_text)
    if not recorded or recorded["sha"] != tb.manifest_sha256:
        raise ValueError(
            "testbench/tb.json is not the manifest the source record ran "
            f"(record: {recorded['sha'] if recorded else 'not stated'}, "
            f"now: {tb.manifest_sha256}); its limits or timing may have moved"
        )


_NETLIST_SHA_RE = re.compile(r"^- Testbench netlist sha256: `(?P<sha>[0-9a-f]{64})`", re.MULTILINE)


def bench_as_run(record_text: str, tb: Testbench) -> list[str]:
    """The stimulus, loads, solver options and analysis the draws ran under.

    Read from the testbench fragment and manifest, and only once both match
    the sha256 the source record states: the fragment's non-comment cards
    ahead of the first inlined ``.subckt`` are the supply waveform, the
    loads and the DUT instance, verbatim. A derived record is append-only,
    so it must not describe a bench that has since been edited.
    """
    require_recorded_manifest(record_text, tb)
    recorded = _NETLIST_SHA_RE.search(record_text)
    if not recorded or recorded["sha"] != tb.netlist_sha256:
        raise ValueError(
            f"{tb.netlist.name} is not the fragment the source record ran "
            f"(record: {recorded['sha'] if recorded else 'not stated'}, now: {tb.netlist_sha256})"
        )
    cards = []
    for line in tb.netlist.read_text().splitlines():
        if line.lower().startswith(".subckt"):
            break
        if line.strip() and not line.startswith("*"):
            cards.append(line)
    out = [f".param {key}={value}" for key, value in tb.params.items()]
    out += cards
    out += [f".options {option}" for option in tb.options]
    out.append(tb.analyses[0])
    return out


_PARAM_CARD_RE = re.compile(r"^\.param\s+(?P<name>\w+)\s*=\s*(?P<value>\S.*?)\s*$", re.IGNORECASE)
_SPICE_NUMBER_RE = re.compile(
    r"^(?P<number>[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(?P<suffix>meg|[tgkmunpf])?$", re.IGNORECASE,
)
_SPICE_SUFFIX = {
    "t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15,
}
_ARITHMETIC = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def _param_value(name: str, text: str, known: dict[str, float]) -> float:
    number = _SPICE_NUMBER_RE.match(text)
    if number:
        scale = _SPICE_SUFFIX[number["suffix"].lower()] if number["suffix"] else 1.0
        return float(number["number"]) * scale

    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id.lower() not in known:
                raise ValueError(f".param {name}={text!r} uses {node.id}, which no earlier card defines")
            return known[node.id.lower()]
        if isinstance(node, ast.BinOp) and type(node.op) in _ARITHMETIC:
            return _ARITHMETIC[type(node.op)](walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = walk(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        raise ValueError(f".param {name}={text!r} is not a number or plain arithmetic")

    try:
        return walk(ast.parse(text, mode="eval").body)
    except SyntaxError as exc:
        raise ValueError(f".param {name}={text!r} is not a number or plain arithmetic") from exc


def deck_params(cards: list[str], given: dict[str, float]) -> dict[str, float]:
    """The value of every ``.param`` card of a deck, for one set of the
    parameters the harness supplies per draw (``given``, e.g. ``vdd_val``).

    The cards are evaluated in the order written, so a derived time such as
    a ramp's end is the deck's own expression and not a copy of it. Numbers
    may carry a SPICE scale suffix; a quoted or braced value may use ``+``,
    ``-``, ``*``, ``/``, parentheses and earlier names. Anything else is
    refused rather than guessed at. Names are case-insensitive, as in SPICE.
    """
    known = {name.lower(): float(value) for name, value in given.items()}
    supplied = set(known)
    for card in cards:
        match = _PARAM_CARD_RE.match(card.strip())
        if not match:
            continue
        name, text = match["name"].lower(), match["value"]
        if name in supplied:
            continue
        if len(text) >= 2 and (text[0], text[-1]) in (("'", "'"), ("{", "}")):
            text = text[1:-1].strip()
        known[name] = _param_value(name, text, known)
    return known


def read_source_record(experiment_dir: Path, record_id: str) -> str:
    path = experiment_dir / "records" / f"{record_id}.md"
    try:
        return path.read_text()
    except OSError as exc:
        raise FileNotFoundError(f"no source record at {path}") from exc


def load_logs(
    experiment_dir: Path, record_id: str, campaign: Campaign,
) -> list[tuple[montecarlo.McPoint, str | None]]:
    """Return logs in grid order. A listed log that cannot be verified is fatal."""
    log_dir = experiment_dir / "corners" / record_id
    if campaign.artifact_manifest is not None:
        root, slug = experiment_dir.parent.parent, experiment_dir.name
        source = evidence_store.source_record_id(root, slug, record_id)
        manifest = evidence_store.manifest_relpath(slug, source)
        if campaign.artifact_manifest != manifest.as_posix():
            raise ValueError(f"{record_id}: expected artifact manifest {manifest}")
        _, entries = evidence_store.corner_log_manifest(root, slug, source)
        unexpected = entries.keys() - {f"{p.corner_id}.log" for p in campaign.points}
        if unexpected:
            raise ValueError(f"{manifest}: log {min(unexpected)} is outside the recorded grid")
        verified = evidence_store.verified_log_bytes(root, slug, source, entries, log_dir)
        logs = {name: data.decode("utf-8", errors="replace") for name, data in verified}
        # Only an attempt absent from the manifest had no log returned.
        return [(point, logs.get(f"{point.corner_id}.log")) for point in campaign.points]

    # Before DR-030 the source record cited a committed log directory.
    if not log_dir.is_dir():
        raise FileNotFoundError(f"no raw logs at {log_dir}")
    out = []
    for point in campaign.points:
        path = log_dir / f"{point.corner_id}.log"
        out.append((point, path.read_text(errors="replace") if path.is_file() else None))
    return out


def solver_abort(text: str) -> str | None:
    """The log line that reports an aborted analysis, or ``None``."""
    match = _SOLVER_RE.search(text)
    return match.group(0).strip() if match else None


def readings(text: str) -> dict[str, float]:
    """The ``m_<name> = <value>`` readings a log printed."""
    return parse_measurements(text)


def lost_reading(text: str, names: Iterable[str], tb: Testbench) -> str | None:
    """Why an absent reading among ``names`` was lost, or ``None``.

    ngspice reports every ``meas`` card that found nothing. So a reading is
    absent from a complete log only when a card it is computed from is
    reported as failed. Without that report, part of the log is gone and the
    absence says nothing about the circuit.
    """
    printed = readings(text)
    native = parse_bare_measurements(text)
    failed = set(_FAILED_MEAS_RE.findall(text))
    cards = {words[2] for words in map(str.split, tb.analyses) if words[0] == "meas"}
    for name in names:
        if name in printed:
            continue
        inputs = [word for word in re.findall(r"[a-z_]\w*", tb.measure[name]) if word in cards]
        if failed.intersection(inputs):
            continue
        found = [f"{word} = {native[word]:g}" for word in dict.fromkeys(inputs) if word in native]
        if found:
            return f"no reading for {name}, but ngspice measured " + ", ".join(found)
        return f"no reading for {name}, and no ngspice report that its measurement failed"
    return None


def limits(name: str, checks: dict[str, dict]) -> tuple[float | None, float | None]:
    spec = checks.get(name, {})
    return spec.get("min"), inclusive_max(spec)


def outside(name: str, value: float, checks: dict[str, dict]) -> bool:
    low, high = limits(name, checks)
    return (low is not None and value < low) or (high is not None and value > high)


def window_stats(values: list[float], low: float | None, high: float | None) -> dict:
    """``montecarlo.summarize_values`` plus counts inside, below and above."""
    stats = montecarlo.summarize_values(values, low, high)
    below = sum(1 for v in values if low is not None and v < low)
    above = sum(1 for v in values if high is not None and v > high)
    stats["below"] = below
    stats["above"] = above
    stats["in_window"] = len(values) - below - above
    return stats


def spread(values: list[float]) -> dict:
    """n, mean, sample σ, min and max; σ is ``None`` below two values."""
    n = len(values)
    if n == 0:
        return {"n": 0}
    return {
        "n": n,
        "mean": statistics.fmean(values),
        "stdev": statistics.stdev(values) if n > 1 else None,
        "min": min(values),
        "max": max(values),
    }


def sample_ranges(samples) -> str:
    """Sample indices as ranges: ``1, 5, 9-11``. ``none`` when empty."""
    out, run = [], []
    for sample in sorted(samples):
        if run and sample == run[-1] + 1:
            run.append(sample)
            continue
        if run:
            out.append(run)
        run = [sample]
    if run:
        out.append(run)
    if not out:
        return "none"
    return ", ".join(str(r[0]) if len(r) == 1 else f"{r[0]}-{r[-1]}" for r in out)


def share(k: int, n: int) -> str:
    return f"{k}/{n}" + (f" ({100.0 * k / n:.2f} %)" if n else "")


def draws_csv(draws: list[Draw], columns: list[str]) -> str:
    """One line per attempted draw: grid point, seed, class, then ``columns``.

    A reading the draw did not return is an empty field, never a zero.
    """
    head = ["binding_point", "corner", "temp_c", "vdd_v", "sample", "seed", "class", "detail", *columns]
    lines = [",".join(head)]
    for d in draws:
        p = d.point
        row = [
            p.label, p.corner.name, f"{p.temp_c:g}", f"{p.vdd:.2f}", str(p.sample), str(p.seed),
            d.cause, '"' + d.detail.replace('"', "'") + '"',
        ]
        row += [f"{d.measurements[c]:.7g}" if c in d.measurements else "" for c in columns]
        lines.append(",".join(row))
    return "\n".join(lines) + "\n"
