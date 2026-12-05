#!/usr/bin/env python3
"""The derived-record tools read a record minted under DR-030 (#765).

``runner.load_points`` resolves a record whose ``corners/<record-id>/`` is
absent through its artifact manifest, fetching the logs into git-ignored
scratch; ``test_harness.ManifestOnlyRecordTests`` covers that mechanism. These
tests cross it with every tool that derives a record from another record's raw
logs -- ``analyze_derived.py``, ``analyze_por_iq.py``, ``analyze_breakdown.py``
and ``postlayout_delta.py`` -- because each ``main()`` has to derive from such
a record and, with no broker, fail with the fleet-worker hint rather than a
traceback.

    python3 -m unittest discover -s sim/tests -t sim/tests -v
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import evidence_store  # noqa: E402
import postlayout_delta as pld  # noqa: E402
from testutil import fake_klt_get, fetch_logs_through, stored_manifest  # noqa: E402

RECORD_ID = "20261205-100529-2de05f7"
HINT = r"\$KLT_ARTIFACT_BROKER is not set: .*fleet worker"


def _mc_sample(aoffs_uv: float, terr_c: float) -> str:
    return (
        "m_vptattgt_v = 0.9\n"
        "m_dvbetgt_mv = 54.0\n"
        f"m_aoffstgt_uv = {aoffs_uv}\n"
        "m_vtktgt_k = 398.15\n"
        f"m_terr_untrim_c = {terr_c}\n"
        "m_vptat25_v = 1.2846\n"
        "m_aoffs25_uv = 90.0\n"
    )


class Tool(NamedTuple):
    script: str
    corners_attr: str
    experiment: str
    logs: dict
    rendered: str


TOOLS = {
    "analyze_derived": Tool(
        script="temp-accuracy-vt/analyze_derived.py",
        corners_attr="CORNERS_DIR",
        experiment="temp-accuracy-vt",
        logs={"tt_27c_3.30v.log": "m_vptat_v = 1.2\nm_vctat_v = 0.6\n"},
        rendered="| PTAT output range over the grid (V) | 1.2 (`tt_27c_3.30v`) | 1.2 (`tt_27c_3.30v`) |",
    ),
    "analyze_por_iq": Tool(
        script="por-iq/analyze_por_iq.py",
        corners_attr="SOURCE_CORNERS_DIR",
        experiment="temp-accuracy-vt",
        logs={"tt_27c_3.30v.log": "m_iq_por_ua = 2.0\nm_iq_total_ua = 12.0\n"},
        rendered="| `tt_27c_3.30v` | 2.000000 | PASS |",
    ),
    "analyze_breakdown": Tool(
        script="temp-accuracy-mc/analyze_breakdown.py",
        corners_attr="CORNERS_DIR",
        experiment="temp-accuracy-mc",
        logs={
            "temp_hi_vdd_hi_tt_125c_3.63v_s1.log": _mc_sample(100.0, 1.0),
            "temp_hi_vdd_hi_tt_125c_3.63v_s2.log": _mc_sample(200.0, 1.5),
        },
        rendered="| `temp_hi_vdd_hi` |",
    ),
}


def _load(name: str):
    """The tool module loaded under a private name, so patching its corners
    directory here cannot leak into another test's import."""
    spec = importlib.util.spec_from_file_location(
        f"{name}_stored_record", SIM_DIR / TOOLS[name].script
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StoredRecord:
    """A throwaway repository holding one record only as its manifest, the way
    a run records it under DR-030: nothing under the tracked ``corners/``."""

    def __init__(self, root: Path, experiment: str, logs: dict) -> None:
        self.root = root
        self.corners = root / "sim" / experiment / "corners"
        self.corners.mkdir(parents=True)
        manifest = root / evidence_store.manifest_relpath(experiment, RECORD_ID)
        manifest.parent.mkdir(parents=True)
        manifest.write_text(stored_manifest(experiment, RECORD_ID, logs))
        self.logs = logs
        self.objects = {
            f"{experiment}/{RECORD_ID}/corners/{name}": text
            for name, text in logs.items()
        }
        self.scratch = (
            evidence_store.fetch_dir_for(root / "sim" / ".work", experiment, RECORD_ID)
            / evidence_store.STAGE_CORNERS
        )

    def fetch_logs(self, broker: bool = True):
        return fetch_logs_through(fake_klt_get(self.objects), env=None if broker else {})


class DerivedToolTests(unittest.TestCase):
    def test_each_tool_derives_from_a_record_whose_logs_exist_only_as_a_manifest(self):
        for name, tool in TOOLS.items():
            with self.subTest(tool=name):
                out = io.StringIO()
                with tempfile.TemporaryDirectory() as tmp:
                    quiet = contextlib.redirect_stderr(io.StringIO())
                    with contextlib.redirect_stdout(out), quiet:
                        record = StoredRecord(Path(tmp), tool.experiment, tool.logs)
                        module = _load(name)
                        setattr(module, tool.corners_attr, record.corners)
                        with mock.patch.object(
                            evidence_store, "fetch_logs", record.fetch_logs()
                        ):
                            rc = module.main([RECORD_ID])
                    self.assertEqual(
                        {p.name: p.read_text() for p in record.scratch.iterdir()},
                        record.logs,
                    )
                    self.assertEqual(list(record.corners.iterdir()), [])
                self.assertEqual(rc, 0)
                self.assertIn(tool.rendered, out.getvalue())

    def test_without_a_broker_each_tool_fails_with_the_fleet_worker_hint(self):
        for name, tool in TOOLS.items():
            with self.subTest(tool=name):
                err = io.StringIO()
                with tempfile.TemporaryDirectory() as tmp:
                    record = StoredRecord(Path(tmp), tool.experiment, tool.logs)
                    module = _load(name)
                    setattr(module, tool.corners_attr, record.corners)
                    with mock.patch.object(
                        evidence_store, "fetch_logs", record.fetch_logs(broker=False)
                    ):
                        with contextlib.redirect_stderr(err):
                            rc = module.main([RECORD_ID])
                    self.assertFalse((record.root / "sim" / ".work").exists())
                self.assertEqual(rc, 2)
                self.assertRegex(err.getvalue(), HINT)


class PostlayoutDeltaTests(unittest.TestCase):
    """The issue's own reproduction: the schematic-vs-extracted delta over a
    post-layout re-run whose logs exist only as a manifest, against a
    schematic-level record committed before DR-030."""

    EXPERIMENT = "temp-core-designer-check"
    SCHEMATIC_ID = "20260801-073732-8b7e57f"
    EXTRACTED_LOG = "m_vptat = 1.3\n"

    def repo(self, root: Path) -> StoredRecord:
        shutil.copytree(
            SIM_DIR / self.EXPERIMENT / "testbench-postlayout",
            root / "sim" / self.EXPERIMENT / "testbench-postlayout",
        )
        record = StoredRecord(
            root, self.EXPERIMENT, {"tt_27c_3.30v.log": self.EXTRACTED_LOG}
        )
        committed = record.corners / self.SCHEMATIC_ID
        committed.mkdir()
        (committed / "tt_27c_3.30v.log").write_text("m_vptat = 1.2\n")
        return record

    def run_tool(self, record: StoredRecord, broker: bool = True) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(pld, "SIM_DIR", record.root / "sim"):
            with mock.patch.object(
                evidence_store, "fetch_logs", record.fetch_logs(broker)
            ):
                with contextlib.redirect_stdout(out):
                    with contextlib.redirect_stderr(err):
                        rc = pld.main(
                            [self.EXPERIMENT, RECORD_ID, "--against", self.SCHEMATIC_ID]
                        )
        return rc, out.getvalue(), err.getvalue()

    def test_the_delta_renders_with_the_extracted_logs_fetched_from_the_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = self.repo(Path(tmp))
            rc, out, _ = self.run_tool(record)
            self.assertEqual(
                {p.name: p.read_text() for p in record.scratch.iterdir()},
                {"tt_27c_3.30v.log": self.EXTRACTED_LOG},
            )
            self.assertFalse((record.corners / RECORD_ID).exists())
        self.assertEqual(rc, 0)
        self.assertIn(f"- **Record ID**: `{RECORD_ID}-postlayout-delta`", out)
        self.assertIn("| `vptat` | 1.2…1.2 | 1.3…1.3 |", out)

    def test_without_a_broker_it_fails_with_the_hint_naming_the_stored_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = self.repo(Path(tmp))
            rc, _, err = self.run_tool(record, broker=False)
            self.assertFalse((record.root / "sim" / ".work").exists())
        self.assertEqual(rc, 2)
        self.assertRegex(
            err, f"temp-core-designer-check-{RECORD_ID}\\.manifest\\.json: " + HINT
        )


if __name__ == "__main__":
    unittest.main()
