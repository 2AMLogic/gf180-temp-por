#!/usr/bin/env python3
"""Tests for signoff/check.py's gates: supply ERC and anchored-item freshness,
the prose-count guard that keeps the T1 verdict out of hand-written prose,
and quoted LVS counts policed against the committed reports.

The citation-removal control runs when klt is available. No PDK needed.

    python3 -m unittest discover -s signoff/tests -t signoff/tests
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIGNOFF_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SIGNOFF_DIR.parent
sys.path.insert(0, str(SIGNOFF_DIR))

import check  # noqa: E402

GDS = "layout/cells/temp_por_top.gds"
SPEC = "layout/cells/temp_por_top.erc-supply-spec.json"
REPORT = "layout/reports/temp_por_top/erc_supply.json"
MANIFEST = "signoff/block-manifest.json"


class ErcFreshnessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for rel in (GDS, SPEC, REPORT, MANIFEST):
            dst = self.tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO_ROOT / rel, dst)

    def run_check(self) -> tuple[bool, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ok = check.check_erc_supply_freshness(self.tmp)
        return ok, err.getvalue()

    def edit_report(self, fn):
        path = self.tmp / REPORT
        data = json.loads(path.read_text())
        fn(data)
        path.write_text(json.dumps(data))

    def test_unchanged_passes(self):
        self.assertEqual(self.run_check()[0], True)

    def test_committed_tree_passes(self):
        self.assertTrue(check.check_erc_supply_freshness())

    def test_spec_mutation_fails(self):
        with (self.tmp / SPEC).open("a") as f:
            f.write("\n")
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("supply spec", err)

    def test_gds_change_fails(self):
        with (self.tmp / GDS).open("ab") as f:
            f.write(b"\0")
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("GDS", err)

    def test_envelope_gds_hash_mutation_fails(self):
        self.edit_report(
            lambda d: d["provenance"]["input"].update(content_hash="sha256:" + "0" * 64)
        )
        self.assertFalse(self.run_check()[0])

    def test_missing_recorded_hash_fails(self):
        self.edit_report(lambda d: d["provenance"]["spec"].pop("content_hash"))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("provenance.spec.content_hash", err)

    def test_file_as_a_bare_path_string_passes(self):
        # The shape klt wrote through 0.7.0: `file` is the path itself.
        def to_string(data):
            data["file"] = data["file"]["path"]
        self.edit_report(to_string)
        self.assertEqual(self.run_check()[0], True)

    def test_file_object_without_a_path_fails(self):
        self.edit_report(lambda d: d.update(file={"scope": "repo"}))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("no 'file' naming the GDS", err)

    def test_missing_input_fails(self):
        (self.tmp / SPEC).unlink()
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("missing or unreadable", err)

    def test_missing_report_fails(self):
        (self.tmp / REPORT).unlink()
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("unreadable", err)


PEX_REPORT = "layout/reports/temp_por_top/pex.json"


class PexInputFreshnessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for rel in (GDS, PEX_REPORT, MANIFEST):
            dst = self.tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO_ROOT / rel, dst)
        # Re-pin the fixture to the copied GDS's actual digest so the cases
        # below exercise the guard's logic and not whatever state the committed
        # pair is in: a regenerated GDS awaiting its PEX re-run makes the
        # committed pair stale, and only `test_committed_tree_passes` should
        # speak to the tree.
        digest = check.sha256_file(self.tmp / GDS)
        self.edit_json(
            PEX_REPORT,
            lambda d: d["provenance"]["input"].update(content_hash=digest),
        )
        self.edit_json(
            MANIFEST,
            lambda d: d["evidence"]["7"].update(content_hash=digest),
        )

    def run_check(self) -> tuple[bool, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ok = check.check_pex_input_freshness(self.tmp)
        return ok, err.getvalue()

    def edit_json(self, rel, fn):
        path = self.tmp / rel
        data = json.loads(path.read_text())
        fn(data)
        path.write_text(json.dumps(data))

    def test_unchanged_passes(self):
        self.assertEqual(self.run_check()[0], True)

    def test_committed_tree_passes(self):
        self.assertTrue(check.check_pex_input_freshness())

    def declare_owed(self, **override):
        """Move the GDS past the report, then declare the re-run as owed."""
        with (self.tmp / GDS).open("ab") as f:
            f.write(b"\0")
        report = json.loads((self.tmp / PEX_REPORT).read_text())
        owed = {
            "report": PEX_REPORT,
            "report_input_hash": report["provenance"]["input"]["content_hash"],
            "gds": GDS,
            "gds_hash": check.sha256_file(self.tmp / GDS),
            "issue": "https://github.com/2AMLogic/gf180-temp-por/issues/861",
        }
        owed.update(override)
        (self.tmp / check.PEX_OWED).write_text(json.dumps(owed))

    def test_exact_owed_declaration_passes(self):
        self.declare_owed()
        self.assertTrue(self.run_check()[0])

    def test_owed_declaration_voided_by_further_gds_change(self):
        self.declare_owed()
        with (self.tmp / GDS).open("ab") as f:
            f.write(b"\0")
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("gds_hash", err)

    def test_owed_declaration_wrong_report_hash_fails(self):
        self.declare_owed(report_input_hash="sha256:" + "0" * 64)
        self.assertFalse(self.run_check()[0])

    def test_owed_declaration_without_issue_fails(self):
        self.declare_owed(issue="later")
        self.assertFalse(self.run_check()[0])

    def test_owed_declaration_cannot_carry_a_met_item(self):
        self.declare_owed()
        for items, allowed in (
            ([{"id": 7, "status": "unmet"}], True),
            ([{"id": 7, "status": "met"}], False),
            ([], False),
        ):
            with self.subTest(items=items):
                with contextlib.redirect_stderr(io.StringIO()):
                    ok = check.check_owed_item7({"items": items}, self.tmp)
                self.assertEqual(ok, allowed)

    def test_owed_declaration_left_on_a_fresh_report_fails(self):
        self.declare_owed()
        digest = check.sha256_file(self.tmp / GDS)
        self.edit_json(
            PEX_REPORT,
            lambda d: d["provenance"]["input"].update(content_hash=digest),
        )
        self.edit_json(
            MANIFEST, lambda d: d["evidence"]["7"].update(content_hash=digest)
        )
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("Delete the declaration", err)

    def test_gds_change_fails(self):
        with (self.tmp / GDS).open("ab") as f:
            f.write(b"\0")
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("GDS", err)

    def test_report_input_hash_mutation_fails(self):
        self.edit_json(
            PEX_REPORT,
            lambda d: d["provenance"]["input"].update(
                content_hash="sha256:" + "0" * 64
            ),
        )
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("provenance.input.content_hash", err)

    def test_manifest_pin_stale_fails(self):
        # The manifest's evidence["7"].content_hash names the GDS revision the
        # PEX report ran against; if it drifts from the report's own recorded
        # input hash, the manifest is citing a revision nobody measured.
        self.edit_json(
            MANIFEST,
            lambda d: d["evidence"]["7"].update(
                content_hash="sha256:" + "1" * 64
            ),
        )
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn('evidence["7"]', err)

    def test_missing_report_fails(self):
        (self.tmp / PEX_REPORT).unlink()
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("unreadable", err)

    def test_missing_gds_fails(self):
        (self.tmp / GDS).unlink()
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("missing or unreadable", err)

    def test_missing_recorded_hash_fails(self):
        self.edit_json(
            PEX_REPORT, lambda d: d["provenance"]["input"].pop("content_hash")
        )
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("provenance.input.content_hash", err)

    def test_missing_layout_path_fails(self):
        self.edit_json(PEX_REPORT, lambda d: d.pop("layout"))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("layout", err)

    def test_unreadable_manifest_fails(self):
        (self.tmp / MANIFEST).write_text("{not json")
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("unreadable manifest", err)


import inventories  # noqa: E402

COPY_PATHS = [
    "design",
    "layout/cells",
    "layout/build_cells.py",
    "sim/pdk.json",
    "sim/harness/README.md",
    "sim/por-iq/analyze_por_iq.py",
    "sim/temp-accuracy-vt/analyze_derived.py",
    "README.md",
    "LICENSE",
    "spec/target-spec.md",
    ".github/workflows/ci.yml",
    "layout/reports/temp_por_top/stats.json",
    "signoff/block-manifest.json",
    "signoff/evidence",
]

TESTBENCH_README = "sim/por-brownout-slew/testbench/README.md"
# The four documentation members the item 9 and 10 inventories list by path
# only. Spelled out here, not read from inventories.py, so widening the set
# there is a visible test change.
DOC_MEMBERS = {
    "README.md",
    ".github/workflows/ci.yml",
    "sim/harness/README.md",
    TESTBENCH_README,
}


def populate(tmp: Path) -> None:
    """A disposable copy of every file the anchored-evidence audit reads."""
    for rel in COPY_PATHS:
        src, dst = REPO_ROOT / rel, tmp / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            shutil.copy(src, dst)
    for sim_dir in (REPO_ROOT / "sim").iterdir():
        if not sim_dir.is_dir():
            continue
        (tmp / "sim" / sim_dir.name).mkdir(parents=True, exist_ok=True)
        for sub in sim_dir.glob("testbench*"):
            if sub.is_dir():
                shutil.copytree(sub, tmp / "sim" / sim_dir.name / sub.name)


class AnchoredEvidenceTest(unittest.TestCase):
    """Items 1, 2, 9, 10: a bound artifact edited without refreshing fails."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        populate(self.tmp)

    def run_check(self) -> tuple[bool, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ok = check.check_anchored_evidence(self.tmp)
        return ok, err.getvalue()

    def assert_fails(self, *needles):
        ok, err = self.run_check()
        self.assertFalse(ok, err)
        for needle in needles:
            self.assertIn(needle, err)

    def edit_json(self, rel, fn):
        path = self.tmp / rel
        data = json.loads(path.read_text())
        fn(data)
        path.write_text(json.dumps(data, indent=2) + "\n")

    def test_committed_tree_passes(self):
        self.assertTrue(check.check_anchored_evidence())

    def test_copy_passes(self):
        ok, err = self.run_check()
        self.assertTrue(ok, err)

    def test_every_anchored_item_cites_generic_not_native(self):
        manifest = json.loads((REPO_ROOT / "signoff/block-manifest.json").read_text())
        for item, rel in inventories.ITEM_ENVELOPES.items():
            self.assertEqual(manifest["evidence"][str(item)]["file"], rel)
            envelope = json.loads((REPO_ROOT / rel).read_text())
            self.assertEqual(envelope["kind"], "generic")
            self.assertEqual(envelope["t1_item"], item)
            self.assertEqual(
                envelope["provenance"]["input"]["path"],
                {"path": envelope["source"], "scope": "repo"},
            )

    # --- member drift: inventory bytes unchanged, a described file moved ---
    def test_schematic_edit_fails(self):
        with (self.tmp / "design/bias_core.sch").open("a") as f:
            f.write("\n")
        self.assert_fails("design/bias_core.sch", "changed since it was inventoried")

    def test_netlist_delete_fails(self):
        (self.tmp / "design/netlist/temp_core.spice").unlink()
        self.assert_fails("temp_core", "disagree")

    def test_new_schematic_fails(self):
        shutil.copy(self.tmp / "design/bias_core.sch", self.tmp / "design/extra.sch")
        self.assert_fails("extra", "disagree")

    def test_testbench_edit_fails(self):
        tb = next((self.tmp / "sim/por-vth/testbench").glob("*.spice"))
        with tb.open("a") as f:
            f.write("* edit\n")
        self.assert_fails("changed since it was inventoried")

    def test_testbench_delete_fails(self):
        next((self.tmp / "sim/por-vth/testbench").glob("*.spice")).unlink()
        self.assert_fails("no longer in the tree")

    def test_new_testbench_file_fails(self):
        (self.tmp / "sim/por-vth/testbench/new.spice").write_text("* new\n")
        self.assert_fails("sim/por-vth/testbench/new.spice", "absent from the inventory")

    def test_new_unclassified_experiment_fails(self):
        new = self.tmp / "sim/brand-new/testbench"
        new.mkdir(parents=True)
        (new / "tb.json").write_text("{}")
        self.assert_fails("absent from the inventory")

    def test_experiment_without_testbench_must_be_classified(self):
        (self.tmp / "sim/unclassified").mkdir()
        self.assert_fails("NO_TESTBENCH_DIRS")

    def test_measured_row_without_testbench_fails(self):
        shutil.rmtree(self.tmp / "sim/por-ramp-rate")
        self.assert_fails("por-ramp-rate", "committed testbench")

    def test_por_rows_list_evidence_for_both_assemblies(self):
        rows = inventories.build_testbench_inventory(self.tmp)["rows"]
        expected = {
            "por-vth-fall": {"por-vth", "por-top-vth", "por-top-dip-assertion"},
            "por-ramp-rate": {"por-ramp-rate", "por-top-ramp-rate"},
            "por-brownout": {
                "por-brownout", "por-brownout-slew", "por-brownout-spurious",
                "por-glitch", "por-output-chain-deglitch", "por-top-brownout",
                "por-top-brownout-slew", "por-top-brownout-spurious", "por-top-glitch",
                "por-top-dip-assertion",
            },
            "por-reset-pulse": {
                "por-brownout", "por-brownout-slew", "por-output-chain-pulse",
                "temp-por-top-release", "por-top-brownout", "por-top-brownout-slew",
                "por-top-release", "por-top-dip-assertion",
            },
            "por-reset-valid-floor": {
                "por-brownout", "por-output-chain-floor", "por-ramp-rate",
                "por-top-brownout", "por-top-ramp-rate",
            },
            "por-iq": {"temp-accuracy-vt", "temp-por-top-release", "por-top-release"},
        }
        for row, experiments in expected.items():
            with self.subTest(row=row):
                self.assertEqual(experiments.difference(rows[row]["experiments"]), set())

    def test_unclassified_spec_row_fails(self):
        spec = self.tmp / "spec/target-spec.md"
        spec.write_text(spec.read_text() + '\n| <a id="brand-new-row"></a>`brand-new-row` |\n')
        self.assert_fails("brand-new-row")

    def test_pdk_pin_removed_fails(self):
        ci = self.tmp / ".github/workflows/ci.yml"
        ci.write_text(ci.read_text().replace("ciel enable --pdk gf180mcu", "ciel enable"))
        self.assert_fails("ciel")

    def test_pdk_pin_moved_fails(self):
        # ci.yml carries no digest, so the extracted pin is the only guard.
        ci = self.tmp / ".github/workflows/ci.yml"
        pin = inventories._ci_pdk_pin(self.tmp)
        ci.write_text(ci.read_text().replace(pin, "0" * 40))
        self.assert_fails("inventory-testbenches.json", "inventory metadata")

    def test_commented_out_pdk_pin_does_not_stand_in_for_the_real_one(self):
        ci = self.tmp / ".github/workflows/ci.yml"
        pin = inventories._ci_pdk_pin(self.tmp)
        real = f"          ciel enable --pdk gf180mcu {pin}\n"
        ci.write_text(
            ci.read_text().replace(
                real, f"          # {real.strip()}\n{real.replace(pin, '0' * 40)}"
            )
        )
        self.assertEqual(inventories._ci_pdk_pin(self.tmp), "0" * 40)

    def test_disabled_ci_command_with_the_text_left_behind_fails(self):
        # The step name and a trailing comment still mention each command.
        ci = self.tmp / ".github/workflows/ci.yml"
        original = ci.read_text()
        for command, item in (
            ("python3 signoff/check.py", "item 10"),
            ("bash sim/selftest.sh --require-pdk", "item 9"),
            ("python3 design/netlist.py --check", "item 1"),
        ):
            run = f"        run: {command}\n"
            self.assertEqual(original.count(run), 1, command)
            for disabled in (
                f"        run: echo skipped  # was: {command}\n",
                f"        # run: {command}\n        run: 'true'\n",
                f"        run: |\n          # {command}\n          true\n",
            ):
                with self.subTest(command=command, disabled=disabled):
                    ci.write_text(original.replace(run, disabled))
                    self.assert_fails(item, command)

    def test_ci_command_in_a_block_scalar_passes(self):
        ci = self.tmp / ".github/workflows/ci.yml"
        run = "        run: python3 signoff/check.py\n"
        ci.write_text(
            ci.read_text().replace(run, "        run: |\n          python3 signoff/check.py\n")
        )
        ok, err = self.run_check()
        self.assertTrue(ok, err)

    def test_license_replaced_fails(self):
        (self.tmp / "LICENSE").write_text("proprietary\n")
        self.assert_fails("Apache")

    # --- path-only documentation members: asserted by text, not by digest ---
    def append(self, rel, text):
        with (self.tmp / rel).open("a") as f:
            f.write(text)

    def replace(self, rel, old, new):
        path = self.tmp / rel
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new))

    def test_path_only_members_are_exactly_the_four_documentation_files(self):
        self.assertEqual(inventories.PATH_ONLY_MEMBERS, DOC_MEMBERS)
        listed = set()
        for item, rel in inventories.ITEM_ARTIFACTS.items():
            if item in inventories.INVENTORY_BUILDERS:
                listed |= set(inventories.path_only_members(json.loads((REPO_ROOT / rel).read_text())))
        self.assertEqual(listed, DOC_MEMBERS)

    def test_prose_edit_to_a_path_only_member_passes(self):
        for rel in sorted(DOC_MEMBERS):
            with self.subTest(member=rel):
                self.append(rel, "\n# a wording edit\n")
                ok, err = self.run_check()
                self.assertTrue(ok, err)

    def test_prose_edit_to_a_path_only_member_needs_no_regen(self):
        written = [inventories.ITEM_ARTIFACTS[i] for i in inventories.INVENTORY_BUILDERS]
        written += list(inventories.ITEM_ENVELOPES.values()) + [MANIFEST]
        before = {rel: (self.tmp / rel).read_bytes() for rel in written}
        for rel in DOC_MEMBERS:
            self.append(rel, "\n# a wording edit\n")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(check.regen_anchored_evidence(self.tmp))
        self.assertEqual({rel: (self.tmp / rel).read_bytes() for rel in written}, before)

    def test_readme_heading_removed_fails(self):
        self.replace("README.md", "## Simulation", "## Running it")
        self.assert_fails("README.md", "## Simulation")

    def test_readme_spec_link_removed_fails(self):
        self.replace("README.md", "spec/target-spec.md", "the spec")
        self.assert_fails("README.md", "spec/target-spec.md")

    def test_ci_not_running_signoff_check_fails(self):
        self.replace(".github/workflows/ci.yml", "signoff/check.py", "signoff/gate.py")
        self.assert_fails("does not run signoff/check.py")

    def test_harness_readme_cold_start_command_removed_fails(self):
        self.replace("sim/harness/README.md", "python3 sim/run_mc.py", "python3 sim/mc.py")
        self.assert_fails("sim/harness/README.md", "does not document", "sim/run_mc.py")

    def test_ci_cold_start_command_removed_fails(self):
        self.replace(".github/workflows/ci.yml", "sim/selftest.sh --require-pdk", "sim/selftest.sh")
        self.assert_fails(".github/workflows/ci.yml", "does not document")

    def test_path_only_member_delete_fails_naming_it(self):
        (self.tmp / TESTBENCH_README).unlink()
        self.assert_fails(TESTBENCH_README, "no longer in the tree")

    def test_hashed_neighbour_of_a_path_only_member_edit_fails(self):
        rel = "sim/por-brownout-slew/testbench/gen_rung.py"
        self.append(rel, "# edit\n")
        self.assert_fails(rel, "changed since it was inventoried")

    def test_hashed_hygiene_member_edit_fails(self):
        for rel in ("spec/target-spec.md", "LICENSE"):
            with self.subTest(member=rel):
                original = (self.tmp / rel).read_bytes()
                self.append(rel, "\n")
                self.assert_fails(rel, "changed since it was inventoried")
                (self.tmp / rel).write_bytes(original)

    def test_new_markdown_in_a_testbench_dir_is_hashed_not_path_only(self):
        (self.tmp / "sim/por-vth/testbench/README.md").write_text("# notes\n")
        self.assert_fails("sim/por-vth/testbench/README.md", "absent from the inventory")

    # --- item 2: bound directly to the GDS ---
    def test_gds_change_fails(self):
        with (self.tmp / inventories.GDS_TOP).open("ab") as f:
            f.write(b"\0")
        self.assert_fails("pins", "stale")

    def test_new_gds_cell_fails(self):
        shutil.copy(self.tmp / "layout/cells/bias_core.gds", self.tmp / "layout/cells/extra.gds")
        self.assert_fails("differs from the envelope derived from the tree")

    def test_missing_artifact_fails(self):
        (self.tmp / inventories.ITEM_ARTIFACTS[9]).unlink()
        self.assert_fails("bound artifact is missing")

    # --- citation plumbing ---
    def test_missing_manifest_pin_fails(self):
        self.edit_json("signoff/block-manifest.json", lambda m: m["evidence"]["1"].pop("content_hash"))
        self.assert_fails("manifest item 1")

    def test_missing_manifest_citation_fails(self):
        self.edit_json("signoff/block-manifest.json", lambda m: m["evidence"].pop("10"))
        self.assert_fails("manifest item 10")

    def test_stale_manifest_hash_fails(self):
        self.edit_json(
            "signoff/block-manifest.json",
            lambda m: m["evidence"]["9"].update(content_hash="sha256:" + "0" * 64),
        )
        self.assert_fails("pins sha256:" + "0" * 8)

    def test_stale_envelope_hash_fails(self):
        self.edit_json(
            "signoff/evidence/t1-item-1-design-sources.json",
            lambda e: e["provenance"]["input"].update(content_hash="sha256:" + "0" * 64),
        )
        self.assert_fails("provenance.input.content_hash is stale")

    def test_wrong_t1_item_fails(self):
        self.edit_json("signoff/evidence/t1-item-9-testbenches.json", lambda e: e.update(t1_item=10))
        self.assert_fails("t1_item is 10, expected 9")

    def test_string_t1_item_fails(self):
        self.edit_json("signoff/evidence/t1-item-9-testbenches.json", lambda e: e.update(t1_item="9"))
        self.assert_fails("t1_item")

    def test_source_and_input_path_mismatch_fails(self):
        self.edit_json(
            "signoff/evidence/t1-item-10-repo-hygiene.json",
            lambda e: e["provenance"]["input"].update(path={"path": "README.md", "scope": "repo"}),
        )
        self.assert_fails("same artifact")

    def test_native_kind_fails(self):
        self.edit_json("signoff/evidence/t1-item-2-layout.json", lambda e: e.update(kind="drc"))
        self.assert_fails("kind must be 'generic'")

    def test_hand_edited_summary_fails(self):
        self.edit_json(
            "signoff/evidence/t1-item-9-testbenches.json",
            lambda e: e.update(summary=e["summary"] + " Everything passes."),
        )
        self.assert_fails("differs from the envelope derived from the tree")


class DiffInventoryTest(unittest.TestCase):
    """diff_inventory on path-only members: named, and never a digest compare."""

    HASHED = {"path": "a.spice", "sha256": "sha256:aa"}
    DOC = {"path": "README.md"}

    def diff(self, committed, rebuilt):
        return inventories.diff_inventory({"files": committed}, {"files": rebuilt})

    def test_unchanged_is_clean(self):
        self.assertEqual(self.diff([self.HASHED, self.DOC], [self.HASHED, self.DOC]), [])

    def test_removed_path_only_member_is_named(self):
        self.assertEqual(
            self.diff([self.HASHED, self.DOC], [self.HASHED]),
            ["README.md: listed in the inventory but no longer in the tree"],
        )

    def test_added_path_only_member_is_named(self):
        self.assertEqual(
            self.diff([self.HASHED], [self.HASHED, self.DOC]),
            ["README.md: in the tree but absent from the inventory"],
        )

    def test_digest_recorded_for_a_path_only_member_is_reported(self):
        # An inventory written before the member became path-only (or after
        # it stopped being one) is stale, and says so without calling the
        # file changed.
        stale = {"path": "README.md", "sha256": "sha256:bb"}
        for committed, rebuilt in (([stale], [self.DOC]), ([self.DOC], [stale])):
            problems = self.diff(committed, rebuilt)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn("README.md", problems[0])
            self.assertIn("digest", problems[0])
            self.assertNotIn("changed since it was inventoried", problems[0])


class RegenTest(unittest.TestCase):
    def test_regen_is_idempotent_and_refuses_failed_audit(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        populate(tmp)
        before = (tmp / inventories.ITEM_ENVELOPES[9]).read_text()
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertTrue(check.regen_anchored_evidence(tmp))
        self.assertEqual((tmp / inventories.ITEM_ENVELOPES[9]).read_text(), before)
        # A failed audit writes nothing.
        shutil.rmtree(tmp / "sim/por-ramp-rate")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertFalse(check.regen_anchored_evidence(tmp))
        self.assertEqual((tmp / inventories.ITEM_ENVELOPES[9]).read_text(), before)
        self.assertIn("audit failed", err.getvalue())


class CharacterizationFreshnessTest(unittest.TestCase):
    def test_committed_item_8_pins_match_the_target_spec(self):
        manifest = json.loads(check.MANIFEST.read_bytes())
        evidence = manifest["evidence"]["8"]
        envelope = json.loads((REPO_ROOT / evidence["file"]).read_bytes())
        self.assertEqual(envelope["source"], "spec/target-spec.md")
        digest = check.sha256_file(REPO_ROOT / envelope["source"])
        self.assertEqual(envelope["provenance"]["input"]["content_hash"], digest)
        self.assertEqual(evidence["content_hash"], digest)


class CitationHashDriftTest(unittest.TestCase):
    """Same verdicts, stale cited hash: check_drift must still fail."""

    @staticmethod
    def report(digest: str) -> dict:
        return {
            "block": "b", "kind": "k", "tier": None,
            "t1_item_count": 1, "t1_met_count": 1,
            "items": [{
                "tier": "T1", "id": 10, "partition": None,
                "status": "met", "reason": None,
                "citation": {
                    "content_hash": digest,
                    "artifact_binding": {"content_hash": digest},
                },
            }],
        }

    def run_drift(self, committed: dict, graded: dict):
        tmp = Path(tempfile.mkdtemp(dir=REPO_ROOT))
        self.addCleanup(shutil.rmtree, tmp, True)
        path = tmp / "tier-report.json"
        path.write_text(json.dumps(committed))
        err = io.StringIO()
        saved = check.REPORT
        check.REPORT = path
        self.addCleanup(setattr, check, "REPORT", saved)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            ok = check.check_drift(graded)
        return ok, err.getvalue()

    def test_stale_citation_hash_fails(self):
        ok, err = self.run_drift(self.report("sha256:aa"), self.report("sha256:bb"))
        self.assertFalse(ok)
        self.assertIn("sha256:aa", err)
        self.assertIn("--regen", err)

    def test_matching_hashes_pass(self):
        ok, _ = self.run_drift(self.report("sha256:aa"), self.report("sha256:aa"))
        self.assertTrue(ok)

    def test_item5_checks_listed_citations_with_unchanged_coverage(self):
        first = {"file": "por-vth.json", "content_hash": "sha256:aa"}
        second = {"file": "por-ramp-rate.json", "content_hash": "sha256:bb"}
        graded = {"items": [{
            "tier": "T1", "id": 5, "status": "met",
            "citation": first, "citations": [first, second],
            "row_coverage": {"row_sources": {"por-ramp-rate": "derived"}},
        }]}
        for change, listed in (
            ("digest", [first, dict(second, content_hash="sha256:cc")]),
            ("file", [first, dict(second, file="other.json")]),
            ("missing citation", [first]),
        ):
            with self.subTest(change=change):
                committed = copy.deepcopy(graded)
                committed["items"][0]["citations"] = listed
                ok, err = self.run_drift(committed, graded)
                self.assertFalse(ok)
                self.assertIn("citations", err)
                self.assertIn("--regen", err)


class Item5CoverageTest(unittest.TestCase):
    def test_trim_definition_and_strap_accuracy_have_distinct_evidence(self):
        manifest = json.loads(check.MANIFEST.read_bytes())
        rows = {row["id"]: row for row in manifest["spec_rows"]["5"]}
        self.assertEqual(check.inventories.ROW_BASIS["temp-trim-strategy"]["kind"], "decision")
        self.assertNotIn("temp-trim-strategy", rows)
        self.assertNotIn("gap", rows["temp-accuracy-trimmed"])
        strap_citations = [
            entry["file"] for entry in manifest["evidence"]["5"]
            if "temp-accuracy-trimmed" in entry["rows"]
        ]
        self.assertEqual(strap_citations, [
            "signoff/evidence/model-run/temp-accuracy-trimmed.model-run.json",
        ])

    def test_missing_declarations_cannot_be_replaced_by_duplicates_or_other_rows(self):
        manifest = json.loads(check.MANIFEST.read_bytes())
        rows = manifest["spec_rows"]["5"]
        missing = [row["id"] for row in rows[-2:]]
        duplicate = rows[0]["id"]
        rows[-2:] = [{"id": duplicate}, {"id": "corner-grid"}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "block-manifest.json"
            path.write_text(json.dumps(manifest))
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertFalse(check.check_item5_evidence(path))
        self.assertIn(f"missing row IDs: {', '.join(sorted(missing))}", err.getvalue())
        self.assertIn(f"duplicate row IDs: {duplicate}", err.getvalue())
        self.assertIn("unexpected row IDs: corner-grid", err.getvalue())

    def test_row_drift_fails_with_the_same_verdict(self):
        committed = json.loads(check.REPORT.read_bytes())
        for field, value in (
            ("uncovered_rows", ["test-row"]),
            ("row_sources", {"test-row": "asserted"}),
            ("declared_gaps", [{"id": "test-row", "gap": "unmeasured"}]),
            ("failed_rows", ["test-row"]),
        ):
            with self.subTest(field=field):
                graded = copy.deepcopy(committed)
                item = next(item for item in graded["items"] if item["id"] == 5)
                coverage = item["row_coverage"] if "row_coverage" in item else item["detail"]
                coverage[field] = value
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertFalse(check.check_drift(graded))
                self.assertIn(field, err.getvalue())

    @unittest.skipUnless(shutil.which("klt"), "requires the signoff grader")
    def test_removing_a_sole_citation_fails_drift(self):
        for row in ("por-ramp-rate", "temp-supply-sensitivity", "temp-accuracy-trimmed"):
            with self.subTest(row=row):
                manifest = json.loads(check.MANIFEST.read_bytes())
                entries = manifest["evidence"]["5"]
                entries.remove(next(entry for entry in entries if entry["rows"] == [row]))
                with tempfile.NamedTemporaryFile(mode="w", suffix=".json", dir=SIGNOFF_DIR) as handle:
                    json.dump(manifest, handle)
                    handle.flush()
                    with mock.patch.object(check, "MANIFEST", Path(handle.name)):
                        report, ran = check.run_grader()
                self.assertTrue(ran)
                item = next(item for item in report["items"] if item["id"] == 5)
                self.assertEqual((item["status"], item["reason"]), ("unmet", "partial_coverage"))
                self.assertIn(row, item["detail"]["uncovered_rows"])
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertFalse(check.check_drift(report))
                self.assertIn("uncovered_rows", err.getvalue())
                self.assertIn(row, err.getvalue())


class SimInputFreshnessTest(unittest.TestCase):
    """Exercise the same cited closure and byte mutations as the signoff gate."""
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / MANIFEST).parent.mkdir()
        spec = Path(check.inventories.SPEC)
        (self.root / spec).parent.mkdir()
        shutil.copy(REPO_ROOT / spec, self.root / spec)
        self.cite("por-ramp-rate")

    def cite(self, row):
        manifest = json.loads(check.MANIFEST.read_bytes())
        entry = next(e for e in manifest["evidence"]["5"] if row in e["rows"])
        (self.root / MANIFEST).write_text(json.dumps({"evidence": {"5": [entry]}}))
        self.report_path = self.root / entry["file"]
        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / entry["file"], self.report_path)
        self.report = json.loads(self.report_path.read_bytes())
        self.request_path = self.report_path.with_name("request.json")
        shutil.copy((REPO_ROOT / entry["file"]).with_name("request.json"), self.request_path)
        self.closure = self.report["environment"]["netlist_closure"]
        for member in self.closure:
            src = REPO_ROOT / member["path"]
            path = self.root / member["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, path)
            if (src.parent / "tb.json").exists():
                self.tb_path = path.parent / "tb.json"
                shutil.copy(src.parent / "tb.json", self.tb_path)

    def run_check(self):
        manifest = json.loads((self.root / MANIFEST).read_bytes())
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            ok = check.check_sim_input_freshness(self.root, manifest["evidence"]["5"])
        return ok, err.getvalue()

    def test_each_recorded_input_is_bound(self):
        self.assertEqual(self.run_check(), (True, ""))
        for member in self.closure:
            with self.subTest(path=member["path"]):
                path = self.root / member["path"]
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                ok, err = self.run_check()
                self.assertFalse(ok)
                self.assertIn(member["path"], err)
                path.write_bytes(original)

    def test_included_testbench_cannot_be_dropped_from_closure(self):
        top = self.report["netlist"]["path"]
        self.closure[:] = [e for e in self.closure if e["path"] == top]
        self.report_path.write_text(json.dumps(self.report))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("missing from netlist closure", err)

    def test_mos_only_ramp_citation_names_the_missing_passive_points(self):
        mos = {"+".join(c.sections) for c in check.corners.resolve_corners(["mos"])}
        subset = [c for c in self.report["corners"] if c["process"] in mos]
        self.assertEqual(len(subset), 45)
        self.report.update(corners=subset, corner_count=45, passed=45)
        self.report_path.write_text(json.dumps(self.report))
        ok, err = self.run_check()
        self.assertFalse(ok)
        for process in ("bjt_ff", "bjt_ss", "res_ff", "res_ss"):
            self.assertIn(f"{process}_125c_3.30v", err)

    def test_duplicate_cannot_fill_a_missing_coordinate(self):
        self.report["corners"][-1] = self.report["corners"][0]
        self.report_path.write_text(json.dumps(self.report))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("duplicate corner", err)

    def test_temperature_citation_requires_the_experiments_25c_plane(self):
        self.cite("temp-iq")
        points = [c for c in self.report["corners"] if c["temperature_c"] != 25]
        self.assertEqual(len(points), 81)
        self.report.update(corners=points, corner_count=81, passed=81)
        self.report_path.write_text(json.dumps(self.report))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("tt_25c_3.30v", err)

    def test_cited_current_at_each_strict_ceiling_fails_and_just_below_passes(self):
        self.cite("temp-iq")
        for row, ceiling in (("por-iq", 3.0), ("temp-iq", 20.0), ("iq-total", 21.0)):
            with self.subTest(row=row):
                rollup = next(m for m in self.report["measurements"] if m.get("spec_row") == row)
                corner = next(c for c in self.report["corners"] if c["corner_id"] == rollup["max"]["corner_id"])
                reading = next(m for m in corner["measurements"] if m["name"] == rollup["name"])
                below = math.nextafter(ceiling, -math.inf)
                reading["value"] = rollup["max"]["value"] = ceiling
                self.report_path.write_text(json.dumps(self.report))
                ok, err = self.run_check()
                self.assertFalse(ok)
                self.assertIn(f"{row} at ff_125c_3.63v", err)
                self.assertIn(f"<{ceiling:g} µA", err)

                # Exercise the passing boundary without editing the legacy pair.
                reading["value"] = rollup["max"]["value"] = below
                rollup["worst_case"] = {**rollup["max"], "margin": ceiling - below}
                grid = check.testbench.load(self.tb_path).required_grid()
                indexed = check.corners.index_envelope_corners(self.report, grid)
                self.assertEqual(check._verify_measurement(self.report, indexed, rollup, ceiling)["max"],
                                 below)

    def test_passing_rollup_cannot_hide_an_at_limit_corner(self):
        self.cite("temp-iq")
        corner = self.report["corners"][0]
        reading = next(m for m in corner["measurements"] if m["name"] == "m_temp_iq_ua")
        reading["value"] = 20.0
        self.report_path.write_text(json.dumps(self.report))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("temp-iq at tt_-40c_2.97v", err)

    def test_flat_reset_pulse_with_consistent_readings_fails_the_grid_check(self):
        self.cite("por-reset-pulse")
        values = {"m_tpulse_1x_ms": 5.0, "s1.raw_m_tpulse_1x_ms": 5.0,
                  "s1.trel1": 0.006001}
        for corner in self.report["corners"]:
            for reading in corner["measurements"]:
                if reading["name"] in values:
                    reading["value"] = values[reading["name"]]
                    if reading["margin"] is not None:
                        reading["margin"] = 4.0  # 5 ms against the 1 ms minimum
        for summary in self.report["measurements"]:
            if summary["name"] in values:
                for field in ("min", "max", "worst_case"):
                    summary[field]["value"] = values[summary["name"]]
                if summary["worst_case"]["margin"] is not None:
                    summary["worst_case"]["margin"] = 4.0
        self.report_path.write_text(json.dumps(self.report))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("tpulse_1x_ms min_spread_pct=15", err)
        self.assertIn("got 0", err)

    def test_grid_checks_use_the_live_temperature_bench_bounds(self):
        self.cite("temp-iq")
        tb = json.loads(self.tb_path.read_bytes())
        for name in ("vptat_v", "vctat_v"):
            with self.subTest(name=name):
                changed = copy.deepcopy(tb)
                # All per-corner readings and klt limits still pass.
                changed["checks"][name]["max_spread_pct"] = 50.0
                self.tb_path.write_text(json.dumps(changed))
                ok, err = self.run_check()
                self.assertFalse(ok)
                self.assertIn(f"{name} max_spread_pct=50", err)

    def test_archived_reports_must_pass_fleet_acceptance_offline(self):
        self.cite("por-reset-pulse")
        remote = self.report["environment"]["remote"]
        shard = {"job_id": remote["job_id"], "runner_compatibility": "match"}
        for patch, diagnostic in (
            ({"models_lib_comparison": {"status": "mismatch"}}, "models_lib_comparison='mismatch'"),
            ({"runner_models_lib_sha256": "a" * 64}, "a" * 64),
            ({"runner_compatibility": "mismatch"}, "runner_compatibility='mismatch'"),
            ({"job_id": ""}, "fleet job identity"),
            ({"fleet": [shard], "models_lib_comparison": {"status": "mismatch"}},
             "models_lib_comparison='mismatch'"),
            ({"fleet": [{**shard, "runner_models_lib_sha256": "b" * 64}]}, "b" * 64),
        ):
            with self.subTest(patch=patch):
                self.report["environment"]["remote"] = {**remote, **patch}
                self.report_path.write_text(json.dumps(self.report))
                ok, err = self.run_check()
                self.assertFalse(ok)
                self.assertIn(diagnostic, err)

    def test_replay_compares_archived_model_hashes_without_a_local_pdk(self):
        env = self.report["environment"]
        deck = self.report["provenance"]["deck"]
        with mock.patch.object(check.klt_batch.BatchConfig, "local_model_lib_sha256",
                               side_effect=AssertionError("offline signoff read the local PDK")):
            self.assertEqual(self.run_check(), (True, ""))
            deck["content_hash"] = "sha256:" + "f" * 64
            self.report_path.write_text(json.dumps(self.report))
            ok, err = self.run_check()
            self.assertFalse(ok)
            self.assertIn("provenance.deck.content_hash", err)
            del env["models_lib_sha256"]
            self.report_path.write_text(json.dumps(self.report))
            ok, err = self.run_check()
            self.assertFalse(ok)
            self.assertIn("f" * 64, err)

    def test_binding_pulse_reading_missing_despite_consistent_extrema(self):
        self.cite("por-reset-pulse")
        pulse = "m_tpulse_1x_ms"
        summary = next(m for m in self.report["measurements"] if m["name"] == pulse)
        binding = next(c for c in self.report["corners"] if c["corner_id"] == summary["min"]["corner_id"])
        binding["measurements"] = [m for m in binding["measurements"]
                                   if m["name"] not in (pulse, "s1.raw_" + pulse, "s1.trel1")]
        values = [(m["value"], c["corner_id"]) for c in self.report["corners"]
                  for m in c["measurements"] if m["name"] == pulse]
        self.assertEqual(len(values), 80)
        new_min, corner_id = min(values)
        self.assertEqual(new_min, 4.433078)
        summary["min"] = {"value": new_min, "corner_id": corner_id}
        summary["worst_case"] = {**summary["min"], "margin": new_min - summary["limits"]["min"]}
        self.report_path.write_text(json.dumps(self.report))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("por-reset-pulse at ff_-40c_2.97v", err)
        self.assertIn(pulse, err)

    def test_binding_pulse_corner_must_match_the_reading_and_the_least_margin(self):
        self.cite("por-reset-pulse")
        pulse = next(m for m in self.report["measurements"] if m["name"] == "m_tpulse_1x_ms")
        original = pulse["worst_case"]
        longest = pulse["max"]
        for wrong in (None, {**longest, "margin": longest["value"] - 1.0},
                      {**original, "value": longest["value"]},
                      {**original, "margin": original["margin"] + 1.0}):
            with self.subTest(worst_case=wrong):
                pulse["worst_case"] = wrong
                self.report_path.write_text(json.dumps(self.report))
                ok, err = self.run_check()
                self.assertFalse(ok)
                self.assertIn("m_tpulse_1x_ms", err)
                self.assertIn("worst_case", err)

    def test_binding_corner_can_tie_at_the_other_limit(self):
        indexed = {cid: {"corner_id": cid, "status": "pass",
                         "measurements": [{"name": "sample", "value": value, "status": "pass"}]}
                   for cid, value in (("low", 2.0), ("high", 8.0))}
        minimum = {"corner_id": "low", "value": 2.0}
        maximum = {"corner_id": "high", "value": 8.0}
        summary = {"name": "sample", "status": "pass", "limits": {"min": 1.0, "max": 9.0},
                   "min": minimum, "max": maximum}
        for point in (minimum, maximum):
            with self.subTest(point=point):
                summary["worst_case"] = {**point, "margin": 1.0}
                check._verify_measurement({"status": "pass"}, indexed, summary, None)

    def test_every_tagged_sibling_needs_one_finite_reading(self):
        name = "m_resetn_at_1v_1vs_mv"  # one of three por-ramp-rate checks
        corner = self.report["corners"][0]
        reading = next(m for m in corner["measurements"] if m["name"] == name)
        others = [m for m in corner["measurements"] if m["name"] != name]
        for bad in ([], [reading, reading], [{**reading, "value": None}], [{**reading, "value": True}]):
            with self.subTest(bad=bad):
                corner["measurements"] = others + bad
                self.report_path.write_text(json.dumps(self.report))
                ok, err = self.run_check()
                self.assertFalse(ok)
                self.assertIn("por-ramp-rate at tt_-40c_2.97v", err)
                self.assertIn(name, err)

    def test_tagged_sibling_cannot_disappear_from_the_report(self):
        self.report["measurements"] = [
            m for m in self.report["measurements"] if m["name"] != "m_resetn_at_1v_1vs_mv"
        ]
        self.report_path.write_text(json.dumps(self.report))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("missing report measurement m_resetn_at_1v_1vs_mv", err)

    def test_ramp_chatter_checks_and_their_inputs_need_a_reading_at_each_corner(self):
        grid = check.testbench.load(self.tb_path.parent).required_grid()
        corner = check.corners.index_envelope_corners(self.report, grid)["sf_27c_3.30v"]
        readings = corner["measurements"]
        for name in ("m_chatter_1vs_us", "m_chatter_10vs_us", "m_chatter_100kvs_us",
                     "m_chatter_1mvs_us", "s1.raw_m_chatter_1mvs_us", "s1.trel4_last"):
            with self.subTest(name=name):
                corner["measurements"] = [m for m in readings if m["name"] != name]
                self.assertEqual(len(corner["measurements"]), len(readings) - 1)
                self.report_path.write_text(json.dumps(self.report))
                ok, err = self.run_check()
                self.assertFalse(ok)
                self.assertIn(name, err)
                self.assertIn("sf_27c_3.30v", err)

    def test_untagged_chatter_limit_applies_to_the_reading_and_live_bench(self):
        grid = check.testbench.load(self.tb_path.parent).required_grid()
        corner = check.corners.index_envelope_corners(self.report, grid)["sf_27c_3.30v"]
        name = "m_chatter_1mvs_us"
        reading = next(m for m in corner["measurements"] if m["name"] == name)
        reading["value"] = 43.38
        self.report_path.write_text(json.dumps(self.report))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn(name, err)
        self.assertIn("sf_27c_3.30v", err)
        self.assertIn("violates", err)

        tb = json.loads(self.tb_path.read_bytes())
        tb["checks"]["chatter_1mvs_us"]["max"] = 50.0
        self.tb_path.write_text(json.dumps(tb))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn(f"request.json measurement {name} disagrees", err)

    def test_replay_is_independent_of_grid_order_and_local_spiceinit(self):
        grid = check.testbench.load(self.tb_path.parent).required_grid()
        with mock.patch.object(check.testbench.Testbench, "required_grid", return_value=grid[::-1]), \
             mock.patch.object(check.klt_batch, "compat_init_lines", side_effect=AssertionError):
            self.assertEqual(self.run_check(), (True, ""))

    def test_replay_preserves_host_init_even_when_it_overlaps_the_deck(self):
        self.cite("por-reset-pulse")
        # Stage an actual request using the submitting host's .spiceinit.
        # The thread and precision lines also come from the harness and deck.
        home_init = self.root / ".spiceinit"
        home_init.write_text("set num_threads=1\nset numdgt=10\nset wnflag=1\n")
        host_lines = check.klt_batch.compat_init_lines(home_init)
        pdk = check.Pdk(self.root / "pdk", "gf180mcuD", "test")
        pdk.ngspice_dir.mkdir(parents=True)
        body_path = self.root / self.report["netlist"]["path"]
        pdk.design_include.write_text(check.klt_batch.archived_design_include(body_path.read_text()))
        manifest_tb = json.loads(self.tb_path.read_bytes())
        changed_tb = {**manifest_tb, "analyses": ["set numdgt=7", *manifest_tb["analyses"]]}
        self.tb_path.write_text(json.dumps(changed_tb))
        # The old request lacks the new bench control.
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("request.json options disagrees", err)

        tb = check.testbench.load(self.tb_path)
        grid = tb.required_grid()
        with mock.patch.object(check.klt_batch, "compat_init_lines", return_value=host_lines):
            submitted = check.runner.stage_batch_envelope(
                tb, pdk, grid, self.root / "decks",
                check.klt_batch.BatchConfig(pdk, self.root), "submitted",
            )
        self.assertEqual(submitted.request["options"]["ngspice_init"],
                         ["set num_threads=1", "set numdgt=10", "set wnflag=1",
                          "set noaskquit", "set numdgt=7"])
        netlist = submitted.path.with_name("body.spice")
        with mock.patch.object(check.klt_batch, "compat_init_lines", side_effect=AssertionError):
            replay = check._replay_sim_request(tb, grid, netlist, submitted.request)
            self.assertEqual(replay.request, submitted.request)
            # Removing the bench's own command must still change the replay.
            self.tb_path.write_text(json.dumps(manifest_tb))
            replay = check._replay_sim_request(check.testbench.load(self.tb_path), grid,
                                               netlist, submitted.request)
            self.assertNotEqual(replay.request["options"], submitted.request["options"])

    def test_legacy_replay_with_host_commands_after_the_thread_setting(self):
        self.cite("por-reset-pulse")
        request = json.loads(self.request_path.read_bytes())
        init = request["options"]["ngspice_init"]
        init.insert(1, "set wnflag=1")
        tb = check.testbench.load(self.tb_path)
        body = self.root / self.report["netlist"]["path"]
        replay = check._replay_sim_request(tb, tb.required_grid(), body, request)
        self.assertEqual(replay.request["options"], request["options"])

        # If the host supplied the entire deck preamble too, its boundary is
        # ambiguous in the old format. An explicit host input resolves it.
        init.remove("set wnflag=1")
        init.append("set wnflag=1")
        replay = check._replay_sim_request(tb, tb.required_grid(), body, request, legacy_init=init)
        self.assertEqual(replay.request["options"], request["options"])

    def test_live_stimulus_and_solver_options_must_reproduce_the_staged_deck(self):
        self.cite("por-vth-rise")
        tb = json.loads(self.tb_path.read_bytes())
        for key, value, changed_card in (
            ("params", {**tb["params"], "dvdd_dt_v_per_s": 407.5}, ".param dvdd_dt_v_per_s=407.5"),
            ("options", [*tb["options"], "method=gear"], ".options method=gear"),
        ):
            with self.subTest(key=key):
                self.tb_path.write_text(json.dumps({**tb, key: value}))
                ok, err = self.run_check()
                self.assertFalse(ok)
                self.assertIn("body.spice disagrees with por-vth/testbench/tb.json", err)
                self.assertIn(changed_card, err)

    def test_recorded_request_is_required_and_pinned(self):
        self.cite("por-reset-pulse")
        data = self.request_path.read_bytes()
        self.request_path.unlink()
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("request.json", err)
        self.request_path.write_bytes(data + b"\n")
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("request_content_hash", err)

    def test_repinning_a_restaged_request_cannot_reuse_the_fleet_report(self):
        for legacy in (True, False):
            with self.subTest(legacy=legacy):
                self.cite("por-reset-pulse")
                manifest_path = self.root / MANIFEST
                manifest = json.loads(manifest_path.read_bytes())
                entry = manifest["evidence"]["5"][0]
                request = json.loads(self.request_path.read_bytes())
                body = self.root / self.report["netlist"]["path"]
                tb = check.testbench.load(self.tb_path)
                grid = tb.required_grid()
                if not legacy:
                    # An otherwise identical result in the new archive format.
                    replay = check._replay_sim_request(tb, grid, body, request)
                    unit = replay.units[0]
                    record = body.parent.with_name("request-bound-envelope")
                    self.request_path = check.klt_batch._write_staged_request(
                        unit.body, request, record, host_init=unit.host_init)
                    self.report_path = record / "report.json"
                    deck_member = next(m for m in self.closure if m["path"] == self.report["netlist"]["path"])
                    body = record / "body.spice"
                    deck_member["path"] = self.report["netlist"]["path"] = str(body.relative_to(self.root))
                    digest = check.sha256_file(body)
                    deck_member["sha256"] = digest.removeprefix("sha256:")
                    entry["content_hash"] = self.report["provenance"]["input"]["content_hash"] = digest
                    entry["file"] = str(self.report_path.relative_to(self.root))
                    entry["request_content_hash"] = check.sha256_file(self.request_path)
                    self.report_path.write_text(json.dumps(self.report))
                    manifest_path.write_text(json.dumps(manifest))
                self.assertEqual(self.run_check(), (True, ""))

                # Change only the sample time. The executable deck still
                # matches and the replacement request agrees with the bench.
                analysis = "meas tran vasrt1 find v(resetn1) at=0.9m"
                self.tb_path.write_text(self.tb_path.read_text().replace(analysis, analysis.replace("0.9m", "19.5m")))
                replay = check._replay_sim_request(check.testbench.load(self.tb_path), grid, body, request)
                self.assertNotEqual(request["analysis_steps"], replay.request["analysis_steps"])
                self.request_path.write_text(json.dumps(replay.request, indent=2) + "\n")
                entry["request_content_hash"] = check.sha256_file(self.request_path)
                manifest_path.write_text(json.dumps(manifest))
                ok, err = self.run_check()
                self.assertFalse(ok)
                self.assertIn("reviewed legacy pair" if legacy else "executed request.json digest", err)

    def test_legacy_pair_binds_the_reviewed_report_bytes(self):
        self.report_path.write_bytes(self.report_path.read_bytes() + b"\n")
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("reviewed legacy pair", err)

    def test_live_sampling_window_and_measurement_expression_must_match(self):
        self.cite("por-iq")
        tb = json.loads(self.tb_path.read_bytes())
        changed = copy.deepcopy(tb)
        original = "meas tran iq_pre avg i(vsup) from=1.5m to=1.9m"
        changed["analyses"][changed["analyses"].index(original)] = original.replace("1.5m to=1.9m", "28m to=30m")
        for changed_tb in (changed, {**tb, "measure": {**tb["measure"], "iq_por_ua": "-iq_post*1e6"}}):
            with self.subTest(measure=changed_tb["measure"]["iq_por_ua"]):
                self.tb_path.write_text(json.dumps(changed_tb))
                ok, err = self.run_check()
                self.assertFalse(ok)
                self.assertIn("request.json analysis_steps", err)
                self.assertIn("temp-accuracy-vt/testbench/tb.json", err)

    def test_models_require_the_live_source_bench_without_a_direct_citation(self):
        self.cite("temp-iq")
        manifest = json.loads(check.MANIFEST.read_bytes())
        entries = [entry for entry in manifest["evidence"]["5"]
                   if entry["file"].startswith("signoff/evidence/model-run/")]
        self.assertCountEqual(
            [entry["rows"] for entry in entries],
            [["temp-accuracy-trimmed"], ["temp-supply-sensitivity"]],
        )
        for entry in entries:
            path = self.root / entry["file"]
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO_ROOT / entry["file"], path)
        manifest_path = self.root / MANIFEST
        direct = json.loads(manifest_path.read_bytes())["evidence"]["5"]
        for citations in (entries, [*entries, *direct]):
            manifest_path.write_text(json.dumps({"evidence": {"5": citations}}))
            with mock.patch.object(check, "_replay_sim_request", wraps=check._replay_sim_request) as replay:
                self.assertEqual(self.run_check(), (True, ""))
                replay.assert_called_once()

        manifest_path.write_text(json.dumps({"evidence": {"5": entries}}))
        fragment = check.testbench.load(self.tb_path).netlist
        for path, diagnostic in (
            (self.request_path, "reviewed legacy pair"),
            (self.report_path, "provenance.input.content_hash"),
            (fragment, f"{fragment.relative_to(self.root)} changed since the simulation"),
        ):
            with self.subTest(path=path):
                data = path.read_bytes()
                path.write_bytes(data + b"\n")
                ok, err = self.run_check()
                self.assertFalse(ok)
                self.assertIn(diagnostic, err)
                path.write_bytes(data)

        original = self.tb_path.read_text()
        card = "vptat_post find v(ptat) at=30m"
        self.assertIn(card, original)
        self.tb_path.write_text(original.replace(card, card.replace("30m", "1.7m")))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn(str(self.report_path.relative_to(self.root)), err)
        self.assertIn("request.json analysis_steps", err)
        self.assertIn("temp-accuracy-vt/testbench/tb.json", err)

    def test_cannot_substitute_another_requested_output(self):
        self.cite("por-reset-pulse")
        request = json.loads(self.request_path.read_bytes())
        pulse = next(m for m in request["measurements"] if m["name"] == "m_tpulse_1x_ms")
        pulse["expr"] = "s1.raw_m_tpulse_3x_ms"
        self.request_path.write_text(json.dumps(request))
        manifest_path = self.root / MANIFEST
        manifest = json.loads(manifest_path.read_bytes())
        manifest["evidence"]["5"][0]["request_content_hash"] = check.sha256_file(self.request_path)
        manifest_path.write_text(json.dumps(manifest))
        ok, err = self.run_check()
        self.assertFalse(ok)
        self.assertIn("request.json measurement m_tpulse_1x_ms", err)

    def test_missing_deck_is_refused(self):
        (self.root / self.report["netlist"]["path"]).unlink()
        self.assertFalse(self.run_check()[0])


class GraderSelectionTest(unittest.TestCase):
    """--klt / --klt-pin: the grader is selectable, the read-only gate's
    warning stays a warning, and --regen refuses every grader but the pin."""

    def stub(self, version_line: str) -> str:
        """A stand-in grader that prints ``version_line``, logging every launch
        beside itself so ``launches`` can count how often it was run."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        exe, log = tmp / "klt", tmp / "launches"
        exe.write_text(f'#!/bin/sh\necho run >> "{log}"\necho "{version_line}"\n')
        exe.chmod(0o755)
        return str(exe)

    def launches(self, exe: str) -> int:
        """How many times the stub at ``exe`` has been run."""
        log = Path(exe).parent / "launches"
        return len(log.read_text().splitlines()) if log.exists() else 0

    def run_pin_check(self, klt):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ret = check.check_toolchain_pin(klt)
        return ret, out.getvalue(), err.getvalue()

    def run_main(self, argv, **patches):
        """check.main(argv) with stderr captured and `patches` applied to check."""
        err = io.StringIO()
        with contextlib.ExitStack() as stack:
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(check, name, value))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(err))
            ret = check.main(argv)
        return ret, err.getvalue()

    def test_stub_executable_is_used_not_bare_klt(self):
        (pinned, actual), _, err = self.run_pin_check(self.stub("klt 9.9.9"))
        self.assertEqual(actual, "klt 9.9.9")
        self.assertEqual(
            pinned, json.loads(check.TOOLCHAIN.read_text())["klt"]["version"]
        )
        self.assertIn("'klt 9.9.9'", err)

    def test_mismatch_warns_classifies_and_names_remedy(self):
        _, _, err = self.run_pin_check(self.stub("klt 9.9.9"))
        self.assertTrue(err.startswith("warn"))
        self.assertIn("NOT affected", err)
        self.assertIn("--regen refuses this grader", err)
        self.assertIn("--klt-pin", err)

    def test_match_is_ok_and_silent_on_stderr(self):
        pinned = json.loads(check.TOOLCHAIN.read_text())["klt"]["version"]
        ret, out, err = self.run_pin_check(self.stub(pinned))
        self.assertEqual(ret, (pinned, pinned))
        self.assertIn("ok   grader is the pinned", out)
        self.assertEqual(err, "")

    def test_run_grader_uses_given_executable(self):
        exe = self.stub("klt x")
        with contextlib.redirect_stderr(io.StringIO()):
            report, ran = check.run_grader(exe)
        # The stub emits no JSON, so output is rejected -- proving it was run.
        self.assertFalse(ran)
        self.assertEqual(report, {})

    def test_pinned_klt_writes_uvx_wrapper(self):
        path = Path(check.pinned_klt("0.9.1"))
        self.addCleanup(shutil.rmtree, path.parent, True)
        self.assertIn('uvx --from "klayout-tools==0.9.1" klt', path.read_text())
        self.assertTrue(path.stat().st_mode & 0o100)

    def test_malformed_version_rejected(self):
        for bad in ("0.9.1; touch x", "", "$(x)", "v0.9.1"):
            with self.assertRaises(ValueError):
                check.pinned_klt(bad)

    def test_toolchain_pin_is_single_sourced(self):
        self.assertEqual(
            check.toolchain_pin_version(),
            json.loads(check.TOOLCHAIN.read_text())["klt"]["release"]["package_version"],
        )

    def test_cli_rejects_both_flags_and_bad_pin(self):
        for argv in (["--klt", "x", "--klt-pin"], ["--klt-pin", "0;x"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                check.main(argv)
            self.assertEqual(cm.exception.code, 2)

    def test_missing_executable_gives_guidance_not_traceback(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(check.main(["--klt", "/nonexistent/klt"]), 1)
        self.assertIn("not on PATH", err.getvalue())

    # The hand-typed literal check.py falls back to when toolchain.json
    # cannot supply klt.install.
    FALLBACK_INSTALL = "uv tool install --force 'klayout-tools[yield]==0.9.1'"

    def toolchain(self, text: str | None) -> Path:
        """A temp file to stand in for check.TOOLCHAIN (None = don't write it)."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        path = tmp / "toolchain.json"
        if text is not None:
            path.write_text(text)
        return path

    def run_missing_klt(self) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            ret = check.main(["--klt", "/nonexistent/klt"])
        return ret, err.getvalue()

    def test_install_hint_is_read_from_toolchain_json(self):
        toolchain = self.toolchain(
            json.dumps(
                {"klt": {"install": "uv tool install --force 'klt==9.9.9-hint'"}}
            )
        )
        with mock.patch.object(check, "TOOLCHAIN", toolchain):
            ret, err = self.run_missing_klt()
        self.assertEqual(ret, 1)
        self.assertIn("klt==9.9.9-hint", err)

    def test_changed_install_value_changes_output(self):
        toolchain = self.toolchain(json.dumps({"klt": {"install": "hint-one"}}))
        with mock.patch.object(check, "TOOLCHAIN", toolchain):
            _, first = self.run_missing_klt()
            toolchain.write_text(json.dumps({"klt": {"install": "hint-two"}}))
            _, second = self.run_missing_klt()
        self.assertIn("hint-one", first)
        self.assertIn("hint-two", second)
        self.assertNotIn("hint-one", second)

    def test_unreadable_or_malformed_toolchain_prints_fallback_hint(self):
        for label, text in (
            ("missing file", None),
            ("malformed JSON", "{not json"),
            ("lacks klt.install", json.dumps({"klt": {}})),
            ("klt is a string", json.dumps({"klt": "not-a-mapping"})),
            ("top-level list", json.dumps(["not-a-mapping"])),
        ):
            with self.subTest(case=label):
                toolchain = self.toolchain(text)
                with mock.patch.object(check, "TOOLCHAIN", toolchain):
                    ret, err = self.run_missing_klt()
                self.assertEqual(ret, 1)
                self.assertIn(self.FALLBACK_INSTALL, err)

    # Valid JSON of the wrong shape raises TypeError ("string indices must be
    # integers" / "list indices must be integers or slices"), which a
    # (OSError, ValueError, KeyError) tuple does not catch -- the gap Judge
    # flagged on PR #585.
    WRONG_SHAPE_PAYLOADS = (
        ("klt is a string", json.dumps({"klt": "not-a-mapping"})),
        ("top-level list", json.dumps(["not-a-mapping"])),
    )

    def test_wrong_shape_toolchain_warns_instead_of_traceback(self):
        for label, text in self.WRONG_SHAPE_PAYLOADS:
            with self.subTest(case=label):
                stub = self.stub("klt 9.9.9")
                with mock.patch.object(check, "TOOLCHAIN", self.toolchain(text)):
                    ret, _, err = self.run_pin_check(stub)
                self.assertEqual(ret, (None, None))
                self.assertTrue(err.startswith("warn"))
                self.assertIn("no readable klt version pin", err)
                self.assertEqual(self.launches(stub), 0)

    def test_pin_version_raises_on_wrong_shape_so_the_cli_can_format_it(self):
        # Deliberate: a version pin has no last-known literal to fall back to,
        # and silently grading with a stale pin would be worse than refusing.
        # The --klt-pin caller catches TypeError and turns it into a clean
        # parser.error (next test).
        for label, text in self.WRONG_SHAPE_PAYLOADS:
            with self.subTest(case=label):
                with mock.patch.object(check, "TOOLCHAIN", self.toolchain(text)):
                    with self.assertRaises(TypeError):
                        check.toolchain_pin_version()

    def test_wrong_shape_toolchain_gives_cli_error_not_traceback(self):
        for label, text in self.WRONG_SHAPE_PAYLOADS:
            with self.subTest(case=label):
                err = io.StringIO()
                with mock.patch.object(check, "TOOLCHAIN", self.toolchain(text)):
                    with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                        check.main(["--klt-pin"])
                self.assertEqual(cm.exception.code, 2)
                self.assertIn("--klt-pin:", err.getvalue())

    def test_fallback_literal_matches_toolchain_json_install(self):
        self.assertEqual(
            json.loads(check.TOOLCHAIN.read_text())["klt"]["install"],
            self.FALLBACK_INSTALL,
        )

    # --- --regen writes nothing unless the grader is the pin (#831) ---

    def run_regen_gate(self, klt):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            ok = check.check_regen_grader(klt)
        return ok, err.getvalue()

    def test_regen_gate_refuses_off_pin_grader_and_names_remedy(self):
        ok, err = self.run_regen_gate(self.stub("klt 9.9.9"))
        self.assertFalse(ok)
        self.assertIn("FAIL --regen needs the pinned grader", err)
        self.assertIn("'klt 9.9.9'", err)
        self.assertIn("python3 signoff/check.py --klt-pin --regen", err)

    def test_regen_gate_accepts_the_pinned_grader_silently(self):
        pinned = json.loads(check.TOOLCHAIN.read_text())["klt"]["version"]
        ok, err = self.run_regen_gate(self.stub(pinned))
        self.assertTrue(ok)
        self.assertEqual(err, "")

    def test_regen_gate_refuses_when_the_pin_is_unreadable(self):
        for label, text in (
            ("missing file", None),
            ("malformed JSON", "{not json"),
            ("lacks klt.version", json.dumps({"klt": {}})),
            *self.WRONG_SHAPE_PAYLOADS,
        ):
            with self.subTest(case=label):
                with mock.patch.object(check, "TOOLCHAIN", self.toolchain(text)):
                    ok, err = self.run_regen_gate(self.stub("klt 9.9.9"))
                self.assertFalse(ok)
                self.assertIn("no readable klt version pin", err)
                self.assertIn("Nothing was written", err)

    def test_main_regen_refuses_off_pin_before_anything_is_written(self):
        # Every writer main() can reach is mocked, so a broken gate fails
        # this test instead of rewriting the working tree's evidence.
        stub = self.stub("klt 9.9.9")
        regen = mock.Mock(return_value=True)
        grader = mock.Mock(return_value=({}, True))
        report = mock.MagicMock()
        pin_reads = mock.Mock(wraps=check.pinned_grader_version)
        ret, err = self.run_main(
            ["--klt", stub, "--regen"],
            regen_anchored_evidence=regen,
            run_grader=grader,
            REPORT=report,
            pinned_grader_version=pin_reads,
        )
        self.assertEqual(ret, 1)
        self.assertFalse(regen.called)
        self.assertFalse(grader.called)
        report.write_text.assert_not_called()
        self.assertIn("FAIL --regen needs the pinned grader", err)
        self.assertIn("python3 signoff/check.py --klt-pin --regen", err)
        self.assertEqual(pin_reads.call_count, 1)
        self.assertEqual(self.launches(stub), 1)

    def test_main_regen_with_unreadable_pin_refuses_without_probing_the_grader(self):
        stub = self.stub("klt 9.9.9")
        regen = mock.Mock(return_value=True)
        grader = mock.Mock(return_value=({}, True))
        report = mock.MagicMock()
        pin_reads = mock.Mock(wraps=check.pinned_grader_version)
        with mock.patch.object(check, "TOOLCHAIN", self.toolchain(None)):
            ret, err = self.run_main(
                ["--klt", stub, "--regen"],
                regen_anchored_evidence=regen,
                run_grader=grader,
                REPORT=report,
                pinned_grader_version=pin_reads,
            )
        self.assertEqual(ret, 1)
        self.assertIn("warn toolchain.json: no readable klt version pin", err)
        self.assertIn("FAIL --regen needs the pinned grader", err)
        self.assertIn("Nothing was written", err)
        self.assertFalse(regen.called)
        self.assertFalse(grader.called)
        report.write_text.assert_not_called()
        self.assertEqual(pin_reads.call_count, 1)
        self.assertEqual(self.launches(stub), 0)

    def test_main_regen_refuses_invalid_simulation_evidence_before_writing(self):
        pinned = json.loads(check.TOOLCHAIN.read_text())["klt"]["version"]
        regen = mock.Mock(return_value=True)
        grader = mock.Mock(return_value=({}, True))
        report = mock.MagicMock()
        ret, _ = self.run_main(
            ["--klt", self.stub(pinned), "--regen"],
            check_sim_input_freshness=lambda root, entries: False,
            regen_anchored_evidence=regen,
            run_grader=grader,
            REPORT=report,
        )
        self.assertEqual(ret, 1)
        regen.assert_not_called()
        grader.assert_not_called()
        report.write_text.assert_not_called()

    def test_main_refuses_uncited_missing_item5_row_before_grading_or_writing(self):
        pinned = json.loads(check.TOOLCHAIN.read_text())["klt"]["version"]
        stub = self.stub(pinned)
        missing = "test-uncited-measurement"
        with mock.patch.dict(check.inventories.ROW_BASIS, {
            missing: {"kind": check.inventories.MEASURED},
        }):
            for flags in ([], ["--regen"]):
                with self.subTest(flags=flags):
                    regen = mock.Mock(return_value=True)
                    grader = mock.Mock(return_value=({}, False))
                    report = mock.MagicMock()
                    ret, err = self.run_main(
                        ["--klt", stub, *flags], REPORT=report,
                        regen_anchored_evidence=regen, run_grader=grader,
                    )
                    self.assertEqual(ret, 1)
                    self.assertIn(f"missing row IDs: {missing}", err)
                    regen.assert_not_called()
                    grader.assert_not_called()
                    report.write_text.assert_not_called()

    def test_main_refuses_item5_aliases_before_grading_or_writing(self):
        pinned = json.loads(check.TOOLCHAIN.read_text())["klt"]["version"]
        stub = self.stub(pinned)
        for section, alias in (("spec_rows", "5.analog"), ("spec_rows", "05"),
                               ("spec_rows", "05.analog"), ("evidence", "5.analog")):
            manifest = json.loads(check.MANIFEST.read_bytes())
            if section == "spec_rows":
                manifest[section][alias] = [
                    row for row in manifest[section]["5"] if "gap" not in row
                ]
            else:
                manifest[section][alias] = manifest[section].pop("5")
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "block-manifest.json"
                path.write_text(json.dumps(manifest))
                for flags in ([], ["--regen"]):
                    with self.subTest(section=section, key=alias, flags=flags):
                        regen = mock.Mock(return_value=True)
                        grader = mock.Mock(return_value=({}, False))
                        report = mock.MagicMock()
                        ret, err = self.run_main(
                            ["--klt", stub, *flags], MANIFEST=path, REPORT=report,
                            regen_anchored_evidence=regen, run_grader=grader,
                        )
                        self.assertEqual(ret, 1)
                        self.assertIn(f"{section}[{alias!r}]", err)
                        regen.assert_not_called()
                        grader.assert_not_called()
                        report.write_text.assert_not_called()

    def test_main_regen_reaches_the_write_with_the_pinned_grader(self):
        pinned = json.loads(check.TOOLCHAIN.read_text())["klt"]["version"]
        stub = self.stub(pinned)
        regen = mock.Mock(return_value=True)
        # `unmet` item 7 satisfies the owed-PEX gate while a re-run is declared.
        candidate = {"tier": "T1", "items": [{"id": 7, "status": "unmet"}]}
        grader = mock.Mock(return_value=(candidate, True))
        report = mock.MagicMock()
        pin_reads = mock.Mock(wraps=check.pinned_grader_version)
        ret, err = self.run_main(
            ["--klt", stub, "--regen"],
            regen_anchored_evidence=regen,
            run_grader=grader,
            REPORT=report,
            pinned_grader_version=pin_reads,
        )
        self.assertEqual(ret, 0)
        self.assertEqual(err, "")
        self.assertTrue(regen.called)
        self.assertEqual(grader.call_args.args, (stub,))
        report.write_text.assert_called_once()
        self.assertEqual(pin_reads.call_count, 1)
        self.assertEqual(self.launches(stub), 1)

    def test_main_regen_keeps_the_report_when_owed_item7_grades_met(self):
        pinned = json.loads(check.TOOLCHAIN.read_text())["klt"]["version"]
        tmp = Path(tempfile.mkdtemp(dir=REPO_ROOT / "signoff"))
        self.addCleanup(shutil.rmtree, tmp, True)
        owed, report = tmp / "owed.json", tmp / "tier-report.json"
        owed.write_text("{}")
        before = json.dumps({"items": [{"id": 7, "status": "unmet"}]})
        report.write_text(before)
        candidate = {"items": [{"id": 7, "status": "met"}]}
        ret, err = self.run_main(
            ["--klt", self.stub(pinned), "--regen"],
            regen_anchored_evidence=lambda: True,
            check_pex_input_freshness=lambda: True,
            run_grader=lambda klt: (candidate, True),
            REPORT=report,
            PEX_OWED=str(owed),
        )
        self.assertEqual(ret, 1)
        self.assertIn("item 7", err)
        self.assertEqual(report.read_text(), before)

    def test_read_only_gate_warns_on_off_pin_grader_without_failing(self):
        committed = json.loads(check.REPORT.read_text())
        stub = self.stub("klt 9.9.9")
        ret, err = self.run_main(
            ["--klt", stub], run_grader=lambda klt: (committed, True)
        )
        self.assertEqual(ret, 0)
        self.assertIn("warn grader is 'klt 9.9.9'", err)
        self.assertNotIn("FAIL", err)
        self.assertEqual(self.launches(stub), 1)


class CharacterizationProsePinTest(unittest.TestCase):
    def test_item8_links_to_the_envelope_or_quotes_the_current_spec_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            spec = root / "spec/target-spec.md"
            readme = root / "signoff/README.md"
            spec.parent.mkdir()
            readme.parent.mkdir()
            spec.write_text("first revision\n")
            previous = check.sha256_file(spec)
            spec.write_text("second revision\n")
            current = check.sha256_file(spec)
            prefix_length = len("sha256:") + 8

            envelope_link = "[envelope](evidence/characterization-report.json)"
            for quote, expected in (
                (envelope_link, True),
                ("[envelope](evidence/other.json)", False),
                (f"{envelope_link} `{previous}`", False),
                (current, True),
                (current[:prefix_length] + "…", True),
                (previous[:prefix_length] + "…", False),
                (current[:prefix_length], False),
                ("", False),
            ):
                with self.subTest(quote=quote):
                    # A correct digest elsewhere cannot satisfy the item 8 row.
                    readme.write_text(
                        f"| 8 | Characterization report | {quote} |\n\n"
                        f"| 8 | Other table | `{current}` |\n"
                    )
                    with contextlib.redirect_stderr(io.StringIO()) as err:
                        ok = check.check_characterization_prose_pin(root)
                    self.assertEqual(ok, expected, err.getvalue())
                    if not expected:
                        self.assertIn("item 8", err.getvalue())
                        self.assertIn(current, err.getvalue())


class ProseCountTest(unittest.TestCase):
    """No document restates the graded T1 verdict as a hand-written aggregate."""

    # The exact sentences `main` carried at 7e3fd861, which drifted from
    # tier-report.json's `t1_met_count: 8` without anything noticing.
    STALE_README = (
        "The verdict today is **`tier: null` — 9 of 11 items met** "
        "(items 5 and 6 unmet)."
    )
    STALE_HEADING = "## The current verdict: `tier: null`, 9 of 11 items met"
    # PR #490's hand-correction: right today, and still exactly the thing
    # that goes stale next time an item moves.
    CORRECTED_README = (
        "The verdict today is **`tier: null` — 8 of 11 T1 items met** "
        "(items 5, 6 and 7 unmet)."
    )

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for rel in check.PROSE_COUNT_DOCS + ("signoff/tier-report.json",):
            dst = self.tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO_ROOT / rel, dst)

    def run_check(self) -> tuple[bool, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ok = check.check_prose_counts(self.tmp)
        return ok, err.getvalue()

    def append(self, rel: str, text: str) -> None:
        path = self.tmp / rel
        path.write_text(path.read_text() + "\n" + text + "\n")

    def assert_fails(self, *needles):
        ok, err = self.run_check()
        self.assertFalse(ok, err)
        for needle in needles:
            self.assertIn(needle, err)
        return err

    def assert_passes(self):
        ok, err = self.run_check()
        self.assertTrue(ok, err)

    def test_committed_tree_passes(self):
        self.assertTrue(check.check_prose_counts())

    def test_copy_passes(self):
        self.assert_passes()

    def test_stale_readme_sentence_fails(self):
        self.append("README.md", self.STALE_README)
        self.assert_fails("README.md", "9 of 11 items")

    def test_stale_signoff_heading_fails(self):
        self.append("signoff/README.md", self.STALE_HEADING)
        self.assert_fails("signoff/README.md", "9 of 11 items")

    def test_corrected_count_still_fails(self):
        """A right-today count is still an aggregate in prose."""
        self.append("README.md", self.CORRECTED_README)
        self.assert_fails("8 of 11 T1 items")

    def test_bare_fraction_over_item_total_fails(self):
        """The #145 comparison paragraph's form, with no "items" nearby."""
        self.append("signoff/README.md", "**9 of 11 is a lower number.**")
        self.assert_fails("9 of 11")

    def test_slash_form_fails(self):
        self.append("README.md", "The block sits at 8/11 items met.")
        self.assert_fails("8/11 items")

    def test_item_total_is_read_from_the_report(self):
        """The bare-fraction leg tracks tier-report.json, not a hand-typed total.

        A total copied into the checker would rot exactly like the prose
        aggregates this check forbids: when the checklist grows an item, the
        report moves to 12 and prose saying "9 of 12" must start failing.
        """
        report = self.tmp / "signoff" / "tier-report.json"
        data = json.loads(report.read_text())
        data["t1_item_count"] = 12
        report.write_text(json.dumps(data))
        self.append("signoff/README.md", "**9 of 12 is a lower number.**")
        self.assert_fails("9 of 12")
        # Against the new total, the old total's fraction is no longer an
        # aggregate -- and must not fail.
        shutil.copy(REPO_ROOT / "signoff/README.md", self.tmp / "signoff/README.md")
        self.append("README.md", "**8 of 11 is a lower number.**")
        self.assert_passes()

    def test_unreadable_report_drops_only_the_bare_fraction_leg(self):
        """Without a report the counted leg still polices prose."""
        (self.tmp / "signoff" / "tier-report.json").unlink()
        self.append("README.md", "**9 of 11 is a lower number.**")
        self.assert_passes()
        self.append("signoff/README.md", "9 of 11 items met today.")
        self.assert_fails("9 of 11 items")

    def test_unmet_enumeration_fails(self):
        self.append("signoff/README.md", "Items 5, 6 and 7 are unmet.")
        self.assert_fails("Items 5, 6 and 7 are unmet")

    def test_failure_names_the_report(self):
        self.append("README.md", self.STALE_README)
        self.assert_fails("signoff/tier-report.json")

    def test_historical_ten_of_ten_survives(self):
        """#145's hand-read is history, not a verdict aggregate."""
        self.assertIn("10/10 pass", (self.tmp / "signoff/README.md").read_text())
        self.assert_passes()

    def test_legitimate_ratios_survive(self):
        """Measurement ratios and deck layer numbers are not verdict counts."""
        self.append(
            "signoff/README.md",
            "145/145 nets, 239/239 devices, 6/6 pins; 30/81 points; 48 of 9153 "
            "rows; layers 117/5, 117/10, 110/5, 34/10; items 1/2/9/10; "
            "500/500 samples; closing at **10/10 pass**.",
        )
        self.assert_passes()

    def test_single_item_verdict_prose_survives(self):
        """Per-item prose is the disclosure this repo wants, not an aggregate."""
        self.append(
            "signoff/README.md",
            "Item 7 grades `unmet` / `check_failed`, and item 6 is `unmet` too.",
        )
        self.assert_passes()

    def test_structural_item_lists_survive(self):
        """Items 1, 2, 9 and 10 are named constantly; that is not a verdict."""
        self.append(
            "signoff/README.md",
            "Items 1, 2, 9 and 10 are claims about what a repository contains, "
            "and the hash items 3, 4 and 11 pin is the committed GDS.",
        )
        self.assert_passes()

    def test_missing_document_fails(self):
        (self.tmp / "README.md").unlink()
        self.assert_fails("README.md", "unreadable")

    def test_both_documents_are_checked(self):
        ok, _ = self.run_check()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            check.check_prose_counts(self.tmp)
        for rel in ("README.md", "signoff/README.md"):
            self.assertIn(rel, out.getvalue())
        self.assertTrue(ok)


LVS_CELLS = [
    "temp_por_top",
    "bias_core",
    "por_output_chain",
    "temp_core",
    "por_comparator",
    "por_comparator_bias_okb_inv",
]


class LvsProseCountsTest(unittest.TestCase):
    """Quoted `N devices|nets|pins` counts are policed against lvs.json."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for rel in check.LVS_PROSE_DOCS:
            dst = self.tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO_ROOT / rel, dst)
        for cell in LVS_CELLS:
            rel = f"layout/reports/{cell}/lvs.json"
            dst = self.tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO_ROOT / rel, dst)

    def run_check(self) -> tuple[bool, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ok = check.check_lvs_prose_counts(self.tmp)
        return ok, err.getvalue()

    def assert_fails(self, *needles):
        ok, err = self.run_check()
        self.assertFalse(ok, err)
        for needle in needles:
            self.assertIn(needle, err)

    def edit_doc(self, rel, old, new):
        path = self.tmp / rel
        path.write_text(path.read_text().replace(old, new, 1))

    def test_committed_tree_passes(self):
        self.assertTrue(check.check_lvs_prose_counts())

    def test_copy_passes(self):
        ok, err = self.run_check()
        self.assertTrue(ok, err)

    def test_drifted_count_fails(self):
        self.edit_doc(
            "layout/README.md",
            "), 136 nets, 5 pins |",
            "), 145 nets, 6 pins |",
        )
        self.assert_fails(
            "layout/README.md:",
            "temp_por_top",
            "'145 nets'",
            "136 nets",
            "'6 pins'",
            "5 pins",
        )

    def test_ratio_second_number_mismatch_fails(self):
        self.edit_doc("layout/README.md", "136/136 nets", "136/145 nets")
        self.assert_fails("'136/145 nets'", "136 nets")

    def test_root_readme_drifted_count_fails(self):
        self.edit_doc("README.md", "239 devices\nand 136 nets", "239 devices\nand 143 nets")
        self.assert_fails("README.md:", "temp_por_top", "'143 nets'", "136 nets")

    def test_root_readme_unbound_count_fails_closed(self):
        path = self.tmp / "README.md"
        path.write_text("scratch: 7 pins quoted before any report citation.\n" + path.read_text())
        self.assert_fails("README.md:", "'7 pins'", "no preceding layout/reports/")

    def test_unbindable_count_fails_closed(self):
        path = self.tmp / "layout/README.md"
        path.write_text("scratch: 7 pins quoted before any report citation.\n" + path.read_text())
        self.assert_fails("'7 pins'", "no preceding layout/reports/")

    def test_unallowlisted_historical_count_fails(self):
        self.edit_doc(
            "layout/README.md",
            "**50 devices** — all of them",
            "50 devices, every one of them",
        )
        self.assert_fails(
            "'50 devices'",
            "no preceding layout/reports/",
            "no longer appears",
        )

    def test_allowlist_anchor_shielding_nothing_fails(self):
        saved = check.LVS_HISTORICAL_ALLOWLIST
        check.LVS_HISTORICAL_ALLOWLIST = saved + [
            ("layout/README.md", "Recorded result", "synthetic anchor")
        ]
        self.addCleanup(setattr, check, "LVS_HISTORICAL_ALLOWLIST", saved)
        self.assert_fails("shields", "no quoted count")


class TapDistanceDisclosureTest(unittest.TestCase):
    """Item 3's per-point tap-distance disclosure is policed against its report.

    The committed report passes every island. The branch that polices a
    *failing* report -- one table row per failing island, each carrying the
    report's own figures -- is exercised on a copy of the report restored to
    the two islands it failed before #733, disclosed by a scratch item 3
    written for it.
    """

    #: The report as it read before #733, per failing island: its measured
    #: maximum, that figure's lower bound, and how many violations it carried.
    FAILING = {3: (41.201, 41.148, 2), 4: (29.001, 28.963, 4)}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.doc = check.TAP_DISTANCE_DOC
        self.report = check.TAP_DISTANCE_REPORT
        for rel in (self.doc, self.report, check.TAP_DISTANCE_GDS):
            dst = self.tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO_ROOT / rel, dst)

    def run_check(self) -> tuple[bool, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ok = check.check_tap_distance_disclosure(self.tmp)
        return ok, err.getvalue()

    def assert_fails(self, *needles):
        ok, err = self.run_check()
        self.assertFalse(ok, err)
        for needle in needles:
            self.assertIn(needle, err)

    def assert_passes(self):
        ok, err = self.run_check()
        self.assertTrue(ok, err)

    def edit_doc(self, old, new):
        path = self.tmp / self.doc
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new))

    def edit_report(self, fn):
        path = self.tmp / self.report
        data = json.loads(path.read_text())
        fn(data)
        path.write_text(json.dumps(data))

    def islands(self) -> list[dict]:
        return json.loads((self.tmp / self.report).read_text())["islands"]

    @staticmethod
    def as_passing(data):
        """Every island inside the limit: the committed report's own state."""
        data["status"] = "pass"
        data["violation_count"] = 0
        data["violations"] = []
        for island in data["islands"]:
            island["status"] = "pass"

    @classmethod
    def as_failing(cls, data):
        """The report as it read before #733: two islands over the limit."""
        cls.as_passing(data)
        data["status"] = "fail"
        data["violations"] = [
            {"rule": "tap_distance.too_far", "island": index}
            for index, figures in sorted(cls.FAILING.items())
            for _ in range(figures[2])
        ]
        data["violation_count"] = len(data["violations"])
        for island in data["islands"]:
            figures = cls.FAILING.get(island["index"])
            if figures:
                island.update(
                    status="fail",
                    measured_max_distance_um=figures[0],
                    lower_bound_um=figures[1],
                )

    def write_failing_doc(self):
        """A scratch item 3 disclosing the failing report, in the shape the
        committed disclosure had before #733."""
        rows = "".join(
            f"| {index} | {figures[0]:.3f} µm | {figures[1]:.3f} µm |\n"
            for index, figures in sorted(self.FAILING.items())
        )
        violations = sum(figures[2] for figures in self.FAILING.values())
        (self.tmp / self.doc).write_text(
            "# Item 3\n\n"
            f"`{self.report}` exits `3` with `status: fail`, "
            f"{violations} violations:\n\n"
            "| Nwell island | `measured_max_distance_um` | `lower_bound_um` |\n"
            "|---|---|---|\n" + rows + "\n```\n"
            "klt tap-distance layout/cells/temp_por_top.gds \\\n"
            "  --subject '22/0 & 31/0 & 21/0 - 30/0' "
            "--taps '22/0 & 32/0 & 21/0' \\\n"
            "  --island '21/0' --max-distance-um 20 --format json\n```\n"
        )

    def make_failing(self):
        """The tree as it read before #733: a failing report, disclosed."""
        self.edit_report(self.as_failing)
        self.write_failing_doc()

    def test_readmes_cite_the_island_with_the_maximum_tap_distance(self):
        islands = self.islands()
        maximum = max(island["measured_max_distance_um"] for island in islands)
        citations = [
            f"{maximum:.3f} µm (island {island['index']})"
            for island in islands if island["measured_max_distance_um"] == maximum
        ]
        for readme in (self.doc, "layout/README.md"):
            with self.subTest(readme=readme):
                text = " ".join((REPO_ROOT / readme).read_text().split())
                self.assertTrue(any(cite in text for cite in citations), citations)

    def test_committed_tree_passes(self):
        self.assertTrue(check.check_tap_distance_disclosure())

    def test_copy_passes(self):
        self.assert_passes()

    def test_gds_change_fails(self):
        with (self.tmp / check.TAP_DISTANCE_GDS).open("ab") as f:
            f.write(b"\0")
        self.assert_fails(
            self.report,
            check.TAP_DISTANCE_GDS,
            "input_hash",
        )

    def test_missing_report_fails(self):
        (self.tmp / self.report).unlink()
        self.assert_fails(self.report, "unreadable")

    def test_unparseable_report_fails(self):
        (self.tmp / self.report).write_text("{not json")
        self.assert_fails(self.report, "unreadable")

    def test_report_about_another_file_fails(self):
        self.edit_report(lambda d: d.update(file="layout/cells/bias_core.gds"))
        self.assert_fails(self.report, "layout/cells/bias_core.gds")

    def test_unsupported_status_fails(self):
        """A rule that could not be evaluated is never evidence."""
        self.edit_report(lambda d: d.update(status="unsupported"))
        self.assert_fails(self.report, "unsupported")

    def test_status_disagreeing_with_islands_fails(self):
        self.edit_report(lambda d: d.update(status="fail"))
        self.assert_fails(self.report, "fails islands")

    def test_missing_doc_fails(self):
        (self.tmp / self.doc).unlink()
        self.assert_fails(self.doc, "unreadable")

    def test_untraceable_distance_fails(self):
        path = self.tmp / self.doc
        path.write_text(
            path.read_text()
            + f"\n`{self.report}`: the worst island sits 41.25 µm from a tap.\n"
        )
        self.assert_fails(self.doc, "'41.25 µm'", "no limit or island")

    def test_drifted_violation_count_fails(self):
        self.edit_doc("0 violations", "6 violations")
        self.assert_fails(self.doc, "'6 violations'", "0 violations")

    def test_drifted_status_quote_fails(self):
        self.edit_doc("`status: pass`", "`status: fail`")
        self.assert_fails(self.doc, "'status: fail'", "status: pass")

    def test_drifted_invocation_fails(self):
        self.edit_doc(
            "--island '21/0' --max-distance-um 20 --format json\n```",
            "--island '21/0' --max-distance-um 25 --format json\n```",
        )
        self.assert_fails(self.doc, "klt tap-distance", "invocation")

    def test_reflowed_invocation_passes(self):
        """Line continuations may come and go; the flags may not."""
        self.edit_doc(
            "--subject '22/0 & 31/0 & 21/0 - 30/0' "
            "--taps '22/0 & 32/0 & 21/0' \\\n  --island '21/0'",
            "--subject '22/0 & 31/0 & 21/0 - 30/0' "
            "--taps '22/0 & 32/0 & 21/0' --island '21/0'",
        )
        self.assert_passes()

    def test_a_failing_era_disclosure_against_the_passing_report_fails(self):
        self.write_failing_doc()
        self.assert_fails(
            self.doc, "island 3", "does not fail", "'status: fail'", "6 violations"
        )

    def test_passing_report_needs_no_disclosure(self):
        (self.tmp / self.doc).write_text("# scratch\n\nNothing cited here.\n")
        self.assert_passes()

    def test_passing_report_disclosed_as_passing_passes(self):
        worst = max(island["measured_max_distance_um"] for island in self.islands())
        (self.tmp / self.doc).write_text(
            "# scratch\n\n"
            f"`{self.report}` reads `status: pass`, 0 violations; the worst\n"
            f"island measures {worst:.3f} µm against the 20 µm limit.\n"
        )
        self.assert_passes()

    def test_failing_report_disclosed_passes(self):
        self.make_failing()
        self.assert_passes()

    def test_failing_report_without_disclosure_fails(self):
        self.edit_report(self.as_failing)
        path = self.tmp / self.doc
        path.write_text(path.read_text().replace(self.report, "REDACTED"))
        self.assert_fails(self.report, "does not cite", "disclose")

    def test_failing_report_cited_but_not_disclosed_fails(self):
        """Citing the report is not disclosing it: every failing island needs a row."""
        self.edit_report(self.as_failing)
        path = self.tmp / self.doc
        text = path.read_text()
        start = text.index("### Item 3")
        end = text.index("### Item 4")
        path.write_text(
            text[:start] + f"### Item 3\n\nSee `{self.report}`.\n\n" + text[end:]
        )
        self.assert_fails("island 3", "island 4", "no row")

    def test_drifted_measured_distance_fails(self):
        self.make_failing()
        self.edit_doc("| 3 | 41.201 µm |", "| 3 | 41.200 µm |")
        self.assert_fails(self.doc, "'41.200 µm'", "41.201", "island 3")

    def test_drifted_lower_bound_fails(self):
        self.make_failing()
        self.edit_doc(
            "| 4 | 29.001 µm | 28.963 µm |", "| 4 | 29.001 µm | 28.960 µm |"
        )
        self.assert_fails(self.doc, "'28.960 µm'", "28.963", "island 4")

    def test_rounded_distance_passes(self):
        """A figure is the report's value rounded to its own decimals."""
        self.make_failing()
        self.edit_doc("| 3 | 41.201 µm | 41.148 µm |", "| 3 | 41.2 µm | 41.15 µm |")
        self.assert_passes()

    def test_omitted_island_fails(self):
        self.make_failing()
        self.edit_doc("| 4 | 29.001 µm | 28.963 µm |\n", "")
        self.assert_fails(self.doc, "island 4", "no row")

    def test_row_naming_a_passing_island_fails(self):
        self.make_failing()
        self.edit_doc(
            "| 4 | 29.001 µm | 28.963 µm |", "| 5 | 29.001 µm | 28.963 µm |"
        )
        self.assert_fails(self.doc, "island 5", "does not fail")

    def test_a_disclosure_left_behind_by_a_fix_fails(self):
        """The transition a fix produces: the report comes to pass, and the
        disclosure that described the failure may not stay."""
        self.make_failing()
        self.assert_passes()
        self.edit_report(self.as_passing)
        self.assert_fails(self.doc, "island 3", "does not fail", "'status: fail'")

    def test_hash_lines_inside_fences_do_not_split_a_section(self):
        path = self.tmp / self.doc
        path.write_text(
            path.read_text()
            + "\n`klt tap-distance` produced `"
            + self.report
            + "`:\n\n```\n# a comment, not a heading\n"
            "klt tap-distance layout/cells/temp_por_top.gds \\\n"
            "  --subject '22/0 & 31/0 & 21/0 - 30/0' --taps '22/0 & 32/0 & 21/0' \\\n"
            "  --island '21/0' --max-distance-um 20 --format json\n```\n"
        )
        self.assert_passes()


if __name__ == "__main__":
    unittest.main()
