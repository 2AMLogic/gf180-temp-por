#!/usr/bin/env python3
"""Tests `sim/pex/build_requests.py`: its swept-axis guard (#469), its derived
row rewrite, and its grouping (#877).

`build_requests.stage()` stages one `klt sim` request per (temperature,
supply) with `.param vdd_val` written into the body as a literal, so a staged
request must carry no swept supply/parameter axis at all. The guard that
enforced that named one request key, `corners.supply_v` -- an implementation
detail of `klt_batch._build_request`, which moved the lifted `.param` to
`corners.params` in #466. A key-specific guard goes dead the moment the key
moves, silently, and nothing covered it. These tests pin both keys.

The grouping goes through `klt_batch.group_units`, the harness's one home for
that rule, and that is what refuses a duplicate key. Until #877 `stage()`
carried its own copy of the grouping loop without the check, so a repeated
`--temps 27 27` staged every corner twice into one request (the same files as
`--temps 27`, "18 corners" printed for "9").

The guard and row-rewrite tests run on plain dict literals. The grouping
tests stand in for the PDK, the deck composer and the deck translator, so
none of them needs a PDK, ngspice, klt or network.

    python3 -m unittest discover -s sim/tests -v
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR / "pex"))

import build_requests  # noqa: E402
from testutil import fake_pdk  # noqa: E402

SLUG = "por-trip"


def request(**over) -> dict:
    """A staged request shaped like `klt_batch._stage`'s output, with only the
    keys this guard reads. `corners` carries the two axes `stage()` does mean
    to sweep (process, temperature); the supply is a body literal.
    """
    req = {
        "corners": {
            "process": [{"name": "tt", "sections": ["typical"]}],
            "temperature_c": [27.0],
        },
        "backend": "batch",
    }
    req["corners"].update(over.pop("corners", {}))
    req.update(over)
    return req


class RefuseSweptAxis(unittest.TestCase):
    def test_trips_on_a_supply_v_axis(self):
        """The pre-#466 key for a lifted `.param`."""
        req = request(corners={"supply_v": [4.5, 5.0, 5.5]})
        with self.assertRaises(SystemExit) as cm:
            build_requests.refuse_swept_axis(SLUG, req)
        self.assertIn(SLUG, str(cm.exception))
        self.assertIn("supply_v", str(cm.exception))

    def test_trips_on_a_params_axis(self):
        """The post-#466 key: the failure the old guard could not see."""
        req = request(corners={"params": {"vdd_val": [4.5, 5.0, 5.5]}})
        with self.assertRaises(SystemExit) as cm:
            build_requests.refuse_swept_axis(SLUG, req)
        self.assertIn(SLUG, str(cm.exception))
        self.assertIn("params", str(cm.exception))

    def test_trips_on_exclude(self):
        """A sparse-grid carve-out only exists when there is an axis to carve."""
        req = request(exclude=[{"temperature_c": -40.0, "supply_v": 5.5}])
        with self.assertRaises(SystemExit) as cm:
            build_requests.refuse_swept_axis(SLUG, req)
        self.assertIn(SLUG, str(cm.exception))
        self.assertIn("exclude", str(cm.exception))

    def test_passes_on_a_request_with_no_supply_axis(self):
        """What `stage()` actually emits today (`lift_params=()`)."""
        self.assertIsNone(build_requests.refuse_swept_axis(SLUG, request()))

    def test_passes_on_empty_axis_values(self):
        """Truthiness, unchanged from the inline check: an empty mapping or
        list carries no sweep, so it is not a refusal.
        """
        req = request(corners={"supply_v": [], "params": {}}, exclude=[])
        self.assertIsNone(build_requests.refuse_swept_axis(SLUG, req))

    def test_names_every_offending_axis(self):
        req = request(corners={"supply_v": [5.0], "params": {"vdd_val": [5.0]}},
                      exclude=[{"temperature_c": -40.0}])
        with self.assertRaises(SystemExit) as cm:
            build_requests.refuse_swept_axis(SLUG, req)
        for key in ("supply_v", "params", "exclude"):
            self.assertIn(key, str(cm.exception))


class RewriteDerivedRows(unittest.TestCase):
    """The derived `let`/`print` rows, in each shape `_build_request` stages."""

    ANALYSIS = "tran"

    def test_stepped_rows_are_left_as_staged(self):
        """A deck whose `.control` block reads a `.meas` result: the step's
        `raw_<name>` `expr` already reads it, so the top-level row keeps its
        `s1.raw_...` reference and no `.meas param` card is made (it could not
        reach the step's plot).
        """
        req = request(
            analysis_steps=[{"name": "s1", "analysis": {"kind": "tran", "args": "10u 55m"},
                             "measurements": []}],
            measurements=[{"name": "m_v_hys_mv", "expr": "s1.raw_m_v_hys_mv"}],
        )
        build_requests.rewrite_derived_rows(req)
        self.assertEqual(req["measurements"],
                         [{"name": "v_hys_mv", "expr": "s1.raw_m_v_hys_mv"}])

    def test_one_analysis_scalar_becomes_a_meas_param_card(self):
        req = request(
            analysis={"kind": self.ANALYSIS, "args": "10u 55m"},
            measurements=[{"name": "m_v_hys_mv", "expr": "(vpor_fall - vpor_rise) * 1000"}],
        )
        build_requests.rewrite_derived_rows(req)
        self.assertEqual(req["measurements"], [{
            "name": "v_hys_mv",
            "spice": ".meas tran v_hys_mv param='(vpor_fall - vpor_rise) * 1000'",
        }])

    def test_one_analysis_op_keeps_expr(self):
        """`op` has no sweep for a `.meas` card to search; klt refuses it."""
        req = request(
            analysis={"kind": "op", "args": ""},
            measurements=[{"name": "m_iq_ua", "expr": "-i(vsup) * 1e6"}],
        )
        build_requests.rewrite_derived_rows(req)
        self.assertEqual(req["measurements"], [{"name": "iq_ua", "expr": "-i(vsup) * 1e6"}])

    def test_one_analysis_vector_reduction_keeps_expr(self):
        req = request(
            analysis={"kind": self.ANALYSIS, "args": "10u 55m"},
            measurements=[{"name": "m_vdd_max", "expr": "maximum(v(vdd))"}],
        )
        build_requests.rewrite_derived_rows(req)
        self.assertEqual(req["measurements"], [{"name": "vdd_max", "expr": "maximum(v(vdd))"}])

    def test_card_rows_are_untouched(self):
        """A `.meas` card the deck wrote is the harness's, name included."""
        card = {"name": "vpor_rise", "spice": ".meas tran vpor_rise find v(vdd) at=1m",
                "limits": {"min": 2.2, "max": 3.0}}
        req = request(analysis={"kind": self.ANALYSIS, "args": "10u 55m"},
                      measurements=[card])
        build_requests.rewrite_derived_rows(req)
        self.assertEqual(req["measurements"], [card])

    def test_a_row_without_the_prefix_keeps_its_name(self):
        req = request(
            analysis_steps=[],
            measurements=[{"name": "vptat_post", "expr": "s1.raw_vptat_post"}],
        )
        build_requests.rewrite_derived_rows(req)
        self.assertEqual(req["measurements"],
                         [{"name": "vptat_post", "expr": "s1.raw_vptat_post"}])


class StageGrouping(unittest.TestCase):
    """`stage()` groups its units through `klt_batch.group_units` (#877)."""

    SLUG = "pex-group-tb"
    DUT = "dut"
    #: Two corners x three supplies, at each of two temperatures: the request
    #: directories in first-appearance order, and the temperature each holds.
    REQUESTS = (("T-40C_V2.97", -40.0), ("T-40C_V3.30", -40.0), ("T-40C_V3.63", -40.0),
                ("T27C_V2.97", 27.0), ("T27C_V3.30", 27.0), ("T27C_V3.63", 27.0))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.outdir = self.root / "out"
        tb_dir = self.root / "sim" / self.SLUG / "testbench"
        tb_dir.mkdir(parents=True)
        self.manifest = tb_dir / "tb.json"
        (tb_dir / "x.spice").write_text("* stand-in netlist\n")
        (tb_dir / "stimulus.spice").write_text("* stimulus fragment\n")
        self.write_temperatures([-40, 27])
        netlists = self.root / "netlist"
        netlists.mkdir()
        (netlists / f"{self.DUT}.spice").write_text("* stand-in DUT\n")
        pdk = fake_pdk(self.root / "gf180mcuD")
        for obj, name, value in (
            (build_requests, "REPO", self.root),
            (build_requests, "NETLIST_DIR", netlists),
            (build_requests, "find_pdk", lambda: pdk),
            (build_requests.runner, "compose_deck", lambda *_: self.SLUG),
            (build_requests.klt_batch, "translate_deck", self.translate),
            (build_requests.klt_batch, "compat_init_lines", lambda: ()),
        ):
            patcher = mock.patch.object(obj, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def write_temperatures(self, temps):
        """The bench's own temperature list, used when `--temps` is not."""
        self.manifest.write_text(json.dumps({
            "name": self.SLUG, "netlist": "x.spice", "measure": {"vout": "v(out)"},
            "corners": ["tt", "ss"], "temperatures_c": temps,
        }))

    @staticmethod
    def translate(text, *, key, log_path, deck_dir, **_):
        """A unit with the shape the real translator gives a PEX deck: the
        temperature and the supply are body literals, so the units that share
        them share a body -- which is what puts them in one request."""
        process, temp, vdd = build_requests.corners_mod.parse_corner_id(key)
        return build_requests.klt_batch.BatchUnit(
            key=key, log_path=log_path, temp_c=temp, process=(process,),
            body=f'.include "{deck_dir}/tb_pex.spice"\n'
                 f".param temp_c={temp:g}\n.param vdd_val={vdd}\n",
            lifted=(), analysis=("tran", "0 1"),
            measurements=(("vout", "spice", ".meas tran vout find v(out) at=1"),),
            init=(),
        )

    def stage(self, temps):
        """`stage()`'s return value, its per-request print captured."""
        with contextlib.redirect_stdout(io.StringIO()):
            return build_requests.stage(self.SLUG, self.outdir, temps, self.DUT)

    def main(self, *temps):
        """The CLI's exit code, with what it printed to stderr."""
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["build_requests.py", str(self.outdir), self.SLUG,
                                             "--dut", self.DUT, "--temps", *temps]), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = build_requests.main()
        return rc, err.getvalue()

    def request_files(self):
        """Every `request.json` under the slug's stage root, sorted."""
        req = self.outdir / self.SLUG / "req"
        return sorted(p.relative_to(req).as_posix()
                      for p in req.rglob("request.json")) if req.is_dir() else []

    def test_one_request_per_temperature_and_supply(self):
        """The requests the local loop produced before #877, unchanged: the
        groups in first-appearance order, each one temperature's process x
        supply row, with the stimulus inlined and the DUT beside it."""
        paths = self.stage([-40, 27])
        self.assertEqual([p.parent.name for p in paths], [n for n, _ in self.REQUESTS])
        for p, (_, temp) in zip(paths, self.REQUESTS):
            req = json.loads(p.read_text())
            self.assertEqual(req["corners"]["temperature_c"], [temp])
            self.assertEqual([c["name"] for c in req["corners"]["process"]], ["tt", "ss"])
            self.assertEqual([m["name"] for m in req["measurements"]], ["vout"])
            self.assertEqual(req["backend"], "batch")
            body = (p.parent / "body.spice").read_text()
            self.assertTrue(body.startswith('* stimulus fragment\n\n.include "dut.spice"\n'), body)
            self.assertNotIn("tb_pex.spice", body)
            self.assertEqual((p.parent / "dut.spice").read_text(), "* stand-in DUT\n")

    def snapshot(self):
        """Path -> bytes of everything under the slug's request root."""
        req = self.outdir / self.SLUG / "req"
        return {p.relative_to(req).as_posix(): p.read_bytes()
                for p in req.rglob("*") if p.is_file()}

    def assert_rejected_group_writes_nothing(self, translate, message):
        """A refusal through `stage()`, into fresh output and then over a
        prior good staging of the same directory."""
        refused = mock.patch.object(build_requests.klt_batch, "translate_deck", translate)
        with refused, self.assertRaises(SystemExit) as cm:
            self.stage([27])
        self.assertIn(message, str(cm.exception))
        self.assertEqual(self.snapshot(), {})
        self.stage([27])
        before = self.snapshot()
        self.assertIn("T27C_V2.97/request.json", before)
        self.assertIn("T27C_V2.97/body.spice", before)
        with refused, self.assertRaises(SystemExit):
            self.stage([27])
        self.assertEqual(self.snapshot(), before)

    def test_a_swept_axis_refusal_writes_nothing(self):
        def lifted(text, **kw):
            return replace(self.translate(text, **kw), lifted=(("vdd_val", 3.3),))

        self.assert_rejected_group_writes_nothing(lifted, "unexpected swept axis")

    def test_a_missing_stimulus_include_writes_nothing(self):
        def bare(text, **kw):
            unit = self.translate(text, **kw)
            return replace(unit, body=unit.body.split("\n", 1)[1])

        self.assert_rejected_group_writes_nothing(bare, "expected one include of tb_pex.spice")

    def test_a_repeated_temperature_is_refused_before_any_request_is_written(self):
        with self.assertRaises(build_requests.klt_batch.BatchIncompatible) as cm:
            self.stage([27, 27])
        self.assertIn("duplicate unit keys", str(cm.exception))
        self.assertEqual(self.request_files(), [])

    def test_a_bench_temperature_listed_twice_is_refused_the_same_way(self):
        """`--temps` is one way a repeat reaches the grid; the bench's own
        list, used when `--temps` is not given, is the other."""
        self.write_temperatures([27, 27])
        with self.assertRaises(build_requests.klt_batch.BatchIncompatible):
            self.stage(None)
        self.assertEqual(self.request_files(), [])

    def test_the_cli_reports_the_refusal_as_one_line(self):
        rc, err = self.main("27", "27")
        self.assertEqual(rc, build_requests.EXIT_ENVIRONMENT)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith(f"error: {self.SLUG}: duplicate unit keys"), err)
        self.assertEqual(self.request_files(), [])

    def test_the_cli_stages_an_unrepeated_grid(self):
        rc, err = self.main("-40", "27")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(self.request_files(), [f"{n}/request.json" for n, _ in self.REQUESTS])


if __name__ == "__main__":
    unittest.main()
