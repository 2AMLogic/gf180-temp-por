#!/usr/bin/env python3
"""Every post-layout testbench fragment still matches the netlist it cites (#316).

No PDK, no ngspice: this is a hash comparison.

`sim/build_tb.py --check` already guards the fragments build_tb.py *generates*
-- it regenerates them and diffs. It cannot guard the ones it does not manage:
a fragment that edits ports *inside* a subcircuit body (the #274/#298
loop-break testbenches) is hand-forked from `layout/postlayout/<cell>.spice`
and deliberately absent from `POSTLAYOUT_FRAGMENTS`, because registering it
there would make `--check` overwrite the hand edits.

That gap is not hypothetical: #314 regenerated every
`layout/postlayout/*.spice` against a newer `klt` whose parasitic model is a
different shape, PR #317 rebuilt all twenty managed fragments, and
`sim/temp-core-loop-stability/testbench-postlayout/` -- the one hand-forked
fragment -- was left inlining the retired model with nothing in CI to say so
(#316 re-forked it). This test closes that hole generically rather than for
that one file: a fragment that cites a source netlist's sha256 must match it,
and a fragment outside `POSTLAYOUT_FRAGMENTS` must cite one.

    python3 -m unittest discover -s sim/tests -v
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SIM_DIR.parent
sys.path.insert(0, str(SIM_DIR))

from build_tb import POSTLAYOUT_FRAGMENTS  # noqa: E402
from harness.testbench import POSTLAYOUT_CITATION, flattened  # noqa: E402
from postlayout_delta import POSTLAYOUT_TESTBENCH_DIRNAME  # noqa: E402

#: A slash-list of one net's star arms as prose writes it: ``RPG_t6/t7/t9/t11``.
_ARM_LIST_RE = re.compile(r"\bR(?P<net>\w+)_t(?P<arms>\d+(?:/t?\d+)+)")
#: One star arm card, ``RPG_t6 PG__t6 PG_FB 145.296402766`` -> the hub it ends on.
_ARM_CARD_RE = re.compile(
    r"^(?P<arm>R(?P<net>\w+)_t\d+)\s+\S+\s+(?P<hub>\S+)", re.MULTILINE
)


def fragments() -> list[Path]:
    return sorted(REPO_ROOT.glob(f"sim/*/{POSTLAYOUT_TESTBENCH_DIRNAME}/*.spice"))


class PostlayoutFragmentProvenanceTests(unittest.TestCase):
    def test_there_are_fragments_to_check(self):
        # Guards against this whole file silently becoming a no-op if the
        # directory convention changes.
        self.assertGreater(len(fragments()), 0)

    def test_every_cited_source_netlist_digest_is_current(self):
        """A regenerated `layout/postlayout/<cell>.spice` fails here, by name.

        Covers the hand-maintained forks `build_tb.py --check` cannot see, and
        (harmlessly, as defence in depth) the generated fragments it can.
        """
        stale = []
        checked = 0
        for fragment in fragments():
            for match in POSTLAYOUT_CITATION.finditer(flattened(fragment)):
                source = REPO_ROOT / "layout" / "postlayout" / match.group("cell")
                self.assertTrue(source.is_file(), f"{fragment}: cites missing {source}")
                current = hashlib.sha256(source.read_bytes()).hexdigest()
                checked += 1
                if current != match.group("digest"):
                    stale.append(
                        f"{fragment.relative_to(REPO_ROOT)} cites "
                        f"{match.group('cell')} @ {match.group('digest')[:12]}…, "
                        f"but it is now {current[:12]}…"
                    )
        self.assertGreater(checked, 0, "no fragment cites a source digest at all")
        self.assertEqual(
            stale,
            [],
            "stale post-layout fragment(s) -- re-generate with "
            "`python3 sim/build_tb.py` if build_tb.py manages it, or re-fork "
            "it by hand (re-applying its edits and updating its digest) if it "
            "does not:\n  " + "\n  ".join(stale),
        )

    def test_a_hand_maintained_fork_cites_the_netlist_it_was_forked_from(self):
        """The provenance line is what makes the check above possible.

        A fragment outside `POSTLAYOUT_FRAGMENTS` is hand-maintained by
        definition, so nothing else in the repo knows what it was built from.
        `sim/postlayout_delta.py` reads the same line to find the netlist whose
        parasitics belong in a delta record's table.
        """
        missing = []
        for fragment in fragments():
            experiment = fragment.parent.parent.name
            if experiment in POSTLAYOUT_FRAGMENTS:
                continue
            if not POSTLAYOUT_CITATION.search(flattened(fragment)):
                missing.append(str(fragment.relative_to(REPO_ROOT)))
        self.assertEqual(
            missing,
            [],
            "hand-maintained fragment(s) with no 'Forked from "
            "layout/postlayout/<cell>.spice (sha256 …)' provenance line, so "
            "neither this test nor sim/postlayout_delta.py can tell what they "
            "were forked from:\n  " + "\n  ".join(missing),
        )

    def test_a_note_listing_star_arms_names_one_whole_set_of_them(self):
        """A manifest's ``netlist_provenance_note`` may name the star arms a
        fork moves (``RPG_t6/t7/t9/t11``). The extraction re-indexes a net's
        arms when the layout changes, and the loop-break note drifted that
        way (#768): it listed two arms that stay on ``PG`` and omitted two
        that move. A slash-list of arms is therefore read as one whole set
        -- every arm of it on the same node, and every arm of that node in
        it -- and checked against the fragment's own cards.
        """
        problems = []
        for manifest in sorted(SIM_DIR.glob("*/testbench-postlayout/tb.json")):
            tb = json.loads(manifest.read_text())
            note = tb.get("netlist_provenance_note") or ""
            for m in _ARM_LIST_RE.finditer(note):
                net = m["net"]
                nums = re.findall(r"\d+", m["arms"])
                listed = [f"R{net}_t{k}" for k in nums]
                fragment = manifest.parent / tb["netlist"]
                cards = {c.group("arm"): c.group("hub")
                         for c in _ARM_CARD_RE.finditer(flattened(fragment))
                         if c.group("net") == net}
                where = [f"{a} on {cards[a]}" if a in cards else f"{a} (no such arm)"
                         for a in listed]
                lead = (
                    f"{manifest.relative_to(REPO_ROOT)}: 'netlist_provenance_note' "
                    f"lists R{net}_t" + "/t".join(nums) + " as one set of star arms, "
                    f"but {fragment.name} gives {', '.join(where)}"
                )
                hubs = sorted({cards[a] for a in listed if a in cards})
                if len(hubs) != 1 or any(a not in cards for a in listed):
                    problems.append(
                        lead + " -- a slash-list names every arm of one node; "
                        "re-read the note against the fragment"
                    )
                    continue
                on_hub = (a for a, hub in cards.items() if hub == hubs[0])
                unlisted = sorted(a for a in on_hub if a not in listed)
                if unlisted:
                    problems.append(
                        lead + f" and leaves out {', '.join(unlisted)} on {hubs[0]}"
                    )
        self.assertEqual(problems, [], "\n  ".join(problems))


class ControlScriptNetlistPatternTests(unittest.TestCase):
    """A control script that pattern-matches *inside* a post-layout netlist
    still finds what it anchors on (#533).

    The fragment checks above pin testbenches that fork a netlist's text.
    The controls under ``sim/*/control/`` have a sibling exposure: one of
    them rewrites a line of ``layout/postlayout/por_output_chain.spice`` in
    a copied DUT. When the star extraction re-emitted every terminal as
    ``<net>__t<k>`` (2026-10-02), ``run_cdg_tradeoff._CDG_RE`` -- anchored
    on the pre-star ``X… NDG VSS cap_mim`` spelling -- stopped matching
    anything, and ``cdg_results.md`` went six weeks unregenerable with
    nothing in CI to say so. This test runs the script's own matcher
    against the committed netlist, so the next regeneration that breaks it
    fails here, by name, before anyone burns a simulation run.
    """

    def test_run_cdg_tradeoffs_netlist_pattern_matches_the_committed_netlist(self):
        control = (
            SIM_DIR / "por-output-chain-deglitch" / "control" / "run_cdg_tradeoff.py"
        )
        spec = importlib.util.spec_from_file_location("run_cdg_tradeoff_guard", control)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        netlist = mod.POSTLAYOUT_NETLIST.read_text()
        matches = mod._CDG_RE.findall(netlist)
        self.assertEqual(
            len(matches),
            1,
            f"{mod.POSTLAYOUT_NETLIST.relative_to(REPO_ROOT)} no longer gives "
            "run_cdg_tradeoff.py exactly one XCDG line to rewrite: its _CDG_RE "
            f"matched {len(matches)}. If the extraction's shape for the XCDG "
            "line changed, update _CDG_RE -- keeping the NDG hub anchor "
            "(cap_mim alone matches XCTIM's four lines too, #533) -- and "
            "regenerate cdg_results.md by running the script, never by "
            "hand-editing it.",
        )
        # And the rewrite must keep the extraction's terminal nodes: the
        # sub() template re-emits group 1 verbatim, so whatever terminal
        # spelling was matched survives the c_width/c_length substitution.
        # Only XCDG's dims change -- the DUT still carries XCTIM's four MiM
        # lines verbatim.
        rewritten = [
            line
            for line in mod.dut_netlist(12.0).splitlines()
            if "c_width=12u c_length=12u" in line and "cap_mim" in line
        ]
        self.assertEqual(len(rewritten), 1)
        source_nodes = matches[0][0].split()[1:3]
        self.assertEqual(rewritten[0].split()[1:3], source_nodes)

    def test_the_bias_ok_gate_control_moves_only_the_comparators_enable_arms(self):
        """#841: one changed variable -- three arms move, bias_core's two stay."""
        control = SIM_DIR / "por-brownout-spurious" / "control" / "run_bias_ok_gate.py"
        spec = importlib.util.spec_from_file_location("run_bias_ok_gate_guard", control)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        before = mod.EXTRACTION.read_text().splitlines()
        after = mod.cut_enable("\n".join(before)).splitlines()[1:]
        # zip() truncates to the shorter side, and strict= needs Python 3.10.
        self.assertEqual(len(after), len(before))
        moved = [(a, b) for a, b in zip(before, after) if a != b]
        self.assertEqual(len(moved), 3)
        for a, b in moved:
            self.assertEqual(a.split()[2], "BIAS_OK")
            self.assertEqual(b.split(), [*a.split()[:2], "VDD", a.split()[3]])


if __name__ == "__main__":
    unittest.main()
