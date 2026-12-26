#!/usr/bin/env python3
"""The signoff steps stay last in ci.yml's headless ``checks`` job.

A failed step skips every later one. The signoff steps grade committed
evidence, which can be knowingly stale while a long re-run is pending; placed
mid-job they skipped the klayout-gated tests and the generator/grid gates.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

CI = Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml"


class SignoffStepsRunLastTest(unittest.TestCase):
    def test_signoff_steps_are_the_last_two_of_the_checks_job(self):
        job = CI.read_text().split("\n  checks:\n", 1)[1].split("\n  pdk-checks:\n", 1)[0]
        runs = re.findall(r"^        run: (.+)$", job, re.MULTILINE)
        self.assertEqual(
            runs[-2:],
            [
                "python3 -m unittest discover -s signoff/tests -t signoff/tests",
                "python3 signoff/check.py",
            ],
        )


if __name__ == "__main__":
    unittest.main()
