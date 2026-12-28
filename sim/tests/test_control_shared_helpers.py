#!/usr/bin/env python3
"""One definition per directory for the shared control-script helpers (#493).

No PDK, no ngspice: these parse and call Python only.

Three analysis helpers used to exist as two independently-maintained copies
inside a single ``sim/*/control/`` directory, each encoding one criterion that
two controls in that directory report under the same name in their respective
results files -- with nothing holding the definitions equal. Issue #493
consolidated each onto one definition. The guard that keeps it that way is
``test_each_shared_helper_has_exactly_one_definition_in_its_directory``
below: it fails if a second ``def`` of one of these names reappears anywhere
in the directory, at any nesting depth, which is exactly how all six copies
got there (five of them nested inside a ``write_results``).

The remaining tests pin the surviving definitions' *meaning*, because
consolidation only removes the risk of the copies disagreeing -- it does not
by itself stop the one definition from being changed. Each criterion decides
what a committed results file says, so the boundary values are the thing
worth asserting:

  * ``verdict`` decides what ``width_results.md`` and ``cdg_results.md`` each
    call ``rejected`` / ``partial`` / ``**through**``;
  * ``static_and_slope`` decides the zero-rate static limit that
    ``sim/por-vth/control/``'s two controls both publish;
  * ``us_after_dip`` decides the time origin of every "µs after the dip
    starts" column under ``sim/por-brownout-slew/control/``;
  * ``window_close_us`` / ``margin_to_close_us`` / ``resetn_verdict`` /
    ``fmt_us`` (#682) decide that directory's remaining shared vocabulary:
    the clock the dip window closes on, the margin every report races
    against it, the PASS/FAIL word for the manifest's
    ``resetn_ratio_min_in_dip`` bound, and the "**never**" spelling of an
    absent event time. All four existed as one hand-copied set per control
    before #682, and one copy (``run_postlayout_margin.py``'s verdict) had
    already drifted to a hardcoded bound.

``ReportRegenerationTests`` is #682's other half: those four helpers feed
all four ``write_results()`` implementations in that directory, so the
regression a consolidation could introduce is "same committed logs, same
manifest, a different report". Those tests re-run each ``write_results()``
headlessly (stub PDK, fixed date, no ngspice) and byte-compare against the
committed results files -- see that class's docstring for the two files
whose comparison is scoped to their log-derived content, and why.

``RungLadderTests`` / ``DerivedRecordRegenerationTests`` / the two classes
between them are #720's, one level up: ``sim/por-brownout-slew/``'s two
derived-record scripts (``analyze_boundary.py`` and
``analyze_transition_band.py``, in the experiment directory itself rather
than under ``control/``) reduce the committed rung records through
``_rung_record.py``, and the second formats ``control/results.json``
through ``run_band_mechanism.py``'s helpers. #493's guard had missed the
private ``us_after_dip`` ``analyze_transition_band.py`` carried because it
scanned only ``*/control/*.py``; ``_defs_of`` now walks the whole
experiment directory. The regeneration tests re-run each script over the
source rungs up to a committed derived record's own id, in a temporary
directory (the live ``records/`` is append-only evidence), and compare the
boundary records and transition-band tables with their archived versions.

    python3 -m unittest discover -s sim/tests -v
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

SIM_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SIM_DIR.parent
sys.path.insert(0, str(SIM_DIR))

#: (experiment directory, helper name, the module that must be its one home).
#: The directory is the whole experiment, not just its ``control/``: a helper
#: is shared by every script in the experiment that reports the quantity, and
#: #720 found ``analyze_transition_band.py`` -- one level above ``control/``
#: -- carrying a private ``us_after_dip`` that a ``control/``-only scan
#: could not see.
SHARED_HELPERS = [
    ("por-output-chain-deglitch", "verdict", "control/_deglitch_criterion.py"),
    ("por-vth", "static_and_slope", "control/run_ramp_rate_probe.py"),
    ("por-brownout-slew", "us_after_dip", "control/run_band_mechanism.py"),
    ("por-brownout-slew", "window_close_us", "control/run_band_mechanism.py"),
    ("por-brownout-slew", "margin_to_close_us", "control/run_band_mechanism.py"),
    ("por-brownout-slew", "resetn_verdict", "control/run_band_mechanism.py"),
    ("por-brownout-slew", "fmt_us", "control/run_band_mechanism.py"),
]


def _defs_of(name: str, directory: Path) -> list[str]:
    """``file:line`` of every ``def <name>`` under ``directory``, at any depth."""
    found: list[str] = []
    for path in sorted(directory.rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                found.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}")
    return found


def _load(path: Path, name: str):
    """Import a control script by path -- it is a script, not a module."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class OneDefinitionPerDirectoryTests(unittest.TestCase):
    """The #493 guard: a reintroduced copy must fail, not merely be noticed."""

    def test_each_shared_helper_has_exactly_one_definition_in_its_directory(self):
        for rel, helper, home in SHARED_HELPERS:
            with self.subTest(helper=helper, directory=rel):
                directory = SIM_DIR / rel
                sites = _defs_of(helper, directory)
                self.assertEqual(
                    len(sites), 1,
                    f"`{helper}` must have exactly one definition under "
                    f"sim/{rel}/ -- two scripts in one experiment directory "
                    f"report it under the same name, so copies can silently "
                    f"diverge (#493). Found: {sites or 'none'}",
                )
                self.assertTrue(
                    sites[0].endswith(f"/{home}:{sites[0].split(':')[1]}"),
                    f"`{helper}`'s one definition should live in {home}, "
                    f"found {sites[0]}",
                )

    def test_both_deglitch_controls_resolve_the_same_verdict_object(self):
        """Not merely "each imports something called verdict"."""
        d = SIM_DIR / "por-output-chain-deglitch/control"
        sys.path.insert(0, str(d))
        try:
            criterion = _load(d / "_deglitch_criterion.py", "_deglitch_criterion")
            for script in ("run_glitch_width_sweep.py", "run_cdg_tradeoff.py"):
                mod = _load(d / script, script[:-3])
                self.assertIs(
                    mod.verdict, criterion.verdict,
                    f"{script} must use the shared criterion, not a copy",
                )
        finally:
            sys.path.remove(str(d))


class VerdictBoundaryTests(unittest.TestCase):
    """What `width_results.md` / `cdg_results.md` mean by each word."""

    def setUp(self):
        d = SIM_DIR / "por-output-chain-deglitch/control"
        self.mod = _load(d / "_deglitch_criterion.py", "_deglitch_criterion")

    def lost(self, fraction: float) -> str:
        return self.mod.verdict({"timbefore": 1.0, "timafter": 1.0 - fraction})

    def test_the_two_boundaries_are_exclusive_so_a_run_exactly_on_one_is_the_milder_word(self):
        """`>` not `>=`: a run sitting exactly on a boundary gets the gentler
        word. The measurement pairs are chosen so the function's own division
        lands exactly on the constant -- 1.0/0.99 would not, it yields
        0.010000000000000009, which is genuinely over the boundary."""
        for timbefore, timafter, boundary, want in (
            (1.0, 0.5, self.mod.THROUGH_FRACTION, "partial"),
            (100.0, 99.0, self.mod.PARTIAL_FRACTION, "rejected"),
        ):
            with self.subTest(boundary=boundary):
                self.assertEqual(
                    (timbefore - timafter) / timbefore, boundary,
                    "fixture must land exactly on the boundary to test it",
                )
                self.assertEqual(
                    self.mod.verdict(
                        {"timbefore": timbefore, "timafter": timafter}
                    ),
                    want,
                )

    def test_losing_more_than_half_the_timer_charge_is_through(self):
        self.assertEqual(self.lost(0.5001), "**through**")
        self.assertEqual(self.lost(1.0), "**through**")

    def test_a_material_but_sub_half_loss_is_partial(self):
        self.assertEqual(self.lost(0.011), "partial")
        self.assertEqual(self.lost(0.4999), "partial")

    def test_keeping_the_charge_is_rejected(self):
        self.assertEqual(self.lost(0.0), "rejected")
        self.assertEqual(self.lost(0.009), "rejected")

    def test_tim_rising_during_rejection_is_not_read_as_a_loss(self):
        """TIM only ever *rises* while the filter rejects, so a negative
        "loss" is the normal rejecting case, not an out-of-range input."""
        self.assertEqual(self.lost(-0.25), "rejected")


class StaticAndSlopeTests(unittest.TestCase):
    """The zero-rate extrapolation both por-vth controls publish."""

    def setUp(self):
        d = SIM_DIR / "por-vth/control"
        self.mod = _load(d / "run_ramp_rate_probe.py", "run_ramp_rate_probe")

    @staticmethod
    def rows(*pairs, key="v_hys_mv"):
        return [{"rate_v_per_s": r, key: v} for r, v in pairs]

    def test_it_extrapolates_to_zero_rate_through_the_two_slowest_rows(self):
        # 100 mV at 10 V/s, 110 mV at 20 V/s -> slope 1 mV per V/s, 90 mV at 0.
        static, slope = self.mod.static_and_slope(self.rows((10.0, 100.0), (20.0, 110.0)))
        self.assertAlmostEqual(static, 90.0)
        self.assertAlmostEqual(slope, 1.0)

    def test_only_the_two_slowest_rows_are_used_whatever_order_they_arrive_in(self):
        """The selection rule is "the two slowest", not "the first two"."""
        fast_decoys = ((400.0, 900.0), (800.0, 1700.0))
        want = self.mod.static_and_slope(self.rows((10.0, 100.0), (20.0, 110.0)))
        for extra in (fast_decoys, tuple(reversed(fast_decoys))):
            got = self.mod.static_and_slope(
                self.rows(*extra, (20.0, 110.0), (10.0, 100.0))
            )
            self.assertEqual(got, want)

    def test_the_key_selects_which_column_is_extrapolated(self):
        """The parameter run_rate_ladder.py's deleted copy hard-coded."""
        rows = [
            {"rate_v_per_s": 10.0, "v_hys_mv": 100.0, "vref_err_up_mv": 3.0},
            {"rate_v_per_s": 20.0, "v_hys_mv": 110.0, "vref_err_up_mv": 5.0},
        ]
        self.assertAlmostEqual(self.mod.static_and_slope(rows)[0], 90.0)
        self.assertAlmostEqual(
            self.mod.static_and_slope(rows, "vref_err_up_mv")[0], 1.0
        )

    def test_v_hys_mv_is_the_default_column(self):
        """run_rate_ladder.py now relies on the default being its column."""
        rows = self.rows((10.0, 100.0), (20.0, 110.0))
        self.assertEqual(
            self.mod.static_and_slope(rows),
            self.mod.static_and_slope(rows, "v_hys_mv"),
        )


class UsAfterDipTests(unittest.TestCase):
    """The time origin of every "µs after the dip starts" column."""

    def setUp(self):
        d = SIM_DIR / "por-brownout-slew/control"
        self.mod = _load(d / "run_band_mechanism.py", "run_band_mechanism")

    def test_it_measures_microseconds_from_the_dip_start(self):
        self.assertAlmostEqual(self.mod.us_after_dip(self.mod.T_DIP_S), 0.0)
        self.assertAlmostEqual(
            self.mod.us_after_dip(self.mod.T_DIP_S + 45.0e-6), 45.0
        )

    def test_an_event_before_the_dip_reads_negative_rather_than_clamping(self):
        self.assertAlmostEqual(
            self.mod.us_after_dip(self.mod.T_DIP_S - 10.0e-6), -10.0
        )

    def test_an_absent_measurement_stays_absent(self):
        """None in, None out -- the callers render that as "**never**", which
        is a different statement from "at 0 µs"."""
        self.assertIsNone(self.mod.us_after_dip(None))


class WindowCloseAndMarginTests(unittest.TestCase):
    """The dip window's close, and the margin left when `RESETn` makes it.

    Every report under ``sim/por-brownout-slew/control/`` races `RESETn`
    valid-low against ``window_close_us`` and prints the gap as *margin to
    close*; #682 gave both one definition in ``run_band_mechanism.py``.
    """

    def setUp(self):
        d = SIM_DIR / "por-brownout-slew" / "control"
        self.mod = _load(d / "run_band_mechanism.py", "run_band_mechanism")

    def test_close_is_the_edge_plus_the_dwell(self):
        vdd, slew = 3.3, 3.0
        self.assertAlmostEqual(
            self.mod.window_close_us(vdd, slew)
            - self.mod.edge_s(vdd, slew) * 1e6,
            self.mod.T_DWELL_S * 1e6,
        )
        # A slower slew needs a longer edge to fall the same delta_V, so its
        # window closes later -- the direction every margin column depends on.
        self.assertGreater(
            self.mod.window_close_us(vdd, slew / 2),
            self.mod.window_close_us(vdd, slew),
        )

    def test_margin_is_the_close_minus_the_valid_low_time(self):
        vdd, slew = 3.3, 3.0
        margin = self.mod.margin_to_close_us(vdd, slew, self.mod.T_DIP_S + 40e-6)
        self.assertAlmostEqual(
            margin, self.mod.window_close_us(vdd, slew) - 40.0
        )

    def test_margin_changes_sign_at_the_decks_exact_close(self):
        for vdd, slew in ((3.30, 2.45), (3.63, 3.40)):
            with self.subTest(vdd=vdd, slew=slew):
                close = self.mod.T_DIP_S + self.mod.edge_s(vdd, slew) + self.mod.T_DWELL_S
                before = math.nextafter(close, -math.inf)
                after = math.nextafter(close, math.inf)
                self.assertGreater(self.mod.margin_to_close_us(vdd, slew, before), 0.0)
                self.assertEqual(self.mod.margin_to_close_us(vdd, slew, close), 0.0)
                self.assertLess(self.mod.margin_to_close_us(vdd, slew, after), 0.0)

    def test_margin_is_negative_once_the_window_has_closed(self):
        vdd, slew = 3.3, 3.0
        t_after = (
            self.mod.T_DIP_S + self.mod.edge_s(vdd, slew)
            + self.mod.T_DWELL_S + 10e-6
        )
        self.assertLess(self.mod.margin_to_close_us(vdd, slew, t_after), 0.0)

    def test_an_absent_valid_low_measurement_gives_no_margin(self):
        """None in, None out: "`RESETn` never reached valid-low" is a
        different statement from "it reached it exactly at the close", and
        the reports spell the two differently ("—" vs "0.0")."""
        self.assertIsNone(self.mod.margin_to_close_us(3.3, 3.0, None))


class PostlayoutMarginReportTests(unittest.TestCase):
    def setUp(self):
        control = SIM_DIR / "por-brownout-slew" / "control"
        self.plm = _load(control / "run_postlayout_margin.py", "run_postlayout_margin")

    def report(self, row, bound):
        band = self.plm.band
        manifest = {"checks": {band.RESETN_RATIO_KEY: {"max": bound}}}
        pdk = SimpleNamespace(variant="test", version="test")
        results = {self.plm.variant_name("sch", 3.30, 2.45): row}
        with tempfile.TemporaryDirectory() as tmp:
            with unittest.mock.patch.object(self.plm, "CONTROL_DIR", Path(tmp)):
                self.plm.write_results(pdk, manifest, results)
            return (Path(tmp) / "postlayout_margin_results.md").read_text()

    def test_schematic_margin_cell_flags_an_event_at_close(self):
        band = self.plm.band
        close = band.T_DIP_S + band.edge_s(3.30, 2.45) + band.T_DWELL_S
        report = self.report({"t_rst": close}, bound=0.1)
        self.assertIn("| +0.0 **FAIL** |", report)

    def test_report_prints_the_manifest_bound_used_for_the_verdict(self):
        report = self.report({"rst_r_min": 0.15}, bound=0.2)
        self.assertIn("bounded at 0.2.", report)
        self.assertIn("| 0.1500 | PASS |", report)


class ResetnVerdictTests(unittest.TestCase):
    """The one PASS/FAIL word for `resetn_ratio_min_in_dip` (#682)."""

    def setUp(self):
        d = SIM_DIR / "por-brownout-slew" / "control"
        self.mod = _load(d / "run_band_mechanism.py", "run_band_mechanism")

    def test_a_ratio_exactly_on_the_bound_is_the_pass_word(self):
        """``<=``, the grid's own comparison: a rung landing exactly on the
        manifest bound gets the milder word, not a coin-flip between four
        hand-copied spellings of the comparison."""
        self.assertEqual(self.mod.resetn_verdict(0.1, 0.1), "PASS")

    def test_a_ratio_under_the_bound_passes(self):
        self.assertEqual(self.mod.resetn_verdict(0.0, 0.1), "PASS")
        self.assertEqual(self.mod.resetn_verdict(0.0999, 0.1), "PASS")

    def test_a_ratio_over_the_bound_fails(self):
        self.assertEqual(self.mod.resetn_verdict(0.1000001, 0.1), "**FAIL**")
        self.assertEqual(self.mod.resetn_verdict(1.0, 0.1), "**FAIL**")

    def test_an_absent_measurement_is_an_em_dash_not_a_verdict(self):
        self.assertEqual(self.mod.resetn_verdict(None, 0.1), "—")


class FmtUsTests(unittest.TestCase):
    """The one spelling of an event-time cell (#682)."""

    def setUp(self):
        d = SIM_DIR / "por-brownout-slew" / "control"
        self.mod = _load(d / "run_band_mechanism.py", "run_band_mechanism")

    def test_an_absent_event_is_never_not_zero(self):
        """The two statements answer different questions: the event did not
        happen vs it happened at 0.0 µs."""
        self.assertEqual(self.mod.fmt_us(None), "**never**")

    def test_one_digit_by_default(self):
        self.assertEqual(self.mod.fmt_us(303.36), "303.4")
        self.assertEqual(self.mod.fmt_us(-45.04), "-45.0")

    def test_digits_selects_the_precision(self):
        """``run_band_mechanism.py``'s part B renders its Δ column with 2 --
        the parameter exists for that caller and must keep working."""
        self.assertEqual(self.mod.fmt_us(2.346, 2), "2.35")


class VariantNameTests(unittest.TestCase):
    """The one spelling of a control deck's name, which ``results.json``'s
    ``variants`` keys and every ``decks/<variant>.spice`` are keyed by."""

    def setUp(self):
        d = SIM_DIR / "por-brownout-slew" / "control"
        self.mod = _load(d / "run_band_mechanism.py", "run_band_mechanism")

    def test_part_defaults_to_the_part_a_ladder(self):
        """#720: ``../analyze_transition_band.py`` looks part-A variants up
        by (supply, slew) alone, so the two-argument spelling must name the
        same deck the controls' three-argument one does."""
        self.assertEqual(self.mod.variant_name(3.3, 3.4795), "a-3.4795mvus-3.30v")
        self.assertEqual(
            self.mod.variant_name(3.3, 3.4795),
            self.mod.variant_name(3.3, 3.4795, "a"),
        )

    def test_the_part_b_resolution_rerun_is_still_spelled_explicitly(self):
        self.assertEqual(self.mod.variant_name(3.3, 3.4795, "b"), "b-3.4795mvus-3.30v")


# --------------------------------------------------------------------------
# #682's regression half: same committed logs in, same report out.
# --------------------------------------------------------------------------

_NETLIST_SHA_RE = re.compile(r"sha256 `[0-9a-f]+…`")


def _mask_netlist_shas(text: str) -> str:
    """``text`` with every ``sha256 `…``` provenance fragment blanked.

    ``results.md``'s DUT-netlist sha line records the netlist its committed
    decks were generated against; ``design/netlist/temp_por_top.spice`` has
    changed since, so that one line cannot regenerate from the committed
    logs (the tables do -- only the hash of the file the decks named has
    moved). Masked on both sides, the comparison covers exactly the cells
    the consolidated helpers feed.
    """
    return _NETLIST_SHA_RE.sub("sha256 `<masked>`", text)


def _through_section_6(text: str) -> str:
    """``text`` up to its "## 7 —" or "## 8 —" heading, trailing blank
    line stripped.

    ``net_attribution_results.md`` sections 1-6 -- the header bullets, the
    arm inventory and every margin, verdict, event-time and recovered cell --
    are recomputed from the committed netlists, the committed logs, the
    manifest and arithmetic, and must regenerate byte-for-byte. (Before #321
    the comparison had to start at section 2: the file carried a hand-added
    #316 note over rows measured against a superseded netlist, and its
    section 1 described the netlist on disk rather than the one measured. A
    re-run regenerates the whole file, so nothing is hand-added any more.)
    Sections 7 (a comparison with a previous run that ``--previous`` reads
    out of git) and 8 (the execution path, read from ``klt sim`` evidence
    beside the logs) read what a scratch directory does not have, and are
    covered by ``test_run_net_attribution.py`` instead. The trailing blank
    line is stripped because a committed file may carry one that
    ``write_text(... + "\n")`` never writes.
    """
    cut = len(text)
    for heading in ("\n## 7 — ", "\n## 8 — "):
        found = text.find(heading)
        if found != -1:
            cut = min(cut, found)
    return text[:cut].rstrip("\n")


def _fixed_datetime(committed: str) -> SimpleNamespace:
    """A ``datetime`` stand-in whose ``today()`` is the report's own date.

    ``run_por_edge_check.write_results()`` stamps the day it ran; the
    committed report's own stamp is the date to regenerate with, so the
    test does not fail merely because days pass. Patched over the module's
    ``datetime`` name, never the real stdlib.
    """
    import datetime

    m = re.search(r"on (\d{4}-\d{2}-\d{2})", committed)
    fixed = datetime.date.fromisoformat(m.group(1))

    class _Date(datetime.date):
        @classmethod
        def today(cls):
            return fixed

    return SimpleNamespace(date=_Date)


class ReportRegenerationTests(unittest.TestCase):
    """The four consolidated helpers must not move a byte of the reports.

    #682 replaced the four hand-copied window-close / margin / verdict /
    fmt helpers inside this directory's four ``write_results()``
    implementations with one shared set in ``run_band_mechanism.py``. The
    failure mode consolidation can introduce is precise: the committed
    ``logs/`` parse the same, the manifest reads the same, but a report now
    prints a different digit or word. So each test below re-runs one
    ``write_results()`` headlessly -- stub PDK, no ngspice, no PDK install
    -- against the committed logs and byte-compares with the committed
    results file, which is the "generated, never transcribed twice" rule
    (sim/README.md) turned into a check that survives the code motion.

    The stub inputs are read back out of the committed file itself (its
    PDK line, and for ``run_por_edge_check.py`` its generation date), so
    the comparison pins the tables, not which PDK install or day produced
    them: a control legitimately re-run updates both sides together, and
    the test fails only when logs and report actually disagree.

    Two comparisons are scoped rather than whole-file, for input drift the
    committed files themselves document -- ``_mask_netlist_shas`` (the
    design netlist has changed since ``results.md`` was generated) and
    ``_through_section_6`` (``net_attribution_results.md``'s sections 7
    and 8 read git history and fleet evidence a scratch directory lacks).
    """

    CONTROL = SIM_DIR / "por-brownout-slew" / "control"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def _stub_pdk(self, committed: str):
        """A Pdk whose variant/version are the ones the report records."""
        from harness.pdk import Pdk

        m = re.search(r"`(gf180mcu\w+)` @ `([^`]+)`", committed)
        self.assertIsNotNone(m, "committed report has no PDK line to stub")
        root = self.out / "pdk" / m.group(1)
        root.mkdir(parents=True)
        if m.group(2) != "unknown":
            (root / "SOURCES").write_text(f"open_pdks {m.group(2)}\n")
        return Pdk(path=root, variant=m.group(1), source="unit test")

    def test_rung_shift_report_rejects_incomplete_measurements(self):
        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        ss, ff = rsa.BINDING_POINTS
        variant = rsa.Variant("ext", "b1", "committed extraction", rsa.EXTRACTED, (ss, ff))
        ss_name, ff_name = (rsa.deck_name(variant, point) for point in (ss, ff))
        with self.assertRaises(SystemExit) as exc:
            rsa.render_results(
                {}, [variant], [], [],
                {ss_name: {"vdd_pre": 2.97, "rst_r_min": math.inf}}, [], self.out,
            )
        self.assertIn(f"{ff_name}: missing log", str(exc.exception))
        self.assertIn(f"{ss_name}: missing or invalid rst_r_min, bok_r_min", str(exc.exception))

    def _copy_rung_shift_run(self, rsa):
        for folder in ("decks", "logs", "netlists"):
            dest = self.out / folder
            dest.mkdir()
            for path in (self.CONTROL / folder).glob("rsa-*"):
                if not path.name.startswith("rsa-hist-") or folder != "netlists":
                    shutil.copy(path, dest)
        for name in (rsa.RUN_NAME, rsa.RESULTS_NAME):
            shutil.copy(self.CONTROL / name, self.out)

    def test_shallow_history_preserves_attribution_report_and_receipt(self):
        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        shallow = self.out / "shallow"
        # Borrow the object store to avoid copying the project's evidence into
        # the fixture. Git still cuts the first-parent log at the depth-one tip.
        common = subprocess.check_output(
            ["git", "rev-parse", "--git-common-dir"], cwd=REPO_ROOT, text=True,
        ).strip()
        subprocess.run(
            ["git", "clone", "-q", "--depth=1", "--no-checkout", "--reference",
             str(REPO_ROOT / common), REPO_ROOT.as_uri(), str(shallow)], check=True,
        )
        control = shallow / rsa.CONTROL_REL
        control.mkdir(parents=True)
        archive = {name: (self.CONTROL / name).read_bytes()
                   for name in (rsa.RESULTS_NAME, rsa.RUN_NAME)}
        for name, data in archive.items():
            (control / name).write_bytes(data)
        with unittest.mock.patch.object(rsa, "REPO_ROOT", shallow), \
                unittest.mock.patch.object(rsa, "CONTROL_DIR", control), \
                unittest.mock.patch.object(rsa.cliutil, "locate_backend_toolchain") as toolchain:
            for args in (["--backend", "batch"], ["--report-only"]):
                with self.subTest(args=args), self.assertRaisesRegex(SystemExit, "full Git history"):
                    rsa.main(args)
                self.assertEqual({p.name: p.read_bytes() for p in control.iterdir()}, archive)
            toolchain.assert_not_called()

    def test_rung_shift_report_reproduces_from_saved_deck_provenance(self):
        import harness

        with unittest.mock.patch.object(harness, "HARNESS_VERSION", "9.9.9"):
            rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
            self._copy_rung_shift_run(rsa)
            (self.out / rsa.RESULTS_NAME).unlink()
            with unittest.mock.patch.object(rsa, "CONTROL_DIR", self.out), \
                    unittest.mock.patch.dict(os.environ, {"PDK": "gf180mcuC"}), \
                    unittest.mock.patch.object(rsa.cliutil, "locate_backend_toolchain") as toolchain, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rsa.main(["--report-only"]), 0)
            toolchain.assert_not_called()
        self.assertEqual(
            (self.out / rsa.RESULTS_NAME).read_bytes(),
            (self.CONTROL / rsa.RESULTS_NAME).read_bytes(),
        )

    def test_rung_shift_replay_refuses_changed_stimulus_settings(self):
        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        self._copy_rung_shift_run(rsa)
        report = self.out / rsa.RESULTS_NAME
        original = report.read_bytes()
        with unittest.mock.patch.object(rsa, "CONTROL_DIR", self.out):
            for module, setting, value, parameter in (
                (rsa.band, "T_DWELL_S", 100e-6, "t_dwell"),
                (rsa.band, "T_DIP_S", 30e-3, "t_dip"),
                (rsa.band, "DIP_V", 0.9, "dip_v"),
                (rsa, "SLEW_MVUS", 2.4, "t_edge"),
            ):
                with self.subTest(setting=setting), unittest.mock.patch.object(module, setting, value):
                    with self.assertRaisesRegex(SystemExit, parameter):
                        rsa.main(["--report-only"])
                    self.assertEqual(report.read_bytes(), original)

    def test_failed_rung_shift_submission_preserves_completed_run(self):
        from harness.pdk import Pdk

        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        self._copy_rung_shift_run(rsa)
        pdk = Pdk(path=self.out / "gf180mcuC", variant="gf180mcuC", source="test")

        def snapshot():
            return {p.relative_to(self.out): rsa.runner.sha256_file(p)
                    for p in self.out.rglob("*") if p.is_file()
                    and "batch" not in p.relative_to(self.out).parts}

        before = snapshot()
        # Every deck of the campaign, PART A's included: one more committed
        # version of the extracted netlist is two more decks at the binding points.
        scratch = self.out / "decks-expected"
        expected = sum(
            len(v.points)
            for v in rsa.build_history(rsa.netlist_versions(), scratch, "0" * 64)
            + rsa.build_variants(scratch, rsa.EXTRACTED)
        )
        shutil.rmtree(scratch)
        before = snapshot()
        with unittest.mock.patch.object(rsa, "CONTROL_DIR", self.out), \
                unittest.mock.patch.object(rsa.cliutil, "locate_backend_toolchain",
                                           return_value=("batch", pdk, None)), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(
                SystemExit, rf"{expected} deck\(s\) did not come back clean"
            ):
                rsa.main(["--backend", "batch", "--klt", "/bin/false"])
            self.assertEqual(snapshot(), before)
            self.assertEqual(rsa.main(["--report-only"]), 0)
            self.assertEqual(snapshot(), before)

    def test_rung_shift_report_rejects_changed_run_inputs_and_logs(self):
        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        self._copy_rung_shift_run(rsa)
        report = self.out / rsa.RESULTS_NAME
        report.write_text("previous full report\n")
        name = "rsa-ext-ss_-40c_2.97v"
        with unittest.mock.patch.object(rsa, "CONTROL_DIR", self.out):
            for path, altered, reason in (
                (self.out / "decks" / f"{name}.spice", "* different deck\n", name),
                (self.out / "logs" / f"{name}.log", "rst_r_min = 0\n", name),
                (self.out / "netlists/rsa-por.spice", "* changed variant\n", "rsa-por"),
            ):
                with self.subTest(path=path):
                    old = path.read_bytes()
                    path.write_text(altered)
                    with self.assertRaisesRegex(SystemExit, reason):
                        rsa.main(["--report-only"])
                    self.assertEqual(report.read_text(), "previous full report\n")
                    self.assertEqual(path.read_text(), altered)
                    path.write_bytes(old)

    def _moved_on_extraction(self, rsa) -> Path:
        """The committed extraction as a later layout change would leave it."""
        dut = self.out / "dut.spice"
        shutil.copy(rsa.EXTRACTED, dut)
        dut.write_text(rsa.rescale(dut, "capacitance", {"xpor__NDG": 51.2e-15}))
        return dut

    def test_rung_shift_replay_reads_the_extraction_the_receipt_names(self):
        import harness

        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        self._copy_rung_shift_run(rsa)
        (self.out / rsa.RESULTS_NAME).unlink()
        dut = self._moved_on_extraction(rsa)
        before = rsa.runner.sha256_file(dut)
        with unittest.mock.patch.object(harness, "HARNESS_VERSION", "9.9.9"), \
                unittest.mock.patch.object(rsa, "CONTROL_DIR", self.out), \
                unittest.mock.patch.object(rsa, "EXTRACTED", dut), \
                unittest.mock.patch.dict(os.environ, {"PDK": "gf180mcuC"}), \
                unittest.mock.patch.object(rsa.cliutil, "locate_backend_toolchain") as toolchain, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rsa.main(["--report-only"]), 0)
        toolchain.assert_not_called()
        self.assertEqual(
            (self.out / rsa.RESULTS_NAME).read_bytes(),
            (self.CONTROL / rsa.RESULTS_NAME).read_bytes(),
        )
        self.assertEqual(rsa.runner.sha256_file(dut), before)

    def test_rung_shift_replay_after_reverting_the_extraction(self):
        clone = self.out / "clone"
        subprocess.run(["git", "clone", "-q", "--shared", "--sparse", str(REPO_ROOT), str(clone)],
                       check=True)
        control_rel = self.CONTROL.relative_to(REPO_ROOT)
        subprocess.run(["git", "sparse-checkout", "set", str(control_rel),
                        str(control_rel.parent / "testbench"), "sim/harness", "layout/postlayout"],
                       cwd=clone, check=True)
        script = self.CONTROL / "run_rung_shift_attribution.py"
        rsa = _load(script, "rung_shift_attribution")
        control = clone / control_rel
        # Exercise the working copy of the script, including uncommitted fixes.
        shutil.copyfile(script, control / script.name)
        report = control / rsa.RESULTS_NAME
        dut = clone / rsa.DUT_REL
        original = report.read_bytes()
        receipt = json.loads((control / rsa.RUN_NAME).read_text())
        digest = receipt["inputs"][rsa.DUT_REL]
        # Any commit holding the measured bytes can supply the fixture's revert.
        version = next(v for v in rsa.netlist_versions() if v.digest == digest)
        measured = subprocess.check_output(["git", "show", f"{version.sha}:{rsa.DUT_REL}"], cwd=clone)
        for message, netlist in (("Change extraction", measured + b"* intervening change\n"),
                                 ("Restore measured extraction", measured)):
            dut.write_bytes(netlist)
            subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
                            "-c", "commit.gpgsign=false", "commit", "-qm", message, "--", rsa.DUT_REL],
                           cwd=clone, check=True)
        report.unlink()
        subprocess.run([sys.executable, control / script.name, "--report-only"], cwd=clone, check=True)
        self.assertEqual(report.read_bytes(), original)

    def test_rung_shift_replay_rejects_receipt_history_or_dut_mismatch(self):
        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        self._copy_rung_shift_run(rsa)
        report = self.out / rsa.RESULTS_NAME
        original = report.read_bytes()
        receipt = self.out / rsa.RUN_NAME
        saved = json.loads(receipt.read_text())
        with unittest.mock.patch.object(rsa, "CONTROL_DIR", self.out):
            wrong_input = {**saved["inputs"], rsa.DUT_REL: "0" * 64}
            receipt.write_text(json.dumps({**saved, "inputs": wrong_input}))
            with self.assertRaisesRegex(SystemExit, "temp_por_top.spice: differs from the completed"):
                rsa.main(["--report-only"])
            self.assertEqual(report.read_bytes(), original)

            files = saved["files"]
            measured = next(path for path in files if path.startswith("netlists/rsa-hist-"))
            files["netlists/rsa-hist-unknown.spice"] = files.pop(measured)
            receipt.write_text(json.dumps(saved))
            with self.assertRaisesRegex(SystemExit, "Git history differs from the completed"):
                rsa.main(["--report-only"])
            self.assertEqual(report.read_bytes(), original)

    def _consumed_manifest(self, rsa) -> bytes:
        """The manifest the completed run consumed: the committed one without
        the leading row reference #878 gave `resetn_ratio_min_in_dip`."""
        rel = rsa.band.MANIFEST.relative_to(REPO_ROOT)
        manifest = json.loads((REPO_ROOT / rel).read_text())
        check = manifest["checks"]["resetn_ratio_min_in_dip"]
        prefix = "spec/target-spec.md#por-brownout clause (c) -- "
        self.assertTrue(check["description"].startswith(prefix))
        check["description"] = check["description"][len(prefix):]
        return (json.dumps(manifest, indent=2) + "\n").encode()

    def test_rung_shift_rebind_repins_a_manifest_that_changed_in_prose_only(self):
        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        self._copy_rung_shift_run(rsa)
        rel = rsa.band.MANIFEST.relative_to(REPO_ROOT).as_posix()
        consumed = self._consumed_manifest(rsa)
        receipt = self.out / rsa.RUN_NAME
        saved = json.loads(receipt.read_text())
        saved["inputs"][rel] = hashlib.sha256(consumed).hexdigest()
        saved.pop("superseded_inputs")
        receipt.write_text(json.dumps(saved))
        report = (self.out / rsa.RESULTS_NAME).read_bytes()
        with unittest.mock.patch.object(rsa, "CONTROL_DIR", self.out), \
                unittest.mock.patch.object(rsa, "manifest_at", return_value=consumed) as blob, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rsa.main(["--rebind-manifest", "HEAD~1"]), 0)
            blob.assert_called_once_with("HEAD~1", rel)
            self.assertEqual(rsa.main(["--report-only"]), 0)
        saved = json.loads(receipt.read_text())
        self.assertEqual(saved["inputs"][rel], rsa.runner.sha256_file(rsa.band.MANIFEST))
        self.assertEqual(saved["superseded_inputs"], {rel: hashlib.sha256(consumed).hexdigest()})
        self.assertEqual((self.out / rsa.RESULTS_NAME).read_bytes(), report)

    def test_rung_shift_rebind_refuses_anything_but_a_prose_change(self):
        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        self._copy_rung_shift_run(rsa)
        rel = rsa.band.MANIFEST.relative_to(REPO_ROOT).as_posix()
        consumed = self._consumed_manifest(rsa)
        receipt = self.out / rsa.RUN_NAME
        original = receipt.read_bytes()
        moved = json.loads(consumed)
        moved["checks"]["resetn_ratio_min_in_dip"]["max"] = 0.2
        moved = (json.dumps(moved, indent=2) + "\n").encode()
        deck = self.out / "decks" / "rsa-ext-ss_-40c_2.97v.spice"
        deck_text = deck.read_text()
        other = json.loads(consumed)
        other["temperatures_c"] = [-40, 27, 150]
        other = (json.dumps(other, indent=2) + "\n").encode()

        def reoption():
            deck.write_text(deck_text.replace(".options method=gear", ".options method=euler"))

        for blob, pinned, tweak, reason in (
            (consumed, hashlib.sha256(b"another manifest").hexdigest(), None,
             "is not the manifest the completed run consumed"),
            (moved, hashlib.sha256(moved).hexdigest(), None,
             "beyond description and claim"),
            (other, hashlib.sha256(other).hexdigest(), None,
             "beyond description and claim"),
            (consumed, hashlib.sha256(consumed).hexdigest(), reoption,
             "not the manifest's"),
        ):
            with self.subTest(reason=reason, tweak=tweak):
                saved = json.loads(original)
                saved["inputs"][rel] = pinned
                receipt.write_text(json.dumps(saved))
                before = receipt.read_bytes()
                if tweak:
                    tweak()
                with unittest.mock.patch.object(rsa, "CONTROL_DIR", self.out), \
                        unittest.mock.patch.object(rsa, "manifest_at", return_value=blob), \
                        contextlib.redirect_stdout(io.StringIO()), \
                        self.assertRaisesRegex(SystemExit, reason):
                    rsa.main(["--rebind-manifest", "HEAD~1"])
                self.assertEqual(receipt.read_bytes(), before)
                deck.write_text(deck_text)

    def test_rung_shift_rebind_rejects_an_empty_revision(self):
        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        for rev in ("", "  "):
            with self.subTest(rev=rev), \
                    unittest.mock.patch.object(rsa, "campaign") as campaign, \
                    unittest.mock.patch.object(rsa.cliutil, "locate_backend_toolchain") as locate, \
                    contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                rsa.main(["--rebind-manifest", rev])
            self.assertEqual(caught.exception.code, 2)
            campaign.assert_not_called()
            locate.assert_not_called()

    def test_rung_shift_rebind_interrupted_at_publication_keeps_the_receipt(self):
        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        self._copy_rung_shift_run(rsa)
        rel = rsa.band.MANIFEST.relative_to(REPO_ROOT).as_posix()
        consumed = self._consumed_manifest(rsa)
        receipt = self.out / rsa.RUN_NAME
        saved = json.loads(receipt.read_text())
        saved["inputs"][rel] = hashlib.sha256(consumed).hexdigest()
        receipt.write_text(json.dumps(saved))
        before = receipt.read_bytes()
        replace = Path.replace

        def interrupted(src, dest):
            if Path(dest) == receipt:
                raise KeyboardInterrupt
            return replace(src, dest)

        with unittest.mock.patch.object(rsa, "CONTROL_DIR", self.out), \
                unittest.mock.patch.object(rsa, "manifest_at", return_value=consumed), \
                unittest.mock.patch.object(Path, "replace", interrupted), \
                contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaises(KeyboardInterrupt):
            rsa.main(["--rebind-manifest", "HEAD~1"])
        self.assertEqual(receipt.read_bytes(), before)

    def test_rung_shift_report_rejects_missing_or_mixed_deck_provenance(self):
        rsa = _load(self.CONTROL / "run_rung_shift_attribution.py", "rung_shift_attribution")
        ss, ff = rsa.BINDING_POINTS
        variant = rsa.Variant("ext", "b1", "committed extraction", rsa.EXTRACTED, (ss, ff))
        points = {rsa.deck_name(variant, point): point for point in (ss, ff)}
        decks = self.out / "decks"
        decks.mkdir()
        shutil.copy(self.CONTROL / "decks" / f"{rsa.deck_name(variant, ss)}.spice", decks)
        ff_deck = decks / f"{rsa.deck_name(variant, ff)}.spice"
        base = (self.CONTROL / "decks" / ff_deck.name).read_text()
        with self.assertRaisesRegex(SystemExit, "cannot read saved deck"):
            rsa.deck_provenance(points, self.out)
        for old, new, reason in (
            ("* pdk=", "* unknown=", "lacks PDK/harness provenance"),
            ("* pdk=", "* pdk=other-", "common PDK/harness provenance"),
            ("@", "@other-", "common PDK/harness provenance"),
            ("harness=", "harness=other-", "common PDK/harness provenance"),
        ):
            with self.subTest(new=new):
                ff_deck.write_text(base.replace(old, new))
                with self.assertRaisesRegex(SystemExit, reason):
                    rsa.deck_provenance(points, self.out)

    def test_band_mechanism_report_reproduces_from_the_committed_logs(self):
        band = _load(self.CONTROL / "run_band_mechanism.py", "run_band_mechanism")
        from harness import cliutil, runner

        manifest = cliutil.load_manifest(band.MANIFEST)
        results = runner.read_bare_logs(self.CONTROL)
        committed_md = (self.CONTROL / "results.md").read_text()
        committed_json = (self.CONTROL / "results.json").read_text()
        with unittest.mock.patch.object(band, "CONTROL_DIR", self.out):
            band.write_results(self._stub_pdk(committed_md), manifest, results)

        self.assertEqual(
            (self.out / "results.json").read_text(), committed_json,
            "results.json no longer regenerates byte-identically from the "
            "committed logs -- the #682 consolidation changed a recorded "
            "number, not just where a helper lives",
        )
        self.assertEqual(
            _mask_netlist_shas((self.out / "results.md").read_text()),
            _mask_netlist_shas(committed_md),
            "results.md no longer regenerates identically from the committed "
            "logs (the netlist sha line is masked -- see "
            "_mask_netlist_shas); the tables the consolidated helpers feed "
            "must not have moved",
        )

    def test_net_attribution_report_tables_reproduce_from_the_logs(self):
        rna = _load(self.CONTROL / "run_net_attribution.py", "run_net_attribution")
        from harness import cliutil, runner

        manifest = cliutil.load_manifest(rna.band.MANIFEST)
        parasitics = rna.parasitics_by_net(rna.EXTRACTED)
        variants = rna.build_variants(parasitics)
        results = runner.read_bare_logs(self.CONTROL, "na-*.log")
        committed = (self.CONTROL / "net_attribution_results.md").read_text()
        with unittest.mock.patch.object(rna, "CONTROL_DIR", self.out):
            rna.write_results(
                self._stub_pdk(committed), manifest, variants, parasitics,
                results,
            )

        self.assertEqual(
            _through_section_6(
                (self.out / "net_attribution_results.md").read_text()
            ),
            _through_section_6(committed),
            "net_attribution_results.md's sections 1-6 no longer regenerate "
            "byte-for-byte from the committed netlists and logs -- a "
            "consolidated helper changed a margin, verdict or event-time "
            "cell, or the header stops describing the netlist on disk",
        )

    def test_por_edge_check_report_reproduces_from_the_committed_logs(self):
        edge = _load(self.CONTROL / "run_por_edge_check.py", "run_por_edge_check")
        from harness import cliutil, runner

        results = runner.read_bare_logs(self.CONTROL, "edge-*.log")
        committed = (self.CONTROL / "por_edge_check_results.md").read_text()
        out_md = self.out / "por_edge_check_results.md"
        with unittest.mock.patch.object(edge, "RESULTS_MD", out_md), \
                unittest.mock.patch.object(
                    edge, "datetime", _fixed_datetime(committed)
                ):
            edge.write_results(
                self._stub_pdk(committed),
                cliutil.load_manifest(edge.band.MANIFEST)["options"],
                results,
            )

        self.assertEqual(
            out_md.read_text(), committed,
            "por_edge_check_results.md no longer regenerates byte-identically "
            "from the committed logs (stub PDK, the file's own date) -- the "
            "consolidated helpers changed a margin, verdict or event-time "
            "cell",
        )

    def test_postlayout_margin_report_reproduces_from_the_committed_logs(self):
        plm = _load(
            self.CONTROL / "run_postlayout_margin.py", "run_postlayout_margin"
        )
        from harness import cliutil, runner

        manifest = cliutil.load_manifest(plm.band.MANIFEST)
        results = runner.read_bare_logs(self.CONTROL, "pl-*.log")
        committed = (self.CONTROL / "postlayout_margin_results.md").read_text()
        with unittest.mock.patch.object(plm, "CONTROL_DIR", self.out):
            plm.write_results(self._stub_pdk(committed), manifest, results)

        self.assertEqual(
            (self.out / "postlayout_margin_results.md").read_text(), committed,
            "postlayout_margin_results.md no longer regenerates "
            "byte-identically from the committed logs. Its grid-verdict "
            "column now reads the manifest bound via band.bound_for rather "
            "than a hardcoded 0.1 (#682), so a mismatch here means either a "
            "helper changed a cell or the manifest bound itself moved -- "
            "both are worth failing on",
        )


# --------------------------------------------------------------------------
# #720: the derived records one level up, and the ladder helpers they share.
#
# ``sim/por-brownout-slew/analyze_boundary.py`` and
# ``analyze_transition_band.py`` reduce the committed ``records/*.md`` rungs
# through ``_rung_record.py``; the second also formats
# ``control/results.json`` through ``run_band_mechanism.py``'s helpers, and
# until #720 carried private copies of four of them. The guard above now
# scans the whole experiment directory so a copy cannot reappear unnoticed;
# the tests below pin the shared ladder helpers' meaning, the one consistency
# check the formatting move needs, and re-run both scripts over the rungs
# each committed derived record cites.
# --------------------------------------------------------------------------

#: 81 synthetic corner ids, in the grammar ``_rung_record.ROW_RE`` accepts.
_SYNTHETIC_CORNERS = [f"c{i:02d}" for i in range(81)]


def _write_rung(records_dir: Path, record_id: str, slew_mvus: float,
                corners: list[str] | None = None) -> None:
    """A minimal schematic rung record in the grammar ``parse_record``
    reads: the timestamp line, a Claim carrying the slew, a provenance field
    and one PASS/FAIL row per corner -- 81, because ``parse_record``
    insists. ``corners`` replaces the default 81 when a test needs a rung
    whose corner SET differs."""
    corners = _SYNTHETIC_CORNERS if corners is None else corners
    rows = "\n".join(f"| `{c}` | 0.0 | PASS |" for c in corners)
    (records_dir / f"{record_id}.md").write_text(
        f"# Record {record_id}\n"
        f"- **Record ID**: {record_id}\n"
        f"- **Claim**: rung {slew_mvus:g} mV/us\n"
        "- **Netlist provenance**: schematic\n"
        "\n| corner | x | status |\n|---|---|---|\n"
        f"{rows}\n"
    )


class MechanismSectionOriginTests(unittest.TestCase):
    """``analyze_transition_band.py`` formats the control through
    ``run_band_mechanism.py``'s own helpers, so it converts event times and
    margins on that module's ``T_DIP_S`` / ``T_DWELL_S`` (#720).

    ``control/results.json`` records the values it was written with. Were the
    control ever re-run with different ones and the record derived before
    ``run_band_mechanism.py`` caught up (or the other way round), every time
    and margin in the mechanism tables would shift against the rungs' own
    timeline with nothing failing -- so the section refuses to render.
    """

    def setUp(self):
        exp = SIM_DIR / "por-brownout-slew"
        self.mod = _load(exp / "analyze_transition_band.py", "analyze_transition_band")
        self.ctl = json.loads((exp / "control" / "results.json").read_text())

    def test_the_record_formats_the_control_through_that_module_not_a_copy(self):
        self.assertEqual(
            Path(self.mod.band.__file__).resolve(),
            (SIM_DIR / "por-brownout-slew" / "control" / "run_band_mechanism.py").resolve(),
        )

    def test_the_committed_control_was_written_with_the_shared_constants(self):
        self.assertEqual(self.ctl["t_dip_s"], self.mod.band.T_DIP_S)
        self.assertEqual(self.ctl["t_dwell_s"], self.mod.band.T_DWELL_S)
        self.assertTrue(self.mod.mechanism_section(self.ctl))

    def test_interpretation_tracks_the_current_control_measurement(self):
        self.ctl["variants"]["a-3.42mvus-3.30v"]["measurements"]["ndg_r_max"] = 0.123
        lines = self.mod.interpretation_section(self.ctl)
        row = next(line for line in lines if line.startswith("| 3.42 |"))
        self.assertEqual(row.split("|")[3].strip(), "0.123")
        self.assertNotIn("0.664 at 3.42 mV/us", "\n".join(lines))

    def test_a_control_written_with_another_dip_origin_or_dwell_is_refused(self):
        for key in ("t_dip_s", "t_dwell_s"):
            with self.subTest(key=key):
                ctl = {**self.ctl, key: self.ctl[key] * 2}
                with self.assertRaises(ValueError) as cm:
                    self.mod.mechanism_section(ctl)
                self.assertIn(key, str(cm.exception))


class RungLadderTests(unittest.TestCase):
    """``_rung_record.py``'s ladder assembly and reduction, shared by both
    derived records (#720).

    ``rungs_of()`` is the one place a ladder is assembled, so it is also the
    one place it is put in slew order and checked for a consistent corner
    set -- before #720 each script redid both right after calling it.
    ``corner_brackets()`` / ``band_extent()`` / ``derived_from_lines()`` are
    the per-corner reduction, its non-monotonic band, and the citation block
    both records open with, each of which existed as two hand-kept copies.
    """

    def setUp(self):
        self.rr = _load(SIM_DIR / "por-brownout-slew" / "_rung_record.py", "_rung_record")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.records = Path(tmp.name)

    def _ladder(self, corners: list[str], *patterns: str) -> list:
        """Rungs at 1, 2, 3 ... mV/us, each spelling one ``patterns`` entry
        -- one ``P`` or ``F`` per corner, in ``corners`` order."""
        rungs = []
        for i, pattern in enumerate(patterns):
            self.assertEqual(len(pattern), len(corners), "fixture is malformed")
            rungs.append(self.rr.Rung(
                record_id=f"rung-{i + 1}", label=f"r-{i + 1}mvus", slew_mvus=float(i + 1),
                status={c: ch == "P" for c, ch in zip(corners, pattern)},
            ))
        return rungs

    def brackets(self, corners, *patterns):
        return self.rr.corner_brackets(self._ladder(corners, *patterns))

    # -- rungs_of() -------------------------------------------------------

    def test_the_ladder_comes_back_in_slew_order_however_the_rungs_were_run(self):
        """Record ids sort chronologically, which is not the ladder's axis:
        the citation list and every P/F map print rungs by slew."""
        _write_rung(self.records, "20260802-113700-0000001", 3.4)
        _write_rung(self.records, "20260802-113701-0000002", 2.3)
        _write_rung(self.records, "20260802-113702-0000003", 3.108)
        self.assertEqual(
            [r.slew_mvus for r in self.rr.rungs_of(self.records, "schematic")],
            [2.3, 3.108, 3.4],
        )

    def test_a_rung_with_a_different_corner_set_is_refused_naming_both_records(self):
        _write_rung(self.records, "20260802-113700-0000001", 3.2)
        _write_rung(self.records, "20260802-113701-0000002", 3.4)
        _write_rung(
            self.records, "20260802-113702-0000003", 3.6,
            corners=_SYNTHETIC_CORNERS[:-1] + ["zz"],
        )
        with self.assertRaises(ValueError) as cm:
            self.rr.rungs_of(self.records, "schematic")
        message = str(cm.exception)
        self.assertIn("corner set does not match", message)
        self.assertIn("20260802-113702-0000003", message)
        self.assertIn("20260802-113700-0000001", message)

    def test_two_rungs_at_one_slew_are_still_refused_after_the_sort(self):
        """The duplicate-slew refusal sits right after the new sort; a
        superseded rung and its re-run must not both land on one x value."""
        _write_rung(self.records, "20260802-113700-0000001", 3.4)
        _write_rung(self.records, "20260802-113701-0000002", 3.4)
        with self.assertRaises(SystemExit):
            self.rr.rungs_of(self.records, "schematic")

    # -- corner_brackets() ------------------------------------------------

    def test_a_corner_that_passes_everywhere_has_no_fail_bracket(self):
        self.assertEqual(
            self.brackets(["a"], "P", "P", "P"),
            [self.rr.CornerBracket("a", 3.0, None, False)],
        )

    def test_a_corner_that_fails_everywhere_has_no_pass_bracket(self):
        self.assertEqual(
            self.brackets(["a"], "F", "F"),
            [self.rr.CornerBracket("a", None, 1.0, False)],
        )

    def test_a_clean_pass_to_fail_step_is_bracketed_by_its_neighbouring_rungs(self):
        self.assertEqual(
            self.brackets(["a", "b"], "PP", "PF", "FF"),
            [
                self.rr.CornerBracket("a", 2.0, 3.0, False),
                self.rr.CornerBracket("b", 1.0, 2.0, False),
            ],
        )

    def test_a_fail_below_a_pass_marks_the_corner_non_monotonic(self):
        """The #74 predicate: a FAIL at a rung slower than some PASS rung,
        so the verdict is not one PASS->FAIL step as slew rises."""
        self.assertEqual(
            self.brackets(["a", "b"], "FP", "PF", "FF"),
            [
                self.rr.CornerBracket("a", 2.0, 1.0, True),
                self.rr.CornerBracket("b", 1.0, 2.0, False),
            ],
        )

    def test_brackets_come_in_corner_id_order(self):
        self.assertEqual(
            [b.corner_id for b in self.brackets(["z", "a", "m"], "PPP")],
            ["a", "m", "z"],
        )

    # -- band_extent() ----------------------------------------------------

    def test_without_a_non_monotonic_corner_there_is_no_band(self):
        self.assertEqual(self.rr.band_extent(self.brackets(["a", "b"], "PF", "FF")), (None, None))

    def test_the_band_spans_the_non_monotonic_corners_own_brackets_only(self):
        """From the lowest slew any non-monotonic corner fails at to the
        highest any still passes at -- not the whole ladder's extent, which a
        clean corner failing below (``c``) or passing above (``b``) would
        widen."""
        #   a: P F P F   non-monotonic -- fails at 2, passes at 3
        #   b: P P P P   passes everywhere
        #   c: F F F F   fails everywhere
        self.assertEqual(
            self.rr.band_extent(self.brackets(["a", "b", "c"], "PPF", "FPF", "PPF", "FPF")),
            (2.0, 3.0),
        )

    def test_the_band_takes_in_every_non_monotonic_corner(self):
        #   a: F P P P F   fails from 1, passes to 4
        #   b: P F P F F   fails from 2, passes to 3
        self.assertEqual(
            self.rr.band_extent(self.brackets(["a", "b"], "FP", "PF", "PP", "PF", "FF")),
            (1.0, 4.0),
        )

    # -- derived_from_lines() ---------------------------------------------

    def test_derived_from_cites_every_rung_in_the_order_given_under_the_script_name(self):
        rungs = [
            self.rr.Rung("20260802-113700-abc1234", "e-slew-2.30mvus", 2.3,
                         dict.fromkeys(_SYNTHETIC_CORNERS, True)),
            self.rr.Rung("20260802-134958-def5678", "n-slew-3.46mvus", 3.46,
                         {**dict.fromkeys(_SYNTHETIC_CORNERS[:-1], True),
                          _SYNTHETIC_CORNERS[-1]: False}),
        ]
        self.assertEqual(self.rr.derived_from_lines(rungs, "analyze_boundary.py"), [
            "- **Derived from** (no new simulation; recombines each source "
            "record's own `pass/fail` column -- see `analyze_boundary.py`):",
            "  - `20260802-113700-abc1234` -- rung `e-slew-2.30mvus`, 2.3 mV/us -- 81/81 PASS",
            "  - `20260802-134958-def5678` -- rung `n-slew-3.46mvus`, 3.46 mV/us -- 80/81 PASS",
        ])


class DerivedRecordRegenerationTests(unittest.TestCase):
    """Boundary records and transition-band tables reproduce from the same rungs.

    The #74 transition-band record also contains the original interpretation.
    That record is archived. Exercise its tables on a later rung ID so the
    comparison tests newly generated output.
    """

    EXPERIMENT = SIM_DIR / "por-brownout-slew"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.records = Path(tmp.name)

    def _copy_rungs_through(self, up_to: str) -> None:
        rr = _load(self.EXPERIMENT / "_rung_record.py", "_rung_record")
        for p in (self.EXPERIMENT / "records").glob("*.md"):
            if rr.is_source_record(p) and p.stem <= up_to:
                shutil.copy(p, self.records / p.name)
        self.assertTrue(
            any(self.records.iterdir()), f"no source rung at or before {up_to}"
        )

    def _assert_boundary_reproduces(self, derived: str, argv: list[str]) -> None:
        self._copy_rungs_through(derived.removesuffix("-boundary.md"))
        mod = _load(self.EXPERIMENT / "analyze_boundary.py", "analyze_boundary")
        with (
            unittest.mock.patch.object(mod, "RECORDS_DIR", self.records),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(mod.main(argv), 0)
        self.assertEqual(
            (self.records / derived).read_bytes(),
            (self.EXPERIMENT / "records" / derived).read_bytes(),
            f"{derived} no longer regenerates byte-identically from the rung "
            "records up to its own id -- the #720 consolidation changed a "
            "cell of a committed derived record, not just where a helper lives",
        )

    def test_schematic_boundary_record_reproduces_from_its_rungs(self):
        self._assert_boundary_reproduces("20260802-134958-dd0cd60-boundary.md", [])

    def test_extracted_boundary_on_the_committed_netlist_reproduces_from_its_rungs(self):
        """#777: the extracted ladder's boundary record carries a named record
        at each of its four contested slews (the 2.30 mV/us re-run on the
        compacted extraction, and the three rungs re-taken beside it), so the
        re-run needs all four ``--use-record`` values to reproduce it."""
        argv = ["--provenance", "extracted"]
        for record in (
            "20261214-183042-2fb9a79",
            "20261220-001748-3ab4cff",
            "20261220-002305-8a24156",
            "20261220-002606-69ac3e9",
        ):
            argv += ["--use-record", record]
        self._assert_boundary_reproduces("20261220-002606-69ac3e9-boundary.md", argv)
        report = (self.records / "20261220-002606-69ac3e9-boundary.md").read_text()
        self.assertIn("no tested rung passes 81/81", report)
        self.assertIn("0 corner(s) show a FAIL", report)
        self.assertIn("| `ff_125c_3.30v` | (none tested) | 2.3 | no |", report)

    def test_the_restored_extractions_boundary_reproduces_from_its_rung(self):
        """#777: the restored extraction's ladder is one rung, named by
        ``--use-record``; it is the only rung on that DUT, so no other slew
        needs a choice."""
        argv = ["--provenance", "extracted", "--use-record", "20261220-043415-d865fa6"]
        self._assert_boundary_reproduces("20261220-043415-d865fa6-boundary.md", argv)
        report = (self.records / "20261220-043415-d865fa6-boundary.md").read_text()
        self.assertIn("rung `e-slew-2.30mvus`, 2.3 mV/us -- 81/81 PASS", report)
        self.assertIn("every corner passed every tested rung", report)

    def test_transition_band_preserves_the_archive_and_cites_it_in_new_reports(self):
        original = "20260802-134958-dd0cd60"
        later = "20260803-134958-dd0cd60"
        self._copy_rungs_through(original)
        archive = self.records / f"{original}-transition-band.md"
        shutil.copy(self.EXPERIMENT / "records" / archive.name, archive)
        archived = archive.read_bytes()

        mod = _load(
            self.EXPERIMENT / "analyze_transition_band.py", "analyze_transition_band"
        )
        with (
            unittest.mock.patch.object(mod, "RECORDS_DIR", self.records),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(mod.main([]), 0)
            self.assertEqual(archive.read_bytes(), archived)

            # Re-date the last source rung so the measurements and verdicts
            # can be compared with the archive under a fresh output ID.
            rung = (self.records / f"{original}.md").rename(
                self.records / f"{later}.md"
            )
            rung.write_text(rung.read_text().replace(original, later))
            self.assertEqual(mod.main([]), 0)
        self.assertEqual(archive.read_bytes(), archived)
        report = (self.records / f"{later}-transition-band.md").read_text()
        self.assertEqual(
            [row for row in report.splitlines() if row.startswith("|")],
            [row for row in archived.decode().splitlines() if row.startswith("|")],
        )
        self.assertIn(f"]({archive.name}#interpretation", report)
        self.assertNotIn("**Assessment: confirmed", report)

    def test_extracted_boundary_record_reproduces_from_its_rungs(self):
        self._assert_boundary_reproduces(
            "20260811-111437-88888f3-boundary.md", ["--provenance", "extracted"]
        )


# --------------------------------------------------------------------------
# Deck-tail consolidation guard (#587; harness modules added by #597).
#
# Every ``sim/*/control/run_*.py`` that builds its own ngspice deck used to
# spell out the ``.control`` header by hand -- ``set numdgt=`` and
# ``set noaskquit`` -- as 15 hand-maintained copies across 14 control
# scripts of the two settings the harness's own decks carry, each
# one a place ``numdgt`` or the quit setting could drift without anything
# noticing. They now all call ``runner.deck_control_block()``. The guard
# below fails the moment a second inline copy reappears -- in a control
# script or, since #597, in any ``sim/harness/`` module other than
# ``runner.py`` itself (``montecarlo.py`` carried the same hand-written
# tail for its MC decks) -- the same way
# ``test_each_shared_helper_has_exactly_one_definition_
# in_its_directory`` above guards the #493 helpers.
# --------------------------------------------------------------------------

#: The settings ``deck_control_block()`` owns; spelled inline anywhere else
#: they are drift waiting to happen. ``set numdgt`` is matched with the
#: ``=`` so prose that merely mentions the setting is not flagged.
CONTROL_SETTING_SNIPPETS = ("set noaskquit", "set numdgt=")


def _inline_control_setting_sites(script: Path) -> list[str]:
    """``file:line`` of every string constant in ``script`` that spells one
    of the control-block settings."""
    tree = ast.parse(script.read_text(), filename=str(script))
    return [
        f"{script.relative_to(SIM_DIR)}:{node.lineno}: {node.value!r}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and any(snippet in node.value for snippet in CONTROL_SETTING_SNIPPETS)
    ]


def _harness_modules() -> list[Path]:
    """Every ``sim/harness/*.py`` except ``runner.py``, the one allowed home."""
    modules = sorted(
        p for p in (SIM_DIR / "harness").glob("*.py") if p.name != "runner.py"
    )
    if not modules:
        raise AssertionError(
            "glob 'harness/*.py' matched nothing under sim/ -- "
            "the harness guard is covering nothing"
        )
    return modules


class ControlSettingsGuardTests(unittest.TestCase):
    """The control-block settings have exactly one home: harness.runner."""

    def test_no_control_script_spells_the_control_settings_itself(self):
        for script in _control_scripts():
            with self.subTest(script=script.relative_to(SIM_DIR)):
                self.assertEqual(
                    _inline_control_setting_sites(script), [],
                    f"{script.relative_to(SIM_DIR)} spells a control-block "
                    "setting itself -- the control-block settings belong to "
                    "sim/harness/runner.py's deck_control_block() (#587), so "
                    "an inline copy is drift waiting to happen",
                )

    def test_no_harness_module_other_than_runner_spells_the_control_settings(self):
        """#597: the harness's own MC decks compose through
        ``deck_control_block()`` too -- ``montecarlo.py`` used to carry its
        own hand-written tail, one ``numdgt`` edit away from drifting off
        the PVT decks ``compose_deck`` emits."""
        for script in _harness_modules():
            with self.subTest(script=script.relative_to(SIM_DIR)):
                self.assertEqual(
                    _inline_control_setting_sites(script), [],
                    f"{script.relative_to(SIM_DIR)} spells a control-block "
                    "setting itself -- the control-block settings belong to "
                    "sim/harness/runner.py's deck_control_block() (#597), so "
                    "an inline copy is drift waiting to happen",
                )


# --------------------------------------------------------------------------
# Manifest loading and the worker default (#704).
#
# ``cliutil.load_manifest()`` (#158) and ``cliutil.default_jobs()`` (#184)
# are the one home for two expressions the control scripts used to copy: before
# #704 twelve sites in eleven scripts spelled ``json.loads(MANIFEST.read_text())``
# inline (ten of them importing ``json`` for that line alone) and
# ``run_depth_sweep.py`` hand-rolled ``(os.cpu_count() or 4) // 2``. Nothing
# held the migrated scripts to the shared helpers, so a script copied from an
# un-migrated one brought the inline form back. The guard below closes that
# gap the way ``ControlSettingsGuardTests`` does for the control-block
# settings. It matches call nodes, not source text, so a comment that merely
# mentions either form is not an inline copy.
# --------------------------------------------------------------------------

#: Inline form -> (what a control script spelling it is doing itself, the one
#: shared home for it). The keys are how the failure message spells the form.
SHARED_CLIUTIL_FORMS = {
    "MANIFEST.read_text()": (
        "reads the manifest itself",
        "sim/harness/cliutil.py's load_manifest() (#158)",
    ),
    "cpu_count()": (
        "counts cores itself",
        "sim/harness/cliutil.py's default_jobs() (#184)",
    ),
}


def _last_name(node: ast.expr) -> str | None:
    """``MANIFEST`` for ``MANIFEST`` / ``band.MANIFEST``, ``cpu_count`` for
    ``os.cpu_count`` / ``cpu_count``; ``None`` for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _inline_shared_cliutil_sites(source: str) -> dict[str, list[int]]:
    """``form -> line numbers`` of every inline copy in ``source``.

    A ``read_text()`` call on anything named ``MANIFEST`` and any
    ``cpu_count()`` call, wherever they sit (inside ``json.loads(...)`` or not).
    """
    sites: dict[str, list[int]] = {form: [] for form in SHARED_CLIUTIL_FORMS}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        if _last_name(node.func) == "cpu_count":
            sites["cpu_count()"].append(node.lineno)
        elif (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "read_text"
            and _last_name(node.func.value) == "MANIFEST"
        ):
            sites["MANIFEST.read_text()"].append(node.lineno)
    return sites


class ControlCliutilGuardTests(unittest.TestCase):
    """``load_manifest`` and ``default_jobs`` have exactly one home: harness.cliutil."""

    def test_no_control_script_loads_the_manifest_or_counts_cores_itself(self):
        for script in _control_scripts():
            with self.subTest(script=script.relative_to(SIM_DIR)):
                sites = _inline_shared_cliutil_sites(script.read_text())
                for form, (doing, home) in SHARED_CLIUTIL_FORMS.items():
                    self.assertEqual(
                        sites[form], [],
                        f"{script.relative_to(SIM_DIR)} {doing} on line(s) "
                        f"{sites[form]} -- {home} is its one home, so an "
                        "inline copy is drift waiting to happen",
                    )

    def test_the_detector_matches_the_inline_forms_and_nothing_else(self):
        """Pins the boundary, so a refactor cannot silently neuter the guard."""
        inline = {
            "options = json.loads(MANIFEST.read_text())['options']": "MANIFEST.read_text()",
            "manifest = json.loads(band.MANIFEST.read_text())": "MANIFEST.read_text()",
            "workers = min(6, max(1, (os.cpu_count() or 4) // 2))": "cpu_count()",
            "jobs = cpu_count()": "cpu_count()",
        }
        for source in (
            *inline,
            "manifest = cliutil.load_manifest(band.MANIFEST)",
            "jobs = cliutil.default_jobs()",
            "rows = json.loads(path.read_text())",
            "# the default used to be os.cpu_count() // 2",
            '"""Every deck is composed from MANIFEST.read_text() ..."""',
        ):
            with self.subTest(source=source):
                sites = _inline_shared_cliutil_sites(source)
                self.assertEqual(
                    {form for form, lines in sites.items() if lines},
                    {inline[source]} if source in inline else set(),
                )


# --------------------------------------------------------------------------
# Control-script argv contract (#512).
#
# Every ``sim/*/control/run_*.py`` entry point used to fall into one of two
# silent-argv traps: the twelve that read no argv at all ignored any argument
# (``--help`` included) and ran their full local ngspice grid, and the three
# that tested ``"--report-only" in argv`` silently *simulated* on any other
# unrecognized flag. The contract now: ``--help`` prints usage and exits 0,
# an unrecognized flag prints usage and exits non-zero, and neither ever
# reaches the sweep.
#
# Since #546 the covered set is discovered by globbing, not maintained: the
# lists this section once carried had fallen five scripts behind reality.
# --------------------------------------------------------------------------

#: Every control entry point, discovered rather than maintained (#546): a new
#: ``sim/*/control/run_*.py`` is covered the moment it is committed, with no
#: edit to this file. ``--help`` exits 0 and an unrecognized flag exits
#: non-zero are argparse behaviour, so one pair of assertions holds for every
#: script regardless of which real options it declares.
def _control_scripts() -> list[Path]:
    scripts = sorted(SIM_DIR.glob("*/control/run_*.py"))
    if not scripts:
        raise AssertionError(
            "glob '*/control/run_*.py' matched nothing under sim/ -- "
            "the argv contract is covering nothing"
        )
    return scripts


def _tree_state(dirs: list[Path]) -> dict[str, tuple[int, int]]:
    """``path -> (size, mtime_ns)`` for every file under ``dirs``.

    A control script writes into directories resolved from its own ``__file__``,
    not the CWD, so the "nothing was written" assertion has to snapshot the
    script's own ``control/decks/`` and ``control/logs/`` before and after.
    """
    state: dict[str, tuple[int, int]] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        for path in d.rglob("*"):
            if path.is_file():
                st = path.stat()
                state[str(path)] = (st.st_size, st.st_mtime_ns)
    return state


class ParseNoOptionsUnitTests(unittest.TestCase):
    """``cliutil.parse_no_options`` itself -- the guard every script calls."""

    def test_empty_argv_is_accepted(self):
        """A bare invocation returns normally; the caller runs its sweep."""
        from harness import cliutil

        self.assertIsNone(cliutil.parse_no_options([], "doc"))

    def test_none_argv_reads_sys_argv(self):
        """``argv=None`` means "parse the process argv", so it must reject a
        bad one -- that is the path the real ``__main__`` invocation takes."""
        from harness import cliutil

        with unittest.mock.patch("sys.argv", ["prog"]):
            cliutil.parse_no_options(None, "doc")
        with unittest.mock.patch("sys.argv", ["prog", "--nope"]):
            with self.assertRaises(SystemExit) as cm:
                cliutil.parse_no_options(None, "doc")
        self.assertEqual(cm.exception.code, 2)

    def test_help_prints_the_description_and_exits_zero(self):
        from harness import cliutil

        out = io.StringIO()
        with self.assertRaises(SystemExit) as cm:
            with contextlib.redirect_stdout(out):
                cliutil.parse_no_options(["--help"], "the docstring")
        self.assertEqual(cm.exception.code, 0)
        self.assertIn("usage:", out.getvalue())
        self.assertIn("the docstring", out.getvalue())

    def test_unknown_flag_exits_two_with_usage_on_stderr(self):
        from harness import cliutil

        err = io.StringIO()
        with self.assertRaises(SystemExit) as cm:
            with contextlib.redirect_stderr(err):
                cliutil.parse_no_options(["--nope"], "the docstring")
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("unrecognized arguments", err.getvalue())

    def test_a_bare_dash_dash_is_rejected(self):
        """``--`` is rejected too, not silently accepted.

        With no option definitions there is no positional to consume the
        end-of-options marker, so argparse reports ``--`` unrecognized.
        That is the right contract for a script that takes no options:
        ``script --`` never silently reads as "run the sweep".
        """
        from harness import cliutil

        with self.assertRaises(SystemExit) as cm:
            cliutil.parse_no_options(["--"], "doc")
        self.assertEqual(cm.exception.code, 2)


class ControlArgvContractTests(unittest.TestCase):
    """The real ``__main__`` path of every control script the glob finds.

    Each invocation is a ``subprocess`` from a temp CWD, so the committed
    script is exercised, not an in-process import of it. No test here ever
    runs a grid: the guard exits before the sweep, and the tree-state
    comparison proves no file under the script's own ``control/decks/`` or
    ``control/logs/`` was created or modified. A bare (no-argument)
    invocation is deliberately not exercised -- on a PDK-equipped host that
    *is* the sweep; its unchanged acceptance is pinned by
    ``ParseNoOptionsUnitTests.test_empty_argv_is_accepted`` instead.
    """

    def _run(self, script: Path, *argv: str) -> subprocess.CompletedProcess:
        control = script.parent
        watch = [control / "decks", control / "logs"]
        before = _tree_state(watch)
        with tempfile.TemporaryDirectory() as cwd:
            proc = subprocess.run(
                [sys.executable, str(script), *argv],
                capture_output=True, text=True, cwd=cwd, timeout=120,
            )
        self.assertEqual(
            _tree_state(watch), before,
            f"{script.name} {' '.join(argv)} wrote under control/decks|logs",
        )
        return proc

    def test_help_prints_usage_and_exits_zero_without_simulating(self):
        for script in _control_scripts():
            with self.subTest(script=script.relative_to(SIM_DIR)):
                proc = self._run(script, "--help")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("usage:", proc.stdout)

    def test_an_unrecognized_flag_exits_nonzero_without_simulating(self):
        """The #512 hazard: this used to be the path that started the sweep."""
        for script in _control_scripts():
            with self.subTest(script=script.relative_to(SIM_DIR)):
                proc = self._run(script, "--nope")
                self.assertNotEqual(
                    proc.returncode, 0,
                    f"{script.relative_to(SIM_DIR)} ignored --nope and "
                    "would have run the sweep",
                )
                self.assertIn("unrecognized arguments", proc.stderr)


if __name__ == "__main__":
    unittest.main()
