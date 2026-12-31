"""``sim/por_top_compare.py`` must not hide a point that got worse (#835).

No PDK, no ngspice: the records are small ones written here.

    python3 -m unittest discover -s sim/tests -t sim/tests -v
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

import por_top_compare as compare  # noqa: E402
from harness import corners  # noqa: E402

BUILD = "f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7"
OTHER_BUILD = "0" * 40
A, B = "tt_27c_3.30v", "ss_-40c_2.97v"


def record(points: dict[str, str], build: str = BUILD, provenance: str = "schematic",
           omit: tuple[str, ...] = ()) -> str:
    grid = corners.build_grid(corners.resolve_corners(["full"]),
                              corners.DEFAULT_TEMPERATURES_C, corners.supply_points())
    points = {p.corner_id: points.get(p.corner_id, "90") for p in grid if p.corner_id not in omit}
    rows = "\n".join(f"  | `{corner}` | {value} | PASS |" for corner, value in points.items())
    return (f"- **Netlist provenance**: {provenance} (`x.spice`)\n"
            f"  | corner-id | v_mv | checks |\n  |---|---|---|\n{rows}\n\n"
            f"- PDK: gf180mcuD @ open_pdks `{build}` (/somewhere)\n")


class CompareTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sim = Path(tmp.name)
        for patch in (mock.patch.object(compare, "SIM", self.sim),
                      mock.patch.object(compare, "PAIRS", {"new": "old"})):
            patch.start()
            self.addCleanup(patch.stop)
        (self.sim / "new" / "testbench").mkdir(parents=True)
        (self.sim / "new" / "testbench" / "tb.json").write_text(
            json.dumps({"checks": {"v_mv": {"max": 100}}}))

    def write(self, slug: str, text: str, name: str = "20260101-000000-aaaaaaa.md"):
        path = self.sim / slug / "records" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_main(self) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = compare.main()
        return code, out.getvalue()

    def test_point_that_gets_worse_is_named(self):
        self.write("old", record({A: "90", B: "90"}))
        self.write("new", record({A: "90", B: "101"}))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(f"| 81/81: 90 to 90 | 80/81: 90 to 101 | `{B}` (90 → 101) |", out)

    def test_unresolved_value_is_not_a_pass(self):
        self.write("old", record({A: "90", B: "90"}))
        self.write("new", record({A: "90", B: "n/a"}))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(f"| 80/81: 90 to 90 | `{B}` (90 → n/a) |", out)

    def test_existing_miss_is_not_counted_as_new(self):
        self.write("old", record({A: "90", B: "101"}))
        self.write("new", record({A: "90", B: "102"}))
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("| 80/81: 90 to 101 | 80/81: 90 to 102 | 0 |", out)

    def test_different_pdk_builds_are_refused(self):
        self.write("old", record({A: "90"}, build=OTHER_BUILD))
        self.write("new", record({A: "90"}))
        with self.assertRaisesRegex(SystemExit, "DR-032"):
            self.run_main()

    def test_different_points_are_refused(self):
        self.write("old", record({A: "90", B: "90"}))
        self.write("new", record({A: "90"}, omit=(B,)))
        with self.assertRaisesRegex(SystemExit, B):
            self.run_main()

    def test_matching_incomplete_grids_are_refused(self):
        for slug in ("old", "new"):
            self.write(slug, record({}, omit=(B,)))
        with self.assertRaisesRegex(SystemExit, B):
            self.run_main()

    def test_duplicate_corner_is_refused(self):
        self.write("old", record({}))
        self.write("new", record({}).replace(B, A))
        with self.assertRaisesRegex(SystemExit, f"duplicate corner {A}"):
            self.run_main()

    def test_failed_batch_submission_is_not_a_measured_corner(self):
        self.write("old", record({}))
        sample = record({}).replace(f"`{B}` | 90 | PASS", f"`{B}` | n/a | ERROR — "
                                    "klt sim refused or failed: batch_no_capacity")
        self.write("new", sample)
        with self.assertRaisesRegex(SystemExit, B):
            self.run_main()

    def test_unresolved_measurement_row_is_not_a_lost_submission(self):
        self.write("old", record({}))
        self.write("new", record({}).replace(
            f"`{B}` | 90 | PASS", f"`{B}` | n/a | ERROR — klt corner status 'error' "
            "[derived_input_unavailable, measurement]: no value"))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(f"`{B}` (90 → n/a)", out)

    def test_strict_current_ceiling(self):
        check = {"max": 3.0, "exclusive_max": True}
        self.assertFalse(compare.passes(3.0, check))
        self.assertTrue(compare.passes(2.999, check))
        self.assertEqual(compare.limit(check), "< 3")

    def test_unmeasured_corner_is_refused_even_with_a_new_fleet_error(self):
        self.write("old", record({}))
        self.write("new", record({}).replace(f"`{B}` | 90 | PASS",
                                             f"`{B}` | n/a | ERROR — runner lost"))
        with self.assertRaisesRegex(SystemExit, B):
            self.run_main()

    def test_newer_postlayout_record_is_not_the_baseline(self):
        self.write("old", record({A: "90"}))
        self.write("old", record({A: "50"}, provenance="extracted"), "20270101-000000-bbbbbbb.md")
        self.write("new", record({A: "90"}))
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("| 81/81: 90 to 90 | 81/81: 90 to 90 | 0 |", out)


if __name__ == "__main__":
    unittest.main()
