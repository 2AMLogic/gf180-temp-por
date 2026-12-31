#!/usr/bin/env python3
"""Unit tests for design/netlist.py's pure-Python invariant helpers.

    python3 -m unittest discover -s layout/tests -v

No PDK, no xschem, no klt: ``design/netlist.py --check`` is the sole pinout
gate behind spec/target-spec.md#pinout, yet none of the pure functions it
runs (``normalize``, ``symbol_pins``, ``schematic_ports``, ``subckt_ports``,
``instance_lines``, ``check_invariants``) had headless coverage -- the only
exercise was a full export needing ``klt`` and the PDK. These tests pin them
against the committed ``design/`` sources (the same files ``--check``
regenerates) and against synthetic netlists for the cases the committed
decks do not contain: sub-circuit ``.subckt`` decoys, ``+`` continuations on
``X`` cards, ``key=value`` instance parameters, and a missing
``.subckt temp_por_top``.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = LAYOUT_DIR.parent
DESIGN_DIR = REPO_ROOT / "design"
NETLIST_DIR = DESIGN_DIR / "netlist"

sys.path.insert(0, str(DESIGN_DIR))

import netlist  # noqa: E402  (inserts sim/ and layout/ on sys.path itself)

SUB_CELLS = ["bias_core", "por_comparator", "por_monitor_enable", "por_output_chain", "temp_core"]


def committed_netlists() -> dict[str, str]:
    return {p.stem: p.read_text() for p in sorted(NETLIST_DIR.glob("*.spice"))}


def reset_top_deck(*instances: str) -> str:
    return "\n".join((".subckt por_top VDD VSS RESETn", *instances, ".ends")) + "\n"


def top_deck(instance: str) -> str:
    return (
        ".subckt temp_por_top VDD VSS PTAT CTAT RESETn\n"
        f"{instance}\n"
        ".ends\n"
    )


BIAS_DECK = ".subckt bias_core VDD VSS IBIAS VREF BIAS_OK\nRM1 VDD IBIAS 1k\n.ends\n"

PARAM_BIAS_DECK = (
    ".subckt bias_core VDD VSS IBIAS VREF BIAS_OK m=1\nRM1 VDD IBIAS 1k\n.ends\n"
)


class NormalizeTest(unittest.TestCase):
    def test_rewrites_repo_root_and_strips_trailing_whitespace(self):
        text = f"{netlist.REPO_ROOT}{os.sep}design{os.sep}a.spice  \nline two\t\n\n"
        self.assertEqual(netlist.normalize(text), "design/a.spice\nline two\n")


class SymbolAndSchematicTest(unittest.TestCase):
    def test_top_symbol_pins_are_the_ratified_pinout(self):
        self.assertEqual(
            netlist.symbol_pins(netlist.TOP_CELL), netlist.RATIFIED_TOP_PORTS
        )

    def test_reset_top_symbol_pins_are_the_three_pad_variant(self):
        self.assertEqual(
            netlist.symbol_pins(netlist.RESET_TOP_CELL), ["VDD", "VSS", "RESETn"]
        )

    def test_cells_lists_both_tops_first(self):
        self.assertEqual(netlist.cells(), ["temp_por_top", "por_top", *SUB_CELLS])

    def test_symbol_pins_match_schematic_ports_for_every_cell(self):
        for cell in netlist.cells():
            pins = netlist.symbol_pins(cell)
            self.assertIsNotNone(pins, cell)
            self.assertEqual(pins, netlist.schematic_ports(cell), cell)

    def test_symbol_pins_none_without_a_symbol(self):
        self.assertIsNone(netlist.symbol_pins("no_such_cell"))


class SubcktPortsTest(unittest.TestCase):
    def test_committed_decks_match_their_symbols(self):
        for cell, text in committed_netlists().items():
            self.assertEqual(
                netlist.subckt_ports(text, cell), netlist.symbol_pins(cell), cell
            )

    def test_picks_the_named_subckt_among_many(self):
        top = committed_netlists()[netlist.TOP_CELL]
        self.assertEqual(
            netlist.subckt_ports(top, "temp_core"),
            ["VDD", "VSS", "IBIAS", "EN", "PTAT", "CTAT"],
        )

    def test_missing_subckt_raises_export_error(self):
        with self.assertRaises(netlist.ExportError):
            netlist.subckt_ports(".subckt other a b\n.ends\n", "bias_core")

    def test_key_value_defaults_are_not_ports(self):
        self.assertEqual(
            netlist.subckt_ports(PARAM_BIAS_DECK, "bias_core"),
            ["VDD", "VSS", "IBIAS", "VREF", "BIAS_OK"],
        )

    def test_key_value_defaults_across_a_continuation_are_not_ports(self):
        deck = (
            ".subckt bias_core VDD VSS IBIAS\n"
            "+ VREF BIAS_OK m=1\n"
            ".ends\n"
        )
        self.assertEqual(
            netlist.subckt_ports(deck, "bias_core"),
            ["VDD", "VSS", "IBIAS", "VREF", "BIAS_OK"],
        )


class InstanceLinesTest(unittest.TestCase):
    def test_scoped_to_top_level_subckt_block(self):
        deck = (
            ".subckt temp_por_top VDD VSS PTAT CTAT RESETn\n"
            "xa1 n1 n2 bias_core\n"
            ".ends\n"
            ".subckt wrapper a b\n"
            "xhidden p1 p2 bias_core\n"
            ".ends\n"
        )
        self.assertEqual(
            netlist.instance_lines(deck, "bias_core"),
            [["xa1", "n1", "n2", "bias_core"]],
        )

    def test_plus_continuations_are_joined(self):
        deck = (
            ".subckt temp_por_top VDD VSS PTAT CTAT RESETn\n"
            "xwrap n1\n"
            "+ n2 bias_core\n"
            ".ends\n"
        )
        self.assertEqual(
            netlist.instance_lines(deck, "bias_core"),
            [["xwrap", "n1", "n2", "bias_core"]],
        )

    def test_key_value_parameters_are_stripped(self):
        deck = (
            ".subckt temp_por_top VDD VSS PTAT CTAT RESETn\n"
            "xpar n1 n2 bias_core m=1\n"
            "xpre n1 m=2 n2 bias_core\n"
            ".ends\n"
        )
        self.assertEqual(
            netlist.instance_lines(deck, "bias_core"),
            [["xpar", "n1", "n2", "bias_core"],
             ["xpre", "n1", "n2", "bias_core"]],
        )

    def test_missing_top_subckt_raises_export_error(self):
        with self.assertRaises(netlist.ExportError):
            netlist.instance_lines("* no top block\nx1 a b bias_core\n", "bias_core")

    def test_committed_top_deck_finds_each_sub_cell(self):
        committed = committed_netlists()
        for cell in SUB_CELLS:
            owner = netlist.RESET_TOP_CELL if cell == netlist.RESET_ONLY_ENABLE else netlist.TOP_CELL
            rows = netlist.instance_lines(committed[owner], cell, owner)
            self.assertTrue(rows, cell)
            width = len(netlist.subckt_ports(committed[cell], cell))
            for row in rows:
                self.assertEqual(row[-1], cell)
                self.assertEqual(len(row) - 2, width, row)


class CheckInvariantsTest(unittest.TestCase):
    def test_committed_decks_pass(self):
        self.assertEqual(netlist.check_invariants(committed_netlists()), [])

    def test_parameterized_instance_still_counts_its_nets(self):
        netlists = {
            netlist.TOP_CELL: top_deck(
                "xbias VDD VSS IBIAS VREF BIAS_OK bias_core m=2"
            ),
            "bias_core": BIAS_DECK,
        }
        self.assertEqual(netlist.check_invariants(netlists), [])

    def test_parameterized_header_with_a_bare_instance_passes(self):
        netlists = {
            netlist.TOP_CELL: top_deck("xbias VDD VSS IBIAS VREF BIAS_OK bias_core"),
            "bias_core": PARAM_BIAS_DECK,
        }
        self.assertEqual(netlist.check_invariants(netlists), [])

    def test_parameterized_header_with_an_overriding_instance_passes(self):
        netlists = {
            netlist.TOP_CELL: top_deck(
                "xbias VDD VSS IBIAS VREF BIAS_OK bias_core m=2"
            ),
            "bias_core": PARAM_BIAS_DECK,
        }
        self.assertEqual(netlist.check_invariants(netlists), [])

    def test_parameterized_header_still_reports_net_count_drift(self):
        netlists = {
            netlist.TOP_CELL: top_deck("xbias VDD VSS IBIAS VREF bias_core m=1"),
            "bias_core": PARAM_BIAS_DECK,
        }
        failures = "\n".join(netlist.check_invariants(netlists))
        self.assertIn("connects 4 nets", failures)
        self.assertIn("5 ports", failures)

    def test_parameterized_header_still_reports_port_order_drift(self):
        netlists = {
            netlist.TOP_CELL: top_deck("xbias VDD VSS IBIAS VREF BIAS_OK bias_core"),
            "bias_core": (
                ".subckt bias_core VDD VSS IBIAS BIAS_OK VREF m=1\n"
                "RM1 VDD IBIAS 1k\n"
                ".ends\n"
            ),
        }
        failures = "\n".join(netlist.check_invariants(netlists))
        self.assertIn("symbol pin order does not match the exported .subckt", failures)
        self.assertIn(".subckt:    ['VDD', 'VSS', 'IBIAS', 'BIAS_OK', 'VREF']", failures)

    def test_instance_inside_a_sub_circuit_subckt_does_not_count(self):
        netlists = {
            netlist.TOP_CELL: (
                ".subckt temp_por_top VDD VSS PTAT CTAT RESETn\n"
                "RM1 VDD PTAT 1k\n"
                ".ends\n"
                ".subckt wrapper a b\n"
                "x1 p1 p2 p3 p4 p5 bias_core\n"
                ".ends\n"
            ),
            "bias_core": BIAS_DECK,
        }
        failures = "\n".join(netlist.check_invariants(netlists))
        self.assertIn("bias_core: not instantiated in temp_por_top", failures)

    def test_net_count_mismatch_is_reported(self):
        netlists = {
            netlist.TOP_CELL: top_deck("xbias VDD VSS IBIAS VREF bias_core"),
            "bias_core": BIAS_DECK,
        }
        failures = "\n".join(netlist.check_invariants(netlists))
        self.assertIn("connects 4 nets", failures)
        self.assertIn("5 ports", failures)

    def test_top_pinout_drift_is_reported(self):
        netlists = {
            netlist.TOP_CELL: (
                ".subckt temp_por_top VDD VSS PTAT CTAT\n"
                "xbias VDD VSS IBIAS VREF BIAS_OK bias_core\n"
                ".ends\n"
            ),
            "bias_core": BIAS_DECK,
        }
        failures = "\n".join(netlist.check_invariants(netlists))
        self.assertIn("drifted from the ratified interface", failures)


class ResetTopInvariantsTest(unittest.TestCase):
    """por_top (DR-038), checked on the committed netlists with one edit each."""

    ROWS = {
        "bias_core": "xbias VDD VSS IBIAS VREF BIAS_OK bias_core",
        "por_comparator": "xcmp VDD VSS IBIAS VREF CMP_EN POR_RAW por_comparator",
        "por_monitor_enable": "xen VDD VSS BIAS_OK RESETn CMP_EN por_monitor_enable",
        "por_output_chain": "xpor VDD VSS IBIAS POR_RAW RESETn por_output_chain",
    }

    def failures(self, deck: str) -> list[str]:
        return netlist.check_invariants({**committed_netlists(), "por_top": deck})

    def test_the_synthetic_deck_passes_unedited(self):
        self.assertEqual(self.failures(reset_top_deck(*self.ROWS.values())), [])

    def test_the_sub_circuits_are_the_ones_temp_por_top_carries(self):
        committed = committed_netlists()
        self.assertNotIn(".subckt por_monitor_enable ", committed["temp_por_top"])
        for cell in ("bias_core", "por_comparator", "por_output_chain"):
            self.assertEqual(
                netlist._subckt_body(committed["por_top"], cell),
                netlist._subckt_body(committed["temp_por_top"], cell),
                cell,
            )

    def test_external_subcircuit_in_the_reset_top_is_reported(self):
        deck = reset_top_deck(*self.ROWS.values(), "xload IBIAS VSS external_load")
        self.assertIn("external_load: instantiated in por_top, which must not contain it",
                      self.failures(deck))

    def test_primitive_device_in_the_wrapper_is_reported(self):
        deck = reset_top_deck(*self.ROWS.values(), "Rload RESETn VSS 1k")
        self.assertEqual(self.failures(deck), ["por_top: unexpected primitive device Rload"])

    def test_primitive_outside_the_wrapper_is_allowed(self):
        deck = reset_top_deck(*self.ROWS.values()) + "\n.subckt load a b\nRload a b 1k\n.ends\n"
        self.assertEqual(self.failures(deck), [])

    def test_each_missing_cell_is_reported(self):
        for cell in self.ROWS:
            rows = [row for name, row in self.ROWS.items() if name != cell]
            self.assertEqual(
                self.failures(reset_top_deck(*rows)), [f"{cell}: not instantiated in por_top"]
            )

    def test_temp_core_in_the_reset_top_is_reported(self):
        deck = reset_top_deck(
            *self.ROWS.values(), "xtemp VDD VSS IBIAS RESETn PTAT CTAT temp_core"
        )
        self.assertEqual(
            self.failures(deck),
            ["temp_core: instantiated in por_top, which must not contain it"],
        )

    def test_a_second_copy_of_a_cell_is_reported(self):
        deck = reset_top_deck(
            *self.ROWS.values(), "xpor2 VDD VSS IBIAS POR_RAW NC por_output_chain"
        )
        self.assertEqual(
            self.failures(deck),
            ["por_output_chain: instantiated 2 times in por_top, expected 1"],
        )

    def test_net_count_mismatch_is_reported(self):
        rows = {**self.ROWS, "bias_core": "xbias VDD VSS IBIAS VREF bias_core"}
        failures = "\n".join(self.failures(reset_top_deck(*rows.values())))
        self.assertIn("por_top: instance xbias of bias_core connects 4 nets", failures)

    def test_a_reset_top_cannot_stand_in_for_temp_por_top(self):
        """A cell only por_top instances still fails the temp_por_top check."""
        committed = committed_netlists()
        committed["temp_por_top"] = top_deck(self.ROWS["bias_core"])
        failures = netlist.check_invariants(committed)
        for cell in ("por_comparator", "por_output_chain", "temp_core"):
            self.assertIn(f"{cell}: not instantiated in temp_por_top", failures)

    def test_pinout_drift_is_reported(self):
        deck = reset_top_deck(*self.ROWS.values()).replace("VSS RESETn", "VSS PTAT RESETn", 1)
        failures = "\n".join(self.failures(deck))
        self.assertIn("por_top: top-level pinout drifted from the ratified interface", failures)


if __name__ == "__main__":
    unittest.main()
