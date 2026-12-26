#!/usr/bin/env python3
"""``sim/por-brownout-slew/testbench/gen_rung.py``'s manifest (#766).

The falling-slew rung's measurement windows shift with the supply, and the
generator used to pick one of three window sets with a ``.control``
``if``/``else`` on a measured value -- the one shape a ``klt sim`` request
cannot carry, so this deck could not run on the batch fleet. The generator
now measures all three window sets unconditionally, under distinct names, and
``measure`` selects among them on the settled VDD.

No PDK, no ngspice: these render the manifest and compare it with the
committed ``tb.json`` files.

    python3 -m unittest discover -s sim/tests -t sim/tests -v
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness.klt_batch import spec_row_of  # noqa: E402

EXPERIMENT_DIR = SIM_DIR / "por-brownout-slew"
TESTBENCH_DIR = EXPERIMENT_DIR / "testbench"
POSTLAYOUT_DIR = EXPERIMENT_DIR / "testbench-postlayout"

# The generator is a script in a hyphenated directory; load it by path, as
# test_rung_record.py loads ``_rung_record.py``.
_spec = importlib.util.spec_from_file_location("gen_rung", TESTBENCH_DIR / "gen_rung.py")
gen_rung = importlib.util.module_from_spec(_spec)
sys.modules["gen_rung"] = gen_rung
_spec.loader.exec_module(gen_rung)

#: The rung ``testbench/`` is committed at, and the arguments that wrote the
#: committed files.
COMMITTED = {"slew_mvus": 2.3, "label": "e-slew-2.30mvus"}
COMMITTED_SUPERSEDES = "20260802-113700-3c3e728"

#: The cards that do not depend on the supply.
SHARED_MIN = "rst_r_min_overall"
SHARED_FINDS = ("vrst_pre", "vdd_settled")
#: The quantities each of the three window sets measures as a ``min`` over
#: the dip window, or as a ``find`` at an instant inside it.
WINDOW_MINS = ("bok_r_min", "rst_r_min", "praw_r_min")
WINDOW_FINDS = ("vrst_floor", "vdd_dip")
#: Which supply point's window set a card belongs to.
SUPPLY_SUFFIXES = ("hi", "nom", "lo")
#: The seven reported quantities, in the order every committed record's
#: result table prints them.
MEASURE_KEYS = (
    "resetn_pre_dip_v",
    "vdd_dip_v",
    "bias_ok_ratio_min_in_dip",
    "resetn_ratio_min_in_dip",
    "por_raw_ratio_min_in_dip",
    "resetn_ratio_min_overall",
    "resetn_floor_in_dip_mv",
)
#: Which window-set base each selecting ``measure`` entry reads.
SELECTED = {
    "vdd_dip_v": "vdd_dip",
    "bias_ok_ratio_min_in_dip": "bok_r_min",
    "resetn_ratio_min_in_dip": "rst_r_min",
    "por_raw_ratio_min_in_dip": "praw_r_min",
    "resetn_floor_in_dip_mv": "vrst_floor",
}
#: The bounds the manifest has always graded, check by check.
CHECK_BOUNDS = {
    "resetn_pre_dip_v": {"min": 2.8},
    "vdd_dip_v": {"max": 1.05},
    "bias_ok_ratio_min_in_dip": {"max": 0.5},
    "resetn_ratio_min_in_dip": {"max": 0.1},
    "resetn_ratio_min_overall": {"max": 0.15},
}

_MEAS_RE = re.compile(r"^meas tran (\w+) (min|find) ")
_CARD_TIME_RE = re.compile(r"\b(?:at|from|to)=([0-9.]+)(m?)\b")
_SI_RE = re.compile(r"([0-9.]+)(m?)\Z")
_SI_SECONDS = {"": 1.0, "m": 1e-3}


def _seconds(value: str, suffix: str) -> float:
    return float(value) * _SI_SECONDS[suffix]


def _cards(analyses) -> dict[str, tuple[str, str]]:
    """``name -> (kind, card)`` of every control-block ``meas`` card."""
    out = {}
    for line in analyses:
        m = _MEAS_RE.match(line.strip())
        if m:
            out[m.group(1)] = (m.group(2), line.strip())
    return out


def _card_end_s(card: str) -> float:
    """Where a card stops looking: a ``min``'s ``to=``, a ``find``'s ``at=``."""
    return max(_seconds(*m.groups()) for m in _CARD_TIME_RE.finditer(card))


class RungManifestTests(unittest.TestCase):
    def manifest(self, slew_mvus: float = COMMITTED["slew_mvus"]) -> dict:
        return gen_rung.render_manifest(slew_mvus, COMMITTED["label"])

    def test_the_control_block_carries_no_conditional(self):
        """``klt_batch.translate_deck`` stops at the first ``if`` (#766): a
        request has no control flow, so every card must run unconditionally."""
        for line in self.manifest()["analyses"]:
            self.assertNotIn(line.strip().split(" ")[0], ("if", "else", "end"), line)

    def test_every_window_set_is_measured_once_under_its_own_name(self):
        cards = _cards(self.manifest()["analyses"])
        self.assertEqual(
            {name for name, (kind, _) in cards.items() if kind == "min"},
            {SHARED_MIN, *(f"{b}_{s}" for b in WINDOW_MINS for s in SUPPLY_SUFFIXES)},
        )
        self.assertEqual(
            {name for name, (kind, _) in cards.items() if kind == "find"},
            {*SHARED_FINDS, *(f"{b}_{s}" for b in WINDOW_FINDS for s in SUPPLY_SUFFIXES)},
        )
        self.assertEqual(len(cards), 1 + 2 + 3 * (len(WINDOW_MINS) + len(WINDOW_FINDS)))

    def test_each_supply_points_window_is_its_own(self):
        """The edge that realizes the rung's slew is longest at the highest
        supply, so a window set's end (its ``min`` ``to=``, its ``find``
        ``at=``) must fall in supply order -- a set that copied another
        supply point's window would measure the wrong instants."""
        cards = _cards(self.manifest()["analyses"])
        for base in WINDOW_MINS + WINDOW_FINDS:
            with self.subTest(base=base):
                ends = {s: _card_end_s(cards[f"{base}_{s}"][1]) for s in SUPPLY_SUFFIXES}
                self.assertGreater(ends["hi"], ends["nom"])
                self.assertGreater(ends["nom"], ends["lo"])

    def test_measure_still_reports_the_seven_quantities(self):
        measure = self.manifest()["measure"]
        self.assertEqual(tuple(measure), MEASURE_KEYS)
        self.assertEqual(measure["resetn_pre_dip_v"], "vrst_pre")
        self.assertEqual(measure["resetn_ratio_min_overall"], "rst_r_min_overall")

    def test_measure_selects_each_window_set_on_the_settled_vdd(self):
        measure = self.manifest()["measure"]
        vdd_nom = gen_rung.NOMINAL_SUPPLY_V
        vdd_hi = vdd_nom * (1 + gen_rung.SUPPLY_TOLERANCE)
        vdd_lo = vdd_nom * (1 - gen_rung.SUPPLY_TOLERANCE)
        hi, lo = f"{(vdd_hi + vdd_nom) / 2:g}", f"{(vdd_nom + vdd_lo) / 2:g}"
        self.assertEqual((hi, lo), ("3.465", "3.135"))
        for key, base in SELECTED.items():
            with self.subTest(key=key):
                select = (f"vdd_settled gt {hi} ? {base}_hi : "
                          f"vdd_settled gt {lo} ? {base}_nom : {base}_lo")
                self.assertEqual(
                    measure[key],
                    f"({select})*1e3" if key == "resetn_floor_in_dip_mv" else select,
                )

    def test_a_comparison_is_never_spelled_with_a_bare_angle_bracket(self):
        """klt refuses a bare ``<``/``>`` in an ``expr`` (I/O redirection in
        ngspice's control language), so the selection must say ``gt``."""
        for expr in self.manifest()["measure"].values():
            self.assertNotRegex(expr, "[<>]", expr)

    def test_every_card_lies_inside_the_transient(self):
        """No card can come back absent at any grid point: each is a ``min``
        over a window or a ``find`` at an instant inside the simulated span,
        at every slew the ladder uses."""
        for slew_mvus in (2300.0, 23.0, 7.667, 2.3, 0.77):
            with self.subTest(slew_mvus=slew_mvus):
                analyses = self.manifest(slew_mvus)["analyses"]
                (tran,) = [line for line in analyses if line.strip().startswith("tran ")]
                stop_s = _seconds(*_SI_RE.match(tran.split()[2]).groups())
                for card in {card for _, card in _cards(analyses).values()}:
                    self.assertLessEqual(_card_end_s(card), stop_s, card)

    def test_the_checks_are_the_bounds_they_have_always_been(self):
        checks = self.manifest()["checks"]
        self.assertEqual(
            {name: {k: v for k, v in check.items() if k != "description"}
             for name, check in checks.items()},
            CHECK_BOUNDS,
        )


class RowTagTests(unittest.TestCase):
    """Only a dip inside ``por-brownout`` clause (c) may count toward the row
    (#878); a faster rung keeps the numeric check."""

    def test_the_row_is_tagged_only_up_to_the_qualifying_slew(self):
        for slew, row in ((0.77, "por-brownout"), (2.30, "por-brownout"),
                          (2.301, ""), (3.40, ""), (7.667, "")):
            with self.subTest(slew=slew):
                manifest = gen_rung.render_manifest(slew, "rung")
                postlayout = gen_rung.render_postlayout_manifest(manifest, None)
                for rendered in (manifest, postlayout):
                    check = rendered["checks"]["resetn_ratio_min_in_dip"]
                    self.assertEqual(spec_row_of(check["description"]), row)
                    self.assertEqual(check["max"], 0.1)


class CommittedRungTests(unittest.TestCase):
    """``testbench/`` holds one rung, overwritten between rungs; what is
    committed for it must be what the generator writes, or a hand edit has
    drifted from the generator that regenerates the next rung."""

    def test_the_committed_files_are_what_the_generator_writes(self):
        manifest = gen_rung.render_manifest(**COMMITTED)
        self.assertEqual(
            json.dumps(manifest, indent=2) + "\n", (TESTBENCH_DIR / "tb.json").read_text()
        )
        postlayout = gen_rung.render_postlayout_manifest(manifest, COMMITTED_SUPERSEDES)
        self.assertEqual(
            json.dumps(postlayout, indent=2) + "\n",
            (POSTLAYOUT_DIR / "tb.json").read_text(),
        )
        stimulus = gen_rung.render_stimulus(COMMITTED["slew_mvus"], COMMITTED["label"])
        self.assertEqual(stimulus, (TESTBENCH_DIR / "stimulus.spice").read_text())

    def test_both_committed_manifests_carry_the_same_deck(self):
        schematic = json.loads((TESTBENCH_DIR / "tb.json").read_text())
        extracted = json.loads((POSTLAYOUT_DIR / "tb.json").read_text())
        for key in ("analyses", "measure", "checks", "options", "corners", "temperatures_c"):
            with self.subTest(key=key):
                self.assertEqual(schematic[key], extracted[key])


if __name__ == "__main__":
    unittest.main()
