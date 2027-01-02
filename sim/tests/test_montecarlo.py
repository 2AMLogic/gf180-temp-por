#!/usr/bin/env python3
"""Unit tests for the Monte Carlo mismatch harness (issue #15).

No PDK and no ngspice required -- these test deck composition, binding-point
parsing, seed assignment and the summarization/derivation math, exactly the
same "no PDK required" bar sim/tests/test_harness.py holds itself to.

    python3 -m unittest discover -s sim/tests -v
"""

from __future__ import annotations

import importlib.util
import json
import math
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import (  # noqa: E402
    evidence_store, klt_batch, mc_report, montecarlo, testbench,
)
from harness.montecarlo import BindingPoint, ManifestError, McPoint  # noqa: E402
from harness.runner import PointResult, parse_measurements  # noqa: E402
from testutil import (  # noqa: E402
    fake_klt_get, fake_pdk, fetch_logs_through, published, stored_manifest,
)


class BindingPointTests(unittest.TestCase):
    def _write_tb(self, tmp: Path, mc: dict) -> testbench.Testbench:
        tb_dir = tmp / "an-mc-experiment" / "testbench"
        tb_dir.mkdir(parents=True)
        (tb_dir / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        manifest = {
            "name": "x",
            "netlist": "x.spice",
            "measure": {"vout": "v(out)"},
            "mc": mc,
        }
        import json

        (tb_dir / "tb.json").write_text(json.dumps(manifest))
        return testbench.load(tb_dir)

    def test_missing_mc_block_is_rejected(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tb_dir = Path(tmp) / "plain" / "testbench"
            tb_dir.mkdir(parents=True)
            (tb_dir / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
            import json

            (tb_dir / "tb.json").write_text(
                json.dumps({"name": "x", "netlist": "x.spice", "measure": {"vout": "v(out)"}})
            )
            tb = testbench.load(tb_dir)
            with self.assertRaises(ManifestError):
                montecarlo.load_binding_points(tb)

    def test_binding_points_resolve_named_corners(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tb = self._write_tb(
                Path(tmp),
                {
                    "n": 500,
                    "seed_base": 1,
                    "binding_points": [
                        {"label": "a", "corner": "ss", "temp_c": -40, "vdd": 3.63},
                        {"label": "b", "corner": "bjt_ff", "temp_c": 125, "vdd": 2.97},
                    ],
                },
            )
            points = montecarlo.load_binding_points(tb)
            self.assertEqual([p.label for p in points], ["a", "b"])
            self.assertEqual(points[0].corner.name, "ss")
            self.assertEqual(points[1].corner.name, "bjt_ff")

    def test_unknown_corner_is_rejected(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tb = self._write_tb(
                Path(tmp),
                {"binding_points": [{"label": "a", "corner": "nope", "temp_c": 27, "vdd": 3.3}]},
            )
            with self.assertRaises(ManifestError):
                montecarlo.load_binding_points(tb)

    def test_duplicate_labels_are_rejected(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tb = self._write_tb(
                Path(tmp),
                {
                    "binding_points": [
                        {"label": "a", "corner": "tt", "temp_c": 27, "vdd": 3.3},
                        {"label": "a", "corner": "ss", "temp_c": -40, "vdd": 3.63},
                    ]
                },
            )
            with self.assertRaises(ManifestError):
                montecarlo.load_binding_points(tb)


class GridTests(unittest.TestCase):
    def setUp(self):
        from harness.corners import CORNERS

        self.bp = [
            BindingPoint(label="a", corner=CORNERS["tt"], temp_c=-40.0, vdd=2.97),
            BindingPoint(label="b", corner=CORNERS["ss"], temp_c=125.0, vdd=3.63),
        ]

    def test_below_floor_n_is_rejected_by_default(self):
        with self.assertRaises(ManifestError):
            montecarlo.build_mc_grid(self.bp, n=5, seed_base=1)

    def test_no_write_debugging_allows_a_small_n(self):
        points = montecarlo.build_mc_grid(self.bp, n=5, seed_base=1, enforce_min=False)
        self.assertEqual(len(points), 10)

    def test_grid_has_n_samples_per_binding_point(self):
        points = montecarlo.build_mc_grid(self.bp, n=500, seed_base=1)
        self.assertEqual(len(points), 1000)
        self.assertEqual(sum(1 for p in points if p.label == "a"), 500)
        self.assertEqual(sum(1 for p in points if p.label == "b"), 500)

    def test_seeds_are_unique_across_the_whole_grid(self):
        points = montecarlo.build_mc_grid(self.bp, n=500, seed_base=1)
        seeds = {p.seed for p in points}
        self.assertEqual(len(seeds), len(points))

    def test_seed_is_a_pure_function_of_seed_base(self):
        """Re-running the same manifest with the same seed_base reproduces
        the identical sample set -- what the record's Statistical
        convention field promises."""
        first = montecarlo.build_mc_grid(self.bp, n=500, seed_base=42)
        second = montecarlo.build_mc_grid(self.bp, n=500, seed_base=42)
        self.assertEqual([p.seed for p in first], [p.seed for p in second])

    def test_corner_id_is_unique_and_traceable(self):
        points = montecarlo.build_mc_grid(self.bp, n=500, seed_base=1)
        ids = {p.corner_id for p in points}
        self.assertEqual(len(ids), len(points))
        self.assertIn("a_tt_-40c_2.97v_s0000", ids)
        self.assertIn("b_ss_125c_3.63v_s0499", ids)


class BatchGroupTests(unittest.TestCase):
    """How a sample is packed into a fleet request (``run_mc.py
    --max-draws-per-job``)."""

    @staticmethod
    def point(label: str, sample: int) -> McPoint:
        return McPoint(label=label, corner=None, temp_c=27.0, vdd=3.3, sample=sample, seed=sample)

    def test_without_a_split_the_group_is_the_binding_point(self):
        self.assertEqual(montecarlo.batch_group(self.point("vth-rise-max", 499)), "vth-rise-max")

    def test_a_split_packs_in_sample_order_and_counts_parts_from_one(self):
        groups = [montecarlo.batch_group(self.point("a", i), 250) for i in (0, 249, 250, 499)]
        self.assertEqual(groups, ["a-part01", "a-part01", "a-part02", "a-part02"])

    def test_a_split_never_mixes_binding_points(self):
        self.assertNotEqual(montecarlo.batch_group(self.point("a", 0), 250),
                            montecarlo.batch_group(self.point("b", 0), 250))

    def test_a_part_larger_than_the_point_is_one_request(self):
        groups = {montecarlo.batch_group(self.point("a", i), 500) for i in range(500)}
        self.assertEqual(groups, {"a-part01"})

    def test_draws_per_job_must_be_a_positive_whole_number(self):
        for bad in (0, -1, True, 2.5, "250"):
            with self.subTest(bad=bad), self.assertRaises(montecarlo.ManifestError):
                montecarlo.check_draws_per_job(bad)
        self.assertEqual(montecarlo.check_draws_per_job(250), 250)


class ParseSampleIdTests(unittest.TestCase):
    """montecarlo.parse_sample_id mirrors corners.parse_corner_id: the
    harness owns McPoint.corner_id's forward direction, so it owns the
    inverse too -- analysis scripts must not hand-roll their own."""

    def setUp(self):
        from harness.corners import CORNERS

        self.bp = [
            BindingPoint(label="temp_lo_vdd_lo", corner=CORNERS["tt"], temp_c=-40.0, vdd=2.97),
            BindingPoint(label="vth-rise-max", corner=CORNERS["bjt_ff"], temp_c=125.0, vdd=3.63),
            BindingPoint(label="temp_frac", corner=CORNERS["ss"], temp_c=1e-5, vdd=3.30),
        ]

    def test_parse_sample_id_splits_the_ratified_naming(self):
        self.assertEqual(
            montecarlo.parse_sample_id("temp_lo_vdd_lo_tt_-40c_2.97v_s0000"),
            ("temp_lo_vdd_lo", "tt", -40.0, "2.97", 0),
        )
        self.assertEqual(
            montecarlo.parse_sample_id("vth-rise-max_bjt_ff_125c_3.63v_s0499"),
            ("vth-rise-max", "bjt_ff", 125.0, "3.63", 499),
        )

    def test_parse_sample_id_returns_the_supply_verbatim(self):
        """The supply stays a string, same contract as parse_corner_id."""
        self.assertEqual(
            montecarlo.parse_sample_id("a_tt_27c_3.3v_s1"),
            ("a", "tt", 27.0, "3.3", 1),
        )

    def test_parse_sample_id_round_trips_every_point_of_an_mc_grid(self):
        """The parser is the exact inverse of McPoint.corner_id."""
        points = montecarlo.build_mc_grid(self.bp, n=500, seed_base=1)
        self.assertEqual(len(points), 1500)
        for point in points:
            with self.subTest(corner_id=point.corner_id):
                parsed = montecarlo.parse_sample_id(point.corner_id)
                self.assertIsNotNone(parsed)
                label, process, temp_c, supply, sample = parsed
                self.assertEqual(label, point.label)
                self.assertEqual(process, point.corner.name)
                self.assertAlmostEqual(temp_c, point.temp_c)
                self.assertAlmostEqual(float(supply), point.vdd)
                self.assertEqual(sample, point.sample)

    def test_parse_sample_id_round_trips_with_known_labels(self):
        points = montecarlo.build_mc_grid(self.bp, n=500, seed_base=1)
        labels = [b.label for b in self.bp]
        for point in points:
            with self.subTest(corner_id=point.corner_id):
                parsed = montecarlo.parse_sample_id(point.corner_id, labels)
                self.assertIsNotNone(parsed)
                label, _process, _temp_c, _supply, sample = parsed
                self.assertEqual(label, point.label)
                self.assertEqual(sample, point.sample)

    def test_known_labels_resolve_an_ambiguous_split_the_manifest_way(self):
        """`a` + `b_tt` and `a_b` + `tt` both match the shape; the manifest's
        label list, not a greedy guess, decides (signoff/yield_samples.py
        passes exactly these labels)."""
        parsed = montecarlo.parse_sample_id("a_b_tt_27c_3.30v_s7", ["a", "a_b"])
        self.assertEqual(parsed, ("a_b", "tt", 27.0, "3.30", 7))
        parsed = montecarlo.parse_sample_id("a_b_tt_27c_3.30v_s7", ["a"])
        self.assertEqual(parsed, ("a", "b_tt", 27.0, "3.30", 7))

    def test_known_labels_recover_a_compound_label_before_a_short_corner(self):
        """``sensor_bjt`` + ``ff`` splits two ways (``sensor`` + ``bjt_ff``
        also names a known corner); the manifest's label list picks the
        intended pair, the way analyze_breakdown.load_samples passes the
        record's own binding points."""
        parsed = montecarlo.parse_sample_id("sensor_bjt_ff_25c_3.30v_s0000", ["sensor_bjt"])
        self.assertEqual(parsed, ("sensor_bjt", "ff", 25.0, "3.30", 0))

    def test_parse_sample_id_accepts_exponent_notation_temperatures(self):
        """``:g`` writes a small temp as ``1e-05``; both parsing paths must
        read back what the formatter wrote (breakdown and signoff both
        parse ids off disk)."""
        self.assertEqual(
            montecarlo.parse_sample_id("test_tt_1e-05c_3.30v_s0000"),
            ("test", "tt", 1e-05, "3.30", 0),
        )
        self.assertEqual(
            montecarlo.parse_sample_id("test_tt_1e-05c_3.30v_s0000", ["test"]),
            ("test", "tt", 1e-05, "3.30", 0),
        )
        self.assertEqual(
            montecarlo.parse_sample_id("test_tt_1.23457e+06c_3.30v_s0000", ["test"]),
            ("test", "tt", 1.23457e06, "3.30", 0),
        )

    def test_parse_sample_id_returns_none_for_foreign_ids(self):
        """Callers skip names in other shapes instead of catching an exception."""
        for foreign in (
            "",
            "tt_27c_3.30v",  # a plain PVT corner id, not an MC sample id
            "tt_27c_3v_s7",  # supply needs a decimal point
            "a_tt_27c_3.30v",  # no sample index
            "a_tt_27c_3.30v_s",  # sample index is empty
            "summary.json",
            "20260802-082345-989ce7a",
        ):
            with self.subTest(stem=foreign):
                self.assertIsNone(montecarlo.parse_sample_id(foreign))
                self.assertIsNone(montecarlo.parse_sample_id(foreign, ["a"]))

    def test_parse_sample_id_returns_none_when_no_known_label_matches(self):
        self.assertIsNone(montecarlo.parse_sample_id("nope_tt_27c_3.30v_s7", ["a", "b"]))


class LoadSamplesTests(unittest.TestCase):
    """``load_samples`` reads a record's raw logs back through the one stem
    parser and the one derive-hook registry (#734) -- the loader both
    ``signoff/yield_samples.py`` and ``analyze_breakdown.py`` used to
    hand-roll, each with its own idea of what to do with a stray stem.
    """

    RECORD_ID = "rec1"
    BINDING_POINTS = [
        {"label": "a", "corner": "tt", "temp_c": 27, "vdd": 3.3},
        {"label": "b", "corner": "ss", "temp_c": -40, "vdd": 3.63},
    ]
    TRIM_INPUTS = {
        "vptat25_v": 4.3e-3 * 298.15,
        "vptattgt_v": 4.3e-3 * 233.15 + 0.02,
        "vtktgt_k": 233.15,
    }

    def _experiment(
        self, tmp: Path, mc: dict, logs: dict[str, str], *, corners: Path | None = None
    ) -> testbench.Testbench:
        """A minimal MC experiment on disk: ``testbench/tb.json`` plus one
        ``corners/<record-id>/<sample-id>.log`` per entry in ``logs``."""
        experiment = tmp / "an-mc-experiment"
        tb_dir = experiment / "testbench"
        tb_dir.mkdir(parents=True)
        (tb_dir / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (tb_dir / "tb.json").write_text(
            json.dumps({"name": "x", "netlist": "x.spice", "measure": {"vout": "v(out)"}, "mc": mc})
        )
        log_dir = (corners or experiment / "corners") / self.RECORD_ID
        log_dir.mkdir(parents=True)
        for stem, text in logs.items():
            (log_dir / f"{stem}.log").write_text(text)
        return testbench.load(tb_dir)

    @staticmethod
    def _log(**measurements: float) -> str:
        return "".join(f"m_{name} = {value}\n" for name, value in measurements.items())

    def test_samples_are_grouped_by_label_and_ordered_by_sample_index(self):
        # Lexical stem order (s1, s10, s2) is not sample order.
        with tempfile.TemporaryDirectory() as tmp:
            tb = self._experiment(
                Path(tmp),
                {"binding_points": self.BINDING_POINTS},
                {
                    "a_tt_27c_3.30v_s10": self._log(vout=10.0),
                    "a_tt_27c_3.30v_s2": self._log(vout=2.0),
                    "b_ss_-40c_3.63v_s0": self._log(vout=0.0),
                    "a_tt_27c_3.30v_s1": self._log(vout=1.0),
                },
            )
            out = montecarlo.load_samples(tb, self.RECORD_ID)
        self.assertEqual(list(out), ["a", "b"])  # every manifest label, in manifest order
        self.assertEqual([s.sample for s in out["a"]], [1, 2, 10])
        self.assertEqual([s.measurements["vout"] for s in out["a"]], [1.0, 2.0, 10.0])
        self.assertEqual(
            out["a"][0],
            montecarlo.LoadedSample(
                label="a",
                corner="tt",
                temp_c=27.0,
                supply="3.30",  # verbatim, the way parse_sample_id returns it
                sample=1,
                measurements={"vout": 1.0},
            ),
        )
        self.assertEqual([s.sample for s in out["b"]], [0])

    def test_a_binding_point_that_left_no_log_comes_back_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            tb = self._experiment(
                Path(tmp),
                {"binding_points": self.BINDING_POINTS},
                {"a_tt_27c_3.30v_s0": self._log(vout=1.0)},
            )
            out = montecarlo.load_samples(tb, self.RECORD_ID)
        self.assertEqual(list(out), ["a", "b"])
        self.assertEqual(out["b"], [])

    def test_the_manifest_derive_hook_is_applied_per_sample(self):
        mc = {"binding_points": self.BINDING_POINTS, "derive": "temp_trim"}
        with tempfile.TemporaryDirectory() as tmp:
            tb = self._experiment(Path(tmp), mc, {"a_tt_27c_3.30v_s0": self._log(**self.TRIM_INPUTS)})
            out = montecarlo.load_samples(tb, self.RECORD_ID)
        self.assertEqual(
            out["a"][0].measurements,
            {**self.TRIM_INPUTS, **montecarlo.derive_temp_trim(self.TRIM_INPUTS)},
        )

    def test_without_a_derive_hook_nothing_is_derived(self):
        with tempfile.TemporaryDirectory() as tmp:
            tb = self._experiment(
                Path(tmp),
                {"binding_points": self.BINDING_POINTS},
                {"a_tt_27c_3.30v_s0": self._log(**self.TRIM_INPUTS)},
            )
            out = montecarlo.load_samples(tb, self.RECORD_ID)
        self.assertEqual(out["a"][0].measurements, self.TRIM_INPUTS)

    def test_an_unknown_derive_hook_is_rejected_before_any_log_is_read(self):
        # No logs at all under corners/: the manifest error still wins, so
        # the hook is resolved once up front rather than per sample.
        mc = {"binding_points": self.BINDING_POINTS, "derive": "not-a-real-hook"}
        with tempfile.TemporaryDirectory() as tmp:
            tb = self._experiment(Path(tmp), mc, {})
            with self.assertRaises(ManifestError):
                montecarlo.load_samples(tb, self.RECORD_ID)

    def test_strict_rejects_a_stem_no_binding_point_accounts_for(self):
        with tempfile.TemporaryDirectory() as tmp:
            tb = self._experiment(
                Path(tmp),
                {"binding_points": self.BINDING_POINTS},
                {
                    "a_tt_27c_3.30v_s0": self._log(vout=1.0),
                    "zz_tt_27c_3.30v_s0": self._log(vout=2.0),
                },
            )
            with self.assertRaisesRegex(ValueError, "zz_tt_27c_3.30v_s0"):
                montecarlo.load_samples(tb, self.RECORD_ID)

    def test_duplicate_index_is_rejected_in_strict_mode_and_keeps_first_in_lenient_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            tb = self._experiment(
                Path(tmp),
                {"binding_points": self.BINDING_POINTS},
                {
                    "a_tt_27c_3.30v_s1": self._log(vout=1.0),
                    "a_tt_27c_3.30v_s01": self._log(vout=2.0),
                },
            )
            with self.assertRaisesRegex(ValueError, "sample 1"):
                montecarlo.load_samples(tb, self.RECORD_ID)
            out = montecarlo.load_samples(tb, self.RECORD_ID, strict=False)
        # load_points reads s01 before s1 in filename order.
        self.assertEqual([(s.sample, s.measurements) for s in out["a"]], [(1, {"vout": 2.0})])

    def test_lenient_skips_foreign_stems_and_empty_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tb = self._experiment(
                Path(tmp),
                {"binding_points": self.BINDING_POINTS},
                {
                    "a_tt_27c_3.30v_s0": self._log(vout=1.0),
                    "a_tt_27c_3.30v_s1": "* nothing measurable came out of this one\n",
                    "zz_tt_27c_3.30v_s2": self._log(vout=2.0),
                },
            )
            out = montecarlo.load_samples(tb, self.RECORD_ID, strict=False)
        self.assertEqual([s.sample for s in out["a"]], [0])

    def test_a_caller_may_point_at_another_corners_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            elsewhere = Path(tmp) / "elsewhere"
            tb = self._experiment(
                Path(tmp),
                {"binding_points": self.BINDING_POINTS},
                {"a_tt_27c_3.30v_s0": self._log(vout=1.0)},
                corners=elsewhere,
            )
            with self.assertRaises(FileNotFoundError):
                montecarlo.load_samples(tb, self.RECORD_ID)
            out = montecarlo.load_samples(tb, self.RECORD_ID, corners_dir=elsewhere)
        self.assertEqual(len(out["a"]), 1)

    def test_errors_is_passed_through_to_the_log_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            tb = self._experiment(
                Path(tmp),
                {"binding_points": self.BINDING_POINTS},
                {"a_tt_27c_3.30v_s0": self._log(vout=1.0)},
            )
            # A hand note with a non-UTF-8 degree sign beside the samples.
            log_dir = tb.directory.parent / "corners" / self.RECORD_ID
            (log_dir / "a_tt_27c_3.30v_s1.log").write_bytes(b"\xb0\n")
            with self.assertRaises(UnicodeDecodeError):
                montecarlo.load_samples(tb, self.RECORD_ID)
            out = montecarlo.load_samples(tb, self.RECORD_ID, errors="replace", strict=False)
        self.assertEqual([s.sample for s in out["a"]], [0])

    def test_a_record_whose_logs_are_only_in_the_artifact_store_is_fetched(self):
        """#765: nothing committed under the experiment's own ``corners/``,
        but a manifest naming the samples in the store."""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        tb = self._experiment(
            root / "sim",
            {"binding_points": self.BINDING_POINTS},
            {},
            corners=root / "elsewhere",
        )
        log = "a_tt_27c_3.30v_s0.log"
        manifest = root / evidence_store.manifest_relpath("an-mc-experiment", self.RECORD_ID)
        manifest.parent.mkdir(parents=True)
        manifest.write_text(
            stored_manifest("an-mc-experiment", self.RECORD_ID, {log: self._log(vout=1.0)})
        )
        run = fake_klt_get(
            {f"an-mc-experiment/{self.RECORD_ID}/corners/{log}": self._log(vout=1.0)}
        )
        with patch.object(evidence_store, "fetch_logs", fetch_logs_through(run)):
            out = montecarlo.load_samples(tb, self.RECORD_ID)
        self.assertEqual(
            [(s.label, s.sample, s.measurements) for s in out["a"]],
            [("a", 0, {"vout": 1.0})],
        )
        self.assertEqual(out["b"], [])
        self.assertFalse((tb.directory.parent / "corners").exists())
        self.assertEqual(
            [p.name for p in (root / "sim" / ".work").rglob("*.log")], [log]
        )


class DeckCompositionTests(unittest.TestCase):
    def setUp(self):
        import json
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        tb_dir = root / "tb"
        tb_dir.mkdir()
        (tb_dir / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (tb_dir / "tb.json").write_text(
            json.dumps(
                {
                    "name": "x",
                    "netlist": "x.spice",
                    "measure": {"vout": "v(out)"},
                    "analyses": ["dc temp %(temp_c)g %(temp_c)g 1"],
                    "mc": {
                        "n": 500,
                        "seed_base": 1,
                        "binding_points": [{"label": "a", "corner": "ss", "temp_c": -40, "vdd": 3.63}],
                    },
                }
            )
        )
        self.tb = testbench.load(tb_dir)
        self.pdk = fake_pdk(root / "gf180mcuD")
        self.point = montecarlo.build_mc_grid(
            montecarlo.load_binding_points(self.tb), n=500, seed_base=1
        )[0]
        self.deck = montecarlo.compose_mc_deck(self.tb, self.pdk, self.point)

    def test_mismatch_override_follows_the_lib_includes(self):
        """Load-bearing ordering: ngspice keeps the LAST duplicate .param,
        and design.ngspice's own sw_stat_mismatch=0 lives inside the
        .include -- see montecarlo.py's module docstring."""
        lib_at = self.deck.index("sm141064.ngspice")
        override_at = self.deck.index(".param sw_stat_mismatch=1")
        self.assertLess(lib_at, override_at)

    def test_seed_option_is_set(self):
        self.assertIn(f".option seed={self.point.seed}", self.deck)

    def test_analysis_line_gets_percent_formatted(self):
        self.assertIn("dc temp -40 -40 1", self.deck)
        self.assertNotIn("%(temp_c)g", self.deck)

    def test_process_corner_sections_are_the_named_deterministic_bundle(self):
        for section in self.point.corner.sections:
            self.assertIn(f'sm141064.ngspice" {section}', self.deck)

    def test_deck_still_sets_the_pvt_point(self):
        self.assertIn(".param vdd_val=3.63", self.deck)
        self.assertIn(".temp -40", self.deck)

    def test_deck_tail_is_the_shared_control_block(self):
        """The measurement tail is ``runner.deck_control_block()``'s exact
        shape (#597): the shared settings lines, the indented body, then
        ``.endc`` / ``.end``."""
        self.assertTrue(
            self.deck.endswith(
                ".control\n"
                "set numdgt=10\n"
                "set noaskquit\n"
                "  dc temp -40 -40 1\n"
                "  let m_vout = v(out)\n"
                "  print m_vout\n"
                ".endc\n"
                ".end\n"
            ),
            "MC deck tail drifted off deck_control_block()'s shape "
            f"(#597); tail now:\n{self.deck[-300:]}",
        )

    def test_fleet_deck_is_the_local_deck_with_its_files_respelled_for_transport(self):
        """#767: a ``klt sim`` deck-list request ships the deck byte-for-byte
        and cannot stage an absolute include, so the fleet deck is the local
        deck with the PDK files named through ``$PDK_ROOT`` and the fragment
        by its bare name -- and not one other line different."""
        fleet = montecarlo.compose_mc_deck_for_fleet(self.tb, self.pdk, self.point)
        local, shipped = self.deck.splitlines(), fleet.splitlines()
        self.assertEqual(len(local), len(shipped))
        self.assertEqual([a for a, b in zip(local, shipped) if a != b],
                         [f'.include "{self.pdk.design_include}"']
                         + [f'.lib "{self.pdk.model_lib}" {s}' for s in self.point.corner.sections]
                         + [f'.include "{self.tb.netlist}"'])
        self.assertEqual([b for a, b in zip(local, shipped) if a != b],
                         ['.include "$PDK_ROOT/gf180mcuD/libs.tech/ngspice/design.ngspice"']
                         + [f'.lib "$PDK_ROOT/gf180mcuD/libs.tech/ngspice/sm141064.ngspice" {s}'
                            for s in self.point.corner.sections]
                         + [f'.include "{self.tb.netlist.name}"'])
        self.assertIn(f".option seed={self.point.seed}", fleet)

    def test_fleet_deck_refuses_the_design_include_as_the_testbench(self):
        self.tb.netlist = self.pdk.design_include
        with self.assertRaisesRegex(klt_batch.BatchIncompatible, "design include"):
            montecarlo.compose_mc_deck_for_fleet(self.tb, self.pdk, self.point)


class DeriveTempTrimTests(unittest.TestCase):
    def test_zero_curvature_zero_die_gives_only_quantisation(self):
        # K25 = vptat25_v / 298.15; pick vptattgt_v so curvature is exactly 0.
        t_k = 233.15  # -40 C
        k25 = 4.3e-3
        vptat25 = k25 * 298.15
        vptattgt = k25 * t_k
        out = montecarlo.derive_temp_trim(
            {"vptat25_v": vptat25, "vptattgt_v": vptattgt, "vtktgt_k": t_k}
        )
        self.assertAlmostEqual(out["terr_trim_c"], (montecarlo.TRIM_LSB_FRAC / 2.0) * t_k)

    def test_missing_inputs_return_empty(self):
        self.assertEqual(montecarlo.derive_temp_trim({"vptat25_v": 1.0}), {})

    def test_derive_hook_dispatch_updates_results_in_place(self):
        results = [
            PointResult(
                point=McPoint(label="a", corner=None, temp_c=-40.0, vdd=3.63, sample=0, seed=1),
                status="ok",
                measurements={"vptat25_v": 1.283, "vptattgt_v": 1.0, "vtktgt_k": 233.15},
            )
        ]

        class _FakeTb:
            mc = {"derive": "temp_trim"}

        added = montecarlo.apply_derive_hook(_FakeTb(), results)
        self.assertIn("terr_trim_c", added)
        self.assertIn("terr_trim_c", results[0].measurements)

    def test_unknown_hook_is_rejected(self):
        class _FakeTb:
            mc = {"derive": "not-a-real-hook"}

        with self.assertRaises(ManifestError):
            montecarlo.apply_derive_hook(_FakeTb(), [])


class TempTrimTermsTests(unittest.TestCase):
    def test_design_table_uses_the_corner_temperature_for_each_half_step(self):
        logs = SIM_DIR / "temp-core-designer-check" / "corners" / "20260731-230435-80f0981"
        design_rows = (SIM_DIR.parent / "design" / "temp_core.md").read_text().splitlines()
        v25 = parse_measurements((logs / "bjt_ff_25c_3.30v.log").read_text())["vptat"]
        for temp_c in (-40, 125):
            corner = f"bjt_ff_{temp_c}c_3.30v"
            with self.subTest(corner=corner):
                vptat = parse_measurements((logs / f"{corner}.log").read_text())["vptat"]
                terms = montecarlo.temp_trim_terms(v25, vptat, temp_c + 273.15)
                rows = [line for line in design_rows if line.startswith(f"| `{corner}` |")]
                self.assertEqual(len(rows), 1, f"expected one design table row for {corner}")
                values = [float(cell) for cell in rows[0].split("|")[2:-1]]
                self.assertEqual(len(values), 3)
                for published, derived in zip(values, (terms.curvature_c, terms.quant_c, terms.total_c)):
                    self.assertAlmostEqual(published, derived, places=3)

    def test_terms_agree_with_derive_temp_trim(self):
        t_k = 233.15  # -40 C
        k25 = 4.3e-3
        vptat25 = k25 * 298.15
        vptattgt = k25 * t_k + 0.02  # nonzero curvature
        terms = montecarlo.temp_trim_terms(vptat25, vptattgt, t_k)
        out = montecarlo.derive_temp_trim(
            {"vptat25_v": vptat25, "vptattgt_v": vptattgt, "vtktgt_k": t_k}
        )
        self.assertAlmostEqual(terms.k25, k25)
        self.assertAlmostEqual(terms.total_c, out["terr_trim_c"])
        self.assertAlmostEqual(terms.k25 * 1e3, out["k25_derived_mvk"])

    def test_decomposition_adds_in_the_worse_direction(self):
        t_k = 398.15  # 125 C
        k25 = 4.3e-3
        vptat25 = k25 * 298.15
        for vptattgt in (k25 * t_k + 0.02, k25 * t_k - 0.02):
            terms = montecarlo.temp_trim_terms(vptat25, vptattgt, t_k)
            self.assertAlmostEqual(terms.quant_c, (montecarlo.TRIM_LSB_FRAC / 2.0) * t_k)
            self.assertAlmostEqual(terms.curvature_c, vptattgt / k25 - t_k)
            self.assertAlmostEqual(
                terms.total_c,
                terms.curvature_c
                + (terms.quant_c if terms.curvature_c >= 0 else -terms.quant_c),
            )

    def test_zero_anchor_returns_none(self):
        self.assertIsNone(montecarlo.temp_trim_terms(0.0, 1.0, 233.15))


class SharedTrimModelTests(unittest.TestCase):
    """The 25 C gain-trim model must exist in exactly one place (#648).

    ``sim/harness/montecarlo.py`` owns the constants and the formula; the
    derived-analysis scripts import them. A second copy -- like the one this
    refactor removed -- is how a DR-031-style trim-ladder change silently
    leaves a derived analysis evaluating the old ladder width.
    """

    SCRIPTS = [
        SIM_DIR / "temp-accuracy-vt" / "analyze_derived.py",
        SIM_DIR / "temp-accuracy-mc" / "analyze_breakdown.py",
    ]

    def test_no_local_redefinition_of_the_trim_constants(self):
        for script in self.SCRIPTS:
            src = script.read_text()
            for name in ("TRIM_LSB_FRAC", "TRIM_REFERENCE_K"):
                self.assertIsNone(
                    re.search(rf"(?m)^\s*{name}\s*=", src),
                    f"{script} re-defines {name} locally instead of importing "
                    "the shared copy from harness.montecarlo",
                )

    def test_scripts_route_the_formula_through_the_shared_helper(self):
        # analyze_derived.py no longer applies a per-die trim (DR-037).
        for script in self.SCRIPTS[1:]:
            src = script.read_text()
            self.assertIn("from harness.montecarlo import", src, str(script))
            self.assertIn("temp_trim_terms(", src, str(script))


class SharedSampleLoaderTests(unittest.TestCase):
    """A record's raw MC logs are read back through one loader (#734).

    ``montecarlo.load_samples`` owns the stem -> ``(label, sample)`` split
    and the ``mc.derive`` dispatch for every script that re-reads a record.
    A hand-rolled copy in a script is how signoff evidence and a derived
    analysis quietly stop agreeing on which samples belong to which binding
    point, or on what the trimmed error is -- the drift #630 and #648
    closed for the parser and the formula, reopened at the loader.
    """

    SCRIPTS = [
        SIM_DIR.parent / "signoff" / "yield_samples.py",
        SIM_DIR / "temp-accuracy-mc" / "analyze_breakdown.py",
    ]

    def test_scripts_do_not_parse_stems_or_apply_the_trim_hook_themselves(self):
        for script in self.SCRIPTS:
            src = script.read_text()
            for call in ("parse_sample_id(", "derive_temp_trim("):
                self.assertNotIn(
                    call,
                    src,
                    f"{script} calls {call[:-1]}() locally instead of reading "
                    "through montecarlo.load_samples",
                )

    def test_scripts_route_through_the_shared_loader(self):
        for script in self.SCRIPTS:
            self.assertIn("montecarlo.load_samples(", script.read_text(), str(script))


class BreakdownRegenerationTests(unittest.TestCase):
    """``analyze_breakdown.py``'s committed derived records regenerate
    byte-for-byte, headlessly (#734).

    The breakdown is a derivation from committed raw logs, so its loader
    being consolidated must not move a number: the same logs through the
    same derive hook give the same table. The timestamp and author are read
    back from the committed record -- they are the only inputs ``render``
    takes that the logs do not determine.
    """

    RECORD_IDS = ("20260811-090721-3ec259f", "20260819-171829-b403a17")

    def setUp(self):
        script = SIM_DIR / "temp-accuracy-mc" / "analyze_breakdown.py"
        spec = importlib.util.spec_from_file_location("analyze_breakdown_regen", script)
        self.breakdown = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.breakdown)

    def test_manifest_point_added_after_the_record_leaves_the_breakdown_unchanged(self):
        record_id = self.RECORD_IDS[0]
        expected = self.breakdown.derive_record(record_id)
        tb = testbench.load(self.breakdown.EXPERIMENT_DIR)
        tb.mc["binding_points"].append({"label": "new_point", "corner": "tt", "temp_c": 25, "vdd": 3.3})
        with patch.object(testbench, "load", return_value=tb):
            self.assertEqual(self.breakdown.derive_record(record_id), expected)

    def test_empty_record_and_populated_point_with_too_few_samples_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.breakdown.CORNERS_DIR = Path(tmp)
            logs = Path(tmp) / "rec1"
            logs.mkdir()
            (logs / "note.log").write_text("no measurements\n")
            with self.assertRaisesRegex(ValueError, "no parseable per-sample logs"):
                self.breakdown.derive_record("rec1")
            (logs / "temp_hi_vdd_hi_tt_125c_3.63v_s1.log").write_text("m_only_partial = 1\n")
            with self.assertRaisesRegex(ValueError, "temp_hi_vdd_hi: fewer than 2 usable samples"):
                self.breakdown.derive_record("rec1")

    def test_committed_breakdown_records_regenerate_byte_for_byte(self):
        mod = self.breakdown
        for record_id in self.RECORD_IDS:
            with self.subTest(record_id=record_id):
                committed = (mod.RECORDS_DIR / f"{record_id}-breakdown.md").read_text()
                when, author = re.search(
                    r"\*\*Timestamp / author\*\*: (\S+), (\S+)", committed
                ).groups()
                text = mod.render(record_id, mod.derive_record(record_id), when, author)
                self.assertEqual(text, committed)


class SummarizeTests(unittest.TestCase):
    def _result(self, label, value):
        return PointResult(
            point=McPoint(label=label, corner=None, temp_c=27.0, vdd=3.3, sample=0, seed=1),
            status="ok",
            measurements={"terr_c": value},
        )

    def test_mean_and_stdev_are_computed_per_binding_point(self):
        results = [self._result("a", v) for v in (1.0, 2.0, 3.0)]
        summary = montecarlo.summarize_mc(results, ["terr_c"], {})
        stats = summary["a"]["terr_c"]
        self.assertEqual(stats["n"], 3)
        self.assertAlmostEqual(stats["mean"], 2.0)
        self.assertAlmostEqual(stats["stdev"], 1.0)

    def test_parametric_3sigma_bound_and_pass_fail(self):
        results = [self._result("a", v) for v in (-1.0, 0.0, 1.0)]
        summary = montecarlo.summarize_mc(results, ["terr_c"], {"terr_c": {"min": -3.0, "max": 3.0}})
        stats = summary["a"]["terr_c"]
        self.assertAlmostEqual(stats["sigma3_lo"], stats["mean"] - 3 * stats["stdev"])
        self.assertAlmostEqual(stats["sigma3_hi"], stats["mean"] + 3 * stats["stdev"])
        self.assertTrue(stats["parametric_3sigma_pass"])

    def test_a_tight_spec_fails_the_parametric_bound(self):
        results = [self._result("a", v) for v in (-5.0, 0.0, 5.0)]
        summary = montecarlo.summarize_mc(results, ["terr_c"], {"terr_c": {"min": -3.0, "max": 3.0}})
        self.assertFalse(summary["a"]["terr_c"]["parametric_3sigma_pass"])

    def test_empirical_yield_counts_in_bound_samples(self):
        results = [self._result("a", v) for v in (-4.0, 0.0, 4.0)]
        summary = montecarlo.summarize_mc(results, ["terr_c"], {"terr_c": {"min": -3.0, "max": 3.0}})
        self.assertAlmostEqual(summary["a"]["terr_c"]["empirical_yield"], 1.0 / 3.0)

    def test_groups_by_binding_point_label(self):
        results = [self._result("a", 1.0), self._result("b", 2.0), self._result("a", 3.0)]
        summary = montecarlo.summarize_mc(results, ["terr_c"], {})
        self.assertEqual(set(summary), {"a", "b"})
        self.assertEqual(summary["a"]["terr_c"]["n"], 2)
        self.assertEqual(summary["b"]["terr_c"]["n"], 1)

    def test_summarize_values_grades_the_limits_it_is_given(self):
        """The bounds are inclusive and `None` is unbounded; an exclusive
        ceiling is the caller's to translate (`inclusive_max`)."""
        flat = [2.0, 2.0]  # zero spread: mean ± 3σ sits exactly on 2.0
        stats = montecarlo.summarize_values(flat, 2.0, 2.0)
        self.assertEqual(stats["n"], 2)
        self.assertEqual((stats["mean"], stats["stdev"], stats["sigma3_lo"], stats["sigma3_hi"]), (2.0, 0.0, 2.0, 2.0))
        self.assertEqual((stats["spec_min"], stats["spec_max"]), (2.0, 2.0))
        self.assertEqual((stats["empirical_yield"], stats["parametric_3sigma_pass"]), (1.0, True))
        below = math.nextafter(2.0, -math.inf)
        stats = montecarlo.summarize_values(flat, 2.0, below)
        self.assertEqual((stats["empirical_yield"], stats["parametric_3sigma_pass"]), (0.0, False))
        stats = montecarlo.summarize_values([1.0, 5.0], None, None)
        self.assertEqual((stats["spec_min"], stats["spec_max"]), (None, None))
        self.assertEqual((stats["empirical_yield"], stats["parametric_3sigma_pass"]), (1.0, True))
        self.assertEqual(montecarlo.summarize_values([1.0], None, None), {"n": 1})
        self.assertEqual(montecarlo.summarize_values([], None, None), {"n": 0})

    def test_live_summary_feeds_the_shared_calculation_filtered_draws_and_an_inclusive_ceiling(self):
        """`summarize_binding_point` is `summarize_values` over the ok draws
        that measured the name, with the check's `exclusive_max` translated."""
        spec = {"min": 0.0, "max": 1.0, "exclusive_max": True}
        results = [self._result("a", v) for v in (0.5, 1.0)]
        stray = self._result("a", 9.0)
        results += [
            PointResult(point=stray.point, status="error", measurements={"terr_c": 9.0}),
            PointResult(point=stray.point, status="ok", measurements={}),
        ]
        stats = montecarlo.summarize_binding_point(results, ["terr_c"], {"terr_c": spec})["terr_c"]
        self.assertEqual(stats["n"], 2)
        self.assertEqual(stats["spec_max"], math.nextafter(1.0, -math.inf))
        self.assertEqual(stats["empirical_yield"], 0.5)
        self.assertEqual(
            stats, montecarlo.summarize_values([0.5, 1.0], spec["min"], testbench.inclusive_max(spec))
        )
        self.assertEqual(montecarlo.summarize_binding_point(results, ["terr_c", "absent"], {})["absent"], {"n": 0})


class RecordRenderingTests(unittest.TestCase):
    """The rendered MC record carries the same ratified field set report.py's
    deterministic-grid record does (sim/README.md), plus the MC-specific
    binding-point/statistical-convention content."""

    RATIFIED_FIELDS = (
        "Record ID",
        "Claim",
        "Netlist provenance",
        "Corner matrix run",
        "Statistical convention",
        "Result",
        "Links",
        "Timestamp / author",
        "Supersedes",
    )

    def setUp(self):
        import json
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        tb_dir = root / "mc-experiment" / "testbench"
        tb_dir.mkdir(parents=True)
        (tb_dir / "x.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (tb_dir / "tb.json").write_text(
            json.dumps(
                {
                    "name": "mc-experiment",
                    "netlist": "x.spice",
                    "measure": {"vout": "v(out)"},
                    "checks": {"vout": {"min": 0.0, "max": 10.0}},
                    "mc": {
                        "n": 500,
                        "seed_base": 1,
                        "binding_points": [{"label": "a", "corner": "tt", "temp_c": 27, "vdd": 3.3}],
                    },
                }
            )
        )
        self.tb = testbench.load(tb_dir)
        self.pdk = fake_pdk(root / "gf180mcuD")
        self.binding_points = montecarlo.load_binding_points(self.tb)
        self.points = montecarlo.build_mc_grid(self.binding_points, n=500, seed_base=1)
        self.results = [
            PointResult(point=p, status="ok", measurements={"vout": 1.0 + 0.001 * i})
            for i, p in enumerate(self.points)
        ]
        self.summary = montecarlo.summarize_mc(self.results, ["vout"], self.tb.checks)
        self.record = published(mc_report.build_mc_record(
            tb=self.tb,
            pdk=self.pdk,
            binding_points=self.binding_points,
            points=self.points,
            results=self.results,
            summary=self.summary,
            ngspice="ngspice-46",
            repo_root=SIM_DIR,
            record_id="20260802-153000-1a7ef75",
            started_utc="2026-08-02T15:30:00+00:00",
            wall_seconds=120.0,
            n_per_point=500,
            seed_base=1,
            derived_measures=[],
            claim="spec/target-spec.md#example",
        ), "mc-experiment")

    def test_every_ratified_field_is_present_and_in_order(self):
        text = mc_report.render_mc_record(self.record, "mc-experiment")
        positions = []
        for field in self.RATIFIED_FIELDS:
            marker = f"**{field}**"
            self.assertIn(marker, text, f"missing ratified field {field!r}")
            positions.append(text.index(marker))
        self.assertEqual(positions, sorted(positions), "fields are out of ratified order")

    def test_a_local_mc_record_carries_no_batch_block_and_a_batch_one_does(self):
        """#468: on the batch backend the models come from the fleet runner's
        image, so the MC record names what the runner read; a local record is
        unchanged."""
        self.assertNotIn("batch", self.record["environment"])
        text = mc_report.render_mc_record(self.record, "mc-experiment")
        self.assertNotIn("fleet runner", text)

        provenance = {
            "backend": "batch",
            "models_lib_sha256": "a" * 64,
            "models_lib_comparison": "match",
            "jobs": [{"job_id": "klt-sim-mc-1", "runner_models_lib_sha256": "a" * 64,
                      "models_lib_sha256": "a" * 64,
                      "comparison": {"status": "match"},
                      "klt_models_lib_comparison": "match"}],
        }
        batch_record = published(mc_report.build_mc_record(
            tb=self.tb, pdk=self.pdk, binding_points=self.binding_points,
            points=self.points, results=self.results, summary=self.summary,
            ngspice="batch via klt sim", repo_root=SIM_DIR,
            record_id="20260802-153000-1a7ef76",
            started_utc="2026-08-02T15:30:00+00:00", wall_seconds=120.0,
            n_per_point=500, seed_base=1, derived_measures=[],
            claim="spec/target-spec.md#example", batch=provenance,
        ), "mc-experiment")
        self.assertEqual(batch_record["environment"]["batch"], provenance)
        batch_text = mc_report.render_mc_record(batch_record, "mc-experiment")
        self.assertIn("PDK the fleet runner read: match", batch_text)
        self.assertIn("klt-sim-mc-1", batch_text)

    def test_binding_points_are_named_not_a_grid(self):
        text = mc_report.render_mc_record(self.record, "mc-experiment")
        self.assertIn("`a`: corner `tt`", text)
        self.assertIn("not the full 81-point deterministic grid", text)

    def test_statistical_convention_names_n_and_the_seed_mechanism(self):
        text = mc_report.render_mc_record(self.record, "mc-experiment")
        self.assertIn("N=500", text)
        self.assertIn(".option seed=", text)

    def test_overall_verdict_is_pass_when_every_binding_point_closes(self):
        text = mc_report.render_mc_record(self.record, "mc-experiment")
        self.assertIn("**Overall: PASS**", text)

    def test_links_point_at_the_ratified_paths(self):
        """As for a PVT record (DR-030): one artifact-manifest citation, and
        no tracked `corners/` / `netlist-snapshots/` paths."""
        text = mc_report.render_mc_record(self.record, "mc-experiment")
        self.assertIn("sim/mc-experiment/testbench/x.spice", text)
        self.assertIn(
            "manifests/artifacts/mc-experiment-20260802-153000-1a7ef75.manifest.json", text
        )
        self.assertNotIn("sim/mc-experiment/netlist-snapshots/", text)
        self.assertNotIn("sim/mc-experiment/corners/", text)

    def test_a_schematic_record_still_says_schematic(self):
        """The #86 manifest fields are optional; their absence must keep the
        ratified default rather than blanking the field (#194)."""
        text = mc_report.render_mc_record(self.record, "mc-experiment")
        self.assertIn(
            "**Netlist provenance**: schematic (`sim/mc-experiment/testbench/x.spice`)",
            text,
        )
        self.assertIn("python3 sim/run_mc.py mc-experiment", text)


class ExtractedMcProvenanceRenderingTests(unittest.TestCase):
    """#194: the Monte Carlo renderer's counterpart of test_harness.py's
    ExtractedProvenanceRenderingTests.

    ``render_mc_record`` used to hardcode ``schematic`` and the
    ``TESTBENCH_DIR`` constant, so a Monte Carlo run against a #86
    ``testbench-postlayout/`` directory produced a record that called its own
    extracted netlist schematic, dropped the manifest's mandatory
    ``layout/postlayout/AUDIT.md`` caveat, and linked a path that does not
    exist. ``por-threshold-mc`` is the only Monte Carlo experiment with such a
    directory, and no test covered the combination -- which is exactly how the
    mislabelled record in
    ``sim/por-threshold-mc/records/20260811-074902-e3e220f.md`` shipped.
    """

    def setUp(self):
        import json
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        tb_dir = root / "mc-experiment" / "testbench-postlayout"
        tb_dir.mkdir(parents=True)
        (tb_dir / "y.spice").write_text("v1 out 0 dc {vdd_val}\n")
        (tb_dir / "tb.json").write_text(
            json.dumps(
                {
                    "name": "mc-experiment",
                    "netlist": "y.spice",
                    "measure": {"vout": "v(out)"},
                    "checks": {"vout": {"min": 0.0, "max": 10.0}},
                    "mc": {
                        "n": 500,
                        "seed_base": 1,
                        "binding_points": [
                            {"label": "a", "corner": "tt", "temp_c": 27, "vdd": 3.3}
                        ],
                    },
                    "netlist_provenance": "extracted",
                    "netlist_provenance_note": "0 ideal devices, per layout/postlayout/AUDIT.md",
                }
            )
        )
        self.tb = testbench.load(tb_dir)
        self.pdk = fake_pdk(root / "gf180mcuD")
        binding_points = montecarlo.load_binding_points(self.tb)
        points = montecarlo.build_mc_grid(binding_points, n=500, seed_base=1)
        results = [
            PointResult(point=p, status="ok", measurements={"vout": 1.0 + 0.001 * i})
            for i, p in enumerate(points)
        ]
        self.record = published(mc_report.build_mc_record(
            tb=self.tb,
            pdk=self.pdk,
            binding_points=binding_points,
            points=points,
            results=results,
            summary=montecarlo.summarize_mc(results, ["vout"], self.tb.checks),
            ngspice="ngspice-46",
            repo_root=SIM_DIR,
            record_id="20260811-000000-1a7ef75",
            started_utc="2026-08-11T00:00:00+00:00",
            wall_seconds=1.0,
            n_per_point=500,
            seed_base=1,
            derived_measures=[],
            claim="spec/target-spec.md#por-vth-rise",
        ), "mc-experiment")

    def test_provenance_line_says_extracted_and_carries_the_caveat(self):
        text = mc_report.render_mc_record(self.record, "mc-experiment")
        self.assertIn(
            "**Netlist provenance**: extracted "
            "(`sim/mc-experiment/testbench-postlayout/y.spice`)",
            text,
        )
        self.assertIn("0 ideal devices, per layout/postlayout/AUDIT.md", text)
        self.assertNotIn("**Netlist provenance**: schematic", text)

    def test_links_use_the_actual_testbench_subdirectory_not_the_schematic_default(self):
        text = mc_report.render_mc_record(self.record, "mc-experiment")
        self.assertIn("sim/mc-experiment/testbench-postlayout/y.spice", text)
        self.assertIn("sim/mc-experiment/testbench-postlayout/tb.json", text)
        self.assertNotIn("testbench/y.spice", text)
        self.assertNotIn("testbench/tb.json", text)

    def test_reproduce_line_names_the_postlayout_directory_not_the_slug(self):
        """`run_mc.py <slug>` resolves to `testbench/` -- the schematic
        netlist -- so a postlayout record's Reproduce line must be explicit."""
        text = mc_report.render_mc_record(self.record, "mc-experiment")
        self.assertIn(
            "python3 sim/run_mc.py sim/mc-experiment/testbench-postlayout", text
        )

    def test_dirty_tree_caveat_still_follows_the_provenance_note(self):
        """Both suffixes appear, in report.py's order: note, then dirty-tree."""
        dirty = dict(self.record)
        dirty["environment"] = dict(self.record["environment"])
        dirty["environment"]["git"] = {
            "commit": "f" * 40, "short": "fffffff", "branch": "main", "dirty": True,
        }
        text = mc_report.render_mc_record(dirty, "mc-experiment")
        note_at = text.index("0 ideal devices, per layout/postlayout/AUDIT.md")
        dirty_at = text.index("dirty working tree")
        self.assertLess(note_at, dirty_at)


if __name__ == "__main__":
    unittest.main()
