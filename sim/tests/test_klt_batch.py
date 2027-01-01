#!/usr/bin/env python3
"""Tests for the fail-closed `klt sim` batch backend (#331).

No PDK, no ngspice, no klt, no network: a fake ``klt`` executable (and a fake
``ngspice`` that records any invocation) are placed first on PATH.

    python3 -m unittest discover -s sim/tests -v
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import cli, cliutil, corners, klt_batch, montecarlo, runner, testbench  # noqa: E402
from harness.klt_batch import BatchConfig, BatchError  # noqa: E402
from testutil import fake_pdk  # noqa: E402

FAKE_KLT = r'''#!{python}
import hashlib, json, os, sys, time
from pathlib import Path

mode = os.environ.get("FAKE_KLT_MODE", "ok")
state = Path(os.environ["FAKE_KLT_STATE"])
args = sys.argv[1:]
# The two fields a current client (klt 0.10.1+) writes differently (#895),
# each opt-in so the legacy shapes stay the default: FAKE_KLT_SET_DIR=1 --
# a --batch-set entry names its member's *directory* (`dir`, the set
# manifest's shape, with its job ids and attempt count) instead of its
# `report` file; FAKE_KLT_OUTDIR=object -- a deck-list report's `outdir` is
# the committable {"path": null, "scope": "external"} entry, null because the
# stage directory is outside the request's checkout.
set_dir = bool(os.environ.get("FAKE_KLT_SET_DIR"))
outdir_shape = os.environ.get("FAKE_KLT_OUTDIR", "path")
if not os.environ.get("FAKE_KLT_INNER"):
    with open(state / "calls.jsonl", "a") as fh:
        fh.write(json.dumps(args) + "\n")
if args == ["--version"]:
    print("klt 0.0.0+fake"); sys.exit(0)
if "--batch-set" in args:
    import subprocess
    i = args.index("--batch-set") + 1
    reqs = []
    while i < len(args) and not args[i].startswith("--"):
        reqs.append(args[i]); i += 1
    outdir = Path(args[args.index("-o") + 1])
    if mode == "set_refuse":
        print(json.dumps({"error": {"message": "set refused"}})); sys.exit(1)
    entries, worst = [], 0
    for k, r in enumerate(reqs):
        stem = Path(r).stem
        d = outdir / stem; d.mkdir(parents=True, exist_ok=True)
        entry = {"index": k, "request": r, "status": "error"}
        if set_dir:
            entry.update(dir=str(d), attempts=1, job_id=None, job_ids=[])
        else:
            entry.update(report=None, exit_code=1, error={"message": "refused", "code": "batch_no_capacity"})
        entries.append(entry)
        if mode == "set_member_refused" and k == 0:
            # A submission refusal writes neither a report nor streams. Any
            # files from a previous invocation are still in the directory.
            worst = 4
            continue
        env = dict(os.environ, FAKE_KLT_INNER="1")
        p = subprocess.run([sys.argv[0], "sim", r, "-o", str(d), "--format", "json"],
                           capture_output=True, text=True, env=env)
        try:
            rep = json.loads(p.stdout)
        except ValueError:
            rep = None
        if isinstance(rep, dict) and ("corners" in rep or rep.get("mode") == "decks"):
            (d / "report.json").write_text(json.dumps(rep))
            entry["status"] = rep["status"]
            if entry["status"] != "pass":
                worst = 4
            if set_dir:
                remote = rep.get("environment", {}).get("remote", {})
                jobs = [job["job_id"] for job in remote.get("fleet", [remote]) if job.get("job_id")]
                entry.update(job_ids=jobs, job_id=jobs[0] if len(jobs) == 1 else None)
            else:
                entry.update(report=str(d / "report.json"), exit_code=p.returncode, error=None)
        else:
            worst = 4
    print(json.dumps({"schema_version": 1, "status": "pass" if not worst else "error",
                      "request_count": len(reqs), "requests": entries}))
    sys.exit(worst)
req_path = Path(args[1]); outdir = Path(args[args.index("-o") + 1])
req = json.loads(req_path.read_text())
# Claim the next free index atomically ("x" = O_EXCL): concurrent fake-klt
# processes (the MC grid runs jobs>1) must never share an index.
n_prev = 0
while True:
    try:
        fh = open(state / f"req-{n_prev}.json", "x")
        break
    except FileExistsError:
        n_prev += 1
with fh:
    fh.write(json.dumps(req))
if "netlist" in req:   # a corner request's body (a deck list ships no body)
    (state / f"body-{n_prev}.spice").write_text((req_path.parent / req["netlist"]).read_text())

if mode == "refuse":
    print(json.dumps({"error": {"message": "submission refused by the fleet"}})); sys.exit(1)
# Only the requests whose stage directory (the group name) contains
# $FAKE_KLT_REFUSE: a refusal beside a successful group (#810).
if mode == "refuse_some" and os.environ.get("FAKE_KLT_REFUSE") \
        and os.environ["FAKE_KLT_REFUSE"] in req_path.parent.name:
    print(json.dumps({"error": {"message": "submission refused by the fleet"}})); sys.exit(1)
if mode == "invalid_json":
    print("this is not json"); sys.exit(0)
if mode == "empty":
    sys.exit(0)
if mode == "timeout":
    time.sleep(30); sys.exit(0)
if mode == "cap_then_ok" and not (state / "capped").exists():
    (state / "capped").write_text("1")
    print(json.dumps({"error": {"message": "exceeds BATCH_MAX_CONCURRENT_INSTANCES (4)"}})); sys.exit(1)

if "decks" in req:
    # A deck-list request (#767): klt composes and grades nothing, it runs
    # each deck verbatim and returns the engine's two streams per unit. The
    # fake "runs" a deck by printing what its `print m_<name>` lines ask for.
    unit_root = Path(args[args.index("-o") + 1])
    units = []
    for k, d in enumerate(req["decks"]):
        if mode == "drop_unit" and k == 0:
            continue
        raw = (req_path.parent / d["deck"]).read_bytes()
        d_out = unit_root / d["id"]; d_out.mkdir(parents=True, exist_ok=True)
        names = [ln.split()[1] for ln in raw.decode().splitlines()
                 if ln.strip().startswith("print m_")]
        lines = [f"{n} = 1.2500000000e-01" for n in names
                 if not (mode == "missing_meas" and n == names[-1]) and mode != "all_absent"]
        if mode == "aborted":
            lines += ["Error: TSTOP is invalid, must be greater than zero.",
                      "tran simulation(s) aborted"]
        (d_out / "stdout.bin").write_bytes(("\n".join(lines) + "\n").encode())
        (d_out / "stderr.bin").write_bytes(b"")
        status, code, diags = "pass", 0, []
        if mode == "failed_unit":
            status, code, diags = "error", 1, [
                {"severity": "error", "code": "engine_exit", "message": "ngspice exited with code 1"}]
        if mode == "timeout_unit":
            status, code, diags = "timeout", None, [
                {"severity": "error", "code": "timeout", "message": "unit timed out"}]
        unit = {"id": d["id"], "status": status, "exit_code": code,
                "timed_out": status == "timeout", "duration_s": 0.5, "engine_version": "47",
                "deck": d["deck"],
                "deck_sha256": "0" * 64 if mode == "wrong_deck" else hashlib.sha256(raw).hexdigest(),
                "stdout": f"{d['id']}/stdout.bin", "stderr": f"{d['id']}/stderr.bin",
                "outputs": [], "missing_outputs": [], "host_resolved": [], "diagnostics": diags}
        unit.update(json.loads(os.environ.get("FAKE_KLT_UNIT_PATCH", "{}")) if k == 0 else {})
        units.append(unit)
        if mode == "dup_unit" and k == 0:
            units.append(dict(unit))
        if mode == "extra_unit" and k == 0:
            units.append({**unit, "id": "nobody-asked"})
    if mode == "no_unit_log":
        (unit_root / req["decks"][0]["id"] / "stdout.bin").unlink()


def fleet_env():
    """`environment` of the fake report, corner or deck-list alike: the fleet
    job record plus the runner identity every failure mode varies."""
    env = {"engine": "ngspice"}
    if mode != "no_remote":
        env["remote"] = {"provider": "aws-batch-fleet",
                         "job_id": os.environ.get("FAKE_KLT_JOB_ID", "klt-sim-fake"),
                         "runner_compatibility": "match"}
        # The model card the runner executed, in klt 0.9.2's shape: a lowercase
        # 64-hex string or null, plus klt's own client-vs-runner comparison
        # (`match` / `mismatch` / `not_comparable` + reason).
        sha = os.environ.get("FAKE_KLT_RUNNER_MODELS_SHA", "")
        env["remote"]["runner_models_lib_sha256"] = sha or None
        env["remote"]["models_lib_comparison"] = json.loads(
            os.environ.get("FAKE_KLT_MODELS_COMPARISON", json.dumps(
                {"status": "match"} if sha
                else {"status": "not_comparable", "reason": "runner_hash_unavailable"})))
        if mode == "mismatch":
            env["remote"].update(runner_compatibility="mismatch", runner_klt_version="0.0.1",
                                 client_klt_version="0.0.0+fake")
        if mode == "legacy_remote":   # an older client that does not report the comparison
            del env["remote"]["runner_compatibility"]
            del env["remote"]["runner_models_lib_sha256"]
            del env["remote"]["models_lib_comparison"]
        if mode == "fleet_members":
            # A multi-job submission: klt attaches the comparison per fleet
            # member rather than on `environment.remote` itself.
            env["remote"]["fleet"] = [
                {"job_id": "klt-sim-fake-a", "runner_models_lib_sha256": sha or None,
                 "models_lib_comparison": env["remote"]["models_lib_comparison"]},
                {"job_id": "klt-sim-fake-b", "runner_models_lib_sha256": sha or None,
                 "models_lib_comparison": env["remote"]["models_lib_comparison"]},
            ]
            del env["remote"]["runner_models_lib_sha256"]
            del env["remote"]["models_lib_comparison"]
    return env

if "decks" in req:
    report = {"schema_version": 3, "mode": "decks", "backend": "batch", "engine": "ngspice",
              "status": "pass" if all(u["status"] == "pass" for u in units) else "error",
              "unit_count": len(units), "passed": sum(u["status"] == "pass" for u in units),
              "errored": sum(u["status"] == "error" for u in units),
              "timed_out": sum(u["status"] == "timeout" for u in units),
              "units": units, "outdir": str(unit_root), "environment": fleet_env()}
    if outdir_shape == "object":
        report["outdir"] = {"path": None, "scope": "external"}
    report.update(json.loads(os.environ.get("FAKE_KLT_REPORT_PATCH", "{}")))
    if outdir_shape == "object":
        # as a current client does, the report is also a file beside the units
        (unit_root / "report.json").write_text(json.dumps(report))
    print(json.dumps(report)); sys.exit(0)

c = req["corners"]
procs = [p["name"] if isinstance(p, dict) else p for p in c.get("process", [None])]
sv = c.get("params", {})
keys = list(sv)
rows = [dict(zip(keys, vals)) for vals in zip(*[sv[k] for k in keys])] if keys else [{}]
excl = req.get("exclude", [])
corners = []
for p in procs:
    for row in rows:
        for t in c["temperature_c"]:
            if any(e.get("process", p) == p and e.get("params", row) == row for e in excl):
                continue
            cid = f"{p}/{row}/{t}"
            d = outdir / ("c%d" % len(corners)); d.mkdir(parents=True, exist_ok=True)
            lines = ["ngspice banner", "stdout of " + cid]
            if mode == "identify_execution":
                lines.append(f"execution {n_prev}/{len(corners)}")
            meas = []
            for m in req["measurements"]:
                name = m["name"]
                absent = (mode == "absent_meas" and name == "t_trip") or mode in ("aborted", "all_absent")
                if mode == "missing_meas" and m is req["measurements"][-1]:
                    absent = True
                val = None if absent else 0.125
                if not absent:
                    lines.append(f"{name} = 1.2500000000e-01")
                meas.append({"name": name, "value": val, "status": "pass" if val is not None else "error"})
            if mode == "aborted":   # the shape the fleet returned for a TSTOP of zero
                lines += ["Error: TSTOP is invalid, must be greater than zero.",
                          "tran simulation(s) aborted"]
            log = d / "run.log"
            log.write_bytes(("\n".join(lines) + "\n\xb5 raw \r\n").encode("latin-1"))
            # A trace deck (#721) asks for the rawfile instead of scalar
            # measurements: klt keeps `save <save_vectors>` (plus time) in an
            # ASCII rawfile and reports it as artifacts.raw. Three points,
            # vector k of point p reading (p+1)*0.25*(k+1) at t = p ms.
            raw = None
            if req.get("options", {}).get("waveforms") and mode != "no_raw":
                names = ["time", *req["options"].get("save_vectors", [])]
                pts = [[p * 1e-3] + [(p + 1) * 0.25 * (k + 1) for k in range(len(names) - 1)]
                       for p in range(3)]
                raw = d / "waveform.raw"
                raw.write_text(
                    "Title: fake\nPlotname: Transient Analysis\nFlags: real\n"
                    f"No. Variables: {len(names)}\nNo. Points: {len(pts)}\nVariables:\n"
                    + "".join(f"\t{i}\t{n}\t{'time' if i == 0 else 'voltage'}\n"
                              for i, n in enumerate(names))
                    + "Values:\n"
                    + "".join(f" {i}\t" + "\n\t".join("%.15e" % v for v in pt) + "\n"
                              for i, pt in enumerate(pts)))
            status, diags = "pass", []
            if mode == "failed_corner":
                status, diags = "error", [{"severity": "error", "code": "netlist", "message": "boom"}]
            if mode in ("missing_meas", "absent_meas", "aborted", "all_absent") and any(x["value"] is None for x in meas):
                status = "error"
                diags = [{"severity": "error", "code": "measurement", "message": "no value"}]
            if mode == "timeout_corner":
                status, diags = "error", [{"severity": "error", "code": "batch_poll_timeout", "message": "t"}]
            corner = {"corner_id": cid, "process": p, "supply_v": {}, "temperature_c": t,
                       **({"params": row} if row else {}),
                       "status": status, "engine_exit_code": 0, "runtime_s": 1.5,
                       "measurements": meas, "diagnostics": diags,
                       "artifacts": {"log": None if mode == "no_log" else str(log),
                                      "raw": None if raw is None else str(raw),
                                      "waveform": None, "deck": None}}
            if "FAKE_KLT_FIRST_VALUE" in os.environ:   # value of the first measurement
                meas[0]["value"] = json.loads(os.environ["FAKE_KLT_FIRST_VALUE"])
            corner.update(json.loads(os.environ.get("FAKE_KLT_CORNER_PATCH", "{}")))
            corners.append(corner)
if mode == "drop_corner":
    corners.pop(0)
if mode == "dup_corner":
    corners.append(dict(corners[0]))
if mode == "extra_corner":
    extra = dict(corners[0]); extra["temperature_c"] = 999; corners.append(extra)
body = (req_path.parent / req["netlist"]).read_bytes()
digest = "0" * 64 if mode == "wrong_deck" else hashlib.sha256(body).hexdigest()
print(json.dumps({"schema_version": 3, "status": "pass", "corner_count": len(corners),
                   "provenance": {"input": {"content_hash": "sha256:" + digest}},
                   "environment": fleet_env(), "corners": corners}))
'''

FAKE_NGSPICE = '#!/bin/sh\necho "$@" >> "$FAKE_KLT_STATE/ngspice-called"\nexit 0\n'

CONTROL_DECK = textwrap.dedent(
    """\
    * control deck -- GENERATED
    .param vdd_nom=3.3
    .param vdd_val=3.3
    .param t_dip=0.02

    .include "{design}"
    .lib "{lib}" ss
    .lib "{lib}" res_ss

    .temp -40.0
    .options reltol=1e-4

    .include "../frag.spice"

    .control
    set numdgt=8
    set noaskquit
    tran 2e-05 0.03
    let praw_r = v(xdut.por_raw)/(v(vdd)+0.001)
    let vsg = v(vdd)-v(xdut.pg)

    meas tran vdd_pre find v(vdd) at=0.0199
    meas tran t_praw when praw_r=0.5 fall=1 td=0.02
    meas tran vsg_min min vsg from=0.02 to=0.03
    .endc
    .end
    """
)

FILE_SCOPE_DECK = textwrap.dedent(
    """\
    * dwell deck
    .param vdd_val=3.3
    .include "{design}"
    .lib "{lib}" tt
    .temp 27.0
    .param stop_s=0.0026200999999999998
    .tran 2e-06 {{stop_s}}
    .meas tran t_trip when v(xdut.pgdg)=1.1 fall=1 td=1e-05
    .meas tran pgdg_end find v(xdut.pgdg) at=2e-05
    .end
    """
)

# The shape every `runner.run_deck_trace` caller composes (run_glitch_probe.py,
# run_depth_sweep.py, run_chatter_probe.py, run_deglitch_asym_probe.py): a
# file-scope `.tran`, then `run` + `wrdata <file> <vectors>` (#721).
TRACE_DECK = textwrap.dedent(
    """\
    * trace deck
    .param vdd_val=3.3
    .param stop_s=0.0001
    .include "{design}"
    .lib "{lib}" tt
    .temp 27.0
    .options reltol=1e-4
    .tran 1u {{stop_s}}
    .control
    set numdgt=10
    set noaskquit
    run
    wrdata trace.csv v(vdd) v(xdut.por_raw) v(resetn)
    .endc
    .end
    """
)


class BatchTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self._write_exe("klt", FAKE_KLT.replace("{python}", sys.executable))
        self._write_exe("ngspice", FAKE_NGSPICE)
        env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_KLT_STATE": str(self.state),
            "FAKE_KLT_JOB_ID": "klt-sim-fake",
            "HOME": str(self.root / "home"),
        }
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("FAKE_KLT_MODE", None)
        os.environ.pop("FAKE_KLT_REFUSE", None)
        for shape in ("FAKE_KLT_SET_DIR", "FAKE_KLT_OUTDIR"):
            os.environ.pop(shape, None)
        os.environ.pop(klt_batch.ENV_BACKEND, None)
        (self.root / "home").mkdir()
        self.pdk = fake_pdk(self.root / "gf180mcuD")
        (self.pdk.ngspice_dir / "design.ngspice").write_text(".param sw_stat_global=0\n")
        # By default the fake runner reports the model library THIS fixture
        # resolved, the way a correctly-matched fleet image does (#468).
        self.local_models_sha = hashlib.sha256(self.pdk.model_lib.read_bytes()).hexdigest()
        os.environ["FAKE_KLT_RUNNER_MODELS_SHA"] = self.local_models_sha
        self.control = self.root / "control"
        (self.control / "decks").mkdir(parents=True)
        (self.control / "frag.spice").write_text("* fragment\nr1 a b 1k\n")

    def _write_exe(self, name, text):
        path = self.bin / name
        path.write_text(text)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def mode(self, value):
        os.environ["FAKE_KLT_MODE"] = value

    def client_shape(self, *, set_dir=False, outdir="path"):
        """Have the fake client write like a current one (#895), from here
        on: set entries name their member by ``dir``, and a deck-list
        report's ``outdir`` is the ``{path, scope}`` object."""
        for name, value in (("FAKE_KLT_SET_DIR", "1" if set_dir else None),
                            ("FAKE_KLT_OUTDIR", outdir)):
            os.environ.pop(name, None)
            if value:
                os.environ[name] = value

    def cfg(self, **kw) -> BatchConfig:
        kw.setdefault("sleep", lambda s: None)
        kw.setdefault("log", lambda m: None)
        return BatchConfig(pdk=self.pdk, stage_root=self.root / "stage", **kw)

    def deck(self, template=CONTROL_DECK):
        return template.format(design=self.pdk.design_include, lib=self.pdk.model_lib)

    def unit(self, key="d1", template=CONTROL_DECK, **kw):
        return klt_batch.translate_deck(
            self.deck(template), key=key, log_path=self.control / "logs" / f"{key}.log",
            pdk=self.pdk, deck_dir=self.control / "decks", **kw,
        )

    def calls(self):
        p = self.state / "calls.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def assertNoLocalNgspice(self):
        self.assertFalse((self.state / "ngspice-called").exists(), "local ngspice was invoked")


class BackendSelectionTests(BatchTestCase):
    def test_default_is_local_and_needs_no_klt(self):
        self.assertEqual(klt_batch.resolve_backend(None, {}), "local")
        self.assertEqual(klt_batch.resolve_backend("auto", {}), "local")

    def test_env_selects_batch_only_through_the_resolver(self):
        self.assertEqual(klt_batch.resolve_backend(None, {"KLT_SIM_BACKEND": "batch"}), "batch")
        self.assertEqual(klt_batch.resolve_backend("local", {"KLT_SIM_BACKEND": "batch"}), "local")

    def test_unknown_backend_is_an_error_not_a_guess(self):
        for bad in ("remote", "local-parallel", "nope"):
            with self.assertRaises(BatchError):
                klt_batch.resolve_backend(bad, {})
            with self.assertRaises(BatchError):
                klt_batch.resolve_backend(None, {"KLT_SIM_BACKEND": bad})

    def test_library_default_ignores_the_environment(self):
        """KLT_SIM_BACKEND=batch on a dispatch worker must not flip library callers."""
        os.environ[klt_batch.ENV_BACKEND] = "batch"
        os.remove(self.bin / "klt")
        with mock.patch.object(runner.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout="m_x = 1\n", stderr="", returncode=0)
            runner.run_deck_raw("x", "* d\n.end\n", self.control)
        self.assertEqual(run.call_args[0][0][0], runner.NGSPICE)

    def test_batch_without_a_config_refuses_instead_of_running_locally(self):
        with mock.patch.object(runner.subprocess, "run") as run:
            with self.assertRaises(BatchError):
                runner.run_deck_raw("x", self.deck(), self.control, backend="batch")
            with self.assertRaises(BatchError):
                runner.run_deck_raw("x", self.deck(), self.control, backend="bogus")
        run.assert_not_called()


class TranslationTests(BatchTestCase):
    def test_por_mc_derives_outputs_from_one_transient_step(self):
        tb = testbench.load(SIM_DIR / "por-threshold-mc")
        points = montecarlo.build_mc_grid(
            montecarlo.load_binding_points(tb)[:1], 1, 41000000, enforce_min=False,
        )
        (staged,) = runner.stage_batch_grid(
            tb, self.pdk, points, self.root / "work", self.cfg(),
            compose=montecarlo.compose_mc_deck, lift_params=(),
        )
        req = staged.request
        self.assertNotIn("analysis", req)
        (step,) = req["analysis_steps"]
        self.assertEqual(step["name"], "s1")
        self.assertEqual(step["analysis"], {"kind": "tran", "args": "5u 15m"})
        outputs = {
            "m_vpor_rise_v": "vpor_rise",
            "m_vpor_fall_v": "vpor_fall",
            "m_v_hys_mv": "(vpor_rise-vpor_fall)*1e3",
            "m_rise_chatter_mv": "(vpor_rise_last-vpor_rise)*1e3",
            "m_fall_chatter_mv": "(vpor_fall-vpor_fall_last)*1e3",
            "m_comp_offs_rise_mv": "(sns_rise-1.2)*1e3",
            "m_comp_offs_fall_mv": "(sns_fall-1.2)*1e3",
        }
        cards = [{"name": card.split()[2], "spice": "." + card} for card in tb.analyses[1:]]
        self.assertEqual(len(cards), 6)
        self.assertEqual(step["measurements"], cards + [
            {"name": f"raw_{name}", "expr": expr} for name, expr in outputs.items()
        ])
        self.assertEqual({m["name"]: m["expr"] for m in req["measurements"]},
                         {name: f"s1.raw_{name}" for name in outputs})

    def test_mixed_case_measurement_tokens_trigger_a_step_and_keep_card_spelling(self):
        deck = textwrap.dedent("""\
            * mixed-case measurement references
            V1 out 0 1
            .temp 27
            .control
            tran 1u 10u
            meas tran Peak max v(out)
            meas tran Peak_last find v(out) at=10u
            meas tran Abs min v(out)
            let m_delta = abs(PEAK_LAST-pEaK) + ABS
            print m_delta
            .endc
            .end
        """)
        unit = self.unit(template=deck)
        (step,) = unit.steps
        self.assertEqual(step[2][-1], ("raw_m_delta", "expr", "abs(Peak_last-Peak) + Abs"))
        self.assertEqual(unit.measurements, (("m_delta", "expr", "s1.raw_m_delta"),))

    def test_one_step_request_refuses_a_file_scope_crossing(self):
        deck = textwrap.dedent("""\
            * The 1 V to 2 V ramp never reaches t_trip's threshold.
            V1 out 0 PWL(0 1 10u 2)
            .temp 27
            .meas tran t_trip when v(out)=3 rise=1
            .control
            tran 1u 10u
            meas tran edge find v(out) at=5u
            let m_edge = EDGE
            print m_edge
            .endc
            .end
        """)
        with self.assertRaisesRegex(klt_batch.BatchIncompatible, r"file-scope `\.meas` card `t_trip`"):
            self.translated(deck)

    def test_current_probe_can_precede_a_measurement_named_for_its_source(self):
        deck = textwrap.dedent("""\
            * VSENSE names both a voltage source and a later measurement.
            VSENSE out 0 PWL(0 1 10u 2)
            R1 out 0 1k
            .temp 27
            .control
            tran 1u 10u
            let m_load = mean(i(VSENSE))
            meas tran vsense find v(out) at=5u
            print m_load
            .endc
            .end
        """)
        for probe in ("i(VSENSE)", "I (VSENSE)", "VSENSE#branch"):
            with self.subTest(probe=probe):
                unit = self.translated(deck.replace("i(VSENSE)", probe))
                self.assertEqual(unit.steps, ())
                self.assertEqual(unit.measurements, (
                    ("vsense", "spice", ".meas tran vsense find v(out) at=5u"),
                    ("m_load", "expr", f"mean({probe})"),
                ))

        # A second let can read both the source current and the bare result.
        stepped = deck.replace(
            "print m_load", "let m_sum = mean(i(VSENSE)) + VSENSE\nprint m_load m_sum",
        )
        (step,) = self.translated(stepped).steps
        self.assertEqual(step[2][-1], ("raw_m_sum", "expr", "mean(i(VSENSE)) + vsense"))

    def test_control_deck_is_taken_apart(self):
        u = self.unit()
        self.assertEqual(u.process, ("ss", "res_ss"))
        self.assertEqual(u.temp_c, -40.0)
        self.assertEqual(u.analysis, ("tran", "2e-05 0.03"))
        names = [m[0] for m in u.measurements]
        self.assertEqual(names, ["vdd_pre", "t_praw", "vsg_min"])
        by = {m[0]: m[2] for m in u.measurements}
        # a control-block `let` vector is inlined where a file-scope .meas needs it
        self.assertIn("when par('v(xdut.por_raw)/(v(vdd)+0.001)')=0.5 fall=1 td=0.02", by["t_praw"])
        self.assertIn("min par('v(vdd)-v(xdut.pg)') from=0.02", by["vsg_min"])
        self.assertNotIn(".control", u.body)
        self.assertNotIn(".lib", u.body)
        self.assertNotIn(".temp", u.body)
        self.assertIn(".param vdd_val=3.3", u.body)       # not lifted unless asked
        self.assertIn("sw_stat_global=0", u.body)          # design.ngspice inlined
        self.assertIn("set numdgt=8", u.init)

    STEPPED_DECK = textwrap.dedent(
        """\
        * two-solve deck
        .param vdd_val=3.3
        .include "{design}"
        .lib "{lib}" tt
        .temp 125.0
        .control
        set numdgt=10
        dc temp 25 25 1
        let m_a25 = v(ptat)
        print m_a25
        dc temp 125 125 1
        let m_atgt = v(ptat)
        let m_tk = v(tk)
        print m_atgt
        print m_tk
        .endc
        .end
        """
    )

    def test_two_solve_deck_becomes_analysis_steps(self):
        u = self.unit(template=self.STEPPED_DECK)
        self.assertEqual([s[0] for s in u.steps], ["s1", "s2"])
        self.assertEqual(u.steps[0][1], ("dc", "temp 25 25 1"))
        self.assertEqual(u.steps[1][1], ("dc", "temp 125 125 1"))
        self.assertEqual(u.steps[0][2], (("raw_m_a25", "expr", "v(ptat)"),))
        self.assertEqual([m[0] for m in u.steps[1][2]], ["raw_m_atgt", "raw_m_tk"])
        # derived measurements keep the deck's own print names
        self.assertEqual(u.measurements, (("m_a25", "expr", "s1.raw_m_a25"),
                                          ("m_atgt", "expr", "s2.raw_m_atgt"),
                                          ("m_tk", "expr", "s2.raw_m_tk")))
        req = klt_batch._build_request([u], self.pdk, self.cfg())
        self.assertNotIn("analysis", req)
        self.assertEqual([s["name"] for s in req["analysis_steps"]], ["s1", "s2"])
        self.assertEqual(req["analysis_steps"][1]["analysis"], {"kind": "dc", "args": "temp 125 125 1"})
        self.assertEqual([m["name"] for m in req["measurements"]], ["m_a25", "m_atgt", "m_tk"])

    def test_two_solve_deck_runs_through_the_fake_klt(self):
        u = self.unit(template=self.STEPPED_DECK)
        (out,) = klt_batch.run_units([u], self.cfg())
        self.assertTrue(out.ok, out.message)
        self.assertIn("analysis_steps", self.calls() and json.loads((self.state / "req-0.json").read_text()))
        self.assertNoLocalNgspice()

    # The shape `sim/temp-core-loop-stability` composes (#768): two solves,
    # each followed by its own `let`s, the second measured with `meas` cards
    # that read that solve's helper vectors. ngspice resolves a bare name in
    # the current plot alone, so the second solve's `let`s reach the first
    # solve's helpers only through its plot name (`op1.dc_vptat`).
    TWO_SOLVE_MEAS_DECK = textwrap.dedent(
        """\
        * two solves, the second measured with `meas` cards
        .param vdd_val=3.3
        .include "{design}"
        .lib "{lib}" tt
        .temp 27.0
        .control
        set numdgt=10
        set noaskquit
        op
        let dc_vptat = v(ptat)
        let dc_vpg = v(xdut.pg)
        let dc_vpgfb = v(pg_fb)
        ac dec 30 1 10g
        let loopgain_db = vdb(xdut.pg) - vdb(pg_fb)
        let loopphase_deg = (vp(xdut.pg) - vp(pg_fb)) * 180 / 3.14159265358979
        meas ac fc0db find frequency when loopgain_db=0 cross=1
        meas ac phase_at_fc0db find loopphase_deg when loopgain_db=0 cross=1
        let m_vptat_dc_v = op1.dc_vptat
        let m_dc_bias_delta_mv = (op1.dc_vpg - op1.dc_vpgfb)*1e3
        let m_dc_loopgain_db = loopgain_db[0]
        let m_fc0db_mhz = fc0db/1e6
        let m_phase_margin_deg = phase_at_fc0db
        print m_vptat_dc_v
        print m_dc_bias_delta_mv
        print m_dc_loopgain_db
        print m_fc0db_mhz
        print m_phase_margin_deg
        .endc
        .end
        """
    )
    TWO_SOLVE_MEASUREMENTS = (
        ("fc0db", "spice", ".meas ac fc0db find frequency when loopgain_db=0 cross=1"),
        ("phase_at_fc0db", "spice",
         ".meas ac phase_at_fc0db find loopphase_deg when loopgain_db=0 cross=1"),
        ("raw_m_vptat_dc_v", "expr", "s1.dc_vptat"),
        ("raw_m_dc_bias_delta_mv", "expr", "(s1.dc_vpg - s1.dc_vpgfb)*1e3"),
        ("raw_m_dc_loopgain_db", "expr", "(vdb(xdut.pg) - vdb(pg_fb))[0]"),
        ("raw_m_fc0db_mhz", "expr", "fc0db/1e6"),
        ("raw_m_phase_margin_deg", "expr", "phase_at_fc0db"),
    )

    def two_solve_meas(self, **edits) -> str:
        """``TWO_SOLVE_MEAS_DECK`` with each ``old -> new`` line edit applied."""
        deck = self.deck(self.TWO_SOLVE_MEAS_DECK)
        for old, new in edits.items():
            self.assertIn(old, deck)                       # the edit landed somewhere
            deck = deck.replace(old, new)
        return deck

    def translated(self, deck, **kw):
        return klt_batch.translate_deck(
            deck, key="x", log_path=self.root / "x.log", pdk=self.pdk,
            deck_dir=self.control / "decks", **kw,
        )

    def test_two_solve_deck_with_meas_cards_becomes_analysis_steps(self):
        """Each control-block line rides the solve it follows. A helper `let`
        nobody prints is an `intermediate` of its own step, so the step that
        reads it plot-qualified reaches it by that step's name."""
        u = self.unit(template=self.TWO_SOLVE_MEAS_DECK)
        self.assertEqual([s[0] for s in u.steps], ["s1", "s2"])
        self.assertEqual(u.steps[0][1], ("op", ""))
        self.assertEqual(u.steps[0][2], (
            ("dc_vptat", "intermediate", "v(ptat)"),
            ("dc_vpg", "intermediate", "v(xdut.pg)"),
            ("dc_vpgfb", "intermediate", "v(pg_fb)"),
        ))
        self.assertEqual(u.steps[1][1], ("ac", "dec 30 1 10g"))
        self.assertEqual(u.steps[1][2], (
            ("loopgain_db", "intermediate", "vdb(xdut.pg) - vdb(pg_fb)"),
            ("loopphase_deg", "intermediate",
             "(vp(xdut.pg) - vp(pg_fb)) * 180 / 3.14159265358979"),
            *self.TWO_SOLVE_MEASUREMENTS,
        ))
        # the deck's own print names come back as klt-derived measurements
        self.assertEqual(u.measurements, tuple(
            (raw[4:], "expr", f"s2.{raw}") for raw, _, _ in self.TWO_SOLVE_MEASUREMENTS[2:]
        ))
        req = klt_batch._build_request([u], self.pdk, self.cfg())
        self.assertNotIn("analysis", req)
        self.assertEqual(req["analysis_steps"], [
            {"name": "s1", "analysis": {"kind": "op", "args": ""}, "measurements": [
                {"name": "dc_vptat", "expr": "v(ptat)", "intermediate": True},
                {"name": "dc_vpg", "expr": "v(xdut.pg)", "intermediate": True},
                {"name": "dc_vpgfb", "expr": "v(pg_fb)", "intermediate": True},
            ]},
            {"name": "s2", "analysis": {"kind": "ac", "args": "dec 30 1 10g"}, "measurements": [
                {"name": "loopgain_db", "expr": "vdb(xdut.pg) - vdb(pg_fb)", "intermediate": True},
                {"name": "loopphase_deg",
                 "expr": "(vp(xdut.pg) - vp(pg_fb)) * 180 / 3.14159265358979", "intermediate": True},
                {"name": "fc0db", "spice": ".meas ac fc0db find frequency when loopgain_db=0 cross=1"},
                {"name": "phase_at_fc0db", "spice":
                 ".meas ac phase_at_fc0db find loopphase_deg when loopgain_db=0 cross=1"},
                {"name": "raw_m_vptat_dc_v", "expr": "s1.dc_vptat"},
                {"name": "raw_m_dc_bias_delta_mv", "expr": "(s1.dc_vpg - s1.dc_vpgfb)*1e3"},
                {"name": "raw_m_dc_loopgain_db", "expr": "(vdb(xdut.pg) - vdb(pg_fb))[0]"},
                {"name": "raw_m_fc0db_mhz", "expr": "fc0db/1e6"},
                {"name": "raw_m_phase_margin_deg", "expr": "phase_at_fc0db"},
            ]},
        ])
        self.assertEqual([m["expr"] for m in req["measurements"]], [
            "s2.raw_m_vptat_dc_v", "s2.raw_m_dc_bias_delta_mv", "s2.raw_m_dc_loopgain_db",
            "s2.raw_m_fc0db_mhz", "s2.raw_m_phase_margin_deg",
        ])

    def test_a_later_solve_reaches_an_earlier_solves_printed_let_by_its_step(self):
        """A printed `let` is the step's `raw_<name>` vector: `dc1.vdd` becomes
        `s1.raw_vdd`, not `s1.vdd`."""
        deck = self.two_solve_meas()
        deck = deck.replace("let dc_vpgfb = v(pg_fb)\n", "let dc_vpgfb = v(pg_fb)\nprint dc_vpgfb\n")
        u = self.translated(deck)
        self.assertIn(("raw_dc_vpgfb", "expr", "v(pg_fb)"), u.steps[0][2])
        # the deck's own print name is the derived measurement's name
        self.assertIn(("dc_vpgfb", "expr", "s1.raw_dc_vpgfb"), u.measurements)
        self.assertIn(("raw_m_dc_bias_delta_mv", "expr", "(s1.dc_vpg - s1.raw_dc_vpgfb)*1e3"),
                      u.steps[1][2])

    def test_a_two_solve_deck_with_meas_cards_runs_through_the_fake_klt_and_parses(self):
        u = self.unit(template=self.TWO_SOLVE_MEAS_DECK)
        (out,) = klt_batch.run_units([u], self.cfg())
        self.assertTrue(out.ok, out.message)
        self.assertEqual(
            runner.parse_measurements(out.text()),
            {"vptat_dc_v": 0.125, "dc_bias_delta_mv": 0.125, "dc_loopgain_db": 0.125,
             "fc0db_mhz": 0.125, "phase_margin_deg": 0.125},
        )
        req = json.loads((self.state / "req-0.json").read_text())
        self.assertEqual([s["name"] for s in req["analysis_steps"]], ["s1", "s2"])
        self.assertNoLocalNgspice()

    def test_a_meas_card_rides_only_a_solve_of_its_own_kind(self):
        """klt refuses a step card whose `.meas` type differs from the step's
        analysis; the harness refuses it before anything is staged."""
        deck = self.two_solve_meas()
        deck = deck.replace("let dc_vptat = v(ptat)\n",
                            "meas ac misplaced find v(xdut.pg)\nlet dc_vptat = v(ptat)\n")
        with self.assertRaises(klt_batch.BatchIncompatible) as caught:
            self.translated(deck)
        self.assertIn("`.meas ac` card `misplaced` follows the `op` solve", str(caught.exception))
        self.assertEqual(self.calls(), [])

    def test_a_later_solve_may_not_read_an_earlier_solves_vector_by_bare_name(self):
        """ngspice resolves a bare name in the current plot alone: after a
        further solve the local deck fails (`RHS "<name>" invalid`) or prints
        nothing. Inlining the earlier `let` would instead re-evaluate its
        expression in the later solve's plot and report a wrong value."""
        card = "meas ac phase_at_fc0db find loopphase_deg when loopgain_db=0 cross=1"
        cases = {
            "let reads a helper": (
                {"op1.dc_vptat": "dc_vptat"},
                "`let m_vptat_dc_v` reads dc_vptat from an earlier solve by bare name"),
            "card reads a helper": (
                {card: card.replace("when loopgain_db=0", "when dc_vpg=0")},
                "`meas phase_at_fc0db` reads dc_vpg from an earlier solve by bare name"),
            "let reads a meas result": (
                {"let m_fc0db_mhz = fc0db/1e6": "ac dec 30 1 1g\nlet m_fc0db_mhz = fc0db/1e6"},
                "`let m_fc0db_mhz` reads fc0db from an earlier solve by bare name"),
        }
        for label, (edits, message) in cases.items():
            with self.subTest(label):
                with self.assertRaises(klt_batch.BatchIncompatible) as caught:
                    self.translated(self.two_solve_meas(**edits))
                self.assertIn(message, str(caught.exception))
        # a `print` after a further solve: its vector is in the earlier plot
        deck = self.two_solve_meas()
        deck = deck.replace("print m_vptat_dc_v", "ac dec 30 1 1g\nprint m_vptat_dc_v")
        with self.assertRaises(klt_batch.BatchIncompatible) as caught:
            self.translated(deck)
        self.assertIn("`print m_vptat_dc_v` is not in the solve that defined it",
                      str(caught.exception))
        self.assertEqual(self.calls(), [])

    def test_a_vector_defined_in_two_solves_is_refused(self):
        """Two steps would bind the same name, so a plot-qualified read of it
        (`op1.dc_vptat`, `ac1.dc_vptat`) names either."""
        for extra in ("let dc_vptat = v(pg_fb)", "meas ac dc_vptat find v(xdut.pg)"):
            with self.subTest(extra):
                deck = self.two_solve_meas()
                deck = deck.replace("let loopgain_db = vdb(xdut.pg) - vdb(pg_fb)",
                                    extra + "\nlet loopgain_db = vdb(xdut.pg) - vdb(pg_fb)")
                with self.assertRaises(klt_batch.BatchIncompatible) as caught:
                    self.translated(deck)
                self.assertIn("`dc_vptat` is defined more than once",
                              str(caught.exception))
        self.assertEqual(self.calls(), [])

    def test_a_file_scope_meas_card_still_has_no_solve_to_ride(self):
        deck = self.two_solve_meas()
        deck = deck.replace(".control\n", ".meas ac vpg_op find v(xdut.pg)\n.control\n")
        with self.assertRaises(klt_batch.BatchIncompatible) as caught:
            self.translated(deck)
        self.assertIn("file-scope `.meas` card `vpg_op` cannot be exported with analysis_steps",
                      str(caught.exception))

    # The shape every `run_corners.py` testbench whose `measure` block derives
    # a quantity from a `.meas` result composes (#761): one solve, control-mode
    # `meas` lines, then `let`s that read those results.
    MEAS_DERIVED_DECK = textwrap.dedent(
        """\
        * one solve, `meas` results read back by `let`s
        .param vdd_val=3.3
        .include "{design}"
        .lib "{lib}" tt
        .temp 27.0
        .control
        set numdgt=10
        set noaskquit
        tran 10u 20m
        meas tran iasrt1 avg i(vd1) from=0.5m to=0.95m
        let rst_r = v(resetn)/(v(vdd)+0.001)
        meas tran rst_min min rst_r from=1m to=2m
        meas tran trel1 when v(resetn)=1.0 rise=1 td=1.002m
        let m_iq_na = iasrt1*1e9
        let m_pulse_ms = (trel1-1.001e-3)*1e3
        let m_ratio = rst_min
        let m_vdd = v(vdd)[0]
        print m_iq_na
        print m_pulse_ms
        print m_ratio
        print m_vdd
        .endc
        .end
        """
    )

    def test_lets_reading_meas_results_become_a_one_step_request(self):
        """A scalar request cannot carry this deck: klt runs a file-scope
        `.meas` only after the whole `.control` block, so its result is not a
        vector any `expr` let can read (on the fleet every such `let` failed
        with `RHS "<name>" invalid` while the card printed a value)."""
        u = self.unit(template=self.MEAS_DERIVED_DECK)
        self.assertEqual(len(u.steps), 1)
        name, analysis, step_meas = u.steps[0]
        self.assertEqual((name, analysis), ("s1", ("tran", "10u 20m")))
        # the control block's own order, line for line: a card, the helper
        # `let` the next card reads, then that card
        self.assertEqual(step_meas, (
            ("iasrt1", "spice", ".meas tran iasrt1 avg i(vd1) from=0.5m to=0.95m"),
            ("rst_r", "intermediate", "v(resetn)/(v(vdd)+0.001)"),
            # control mode reads `par(...)` as a vector name, so the card keeps
            # the text the deck wrote and reads the intermediate by its name
            ("rst_min", "spice", ".meas tran rst_min min rst_r from=1m to=2m"),
            ("trel1", "spice", ".meas tran trel1 when v(resetn)=1.0 rise=1 td=1.002m"),
            ("raw_m_iq_na", "expr", "iasrt1*1e9"),
            ("raw_m_pulse_ms", "expr", "(trel1-1.001e-3)*1e3"),
            ("raw_m_ratio", "expr", "rst_min"),
            ("raw_m_vdd", "expr", "v(vdd)[0]"),
        ))
        # the deck's own print names come back as klt-derived measurements
        self.assertEqual(u.measurements, (
            ("m_iq_na", "expr", "s1.raw_m_iq_na"),
            ("m_pulse_ms", "expr", "s1.raw_m_pulse_ms"),
            ("m_ratio", "expr", "s1.raw_m_ratio"),
            ("m_vdd", "expr", "s1.raw_m_vdd"),
        ))
        req = klt_batch._build_request([u], self.pdk, self.cfg())
        self.assertNotIn("analysis", req)
        self.assertEqual([m["name"] for m in req["measurements"]],
                         ["m_iq_na", "m_pulse_ms", "m_ratio", "m_vdd"])
        self.assertEqual([m["expr"] for m in req["measurements"]],
                         ["s1.raw_m_iq_na", "s1.raw_m_pulse_ms", "s1.raw_m_ratio", "s1.raw_m_vdd"])
        (step,) = req["analysis_steps"]
        self.assertEqual(step["analysis"], {"kind": "tran", "args": "10u 20m"})
        self.assertEqual(step["measurements"], [
            {"name": "iasrt1", "spice": ".meas tran iasrt1 avg i(vd1) from=0.5m to=0.95m"},
            {"name": "rst_r", "expr": "v(resetn)/(v(vdd)+0.001)", "intermediate": True},
            {"name": "rst_min", "spice": ".meas tran rst_min min rst_r from=1m to=2m"},
            {"name": "trel1", "spice": ".meas tran trel1 when v(resetn)=1.0 rise=1 td=1.002m"},
            {"name": "raw_m_iq_na", "expr": "iasrt1*1e9"},
            {"name": "raw_m_pulse_ms", "expr": "(trel1-1.001e-3)*1e3"},
            {"name": "raw_m_ratio", "expr": "rst_min"},
            {"name": "raw_m_vdd", "expr": "v(vdd)[0]"},
        ])

    def test_ratified_limits_ride_the_derived_name_of_a_meas_derived_deck(self):
        u = self.unit(
            template=self.MEAS_DERIVED_DECK,
            specs=(klt_batch.MeasurementSpec("m_pulse_ms", 1.0, None, "por-reset-pulse"),),
        )
        (entry,) = [m for m in klt_batch._build_request([u], self.pdk, self.cfg())["measurements"]
                    if m["name"] == "m_pulse_ms"]
        self.assertEqual(entry["limits"], {"min": 1.0})
        self.assertEqual(entry["spec_row"], "por-reset-pulse")

    def test_a_meas_derived_deck_runs_through_the_fake_klt_and_parses(self):
        u = self.unit(template=self.MEAS_DERIVED_DECK)
        (out,) = klt_batch.run_units([u], self.cfg())
        self.assertTrue(out.ok, out.message)
        self.assertEqual(set(out.values), {"m_iq_na", "m_pulse_ms", "m_ratio", "m_vdd"})
        self.assertEqual(
            runner.parse_measurements(out.text()),
            {"iq_na": 0.125, "pulse_ms": 0.125, "ratio": 0.125, "vdd": 0.125},
        )
        req = json.loads((self.state / "req-0.json").read_text())
        self.assertIn("analysis_steps", req)
        self.assertNotIn("analysis", req)
        self.assertNoLocalNgspice()

    def test_a_let_that_does_not_read_a_meas_result_keeps_the_scalar_request(self):
        deck = self.deck(self.MEAS_DERIVED_DECK).replace(
            "let m_iq_na = iasrt1*1e9", "let m_iq_na = 2.0*1e9"
        ).replace("let m_pulse_ms = (trel1-1.001e-3)*1e3", "let m_pulse_ms = 3.0*1e3"
        ).replace("let m_ratio = rst_min", "let m_ratio = 4.0"
        ).replace("let m_vdd = v(vdd)[0]", "let m_vdd = v(vdd)[0]")
        u = klt_batch.translate_deck(
            deck, key="x", log_path=self.root / "x.log", pdk=self.pdk, deck_dir=self.control / "decks",
        )
        self.assertEqual(u.steps, ())
        self.assertEqual(u.measurements, (
            ("iasrt1", "spice", ".meas tran iasrt1 avg i(vd1) from=0.5m to=0.95m"),
            ("rst_min", "spice",
             ".meas tran rst_min min par('v(resetn)/(v(vdd)+0.001)') from=1m to=2m"),
            ("trel1", "spice", ".meas tran trel1 when v(resetn)=1.0 rise=1 td=1.002m"),
            ("m_iq_na", "expr", "2.0*1e9"),
            ("m_pulse_ms", "expr", "3.0*1e3"),
            ("m_ratio", "expr", "4.0"),
            ("m_vdd", "expr", "v(vdd)[0]"),
        ))

    def test_a_meas_name_is_recognized_only_as_a_whole_identifier(self):
        deck = self.deck(self.MEAS_DERIVED_DECK)
        # `trel10` is not `trel1`: with the other `let`s not reading a card
        # either, the deck stays a scalar request.
        no_read = (deck.replace("let m_pulse_ms = (trel1-1.001e-3)*1e3",
                                "let m_pulse_ms = (trel10-1.001e-3)*1e3")
                       .replace("let m_iq_na = iasrt1*1e9", "let m_iq_na = 1.0*1e9")
                       .replace("let m_ratio = rst_min", "let m_ratio = 1.0"))
        u = klt_batch.translate_deck(
            no_read, key="x", log_path=self.root / "x.log", pdk=self.pdk,
            deck_dir=self.control / "decks",
        )
        self.assertEqual(u.steps, ())
        self.assertIn(("m_pulse_ms", "expr", "(trel10-1.001e-3)*1e3"), u.measurements)
        # `v(trel1)` reads the vector `trel1`, which is the `meas` result
        reads_node = no_read.replace("let m_vdd = v(vdd)[0]", "let m_vdd = v(trel1)[0]")
        u = klt_batch.translate_deck(
            reads_node, key="x", log_path=self.root / "x.log", pdk=self.pdk,
            deck_dir=self.control / "decks",
        )
        self.assertEqual([s[0] for s in u.steps], ["s1"])
        self.assertIn(("raw_m_vdd", "expr", "v(trel1)[0]"), u.steps[0][2])

    def test_a_let_reading_a_meas_result_before_that_meas_runs_is_refused(self):
        card = "meas tran trel1 when v(resetn)=1.0 rise=1 td=1.002m\n"
        deck = self.deck(self.MEAS_DERIVED_DECK).replace(card, "").replace(
            ".endc\n", card + ".endc\n"
        )
        self.assertEqual(deck.count(card), 1)                      # the card moved, not copied
        self.assertGreater(deck.index(card), deck.index("let m_pulse_ms"))
        for reference in ("trel1", "TREL1"):
            with self.subTest(reference=reference), self.assertRaises(klt_batch.BatchIncompatible) as caught:
                klt_batch.translate_deck(
                    deck.replace("(trel1-", f"({reference}-"), key="x", log_path=self.root / "x.log",
                    pdk=self.pdk, deck_dir=self.control / "decks",
                )
            self.assertIn("reads `meas` result(s) trel1 before that `meas` runs", str(caught.exception))

    def test_single_analysis_request_is_unchanged(self):
        u = self.unit()
        self.assertEqual(u.steps, ())
        req = klt_batch._build_request([u], self.pdk, self.cfg())
        self.assertEqual(req["analysis"], {"kind": "tran", "args": "2e-05 0.03"})
        self.assertNotIn("analysis_steps", req)

    def test_second_file_scope_analysis_is_still_refused(self):
        deck = self.deck(FILE_SCOPE_DECK).replace(".end\n", ".op\n.end\n")
        with self.assertRaises(klt_batch.BatchIncompatible):
            klt_batch.translate_deck(deck, key="x", log_path=self.root / "x.log",
                                     pdk=self.pdk, deck_dir=self.control / "decks")

    def test_file_scope_deck(self):
        u = self.unit(template=FILE_SCOPE_DECK)
        # klt runs the analysis as a control command, where .param braces are
        # not expanded (a live fleet run aborted on `tran 2e-06 {stop_s}`), so
        # the deck's own literal is substituted, unrounded
        self.assertEqual(u.analysis, ("tran", "2e-06 0.0026200999999999998"))
        self.assertIn(".param stop_s=0.0026200999999999998", u.body)
        self.assertEqual([m[0] for m in u.measurements], ["t_trip", "pgdg_end"])
        self.assertTrue(all(m[1] == "spice" for m in u.measurements))

    def test_compose_deck_result_translates_with_expr_measurements(self):
        (self.root / "tb").mkdir()
        (self.root / "tb" / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (self.root / "tb" / "tb.json").write_text(json.dumps({
            "name": "x", "netlist": "x.spice", "measure": {"vout": "v(out)", "iq": "-i(v1)"},
            "params": {"cload": "1p"}, "options": ["reltol=1e-5"], "analyses": ["op"],
        }))
        tb = testbench.load(self.root / "tb")
        point = corners.build_grid(corners.resolve_corners(["ss"]), (125,), [3.63])[0]
        u = klt_batch.translate_deck(
            runner.compose_deck(tb, self.pdk, point), key=point.corner_id,
            log_path=self.root / "o.log", pdk=self.pdk, deck_dir=self.root,
            lift_params=("vdd_val",),
        )
        self.assertEqual(u.analysis, ("op", ""))
        self.assertEqual(u.measurements, (("m_vout", "expr", "v(out)"), ("m_iq", "expr", "-i(v1)")))
        self.assertEqual(u.lifted, (("vdd_val", 3.63),))
        self.assertEqual(u.process, tuple(point.corner.sections))
        self.assertNotIn("vdd_val=3.63", u.body)
        self.assertIn(".param vdd_nom=3.3", u.body)
        self.assertIn(".param cload=1p", u.body)
        self.assertIn(".options reltol=1e-5", u.body)

    def test_unsupported_constructs_fail_before_submission(self):
        cases = {
            "write": CONTROL_DECK.replace(".endc", "write out.raw\n.endc"),
            "two analyses": CONTROL_DECK.replace("tran 2e-05 0.03", "tran 2e-05 0.03\nop"),
            "no analysis": CONTROL_DECK.replace("tran 2e-05 0.03\n", ""),
            "no temp": CONTROL_DECK.replace(".temp -40.0\n", ""),
            "foreign lib": CONTROL_DECK.replace('.lib "{lib}" ss', '.lib "/elsewhere/m.lib" ss'),
            "meas op": CONTROL_DECK.replace("meas tran vdd_pre", "meas op vdd_pre"),
            "no measurements": FILE_SCOPE_DECK.replace(".meas", "*meas"),
            "dup measurement": CONTROL_DECK.replace("t_praw", "vdd_pre"),
            "unclosed control": CONTROL_DECK.replace(".endc\n", ""),
            "print of non-let": CONTROL_DECK.replace(".endc", "print nothing\n.endc"),
            "unknown analysis param": FILE_SCOPE_DECK.replace("{{stop_s}}", "{{nope}}"),
            "analysis expression": FILE_SCOPE_DECK.replace("{{stop_s}}", "{{stop_s*2}}"),
            "non-numeric analysis param": FILE_SCOPE_DECK.replace(
                ".param stop_s=0.0026200999999999998", ".param stop_s={{t0+1m}}"),
            # the per-supply window branch por-brownout-slew used to carry (#766)
            "control if": CONTROL_DECK.replace(
                ".endc",
                "if vdd_pre > 3.465\nmeas tran vsg_hi min vsg from=0.02 to=0.03\nelse\nend\n.endc"),
        }
        for label, template in cases.items():
            with self.subTest(label):
                with self.assertRaises(klt_batch.BatchIncompatible):
                    self.unit(template=template)
        self.assertEqual(self.calls(), [])

    def test_lifted_param_in_analysis_is_rejected(self):
        with self.assertRaises(klt_batch.BatchIncompatible) as cm:
            self.unit(template=FILE_SCOPE_DECK.replace("{{stop_s}}", "{{vdd_val}}"),
                      lift_params=("vdd_val",))
        self.assertIn("lifted", str(cm.exception))

    def test_unresolved_include_is_rejected(self):
        with self.assertRaises(klt_batch.BatchIncompatible) as cm:
            self.unit(template=CONTROL_DECK.replace("../frag.spice", "../missing.spice"))
        self.assertIn("missing.spice", str(cm.exception))
        with self.assertRaises(klt_batch.BatchIncompatible):
            self.unit(template=CONTROL_DECK.replace("../frag.spice", "/nonexistent/abs.spice"))

    def test_env_var_include_and_pdk_tree_include_are_rejected(self):
        with self.assertRaises(klt_batch.BatchIncompatible):
            self.unit(template=CONTROL_DECK.replace("../frag.spice", "$PDK_ROOT/x.spice"))
        with self.assertRaises(klt_batch.BatchIncompatible):
            self.unit(template=CONTROL_DECK.replace("../frag.spice", str(self.pdk.model_lib)))


class RequestTests(BatchTestCase):
    def test_request_shape_staging_and_forced_backend(self):
        u = self.unit(extra_init=klt_batch.compat_init_lines())
        (out,) = klt_batch.run_units([u], self.cfg(), tolerate_absent=True)
        self.assertTrue(out.ok, out.message)
        req = json.loads((self.state / "req-0.json").read_text())
        self.assertEqual(req["backend"], "batch")
        self.assertEqual(req["engine"], "ngspice")
        self.assertEqual(req["analysis"], {"kind": "tran", "args": "2e-05 0.03"})
        self.assertEqual(req["corners"]["temperature_c"], [-40.0])
        self.assertEqual(req["corners"]["process"],
                         [{"name": "ss+res_ss", "sections": ["ss", "res_ss"]}])
        self.assertEqual(req["models"]["pdk"], "gf180mcuD")
        self.assertEqual(req["models"]["lib"], "libs.tech/ngspice/sm141064.ngspice")
        self.assertTrue(req["options"]["keep_artifacts"])
        init = req["options"]["ngspice_init"]
        self.assertIn("set num_threads=1", init)
        self.assertIn("set numdgt=8", init)
        self.assertTrue(all(not ln.startswith("*") for ln in init))
        self.assertEqual([m["name"] for m in req["measurements"]], ["vdd_pre", "t_praw", "vsg_min"])
        argv = self.calls()[0]
        self.assertEqual(argv[0], "sim")
        self.assertEqual(argv[argv.index("--backend") + 1], "batch")
        # relative include closure, resolvable from the staged body's directory
        body = (self.state / "body-0.spice").read_text()
        inc = [ln for ln in body.splitlines() if ln.startswith(".include")]
        self.assertEqual(len(inc), 1)
        rel = inc[0].split('"')[1]
        self.assertFalse(os.path.isabs(rel))
        self.assertTrue((self.root / "stage" / "d1" / rel).resolve().samefile(self.control / "frag.spice"))
        self.assertNoLocalNgspice()

    def sparse_units(self, points):
        """One unit per ``(section, vdd)`` point, all sharing a body."""
        units = []
        for section, vdd in points:
            u = klt_batch.translate_deck(
                self.deck(CONTROL_DECK).replace(".lib \"%s\" ss" % self.pdk.model_lib, "")
                .replace(".lib \"%s\" res_ss" % self.pdk.model_lib, "")
                .replace(".param vdd_val=3.3", f".param vdd_val={vdd}")
                + f'\n.lib "{self.pdk.model_lib}" {section}\n',
                key=f"{section}_{vdd}", log_path=self.control / "logs" / f"{section}_{vdd}.log",
                pdk=self.pdk, deck_dir=self.control / "decks", lift_params=("vdd_val",),
            )
            units.append(u)
        return units

    def test_points_sharing_a_body_become_one_matrix_request_with_sparse_excludes(self):
        units = self.sparse_units((("ss", 2.97), ("ss", 3.63), ("ff", 2.97)))
        outs = klt_batch.run_units(units, self.cfg(), tolerate_absent=True)
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        self.assertEqual(len(self.calls()), 1)
        req = json.loads((self.state / "req-0.json").read_text())
        self.assertEqual(req["corners"]["params"], {"vdd_val": [2.97, 3.63]})
        self.assertNotIn("supply_v", req["corners"])
        self.assertEqual(req["exclude"], [{"process": "ff", "params": {"vdd_val": 3.63}}])
        self.assertEqual([o.unit.key for o in outs], ["ss_2.97", "ss_3.63", "ff_2.97"])

    def test_a_nearly_equal_row_folds_into_the_first_seen_axis_point(self):
        """`ff` asks for a supply within `_same` of the one `ss` asked for
        first. The axis carries the first-seen value once, each process keeps
        the cell it asked for, and the only cell excluded is the one nobody
        asked for."""
        near = 3.30 + 1e-10
        self.assertNotEqual(near, 3.30)
        units = self.sparse_units((("ss", 3.30), ("ss", 3.63), ("ff", near)))
        self.assertEqual([u.lifted for u in units],
                         [(("vdd_val", 3.30),), (("vdd_val", 3.63),), (("vdd_val", near),)])
        outs = klt_batch.run_units(units, self.cfg(), tolerate_absent=True)
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        self.assertEqual(len(self.calls()), 1)
        req = json.loads((self.state / "req-0.json").read_text())
        self.assertEqual(req["corners"]["process"], [{"name": "ss", "sections": ["ss"]},
                                                     {"name": "ff", "sections": ["ff"]}])
        self.assertEqual(req["corners"]["params"], {"vdd_val": [3.30, 3.63]})
        self.assertEqual(req["exclude"], [{"process": "ff", "params": {"vdd_val": 3.63}}])
        self.assertEqual([o.unit.key for o in outs], [u.key for u in units])

        # First-seen, not sorted or canonical: with `ff` first, its value is
        # the axis point and `ss` at 3.30 is the row that folds into it.
        req = klt_batch._build_request([units[2], units[1], units[0]], self.pdk, self.cfg())
        self.assertEqual([p["name"] for p in req["corners"]["process"]], ["ff", "ss"])
        self.assertEqual(req["corners"]["params"], {"vdd_val": [near, 3.63]})
        self.assertEqual(req["exclude"], [{"process": "ff", "params": {"vdd_val": 3.63}}])

    def test_lifted_param_rides_the_params_axis_with_a_declaration_kept(self):
        """#464: klt's `supply_v` axis is an `alter` of a voltage *source*, so a
        `.param` name on it addresses nothing and the request is refused. The
        value must ride `corners.params` instead, and the body must keep a
        top-level declaration for `alterparam` to rewrite."""
        u = self.unit("s", lift_params=("vdd_val",))
        self.assertEqual(u.lifted, (("vdd_val", 3.3),))
        decls = [ln for ln in u.body.splitlines() if ln.startswith(".param vdd_val")]
        self.assertEqual(decls, [f".param vdd_val={klt_batch._LIFTED_DEFAULT}"])
        self.assertNotIn(".param vdd_val=3.3", u.body)
        outs = klt_batch.run_units([u], self.cfg(), tolerate_absent=True)
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        req = json.loads((self.state / "req-0.json").read_text())
        self.assertEqual(req["corners"]["params"], {"vdd_val": [3.3]})
        self.assertNotIn("supply_v", req["corners"])

    def test_lifted_declaration_is_constant_so_points_still_share_one_request(self):
        """The kept declaration must not carry the unit's own value: bodies
        would then differ and every supply point would cost its own request."""
        units = [self.unit(f"s{v}", lift_params=("vdd_val",),
                           template=CONTROL_DECK.replace(".param vdd_val=3.3", f".param vdd_val={v}"))
                 for v in (2.97, 3.3, 3.63)]
        self.assertEqual(len({u.body for u in units}), 1)
        outs = klt_batch.run_units(units, self.cfg(), tolerate_absent=True)
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        self.assertEqual(len(self.calls()), 1)
        req = json.loads((self.state / "req-0.json").read_text())
        self.assertEqual(req["corners"]["params"], {"vdd_val": [2.97, 3.3, 3.63]})
        self.assertEqual([o.unit.key for o in outs], ["s2.97", "s3.3", "s3.63"])

    def test_no_lifted_params_builds_an_unchanged_axis_set(self):
        """`lift_params=()` (sim/pex/build_requests.py) keeps the old shape:
        no parameter axis, no declaration rewritten."""
        u = self.unit("s")
        self.assertEqual(u.lifted, ())
        self.assertIn(".param vdd_val=3.3", u.body)
        outs = klt_batch.run_units([u], self.cfg(), tolerate_absent=True)
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        req = json.loads((self.state / "req-0.json").read_text())
        self.assertNotIn("params", req["corners"])
        self.assertNotIn("supply_v", req["corners"])

    def test_request_does_not_pin_models_pdk_root(self):
        """#464: klt refuses a `models.pdk_root` that is a directory on the
        submitting host (`models_pdk_root_host_path`), because the field is
        forwarded to the fleet runner verbatim. It is refused at submit time,
        which `--dry-run` never reaches, so the guard has to live here."""
        klt_batch.run_units([self.unit("s", lift_params=("vdd_val",))], self.cfg(),
                            tolerate_absent=True)
        req = json.loads((self.state / "req-0.json").read_text())
        self.assertEqual(req["models"]["pdk"], self.pdk.variant)
        self.assertNotIn("pdk_root", req["models"])

    def test_distinct_decks_are_distinct_requests(self):
        units = [self.unit("a"), self.unit("b", template=CONTROL_DECK.replace("0.02", "0.03", 1))]
        outs = klt_batch.run_units(units, self.cfg(), tolerate_absent=True, jobs=2)
        self.assertEqual([o.unit.key for o in outs], ["a", "b"])
        self.assertTrue(all(o.ok for o in outs))
        self.assertEqual(len(self.calls()), 2)

    def test_duplicate_keys_are_refused_before_any_submission(self):
        with self.assertRaises(klt_batch.BatchIncompatible):
            klt_batch.run_units([self.unit("a"), self.unit("a")], self.cfg(), tolerate_absent=True)
        self.assertEqual(self.calls(), [])


class ArtifactTests(BatchTestCase):
    def test_log_is_copied_byte_for_byte_to_the_expected_name(self):
        u = self.unit("na-x-1mvus-3.30v")
        (out,) = klt_batch.run_units([u], self.cfg(), tolerate_absent=True)
        src = next((self.root / "stage").rglob("run.log"))
        dest = self.control / "logs" / "na-x-1mvus-3.30v.log"
        self.assertEqual(dest.read_bytes(), src.read_bytes())
        self.assertIn(b"\xb5", dest.read_bytes())
        self.assertEqual(out.log_path, dest)

    def test_run_deck_raw_returns_the_copied_log_and_parses_with_existing_parser(self):
        text = runner.run_deck_raw("na-a", self.deck(), self.control, backend="batch", batch=self.cfg())
        self.assertEqual(text, (self.control / "logs" / "na-a.log").read_text(errors="replace"))
        meas = runner.parse_bare_measurements(text)
        self.assertEqual(meas["vdd_pre"], 0.125)
        self.assertEqual(meas["vsg_min"], 0.125)
        self.assertTrue((self.control / "decks" / "na-a.spice").is_file())   # deck provenance kept
        self.assertNoLocalNgspice()

    def test_run_deck_batch_matches_local_parse_semantics(self):
        local_out = "banner\nvdd_pre = 1.2500000000e-01\nt_praw = 1.2500000000e-01\nvsg_min = 1.2500000000e-01\n"
        with mock.patch.object(runner.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout=local_out, stderr="", returncode=0)
            local = runner.run_deck("na-l", self.deck(), self.control)
        batch = runner.run_deck("na-b", self.deck(), self.control, backend="batch", batch=self.cfg())
        self.assertEqual(local, batch)


class TraceTests(BatchTestCase):
    """A ``wrdata`` deck on the batch backend (#721). ``klt sim`` owns the one
    ``.control`` block, so the ``wrdata`` is never *run* on the fleet: the deck
    is translated into a request that keeps exactly the probed vectors in the
    corner rawfile, and the trace is recovered from that rawfile on return --
    under the name the deck wrote, in ``wrdata``'s own text format."""

    VECTORS = ("v(vdd)", "v(xdut.por_raw)", "v(resetn)")
    WRDATA = "wrdata trace.csv v(vdd) v(xdut.por_raw) v(resetn)"
    ROWS = [(0.0, 0.25, 0.5, 0.75), (1e-3, 0.5, 1.0, 1.5), (2e-3, 0.75, 1.5, 2.25)]

    def trace_unit(self, key="tt_27c_2.97v", template=TRACE_DECK, **kw):
        return self.unit(key, template=template, **kw)

    def test_wrdata_deck_becomes_a_trace_unit(self):
        u = self.trace_unit()
        self.assertEqual(u.trace, klt_batch.TraceSpec(
            path=self.control / "decks" / "trace.csv", vectors=self.VECTORS, numdgt=10))
        self.assertEqual(u.measurements, ())
        self.assertEqual(u.analysis, ("tran", "1u 0.0001"))
        self.assertIn("set numdgt=10", u.init)
        self.assertNotIn("wrdata", u.body)
        self.assertNotIn("run", u.body)

    def test_wrdata_precision_is_ngspice_default_then_spiceinit_then_deck(self):
        no_set = TRACE_DECK.replace("set numdgt=10\n", "")
        self.assertEqual(self.trace_unit(template=no_set).trace.numdgt, 8)
        self.assertEqual(self.trace_unit(template=no_set, extra_init=("set numdgt=7",)).trace.numdgt, 7)
        self.assertEqual(self.trace_unit(extra_init=("set numdgt=7",)).trace.numdgt, 10)

    def test_wrdata_shapes_the_fleet_cannot_return_are_refused_before_submission(self):
        cases = {
            "no vectors": "wrdata trace.csv",
            "derived expression": "wrdata trace.csv v(vdd)-v(resetn)",
            "subdirectory": "wrdata sub/trace.csv v(resetn)",
            "parent directory": "wrdata ../trace.csv v(resetn)",
            "bare node": "wrdata trace.csv resetn",
            "absolute path": "wrdata /tmp/trace.csv v(resetn)",
            "two traces": "wrdata trace.csv v(resetn)\nwrdata other.csv v(vdd)",
        }
        for label, line in cases.items():
            with self.subTest(label):
                with self.assertRaises(klt_batch.BatchIncompatible):
                    self.trace_unit(template=TRACE_DECK.replace(self.WRDATA, line))
        # a second solve: klt refuses `options.waveforms` for analysis_steps
        with self.assertRaises(klt_batch.BatchIncompatible):
            self.trace_unit(template=TRACE_DECK.replace("run\n", "op\nrun\n"))
        self.assertEqual(self.calls(), [])

    def test_other_control_commands_beside_run_and_wrdata_are_still_refused(self):
        for line in ("write out.raw", "alter r1 = 2k", "wrdata", "run v(x)"):
            with self.subTest(line):
                with self.assertRaises(klt_batch.BatchIncompatible):
                    self.trace_unit(template=TRACE_DECK.replace("run\n", line + "\n"))
        self.assertEqual(self.calls(), [])

    def test_trace_request_asks_klt_for_the_probed_vectors_only(self):
        req = klt_batch._build_request([self.trace_unit()], self.pdk, self.cfg())
        self.assertEqual(req["measurements"], [])
        self.assertTrue(req["options"]["keep_artifacts"])
        self.assertTrue(req["options"]["waveforms"])
        self.assertEqual(req["options"]["save_vectors"], list(self.VECTORS))
        # a measurement deck's request is unchanged: no waveform, no save list
        plain = klt_batch._build_request([self.unit()], self.pdk, self.cfg())
        self.assertNotIn("waveforms", plain["options"])
        self.assertNotIn("save_vectors", plain["options"])

    def test_units_differing_only_in_trace_file_name_share_one_request(self):
        a = self.trace_unit("a")
        b = self.trace_unit("b", template=TRACE_DECK.replace("trace.csv", "b.csv"))
        outs = klt_batch.run_units([a, b], self.cfg())
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        self.assertEqual(len(self.calls()), 1)
        self.assertTrue((self.control / "decks" / "trace.csv").is_file())
        self.assertTrue((self.control / "decks" / "b.csv").is_file())
        (self.state / "calls.jsonl").unlink()
        c = self.trace_unit("c", template=TRACE_DECK.replace("v(resetn)", "v(xdut.xpor.tim)"))
        outs = klt_batch.run_units([a, c], self.cfg())
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        self.assertEqual(len(self.calls()), 2)      # different probes: different save list

    def test_trace_is_returned_under_the_deck_written_name_in_wrdata_format(self):
        (out,) = klt_batch.run_units([self.trace_unit()], self.cfg())
        self.assertTrue(out.ok, out.message)
        text = (self.control / "decks" / "trace.csv").read_text()
        self.assertEqual(runner.parse_wrdata_trace(text, len(self.VECTORS)), self.ROWS)
        # wrdata's own line shape -- " t v0  t v1  t v2 \n" -- at the deck's numdgt
        self.assertEqual(
            text.splitlines()[1],
            " 1.0000000000e-03  5.0000000000e-01  1.0000000000e-03  1.0000000000e+00"
            "  1.0000000000e-03  1.5000000000e+00 ")
        self.assertEqual(out.log_path, self.control / "logs" / "tt_27c_2.97v.log")
        self.assertTrue(out.log_path.is_file())       # the raw log still lands
        self.assertNoLocalNgspice()

    def test_a_corner_without_its_rawfile_is_an_error_and_leaves_no_trace(self):
        stale = self.control / "decks" / "trace.csv"
        stale.write_text("stale\n")
        self.mode("no_raw")
        (out,) = klt_batch.run_units([self.trace_unit()], self.cfg())
        self.assertFalse(out.ok)
        self.assertIn("raw", out.message)
        self.assertFalse(stale.exists())
        self.assertNoLocalNgspice()

    def test_run_deck_trace_on_the_batch_backend(self):
        deck_dir = self.control / "decks"
        output, text, rows = runner.run_deck_trace(
            "t1", self.deck(TRACE_DECK), self.control, deck_dir, "trace.csv", 3,
            backend="batch", batch=self.cfg())
        self.assertEqual(rows, self.ROWS)
        self.assertEqual(text.splitlines()[1], " 1.0000000000e-03  5.0000000000e-01"
                         "  1.0000000000e-03  1.0000000000e+00  1.0000000000e-03  1.5000000000e+00 ")
        self.assertIn("stdout of", output)              # the copied raw log
        self.assertFalse((deck_dir / "trace.csv").exists())   # scratch consumed as locally
        self.assertTrue((deck_dir / "t1.spice").is_file())
        self.assertNoLocalNgspice()

    def test_run_deck_trace_on_the_batch_backend_without_a_rawfile_raises(self):
        self.mode("no_raw")
        with self.assertRaises(klt_batch.BatchError):
            runner.run_deck_trace("t2", self.deck(TRACE_DECK), self.control,
                                  self.control / "decks", "trace.csv", 3,
                                  backend="batch", batch=self.cfg())
        self.assertFalse((self.control / "decks" / "trace.csv").exists())
        self.assertNoLocalNgspice()


def ascii_rawfile(names, points, *, flags="real"):
    """An ngspice ASCII rawfile in the exact layout ``set filetype=ascii`` +
    ``write`` produces (verified against ngspice-47): a ``Variables:`` table
    of ``<idx> <name> <type>`` rows, then ``Values:`` with one value per line,
    each point opened by `` <idx>\\t<value>`` and no blank lines."""
    return (
        "Title: fixture\nPlotname: Transient Analysis\nFlags: " + flags + "\n"
        f"No. Variables: {len(names)}\nNo. Points: {len(points)}\nVariables:\n"
        + "".join(f"\t{i}\t{n}\t{'time' if i == 0 else 'voltage'}\n" for i, n in enumerate(names))
        + "Values:\n"
        + "".join(f" {i}\t" + "\n\t".join("%.15e" % v for v in pt) + "\n" for i, pt in enumerate(points))
    )


class WrdataTextTests(unittest.TestCase):
    """:func:`klt_batch.wrdata_text` -- rawfile columns -> ``wrdata`` rows."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raw = Path(tmp.name) / "waveform.raw"

    def text(self, vectors, numdgt=8):
        return klt_batch.wrdata_text(self.raw, vectors, numdgt)

    def test_columns_follow_the_deck_order_not_the_rawfile_and_match_by_name(self):
        self.raw.write_text(ascii_rawfile(
            ["time", "V(VDD)", "v(xdut.por_raw)", "v(resetn)", "i(v1)"],
            [[0.0, 1.0, 3.25, 2.0, -1e-12], [1e-6, 1.5, 3.5, 2.5, -2e-12]]))
        self.assertEqual(
            self.text(("v(resetn)", "v(vdd)")),
            " 0.00000000e+00  2.00000000e+00  0.00000000e+00  1.00000000e+00 \n"
            " 1.00000000e-06  2.50000000e+00  1.00000000e-06  1.50000000e+00 \n")
        self.assertEqual(
            self.text(("v(vdd)",), 10).splitlines()[1],
            " 1.0000000000e-06  1.5000000000e+00 ")
        self.assertEqual(
            self.text(("i(v1)",)),
            " 0.00000000e+00  -1.00000000e-12 \n 1.00000000e-06  -2.00000000e-12 \n")

    def test_missing_vector_complex_flags_empty_and_malformed_rawfiles_are_errors(self):
        good = ascii_rawfile(["time", "v(a)"], [[0.0, 1.0], [1e-6, 2.0]])
        self.raw.write_text(good)
        with self.assertRaises(klt_batch.BatchResultError) as cm:
            self.text(("v(a)", "v(b)"))
        self.assertIn("v(b)", str(cm.exception))
        cases = {
            "complex": ascii_rawfile(["time", "v(a)"], [[0.0, 1.0], [1e-6, 2.0]], flags="complex"),
            "no points": ascii_rawfile(["time", "v(a)"], []),
            "last value cut": good[: good.rindex("\t")],
            "last point cut": good[: good.rindex(" 1\t")],
            "index marker lost": good.replace("Values:\n 0\t", "Values:\n 7\t", 1),
            "not a rawfile": "Title: fixture\nnothing else\n",
            "variables header lost": good.replace("Variables:\n", "", 1),
            "point count wrong": good.replace("No. Points: 2", "No. Points: 3"),
            "point count absent": good.replace("No. Points: 2\n", ""),
            "no time vector": ascii_rawfile(["scale", "v(a)"], [[0.0, 1.0]]),
        }
        for label, content in cases.items():
            with self.subTest(label):
                self.raw.write_text(content)
                with self.assertRaises(klt_batch.BatchResultError):
                    self.text(("v(a)",))

    def test_a_missing_file_is_an_error(self):
        with self.assertRaises(klt_batch.BatchResultError):
            self.text(("v(a)",))


class TbFixture(BatchTestCase):
    def setUp(self):
        super().setUp()
        (self.root / "tb").mkdir()
        (self.root / "tb" / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (self.root / "tb" / "tb.json").write_text(json.dumps({
            "name": "x", "netlist": "x.spice", "measure": {"vout": "v(out)", "iq": "-i(v1)"},
        }))
        self.tb = testbench.load(self.root / "tb")
        self.points = corners.build_grid(corners.resolve_corners(["tt", "ss"]), (-40, 125), [2.97, 3.63])
        self.log_dir = self.root / "corners" / "rec"


class GridTests(TbFixture):
    def grid(self, **kw):
        seen = []
        res = runner.run_grid(
            self.tb, self.pdk, self.points, self.root / "work", jobs=2, log_dir=self.log_dir,
            on_result=seen.append, backend="batch", batch=self.cfg(**kw),
        )
        return res, seen

    def test_grid_order_statuses_logs_and_one_request_per_temperature(self):
        res, seen = self.grid()
        self.assertEqual([r.point.corner_id for r in res], [p.corner_id for p in self.points])
        self.assertEqual(len(seen), len(self.points))
        self.assertTrue(all(r.status == "ok" for r in res), [r.message for r in res])
        for r in res:
            self.assertEqual(r.log, f"{r.point.corner_id}.log")
            self.assertTrue((self.log_dir / r.log).is_file())
            self.assertEqual(set(r.measurements), {"vout", "iq"})
        self.assertEqual(len(self.calls()), 2)           # -40 C and 125 C
        self.assertTrue(list(self.log_dir.glob("klt-*.request.json")))
        self.assertTrue(list(self.log_dir.glob("klt-*.report.json")))
        self.assertNoLocalNgspice()

    def test_every_failure_mode_is_a_non_ok_point(self):
        for mode in ("refuse", "invalid_json", "empty", "failed_corner", "drop_corner",
                     "dup_corner", "extra_corner", "no_log", "missing_meas", "timeout_corner",
                     "no_remote", "absent_meas"):
            with self.subTest(mode):
                self.mode(mode)
                (self.state / "calls.jsonl").unlink(missing_ok=True)
                if mode == "absent_meas":
                    # t_trip is not one of this bench's measurements -> nothing absent
                    res, _ = self.grid()
                    self.assertTrue(all(r.status == "ok" for r in res))
                    continue
                res, _ = self.grid()
                self.assertEqual(len(res), len(self.points))
                if mode in ("drop_corner", "dup_corner"):
                    # each of the two requests (-40 C, 125 C) loses/duplicates one corner
                    bad = [r for r in res if r.status != "ok"]
                    self.assertEqual(len(bad), 2)
                    self.assertTrue(all(r.message for r in bad))
                else:
                    self.assertTrue(all(r.status != "ok" for r in res), mode)
                    self.assertTrue(all(r.message for r in res), mode)
                self.assertNoLocalNgspice()

    def test_klt_missing_raises_and_never_runs_local(self):
        (self.bin / "klt").unlink()
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}):
            with self.assertRaises(klt_batch.KltMissing):
                self.grid()
        self.assertNoLocalNgspice()

    def test_untranslatable_deck_becomes_an_error_point(self):
        with mock.patch.object(runner, "compose_deck", return_value="* d\n.control\nwrite x\n.endc\n"):
            res, _ = self.grid()
        self.assertTrue(all(r.status == "error" and "klt sim request" in r.message for r in res))
        self.assertEqual(self.calls(), [])

    def test_the_submit_path_attaches_no_limits_even_when_the_manifest_declares_them(self):
        """The ratified bounds ride `--emit-request` only: on the submit path a
        klt-graded `fail` corner is an error outcome whose values are dropped,
        so limits here would record out-of-spec corners as run failures and
        cut them out of a Monte Carlo yield denominator (the #496 review)."""
        (self.root / "tb" / "tb.json").write_text(json.dumps({
            "name": "x", "netlist": "x.spice",
            "measure": {"vout": "v(out)", "iq": "-i(v1)"},
            "checks": {"vout": {"min": 0.05, "max": 0.5,
                                "description": "fixture bound, ratifies no row"}},
        }))
        self.tb = testbench.load(self.root / "tb")
        self.assertEqual(len(runner.batch_measurement_specs(self.tb)), 1)
        res, _ = self.grid()
        self.assertTrue(all(r.status == "ok" for r in res), [r.message for r in res])
        self.assertEqual(len(self.calls()), 2)           # -40 C and 125 C
        for path in self.log_dir.glob("klt-*.request.json"):
            req = json.loads(path.read_text())
            for m in req["measurements"]:
                self.assertNotIn("limits", m, path.name)
                self.assertNotIn("spec_row", m, path.name)

    def test_a_testbench_deriving_its_measurements_from_meas_results_runs(self):
        """The `run_corners.py` shape most of this repo's testbenches have:
        control-mode `meas` lines, then `let`s reading them (#761). On a
        scalar request every such `let` came back without a value and the
        whole grid was an error; as a one-step request the grid is ok and the
        derived values are parsed from the returned log."""
        (self.root / "tb" / "x.spice").write_text("v1 out 0 pwl(0 0 1m 1)\n")
        (self.root / "tb" / "tb.json").write_text(json.dumps({
            "name": "x", "netlist": "x.spice",
            "analyses": ["tran 10u 1m", "meas tran vhalf find v(out) at=0.5m"],
            "measure": {"vhalf_v": "vhalf", "vhalf_mv": "vhalf*1e3"},
        }))
        self.tb = testbench.load(self.root / "tb")
        res, _ = self.grid()
        self.assertTrue(all(r.status == "ok" for r in res), [r.message for r in res])
        for r in res:
            self.assertEqual(r.measurements, {"vhalf_v": 0.125, "vhalf_mv": 0.125})
        paths = sorted(self.log_dir.glob("klt-*.request.json"))
        self.assertEqual(len(paths), 2)                      # -40 C and 125 C
        for path in paths:
            req = json.loads(path.read_text())
            self.assertNotIn("analysis", req)
            (step,) = req["analysis_steps"]
            self.assertEqual(step["name"], "s1")
            self.assertEqual(step["analysis"], {"kind": "tran", "args": "10u 1m"})
            self.assertEqual(step["measurements"], [
                {"name": "vhalf", "spice": ".meas tran vhalf find v(out) at=0.5m"},
                {"name": "raw_m_vhalf_v", "expr": "vhalf"},
                {"name": "raw_m_vhalf_mv", "expr": "vhalf*1e3"},
            ])
            self.assertEqual(req["measurements"], [
                {"name": "m_vhalf_v", "expr": "s1.raw_m_vhalf_v"},
                {"name": "m_vhalf_mv", "expr": "s1.raw_m_vhalf_mv"},
            ])
        self.assertNoLocalNgspice()

    def test_a_two_solve_testbench_with_meas_cards_runs(self):
        """`sim/temp-core-loop-stability`'s `run_corners.py` shape (#768): an
        `op` solve whose `let`s are read plot-qualified after an `ac` solve
        measured with `meas` cards. Before #768 the deck was refused and the
        whole grid was an error point set."""
        (self.root / "tb" / "x.spice").write_text("v1 out 0 dc 1 ac 1\nr1 out 0 1k\n")
        (self.root / "tb" / "tb.json").write_text(json.dumps({
            "name": "x", "netlist": "x.spice",
            "analyses": ["op", "let dc_a = v(out)", "ac dec 10 1 10meg", "let lg = vdb(out)",
                         "meas ac f6 find frequency when lg=-6 cross=1"],
            "measure": {"dc_a_v": "op1.dc_a", "f6_hz": "f6", "lg_db": "lg[0]"},
        }))
        self.tb = testbench.load(self.root / "tb")
        res, _ = self.grid()
        self.assertTrue(all(r.status == "ok" for r in res), [r.message for r in res])
        for r in res:
            self.assertEqual(r.measurements, {"dc_a_v": 0.125, "f6_hz": 0.125, "lg_db": 0.125})
        paths = sorted(self.log_dir.glob("klt-*.request.json"))
        self.assertEqual(len(paths), 2)                      # -40 C and 125 C
        for path in paths:
            req = json.loads(path.read_text())
            self.assertNotIn("analysis", req)
            s1, s2 = req["analysis_steps"]
            self.assertEqual(s1["analysis"], {"kind": "op", "args": ""})
            self.assertEqual(s1["measurements"], [
                {"name": "dc_a", "expr": "v(out)", "intermediate": True}])
            self.assertEqual(s2["analysis"], {"kind": "ac", "args": "dec 10 1 10meg"})
            self.assertEqual(s2["measurements"], [
                {"name": "lg", "expr": "vdb(out)", "intermediate": True},
                {"name": "f6", "spice": ".meas ac f6 find frequency when lg=-6 cross=1"},
                {"name": "raw_m_dc_a_v", "expr": "s1.dc_a"},
                {"name": "raw_m_f6_hz", "expr": "f6"},
                {"name": "raw_m_lg_db", "expr": "(vdb(out))[0]"},
            ])
            self.assertEqual(req["measurements"], [
                {"name": "m_dc_a_v", "expr": "s2.raw_m_dc_a_v"},
                {"name": "m_f6_hz", "expr": "s2.raw_m_f6_hz"},
                {"name": "m_lg_db", "expr": "s2.raw_m_lg_db"},
            ])
        self.assertNoLocalNgspice()

    def test_a_klt_graded_fail_corner_is_an_error_point_whose_values_are_dropped(self):
        """`_judge`'s contract, pinned: any non-`pass` corner status is a run
        error, never an ok -- which is exactly why the submit path must not
        attach limits (a bound miss must not look like a failed simulation)."""
        os.environ["FAKE_KLT_CORNER_PATCH"] = json.dumps({"status": "fail"})
        self.addCleanup(os.environ.pop, "FAKE_KLT_CORNER_PATCH", None)
        res, _ = self.grid()
        self.assertEqual(len(res), len(self.points))
        self.assertTrue(all(r.status == "error" for r in res))
        self.assertTrue(all("klt corner status 'fail'" in (r.message or "") for r in res),
                        [r.message for r in res])
        self.assertTrue(all(not r.measurements for r in res))
        self.assertNoLocalNgspice()

    def test_missing_crossing_preserves_other_readings_on_an_error_point(self):
        self.mode("missing_meas")
        results, _ = self.grid()
        for result in results:
            self.assertEqual(result.status, "error")
            self.assertIs(result.as_dict().get("verified_partial"), True)
            self.assertEqual(len(result.measurements), 1)
            name, value = next(iter(result.measurements.items()))
            self.assertIn(name, self.tb.measure)
            self.assertEqual(value, 0.125)

    def test_engine_failure_cannot_supply_partial_readings(self):
        self.mode("timeout_corner")
        results, _ = self.grid()
        for result in results:
            self.assertEqual(result.status, "error")
            self.assertEqual(result.measurements, {})
            self.assertNotIn("verified_partial", result.as_dict())


class CliTests(TbFixture):
    def _args(self, *extra):
        return cli.build_parser().parse_args(
            [str(self.root / "tb"), "--corners", "tt", "--temps", "27", "--supply-tol", "0",
             "--no-write", "--quiet", *extra]
        )

    def test_batch_cli_run_never_needs_local_ngspice(self):
        os.remove(self.bin / "ngspice")                       # not even installed
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(cli, "WORK_DIR", self.root / "work"):
            code = cli.run(self._args("--backend", "batch"))
        self.assertEqual(code, cli.EXIT_OK)
        sims = [c for c in self.calls() if c[0] == "sim"]
        self.assertTrue(sims)
        self.assertEqual(sims[0][sims[0].index("--backend") + 1], "batch")

    def test_env_selected_batch_failure_is_a_nonzero_exit_not_a_local_run(self):
        self.mode("refuse")
        with mock.patch.dict(os.environ, {klt_batch.ENV_BACKEND: "batch"}), \
                mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(cli, "WORK_DIR", self.root / "work"):
            code = cli.run(self._args())
        self.assertNotEqual(code, cli.EXIT_OK)
        self.assertNoLocalNgspice()

    def test_launch_timeout_reaches_submitted_request_with_capacity_wait(self):
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(cli, "WORK_DIR", self.root / "work"):
            code = cli.run(self._args("--backend", "batch", "--batch-launch-timeout", "1800"))
        self.assertEqual(code, cli.EXIT_OK)
        call, = [c for c in self.calls() if c[0] == "sim"]
        self.assertEqual(json.loads(Path(call[1]).read_text())["batch"], {"launch_timeout_s": 1800})
        self.assertEqual(call[call.index("--wait-for-capacity") + 1], "600")

    def test_invalid_launch_timeout_is_rejected_before_submission(self):
        for value in ("0", "-1", "86401", "inf", "nan"):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                self._args("--backend", "batch", "--batch-launch-timeout", value)
        self.assertEqual(self.calls(), [])

    def test_missing_klt_is_an_environment_error(self):
        (self.bin / "klt").unlink()
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}), \
                mock.patch.object(cliutil, "find_pdk", return_value=self.pdk):
            code = cli.run(self._args("--backend", "batch"))
        self.assertEqual(code, cli.EXIT_ENVIRONMENT)
        self.assertNoLocalNgspice()


class FailureMatrixTests(BatchTestCase):
    def assertFails(self, mode, needle, **cfg_kw):
        self.mode(mode)
        (out,) = klt_batch.run_units([self.unit()], self.cfg(**cfg_kw), tolerate_absent=True)
        self.assertEqual(out.status, "error", mode)
        self.assertIn(needle, out.message, mode)
        self.assertFalse((self.control / "logs" / "d1.log").exists(), "failed unit left a log")
        with self.assertRaises(BatchError):
            runner.run_deck_raw("r", self.deck(), self.control, backend="batch", batch=self.cfg(**cfg_kw))
        self.assertNoLocalNgspice()

    def test_refused_submission(self):
        self.assertFails("refuse", "refused")

    def test_invalid_json(self):
        self.assertFails("invalid_json", "not a JSON report")

    def test_no_output(self):
        self.assertFails("empty", "no JSON report")

    def test_timeout(self):
        # wait_for_capacity_s=0 because the client-side bound now includes it
        # (#467); the default 600 would make this test wait out that window.
        self.assertFails("timeout", "did not finish",
                         poll_timeout_s=1, client_slack_s=0.5, wait_for_capacity_s=0)

    def test_failed_corner(self):
        self.assertFails("failed_corner", "netlist")

    def test_poll_timeout_diagnostic_is_never_tolerated(self):
        self.assertFails("timeout_corner", "batch_poll_timeout")

    def test_missing_corner(self):
        self.assertFails("drop_corner", "no result returned")

    def test_duplicate_corner(self):
        self.assertFails("dup_corner", "expected exactly one")

    def test_unrequested_corner(self):
        self.mode("extra_corner")
        (out,) = klt_batch.run_units([self.unit()], self.cfg(), tolerate_absent=True)
        self.assertEqual(out.status, "error")
        self.assertIn("match no requested unit", out.message)

    def test_missing_log(self):
        self.assertFails("no_log", "no raw log")

    def test_not_executed_on_the_fleet(self):
        self.assertFails("no_remote", "not executed on the")

    def test_aborted_analysis_is_never_an_absent_measurement(self):
        # Observed live: the fleet returned status 'error' with only
        # `measurement` diagnostics for a run whose transient aborted. That
        # must not be read as "every event simply never happened".
        self.assertFails("aborted", "aborted")

    def test_no_measurement_value_at_all_is_an_error_even_when_absence_is_tolerated(self):
        self.assertFails("all_absent", "no requested measurement produced a value")

    def test_runner_client_mismatch_is_rejected_and_halts_the_run(self):
        self.mode("mismatch")
        units = [self.unit("a"), self.unit("b", template=CONTROL_DECK.replace("0.02", "0.03", 1))]
        cfg = self.cfg()
        outs = klt_batch.run_units(units, cfg, tolerate_absent=True)
        self.assertEqual([o.status for o in outs], ["error", "error"])
        self.assertIn("runner_compatibility='mismatch'", outs[0].message)
        self.assertIn("not submitted", outs[1].message)
        self.assertEqual(len(self.calls()), 1)              # the second request never left
        self.assertFalse((self.control / "logs" / "a.log").exists())
        with self.assertRaises(BatchError):                  # same config, later deck
            runner.run_deck_raw("r", self.deck(), self.control, backend="batch", batch=cfg)
        self.assertEqual(len(self.calls()), 1)
        self.assertNoLocalNgspice()

    def test_report_without_a_runner_comparison_is_still_accepted(self):
        self.mode("legacy_remote")
        (out,) = klt_batch.run_units([self.unit()], self.cfg(), tolerate_absent=True)
        self.assertTrue(out.ok, out.message)

    # ---- the PDK the fleet runner actually read (#468) -------------------
    #
    # On batch the models come from the runner's own image, so a report is
    # only accepted when the model library it executed is the one this host
    # resolved -- otherwise the record would name a build the simulation
    # never read.

    def test_runner_pdk_matching_this_host_is_accepted_and_recorded(self):
        cfg = self.cfg()
        (out,) = klt_batch.run_units([self.unit()], cfg, tolerate_absent=True)
        self.assertTrue(out.ok, out.message)
        self.assertEqual(cfg.provenance, [{
            "job_id": "klt-sim-fake",
            "runner_models_lib_sha256": self.local_models_sha,
            "models_lib_sha256": self.local_models_sha,
            "comparison": {"status": "match"},
            "klt_models_lib_comparison": "match",
        }])
        self.assertEqual(klt_batch.batch_provenance(cfg), {
            "backend": "batch",
            "models_lib_sha256": self.local_models_sha,
            "models_lib_comparison": "match",
            "jobs": cfg.provenance,
        })

    def test_runner_pdk_differing_from_this_host_is_rejected_and_halts_the_run(self):
        other = "a" * 64
        os.environ["FAKE_KLT_RUNNER_MODELS_SHA"] = other
        units = [self.unit("a"), self.unit("b", template=CONTROL_DECK.replace("0.02", "0.03", 1))]
        cfg = self.cfg()
        outs = klt_batch.run_units(units, cfg, tolerate_absent=True)
        self.assertEqual([o.status for o in outs], ["error", "error"])
        self.assertIn(other, outs[0].message)                  # both hashes named
        self.assertIn(self.local_models_sha, outs[0].message)
        self.assertIn(str(self.pdk.model_lib), outs[0].message)  # the local path
        self.assertIn("PDK_ROOT", outs[0].message)               # and the fix
        self.assertIn("not submitted", outs[1].message)
        self.assertEqual(len(self.calls()), 1)                 # the second request never left
        self.assertTrue(cfg.halted)
        self.assertEqual(cfg.provenance, [])                   # nothing recorded
        self.assertFalse((self.control / "logs" / "a.log").exists())
        with self.assertRaises(BatchError):                    # same config, later deck
            runner.run_deck_raw("r", self.deck(), self.control, backend="batch", batch=cfg)
        self.assertEqual(len(self.calls()), 1)
        self.assertNoLocalNgspice()

    def test_klt_own_models_lib_mismatch_verdict_is_rejected_the_same_way(self):
        # klt compares the runner against the install *klt* resolved, which
        # need not be the one find_pdk() resolved: its verdict is fatal even
        # when the hash it reports equals ours.
        os.environ["FAKE_KLT_MODELS_COMPARISON"] = json.dumps(
            {"status": "mismatch", "warning": "runner models differ from client"})
        cfg = self.cfg()
        (out,) = klt_batch.run_units([self.unit()], cfg, tolerate_absent=True)
        self.assertEqual(out.status, "error")
        self.assertIn("models_lib_comparison='mismatch'", out.message)
        self.assertIn("runner models differ from client", out.message)
        self.assertTrue(cfg.halted)
        self.assertEqual(cfg.provenance, [])
        self.assertNoLocalNgspice()

    def test_no_usable_runner_hash_is_accepted_as_not_comparable_never_a_match(self):
        for label, sha in (("null", ""), ("not 64-hex", "deadbeef"), ("uppercase junk", "ZZ")):
            with self.subTest(label):
                os.environ["FAKE_KLT_RUNNER_MODELS_SHA"] = sha
                os.environ["FAKE_KLT_MODELS_COMPARISON"] = json.dumps(
                    {"status": "not_comparable", "reason": "runner_hash_unavailable"})
                cfg = self.cfg()
                (out,) = klt_batch.run_units([self.unit()], cfg, tolerate_absent=True)
                self.assertTrue(out.ok, out.message)
                self.assertFalse(cfg.halted)
                (row,) = cfg.provenance
                self.assertIsNone(row["runner_models_lib_sha256"])
                self.assertEqual(row["comparison"],
                                 {"status": "not_comparable", "reason": "runner_hash_unavailable"})
                self.assertEqual(klt_batch.batch_provenance(cfg)["models_lib_comparison"],
                                 "not_comparable")

    def test_an_older_runner_reporting_no_models_fields_at_all_is_accepted(self):
        self.mode("legacy_remote")
        cfg = self.cfg()
        (out,) = klt_batch.run_units([self.unit()], cfg, tolerate_absent=True)
        self.assertTrue(out.ok, out.message)
        (row,) = cfg.provenance
        self.assertIsNone(row["runner_models_lib_sha256"])
        self.assertIsNone(row["klt_models_lib_comparison"])
        self.assertEqual(row["comparison"]["status"], "not_comparable")

    def test_a_model_library_this_host_cannot_read_is_not_comparable_not_a_match(self):
        unit = self.unit()
        self.pdk.model_lib.unlink()
        cfg = self.cfg()
        (out,) = klt_batch.run_units([unit], cfg, tolerate_absent=True)
        self.assertTrue(out.ok, out.message)
        (row,) = cfg.provenance
        self.assertIsNone(row["models_lib_sha256"])
        self.assertEqual(row["comparison"],
                         {"status": "not_comparable", "reason": "client_hash_unavailable"})

    def test_a_multi_job_report_is_gated_and_recorded_per_fleet_member(self):
        self.mode("fleet_members")
        cfg = self.cfg()
        (out,) = klt_batch.run_units([self.unit()], cfg, tolerate_absent=True)
        self.assertTrue(out.ok, out.message)
        self.assertEqual([r["job_id"] for r in cfg.provenance],
                         ["klt-sim-fake-a", "klt-sim-fake-b"])
        self.assertEqual({r["comparison"]["status"] for r in cfg.provenance}, {"match"})
        self.assertEqual(klt_batch.batch_provenance(cfg)["models_lib_comparison"], "match")
        # ... and one differing member condemns the report
        os.environ["FAKE_KLT_RUNNER_MODELS_SHA"] = "b" * 64
        bad = self.cfg()
        (out,) = klt_batch.run_units([self.unit("b")], bad, tolerate_absent=True)
        self.assertEqual(out.status, "error")
        self.assertIn("klt-sim-fake-a", out.message)
        self.assertTrue(bad.halted)
        self.assertEqual(bad.provenance, [])

    def test_batch_provenance_of_a_run_that_accepted_nothing_says_so(self):
        self.mode("refuse")
        cfg = self.cfg()
        (out,) = klt_batch.run_units([self.unit()], cfg, tolerate_absent=True)
        self.assertEqual(out.status, "error")
        self.assertEqual(klt_batch.batch_provenance(cfg)["models_lib_comparison"],
                         "no_accepted_report")

    def test_klt_client_is_selectable(self):
        other = self.bin / "klt-runner-build"
        (self.bin / "klt").rename(other)
        (out,) = klt_batch.run_units([self.unit()], self.cfg(klt=str(other)), tolerate_absent=True)
        self.assertTrue(out.ok, out.message)
        import argparse
        parser = argparse.ArgumentParser()
        klt_batch.add_backend_argument(parser)
        self.assertEqual(parser.parse_args([]).klt, "klt")
        self.assertEqual(parser.parse_args(["--klt", str(other)]).klt, str(other))

    def test_klt_pin_builds_a_uvx_wrapper_without_touching_host_klt(self):
        import argparse
        import subprocess
        parser = argparse.ArgumentParser()
        klt_batch.add_backend_argument(parser)
        args = parser.parse_args(["--klt-pin", "0.5.0"])
        self.assertEqual(args.klt_pin, "0.5.0")
        self.assertNotEqual(args.klt, "klt")
        self.assertIsNone(parser.parse_args([]).klt_pin)
        # the wrapper runs `uvx --from klayout-tools==0.5.0 klt <args>`
        uvx = self.bin / "uvx"
        uvx.write_text("#!/bin/sh\necho \"$*\" > \"$FAKE_KLT_STATE/uvx.txt\"\n")
        uvx.chmod(0o755)
        subprocess.run([args.klt, "sim", "x"], check=True)
        self.assertEqual((self.state / "uvx.txt").read_text().strip(),
                         "--from klayout-tools==0.5.0 klt sim x")
        self.assertEqual(self.calls(), [])                  # host klt never ran
        for bad in ("0.5.0; true", "", "$(x)", "0.5 0"):
            with self.assertRaises(BatchError):
                klt_batch.pinned_klt(bad)

    def test_klt_pin_and_klt_are_mutually_exclusive(self):
        import argparse
        parser = argparse.ArgumentParser()
        klt_batch.add_backend_argument(parser)
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            parser.parse_args(["--klt", "/x/klt", "--klt-pin", "0.5.0"])
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            parser.parse_args(["--klt-pin", "0.5.0", "--klt", "/x/klt"])

    def test_pinned_client_matching_the_runner_is_accepted_and_mismatch_still_refused(self):
        pin = self.bin / "klt-pinned"
        (self.bin / "klt").rename(pin)
        (out,) = klt_batch.run_units([self.unit()], self.cfg(klt=str(pin)), tolerate_absent=True)
        self.assertTrue(out.ok, out.message)
        self.mode("mismatch")                              # a pin that still disagrees
        (bad,) = klt_batch.run_units([self.unit("b")], self.cfg(klt=str(pin)), tolerate_absent=True)
        self.assertEqual(bad.status, "error")
        self.assertIn("runner_compatibility='mismatch'", bad.message)

    def test_missing_measurement_is_an_error_unless_the_caller_tolerates_absence(self):
        self.mode("missing_meas")
        (strict,) = klt_batch.run_units([self.unit()], self.cfg(), tolerate_absent=False)
        self.assertEqual(strict.status, "error")
        self.assertIn("vsg_min", strict.message)
        (lenient,) = klt_batch.run_units([self.unit("d2")], self.cfg(), tolerate_absent=True)
        self.assertTrue(lenient.ok)
        self.assertEqual(lenient.absent, ["vsg_min"])
        self.assertNotIn("vsg_min", runner.parse_bare_measurements(lenient.text()).keys() - {"vsg_min"})

    def test_klt_missing(self):
        (self.bin / "klt").unlink()
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}):
            with self.assertRaises(klt_batch.KltMissing):
                klt_batch.run_units([self.unit()], self.cfg(), tolerate_absent=True)
            with self.assertRaises(klt_batch.KltMissing):
                runner.run_deck_raw("r", self.deck(), self.control, backend="batch", batch=self.cfg())
        self.assertNoLocalNgspice()

    def test_capacity_refusal_is_retried_then_succeeds(self):
        self.mode("cap_then_ok")
        slept = []
        (out,) = klt_batch.run_units([self.unit()], self.cfg(sleep=slept.append), tolerate_absent=True)
        self.assertTrue(out.ok)
        self.assertEqual(len(slept), 1)
        self.assertEqual(len(self.calls()), 2)

    def test_minimal_valid_report_still_passes_strictly(self):
        (out,) = klt_batch.run_units([self.unit()], self.cfg(), tolerate_absent=False)
        self.assertTrue(out.ok, out.message)
        self.assertEqual(out.values, {"vdd_pre": 0.125, "t_praw": 0.125, "vsg_min": 0.125})
        self.assertEqual(out.absent, [])

    def test_capacity_refusal_is_bounded(self):
        self.mode("cap_then_ok")
        (self.state / "capped").unlink(missing_ok=True)
        (out,) = klt_batch.run_units([self.unit()], self.cfg(max_cap_wait_s=0), tolerate_absent=True)
        self.assertEqual(out.status, "error")
        self.assertIn("CONCURRENT", out.message)


class CapacityWaitTests(BatchTestCase):
    """The single-request submit path passes ``--wait-for-capacity`` and
    bounds its own subprocess with room for that wait (#467). Before this,
    only the ``--batch-set`` path passed the flag, so a ``run_corners.py``
    batch run got one launch attempt and failed outright on a full fleet."""

    def sim_calls(self):
        return [c for c in self.calls() if c[:1] == ["sim"]]

    def flag(self, args, name):
        self.assertIn(name, args, f"{name} missing from {args}")
        return args[args.index(name) + 1]

    def submit(self, **cfg_kw):
        (out,) = klt_batch.run_units([self.unit()], self.cfg(**cfg_kw), tolerate_absent=True)
        self.assertTrue(out.ok, out.message)
        (call,) = self.sim_calls()
        return call

    def test_default_capacity_wait_is_passed(self):
        self.assertEqual(BatchConfig.wait_for_capacity_s, 600)
        self.assertEqual(self.flag(self.submit(), "--wait-for-capacity"), "600")

    def test_non_default_capacity_wait_is_forwarded(self):
        self.assertEqual(
            self.flag(self.submit(wait_for_capacity_s=120), "--wait-for-capacity"), "120")

    def test_client_budget_reserves_the_launch_timeout_for_each_wave(self):
        cfg = self.cfg(wait_for_capacity_s=600, launch_timeout_s=1800, client_slack_s=7)
        self.assertEqual(cfg.client_timeout(100, waves=2), (600 + 1800 + 100) * 2 + 7)

    def test_zero_capacity_wait_is_forwarded_not_dropped(self):
        # klt documents 0 as "one attempt" -- an explicit opt-out, which only
        # reaches klt if the flag is still passed.
        self.assertEqual(
            self.flag(self.submit(wait_for_capacity_s=0), "--wait-for-capacity"), "0")

    def test_capacity_retries_is_not_passed_on_this_path(self):
        # klt documents --capacity-retries as applying "with --batch-set" only.
        self.assertNotIn("--capacity-retries", self.submit())

    def test_backend_is_still_forced_to_batch(self):
        self.assertEqual(self.flag(self.submit(), "--backend"), klt_batch.BACKEND_BATCH)

    def test_subprocess_timeout_includes_the_capacity_wait(self):
        # klt measures the capacity wait on its own clock and does not charge
        # it to poll_timeout_s, so our bound must carry it on top: a submit
        # that waits out the window and then runs must not be killed here.
        seen = []
        real = klt_batch.subprocess.run

        def spy(cmd, **kw):
            if "sim" in cmd:
                seen.append(kw.get("timeout"))
            return real(cmd, **kw)

        with mock.patch.object(klt_batch.subprocess, "run", spy):
            (out,) = klt_batch.run_units(
                [self.unit()],
                self.cfg(poll_timeout_s=100, wait_for_capacity_s=42, client_slack_s=7),
                tolerate_absent=True)
        self.assertTrue(out.ok, out.message)
        self.assertEqual(seen, [100 + 42 + 7])

    def test_capacity_wait_does_not_shorten_the_bound_when_it_is_zero(self):
        seen = []
        real = klt_batch.subprocess.run

        def spy(cmd, **kw):
            if "sim" in cmd:
                seen.append(kw.get("timeout"))
            return real(cmd, **kw)

        with mock.patch.object(klt_batch.subprocess, "run", spy):
            (out,) = klt_batch.run_units(
                [self.unit()],
                self.cfg(poll_timeout_s=100, wait_for_capacity_s=0, client_slack_s=7),
                tolerate_absent=True)
        self.assertTrue(out.ok, out.message)
        self.assertEqual(seen, [107])

    def test_request_content_is_unchanged_by_the_flag(self):
        # Rejected alternative: writing batch.capacity_wait_s into the request.
        # The staged request.json is copied into the evidence directory, so it
        # stays byte-stable; the wait is a command-line concern only.
        self.submit(wait_for_capacity_s=120)
        req = json.loads((self.state / "req-0.json").read_text())
        self.assertNotIn("batch", req)


class ExcludedCornerBoundTests(BatchTestCase):
    """The client bound on a sparse matrix request covers the cells
    ``exclude`` carves back out: klt still polls for them."""

    TIMEOUT_S = 10     # every point's own deck timeout, so the bound is concrete

    def matrix(self):
        """Three points over two processes that share one body: one matrix
        request whose unrequested ff/3.63 cell is carved back out as
        ``exclude`` (built as ``RequestTests`` builds it)."""
        units = []
        for sections, vdd in ((("ss",), 2.97), (("ss",), 3.63), (("ff",), 2.97)):
            units.append(klt_batch.translate_deck(
                self.deck(CONTROL_DECK).replace(".lib \"%s\" ss" % self.pdk.model_lib, "")
                .replace(".lib \"%s\" res_ss" % self.pdk.model_lib, "")
                .replace(".param vdd_val=3.3", f".param vdd_val={vdd}")
                + f'\n.lib "{self.pdk.model_lib}" {sections[0]}\n',
                key=f"{sections[0]}_{vdd}",
                log_path=self.control / "logs" / f"{sections[0]}_{vdd}.log",
                pdk=self.pdk, deck_dir=self.control / "decks", lift_params=("vdd_val",),
                timeout_s=self.TIMEOUT_S,
            ))
        return units

    def test_subprocess_bound_counts_excluded_corners(self):
        seen = []
        real = klt_batch.subprocess.run

        def spy(cmd, **kwargs):
            if "sim" in cmd:
                seen.append(kwargs.get("timeout"))
            return real(cmd, **kwargs)

        with mock.patch.object(klt_batch.subprocess, "run", spy):
            outs = klt_batch.run_units(
                self.matrix(), self.cfg(wait_for_capacity_s=42, client_slack_s=7),
                tolerate_absent=True)
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        # three points plus the one sparse cell `exclude` carves back out, each
        # at the deck's own timeout, plus klt's 1800 s + 120 s allowance
        self.assertEqual(seen, [self.TIMEOUT_S * (3 + 1) + 1800 + 120 + 42 + 7])


class BatchSetTests(BatchTestCase):
    """The ``klt sim --batch-set`` path of ``run_decks`` (#440): which request
    paths it submits, how long it bounds its own ``klt`` process, and how the
    outcomes come back."""

    TIMEOUT_S = 10

    def interleaved(self):
        """Two groups whose members are not contiguous in the input."""
        return [klt_batch.DeckUnit(key=key, group=group, text=DeckListTests.DECK,
                                   log_path=self.control / "logs" / f"{key}.log",
                                   timeout_s=self.TIMEOUT_S)
                for key, group in (("a0", "a"), ("b0", "b"), ("a1", "a"), ("a2", "a"))]

    def run_set(self, units, cfg, **kw):
        seen = []
        real = klt_batch.subprocess.run

        def spy(cmd, **kwargs):
            if "--batch-set" in cmd:
                seen.append((cmd, kwargs.get("timeout")))
            return real(cmd, **kwargs)

        with mock.patch.object(klt_batch.subprocess, "run", spy):
            outs = klt_batch.run_decks(units, cfg, **kw)
        return outs, seen

    def test_submits_each_staged_request_path_in_group_order(self):
        outs, seen = self.run_set(self.interleaved(), self.cfg(batch_set=True))
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        ((cmd, _),) = seen
        args = cmd[cmd.index("--batch-set") + 1:]
        paths = [Path(p) for p in args[:args.index("--max-in-flight")]]
        # Staged `named`: <stage>/<group>/<group>.json, in first-appearance order.
        stage = self.root / "stage"
        self.assertEqual(paths, [stage / "a" / "a.json", stage / "b" / "b.json"])
        self.assertTrue(all(p.is_file() for p in paths))

    def test_subprocess_bound_counts_waves_capacity_wait_and_slack(self):
        cfg = self.cfg(batch_set=True, max_in_flight=1,
                       wait_for_capacity_s=42, client_slack_s=7)
        outs, seen = self.run_set(self.interleaved(), cfg)
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        ((_, timeout),) = seen
        # The longest member is group `a`: three units in series plus the
        # fleet's slack. Two requests one in flight are two waves, each
        # carrying its own capacity wait; the client slack is added once.
        longest = self.TIMEOUT_S * 3 + klt_batch._JOB_SLACK_S
        self.assertEqual(timeout, longest * 2 + 42 * 2 + 7)

    def test_an_explicit_poll_timeout_replaces_the_derived_one(self):
        cfg = self.cfg(batch_set=True, max_in_flight=1, poll_timeout_s=100,
                       wait_for_capacity_s=42, client_slack_s=7)
        outs, seen = self.run_set(self.interleaved(), cfg)
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        ((_, timeout),) = seen
        self.assertEqual(timeout, (100 + 42) * 2 + 7)

    def test_outcomes_land_in_input_order_and_callbacks_fire_once_per_unit(self):
        cfg = self.cfg(batch_set=True, evidence_dir=self.root / "evidence")
        seen = []
        outs, _ = self.run_set(self.interleaved(), cfg, on_outcome=seen.append)
        keys = ["a0", "b0", "a1", "a2"]
        self.assertEqual([o.unit.key for o in outs], keys)
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        self.assertEqual([Path(o.log_path).name for o in outs], [f"{k}.log" for k in keys])
        # One callback per unit, delivered request by request.
        self.assertEqual([o.unit.key for o in seen], ["a0", "a1", "a2", "b0"])
        # One evidence pair per request, named after its group.
        self.assertEqual(sorted(p.name for p in (self.root / "evidence").iterdir()),
                         ["klt-a.report.json", "klt-a.request.json",
                          "klt-b.report.json", "klt-b.request.json"])
        self.assertNoLocalNgspice()


class DeckListTests(BatchTestCase):
    """``klt sim`` deck-list requests (#767) at the ``klt_batch`` seam:
    grouping, what a submission stages, and what a submitted deck comes
    back as. The Monte Carlo path built on them is ``test_run_mc_batch.py``."""

    DECK = "* d\n.control\nset noaskquit\nprint m_v\nprint m_i\n.endc\n"

    def unit(self, key, group, text=DECK, **kw):
        return klt_batch.DeckUnit(key=key, group=group, text=text,
                                  log_path=self.control / "logs" / f"{key}.log", **kw)

    def test_units_sharing_a_group_share_one_request_in_first_appearance_order(self):
        units = [self.unit("a0", "a"), self.unit("b0", "b"), self.unit("a1", "a")]
        self.assertEqual(klt_batch.group_decks(units), [[0, 2], [1]])

    def test_keys_klt_cannot_use_are_refused_before_anything_is_staged(self):
        for keys in (["a/b"], ["."], [".."], [""], [7], ["a", "a"]):
            with self.subTest(keys=keys), self.assertRaises(klt_batch.BatchIncompatible):
                klt_batch.check_deck_keys(keys)
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / "stage").exists())

    def test_run_decks_stages_decks_includes_spiceinit_and_the_request_per_group(self):
        frag = self.control / "frag.spice"
        units = [self.unit("a0", "a vth", includes=(frag,), timeout_s=10),
                 self.unit("a1", "a vth", includes=(frag,), timeout_s=10)]
        outs = klt_batch.run_decks(units, self.cfg(batch_set=True))
        self.assertEqual([(o.unit.key, o.status) for o in outs], [("a0", "ok"), ("a1", "ok")])
        stage = self.root / "stage" / "a_vth"
        self.assertEqual(json.loads((stage / "a_vth.json").read_text()), {
            "backend": "batch", "engine": "ngspice",
            "models": {"pdk": self.pdk.variant, "lib": "libs.tech/ngspice/sm141064.ngspice"},
            "decks": [
                {"id": "a0", "deck": "a0.spice", "inputs": [".spiceinit"], "timeout_s": 10},
                {"id": "a1", "deck": "a1.spice", "inputs": [".spiceinit"], "timeout_s": 10},
            ],
            "options": {"timeout_s": 10},
        })
        self.assertEqual((stage / "a0.spice").read_bytes(), units[0].text.encode("utf-8"))
        self.assertEqual((stage / "frag.spice").read_bytes(), frag.read_bytes())
        # the file a local run's working directory holds, so the fleet's
        # `ngspice -b` reads what a local one reads (#216)
        self.assertEqual((stage / ".spiceinit").read_text(), runner.spiceinit_text())
        self.assertEqual(sorted(p.name for p in stage.iterdir()),
                         [".spiceinit", "a0.spice", "a1.spice", "a_vth.json", "frag.spice",
                          "report.json"])

    def test_an_explicit_poll_timeout_rides_the_batch_block(self):
        units = [self.unit("a0", "a")]
        outs = klt_batch.run_decks(units, self.cfg(batch_set=True, poll_timeout_s=99))
        self.assertEqual([(o.unit.key, o.status) for o in outs], [("a0", "ok")])
        request = json.loads((self.root / "stage" / "a" / "a.json").read_text())
        self.assertEqual(request["batch"], {"poll_timeout_s": 99})

    def test_two_different_includes_cannot_share_a_staged_name(self):
        here = self.control / "frag.spice"
        there = self.control / "decks" / "frag.spice"
        there.write_text("* a different fragment\n")
        units = [self.unit("a0", "a", includes=(here,)), self.unit("a1", "a", includes=(there,))]
        with self.assertRaises(klt_batch.BatchIncompatible) as ctx:
            klt_batch.run_decks(units, self.cfg(batch_set=True))
        self.assertIn("'frag.spice'", str(ctx.exception))
        self.assertEqual(self.calls(), [])

    def test_run_decks_submits_one_request_per_group_and_joins_the_streams(self):
        units = [self.unit("a0", "a"), self.unit("a1", "a"), self.unit("b0", "b")]
        outs = klt_batch.run_decks(units, self.cfg(batch_set=True))
        self.assertEqual([(o.unit.key, o.status, o.log_path.name) for o in outs],
                         [("a0", "ok", "a0.log"), ("a1", "ok", "a1.log"), ("b0", "ok", "b0.log")])
        for o in outs:
            # stdout + "\n" + stderr, the local runner's own join
            self.assertEqual(o.log_path.read_text(), "m_v = 1.2500000000e-01\nm_i = 1.2500000000e-01\n\n")
        (call,) = [c for c in self.calls() if c[0] == "sim"]
        first = call.index("--batch-set") + 1
        self.assertEqual([Path(p).name for p in call[first:call.index("--max-in-flight")]],
                         ["a.json", "b.json"])
        self.assertNoLocalNgspice()


class DeckListReportShapeTests(BatchTestCase):
    """The two fields a current client (klt 0.10.1+) writes differently
    (#895), read by the collector without a client pin: a ``--batch-set``
    entry names its member's report by ``report`` or by ``dir`` (the set
    manifest's shape), and a deck-list report's ``outdir`` is a committable
    ``{path, scope}`` entry whose ``path`` is null for the git-ignored stage
    directory -- so the units' streams are resolved in the directory klt
    wrote the report in, never beside the staged evidence copy."""

    DECK = "* d\n.control\nset noaskquit\nprint m_v\n.endc\n"
    SHAPES = (("report / path", {}),
              ("dir / path", {"set_dir": True}),
              ("report / object", {"outdir": "object"}),
              ("dir / object", {"set_dir": True, "outdir": "object"}))

    def unit(self, key, group):
        return klt_batch.DeckUnit(key=key, group=group, text=self.DECK,
                                  log_path=self.control / "logs" / f"{key}.log")

    def test_every_shape_yields_every_unit_ok_through_the_set_and_as_single_requests(self):
        for label, shape in self.SHAPES:
            self.client_shape(**shape)
            for path, batch_set in (("set", True), ("single", False)):
                with self.subTest(shape=label, path=path):
                    units = [self.unit(f"{path}-{i}", path) for i in range(2)]
                    outs = klt_batch.run_decks(units, self.cfg(batch_set=batch_set))
                    self.assertEqual([(o.unit.key, o.status) for o in outs],
                                     [(f"{path}-{i}", "ok") for i in range(2)],
                                     [o.message for o in outs])
                    for o in outs:
                        self.assertEqual(o.log_path.read_text(), "m_v = 1.2500000000e-01\n\n")
                        self.assertEqual(o.job_id, "klt-sim-fake")
        self.assertNoLocalNgspice()

    def test_a_scoped_outdir_is_resolved_where_klt_wrote_the_report_not_beside_the_copy(self):
        self.client_shape(set_dir=True, outdir="object")
        units = [self.unit("a0", "a"), self.unit("a1", "a"), self.unit("b0", "b")]
        outs = klt_batch.run_decks(units, self.cfg(batch_set=True))
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        for o in outs:
            # the streams klt wrote, in the member directory beside its report
            member = self.root / "stage" / "klt-set" / o.unit.group
            self.assertTrue((member / "report.json").is_file())
            self.assertEqual(o.log_path.read_bytes(),
                             (member / o.unit.key / "stdout.bin").read_bytes() + b"\n"
                             + (member / o.unit.key / "stderr.bin").read_bytes())
        # the staged copy is a different file in a different directory, and
        # the kept report still says what the client said
        kept = json.loads((self.root / "stage" / "a" / "report.json").read_text())
        self.assertEqual(kept["outdir"], {"path": None, "scope": "external"})
        self.assertEqual(json.loads((self.root / "stage" / "klt-set" / "a" / "report.json").read_text()),
                         kept)
        self.assertFalse((self.root / "stage" / "a" / "a0").exists())

    def test_a_single_request_with_a_scoped_outdir_reads_the_streams_from_klt_output_dir(self):
        self.client_shape(outdir="object")
        units = [self.unit("a0", "a"), self.unit("a1", "a")]
        outs = klt_batch.run_decks(units, self.cfg(batch_set=False))
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        klt_out = self.root / "stage" / "a" / "klt"
        self.assertTrue((klt_out / "report.json").is_file())       # a current client writes it
        for o in outs:
            self.assertEqual(o.log_path.read_bytes(),
                             (klt_out / o.unit.key / "stdout.bin").read_bytes() + b"\n"
                             + (klt_out / o.unit.key / "stderr.bin").read_bytes())
        # the evidence copy is beside the request, one directory up
        self.assertEqual(o.report_path, self.root / "stage" / "a" / "report.json")

    def test_a_dir_without_a_report_is_still_a_member_with_no_report(self):
        """A refused member's directory exists but holds no ``report.json``:
        its units are errors, and its sibling's are not."""
        self.mode("set_member_refused")
        self.client_shape(set_dir=True, outdir="object")
        units = [self.unit("a0", "a"), self.unit("a1", "a"), self.unit("b0", "b")]
        outs = klt_batch.run_decks(units, self.cfg(batch_set=True))
        self.assertEqual([(o.unit.key, o.status) for o in outs],
                         [("a0", "error"), ("a1", "error"), ("b0", "ok")])
        for o in outs[:2]:
            self.assertIn("'error' with no report", o.message)
        self.assertFalse((self.control / "logs" / "a0.log").exists())
        self.assertTrue((self.control / "logs" / "b0.log").is_file())

    def test_a_missing_stream_under_a_scoped_outdir_fails_its_own_unit_only(self):
        self.mode("no_unit_log")
        self.client_shape(set_dir=True, outdir="object")
        units = [self.unit("a0", "a"), self.unit("a1", "a"), self.unit("b0", "b")]
        outs = klt_batch.run_decks(units, self.cfg(batch_set=True))
        self.assertEqual([(o.unit.key, o.status) for o in outs],
                         [("a0", "error"), ("a1", "ok"), ("b0", "error")])
        self.assertIn("no raw stdout.bin stream", outs[0].message)
        self.assertEqual([o.log_path.name for o in outs if o.log_path], ["a1.log"])
        self.assertNoLocalNgspice()

    def test_the_outdir_is_read_in_both_shapes_and_no_other(self):
        here = Path("/where/klt/wrote/it")
        self.assertEqual(klt_batch._deck_outdir({"outdir": "/x/y"}, here), Path("/x/y"))
        for scoped in ({"path": None, "scope": "external"},
                       {"path": "sim/.work/run/klt-set/a", "scope": "repo"},
                       {"path": None, "scope": "absent"}):
            self.assertEqual(klt_batch._deck_outdir({"outdir": scoped}, here), here)
        for bad in (None, "", 7, ["/x"], {"path": "/x"}, {"scope": None},
                    {"scope": "external"}, {"scope": "external", "path": []},
                    {"scope": "absent", "path": "x"}, {"scope": "unknown", "path": None},
                    {"scope": [], "path": None}, {"scope": "repo", "path": None},
                    {"scope": "repo", "path": ""}, {"scope": "repo", "path": "/x"},
                    {"scope": "repo", "path": "../x"}):
            with self.subTest(outdir=bad), self.assertRaises(klt_batch.BatchResultError) as ctx:
                klt_batch._deck_outdir({"outdir": bad}, here)
            self.assertIn("'outdir' is not a path", str(ctx.exception))

    def test_a_member_entry_names_its_report_by_file_or_by_directory(self):
        d = self.root / "member"
        d.mkdir()
        report = d / "report.json"
        report.write_text("{}")
        by_file = {"report": str(report), "dir": str(self.root / "elsewhere")}
        self.assertEqual(klt_batch._member_report(by_file, d), report)
        self.assertEqual(klt_batch._member_report({"dir": str(d)}, d), report)
        self.assertEqual(klt_batch._member_report({"report": str(d / "gone.json"), "dir": str(d)}, d),
                         report)
        for entry in ({}, {"report": None}, {"report": str(d / "gone.json")}, {"dir": 7},
                      {"dir": None}, {"dir": str(d / "nowhere")},
                      {"dir": str(d), "status": "error", "job_ids": []},
                      {"report": str(report), "error": {"code": "batch_no_capacity"}},
                      {"dir": str(d), "status": "running"}):
            with self.subTest(entry=entry):
                self.assertIsNone(klt_batch._member_report(entry, d))
        # Even a passing entry with a complete report under a prior -o
        # directory cannot supply evidence for the current invocation.
        current = self.root / "retry"
        current.mkdir()
        linked_prior = current / "prior"
        linked_prior.symlink_to(d, target_is_directory=True)
        for entry in ({"report": str(report)}, {"dir": str(d)},
                      {"report": str(linked_prior / "report.json")}, {"dir": str(linked_prior)}):
            with self.subTest(entry=entry):
                self.assertIsNone(klt_batch._member_report(entry, current))

    def test_member_report_accepts_outdir_at_or_below_a_symlink(self):
        output = self.root / "output"
        output.mkdir()
        link = self.root / "linked-output"
        link.symlink_to(output, target_is_directory=True)
        member = link / "member"
        member.mkdir()
        report = member / "report.json"
        report.write_text("{}")

        for outdir in (link, member):
            for entry in ({"report": str(report)}, {"dir": str(member)}):
                with self.subTest(outdir=outdir, entry=entry):
                    self.assertEqual(klt_batch._member_report(entry, outdir), report)


class ResultValidationTests(BatchTestCase):
    """A report that disagrees with itself, or carries malformed values or
    containers, is an error outcome -- never ``ok``, never an unrelated
    exception, never a copied log, never a local run (#335)."""

    def patch(self, *, corner=None, first_value=None, mode="ok"):
        self.mode(mode)
        if corner is not None:
            os.environ["FAKE_KLT_CORNER_PATCH"] = json.dumps(corner)
        if first_value is not None:
            os.environ["FAKE_KLT_FIRST_VALUE"] = first_value

    def assertRejected(self, needle, unit_kw=None):
        unit_kw = unit_kw or {}
        for tolerate in (False, True):
            with self.subTest(tolerate_absent=tolerate):
                key = f"v{int(tolerate)}"
                (out,) = klt_batch.run_units([self.unit(key, **unit_kw)], self.cfg(),
                                             tolerate_absent=tolerate)
                self.assertEqual(out.status, "error", out.message)
                self.assertIn(needle, out.message)
                self.assertIsNone(out.log_path)
                self.assertFalse((self.control / "logs" / f"{key}.log").exists(),
                                 "a rejected unit's raw log was copied as an accepted result")
        with self.assertRaises(BatchError):
            runner.run_deck_raw("r", self.deck(), self.control, backend="batch", batch=self.cfg())
        self.assertFalse((self.control / "logs" / "r.log").exists())
        self.assertNoLocalNgspice()

    # -- contradictory success labels ------------------------------------

    def test_pass_label_with_netlist_error_diagnostic_fails(self):
        self.patch(corner={"diagnostics": [
            {"severity": "error", "code": "netlist", "message": "unknown subckt"}]})
        self.assertRejected("netlist")

    def test_pass_label_with_timeout_error_diagnostic_fails(self):
        self.patch(corner={"diagnostics": [
            {"severity": "error", "code": "timeout", "message": "wall clock"}]})
        self.assertRejected("timeout")

    def test_pass_label_with_only_absent_measurement_error_is_contradictory(self):
        # The absence exception is for corners klt itself labelled 'error'.
        self.patch(corner={"diagnostics": [
            {"severity": "error", "code": "measurement", "message": "no value"}]})
        self.assertRejected("contradict")

    def test_absence_error_without_an_absent_value_is_not_tolerated(self):
        self.patch(corner={"status": "error", "diagnostics": [
            {"severity": "error", "code": "measurement", "message": "no value"}]})
        self.assertRejected("no requested measurement is absent")

    def test_absence_error_mixed_with_another_error_is_not_tolerated(self):
        self.patch(mode="missing_meas", corner={"diagnostics": [
            {"severity": "error", "code": "measurement", "message": "no value"},
            {"severity": "error", "code": "netlist", "message": "boom"}]})
        self.assertRejected("netlist")

    def test_warning_diagnostics_do_not_fail_a_pass(self):
        self.patch(corner={"diagnostics": [
            {"severity": "warning", "code": "netlist", "message": "minor"}]})
        (out,) = klt_batch.run_units([self.unit()], self.cfg(), tolerate_absent=False)
        self.assertTrue(out.ok, out.message)

    # -- measurement values ---------------------------------------------

    def test_string_value_fails(self):
        self.patch(first_value='"1.25e-01"')
        self.assertRejected("vdd_pre")

    def test_boolean_value_fails(self):
        self.patch(first_value="true")
        self.assertRejected("vdd_pre")

    def test_nan_value_fails(self):
        self.patch(first_value="NaN")
        self.assertRejected("not a finite number")

    def test_infinite_values_fail(self):
        for text in ("Infinity", "-Infinity"):
            with self.subTest(text):
                self.patch(first_value=text)
                self.assertRejected("not a finite number")

    def test_container_value_fails(self):
        self.patch(first_value="[0.125]")
        self.assertRejected("vdd_pre")

    def test_finite_zero_passes(self):
        for text in ("0", "0.0", "-0.0"):
            with self.subTest(text):
                self.patch(first_value=text)
                (out,) = klt_batch.run_units([self.unit(f"z{len(text)}")], self.cfg(),
                                             tolerate_absent=False)
                self.assertTrue(out.ok, out.message)
                self.assertEqual(out.values["vdd_pre"], 0.0)
                self.assertIsInstance(out.values["vdd_pre"], float)
                self.assertEqual(out.absent, [])

    def test_tolerated_absence_keeps_its_behaviour(self):
        self.patch(mode="missing_meas")
        (out,) = klt_batch.run_units([self.unit()], self.cfg(), tolerate_absent=True)
        self.assertTrue(out.ok, out.message)
        self.assertEqual(out.absent, ["vsg_min"])
        self.assertIsNone(out.values["vsg_min"])

    def test_tolerated_absence_requires_a_clean_engine_exit(self):
        self.patch(mode="missing_meas", corner={"engine_exit_code": 1})
        self.assertRejected("engine_exit_code=1")

    def test_lenient_pass_with_an_absent_value_still_requires_a_clean_exit(self):
        self.patch(mode="missing_meas", corner={
            "status": "pass", "diagnostics": [], "engine_exit_code": 1,
        })
        (out,) = klt_batch.run_units([self.unit()], self.cfg(), tolerate_absent=True)
        self.assertFalse(out.ok)
        self.assertIn("engine_exit_code=1", out.message)

    def test_malformed_value_is_not_hidden_by_tolerated_absence(self):
        self.patch(mode="missing_meas", first_value='"oops"')
        self.assertRejected("vdd_pre")

    # -- malformed containers --------------------------------------------

    def test_measurements_not_a_list(self):
        self.patch(corner={"measurements": {"vdd_pre": 0.125}})
        self.assertRejected("measurements")

    def test_measurement_entry_not_an_object(self):
        self.patch(corner={"measurements": [["vdd_pre", 0.125]]})
        self.assertRejected("measurements")

    def test_measurement_name_not_a_string(self):
        self.patch(corner={"measurements": [{"name": 3, "value": 0.125}]})
        self.assertRejected("measurements")

    def test_duplicate_measurement_name(self):
        self.patch(corner={"measurements": [
            {"name": "vdd_pre", "value": 0.125}, {"name": "vdd_pre", "value": 0.5},
            {"name": "t_praw", "value": 0.125}, {"name": "vsg_min", "value": 0.125}]})
        self.assertRejected("more than once")

    def test_diagnostics_not_a_list(self):
        self.patch(corner={"diagnostics": "netlist: boom"})
        self.assertRejected("diagnostics")

    def test_diagnostic_entry_not_an_object(self):
        self.patch(corner={"diagnostics": ["error: boom"]})
        self.assertRejected("diagnostics")

    def test_artifacts_not_an_object(self):
        self.patch(corner={"artifacts": ["run.log"]})
        self.assertRejected("artifacts")

    def test_log_path_not_a_string(self):
        self.patch(corner={"artifacts": {"log": 7}})
        self.assertRejected("artifacts")

    def test_runtime_not_a_number(self):
        self.patch(corner={"runtime_s": "fast"})
        self.assertRejected("runtime_s")

    def test_status_missing(self):
        self.patch(corner={"status": None})
        self.assertRejected("status")

    def test_corner_matched_by_param_value_not_by_supply_v(self):
        """A report corner is matched back to its unit on `params`. A corner
        carrying the right value under the old `supply_v` key matches nothing,
        so a klt that ignored the axis can never be read as `ok`."""
        u = self.unit("s", lift_params=("vdd_val",))
        self.patch(corner={"params": {"vdd_val": 9.99}})
        (out,) = klt_batch.run_units([u], self.cfg(), tolerate_absent=True)
        self.assertEqual(out.status, "error")
        self.assertIn("match no requested unit", out.message)
        self.patch(corner={"params": None, "supply_v": {"vdd_val": 3.3}})
        (out,) = klt_batch.run_units([u], self.cfg(), tolerate_absent=True)
        self.assertEqual(out.status, "error")
        self.assertNoLocalNgspice()

    def test_malformed_param_value_is_a_batch_failure(self):
        lift = {"lift_params": ("vdd_val",)}
        for sv in ({"vdd_val": "abc"}, ["vdd_val"], "vdd_val"):
            with self.subTest(sv=sv):
                self.patch(corner={"params": sv})
                for tolerate in (False, True):
                    (out,) = klt_batch.run_units([self.unit("s", **lift)], self.cfg(),
                                                 tolerate_absent=tolerate)
                    self.assertEqual(out.status, "error")
                    self.assertIn("match no requested unit", out.message)
                    self.assertFalse((self.control / "logs" / "s.log").exists())
        self.assertNoLocalNgspice()

    def test_boolean_temperature_does_not_match(self):
        self.patch(corner={"temperature_c": True})
        u = self.unit(template=CONTROL_DECK.replace(".temp -40.0", ".temp 1.0"))
        (out,) = klt_batch.run_units([u], self.cfg(), tolerate_absent=True)
        self.assertEqual(out.status, "error")
        self.assertIn("match no requested unit", out.message)


# ---------------------------------------------------------------------------
# request building with ratified spec limits (#496)
# ---------------------------------------------------------------------------

#: A `tb.json`-shaped `checks` block with every bound shape that matters:
#: min+max, min-only, max-only, neither, and a check on a quantity no deck
#: measures. Row ids are real `spec/target-spec.md` anchors, because
#: `runner.batch_measurement_specs` cross-checks them against the file.
CHECKS = {
    "vout": {
        "min": 1.0, "max": 2.0,
        "description": "spec/target-spec.md#por-vth-rise -- the release threshold.",
    },
    "iq": {
        "max": 5.0,
        "description": "informative droop guard; mentions spec/target-spec.md#por-iq "
                       "only in passing, so it is not evidence for that row.",
    },
    "ratio": {
        "min": 0.4,
        "description": "`spec/target-spec.md#por-reset-valid-floor` valid-low ratio.",
    },
    "spread_only": {
        "max_spread_pct": 5.0,
        "description": "a grid-level stability check, no per-corner bound at all.",
    },
    "derived_in_python": {
        "min": 0.0, "max": 1.0,
        "description": "computed after the run from the rows above; no deck vector.",
    },
}

REQUEST_NAMES = {"vout": "m_vout", "iq": "m_iq", "ratio": "m_ratio",
                 "spread_only": "m_spread_only"}


def specs_of(request: dict) -> dict[str, tuple[dict | None, str | None]]:
    """``name -> (limits, spec_row)`` for every measurement of ``request``."""
    return {m["name"]: (m.get("limits"), m.get("spec_row"))
            for m in request["measurements"]}


class MeasurementSpecTests(unittest.TestCase):
    """``tb.json`` ``checks`` -> the ``limits``/``spec_row`` klt grades (#496).

    Pure dict-in/dataclass-out: no PDK, no deck, no klt.
    """

    def specs(self, **kw):
        return klt_batch.measurement_specs(CHECKS, request_names=REQUEST_NAMES, **kw)

    def test_only_declared_bounds_become_limits(self):
        by_name = {s.name: s for s in self.specs()}
        self.assertEqual(by_name["m_vout"].limits(), {"min": 1.0, "max": 2.0})
        self.assertEqual(by_name["m_iq"].limits(), {"max": 5.0})
        self.assertEqual(by_name["m_ratio"].limits(), {"min": 0.4})

    def test_a_check_with_no_bound_contributes_no_spec(self):
        """A grid-level `max_spread_pct` check has nothing klt can grade one
        corner against; an empty `limits` would read as "never fails"."""
        self.assertNotIn("m_spread_only", {s.name for s in self.specs()})

    def test_a_check_with_no_request_measurement_is_skipped(self):
        """`derived_in_python` is bounded, but no deck vector carries it (the
        MC benches' `terr_trim_c` is the real case)."""
        self.assertNotIn("derived_in_python", {s.name for s in self.specs()})
        self.assertEqual(len(self.specs()), 3)

    def test_only_a_leading_reference_is_a_spec_row(self):
        """A row cited in prose is not a row this measurement substantiates."""
        rows = {s.name: s.spec_row for s in self.specs()}
        self.assertEqual(rows["m_vout"], "por-vth-rise")
        self.assertEqual(rows["m_ratio"], "por-reset-valid-floor")   # backticked
        self.assertEqual(rows["m_iq"], "")                           # prose mention
        self.assertEqual(klt_batch.spec_row_of("see spec/target-spec.md#por-iq"), "")

    def test_an_unratified_row_is_refused_not_emitted(self):
        checks = {"vout": {"min": 1.0, "description": "spec/target-spec.md#no-such-row"}}
        known = klt_batch.spec_row_ids('| <a id="por-vth-rise"></a>`por-vth-rise` |')
        with self.assertRaises(klt_batch.BatchIncompatible) as cm:
            klt_batch.measurement_specs(checks, request_names=REQUEST_NAMES,
                                        known_rows=known)
        self.assertIn("no-such-row", str(cm.exception))
        # Without the cross-check it is emitted as written, not invented.
        (spec,) = klt_batch.measurement_specs(checks, request_names=REQUEST_NAMES)
        self.assertEqual(spec.spec_row, "no-such-row")

    def test_spec_row_ids_reads_the_real_spec(self):
        rows = runner.ratified_spec_rows()
        self.assertIsNotNone(rows, "spec/target-spec.md unreadable from the repo")
        for row in ("por-vth-rise", "por-vth-fall", "por-hysteresis"):
            self.assertIn(row, rows)

    def test_an_unreadable_spec_is_not_comparable_not_empty(self):
        """`None` must mean "cannot cross-check", never "nothing is ratified"
        -- an empty set would refuse every row."""
        self.assertIsNone(runner.ratified_spec_rows(Path("/nonexistent/spec.md")))


class SpecLimitRequestTests(BatchTestCase):
    """The limits reach the staged request, and bound the request grouping."""

    SPECS = (
        klt_batch.MeasurementSpec("vdd_pre", 1.0, 2.0, "por-vth-rise"),
        klt_batch.MeasurementSpec("t_praw", None, 0.5),
        klt_batch.MeasurementSpec("vsg_min", -1.0, None),
    )

    def test_limits_and_spec_rows_land_on_the_right_measurements(self):
        (staged,) = klt_batch.stage_requests([self.unit(specs=self.SPECS)], self.cfg())
        seen = specs_of(staged.request)
        self.assertEqual(seen["vdd_pre"], ({"min": 1.0, "max": 2.0}, "por-vth-rise"))
        self.assertEqual(seen["t_praw"], ({"max": 0.5}, None))
        self.assertEqual(seen["vsg_min"], ({"min": -1.0}, None))
        # No null bound for an undeclared side, anywhere.
        for limits, _ in seen.values():
            self.assertNotIn(None, (limits or {}).values())

    def test_a_unit_without_specs_builds_the_pre_496_request(self):
        (plain,) = klt_batch.stage_requests([self.unit()], self.cfg())
        for m in plain.request["measurements"]:
            self.assertNotIn("limits", m)
            self.assertNotIn("spec_row", m)

    def test_units_differing_only_in_limits_do_not_share_a_request(self):
        """`_build_request` reads `measurements[]` from the group's FIRST
        member, so grouping two differently-bounded units would silently
        grade one of them against the other's limits."""
        loose = (klt_batch.MeasurementSpec("vdd_pre", 1.0, 9.0),)
        tight = (klt_batch.MeasurementSpec("vdd_pre", 1.0, 2.0),)
        a, b = self.unit("d1", specs=tight), self.unit("d2", specs=loose)
        self.assertEqual(len(klt_batch.group_units([a, b])), 2)
        # Same limits still share one request: only the bounds split them.
        self.assertEqual(len(klt_batch.group_units([a, self.unit("d3", specs=tight)])), 1)
        got = [specs_of(s.request)["vdd_pre"][0]
               for s in klt_batch.stage_requests([a, b], self.cfg())]
        self.assertEqual(got, [{"min": 1.0, "max": 2.0}, {"min": 1.0, "max": 9.0}])

    def test_a_bound_on_an_unmeasured_vector_is_refused(self):
        with self.assertRaises(klt_batch.BatchIncompatible) as cm:
            self.unit(specs=(klt_batch.MeasurementSpec("not_measured", 1.0),))
        self.assertIn("not_measured", str(cm.exception))

    def test_staging_submits_nothing(self):
        klt_batch.stage_requests([self.unit(specs=self.SPECS)], self.cfg())
        self.assertEqual(self.calls(), [], "staging invoked klt")
        self.assertNoLocalNgspice()

    def test_staging_needs_no_klt_on_path(self):
        (self.bin / "klt").unlink()
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}):
            (staged,) = klt_batch.stage_requests([self.unit()], self.cfg())
        self.assertTrue(staged.path.is_file())
        self.assertNoLocalNgspice()


class EnvelopeTests(BatchTestCase):
    """``run_corners.py <exp> --envelope`` (#388): the whole grid, one request."""

    def setUp(self):
        super().setUp()
        self.out = self.root / "emit"
        self.tb = self.root / "tb" / "testbench"
        self.tb.mkdir(parents=True)
        (self.tb / "x.spice").write_text("v1 out 0 dc {vdd_val}\nr1 out 0 1k\n")
        (self.tb / "tb.json").write_text(json.dumps({
            "name": "x", "netlist": "x.spice", "corners": ["tt", "ss"],
            "temperatures_c": [-40, 125], "analyses": ["tran 1e-6 1e-3"],
            "measure": {"vout": "v(out)", "iq": "-i(v1)", "ratio": "v(out)/3.3"},
            "checks": CHECKS,
        }))
        self.records = self.root / "tb" / "records"

    def envelope(self, *extra):
        args = cli.build_parser().parse_args([str(self.tb), "--envelope", *extra])
        with mock.patch.object(cli, "find_pdk", return_value=self.pdk), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            code = cli.cmd_envelope(args)
        self.assertNoLocalNgspice()
        return code, err.getvalue()

    def test_dry_run_builds_one_graded_request_and_submits_nothing(self):
        code, _ = self.envelope("--emit-request", str(self.out))
        self.assertEqual(code, cli.EXIT_OK)
        self.assertEqual(self.calls(), [])
        path, = self.out.glob("requests/*/request.json")
        request = json.loads(path.read_text())
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        body = path.with_name("body.spice").read_text()
        self.assertEqual(body.splitlines()[1], f"* envelope request sha256: {digest}")
        corners = request["corners"]
        self.assertEqual(corners["temperature_c"], [-40.0, 27.0, 125.0])
        self.assertEqual(corners["temperature_param"], "temp_c")
        self.assertEqual(
            len(corners["process"]) * len(corners["params"]["vdd_val"])
            * len(corners["temperature_c"]), 81)
        self.assertNotIn("exclude", request)
        self.assertEqual(specs_of(request)["m_vout"],
                         ({"min": 1.0, "max": 2.0}, "por-vth-rise"))

    def test_a_submitted_envelope_is_kept_even_when_a_limit_is_missed(self):
        # The fake runner reports status "pass"; a "fail" corner is a result too.
        os.environ["FAKE_KLT_CORNER_PATCH"] = json.dumps({"status": "fail"})
        code, _ = self.envelope()
        self.assertEqual(code, cli.EXIT_CHECK_FAILED)
        kept, = self.records.iterdir()
        self.assertEqual(sorted(p.name for p in kept.iterdir()),
                         ["body.spice", "report.json", "request.json"])

    def test_a_refused_or_broken_submit_leaves_no_evidence(self):
        for mode in ("failed_corner", "drop_corner", "dup_corner", "no_remote", "mismatch", "wrong_deck"):
            with self.subTest(mode=mode):
                self.mode(mode)
                code, err = self.envelope()
                self.assertEqual(code, cli.EXIT_ENVIRONMENT, err)
                self.assertEqual(list(self.records.glob("*")), [])

    def test_envelope_input_rejects_a_replacement_request_with_the_same_deck(self):
        code, _ = self.envelope("--emit-request", str(self.out))
        self.assertEqual(code, cli.EXIT_OK)
        path, = self.out.glob("requests/*/request.json")
        body = path.with_name("body.spice").read_bytes()
        report = {"provenance": {"input": {"content_hash": "sha256:" + hashlib.sha256(body).hexdigest()}}}
        klt_batch.check_envelope_input(report, body, path.read_bytes())
        request = json.loads(path.read_bytes())
        request["measurements"][0]["expr"] = "v(out)*2"
        with self.assertRaisesRegex(klt_batch.BatchResultError, "executed request.json digest"):
            klt_batch.check_envelope_input(report, body, json.dumps(request).encode())

    def test_a_subset_grid_is_not_recorded(self):
        code, _ = self.envelope("--corner-set", "mos")
        self.assertEqual(code, cli.EXIT_ENVIRONMENT)
        self.assertEqual(self.calls(), [])

    def test_changed_nominal_adds_to_the_ratified_rails(self):
        manifest = self.tb / "tb.json"
        tb = json.loads(manifest.read_bytes())
        tb.update(nominal_supply_v=3.0, corners=["full"], temperatures_c=[-40, 27, 125])
        manifest.write_text(json.dumps(tb))

        code, err = self.envelope("--supply", "3.0")
        self.assertEqual(code, cli.EXIT_ENVIRONMENT)
        self.assertIn("ff_-40c_2.97v", err)
        self.assertEqual(self.calls(), [])

        code, err = self.envelope("--emit-request", str(self.out))
        self.assertEqual(code, cli.EXIT_OK, err)
        path, = self.out.glob("requests/*/request.json")
        request = json.loads(path.read_bytes())
        self.assertEqual(request["corners"]["params"]["vdd_val"], [2.7, 2.97, 3.0, 3.3, 3.63])
        self.assertEqual(self.calls(), [])

    def test_a_sparse_or_uneven_grid_is_incompatible_not_truncated(self):
        def unit(key, temp):
            deck = FILE_SCOPE_DECK.replace(".temp 27.0", f".param temp_c={temp}\n.temp {temp}")
            return klt_batch.translate_deck(
                self.deck(deck.replace(".param vdd_val=3.3", f".param vdd_val={key}")),
                key=f"{key}_{temp}", log_path=self.control / f"{key}_{temp}.log",
                pdk=self.pdk, deck_dir=self.control / "decks", lift_params=("vdd_val",))
        units = [unit("3.0", -40.0), unit("3.6", -40.0), unit("3.0", 125.0)]
        with self.assertRaises(klt_batch.BatchIncompatible):
            klt_batch.stage_envelope(units, self.cfg(), "e")


class EmitRequestCliTests(BatchTestCase):
    """``run_corners.py <exp> --emit-request DIR`` (#496)."""

    def setUp(self):
        super().setUp()
        self.out = self.root / "emit"
        (self.root / "tb").mkdir()
        (self.root / "tb" / "x.spice").write_text(
            "v1 out 0 dc {vdd_val}\nr1 out 0 1k\n")
        self.write_tb(CHECKS)

    def write_tb(self, checks):
        (self.root / "tb" / "tb.json").write_text(json.dumps({
            "name": "x", "netlist": "x.spice", "corners": ["tt"],
            "temperatures_c": [-40, 125], "analyses": ["tran 1e-6 1e-3"],
            "measure": {"vout": "v(out)", "iq": "-i(v1)", "ratio": "v(out)/3.3"},
            "checks": checks,
        }))

    def emit(self, *extra, testbench=None, out=None):
        args = cli.build_parser().parse_args(
            [testbench or str(self.root / "tb"),
             "--emit-request", str(out or self.out), *extra])
        with mock.patch.object(cli, "find_pdk", return_value=self.pdk):
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                code = cli.cmd_emit_request(args)
        return code, buf.getvalue()

    def requests(self, out=None):
        return sorted((out or self.out).glob("requests/*/*.json"))

    def test_it_writes_requests_and_submits_nothing(self):
        code, text = self.emit()
        self.assertEqual(code, cli.EXIT_OK)
        self.assertTrue(self.requests())
        self.assertEqual(self.calls(), [], "--emit-request invoked klt")
        self.assertNoLocalNgspice()
        self.assertIn("Nothing was submitted", text)

    def test_it_records_no_evidence(self):
        self.emit()
        self.assertEqual(list((self.root / "tb").glob("records/*")), [])
        self.assertEqual(list(self.out.rglob("*.md")), [])

    def test_launch_timeout_is_staged_for_each_temperature(self):
        code, _ = self.emit("--batch-launch-timeout", "1800")
        self.assertEqual(code, cli.EXIT_OK)
        self.assertEqual([json.loads(p.read_text())["batch"] for p in self.requests()],
                         [{"launch_timeout_s": 1800}, {"launch_timeout_s": 1800}])

    def test_one_request_per_temperature_carrying_the_ratified_limits(self):
        self.emit()
        paths = self.requests()
        self.assertEqual(len(paths), 2)                     # -40 C and 125 C
        for path in paths:
            request = json.loads(path.read_text())
            self.assertEqual(len(request["corners"]["temperature_c"]), 1)
            seen = specs_of(request)
            self.assertEqual(seen["m_vout"], ({"min": 1.0, "max": 2.0}, "por-vth-rise"))
            self.assertEqual(seen["m_iq"], ({"max": 5.0}, None))
            self.assertEqual(seen["m_ratio"], ({"min": 0.4}, "por-reset-valid-floor"))

    def test_a_manifest_with_no_checks_still_builds(self):
        self.write_tb({})
        code, _ = self.emit()
        self.assertEqual(code, cli.EXIT_OK)
        for path in self.requests():
            for m in json.loads(path.read_text())["measurements"]:
                self.assertNotIn("limits", m)

    def test_an_unratified_spec_row_is_an_environment_error(self):
        self.write_tb({"vout": {"min": 1.0,
                                "description": "spec/target-spec.md#not-a-real-row"}})
        code, _ = self.emit()
        self.assertEqual(code, cli.EXIT_ENVIRONMENT)
        self.assertEqual(self.requests(), [])

    def test_an_untranslatable_deck_is_refused_never_dropped(self):
        """A request set with a hole in it is worse than no request set: it
        looks like a complete grid. Mirrors the submit path's
        `test_untranslatable_deck_becomes_an_error_point`, which instead
        returns an error *result* per point."""
        with mock.patch.object(runner, "compose_deck",
                               return_value="* d\n.control\nwrite x\n.endc\n"):
            code, _ = self.emit()
        self.assertEqual(code, cli.EXIT_ENVIRONMENT)
        self.assertEqual(self.requests(), [])
        self.assertEqual(self.calls(), [])

    def test_it_refuses_to_mix_with_an_existing_request_set(self):
        self.assertEqual(self.emit()[0], cli.EXIT_OK)
        before = {p: p.read_text() for p in self.requests()}
        code, _ = self.emit("--temps", "27")
        self.assertEqual(code, cli.EXIT_ENVIRONMENT)
        self.assertEqual({p: p.read_text() for p in self.requests()}, before)

    def test_the_grid_honours_the_cli_overrides(self):
        self.emit("--temps", "27", "--supply-tol", "0")
        (path,) = self.requests()
        request = json.loads(path.read_text())
        self.assertEqual(request["corners"]["temperature_c"], [27.0])
        self.assertEqual(request["corners"]["params"], {"vdd_val": [3.3]})

    def test_por_vth_is_81_units_in_3_requests(self):
        """The acceptance criterion, on the committed manifest: 9 process x 3
        supply x 3 temperature = 81 units, packaged one request per
        temperature (`_unit_group_key` includes `temp_c`)."""
        out = self.root / "por-vth"
        code, text = self.emit(testbench="por-vth", out=out)
        self.assertEqual(code, cli.EXIT_OK, text)
        paths = self.requests(out)
        self.assertEqual(len(paths), 3)
        total = 0
        for path in paths:
            request = json.loads(path.read_text())
            self.assertEqual(len(request["corners"]["temperature_c"]), 1)
            self.assertEqual(len(request["corners"]["process"]), 9)
            self.assertEqual(len(request["corners"]["params"]["vdd_val"]), 3)
            self.assertEqual(request.get("exclude", []), [])
            total += 9 * 3
        self.assertEqual(total, 81)
        self.assertIn("81 unit(s) total", text)
        self.assertEqual(self.calls(), [])
        self.assertNoLocalNgspice()

    def test_por_vth_tags_exactly_the_three_ratified_rows(self):
        out = self.root / "por-vth"
        self.emit(testbench="por-vth", out=out)
        request = json.loads(self.requests(out)[0].read_text())
        seen = specs_of(request)
        self.assertEqual(
            {name: row for name, (_, row) in seen.items() if row},
            {"m_vpor_rise_v": "por-vth-rise", "m_vpor_fall_v": "por-vth-fall",
             "m_v_hys_mv": "por-hysteresis"},
        )
        # Every bounded check is graded; the one unbounded measure is not.
        self.assertEqual(sum(1 for limits, _ in seen.values() if limits), 12)
        self.assertIsNone(seen["m_v_hys_guard_mv"][0])
        self.assertEqual(seen["m_rise_chatter_guard_ms"][0], {"min": 16.0})
        self.assertEqual(seen["m_por_raw_hi_droop_mv"][0], {"max": 50.0})

    def test_temp_core_loop_stability_postlayout_is_81_units_in_3_two_step_requests(self):
        """#768's acceptance criterion, on the committed manifest: the deck
        takes an `op` and an `ac` solve and measures the `ac` with `.meas`
        cards, which `translate_deck` used to refuse. It is now 81 units in
        three requests, each a two-step `analysis_steps` request whose cards
        ride the `ac` step and whose `op` helpers ride the first step as
        intermediates."""
        out = self.root / "loop-stability"
        code, text = self.emit(
            testbench="temp-core-loop-stability/testbench-postlayout", out=out)
        self.assertEqual(code, cli.EXIT_OK, text)
        paths = self.requests(out)
        self.assertEqual(len(paths), 3)                      # one per temperature
        for path in paths:
            request = json.loads(path.read_text())
            self.assertNotIn("analysis", request)
            self.assertEqual(len(request["corners"]["process"]), 9)
            self.assertEqual(len(request["corners"]["params"]["vdd_val"]), 3)
            op, ac = request["analysis_steps"]
            self.assertEqual(op["name"], "s1")
            self.assertEqual(op["analysis"], {"kind": "op", "args": ""})
            self.assertEqual(op["measurements"], [
                {"name": name, "expr": expr, "intermediate": True}
                for name, expr in (("dc_vptat", "v(ptat)"), ("dc_vctat", "v(ctat)"),
                                   ("dc_vpg", "v(xdut.pg)"), ("dc_vpgfb", "v(pg_fb)"))
            ])
            self.assertEqual(ac["name"], "s2")
            self.assertEqual(ac["analysis"], {"kind": "ac", "args": "dec 30 1 10g"})
            self.assertEqual(ac["measurements"], [
                {"name": "loopgain_db", "expr": "vdb(xdut.pg) - vdb(pg_fb)", "intermediate": True},
                {"name": "loopphase_deg",
                 "expr": "(vp(xdut.pg) - vp(pg_fb)) * 180 / 3.14159265358979", "intermediate": True},
                {"name": "fc0db", "spice":
                 ".meas ac fc0db find frequency when loopgain_db=0 cross=1"},
                {"name": "phase_at_fc0db", "spice":
                 ".meas ac phase_at_fc0db find loopphase_deg when loopgain_db=0 cross=1"},
                {"name": "fpx0", "spice":
                 ".meas ac fpx0 find frequency when loopphase_deg=0 cross=1"},
                {"name": "gain_at_fpx0", "spice":
                 ".meas ac gain_at_fpx0 find loopgain_db when loopphase_deg=0 cross=1"},
                {"name": "raw_m_vptat_dc_v", "expr": "s1.dc_vptat"},
                {"name": "raw_m_vctat_dc_v", "expr": "s1.dc_vctat"},
                {"name": "raw_m_vpg_dc_v", "expr": "s1.dc_vpg"},
                {"name": "raw_m_vpgfb_dc_v", "expr": "s1.dc_vpgfb"},
                {"name": "raw_m_dc_bias_delta_mv", "expr": "(s1.dc_vpg - s1.dc_vpgfb)*1e3"},
                {"name": "raw_m_dc_loopgain_db", "expr": "(vdb(xdut.pg) - vdb(pg_fb))[0]"},
                {"name": "raw_m_fc0db_mhz", "expr": "fc0db/1e6"},
                {"name": "raw_m_phase_margin_deg", "expr": "phase_at_fc0db"},
                {"name": "raw_m_fpx0_mhz", "expr": "fpx0/1e6"},
                {"name": "raw_m_gain_margin_db", "expr": "-1*gain_at_fpx0"},
            ])
            self.assertEqual(
                [(m["name"], m["expr"], m.get("limits")) for m in request["measurements"]],
                [("m_vptat_dc_v", "s2.raw_m_vptat_dc_v", None),
                 ("m_vctat_dc_v", "s2.raw_m_vctat_dc_v", None),
                 ("m_vpg_dc_v", "s2.raw_m_vpg_dc_v", None),
                 ("m_vpgfb_dc_v", "s2.raw_m_vpgfb_dc_v", None),
                 ("m_dc_bias_delta_mv", "s2.raw_m_dc_bias_delta_mv", {"min": -0.001, "max": 0.001}),
                 ("m_dc_loopgain_db", "s2.raw_m_dc_loopgain_db", None),
                 ("m_fc0db_mhz", "s2.raw_m_fc0db_mhz", None),
                 ("m_phase_margin_deg", "s2.raw_m_phase_margin_deg", {"min": -180.0, "max": 180.0}),
                 ("m_fpx0_mhz", "s2.raw_m_fpx0_mhz", None),
                 ("m_gain_margin_db", "s2.raw_m_gain_margin_db", None)])
        self.assertIn("81 unit(s) total", text)
        self.assertEqual(self.calls(), [])
        self.assertNoLocalNgspice()

    #: por-brownout-slew's one step, in control-block order (#766): the two
    #: cards and three helper vectors every supply point shares, then each of
    #: the three per-supply window sets, then the printed `measure` lets.
    SLEW_SHARED = ["vrst_pre", "bok_r", "rst_r", "praw_r", "rst_r_min_overall", "vdd_settled"]
    SLEW_CARDS = [f"{base}_{supply}" for supply in ("hi", "nom", "lo")
                  for base in ("bok_r_min", "rst_r_min", "praw_r_min", "vrst_floor", "vdd_dip")]
    SLEW_KEYS = ["resetn_pre_dip_v", "vdd_dip_v", "bias_ok_ratio_min_in_dip",
                 "resetn_ratio_min_in_dip", "por_raw_ratio_min_in_dip",
                 "resetn_ratio_min_overall", "resetn_floor_in_dip_mv"]

    def test_por_brownout_slew_stages_again(self):
        """#766: the rung's deck picked one of three per-supply measurement
        window sets with a `.control` `if`/`else` on a measured value, which
        `translate_deck` refuses (the `control if` case in
        `test_unsupported_constructs_fail_before_submission`), so neither
        manifest could leave this host. With all three window sets measured
        unconditionally and `measure` selecting among them, the 81-point grid
        of each manifest stages as one one-step request per temperature, and
        nothing a request carries holds a conditional or a bare `<`/`>`
        (klt refuses the latter in an `expr`)."""
        for name, manifest in (
            ("schematic", "por-brownout-slew"),
            ("extracted", str(SIM_DIR / "por-brownout-slew" / "testbench-postlayout")),
        ):
            with self.subTest(manifest=name):
                out = self.root / f"slew-{name}"
                code, text = self.emit(testbench=manifest, out=out)
                self.assertEqual(code, cli.EXIT_OK, text)
                paths = self.requests(out)
                self.assertEqual(len(paths), 3)                      # -40, 27, 125 C
                for path in paths:
                    request = json.loads(path.read_text())
                    self.assertEqual(len(request["corners"]["process"]), 9)
                    self.assertEqual(len(request["corners"]["params"]["vdd_val"]), 3)
                    self.assertNotIn("analysis", request)
                    (step,) = request["analysis_steps"]
                    self.assertEqual(step["analysis"], {"kind": "tran", "args": "20u 22.397m"})
                    self.assertEqual([m["name"] for m in step["measurements"]],
                                     self.SLEW_SHARED + self.SLEW_CARDS
                                     + [f"raw_m_{k}" for k in self.SLEW_KEYS])
                    self.assertEqual(
                        [m for m in step["measurements"] if m.get("intermediate")],
                        [{"name": n, "expr": e, "intermediate": True} for n, e in (
                            ("bok_r", "v(xdut.bias_ok)/(v(vdd)+0.001)"),
                            ("rst_r", "v(resetn)/(v(vdd)+0.001)"),
                            ("praw_r", "v(xdut.por_raw)/(v(vdd)+0.001)"))],
                    )
                    for measurement in step["measurements"]:
                        text_of = measurement.get("spice") or measurement["expr"]
                        self.assertNotRegex(text_of, r"(^|\s)(if|else|end)(\s|$)")
                        self.assertNotRegex(text_of, "[<>]")
                    self.assertEqual(
                        [(m["name"], m["expr"]) for m in request["measurements"]],
                        [(f"m_{k}", f"s1.raw_m_{k}") for k in self.SLEW_KEYS],
                    )
                    # the ratified bounds ride the same five checks as before
                    self.assertEqual(
                        {m["name"]: m.get("limits") for m in request["measurements"]},
                        {"m_resetn_pre_dip_v": {"min": 2.8}, "m_vdd_dip_v": {"max": 1.05},
                         "m_bias_ok_ratio_min_in_dip": {"max": 0.5},
                         "m_resetn_ratio_min_in_dip": {"max": 0.1},
                         "m_resetn_ratio_min_overall": {"max": 0.15},
                         "m_por_raw_ratio_min_in_dip": None,
                         "m_resetn_floor_in_dip_mv": None},
                    )
                self.assertIn("81 unit(s) total", text)
                self.assertEqual(self.calls(), [])
                self.assertNoLocalNgspice()


class ControlScriptWiringTests(BatchTestCase):
    def test_dwell_sweep_run_all_routes_through_batch_and_keys_by_deck_name(self):
        import importlib.util

        path = SIM_DIR / "por-output-chain-deglitch" / "control" / "run_dwell_sweep.py"
        spec = importlib.util.spec_from_file_location("run_dwell_sweep_t", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.CONTROL_DIR = self.control
        jobs = [("d_a", self.deck(FILE_SCOPE_DECK)), ("d_b", self.deck(FILE_SCOPE_DECK).replace("1e-05", "2e-05"))]
        out = mod.run_all(jobs, 2, "batch", self.cfg())
        self.assertNoLocalNgspice()
        self.assertEqual(list(out), ["d_a", "d_b"])
        self.assertEqual(out["d_a"]["t_trip"], 0.125)
        self.assertTrue((self.control / "logs" / "d_a.log").is_file())

    def test_dwell_sweep_run_all_local_default_is_unchanged(self):
        import importlib.util

        path = SIM_DIR / "por-output-chain-deglitch" / "control" / "run_dwell_sweep.py"
        spec = importlib.util.spec_from_file_location("run_dwell_sweep_l", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.CONTROL_DIR = self.control
        with mock.patch.object(runner.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout="t_trip = 1.0e-06\n", stderr="", returncode=0)
            out = mod.run_all([("d_a", "* x\n.end\n")], 1)
        self.assertEqual(out["d_a"]["t_trip"], 1e-06)
        self.assertEqual(run.call_args[0][0][:2], [runner.NGSPICE, "-b"])

    def _run_dwell_sweep_main(self, backend, ngspice_version):
        """``run_dwell_sweep.main()`` over the full grid with the simulation
        faked out: ``run_all`` reports no crossings and ``write_results`` is
        captured. Returns both mocks."""
        import importlib.util

        path = SIM_DIR / "por-output-chain-deglitch" / "control" / "run_dwell_sweep.py"
        spec = importlib.util.spec_from_file_location("run_dwell_sweep_main", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.CONTROL_DIR = self.control
        mod.REPO_ROOT = self.root
        with mock.patch.object(cliutil, "find_pdk", return_value=self.pdk), \
                mock.patch.object(runner, "ngspice_version", ngspice_version), \
                mock.patch.object(mod, "run_all", return_value={}) as run_all, \
                mock.patch.object(mod, "write_results") as write_results, \
                mock.patch("sys.argv", ["run_dwell_sweep.py", "--backend", backend]), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(mod.main(), 0)
        self.assertNoLocalNgspice()
        return run_all, write_results

    def test_dwell_sweep_main_batch_backend_cites_klt_and_never_probes_local_ngspice(self):
        """#699: ``main()`` takes its backend, PDK and engine string from
        ``cliutil.locate_backend_toolchain``. Under the batch backend the
        report's ngspice line is the fleet provenance string, the submission
        config carries ``--klt``, and no local ngspice is probed."""
        ngspice_version = mock.Mock(side_effect=AssertionError("probed"))
        run_all, write_results = self._run_dwell_sweep_main("batch", ngspice_version)
        ngspice_version.assert_not_called()
        self.assertEqual(
            write_results.call_args.args[1],
            "batch via klt sim (klt 0.0.0+fake); ngspice runs on the fleet",
        )
        self.assertEqual(run_all.call_args_list[0].args[2:], ("batch", mock.ANY))
        self.assertEqual(run_all.call_args_list[0].args[3].klt, "klt")

    def test_dwell_sweep_main_local_backend_cites_the_local_ngspice(self):
        ngspice_version = mock.Mock(return_value="ngspice-45")
        run_all, write_results = self._run_dwell_sweep_main("local", ngspice_version)
        ngspice_version.assert_called_once_with()
        self.assertEqual(write_results.call_args.args[1], "ngspice-45")
        self.assertEqual(run_all.call_args_list[0].args[2:], ("local", None))

    def test_dwell_sweep_main_keeps_the_parent_testbench_grid_and_default_jobs(self):
        """#699: the supply axis now comes from ``corners.supply_points`` and
        the ``-j`` default from ``cliutil.default_jobs()``. The grid must
        still be exactly the parent testbench's mandated 81 points, in its
        corner order, and Part A still every (point, netlist, bias) deck."""
        run_all, write_results = self._run_dwell_sweep_main(
            "local", mock.Mock(return_value="ngspice-45")
        )
        parent = [
            point.corner_id for point in corners.build_grid(
                corners.resolve_corners(corners.CORNER_SETS[corners.DEFAULT_CORNER_SET]),
                corners.DEFAULT_TEMPERATURES_C, corners.supply_points(),
            )
        ]
        self.assertEqual([p[0] for p in write_results.call_args.args[3]], parent)
        self.assertEqual(len(parent), 81)
        part_a, part_b = run_all.call_args_list
        self.assertEqual(len(part_a.args[0]), 81 * 2 * 2)   # x 2 netlists x 2 bias arms
        self.assertEqual(part_a.args[1], cliutil.default_jobs())
        self.assertEqual(part_b.args[0], [])               # nothing tripped -> no ladder


class PackedControlDeckTests(BatchTestCase):
    """`runner.run_decks` on the batch backend (#810): every deck is written and
    translated first and the units go to `klt_batch.run_units` together, so
    decks that share a body and a temperature share one request -- one fleet
    job -- where the per-deck path launched one per deck. Each deck still gets
    its own raw log, its own measurements and its own copy of the request and
    the report that carried it; a deck left without a result is reported by
    name and is resubmittable on its own."""

    PROCS = corners.CORNER_SETS["full"]        # the nine process corners, in grid order

    def dwell(self, proc="tt", temp=27.0, vdd=3.3):
        """A control deck as `run_dwell_sweep.py` composes one: file-scope
        `.meas` cards over one `.lib` bundle, one `.temp`, one supply."""
        lib = str(self.pdk.model_lib)
        return (self.deck(FILE_SCOPE_DECK)
                .replace(f'.lib "{lib}" tt', f'.lib "{lib}" {proc}')
                .replace(".temp 27.0", f".temp {temp}")
                .replace(".param vdd_val=3.3", f".param vdd_val={vdd}"))

    def requests(self):
        """Every request the fake klt received."""
        paths = sorted(self.state.glob("req-*.json"), key=lambda p: int(p.stem.split("-")[1]))
        return [json.loads(p.read_text()) for p in paths]

    def logs(self):
        return self.control / "logs"

    def nine(self):
        return [(f"p_{p}", self.dwell(proc=p)) for p in self.PROCS]

    def test_decks_sharing_a_body_and_temperature_share_one_request(self):
        jobs = self.nine()
        jobs += [("cold_ss", self.dwell(proc="ss", temp=-40.0)),                   # another temperature
                 ("lo_tt", self.dwell(vdd=2.97)), ("lo_ff", self.dwell(proc="ff", vdd=2.97))]  # another body
        out = runner.run_decks(jobs, self.control, 4, "batch", self.cfg(), timeout_s=300)
        self.assertNoLocalNgspice()
        self.assertEqual(list(out), [name for name, _ in jobs])
        reqs = self.requests()
        self.assertEqual(len(reqs), 3)                                  # 9 + 1 + 2 decks
        by_procs = {tuple(p["name"] for p in r["corners"]["process"]): r for r in reqs}
        self.assertEqual(set(by_procs), {self.PROCS, ("ss",), ("tt", "ff")})
        self.assertEqual(by_procs[self.PROCS]["corners"]["temperature_c"], [27.0])
        self.assertEqual(by_procs[self.PROCS]["options"]["timeout_s"], 300)
        self.assertEqual(by_procs[("ss",)]["corners"]["temperature_c"], [-40.0])
        for name, _ in jobs:
            self.assertEqual((self.control / "decks" / f"{name}.spice").read_text(), dict(jobs)[name])
            self.assertTrue((self.logs() / f"{name}.log").is_file(), name)

        # Each deck's evidence is its own copy of the very request and report
        # that carried it -- nine identical pairs for the nine packed decks.
        stage = self.root / "stage" / "p_tt+8"
        packed_req, packed_rep = (stage / "request.json").read_bytes(), (stage / "report.json").read_bytes()
        for p in self.PROCS:
            self.assertEqual((self.logs() / f"klt-p_{p}.request.json").read_bytes(), packed_req)
            self.assertEqual((self.logs() / f"klt-p_{p}.report.json").read_bytes(), packed_rep)
        self.assertNotEqual((self.logs() / "klt-cold_ss.request.json").read_bytes(), packed_req)
        self.assertTrue((self.logs() / "klt-cold_ss.report.json").is_file())
        self.assertFalse(list(self.logs().glob("klt-*.refused.txt")))

    def test_colliding_group_names_keep_their_own_request_and_report(self):
        # The first request is called a+1. Two more names collapse under
        # underscore sanitization, and a named report.json would overwrite itself.
        groups = [
            (["a", "b"], ["tt", "ss"], 27.0),
            (["a+1"], ["ff"], -40.0),
            (["x y"], ["ss"], 85.0),
            (["x_y"], ["tt"], 125.0),
            (["report"], ["ff"], 0.0),
        ]
        jobs = [(name, self.dwell(proc=proc, temp=temp))
                for names, procs, temp in groups for name, proc in zip(names, procs)]
        for batch_set in (False, True):
            with self.subTest(batch_set=batch_set):
                runner.run_decks(jobs, self.control, 1, "batch", self.cfg(batch_set=batch_set),
                                 timeout_s=300)
                for names, procs, temp in groups:
                    for name in names:
                        req = json.loads((self.logs() / f"klt-{name}.request.json").read_text())
                        report = json.loads((self.logs() / f"klt-{name}.report.json").read_text())
                        self.assertEqual([p["name"] for p in req["corners"]["process"]], procs, name)
                        self.assertEqual(req["corners"]["temperature_c"], [temp], name)
                        self.assertEqual([(c["process"], c["temperature_c"]) for c in report["corners"]],
                                         [(proc, temp) for proc in procs], name)

    def test_repeated_corners_have_one_simulator_execution_per_named_deck(self):
        jobs = [("trial_a", self.dwell()), ("trial_b", self.dwell()),
                ("control", self.dwell(proc="ss"))]
        self.mode("identify_execution")
        for batch_set in (False, True):
            with self.subTest(batch_set=batch_set):
                before = len(self.requests())
                results = runner.run_decks(jobs, self.control, 2, "batch", self.cfg(batch_set=batch_set),
                                           timeout_s=300)
                self.assertEqual(list(results), [name for name, _ in jobs])
                requests = self.requests()[before:]
                self.assertEqual(len(requests), 2)
                self.assertCountEqual([p["name"] for r in requests for p in r["corners"]["process"]],
                                      ["tt", "tt", "ss"])
                sources = []
                for name, _ in jobs:
                    report = json.loads((self.logs() / f"klt-{name}.report.json").read_text())
                    process = "ss" if name == "control" else "tt"
                    (corner,) = [c for c in report["corners"] if c["process"] == process]
                    source = Path(corner["artifacts"]["log"])
                    self.assertEqual((self.logs() / f"{name}.log").read_bytes(), source.read_bytes())
                    sources.append(source)
                self.assertEqual(len(set(sources)), len(jobs))
                self.assertEqual(len({source.read_bytes() for source in sources}), len(jobs))

    def test_backend_and_api_switches_replace_only_the_rerun_decks_evidence(self):
        jobs = [("nominal", self.dwell()), ("sibling", self.dwell(proc="ss"))]
        request = self.logs() / "klt-nominal.request.json"
        report = self.logs() / "klt-nominal.report.json"
        refused = self.logs() / "klt-nominal.refused.txt"
        raw_log = self.logs() / "nominal.log"
        for prior in ("ok", "refuse"):
            for backend in ("local", "batch"):
                with self.subTest(prior=prior, backend=backend):
                    self.mode(prior)
                    if prior == "refuse":
                        with self.assertRaises(runner.DecksFailed):
                            runner.run_decks(jobs, self.control, 1, "batch", self.cfg(), timeout_s=300)
                        self.assertTrue(refused.is_file())
                    else:
                        runner.run_decks(jobs, self.control, 1, "batch", self.cfg(), timeout_s=300)
                        self.assertTrue(report.is_file())
                    siblings = {p: p.read_bytes() for p in self.logs().glob("*sibling.*")}
                    self.mode("ok")
                    cold = self.dwell(temp=-40)
                    if backend == "local":
                        runner.run_decks([("nominal", cold)], self.control, 1)
                        self.assertFalse(request.exists())
                        self.assertFalse(report.exists())
                        self.assertEqual(raw_log.read_text(), "\n")  # fake local ngspice
                    else:
                        runner.run_deck("nominal", cold, self.control, "batch", self.cfg())
                        self.assertEqual(json.loads(request.read_text())["corners"]["temperature_c"], [-40])
                        (corner,) = json.loads(report.read_text())["corners"]
                        self.assertEqual(corner["temperature_c"], -40)
                        self.assertEqual(raw_log.read_bytes(), Path(corner["artifacts"]["log"]).read_bytes())
                    self.assertFalse(refused.exists())
                    self.assertEqual({p: p.read_bytes() for p in self.logs().glob("*sibling.*")}, siblings)

    def test_packed_measurements_and_logs_equal_the_single_deck_route(self):
        jobs = self.nine() + [("cold_ss", self.dwell(proc="ss", temp=-40.0)), ("lo_ff", self.dwell(vdd=2.97))]
        packed = runner.run_decks(jobs, self.control, 4, "batch", self.cfg(), timeout_s=300)
        single_dir = self.root / "single"
        (single_dir / "decks").mkdir(parents=True)
        for name, text in jobs:
            one = runner.run_deck(name, text, single_dir, backend="batch", batch=self.cfg())
            self.assertEqual(one, packed[name], name)
            self.assertEqual((single_dir / "logs" / f"{name}.log").read_bytes(),
                             (self.logs() / f"{name}.log").read_bytes(), name)
        self.assertEqual(packed["p_tt"], {"t_trip": 0.125, "pgdg_end": 0.125})

    def test_an_absent_measurement_stays_absent_for_every_packed_deck(self):
        self.mode("absent_meas")
        jobs = self.nine()
        out = runner.run_decks(jobs, self.control, 2, "batch", self.cfg(), timeout_s=300)
        self.assertEqual(len(self.requests()), 1)
        for name, _ in jobs:
            self.assertEqual(out[name], {"pgdg_end": 0.125})            # t_trip never happened
            self.assertNotIn(b"t_trip =", (self.logs() / f"{name}.log").read_bytes())
            self.assertTrue((self.logs() / f"klt-{name}.report.json").is_file())

    def test_units_per_job_is_the_fleet_ceiling_arithmetic(self):
        self.assertEqual(klt_batch.max_units_per_job(300), 11)      # 11 x 300 + 120 = 3420 <= 3600
        self.assertEqual(klt_batch.max_units_per_job(1800), 1)      # 2 x 1800 + 120 = 3720 > 3600
        self.assertEqual(klt_batch.max_units_per_job(3480), 1)      # a bound equal to the ceiling passes
        self.assertEqual(klt_batch.max_units_per_job(120), 29)
        for bad in (3481, 3600, 7200, 0, -300):
            with self.subTest(timeout_s=bad), self.assertRaises(klt_batch.BatchError):
                klt_batch.max_units_per_job(bad)

    def test_a_group_is_cut_to_the_units_one_fleet_job_may_hold(self):
        lib = str(self.pdk.model_lib)
        units = []
        for i in range(12):
            # twelve corners of one body: a distinct process bundle apiece
            # (any section name; the fake klt resolves none)
            libs = "\n".join(f'.lib "{lib}" {s}' for s in ("typical", *[f"x{j}" for j in range(i)]))
            text = self.deck(FILE_SCOPE_DECK).replace(f'.lib "{lib}" tt', libs)
            units.append(klt_batch.translate_deck(text, key=f"d_{i:02d}", log_path=self.logs() / f"d_{i:02d}.log",
                                                   pdk=self.pdk, deck_dir=self.control / "decks", timeout_s=300))
        self.assertEqual(klt_batch.group_units(units), [list(range(12))])
        outs = klt_batch.run_units(units, self.cfg(), jobs=3, max_job_seconds=klt_batch.DEFAULT_MAX_JOB_SECONDS)
        self.assertEqual([o.unit.key for o in outs], [f"d_{i:02d}" for i in range(12)])
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        sizes = sorted(len(r["corners"]["process"]) for r in self.requests())
        self.assertEqual(sizes, [1, 11])                             # 11 fit at 300 s; the 12th is its own
        # Uncut by default: a grid or Monte Carlo caller packages exactly as before.
        outs = klt_batch.run_units(units, self.cfg(), jobs=3)
        self.assertTrue(all(o.ok for o in outs), [o.message for o in outs])
        self.assertEqual(sorted(len(r["corners"]["process"]) for r in self.requests()), [1, 11, 12])

    def test_bounded_requests_keep_distinct_parameter_rows_and_split_indistinguishable_ones(self):
        values = (3.3, 3.3 + 1e-10, 2.97, 3.3)
        units = [self.unit(f"d{i}", lift_params=("vdd_val",), timeout_s=300,
                           template=CONTROL_DECK.replace(".param vdd_val=3.3", f".param vdd_val={v}"))
                 for i, v in enumerate(values)]
        outcomes = klt_batch.run_units(units, self.cfg(), max_job_seconds=klt_batch.DEFAULT_MAX_JOB_SECONDS)
        self.assertTrue(all(out.ok for out in outcomes), [out.message for out in outcomes])
        self.assertCountEqual([v for r in self.requests() for v in r["corners"]["params"]["vdd_val"]], values)
        self.assertEqual(len(self.requests()), 3)

    def test_the_default_timeout_keeps_one_deck_per_job(self):
        jobs = [("d_a", self.dwell()), ("d_b", self.dwell(proc="ss"))]
        runner.run_decks(jobs, self.control, 2, "batch", self.cfg())
        reqs = self.requests()
        self.assertEqual([len(r["corners"]["process"]) for r in reqs], [1, 1])
        self.assertEqual([r["options"]["timeout_s"] for r in reqs], [1800, 1800])
        # 2 x 1740 s + 120 s is exactly the ceiling, so the same two decks pack.
        runner.run_decks(jobs, self.control, 2, "batch", self.cfg(), timeout_s=1740)
        reqs = self.requests()
        self.assertEqual([len(r["corners"]["process"]) for r in reqs], [1, 1, 2])

    def test_a_timeout_no_single_deck_fits_is_refused_before_any_submission(self):
        with self.assertRaises(klt_batch.BatchError) as caught:
            runner.run_decks([("d_a", self.dwell())], self.control, 1, "batch", self.cfg(), timeout_s=7200)
        self.assertIn("timeout_s=7200", str(caught.exception))
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.logs() / "d_a.log").exists())

    def test_a_refused_request_is_reported_per_deck_and_only_its_decks_are_resubmitted(self):
        jobs = self.nine() + [(f"bad_{p}", self.dwell(proc=p, vdd=3.0)) for p in ("tt", "ss", "ff")]
        os.environ["FAKE_KLT_REFUSE"] = "bad_"
        self.addCleanup(os.environ.pop, "FAKE_KLT_REFUSE", None)
        self.mode("refuse_some")
        cfg = self.cfg()
        with self.assertRaises(runner.DecksFailed) as caught:
            runner.run_decks(jobs, self.control, 4, "batch", cfg, timeout_s=300)
        exc = caught.exception
        self.assertIsInstance(exc, klt_batch.BatchError)
        self.assertEqual(len(self.calls()), 2)                       # both requests went out; one came back
        self.assertEqual(list(exc.results), [f"p_{p}" for p in self.PROCS])
        self.assertEqual(exc.results["p_tt"], {"t_trip": 0.125, "pgdg_end": 0.125})
        self.assertEqual(list(exc.failed), ["bad_tt", "bad_ss", "bad_ff"])
        self.assertIn("refused by the fleet", exc.failed["bad_tt"])
        self.assertIsNone(exc.halted)
        self.assertIn("3 of 12 deck(s)", str(exc))
        self.assertIn("bad_tt: klt sim refused or failed for bad_tt+2", str(exc))
        self.assertIn("bad_ff: ", str(exc))

        # The decks that came back keep their full evidence; every deck of the
        # refused request has its request and a note naming the refusal.
        for p in self.PROCS:
            self.assertTrue((self.logs() / f"p_{p}.log").is_file())
            self.assertTrue((self.logs() / f"klt-p_{p}.report.json").is_file())
            self.assertFalse((self.logs() / f"klt-p_{p}.refused.txt").exists())
        for p in ("tt", "ss", "ff"):
            self.assertTrue((self.logs() / f"klt-bad_{p}.request.json").is_file())
            self.assertFalse((self.logs() / f"klt-bad_{p}.report.json").exists())
            self.assertFalse((self.logs() / f"bad_{p}.log").exists())
            note = (self.logs() / f"klt-bad_{p}.refused.txt").read_text()
            self.assertIn("bad_tt, bad_ss, bad_ff", note)            # every affected deck is named
            self.assertIn("refused by the fleet", note)
        refused = json.loads((self.logs() / "klt-bad_tt.request.json").read_text())
        self.assertEqual([p["name"] for p in refused["corners"]["process"]], ["tt", "ss", "ff"])

        # Resubmitting the failed subset launches that subset alone.
        del os.environ["FAKE_KLT_REFUSE"]
        before = (self.logs() / "p_tt.log").read_bytes()
        out = runner.run_decks(exc.failed_jobs, self.control, 4, "batch", cfg, timeout_s=300)
        self.assertEqual(list(out), ["bad_tt", "bad_ss", "bad_ff"])
        self.assertEqual(out["bad_ss"], {"t_trip": 0.125, "pgdg_end": 0.125})
        self.assertEqual(len(self.calls()), 3)
        (again,) = self.requests()[2:]
        self.assertEqual([p["name"] for p in again["corners"]["process"]], ["tt", "ss", "ff"])
        for p in ("tt", "ss", "ff"):
            self.assertTrue((self.logs() / f"bad_{p}.log").is_file())
            self.assertTrue((self.logs() / f"klt-bad_{p}.report.json").is_file())
            self.assertFalse((self.logs() / f"klt-bad_{p}.refused.txt").exists())   # superseded
        self.assertEqual((self.logs() / "p_tt.log").read_bytes(), before)             # accepted decks untouched

    def test_retry_keeps_accepted_evidence_when_the_group_name_is_also_a_deck(self):
        jobs = [("a", self.dwell()), ("b", self.dwell(proc="ss")),
                ("a+1", self.dwell(proc="ff", temp=-40))]
        cfg = self.cfg(evidence_dir=self.logs())
        self.mode("refuse_some")
        with mock.patch.dict(os.environ, FAKE_KLT_REFUSE="a+1"), self.assertRaises(runner.DecksFailed) as caught:
            runner.run_decks(jobs, self.control, 1, "batch", cfg, timeout_s=300)
        self.assertEqual(list(caught.exception.results), ["a+1"])
        accepted = [self.logs() / f"klt-a+1.{kind}.json" for kind in ("request", "report")]
        before = [path.read_bytes() for path in accepted]
        runner.run_decks(caught.exception.failed_jobs, self.control, 1, "batch", cfg, timeout_s=300)
        self.assertEqual([path.read_bytes() for path in accepted], before)

    def test_a_report_from_an_earlier_run_is_not_passed_off_as_this_one(self):
        jobs = [("d_a", self.dwell())]
        cfg = self.cfg()
        runner.run_decks(jobs, self.control, 1, "batch", cfg)
        self.assertTrue((self.root / "stage" / "d_a" / "report.json").is_file())
        self.mode("refuse")
        with self.assertRaises(runner.DecksFailed):
            runner.run_decks(jobs, self.control, 1, "batch", cfg)
        self.assertEqual(runner.read_bare_logs(self.control), {})
        self.assertFalse((self.logs() / "klt-d_a.report.json").exists())
        self.assertTrue((self.logs() / "klt-d_a.refused.txt").is_file())
        self.assertTrue((self.logs() / "klt-d_a.request.json").is_file())

    def test_a_failed_corner_keeps_the_report_that_shows_it_and_no_log(self):
        jobs = [("d_a", self.dwell()), ("d_b", self.dwell(proc="ss"))]
        cfg = self.cfg()
        runner.run_decks(jobs, self.control, 1, "batch", cfg, timeout_s=300)
        self.assertTrue(all((self.logs() / f"{name}.log").is_file() for name, _ in jobs))
        self.mode("failed_corner")
        with self.assertRaises(runner.DecksFailed) as caught:
            runner.run_decks(jobs, self.control, 1, "batch", cfg, timeout_s=300)
        exc = caught.exception
        self.assertEqual(exc.results, {})
        self.assertEqual(list(exc.failed), ["d_a", "d_b"])
        self.assertIn("[netlist]: netlist: boom", exc.failed["d_a"])
        for name, _ in jobs:
            self.assertFalse((self.logs() / f"{name}.log").exists())
            report = json.loads((self.logs() / f"klt-{name}.report.json").read_text())
            # the two decks share a body, so one request -- one report -- carries both
            self.assertEqual([c["status"] for c in report["corners"]], ["error", "error"])
            self.assertFalse((self.logs() / f"klt-{name}.refused.txt").exists())

    def test_a_condemned_report_halts_the_run_and_cannot_be_retried_on_the_same_config(self):
        self.mode("mismatch")
        jobs = [("d_a", self.dwell()), ("d_b", self.dwell(temp=-40.0)), ("d_c", self.dwell(temp=125.0))]
        cfg = self.cfg()
        with self.assertRaises(runner.DecksFailed) as caught:
            runner.run_decks(jobs, self.control, 1, "batch", cfg, timeout_s=300)   # one worker: later groups see the halt
        exc = caught.exception
        self.assertEqual(len(self.calls()), 1)                       # only the condemned request was submitted
        self.assertEqual(exc.results, {})
        self.assertIn("fleet job klt-sim-fake: runner_compatibility='mismatch'", exc.failed["d_a"])
        self.assertTrue(exc.failed["d_b"].startswith("not submitted:"), exc.failed["d_b"])
        self.assertEqual(exc.halted, cfg.halted)
        self.assertIn("runner_compatibility='mismatch'", exc.halted)
        self.assertIn("halted", str(exc))
        for name, _ in jobs:
            self.assertFalse((self.logs() / f"{name}.log").exists())       # nothing condemned is accepted
        self.assertTrue((self.logs() / "klt-d_a.report.json").is_file())   # the report that condemned the runner
        self.assertFalse((self.logs() / "klt-d_b.report.json").exists())
        self.assertFalse((self.logs() / "klt-d_b.request.json").exists())  # never staged
        self.assertIn("not submitted:", (self.logs() / "klt-d_b.refused.txt").read_text())
        with self.assertRaises(runner.DecksFailed):
            runner.run_decks(exc.failed_jobs, self.control, 3, "batch", cfg)
        self.assertEqual(len(self.calls()), 1)

    def test_batch_set_stops_before_submitting_the_next_request_on_mismatch(self):
        jobs = [(f"d_{i}", self.dwell(temp=temp)) for i, temp in enumerate((-40, 27, 125))]
        cfg = self.cfg(batch_set=True, max_in_flight=4)
        self.mode("mismatch")
        with self.assertRaises(runner.DecksFailed) as caught:
            runner.run_decks(jobs, self.control, 1, "batch", cfg, timeout_s=300)
        self.assertEqual(len(self.requests()), 1)
        self.assertNotIn("--batch-set", self.calls()[0])   # corner requests ignore it
        self.assertIn("mismatch", caught.exception.halted)
        self.assertEqual(caught.exception.results, {})
        for name in ("d_1", "d_2"):
            self.assertIn("not submitted", caught.exception.failed[name])
            self.assertFalse((self.logs() / f"klt-{name}.request.json").exists())
        with self.assertRaises(runner.DecksFailed):
            runner.run_decks(jobs, self.control, 3, "batch", cfg)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(cfg.max_in_flight, 4)

    def test_a_deck_klt_cannot_express_aborts_before_anything_is_submitted(self):
        jobs = self.nine() + [("d_bad", "* x\n.control\nwrite x\n.endc\n.end\n")]
        with self.assertRaises(klt_batch.BatchIncompatible):
            runner.run_decks(jobs, self.control, 4, "batch", self.cfg(), timeout_s=300)
        self.assertEqual(self.calls(), [])
        self.assertEqual(list((self.control / "decks").iterdir()), [])

    def test_rejected_reruns_preserve_the_previous_decks_and_evidence(self):
        jobs = [("nominal", self.dwell()), ("sibling", self.dwell(proc="ss"))]
        cfg = self.cfg()
        runner.run_decks(jobs, self.control, 1, "batch", cfg, timeout_s=300)
        changed = [(name, self.dwell(proc=proc, temp=-40))
                   for name, proc in (("nominal", "tt"), ("sibling", "ss"))]
        files = [
            self.control / subdir / filename
            for name, _ in jobs
            for subdir, filename in (
                ("decks", f"{name}.spice"),
                ("logs", f"{name}.log"),
                ("logs", f"klt-{name}.request.json"),
                ("logs", f"klt-{name}.report.json"),
            )
        ]
        before = [path.read_bytes() for path in files]
        calls = self.calls()
        for cause, rejected, timeout, config, error in (
            ("unsupported deck", changed + [("bad", "* x\n.control\nwrite x\n.endc\n.end\n")],
             300, cfg, klt_batch.BatchIncompatible),
            ("duplicate name", changed + changed[:1], 300, cfg, klt_batch.BatchIncompatible),
            ("invalid timeout", changed, 7200, cfg, klt_batch.BatchError),
            ("missing klt", changed, 300, self.cfg(klt=str(self.root / "missing-klt")), klt_batch.KltMissing),
        ):
            with self.subTest(cause=cause):
                with self.assertRaises(error):
                    runner.run_decks(rejected, self.control, 1, "batch", config, timeout_s=timeout)
                self.assertEqual(self.calls(), calls)
                self.assertEqual([path.read_bytes() for path in files], before)
                self.assertFalse((self.control / "decks" / "bad.spice").exists())

    def test_long_deck_names_keep_measurements_and_evidence_through_a_refused_rerun(self):
        name_max = os.pathconf(self.logs().parent, "PC_NAME_MAX")
        last_literal = name_max - len("klt-.request.json")
        fits = "x" * last_literal
        long_ascii = "x" * (last_literal + 2)
        long_unicode = "y" * (last_literal - 1) + "é"  # one byte over the limit
        jobs = [
            ("good", self.dwell()),
            ("retry", self.dwell(temp=-40)),
            (fits, self.dwell(proc="ss", temp=-40)),
            (long_ascii, self.dwell(proc="ff", temp=-40)),
            (long_unicode, self.dwell(proc="fs", temp=-40)),
        ]
        expected = {"t_trip": 0.125, "pgdg_end": 0.125}
        cfg = self.cfg()
        results = runner.run_decks(jobs, self.control, 1, "batch", cfg, timeout_s=300)
        self.assertEqual(list(results), [name for name, _ in jobs])
        self.assertTrue(all(result == expected for result in results.values()))
        self.assertEqual(len(self.requests()), 2)
        evidence = {fits: f"klt-{fits}"}
        for name in (long_ascii, long_unicode):
            evidence[name] = "klt.long-" + hashlib.sha256(os.fsencode(name)).hexdigest()
        stage = self.root / "stage" / "retry+3"
        for name, stem in evidence.items():
            self.assertTrue((self.logs() / f"{name}.log").is_file())
            for kind in ("request", "report"):
                self.assertEqual((self.logs() / f"{stem}.{kind}.json").read_bytes(),
                                 (stage / f"{kind}.json").read_bytes())

        self.mode("refuse_some")
        with mock.patch.dict(os.environ, FAKE_KLT_REFUSE="retry+3"), self.assertRaises(runner.DecksFailed) as caught:
            runner.run_decks(jobs, self.control, 1, "batch", cfg, timeout_s=300)
        self.assertEqual(caught.exception.results, {"good": expected})
        self.assertEqual(caught.exception.failed_jobs, jobs[1:])
        for name, stem in evidence.items():
            self.assertFalse((self.logs() / f"{name}.log").exists())
            self.assertFalse((self.logs() / f"{stem}.report.json").exists())
            self.assertEqual((self.logs() / f"{stem}.request.json").read_bytes(),
                             (stage / "request.json").read_bytes())
            note = (self.logs() / f"{stem}.refused.txt").read_text()
            self.assertTrue(note.startswith(f"{name}:"))
            self.assertIn("refused by the fleet", note)

    def test_duplicate_deck_names_are_refused_before_submission(self):
        with self.assertRaises(klt_batch.BatchIncompatible):
            runner.run_decks([("d_a", self.dwell()), ("d_a", self.dwell())], self.control, 2, "batch", self.cfg())
        self.assertEqual(self.calls(), [])

    def test_an_empty_job_list_submits_nothing(self):
        self.assertEqual(runner.run_decks([], self.control, 8, "batch", self.cfg()), {})
        self.assertEqual(self.calls(), [])

    def test_the_worker_cap_still_bounds_concurrent_requests(self):
        jobs = [(f"d_{i}", self.dwell(temp=float(t))) for i, t in enumerate((-40, 27, 125))]   # three requests
        with mock.patch.object(klt_batch, "ThreadPoolExecutor", wraps=klt_batch.ThreadPoolExecutor) as pool:
            runner.run_decks(jobs, self.control, 2, "batch", self.cfg(), timeout_s=300)
        self.assertEqual(pool.call_args.kwargs["max_workers"], 2)
        self.assertEqual(len(self.requests()), 3)


class ReplayControlDecksTests(BatchTestCase):
    """`runner.replay_decks` (#815): one batch `run_decks` call read back from
    the per-deck evidence it retained. Who rode which request comes from the
    request copies beside the decks, acceptance from each report replayed
    through the collector that judged it live, and nothing is submitted or
    written under the control directory."""

    PROCS = corners.CORNER_SETS["full"]

    def dwell(self, proc="tt", temp=27.0, vdd=3.3):
        lib = str(self.pdk.model_lib)
        return (self.deck(FILE_SCOPE_DECK)
                .replace(f'.lib "{lib}" tt', f'.lib "{lib}" {proc}')
                .replace(".temp 27.0", f".temp {temp}")
                .replace(".param vdd_val=3.3", f".param vdd_val={vdd}"))

    def pair(self):
        """Two distinct corners of one body: one request, one fleet job."""
        return [("tt", self.dwell()), ("ff", self.dwell(proc="ff"))]

    def nine(self):
        return [(f"p_{p}", self.dwell(proc=p)) for p in self.PROCS]

    def requests(self):
        """Every request the fake klt received."""
        paths = sorted(self.state.glob("req-*.json"), key=lambda p: int(p.stem.split("-")[1]))
        return [json.loads(p.read_text()) for p in paths]

    def logs(self):
        return self.control / "logs"

    def tree(self):
        """Every file under the control directory, with its bytes."""
        return {p.relative_to(self.control): p.read_bytes()
                for p in self.control.rglob("*") if p.is_file()}

    def replay(self, jobs, **kw):
        kw.setdefault("timeout_s", 120)
        return runner.replay_decks(jobs, self.control, self.cfg(), **kw)

    def test_two_packed_corners_read_back_as_two_decks_on_one_job(self):
        jobs = self.pair()
        live = runner.run_decks(jobs, self.control, 2, "batch", self.cfg(), timeout_s=120)
        (request,) = self.requests()
        self.assertEqual(len(request["corners"]["process"]), 2)          # one request carried both
        calls, tree = self.calls(), self.tree()
        outs = self.replay(jobs)
        self.assertEqual(self.calls(), calls)                           # nothing submitted
        self.assertEqual(self.tree(), tree)                             # nothing written
        self.assertEqual([out.unit.key for out in outs], ["tt", "ff"])   # two accepted deck names
        self.assertEqual({out.job_id for out in outs}, {"klt-sim-fake"})  # one job id
        self.assertTrue(all(out.ok for out in outs), [out.message for out in outs])
        for out, (name, _) in zip(outs, jobs):
            self.assertEqual(out.values, {"t_trip": 0.125, "pgdg_end": 0.125})
            self.assertEqual(runner.parse_bare_measurements(out.text()), live[name])
            self.assertIn(f"stdout of {name}/", out.text())              # its own corner's raw log
            self.assertEqual(out.request_path, self.logs() / f"klt-{name}.request.json")
            self.assertEqual(out.report_path, self.logs() / f"klt-{name}.report.json")

    def test_a_nine_deck_job_reads_back_as_what_run_decks_returned(self):
        jobs = self.nine()
        live = runner.run_decks(jobs, self.control, 4, "batch", self.cfg(), timeout_s=120)
        self.assertEqual(len(self.requests()), 1)
        outs = self.replay(jobs)
        self.assertEqual([out.unit.key for out in outs], [name for name, _ in jobs])
        self.assertEqual(len({out.job_id for out in outs}), 1)
        self.assertEqual({out.unit.key: out.values for out in outs}, live)
        kept = (self.root / "stage" / "p_tt+8" / "report.json").read_bytes()
        self.assertEqual({out.report_path.read_bytes() for out in outs}, {kept})

    def test_measurements_come_from_the_fleets_own_log_never_from_the_retained_copy(self):
        jobs = self.pair()
        runner.run_decks(jobs, self.control, 2, "batch", self.cfg(), timeout_s=120)
        # the local record's log sits at the same path until a batch run replaces it
        for name, _ in jobs:
            (self.logs() / f"{name}.log").write_text("a baseline that is not fleet evidence")
        for out in self.replay(jobs):
            self.assertIn(f"stdout of {out.unit.key}/", out.text())
            self.assertNotEqual(out.log_path, self.logs() / f"{out.unit.key}.log")
            self.assertEqual((self.logs() / f"{out.unit.key}.log").read_text(),
                             "a baseline that is not fleet evidence")

    def test_reused_stage_does_not_attribute_a_later_jobs_logs_to_the_first_job(self):
        jobs = self.pair()
        runner.run_decks(jobs, self.control, 2, "batch", self.cfg(), timeout_s=120)
        other = self.root / "other-control"
        other.mkdir()
        invoke = klt_batch.invoke_klt

        def later_job(request, outdir, cfg, timeout_s):
            report = invoke(request, outdir, cfg, timeout_s)
            report["environment"]["remote"]["job_id"] = "klt-sim-later"
            for corner in report["corners"]:
                log = Path(corner["artifacts"]["log"])
                log.write_text("t_trip = 0.75\n")
                corner["measurements"][0]["value"] = 0.75
            return report

        with mock.patch.object(klt_batch, "invoke_klt", later_job):
            runner.run_decks(jobs, other, 2, "batch", self.cfg(), timeout_s=120)
        for out in self.replay(jobs):
            self.assertFalse(out.ok)
            self.assertEqual(out.job_id, "klt-sim-fake")
            self.assertEqual((out.log_path, out.values), (None, {}))
            self.assertIn("cannot verify the staged raw log", out.message)
        for out in runner.replay_decks(jobs, other, self.cfg(), timeout_s=120):
            self.assertTrue(out.ok, out.message)
            self.assertEqual(out.job_id, "klt-sim-later")
            self.assertEqual(runner.parse_bare_measurements(out.text()), {"t_trip": 0.75})

    def test_raw_log_change_with_unchanged_stage_report_rejects_only_that_corner(self):
        jobs = self.pair()
        runner.run_decks(jobs, self.control, 2, "batch", self.cfg(), timeout_s=120)
        tt, ff = self.replay(jobs)
        ff.log_path.write_text("t_trip = 0.75\n")
        tt, ff = self.replay(jobs)
        self.assertTrue(tt.ok, tt.message)
        self.assertFalse(ff.ok)
        self.assertIsNone(ff.log_path)
        self.assertEqual(ff.values, {})
        self.assertIn("cannot verify the staged raw log", ff.message)

    def test_matching_but_invalid_evidence_does_not_prevent_other_groups_from_replaying(self):
        jobs = self.pair() + [("cold", self.dwell(temp=-40.0))]
        runner.run_decks(jobs, self.control, 2, "batch", self.cfg(), timeout_s=120)
        request = json.loads((self.logs() / "klt-tt.request.json").read_text())
        request["corners"]["process"] = [{"name": "ss", "sections": ["ss"]}]
        for kind, payload, error in (
            ("request", request, "retained request does not match the planned group"),
            ("report", [], "retained report is not a simulation report object"),
            ("report", {"environment": ["malformed"]}, "report 'environment' is not an object"),
        ):
            with self.subTest(kind=kind, payload=payload):
                paths = [self.logs() / f"klt-{name}.{kind}.json" for name in ("tt", "ff")]
                saved = [path.read_bytes() for path in paths]
                for path in paths:
                    path.write_text(json.dumps(payload))
                tt, ff, cold = self.replay(jobs)
                for out in (tt, ff):
                    self.assertFalse(out.ok)
                    self.assertIn(error, out.message)
                self.assertTrue(cold.ok, cold.message)
                for path, original in zip(paths, saved):
                    path.write_bytes(original)

    def test_only_the_accepted_sibling_of_a_failed_corner_contributes_measurements(self):
        jobs = self.pair()
        invoke = klt_batch.invoke_klt

        def one_corner_failed(request, outdir, cfg, timeout_s):
            report = invoke(request, outdir, cfg, timeout_s)
            report["corners"][1].update(status="error", diagnostics=[
                {"severity": "error", "code": "timeout", "message": "corner timed out"}])
            return report

        with mock.patch.object(klt_batch, "invoke_klt", one_corner_failed), \
                self.assertRaises(runner.DecksFailed) as caught:
            runner.run_decks(jobs, self.control, 1, "batch", self.cfg(), timeout_s=120)
        self.assertEqual(list(caught.exception.results), ["tt"])     # live: tt came back, ff did not
        self.assertEqual(list(caught.exception.failed), ["ff"])
        outs = self.replay(jobs)
        self.assertEqual([(out.unit.key, out.ok) for out in outs], [("tt", True), ("ff", False)])
        tt, ff = outs
        self.assertEqual(tt.values, {"t_trip": 0.125, "pgdg_end": 0.125})
        self.assertIn("stdout of tt/", tt.text())
        self.assertIn("klt corner status 'error'", ff.message)
        self.assertEqual((ff.values, ff.log_path), ({}, None))
        self.assertEqual({out.job_id for out in outs}, {"klt-sim-fake"})   # both rode the one job
        self.assertEqual({out.unit.key: out.values for out in outs if out.ok}, caught.exception.results)

    def test_an_absent_measurement_stays_absent_on_replay(self):
        self.mode("absent_meas")
        jobs = self.pair()
        live = runner.run_decks(jobs, self.control, 2, "batch", self.cfg(), timeout_s=120)
        outs = self.replay(jobs)
        self.assertTrue(all(out.ok for out in outs), [out.message for out in outs])
        for out in outs:                                  # t_trip never happened: absent, as run_decks read it
            self.assertEqual(out.absent, ["t_trip"])
            self.assertIsNone(out.values["t_trip"])
            self.assertEqual(out.values["pgdg_end"], live[out.unit.key]["pgdg_end"])
            self.assertNotIn("t_trip", runner.parse_bare_measurements(out.text()))
        strict = self.replay(jobs, tolerate_absent=False)
        self.assertTrue(all(not out.ok for out in strict))
        self.assertIn("klt corner status 'error'", strict[0].message)
        self.assertIn("without a value: t_trip", strict[0].message)

    def test_a_refused_request_is_read_from_its_retained_note(self):
        jobs = self.pair()
        os.environ["FAKE_KLT_REFUSE"] = "tt+1"
        self.addCleanup(os.environ.pop, "FAKE_KLT_REFUSE", None)
        self.mode("refuse_some")
        with self.assertRaises(runner.DecksFailed):
            runner.run_decks(jobs, self.control, 1, "batch", self.cfg(), timeout_s=120)
        outs = self.replay(jobs)
        self.assertEqual([out.ok for out in outs], [False, False])
        for out in outs:
            self.assertTrue(out.request_path.is_file())
            self.assertFalse(out.report_path.exists())
            self.assertIn("no report came back for this deck's request: klt sim refused or failed", out.message)
            self.assertIn("submission refused by the fleet", out.message)

    def test_a_condemned_report_and_a_deck_never_staged_are_each_not_ok_by_name(self):
        jobs = [("d_a", self.dwell()), ("d_b", self.dwell(temp=-40.0))]
        self.mode("mismatch")
        with self.assertRaises(runner.DecksFailed):
            # one worker: the second request is never staged after the first is condemned
            runner.run_decks(jobs, self.control, 1, "batch", self.cfg(), timeout_s=120)
        d_a, d_b = self.replay(jobs)
        self.assertFalse(d_a.ok)
        self.assertIn("runner_compatibility='mismatch'", d_a.message)
        self.assertTrue(d_a.report_path.is_file())
        self.assertFalse(d_b.ok)
        self.assertIn("no single retained request covers this deck's group", d_b.message)
        self.assertFalse(d_b.request_path.exists())

    def test_evidence_mixed_by_a_later_resubmission_is_refused_rather_than_guessed(self):
        jobs = self.pair()
        runner.run_decks(jobs, self.control, 2, "batch", self.cfg(), timeout_s=120)
        runner.run_decks(jobs[1:], self.control, 1, "batch", self.cfg(), timeout_s=120)   # ff on its own
        for out in self.replay(jobs):                            # the pair no longer holds one request
            self.assertFalse(out.ok)
            self.assertIn("no single retained request covers this deck's group", out.message)
        (ff,) = self.replay(jobs[1:])                            # the resubmission replays alone
        self.assertTrue(ff.ok, ff.message)
        self.assertEqual(ff.values, {"t_trip": 0.125, "pgdg_end": 0.125})

    def test_the_replay_plans_with_the_timeout_the_run_used(self):
        jobs = self.nine()
        runner.run_decks(jobs, self.control, 4, "batch", self.cfg(), timeout_s=120)   # one request of nine
        for out in self.replay(jobs, timeout_s=None):            # the default plans nine requests of one
            self.assertFalse(out.ok)
            self.assertIn("retained request does not match the planned group", out.message)

    def test_a_stage_directory_removed_since_the_run_leaves_its_decks_not_ok(self):
        jobs = self.pair()
        runner.run_decks(jobs, self.control, 2, "batch", self.cfg(), timeout_s=120)
        shutil.rmtree(self.root / "stage" / "tt+1")
        for out in self.replay(jobs):
            self.assertFalse(out.ok)
            self.assertIn("klt returned no raw log", out.message)
            self.assertEqual(out.job_id, "klt-sim-fake")

    def test_nothing_to_replay_and_a_duplicate_name(self):
        self.assertEqual(self.replay([]), [])
        with self.assertRaises(klt_batch.BatchIncompatible):
            self.replay([("d_a", self.dwell()), ("d_a", self.dwell())])
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
