#!/usr/bin/env python3
"""Unit tests for run_net_attribution.py's net-shorting manipulation (#316).

No PDK, no ngspice: these exercise the text transform only.

The property under test is the one a wrong answer would hide. This control
reports "making net N's interconnect ideal moved the boundary by X"; that
sentence is only true if the generated variant differs from its source in
exactly one way -- N carries no interconnect load -- and in no other way. Under
`layout/postlayout.py`'s star model a net's series resistance sits on the arms
joining its hub to each device terminal, so the obvious manipulation
(commenting the arms out) would also DISCONNECT every device terminal on N from
the rest of the net. That variant still parses, still simulates, and still
produces a plausible-looking row; it just answers a different question. So the
tests below assert both halves: the load is gone, AND no device terminal was
opened.

    python3 -m unittest discover -s sim/tests -v
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SIM_DIR.parent
sys.path.insert(0, str(SIM_DIR))

CONTROL = SIM_DIR / "por-brownout-slew" / "control" / "run_net_attribution.py"
EXTRACTED = REPO_ROOT / "layout" / "postlayout" / "temp_por_top.spice"


def _load_control():
    """Import the control by path -- it is a script, not an importable module.

    Registered in ``sys.modules`` before execution because its ``@dataclass``
    decorator resolves the defining module out of there.
    """
    spec = importlib.util.spec_from_file_location("run_net_attribution", CONTROL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_net_attribution"] = module
    spec.loader.exec_module(module)
    return module


rna = _load_control()

from harness import cliutil, klt_batch, runner  # noqa: E402
from harness.pdk import PdkNotFound  # noqa: E402
from testutil import fake_pdk  # noqa: E402


# --------------------------------------------------------------------------
# helpers: read a netlist's connectivity back out of its text
# --------------------------------------------------------------------------

def active_cards(text: str) -> list[list[str]]:
    """Every uncommented element card of ``text``, tokenised."""
    cards = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("*", ".")):
            continue
        cards.append(line.split())
    return cards


def card_nodes(tokens: list[str]) -> list[str]:
    """The node tokens of one element card.

    Two shapes only, which is all these netlists contain: an ``X`` card is
    ``X<n> <nodes…> <model> [param=value…]``, and an ``R``/``C`` card is
    ``<name> <node> <node> <value>``.
    """
    if tokens[0].upper().startswith("X"):
        fields = [t for t in tokens[1:] if "=" not in t]
        return fields[:-1]          # drop the model name
    return tokens[1:3]


def node_degree(text: str) -> Counter:
    """How many element cards each node appears on.

    Its job is to catch a node that LOST connections -- an opened device
    terminal is a node left on exactly one card -- so what matters is the
    before/after comparison, not the absolute count.
    """
    degree: Counter = Counter()
    for tokens in active_cards(text):
        for node in card_nodes(tokens):
            degree[node] += 1
    return degree


STAR_NETLIST = """\
* a post-layout netlist in layout/postlayout.py's star model
.subckt cell VDD VSS OUT
X1 OUT__t0 NG__t0 VSS VSS nfet_03v3 L=1u W=1u
X2 OUT__t1 NG__t1 VSS VSS nfet_03v3 L=1u W=1u
X3 OUT__t2 NG__t2 VDD VDD pfet_03v3 L=1u W=1u
ROUT_t0 OUT__t0 OUT 120.5
ROUT_t1 OUT__t1 OUT 79.5
ROUT_t2 OUT__t2 OUT 60.0
COUT OUT VSS 10e-15
RNG_t0 NG__t0 NG 10
RNG_t1 NG__t1 NG 20
RNG_t2 NG__t2 NG 30
CNG NG VSS 1e-15
Ccc__OUT__NG OUT NG 2e-16
Rvsubs_dctie VSS 0 1e+12
.ends
"""


class ShortNetsStarModelTests(unittest.TestCase):
    """`short_nets` on a star-model netlist: load gone, no terminal opened."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "cell.spice"
        self.path.write_text(STAR_NETLIST)

    def test_terminal_nodes_collapse_onto_the_hub_on_the_device_cards(self):
        text, _ = rna.short_nets(self.path, ("OUT",))
        cards = {tokens[0]: tokens for tokens in active_cards(text)}
        # Each device that had a terminal on OUT now sits on OUT itself.
        self.assertEqual(cards["X1"][1], "OUT")
        self.assertEqual(cards["X2"][1], "OUT")
        self.assertEqual(cards["X3"][1], "OUT")
        # ... and nothing else on those cards moved.
        self.assertEqual(cards["X1"][2], "NG__t0")
        self.assertEqual(cards["X3"][3:5], ["VDD", "VDD"])

    def test_the_whole_interconnect_load_of_the_named_net_is_gone(self):
        text, _ = rna.short_nets(self.path, ("OUT",))
        names = {tokens[0] for tokens in active_cards(text)}
        # its arms (series R), its lumped C and its coupling to NG
        self.assertNotIn("ROUT_t0", names)
        self.assertNotIn("ROUT_t1", names)
        self.assertNotIn("ROUT_t2", names)
        self.assertNotIn("COUT", names)
        self.assertNotIn("Ccc__OUT__NG", names)

    def test_no_device_terminal_is_left_floating(self):
        """The failure mode the #314 refusal existed to prevent.

        Commenting an arm out would leave its `OUT__t<k>` node on one card --
        the device's -- and nothing else: an open terminal, not an ideal net.
        """
        text, _ = rna.short_nets(self.path, ("OUT",))
        self.assertNotIn("OUT__t", "\n".join(" ".join(c) for c in active_cards(text)))
        before = node_degree(STAR_NETLIST)
        after = node_degree(text)
        # No node that had company before is left alone on one card now.
        # (`0`, the SPICE ground the substrate tie leaks to, is on one card
        # before and after -- it is not a node anything can open.)
        for node, count in after.items():
            if before.get(node, 0) < 2:
                continue
            self.assertGreaterEqual(
                count, 2, f"{node} is left on a single card -- an open terminal"
            )
        # No node gained connections either, and no node was invented: the
        # transform only ever merges a terminal into its own hub.
        self.assertTrue(set(after) <= set(before) | {"OUT"})
        self.assertEqual(after["OUT"], before["OUT__t0"] + before["OUT__t1"]
                         + before["OUT__t2"] - 3)

    def test_nets_that_were_not_named_keep_their_parasitics_byte_for_byte(self):
        text, _ = rna.short_nets(self.path, ("OUT",))
        for card in ("RNG_t0 NG__t0 NG 10", "RNG_t1 NG__t1 NG 20",
                     "CNG NG VSS 1e-15", "Rvsubs_dctie VSS 0 1e+12"):
            self.assertIn("\n" + card + "\n", text)

    def test_only_the_named_nets_cards_and_terminals_differ_from_the_source(self):
        """A one-variable manipulation: every other line is passed through."""
        text, _ = rna.short_nets(self.path, ("OUT",))
        source = STAR_NETLIST.splitlines()
        got = text.splitlines()
        self.assertEqual(len(source), len(got), "line count must not change")
        changed = [(a, b) for a, b in zip(source, got) if a != b]
        # 3 arms + 1 lumped C + 1 coupling commented, 3 device cards renamed
        self.assertEqual(len(changed), 8)
        for before, after in changed:
            self.assertTrue(
                after.startswith(rna.SHORT_PREFIX) or "OUT__t" in before,
                f"unexpected edit: {before!r} -> {after!r}",
            )

    def test_the_counts_are_per_net_and_name_what_was_removed(self):
        _, shorted = rna.short_nets(self.path, ("OUT",))
        self.assertEqual(set(shorted), {"OUT"})
        self.assertEqual(shorted["OUT"].arms, 3)
        self.assertEqual(shorted["OUT"].terminals, 3)
        self.assertEqual(shorted["OUT"].capacitors, 1)
        self.assertEqual(shorted["OUT"].couplings, 1)
        self.assertEqual(shorted["OUT"].cards, 5)

    def test_shorting_two_nets_at_once_counts_the_shared_coupling_on_both(self):
        text, shorted = rna.short_nets(self.path, ("OUT", "NG"))
        self.assertEqual(shorted["OUT"].couplings, 1)
        self.assertEqual(shorted["NG"].couplings, 1)
        names = {tokens[0] for tokens in active_cards(text)}
        self.assertEqual(names, {"X1", "X2", "X3", "Rvsubs_dctie"})

    def test_a_terminal_node_with_no_arm_to_its_hub_is_refused(self):
        """The model's shape is asserted, not assumed.

        A `<net>__t<k>` node with no `R<net>_t<k>` arm card is a model this
        manipulation has not been derived against; collapsing it would silently
        delete a series element that is there for some other reason.
        """
        broken = STAR_NETLIST.replace("ROUT_t2 OUT__t2 OUT 60.0\n", "")
        self.path.write_text(broken)
        with self.assertRaises(SystemExit) as caught:
            rna.short_nets(self.path, ("OUT",))
        self.assertIn("OUT__t2", str(caught.exception))

    def test_a_net_with_no_parasitics_at_all_reports_zero_rather_than_guessing(self):
        _, shorted = rna.short_nets(self.path, ("VDD",))
        self.assertEqual(shorted["VDD"].cards, 0)
        self.assertEqual(shorted["VDD"].terminals, 0)


@unittest.skipUnless(EXTRACTED.exists(), "no committed extraction to read")
class ShortNetsAgainstTheCommittedExtractionTests(unittest.TestCase):
    """The same properties against the netlist the control actually runs on.

    Expected counts are re-derived from the netlist's own text on every run
    rather than pinned, so a re-extraction that renumbers or re-partitions the
    cards changes the expectation with it -- what is pinned is the *agreement*
    between the two readings, which is the thing a model change would break.
    """

    NET = "IBIAS"

    def test_counts_agree_with_a_plain_text_reading_of_the_same_netlist(self):
        _, shorted = rna.short_nets(EXTRACTED, (self.NET,))
        text = EXTRACTED.read_text()
        arms = re.findall(rf"(?m)^R{self.NET}_t\d+\s+{self.NET}__t\d+\s+{self.NET}\s",
                          text)
        caps = re.findall(rf"(?m)^C{self.NET}\s+{self.NET}\s", text)
        couplings = re.findall(rf"(?m)^Ccc_\S*\s+(?:{self.NET}\s+\S+|\S+\s+{self.NET})\s",
                               text)
        self.assertTrue(arms, "fixture assumption: IBIAS carries a star")
        self.assertEqual(shorted[self.NET].arms, len(arms))
        self.assertEqual(shorted[self.NET].terminals, len(arms))
        self.assertEqual(shorted[self.NET].capacitors, len(caps))
        self.assertEqual(shorted[self.NET].couplings, len(couplings))

    def test_no_terminal_of_the_shorted_net_survives_and_none_is_opened(self):
        text, shorted = rna.short_nets(EXTRACTED, (self.NET,))
        flat = "\n".join(" ".join(c) for c in active_cards(text))
        self.assertNotIn(f"{self.NET}__t", flat)
        before = node_degree(EXTRACTED.read_text())
        after = node_degree(text)
        singletons = sorted(n for n, c in after.items()
                            if c < 2 and before.get(n, 0) >= 2)
        self.assertEqual(singletons, [], "these nodes lost their other connection")
        self.assertEqual(len(text.splitlines()),
                         len(EXTRACTED.read_text().splitlines()))


class NetAttributionToolchainTests(unittest.TestCase):
    """``main()`` resolves ``--backend`` and the PDK through
    ``cliutil.locate_backend_toolchain(need_ngspice=False)`` (#699): this
    control records no engine string, so neither ngspice nor klt is probed
    for a version, and a missing PDK is an environment error."""

    def test_missing_pdk_is_an_environment_error(self):
        err = io.StringIO()
        with mock.patch.object(cliutil, "find_pdk", side_effect=PdkNotFound("no pdk")), \
                mock.patch.object(sys, "stderr", err):
            self.assertEqual(rna.main(["--backend", "batch"]), cliutil.EXIT_ENVIRONMENT)
        self.assertEqual(err.getvalue(), "no pdk\n")

    def test_report_only_resolves_the_toolchain_without_probing_an_engine(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(cliutil, "find_pdk", return_value=fake_pdk(Path(tmp))), \
                mock.patch.object(runner, "ngspice_version", side_effect=AssertionError("probed")), \
                mock.patch.object(klt_batch, "klt_version", side_effect=AssertionError("probed")), \
                mock.patch.object(rna, "CONTROL_DIR", Path(tmp)), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            # no na-*.log on disk: the control stops before composing a deck
            self.assertEqual(
                rna.main(["--backend", "batch", "--report-only"]), 1)
        self.assertIn("no na-* logs to report from", err.getvalue())


def _synthetic_rows(rst_bound: float, **arms) -> dict[str, dict[str, float]]:
    """Measurements for every deck of every arm, from a per-arm policy.

    ``arms[key] = (passes_at_3_4, vsg_min)``: ``passes_at_3_4`` is how many
    supplies the arm passes at the boundary rung (it passes all of them at the
    edge rung), and ``vsg_min`` its min ``V_sg`` at the boundary, the same at
    every supply. ``t_rst`` is placed to realise the verdict; every other
    measurement is absent, as a deck that never reached valid-low would leave
    it.
    """
    res: dict[str, dict[str, float]] = {}
    for key, (n_pass, vsg) in arms.items():
        for slew in rna.SLEWS_MVUS:
            for i, vdd in enumerate(rna.band.SUPPLIES_V):
                ok = slew != rna.BOUNDARY_SLEW_MVUS or i < n_pass
                res[rna.variant_name(key, vdd, slew)] = {
                    "rst_r_min": 0.05 if ok else 0.9,
                    **({"t_rst": 0.0} if ok else {}),
                    "vsg_min": vsg,
                }
    return res


#: The committed dangling-leg rows' shape (``net_attribution_results.md`` at
#: ``2870a5bd``): two dominant arms, everything else at the floor.
DANGLING_LEG = {
    "sch": (3, -0.116), "ext": (0, -0.2975), "pg": (0, -0.2913),
    "nbg": (0, -0.3049), "nz": (0, -0.2983), "ibias": (0, -0.2966),
    "loop": (0, -0.2968), "bias": (0, -0.1069), "por": (0, -0.2976),
    "all": (1, -0.1068),
}


def _render(previous: dict, current: dict) -> str:
    """Sections 7-8 as ``write_results`` would emit them for these two runs."""
    lines: list[str] = []
    manifest = cliutil.load_manifest(rna.band.MANIFEST)
    bound = rna.band.bound_for(manifest, rna.band.RESETN_RATIO_KEY)
    rna.write_comparison(
        lines, rna.build_variants(rna.parasitics_by_net(EXTRACTED)),
        rna.Rows(current, bound), rna.Rows(previous, bound), dict(
            intro="", inputs=[], sch_same=True, model_now="star", model_was="dangling leg",
        ),
    )
    return "\n".join(lines)


class RankingComparisonTests(unittest.TestCase):
    """Section 7 (#321): both runs go through the same ``Rows`` and the
    verdict -- moved or not -- follows from reading, pass counts and best
    single net, never from the order of indistinguishable arms."""

    def setUp(self):
        self.bound = rna.band.bound_for(
            cliutil.load_manifest(rna.band.MANIFEST), rna.band.RESETN_RATIO_KEY
        )

    def test_identical_rows_do_not_move_and_the_answer_is_stated(self):
        text = _render(_synthetic_rows(self.bound, **DANGLING_LEG),
                       _synthetic_rows(self.bound, **DANGLING_LEG))
        self.assertIn("**The per-net attribution ranking did not move.**", text)
        self.assertIn("`all` passes 1/3 at 3.4 mV/µs in this run", text)
        self.assertIn("**not addressable in layout**", text)
        self.assertIn(
            "no more under the star model than under the previous netlist's "
            "(dangling leg)", text)
        self.assertNotIn("What moved:", text)

    def test_a_changed_reading_is_a_move_and_is_named(self):
        now = dict(DANGLING_LEG, pg=(0, -0.15))
        text = _render(_synthetic_rows(self.bound, **DANGLING_LEG),
                       _synthetic_rows(self.bound, **now))
        self.assertIn("**The per-net attribution ranking moved.**", text)
        self.assertIn(
            "`pg` reads *dominant, not sufficient alone* where it read "
            "*not the carrier*", text)
        self.assertIn(
            "| `pg` | not the carrier | dominant, not sufficient alone |", text)
        # `all` still short of the bound: the envelope stays unaddressable.
        self.assertIn("stays **not addressable in layout** however these nets are re-routed", text)

    def test_the_method_control_restoring_the_bound_reads_as_addressable(self):
        now = dict(DANGLING_LEG, all=(3, -0.11))
        text = _render(_synthetic_rows(self.bound, **DANGLING_LEG),
                       _synthetic_rows(self.bound, **now))
        self.assertIn("moved.**", text)
        self.assertIn("`all` gives the bound back where it did not before", text)
        self.assertIn("**is addressable in layout**", text)

    def test_a_changed_pass_count_alone_is_reported_apart_from_the_ranking(self):
        now = dict(DANGLING_LEG, por=(1, -0.2976))
        text = _render(_synthetic_rows(self.bound, **DANGLING_LEG),
                       _synthetic_rows(self.bound, **now))
        self.assertIn("**The per-net attribution ranking did not move.**", text)
        self.assertIn("Pass counts moved without the anchor moving: "
                      "`por` passes 1/3 at 3.4 mV/µs, 3/3 at 2.5 mV/µs where it "
                      "passed 0/3 at 3.4 mV/µs, 3/3 at 2.5 mV/µs.", text)

    def test_the_lower_anchor_passing_the_edge_rung_is_the_boundary_moving(self):
        # The committed star-model rows' shape: `ext` now passes 2.97 V at
        # 2.5 mV/µs, and every arm that tracks it follows.
        now = _synthetic_rows(self.bound, **DANGLING_LEG)
        was = {k: dict(v) for k, v in now.items()}
        for key in ("ext", "pg", "nbg", "nz", "ibias", "loop"):
            was[rna.variant_name(key, 2.97, 2.5)] = {
                "rst_r_min": 0.9, "vsg_min": was[rna.variant_name(key, 2.97, 2.5)]["vsg_min"]}
        text = _render(was, now)
        self.assertIn("**The per-net attribution ranking did not move.**", text)
        self.assertIn("What moved is the boundary itself: on this netlist `ext` "
                      "passes 3/3 at 2.5 mV/µs where it passed 2/3 -- its margin at "
                      "2.97 V went from no valid-low (**FAIL**) to "
                      f"{rna.band.margin_to_close_us(2.97, 2.5, 0.0):+.1f} µs (PASS)", text)
        self.assertIn("Every arm that read *not the carrier* moves with it", text)
        self.assertIn("is untouched by this control either way", text)

    def test_a_swap_among_indistinguishable_arms_is_reported_but_not_a_move(self):
        # nbg and nz trade places inside "not the carrier", both still ~0.
        was = dict(DANGLING_LEG, nbg=(0, -0.3049), nz=(0, -0.2983))
        now = dict(was, nbg=(0, -0.2983), nz=(0, -0.3049))
        text = _render(_synthetic_rows(self.bound, **was), _synthetic_rows(self.bound, **now))
        self.assertIn("**The per-net attribution ranking did not move.**", text)
        self.assertIn("Inside a reading the order by worst recovered changed", text)
        self.assertIn("that is not counted as a move", text)
        self.assertIn("| `nbg` | not the carrier | not the carrier |", text)

    def test_the_schematic_anchor_drift_is_the_yardstick(self):
        was = _synthetic_rows(self.bound, **DANGLING_LEG)
        now = _synthetic_rows(self.bound, **DANGLING_LEG)
        for slew in rna.SLEWS_MVUS:
            for vdd in rna.band.SUPPLIES_V:
                now[rna.variant_name("sch", vdd, slew)]["vsg_min"] = -0.120
        text = _render(was, now)
        self.assertIn("it is the same file in both runs", text)
        self.assertIn("4.0 mV of min `V_sg` at 3.4 mV/µs", text)
        # The anchors' own pass counts are compared too.
        self.assertIn("| `ext` | anchor | anchor | 0/3, 3/3 | 0/3, 3/3 |", text)

    def test_rows_classify_thresholds_and_edge_conversion(self):
        rows = rna.Rows(_synthetic_rows(self.bound, **DANGLING_LEG), self.bound)
        lo, hi = -0.2975, -0.116
        self.assertEqual(rows.classify("bias"),
                         ("dominant, not sufficient alone", (-0.1069 - lo) / (hi - lo)))
        self.assertEqual(rows.classify("pg")[0], "not the carrier")
        self.assertEqual(rows.classify("all")[0], "dominant, not sufficient alone")
        self.assertEqual(rows.classify("sch"), ("**restores the bound**", 1.0))
        self.assertEqual(rows.best_single(["pg", "nbg", "nz", "ibias"]), "pg")
        # `ext` passes every supply at the edge rung here: nothing to convert.
        self.assertFalse(rows.edge_converts("bias", 2.5))
        del rows.res[rna.variant_name("ext", 2.97, 2.5)]["rst_r_min"]   # now it fails one
        self.assertTrue(rows.edge_converts("bias", 2.5))
        self.assertFalse(rows.edge_converts("por", 3.4))


class PreviousFromGitTests(unittest.TestCase):
    """``--previous`` reads the earlier run's own logs out of git, so the
    comparison survives the re-run overwriting them."""

    def _git_available(self):
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True,
            check=False,
        ).returncode == 0

    def test_head_holds_the_logs_on_disk_under_the_same_names(self):
        if not self._git_available():
            self.skipTest("not a git checkout")
        previous, commit, reports = rna.previous_from_git("HEAD")
        on_disk = {p.stem for p in rna.log_dir().glob("na-*.log")}
        self.assertEqual(set(previous), on_disk)
        self.assertRegex(commit, r"^[0-9a-f]{40}$")
        self.assertIsInstance(reports, int)

    def test_a_revision_without_this_controls_logs_is_refused(self):
        if not self._git_available():
            self.skipTest("not a git checkout")
        first = subprocess.run(
            ["git", "log", "--diff-filter=A", "--format=%H", "--",
             "sim/por-brownout-slew/control/logs/na-ext-3.4mvus-3.63v.log"],
            cwd=REPO_ROOT, capture_output=True, text=True, check=False,
        ).stdout.split()[0]
        with self.assertRaises(SystemExit) as caught:
            rna.previous_from_git(f"{first}^")
        self.assertIn("holds no na-*.log", str(caught.exception))

    def test_an_unknown_revision_is_refused_before_anything_is_written(self):
        err = io.StringIO()
        with mock.patch.object(rna, "write_results", side_effect=AssertionError("wrote")), \
                mock.patch.object(cliutil, "locate_backend_toolchain",
                                  side_effect=AssertionError("too late: toolchain resolved")), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as caught:
                rna.main(["--previous", "no-such-rev-321"])
        self.assertIn("not a commit in this repository", str(caught.exception.code))


class PreviousRunFactsTests(unittest.TestCase):

    def test_the_committed_dangling_leg_run_is_read_off_its_own_files(self):
        if subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT,
                          capture_output=True, check=False).returncode != 0:
            self.skipTest("not a git checkout")
        # The results file as it stood before this re-run named `b04ec65d9bdc…`.
        commit = subprocess.run(
            ["git", "log", "--format=%H", "-S", "b04ec65d9bdc", "--",
             "sim/por-brownout-slew/control/net_attribution_results.md"],
            cwd=REPO_ROOT, capture_output=True, text=True, check=False,
        ).stdout.split()[-1]
        facts = rna.previous_run_facts(commit, 0)
        self.assertTrue(facts["sch_same"])
        self.assertEqual(facts["model_was"], "dangling leg")
        self.assertEqual(facts["model_now"], "star")
        self.assertTrue(any("extracted by klt" in row and "136/159 nets" in row
                            for row in facts["inputs"]))
        self.assertIn("(different GDS, extracting `klt`, parasitic model)", facts["intro"])


class NetlistFactsTests(unittest.TestCase):

    def test_the_committed_netlist_is_a_star_with_every_device_drawn(self):
        facts = rna.netlist_facts(EXTRACTED.read_text())
        self.assertEqual(facts["model"], "star")
        self.assertEqual(facts["klt"], "0.8.0")
        self.assertEqual(facts["nets"], "136/136")
        self.assertEqual(
            rna.netlist_inventory_note(EXTRACTED.read_text()),
            "239 drawn devices, 0 ideal (every golden device is drawn)",
        )

    def test_the_dangling_leg_model_is_recognised_by_its_cards(self):
        text = (
            "* temp_por_top -- post-layout netlist\n"
            "*   topology, and first-order interconnect R/C on 136/159 nets\n"
            "*   (sigma 5880.2 fF). klt 0.2.0, deck gf180mcu,\n"
            "*   GDS sha256 cfa19694b87948b2...\n"
            ".subckt temp_por_top VDD VSS\n"
            "* --- schematic-ideal, not drawn ---\n"
            "XIDEAL1 a b cap_mim c=1p\n"
            "* --- drawn devices ---\n"
            "X1 a b nfet w=1 l=1\n"
            "R_11 nt nt__par 4684.5858\n"
            "C_11 nt__par VSS 5e-14\n"
            ".ends temp_por_top\n"
        )
        facts = rna.netlist_facts(text)
        self.assertEqual(facts["model"], "dangling leg")
        self.assertEqual(facts["klt"], "0.2.0")
        self.assertEqual(
            rna.netlist_provenance(facts),
            "GDS `cfa19694b87948b2…`, extracted by klt 0.2.0, "
            "interconnect on 136/159 nets")
        self.assertEqual(
            rna.netlist_inventory_note(text),
            "1 drawn device, 1 ideal (XIDEAL1, not drawn in this layout and "
            "spliced in from the schematic)")

    def test_a_netlist_with_no_drawn_devices_is_refused_rather_than_reported_as_zero(self):
        with self.assertRaises(SystemExit):
            rna.netlist_inventory_note("* --- drawn devices ---\n.ends\n")


def _write_fleet_evidence(log_dir: Path, name: str, *, job: str, bind_log: bool = True) -> None:
    """One deck's ``klt sim`` evidence as ``runner.run_decks`` leaves it."""
    report = {
        "environment": {
            "backend": {"resolved": "batch"},
            "engine": "ngspice", "engine_version": "47",
            "engine_build": {"binary_sha256": "b" * 64},
            "remote": {
                "job_id": job, "client_klt_version": "0.10.0",
                "runner_klt_version": "0.10.0", "runner_compatibility": "match",
                "models_lib_comparison": {"status": "match"},
                "instance_type": "m6i.4xlarge", "ami_id": "ami-test",
                "runner_models_lib_sha256": "a" * 64,
                "job_ceiling": {"unit_count": "1", "per_unit_timeout_s": "1800"},
                "client_submitted_at": "2026-12-28T03:38:35.123456Z",
                "client_status_terminal_at": "2026-12-28T03:41:05.654321Z",
            },
        },
        "provenance": {"pdk": {"version": "open_pdks f6eeac7d"}},
        "corners": [{"status": "pass", "runtime_s": 5.7, "diagnostics": []}],
    }
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / f"{name}.log"
    log.write_text("ngspice log\n")
    stem = rna._evidence_stem(name)
    (log_dir / f"{stem}.request.json").write_text("{}")
    report_path = log_dir / f"{stem}.report.json"
    report_path.write_text(json.dumps(report))
    log_digest = hashlib.sha256(log.read_bytes() if bind_log else b"other bytes").hexdigest()
    (log_dir / f"{stem}.raw.sha256").write_text(
        f"{hashlib.sha256(report_path.read_bytes()).hexdigest()} {log_digest} {job}\n"
    )


class ExecutionPathTests(unittest.TestCase):
    """Section 8 (#321): how the decks ran is read from the ``klt sim``
    evidence beside the logs, so it is reproduced by ``--report-only`` and
    is never a claim without a retained report behind it."""

    def _text(self, tmp: str) -> str:
        lines: list[str] = []
        with mock.patch.object(rna, "CONTROL_DIR", Path(tmp)):
            rna.write_execution(lines, rna.build_variants({}))
        return "\n".join(lines)

    def _summary(self, tmp: str, names: list[str]) -> dict:
        with mock.patch.object(rna, "CONTROL_DIR", Path(tmp)):
            return rna.execution_summary(names)

    def test_without_fleet_evidence_the_path_is_local_and_nothing_is_claimed(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = self._text(tmp)
        self.assertIn("**Execution path**: `local`", text)
        self.assertIn("local `ngspice -b`", text)
        self.assertNotIn("runner_compatibility", text)

    def test_every_deck_bound_to_a_retained_report_reads_as_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            variants = rna.build_variants({})
            for v in variants:
                for slew in rna.SLEWS_MVUS:
                    for vdd in rna.band.SUPPLIES_V:
                        name = rna.variant_name(v.key, vdd, slew)
                        _write_fleet_evidence(Path(tmp) / "logs", name, job=f"klt-sim-{name}")
            names = sorted(rna.variant_name(v.key, vdd, slew) for v in variants
                           for slew in rna.SLEWS_MVUS for vdd in rna.band.SUPPLIES_V)
            text = self._text(tmp)
            summary = self._summary(tmp, names)
        self.assertEqual(summary["reports"], 60)
        self.assertEqual(summary["bound"], 60)
        self.assertIn(
            "**Execution path**: `batch` (`backend.resolved`: `batch`) -- 60 of 60 "
            "decks", text)
        self.assertIn("`klt sim --backend batch --wait-for-capacity 600`", text)
        self.assertIn(
            "All 60 of those logs are bound by their `.raw.sha256` line", text)
        self.assertIn(
            "klt**: `0.10.0` / `0.10.0`; `runner_compatibility` is `match`", text)
        self.assertIn("`ngspice-47` (binary sha256 `bbbbbbbbbbbb…`)", text)
        self.assertIn("`open_pdks f6eeac7d`", text)
        self.assertIn("60 fleet jobs (1 deck each under a 1800 s per-deck timeout)", text)
        self.assertIn(
            "first request submitted 2026-12-28T03:38:35Z, "
            "last job terminal 2026-12-28T03:41:05Z", text)
        self.assertIn("klt corner status: 60 pass; error-severity diagnostics: none.", text)

    def test_a_log_that_does_not_match_its_binding_is_not_counted_as_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            name = rna.variant_name("ext", 3.3, 3.4)
            _write_fleet_evidence(Path(tmp) / "logs", name, job="klt-sim-1", bind_log=False)
            summary = self._summary(tmp, [name])
            text = self._text(tmp)
        self.assertEqual((summary["reports"], summary["bound"]), (1, 0))
        self.assertIn("Only 0 of those logs are bound", text)

    def test_the_harness_binding_line_is_what_binds_a_log(self):
        """The reader's contract is ``runner._raw_log_binding``'s format."""
        import inspect
        source = inspect.getsource(runner._raw_log_binding)
        self.assertIn('f"{hashlib.sha256(report).hexdigest()} {digest} {job_id}\\n"', source)




if __name__ == "__main__":
    unittest.main()
