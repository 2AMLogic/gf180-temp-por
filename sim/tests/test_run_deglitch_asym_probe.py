#!/usr/bin/env python3
"""run_deglitch_asym_probe.py's ablation shunts come from the extraction (#716).

No PDK, no ngspice: these parse Python and netlist text only.

The probe's three ``sch+*`` variants exist to splice the extraction's parasitic
shunt capacitances -- and nothing else -- onto the schematic netlist, so the
post-layout dwell delta can be attributed to the right one of them. Those three
values were hand-copied constants, and the ``NDG`` one had silently drifted
36.5 % below the committed extraction while every deck still simulated fine.
The tests below pin the wiring, not a number: the values are read from the
extracted netlist through ``postlayout_delta.parasitics_by_net`` (the repo's
one parser for that network), so a different netlist must yield different
spliced cards and a different Variants table.

    python3 -m unittest discover -s sim/tests -v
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

from postlayout_delta import parasitics_by_net  # noqa: E402

CONTROL = SIM_DIR / "por-output-chain-deglitch" / "control" / "run_deglitch_asym_probe.py"
EXTRACTED = REPO_ROOT / "layout" / "postlayout" / "por_output_chain.spice"

#: The committed extraction's lumped ground C on the deglitch filter's own
#: nodes, as of the klt 0.8.0 re-extraction (#400). ``NDG`` moved twice
#: since: 5.2682676e-14 on klt 0.6.0, 5.3184408e-14 on 0.8.0 with the track
#: drawn the full row width, and 2.7862091e-14 once #777 drew it only as far
#: as its own risers reach and landed ``XCDG``'s escape beside the deglitch
#: devices. #942 widened ``XCDG`` to 12 x 12 um: 2.8192736e-14. The probe's
#: decks and ``results.md`` have NOT been re-run for that and describe 11 um. A re-extraction that moves one of them must move this fixture
#: too -- and the probe's committed decks and ``results.md`` with it: those
#: carry the values of the extraction they were last run against.
COMMITTED_SHUNTS = {"NDG": 2.8192736e-14, "NDGP": 3.4117005e-14, "NDGN": 3.4262384e-14}

#: The fF spelling ``variants()`` gives each of ``COMMITTED_SHUNTS``.
COMMITTED_FF = {"NDG": "28.19", "NDGP": "34.12", "NDGN": "34.26"}

#: Nothing like the committed extraction, so a literal left behind shows up.
SYNTHETIC_SHUNTS = {"NDG": 1e-13, "NDGP": 2.5e-14, "NDGN": 7.5e-15}
SYNTHETIC_FF = {"NDG": "100.00", "NDGP": "25.00", "NDGN": "7.50"}


def _load_control():
    """Import the control by path -- it is a script, not an importable module."""
    spec = importlib.util.spec_from_file_location("run_deglitch_asym_probe", CONTROL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_deglitch_asym_probe"] = module
    spec.loader.exec_module(module)
    return module


probe = _load_control()


def spliced_cards(text: str) -> dict[str, tuple[str, ...]]:
    """The ``Cabl_*`` cards ``dut_netlist()`` inserted, by card name."""
    cards: dict[str, tuple[str, ...]] = {}
    for raw in text.splitlines():
        tokens = raw.split()
        if tokens and tokens[0].startswith("Cabl_"):
            cards[tokens[0]] = tuple(tokens[1:])
    return cards


def expected_cards(shunts: dict[str, float], *nets: str) -> dict[str, tuple[str, ...]]:
    """The ``Cabl_*`` cards splicing ``nets`` of ``shunts``, as ngspice sees them."""
    return {f"Cabl_{net.lower()}": (net, "VSS", repr(shunts[net])) for net in nets}


def variant_table(shunts: dict[str, float]) -> dict[str, str]:
    return dict(probe.variants(shunts))


class CommittedExtractionTests(unittest.TestCase):
    """The wiring, against the netlist the probe actually runs."""

    def test_shunts_are_the_shared_parser_view_of_the_committed_extraction(self):
        by_net = parasitics_by_net(EXTRACTED)
        shunts = probe.deglitch_shunts()
        self.assertEqual(set(shunts), set(COMMITTED_SHUNTS))
        for net, c_f in COMMITTED_SHUNTS.items():
            with self.subTest(net=net):
                self.assertEqual(shunts[net], by_net[net]["c_f"])
                self.assertEqual(shunts[net], c_f)

    def test_ablation_variants_splice_exactly_the_extraction_shunts(self):
        shunts = probe.deglitch_shunts()
        for variant, nets in (
            ("sch+cndg", ("NDG",)),
            ("sch+ctail", ("NDGP", "NDGN")),
            ("sch+call", ("NDG", "NDGP", "NDGN")),
        ):
            with self.subTest(variant=variant):
                self.assertEqual(
                    spliced_cards(probe.dut_netlist(variant)),
                    expected_cards(shunts, *nets),
                )
                self.assertEqual(
                    spliced_cards(probe.dut_netlist(variant, shunts)),
                    expected_cards(shunts, *nets),
                )

    def test_variant_descriptions_quote_the_extraction_in_fF(self):
        table = variant_table(probe.deglitch_shunts())
        self.assertEqual(
            list(table), ["schematic", "postlayout", "sch+cndg", "sch+ctail", "sch+call"]
        )
        ff = COMMITTED_FF
        self.assertEqual(
            table["sch+cndg"], f"schematic + the extraction's NDG shunt only ({ff['NDG']} fF)"
        )
        self.assertEqual(
            table["sch+ctail"],
            f"schematic + the extraction's NDGP/NDGN tail shunts only ({ff['NDGP']} / {ff['NDGN']} fF)",
        )
        self.assertEqual(
            table["sch+call"],
            f"schematic + all three of those shunts ({ff['NDG']} / {ff['NDGP']} / {ff['NDGN']} fF)",
        )

    def test_unknown_variant_is_still_refused(self):
        with self.assertRaises(SystemExit):
            probe.dut_netlist("sch+nothing")


class SyntheticExtractionTests(unittest.TestCase):
    """A different netlist must move every number the probe publishes."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def netlist(self, *cards: str) -> Path:
        """A stand-in extraction holding exactly ``cards``."""
        path = self.root / f"netlist{len(list(self.root.iterdir()))}.spice"
        path.write_text("* synthetic extraction\n" + "\n".join(cards) + "\n")
        return path

    def synthetic(self) -> Path:
        return self.netlist(
            "C_1 NDG VSS 1e-13",
            "C_2 NDGP VSS 2.5e-14",
            "C_3 NDGN VSS 7.5e-15",
            "Ccc__1__9 NDG PGDG 9.9e-15",
        )

    def test_a_different_extraction_moves_the_spliced_cards_and_the_descriptions(self):
        shunts = probe.deglitch_shunts(self.synthetic())
        self.assertEqual(shunts, SYNTHETIC_SHUNTS)
        for variant, nets in (
            ("sch+cndg", ("NDG",)),
            ("sch+ctail", ("NDGP", "NDGN")),
            ("sch+call", ("NDG", "NDGP", "NDGN")),
        ):
            with self.subTest(variant=variant):
                self.assertEqual(
                    spliced_cards(probe.dut_netlist(variant, shunts)),
                    expected_cards(shunts, *nets),
                )
        table = variant_table(shunts)
        ff = SYNTHETIC_FF
        self.assertEqual(
            table["sch+cndg"], f"schematic + the extraction's NDG shunt only ({ff['NDG']} fF)"
        )
        self.assertEqual(
            table["sch+ctail"],
            f"schematic + the extraction's NDGP/NDGN tail shunts only ({ff['NDGP']} / {ff['NDGN']} fF)",
        )
        self.assertEqual(
            table["sch+call"],
            f"schematic + all three of those shunts ({ff['NDG']} / {ff['NDGP']} / {ff['NDGN']} fF)",
        )
        for description in table.values():
            self.assertNotIn("38.58", description)
            self.assertNotIn(COMMITTED_FF["NDG"], description)

    def test_coupling_capacitance_is_not_part_of_the_shunt(self):
        """``NDG`` carries 3.8 fF of coupling in the committed extraction; the
        variants splice its lumped ground C, not that."""
        with_coupling = self.netlist(
            "C_1 NDG VSS 1e-13",
            "C_2 NDGP VSS 2.5e-14",
            "C_3 NDGN VSS 7.5e-15",
            "Ccc__1__9 NDG PGDG 9.9e-15",
            "Ccc__1__8 NDG VSS 9.9e-15",
        )
        self.assertEqual(probe.deglitch_shunts(with_coupling), SYNTHETIC_SHUNTS)

    def test_a_missing_shunt_stops_the_run(self):
        synth = self.netlist("C_2 NDGP VSS 2.5e-14", "C_3 NDGN VSS 7.5e-15")
        with self.assertRaises(SystemExit) as raised:
            probe.deglitch_shunts(synth)
        self.assertIn("NDG", str(raised.exception))

    def test_a_zero_shunt_is_as_unusable_as_a_missing_one(self):
        synth = self.netlist("C_1 NDG VSS 0", "C_2 NDGP VSS 2.5e-14", "C_3 NDGN VSS 7.5e-15")
        with self.assertRaises(SystemExit) as raised:
            probe.deglitch_shunts(synth)
        self.assertIn("NDG", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
