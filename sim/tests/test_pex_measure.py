#!/usr/bin/env python3
"""Tests `sim/pex/measure.py`'s three SPICE/LVS joins (#643).

`measure.py` keeps no copy of the primitives `layout/` already owns: the
`.subckt` port list comes from `lvs_reference.subckt_ports` (which joins `+`
continuations), every join against a `klt lvs` net correspondence goes
through `postlayout.correspondence_key` on both sides, and the bipolar
rewrite takes the substrate net and the emitter area from `lvs_reference`
instead of a hardcoded `vsubs` / `AE=100P`.

The cases that pin the fix:

- a `.subckt` header wrapped onto `+` lines, in the schematic and in the
  extracted netlist, keeps every pin -- splitting the first physical line
  alone drops the wrapped ones;
- a correspondence whose reference names keep the assembly's `.` (klt 0.2.0's
  spelling; the pinned klt writes `_`) still resolves every body tie.

They run on the committed schematic netlists and golden references, with a
`subprocess.run` stand-in for `klt lvs`: no PDK, no ngspice, no klt.

    python3 -m unittest discover -s sim/tests -v
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "sim" / "pex"))
sys.path.insert(0, str(REPO / "layout"))

import lvs_reference  # noqa: E402
import measure  # noqa: E402
import postlayout  # noqa: E402

TOP = "temp_por_top"
TEMP_CORE = "temp_core"
OUTPUT_CHAIN = "por_output_chain"
#: the tail the deck writes after `AE=` on a 10 um x 10 um emitter
#: (layout/reports/temp_core/extracted.spice)
BJT_TAIL = "PE=40U AB=144P PB=48U AC=144P PC=48U NE=1"

#: `klt lvs`'s net_correspondence for temp_core: the pins plus one net per
#: body tie of `postlayout.body_ties("temp_core")` other than the substrate
#: (NW1 -> VDD, NW2 -> NT, NWQ -> VSS). Entry shape as committed in
#: layout/reports/temp_core/lvs.json.
TEMP_CORE_LVS = [
    {"layout": "VDD", "reference": "VDD", "pin": True},
    {"layout": "VSS", "reference": "VSS", "pin": True},
    {"layout": "NT", "reference": "NT", "pin": True},
    {"layout": "\\$29", "reference": "NW1", "pin": False},
    {"layout": "\\$28", "reference": "NW2", "pin": False},
    {"layout": "NC", "reference": "NWQ", "pin": False},
]

#: temp_por_top is an assembly, so its tie nets carry the instance path
#: (`xbias.NW1`): every `postlayout.body_ties("temp_por_top")` key except the
#: substrate, with the layout net it resolves to. `xtemp.NT` is `xtemp.NW2`'s
#: target.
TOP_TIE_NETS = {
    "xbias.NW1": "\\$41",
    "xbias.NWQ": "\\$46",
    "xcmp.NW1": "\\$42",
    "xcmp.NW2": "\\$50",
    "xpor.NW1": "\\$44",
    "xtemp.NW1": "\\$97",
    "xtemp.NW2": "\\$96",
    "xtemp.NWQ": "\\$45",
    "xtemp.NT": "NT",
}

#: the ties of temp_por_top in the order `patch_extracted` emits them
#: (sorted by reference net), for any spelling of the correspondence
TOP_TIE_LINES = [
    "Vtie_0 \\$41 VDD 0",
    "Vtie_1 \\$46 VSS 0",
    "Vtie_2 \\$42 VDD 0",
    "Vtie_3 \\$50 VDD 0",
    "Vtie_4 \\$44 VDD 0",
    "Vtie_5 \\$97 VDD 0",
    "Vtie_6 \\$96 NT 0",
    "Vtie_7 \\$45 VSS 0",
]


def bjt(name: str, base: str = "VSS", ae: str = "100P") -> str:
    """A `Q` card as the deck writes it -- `collector base emitter`, the
    generic `bjt` class -- with its base on `base` and its emitter on a net
    of its own."""
    return f"{name} VSS {base} E{name} bjt AE={ae} {BJT_TAIL}"


def netlist(cell: str, header: str, *cards: str) -> str:
    """A `klt pex` netlist for `cell`: `header` (possibly wrapped onto `+`
    lines), one `* device instance` comment per card, then `.ENDS`. The
    comments and blank lines are what must pass through verbatim."""
    lines = ["* extracted by klt pex --deck gf180mcu", "", f"* cell {cell}", header]
    for n, card in enumerate(cards):
        lines += [f"* device instance ${n} r0 *1 {n},81 bjt", card]
    lines += ["", f".ENDS {cell}", ""]
    return "\n".join(lines)


def top_lvs(dotted: bool = False, without: tuple[str, ...] = ()) -> list[dict]:
    """temp_por_top's correspondence, minus the `without` reference nets.

    `dotted` spells each reference the way klt 0.2.0 reported it, hierarchy
    separator intact (`XBIAS.NW1`); otherwise the pinned spelling (`XBIAS_NW1`).
    """
    refs = [
        {"layout": "VDD", "reference": "VDD", "pin": True},
        {"layout": "VSS", "reference": "VSS", "pin": True},
    ]
    for ref, net in TOP_TIE_NETS.items():
        if ref in without:
            continue
        spelled = ref.upper()
        if not dotted:
            spelled = spelled.replace(".", "_")
        refs.append({"layout": net, "reference": spelled, "pin": False})
    return refs


def klt_lvs(correspondence: list[dict], status: str = "match") -> mock.Mock:
    """A `subprocess.run` stand-in whose `klt lvs` prints this document."""
    doc = {"status": status, "net_correspondence": correspondence}
    return mock.Mock(
        return_value=subprocess.CompletedProcess(
            [], 0, stdout=json.dumps(doc), stderr=""
        )
    )


def dies(test: unittest.TestCase, fn, *args, **kwargs) -> str:
    """`fn` must `die()`: exit status 2, its message on stderr (which `klt
    pex` reports). Returns that message."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err), test.assertRaises(SystemExit) as cm:
        fn(*args, **kwargs)
    test.assertEqual(cm.exception.code, 2)
    return err.getvalue()


class SchematicPins(unittest.TestCase):
    def test_committed_cells_in_schematic_order(self):
        """The pin lists `sim/pex/run_pex.sh` declares to `klt pex`."""
        for cell, pins in (
            (TOP, ["VDD", "VSS", "PTAT", "CTAT", "RESETn"]),
            (TEMP_CORE, ["VDD", "VSS", "IBIAS", "EN", "PTAT", "CTAT"]),
            (OUTPUT_CHAIN, ["VDD", "VSS", "IBIAS", "POR_RAW", "RESETn"]),
        ):
            with self.subTest(cell=cell):
                self.assertEqual(measure.schematic_pins(cell), pins)

    def test_keeps_pins_wrapped_onto_continuation_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            netlists = Path(tmp) / "design" / "netlist"
            netlists.mkdir(parents=True)
            # another subcircuit first: the port list is read by name
            (netlists / f"{TOP}.spice").write_text(
                "* generated\n"
                ".subckt bias_core VDD VSS IBIAS\n"
                ".ends\n"
                f".subckt {TOP} VDD VSS\n"
                "+ PTAT CTAT\n"
                "+ RESETn\n"
                ".ends\n"
            )
            with mock.patch.object(measure, "REPO", Path(tmp)):
                self.assertEqual(
                    measure.schematic_pins(TOP),
                    ["VDD", "VSS", "PTAT", "CTAT", "RESETn"],
                )

    def test_dies_without_the_subcircuit(self):
        with tempfile.TemporaryDirectory() as tmp:
            netlists = Path(tmp) / "design" / "netlist"
            netlists.mkdir(parents=True)
            (netlists / f"{TOP}.spice").write_text(".subckt other A B\n.ends\n")
            with mock.patch.object(measure, "REPO", Path(tmp)):
                msg = dies(self, measure.schematic_pins, TOP)
        self.assertIn(f"no `.subckt {TOP}` in design/netlist/{TOP}.spice", msg)


class LvsCorrespondence(unittest.TestCase):
    def test_keys_are_the_compare_spelling_of_the_reference(self):
        correspondence = [
            {"layout": "VDD", "reference": "VDD", "pin": True},
            {"layout": "VSS", "reference": "VSS", "pin": True},
            {"layout": "\\$41", "reference": "XBIAS.NW1", "pin": False},
            {"layout": "VSS", "reference": "XBIAS.NWQ", "pin": False},
            {"layout": "\\$8", "reference": "RESETn", "pin": False},
        ]
        with mock.patch.object(subprocess, "run", klt_lvs(correspondence)):
            corr = measure.lvs_correspondence("klt", TOP)
        self.assertEqual(corr, {"VDD": "VDD", "VSS": "VSS",
                                "XBIAS_NW1": "\\$41", "XBIAS_NWQ": "VSS",
                                "RESETN": "\\$8"})
        for entry in correspondence:
            self.assertIn(postlayout.correspondence_key(entry["reference"]), corr)

    def test_runs_klt_lvs_on_the_cell_request(self):
        proc = klt_lvs(TEMP_CORE_LVS)
        with mock.patch.object(subprocess, "run", proc):
            measure.lvs_correspondence("klt", TEMP_CORE)
        request = measure.REPO / "layout" / "cells" / f"{TEMP_CORE}.lvs.json"
        proc.assert_called_once_with(["klt", "lvs", str(request), "--format", "json"],
                                     capture_output=True, text=True)

    def test_dies_unless_the_compare_matches(self):
        proc = klt_lvs(TEMP_CORE_LVS, status="mismatch")
        with mock.patch.object(subprocess, "run", proc):
            msg = dies(self, measure.lvs_correspondence, "klt", TEMP_CORE)
        self.assertIn("klt lvs status 'mismatch', expected match", msg)

    def test_dies_on_a_non_json_report(self):
        proc = mock.Mock(return_value=subprocess.CompletedProcess(
            [], 1, stdout="", stderr="klt: no deck"))
        with mock.patch.object(subprocess, "run", proc):
            msg = dies(self, measure.lvs_correspondence, "klt", TEMP_CORE)
        self.assertIn("klt lvs gave no JSON: klt: no deck", msg)


class PatchExtracted(unittest.TestCase):
    HEADER = ".SUBCKT temp_core CTAT EN IBIAS PTAT VDD VSS"
    TOP_HEADER = ".SUBCKT temp_por_top CTAT PTAT VDD VSS RESETn"

    def patched(self, text: str, cell: str, lvs: list[dict]) -> tuple[str, list[str]]:
        with mock.patch.object(subprocess, "run", klt_lvs(lvs)):
            return measure.patch_extracted(text, "klt", cell)

    def refused(self, needle: str, text: str, cell: str, lvs: list[dict]) -> None:
        """`patch_extracted` exits 2 with a message naming `needle`."""
        with mock.patch.object(subprocess, "run", klt_lvs(lvs)):
            msg = dies(self, measure.patch_extracted, text, "klt", cell)
        self.assertIn(needle, msg)

    @staticmethod
    def tie_lines(out: str) -> list[str]:
        return [line for line in out.splitlines() if line.startswith("Vtie_")]

    def test_rewrites_header_bipolars_and_ties(self):
        out, report = self.patched(
            netlist(TEMP_CORE, self.HEADER, bjt("Q$56", "NC"), bjt("Q$57")),
            TEMP_CORE, TEMP_CORE_LVS,
        )
        lines = out.splitlines()
        self.assertEqual(lines[3], ".SUBCKT temp_core VDD VSS IBIAS EN PTAT CTAT")
        self.assertIn("XQ$56 VSS NC EQ$56 pnp_10p00x10p00 m=1", lines)
        self.assertIn("XQ$57 VSS VSS EQ$57 pnp_10p00x10p00 m=1", lines)
        self.assertFalse([line for line in lines if line.startswith("Q")])
        # every card, comment and blank line passes through untouched
        self.assertEqual(lines[:3], ["* extracted by klt pex --deck gf180mcu", "",
                                     "* cell temp_core"])
        self.assertEqual(lines[4], "* device instance $0 r0 *1 0,81 bjt")
        self.assertEqual(lines[-1], ".ENDS temp_core")
        self.assertTrue(out.endswith("\n"))
        # the ties go right before .ENDS: NW1 -> VDD, NW2 -> NT, NWQ -> VSS
        self.assertEqual(self.tie_lines(out),
                         ["Vtie_0 \\$29 VDD 0", "Vtie_1 \\$28 NT 0",
                          "Vtie_2 NC VSS 0"])
        self.assertEqual(lines[lines.index(".ENDS temp_core") - 1], "Vtie_2 NC VSS 0")
        self.assertEqual(report, [
            "NW1: \\$29 -> VDD (VDD)",
            "NW2: \\$28 -> NT (NT)",
            "NWQ: NC -> VSS (VSS)",
            "2 bipolar cards -> pnp_10p00x10p00",
        ])

    def test_leaves_the_substrate_to_the_deck(self):
        """`vsubs` is in `body_ties()` but is never tied here: the deck's own
        `--substrate-tie-ohms` resolves it (sim/pex/run_pex.sh)."""
        out, report = self.patched(
            netlist(TEMP_CORE, self.HEADER, bjt("Q$56")), TEMP_CORE, TEMP_CORE_LVS
        )
        ties = postlayout.body_ties(TEMP_CORE)
        self.assertIn(lvs_reference.SUBSTRATE_NET, ties)
        self.assertEqual(len(self.tie_lines(out)), len(ties) - 1)
        for line in self.tie_lines(out) + report:
            self.assertNotIn(lvs_reference.SUBSTRATE_NET, line.lower())

    def test_joins_a_header_wrapped_onto_continuation_lines(self):
        out, _report = self.patched(
            netlist(TEMP_CORE, ".SUBCKT temp_core CTAT EN IBIAS PTAT\n+ VDD VSS",
                    bjt("Q$56")),
            TEMP_CORE, TEMP_CORE_LVS,
        )
        self.assertEqual(out.splitlines()[3],
                         ".SUBCKT temp_core VDD VSS IBIAS EN PTAT CTAT")
        self.assertIn("Vtie_0 \\$29 VDD 0", out.splitlines())

    def test_joins_a_bipolar_card_wrapped_onto_continuation_lines(self):
        out, _report = self.patched(
            netlist(TEMP_CORE, self.HEADER,
                    f"Q$56 VSS NC EQ$56 bjt\n+ AE=100P {BJT_TAIL}"),
            TEMP_CORE, TEMP_CORE_LVS,
        )
        self.assertIn("XQ$56 VSS NC EQ$56 pnp_10p00x10p00 m=1", out.splitlines())

    def test_refuses_a_pin_set_other_than_the_schematic_one(self):
        text = netlist(TEMP_CORE, self.HEADER + " EXTRA", bjt("Q$56"))
        self.refused("extracted pin set ['CTAT', 'EN', 'IBIAS', 'PTAT', 'VDD', 'VSS', "
                     "'EXTRA'] != schematic", text, TEMP_CORE, TEMP_CORE_LVS)

    def test_refuses_an_emitter_area_other_than_the_schematic_models(self):
        text = netlist(TEMP_CORE, self.HEADER, bjt("Q$56", ae="25P"))
        self.refused("unexpected bipolar card (need `bjt` with AE=100P)",
                     text, TEMP_CORE, TEMP_CORE_LVS)

    def test_refuses_a_bipolar_the_schematic_does_not_have(self):
        text = netlist(OUTPUT_CHAIN,
                       ".SUBCKT por_output_chain IBIAS POR_RAW RESETn VDD VSS",
                       bjt("Q$1"))
        lvs = [{"layout": "VDD", "reference": "VDD", "pin": True},
               {"layout": "VSS", "reference": "VSS", "pin": True},
               {"layout": "\\$19", "reference": "NW1", "pin": False}]
        self.refused("extracted but the schematic has none",
                     text, OUTPUT_CHAIN, lvs)

    def test_refuses_a_base_on_an_untied_net(self):
        text = netlist(TEMP_CORE, self.HEADER, bjt("Q$56", "NA"))
        self.refused("bipolar base NA is neither a tied well nor on the VSS net",
                     text, TEMP_CORE, TEMP_CORE_LVS)

    def test_resolves_dotted_reference_names_on_both_sides(self):
        """klt 0.2.0's spelling of an assembly's tie nets: `XBIAS.NW1`."""
        # the base sits on xbias.NWQ's layout net: tied, so the base check passes
        text = netlist(TOP, self.TOP_HEADER, bjt("Q$136", "\\$46"), bjt("Q$137"))
        out, report = self.patched(text, TOP, top_lvs(dotted=True))
        self.assertEqual(self.tie_lines(out), TOP_TIE_LINES)
        self.assertIn("XQ$136 VSS \\$46 EQ$136 pnp_10p00x10p00 m=1", out.splitlines())
        self.assertIn("xtemp.NW2: \\$96 -> xtemp.NT (NT)", report)

    def test_resolves_the_pinned_reference_spelling_too(self):
        text = netlist(TOP, self.TOP_HEADER, bjt("Q$136", "\\$46"))
        out, _report = self.patched(text, TOP, top_lvs())
        self.assertEqual(self.tie_lines(out), TOP_TIE_LINES)

    def test_reports_a_well_the_compare_merged_into_a_rail(self):
        """No net of its own for `xbias.NWQ` or `xcmp.NW1`: reported, not tied."""
        lvs = top_lvs(dotted=True, without=("xbias.NWQ", "xcmp.NW1"))
        out, report = self.patched(
            netlist(TOP, self.TOP_HEADER, bjt("Q$136")), TOP, lvs
        )
        # the survivors keep their order and are renumbered from Vtie_0
        self.assertEqual(self.tie_lines(out), [
            "Vtie_0 \\$41 VDD 0",
            "Vtie_1 \\$50 VDD 0",
            "Vtie_2 \\$44 VDD 0",
            "Vtie_3 \\$97 VDD 0",
            "Vtie_4 \\$96 NT 0",
            "Vtie_5 \\$45 VSS 0",
        ])
        self.assertIn("xbias.NWQ: no net of its own in the layout (merged into VSS)",
                      report)
        self.assertIn("xcmp.NW1: no net of its own in the layout (merged into VDD)",
                      report)

    def test_reports_a_merged_well_whose_target_is_a_net(self):
        """`xtemp.NW2` sits on `xtemp.NT`, not a rail: since #532 drew the
        taps the compare merges the well into it, and the merge (not the
        target being a rail) is what says the drawn layout ties the well."""
        lvs = top_lvs(dotted=True, without=("xtemp.NW2",))
        out, report = self.patched(netlist(TOP, self.TOP_HEADER, bjt("Q$136")), TOP, lvs)
        self.assertIn("xtemp.NW2: no net of its own in the layout (merged into xtemp.NT)",
                      report)
        self.assertNotIn("\\$96 NT 0", self.tie_lines(out))

    def test_refuses_a_merged_well_whose_target_is_not_a_layout_net(self):
        """Without its target in the correspondence the merge proves nothing."""
        lvs = top_lvs(dotted=True, without=("xtemp.NW2", "xtemp.NT"))
        self.refused("xtemp.NW2 has no layout net and target xtemp.NT is not a layout net",
                     netlist(TOP, self.TOP_HEADER, bjt("Q$136")), TOP, lvs)


class HarnessErrors(unittest.TestCase):
    """Which corner diagnostics end the run, and which are the deck's result.

    A stepped request reports a derived row whose `.meas` input never crossed
    as `derived_input_unavailable` (the input itself as `measurement`); on
    the fleet with klt 0.10.0 that is the shape of the known por-brownout
    non-re-assert corners, and it must reach klt pex as a null value on a
    completed leg, not abort it.
    """

    @staticmethod
    def corner(status: str, *diags: tuple[str, str]) -> dict:
        return {"corner_id": "tt/27C", "status": status,
                "diagnostics": [{"severity": "error", "code": c, "message": m} for c, m in diags]}

    def test_no_value_codes_are_results(self):
        for code in ("measurement", "derived_input_unavailable"):
            self.assertEqual(measure.harness_errors(self.corner("error", (code, "no value"))), [])

    def test_any_other_error_is_the_harness(self):
        errs = measure.harness_errors(
            self.corner("error", ("measurement", "no value"), ("ngspice_fatal", "exit 1")))
        self.assertEqual([d["code"] for d in errs], ["ngspice_fatal"])

    def test_non_error_severity_is_ignored(self):
        c = self.corner("pass")
        c["diagnostics"] = [{"severity": "info", "code": "dc_homotopy_recovery"}]
        self.assertEqual(measure.harness_errors(c), [])


class RunLegDiagnostics(unittest.TestCase):
    """`run_leg` passes a no-value corner through and dies on a harness one."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, True))
        req = self.tmp / "slug" / "req" / "T27C_V2.97"
        req.mkdir(parents=True)
        self.request = req / "request.json"
        self.req = {"corners": {"process": [{"name": "tt"}], "temperature_c": [27.0]}}
        self.request.write_text(json.dumps(self.req))

    def leg(self, corner: dict):
        doc = {"corner_count": 1, "corners": [corner]}
        proc = mock.Mock(returncode=0, stdout=json.dumps(doc), stderr="")
        with mock.patch.object(measure.subprocess, "run", return_value=proc):
            return measure.run_leg(self.tmp / "slug", self.tmp / "work", "x", None, "klt")

    def test_a_derived_row_without_an_input_value_is_passed_through(self):
        self.req.update(analysis_steps=[{"name": "s1", "measurements": [{"name": "treassert"}]}],
                        measurements=[{"name": "t_reassert_us"}])
        self.request.write_text(json.dumps(self.req))
        corner = {"corner_id": "tt/novdd/27C", "status": "error",
                  "measurements": [{"name": "s1.treassert", "value": None, "status": "error"},
                                   {"name": "t_reassert_us", "value": None, "status": "error"}],
                  "diagnostics": [{"severity": "error", "code": "measurement", "message": "no"},
                                  {"severity": "error", "code": "derived_input_unavailable",
                                   "message": "not graded"}]}
        corners = self.leg(corner)
        self.assertEqual(len(corners), 1)
        self.assertEqual(corners[0]["measurements"][1], {"name": "t_reassert_us", "value": None,
                                                          "status": "error"})

    def test_a_batch_submit_waits_for_fleet_capacity(self):
        self.req["measurements"] = [{"name": "v"}]
        self.request.write_text(json.dumps(self.req))
        corner = {"corner_id": "tt/novdd/27C", "status": "pass",
                  "measurements": [{"name": "v", "value": 1.0, "status": "pass"}]}
        proc = mock.Mock(returncode=0, stderr="", stdout=json.dumps(
            {"corner_count": 1, "corners": [corner],
             "environment": {"remote": {"job_id": "klt-sim-0"}}}))
        with mock.patch.object(measure.subprocess, "run", return_value=proc) as run:
            measure.run_leg(self.tmp / "slug", self.tmp / "work", "x", "batch", "klt")
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--backend") + 1], "batch")
        self.assertEqual(cmd[cmd.index("--wait-for-capacity") + 1], "600")


def fleet_doc(job: str = "klt-sim-1", compat: str = "match", client: str = "0.10.0",
              **runner_fields) -> dict:
    runner_fields.setdefault("runner_klt_version", client)
    return {"corner_count": 1,
            "corners": [{"corner_id": "tt/novdd/27C", "status": "pass",
                         "measurements": [{"name": "v", "value": 1.0, "status": "pass"}]}],
            "environment": {"remote": {"job_id": job, "runner_compatibility": compat,
                                       "client_klt_version": client, **runner_fields}}}


class ReportCache(unittest.TestCase):
    """A kept fleet report is reused only for the request it answers.

    The fleet can refuse a submit hours into a grid (`batch_no_capacity`); the
    requests that ran must not be paid for again on the next attempt.
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cache = self.tmp / "cache"
        self.cache.mkdir()
        req = self.tmp / "slug" / "req" / "T27C_V2.97"
        req.mkdir(parents=True)
        variant = self.tmp / "gf180mcuD"
        lib = Path("libs.tech/ngspice/sm141064.ngspice")
        self.model = variant / lib
        self.model.parent.mkdir(parents=True)
        self.model.write_text(".param vt=0.7\n")
        self.request = req / "request.json"
        self.req = {"models": {"pdk": variant.name, "lib": str(lib)},
                    "corners": {"process": [{"name": "tt"}], "temperature_c": [27.0]},
                    "measurements": [{"name": "v"}]}
        self.request.write_text(json.dumps(self.req))
        # the supply is a body literal, not a request field
        (req / "body.spice").write_text(".param vdd_val=2.97\n")
        patcher = mock.patch.dict(os.environ, {"PEX_REPORT_CACHE": str(self.cache),
                                               "GF180_PDK_PATH": str(variant)})
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def klt(*docs: dict) -> mock.Mock:
        """A `subprocess.run` stand-in: `klt --version`, then one `klt sim`
        answer per doc (a further submit raises StopIteration)."""
        answers = iter(docs)

        def run(cmd, **_):
            if "--version" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout="klt 0.10.0\n", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(next(answers)), stderr="")

        return mock.Mock(side_effect=run)

    def leg(self, klt: mock.Mock, work: str = "work", dut: str = "dut") -> list[dict]:
        with mock.patch.object(measure.subprocess, "run", klt):
            return measure.run_leg(self.tmp / "slug", self.tmp / work, dut, "batch", "klt")

    @staticmethod
    def submits(klt: mock.Mock) -> int:
        return sum("--backend" in c.args[0] for c in klt.call_args_list)

    def test_a_kept_report_is_reused_without_submitting(self):
        self.leg(self.klt(fleet_doc()))
        kept, = self.cache.glob("*.json")
        self.assertEqual(json.loads(kept.read_text()), fleet_doc())
        klt = self.klt()  # nothing left to submit
        corners = self.leg(klt, work="again")
        self.assertEqual(corners[0]["measurements"][0]["value"], 1.0)
        self.assertEqual(self.submits(klt), 0)
        self.assertTrue((self.tmp / "again" / "T27C_V2.97" / "report.json").exists())

    def split_report(self) -> dict:
        """The klt 0.10.0 sharded shape after finalize_batch_remote.

        The top level has job_ids and aggregate compatibility only; the
        actual identity, version and model comparison live in each member.
        """
        self.req["corners"]["process"] = [{"name": "tt"}, {"name": "ss"}]
        self.request.write_text(json.dumps(self.req))
        digest = hashlib.sha256(self.model.read_bytes()).hexdigest()
        doc = fleet_doc()
        first = doc["corners"][0]
        doc.update(corner_count=2, corners=[first, dict(first, corner_id="ss/novdd/27C")])
        jobs = [
            fleet_doc(job=f"shard-{i}", runner_models_lib_sha256=digest,
                      models_lib_comparison={"status": "match"})["environment"]["remote"]
            for i in range(2)
        ]
        doc["environment"]["remote"] = {
            "fleet": jobs, "job_ids": ["shard-0", "shard-1"], "runner_compatibility": "match",
        }
        return doc

    def test_split_report_works_with_and_without_cache(self):
        doc = self.split_report()
        with mock.patch.dict(os.environ, {"PEX_REPORT_CACHE": ""}):
            klt = self.klt(doc)
            rows = self.leg(klt)
            self.assertEqual(self.submits(klt), 1)
            self.assertEqual(len(rows), 2)
        self.assertEqual(self.leg(self.klt(doc)), rows)
        kept, = self.cache.glob("*.json")
        self.assertEqual(json.loads(kept.read_text()), doc)
        retry = self.klt()
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(self.leg(retry, work="again"), rows)
        self.assertEqual(self.submits(retry), 0)
        self.assertIn("shard-0, shard-1", stderr.getvalue())

    def test_bad_shard_identity_or_model_rejects_whole_report(self):
        good = self.split_report()
        for label, change in (
            ("missing job ID", {"job_id": None}),
            ("duplicate job ID", {"job_id": "shard-0"}),
            ("incorrect job ID", {"job_id": "other"}),
            ("runner mismatch", {"runner_compatibility": "mismatch"}),
            ("runner unknown", {"runner_compatibility": None}),
            ("model digest", {"runner_models_lib_sha256": "a" * 64}),
            ("model comparison", {"models_lib_comparison": {"status": "mismatch"}}),
        ):
            with self.subTest(label=label):
                bad = self.split_report()
                bad["environment"]["remote"]["fleet"][1].update(change)
                before = set(self.cache.iterdir())
                dies(self, self.leg, self.klt(bad), dut=label)
                self.assertEqual(set(self.cache.iterdir()), before)
                self.leg(self.klt(good), dut=label)
                kept, = set(self.cache.iterdir()) - before
                kept.write_text(json.dumps(bad))
                retry = self.klt(good)
                self.leg(retry, dut=label)
                self.assertEqual(self.submits(retry), 1)
                self.assertEqual(json.loads(kept.read_text()), good)

    def test_cache_checks_every_shards_exact_version(self):
        good = self.split_report()
        self.leg(self.klt(good))
        kept, = self.cache.glob("*.json")
        for field, version in (("client_klt_version", "0.10.1"),
                               ("runner_klt_version", "0.10.1"),
                               ("runner_klt_version", None)):
            with self.subTest(field=field, version=version):
                bad = self.split_report()
                bad["environment"]["remote"]["fleet"][1][field] = version
                kept.write_text(json.dumps(bad))
                retry = self.klt(good)
                self.leg(retry)
                self.assertEqual(self.submits(retry), 1)
                self.assertEqual(json.loads(kept.read_text()), good)

    def test_invalid_measurement_rows_fail_before_cache_and_on_replay(self):
        for field, invalid in (
            ("value", "1.0"), ("value", True), ("value", float("nan")),
            ("value", float("inf")), ("value", float("-inf")),
            ("value", 10 ** 400), ("status", "broken"),
        ):
            with self.subTest(field=field, invalid=invalid):
                label = f"{field}={invalid!r}"
                bad = fleet_doc()
                bad["corners"][0]["measurements"][0][field] = invalid
                before = set(self.cache.iterdir())
                msg = dies(self, self.leg, self.klt(bad), dut=label)
                self.assertIn(field, msg)
                self.assertEqual(set(self.cache.iterdir()), before)
                good = fleet_doc()
                self.leg(self.klt(good), dut=label)
                kept, = set(self.cache.iterdir()) - before
                kept.write_text(json.dumps(bad))
                retry = self.klt(good)
                self.leg(retry, dut=label)
                self.assertEqual(self.submits(retry), 1)
                self.assertEqual(json.loads(kept.read_text()), good)

    def test_another_dut_is_another_request(self):
        self.leg(self.klt(fleet_doc()))
        klt = self.klt(fleet_doc(job="klt-sim-2"))
        self.leg(klt, work="again", dut="the extracted netlist")
        self.assertEqual(self.submits(klt), 1)

    def test_another_supply_is_another_request(self):
        """Two requests at one temperature differ only in `body.spice`."""
        self.leg(self.klt(fleet_doc()))
        other = self.tmp / "slug" / "req" / "T27C_V3.30"
        shutil.copytree(self.tmp / "slug" / "req" / "T27C_V2.97", other)
        (other / "body.spice").write_text(".param vdd_val=3.30\n")
        klt = self.klt(fleet_doc(job="klt-sim-2"))
        with mock.patch.object(measure.subprocess, "run", klt):
            # T27C_V2.97 is reused; only T27C_V3.30 is submitted
            measure.run_leg(self.tmp / "slug", self.tmp / "again", "dut", "batch", "klt")
        self.assertEqual(self.submits(klt), 1)
        self.assertEqual(len(list(self.cache.glob("*.json"))), 2)

    def test_a_refused_or_other_version_report_is_not_reused(self):
        self.leg(self.klt(fleet_doc(job="klt-sim-0")))
        kept, = self.cache.glob("*.json")
        for bad in (fleet_doc(compat="mismatch"), fleet_doc(client="0.9.0"),
                    fleet_doc(runner_klt_version="0.9.0"), {"no": "remote"}):
            kept.write_text(json.dumps(bad))
            klt = self.klt(fleet_doc(job="klt-sim-1"))
            self.leg(klt, work="again")
            self.assertEqual(self.submits(klt), 1)
        self.assertEqual(json.loads(kept.read_text())["environment"]["remote"]["job_id"], "klt-sim-1")

    def test_changing_only_the_models_invalidates_the_cache(self):
        self.leg(self.klt(fleet_doc()))
        self.model.write_text(".param vt=0.9\n")
        retry = self.klt(fleet_doc(job="new-models"))
        self.leg(retry)
        self.assertEqual(self.submits(retry), 1)
        self.assertEqual(len(list(self.cache.glob("*.json"))), 2)

    def test_changing_a_transitive_model_invalidates_the_cache(self):
        self.model.write_text(".lib 'device.spice' typical\n")
        self.model.with_name("device.spice").write_text(
            '.lib typical\n.include "device coefficients.spice"\n.endl typical\n')
        coefficients = self.model.with_name("device coefficients.spice")
        coefficients.write_text(".param capacitance=2f\n")
        self.leg(self.klt(fleet_doc()))
        unchanged = self.klt()
        self.leg(unchanged)
        self.assertEqual(self.submits(unchanged), 0)
        coefficients.write_text(".param capacitance=3f\n")
        retry = self.klt(fleet_doc(job="new-coefficients"))
        self.leg(retry)
        self.assertEqual(self.submits(retry), 1)
        self.assertEqual(len(list(self.cache.glob("*.json"))), 2)

    def test_an_unresolved_model_include_disables_caching(self):
        self.model.write_text('.include "unavailable.spice"\n')
        klt = self.klt(fleet_doc(), fleet_doc())
        self.leg(klt)
        self.leg(klt)
        self.assertEqual(self.submits(klt), 2)
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_same_size_wrong_grid_fails_before_saving_and_on_replay(self):
        self.req["corners"]["process"].append({"name": "ss"})
        self.request.write_text(json.dumps(self.req))
        good = fleet_doc(job="complete")
        first = good["corners"][0]
        good.update(corner_count=2, corners=[first, dict(first, corner_id="ss/novdd/27C")])
        for label, corners in (
            ("duplicate corner", [first, first]),
            ("unexpected corner", [first, dict(first, corner_id="ff/novdd/27C")]),
            ("missing measurements", [dict(first, measurements=[]), good["corners"][1]]),
            ("duplicate measurement names",
             [dict(first, measurements=first["measurements"] * 2), good["corners"][1]]),
        ):
            with self.subTest(label=label):
                bad = dict(good, corners=corners)
                before = set(self.cache.iterdir())
                msg = dies(self, self.leg, self.klt(bad), dut=label)
                self.assertIn(label, msg)
                self.assertEqual(set(self.cache.iterdir()), before)
                self.leg(self.klt(good), dut=label)
                kept, = set(self.cache.iterdir()) - before
                kept.write_text(json.dumps(bad))
                retry = self.klt(good)
                self.leg(retry, dut=label)
                self.assertEqual(self.submits(retry), 1)
                self.assertEqual(json.loads(kept.read_text()), good)

    def test_rejected_reports_are_resubmitted_on_retry(self):
        fatal = fleet_doc()
        fatal["corners"][0].update(status="error", diagnostics=[
            {"severity": "error", "code": "ngspice_fatal", "message": "fatal"}])
        wrong_digest = "a" * 64
        failures = {
            "ngspice_fatal": fatal,
            "missing corner": dict(fleet_doc(), corners=[]),
            "runner digest": fleet_doc(runner_models_lib_sha256=wrong_digest),
            "fleet member digest": fleet_doc(fleet=[{"job_id": "shard",
                                                     "runner_models_lib_sha256": wrong_digest}]),
            "klt model mismatch": fleet_doc(models_lib_comparison={"status": "mismatch"}),
        }
        good = fleet_doc(job="healthy", runner_models_lib_sha256=hashlib.sha256(
            self.model.read_bytes()).hexdigest())
        for failure, bad in failures.items():
            with self.subTest(failure=failure):
                # Distinct DUTs give each subtest an initially cold cache.
                before = set(self.cache.iterdir())
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    self.leg(self.klt(bad), dut=failure)
                self.assertEqual(set(self.cache.iterdir()), before)
                retry = self.klt(good)
                self.leg(retry, dut=failure)
                self.assertEqual(self.submits(retry), 1)
                # Even a bad entry already on disk must be a miss.
                kept, = set(self.cache.iterdir()) - before
                kept.write_text(json.dumps(bad))
                retry = self.klt(good)
                self.leg(retry, dut=failure)
                self.assertEqual(self.submits(retry), 1)
                self.assertEqual(json.loads(kept.read_text()), good)

    def test_no_crossing_is_reused(self):
        self.req["measurements"] = [{"name": "treassert"}]
        self.request.write_text(json.dumps(self.req))
        doc = fleet_doc()
        doc["corners"][0].update(status="error", diagnostics=[
            {"severity": "error", "code": "measurement"},
            {"severity": "error", "code": "derived_input_unavailable"}],
            measurements=[{"name": "treassert", "value": None, "status": "error"}])
        expected = self.leg(self.klt(doc))
        retry = self.klt()
        self.assertEqual(self.leg(retry), expected)
        self.assertEqual(self.submits(retry), 0)

    def test_an_unreadable_entry_is_not_reused(self):
        self.leg(self.klt(fleet_doc()))
        kept, = self.cache.glob("*.json")
        for invalid in ("{", "[]"):
            kept.write_text(invalid)
            retry = self.klt(fleet_doc())
            self.leg(retry)
            self.assertEqual(self.submits(retry), 1)

    def test_without_a_cache_directory_everything_is_submitted(self):
        with mock.patch.dict(os.environ, {"PEX_REPORT_CACHE": ""}):
            self.assertIsNone(measure.report_cache())
            klt = self.klt(fleet_doc(), fleet_doc(job="klt-sim-2"))
            self.leg(klt)
            self.leg(klt, work="again")
        self.assertEqual(self.submits(klt), 2)
        self.assertFalse(any("--version" in c.args[0] for c in klt.call_args_list))

    def test_a_harness_error_ends_the_run(self):
        corner = {"corner_id": "tt/novdd/27C", "status": "error", "measurements": [],
                  "diagnostics": [{"severity": "error", "code": "ngspice_fatal", "message": "boom"}]}
        proc = mock.Mock(returncode=0, stdout=json.dumps({"corner_count": 1, "corners": [corner]}),
                         stderr="")
        with mock.patch.object(measure.subprocess, "run", return_value=proc):
            err = dies(self, measure.run_leg, self.tmp / "slug", self.tmp / "work", "x", None, "klt")
        self.assertIn("ngspice_fatal", err)
        self.assertIn("boom", err)


class CommittedTopPexGridTest(unittest.TestCase):
    def test_report_covers_every_staged_measurement_on_both_legs(self):
        reports = REPO / "layout" / "reports" / TOP
        requests = list((reports / "pex-requests").glob("*/req/*/request.json"))
        self.assertEqual(
            {path.parents[2].name for path in requests},
            {"por-vth", "por-brownout", "por-ramp-rate", "temp-accuracy-vt"},
        )
        expected = set()
        for path in requests:
            request = json.loads(path.read_text())
            supply = path.parent.name.split("_")[1]
            prefix = f"{path.parents[2].name}/{supply}"
            expected.update(
                (f"{prefix}/{corner}", name)
                for corner in measure.expected_corner_ids(request)
                for name in measure.expected_measurements(request)
            )

        report = json.loads((reports / "pex.json").read_text())
        corner_count = len({corner for corner, _ in expected})
        for leg in ("schematic", "extracted"):
            with self.subTest(leg=leg):
                side = report["measurement"]["sides"][leg]
                self.assertEqual(side["exit_status"], 0)
                self.assertEqual(side["corner_count"], corner_count)
        actual = [(row["corner_id"], row["spec_row"]) for row in report["delta"]]
        self.assertCountEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
