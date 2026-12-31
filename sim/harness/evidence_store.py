"""Route a new run's raw evidence bytes to the common artifact store.

``sim/README.md`` (as amended by DR-030) keeps a run's *summary* record in git
but sends its bulky raw outputs -- the per-corner ngspice logs and the frozen
netlist snapshot -- to the fleet's artifact store via ``klt artifact put``.
Git keeps only a manifest, ``manifests/artifacts/<experiment>-<record-id>.manifest.json``,
naming every stored object by sha256 and ``artifact:`` URI.

The flow for one run:

1. ``preflight()`` before anything is simulated: the broker is configured and
   ``klt`` can ``artifact put``. Refuses (``EvidenceStoreError``) otherwise.
2. The harness writes the run's raw outputs into a git-ignored staging
   directory (``stage_dir_for()``), never into the tracked ``sim/`` tree.
3. ``publish()`` puts every staged file, validates the resulting manifest and
   only then installs it under ``manifests/artifacts/``.

Fail closed: no broker, no ``artifact put``, an unreachable broker, or a
partial put raises and installs nothing. There is no fallback that commits the
bytes instead. Stdlib only. The broker URL is read by ``klt`` from
``$KLT_ARTIFACT_BROKER`` and is never written anywhere by this module.

Reading a stored record back (#765) is the mirror image: ``fetch_logs()``
fetches the corner logs a record's manifest names with ``klt artifact get``
into the git-ignored ``<work_dir>/evidence-fetch/`` scratch tree, laid out like
the staging area, and never into the tracked ``sim/*/corners/`` tree. It fails
closed the same way: without a broker or a usable ``klt artifact get`` it
raises ``EvidenceStoreError`` carrying the fleet-worker hint.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Callable, Mapping

#: Environment variable ``klt artifact`` reads the broker location from.
BROKER_ENV = "KLT_ARTIFACT_BROKER"

#: Git-ignored staging area (``sim/.work/`` is ignored wholesale).
STAGE_DIRNAME = "evidence-stage"

#: Git-ignored scratch area a reader fetches a stored record's bytes back into.
FETCH_DIRNAME = "evidence-fetch"

#: Where manifests live, relative to the repository root.
MANIFEST_DIR = Path("manifests") / "artifacts"

#: Subdirectories of a staged run.
STAGE_CORNERS = "corners"
STAGE_SNAPSHOTS = "netlist-snapshots"

URI_PREFIX = "artifact:"
SHA256_RE = re.compile(r"[0-9a-f]{64}")
FORBIDDEN_RE = re.compile(r"s3://|arn:aws:")
NO_NEW_SIMULATION = "- **Correction**: no new simulation."
_RECORD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


class EvidenceStoreError(RuntimeError):
    """The artifact store could not be used; nothing was recorded."""


def stage_dir_for(work_dir: Path, experiment: str, record_id: str) -> Path:
    """Staging directory of one run: ``<work_dir>/evidence-stage/<exp>/<id>``."""
    return work_dir / STAGE_DIRNAME / experiment / record_id


def fetch_dir_for(work_dir: Path, experiment: str, record_id: str) -> Path:
    """Scratch directory of one fetched record:
    ``<work_dir>/evidence-fetch/<exp>/<id>`` -- the fetched twin of
    :func:`stage_dir_for`, so a manifest entry's ``name`` is its path relative
    to ``<work_dir>/evidence-fetch/``.
    """
    return work_dir / FETCH_DIRNAME / experiment / record_id


def manifest_relpath(experiment: str, record_id: str) -> Path:
    return MANIFEST_DIR / f"{experiment}-{record_id}.manifest.json"


def source_record_id(repo_root: Path, experiment: str, record_id: str) -> str:
    """Find the run owning the artifacts for a record.

    A no-new-simulation correction reuses its source run's manifest and object
    names. Require its Supersedes field and manifest citation to name the same
    run in this experiment. A new simulation can supersede a record too, so
    Supersedes by itself is never an artifact reference.
    """
    if ((repo_root / manifest_relpath(experiment, record_id)).is_file()
            or not _RECORD_ID.fullmatch(record_id)):
        return record_id
    record = repo_root / "sim" / experiment / "records" / f"{record_id}.md"
    try:
        lines = record.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return record_id
    if not any(line.startswith(NO_NEW_SIMULATION) for line in lines):
        return record_id
    supersedes = [line.removeprefix("- **Supersedes**: ").strip() for line in lines
                  if line.startswith("- **Supersedes**: ")]
    if len(supersedes) != 1 or not _RECORD_ID.fullmatch(supersedes[0]) or supersedes[0] == record_id:
        raise EvidenceStoreError(f"{record}: expected one source run in the Supersedes field")
    source = supersedes[0]
    manifest = manifest_relpath(experiment, source)
    links = [line for line in lines if line.startswith("  - Artifact manifest (")]
    if len(links) != 1 or not links[0].endswith(f": `{manifest.as_posix()}`"):
        raise EvidenceStoreError(f"{record}: expected the artifact manifest citation for {source}")
    if not (repo_root / manifest).is_file():
        raise EvidenceStoreError(f"{record}: source artifact manifest {manifest} does not exist")
    return source


def validate_manifest(
    text: str, rel: str = "<manifest>"
) -> tuple[list[dict], list[str]]:
    """Return valid entries and all DR-030 manifest errors, labeled with ``rel``."""
    errors: list[str] = []
    if FORBIDDEN_RE.search(text):
        errors.append(f"{rel}: names a storage location (s3:// or arn:aws:)")
    try:
        doc = json.loads(text)
    except ValueError as exc:
        errors.append(f"{rel}: not valid JSON ({exc})")
        return [], errors
    version = doc.get("schema_version") if isinstance(doc, dict) else None
    if version != 1 or isinstance(version, bool):
        errors.append(f"{rel}: schema_version must be 1")
        return [], errors
    entries = doc.get("entries")
    if not isinstance(entries, list) or not entries:
        errors.append(f"{rel}: entries must be a non-empty list")
        return [], errors

    good = []
    for i, entry in enumerate(entries):
        where = f"{rel}: entries[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"{where}: not an object")
            continue
        errors_before_entry = len(errors)
        sha256 = entry.get("sha256")
        if not isinstance(sha256, str) or not SHA256_RE.fullmatch(sha256):
            errors.append(f"{where}: sha256 must be 64 lowercase hex characters")
        size = entry.get("size")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            errors.append(f"{where}: size must be an integer >= 0")
        name = entry.get("name")
        if not isinstance(name, str) or not name:
            errors.append(f"{where}: name must be a non-empty string")
        uri = entry.get("uri")
        if not isinstance(uri, str) or not uri.startswith(URI_PREFIX) or "://" in uri:
            errors.append(
                f"{where}: uri must start with {URI_PREFIX!r} and contain no '://'"
            )
        if len(errors) == errors_before_entry:
            good.append(entry)
    return good, errors


#: What a missing broker leaves impossible, per ``klt artifact`` verb.
_NO_BROKER = {
    "put": (
        "new evidence bytes go to the artifact store and there is no fallback "
        "that commits them. Run from a fleet worker (or use --no-write for a "
        "debugging run)."
    ),
    "get": (
        "a stored record's raw bytes cannot be fetched and there is no "
        "committed copy to fall back to. Run from a fleet worker."
    ),
}


def preflight(
    klt: str = "klt",
    env: Mapping[str, str] | None = None,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    *,
    verb: str = "put",
) -> None:
    """Raise ``EvidenceStoreError`` unless ``klt artifact <verb>`` can be attempted.

    ``verb`` is ``"put"`` for a run about to record evidence and ``"get"`` for
    a reader about to fetch a stored record's bytes back; it decides which
    subcommand is probed and what the absence of a broker means.
    """
    if verb not in _NO_BROKER:
        raise ValueError(f"unsupported artifact verb {verb!r}")
    env = os.environ if env is None else env
    if not env.get(BROKER_ENV):
        raise EvidenceStoreError(f"${BROKER_ENV} is not set: {_NO_BROKER[verb]}")
    if shutil.which(klt) is None and not Path(klt).is_file():
        raise EvidenceStoreError(f"{klt!r} not found: `klt artifact {verb}` is required")
    try:
        probe = run([klt, "artifact", verb, "--help"], capture_output=True, text=True)
    except OSError as exc:
        raise EvidenceStoreError(f"cannot run {klt!r}: {exc}") from None
    if probe.returncode != 0:
        raise EvidenceStoreError(
            f"{klt!r} has no usable `artifact {verb}` (need klayout-tools >= 7e3561f)"
        )


def staged_files(stage_dir: Path) -> list[Path]:
    return sorted(p for p in stage_dir.rglob("*") if p.is_file())


#: Staged files per ``klt artifact put`` invocation. Each invocation pays klt's
#: own start-up (about a second) once however many files it carries, so a
#: several-thousand-sample Monte Carlo record is stored in a handful of calls
#: rather than one per file (#416); the bound keeps one command line well
#: inside the operating system's limit.
PUT_BATCH = 500


def _names_many_files(klt: str, run: Callable) -> bool:
    """Whether this ``klt artifact put`` has ``--name-prefix``/``--name-root``.

    Older clients that pass :func:`preflight` take only one ``--name`` per
    file, so the capability is read from the client's own help text.
    """
    try:
        probe = run([klt, "artifact", "put", "--help"], capture_output=True, text=True)
    except OSError as exc:
        raise EvidenceStoreError(f"cannot run {klt!r}: {exc}") from None
    if probe.returncode != 0:
        raise EvidenceStoreError(f"{klt!r} has no usable `artifact put`")
    return all(flag in probe.stdout for flag in ("--name-prefix", "--name-root"))


def publish(
    stage_dir: Path,
    repo_root: Path,
    experiment: str,
    record_id: str,
    klt: str = "klt",
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> Path:
    """Put every staged file and install the manifest; return its path.

    Each entry is named ``<experiment>/<record_id>/<path relative to the
    stage>``. A client with ``--name-prefix``/``--name-root`` takes the files in
    batches of :data:`PUT_BATCH`; an older one gets one ``--name`` per file.

    Raises ``EvidenceStoreError`` (installing nothing under ``manifests/``) if
    there is nothing staged, any put fails, or the manifest fails validation.
    """
    files = staged_files(stage_dir)
    if not files:
        raise EvidenceStoreError(f"nothing staged under {stage_dir}")
    dest = repo_root / manifest_relpath(experiment, record_id)
    if dest.exists():
        raise EvidenceStoreError(f"{dest} already exists; manifests are append-only")

    tmp = stage_dir.parent / f".{record_id}.manifest.tmp"
    if tmp.exists():
        tmp.unlink()
    prefix = f"{experiment}/{record_id}"
    bulk = _names_many_files(klt, run)
    size = PUT_BATCH if bulk else 1
    for start in range(0, len(files), size):
        batch = files[start:start + size]
        if bulk:
            naming = ["--name-prefix", prefix, "--name-root", str(stage_dir)]
            what = f"a batch of {len(batch)} objects under {prefix}/"
        else:
            what = f"{prefix}/{batch[0].relative_to(stage_dir).as_posix()}"
            naming = ["--name", what]
        cmd = [
            klt, "artifact", "put", "--manifest", str(tmp), *naming,
            "--media-type", "text/plain", *(str(path) for path in batch),
        ]
        try:
            proc = run(cmd, capture_output=True, text=True, cwd=repo_root)
        except OSError as exc:
            raise EvidenceStoreError(f"cannot run {klt!r}: {exc}") from None
        if proc.returncode != 0:
            raise EvidenceStoreError(
                f"`klt artifact put` failed for {what} (exit {proc.returncode}); "
                f"nothing recorded: {(proc.stderr or proc.stdout).strip()}"
            )

    try:
        text = tmp.read_text()
    except (OSError, UnicodeError) as exc:
        raise EvidenceStoreError(f"klt wrote no usable manifest: {exc}") from None
    _, errors = validate_manifest(text, dest.name)
    if errors:
        raise EvidenceStoreError("\n".join(errors))

    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(dest, "x") as fh:
            fh.write(text if text.endswith("\n") else text + "\n")
    except FileExistsError:
        raise EvidenceStoreError(f"{dest} already exists; manifests are append-only") from None
    tmp.unlink()
    return dest


def _matches_entry(data: bytes, entry: Mapping) -> bool:
    return len(data) == entry["size"] and hashlib.sha256(data).hexdigest() == entry["sha256"]


def _is_fetched(path: Path, entry: Mapping) -> bool:
    """True when ``path`` already holds exactly the bytes ``entry`` names."""
    try:
        if path.stat().st_size != entry["size"]:
            return False
        return _matches_entry(path.read_bytes(), entry)
    except OSError:
        return False


def _read_manifest(repo_root: Path, rel: Path) -> tuple[str, list[dict]]:
    try:
        data = (repo_root / rel).read_bytes()
        text = data.decode("utf-8")
    except (OSError, UnicodeError) as exc:
        raise EvidenceStoreError(f"{rel.as_posix()}: cannot be read ({exc})") from None
    entries, errors = validate_manifest(text, rel.as_posix())
    if errors:
        raise EvidenceStoreError("\n".join(errors))
    return hashlib.sha256(data).hexdigest(), entries


def _get_entry(repo_root: Path, manifest: Path, entry: dict, path: Path,
               klt: str, run: Callable) -> None:
    cmd = [
        klt, "artifact", "get", f"{manifest}#{entry['name']}", "-o", str(path), "--force",
    ]
    try:
        proc = run(cmd, capture_output=True, text=True, cwd=repo_root)
    except OSError as exc:
        raise EvidenceStoreError(f"cannot run {klt!r}: {exc}") from None
    if proc.returncode != 0:
        raise EvidenceStoreError(
            f"`klt artifact get` failed for {entry['name']} (exit {proc.returncode}); "
            f"not fetched: {(proc.stderr or proc.stdout).strip()}"
        )


def fetch_snapshot(
    repo_root: Path, work_dir: Path, experiment: str, record_id: str, *,
    klt: str = "klt", env: Mapping[str, str] | None = None,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> bytes:
    """Read only this run's frozen snapshot, verifying the complete stored object."""
    record_id = source_record_id(repo_root, experiment, record_id)
    manifest_rel = manifest_relpath(experiment, record_id)
    rel = Path(STAGE_SNAPSHOTS) / f"{record_id}.spice"
    name = f"{experiment}/{record_id}/{rel.as_posix()}"
    _, entries = _read_manifest(repo_root, manifest_rel)
    matches = [e for e in entries if e["name"] == name]
    if len(matches) != 1:
        raise EvidenceStoreError(f"{manifest_rel}: expected exactly one snapshot named {name}")
    entry = matches[0]
    cached = fetch_dir_for(work_dir, experiment, record_id) / rel
    staged = stage_dir_for(work_dir, experiment, record_id) / rel
    local = repo_root / "sim" / experiment / rel
    for path in (cached, staged, local):
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            continue
        if _matches_entry(data, entry):
            return data

    preflight(verb="get", klt=klt, env=env, run=run)
    cached.parent.mkdir(parents=True, exist_ok=True)
    _get_entry(repo_root, repo_root / manifest_rel, entry, cached, klt, run)
    data = cached.read_bytes()
    if not _matches_entry(data, entry):
        raise EvidenceStoreError(f"{name}: snapshot differs from its artifact manifest")
    return data


def corner_log_manifest(repo_root: Path, experiment: str, record_id: str) -> tuple[str, dict[str, dict]]:
    """Return the manifest digest and its top-level corner logs keyed by filename."""
    record_id = source_record_id(repo_root, experiment, record_id)
    rel = manifest_relpath(experiment, record_id)
    prefix = f"{experiment}/{record_id}/{STAGE_CORNERS}/"
    digest, entries = _read_manifest(repo_root, rel)
    logs = {}
    for entry in entries:
        name = entry["name"]
        if name.startswith(prefix) and name.endswith(".log"):
            filename = name[len(prefix):]
            if "/" in filename:
                continue
            if filename in logs:
                raise EvidenceStoreError(f"{rel}: duplicate log {name}")
            logs[filename] = entry
    if not logs:
        raise EvidenceStoreError(f"{rel}: names no {STAGE_CORNERS}/*.log object")
    return digest, logs


def verified_log_bytes(
    repo_root: Path, experiment: str, record_id: str, logs: dict[str, dict],
    local_dir: Path, *, klt: str = "klt",
    env: Mapping[str, str] | None = None,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> Iterator[tuple[str, bytes]]:
    """Read the listed corner logs, verifying the bytes passed to the parser.

    A record may be partially restored or still staged by its producer. Fetch
    only objects without a matching local copy. Failure to retrieve a listed
    object invalidates the read of the record.
    """
    record_id = source_record_id(repo_root, experiment, record_id)
    work_dir = repo_root / "sim" / ".work"
    cache = fetch_dir_for(work_dir, experiment, record_id) / STAGE_CORNERS
    stage = stage_dir_for(work_dir, experiment, record_id) / STAGE_CORNERS
    manifest = repo_root / manifest_relpath(experiment, record_id)
    broker_ready = False
    for filename, entry in logs.items():
        for directory in (local_dir, cache, stage):
            try:
                data = (directory / filename).read_bytes()
            except FileNotFoundError:
                continue
            if _matches_entry(data, entry):
                break
        else:
            if not broker_ready:
                try:
                    preflight(verb="get", klt=klt, env=env, run=run)
                except EvidenceStoreError as exc:
                    raise EvidenceStoreError(f"{entry['name']}: no verified local copy: {exc}") from None
                cache.mkdir(parents=True, exist_ok=True)
                broker_ready = True
            path = cache / filename
            _get_entry(repo_root, manifest, entry, path, klt, run)
            data = path.read_bytes()
            if not _matches_entry(data, entry):
                raise EvidenceStoreError(f"{entry['name']}: fetched log differs from its artifact manifest")
        yield filename, data


def fetch_logs(
    repo_root: Path,
    work_dir: Path,
    experiment: str,
    record_id: str,
    *,
    klt: str = "klt",
    env: Mapping[str, str] | None = None,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> Path:
    """Fetch a stored record's per-point logs into scratch; return their directory.

    Every ``corners/*.log`` entry of the record's installed manifest
    (``manifests/artifacts/<experiment>-<record-id>.manifest.json`` under
    ``repo_root``) is fetched with ``klt artifact get MANIFEST#NAME -o`` into
    ``<work_dir>/evidence-fetch/<experiment>/<record-id>/corners/``, which is
    returned. ``klt`` writes a fetched object only once its bytes re-hash to
    the manifest's digest, the key's and the entry's size, so a fetched log is
    the manifest's bytes. A scratch copy that still matches its entry is kept
    rather than fetched again; the netlist snapshot is left in the store.

    Fails closed on a manifest that fails :func:`validate_manifest` or names
    no corner log, without a broker or a usable ``klt artifact get``
    (:func:`preflight`), and on the first ``get`` that fails. Every failure is
    an ``EvidenceStoreError`` naming the manifest, raised before or without
    writing anything under the tracked tree.
    """
    record_id = source_record_id(repo_root, experiment, record_id)
    rel = manifest_relpath(experiment, record_id)
    manifest = repo_root / rel
    _, logs = corner_log_manifest(repo_root, experiment, record_id)
    try:
        preflight(verb="get", klt=klt, env=env, run=run)
    except EvidenceStoreError as exc:
        raise EvidenceStoreError(f"{rel.as_posix()}: {exc}") from None

    log_dir = fetch_dir_for(work_dir, experiment, record_id) / STAGE_CORNERS
    log_dir.mkdir(parents=True, exist_ok=True)
    for filename, entry in logs.items():
        path = log_dir / filename
        if _is_fetched(path, entry):
            continue
        _get_entry(repo_root, manifest, entry, path, klt, run)
    return log_dir
