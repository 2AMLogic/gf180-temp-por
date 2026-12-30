#!/usr/bin/env python3
"""Re-grade this block against the klayout-tools T1 checklist, and fail on rot.

    python3 signoff/check.py            # the gate CI runs
    python3 signoff/check.py --regen    # pinned grader only: rebuild + rewrite

`signoff/block-manifest.json` is this block's machine-readable T1 claim and
`signoff/tier-report.json` is the verdict `klt signoff --manifest` rendered
against it at commit time. Neither is worth anything if nobody re-runs it: a
manifest that cites `layout/reports/temp_por_top/drc.json` is a claim about
*that* report against *that* GDS, and the moment either moves without the
claim moving with it, the committed verdict is a statement about a tree that
no longer exists.

This script is what stops that. It re-runs the grader and checks the
committed evidence and verdict against the current tree (see signoff/README.md, "What the grader cannot check"):

1. **Hand-rolled evidence is self-consistent.** A generic evidence envelope
   (`"kind": "generic"`) is written by hand, and so is the `content_hash`
   inside it. `klt signoff` compares the manifest's pin against *the
   envelope's own recorded hash* -- it never opens the underlying artifact,
   so two hand-written hashes agreeing with each other proves nothing. This
   re-hashes the file the envelope's `source` names and requires it to match.
   Item 8 in signoff/README.md links to this pin or quotes the spec digest.
2. **Committed DRC/LVS reports still describe the committed GDS.** Delegated
   to `layout/lvs_reference.py --check-gds-hash`, which already does exactly
   this. `klt signoff` verifies the GDS hash only for the reports the
   manifest cites -- `temp_por_top`'s `drc.json`, `erc_supply.json` and,
   since the `klt 0.8.0` report, `lvs.json` (`input_verified: true`; `null`
   against the 0.6.0 one it replaced). Every other committed report -- the
   other cells', and `extract.json`, `stats.json`,
   `extracted-parasitics.json` for any cell -- is gated only here.
3. **The grader itself runs clean.** Exit 0 (`tier: "T1"`) or 3 (`tier:
   null`, at least one item unmet) are both fine -- an all-`unmet` report is
   a correct result. Exit 1/2 mean the manifest or the tiers doc is
   malformed, which is a real failure.
4. **The committed report still matches the rendered one.** Compared on a
   normalized projection (per-item `status`/`reason`, item 5 row coverage, counts, tier), so a
   `klt` release that merely adds a field does not trip it -- but a citation
   going stale, a check starting to fail, or the T1 checklist itself growing
   an item all do.

5. **Cited supply-ERC evidence still describes its inputs.** The pinned
   grader checks the GDS but not the supply spec's hash, so nothing else
   re-hashes the supply spec an `erc_supply.json` cited by the manifest was run against.
   `check_erc_supply_freshness` does, with no klt ERC invocation.

6. **Items 1, 2, 9 and 10 cite audited, hash-bound artifacts.** The grader
   proves the bound artifact's *bytes* are fresh; it cannot tell whether the
   inventory is complete or whether a file it describes has since changed.
   `signoff/inventories.py` rebuilds each inventory from the live tree and
   `check_anchored_evidence` fails on any changed, missing or newly added
   member, and on a manifest/envelope/artifact disagreement. Four
   documentation members (two READMEs under `sim/`, the root README and
   `ci.yml`) are listed by path and held to text assertions, not to a
   digest, so a wording edit to one of them is not a change here.
7. **Quoted LVS counts in the prose match the committed reports.**
   Hand-copied `N devices|nets|pins` aggregates in the live-evidence
   documents drift silently whenever a report is regenerated with new
   counts. `check_lvs_prose_counts` binds each quotation to the nearest
   preceding `layout/reports/<cell>/` citation and requires it to equal
   that cell's committed `lvs.json`, failing closed on anything it cannot
   bind unless it is an allowlisted historical quotation.

8. **No document restates the verdict as a hand-written count.** The grader
   never reads prose, so a sentence saying "9 of 11 items met" rots silently
   while the report beside it says 8. `check_prose_counts` forbids the
   aggregate outright rather than policing its value: `tier-report.json` is
   the answer of record, and prose should cite it, not copy it.

9. **Item 3's per-point tap-distance disclosure agrees with its report.**
   The deck's `comp.tap_distance.*` rules are a per-polygon transcription
   that passes the committed GDS, so the repo measures the DRM's body-tie
   distance per point with `klt tap-distance` and commits the report. `check_tap_distance_disclosure` binds that report to the
   committed GDS hash and every figure the prose quotes to the report, and
   requires the disclosure for as long as the report fails.

10. **Item 7's PEX report still describes the committed GDS.** `pex.json` is
   in none of the other guards: not in `lvs_reference.GDS_HASH_FIELDS`, and
   item 7 has no inventory artifact, so a regenerated `temp_por_top.gds`
   silently left the committed PEX evidence describing a layout revision that
   was no longer in the tree. `check_pex_input_freshness` re-hashes the GDS
   the report names and requires the manifest's `evidence["7"]` pin to agree
   with the report's own recorded hash. A re-run that has not landed can
   be declared in `signoff/owed-pex-rerun.json`, pinned to both digests and
   the owning issue, while item 7 is not graded `met`.

11. **Item 5 declares every measured and derived testbench row.** Validate those
   declarations against the inventory's classification before grading. Bind the
   simulation deck, includes and request to the live testbench for direct citations
   and model inputs, verify every requested reading across its full PVT grid,
   and apply the spec's strict current ceilings.

Pure stdlib; no PDK, no xschem, no ngspice. Only `klt` on PATH
(or `--klt EXE` / `--klt-pin`).
"""

from __future__ import annotations

import argparse
import atexit
import difflib
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "signoff"))
sys.path.insert(0, str(REPO_ROOT / "sim"))

import inventories  # noqa: E402
from harness import corners, klt_batch, report as sim_report, runner, testbench  # noqa: E402
from harness.pdk import Pdk  # noqa: E402

SIGNOFF_DIR = REPO_ROOT / "signoff"
MANIFEST = SIGNOFF_DIR / "block-manifest.json"
REPORT = SIGNOFF_DIR / "tier-report.json"
TOOLCHAIN = SIGNOFF_DIR / "toolchain.json"
EVIDENCE_DIR = SIGNOFF_DIR / "evidence"

# `klt signoff --manifest` exit codes that mean "the grader ran": 0 is
# tier T1, 3 is "ran fine, at least one item unmet". Anything else is a
# malformed manifest / unparsable tiers doc / usage error.
RAN_CLEAN = (0, 3)

# Documents that describe the T1 verdict in prose. `tier-report.json` is the
# answer of record; an aggregate copied into prose drifts the moment any
# item's status moves, and is only ever caught by a human reading the two side
# by side (#401 corrected one 8 -> 9; item 7 then reverted and #491 found both
# documents stale again). So the rule is negative: state no aggregate at all.
PROSE_COUNT_DOCS = ("README.md", "signoff/README.md")

# The T1 item total is deliberately NOT hand-typed here: the checker holding
# its own copy of the number it polices would rot exactly like the prose
# aggregates below (#565). `prose_count_patterns` reads the total from
# tier-report.json, the answer of record, each time the check runs.
def _t1_item_count(root: Path) -> int | None:
    """The T1 checklist size, read from `root`'s tier-report.json.

    Returns None when the report is missing or unparsable; the bare-fraction
    leg then stands down for that run while the counted leg keeps policing
    prose (check_drift flags the report itself).
    """
    try:
        count = json.loads(
            (root / "signoff" / "tier-report.json").read_text()
        )["t1_item_count"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return count if isinstance(count, int) else None


def prose_count_patterns(item_count: int | None):
    """What an aggregate T1 verdict looks like in prose. Deliberately NOT a bare
    `N/N`: both documents carry legitimate ratios that must keep passing --
    #145's "10/10 pass", `klt lvs`'s "145/145 nets", "30/81 points", and deck
    layer numbers such as "117/10". Single-item prose ("item 7 grades `unmet`")
    is legitimate too; only a multi-item enumeration is an aggregate.

    Only the bare-fraction leg needs `item_count`; the counted leg
    ("N of M items") is independent of the total, so a checklist that grows
    an item still has its prose policed by that leg even without a report.
    """
    patterns = [
        (
            r"\b\d+\s*(?:of|/)\s*\d+\s+(?:T1\s+)?items?\b",
            "an aggregate T1 item count",
        ),
    ]
    if item_count is not None:
        patterns.append(
            (
                rf"\b\d+\s*(?:of|/)\s*{item_count}\b",
                f"a count against the {item_count}-item T1 checklist",
            ),
        )
    patterns.append(
        (
            r"\bitems?\s+\d+(?:\s*,\s*\d+)*\s+and\s+\d+\s+(?:are\s+)?`?unmet`?",
            "a hand-written enumeration of which items are unmet",
        ),
    )
    return tuple(patterns)


def fail(msg: str) -> None:
    print(f"FAIL {msg}", file=sys.stderr)


sha256_file = inventories.sha256_file


def check_generic_envelopes() -> bool:
    """Every hand-rolled generic envelope's pinned hash matches its source."""
    ok = True
    if not EVIDENCE_DIR.is_dir():
        return ok
    for path in sorted(EVIDENCE_DIR.glob("*.json")):
        try:
            envelope = json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            fail(f"{path.relative_to(REPO_ROOT)}: unreadable ({exc})")
            ok = False
            continue
        if not isinstance(envelope, dict) or envelope.get("kind") != "generic":
            continue
        source = envelope.get("source")
        pinned = (envelope.get("provenance") or {}).get("input", {}).get(
            "content_hash"
        )
        rel = path.relative_to(REPO_ROOT)
        if not source:
            fail(
                f"{rel}: a generic envelope must name the artifact it wraps in "
                '"source", so its freshness can be re-derived'
            )
            ok = False
            continue
        if not pinned:
            fail(
                f"{rel}: no provenance.input.content_hash -- an unpinned generic "
                "envelope's freshness cannot be verified at all"
            )
            ok = False
            continue
        source_path = REPO_ROOT / source
        if not source_path.is_file():
            fail(f"{rel}: source {source!r} does not exist")
            ok = False
            continue
        actual = sha256_file(source_path)
        if actual != pinned:
            fail(
                f"{rel}: pinned {pinned} but {source} now hashes to {actual}.\n"
                f"     {source} changed since this characterization claim was "
                "made. Re-read it, update the envelope's summary if the\n"
                "     disclosed exceptions moved, then re-pin the hash here "
                "and in signoff/block-manifest.json and run --regen."
            )
            ok = False
            continue
        print(f"ok   {rel}: pinned hash matches {source}")
    return ok


def check_characterization_prose_pin(root: Path = REPO_ROOT) -> bool:
    """Item 8 must refer to the pinned envelope or quote a current digest."""
    try:
        actual = sha256_file(root / "spec/target-spec.md")
        readme = (root / "signoff/README.md").read_text()
    except OSError as exc:
        fail(f"cannot verify the item 8 characterization pin: {exc}")
        return False

    rows = re.findall(
        r"^[ \t]*\|[ \t]*8[ \t]*\|[ \t]*Characterization report[ \t]*\|.*",
        readme, re.MULTILINE,
    )
    if len(rows) != 1:
        fail(f"signoff/README.md: expected one item 8 row, found {len(rows)}")
        return False
    pins = re.findall(r"sha256:[^\s`|]*", rows[0])
    if not pins and "](evidence/characterization-report.json)" in rows[0]:
        return True
    if len(pins) == 1:
        pin = pins[0]
        if pin == actual or (
            re.fullmatch(r"sha256:[0-9a-f]{8,63}(?:…|\.\.\.)", pin)
            and actual.startswith(pin.rstrip(".…"))
        ):
            return True
    fail(f"signoff/README.md: item 8 must link to the characterization envelope "
         f"or quote the current spec digest {actual}. Found {pins}.")
    return False


def check_committed_report_hashes() -> bool:
    """layout/reports/ still describe the GDS actually committed."""
    script = REPO_ROOT / "layout" / "lvs_reference.py"
    if not script.is_file():
        fail("layout/lvs_reference.py is missing; cannot verify report freshness")
        return False
    proc = subprocess.run(
        [sys.executable, str(script), "--check-gds-hash"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    if proc.returncode != 0:
        fail(
            "layout/lvs_reference.py --check-gds-hash: a committed report no "
            "longer describes its committed .gds"
        )
        return False
    return True


def _erc_citations(manifest: dict) -> list[str]:
    """Manifest-cited evidence files for item 11 that are ERC reports."""
    cited = (manifest.get("evidence") or {}).get("11") or []
    if not isinstance(cited, list):
        cited = [cited]
    files = []
    for entry in cited:
        file = entry.get("file") if isinstance(entry, dict) else entry
        if isinstance(file, str) and Path(file).name.startswith("erc"):
            files.append(file)
    return files


def _erc_input_path(report: dict, key: str) -> str | None:
    """The repo-relative path a supply-ERC report names for ``key``.

    ``spec`` is a bare path string. ``file`` is one too through klt 0.7.0;
    from klt 0.8.0 it is ``{"path": ..., "scope": "repo"}``, the same
    report-level ``file`` object ``klt drc`` and ``klt extract`` write.
    """
    value = report.get(key)
    if isinstance(value, dict):
        value = value.get("path")
    return value if isinstance(value, str) and value else None


def check_erc_supply_freshness(
    root: Path = REPO_ROOT, manifest_path: Path | None = None
) -> bool:
    """A cited supply-ERC report's recorded hashes match its actual inputs.

    Re-hashes the GDS (the report's `file`) and the supply spec (its `spec`)
    and compares them to `provenance.input.content_hash` and
    `provenance.spec.content_hash`. Missing/unreadable report, input or
    recorded hash is a failure, never a silent skip. Pure stdlib.
    """
    manifest_path = manifest_path or root / "signoff" / "block-manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, ValueError) as exc:
        fail(f"{manifest_path}: unreadable manifest ({exc})")
        return False
    ok = True
    for rel in _erc_citations(manifest):
        report_path = root / rel
        try:
            report = json.loads(report_path.read_text())
        except (OSError, ValueError) as exc:
            fail(f"{rel}: cited by item 11 but unreadable ({exc})")
            ok = False
            continue
        prov = report.get("provenance") if isinstance(report, dict) else None
        prov = prov if isinstance(prov, dict) else {}
        for label, name_key, hash_key in (
            ("GDS", "file", "input"),
            ("supply spec", "spec", "spec"),
        ):
            name = _erc_input_path(report, name_key)
            recorded = (prov.get(hash_key) or {}).get("content_hash")
            field = f"provenance.{hash_key}.content_hash"
            if not name:
                fail(f"{rel}: no {name_key!r} naming the {label} it was run on")
                ok = False
                continue
            if not recorded:
                fail(
                    f"{rel}: no {field} -- the {label} freshness cannot be "
                    "verified. Regenerate the report with a klt that records it."
                )
                ok = False
                continue
            path = root / name
            try:
                actual = sha256_file(path)
            except OSError as exc:
                fail(f"{rel}: {label} {name!r} is missing or unreadable ({exc})")
                ok = False
                continue
            if actual != recorded:
                fail(
                    f"{rel}: {field} is {recorded} but {name} now hashes to "
                    f"{actual}.\n     The {label} changed since the supply ERC "
                    "ran (or the report was edited). Re-run klt erc against "
                    "the current files and commit the regenerated report; do "
                    "not hand-edit the hash."
                )
                ok = False
                continue
            print(f"ok   {rel}: {field} matches {name}")
    return ok


# Documents whose quoted `N devices|nets|pins` counts are policed against the
# committed reports. `spec/decision-records/` states what was true at its
# decision and `design/*.md` makes deliberately scoped (e.g. MOS-only)
# claims, so neither belongs here; `docs/ROADMAP.md` carries a live item-4
# row and is policed.
LVS_PROSE_DOCS = [
    "README.md",
    "layout/README.md",
    "signoff/README.md",
    "docs/ROADMAP.md",
]

# Quoted counts that are deliberately NOT live evidence -- history, ablation
# deltas, schematic-side or threshold claims -- and so must never be
# renumbered to match a report. Each entry is (doc, anchor, reason): the
# anchor is a substring of the doc that must still exist and must still
# contain the quotation it shields, so the allowlist itself cannot rot.
LVS_HISTORICAL_ALLOWLIST = [
    (
        "layout/README.md",
        "#532 dropped the count from 73 nets / 30 pins to 69/29",
        "#532 tap/tie history: temp_core's pre-tap LVS counts",
    ),
    (
        "layout/README.md",
        "Through #515 this compared 6/6 nets, 5/5 pins",
        "#532 tap/tie history: por_comparator_bias_okb_inv's pre-tap LVS counts",
    ),
    (
        "layout/README.md",
        "**50 devices** — all of them",
        "schematic-side count of design/bias_core.sch, not the LVS aggregate",
    ),
    (
        "layout/README.md",
        "54 nets collapse to 30",
        "#90 negative-control ablation: bias_core's old 54-net baseline",
    ),
    (
        "layout/README.md",
        "(54 → 53 nets)",
        "#90 negative-control ablation: bias_core's old 54-net baseline",
    ),
    (
        "layout/README.md",
        "21 devices, drawn from",
        "schematic-side count of design/por_comparator.sch",
    ),
    (
        "layout/README.md",
        "All 21 devices are now drawn",
        "schematic-side count of design/por_comparator.sch",
    ),
    (
        "layout/README.md",
        "from 238 to 239 devices",
        "historical delta naming when the XCC cap landed",
    ),
    (
        "layout/README.md",
        "drawing its 16 devices",
        "drawing-history claim about the #68-era MOS subset",
    ),
    (
        "layout/README.md",
        "collapses **54 nets to 30**",
        "#90 negative-control ablation: bias_core's old 54-net baseline",
    ),
    (
        "layout/README.md",
        "114 devices and the same",
        "pre-#259 delta inside the live row: XCC added a device and no net",
    ),
    (
        "layout/README.md",
        "below 18 devices",
        "device-count cross-over threshold, not a report quotation",
    ),
]

_COUNT_QUOTE_RE = re.compile(r"(\d+)(?:/(\d+))?\s+(devices|nets|pins)\b")
_REPORT_CITE_RE = re.compile(r"layout/reports/([A-Za-z0-9_]+)/")


def check_lvs_prose_counts(root: Path = REPO_ROOT) -> bool:
    """Quoted `N devices|nets|pins` counts match the committed reports.

    Every count quoted in `LVS_PROSE_DOCS` is bound to the nearest
    preceding `layout/reports/<cell>/` citation and compared against that
    cell's committed `lvs.json` `counts.<noun>.layout` (identical to
    `extract.json`'s `<noun>_count`). A quotation that cannot be bound
    fails closed unless an `LVS_HISTORICAL_ALLOWLIST` anchor shields it;
    an anchor that no longer exists or shields nothing also fails, so the
    allowlist cannot outlive the prose it describes. Pure stdlib.
    """
    ok = True
    report_cache: dict[str, dict | None] = {}
    for doc_rel in LVS_PROSE_DOCS:
        doc_path = root / doc_rel
        try:
            text = doc_path.read_text()
        except OSError as exc:
            fail(f"{doc_rel}: unreadable ({exc})")
            ok = False
            continue
        anchors = [
            (anchor, reason, [m.span() for m in re.finditer(re.escape(anchor), text)])
            for doc, anchor, reason in LVS_HISTORICAL_ALLOWLIST
            if doc == doc_rel
        ]
        for anchor, reason, spans in anchors:
            if not spans:
                fail(
                    f"{doc_rel}: allowlist anchor {anchor!r} ({reason}) no "
                    "longer appears -- the prose moved; prune or update the entry"
                )
                ok = False
        quotes = shielded = 0
        doc_ok = True
        for match in _COUNT_QUOTE_RE.finditer(text):
            if any(
                s <= match.start() and match.end() <= e
                for _, _, spans in anchors
                for s, e in spans
            ):
                shielded += 1
                continue
            quotes += 1
            line_no = text.count("\n", 0, match.start()) + 1
            cite = None
            for c in _REPORT_CITE_RE.finditer(text, 0, match.start()):
                cite = c.group(1)
            if cite is None:
                fail(
                    f"{doc_rel}:{line_no}: quotes {match.group(0)!r} but no "
                    "preceding layout/reports/<cell>/ citation binds it to a "
                    "cell. If it is deliberate history, add it to "
                    "LVS_HISTORICAL_ALLOWLIST with a reason"
                )
                doc_ok = ok = False
                continue
            if cite not in report_cache:
                try:
                    report = json.loads(
                        (root / "layout" / "reports" / cite / "lvs.json").read_text()
                    )
                    counts = {
                        noun: int(vals["layout"])
                        for noun, vals in report["counts"].items()
                    }
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    fail(f"layout/reports/{cite}/lvs.json: unreadable counts ({exc})")
                    counts = None
                report_cache[cite] = counts
            counts = report_cache[cite]
            if counts is None:
                doc_ok = ok = False
                continue
            noun = match.group(3)
            expected = counts.get(noun)
            got = [int(match.group(1))]
            if match.group(2) is not None:
                got.append(int(match.group(2)))
            if any(v != expected for v in got):
                fail(
                    f"{doc_rel}:{line_no}: quotes {match.group(0)!r} but "
                    f"layout/reports/{cite}/lvs.json says {expected} {noun}"
                )
                doc_ok = ok = False
        for anchor, reason, spans in anchors:
            if spans and not any(
                s <= q.start() and q.end() <= e
                for q in _COUNT_QUOTE_RE.finditer(text)
                for s, e in spans
            ):
                fail(
                    f"{doc_rel}: allowlist anchor {anchor!r} ({reason}) shields "
                    "no quoted count -- the prose moved; prune or update the entry"
                )
                doc_ok = ok = False
        if doc_ok:
            print(
                f"ok   {doc_rel}: {quotes} quoted LVS counts match their bound "
                f"reports ({shielded} allowlisted historical)"
            )
    return ok


def _repo_input(root: Path, descriptor: dict) -> Path:
    """Resolve a report's repo-scoped input under the checkout."""
    if not isinstance(descriptor, dict) or descriptor.get("scope") != "repo":
        raise ValueError(f"expected a repo-scoped input: {descriptor!r}")
    name = descriptor.get("path")
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        raise ValueError(f"expected a repo-relative input path: {name!r}")
    path = (root / name).resolve()
    path.relative_to(root.resolve())
    return path


_SPICE_INCLUDE = re.compile(
    r"""^[ \t]*\.inc(?:lude)?[ \t]+(?:"([^"\n]+)"|'([^'\n]+)'|(\S+))""",
    re.IGNORECASE | re.MULTILINE,
)


def _verify_sim_closure(root: Path, report: dict, pinned: str) -> testbench.Testbench:
    """Verify the staged inputs and return the testbench that supplied the fragment."""
    netlist = _repo_input(root, report["netlist"])
    closure = report["environment"]["netlist_closure"]
    if not isinstance(closure, list) or not closure:
        raise ValueError("missing simulation netlist closure")
    verified = {}
    for member in closure:
        path = _repo_input(root, member)
        actual = sha256_file(path)
        if actual != "sha256:" + member["sha256"]:
            raise ValueError(f"{member['path']} changed since the simulation")
        verified[path] = actual
    # The harness stages local .include/.inc directives. A truncated closure
    # could otherwise omit the very testbench whose bytes need checking.
    for path in verified:
        for match in _SPICE_INCLUDE.finditer(path.read_text()):
            name = next(group for group in match.groups() if group is not None)
            if (path.parent / name).resolve() not in verified:
                raise ValueError(f"{path.name}: included file {name!r} missing from netlist closure")
    if netlist not in verified:
        raise ValueError("staged netlist missing from netlist closure")
    recorded = report["provenance"]["input"]["content_hash"]
    if verified[netlist] != recorded or pinned != recorded:
        raise ValueError("staged netlist, provenance.input.content_hash and manifest pin disagree")

    # Resolve the experiment through the fragment actually included in the deck.
    # Schematic and extracted benches can share an experiment's records folder.
    directories = {path.parent for path in verified if (path.parent / testbench.MANIFEST_NAME).is_file()}
    benches = [testbench.load(directory) for directory in directories]
    matches = [tb for tb in benches if tb.netlist.resolve() in verified]
    if len(matches) != 1:
        raise ValueError("expected one testbench manifest naming a netlist in the verified closure")
    return matches[0]


_CURRENT_ROWS = {"por-iq", "temp-iq", "iq-total"}

# These four reviewed, append-only reports predate the in-deck request digest.
# Keep their original request and report SHA-256s independent of citation pins.
_LEGACY_SIM_PAIRS = {
    "sim/por-vth/records/20261225-132634-9a4235b-envelope/report.json": (
        "69aa8956823139a37beabb2332ab92f3b4470ebe5bce2ebee011ec9cdff24e4a",
        "3c02e7f0973a5b46c03f1c30764563acd5ece692ecbe279cd7eecd2579fbfc1d",
    ),
    "sim/por-ramp-rate/records/20261226-070002-6a24478-envelope/report.json": (
        "5351d581e9d9673c2acd62bbd9d6cc157ea68d85ffeafce40f47e091b89a0f83",
        "614ddadaec400c552e9b8b4175ed5c9b8664a53dfc88a6ec006f1aab59dfdbec",
    ),
    "sim/por-output-chain-pulse/records/20261226-082618-8dd4e76-envelope/report.json": (
        "b91aca37f60885978c7c9d25e25ba767c5ec1e0792492fb62c47f9e77f9ccca5",
        "5ca0f6fee8395f6627b904b61aa81e8e5ba5268627f735f65052c628aa778a37",
    ),
    "sim/temp-accuracy-vt/records/20261226-083410-8dd4e76-envelope/report.json": (
        "5bafe7380d449aced51aa1f3eabdac969274cbd0bcd022b9f943ad3ff0e54552",
        "f4ae1e342bc9e02e40910498008213c36dbad2f9fe8bfb8f54d397c4e59a4205",
    ),
}


def _current_ceiling_ua(spec: str, row: str) -> float:
    """Read the strict ceiling from the Target cell, ahead of any historical limit."""
    for line in spec.splitlines():
        fields = line.split("|", 4)
        if len(fields) > 3 and f'<a id="{row}">' in fields[1]:
            target = re.match(r"\s*\**<\s*(\d+(?:\.\d+)?)\s*[µu]A\b", fields[3])
            if target:
                return float(target[1])
    raise ValueError(f"{row}: expected a strict µA ceiling in the ratified Target column")


def _legacy_host_init(init: list[str], recorded: list[str] | None) -> tuple[str, ...]:
    """Recover a legacy request's shortest possible host prefix, or use its recorded input."""
    if not isinstance(init, list) or runner.THREAD_SETTING not in init:
        raise ValueError("request.json is missing the harness ngspice thread setting")
    if recorded is not None:
        if not isinstance(recorded, list) or not all(isinstance(line, str) for line in recorded):
            raise ValueError("invalid legacy host_ngspice_init")
        return tuple(recorded)
    # Before adding bench analyses the legacy composer always emitted these
    # two commands. Take only the shortest host prefix that could produce this
    # preamble after deduplication. Later bench commands must still replay.
    preamble = ("set numdgt=10", "set noaskquit")
    for size in range(init.index(runner.THREAD_SETTING) + 1, len(init) + 1):
        prefix = init[:size]
        remaining = [line for line in preamble if line not in prefix]
        if init[size:size + len(remaining)] == remaining:
            return tuple(prefix)
    raise ValueError("legacy request is missing the harness ngspice control preamble")


def _replay_sim_request(
    tb: testbench.Testbench, grid: list[corners.PvtPoint], netlist: Path, request: dict,
    legacy_init: list[str] | None = None,
) -> klt_batch.StagedRequest:
    """Rebuild the envelope with its archived PDK include and submitting host settings."""
    body = netlist.read_text()
    host_init = klt_batch.envelope_host_init(body)
    if host_init is None:
        host_init = _legacy_host_init(request["options"]["ngspice_init"], legacy_init)
    if runner.THREAD_SETTING not in host_init:
        raise ValueError("missing the harness ngspice thread setting in the host initialization")
    with tempfile.TemporaryDirectory(prefix="signoff-envelope-") as tmp:
        scratch = Path(tmp)
        pdk = Pdk(scratch / "pdk", request["models"]["pdk"], "archived design.ngspice")
        pdk.ngspice_dir.mkdir(parents=True)
        pdk.design_include.write_text(klt_batch.archived_design_include(body))
        cfg = klt_batch.BatchConfig(
            pdk, scratch, poll_timeout_s=request.get("batch", {}).get("poll_timeout_s"),
        )
        staged = runner.stage_batch_envelope(
            tb, pdk, grid, scratch / "decks", cfg, "envelope",
            timeout_s=request["options"]["timeout_s"], init=host_init,
        )

    # Stage includes relative to the archive. Any submitted temperature can
    # supply the body's initial temp_c, which klt rebinds at each coordinate.
    # Comments include the digest of the PDK file before staging stripped
    # its trailing newlines. Only executable cards have to reproduce here.
    def cards(text: str) -> list[str]:
        return [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("*")]

    archived = cards(body)
    differences = []
    for template in dict.fromkeys(unit.body for unit in staged.units):
        live = cards(klt_batch.staged_body(template, netlist.parent))
        if live == archived:
            return staged
        differences.append(list(difflib.unified_diff(archived, live, n=0, lineterm="")))
    diff = min(differences, key=len)
    raise ValueError(f"{netlist.name} disagrees with {tb.experiment}/{tb.directory.name}/tb.json:\n"
                     + "\n".join(diff[2:]))


def _verify_sim_request(
    root: Path, request: dict, netlist: Path, report: dict, entry: dict,
    tb: testbench.Testbench, grid: list[corners.PvtPoint],
) -> tuple[klt_batch.StagedRequest, list[dict], dict[str, float]]:
    """Verify the archived request's executable deck and measurements against the live bench."""
    staged = _replay_sim_request(tb, grid, netlist, request, entry.get("host_ngspice_init"))
    live = staged.request
    manifest = (tb.directory / testbench.MANIFEST_NAME).relative_to(root.resolve())
    # An envelope's axes form a Cartesian product. Submitting the same
    # points in another order changes neither their decks nor their readings.
    for axes in (live["corners"], request["corners"]):
        axes["process"].sort(key=lambda p: p["name"])
        axes["temperature_c"].sort()
        for values in axes["params"].values():
            values.sort()
    for field in sorted((request.keys() | live.keys()) - {"measurements"}):
        if request.get(field) != live.get(field):
            raise ValueError(f"request.json {field} disagrees with {manifest}")

    recorded = request["measurements"]
    tags = {m["spec_row"] for m in recorded if m.get("spec_row")}
    # With no row filter klt can derive credit from any tag in the report.
    reported_tags = {m["spec_row"] for m in report["measurements"] if m.get("spec_row")}
    claimed = set(entry.get("rows", tags | reported_tags))
    if claimed - tags:
        raise ValueError(f"no tagged request measurements for {', '.join(sorted(claimed - tags))}")
    spec = (root / inventories.SPEC).read_text()
    ceilings = {row: _current_ceiling_ua(spec, row) for row in tags & _CURRENT_ROWS}

    def definition(m: dict) -> dict:
        row = m.get("spec_row")
        result = m.copy()
        if row not in claimed:
            result.pop("spec_row", None)
        # Older requests used an inclusive current ceiling. Normalize that
        # endpoint for comparison, then enforce the strict spec on the readings.
        if row in ceilings and m["limits"].get("max") == ceilings[row]:
            result["limits"] = {**m["limits"], "max": math.nextafter(ceilings[row], -math.inf)}
        return result

    # A later expression may depend on an earlier one.
    if len(recorded) != len(live["measurements"]):
        raise ValueError("request.json measurement count disagrees with the active testbench")
    for original, expected in zip(recorded, live["measurements"]):
        if definition(original) != definition(expected):
            raise ValueError(f"request.json measurement {expected['name']} disagrees with {manifest}")
    # klt publishes top-level outputs and each step's non-intermediate readings.
    # Check the outputs first so a missing guard is named even if its inputs
    # (e.g. the last RESETn crossing) disappeared from the same corner.
    requested = list(recorded)
    for step in request.get("analysis_steps", []):
        requested.extend({**m, "name": f"{step['name']}.{m['name']}"}
                         for m in step["measurements"] if not m.get("intermediate"))
    return staged, requested, ceilings


def _verify_measurement(report: dict, indexed: dict, measurement: dict, ceiling: float | None) -> dict:
    name = measurement["name"]
    row = measurement.get("spec_row")
    limits = measurement["limits"] or {}
    lower = limits.get("min", -math.inf)
    upper = limits.get("max", math.inf)
    values = {}
    for cid, corner in indexed.items():
        location = f"{row} at {cid}" if row else cid
        readings = [m for m in corner["measurements"] if m["name"] == name]
        if len(readings) != 1:
            raise ValueError(f"{location}: expected one {name} reading, found {len(readings)}")
        reading = readings[0]
        value = reading.get("value")
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{location}: invalid {name} reading {value!r}")
        values[corner["corner_id"]] = value
        # A correctly reported failing simulation is still evidence.
        if all(item["status"] == "fail" for item in (reading, corner, measurement, report)):
            continue
        if ceiling is not None and value >= ceiling:
            raise ValueError(f"{location}: {value:g} µA violates the <{ceiling:g} µA ceiling")
        if not lower <= value <= upper:
            raise ValueError(f"{location}: {name} reading {value:g} violates {limits}")
        if reading["status"] != "pass":
            raise ValueError(f"{location}: {name} reading has status {reading['status']!r}")

    stats = sim_report.summarize_samples([(value, cid) for cid, value in values.items()])
    for label in ("min", "max"):
        extreme = stats[label]
        recorded = measurement[label]
        if recorded["value"] != extreme or values.get(recorded["corner_id"]) != extreme:
            raise ValueError(f"{name}: reported {label} disagrees with per-corner readings")
    if limits:
        worst = measurement.get("worst_case")
        if not isinstance(worst, dict):
            raise ValueError(f"{name}: missing worst_case for a limited measurement")
        cid = worst.get("corner_id")
        value = values.get(cid)
        if value is None or type(worst.get("value")) not in (int, float) or worst["value"] != value:
            raise ValueError(f"{name}: reported worst_case value disagrees with the reading at {cid}")
        # The least distance from a limit is attained at the low or high
        # endpoint. Accept every corner attaining that signed margin.
        binding = min(stats["min"] - lower, upper - stats["max"])
        corner_margin = min(value - lower, upper - value)
        margin = worst.get("margin")
        if type(margin) not in (int, float) or margin != corner_margin or margin != binding:
            raise ValueError(
                f"{name}: reported worst_case margin {margin!r} at {cid} "
                f"must match the corner's margin {corner_margin:g} and grid minimum {binding:g}"
            )
    return stats


def _verify_cited_measurements(
    report: dict, indexed: dict, requested: list[dict], ceilings: dict, checks: dict,
) -> None:
    """Verify each requested result, including untagged guards and their step readings."""
    summaries = {}
    for summary in report["measurements"]:
        name = summary["name"]
        if name in summaries:
            raise ValueError(f"duplicate report measurement {name}")
        summaries[name] = summary
    spreads = {}
    for expected in requested:
        name = expected["name"]
        if name not in summaries:
            raise ValueError(f"missing report measurement {name} declared in request.json")
        summary = summaries.pop(name)
        row = expected.get("spec_row")
        if (summary.get("spec_row"), summary["limits"]) != (row, expected.get("limits")):
            raise ValueError(f"{name}: reported row or limits disagree with request.json")
        stats = _verify_measurement(report, indexed, summary, ceilings.get(row))
        spreads[name] = stats["spread_pct"]
    for name, summary in summaries.items():
        if summary.get("limits") or summary.get("spec_row"):
            raise ValueError(f"{name}: report claims a check absent from request.json")
    for name, spec in checks.items():
        for failure in sim_report.spread_failures(name, spec, spreads.get(f"m_{name}")):
            value = failure["value"]
            observed = "n/a" if value is None else f"{value:g}%"
            raise ValueError(f"{name} {failure['kind']}={failure['limit']:g}%: got {observed} over the PVT grid")


def _is_item5_key(key: str) -> bool:
    """Identify item 5 aliases, including the grader's numeric spec_rows keys."""
    try:
        return int(key.partition(".")[0]) == 5
    except ValueError:
        return False


def check_item5_evidence(manifest_path: Path, root: Path = REPO_ROOT) -> bool:
    """Validate the item 5 declarations and replay the cited simulation inputs."""
    try:
        manifest = json.loads(manifest_path.read_text())
        spec_rows = manifest.get("spec_rows", {})
        evidence = manifest["evidence"]
        # This block grades item 5 through the bare key in both maps.
        # Reject aliases so the grader and these checks see the same entries.
        for field, section in (("spec_rows", spec_rows), ("evidence", evidence)):
            if not isinstance(section, dict):
                raise ValueError(f"{field} must be an object")
            for key in section:
                if key != "5" and _is_item5_key(key):
                    raise ValueError(f'{field}[{key!r}] is unsupported. Use {field}["5"].')
        rows = spec_rows.get("5", [])
        if not isinstance(rows, list):
            raise ValueError('spec_rows."5" must be a list')
        ids = [row["id"] for row in rows]
        if not all(isinstance(row_id, str) and row_id for row_id in ids):
            raise ValueError("row IDs must be nonempty strings")
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        fail(f"{manifest_path}: invalid item 5 manifest ({exc})")
        return False

    # ROW_BASIS also builds the inventory, including during regeneration.
    required = {name for name, row in inventories.ROW_BASIS.items()
                if row["kind"] in (inventories.MEASURED, inventories.DERIVED)}
    counts = Counter(ids)
    declared = set(counts)
    problems = {
        "missing": required - declared,
        "unexpected": declared - required,
        "duplicate": {row_id for row_id, count in counts.items() if count > 1},
    }
    for problem, row_ids in problems.items():
        if row_ids:
            fail(f'item 5 spec_rows."5": {problem} row IDs: {", ".join(sorted(row_ids))}')
    if any(problems.values()):
        return False
    return check_sim_input_freshness(root, evidence.get("5", []))


def _read_sim_evidence(path: Path) -> tuple[dict, str]:
    data = path.read_bytes()
    report = json.loads(data)
    if not isinstance(report, dict):
        raise ValueError("expected a JSON report object")
    return report, "sha256:" + hashlib.sha256(data).hexdigest()


def _verify_sim_report(
    root: Path, path: Path, report: dict, report_hash: str, citation: dict | None,
) -> None:
    """Replay a fleet report against the live bench for a citation or model input."""
    if report.get("kind") == "model-run":
        raise ValueError("expected a fleet simulation report")
    rel = path.relative_to(root.resolve()).as_posix()
    legacy = _LEGACY_SIM_PAIRS.get(rel)
    # A model already binds the source report's bytes. Its deck and request
    # still need the same verification as a directly cited simulation.
    deck_pin = report["provenance"]["input"]["content_hash"] if citation is None else citation["content_hash"]
    tb = _verify_sim_closure(root, report, deck_pin)
    grid = tb.required_grid()
    indexed = corners.index_envelope_corners(report, grid)
    request_path = path.with_name("request.json")
    request_bytes = request_path.read_bytes()
    request_hash = hashlib.sha256(request_bytes).hexdigest()
    if citation is not None and "sha256:" + request_hash != citation.get("request_content_hash"):
        raise ValueError("request.json disagrees with the citation's request_content_hash")
    request = json.loads(request_bytes)
    netlist = _repo_input(root, report["netlist"])
    if (request_path.parent / request["netlist"]).resolve() != netlist:
        raise ValueError("request.json and the simulation report name different netlists")
    # Model citations use the readings without claiming any of the source's row tags.
    replay_options = {"rows": []} if citation is None else citation
    staged, requested, ceilings = _verify_sim_request(root, request, netlist, report, replay_options, tb, grid)
    _verify_cited_measurements(report, indexed, requested, ceilings, tb.checks)
    klt_batch.check_envelope(report, staged, cfg=None)
    if legacy is None:
        klt_batch.check_envelope_input(report, netlist.read_bytes(), request_bytes)
    elif (request_hash, report_hash.removeprefix("sha256:")) != legacy:
        raise ValueError("request.json and report.json must match the reviewed legacy pair")
    print(f"ok   {rel}: verified deck, request and {len(requested)} requested measurements "
          f"at {len(indexed)} PVT coordinates")


def check_sim_input_freshness(root: Path, entries: list | str | dict) -> bool:
    """Check all item 5 simulations, including source reports used only by models."""
    if not isinstance(entries, list):
        entries = [entries]
    verified = {}
    model_inputs = {}
    evidence_errors = (OSError, KeyError, ValueError, TypeError, AttributeError, klt_batch.BatchError)
    ok = True
    for entry in entries:
        rel = entry.get("file") if isinstance(entry, dict) else entry
        try:
            report_path = _repo_input(root, {"path": rel, "scope": "repo"})
            report, report_hash = _read_sim_evidence(report_path)
            report_rel = report_path.relative_to(root.resolve()).as_posix()
            if report.get("kind") == "model-run" and report_rel not in _LEGACY_SIM_PAIRS:
                source = report["provenance"]["input"]
                source_path = _repo_input(root, source["path"])
                model_inputs.setdefault(source_path, []).append((rel, source["content_hash"]))
            else:
                if not isinstance(entry, dict):
                    raise ValueError("expected a simulation citation with deck and request pins")
                _verify_sim_report(root, report_path, report, report_hash, entry)
                verified[report_path] = report_hash
        except evidence_errors as exc:
            fail(f"item 5 citation {rel!r}: {exc}")
            ok = False

    for path, models in model_inputs.items():
        try:
            needs_replay = path not in verified
            if needs_replay:
                report, report_hash = _read_sim_evidence(path)
            else:
                report_hash = verified[path]
            for model, expected in models:
                if expected != report_hash:
                    raise ValueError(f"{model}: source report disagrees with provenance.input.content_hash")
            if needs_replay:
                _verify_sim_report(root, path, report, report_hash, citation=None)
        except evidence_errors as exc:
            fail(f"item 5 model source {path.relative_to(root.resolve())}: {exc}")
            ok = False
    return ok


PEX_OWED = "signoff/owed-pex-rerun.json"


def _pex_rerun_owed(root: Path, owed_path: Path, expected: dict) -> bool:
    """A stale item 7 report is tolerated only as exactly declared."""
    try:
        owed = json.loads(owed_path.read_text())
        items = json.loads((root / "signoff" / "tier-report.json").read_text())
        status = next(i["status"] for i in items["items"] if i.get("id") == 7)
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as exc:
        fail(f"{PEX_OWED}: cannot verify the declaration ({exc!r})")
        return False
    if not isinstance(owed, dict):
        fail(f"{PEX_OWED}: not a JSON object")
        return False
    wrong = [k for k, v in expected.items() if owed.get(k) != v]
    if wrong:
        fail(
            f"{PEX_OWED}: does not describe the current tree (mismatched: "
            f"{', '.join(wrong)}). {expected['gds']} or the PEX report changed "
            "since the re-run was declared owed."
        )
        return False
    issue = owed.get("issue")
    if not isinstance(issue, str) or not re.fullmatch(
        r"https://github\.com/[\w.-]+/[\w.-]+/issues/\d+", issue
    ):
        fail(f"{PEX_OWED}: `issue` must be the URL of the issue owning the re-run")
        return False
    if status == "met":
        fail(f"{PEX_OWED}: item 7 is graded met on a PEX report declared stale")
        return False
    print(
        f"warn {expected['report']}: STALE, re-run owed ({issue}). It does not "
        f"describe the committed {expected['gds']}."
    )
    return True


def check_pex_input_freshness(
    root: Path = REPO_ROOT, manifest_path: Path | None = None
) -> bool:
    """T1 item 7's cited PEX report still describes the committed GDS.

    Nothing else watches item 7: `pex.json` is absent from
    `lvs_reference.GDS_HASH_FIELDS`, item 7 has no inventory artifact, and the
    grader only checks the pins its manifest envelopes name -- so a regenerated
    top-cell GDS left the stale PEX report undetected through an entire
    layout-family merge. This mirrors `check_erc_supply_freshness`: it
    re-hashes the GDS the cited report names in `layout.path` and requires it
    to match the report's own `provenance.input.content_hash`, and requires
    the manifest's `evidence["7"].content_hash` pin (the GDS revision the run
    was taken against) to equal that same recorded hash. Missing/unreadable
    report, input or recorded hash is a failure, never a silent skip.

    The one exception is a re-run declared as owed (`PEX_OWED`): a GDS that
    moved past the report passes only while that file names the report, both
    digests and the owning issue exactly, and `tier-report.json` does not
    grade item 7 `met`. A further GDS or report change voids it, and a
    declaration left behind once the report is fresh fails.
    Pure stdlib.
    """
    manifest_path = manifest_path or root / "signoff" / "block-manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, ValueError) as exc:
        fail(f"{manifest_path}: unreadable manifest ({exc})")
        return False
    cited = (manifest.get("evidence") or {}).get("7")
    if not isinstance(cited, dict) or not isinstance(cited.get("file"), str):
        fail('manifest evidence["7"] does not name its report file')
        return False
    rel = cited["file"]
    report_path = root / rel
    try:
        report = json.loads(report_path.read_text())
    except (OSError, ValueError) as exc:
        fail(f"{rel}: cited by item 7 but unreadable ({exc})")
        return False
    if not isinstance(report, dict):
        fail(f"{rel}: cited by item 7 but not a JSON object")
        return False
    layout = report.get("layout") if isinstance(report.get("layout"), dict) else {}
    name = layout.get("path")
    prov = report.get("provenance") if isinstance(report.get("provenance"), dict) else {}
    recorded = (prov.get("input") or {}).get("content_hash")
    ok = True
    if not isinstance(name, str) or not name:
        fail(f"{rel}: no layout.path naming the GDS it was extracted from")
        ok = False
    elif not recorded:
        fail(
            f"{rel}: no provenance.input.content_hash -- the layout "
            "freshness cannot be verified. Regenerate the report with a klt "
            "that records it."
        )
        ok = False
    else:
        path = root / name
        try:
            actual = sha256_file(path)
        except OSError as exc:
            fail(f"{rel}: GDS {name!r} is missing or unreadable ({exc})")
            ok = False
        else:
            owed_path = root / PEX_OWED
            if actual != recorded and owed_path.is_file():
                expected = {
                    "report": rel,
                    "report_input_hash": recorded,
                    "gds": name,
                    "gds_hash": actual,
                }
                ok = _pex_rerun_owed(root, owed_path, expected)
            elif actual != recorded:
                fail(
                    f"{rel}: provenance.input.content_hash is {recorded} but "
                    f"{name} now hashes to {actual}.\n     The GDS changed "
                    "since the PEX extraction ran (or the report was edited). "
                    "Re-run the PEX grid against the current cell and commit "
                    "the regenerated report; do not hand-edit the hash."
                )
                ok = False
            elif owed_path.is_file():
                fail(
                    f"{PEX_OWED}: declares a PEX re-run as owed, but {rel} "
                    f"already matches {name}. Delete the declaration."
                )
                ok = False
            else:
                print(f"ok   {rel}: provenance.input.content_hash matches {name}")
    pinned = cited.get("content_hash")
    if recorded and pinned != recorded:
        fail(
            f'{rel}: manifest evidence["7"].content_hash is {pinned} but the '
            f"report records {recorded}.\n     The manifest pins a GDS "
            "revision the cited report was not produced from. Re-pin it to "
            "the revision the re-run actually measured."
        )
        ok = False
    elif recorded:
        print(f'ok   {rel}: manifest evidence["7"].content_hash matches the report')
    return ok


def check_prose_counts(root: Path = REPO_ROOT) -> bool:
    """No document restates the graded T1 verdict as a hand-written aggregate.

    A *negative* check on purpose: it asserts that no aggregate count appears,
    rather than parsing a sentence and comparing it with `t1_met_count`. There
    is no regex contract about which number is correct, and nothing here can
    itself go stale when an item's status moves.
    """
    ok = True
    item_count = _t1_item_count(root)
    if item_count is None:
        print(
            "warn signoff/tier-report.json is missing or unparsable: the "
            'bare-fraction prose leg ("N of <item total>") is not policed '
            "this run; the counted leg still is",
            file=sys.stderr,
        )
    for rel in PROSE_COUNT_DOCS:
        try:
            text = (root / rel).read_text()
        except OSError as exc:
            fail(f"{rel}: unreadable ({exc})")
            ok = False
            continue
        hits = []
        for pattern, what in prose_count_patterns(item_count):
            for match in re.finditer(pattern, text, re.IGNORECASE):
                line = text.count("\n", 0, match.start()) + 1
                hits.append((line, what, " ".join(match.group(0).split())))
        if hits:
            for line, what, snippet in sorted(hits):
                fail(f"{rel}:{line}: {what} in prose: {snippet!r}")
            print(
                "     the T1 verdict belongs in signoff/tier-report.json "
                "(tier, t1_met_count, per-item status), not in prose -- cite "
                "the report instead of copying a number that goes stale the "
                "moment an item moves",
                file=sys.stderr,
            )
            ok = False
        else:
            print(f"ok   {rel}: states no hand-written T1 verdict aggregate")
    return ok


# Item 3's per-point tap-distance disclosure (#735). The 0.6.0 deck carried
# no `comp.tap_distance.*` rule, and the 0.8.0 deck #400 pins carries it only
# as a per-polygon transcription, so the `drc.json` item 3 grades passes the
# DRM's 20 um `DF.13_LV` body-tie distance that fails per point; the repo
# measures it with `klt tap-distance` instead and commits the report beside
# the prose that cites it. The report records its input's sha256, so it is
# bound to the committed GDS the way the item 3/4/11 citations are, and the
# prose is bound to the report the way quoted LVS counts are.
TAP_DISTANCE_REPORT = "signoff/evidence/tap-distance/temp_por_top.tap-distance.json"
TAP_DISTANCE_GDS = "layout/cells/temp_por_top.gds"
TAP_DISTANCE_DOC = "signoff/README.md"

# A per-island row of the disclosure table: `| 3 | 41.201 µm | 41.148 µm |`.
_ISLAND_ROW_RE = re.compile(
    r"^\|\s*(\d+)\s*\|\s*(\d+(?:\.\d+)?)\s*[µμ]m\s*\|\s*(\d+(?:\.\d+)?)\s*[µμ]m\s*\|",
    re.MULTILINE,
)
_DISTANCE_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*[µμ]m")
_STATUS_QUOTE_RE = re.compile(r"`status:\s*(pass|fail)`")
_VIOLATIONS_RE = re.compile(r"\b(\d+)\s+violations?\b")
_ATX_HEADING_RE = re.compile(r"^#{1,6}\s", re.MULTILINE)
_FENCE_RE = re.compile(r"^\s*```")
# Whitespace between two tokens of a quoted shell command: spaces, with any
# number of `\`-newline continuations, so reflowing the command is harmless.
_SHELL_GAP = r"[ \t]*(?:\\\n[ \t]*)*"


def _quotes(value: float, figure: str) -> bool:
    """True when ``figure`` is ``value`` rounded to the figure's own decimals.

    ``41.2``, ``41.20`` and ``41.201`` all quote 41.201; ``41.25`` does not.
    """
    decimals = len(figure.partition(".")[2])
    return float(figure) == round(value, decimals)


def _markdown_sections(text: str) -> list[tuple[int, str]]:
    """Split ``text`` at ATX headings into ``[(offset, section), ...]``.

    A ``#`` line inside a fenced code block is not a heading, so fenced lines
    are blanked before the heading search -- length-preserving, so the
    offsets still slice the original ``text``.
    """
    masked, fenced = [], False
    for line in text.split("\n"):
        if _FENCE_RE.match(line):
            fenced = not fenced
            masked.append(" " * len(line))
        else:
            masked.append(" " * len(line) if fenced else line)
    starts = [m.start() for m in _ATX_HEADING_RE.finditer("\n".join(masked))]
    if not starts or starts[0] > 0:
        starts.insert(0, 0)
    bounds = starts + [len(text)]
    return [(a, text[a:b]) for a, b in zip(bounds, bounds[1:])]


def _invocation_re(report: dict) -> re.Pattern:
    """The ``klt tap-distance`` invocation that produced ``report``.

    Built from the report's own fields, so the command quoted in prose cannot
    drift from the measurement it claims to reproduce: reflowing it is
    accepted, an altered or reordered flag is not.
    """
    parts = [r"klt tap-distance", re.escape(report["file"])]
    for flag in ("subject", "taps", "island"):
        if report.get(flag) is not None:
            parts.append(rf"--{flag} '{re.escape(report[flag])}'")
    parts.append(rf"--max-distance-um {report['max_distance_um']:g}(?![\d.])")
    return re.compile(_SHELL_GAP.join(parts))


def check_tap_distance_disclosure(root: Path = REPO_ROOT) -> bool:
    """Item 3's per-point tap-distance disclosure agrees with its report (#735).

    The committed `klt tap-distance` report must describe the committed GDS
    (`input_hash`) and carry a real verdict. Every section of
    :data:`TAP_DISTANCE_DOC` that cites the report is then read against it:
    a quoted `status:`, a quoted violation count, the invocation, every
    `N µm` distance (it must be the limit or an island's own figure) and
    every table row (it must name a failing island, with that island's
    figures). While the report fails, each failing island needs a row; once
    it passes, nothing may describe it as failing. Missing or unreadable
    report, GDS or document is a failure, never a skip. Pure stdlib.
    """
    rel = TAP_DISTANCE_REPORT
    try:
        report = json.loads((root / rel).read_text())
    except (OSError, ValueError) as exc:
        fail(f"{rel}: unreadable ({exc})")
        return False
    if not isinstance(report, dict):
        fail(f"{rel}: not a JSON object")
        return False

    ok = True
    if report.get("file") != TAP_DISTANCE_GDS:
        fail(f"{rel}: describes {report.get('file')!r}, not {TAP_DISTANCE_GDS}")
        ok = False
    try:
        actual = sha256_file(root / TAP_DISTANCE_GDS)
    except OSError as exc:
        fail(f"{TAP_DISTANCE_GDS}: missing or unreadable ({exc})")
        return False
    if report.get("input_hash") != actual:
        fail(
            f"{rel}: input_hash is {report.get('input_hash')} but "
            f"{TAP_DISTANCE_GDS} now hashes to {actual}.\n"
            f"     The report is stale. Re-run the invocation quoted in "
            f"{TAP_DISTANCE_DOC} and commit its output; do not hand-edit "
            "the hash."
        )
        ok = False
    status = report.get("status")
    if status not in ("pass", "fail"):
        fail(
            f"{rel}: status is {status!r} -- only pass or fail is evidence. "
            "A rule that could not be evaluated is never a clean read."
        )
        return False
    try:
        islands = report["islands"]
        failing = {int(i["index"]): i for i in islands if i["status"] == "fail"}
        traceable = [float(report["max_distance_um"])]
        for island in islands:
            traceable += [
                float(island["measured_max_distance_um"]),
                float(island["lower_bound_um"]),
            ]
        invocation = _invocation_re(report)
        violations = report["violation_count"]
    except (KeyError, TypeError, ValueError) as exc:
        fail(f"{rel}: malformed ({exc!r})")
        return False
    if bool(failing) != (status == "fail"):
        fail(f"{rel}: status is {status!r} but it fails islands {sorted(failing)}")
        ok = False

    try:
        text = (root / TAP_DISTANCE_DOC).read_text()
    except OSError as exc:
        fail(f"{TAP_DISTANCE_DOC}: unreadable ({exc})")
        return False

    def line(offset: int) -> int:
        return text.count("\n", 0, offset) + 1

    def bad(msg: str, offset: int) -> None:
        nonlocal ok
        fail(f"{TAP_DISTANCE_DOC}:{line(offset)}: {msg}")
        ok = False

    rows: set[int] = set()
    cited = False
    for start, section in _markdown_sections(text):
        if rel not in section:
            continue
        cited = True
        if "klt tap-distance" in section and not invocation.search(section):
            bad(
                "quotes `klt tap-distance` but not the invocation the report "
                "was produced with (its file, subject, taps, island and limit)",
                start,
            )
        for m in _ISLAND_ROW_RE.finditer(section):
            index = int(m.group(1))
            island = failing.get(index)
            if island is None:
                bad(
                    f"discloses island {index} as failing, but {rel} does not "
                    "fail it",
                    start + m.start(),
                )
                continue
            rows.add(index)
            for field, quoted in (
                ("measured_max_distance_um", m.group(2)),
                ("lower_bound_um", m.group(3)),
            ):
                value = float(island[field])
                if not _quotes(value, quoted):
                    bad(
                        f"quotes {field} {quoted!r} µm for island {index} but "
                        f"{rel} says {value:.3f} µm",
                        start + m.start(),
                    )
        for m in _DISTANCE_RE.finditer(section):
            if not any(_quotes(v, m.group(1)) for v in traceable):
                bad(
                    f"quotes {m.group(0)!r} but no limit or island in {rel} "
                    "has that distance",
                    start + m.start(),
                )
        for m in _STATUS_QUOTE_RE.finditer(section):
            if m.group(1) != status:
                bad(
                    f"quotes 'status: {m.group(1)}' but {rel} reads "
                    f"`status: {status}`",
                    start + m.start(),
                )
        for m in _VIOLATIONS_RE.finditer(section):
            if int(m.group(1)) != violations:
                bad(
                    f"quotes {m.group(0)!r} but {rel} reports {violations} "
                    "violations",
                    start + m.start(),
                )

    missing = failing.keys() - rows
    if status == "fail" and not cited:
        fail(
            f"{rel} fails islands {sorted(failing)} but {TAP_DISTANCE_DOC} does "
            "not cite it: disclose the failure under item 3, with a table row "
            "per failing island"
        )
        ok = False
    elif missing:
        names = " and island ".join(str(i) for i in sorted(missing))
        fail(
            f"{TAP_DISTANCE_DOC}: island {names} fails in {rel} with no row in "
            "the disclosure table"
        )
        ok = False
    if ok:
        print(
            f"ok   {TAP_DISTANCE_DOC}: tap-distance disclosure matches {rel} "
            f"({status}, {len(failing)} failing island(s))"
        )
    return ok


def check_anchored_evidence(
    root: Path = REPO_ROOT, manifest_path: Path | None = None
) -> bool:
    """Items 1, 2, 9 and 10 cite hash-bound generic envelopes that are still true."""
    manifest_path = manifest_path or root / "signoff" / "block-manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, ValueError) as exc:
        fail(f"{manifest_path}: unreadable manifest ({exc})")
        return False
    ok = True
    for item in inventories.ITEM_ENVELOPES:
        problems = inventories.verify_item(root, item, manifest)
        for problem in problems:
            fail(problem)
        if problems:
            ok = False
            print(
                f"     T1 item {item}: if the change is intended, review it and run "
                "python3 signoff/check.py --regen",
                file=sys.stderr,
            )
        else:
            print(
                f"ok   T1 item {item}: {inventories.ITEM_ARTIFACTS[item]} is bound and "
                "describes the current tree"
            )
    return ok


def regen_anchored_evidence(
    root: Path = REPO_ROOT, manifest_path: Path | None = None
) -> bool:
    """Rebuild the inventories/envelopes and re-pin their manifest citations.

    Refuses (writes nothing) when the audit fails: no `pass` envelope is ever
    written over a claim the tree does not support.
    """
    manifest_path = manifest_path or root / "signoff" / "block-manifest.json"
    try:
        pins = inventories.write_all(root)
    except inventories.AuditError as exc:
        fail(f"audit failed, nothing written: {exc}")
        return False
    manifest = json.loads(manifest_path.read_text())
    for item, content_hash in pins.items():
        manifest["evidence"][str(item)] = {
            "file": inventories.ITEM_ENVELOPES[item],
            "content_hash": content_hash,
        }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print("wrote inventories, envelopes and manifest pins for T1 items 1, 2, 9, 10")
    return True


# A plain klayout-tools version, e.g. 0.9.1. Copied from
# sim/harness/klt_batch.py (_PIN_RE) rather than imported: that module lives
# in a package whose relative imports pull in PDK discovery, which would break
# this file's "Pure stdlib; no PDK" contract. Only the harness's pure
# coordinate and testbench readers are needed here.
_PIN_RE = re.compile(r"^[0-9]+(\.[0-9]+)*([.+-]?[0-9A-Za-z.]+)?$")


def pinned_klt(version: str) -> str:
    """Path of a wrapper that runs ``klt`` at exactly ``version``.

    The wrapper is ``uvx --from klayout-tools==<version> klt``: a throwaway
    environment resolved by uv's cache, so the host's installed ``klt`` is
    neither read nor modified. Deliberate, commented duplicate of
    ``pinned_klt`` in ``sim/harness/klt_batch.py`` (the original) -- see the
    ``_PIN_RE`` note above for why it is not imported.
    """
    if not _PIN_RE.match(version):
        raise ValueError(
            f"{version!r} is not a plain klayout-tools version (e.g. 0.9.1)"
        )
    base = Path(tempfile.mkdtemp(prefix="klt-pin-"))
    atexit.register(shutil.rmtree, base, ignore_errors=True)
    wrapper = base / "klt"
    wrapper.write_text(
        f'#!/bin/sh\nexec uvx --from "klayout-tools=={version}" klt "$@"\n'
    )
    wrapper.chmod(0o755)
    return str(wrapper)


def toolchain_pin_version() -> str:
    """The bare package version signoff/toolchain.json pins (e.g. ``0.9.1``).

    Deliberately raises (OSError/ValueError/KeyError/TypeError) instead of
    falling back: a version pin has no last-known literal worth trusting, and
    silently grading with a stale pin would be worse than refusing. The
    ``--klt-pin`` caller catches these and turns them into a clean
    ``parser.error``.
    """
    return json.loads(TOOLCHAIN.read_text())["klt"]["release"]["package_version"]


def klt_install_hint() -> str:
    """The pinned grader's install command: signoff/toolchain.json ``klt.install``.

    Single-sourced so a pin bump cannot leave a stale install hint in this
    file. When the JSON is unreadable, malformed, wrong-shaped (e.g. ``klt``
    a string, or a top-level list), or lacks ``klt.install``, fall back to
    the last-known literal: the missing-``klt`` guard must still print a
    usable hint, never a traceback.
    """
    try:
        hint = json.loads(TOOLCHAIN.read_text())["klt"]["install"]
        if isinstance(hint, str) and hint.strip():
            return hint
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return "uv tool install --force 'klayout-tools[yield]==0.9.1'"


def grader_version(klt: str = "klt") -> str:
    """What ``klt --version`` prints: the grader's build identity."""
    proc = subprocess.run([klt, "--version"], capture_output=True, text=True)
    return proc.stdout.strip() or proc.stderr.strip()


def pinned_grader_version() -> str | None:
    """The ``klt --version`` line signoff/toolchain.json pins, or None if unreadable."""
    try:
        return json.loads(TOOLCHAIN.read_text())["klt"]["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def grader_pin_state(klt: str = "klt") -> tuple[str | None, str | None]:
    """``(pinned, actual)`` grader build identities, from one pin read, one probe.

    ``pinned`` is None when signoff/toolchain.json has no readable klt version
    pin -- and then ``klt --version`` is not run, so ``actual`` is None too.
    """
    pinned = pinned_grader_version()
    if pinned is None:
        return None, None
    return pinned, grader_version(klt)


def check_toolchain_pin(klt: str = "klt") -> tuple[str | None, str | None]:
    """Warn -- never fail -- when the grader in use is not the pinned one.

    Returns the ``(pinned, actual)`` pair it observed -- ``(None, None)`` when
    the pin is unreadable -- so ``--regen`` can rule on this same probe rather
    than read the pin and launch the version command a second time.
    """
    pinned, actual = grader_pin_state(klt)
    if pinned is None:
        print(f"warn {TOOLCHAIN.name}: no readable klt version pin", file=sys.stderr)
        return None, None
    if actual != pinned:
        print(
            f"warn grader is {actual!r}, signoff/toolchain.json pins {pinned!r}.\n"
            "     Not a failure: a newer grader is how a newly-added T1 item "
            "reaches this repo.\n"
            "     Which failures this affects:\n"
            "       - citation-hash drift is computed from file digests and is "
            "NOT affected by this mismatch;\n"
            "         a drift failure below is real and can be re-anchored on "
            "this host.\n"
            "       - only a *verdict* difference is pin-sensitive.\n"
            "       - --regen refuses this grader rather than rewrite "
            "tier-report.json with its build\n"
            "         identity. Run it with the pinned grader instead (installs "
            "nothing host-wide):\n"
            "           python3 signoff/check.py --klt-pin --regen",
            file=sys.stderr,
        )
    else:
        print(f"ok   grader is the pinned {actual}")
    return pinned, actual


def check_regen_grader(
    klt: str = "klt", observed: tuple[str | None, str | None] | None = None
) -> bool:
    """`--regen` writes nothing unless the grader is the pinned one.

    The read-only gate tolerates any grader, but `--regen` stamps the verdict
    of record with the grader's `build` identity, and `projection()` leaves
    that block out of the drift comparison -- so a report written by an
    off-pin grader passes both this gate and CI. Refusing here is what keeps
    an off-pin `--regen` from putting an unreleased build's stamp in
    tier-report.json.

    ``observed`` is the pair ``check_toolchain_pin`` returned, so the gate
    rules on the probe already made; left None, it makes its own.
    """
    pinned, actual = observed if observed is not None else grader_pin_state(klt)
    if pinned is None:
        fail(
            "--regen needs the pinned grader, but signoff/toolchain.json has no "
            "readable klt version pin to check it against. Nothing was written."
        )
        return False
    if actual == pinned:
        return True
    fail(
        f"--regen needs the pinned grader: {actual!r} is not {pinned!r}, the "
        "build signoff/toolchain.json pins. Nothing was written.\n"
        "     Run: python3 signoff/check.py --klt-pin --regen"
    )
    return False


def run_grader(klt: str = "klt") -> tuple[dict, bool]:
    proc = subprocess.run(
        [
            klt,
            "signoff",
            "--manifest",
            str(MANIFEST.relative_to(REPO_ROOT)),
            "--format",
            "json",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode not in RAN_CLEAN:
        fail(
            f"klt signoff --manifest exited {proc.returncode} (expected 0 or 3). "
            "The manifest or the tiers doc is malformed:"
        )
        sys.stderr.write(proc.stderr)
        return {}, False
    try:
        return json.loads(proc.stdout), True
    except ValueError as exc:
        fail(f"klt signoff produced output that is not valid JSON: {exc}")
        return {}, False


def _item_verdict(item: dict) -> dict:
    verdict = {key: item.get(key) for key in ("tier", "id", "partition", "status", "reason")}
    if item.get("tier") == "T1" and item.get("id") == 5:
        # klt reports coverage under detail for unmet, row_coverage for met.
        coverage = item.get("row_coverage") or item.get("detail") or {}
        for key in ("row_sources", "uncovered_rows", "failed_rows", "unratified_rows", "declared_gaps"):
            verdict[key] = coverage.get(key)
        verdict["citations_graded"] = [
            {key: citation.get(key) for key in ("citation", "rows", "status", "reason")}
            for citation in item.get("citations_graded", [])
        ]
    return verdict


def projection(report: dict) -> dict:
    """The part of a tier report whose drift is a real, actionable change.

    Deliberately excludes `citation` detail and `schema_version`: a klt
    release that adds a citation field (e.g. issue #2002's DRC `coverage`
    block) is not rot, and should not fail this gate. Per-item
    `status`/`reason`, the item set itself, and the counts are what a reader
    of signoff/tier-report.json is relying on. Item 5 also publishes which
    rows each citation covers and which rows are failed, missing or declared gaps.
    """
    return {
        "block": report.get("block"),
        "kind": report.get("kind"),
        "tier": report.get("tier"),
        "t1_item_count": report.get("t1_item_count"),
        "t1_met_count": report.get("t1_met_count"),
        "items": [_item_verdict(item) for item in report.get("items", [])],
    }


def citation_hashes(report: dict) -> dict:
    """The report's evidence pins, keyed by item and citation field.

    Kept apart from `projection()` on purpose: new citation *fields* are not
    rot, but a hash the report cites that no longer matches the freshly
    graded one is a statement about a file version that no longer exists.
    """
    out = {}
    for item in report.get("items", []):
        cite = item.get("citation") or {}
        key = (item.get("tier"), item.get("id"), item.get("partition"))
        for field, value in (
            ("citation.content_hash", cite.get("content_hash")),
            (
                "artifact_binding.content_hash",
                (cite.get("artifact_binding") or {}).get("content_hash"),
            ),
        ):
            if value is not None:
                out[(*key, field)] = value
        # The singular citation repeats only the first entry of a list.
        # Include the length so a missing entry also changes a shared key.
        citations = item.get("citations") or []
        out[(*key, "citations.length")] = len(citations)
        for index, entry in enumerate(citations):
            out[(*key, f"citations[{index}]")] = (entry.get("file"), entry.get("content_hash"))
    return out


def check_no_stale(report: dict) -> bool:
    stale = [
        item
        for item in report.get("items", [])
        if item.get("reason") == "stale_evidence"
    ]
    if not stale:
        return True
    for item in stale:
        fail(
            f"T1 item {item.get('id')} ({item.get('title')}): stale_evidence -- "
            "the cited check ran against a different input revision than the "
            "manifest pins."
        )
    return False


def check_drift(report: dict) -> bool:
    if not REPORT.is_file():
        fail(
            f"{REPORT.relative_to(REPO_ROOT)} is missing. "
            "Run: python3 signoff/check.py --regen"
        )
        return False
    try:
        committed = json.loads(REPORT.read_text())
    except ValueError as exc:
        fail(f"{REPORT.relative_to(REPO_ROOT)} is not valid JSON: {exc}")
        return False
    want, got = projection(committed), projection(report)
    old_hashes, new_hashes = citation_hashes(committed), citation_hashes(report)
    stale = {
        k for k in old_hashes.keys() & new_hashes.keys() if old_hashes[k] != new_hashes[k]
    }
    if want == got and stale:
        fail(
            f"{REPORT.relative_to(REPO_ROOT)} cites evidence pins that differ "
            "from what the current tree grades to (verdicts unchanged):"
        )
        for key in sorted(stale, key=str):
            print(
                f"     ~ {key}: committed {old_hashes[key]} -> now {new_hashes[key]}",
                file=sys.stderr,
            )
        print("     Run: python3 signoff/check.py --regen", file=sys.stderr)
        return False
    if want == got:
        print(
            f"ok   {REPORT.relative_to(REPO_ROOT)} matches what the current "
            "tree grades to"
        )
        return True
    fail(
        f"{REPORT.relative_to(REPO_ROOT)} no longer matches what the current "
        "tree grades to."
    )
    by_id = {(i["tier"], i["id"], i["partition"]): i for i in want["items"]}
    for item in got["items"]:
        key = (item["tier"], item["id"], item["partition"])
        old = by_id.pop(key, None)
        if old is None:
            print(
                f"     + new checklist row {key}: {item['status']}"
                f" ({item['reason']})",
                file=sys.stderr,
            )
        elif old != item:
            for field, value in item.items():
                if old.get(field) != value:
                    print(
                        f"     ~ {key} {field}: committed {old.get(field)!r} -> now {value!r}",
                        file=sys.stderr,
                    )
    for key in by_id:
        print(f"     - checklist row {key} no longer rendered", file=sys.stderr)
    for field in ("block", "kind", "tier", "t1_item_count", "t1_met_count"):
        if want[field] != got[field]:
            print(
                f"     ~ {field}: committed {want[field]!r} -> now {got[field]!r}",
                file=sys.stderr,
            )
    print(
        "     If the new verdict is the correct one, regenerate the evidence "
        "record and commit it:\n"
        "       python3 signoff/check.py --regen\n"
        "     and update signoff/README.md's claim to match -- the prose and "
        "the report are one artifact, not two.",
        file=sys.stderr,
    )
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--regen",
        action="store_true",
        help=(
            "rebuild the item 1/2/9/10 inventories and rewrite signoff/tier-report.json from the current tree instead of "
            "comparing against it (refuses unless the grader is the pinned one)"
        ),
    )
    pin = parser.add_mutually_exclusive_group()
    pin.add_argument(
        "--klt",
        metavar="EXE",
        default="klt",
        help="grader executable to run (default: klt on PATH)",
    )
    pin.add_argument(
        "--klt-pin",
        nargs="?",
        const="",
        default=None,
        metavar="VERSION",
        help=(
            "grade with klayout-tools==VERSION from a throwaway `uvx` "
            "environment, installing nothing host-wide; VERSION defaults to "
            "signoff/toolchain.json's pin"
        ),
    )
    args = parser.parse_args(argv)

    klt = args.klt
    if args.klt_pin is not None:
        try:
            klt = pinned_klt(args.klt_pin or toolchain_pin_version())
        except (ValueError, OSError, KeyError, TypeError) as exc:
            parser.error(f"--klt-pin: {exc}")

    if shutil.which(klt) is None:
        fail(
            f"klt is not on PATH ({klt!r}). Install the pinned grader:\n"
            f"       {klt_install_hint()}\n"
            "     or, without touching the host: python3 signoff/check.py --klt-pin\n"
            "     (see signoff/toolchain.json for why this pin is separate "
            "from layout/toolchain.json's)"
        )
        return 1

    observed = check_toolchain_pin(klt)

    if args.regen and not check_regen_grader(klt, observed):
        return 1

    if not check_item5_evidence(MANIFEST):
        return 1
    if args.regen and not regen_anchored_evidence():
        return 1

    ok = check_generic_envelopes()
    ok = check_characterization_prose_pin() and ok
    ok = check_anchored_evidence() and ok
    ok = check_committed_report_hashes() and ok
    ok = check_erc_supply_freshness() and ok
    ok = check_lvs_prose_counts() and ok
    ok = check_pex_input_freshness() and ok
    ok = check_prose_counts() and ok
    ok = check_tap_distance_disclosure() and ok

    report, ran = run_grader(klt)
    if not ran:
        return 1

    if args.regen:
        REPORT.write_text(json.dumps(report, indent=2) + "\n")
        print(f"wrote {REPORT.relative_to(REPO_ROOT)}")
        print(
            f"     tier={report.get('tier')} "
            f"met={report.get('t1_met_count')}/{report.get('t1_item_count')}"
        )
        return 0 if ok else 1

    ok = check_no_stale(report) and ok
    ok = check_drift(report) and ok

    print(
        f"     tier={report.get('tier')} "
        f"met={report.get('t1_met_count')}/{report.get('t1_item_count')} "
        f"(source_doc={report.get('source_doc')})"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
