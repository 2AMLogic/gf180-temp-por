#!/usr/bin/env python3
"""The four ``wrdata`` trace controls select the sim backend (#721).

``run_glitch_probe.py``, ``run_depth_sweep.py``, ``run_chatter_probe.py`` and
``run_deglitch_asym_probe.py`` trace internal nodes through
``runner.run_deck_trace``. They take ``--backend`` / honour
``$KLT_SIM_BACKEND`` exactly as ``run_dwell_sweep.py`` does, so on a dispatch
worker their grids go to the batch fleet instead of a local ngspice.

No PDK, no ngspice, no klt: ``find_pdk`` (patched on ``cliutil``), ``klt_version`` and
``run_deck_trace`` are stubbed, and each control's ``CONTROL_DIR`` is pointed
at a scratch directory so no committed deck, log or result is touched.

    python3 -m unittest discover -s sim/tests -t sim/tests -p 'test_trace_control_backend.py'
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import cliutil, klt_batch, runner  # noqa: E402
from testutil import fake_pdk  # noqa: E402

CONTROLS = (
    "por-glitch/control/run_glitch_probe.py",
    "por-glitch/control/run_depth_sweep.py",
    "por-ramp-rate/control/run_chatter_probe.py",
    "por-output-chain-deglitch/control/run_deglitch_asym_probe.py",
)


def load(rel: str):
    """Import a control script by path, fresh each time (it is a script)."""
    path = SIM_DIR / rel
    spec = importlib.util.spec_from_file_location(f"trace_control_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TraceControlBackendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pdk = fake_pdk(self.root / "gf180mcuD")
        env = mock.patch.dict(os.environ, {klt_batch.ENV_BACKEND: "batch"})
        env.start()
        self.addCleanup(env.stop)
        # never run anything: record what the control asked for, then stop
        self.seen: list[dict] = []

        def stop(*args, **kw):
            self.seen.append(kw)
            raise runner.TraceError("stopped by the test")

        # autospec: a control whose call no longer fits the real signature
        # (e.g. one still passing a deck directory) fails instead of being
        # swallowed by the stub
        for target, name, kw in (
            (runner, "run_deck_trace", dict(side_effect=stop, autospec=True)),
            (runner, "ngspice_version", dict(return_value="ngspice-fake")),
            (klt_batch, "klt_version", dict(return_value="klt 0.0.0+fake")),
            (cliutil, "find_pdk", dict(return_value=self.pdk)),
        ):
            patcher = mock.patch.object(target, name, **kw)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_control(self, rel: str, argv: list[str]):
        """``main(argv)`` with outputs under scratch; ``(exit, stderr)``.

        Each control catches ``TraceError`` differently (a return code, or
        ``SystemExit`` out of the depth sweep's thread pool); both are handed
        back as ``exit``.
        """
        mod = load(rel)
        mod.CONTROL_DIR = self.root / rel.replace("/", "_")
        mod.CONTROL_DIR.mkdir(parents=True, exist_ok=True)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = mod.main(argv)
            except SystemExit as exc:
                code = exc.code
        return code, err.getvalue(), mod

    def test_help_lists_the_backend_argument(self):
        for rel in CONTROLS:
            with self.subTest(rel):
                mod = load(rel)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as cm:
                    mod.main(["--help"])
                self.assertEqual(cm.exception.code, 0)
                self.assertIn("--backend", buf.getvalue())

    def test_env_backend_selects_the_fleet_and_builds_a_batch_config(self):
        for rel in CONTROLS:
            with self.subTest(rel):
                self.seen.clear()
                code, _, mod = self.run_control(rel, [])
                # the depth sweep re-raises a failed deck as SystemExit from
                # its thread pool; the other three return cliutil's 2
                if "depth_sweep" in rel:
                    self.assertIsInstance(code, str)
                else:
                    self.assertEqual(code, 2)
                self.assertGreater(len(self.seen), 0)
                for kw in self.seen:
                    self.assertEqual(kw["backend"], klt_batch.BACKEND_BATCH)
                    self.assertIsInstance(kw["batch"], klt_batch.BatchConfig)
                    self.assertIs(kw["batch"].pdk, self.pdk)
                    self.assertEqual(kw["batch"].stage_root, mod.CONTROL_DIR / "batch")

    def test_explicit_local_backend_overrides_the_environment(self):
        for rel in CONTROLS:
            with self.subTest(rel):
                self.seen.clear()
                self.run_control(rel, ["--backend", "local"])
                self.assertGreater(len(self.seen), 0)
                for kw in self.seen:
                    self.assertEqual(kw["backend"], klt_batch.BACKEND_LOCAL)
                    self.assertIsNone(kw["batch"])

    def test_an_unrecognised_environment_backend_stops_before_any_deck(self):
        with mock.patch.dict(os.environ, {klt_batch.ENV_BACKEND: "remote"}):
            for rel in CONTROLS:
                with self.subTest(rel):
                    self.seen.clear()
                    code, err, _ = self.run_control(rel, [])
                    self.assertEqual(code, 3)                      # cliutil.EXIT_ENVIRONMENT
                    self.assertIn("unsupported sim backend", err)
                    self.assertEqual(self.seen, [])

    def test_an_unknown_argument_is_still_refused(self):
        for rel in CONTROLS:
            with self.subTest(rel):
                self.seen.clear()
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                    load(rel).main(["--nope"])
                self.assertEqual(cm.exception.code, 2)
                self.assertEqual(self.seen, [])


if __name__ == "__main__":
    unittest.main()
