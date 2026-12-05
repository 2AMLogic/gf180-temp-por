#!/usr/bin/env python3
"""Shared test fixtures for sim/tests.

No PDK and no ngspice required -- fake_pdk() builds a minimal on-disk PDK
stand-in so unit tests can run without either, and published() stamps a
record the way a real run does before it is rendered.
"""

from __future__ import annotations

import functools
import hashlib
import json
import subprocess
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import evidence_store  # noqa: E402
from harness.pdk import Pdk  # noqa: E402


def fake_pdk(root: Path) -> Pdk:
    (root / "libs.tech" / "ngspice").mkdir(parents=True, exist_ok=True)
    (root / "libs.tech" / "ngspice" / "sm141064.ngspice").write_text("* fake\n")
    (root / "libs.tech" / "ngspice" / "design.ngspice").write_text("* fake\n")
    (root / "SOURCES").write_text("open_pdks deadbeef\n")
    return Pdk(path=root, variant=root.name, source="test")


def published(record: dict, experiment: str) -> dict:
    """Stamp ``record`` with the ``evidence_manifest`` a real run carries.

    DR-030: ``cliutil.finish_run`` publishes the run's staged raw bytes to
    the artifact store and records the resulting manifest path *before*
    rendering the record, so a record is never rendered without this field.
    Rendering fixtures must do the same.
    """
    record["evidence_manifest"] = evidence_store.manifest_relpath(
        experiment, record["record_id"]
    ).as_posix()
    return record


def _bytes(data: str | bytes) -> bytes:
    return data.encode() if isinstance(data, str) else data


def stored_manifest(
    experiment: str, record_id: str, logs: dict[str, str | bytes]
) -> str:
    """A manifest as ``klt artifact put`` records a staged run (#765): one
    entry per ``corners/<name>`` log beside the netlist snapshot, each naming
    the sha256 and size of ``logs[name]``."""
    def entry(name: str, data: str | bytes) -> dict:
        payload = _bytes(data)
        digest = hashlib.sha256(payload).hexdigest()
        return {
            "sha256": digest,
            "size": len(payload),
            "name": name,
            "uri": f"artifact:evidence/owner__repo/{digest[:2]}/{digest}",
        }

    base = f"{experiment}/{record_id}"
    entries = [entry(f"{base}/corners/{name}", data) for name, data in logs.items()]
    entries.append(entry(f"{base}/netlist-snapshots/{record_id}.spice", "* frozen\n"))
    return json.dumps({"schema_version": 1, "entries": entries}, indent=2)


def fake_klt_get(objects: dict[str, str | bytes], fail_on: str | None = None):
    """A stand-in for ``klt artifact get`` that answers from ``objects``
    (manifest entry name -> contents), writing the requested one to its ``-o``
    path the way the real one writes an object once it has verified it."""
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[-1] == "--help":
            return subprocess.CompletedProcess(cmd, 0, "", "")
        name = cmd[3].partition("#")[2]
        if fail_on and fail_on in name:
            return subprocess.CompletedProcess(cmd, 1, "", "broker unreachable")
        Path(cmd[cmd.index("-o") + 1]).write_bytes(_bytes(objects[name]))
        return subprocess.CompletedProcess(cmd, 0, "verified", "")

    run.calls = calls
    return run


# A broker address the fake ``klt`` never contacts; the preflight only checks
# that one is set, so tests must not depend on the runner's ambient value.
FAKE_BROKER_ENV = {"KLT_ARTIFACT_BROKER": "https://broker.invalid"}


def fetch_logs_through(
    run, env: dict[str, str] | None = None
) -> functools.partial:
    """``evidence_store.fetch_logs`` spawning ``run`` instead of ``klt``, for
    patching into readers (``runner.load_points``) that take no injection
    point of their own. ``env`` is the environment its preflight sees; ``None``
    means a broker is configured (never the ambient environment)."""
    return functools.partial(
        evidence_store.fetch_logs,
        klt=sys.executable,
        env=FAKE_BROKER_ENV if env is None else env,
        run=run,
    )
