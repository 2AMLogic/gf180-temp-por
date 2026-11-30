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

The parser reads every rate the Claim spells, not the first it can find
(#727): a Claim naming two different rates -- the natural way to word a
supersession -- is refused, the same rate repeated is not, and every committed
record is pinned to the slew its rung is at.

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

#: The slew every committed source record must parse to. Read by eye from
#: each record's Claim -- its rung label embeds the rate -- and cross-checked
#: against the ladders' own citations (the ``*-boundary.md`` "Derived from"
#: blocks and ``design/temp_por_top.md``'s rung table), not produced by this
#: parser, so a record whose Claim mis-captures its rate fails here instead
#: of entering both derived records as a plausible-looking wrong number
#: (#727). A new record must be added here with its slew, or the coverage
#: check fails.
EXPECTED_SLEW = {
    # schematic ladder (20260802-134958-dd0cd60-boundary.md)
    "20260802-111953-5916743": 7.667,
    "20260802-113700-3c3e728": 2.3,
    "20260802-114204-3c3e728": 4.2,
    "20260802-114716-3c3e728": 3.108,
    "20260802-115336-3c3e728": 3.613,
    "20260802-115950-3c3e728": 3.351,
    "20260802-120403-3c3e728": 3.4795,
    "20260802-120940-3c3e728": 3.4,
    "20260802-130630-dd0cd60": 3.42,
    "20260802-131753-dd0cd60": 3.44,
    "20260802-134958-dd0cd60": 3.46,
    # extracted ladder (20260811-111437-88888f3-boundary.md)
    "20260811-063855-6d69544": 3.46,
    "20260811-110825-73ef5e3": 3.4,
    "20260811-110956-0aae891": 2.5,
    "20260811-111125-794bf81": 2.45,
    "20260811-111307-0c68175": 2.4,
    "20260811-111437-88888f3": 2.3,
    # the #251 re-runs of the ratified rung, both levels
    "20260811-211339-551a860": 2.3,
    "20260811-211601-431ce50": 2.3,
}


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
        derived-record scripts at either provenance -- and a Claim that
        reads to the wrong slew is a wrong number in both derived records,
        so every record is also pinned to the slew its rung is at (#727)."""
        sources = {
            p.stem: p
            for p in sorted(RECORDS_DIR.glob("*.md"))
            if rr.is_source_record(p)
        }
        self.assertEqual(
            set(EXPECTED_SLEW),
            set(sources),
            f"EXPECTED_SLEW and {RECORDS_DIR} disagree on the source records: "
            f"{set(EXPECTED_SLEW) ^ set(sources)}",
        )
        seen = set()
        for record_id, expected in EXPECTED_SLEW.items():
            with self.subTest(record_id=record_id):
                rung = rr.parse_record(sources[record_id])
                seen.add(rung.record_id)
                self.assertEqual(rung.slew_mvus, expected)
        named = set(RUNG_BEFORE_NUMBER_RECORDS.values()) | {
            LETTER_LABEL_RECORD,
            BARE_NUMBER_RECORD,
        }
        self.assertTrue(named <= seen, f"missing from {RECORDS_DIR}: {named - seen}")


class ClaimGrammarTests(unittest.TestCase):
    """``CLAIM_RE`` on synthetic Claim lines: the third alternative (#723),
    and the every-occurrence scan that refuses an ambiguous Claim (#727)."""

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

    def test_two_different_rates_on_the_claim_line_are_refused(self):
        """The parser used to stop at the first rate it could read, so a
        Claim naming the rung it supersedes as well as its own parsed to
        whichever came first, with no error."""
        with self.assertRaises(ValueError) as cm:
            self._slew_of(
                "spec/target-spec.md#por-brownout clause (c) -- supersedes the "
                "2.40 mV/us rung; this is the 2.30 mV/us rung"
            )
        message = str(cm.exception)
        self.assertIn("20260811-000000-0000001.md", message)
        self.assertIn("2.40 mV/us", message)
        self.assertIn("2.30 mV/us", message)

    def test_the_same_rate_twice_on_the_claim_line_parses(self):
        """Only a disagreement is refused: the same rate, repeated, is one
        rate however many times the Claim spells it."""
        self.assertEqual(
            self._slew_of(
                "supersedes the 2.30 mV/us rung; this is the 2.30 mV/us rung"
            ),
            2.3,
        )

    def test_a_label_and_its_restated_rate_are_one_rate_when_they_agree(self):
        """Every post-layout record follows its label with the rate in
        brackets, spelled to fewer digits than the label: that is the same
        value, not a second one."""
        rung = rr.parse_record(
            _write_record(
                self.records,
                "20260811-000000-0000001",
                "clause (c) -- rung 'o-slew-2.50mvus' (2.5 mV/us)",
            )
        )
        self.assertEqual((rung.label, rung.slew_mvus), ("o-slew-2.50mvus", 2.5))

    def test_a_label_and_restated_rate_that_disagree_are_refused(self):
        with self.assertRaises(ValueError) as cm:
            self._slew_of("clause (c) -- rung 'n-slew-3.46mvus' (3.40 mV/us)")
        message = str(cm.exception)
        self.assertIn("20260811-000000-0000001.md", message)
        self.assertIn("3.46 mV/us", message)
        self.assertIn("3.40 mV/us", message)

    def test_two_different_labels_at_one_rate_are_refused(self):
        """The label is read off the same line into the derived records, so
        a Claim naming two rungs is refused even where their rates agree."""
        with self.assertRaises(ValueError) as cm:
            self._slew_of(
                "clause (c) -- rung 'n-slew-3.46mvus', re-labelled rung 'm-slew-3.46mvus'"
            )
        message = str(cm.exception)
        self.assertIn("20260811-000000-0000001.md", message)
        self.assertIn("n-slew-3.46mvus", message)
        self.assertIn("m-slew-3.46mvus", message)

    def test_a_rate_the_claim_mentions_in_passing_is_not_a_conflict(self):
        """The shapes stay anchored on ``rung`` when they are scanned for
        every occurrence: the bounds a Claim mentions around its own rung
        are not rates it claims for that rung."""
        self.assertEqual(
            self._slew_of(
                "clause (c) -- rung 'n-slew-3.46mvus' (#74 follow-up: between "
                "the ratified 3.40 mV/us bound and the previously-reported "
                "3.4795 mV/us first grid failure). The rung's 50 us dwell."
            ),
            3.46,
        )


if __name__ == "__main__":
    unittest.main()
