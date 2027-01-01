#!/usr/bin/env python3
"""Unit tests for layout/lvs_reference.py. No PDK, no klayout, no klt required.

    python3 -m unittest discover -s layout/tests -v

The end-to-end proof that the DRC/LVS flow works lives in
``layout/run_checks.sh`` (which needs ``klt``). These tests cover the pure-python
transform underneath it: the netlist-form conversion, the body terminals every
card declares as the schematic names them, and the guards that are supposed to
fail loudly rather than quietly emit a reference the layout can never match.
"""

from __future__ import annotations

import collections
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = LAYOUT_DIR.parent
sys.path.insert(0, str(LAYOUT_DIR))

import build_cells as bc  # noqa: E402  (klayout is imported lazily, per-cell)
import lvs_reference as lr  # noqa: E402

CELL = "por_comparator_bias_okb_inv"


def card_nets(text: str) -> set[str]:
    """Every node every card in a built reference names, ``.SUBCKT`` aside.

    Read off the emitted text rather than off ``Card`` objects, so what it
    checks is what ``klt lvs`` reads.
    """
    nodes = {"M": 4, "Q": 3, "R": 3, "C": 2}
    nets: set[str] = set()
    for line in text.splitlines():
        fields = line.split()
        if fields and fields[0][:1] in nodes:
            nets.update(fields[1 : 1 + nodes[fields[0][0]]])
    return nets


class ParsingTest(unittest.TestCase):
    def test_continuations_are_joined(self):
        text = "* comment\nXM1 d g s b nfet_03v3 L=1u\n+ W=2u nf=1\n\n.ends\n"
        self.assertEqual(
            lr.logical_lines(text),
            ["XM1 d g s b nfet_03v3 L=1u W=2u nf=1", ".ends"],
        )

    def test_subckt_body_selects_the_named_cell(self):
        text = (
            ".subckt other A B\nXM9 A B A B nfet_03v3 L=9u W=9u\n.ends\n"
            ".subckt wanted A B\nXM1 A B A B nfet_03v3 L=1u W=2u\n.ends\n"
        )
        self.assertEqual(
            lr.subckt_body(text, "wanted"), ["XM1 A B A B nfet_03v3 L=1u W=2u"]
        )
        with self.assertRaises(lr.ReferenceError):
            lr.subckt_body(text, "absent")

    def test_subckt_ports_strip_key_value_defaults(self):
        # A default parameter on the header is not a formal port: an X card may
        # omit or override it, so counting it would misreport the cell width.
        text = (
            ".subckt bias_core VDD VSS IBIAS VREF BIAS_OK m=1 l=0.5u\n"
            "RM1 VDD IBIAS 1k\n"
            ".ends\n"
        )
        self.assertEqual(
            lr.subckt_ports(text, "bias_core"),
            ["VDD", "VSS", "IBIAS", "VREF", "BIAS_OK"],
        )
        with self.assertRaises(lr.ReferenceError):
            lr.subckt_ports(text, "absent")

    def test_subckt_ports_strip_key_value_defaults_across_a_continuation(self):
        text = (
            ".subckt bias_core VDD VSS IBIAS\n"
            "+ VREF BIAS_OK m=1\n"
            ".ends\n"
        )
        self.assertEqual(
            lr.subckt_ports(text, "bias_core"),
            ["VDD", "VSS", "IBIAS", "VREF", "BIAS_OK"],
        )

    def test_subckt_ports_end_at_the_parameter_section(self):
        for suffix in ("params: trim=1", "PaRaMs:trim = 1", "trim = 1",
                       "trim={1 + 2}", "\n+ params: trim=1"):
            with self.subTest(suffix=suffix):
                text = f".subckt bias_core VDD VSS {suffix}\n.ends\n"
                self.assertEqual(lr.subckt_ports(text, "bias_core"), ["VDD", "VSS"])

    def test_subckt_ports_mix_backslash_and_plus_continuations(self):
        text = (
            "* comment ending in two backslashes \\\\\n"
            ".subckt bias_core VDD\\\\  \r\n"
            "  VSS \\\\\n"
            "IBIAS ; comment\n"
            "+ VREF BIAS_OK m=1\n"
            ".ends\n"
        )
        self.assertEqual(lr.subckt_ports(text, "bias_core"),
                         ["VDD", "VSS", "IBIAS", "VREF", "BIAS_OK"])

    def test_subckt_ports_reject_an_unfinished_continuation(self):
        with self.assertRaises(lr.ReferenceError):
            lr.subckt_ports(".subckt bias_core VDD \\\\", "bias_core")

    def test_subckt_ports_strip_inline_comments_before_joining_continuations(self):
        for comment in ("; comment", "// comment", "$ comment"):
            with self.subTest(comment=comment):
                text = (f".subckt bias_core VDD {comment}\n"
                        f"+ VSS BIAS$1 {comment}\n.ends\n")
                self.assertEqual(lr.subckt_ports(text, "bias_core"),
                                 ["VDD", "VSS", "BIAS$1"])

    def test_subckt_ports_treat_parentheses_and_commas_as_delimiters(self):
        for header in ("(VDD VSS BIAS$1)", "( VDD VSS BIAS$1 )",
                       "VDD,VSS,BIAS$1", "(VDD,VSS,BIAS$1)",
                       "(VDD,VSS,BIAS$1)params: trim={1 + 2}",
                       "(VDD VSS\n+ BIAS$1) trim=1",
                       "(VDD,VSS,$ comment\n+ BIAS$1)"):
            with self.subTest(header=header):
                text = f".subckt bias_core {header}\n.ends\n"
                self.assertEqual(lr.subckt_ports(text, "bias_core"),
                                 ["VDD", "VSS", "BIAS$1"])

    def test_subckt_ports_without_any_ports(self):
        for suffix in ("", " params: trim=1", " ; comment", "\n+ trim = 1",
                       " ()", " ( )", " (,)", " () params: trim=1",
                       " (\n+ ) ; comment", " (,$ comment\n+ )"):
            with self.subTest(suffix=suffix):
                text = f".subckt bias_core{suffix}\n.ends\n"
                self.assertEqual(lr.subckt_ports(text, "bias_core"), [])

    def test_dimension_units(self):
        self.assertAlmostEqual(lr.to_um("0.5u"), 0.5)
        self.assertAlmostEqual(lr.to_um("2u"), 2.0)
        self.assertAlmostEqual(lr.to_um("1n"), 0.001)
        with self.assertRaises(lr.ReferenceError):
            lr.to_um("3furlongs")

    def test_format_carries_an_explicit_micrometre_suffix(self):
        # klt lvs reads a bare numeric W/L as metres; an unsuffixed reference
        # parses 1e6 off and only ever "matches relative to itself".
        self.assertEqual(lr.format_um(0.5), "0.5U")
        self.assertEqual(lr.format_um(2.0), "2U")

    def test_non_mos_cards_are_skipped_not_guessed_at(self):
        body = [
            "XR1 a b c ppolyf_u_3k r_width=2u r_length=10u m=1",
            "XM1 d g s b nfet_03v3 L=1u W=2u",
            "XC1 p n cap_mim_2f0_m3m4_noshield c_width=1u c_length=2u m=1",
        ]
        self.assertEqual(list(lr.parse_devices(body)), ["XM1"])

    def test_cap_cards_are_parsed_separately_from_mos_and_resistors(self):
        # parse_capacitors is the mirror image: only the one MiM model the deck
        # declares a class for, never a resistor and never a MOS.
        body = [
            "XR1 a b c ppolyf_u_3k r_width=2u r_length=10u m=1",
            "XM1 d g s b nfet_03v3 L=1u W=2u",
            "XC1 p n cap_mim_2f0_m3m4_noshield c_width=1u c_length=2u m=4",
        ]
        caps = lr.parse_capacitors(body)
        self.assertEqual(list(caps), ["XC1"])
        self.assertEqual(caps["XC1"]["nodes"], ["p", "n"])
        self.assertEqual(lr.cap_units(caps["XC1"]), 4)

    def test_a_fractional_cap_multiplier_is_an_error_not_a_rounding(self):
        with self.assertRaises(lr.ReferenceError):
            lr.cap_units({"params": {"m": "1.5"}})


class ManifestReferenceTests:
    """Compare a simple or composed cell's fresh build with its committed reference."""

    def test_reference_matches_the_committed_file(self):
        committed = (LAYOUT_DIR / "cells" / f"{self.CELL}.reference.spice").read_text()
        self.assertEqual(lr.build(self.CELL), committed)


class BuildTest(ManifestReferenceTests, unittest.TestCase):
    CELL = CELL

    def test_form_change_leaves_every_body_on_its_schematic_net(self):
        # Through #515 this cell was the living demonstration of both body
        # rewrites -- vsubs for the NMOS, the anonymous NW1 for the pfet.
        # #532 drew its own substrate tap and well tie, so both bodies
        # declare verbatim, and since #839 every cell's do: nothing in
        # lvs_reference rewrites a body on to a synthetic net. The card-less
        # vsubs port is gone too (a port no card touches must not be
        # declared -- #312).
        lines = [
            line
            for line in lr.build(CELL).splitlines()
            if line and not line.startswith("*")
        ]
        self.assertEqual(
            lines,
            [
                f".SUBCKT {CELL} BIAS_OK BIAS_OKB VDD VSS",
                "M1 BIAS_OKB BIAS_OK VSS VSS nfet L=0.5U W=1U",
                "M2 BIAS_OKB BIAS_OK VDD VDD pfet L=0.5U W=2U",
                f".ENDS {CELL}",
            ],
        )

    def test_sizing_is_read_from_the_golden_netlist_not_retyped(self):
        golden = (REPO_ROOT / "design" / "netlist" / "por_comparator.spice").read_text()
        devices = lr.parse_devices(lr.subckt_body(golden, "por_comparator"))
        for name, card in (("XMENN", "M1"), ("XMENP", "M2")):
            width = lr.format_um(lr.to_um(devices[name]["params"]["w"]))
            length = lr.format_um(lr.to_um(devices[name]["params"]["l"]))
            self.assertIn(f"{card} ", lr.build(CELL))
            self.assertIn(f"L={length} W={width}", lr.build(CELL))


class ControlTest(unittest.TestCase):
    def test_each_control_changes_exactly_one_thing(self):
        clean = lr.build(CELL).splitlines()
        for corruption, expected_diffs in (("device-param", 1), ("topology", 1)):
            bad = lr.build(CELL, corrupt=corruption).splitlines()
            self.assertEqual(len(clean), len(bad))
            device_lines = [
                (a, b)
                for a, b in zip(clean, bad)
                if a.startswith("M") and b.startswith("M") and a != b
            ]
            self.assertEqual(
                len(device_lines), expected_diffs, f"{corruption} changed too much"
            )

    def test_device_param_control_only_touches_a_width(self):
        clean = next(l for l in lr.build(CELL).splitlines() if l.startswith("M1 "))
        bad = next(
            l
            for l in lr.build(CELL, corrupt="device-param").splitlines()
            if l.startswith("M1 ")
        )
        self.assertEqual(clean.split()[:6], bad.split()[:6])  # nets untouched
        self.assertNotEqual(clean.split()[-1], bad.split()[-1])  # W changed

    def test_topology_control_only_touches_connectivity(self):
        clean = next(l for l in lr.build(CELL).splitlines() if l.startswith("M1 "))
        bad = next(
            l
            for l in lr.build(CELL, corrupt="topology").splitlines()
            if l.startswith("M1 ")
        )
        self.assertEqual(clean.split()[-2:], bad.split()[-2:])  # L/W untouched
        self.assertNotEqual(clean.split()[1:5], bad.split()[1:5])  # a net changed

    def test_unknown_corruption_is_an_error(self):
        with self.assertRaises(lr.ReferenceError):
            lr.build(CELL, corrupt="vibes")


class TopologyControlManifestTests:
    """Mixed in alongside ``ManifestReferenceTests`` (not a ``TestCase``
    itself): the check that the "topology" corruption control actually has
    two different sources to retarget between, via ``golden()`` --
    otherwise a manifest whose first two devices
    already share a source would pass the control while controlling
    nothing."""

    def test_topology_control_has_two_different_sources_to_work_with(self):
        devices = self.golden()
        first, second = lr.CELLS[self.CELL]["devices"][:2]
        self.assertNotEqual(devices[first]["nodes"][2], devices[second]["nodes"][2])
        self.assertNotEqual(
            lr.build(self.CELL), lr.build(self.CELL, corrupt="topology")
        )


class ControlCoverageTests:
    """Mixed into a CELL-carrying ``TestCase`` (not a ``TestCase`` itself):
    the check that each corruption control (device-param, topology) changes
    exactly one drawn card, so a control that quietly touches more than it
    claims to cannot pass unnoticed."""

    def test_each_control_changes_exactly_one_card(self):
        clean = lr.build(self.CELL).splitlines()
        for corruption in ("device-param", "topology"):
            bad = lr.build(self.CELL, corrupt=corruption).splitlines()
            self.assertEqual(len(clean), len(bad))
            differing = [
                (a, b)
                for a, b in zip(clean, bad)
                if a[:1] == "M" and b[:1] == "M" and a != b
            ]
            self.assertEqual(len(differing), 1, f"{corruption} changed too much")


class GoldenNetlistTests:
    """Mixed into a CELL-carrying ``TestCase`` (not a ``TestCase`` itself, so
    it is never collected and run standalone): the golden-netlist accessors,
    so no subclass restates the read idiom. ``golden_text()`` returns the raw
    netlist text; ``golden()`` returns the parsed MOS devices. Deriving the
    path from ``CELL`` is the point: a class that hardcoded its own cell name
    compared a retargeted manifest against the previous cell's golden text,
    so each such assertion stopped asserting its own cell."""

    def golden_text(self):
        return (REPO_ROOT / "design" / "netlist" / f"{self.CELL}.spice").read_text()

    def golden(self):
        return lr.parse_devices(lr.subckt_body(self.golden_text(), self.CELL))


class MimCapManifestTests:
    """Mixed into the two CELL-carrying ``TestCase``s that draw a MiM-cap
    array (``por_output_chain``, ``temp_core``; not a ``TestCase`` itself, so
    it is never collected and run standalone): the checks that the drawn
    array and the emitted reference agree with the golden netlist's own cap
    cards. Parameterized on the subclass's ``MIM_ARRAYS`` (build_cells.py's
    drawn array table) and ``MIM_EXPECTED_VALUE`` -- one real extracted value
    pinned per cell, two cells two literals, so each cell's number is pinned
    against the deck's law rather than against the other cell's."""

    def caps(self):
        return lr.parse_capacitors(lr.subckt_body(self.golden_text(), self.CELL))

    def test_every_mim_cap_in_the_schematic_is_drawn_and_compared(self):
        # #92 (por_output_chain), #259 (temp_core): no cap is left out of
        # either the drawn cell or the reference -- manifest, drawn array
        # table and schematic all name the same cap set.
        self.assertEqual(set(self.caps()), set(lr.CELLS[self.CELL]["caps"]))
        self.assertEqual(set(self.caps()), set(self.MIM_ARRAYS))

    def test_cap_value_comes_from_the_golden_plate_size_not_a_typed_number(self):
        # The extracted capacitance is the drawn plates' overlap area and
        # perimeter times the deck's two-term law, and the drawn plate size is
        # the golden card's own c_width/c_length -- so the reference has to be
        # derived from the same two numbers or it is only ever agreeing with
        # itself.
        # Card.value is already the same ``.10g``-rounded string build() writes
        # (formatted once, at construction, like every other Card) -- so the
        # expected set is rounded the same way rather than compared at full
        # float precision against a value that was never emitted at it.
        expected = {
            float(
                f"{lr.mim_capacitance_f(lr.to_um(cap['params']['c_width']), lr.to_um(cap['params']['c_length'])):.10g}"
            )
            for cap in self.caps().values()
        }
        for card in lr.build_cap_cards(self.CELL):
            self.assertIn(float(card.value), expected)
        # ... and one real number per cell is pinned by name -- each
        # subclass's own MIM_EXPECTED_VALUE, XCDG's for por_output_chain and
        # XCC's for temp_core -- so the law above cannot drift without the
        # pinned literal failing alongside it.
        self.assertIn(self.MIM_EXPECTED_VALUE, lr.build(self.CELL))

    def test_cap_cards_declare_the_decks_own_area_and_perimeter(self):
        # #312: the pinned deck's CapacitorDevice measures A/P directly off the
        # drawn plate and defaults either to zero when the reference omits it
        # -- a device.property mismatch on every MiM in the block the moment
        # the pinned deck started checking them. A/P are declared from the
        # same c_width/c_length the capacitance value already is.
        caps = self.caps()
        expected_sizes = [
            (
                lr.to_um(caps[name]["params"]["c_width"]),
                lr.to_um(caps[name]["params"]["c_length"]),
            )
            for name in lr.CELLS[self.CELL]["caps"]
            for _ in range(lr.cap_units(caps[name]))
        ]
        cards = lr.build_cap_cards(self.CELL)
        self.assertEqual(len(cards), len(expected_sizes))
        for card, (width, length) in zip(cards, expected_sizes):
            params = dict(card.params)
            self.assertAlmostEqual(
                float(params["A"].rstrip("P")), width * length, places=6
            )
            self.assertAlmostEqual(
                float(params["P"].rstrip("U")), 2.0 * (width + length), places=6
            )

    def test_cap_cards_carry_the_decks_own_device_class_name(self):
        # Without the class name KLayout's SPICE reader builds a generic CAP
        # class and every cap compares as an unmatched device -- a class
        # mismatch that reads like a missing device, not like a naming slip.
        # The class name sits between the bare capacitance value and the
        # A=/P= parameters (#312), not at the end of the line any more.
        klass = lr.CAP_CLASS["cap_mim_2f0_m3m4_noshield"]
        for line in lr.build(self.CELL).splitlines():
            if line.startswith("C"):
                fields = line.split()
                self.assertIn(klass, fields, line)
                self.assertTrue(fields[fields.index(klass) + 1].startswith("A="), line)

    def test_cap_plate_nets_are_the_golden_cards_own_nodes(self):
        # #264 (por_output_chain): every drawn MiM unit is routed onto the
        # schematic nodes its golden card names (build_cells.py's
        # _cap_bottom_route/_cap_top_route and their strapped counterparts), so
        # cap_plate_nets no longer synthesizes a per-instance isolated net
        # pair -- every one of a card's m= drawn units shares the same two
        # *declared* nets. #259/DR-028 (temp_core): XCC is drawn *routed* too
        # -- bottom plate onto PG, top plate onto NZ -- rather than floating;
        # a floating plate would still LVS-match against a synthesized pair,
        # which is exactly why this is asserted here and not left to the
        # compare.
        caps = self.caps()
        cards = lr.build_cap_cards(self.CELL)
        for name, cap in caps.items():
            nodes = list(cap["nodes"])
            matching = [card for card in cards if card.nodes == nodes]
            self.assertEqual(len(matching), lr.cap_units(cap), name)
        declared = set(lr.CELLS[self.CELL]["ports"]) | set(
            lr.CELLS[self.CELL].get("internal", [])
        )
        plates = {net for card in cards for net in card.nodes}
        self.assertTrue(plates <= declared, plates - declared)
        self.assertFalse(
            [net for net in plates if "." in net], "no synthesized XC*. plate net"
        )


class BiasCoreManifestTest(
    ManifestReferenceTests,
    TopologyControlManifestTests,
    GoldenNetlistTests,
    unittest.TestCase,
):
    """``bias_core`` is the first manifest entry with unlabelled internal nets
    and a multi-device well, and the first big enough for the negative controls
    to degrade quietly. These check the properties that make it honest."""

    CELL = "bias_core"

    def test_every_mos_device_in_the_schematic_is_in_the_manifest(self):
        # The non-MOS devices (PNPs, poly resistors, MiM caps) are outside the
        # curated deck's coverage and are deliberately absent; every device it
        # *can* model must be present, or the layout is being compared against
        # a quietly reduced circuit.
        golden = self.golden_text()
        modelled = set(lr.parse_devices(lr.subckt_body(golden, "bias_core")))
        self.assertEqual(modelled, set(lr.CELLS[self.CELL]["devices"]))

    def test_every_pfet_is_assigned_to_the_one_drawn_well(self):
        spec = lr.CELLS[self.CELL]
        golden = self.golden_text()
        devices = lr.parse_devices(lr.subckt_body(golden, "bias_core"))
        pfets = {n for n in spec["devices"] if devices[n]["model"] == "pfet_03v3"}
        self.assertEqual(pfets, set(spec["wells"]["NW1"]))

    def test_the_drawn_row_and_the_reference_cover_the_same_devices(self):
        # A device drawn but not referenced (or vice versa) is exactly the
        # asymmetry a clean LVS would have to catch; catch it here instead,
        # without needing klayout or klt.
        drawn = set(bc.BIAS_CORE_PMOS) | set(bc.BIAS_CORE_NMOS)
        self.assertEqual(drawn, set(lr.CELLS[self.CELL]["devices"]))
        self.assertEqual(
            set(bc.BIAS_CORE_PMOS), set(lr.CELLS[self.CELL]["wells"]["NW1"])
        )

    def test_every_net_the_layout_routes_is_a_net_the_reference_declares(self):
        spec = lr.CELLS[self.CELL]
        declared = set(spec["ports"]) | set(spec["internal"])
        routed = (
            set(bc.BIAS_CORE_TRACKS)
            | set(bc.BIAS_CORE_PASSIVE_TRACKS)
            | {"VDD", "VSS"}
        )
        # Bare equality: no synthetic substrate net is declared on any cell,
        # because no card names one -- every body and bulk is the schematic's
        # own net, which the routed tracks already include.
        self.assertEqual(routed, declared)

    def passives(self, kind=None):
        golden = self.golden_text()
        parsed = lr.parse_passives(lr.subckt_body(golden, "bias_core"))
        if kind is None:
            return parsed
        return {n: c for n, c in parsed.items() if c["kind"] == kind}

    def res_cards(self):
        return [
            card
            for card in lr.build_cards(self.CELL)
            if card.prefix == "R"
        ]

    def test_the_reference_covers_every_non_mos_device_in_the_schematic(self):
        # The whole point of #90: no device in design/bias_core.sch is outside
        # the compare any more. Read the golden netlist's own non-MOS cards
        # rather than restating the list, so a schematic that grew one fails.
        spec = lr.CELLS[self.CELL]
        golden = self.golden_text()
        body = lr.subckt_body(golden, "bias_core")
        self.assertEqual(set(self.passives("bipolar")), set(spec["bipolars"]))
        self.assertEqual(set(self.passives("resistor")), set(spec["resistors"]))
        self.assertEqual(set(lr.parse_capacitors(body)), set(spec["caps"]))
        # ... and every one of them is a class the deck has a device for, so
        # nothing is silently dropped by parse_passives on the way in.
        drawn = {
            line.split()[0]
            for line in body
            if line.split()[0].upper().startswith("X")
        }
        covered = (
            set(spec["devices"])
            | set(spec["resistors"])
            | set(spec["bipolars"])
            | set(spec["caps"])
        )
        self.assertEqual(drawn, covered)

    def test_the_four_formerly_shorted_net_pairs_are_distinct(self):
        # Each drawn poly resistor used to short its own two terminal nets when
        # the deck read its body as interconnect, which is why it was not drawn.
        # Assert every one of those pairs is two different declared nets, and
        # that the reference's own chain puts one resistor between them.
        spec = lr.CELLS[self.CELL]
        declared = set(spec["ports"]) | set(spec["internal"])
        resistors = self.passives("resistor")
        cards = self.res_cards()
        for name in spec["resistors"]:
            a_node, b_node, _bulk = resistors[name]["nodes"]
            self.assertNotEqual(a_node, b_node, name)
            self.assertIn(a_node, declared)
            self.assertIn(b_node, declared)
            ends = {net for card in cards for net in card.nodes[:2]}
            self.assertTrue({a_node, b_node} <= ends, name)

    def test_the_pnp_array_is_a_common_centroid_around_the_1x_device(self):
        # The 8:1 emitter ratio is what the whole reference rests on, so the
        # 8x leg's centroid has to be the 1x leg's. Assert it from the drawn
        # slot table rather than from the picture in the docstring.
        slots = bc.BIAS_CORE_PNP_SLOTS
        centre = slots["XQ1"]
        ring = [slots[f"XQ8{letter}"] for letter in "ABCDEFGH"]
        self.assertEqual(len(set(ring)), 8)
        self.assertEqual(
            (
                sum(column for column, _row in ring) / 8.0,
                sum(row for _column, row in ring) / 8.0,
            ),
            (float(centre[0]), float(centre[1])),
        )
        # ... and every one of the eight is orthogonally adjacent to it, i.e.
        # they are the perimeter of one 3x3 block, not a scattered ring.
        for column, row in ring:
            self.assertLessEqual(abs(column - centre[0]), 1)
            self.assertLessEqual(abs(row - centre[1]), 1)

    def test_every_resistor_fold_divides_its_length_exactly(self):
        # A leg length that is not an exact division of the golden r_length is
        # a resistance the drawn layout and the reference disagree about by a
        # rounding -- silent, and exactly what LVS's device.property would have
        # to catch. Catch it here instead.
        fold = lr.resistor_fold(self.CELL)
        for name, card in self.passives("resistor").items():
            length_um = lr.to_um(card["params"]["r_length"])
            segments = lr.resistor_segments(length_um, fold)
            legs, leg_um = len(segments), segments[0]
            self.assertEqual(legs % 2, 0, f"{name}: fold must be even-legged")
            self.assertLessEqual(leg_um, fold.max_um, name)
            self.assertEqual(
                round(leg_um * 1000.0) * legs, round(length_um * 1000.0), name
            )

    def test_each_drawn_pnp_keeps_its_own_base_region(self):
        # Two neighbouring DRC_BJT marks that touched would merge into one base
        # region, and every device in the array would then report that merged
        # region's AB/PB instead of its own -- a compare that still matches, but
        # against a number no longer derivable from one device's geometry.
        # Each active unit uses the PDK well, rings and mark dimensions (#856).
        emitter_half = lr.emitter_window_um("pnp_10p00x10p00")[0] / 2.0
        half = emitter_half + lr.BIPOLAR_BASE_MARGIN_UM
        # ... the mark's edge is the collector implant's outer edge, so it
        # covers the collector ring -- BJT.2 asks exactly that -- and the
        # whole well, so AB is the well's own area and not a patch of it.
        self.assertEqual(half, bc.PNP_COLLECTOR_OUTER_UM)
        self.assertGreater(half, bc.PNP_COLLECTOR_INNER_UM + bc.PNP_RING_WIDTH_UM)
        self.assertGreater(half, bc.PNP_WELL_HALF_UM)
        # ... and two marks never touch: the gap leaves a strip of substrate
        # between two units, wide enough for the wells (NW.2, 1.4 um) and the
        # collector implants (PP.2, 0.40 um) and for the escape riser down
        # its middle with `metal1.space.1` either side.
        between = bc.PNP_GAP_UM - 2.0 * lr.BIPOLAR_BASE_MARGIN_UM
        self.assertGreater(between, 1.4)
        self.assertGreater(between, 0.40)
        self.assertGreaterEqual(
            (between - bc.PNP_ESCAPE_W_UM) / 2.0, 0.23  # metal1.space.1
        )
        well_gap = bc.PNP_GAP_UM - 2.0 * (bc.PNP_WELL_HALF_UM - emitter_half)
        self.assertGreater(well_gap, 1.4)
        # ... and the three diffusions under a mark sit DF.3c's 0.32 um
        # apart, as they do in the PDK cell: emitter, base ring, collector.
        self.assertAlmostEqual(bc.PNP_BASE_RING_INNER_UM - emitter_half, 0.32)
        self.assertAlmostEqual(
            bc.PNP_COLLECTOR_INNER_UM
            - (bc.PNP_BASE_RING_INNER_UM + bc.PNP_RING_WIDTH_UM),
            0.32,
        )
        # ... with the implants exactly NP.5b's/PP.5b's 0.16 um beyond them.
        self.assertEqual(bc.PNP_IMPLANT_EXTENSION_UM, 0.16)
        self.assertEqual(
            bc.PNP_WELL_HALF_UM, bc.PNP_BASE_RING_INNER_UM + bc.PNP_RING_WIDTH_UM
            + bc.PNP_IMPLANT_EXTENSION_UM
        )
        # The frame around the units is not a well any more, but it still
        # holds the whole of every unit, so nothing placed from it moves.
        self.assertGreater(bc.PNP_FRAME_MARGIN_UM, bc.PNP_COLLECTOR_OUTER_UM - emitter_half)
        # ... and the VSS riser that ties the array sits between that frame's
        # edge and the first unit, clear of the first column's escape riser
        # (whose left edge is half a gap left of the first emitter).
        escape_left = -bc.PNP_GAP_UM / 2.0
        tie_right = -bc.PNP_TIE_RISER_OFFSET_UM + bc.PNP_TIE_W_UM / 2.0
        self.assertGreaterEqual(escape_left - tie_right, 0.23)  # metal1.space.1

    def test_the_resistor_fold_holds_the_decks_poly_spacing_rule(self):
        # DRM PL.3a / the deck's poly2.space.1: 0.24 um between two legs.
        self.assertGreaterEqual(bc.RES_SPACE_UM, 0.24)
        # The head runs past the marked body far enough to carry its own
        # contact clear of the bend row at the same edge.
        self.assertGreater(bc.RES_HEAD_UM, 2.0)

    def test_internal_nets_are_declared_not_inferred(self):
        # Dropping an internal net from the manifest must be an error, not a
        # silently-accepted reference the layout can never match.
        spec = dict(lr.CELLS[self.CELL])
        self.addCleanup(lr.CELLS.__setitem__, self.CELL, lr.CELLS[self.CELL])
        lr.CELLS[self.CELL] = {**spec, "internal": spec["internal"][1:]}
        with self.assertRaises(lr.ReferenceError):
            lr.build(self.CELL)


class PorComparatorManifestTest(
    ManifestReferenceTests,
    TopologyControlManifestTests,
    GoldenNetlistTests,
    unittest.TestCase,
):
    """``por_comparator`` is the first manifest entry whose layout instances
    another cell, and the first with two drawn wells. These check the
    properties that make its clean compare honest."""

    CELL = "por_comparator"

    def test_every_mos_device_in_the_schematic_is_in_the_manifest(self):
        # The sense divider (poly resistors) is outside the curated deck's
        # coverage and deliberately absent; every device it *can* model must be
        # present, or the layout is being compared against a quietly reduced
        # circuit.
        self.assertEqual(set(self.golden()), set(lr.CELLS[self.CELL]["devices"]))

    def test_every_pfet_is_assigned_to_one_of_the_two_drawn_wells(self):
        spec = lr.CELLS[self.CELL]
        devices = self.golden()
        pfets = {n for n in spec["devices"] if devices[n]["model"] == "pfet_03v3"}
        assigned = {name for members in spec["wells"].values() for name in members}
        self.assertEqual(pfets, assigned)
        # NW2 is the well inside the instanced por_comparator_bias_okb_inv --
        # separate from the parent row's NW1 because the instance is placed
        # clear of it, so the reference has to carry two body nets, not one.
        self.assertEqual(spec["wells"]["NW2"], ["XMENP"])

    def test_the_drawn_cell_and_the_reference_cover_the_same_devices(self):
        # A device drawn but not referenced (or vice versa) is exactly the
        # asymmetry a clean LVS would have to catch; catch it here instead,
        # without needing klayout or klt. The instanced sub-cell's two devices
        # count as drawn.
        instanced = set(lr.CELLS["por_comparator_bias_okb_inv"]["devices"])
        drawn = set(bc.POR_COMPARATOR_PMOS) | set(bc.POR_COMPARATOR_NMOS) | instanced
        self.assertEqual(drawn, set(lr.CELLS[self.CELL]["devices"]))

    def test_every_net_the_layout_routes_is_a_net_the_reference_declares(self):
        spec = lr.CELLS[self.CELL]
        declared = set(spec["ports"]) | set(spec["internal"])
        routed = set(bc.POR_COMPARATOR_TRACKS) | {"VDD", "VSS"}
        self.assertEqual(routed, declared)

    def test_bias_okb_is_a_pin_because_the_instanced_sub_cell_labels_it(self):
        # Not cosmetic: the sub-cell is reused as-is, labels included, so the
        # flattened parent has a *named* BIAS_OKB net and KLayout turns every
        # named top-level net into a pin. The manifest must agree or the pin
        # counts differ and the compare fails.
        self.assertIn("BIAS_OKB", lr.CELLS[self.CELL]["ports"])
        self.assertIn("BIAS_OKB", lr.CELLS["por_comparator_bias_okb_inv"]["ports"])


class PorComparatorMatchingPlanTest(unittest.TestCase):
    """``layout/floorplan.md`` rank 4, encoded as checks.

    The rank-4 plan is a *de-prioritization* (standard practice, not
    common-centroid) justified by #15's measured yield, so its content is
    entirely "these devices are adjacent, identical and same-width". That is
    cheap to state in prose and just as cheap to lose in a later edit -- so it
    is asserted here instead of only being claimed in a PR description.
    """

    def golden(self):
        text = (REPO_ROOT / "design" / "netlist" / "por_comparator.spice").read_text()
        return lr.parse_devices(lr.subckt_body(text, "por_comparator"))

    def test_the_input_pair_is_drawn_side_by_side(self):
        row = bc.POR_COMPARATOR_NMOS
        self.assertEqual(abs(row.index("XMINA") - row.index("XMINB")), 1)

    def test_the_input_pair_is_geometrically_identical(self):
        devices = self.golden()
        for param in ("l", "w"):
            self.assertEqual(
                devices["XMINA"]["params"][param], devices["XMINB"]["params"][param]
            )

    def test_the_input_pairs_gate_and_drain_nets_share_adjacent_tracks(self):
        # "short and symmetric routing from SNS and VREF": adjacent tracks put
        # the two halves' gate runs one track pitch apart, and the same for the
        # two drains.
        tracks = bc.POR_COMPARATOR_TRACKS
        self.assertEqual(abs(tracks.index("SNS") - tracks.index("VREF")), 1)
        self.assertEqual(abs(tracks.index("NA") - tracks.index("CMPO")), 1)

    def test_the_load_mirror_pair_is_drawn_side_by_side(self):
        row = bc.POR_COMPARATOR_PMOS
        self.assertEqual(abs(row.index("XMLA") - row.index("XMLB")), 1)

    def test_the_sense_divider_keeps_the_floorplans_2um_leg_width(self):
        # floorplan.md rank 4: "This floorplan keeps W = 2 um" -- narrowing to
        # 1 um is a mismatch trade #15's data does not ask for, so the
        # divider's own leg width is read from the schematic and pinned here.
        leg_w, _lengths = bc._divider_resistor_lengths()
        self.assertEqual(leg_w, 2.0)

    def test_each_resistor_folds_into_an_odd_number_of_legs(self):
        # An odd leg count keeps the string's two open ends on opposite sides
        # (_resistor_string's docstring) -- narrow enough to be worth pinning.
        leg_w, lengths = bc._divider_resistor_lengths()
        for name in bc.POR_DIVIDER_RESISTORS:
            legs, _leg_len, _tail_extra = bc._resistor_leg_plan(lengths[name], leg_w)
            self.assertEqual(legs % 2, 1, name)

    def test_the_folded_legs_area_reconstructs_the_schematics_length(self):
        # _resistor_leg_plan's load-bearing identity (its own docstring): the
        # folded body's marked AREA, divided by leg width, must reconstruct
        # the schematic's r_length exactly (floating-point noise aside), or
        # the drawn resistor's value silently drifts from what the schematic
        # asks for.
        leg_w, lengths = bc._divider_resistor_lengths()
        for name in bc.POR_DIVIDER_RESISTORS:
            length_um = lengths[name]
            legs, leg_len, tail_extra = bc._resistor_leg_plan(length_um, leg_w)
            reconstructed = (
                legs * leg_len
                + tail_extra
                - 2 * bc.DIVIDER_CAP_UM
                + (legs - 1) * bc.DIVIDER_LEG_SPACE_UM
            )
            self.assertAlmostEqual(reconstructed, length_um, places=6, msg=name)

    def test_the_sense_divider_is_drawn_and_is_in_the_compare(self):
        # #91: the divider used to be reserved rather than drawn (the curated
        # deck modelled no resistor class at all). It is drawn for real now,
        # extracts as the deck's ppolyf_u_1k class, and the manifest carries
        # it in "resistors" (not "devices" -- see build_passive_cards).
        text = (REPO_ROOT / "design" / "netlist" / "por_comparator.spice").read_text()
        body = lr.subckt_body(text, "por_comparator")
        self.assertTrue(
            all(any(line.startswith(f"{r} ") for line in body)
                for r in bc.POR_DIVIDER_RESISTORS)
        )
        self.assertEqual(
            list(bc.POR_DIVIDER_RESISTORS),
            lr.CELLS["por_comparator"]["resistors"],
        )
        self.assertFalse(
            set(bc.POR_DIVIDER_RESISTORS) & set(lr.CELLS["por_comparator"]["devices"])
        )


class PorOutputChainManifestTest(
    ManifestReferenceTests,
    TopologyControlManifestTests,
    GoldenNetlistTests,
    MimCapManifestTests,
    unittest.TestCase,
):
    """``por_output_chain`` is the always-on POR domain's output cell. Beyond
    the structural checks ``bias_core`` gets, it carries one contract that is
    not a layout convention but a ratified one: DR-010 requires an ungated,
    always-on diode-connected input to remain on the shared ``IBIAS`` net, and
    ``XMBD`` is it."""

    CELL = "por_output_chain"
    # XCDG's extracted value (11 x 11 um), as emitted by build() -- the
    # real number MimCapManifestTests pins for this cell.
    MIM_ARRAYS = bc.POC_MIM_ARRAYS
    MIM_EXPECTED_VALUE = "2.512752e-13"

    def test_every_mos_device_in_the_schematic_is_in_the_manifest(self):
        # Every MOS the deck can model must be present, or the layout is being
        # compared against a quietly reduced circuit. The MiM caps live in the
        # manifest's own `caps` field, not here.
        self.assertEqual(set(self.golden()), set(lr.CELLS[self.CELL]["devices"]))

    def test_each_cap_is_drawn_as_many_times_as_its_multiplier_says(self):
        # The deck models no `m` multiplier, so m=4 has to be four drawn plates
        # and four reference cards. A drawn array that disagreed with the
        # golden `m=` would fail LVS on device count; this says so first.
        caps = self.caps()
        for name, (columns, rows) in bc.POC_MIM_ARRAYS.items():
            self.assertEqual(columns * rows, lr.cap_units(caps[name]))
        cards = lr.build_cap_cards(self.CELL)
        self.assertEqual(len(cards), sum(lr.cap_units(c) for c in caps.values()))

    def test_the_caps_own_no_net_by_themselves(self):
        # bias_core's undrawn passives delete three nets from both sides of the
        # compare. Here the caps delete none: both cap nodes carry MOS terminals
        # too, so the compare still covers every net in the schematic with all
        # of its MOS connections -- which is what keeps the plate-connectivity
        # gap above from narrowing what LVS answers for. If a future schematic
        # edit ever made a cap the sole owner of a node, this fails loudly.
        mos_nets = {net for d in self.golden().values() for net in d["nodes"]}
        cap_nets = {net for cap in self.caps().values() for net in cap["nodes"]}
        self.assertEqual(cap_nets, {"NDG", "TIM", "VSS"})
        self.assertTrue(cap_nets <= mos_nets, cap_nets - mos_nets)

        declared = set(lr.CELLS[self.CELL]["ports"]) | set(
            lr.CELLS[self.CELL]["internal"]
        )
        self.assertEqual(mos_nets, declared)

    def test_the_always_on_ibias_diode_is_ungated(self):
        # DR-010: at least one always-on diode-connected input must remain on
        # the shared IBIAS net, and XMBD is the element that defines that
        # node's operating point. Drawn, diode-connected (gate == drain ==
        # IBIAS), source straight to VSS -- no series device in either path, so
        # no placement or routing choice can gate it.
        xmbd = self.golden()["XMBD"]
        drain, gate, source, _body = xmbd["nodes"]
        self.assertEqual((drain, gate, source), ("IBIAS", "IBIAS", "VSS"))
        self.assertIn("XMBD", lr.CELLS[self.CELL]["devices"])
        self.assertIn("XMBD", bc.POR_OUTPUT_CHAIN_NMOS)
        # ... and it is the IBIAS pin's own owner, so the pin label sits on
        # XMBD's terminal rather than on some net downstream of a switch.
        self.assertEqual(bc.POR_OUTPUT_CHAIN_PIN_ON["IBIAS"], ("XMBD", "d"))
        # Nothing else in the cell touches IBIAS except XMN1's *gate* (a mirror
        # read, not a series element in XMBD's path).
        on_ibias = {
            name: device["nodes"]
            for name, device in self.golden().items()
            if "IBIAS" in device["nodes"]
        }
        self.assertEqual(set(on_ibias), {"XMBD", "XMN1"})
        self.assertEqual(on_ibias["XMN1"][1], "IBIAS")  # gate only

    def test_the_push_pull_driver_is_at_the_pad_facing_edge(self):
        # floorplan.md places this cell nearest the RESETn pad for the shortest
        # run from the push-pull driver. Inside the cell that means XMON is the
        # last drawn device and XMOP the one before it, with the RESETn pin on
        # XMON's own drain.
        drawn = (
            list(bc.POR_OUTPUT_CHAIN_NMOS)
            + list(bc.POR_OUTPUT_CHAIN_PMOS)
            + list(bc.POR_OUTPUT_CHAIN_DRIVER)
        )
        self.assertEqual(drawn[-2:], ["XMOP", "XMON"])
        self.assertEqual(bc.POR_OUTPUT_CHAIN_PIN_ON["RESETn"], ("XMON", "d"))

    def test_every_pfet_is_assigned_to_the_one_drawn_well(self):
        spec = lr.CELLS[self.CELL]
        devices = self.golden()
        pfets = {n for n in spec["devices"] if devices[n]["model"] == "pfet_03v3"}
        self.assertEqual(pfets, set(spec["wells"]["NW1"]))
        self.assertEqual(pfets, set(bc.POR_OUTPUT_CHAIN_PMOS))

    def test_the_drawn_row_and_the_reference_cover_the_same_devices(self):
        drawn = (
            set(bc.POR_OUTPUT_CHAIN_NMOS)
            | set(bc.POR_OUTPUT_CHAIN_PMOS)
            | set(bc.POR_OUTPUT_CHAIN_DRIVER)
        )
        self.assertEqual(drawn, set(lr.CELLS[self.CELL]["devices"]))

    def test_every_net_the_layout_routes_is_a_net_the_reference_declares(self):
        spec = lr.CELLS[self.CELL]
        declared = set(spec["ports"]) | set(spec["internal"])
        routed = set(bc.POR_OUTPUT_CHAIN_TRACKS) | {"VDD", "VSS"}
        self.assertEqual(routed, declared)

    def test_the_drawn_mim_plates_are_the_golden_plate_sizes(self):
        # Plate area *is* the capacitance, so a plate drawn at a size the
        # golden netlist does not name is a wrong capacitor that DRC would
        # happily pass. _mim_block reads c_width/c_length; this pins it.
        caps = self.caps()
        plates, _x1, _y1 = bc._mim_block(caps, bc.POC_MIM_ARRAYS, 0.0, 0.0)
        for name, _x, _y, width, height in plates:
            self.assertEqual(width, lr.to_um(caps[name]["params"]["c_width"]))
            self.assertEqual(height, lr.to_um(caps[name]["params"]["c_length"]))

    def test_the_drawn_mim_plates_hold_the_drm_spacing_and_enclosure(self):
        # MIMTM.1 (1.2 um bottom-plate space) and MIMTM.3 (0.6 um bottom-plate
        # enclosure of the top plate) are the two rules klt's deck checks. DRC
        # is the real gate; this fails first and by name if a future array
        # shape packs the plates tighter than the DRM allows.
        self.assertGreaterEqual(bc.MIM_SPACE_UM, 1.2)
        self.assertGreaterEqual(bc.MIM_ENCLOSURE_UM, 0.6)
        edge = bc.MIM_ENCLOSURE_UM
        plates, _x1, _y1 = bc._mim_block(self.caps(), bc.POC_MIM_ARRAYS, 0.0, 0.0)
        bottoms = [
            (x - edge, y - edge, x + w + edge, y + h + edge)
            for _name, x, y, w, h in plates
        ]
        for index, first in enumerate(bottoms):
            for second in bottoms[index + 1 :]:
                gap_x = max(first[0] - second[2], second[0] - first[2])
                gap_y = max(first[1] - second[3], second[1] - first[3])
                # rounded to the stream's own 1 nm database unit -- the grid
                # the geometry is actually written on, so this compares what
                # DRC will see rather than an accumulated float.
                self.assertGreaterEqual(
                    round(max(gap_x, gap_y), 3), bc.MIM_SPACE_UM, (first, second)
                )

    def test_the_mim_array_must_agree_with_the_golden_multiplier(self):
        # A 2x2 array for an m=4 cap is right; anything else is a silently
        # wrong device count, so _mim_block refuses rather than drawing it.
        with self.assertRaises(ValueError):
            bc._mim_block(self.caps(), {"XCTIM": (2, 3)}, 0.0, 0.0)

    def test_pin_labels_land_on_a_terminal_of_that_net(self):
        # A label only becomes an extracted pin inside a Metal1 shape on its
        # own net; naming a device/terminal that does not carry the net would
        # produce a silently missing pin, not an error.
        golden = self.golden()
        index = {"d": 0, "g": 1, "s": 2}
        for net, (owner, terminal) in bc.POR_OUTPUT_CHAIN_PIN_ON.items():
            self.assertEqual(golden[owner]["nodes"][index[terminal]], net)
            self.assertIn(net, lr.CELLS[self.CELL]["ports"])


class GuardTest(unittest.TestCase):
    """The guards exist so a bad manifest fails loudly instead of emitting a
    reference the layout can never match (which reads as a layout bug)."""

    def setUp(self):
        self.spec = dict(lr.CELLS[CELL])
        self.addCleanup(lr.CELLS.__setitem__, CELL, lr.CELLS[CELL])

    def test_missing_device_is_an_error(self):
        lr.CELLS[CELL] = {**self.spec, "devices": ["XNOPE"]}
        with self.assertRaises(lr.ReferenceError):
            lr.build(CELL)

    def test_undeclared_net_is_an_error(self):
        # A port list with VDD, VSS and BIAS_OKB dropped, which the cell's two
        # devices touch.
        lr.CELLS[CELL] = {**self.spec, "ports": ["BIAS_OK", "NOWHERE"]}
        with self.assertRaises(lr.ReferenceError) as caught:
            lr.build(CELL)
        self.assertIn("undeclared net", str(caught.exception))

    def test_undeclared_cap_plate_net_is_an_error(self):
        # Until #269 a drawn cap's plates were synthetic per-instance nets,
        # undeclared by construction, so the cap builder had no guard to
        # apply. cap_plate_nets now returns the golden card's own nodes --
        # real schematic nets the manifest is supposed to declare -- so a cap
        # whose plate lands on a net nothing else touches (the ordinary shape
        # for a decoupling cap) is checked like every other device's nodes.
        spec = lr.CELLS["por_output_chain"]
        self.addCleanup(
            lr.CELLS.__setitem__, "por_output_chain", lr.CELLS["por_output_chain"]
        )
        lr.CELLS["por_output_chain"] = {
            **spec,
            "internal": [net for net in spec.get("internal", []) if net != "TIM"],
        }
        with self.assertRaises(lr.ReferenceError) as caught:
            lr.build_cap_cards("por_output_chain")
        self.assertIn("XCTIM", str(caught.exception))
        self.assertIn("TIM", str(caught.exception))

    def test_declared_nets_is_the_one_set_every_guard_checks(self):
        # The threaded path (build_cards) and the build_cap_cards fallback
        # both take their operand from declared_nets, so they cannot drift.
        for cell, spec in lr.CELLS.items():
            with self.subTest(cell=cell):
                expected = (
                    set(spec["ports"])
                    | set(spec.get("wells", {}))
                    | set(spec.get("internal", []))
                )
                if spec.get("bjt_well"):
                    expected.add(spec["bjt_well"])
                self.assertEqual(lr.declared_nets(spec), expected)
                seen = []
                real = lr.require_declared_nets

                def spy(cell_, name, nets, known_nets, _seen=seen, _real=real):
                    _seen.append(set(known_nets))
                    return _real(cell_, name, nets, known_nets)

                with unittest.mock.patch.object(lr, "require_declared_nets", spy):
                    lr.build_cap_cards(cell)
                for known in seen:
                    self.assertEqual(known, expected)

    def test_undeclared_net_hint_names_bjt_well(self):
        for cell in ("bias_core", "temp_core"):
            with self.subTest(cell=cell):
                self.assertTrue(lr.CELLS[cell].get("bjt_well"))
                with self.assertRaises(lr.ReferenceError) as caught:
                    lr.require_declared_nets(cell, "XQ1", ["NOPE"], set())
                self.assertIn("bjt_well", str(caught.exception))

    def test_pmos_without_a_well_assignment_is_an_error(self):
        lr.CELLS[CELL] = {**self.spec, "wells": {}}
        with self.assertRaises(lr.ReferenceError):
            lr.build(CELL)

    def test_multi_finger_or_multiplied_devices_are_refused(self):
        # The curated deck extracts one drawn device per drawn gate, so a
        # reference carrying nf/m > 1 could never match any layout it accepts.
        body = ["XM1 d g s b nfet_03v3 L=1u W=2u nf=2"]
        devices = lr.parse_devices(body)
        self.assertEqual(devices["XM1"]["params"]["nf"], "2")

        original = lr.parse_devices
        lr.parse_devices = lambda _body: devices
        self.addCleanup(setattr, lr, "parse_devices", original)
        lr.CELLS[CELL] = {
            **self.spec,
            "devices": ["XM1"],
            "ports": ["d", "g", "s", "b"],
            "wells": {},
        }
        with self.assertRaises(lr.ReferenceError) as caught:
            lr.build(CELL)
        self.assertIn("nf=2", str(caught.exception))

    def test_an_undeclared_bipolar_terminal_is_an_error(self):
        # A bipolar's collector, base and emitter are all declared as the
        # schematic names them, so all three are held to the manifest. Until
        # #839 only the emitter was: the other two were rewritten, or -- on a
        # cell the old per-cell lists named -- passed through unchecked.
        spec = lr.CELLS["temp_core"]
        real = lr.parse_passives
        for position, terminal in enumerate(("collector", "base", "emitter")):
            with self.subTest(terminal=terminal):

                def moved(body, position=position):
                    passives = real(body)
                    nodes = list(passives["XQ1"]["nodes"])
                    nodes[position] = "NOWHERE"
                    passives["XQ1"] = {**passives["XQ1"], "nodes": nodes}
                    return passives

                with unittest.mock.patch.object(lr, "parse_passives", moved):
                    with self.assertRaises(lr.ReferenceError) as caught:
                        lr.build_passive_cards(
                            "temp_core", lr.declared_nets(spec), lambda net: net
                        )
                self.assertIn("XQ1", str(caught.exception))
                self.assertIn("NOWHERE", str(caught.exception))

    def test_a_resistor_bulk_is_the_declared_substrate_rail(self):
        # A drawn resistor's bulk only ever extracts on the substrate, so a
        # schematic bulk on any other net can never match and is refused by
        # name; and the bulk a card does name is held to the manifest like
        # every other terminal.
        cell = "por_comparator"
        spec = lr.CELLS[cell]
        real = lr.parse_passives
        golden = (REPO_ROOT / "design" / "netlist" / spec["source"]).read_text()
        passives = real(lr.subckt_body(golden, spec["subckt"]))
        for bulk, message in (("VDD", "bulk node is 'VDD'"), ("NOWHERE", "NOWHERE")):
            with self.subTest(bulk=bulk):
                moved = {
                    **passives,
                    "XRTOP": {**passives["XRTOP"], "nodes": ["SNS", "VDD", bulk]},
                }
                with unittest.mock.patch.object(
                    lr, "parse_passives", lambda _body, moved=moved: moved
                ):
                    with self.assertRaises(lr.ReferenceError) as caught:
                        lr.build_passive_cards(
                            cell, lr.declared_nets(spec), lambda net: net
                        )
                self.assertIn("XRTOP", str(caught.exception))
                self.assertIn(message, str(caught.exception))
        # ... and a manifest that stops declaring VSS fails on the resistor,
        # not only on the MOS cards that share the rail.
        with self.assertRaises(lr.ReferenceError) as caught:
            lr.build_passive_cards(
                cell, lr.declared_nets(spec) - {"VSS"}, lambda net: net
            )
        self.assertIn("XRTOP", str(caught.exception))
        self.assertIn("undeclared net(s) VSS", str(caught.exception))


class VerbatimBodyNetsTest(unittest.TestCase):
    """``lvs_reference`` has one rule for every terminal: a card names the
    node the golden netlist names, body terminals included.

    Until #839 that was conditional -- a per-cell list and a ``resolve_body``
    parameter decided whether a body, bulk, collector or base was declared as
    the schematic wrote it or rewritten on to a synthetic net, and a cell had
    to be added to the list by hand to get the first. These two checks run
    over every manifest entry, so a new cell is held to the same rule with
    nothing to remember.
    """

    def synthetic_nets(self, cell: str) -> set[str]:
        """The substrate global and every isolated-well net ``cell`` could name."""
        spec = lr.CELLS[cell]

        def wells(entry: dict) -> set[str]:
            return set(entry.get("wells", {})) | set(
                filter(None, [entry.get("bjt_well")])
            )

        synthetic = {lr.SUBSTRATE_NET} | wells(spec)
        if "assembly" in spec:
            for _inst, sub_cell, rename in lr.instance_renames(cell):
                synthetic |= {rename(well) for well in wells(lr.CELLS[sub_cell])}
        return synthetic

    def test_no_card_names_a_synthetic_net(self):
        for cell in lr.CELLS:
            with self.subTest(cell=cell):
                self.assertFalse(card_nets(lr.build(cell)) & self.synthetic_nets(cell))

    def test_ports_and_cards_name_the_nets_the_emitted_text_does(self):
        # #956: postlayout's canonical_case reads the reference's net names
        # straight off ports_and_cards() instead of formatting a deck and
        # splitting it back into fields. card_nets() stays an independent read
        # of the emitted text, so this pins the two together: a card whose
        # ``nodes`` disagreed with what build() writes, or a port the header
        # carried that ports_and_cards() dropped, fails here rather than in
        # some later net_map join.
        for cell in lr.CELLS:
            with self.subTest(cell=cell):
                text = lr.build(cell)
                ports, cards = lr.ports_and_cards(cell)
                direct = set(ports)
                for card in cards:
                    direct.update(card.nodes)
                self.assertEqual(
                    direct, card_nets(text) | set(lr.subckt_ports(text, cell))
                )

    def test_a_corrupted_reference_does_not_leak_into_the_next_one(self):
        # build()'s controls rewrite the cards ports_and_cards() handed them,
        # in place; the next reference built for the same cell must be clean.
        for cell in lr.CELLS:
            with self.subTest(cell=cell):
                clean = lr.build(cell)
                self.assertNotEqual(lr.build(cell, "device-param"), clean)
                self.assertEqual(lr.build(cell), clean)

    def test_every_schematic_terminal_is_declared_verbatim(self):
        for cell, spec in lr.CELLS.items():
            if "assembly" in spec:
                continue  # composed from its sub-cells; checked per sub-cell
            with self.subTest(cell=cell):
                text = (REPO_ROOT / "design" / "netlist" / spec["source"]).read_text()
                body = lr.subckt_body(text, spec["subckt"])
                devices = lr.parse_devices(body)
                passives = lr.parse_passives(body)
                cards = lr.build_cards(cell)

                # A multi-finger device is one card per finger, all four of
                # the schematic's own nodes on each; the drawn-only dummy
                # fingers are extra cards, not schematic ones.
                expected: collections.Counter = collections.Counter()
                for name in spec["devices"]:
                    fingers = int(spec.get("fingers", {}).get(name, 1))
                    expected[tuple(devices[name]["nodes"])] += fingers
                drawn = collections.Counter(
                    tuple(card.nodes) for card in cards if card.prefix == "M"
                )
                self.assertFalse(expected - drawn, "a MOS card lost a node")

                emitted = collections.Counter(
                    tuple(card.nodes) for card in cards if card.prefix == "Q"
                )
                self.assertEqual(
                    emitted,
                    collections.Counter(
                        tuple(passives[name]["nodes"])
                        for name in spec.get("bipolars", [])
                    ),
                )

                # Each resistor is a chain of cards between its own two
                # terminal nets, every card of it on the schematic's own bulk.
                chains = [card for card in cards if card.prefix == "R"]
                index = 0
                for name in spec.get("resistors", []):
                    head, tail, bulk = passives[name]["nodes"]
                    count = len(
                        lr.resistor_segments(
                            lr.to_um(passives[name]["params"]["r_length"]),
                            lr.resistor_fold(cell),
                        )
                    )
                    chain = chains[index : index + count]
                    index += count
                    self.assertEqual(chain[0].nodes[0], head, name)
                    self.assertEqual(chain[-1].nodes[1], tail, name)
                    self.assertEqual({card.nodes[2] for card in chain}, {bulk}, name)
                self.assertEqual(index, len(chains))


class TempCoreTest(
    ManifestReferenceTests,
    ControlCoverageTests,
    GoldenNetlistTests,
    MimCapManifestTests,
    unittest.TestCase,
):
    """``temp_core`` is drawn with interleaved unit fingers and edge dummies,
    so its reference has to describe more devices than the schematic has -- the
    same electrical devices, described the way the curated deck can see them."""

    CELL = "temp_core"
    # XCC's extracted value (12 x 12 um), as emitted by build() -- the
    # real number MimCapManifestTests pins for this cell.
    MIM_ARRAYS = bc.TEMP_CORE_MIM_ARRAYS
    MIM_EXPECTED_VALUE = "2.979984e-13"

    def cards(self, text=None):
        return [
            line.split()
            for line in (text or lr.build(self.CELL)).splitlines()
            if line[:1] == "M"
        ]

    def test_finger_split_conserves_the_schematic_width(self):
        golden = self.golden_text()
        devices = lr.parse_devices(lr.subckt_body(golden, "temp_core"))
        text = lr.build(self.CELL)
        for name, count in lr.CELLS[self.CELL]["fingers"].items():
            schematic_w = lr.to_um(devices[name]["params"]["w"])
            finger_w = lr.format_um(schematic_w / count)
            length = lr.format_um(lr.to_um(devices[name]["params"]["l"]))
            drain, gate, source, _body = devices[name]["nodes"]
            matches = [
                card
                for card in self.cards(text)
                if card[1:4] == [drain, gate, source]
                and card[-2:] == [f"L={length}", f"W={finger_w}"]
            ]
            self.assertGreaterEqual(len(matches), count, f"{name}: fingers missing")

    def test_every_drawn_device_is_accounted_for(self):
        # 39 schematic MOS + 10 extra fingers + 6 edge dummies = 55 drawn.
        spec = lr.CELLS[self.CELL]
        extra = sum(count - 1 for count in spec["fingers"].values())
        expected = len(spec["devices"]) + extra + len(spec["dummies"])
        self.assertEqual(len(self.cards()), expected)

    def test_dummy_fingers_are_declared_not_derived(self):
        # Dummies are not in the schematic; a silently-derived dummy would be a
        # device LVS accepts that no golden netlist ever asked for.
        spec = lr.CELLS[self.CELL]
        for dummy in spec["dummies"]:
            self.assertEqual(len(set(dummy["nets"])), 1, "a dummy is tied off")
        self.addCleanup(lr.CELLS.__setitem__, self.CELL, spec)
        lr.CELLS[self.CELL] = {**spec, "dummies": []}
        without = len(self.cards())
        lr.CELLS[self.CELL] = spec
        self.assertEqual(len(self.cards()) - without, len(spec["dummies"]))

    def passives(self):
        golden = self.golden_text()
        return lr.parse_passives(lr.subckt_body(golden, "temp_core"))

    def test_no_golden_device_is_left_out_of_the_compare(self):
        # #93 folded the PNPs and the poly resistors into the compare; #259
        # (DR-028) folded in the MiM cap XCC, which was the last one out. This
        # asserts the *whole* gap rather than a list someone has to remember to
        # shrink -- so it fails the moment any golden device stops being
        # covered, and it cannot be satisfied by a manifest that quietly drops
        # one.
        golden = self.golden_text()
        body = lr.subckt_body(golden, "temp_core")
        spec = lr.CELLS[self.CELL]
        covered = (
            set(spec["devices"])
            | set(spec["resistors"])
            | set(spec["bipolars"])
            | set(spec["caps"])
        )
        drawn_names = {
            line.split()[0]
            for line in body
            if line.split()[0].upper().startswith("X")
        }
        self.assertEqual(drawn_names - covered, set())

    def test_the_cap_is_drawn_as_many_times_as_its_multiplier_says(self):
        # The deck models no `m` multiplier, so m=1 has to be exactly one drawn
        # plate and one reference card.
        caps = self.caps()
        for name, (columns, rows) in bc.TEMP_CORE_MIM_ARRAYS.items():
            self.assertEqual(columns * rows, lr.cap_units(caps[name]))
        cards = lr.build_cap_cards(self.CELL)
        self.assertEqual(len(cards), sum(lr.cap_units(c) for c in caps.values()))

    def test_the_drawn_mim_plate_is_the_golden_plate_size(self):
        # Plate area *is* the capacitance, so a plate drawn at a size the
        # golden netlist does not name is a wrong capacitor DRC would happily
        # pass. _mim_block reads c_width/c_length; this pins it.
        caps = self.caps()
        plates, _x1, _y1 = bc._mim_block(
            caps, bc.TEMP_CORE_MIM_ARRAYS, bc._MIM_X0, bc._MIM_Y0
        )
        for name, _x, _y, width, height in plates:
            self.assertEqual(width, lr.to_um(caps[name]["params"]["c_width"]))
            self.assertEqual(height, lr.to_um(caps[name]["params"]["c_length"]))

    def test_the_top_plates_escape_island_clears_the_bottom_plate(self):
        # MIMTM.1 (1.2 um bottom-plate space, drawn at MIM_SPACE_UM) applies to
        # the free-standing Metal4 island _cap_top_route lands its second Via4
        # on just as much as to a second plate -- and unlike the plate-to-plate
        # case _mim_block owns, the island's placement is this cell's own
        # constant. DRC is the real gate; this fails first and by name.
        plates, _x1, _y1 = bc._mim_block(
            self.caps(), bc.TEMP_CORE_MIM_ARRAYS, bc._MIM_X0, bc._MIM_Y0
        )
        edge = bc.MIM_ENCLOSURE_UM
        pad = bc.CAP_ROUTE_PAD_UM / 2.0
        ix, iy = bc._MIM_ISLAND_XY
        island = (ix - pad, iy - pad, ix + pad, iy + pad)
        for _name, x, y, width, height in plates:
            bottom = (x - edge, y - edge, x + width + edge, y + height + edge)
            gap_x = max(bottom[0] - island[2], island[0] - bottom[2])
            gap_y = max(bottom[1] - island[3], island[1] - bottom[3])
            self.assertGreaterEqual(
                round(max(gap_x, gap_y), 3), bc.MIM_SPACE_UM, (bottom, island)
            )

    def test_every_resistor_is_a_series_string_of_its_own_length(self):
        # The bank draws straight bodies and strings them, so the reference has
        # to describe the same string: N segments whose lengths sum back to the
        # schematic's own r_length, at the schematic's own r_width.
        passives = self.passives()
        cards = [
            line.split()
            for line in lr.build(self.CELL).splitlines()
            if line[:1] == "R"
        ]
        index = 0
        for name in lr.CELLS[self.CELL]["resistors"]:
            device = passives[name]
            length = lr.to_um(device["params"]["r_length"])
            width = lr.to_um(device["params"]["r_width"])
            segments = lr.resistor_segments(length)
            self.assertAlmostEqual(sum(segments), length, places=9, msg=name)
            self.assertEqual(len(segments) % 2, 0, f"{name}: odd segment count")
            chain = cards[index:index + len(segments)]
            index += len(segments)
            # head -> ... -> tail, one net shared by each consecutive pair
            head, tail, bulk = device["nodes"]
            self.assertEqual(chain[0][1], head, name)
            self.assertEqual(chain[-1][2], tail, name)
            for before, after in zip(chain, chain[1:]):
                self.assertEqual(before[2], after[1], name)
            for card, segment in zip(chain, segments):
                # temp_core's own drawn taps carry the bulk to the real
                # `bulk` (VSS) net the schematic names (#312), which every
                # card declares verbatim since #839 -- never the deck's
                # synthetic substrate global.
                self.assertEqual(card[3], bulk)
                self.assertEqual(card[5], "ppolyf_u")
                self.assertAlmostEqual(
                    float(card[4]), segment / width * 350.0, places=6, msg=name
                )
        self.assertEqual(index, len(cards))

    def test_every_pnp_states_its_own_drawn_emitter_area(self):
        # The 8:1 emitter ratio is the whole point of the array, and AE is the
        # one bipolar parameter the compare checks -- so it is read out of the
        # PDK device name rather than retyped.
        passives = self.passives()
        cards = [
            line.split()
            for line in lr.build(self.CELL).splitlines()
            if line[:1] == "Q"
        ]
        names = lr.CELLS[self.CELL]["bipolars"]
        self.assertEqual(len(cards), len(names))
        for card, name in zip(cards, names):
            collector, base, emitter = passives[name]["nodes"]
            area = lr.emitter_area_um2(passives[name]["model"])
            # temp_core's own drawn taps (#312) carry both the collector and
            # the base to the real nets the schematic names for each -- here,
            # both are VSS -- and the card says so verbatim, which is also
            # why the manifest's bjt_well ("NWQ") never appears.
            self.assertEqual(card[1], collector)
            self.assertEqual(card[2], base)
            self.assertEqual(card[3], emitter)
            self.assertEqual(card[5], f"AE={area:.10g}P")
        # XQ1 alone on NA, the eight XQ8 units in parallel on NC: the ratio.
        self.assertEqual(sum(1 for card in cards if card[3] == "NA"), 1)
        self.assertEqual(sum(1 for card in cards if card[3] == "NC"), 8)

    def test_every_pnp_emitter_is_within_the_drms_tap_distance(self):
        # DF.13_LV limits the distance from *every point* of PCOMP to a
        # tap in the same well. For a square emitter inside a concentric
        # square base ring the farthest point is the emitter centre.
        emitter = bc._Q_EMITTER
        half = emitter / 2.0 + lr.BIPOLAR_BASE_MARGIN_UM
        self.assertEqual(half, bc.PNP_COLLECTOR_OUTER_UM)
        # Neighbouring units stay apart: collector implants PP.2's 0.40 um,
        # wells NW.2's 1.4 um, marks BJT.3's 0.1 um off each other's silicon.
        self.assertGreaterEqual(bc._Q_PITCH - 2.0 * half, 0.40)
        self.assertGreaterEqual(bc._Q_PITCH - 2.0 * half, 2 * 0.1)
        self.assertGreaterEqual(bc._Q_PITCH - 2.0 * bc.PNP_WELL_HALF_UM, 1.4)
        inner, width = bc.PNP_BASE_RING_INNER_UM, bc.PNP_RING_WIDTH_UM
        self.assertLessEqual(
            inner + width + bc.PNP_IMPLANT_EXTENSION_UM, bc.PNP_WELL_HALF_UM
        )  # the ring, implant included, inside its own well

        self.assertAlmostEqual(inner, emitter / 2.0 + 0.32)
        self.assertLessEqual(inner, 20.0)

        # Check that the per-point measurement on the assembled GDS finds
        # that centre distance on the 10 x 10 um emitters, including dummies.
        report = json.loads((REPO_ROOT / "signoff/evidence/tap-distance"
                             / "temp_por_top.tap-distance.json").read_bytes())
        units = [i for i in report["islands"] if i["bbox"]["width"] == emitter
                 and i["bbox"]["height"] == emitter and i["subject_area_um2"] == emitter ** 2]
        self.assertEqual(len(units), 35)
        for unit in units:
            with self.subTest(island=unit["index"]):
                self.assertLessEqual(unit["lower_bound_um"], inner)
                self.assertAlmostEqual(unit["measured_max_distance_um"], inner,
                                       delta=report["measurement"]["resolution_um"])
        # The array's common tie reaches every unit: a strap between each
        # neighbouring pair spans the whole gap between their base rings,
        # and the stub off the bottom row runs from below the collector ring
        # in to the base band.
        self.assertGreater(bc._Q_PITCH - 2.0 * bc.PNP_BASE_RING_INNER_UM, 0.0)
        self.assertGreaterEqual(
            bc._Q_TIE_STUB_UM,
            bc.PNP_BASE_RING_INNER_UM + bc.PNP_RING_WIDTH_UM + 0.32
            + bc.PNP_RING_WIDTH_UM - emitter / 2.0,
        )
        self.assertGreaterEqual(bc._Q_TIE_STUB_TOP_UM, bc.PNP_BASE_RING_INNER_UM - emitter / 2.0)
        self.assertLessEqual(
            bc._Q_TIE_STUB_TOP_UM,
            bc.PNP_BASE_RING_INNER_UM + bc.PNP_RING_WIDTH_UM - emitter / 2.0,
        )

    def test_a_length_that_does_not_split_on_the_grid_raises(self):
        # Silently rounding would make the drawn resistance differ from the
        # one this reference states, which reads as an unexplainable
        # device.property mismatch rather than as the netlist edit it is.
        with self.assertRaises(lr.ReferenceError):
            lr.resistor_segments(1.0001)

    def test_every_net_the_layout_routes_is_a_net_the_reference_declares(self):
        # Every track this cell draws is labelled, and so is a pin
        # (_Channel.draw), so the manifest has to declare all of them. Nothing
        # compared the two lists before #499: a net added to one and not the
        # other surfaced only as a `klt lvs` pin mismatch after a full GDS
        # build and extraction. This is a bare set equality, like the sibling
        # cells' versions: no synthetic substrate net is declared on any cell
        # (#312, #532), and this manifest entry has no "internal" key at all
        # -- every internal net here is a labelled track, and so a port.
        spec = lr.CELLS[self.CELL]
        self.assertEqual(set(bc._TEMP_CORE_NETS), set(spec["ports"]))


class TempPorTopAssemblyTest(
    ManifestReferenceTests,
    ControlCoverageTests,
    GoldenNetlistTests,
    unittest.TestCase,
):
    """``temp_por_top`` (#72) is the one manifest entry with no devices of its
    own: it is composed from the four sub-cells and from the golden top-level
    netlist's own instance lines. These cover the composition, because a
    silently wrong net mapping there produces a reference that is internally
    consistent, generates cleanly, and describes the wrong circuit."""

    CELL = "temp_por_top"

    def cards(self, text=None):
        return [
            line.split()
            for line in (text or lr.build(self.CELL)).splitlines()
            if line[:1] == "M"
        ]

    def test_pin_list_is_the_ratified_pinout_in_the_ratified_order(self):
        # The same assertion design/netlist.py --check makes at the schematic
        # level. Order, not just membership: the pinout is a hard external
        # contract, and agents do not relax a ratified spec to make a result
        # pass (CLAUDE.md).
        ratified = lr.subckt_ports(self.golden_text(), "temp_por_top")
        self.assertEqual(ratified, ["VDD", "VSS", "PTAT", "CTAT", "RESETn"])
        declared = list(lr.CELLS[self.CELL]["ports"])
        self.assertEqual(declared, ratified)
        self.assertEqual(bc.TOP_PINOUT, tuple(ratified))
        header = next(
            line
            for line in lr.build(self.CELL).splitlines()
            if line.upper().startswith(".SUBCKT")
        )
        # #312: no trailing substrate pin here -- no card this cell builds
        # names the deck's synthetic substrate global, and the real extracted
        # netlist has no such pin either.
        self.assertEqual(header.split()[2:], ratified)

    def test_every_sub_cell_device_is_carried_into_the_assembly(self):
        expected = 0
        for _inst, sub in lr.CELLS[self.CELL]["assembly"]:
            spec = lr.CELLS[sub]
            expected += (
                len(spec["devices"])
                + sum(count - 1 for count in spec.get("fingers", {}).values())
                + len(spec.get("dummies", []))
            )
        self.assertEqual(len(self.cards()), expected)

    def test_every_sub_cell_non_mos_device_is_carried_into_the_assembly(self):
        # Extraction is flat, so a sub-cell's drawn resistors, bipolars and MiM
        # caps land in this cell's compare too. Assert the composed reference
        # carries exactly as many of each as the sub-cells' own manifests build.
        composed = collections.Counter(
            card.prefix for card in lr.build_assembly(self.CELL)
        )
        expected = collections.Counter()
        for _inst, sub in lr.CELLS[self.CELL]["assembly"]:
            known = (
                set(lr.CELLS[sub]["ports"])
                | set(lr.CELLS[sub].get("wells", {}))
                | set(lr.CELLS[sub].get("internal", []))
                | set(filter(None, [lr.CELLS[sub].get("bjt_well")]))
            )
            expected.update(
                card.prefix
                for card in lr.build_passive_cards(sub, known, lambda net: net)
            )
            expected.update(card.prefix for card in lr.build_cap_cards(sub))
        for prefix in "RQC":
            self.assertEqual(composed[prefix], expected[prefix], prefix)
        # ... and that they actually reach the emitted netlist.
        emitted = collections.Counter(
            line[:1] for line in lr.build(self.CELL).splitlines() if line[:1] in "CRQ"
        )
        self.assertEqual(dict(emitted), {k: v for k, v in expected.items() if v})

    def test_a_parameterized_assembly_instance_resolves_like_a_plain_one(self):
        # #657: an assembly X card may carry key=value instance parameters --
        # the deck shape design/netlist.py's check_invariants() already pins
        # as valid (layout/tests/test_netlist.py's parameterized-instance
        # test) and that _parse_cards()/subckt_ports() drop from their token
        # lists. Tokenized verbatim here, the trailing m=2 read as the
        # sub-cell name and the build failed with a false ReferenceError on
        # a valid deck. One card gets a trailing parameter, one a mid-card
        # parameter, so both a wrong model and a wrong net count are pinned.
        real = self.golden_text()
        parameterized = real.replace(
            "xbias VDD VSS IBIAS VREF BIAS_OK bias_core",
            "xbias VDD VSS IBIAS VREF BIAS_OK bias_core m=2",
        ).replace(
            "xcmp VDD VSS IBIAS VREF BIAS_OK POR_RAW por_comparator",
            "xcmp VDD VSS IBIAS m=2 VREF BIAS_OK POR_RAW por_comparator",
        )
        self.assertNotEqual(parameterized, real)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "temp_por_top.spice").write_text(parameterized)
            with unittest.mock.patch.object(lr, "NETLIST_DIR", Path(tmp)):
                parameterized_renames = lr.instance_renames(self.CELL)
        plain = lr.instance_renames(self.CELL)
        self.assertEqual(
            [(inst, sub) for inst, sub, _rename in parameterized_renames],
            [(inst, sub) for inst, sub, _rename in plain],
        )
        # The net mapping itself is unchanged too: each formal port maps to
        # the same block net on the parameterized deck as on the real one.
        for (inst, sub, rename), _plain in zip(parameterized_renames, plain):
            for port in lr.subckt_ports(real, sub):
                self.assertEqual(rename(port), _plain[2](port), f"{inst}.{port}")

    def test_bjt_collector_and_base_resolve_independently(self):
        # A bipolar's collector (the substrate tie) and base (its own Nwell's
        # tie) are two different pieces of drawn geometry, and they did move
        # independently for years: pre-#516 this cell was the measured proof,
        # bias_core's collector resolving through the assembly's seam ring
        # while its base stayed the anonymous bjt_well net. #516 put implants
        # on the drawn taps, and bias_core's own array ring now carries
        # Nplus, so it resolves its base the way temp_core always has. Since
        # #839 the cards simply name the schematic's collector and base, so
        # this pins that both resolve on every bipolar in the assembly -- the
        # same real VSS for each -- and that the manifest's NWQ net is gone.
        q_cards = [
            line.split()
            for line in lr.build(self.CELL).splitlines()
            if line[:1] == "Q"
        ]
        # bias_core's 10 PNPs and temp_core's 9, told apart by which
        # instance's emitter nets they land on.
        bias_cards = [card for card in q_cards if card[3].startswith("xbias.")]
        temp_cards = [card for card in q_cards if card[3].startswith("xtemp.")]
        self.assertEqual(len(bias_cards), 10)
        self.assertEqual(len(temp_cards), 9)
        self.assertEqual(len(bias_cards) + len(temp_cards), len(q_cards))
        # Both ties resolve for real on every one of them.
        for card in q_cards:
            self.assertEqual(card[1], "VSS", card)
            self.assertEqual(card[2], "VSS", card)
        self.assertNotIn("xbias.NWQ", {n for c in q_cards for n in c[1:4]})
        self.assertNotIn("xtemp.NWQ", {n for c in q_cards for n in c[1:4]})

    def test_shared_nets_are_one_net_across_instances(self):
        # The whole point of the assembly: IBIAS is one node all four
        # sub-circuits sit on (DR-010), VREF/BIAS_OK/POR_RAW each join two.
        cards = self.cards()
        for net, instances in (
            ("IBIAS", {"xbias", "xcmp", "xpor", "xtemp"}),
            ("VREF", {"xbias", "xcmp"}),
            ("BIAS_OK", {"xbias", "xcmp"}),
            ("POR_RAW", {"xcmp", "xpor"}),
            ("VDD", {"xbias", "xcmp", "xpor", "xtemp"}),
            ("VSS", {"xbias", "xcmp", "xpor", "xtemp"}),
            ("RESETn", {"xpor", "xtemp"}),
        ):
            touching = {
                card[0]
                for card in cards
                if net in card[1:5]
            }
            self.assertTrue(touching, f"{net} touches no device")
            # Each such card is one instance's; identify it by the prefixed
            # nets it also carries.
            owners = {
                node.split(".", 1)[0]
                for card in cards
                if net in card[1:5]
                for node in card[1:5]
                if "." in node
            }
            self.assertEqual(
                owners, instances, f"{net} is not shared by the right instances"
            )

    def test_instance_internal_nets_stay_distinct(self):
        # bias_core, por_comparator and temp_core all have a net called PG.
        # Merging them would be a short LVS could only report as a topology
        # mismatch a long way from its cause.
        nodes = {node for card in self.cards() for node in card[1:5]}
        for net in ("PG", "NA", "NB", "N1", "N2", "NT", "NBG", "PB"):
            self.assertNotIn(net, nodes, f"{net} leaked out of its instance")
        self.assertIn("xbias.PG", nodes)
        self.assertIn("xtemp.PG", nodes)
        # Since #532 no drawn well in this block stays anonymous: the rail
        # wells dissolved into VDD through #516's drawn n+ ties, the
        # instanced inverter's well followed (#532 drew its tie inside
        # por_comparator_bias_okb_inv), and temp_core's two wells dissolved
        # through #532's per-run tie straps -- NW1 into VDD, and NW2 into
        # its own tail node, which is the load-bearing one: the pair's well
        # must ride xtemp.NT, neither leaking out of its instance nor
        # merging into the VDD it must stay distinct from.
        self.assertIn("xtemp.NT", nodes)
        for resolved in (
            "xbias.NW1", "xbias.NW2", "xcmp.NW1", "xcmp.NW2",
            "xpor.NW1", "xtemp.NW1", "xtemp.NW2",
        ):
            self.assertNotIn(resolved, nodes)

    def test_no_card_names_the_decks_substrate_global(self):
        # #312: every instanced sub-cell's own NMOS bodies, BJT ties and
        # resistor bulks resolve to the real VSS net the block's own seam-ring
        # tie carries them to, so the deck's synthetic substrate global does
        # not appear in this cell's compare at all -- not merely unprefixed.
        # Read off every card class, not only the MOS cards.
        nets = card_nets(lr.build(self.CELL))
        self.assertNotIn(lr.SUBSTRATE_NET, nets)
        for net in nets:
            self.assertFalse(net.endswith(f".{lr.SUBSTRATE_NET}"), net)

    def test_a_wrong_pinout_is_an_error_not_a_quietly_different_block(self):
        spec = dict(lr.CELLS[self.CELL])
        self.addCleanup(lr.CELLS.__setitem__, self.CELL, lr.CELLS[self.CELL])
        lr.CELLS[self.CELL] = {
            **spec,
            "ports": ["VSS", "VDD", "PTAT", "CTAT", "RESETn", "EXTRA"],
        }
        with self.assertRaises(lr.ReferenceError):
            lr.build(self.CELL)

    def test_a_wrong_instance_model_is_an_error(self):
        spec = dict(lr.CELLS[self.CELL])
        self.addCleanup(lr.CELLS.__setitem__, self.CELL, lr.CELLS[self.CELL])
        lr.CELLS[self.CELL] = {
            **spec,
            "assembly": [("xbias", "por_comparator")] + spec["assembly"][1:],
        }
        with self.assertRaises(lr.ReferenceError):
            lr.build(self.CELL)


class TempPorTopRouteCheckTest(unittest.TestCase):
    """``_TopRoutes.check`` is the only thing standing between this block and
    the two defects the automated flow provably cannot see (both demonstrated
    against ``klt drc``/``klt lvs`` in the PR for #72): a different-net overlap
    that DRC reads as one legal polygon, and a guard ring that is drawn but
    never actually joined to ``VSS``. Pure python -- no klayout needed."""

    class _FakeBuilder:
        def box(self, *_args, **_kwargs):
            pass

    def routes(self):
        return bc._TopRoutes(self._FakeBuilder())

    def test_a_clean_two_net_pattern_passes(self):
        routes = self.routes()
        routes.hwire("A", 0.0, 0.0, 10.0)
        routes.hwire("B", 5.0, 0.0, 10.0)
        routes.check()

    def test_two_nets_overlapping_on_one_layer_is_a_short(self):
        routes = self.routes()
        routes.hwire("A", 0.0, 0.0, 10.0)
        routes.hwire("B", 0.0, 5.0, 15.0)
        with self.assertRaises(AssertionError) as caught:
            routes.check()
        self.assertIn("SHORT", str(caught.exception))

    def test_two_nets_closer_than_the_deck_rule_is_a_spacing_error(self):
        routes = self.routes()
        routes.hwire("A", 0.0, 0.0, 10.0)
        routes.hwire("B", bc.TOP_WIRE_W + 0.1, 0.0, 10.0)
        with self.assertRaises(AssertionError) as caught:
            routes.check()
        self.assertIn("spacing", str(caught.exception))

    def test_a_via_may_not_bridge_two_nets(self):
        routes = self.routes()
        routes.hwire("A", 0.0, 0.0, 10.0)
        routes.vwire("B", 5.0, -10.0, 10.0)  # Metal3 crossing Metal2: legal
        routes.check()
        routes.via2("A", 5.0, 0.0)  # ... until a via lands on the crossing
        with self.assertRaises(AssertionError) as caught:
            routes.check()
        self.assertIn("more than one net", str(caught.exception))

    def test_a_net_drawn_in_two_pieces_is_an_error(self):
        # This is the floating-guard-ring case: shapes that carry the right
        # net label but are not joined to it.
        routes = self.routes()
        routes.hwire("VSS", 0.0, 0.0, 10.0)
        routes.hwire("VSS", 0.0, 50.0, 60.0)
        with self.assertRaises(AssertionError) as caught:
            routes.check()
        self.assertIn("disconnected pieces", str(caught.exception))


class TempPorTopFloorplanTest(unittest.TestCase):
    """The block-level floorplan claims that are checkable without drawing."""

    def test_every_crossing_net_is_routed_and_nothing_else_is(self):
        # Exactly the nets design/netlist/temp_por_top.spice puts on more than
        # one instance line. A net dropped from TOP_NET_PINS would extract as
        # two unconnected nets; a net added would be a wire to nowhere.
        text = (REPO_ROOT / "design" / "netlist" / "temp_por_top.spice").read_text()
        seen: dict[str, int] = {}
        for line in lr.subckt_body(text, "temp_por_top"):
            fields = line.split()
            if fields[0].lower().startswith("x"):
                for net in fields[1:-1]:
                    seen[net] = seen.get(net, 0) + 1
        crossing = {net for net, count in seen.items() if count > 1}
        self.assertEqual(set(bc.TOP_NET_PINS), crossing)

    def test_the_two_domains_are_placed_on_opposite_sides_of_the_seam(self):
        placement = {name: (dx, dy) for name, _inst, dx, dy in bc.TOP_PLACEMENT}
        self.assertEqual(placement["temp_core"], (0.0, 0.0))
        for por_cell in ("bias_core", "por_comparator", "por_output_chain"):
            self.assertLess(placement[por_cell][1], bc.TOP_SEAM_Y)
        # bias_core is the POR domain's seam-facing, leftmost cell: it is what
        # both domains consume (layout/floorplan.md, "Placement rationale").
        self.assertLess(placement["bias_core"][0], placement["por_comparator"][0])
        self.assertLess(placement["por_comparator"][0], placement["por_output_chain"][0])

    def test_each_crossing_net_has_its_own_trunk_and_column(self):
        ys = list(bc.TOP_TRUNK_Y.values())
        self.assertEqual(len(ys), len(set(ys)))
        xs = list(bc.TOP_MARGIN_X.values())
        self.assertEqual(len(xs), len(set(xs)))
        self.assertNotIn("VSS", bc.TOP_TRUNK_Y)  # VSS's trunk is the rail


class DeckHashConsistencyTest(unittest.TestCase):
    """``check_deck_hash_consistency`` is the guard #103 added so committed
    ``layout/reports/*/drc.json`` cannot silently drift onto two different
    ``klt`` deck revisions the way `por_comparator`'s did (see #102). It
    operates on a real reports directory, so every case here builds one from
    scratch under a temp dir rather than touching the committed reports."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.reports_dir = Path(self._tmp.name) / "reports"
        self.reports_dir.mkdir()
        # The gate also compares the one agreed hash against the pinned one
        # (#258), so every case here needs a pin to agree with. `_pin` writes
        # a throwaway toolchain.json; cases that care about the pin itself
        # call it with their own hash.
        self.toolchain_path = Path(self._tmp.name) / "toolchain.json"
        self._pin("sha256:aaa")

    def _pin(self, content_hash: str):
        self.toolchain_path.write_text(
            json.dumps(
                {
                    "klt": {
                        "version": "klt 0.0.0",
                        "install": "<stub>",
                        "release": {
                            "package_version": "0.0.0",
                            "git_tag": "v0.0.0",
                            "git_commit": "0" * 40,
                        },
                    },
                    "deck": {"name": "gf180mcu", "content_hash": content_hash},
                }
            )
        )

    def _check(self):
        return lr.check_deck_hash_consistency(self.reports_dir, self.toolchain_path)

    def _write(self, cell: str, content_hash: str | None, malformed: bool = False):
        cell_dir = self.reports_dir / cell
        cell_dir.mkdir(parents=True, exist_ok=True)
        path = cell_dir / "drc.json"
        if malformed:
            path.write_text("{not json")
            return
        payload: dict = {"status": "clean", "violation_count": 0}
        if content_hash is not None:
            payload["provenance"] = {"deck": {"content_hash": content_hash}}
        else:
            payload["provenance"] = {"deck": {}}
        path.write_text(json.dumps(payload))

    def test_one_shared_hash_is_clean(self):
        self._write("por_comparator", "sha256:aaa")
        self._write("temp_core", "sha256:aaa")
        self._write("por_output_chain", "sha256:aaa")
        self.assertEqual(self._check(), [])

    def test_two_hashes_across_cells_is_a_failure(self):
        self._pin("sha256:new")
        self._write("bias_core", "sha256:new")
        self._write("por_comparator", "sha256:old")
        self._write("temp_core", "sha256:old")
        # `sha256:old` also fails the pin check below, so scope this case to
        # the disagreement finding it is about.
        failures = [line for line in self._check() if "disagree on" in line]
        self.assertEqual(len(failures), 1)
        self.assertIn("sha256:new", failures[0])
        self.assertIn("sha256:old", failures[0])
        self.assertIn("bias_core", failures[0])
        self.assertIn("por_comparator", failures[0])

    def test_missing_provenance_is_a_failure(self):
        self._pin("sha256:current")
        self._write("por_comparator", "sha256:current")
        self._write("temp_por_top", None)
        failures = self._check()
        self.assertEqual(len(failures), 1)
        self.assertIn("temp_por_top", failures[0])
        self.assertIn("no provenance.deck.content_hash", failures[0])

    def test_unreadable_report_is_a_failure(self):
        self._pin("sha256:current")
        self._write("por_comparator", "sha256:current")
        self._write("temp_core", None, malformed=True)
        failures = self._check()
        self.assertEqual(len(failures), 1)
        self.assertIn("temp_core", failures[0])

    def test_a_single_cell_is_trivially_consistent(self):
        self._pin("sha256:only-one")
        self._write("por_comparator", "sha256:only-one")
        self.assertEqual(self._check(), [])

    def test_no_reports_at_all_is_not_a_failure(self):
        # An empty reports/ directory is a "nothing to check" state, not a
        # drift finding -- the per-cell checks in run_checks.sh are what
        # require reports to exist at all.
        self.assertEqual(self._check(), [])

    # --- the pin (#258) -----------------------------------------------------

    def test_perfect_agreement_on_an_unpinned_deck_is_still_a_failure(self):
        # The #258 regression. Agreement alone says only that every report was
        # produced by the *same* build; it cannot say that build was one
        # anybody can install. This repo's whole evidence base once agreed
        # perfectly on a deck hash no klayout-tools release ships, produced by
        # an unreleased source build whose `klt --version` was indistinguishable
        # from the release it was built after.
        self._pin("sha256:released")
        self._write("bias_core", "sha256:unreleased-build")
        self._write("por_comparator", "sha256:unreleased-build")
        failures = self._check()
        self.assertEqual(len(failures), 1)
        self.assertIn("sha256:unreleased-build", failures[0])
        self.assertIn("sha256:released", failures[0])
        self.assertIn("bias_core", failures[0])
        self.assertIn("por_comparator", failures[0])

    def test_the_committed_reports_name_the_pinned_deck(self):
        # The same assertion against the real committed evidence, so the pin
        # and layout/reports/ cannot part company without a red test.
        self.assertEqual(lr.check_deck_hash_consistency(), [])

    def test_the_pin_names_a_release_not_just_a_version_string(self):
        # A version string is not an identity (that is the whole of #258), so
        # the pin has to carry the release coordinates that are one.
        pin = lr.toolchain()
        release = pin["klt"]["release"]
        self.assertTrue(pin["deck"]["content_hash"].startswith("sha256:"))
        self.assertRegex(release["git_tag"], r"^v\d+\.\d+\.\d+$")
        self.assertRegex(release["git_commit"], r"^[0-9a-f]{40}$")
        self.assertTrue(release["package_version"])
        self.assertIn(release["package_version"], pin["klt"]["install"])


class GdsHashConsistencyTest(unittest.TestCase):
    """``check_gds_hash`` is the guard #106 added: #102's `por_comparator`
    false-clean `drc.json` was textually indistinguishable from a genuine
    clean one because nothing in the report recorded which GDS bytes it was
    run against. This operates on real reports/cells directories built from
    scratch under a temp dir, exactly like ``DeckHashConsistencyTest`` above,
    so it never touches the committed evidence."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.reports_dir = Path(self._tmp.name) / "reports"
        self.cells_dir = Path(self._tmp.name) / "cells"
        self.reports_dir.mkdir()
        self.cells_dir.mkdir()

    def _gds(self, cell: str, content: bytes = b"fake gds stream") -> str:
        """Write ``<cell>.gds`` and return its sha256."""
        path = self.cells_dir / f"{cell}.gds"
        path.write_bytes(content)
        return lr.sha256_bytes(content)

    def _write(self, cell: str, name: str, payload: dict | None, malformed: bool = False):
        cell_dir = self.reports_dir / cell
        cell_dir.mkdir(parents=True, exist_ok=True)
        path = cell_dir / name
        if malformed:
            path.write_text("{not json")
            return
        path.write_text(json.dumps(payload))

    def test_matching_digests_across_all_three_reports_is_clean(self):
        digest = self._gds("por_comparator")
        self._write(
            "por_comparator", "drc.json", {"provenance": {"gds_sha256": digest}}
        )
        self._write(
            "por_comparator", "extract.json", {"provenance": {"gds_sha256": digest}}
        )
        self._write(
            "por_comparator",
            "lvs.json",
            {"environment": {"layout_sha256": digest}},
        )
        self.assertEqual(
            lr.check_gds_hash(self.reports_dir, self.cells_dir), []
        )

    def test_stale_drc_json_is_a_failure(self):
        # Reproduces the #102 scenario: a committed report whose recorded
        # digest disagrees with the actual committed GDS.
        self._gds("por_comparator")
        self._write(
            "por_comparator", "drc.json", {"provenance": {"gds_sha256": "stale" * 12}}
        )
        failures = lr.check_gds_hash(self.reports_dir, self.cells_dir)
        self.assertEqual(len(failures), 1)
        self.assertIn("por_comparator", failures[0])
        self.assertIn("drc.json", failures[0])
        self.assertIn("stale", failures[0])

    def test_stale_extract_json_is_a_failure(self):
        self._gds("temp_core")
        self._write(
            "temp_core", "extract.json", {"provenance": {"gds_sha256": "b" * 64}}
        )
        failures = lr.check_gds_hash(self.reports_dir, self.cells_dir)
        self.assertEqual(len(failures), 1)
        self.assertIn("temp_core", failures[0])
        self.assertIn("extract.json", failures[0])

    def test_stale_lvs_json_is_a_failure(self):
        # lvs.json already carried environment.layout_sha256 before #106 --
        # this check must still catch drift there, not just in the two new
        # fields.
        self._gds("bias_core")
        self._write(
            "bias_core", "lvs.json", {"environment": {"layout_sha256": "c" * 64}}
        )
        failures = lr.check_gds_hash(self.reports_dir, self.cells_dir)
        self.assertEqual(len(failures), 1)
        self.assertIn("bias_core", failures[0])
        self.assertIn("lvs.json", failures[0])

    def test_missing_field_is_a_failure(self):
        self._gds("por_comparator")
        self._write("por_comparator", "drc.json", {"provenance": {}})
        failures = lr.check_gds_hash(self.reports_dir, self.cells_dir)
        self.assertEqual(len(failures), 1)
        self.assertIn("no provenance.gds_sha256", failures[0])

    def test_unreadable_report_is_a_failure(self):
        self._gds("por_comparator")
        self._write("por_comparator", "drc.json", None, malformed=True)
        failures = lr.check_gds_hash(self.reports_dir, self.cells_dir)
        self.assertEqual(len(failures), 1)
        self.assertIn("por_comparator", failures[0])

    def test_report_directory_with_no_matching_gds_is_skipped(self):
        # Not this check's invariant -- build_cells.py --check /
        # lvs_reference.py --check own "is there a committed GDS at all".
        self._write(
            "no_such_cell", "drc.json", {"provenance": {"gds_sha256": "d" * 64}}
        )
        self.assertEqual(
            lr.check_gds_hash(self.reports_dir, self.cells_dir), []
        )

    def test_no_reports_at_all_is_not_a_failure(self):
        self.assertEqual(
            lr.check_gds_hash(self.reports_dir, self.cells_dir), []
        )

    def test_multiple_cells_each_checked_independently(self):
        good_digest = self._gds("bias_core")
        bad_digest = self._gds("temp_core")
        self._write(
            "bias_core", "drc.json", {"provenance": {"gds_sha256": good_digest}}
        )
        self._write(
            "temp_core",
            "drc.json",
            {"provenance": {"gds_sha256": bad_digest[::-1]}},  # deliberately wrong
        )
        failures = lr.check_gds_hash(self.reports_dir, self.cells_dir)
        self.assertEqual(len(failures), 1)
        self.assertIn("temp_core", failures[0])


class DeckHashGateBootstrapTest(unittest.TestCase):
    """``run_checks.sh --regen-all`` (#108) is the deck-hash gate's bootstrap
    mode. The gate's own remediation is "regenerate every cell's
    reports against one deck (bash layout/run_checks.sh)" -- but the gate ran
    before any per-cell work under ``set -e``, so it aborted the very run that
    was supposed to perform that regeneration, and *every* invocation of the
    script (single-cell runs included) was blocked once the committed reports
    had legitimately drifted onto two decks.

    The danger in fixing that is fixing it too hard: an escape hatch that
    *skips* the gate rather than *deferring* it silently retires the invariant
    #104 added it to enforce. These tests pin the difference. They are the only
    coverage of the shell's control flow -- ``DeckHashConsistencyTest`` above
    exercises the pure function against a synthetic directory and would stay
    green even if the script stopped calling it entirely."""

    SCRIPT_PATH = LAYOUT_DIR / "run_checks.sh"

    @classmethod
    def setUpClass(cls):
        cls.script = cls.SCRIPT_PATH.read_text()

    # --- deferred, not skipped ---------------------------------------------

    def test_the_gate_is_still_run_on_ordinary_invocations(self):
        # The pre-run gate must be guarded by "--regen-all was NOT passed",
        # not by anything weaker: a plain run and a single-cell run still gate
        # before touching a single report.
        self.assertRegex(
            self.script,
            r'if \[ "\$REGEN_ALL" -eq 0 \]; then\n'
            r'\s+info "==> checking layout/reports/ agree on one deck[^"]*"\n'
            r"\s+python3 layout/lvs_reference\.py --check-deck-hash\n",
        )

    def test_regen_all_asserts_the_gate_afterwards_instead_of_dropping_it(self):
        # Exactly two invocations: the pre-run gate for ordinary runs, and the
        # post-run assertion --regen-all defers it to. One would mean the hatch
        # waives the check; the guard here is that removing the second one
        # fails a test rather than passing review.
        #
        # Count *invocations*, not bare occurrences of the flag name: the
        # script's prose also references `--check-deck-hash` when explaining
        # the neighbouring GDS-hash gate (#109), and a comment mentioning the
        # flag must not read as a third call to it.
        self.assertEqual(
            self.script.count("python3 layout/lvs_reference.py --check-deck-hash"),
            2,
        )
        deferred = self.script.split("# --- deferred deck-hash assertion")[-1]
        self.assertIn("--check-deck-hash", deferred)

    def test_a_failed_deferred_assertion_fails_the_run(self):
        deferred = self.script.split("# --- deferred deck-hash assertion")[-1]
        # It must set the script's failure status, and must not be neutered
        # with `|| true` / `set +e`.
        self.assertIn("status=1", deferred)
        self.assertNotIn("|| true", deferred)
        self.assertNotIn("set +e", self.script)

    def test_no_environment_variable_can_switch_the_gate_off(self):
        # The hatch is a flag on one invocation, not repo state: nothing may
        # read a SKIP/BYPASS-style variable, which would outlive the run that
        # set it (a CI export, a shell rc) and disable the gate for everyone.
        self.assertNotRegex(self.script, r"(?i)\$\{?(SKIP|BYPASS|NO)_[A-Z_]*DECK")

    # --- behaviour, against a sandboxed copy of the script ------------------

    def _sandbox(self, tmp: Path) -> Path:
        """A throwaway repo root holding ``layout/run_checks.sh``, the two
        files it reads the toolchain pin out of, and a stub ``klt``, so the
        argument-handling paths can be exercised for real without ``klt`` and
        without touching the committed reports.

        The sandbox deliberately has no ``layout/cells/``: the live-toolchain
        gate (#258) has nothing to probe the deck with there, which is what
        keeps these cases exercising argument handling rather than the gate.
        """
        (tmp / "layout").mkdir(parents=True, exist_ok=True)
        script = tmp / "layout" / "run_checks.sh"
        script.write_text(self.script)
        for name in ("lvs_reference.py", "toolchain.json"):
            (tmp / "layout" / name).write_text(
                (self.SCRIPT_PATH.parent / name).read_text()
            )
        bindir = tmp / "bin"
        bindir.mkdir(exist_ok=True)
        stub = bindir / "klt"
        stub.write_text(
            "#!/usr/bin/env bash\n"
            'if [ "$1" = "--version" ]; then echo "klt 0.0.0-stub"; fi\nexit 0\n'
        )
        stub.chmod(0o755)
        return script

    def _run(self, tmp: Path, *args: str):
        script = self._sandbox(tmp)
        env = dict(os.environ, PATH=f"{tmp / 'bin'}:{os.environ['PATH']}")
        return subprocess.run(
            ["bash", str(script), *args],
            capture_output=True,
            text=True,
            env=env,
        )

    def test_regen_all_refuses_a_cell_argument(self):
        # A subset regeneration is exactly what produces the drift the flag
        # exists to repair, so `--regen-all <cell>` is an error, not a
        # convenience: it must never become a per-cell gate bypass.
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run(Path(tmp), "--regen-all", "bias_core")
        self.assertEqual(result.returncode, 2)
        self.assertIn("takes no cell argument", result.stdout + result.stderr)

    def test_check_env_still_works_alongside_the_new_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run(Path(tmp), "--check-env")
        self.assertEqual(result.returncode, 0)
        self.assertIn("klt 0.0.0-stub", result.stdout)

    def test_the_script_is_syntactically_valid(self):
        result = subprocess.run(
            ["bash", "-n", str(self.SCRIPT_PATH)], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class Poly2ContactEnclosureTest(unittest.TestCase):
    """``_poly2_landing_x1`` (#102). A Poly2 routing track that simply *ends* on
    its landing contact's centre covers only the contact's west half -- the
    two ``poly2.enclosing.contact.1`` violations ``por_comparator``'s committed
    stream carried while its committed report claimed clean."""

    def test_the_overhang_clears_the_drm_enclosure(self):
        overhang = bc._poly2_landing_x1(10.0) - 10.0
        self.assertGreaterEqual(
            overhang, bc.CONTACT_SIDE_UM / 2.0 + bc.POLY2_CONT_ENC_UM
        )

    def test_the_overhang_matches_the_track_s_own_margin(self):
        # A track end that overhangs by half a track width gives its contact the
        # same margin east that the track's width already gives it north/south,
        # so the landing looks like the rest of the track rather than a stub.
        overhang = bc._poly2_landing_x1(3.0) - 3.0
        self.assertGreaterEqual(overhang, bc.TRACK_W_UM / 2.0)

    def test_the_enclosure_constant_is_the_drm_rule_the_deck_checks(self):
        # klt's curated gf180mcu deck checks poly2.enclosing.contact.1 at
        # 70 dbu; this module is stdlib-only (no klt import), so the value is
        # transcribed and asserted against the DRM number it came from.
        self.assertAlmostEqual(bc.POLY2_CONT_ENC_UM, 0.07)


#: Every file that discusses ``temp_core``'s ``XCC``. Each one carried the
#: *reason it was not drawn* for as long as it was not drawn, and each now has
#: to point at the record that decided it -- otherwise the next reader inherits
#: a retracted justification instead of the decision that replaced it, which is
#: exactly what happened once already.
XCC_EXPLAINERS = (
    Path("README.md"),
    Path("layout/README.md"),
    Path("layout/build_cells.py"),
    Path("layout/lvs_reference.py"),
)

#: Wording that would still tell a reader ``XCC`` is not drawn -- every shape
#: these four files actually used for it. Searched case-insensitively over
#: whitespace-normalized text; the record itself is exempt, because its Context
#: is *about* the period when this was true. Sentence-scoped (``[^.]``) and
#: kept close to the name on purpose: ``bias_core`` has a cap called ``XCC``
#: too, and its own history mentions devices that "were not drawn".
XCC_UNDRAWN_CLAIM = re.compile(
    r"XCC[^.]{0,60}?"
    r"(is not drawn|is still not drawn|stays out|is undrawn|not drawn in"
    r"|reserved floor area|which is not drawn)"
    r"|(undrawn|not-drawn)[^.]{0,40}?XCC"
    r"|(one device|the one device)[^.]{0,40}?(stays out|is still excluded)"
    r"|(still )?does not draw[^.]{0,40}?XCC",
    re.IGNORECASE,
)

#: Every reference to the tool gap DR-028 retracts. klayout-tools#314 is closed
#: and the ``gf180mcu`` deck's ``CapacitorDevice`` now carries
#: ``top_plate_via`` / ``top_plate_via_metal``, so a *routed* MiM plate does
#: reach the connectivity graph. Citing it without saying so leaves the reader
#: with the retracted justification.
PLATE_GAP_REFERENCE = re.compile(r"klayout-tools#314|klayout-tools/issues/314")

#: Words that mark a citation of it as historical rather than current.
PLATE_GAP_CLOSED = re.compile(r"closed|fixed|no longer", re.IGNORECASE)

#: How much normalized text around a citation counts as "the same breath".
PLATE_GAP_WINDOW = 400


class UndrawnCapDecisionTest(unittest.TestCase):
    """DR-028 decided ``temp_core``'s ``XCC`` is drawn; #259 drew it.

    The layout state is asserted by ``TempCoreTest``'s own cap coverage and by
    ``test_postlayout.py``'s no-undrawn-capacitor tests. What is asserted *here*
    is the thing that actually rotted last time: the recorded justification. The
    reasons for leaving ``XCC`` out sat in four files as settled fact for weeks
    after the tool fixed one of them (klayout-tools#314), which is how a scope
    deferral came to read like a permanent deck limit. Now that the decision is
    executed, the same four files are pinned the other way -- none of them may
    still tell a reader the cap is undrawn, and each must point at the record
    -- so the next such reversal is a test failure rather than an archaeology
    exercise.
    """

    RECORD = Path("spec/decision-records/DR-028-temp-core-xcc-draw-it.md")

    def record_text(self):
        return (REPO_ROOT / self.RECORD).read_text()

    def test_the_record_exists_and_names_what_it_decides(self):
        text = self.record_text()
        for token in ("XCC", "temp_core", "klayout-tools#314", "## Decision"):
            self.assertIn(token, text, f"DR-028 does not mention {token!r}")

    def test_the_record_states_the_decision_is_in_effect(self):
        # #259 executed it. A record still reading "Accepted -- sequenced
        # behind ..." would send a reader looking for work that is done.
        status = [
            line for line in self.record_text().splitlines()
            if line.startswith("- **Status**:")
        ]
        self.assertEqual(len(status), 1, "DR-028 has no single Status line")
        self.assertRegex(status[0], r"(?i)in effect|implemented|executed|done")
        self.assertIn("#259", self.record_text())

    def test_no_explainer_still_says_the_cap_is_undrawn(self):
        # The stale-assertion failure mode this whole class exists for, in the
        # other direction: prose that outlives the geometry it describes.
        for path in XCC_EXPLAINERS:
            with self.subTest(path=str(path)):
                text = re.sub(r"\s+", " ", (REPO_ROOT / path).read_text())
                match = XCC_UNDRAWN_CLAIM.search(text)
                self.assertIsNone(
                    match,
                    f"{path} still describes XCC as undrawn: "
                    f"{match.group(0) if match else ''!r}",
                )

    def test_the_record_follows_the_decision_record_template(self):
        text = self.record_text()
        for heading in (
            "- **Status**:",
            "- **Date**:",
            "- **Decided by**:",
            "## Context",
            "## Decision",
            "## Alternatives considered",
            "## Consequences",
        ):
            self.assertIn(heading, text, f"DR-028 is missing {heading!r}")

    def test_every_explainer_cites_the_record(self):
        for path in XCC_EXPLAINERS:
            with self.subTest(path=str(path)):
                text = (REPO_ROOT / path).read_text()
                self.assertIn("XCC", text, "expected this file to discuss XCC")
                self.assertIn(
                    "DR-028",
                    text,
                    f"{path} discusses XCC without citing DR-028, the record "
                    "that decided it is drawn",
                )

    def test_every_citation_of_the_plate_gap_says_it_is_closed(self):
        # Not a spell-check. klayout-tools#314 -- "a MiM plate can never be put
        # on a schematic net" -- is the sentence that made this omission look
        # permanent, and it is now false at the tool. A citation that does not
        # carry its closure in the same breath restores exactly the misreading
        # DR-028 was written to end, which is how it survived here for weeks.
        for path in (*XCC_EXPLAINERS, self.RECORD):
            text = re.sub(r"\s+", " ", (REPO_ROOT / path).read_text())
            for match in PLATE_GAP_REFERENCE.finditer(text):
                start = max(0, match.start() - PLATE_GAP_WINDOW)
                window = text[start:match.end() + PLATE_GAP_WINDOW]
                with self.subTest(path=str(path), at=match.start()):
                    self.assertRegex(
                        window,
                        PLATE_GAP_CLOSED,
                        f"{path}: klayout-tools#314 cited without noting it is "
                        f"closed/fixed: {window!r}",
                    )


if __name__ == "__main__":
    unittest.main()
