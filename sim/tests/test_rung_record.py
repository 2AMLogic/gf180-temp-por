#!/usr/bin/env python3
"""Claim-line grammar tests for ``sim/por-brownout-slew/_rung_record.py`` (#723).

No PDK, no ngspice: these parse the rung records committed under
``sim/por-brownout-slew/records/`` and exercise ``parse_record()`` on them.

Each rung record's own ``Claim`` line is the only place the rung's
falling-slew rate is recorded, and ``CLAIM_RE`` is the one place that grammar
is parsed -- for BOTH derived-record scripts, through ``rungs_of()``, which
parses every source record before it filters by provenance. So one record
whose Claim spells the slew in a grammar ``CLAIM_RE`` cannot read takes down
``analyze_boundary.py`` and ``analyze_transition_band.py`` against the live
``records/`` directory, for either ``--provenance``. That is what the two #251
re-run records did: they spell the slew as ``<n> mV/us rung`` -- the number
before the word "rung" -- while every earlier record spells it
``rung '<letter>-slew-<n>mvus'`` or ``rung <n> mV/us``. These tests pin all
three spellings against the committed records, and that the third alternative
did not move how the first two parse.

    python3 -m unittest discover -s sim/tests -t sim/tests -v
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SIM_DIR.parent
sys.path.insert(0, str(SIM_DIR))

EXPERIMENT_DIR = SIM_DIR / "por-brownout-slew"
RECORDS_DIR = EXPERIMENT_DIR / "records"

# The shared module lives in a hyphenated directory the parser scripts import
# by path; load it the same way test_control_shared_helpers.py loads the
# controls -- registered in sys.modules first, because its dataclass resolves
# its postponed annotations through that entry.
_spec = importlib.util.spec_from_file_location(
    "_rung_record", EXPERIMENT_DIR / "_rung_record.py"
)
rr = importlib.util.module_from_spec(_spec)
sys.modules["_rung_record"] = rr
_spec.loader.exec_module(rr)

#: The two #251 re-run records of the ratified 2.30 mV/us rung -- the only
#: committed rung records whose Claim spells the slew BEFORE the word "rung".
RUNG_BEFORE_NUMBER_RECORDS = {
    "schematic": "20260811-211339-551a860",
    "extracted": "20260811-211601-431ce50",
}
#: One committed record per older spelling.
LETTER_LABEL_RECORD = "20260802-134958-dd0cd60"  # rung 'n-slew-3.46mvus'
BARE_NUMBER_RECORD = "20260802-111953-5916743"  # rung 7.667 mV/us


def _write_record(records_dir: Path, record_id: str, claim: str) -> Path:
    """A minimal rung record in the grammar ``parse_record`` reads: the
    timestamp line, the given Claim, a provenance field and one PASS row per
    corner -- 81, because ``parse_record`` insists."""
    rows = "\n".join(f"| `c{i:02d}` | 0.0 | PASS |" for i in range(81))
    path = records_dir / f"{record_id}.md"
    path.write_text(
        f"# Record {record_id}\n"
        f"- **Record ID**: {record_id}\n"
        f"- **Claim**: {claim}\n"
        "- **Netlist provenance**: schematic\n"
        "\n| corner | x | status |\n|---|---|---|\n"
        f"{rows}\n"
    )
    return path


class CommittedRecordTests(unittest.TestCase):
    """``parse_record()`` over the committed rung records (#723)."""

    def test_rung_before_number_spelling_parses_at_its_slew(self):
        for provenance, record_id in RUNG_BEFORE_NUMBER_RECORDS.items():
            with self.subTest(provenance=provenance):
                rung = rr.parse_record(RECORDS_DIR / f"{record_id}.md")
                self.assertEqual(rung.slew_mvus, 2.3)
                self.assertEqual(rung.provenance, provenance)

    def test_rung_before_number_spelling_gets_the_bare_number_label(self):
        """The third spelling names no letter label, so like ``rung <n> mV/us``
        it is labelled ``rung-<n>mvus`` from the number the record spells."""
        rung = rr.parse_record(
            RECORDS_DIR / f"{RUNG_BEFORE_NUMBER_RECORDS['schematic']}.md"
        )
        self.assertEqual(rung.label, "rung-2.30mvus")

    def test_letter_label_spelling_still_parses(self):
        rung = rr.parse_record(RECORDS_DIR / f"{LETTER_LABEL_RECORD}.md")
        self.assertEqual(
            (rung.label, rung.slew_mvus, rung.provenance),
            ("n-slew-3.46mvus", 3.46, "schematic"),
        )

    def test_bare_number_spelling_still_parses(self):
        rung = rr.parse_record(RECORDS_DIR / f"{BARE_NUMBER_RECORD}.md")
        self.assertEqual(
            (rung.label, rung.slew_mvus, rung.provenance),
            ("rung-7.667mvus", 7.667, "schematic"),
        )

    def test_every_committed_rung_record_parses(self):
        """``rungs_of()`` parses every source record before filtering by
        provenance, so an unreadable Claim anywhere is a crash for both
        derived-record scripts at either provenance."""
        sources = [
            p for p in sorted(RECORDS_DIR.glob("*.md")) if rr.is_source_record(p)
        ]
        named = set(RUNG_BEFORE_NUMBER_RECORDS.values()) | {
            LETTER_LABEL_RECORD,
            BARE_NUMBER_RECORD,
        }
        seen = {rr.parse_record(p).record_id for p in sources}
        self.assertTrue(named <= seen, f"missing from {RECORDS_DIR}: {named - seen}")


class ClaimGrammarTests(unittest.TestCase):
    """The third ``CLAIM_RE`` alternative on synthetic Claim lines."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.records = Path(tmp.name)

    def _slew_of(self, claim: str) -> float:
        return rr.parse_record(
            _write_record(self.records, "20260811-000000-0000001", claim)
        ).slew_mvus

    def test_a_stray_rung_word_before_the_number_is_not_captured(self):
        """The alternatives are lazy over a long Claim line; a ``rung`` word
        that carries no number must not be taken for the rung's own slew."""
        self.assertEqual(
            self._slew_of(
                "spec/target-spec.md#por-brownout clause (c) -- this rung's "
                "dwell is 50 us; dVDD/dt|fall,max = 2.30 mV/us rung, re-run"
            ),
            2.3,
        )

    def test_a_number_and_unit_without_the_word_rung_is_refused(self):
        """The alternative is anchored on ``rung`` like the other two, so a
        bare rate mentioned in passing does not read as the rung's slew."""
        with self.assertRaises(ValueError) as cm:
            self._slew_of(
                "spec/target-spec.md#por-brownout clause (c) -- bound re-cost "
                "to 2.30 mV/us, see DR-019"
            )
        self.assertIn("could not parse rung/slew", str(cm.exception))

    def test_the_older_spellings_keep_their_group(self):
        """A record that already matched an older alternative still does: the
        new one is tried last and adds matches, it does not move any."""
        self.assertEqual(self._slew_of("clause (c) -- rung 'n-slew-3.46mvus'"), 3.46)
        self.assertEqual(self._slew_of("clause (c) -- rung 7.667 mV/us"), 7.667)


if __name__ == "__main__":
    unittest.main()
