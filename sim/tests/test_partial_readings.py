"""The batch grader's handling of a corner with a missing crossing (#835)."""

import tempfile
import unittest
from pathlib import Path

from harness import klt_batch
import recover_partial_readings

# The pair klt returns for a crossing that never happens: the .meas itself and
# the expression that consumes it.
TWO_CODES = ("measurement", "derived_input_unavailable")


class PartialReadingsTest(unittest.TestCase):
    def corner(self, codes=TWO_CODES, *, values=(2.97, None), engine_exit_code=0,
               message="step 's1' completed, but its .meas card printed no value"):
        return {
            "corner_id": "tt",
            "status": "error",
            "runtime_s": 1.0,
            "engine_exit_code": engine_exit_code,
            "diagnostics": [{"severity": "error", "code": code, "message": message}
                            for code in codes],
            "measurements": [{"name": "m_dip", "value": values[0]},
                             {"name": "m_time", "value": values[1]}],
        }

    def judge(self, corner, *, log_text="transient finished\n"):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "corner.log"
            log.write_text(log_text)
            unit = klt_batch.BatchUnit(
                key="u", log_path=Path(tmp) / "kept.log", body="", process=("tt",), temp_c=27,
                lifted=(), analysis=("tran", ""), init=(),
                measurements=(("m_dip", "", ""), ("m_time", "", "")))
            return klt_batch._judge(unit, {**corner, "artifacts": {"log": str(log)}},
                                    False, "job")

    def test_missing_crossing_keeps_the_unit_an_error_but_marks_its_readings_usable(self):
        corner = self.corner()
        out = self.judge(corner)
        self.assertEqual(out.status, "error")
        self.assertTrue(out.missing_measurements_only, out.message)
        self.assertEqual(out.values, {"m_dip": 2.97, "m_time": None})
        self.assertEqual(recover_partial_readings.readings(corner), {"dip": 2.97})

    def test_live_and_recovery_reject_failed_or_unreported_engine_exits(self):
        for exit_code in (1, None, False):
            with self.subTest(exit_code=exit_code):
                corner = self.corner(engine_exit_code=exit_code)
                out = self.judge(corner)
                self.assertEqual(out.status, "error")
                self.assertFalse(out.missing_measurements_only)
                self.assertIn("engine_exit_code=", out.message)
                with self.assertRaisesRegex(SystemExit, "not a completed run"):
                    recover_partial_readings.readings(corner)

    def test_other_errors_still_discard_the_readings(self):
        for codes, values, log in (
                (TWO_CODES + ("unknown",), (2.97, None), "transient finished\n"),
                (("derived_input_unavailable",), (2.97, None), "transient finished\n"),
                (TWO_CODES, (2.97, 0.2), "transient finished\n"),
                (TWO_CODES, (2.97, None), "simulation(s) aborted\n"),
        ):
            with self.subTest(codes=codes, values=values, log=log):
                out = self.judge(self.corner(codes, values=values), log_text=log)
                self.assertEqual(out.status, "error")
                self.assertFalse(out.missing_measurements_only)

    def test_live_and_recovery_reject_non_numeric_values_and_duplicates(self):
        for bad in (False, True, "0.0", float("nan"), float("inf")):
            with self.subTest(bad=bad):
                corner = self.corner(values=(bad, None))
                out = self.judge(corner)
                self.assertFalse(out.missing_measurements_only)
                self.assertIn("not a finite number", out.message)
                with self.assertRaisesRegex(SystemExit, "not a finite number"):
                    recover_partial_readings.readings(corner)
        corner = self.corner()
        corner["measurements"].append({"name": "m_dip", "value": 0.0})
        self.assertIn("more than once", self.judge(corner).message)
        with self.assertRaisesRegex(SystemExit, "more than once"):
            recover_partial_readings.readings(corner)

    def test_recovery_needs_both_a_missing_measurement_and_a_reading(self):
        for values in ((2.97, 0.2), (None, None)):
            with self.subTest(values=values):
                with self.assertRaisesRegex(SystemExit, "needs both"):
                    recover_partial_readings.readings(self.corner(values=values))

    def test_recovery_without_a_log_requires_solve_completion_in_the_report(self):
        corner = self.corner(message="measurement printed no value")
        with self.assertRaisesRegex(SystemExit, "not a completed run"):
            recover_partial_readings.readings(corner)


if __name__ == "__main__":
    unittest.main()
