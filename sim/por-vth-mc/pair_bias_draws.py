#!/usr/bin/env python3
"""Pair each five-pad draw with the bias_core draw that ran on the same seed.

    python3 sim/por-vth-mc/pair_bias_draws.py <por-vth-mc record-id> <bias-core-mc record-id> [--write]

Both benches give draw ``s`` of binding point ``b`` the seed
``seed_base + 100000*b + s``, and their seed bases differ by one. Draw ``s``
of the five-pad campaign and draw ``s + 1`` of the ``bias_core`` campaign
therefore run on the same seed, at the same binding point.

That the same seed gives the same ``bias_core`` devices in two different
decks is not assumed. Both benches read ``VREF`` and the settle detector's
input ``V(NBTOP) - V(NA)`` at 10.9 ms, and this script compares them on
every shared seed and counts the seeds on which they differ.

It then cross-tabulates the two draw accountings on the shared seeds: the
class ``sim/bias-core-mc/analyze_draws.py`` gave the cell alone against the
class ``sim/por-vth-mc/analyze_draws.py`` gave the assembly. For the valid
pairs that read an assert above their release it also sets the assembly's
assert rail beside the rail at which the flag dropped on the cell alone.

It reads the two ``<record-id>-draws.csv`` files and nothing else. It makes
no measurement and defines no class.

Stdlib only.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

EXPERIMENT_DIR = Path(__file__).resolve().parent
RECORDS_DIR = EXPERIMENT_DIR / "records"
REPO_ROOT = EXPERIMENT_DIR.parent.parent
BIAS_RECORDS_DIR = REPO_ROOT / "sim" / "bias-core-mc" / "records"

sys.path.insert(0, str(REPO_ROOT / "sim"))

from harness.cliutil import add_author_arg, now_iso, write_derived_record  # noqa: E402
from harness.report import RecordExists  # noqa: E402
from mc_draws import sample_ranges  # noqa: E402

#: The same quantity as each bench names it: (heading, five-pad column,
#: bias_core column, unit, agreement tolerance in that unit). The CSVs carry
#: seven significant digits, so a reading near 1.2 V is resolved to 1 uV.
SHARED_READINGS = (
    ("`VREF` at 10.9 ms", "vref_settle_late_v", "vref_hold_late_v", "V", 2e-6),
    ("`V(NBTOP) − V(NA)` at 10.9 ms", "dv_settle_late_mv", "dv_settle_late_mv", "mV", 2e-3),
)
VALID = "valid pair"
HOLDS = "holds through both"
#: Table order. The names are the two accountings' own; a class that is not
#: listed here is still tabulated, after these, in order of appearance.
BIAS_ORDER = (
    "never asserts", "drops out before the hold", "drops out in the hold",
    "drops out on the falling ramp", HOLDS, "unreadable",
)
POR_ORDER = (VALID, "missing crossing", "chatter", "timing/settling guard", "solver/measurement error")
HYSTERESIS = "v_hys_mv"
ASSERT_RAIL = "vpor_fall_v"
DROPOUT_RAIL = "v_ok_fall_v"


def read_draws(path: Path) -> list[dict]:
    """The rows of a ``-draws.csv``, with ``seed`` and ``sample`` as integers."""
    try:
        with open(path, newline="") as fh:
            rows = list(csv.DictReader(fh))
    except OSError as exc:
        raise FileNotFoundError(f"no draw accounting at {path}; run its analyze_draws.py --write first") from exc
    for row in rows:
        row["seed"] = int(row["seed"])
        row["sample"] = int(row["sample"])
    return rows


def _number(row: dict, column: str) -> float | None:
    value = row.get(column, "")
    return float(value) if value not in ("", None) else None


def pair(por: list[dict], bias: list[dict]) -> dict:
    """Join the two accountings on (binding point, seed).

    Returns the binding points in the five-pad campaign's order, the pairs
    per point as ``(five-pad row, bias_core row)``, and the rows of each
    campaign whose seed the other did not run.
    """
    for name, rows in (("five-pad", por), ("bias_core", bias)):
        keys = [(r["binding_point"], r["seed"]) for r in rows]
        if len(set(keys)) != len(keys):
            raise ValueError(f"the {name} accounting lists a (binding point, seed) twice")
    by_key = {(r["binding_point"], r["seed"]): r for r in bias}
    labels = list(dict.fromkeys(r["binding_point"] for r in por))
    pairs = {label: [] for label in labels}
    por_only = []
    for row in por:
        other = by_key.pop((row["binding_point"], row["seed"]), None)
        if other is None:
            por_only.append(row)
        else:
            pairs[row["binding_point"]].append((row, other))
    return {"labels": labels, "pairs": pairs, "por_only": por_only, "bias_only": list(by_key.values())}


def agreement(pairs: list[tuple[dict, dict]]) -> dict:
    """Per shared reading: pairs compared, pairs within tolerance, the rest."""
    out = {}
    for heading, por_col, bias_col, unit, tol in SHARED_READINGS:
        compared, differing = 0, []
        for a, b in pairs:
            x, y = _number(a, por_col), _number(b, bias_col)
            if x is None or y is None:
                continue
            compared += 1
            if abs(x - y) > tol:
                differing.append((a, b, x - y))
        out[heading] = {"compared": compared, "differing": differing, "unit": unit, "tolerance": tol}
    return out


def cross_table(pairs: list[tuple[dict, dict]]) -> Counter:
    """``(bias_core class, five-pad class) -> number of shared seeds``."""
    return Counter((b["class"], a["class"]) for a, b in pairs)


def inverted(pairs: list[tuple[dict, dict]]) -> list[tuple[dict, dict]]:
    """The valid pairs that read an assert above their release."""
    return [
        (a, b) for a, b in pairs
        if a["class"] == VALID and (_number(a, HYSTERESIS) or 0.0) < 0
    ]


def _ordered(present, order: tuple[str, ...]) -> list[str]:
    """The classes that occur, in ``order``, then any others as they appear."""
    seen = list(dict.fromkeys(present))
    return [c for c in order if c in seen] + [c for c in seen if c not in order]


def render(por_id: str, bias_id: str, joined: dict, when: str, author: str) -> str:
    labels = joined["labels"]
    everything = [p for label in labels for p in joined["pairs"][label]]
    por_n = len(everything) + len(joined["por_only"])
    bias_n = len(everything) + len(joined["bias_only"])
    agree = agreement(everything)
    total = cross_table(everything)
    bias_classes = _ordered((b["class"] for _, b in everything), BIAS_ORDER)
    por_classes = _ordered((a["class"] for a, _ in everything), POR_ORDER)
    held_without_pair = [(a, b) for a, b in everything if b["class"] == HOLDS and a["class"] != VALID]
    pair_without_hold = [(a, b) for a, b in everything if a["class"] == VALID and b["class"] != HOLDS]
    flipped = inverted(everything)
    rail_gaps = [
        abs(_number(a, ASSERT_RAIL) - _number(b, DROPOUT_RAIL))
        for a, b in flipped
        if _number(a, ASSERT_RAIL) is not None and _number(b, DROPOUT_RAIL) is not None
    ]
    out = [
        f"# Record {por_id}-bias-pairs (derived)",
        "",
        f"- **Record ID**: {por_id}-bias-pairs",
        "- **Claim**: no spec row. On the seeds the five-pad campaign "
        f"`sim/por-vth-mc/records/{por_id}.md` shares with the `bias_core` campaign "
        f"`sim/bias-core-mc/records/{bias_id}.md`: whether both benches simulate the same "
        "`bias_core`, and how the class the cell alone was put in lines up with the class the "
        "assembly was put in. It supports attributing five-pad draws without a valid threshold "
        "pair to `BIAS_OK`. Derived from the two draw accountings; it makes no measurement and "
        "replaces no existing record.",
        "- **Netlist provenance**: derived — no simulation of its own. Both source records are "
        "schematic; see their own **Netlist provenance** fields.",
        "- **Corner matrix run**: none of its own. The binding points are the source records'.",
        "- **Statistical convention**: no statistic is computed. Counts are over the seeds both "
        "campaigns ran at a binding point. The seed of draw `s` at binding point `b` is "
        "`seed_base + 100000*b + s` in both benches, and the seed bases differ by one, so a "
        "five-pad draw shares its seed with the `bias_core` draw one sample later.",
        "- **Result**:",
        "",
        "### Shared seeds",
        "",
        f"The five-pad accounting lists {por_n} draws and the `bias_core` accounting {bias_n}. "
        f"{len(everything)} seeds are in both.",
        "",
        "| binding point | shared seeds | five-pad only (sample) | `bias_core` only (sample) |",
        "|---|---:|---|---|",
    ]
    for label in labels:
        mine = [r["sample"] for r in joined["por_only"] if r["binding_point"] == label]
        theirs = [r["sample"] for r in joined["bias_only"] if r["binding_point"] == label]
        out.append(
            f"| `{label}` | {len(joined['pairs'][label])} | {sample_ranges(mine)} | {sample_ranges(theirs)} |"
        )
    out += [
        "",
        "### Is it the same `bias_core` on a shared seed?",
        "",
        "Both benches read these at 10.9 ms, in the hold at full supply. The draw accountings "
        "carry seven significant digits.",
        "",
        "| reading | shared seeds compared | agree within | differ by more |",
        "|---|---:|---|---:|",
    ]
    for heading, a in agree.items():
        out.append(
            f"| {heading} | {a['compared']} | {a['tolerance']:g} {a['unit']} | {len(a['differing'])} |"
        )
    for heading, a in agree.items():
        for x, y, delta in a["differing"]:
            out.append(
                f"- {heading} differs by {delta:+.6g} {a['unit']} at `{x['binding_point']}` seed {x['seed']} "
                f"(five-pad sample {x['sample']}, class {x['class']}; `bias_core` sample {y['sample']}, "
                f"class {y['class']})."
            )
    out += [
        "",
        "### Class of the cell alone against class of the assembly",
        "",
        "Rows are the `bias_core` classes, columns the five-pad classes, counts are shared seeds.",
    ]
    for label, group in [("all binding points", everything)] + [(f"`{l}`", joined["pairs"][l]) for l in labels]:
        table = cross_table(group)
        out += [
            "",
            f"| {label} | " + " | ".join(por_classes) + " | sum |",
            "|---|" + "---:|" * (len(por_classes) + 1),
        ]
        for b in bias_classes:
            counts = [table.get((b, p), 0) for p in por_classes]
            out.append(f"| {b} | " + " | ".join(str(c) for c in counts) + f" | {sum(counts)} |")
        sums = [sum(table.get((b, p), 0) for b in bias_classes) for p in por_classes]
        out.append("| sum | " + " | ".join(str(c) for c in sums) + f" | {sum(sums)} |")
    out += [
        "",
        "### What the table says",
        "",
        f"- Of the {sum(1 for a, _ in everything if a['class'] != VALID)} shared seeds without a valid "
        f"five-pad pair, {len(held_without_pair)} are seeds on which the cell alone holds `BIAS_OK` "
        "through the hold and the falling ramp"
        + (
            ": " + ", ".join(
                f"{n} {cls}" for cls, n in Counter(a["class"] for a, _ in held_without_pair).items()
            ) + "."
            if held_without_pair else "."
        ),
        f"- Of the {sum(1 for a, _ in everything if a['class'] == VALID)} shared seeds with a valid "
        f"five-pad pair, {len(pair_without_hold)} are seeds on which the cell alone does not hold the flag"
        + (
            ": " + ", ".join(
                f"{n} {cls}" for cls, n in Counter(b["class"] for _, b in pair_without_hold).items()
            ) + "."
            if pair_without_hold else "."
        ),
        f"- {len(flipped)} valid pairs on shared seeds read an assert above their release. "
        + (
            "By the class of the cell alone: "
            + ", ".join(f"{n} {cls}" for cls, n in Counter(b["class"] for _, b in flipped).items()) + ". "
            if flipped else ""
        )
        + (
            f"On the {len(rail_gaps)} of them with a timed dropout on the cell alone, the assembly's "
            f"assert rail and the cell's dropout rail differ by at most {max(rail_gaps) * 1e3:.3g} mV."
            if rail_gaps else ""
        ),
        "",
        "- **Links**:",
        f"  - Five-pad draw accounting: `sim/por-vth-mc/records/{por_id}-draws.csv` "
        f"(`sim/por-vth-mc/records/{por_id}-draws.md`)",
        f"  - `bias_core` draw accounting: `sim/bias-core-mc/records/{bias_id}-draws.csv` "
        f"(`sim/bias-core-mc/records/{bias_id}-draws.md`)",
        "  - Derivation: `sim/por-vth-mc/pair_bias_draws.py`",
        f"- **Timestamp / author**: {when}, {author}",
        "- **Supersedes**: (none)",
        "",
        "---",
        "",
        "Written by `sim/por-vth-mc/pair_bias_draws.py`. Append-only: never edit or delete this",
        "file — a re-derivation mints a new record (see `sim/README.md`).",
        "",
    ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pair five-pad draws with bias_core draws by seed.")
    parser.add_argument("por_record_id", help="the por-vth-mc <record-id>")
    parser.add_argument("bias_record_id", help="the bias-core-mc <record-id>")
    parser.add_argument("--write", action="store_true",
                        help="write records/<por-record-id>-bias-pairs.md (default: stdout)")
    add_author_arg(parser)
    args = parser.parse_args(argv)
    try:
        joined = pair(
            read_draws(RECORDS_DIR / f"{args.por_record_id}-draws.csv"),
            read_draws(BIAS_RECORDS_DIR / f"{args.bias_record_id}-draws.csv"),
        )
    except (FileNotFoundError, ValueError, KeyError) as exc:
        print(exc, file=sys.stderr)
        return 2
    text = render(args.por_record_id, args.bias_record_id, joined, now_iso(), args.author)
    if not args.write:
        print(text)
        return 0
    try:
        path = write_derived_record(text, RECORDS_DIR, f"{args.por_record_id}-bias-pairs.md")
    except RecordExists as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
