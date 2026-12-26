#!/usr/bin/env python3
"""Run the PDK's own ``gf180mcu.drc`` on ``temp_por_top`` (#845).

``make native-drc`` (or ``python3 layout/native_drc.py``) writes, under
``layout/reports/temp_por_top/``:

* ``drc-native.json`` -- the ``klt drc --engine klayout`` report, plus a
  ``native_run`` block naming what ``klt`` does not record (open_pdks
  revision, KLayout application version, whole-deck hash, drawn layers);
* ``drc-native-negative-control.json`` -- proof that the run reports a planted
  violation of a rule the curated deck does not model;

and ``layout/native-drc-coverage.md``, the rule-by-rule account of what the
curated deck leaves out. Findings are classified by hand in
``layout/native-drc-triage.md``; this script does not judge them.

The report is deliberately **not** named ``drc.json``: the deck-hash gate
(``lvs_reference.py --check-deck-hash``) requires every ``drc.json`` to name
the one curated deck.

Needs ``klayout``, ``uvx`` and the gf180mcuD PDK at the pinned revision.
``--render-only`` rewrites the coverage table from the committed report and
needs none of them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parent
REPO = LAYOUT_DIR.parent
GDS = LAYOUT_DIR / "cells" / "temp_por_top.gds"
REPORT_DIR = LAYOUT_DIR / "reports" / "temp_por_top"
REPORT = REPORT_DIR / "drc-native.json"
CONTROL = REPORT_DIR / "drc-native-negative-control.json"
CURATED = REPORT_DIR / "drc.json"
COVERAGE_MD = LAYOUT_DIR / "native-drc-coverage.md"
HELPER = LAYOUT_DIR / "native_drc_klayout.py"

#: DR-032: the authoritative open_pdks revision.
OPEN_PDKS_REV = "f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7"
KLAYOUT_VERSION = "0.30.12"
DECK_VARS = {"variant": "gf180mcuD", "decks": "all", "threads": "2"}

#: Rule categories the deck declares on a layout with no shapes at all.
EMPTY_LAYOUT_CATEGORIES = 763
#: ``density.rb`` declares its category only when the rule fires, so these are
#: added on top of the empty-layout set. Each follows from the block's own
#: coverage (COMP 5.4 %, Poly2 10.5 %, Metal1..5 6.2/1.7/0.4/0.7/0.4 % of the
#: bounding box) against the deck's 25/14/30 % floors, measured with
#: ``klayout.db`` independently of the deck run.
DENSITY_CATEGORIES = {
    "DCF.1b", "PL.8", "M1.4", "M2.4", "M3.4", "M4.4", "M5.4", "MT.3",
}
EXPECTED_CATEGORIES = EMPTY_LAYOUT_CATEGORIES + len(DENSITY_CATEGORIES)

CONTROL_RULE = "M2.2b"

DUALGATE, ESD, GUARD_RING = "55/0", "24/0", "167/5"


def sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def tree_hash(root: Path) -> tuple[str, int]:
    """Hash every deck source file (``klt``'s own tree hash covers only 6)."""
    digest = hashlib.sha256()
    files = sorted(
        p for p in root.rglob("*")
        if p.is_file() and p.suffix in (".rb", ".drc")
        and "testing" not in p.relative_to(root).parts
    )
    for path in files:
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return "sha256:" + digest.hexdigest(), len(files)


def klt_command() -> list[str]:
    """The evidence pin (``layout/toolchain.json``), in a throwaway env."""
    pin = json.loads((LAYOUT_DIR / "toolchain.json").read_text())
    version = pin["klt"]["release"]["package_version"]
    return ["uvx", "--with", f"klayout=={KLAYOUT_VERSION}",
            "--from", f"klayout-tools=={version}", "klt"]


def klayout_helper(**variables: object) -> None:
    command = ["klayout", "-b", "-r", str(HELPER)]
    for name, value in variables.items():
        command += ["-rd", f"{name}={value}"]
    subprocess.run(command, check=True, cwd=REPO)


def run_klt(args: list[str], allowed: tuple[int, ...]) -> dict:
    result = subprocess.run(
        klt_command() + args, cwd=REPO, capture_output=True, text=True
    )
    if result.returncode not in allowed:
        sys.exit(f"klt exited {result.returncode}:\n{result.stdout}{result.stderr}")
    return json.loads(result.stdout)


def native(gds: Path | str, deck: Path, *extra: str) -> dict:
    args = ["drc", str(gds), "--engine", "klayout", "--deck-file", str(deck),
            "--format", "json", *extra]
    for name, value in DECK_VARS.items():
        args += ["--deck-var", f"{name}={value}"]
    # 0 clean, 3 violations, 4 coverage unknown (no --expect-rule-categories).
    return run_klt(args, (0, 3, 4))


def run(pdk_root: Path) -> None:
    pdk = pdk_root / DECK_VARS["variant"]
    sources = (pdk / "SOURCES").read_text().strip()
    if sources != f"open_pdks {OPEN_PDKS_REV}":
        sys.exit(f"{pdk}/SOURCES says {sources!r}, not open_pdks {OPEN_PDKS_REV}")
    engine = subprocess.run(
        ["klayout", "-v"], capture_output=True, text=True, check=True
    ).stdout.strip()
    if engine != f"KLayout {KLAYOUT_VERSION}":
        sys.exit(f"{engine!r} on PATH, need KLayout {KLAYOUT_VERSION}")
    deck_dir = pdk / "libs.tech" / "klayout" / "tech" / "drc"
    deck = deck_dir / "gf180mcu.drc"
    deck_tree, deck_files = tree_hash(deck_dir)

    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        empty, planted, layers = tmp / "empty.gds", tmp / "planted.gds", tmp / "l.json"
        klayout_helper(mode="empty", out=empty)
        klayout_helper(mode="plant", gds=GDS, out=planted)
        klayout_helper(mode="layers", gds=GDS, out=layers)

        baseline = set(native(empty, deck)["coverage"]["rule_categories"])
        if len(baseline) != EMPTY_LAYOUT_CATEGORIES:
            sys.exit(f"empty layout declares {len(baseline)} categories, "
                     f"expected {EMPTY_LAYOUT_CATEGORIES}")

        gds_name = GDS.relative_to(REPO).as_posix()
        report = native(
            gds_name, deck, "--expect-rule-categories", str(EXPECTED_CATEGORIES),
            "--pdk", DECK_VARS["variant"], "--pdk-root", str(pdk_root),
        )
        categories = set(report["coverage"]["rule_categories"])
        if categories - baseline != DENSITY_CATEGORIES or baseline - categories:
            sys.exit(f"unexpected category set: +{sorted(categories - baseline)} "
                     f"-{sorted(baseline - categories)}")

        control_native = native(planted, deck)
        control_curated = run_klt(
            ["drc", str(planted), "--deck", "gf180mcu", "--format", "json"], (0,)
        )
        drawn = json.loads(layers.read_text())

    on_block = report["rule_counts"].get(CONTROL_RULE, 0)
    on_plant = control_native["rule_counts"].get(CONTROL_RULE, 0)
    curated_ids = json.loads(CURATED.read_text())["coverage"]["unmodeled_rules"]
    if on_block or not on_plant or CONTROL_RULE not in curated_ids:
        sys.exit(f"negative control failed: {CONTROL_RULE} block={on_block} "
                 f"planted={on_plant}")

    report["deck"] = "$PDK_ROOT/" + deck.relative_to(pdk_root).as_posix()
    report["native_run"] = {
        "open_pdks": OPEN_PDKS_REV,
        "klayout_application": engine,
        "deck_options": DECK_VARS,
        "deck_tree": {"content_hash": deck_tree, "file_count": deck_files},
        "expected_rule_categories": EXPECTED_CATEGORIES,
        "empty_layout_rule_categories": EMPTY_LAYOUT_CATEGORIES,
        "drawn_layers": drawn,
    }
    # No host paths in committed evidence.
    text = json.dumps(report, separators=(",", ":"))
    for root in {str(pdk_root), str(pdk_root.resolve())}:
        text = text.replace(root, "$PDK_ROOT")
    if str(Path.home()) in text:
        sys.exit("a host path survived in the report")
    REPORT.write_text(text + "\n")
    CONTROL.write_text(json.dumps({
        "rule": CONTROL_RULE,
        "planted": "Metal2 line 0.29 um from a 20 um x 20 um Metal2 plate, "
                   "added to temp_por_top (native_drc_klayout.py, mode=plant)",
        "base_layout": sha256(GDS),
        "native_count_on_block": on_block,
        "native_count_on_planted": on_plant,
        "curated_status_on_planted": control_curated["status"],
        "curated_violation_count_on_planted": control_curated["violation_count"],
    }, indent=2) + "\n")


# --- coverage account ------------------------------------------------------

#: Curated rules skipped for lack of geometry -> native categories covering
#: the same check, and the layer whose absence makes both vacuous.
SKIPPED_MAP: dict[str, tuple[list[str], str]] = {
    "comp.separation.guard_ring_mk.1": (["GR.2"], GUARD_RING),
    "comp.space.mv.1": (["DF.3a_MV"], DUALGATE),
    "comp.tap_distance.nwell.mv.1": (["DF.13_MV"], DUALGATE),
    "comp.tap_distance.psub.mv.1": (["DF.14_MV"], DUALGATE),
    "comp.width.mv.1": (["DF.1a_MV"], DUALGATE),
    "diode_mk.ongrid.1": (["diode_mk_OFFGRID"], "115/5"),
    "dnwell.ongrid.1": (["dnwell_OFFGRID"], "12/0"),
    "dualgate.ongrid.1": (["dualgate_OFFGRID"], DUALGATE),
    "dualgate.space.1": (["DV.2"], DUALGATE),
    "dualgate.width.1": (["DV.5"], DUALGATE),
    "efuse_mk.ongrid.1": (["efuse_mk_OFFGRID"], "80/5"),
    "esd.area.1": (["ESD.3a", "ESD.3b"], ESD),
    "esd.holes_area.1": (["ESD.3a", "ESD.3b"], ESD),
    "esd.overlap.comp.1": (["ESD.4a", "ESD.4b"], ESD),
    "esd.separation.nplus.1": (["ESD.8"], ESD),
    "esd.separation.pplus.1": (["ESD.8"], ESD),
    "esd.space.1": (["ESD.2"], ESD),
    "esd.width.1": (["ESD.1"], ESD),
    **{f"metal{n}.separation.guard_ring_mk.1": (["GR.2"], GUARD_RING)
       for n in range(1, 6)},
    "metaltop.separation.guard_ring_mk.1": (["GR.2"], GUARD_RING),
    "metaltop.ongrid.1": (["metal5_OFFGRID"], "53/0"),
    "metaltop.space.1": (["MT.2a"], "53/0"),
    "metaltop.width.1": (["MT.1"], "53/0"),
    "nwell.separation.guard_ring_mk.1": (["GR.2"], GUARD_RING),
    "pad.enclosing.metal5.1": (["pad_OFFGRID"], "37/0"),
    "pad.ongrid.1": (["pad_OFFGRID"], "37/0"),
    "plfuse.ongrid.1": (["plfuse_OFFGRID"], "125/5"),
    "poly2.separation.guard_ring_mk.1": (["GR.2"], GUARD_RING),
}

RUN, NA, UNCHECKED = "run natively", "not applicable", "still unchecked"


def classify(rule: str, categories: set[str], drawn: set[str]) -> tuple[str, str, str]:
    """``(disposition, native categories, reason)`` for one unmodeled rule id."""
    family = rule.split(".")[0]
    if family.startswith("MT30"):
        return NA, "-", "30K top metal only; gf180mcuD is 11K"
    for applies, layer, name in (
        (rule.endswith("_MV") or family == "DV", DUALGATE, "Dualgate"),
        (family == "ESD", ESD, "ESD implant"),
        (family == "GR", GUARD_RING, "GUARD_RING_MK"),
    ):
        if applies and layer not in drawn:
            declared = rule if rule in categories else "-"
            return NA, declared, f"no {name} ({layer}) drawn"
    if rule in categories:
        return RUN, rule, "same id"
    if rule == "M5.2b" and "MT.2b" in categories:
        return RUN, "MT.2b", "Metal5 is the top metal; the deck checks it as MT"
    if family == "MSLOT":
        number = rule.split(".")[1]
        mapped = [f"MSLOT{n}.{number}" for n in range(1, 6)]
        if all(name in categories for name in mapped):
            return RUN, "MSLOT1..5." + number, "one category per metal"
    return UNCHECKED, "-", "the native deck declares no category for it"


def render(report: dict, curated: dict) -> str:
    categories = set(report["coverage"]["rule_categories"])
    drawn = set(report["native_run"]["drawn_layers"])
    counts = report["rule_counts"]
    unmodeled = curated["coverage"]["unmodeled_rules"]
    skipped = curated["coverage"]["rules_skipped"]
    rows = [(rule, *classify(rule, categories, drawn)) for rule in unmodeled]

    missing = sorted(set(skipped) - set(SKIPPED_MAP))
    if missing:
        raise SystemExit(f"no native mapping for skipped rules: {missing}")

    out = [
        "# What the curated deck leaves out, against the native run",
        "",
        "Generated by `python3 layout/native_drc.py --render-only` from",
        "`layout/reports/temp_por_top/drc-native.json` and `drc.json`. Do not",
        "edit by hand. Findings are classified in",
        "[`native-drc-triage.md`](native-drc-triage.md).",
        "",
        "- **run natively**: the native run declared the category and the layout",
        "  has the option or marker the rule is gated on. Declared does not mean",
        "  the rule found shapes to measure.",
        "- **not applicable**: the metal option or the gating layer is absent.",
        "- **still unchecked**: neither deck checks it.",
        "",
        f"## The {len(unmodeled)} unmodeled rules",
        "",
        " · ".join(f"{sum(r[1] == k for r in rows)} {k}" for k in (RUN, NA, UNCHECKED)),
        "",
        "| Unmodeled id | Disposition | Native category | Markers | Mapping / reason |",
        "|---|---|---|---|---|",
    ]
    for rule, disposition, mapped, reason in rows:
        out.append(f"| `{rule}` | {disposition} | {mapped} | "
                   f"{counts.get(mapped, 0) if disposition == RUN else '-'} | {reason} |")
    out += [
        "",
        f"## The {len(skipped)} curated rules skipped for lack of geometry",
        "",
        "Each has a native counterpart that was declared, and each gating layer",
        "below is absent from the stream. That makes both decks vacuous, except",
        "for the three `metaltop` rules: the curated deck looks for a separate",
        "`53/0` layer, while the native deck treats Metal5 as the top metal and",
        f"so does check it (`MT.1`: {counts.get('MT.1', 0)} markers).",
        "",
        "| Curated id | Native counterpart | Curated gating layer | Drawn | Native markers |",
        "|---|---|---|---|---|",
    ]
    for rule in skipped:
        mapped, layer = SKIPPED_MAP[rule]
        absent = sorted(set(mapped) - categories)
        if absent:
            raise SystemExit(f"{rule}: native categories not declared: {absent}")
        out.append(f"| `{rule}` | {', '.join(mapped)} | {layer} | "
                   f"{'yes' if layer in drawn else 'no'} | "
                   f"{sum(counts.get(name, 0) for name in mapped)} |")
    unchecked = [f"`{r[0]}`" for r in rows if r[1] == UNCHECKED]
    out += [
        "",
        "## Unchecked by both decks",
        "",
        f"Of the two lists above: {', '.join(unchecked) or 'none'}.",
        "",
        "These lists are not the whole of what either deck omits. See the triage",
        "note's \"What neither list covers\".",
        "",
    ]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--render-only", action="store_true",
                        help="rewrite the coverage table from the committed report")
    parser.add_argument("--pdk-root", type=Path, default=Path(
        os.environ.get("PDK_ROOT") or Path.home() / ".ciel"))
    args = parser.parse_args()
    if not args.render_only:
        run(args.pdk_root)
    report = json.loads(REPORT.read_text())
    COVERAGE_MD.write_text(render(report, json.loads(CURATED.read_text())))
    print(f"{report['violation_count']} markers in "
          f"{len(report['rule_counts'])} rules; wrote {COVERAGE_MD.name}")


if __name__ == "__main__":
    main()
