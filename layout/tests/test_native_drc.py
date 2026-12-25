"""Consistency of the committed native-DRC evidence (#845). No PDK needed.

Deliberately not a freshness gate: a layout change does not fail these until
``make native-drc`` is rerun and the new findings are triaged.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAYOUT_DIR))

import native_drc  # noqa: E402


class CommittedNativeDrc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(native_drc.REPORT.read_text())
        cls.curated = json.loads(native_drc.CURATED.read_text())

    def test_coverage_table_matches_the_report(self):
        self.assertEqual(
            native_drc.COVERAGE_MD.read_text(),
            native_drc.render(self.report, self.curated),
        )

    def test_category_count_was_asserted(self):
        self.assertEqual(
            len(self.report["coverage"]["rule_categories"]),
            native_drc.EXPECTED_CATEGORIES,
        )
        self.assertTrue(self.report["coverage_assertion"]["satisfied"])

    def test_every_firing_rule_is_triaged(self):
        triage = (LAYOUT_DIR / "native-drc-triage.md").read_text()
        missing = [r for r in self.report["rule_counts"] if f"| `{r}` |" not in triage]
        self.assertEqual(missing, [])


class Classify(unittest.TestCase):
    def test_gating_layer_decides_applicability(self):
        cats = {"DF.16_MV"}
        self.assertEqual(
            native_drc.classify("DF.16_MV", cats, set())[0], native_drc.NA)
        self.assertEqual(
            native_drc.classify("DF.16_MV", cats, {native_drc.DUALGATE})[0],
            native_drc.RUN)

    def test_undeclared_rule_is_unchecked(self):
        self.assertEqual(
            native_drc.classify("MSLOT.6", {"MSLOT1.5"}, set())[0],
            native_drc.UNCHECKED)


if __name__ == "__main__":
    unittest.main()
