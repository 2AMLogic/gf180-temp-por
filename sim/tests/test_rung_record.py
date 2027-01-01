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
``rung '<letter>-slew-<n>mvus'`` or ``rung <n> mV/us``. The tests below pin all
three spellings against the committed records, and that the third alternative
did not move how the first two parse.

The parser reads every rate the Claim spells, not the first it can find
(#727): a Claim naming two different rates -- the natural way to word a
supersession -- is refused, the same rate repeated is not, and every committed
record is pinned to the slew its rung is at.

Past the grammar, the same records and the same scripts hit one more wall
(#723, remainder): ``rungs_of()`` deliberately refuses a ladder with two rungs
at one slew (#217), and both #251 records re-run the 2.30 mV/us rung at their
provenance, so every derived-record script stops at that refusal on the live
directory. The operator ruling on #723 chose explicit per-run selection:
``rungs_of(..., chosen=[...])`` behind a repeatable ``--use-record`` on both
scripts, naming the record the ladder carries at a contested slew, with
nothing inferred from any record's ``Supersedes`` field. ``ChosenRungTests``
pins that contract on synthetic ladders, ``CommittedLadderChoiceTests`` on the
live ``records/``, and ``DerivedRecordChoiceTests`` on both scripts end to end
-- over a copy of the rungs, so the live ``records/`` directory is never
written to.

    python3 -m unittest discover -s sim/tests -t sim/tests -v
"""

from __future__ import annotations

import contextlib
import functools
import importlib.util
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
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
    # the ratified rung on the committed post-layout netlist (#766)
    "20261205-124849-4f1c558": 2.3,
    # the same rung re-run on the post-#733 extraction (#791)
    "20261207-231253-806dad2": 2.3,
    # the same rung re-run on the compacted extraction (#794)
    "20261214-183042-2fb9a79": 2.3,
    # the 2.40 / 2.45 / 2.50 mV/us rungs re-taken on the compacted extraction (#777)
    "20261220-001748-3ab4cff": 2.4,
    "20261220-002305-8a24156": 2.45,
    "20261220-002606-69ac3e9": 2.5,
    # the ratified rung on the restored extraction (#777)
    "20261220-043415-d865fa6": 2.3,
    # the schematic rung re-run as the por_top baseline on open_pdks f6eeac7d (#835)
    "20261231-050536-179120c": 2.3,
}

#: The records each #251 re-run contests at 2.30 mV/us at its provenance: the
#: ladder's original rung there and, extracted only, the #766, #791 and #794
#: re-runs (each of which supersedes the record before it in turn) and the #777
#: restoration. A choice of the #251 record drops them all.
CONTESTED_BY_RERUN = {
    "schematic": ("20260802-113700-3c3e728", "20261231-050536-179120c"),
    "extracted": (
        "20260811-111437-88888f3",
        "20261205-124849-4f1c558",
        "20261207-231253-806dad2",
        "20261214-183042-2fb9a79",
        "20261220-043415-d865fa6",
    ),
}

#: The #777 re-takes of the 2.40 / 2.45 / 2.50 mV/us rungs on the committed
#: post-layout netlist. Each contests its #188 rung at that slew, so the
#: extracted ladder refuses without a choice at four slews; a per-run choice
#: that carries the re-takes drops the three #188 records.
LADDER_RETAKE_RECORDS = (
    "20261220-001748-3ab4cff",
    "20261220-002305-8a24156",
    "20261220-002606-69ac3e9",
)
DECEMBER_LADDER_CHOICE = ("20261214-183042-2fb9a79", *LADDER_RETAKE_RECORDS)
CONTESTED_BY_RETAKE = (
    "20260811-111307-0c68175",
    "20260811-111125-794bf81",
    "20260811-110956-0aae891",
)


def _ladder_choice(provenance: str) -> list[str]:
    """The per-run ``--use-record`` values that resolve every contest on a
    live ladder: the #251 re-run at 2.30 mV/us, plus -- extracted only --
    the #777 re-takes."""
    chosen = [RUNG_BEFORE_NUMBER_RECORDS[provenance]]
    if provenance == "extracted":
        chosen += list(LADDER_RETAKE_RECORDS)
    return chosen


def _dropped_by_choice(provenance: str) -> set[str]:
    """The records ``_ladder_choice(provenance)`` leaves out of the ladder."""
    dropped = set(CONTESTED_BY_RERUN[provenance])
    if provenance == "extracted":
        dropped |= set(CONTESTED_BY_RETAKE)
    return dropped


def _use_record_flags(values: list[str]) -> list[str]:
    """``values`` as the repeatable flag spells them on a command line."""
    return [part for value in values for part in (USE_RECORD_FLAG, value)]


#: Spelled here rather than imported, so the tests pin the CLI surface a
#: reader of the refusal message is pointed at, not whatever the module
#: currently calls it.
USE_RECORD_FLAG = "--use-record"


def _load(path: Path, name: str):
    """Import a derived-record script by path -- it is a script, not a
    module; the same way test_control_shared_helpers.py loads it (#720)."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _write_record(
    records_dir: Path, record_id: str, claim: str, provenance: str = "schematic"
) -> Path:
    """A minimal rung record in the grammar ``parse_record`` reads: the
    timestamp line, the given Claim, a provenance field and one PASS row per
    corner -- 81, because ``parse_record`` insists."""
    rows = "\n".join(f"| `c{i:02d}` | 0.0 | PASS |" for i in range(81))
    path = records_dir / f"{record_id}.md"
    path.write_text(
        f"# Record {record_id}\n"
        f"- **Record ID**: {record_id}\n"
        f"- **Claim**: {claim}\n"
        f"- **Netlist provenance**: {provenance}\n"
        "\n| corner | x | status |\n|---|---|---|\n"
        f"{rows}\n"
    )
    return path


def _write_rung(
    records_dir: Path, record_id: str, slew_mvus: float, provenance: str = "schematic"
) -> None:
    """A rung record at ``slew_mvus``, in the older bare-number spelling."""
    _write_record(
        records_dir, record_id, f"clause (c) -- rung {slew_mvus:g} mV/us", provenance
    )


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

    #: The #766 re-run of the ratified rung on the committed post-layout netlist.
    COMMITTED_NETLIST_RECORD = "20261205-124849-4f1c558"

    def test_the_re_run_on_the_committed_netlist_parses_and_reads_four_failures(self):
        """#766: the record supersedes the #251 extracted re-run at the same
        slew and is an ordinary rung record, so both derived-record scripts
        can carry it. Its verdict column is the finding filed from it (#777):
        77 PASS, 4 FAIL, where the superseded record read 81/81."""
        rung = rr.parse_record(RECORDS_DIR / f"{self.COMMITTED_NETLIST_RECORD}.md")
        self.assertEqual(
            (rung.slew_mvus, rung.provenance, rung.label), (2.3, "extracted", "e-slew-2.30mvus")
        )
        self.assertEqual(len(rung.status), 81)
        self.assertEqual(
            sorted(c for c, passed in rung.status.items() if not passed),
            ["ff_125c_2.97v", "ff_125c_3.30v", "ff_125c_3.63v", "ss_-40c_2.97v"],
        )
        superseded = rr.parse_record(RECORDS_DIR / f"{RUNG_BEFORE_NUMBER_RECORDS['extracted']}.md")
        self.assertTrue(all(superseded.status[c] for c in ("ff_125c_2.97v", "ss_-40c_2.97v")))

    #: The #791 re-run of that rung on the post-#733 extraction.
    POST_733_RECORD = "20261207-231253-806dad2"

    def test_the_re_run_on_the_post_733_extraction_reads_the_same_four_failures(self):
        """#791: PR #764 moved the extraction (two Nwells tied, sum-C 1961.7 ->
        1985.0 fF in bias_core) and this record re-runs the ratified rung on
        it. It is an ordinary rung record that supersedes the #766 one, and
        its verdict column is the #766 finding unchanged: 77 PASS, the same
        four FAIL."""
        rung = rr.parse_record(RECORDS_DIR / f"{self.POST_733_RECORD}.md")
        self.assertEqual(
            (rung.slew_mvus, rung.provenance, rung.label), (2.3, "extracted", "e-slew-2.30mvus")
        )
        self.assertEqual(len(rung.status), 81)
        before = rr.parse_record(RECORDS_DIR / f"{self.COMMITTED_NETLIST_RECORD}.md")
        self.assertEqual(
            sorted(c for c, passed in rung.status.items() if not passed),
            sorted(c for c, passed in before.status.items() if not passed),
        )

    #: The #794 re-run of that rung on the compacted extraction (DR-033).
    COMPACTED_RECORD = "20261214-183042-2fb9a79"

    def test_the_re_run_on_the_compacted_extraction_reads_the_same_four_failures(self):
        """#794: PR #762 compacted the floorplan (sum-C 7308.6 -> 6795.5 fF in
        temp_por_top) and this record re-runs the ratified rung on it. It is
        an ordinary rung record that supersedes the #791 one, and its verdict
        column is the #766 finding unchanged: 77 PASS, the same four FAIL."""
        rung = rr.parse_record(RECORDS_DIR / f"{self.COMPACTED_RECORD}.md")
        self.assertEqual(
            (rung.slew_mvus, rung.provenance, rung.label), (2.3, "extracted", "e-slew-2.30mvus")
        )
        self.assertEqual(len(rung.status), 81)
        before = rr.parse_record(RECORDS_DIR / f"{self.POST_733_RECORD}.md")
        self.assertEqual(
            sorted(c for c, passed in rung.status.items() if not passed),
            sorted(c for c, passed in before.status.items() if not passed),
        )

    def test_qualified_hold_record_is_not_a_rung_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "20260101-000000-aaaaaaa.md"
            deck = "sim/por-brownout-slew/testbench-hold/tb_por_top_brownout_slew.spice"
            path.write_text(f"- **Netlist provenance**: schematic (`{deck}`)\n")
            self.assertFalse(rr.is_source_record(path))

    def test_a_postlayout_delta_companion_is_not_a_rung_record(self):
        """#791 gave this experiment its first ``sim/postlayout_delta.py``
        companion (``-postlayout-delta``). Its Claim carries no rung, so
        ``rungs_of()`` must skip it like the other derived records (#122) --
        the live companion is skipped, and a rung record that merely mentions
        the suffix mid-id is still a source record."""
        live = RECORDS_DIR / f"{self.POST_733_RECORD}-postlayout-delta.md"
        self.assertTrue(live.is_file())
        self.assertFalse(rr.is_source_record(live))
        self.assertTrue(
            rr.is_source_record(RECORDS_DIR / f"{self.POST_733_RECORD}-postlayout-delta-x.md")
        )
        self.assertTrue(
            rr.is_source_record(RECORDS_DIR / f"{self.POST_733_RECORD}-postlayout-delta-v2-x.md")
        )


def _committed_sources() -> list:
    """Every committed source rung record, parsed."""
    return [
        rr.parse_record(p)
        for p in sorted(RECORDS_DIR.glob("*.md"))
        if rr.is_source_record(p)
    ]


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


class ChosenRungTests(unittest.TestCase):
    """``rungs_of(..., chosen=...)``: explicit per-run selection at a
    contested slew (#723, operator ruling option a).

    The ladder is assembled from synthetic rungs -- schematic at 2.3 (``A``,
    and its re-run ``B``) and 3.4 (``C``); extracted at 2.3 (``D``, and its
    re-run ``E``) and 2.5 (``F``) -- so each resolution and each refusal is
    pinned on its own, without touching the live records.
    """

    A = "20260802-113700-0000001"  # schematic 2.3, contested by B
    B = "20260811-211339-0000002"  # schematic 2.3, the re-run
    C = "20260802-120940-0000003"  # schematic 3.4, uncontested
    D = "20260811-111437-0000004"  # extracted 2.3, contested by E
    E = "20260811-211601-0000005"  # extracted 2.3, the re-run
    F = "20260811-110956-0000006"  # extracted 2.5, uncontested

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.records = Path(tmp.name)
        for record_id, slew_mvus, provenance in (
            (self.A, 2.3, "schematic"),
            (self.B, 2.3, "schematic"),
            (self.C, 3.4, "schematic"),
            (self.D, 2.3, "extracted"),
            (self.E, 2.3, "extracted"),
            (self.F, 2.5, "extracted"),
        ):
            _write_rung(self.records, record_id, slew_mvus, provenance)

    def _ladder(self, provenance: str, *chosen: str) -> list:
        return rr.rungs_of(self.records, provenance, chosen=list(chosen))

    def _ids(self, provenance: str, *chosen: str) -> list:
        return [r.record_id for r in self._ladder(provenance, *chosen)]

    def _refusal(self, provenance: str, *chosen: str) -> str:
        with self.assertRaises(SystemExit) as cm:
            self._ladder(provenance, *chosen)
        self.assertIsInstance(cm.exception.code, str, "refusal must carry a message")
        return cm.exception.code

    # -- resolving a contest ----------------------------------------------

    def test_the_chosen_record_is_carried_and_the_other_at_that_slew_dropped(self):
        self.assertEqual(self._ids("schematic", self.B), [self.B, self.C])
        self.assertEqual(self._ids("schematic", self.A), [self.A, self.C])
        self.assertEqual(self._ids("extracted", self.E), [self.E, self.F])

    def test_a_contest_is_resolved_whichever_record_is_chosen(self):
        """The choice is the operator's: neither the older nor the newer
        record is preferred by the code."""
        for chosen in (self.A, self.B):
            with self.subTest(chosen=chosen):
                ladder = self._ladder("schematic", chosen)
                self.assertEqual(
                    [(r.record_id, r.slew_mvus) for r in ladder],
                    [(chosen, 2.3), (self.C, 3.4)],
                )

    def test_the_dropped_record_is_absent_from_the_derived_from_lines(self):
        lines = rr.derived_from_lines(self._ladder("schematic", self.B), "x.py")
        text = "\n".join(lines)
        self.assertIn(f"`{self.B}`", text)
        self.assertNotIn(self.A, text)

    def test_the_same_id_named_twice_is_one_choice(self):
        self.assertEqual(self._ids("schematic", self.B, self.B), [self.B, self.C])

    # -- one flag value list serves both ladders ---------------------------

    def test_a_chosen_id_of_the_other_provenance_is_ignored_here(self):
        """So the same values can be passed for both ladders."""
        self.assertEqual(self._ids("schematic", self.B, self.E), [self.B, self.C])
        self.assertEqual(self._ids("extracted", self.B, self.E), [self.E, self.F])

    def test_an_other_provenance_id_at_an_uncontested_slew_is_not_a_mistake(self):
        """The uncontested-slew refusal is about this ladder only."""
        self.assertEqual(self._ids("schematic", self.B, self.F), [self.B, self.C])

    def test_an_other_provenance_id_does_not_resolve_a_contest_here(self):
        """Ignored is not mistaken for a choice."""
        message = self._refusal("schematic", self.E)
        self.assertIn("more than one rung at the same slew", message)

    # -- refusals ----------------------------------------------------------

    def test_without_a_choice_a_contest_is_refused_naming_the_flag(self):
        """The #217 refusal, kept word for word and now pointing at the
        flag that settles it."""
        message = self._refusal("schematic")
        self.assertIn("more than one rung at the same slew", message)
        self.assertIn(f"{{2.3: ['{self.A}', '{self.B}']}}", message)
        self.assertIn(USE_RECORD_FLAG, message)

    def test_an_unknown_chosen_id_is_refused(self):
        message = self._refusal("schematic", "20260811-999999-0000000")
        self.assertIn(f"{USE_RECORD_FLAG} 20260811-999999-0000000", message)
        self.assertIn("no rung record", message)

    def test_a_derived_record_id_is_not_a_rung_record_to_choose(self):
        message = self._refusal("schematic", f"{self.C}-boundary")
        self.assertIn("no rung record", message)

    def test_a_chosen_id_at_an_uncontested_slew_is_refused(self):
        """An ignored flag value is a silent mistake, so it is not ignored."""
        message = self._refusal("schematic", self.C)
        self.assertIn(f"{USE_RECORD_FLAG} {self.C}", message)
        self.assertIn("3.4", message)

    def test_two_chosen_ids_at_one_slew_are_refused(self):
        message = self._refusal("schematic", self.A, self.B)
        self.assertIn(USE_RECORD_FLAG, message)
        self.assertIn(self.A, message)
        self.assertIn(self.B, message)

    def test_only_the_contests_left_unresolved_are_refused(self):
        """One of two contests settled: the refusal names the other one, not
        the slew the operator already settled."""
        rerun_c = "20260811-211400-0000007"
        _write_rung(self.records, rerun_c, 3.4)
        message = self._refusal("schematic", self.B)
        self.assertIn(self.C, message)
        self.assertIn(rerun_c, message)
        self.assertNotIn(self.A, message)
        self.assertNotIn(self.B, message)
        self.assertEqual(self._ids("schematic", self.B, rerun_c), [self.B, rerun_c])

    def test_a_ladder_without_a_contest_needs_no_choice(self):
        for record_id in (self.A, self.B):
            (self.records / f"{record_id}.md").unlink()
        self.assertEqual(self._ids("schematic"), [self.C])


class CommittedLadderChoiceTests(unittest.TestCase):
    """``rungs_of()`` over the live ``records/``, read only, with a choice.

    Both #251 records re-run the 2.30 mV/us rung at their provenance, so
    without a choice both live ladders refuse (#217). The operator ruling on
    #723 names no record as permanently current -- it lets an operator say so
    per run -- so these tests pass the #251 records as that per-run choice
    and pin that each ladder then carries the chosen record, every other rung
    of its provenance, and not the record the choice drops. A later re-run at
    another slew makes the refusal surface again: that is the contract
    working, not a test to loosen.
    """

    def test_each_ladder_carries_the_chosen_record_at_the_contested_slew(self):
        for provenance in rr.PROVENANCES:
            chosen = _ladder_choice(provenance)
            with self.subTest(provenance=provenance):
                ladder = rr.rungs_of(RECORDS_DIR, provenance, chosen=chosen)
                carried = [r.record_id for r in ladder]
                self.assertEqual([r.record_id for r in ladder if r.slew_mvus == 2.3],
                                 chosen[:1])
                for record in chosen[1:]:
                    self.assertIn(record, carried)
                for dropped in _dropped_by_choice(provenance):
                    self.assertNotIn(dropped, carried)

    def test_every_other_rung_of_the_provenance_is_still_carried(self):
        for provenance in rr.PROVENANCES:
            with self.subTest(provenance=provenance):
                committed = {
                    r.record_id for r in _committed_sources()
                    if r.provenance == provenance
                }
                ladder = rr.rungs_of(RECORDS_DIR, provenance,
                                     chosen=_ladder_choice(provenance))
                self.assertEqual(
                    {r.record_id for r in ladder},
                    committed - _dropped_by_choice(provenance),
                )
                self.assertEqual(
                    [r.slew_mvus for r in ladder],
                    sorted(r.slew_mvus for r in ladder),
                )

    def test_without_a_choice_both_live_ladders_still_refuse(self):
        for provenance in rr.PROVENANCES:
            with self.subTest(provenance=provenance):
                with self.assertRaises(SystemExit) as cm:
                    rr.rungs_of(RECORDS_DIR, provenance)
                message = cm.exception.code
                self.assertIn("more than one rung at the same slew", message)
                self.assertIn(RUNG_BEFORE_NUMBER_RECORDS[provenance], message)
                for contested in _dropped_by_choice(provenance):
                    self.assertIn(contested, message)
                self.assertIn(USE_RECORD_FLAG, message)


class DerivedRecordChoiceTests(unittest.TestCase):
    """Both derived-record scripts, end to end, over a COPY of the live rungs.

    #720's ``DerivedRecordRegenerationTests`` (test_control_shared_helpers.py)
    pin that each committed derived record reproduces byte for byte from the
    rungs up to its own id. These pin the other side of #723: on the live
    ladder, where the 2.30 mV/us rung is contested at both provenances, the
    scripts refuse without ``--use-record`` exactly as before and write
    nothing; with it they write a NEW derived record -- named after the
    chronologically last source they carried, so never a committed one's name
    -- that cites the chosen rung and not the record it contests, and say
    which flag value reproduces it. The rungs are copied to a temporary
    directory first: the live ``records/`` is append-only evidence and is
    never written to.
    """

    BOUNDARY = "analyze_boundary.py"
    TRANSITION_BAND = "analyze_transition_band.py"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.records = Path(tmp.name)
        for p in sorted(RECORDS_DIR.glob("*.md")):
            if rr.is_source_record(p):
                shutil.copy(p, self.records / p.name)
        self.before = self._snapshot()

    def _snapshot(self) -> dict:
        return {p.name: p.read_bytes() for p in sorted(self.records.glob("*.md"))}

    def _run(self, script: str, argv: list) -> int:
        mod = _load(EXPERIMENT_DIR / script, script[:-3])
        with unittest.mock.patch.object(mod, "RECORDS_DIR", self.records), \
                contextlib.redirect_stdout(io.StringIO()):
            return mod.main(argv)

    def _refusal(self, script: str, argv: list) -> str:
        with self.assertRaises(SystemExit) as cm:
            self._run(script, argv)
        return cm.exception.code

    def _field(self, derived: str, field: str) -> str:
        """The bullet block ``- **<field>**: ...`` and its indented lines."""
        text = (self.records / derived).read_text()
        bullet = f"- **{field}**"
        self.assertIn(bullet, text, f"{derived} has no {field} field")
        return text.split(bullet, 1)[1].split("\n\n", 1)[0]

    def _assert_only_new_file(self, derived: str) -> None:
        after = self._snapshot()
        self.assertEqual(set(after) - set(self.before), {derived})
        self.assertEqual(
            {name: after[name] for name in self.before}, self.before,
            "a source record was rewritten",
        )

    def test_without_the_flag_each_invocation_refuses_as_before(self):
        """#217 contract kept, message additionally naming the flag; nothing
        written."""
        for script, argv in (
            (self.BOUNDARY, []),
            (self.BOUNDARY, ["--provenance", "extracted"]),
            (self.TRANSITION_BAND, []),
        ):
            with self.subTest(script=script, argv=argv):
                message = self._refusal(script, argv)
                expected = ("one extracted DUT" if "extracted" in argv
                            else "more than one rung at the same slew")
                self.assertIn(expected, message)
                self.assertIn(USE_RECORD_FLAG, message)
                self.assertEqual(self._snapshot(), self.before)

    def test_boundary_writes_a_new_record_citing_the_chosen_schematic_rung(self):
        chosen = RUNG_BEFORE_NUMBER_RECORDS["schematic"]
        self.assertEqual(self._run(self.BOUNDARY, ["--use-record", chosen]), 0)
        derived = f"{chosen}-boundary.md"
        self._assert_only_new_file(derived)
        derived_from = self._field(derived, "Derived from")
        self.assertIn(f"`{chosen}`", derived_from)
        for dropped in CONTESTED_BY_RERUN["schematic"]:
            self.assertNotIn(dropped, derived_from)

    def test_delta_revisions_do_not_change_either_slew_analysis(self):
        chosen = "20261231-050536-179120c"
        args = ["--use-record", chosen]
        before = rr.rungs_of(self.records, "schematic", chosen=[chosen])
        for revision in (2, 10):
            delta = f"20261220-043415-d865fa6-postlayout-delta-v{revision}.md"
            (self.records / delta).write_text("- **Claim**: none of its own.\n")
        self.assertEqual(rr.rungs_of(self.records, "schematic", chosen=[chosen]), before)
        for script in (self.BOUNDARY, self.TRANSITION_BAND):
            with self.subTest(script=script):
                self.assertEqual(self._run(script, args), 0)

    def test_boundary_writes_a_new_record_citing_the_chosen_extracted_rung(self):
        """The record is named after the chronologically last source it
        carried, the newest of the #777 re-takes."""
        argv = ["--provenance", "extracted", *_use_record_flags(DECEMBER_LADDER_CHOICE)]
        self.assertEqual(self._run(self.BOUNDARY, argv), 0)
        derived = f"{LADDER_RETAKE_RECORDS[-1]}-boundary.md"
        self._assert_only_new_file(derived)
        derived_from = self._field(derived, "Derived from")
        for record in DECEMBER_LADDER_CHOICE:
            self.assertIn(f"`{record}`", derived_from)
        for dropped in _dropped_by_choice("extracted"):
            if dropped not in DECEMBER_LADDER_CHOICE:
                self.assertNotIn(dropped, derived_from)
        self.assertNotIn(RUNG_BEFORE_NUMBER_RECORDS["extracted"], derived_from)
        for august in ("20260811-110825-73ef5e3", "20260811-063855-6d69544"):
            self.assertNotIn(august, derived_from)

    def test_boundary_accepts_single_rung_extractions(self):
        for record_id in ("20261205-124849-4f1c558", "20261207-231253-806dad2"):
            with self.subTest(record_id=record_id):
                argv = ["--provenance", "extracted", "--use-record", record_id]
                self.assertEqual(self._run(self.BOUNDARY, argv), 0)
                derived = f"{record_id}-boundary.md"
                self._assert_only_new_file(derived)
                report = (self.records / derived).read_text()
                self.assertIn("**Extracted DUT sha256**", report)
                self.assertIn("no tested rung passes 81/81", report)
                sources = self._field(derived, "Derived from").split("- **Rung selection**")[0]
                self.assertIn(f"`{record_id}`", sources)
                self.assertEqual(sources.count("/81 PASS"), 1)
                self.before = self._snapshot()

    def test_boundary_selects_all_rungs_of_the_named_extraction(self):
        argv = ["--provenance", "extracted", "--use-record", DECEMBER_LADDER_CHOICE[0]]
        self.assertEqual(self._run(self.BOUNDARY, argv), 0)
        derived = f"{LADDER_RETAKE_RECORDS[-1]}-boundary.md"
        self._assert_only_new_file(derived)
        sources = self._field(derived, "Derived from").split("- **Rung selection**")[0]
        self.assertEqual(sources.count("/81 PASS"), 4)
        for record_id in DECEMBER_LADDER_CHOICE:
            self.assertIn(f"`{record_id}`", sources)

    def test_boundary_preserves_existing_archives_for_extraction_choices(self):
        for archive in RECORDS_DIR.glob("*-boundary.md"):
            shutil.copy(archive, self.records)
        before = self._snapshot()
        for record_id in DECEMBER_LADDER_CHOICE:
            with self.subTest(record_id=record_id):
                self.assertEqual(self._run(self.BOUNDARY, [
                    "--provenance", "extracted", "--use-record", record_id,
                ]), 0)
                self.assertEqual(self._snapshot(), before)

        august = ["--provenance", "extracted", "--use-record", "20260811-111437-88888f3"]
        self.assertEqual(self._run(self.BOUNDARY, august), 0)
        self.assertEqual(self._snapshot(), before)

        # Dropping an earlier source changes the ladder but keeps its latest
        # record ID. Neither the legacy archive nor any other record may change.
        (self.records / "20260811-063855-6d69544.md").unlink()
        before = self._snapshot()
        self.assertIn("record ID collision", self._refusal(self.BOUNDARY, august))
        self.assertEqual(self._snapshot(), before)

    def test_august_archive_replays_beside_a_dirty_or_unavailable_stored_rung(self):
        from harness import evidence_store, report
        from harness.testbench import Testbench
        from testutil import FAKE_BROKER_ENV, fake_klt_get

        mod = _load(EXPERIMENT_DIR / self.BOUNDARY, "analyze_boundary")
        august = "20260811-111437-88888f3"
        december = "20261205-124849-4f1c558"
        for path in self.records.glob("202612*.md"):
            if path.stem != december:
                path.unlink()
        shutil.copy(RECORDS_DIR / f"{august}-boundary.md", self.records)

        # Supply the bytes named by the actual December manifest through the
        # artifact-get stand-in. The replay checkout lacks its run commit.
        root = self.records / "checkout"
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        fragment = root / mod.EXTRACTED_FRAGMENT
        fragment.parent.mkdir(parents=True)
        fragment.write_bytes(subprocess.check_output(
            ["git", "show", f"4f1c5587:{mod.EXTRACTED_FRAGMENT}"], cwd=REPO_ROOT,
        ))
        experiment = fragment.parent.parent
        tb = Testbench(fragment.parent, fragment.stem, fragment)
        snapshot = report.write_netlist_snapshot(tb, experiment, december, root / "fixture")
        manifest = evidence_store.manifest_relpath(experiment.name, december)
        (root / manifest).parent.mkdir(parents=True)
        shutil.copy(REPO_ROOT / manifest, root / manifest)
        name = f"{experiment.name}/{december}/netlist-snapshots/{december}.spice"
        measured = snapshot.read_bytes()
        objects = {name: measured.replace(b"* Frozen", b"* Broken", 1)}
        get = fake_klt_get(objects)
        fetch = functools.partial(evidence_store.fetch_snapshot, klt=sys.executable,
                                  env=FAKE_BROKER_ENV, run=get)
        args = ["--provenance", "extracted", "--use-record", august]
        record = self.records / f"{december}.md"
        clean = record.read_text()
        with unittest.mock.patch.object(mod, "REPO_ROOT", root), \
                unittest.mock.patch.object(mod, "RECORDS_DIR", self.records), \
                unittest.mock.patch.object(evidence_store, "fetch_snapshot", fetch), \
                contextlib.redirect_stdout(io.StringIO()):
            before = self._snapshot()
            # A changed header leaves the fragment intact but invalidates the object.
            with self.assertRaisesRegex(SystemExit, "differs from its artifact manifest"):
                mod.main(args)
            self.assertEqual(self._snapshot(), before)
            objects[name] = measured
            for state in ("(clean)", "(dirty)"):
                with self.subTest(state=state):
                    record.write_text(clean.replace("(clean)", state))
                    before = self._snapshot()
                    self.assertEqual(mod.main(args), 0)
                    with self.assertRaisesRegex(SystemExit, "one extracted DUT"):
                        mod.main([*args, "--use-record", december])
                    self.assertEqual(self._snapshot(), before)
            # The second replay can use the verified cache. No corner logs
            # or unrelated run were requested.
            self.assertEqual([cmd[3] for cmd in get.calls if cmd[-1] != "--help"],
                             [f"{root / manifest}#{name}"] * 2)
            record.write_text(record.read_text().replace(tb.netlist_sha256, "0" * 64))
            before = self._snapshot()
            with self.assertRaisesRegex(SystemExit, "differs from the recorded sha256"):
                mod.main(args)
            self.assertEqual(self._snapshot(), before)

    def test_boundary_reuses_august_schematic_archive_with_a_named_rung(self):
        archive = "20260802-134958-dd0cd60-boundary.md"
        shutil.copy(RECORDS_DIR / archive, self.records)
        before = self._snapshot()
        self.assertEqual(self._run(self.BOUNDARY, ["--use-record", "20260802-113700-3c3e728"]), 0)
        self.assertEqual(self._snapshot(), before)

    def test_explicit_and_implicit_extraction_reuse_the_first_archive(self):
        for path in self.records.glob("*.md"):
            if path.stem not in DECEMBER_LADDER_CHOICE:
                path.unlink()
        archive = self.records / f"{max(DECEMBER_LADDER_CHOICE)}-boundary.md"
        implicit = ["--provenance", "extracted"]
        explicit = [*implicit, "--use-record", DECEMBER_LADDER_CHOICE[0]]
        for first, second in ((explicit, implicit), (implicit, explicit)):
            with self.subTest(first=first):
                self.assertEqual(self._run(self.BOUNDARY, first), 0)
                before = self._snapshot()
                self.assertEqual(self._run(self.BOUNDARY, second), 0)
                self.assertEqual(self._snapshot(), before)
                archive.unlink()

    def test_boundary_rejects_altered_conclusions_and_metadata(self):
        archive = self.records / f"{max(DECEMBER_LADDER_CHOICE)}-boundary.md"
        original = (RECORDS_DIR / archive.name).read_text()
        args = ["--provenance", "extracted", "--use-record", DECEMBER_LADDER_CHOICE[0]]
        for old, new in (
            ("no tested rung passes 81/81", "one tested rung passes 81/81"),
            ("**Extracted DUT sha256**: `", "**Extracted DUT sha256**: `00"),
            ("2.3 mV/us\n", "2.31 mV/us\n"),
        ):
            with self.subTest(old=old):
                altered = original.replace(old, new, 1)
                self.assertNotEqual(original, altered)
                archive.write_text(altered)
                self.assertIn("record ID collision", self._refusal(self.BOUNDARY, args))
                self.assertEqual(archive.read_text(), altered)

    def test_boundary_requires_choices_only_for_repeated_slews_on_the_selected_dut(self):
        argv = ["--provenance", "extracted", "--use-record", "20260811-110825-73ef5e3"]
        message = self._refusal(self.BOUNDARY, argv)
        self.assertIn("more than one rung at the same slew", message)
        self.assertIn("20260811-111437-88888f3", message)
        self.assertIn("20260811-211601-431ce50", message)
        for record_id in DECEMBER_LADDER_CHOICE:
            self.assertNotIn(record_id, message)
        self.assertEqual(self._snapshot(), self.before)

    def test_boundary_refuses_choices_from_different_extractions(self):
        argv = ["--provenance", "extracted", *_use_record_flags([
            "20260811-211601-431ce50", *LADDER_RETAKE_RECORDS,
        ])]
        self.assertIn("one extracted DUT", self._refusal(self.BOUNDARY, argv))
        self.assertEqual(self._snapshot(), self.before)

    def test_transition_band_writes_a_new_record_citing_the_chosen_schematic_rung(self):
        chosen = RUNG_BEFORE_NUMBER_RECORDS["schematic"]
        self.assertEqual(self._run(self.TRANSITION_BAND, ["--use-record", chosen]), 0)
        derived = f"{chosen}-transition-band.md"
        self._assert_only_new_file(derived)
        derived_from = self._field(derived, "Derived from")
        self.assertIn(f"`{chosen}`", derived_from)
        for dropped in CONTESTED_BY_RERUN["schematic"]:
            self.assertNotIn(dropped, derived_from)

    def test_each_new_record_says_which_flag_value_reproduces_it(self):
        """``Derived from`` names the script to re-run; the record must also
        carry the ``--use-record`` value the re-run needs, since without it
        the script refuses on the same records."""
        schematic = RUNG_BEFORE_NUMBER_RECORDS["schematic"]
        for script, provenance, suffix, newest in (
            (self.BOUNDARY, "schematic", "boundary", schematic),
            (self.BOUNDARY, "extracted", "boundary", LADDER_RETAKE_RECORDS[-1]),
            (self.TRANSITION_BAND, "schematic", "transition-band", schematic),
        ):
            argv = ([] if provenance == "schematic" else ["--provenance", provenance])
            chosen = (DECEMBER_LADDER_CHOICE if provenance == "extracted"
                      else _ladder_choice(provenance))
            argv += _use_record_flags(chosen)
            with self.subTest(script=script, argv=argv):
                self.assertEqual(self._run(script, argv), 0)
                selection = self._field(f"{newest}-{suffix}.md", "Rung selection")
                self.assertIn(USE_RECORD_FLAG, selection)
                for record_id in chosen:
                    self.assertIn(f"`{record_id}`", selection)

    def test_the_other_ladders_choice_leaves_no_trace_in_this_record(self):
        """The same two values passed to the schematic record: only the
        schematic one is named."""
        schematic = RUNG_BEFORE_NUMBER_RECORDS["schematic"]
        extracted = RUNG_BEFORE_NUMBER_RECORDS["extracted"]
        argv = ["--use-record", schematic, "--use-record", extracted]
        self.assertEqual(self._run(self.BOUNDARY, argv), 0)
        selection = self._field(f"{schematic}-boundary.md", "Rung selection")
        self.assertIn(schematic, selection)
        self.assertNotIn(extracted, selection)

    def test_the_flag_is_repeatable_on_both_scripts(self):
        schematic = RUNG_BEFORE_NUMBER_RECORDS["schematic"]
        extracted = RUNG_BEFORE_NUMBER_RECORDS["extracted"]
        argv = ["--use-record", schematic, "--use-record", extracted]
        for script, derived in (
            (self.BOUNDARY, f"{schematic}-boundary.md"),
            (self.TRANSITION_BAND, f"{schematic}-transition-band.md"),
        ):
            with self.subTest(script=script):
                self.assertEqual(self._run(script, argv), 0)
                self.assertTrue((self.records / derived).exists())

    def test_the_scripts_refusals_reach_the_command_line(self):
        """A bad flag value stops the script with the message, not a trace."""
        for script in (self.BOUNDARY, self.TRANSITION_BAND):
            with self.subTest(script=script):
                unknown = "20260811-999999-0000000"
                message = self._refusal(script, ["--use-record", unknown])
                self.assertIn("no rung record", message)
                self.assertEqual(self._snapshot(), self.before)


if __name__ == "__main__":
    unittest.main()
