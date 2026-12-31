"""The batch grader's handling of a corner with a missing crossing (#835)."""

import tempfile
import unittest
from pathlib import Path

from harness import klt_batch

# The pair klt returns for a crossing that never happens: the .meas itself and
# the expression that consumes it.
TWO_CODES = ("measurement", "derived_input_unavailable")


class PartialReadingsTest(unittest.TestCase):
    def judge(self, codes, *, log_text="step completed\n", values=(2.97, None)):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "corner.log"
            log.write_text(log_text)
            unit = klt_batch.BatchUnit(
                key="u", log_path=Path(tmp) / "kept.log", body="", process=("tt",), temp_c=27,
                lifted=(), analysis=("tran", ""), init=(),
                measurements=(("m_dip", "", ""), ("m_time", "", "")))
            corner = {
                "status": "error", "runtime_s": 1.0, "artifacts": {"log": str(log)},
                "diagnostics": [{"severity": "error", "code": c, "message": "x"} for c in codes],
                "measurements": [{"name": "m_dip", "value": values[0]},
                                 {"name": "m_time", "value": values[1]}],
            }
            return klt_batch._judge(unit, corner, False, "job")

    def test_missing_crossing_keeps_the_unit_an_error_but_marks_its_readings_usable(self):
        out = self.judge(TWO_CODES)
        self.assertEqual(out.status, "error")
        self.assertTrue(out.missing_measurements_only, out.message)
        self.assertEqual(out.values, {"m_dip": 2.97, "m_time": None})

    def test_an_engine_error_still_discards_the_readings(self):
        for codes, extra in ((TWO_CODES + ("unknown",), {}),
                             (("derived_input_unavailable",), {}),
                             (TWO_CODES, {"log_text": "simulation(s) aborted\n"})):
            with self.subTest(codes=codes, **extra):
                out = self.judge(codes, **extra)
                self.assertEqual(out.status, "error")
                self.assertFalse(out.missing_measurements_only)


if __name__ == "__main__":
    unittest.main()
