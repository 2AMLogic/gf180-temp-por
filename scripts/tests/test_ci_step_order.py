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
    def test_signoff_steps_run_once_each_at_the_end_of_the_checks_job(self):
        job = CI.read_text().split("\n  checks:\n", 1)[1].split("\n  pdk-checks:\n", 1)[0]
        steps = re.split(r"^      - ", job, flags=re.MULTILINE)[1:]
        signoff_commands = (
            "python3 -m unittest discover -s signoff/tests -t signoff/tests",
            "python3 signoff/check.py",
        )
        signoff_runs = []
        for index, step in enumerate(steps):
            commands = re.findall(
                r"^(?:        run: |          )(python3 [^\n]+)$", step, re.MULTILINE,
            )
            signoff_runs.extend(
                (index, command) for command in commands if command in signoff_commands
            )
        self.assertEqual(
            signoff_runs,
            list(enumerate(signoff_commands, start=len(steps) - len(signoff_commands))),
        )


if __name__ == "__main__":
    unittest.main()
