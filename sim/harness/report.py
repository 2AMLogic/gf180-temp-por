"""Summaries, spec checks, and append-only evidence records.

The output format here is the one ratified in ``sim/README.md``: a run
produces a Markdown summary record at

    sim/<experiment-slug>/records/<record-id>.md

alongside a frozen netlist at ``netlist-snapshots/<record-id>.spice`` and the
raw per-corner ngspice logs at ``corners/<record-id>/<corner-id>.log``.

``<record-id>`` is ``<YYYYMMDD>-<HHMMSS>-<short-git-sha>``.

CLAUDE.md and ``sim/README.md``: "sim/ results are append-only evidence."
This module never overwrites an existing record -- on a collision it mints a
new (still conforming) record-id rather than clobbering, and corrections are
expected to reference the prior record via ``Supersedes``. Deleting evidence
is a human decision, not a script's.
"""

from __future__ import annotations

import datetime as _dt
import getpass
import hashlib
import math
import platform
import re
import socket
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from . import HARNESS_VERSION, klt_batch
from .cliutil import fmt as _fmt
from .corners import PvtPoint, parse_corner_id
from .pdk import Pdk
from .runner import PointResult
from .testbench import Testbench, inclusive_max

#: Subdirectories of ``sim/<experiment-slug>/`` defined by ``sim/README.md``.
TESTBENCH_DIR = "testbench"
SNAPSHOT_DIR = "netlist-snapshots"
CORNERS_DIR = "corners"
RECORDS_DIR = "records"


def _git(*args: str, cwd: Path) -> str:
    try:
        out = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, check=False
        )
        return out.stdout.strip()
    except OSError:  # pragma: no cover - git always present in this repo
        return ""


def git_provenance(repo_root: Path) -> dict:
    commit = _git("rev-parse", "HEAD", cwd=repo_root)
    dirty = bool(_git("status", "--porcelain", cwd=repo_root))
    return {
        "commit": commit or "unknown",
        "short": (commit[:7] if commit else "unknown"),
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD", cwd=repo_root) or "unknown",
        "dirty": dirty,
    }


def format_record_id(short_sha: str, when: _dt.datetime) -> str:
    """``<YYYYMMDD>-<HHMMSS>-<short-git-sha>`` -- see ``sim/README.md``.

    The git sha is the *only* provenance carried in the id; a dirty tree is
    reported inside the record body instead, so the id keeps the exact shape
    the ratified convention specifies.
    """
    return f"{when.strftime('%Y%m%d-%H%M%S')}-{short_sha}"


def _record_id_occupied(experiment_dir: Path, records_dir: Path, record_id: str) -> bool:
    """True if any artifact of ``record_id`` already exists.

    A final record, a netlist snapshot, or a raw-log directory each occupy the
    id on their own, so an interrupted run (logs but no summary) still blocks
    reuse.
    """
    return (
        (records_dir / f"{record_id}.md").exists()
        or (experiment_dir / SNAPSHOT_DIR / f"{record_id}.spice").exists()
        or (experiment_dir / CORNERS_DIR / record_id).exists()
    )


def allocate_record_id(
    repo_root: Path,
    records_dir: Path,
    when: _dt.datetime | None = None,
    git: dict | None = None,
) -> str:
    """Mint a fresh, unused ``<record-id>``.

    Append-only: if the id is occupied (same second, same commit) we advance
    the timestamp until it is free rather than overwriting or inventing a
    non-conforming suffix. An id is occupied by a record, a netlist snapshot,
    or a raw-log directory, so evidence committed before DR-030 and legacy
    interrupted runs are respected too. The experiment directory is
    ``records_dir.parent``.

    Allocation claims nothing on disk. A run claims its id exclusively by
    creating its scratch (and, when it writes, its staging) directory --
    see ``cliutil.provision_record``.
    """
    when = when or _dt.datetime.now(_dt.timezone.utc)
    short_sha = (git or git_provenance(repo_root))["short"]
    experiment_dir = records_dir.parent
    while True:
        record_id = format_record_id(short_sha, when)
        if not _record_id_occupied(experiment_dir, records_dir, record_id):
            return record_id
        when += _dt.timedelta(seconds=1)


def summarize_samples(samples: list[tuple[float, str]]) -> dict:
    """Summarize one measurement's (value, corner ID) samples."""
    if not samples:
        return {"n": 0}
    values = [v for v, _ in samples]
    lo_value, lo_at = min(samples, key=lambda s: s[0])
    hi_value, hi_at = max(samples, key=lambda s: s[0])
    mean = sum(values) / len(values)
    spread_pct = (hi_value - lo_value) / abs(mean) * 100.0 if mean else None
    return {
        "n": len(values),
        "min": lo_value,
        "min_at": lo_at,
        "max": hi_value,
        "max_at": hi_at,
        "mean": mean,
        "spread_pct": spread_pct,
    }


def summarize(results: list[PointResult], measure_names: list[str]) -> dict:
    """Min / max / mean / spread of each measurement across the PVT grid."""
    summary: dict[str, dict] = {}
    ok = [r for r in results if r.status == "ok"]
    for name in measure_names:
        samples = [(r.measurements[name], r.point.corner_id) for r in ok if name in r.measurements]
        summary[name] = summarize_samples(samples)
    return summary


def evaluate_checks(
    checks: dict[str, dict],
    results: list[PointResult],
    summary: dict,
) -> list[dict]:
    """Return a list of check failures (empty list == everything passed)."""
    failures: list[dict] = []
    for name, spec in checks.items():
        low = spec.get("min")
        high = inclusive_max(spec)
        if low is not None or high is not None:
            for result in results:
                if result.status != "ok" or name not in result.measurements:
                    continue
                value = result.measurements[name]
                if low is not None and value < low:
                    failures.append(
                        {
                            "measurement": name,
                            "kind": "min",
                            "limit": low,
                            "value": value,
                            "at": result.point.corner_id,
                        }
                    )
                if high is not None and value > high:
                    failures.append(
                        {
                            "measurement": name,
                            "kind": "exclusive_max" if spec.get("exclusive_max") else "max",
                            "limit": spec["max"],
                            "value": value,
                            "at": result.point.corner_id,
                        }
                    )
        failures.extend(spread_failures(name, spec, (summary.get(name) or {}).get("spread_pct")))
    return failures


def spread_failures(name: str, spec: dict, observed: float | None) -> list[dict]:
    """Evaluate a measurement's grid-wide bounds on its observed spread."""
    failures = []
    # Grid-level spread checks. max_spread_pct is the usual "this must be
    # stable over PVT" assertion; min_spread_pct is its inverse and exists
    # to prove the harness is actually *moving* the corner -- a measurement
    # that is supposed to be strongly PVT-sensitive but comes back flat
    # means .temp / .lib never took effect.
    for kind, limit in (
        ("max_spread_pct", spec.get("max_spread_pct")),
        ("min_spread_pct", spec.get("min_spread_pct")),
    ):
        if limit is None:
            continue
        violated = (
            observed is None
            or (kind == "max_spread_pct" and observed > limit)
            or (kind == "min_spread_pct" and observed < limit)
        )
        if violated:
            failures.append(
                {
                    "measurement": name,
                    "kind": kind,
                    "limit": limit,
                    "value": observed,
                    "at": "grid",
                }
            )
    return failures


#: How a record states its provenance, so a derived record can quote it.
_PROVENANCE_FIELD = "- **Netlist provenance**: "


def source_provenance(experiment_dir: Path, record_id: str) -> str:
    """What ``records/<record-id>.md`` says about its own DUT, verbatim.

    A **derived** record (``analyze_derived.py``, ``analyze_breakdown.py``,
    ``postlayout_delta.py``) runs no simulation, so its own provenance is
    whatever its *source* record's was -- and since #86 an experiment has two
    manifests, ``testbench/tb.json`` (schematic) and
    ``testbench-postlayout/tb.json`` (extracted), so "the experiment's DUT" is
    no longer a single answer a derived record can restate from a literal.
    Reading whichever ``tb.json`` happens to be at hand is worse: it would
    relabel a derivation from an older record with a newer manifest's
    provenance. The source record itself is append-only and is therefore the
    only stable answer.

    Returns the field's text without its label, or an explicit "unknown"
    string -- never a guess.
    """
    path = experiment_dir / RECORDS_DIR / f"{record_id}.md"
    try:
        text = path.read_text()
    except OSError:
        return f"unknown — {path} could not be read"
    for line in text.splitlines():
        if line.startswith(_PROVENANCE_FIELD):
            return line[len(_PROVENANCE_FIELD):].strip()
    return f"unknown — {path} states no **Netlist provenance** field"


def recorded_bytes(root: Path, record: str, relative: Path, digest: str) -> bytes | None:
    """Return only the bytes pinned by a record, from the checkout or its run commit.

    A dirty run can still have an unchanged input. Neither a matching path
    nor a commit alone establishes that, so verify both candidates by hash.
    """
    if relative.is_absolute() or ".." in relative.parts:
        return None
    path = root / relative
    if path.is_file():
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == digest:
            return data
    commit = re.search(r"^- git: `([0-9a-f]{40})`", record, re.MULTILINE)
    if commit:
        blob = subprocess.run(
            ["git", "cat-file", "blob", f"{commit[1]}:{relative.as_posix()}"],
            cwd=root, capture_output=True, check=False,
        )
        if not blob.returncode and hashlib.sha256(blob.stdout).hexdigest() == digest:
            return blob.stdout
    return None


def environment(
    pdk: Pdk,
    ngspice: str,
    repo_root: Path,
    git: dict | None = None,
    batch: dict | None = None,
) -> dict:
    """Reproducibility provenance for the record.

    ``git`` should be sampled *before* the run starts. The harness writes its
    own per-corner logs into the tracked evidence tree, so sampling afterwards
    would report every record as taken against a dirty tree.

    ``batch`` is ``klt_batch.batch_provenance(cfg)`` for a run that went to
    the Spot fleet, and ``None`` for a local one (#468). On batch the models
    come from the fleet runner's own PDK image, so ``pdk`` alone names an
    install the simulation need not have read; the ``batch`` block names what
    the runner reported reading, per fleet job. A local-backend record is
    unchanged: the key is absent, not empty.
    """
    try:
        user = getpass.getuser()
    except Exception:  # pragma: no cover - unusual environments
        user = "unknown"
    env = {
        "harness_version": HARNESS_VERSION,
        "ngspice": ngspice,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "host": socket.gethostname(),
        "user": user,
        "pdk": pdk.provenance(),
        "git": git if git is not None else git_provenance(repo_root),
    }
    if batch is not None:
        env["batch"] = batch
    return env


def matrix_conformance(tb: Testbench, points: list[PvtPoint], *, exact: bool = False) -> dict:
    """Check actual PVT tuples, including all passive corners and experiment-specific planes."""
    required = set(tb.required_grid())
    actual = set(points)
    problems = []
    if required - actual:
        missing = sorted(p.corner_id for p in required - actual)
        problems.append("missing process/temperature/supply coordinates: " + ", ".join(missing))
    if exact and actual - required:
        extra = sorted(p.corner_id for p in actual - required)
        problems.append("unexpected coordinates: " + ", ".join(extra))
    if len(actual) != len(points):
        problems.append("duplicate coordinates")
    return {"full": not problems, "missing": problems}


def total_failure(results: list[PointResult]) -> bool:
    """True if not one point in ``results`` produced a measurement.

    A record where ``0 < points_ok < len(results)`` is a normal, recordable
    mixed result (``status: "error"``, see ``build_record`` below); this is
    the strictly stronger, rarer condition where *every* point died -- most
    often because a shared, environmental cause (an undersized ``--timeout``
    for the deck's own transient span, a broken PDK path, ...) killed the
    whole grid the same way. That is closer to an environment problem than to
    simulation evidence, and the CLI refuses to record it the same way it
    already refuses an unjustified PVT subset (``--subset-reason``).

    ``results`` empty (no points at all) is not "total failure" in this
    sense -- there is nothing to have failed -- so it returns ``False``.
    """
    return bool(results) and all(r.status != "ok" for r in results)


def build_record(
    tb: Testbench,
    pdk: Pdk,
    points: list[PvtPoint],
    results: list[PointResult],
    ngspice: str,
    repo_root: Path,
    record_id: str,
    started_utc: str,
    wall_seconds: float,
    claim: str = "",
    supersedes: str = "",
    statistical_convention: str = "",
    subset_reason: str = "",
    git: dict | None = None,
    batch: dict | None = None,
) -> dict:
    measure_names = list(tb.measure)
    summary = summarize(results, measure_names)
    failures = evaluate_checks(tb.checks, results, summary)
    n_ok = sum(1 for r in results if r.status == "ok")

    if n_ok != len(results):
        status = "error"
    elif failures:
        status = "fail"
    else:
        status = "pass"

    corners = []
    seen = set()
    for point in points:
        if point.corner.name not in seen:
            seen.add(point.corner.name)
            corners.append(
                {
                    "name": point.corner.name,
                    "sections": list(point.corner.sections),
                    "description": point.corner.description,
                }
            )

    return {
        "record_id": record_id,
        "experiment": tb.experiment,
        "status": status,
        "started_utc": started_utc,
        "wall_seconds": round(wall_seconds, 2),
        "claim": claim or tb.claim,
        "supersedes": supersedes,
        "statistical_convention": statistical_convention,
        "subset_reason": subset_reason,
        "matrix": matrix_conformance(tb, points),
        "testbench": tb.provenance(),
        "environment": environment(pdk, ngspice, repo_root, git, batch),
        "grid": {
            "corners": corners,
            "temperatures_c": sorted({p.temp_c for p in points}),
            "supplies_v": sorted({p.vdd for p in points}),
            "points": len(points),
            "points_ok": n_ok,
        },
        "measure": dict(tb.measure),
        "checks": {
            "spec": tb.checks,
            "passed": not failures,
            "failures": failures,
        },
        "summary": summary,
        "points": [r.as_dict() for r in results],
    }


class RecordExists(RuntimeError):
    """Refused to overwrite an existing append-only record."""


def write_exclusive(path: Path, text: str) -> None:
    """Create ``path`` with ``text``; raise ``RecordExists`` if it exists.

    Uses exclusive creation (``open(..., "x")``) so an existing artifact is
    refused atomically and its bytes are never touched.
    """
    try:
        with open(path, "x") as fh:
            fh.write(text)
    except FileExistsError:
        raise RecordExists(
            f"{path} already exists; append-only evidence is never rewritten "
            "-- mint a new record-id"
        ) from None


def write_netlist_snapshot(
    tb: Testbench, experiment_dir: Path, record_id: str, out_dir: Path
) -> Path:
    """Freeze the DUT netlist for this record, as ``<out_dir>/<record-id>.spice``.

    ``sim/README.md``: the netlist snapshot is "the frozen DUT netlist used
    for this record", so later edits to ``testbench/`` never change what an
    existing record refers to. Since DR-030 ``out_dir`` is the run's staging
    directory, whose contents go to the artifact store rather than into the
    tracked tree.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{record_id}.spice"
    header = "\n".join(
        [
            f"* Frozen netlist snapshot for record {record_id}",
            f"* source     : {tb.netlist.relative_to(experiment_dir.parent.parent)}",
            f"* sha256     : {tb.netlist_sha256}",
            "* This is a verbatim copy taken at record time. Do not edit.",
            "",
        ]
    )
    write_exclusive(path, header + tb.netlist.read_text())
    return path


def _corner_matrix_lines(record: dict) -> list[str]:
    grid = record["grid"]
    lines = [
        "- **Corner matrix run**:",
        "  - Process: " + ", ".join(c["name"] for c in grid["corners"]),
        "  - Temperature: " + ", ".join(f"{t:g} °C" for t in grid["temperatures_c"]),
        "  - Supply: " + ", ".join(f"{v:.2f} V" for v in grid["supplies_v"]),
        f"  - {grid['points']} point full-factorial grid "
        f"(process × temperature × supply), {grid['points_ok']} completed",
    ]
    if record["matrix"]["full"]:
        lines.append(
            "  - Full PVT matrix per CLAUDE.md (−40/27/125 °C, ±10 % supply, "
            "process corners)."
        )
    else:
        lines.append("  - **Subset of the mandated PVT matrix.** Gaps: "
                     + "; ".join(record["matrix"]["missing"]) + ".")
        lines.append("  - Justification: " + record["subset_reason"])
    return lines


DIRTY_STAMP = "not citable as a clean-tree result"
VERIFIED_PARTIAL_STATUS = "ERROR (verified partial measurements, engine_exit_code=0)"
POINT_PRECISION_NOTE = "  Per-corner measurements use round-trip decimal precision."


def legacy_missing_measurement_error(status: str) -> bool:
    """An old row eligible for rechecking its report; the text alone proves no exit code."""
    codes = re.match(r"ERROR — klt corner status 'error' \[([\w, ]+)\]", status)
    return bool(codes) and klt_batch.only_missing_measurements(codes[1].split(", "))


def read_point_table(text: str) -> tuple[
    dict[str, dict[str, float]], dict[str, set[tuple[str, str]]], set[str]
]:
    """Read finite outputs, completed rows' failures and unverified corners.

    Only a verified partial row can contribute readings alongside an ERROR.
    Keep legacy missing-measurement rows in the grid with no usable values.
    Their diagnostic alone cannot establish that the engine completed.
    """
    names: list[str] = []
    points: dict[str, dict[str, float]] = {}
    failures = {}
    unverified_rows = set()
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] == "corner-id":
            names = cells[1:-1]
            if not names or len(names) != len(set(names)):
                raise ValueError("duplicate or missing measurement column")
        elif names and parse_corner_id(cells[0].strip("`")):
            corner = cells[0].strip("`")
            if corner in points:
                raise ValueError(f"duplicate corner {corner}")
            if len(cells) != len(names) + 2:
                raise ValueError(f"malformed measurement row for {corner}")
            values = {}
            for name, cell in zip(names, cells[1:-1]):
                try:
                    value = float(cell)
                    if math.isfinite(value):
                        values[name] = value
                except ValueError:
                    pass  # "n/a": the measurement did not resolve
            status = cells[-1]
            if status == "PASS" or status.startswith("FAIL — "):
                failures[corner] = set(re.findall(r"(\w+) (min|max|exclusive_max)=", status))
            elif status.startswith(VERIFIED_PARTIAL_STATUS + " — "):
                missing = cells[1:-1].count("n/a")
                if not values or not missing or len(values) + missing != len(names):
                    raise ValueError(f"invalid verified partial measurements for {corner}")
            elif legacy_missing_measurement_error(status):
                unverified_rows.add(corner)
                values.clear()
            else:
                raise ValueError(f"unverified error row, no completed run for {corner}")
            points[corner] = values
        elif names and points:
            break
    if not points:
        raise ValueError("no per-corner measurement table")
    return points, failures, unverified_rows


def _result_lines(record: dict) -> list[str]:
    measure_names = list(record["measure"])
    failures_at: dict[str, list[str]] = {}
    for failure in record["checks"]["failures"]:
        failures_at.setdefault(failure["at"], []).append(
            f"{failure['measurement']} {failure['kind']}={_fmt(failure['limit'])} "
            f"(got {_fmt(failure['value'])})"
        )

    lines = ["- **Result**:", "", POINT_PRECISION_NOTE, ""]
    lines.append("  | corner-id | " + " | ".join(measure_names) + " | pass/fail |")
    lines.append("  |---|" + "---|" * (len(measure_names) + 1))
    for point in record["points"]:
        cells = [str(point["measurements"][name]) if name in point["measurements"] else "n/a"
                 for name in measure_names]
        problems = failures_at.get(point["corner_id"], [])
        if point["status"] != "ok":
            status = VERIFIED_PARTIAL_STATUS if point.get("verified_partial") is True else "ERROR"
            verdict = f"{status} — {point.get('message', point['status'])}"
        elif problems:
            verdict = "FAIL — " + "; ".join(problems)
        else:
            verdict = "PASS"
        lines.append(f"  | `{point['corner_id']}` | " + " | ".join(cells) + f" | {verdict} |")

    grid_failures = failures_at.get("grid", [])
    if grid_failures:
        lines.append("")
        lines.append("  Grid-level check failures: " + "; ".join(grid_failures) + ".")

    lines.append("")
    lines.append("  Spread across the grid:")
    lines.append("")
    lines.append("  | measurement | min | max | mean | spread % | limits |")
    lines.append("  |---|---|---|---|---|---|")
    for name, stats in record["summary"].items():
        spec = record["checks"]["spec"].get(name, {})
        limits = ", ".join(
            f"{key}={_fmt(spec[key])}"
            for key in ("min", "max", "max_spread_pct", "min_spread_pct")
            if key in spec
        ) or "—"
        if spec.get("exclusive_max"):
            limits += " (exclusive maximum)"
        if not stats.get("n"):
            lines.append(f"  | `{name}` | no data | | | | {limits} |")
            continue
        lines.append(
            f"  | `{name}` | {_fmt(stats['min'])} (`{stats['min_at']}`) "
            f"| {_fmt(stats['max'])} (`{stats['max_at']}`) "
            f"| {_fmt(stats['mean'])} | {_fmt(stats['spread_pct'])} | {limits} |"
        )

    verdict = {"pass": "PASS", "fail": "FAIL", "error": "ERROR"}[record["status"]]
    lines.append("")
    lines.append(f"  - **Overall: {verdict}**")
    return lines


def _evidence_link_lines(record: dict, logs_label: str) -> list[str]:
    """Link to the run's raw bytes: the artifact manifest (DR-030).

    Every record this harness renders was minted through
    ``cliutil.finish_run``, which publishes the staged bytes and sets
    ``evidence_manifest`` before the record is rendered. A record without
    that key never had its bytes stored, so there is nothing to cite and
    nothing to fall back to -- DR-030 leaves no path that commits them.
    """
    manifest = record.get("evidence_manifest")
    if not manifest:
        raise ValueError(
            f"record {record.get('record_id')!r} has no 'evidence_manifest'; "
            "a record is only rendered after its raw bytes are published to "
            "the artifact store (DR-030)"
        )
    return [
        f"  - Artifact manifest (netlist snapshot + {logs_label.lower()}, "
        f"stored in the artifact store by sha256): `{manifest}`"
    ]


def _batch_pdk_lines(env: dict) -> list[str]:
    """The ``## Environment`` lines naming what the fleet runner simulated.

    Empty for a local-backend record (no ``environment.batch`` block), so a
    local record renders byte-for-byte as before. For a batch record the
    aggregate verdict and one line per fleet job sit directly under the
    ``- PDK:`` line, because on batch that line names an install resolved on
    the submitting host while the models came from the runner's image (#468).
    A ``mismatch`` cannot appear here: such a report is rejected, never
    recorded.
    """
    batch = env.get("batch")
    if not isinstance(batch, dict):
        return []
    local = batch.get("models_lib_sha256")
    lines = [
        f"- PDK model library sha256 (this host): `{local or 'unavailable'}`",
        f"- PDK the fleet runner read: {batch.get('models_lib_comparison', 'unknown')}"
        f" ({len(batch.get('jobs') or [])} fleet job(s), backend"
        f" {batch.get('backend', 'batch')})",
    ]
    for job in batch.get("jobs") or []:
        comparison = job.get("comparison") or {}
        status = comparison.get("status", "unknown")
        reason = comparison.get("reason")
        runner_hash = job.get("runner_models_lib_sha256")
        lines.append(
            f"  - `{job.get('job_id', 'unknown')}`: runner model library sha256 "
            f"`{runner_hash or 'not reported'}` — {status}"
            + (f" ({reason})" if reason else "")
        )
    return lines


def render_record_document(
    record: dict,
    experiment: str,
    *,
    matrix_lines: list[str],
    result_lines: list[str],
    default_convention: str,
    logs_label: str,
    script: str,
    env_tail: Callable[[str], list[str]],
) -> str:
    """Render the document skeleton shared by the PVT-grid and Monte Carlo records.

    Both record kinds carry the same ratified field order, links block,
    ``## Environment`` block and append-only footer; only the pieces passed in
    differ: the corner-matrix and result blocks, the default statistical-convention text,
    the raw-log link label, the writing script's name, and the Environment
    lines that follow the wall time (``env_tail`` is given the testbench
    directory name, which a Reproduce line needs).
    """
    record_id = record["record_id"]
    env = record["environment"]
    tb = record["testbench"]
    git = env["git"]
    pdk = env["pdk"]

    # tb["directory"] is the actual testbench subdirectory name (usually
    # "testbench"; "testbench-postlayout" etc. for an extracted-provenance
    # sibling directory, #86) -- fall back to the ratified default for
    # records built before this field existed. The provenance kind and its
    # mandatory caveat note likewise come from the testbench manifest, never
    # assumed (#194: a hardcoded "schematic" mislabelled an extracted run).
    testbench_dir = tb.get("directory") or TESTBENCH_DIR
    provenance_kind = tb.get("netlist_provenance") or "schematic"
    provenance = f"{provenance_kind} (`sim/{experiment}/{testbench_dir}/{tb['netlist']}`)"
    note = tb.get("netlist_provenance_note") or ""
    if note:
        provenance += f" — {note}"
    if git["dirty"]:
        provenance += (
            f" — **taken against a dirty working tree** at commit `{git['commit']}`; "
            f"{DIRTY_STAMP}"
        )

    lines = [
        f"# Record {record_id}",
        "",
        f"- **Record ID**: {record_id}",
        f"- **Claim**: {record['claim'] or 'harness self-verification — no spec claim'}",
        f"- **Netlist provenance**: {provenance}",
    ]
    lines += matrix_lines
    lines.append(
        "- **Statistical convention**: "
        + (record["statistical_convention"] or default_convention)
    )
    lines += result_lines
    lines += [
        "- **Links**:",
        f"  - Testbench: `sim/{experiment}/{testbench_dir}/{tb['netlist']}`, "
        f"`sim/{experiment}/{testbench_dir}/tb.json`",
        *_evidence_link_lines(record, logs_label),
        f"- **Timestamp / author**: {record['started_utc']}, {env['user']}",
        f"- **Supersedes**: {record['supersedes'] or '(none)'}",
        "",
        "## Environment",
        "",
        "Everything needed to re-run this record:",
        "",
        f"- PDK: {pdk.get('variant')} @ open_pdks `{pdk.get('open_pdks_version')}`",
        *_batch_pdk_lines(env),
        f"- ngspice: {env['ngspice']}",
        f"- Harness: sim/harness {env['harness_version']}, python {env['python']}",
        f"- git: `{git['commit']}` on `{git['branch']}`"
        + (" (dirty)" if git["dirty"] else " (clean)"),
        f"- Testbench netlist sha256: `{tb['netlist_sha256']}`",
        f"- Manifest sha256: `{tb['manifest_sha256']}`",
        f"- Wall time: {record['wall_seconds']} s",
        *env_tail(testbench_dir),
        "",
        "---",
        "",
        f"Written by `sim/{script}`. Append-only: never edit or delete this",
        "file — a re-run or correction mints a new record-id and points back here",
        "via **Supersedes** (see `sim/README.md`).",
        "",
    ]
    return "\n".join(lines)


def render_record(record: dict, experiment: str) -> str:
    """Render the ratified ``records/<record-id>.md`` summary.

    Field set and order follow ``sim/README.md``: Record ID, Claim, Netlist
    provenance, Corner matrix run, Statistical convention, Result, Links,
    Timestamp / author, Supersedes.
    """

    def env_tail(_testbench_dir: str) -> list[str]:
        return [
            "",
            "Per-corner model sections used:",
            "",
            *(
                f"- `{corner['name']}`: {' '.join(corner['sections'])}"
                for corner in record["grid"]["corners"]
            ),
        ]

    return render_record_document(
        record,
        experiment,
        matrix_lines=_corner_matrix_lines(record),
        result_lines=_result_lines(record),
        default_convention="N/A (corner-matrix claim, not a distribution claim)",
        logs_label="Raw logs",
        script="run_corners.py",
        env_tail=env_tail,
    )


def write_record(
    record: dict,
    experiment_dir: Path,
    render: Callable[[dict, str], str] | None = None,
) -> Path:
    """Write ``records/<record-id>.md``; never overwrite an existing record.

    ``render`` defaults to :func:`render_record`; the Monte Carlo harness
    passes ``mc_report.render_mc_record``.
    """
    render = render or render_record
    out_dir = experiment_dir / RECORDS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{record['record_id']}.md"
    if path.exists():  # fail before rendering; write_exclusive still guards the race
        write_exclusive(path, "")
    write_exclusive(path, render(record, experiment_dir.name))
    return path
