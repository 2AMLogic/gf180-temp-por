"""Shared rung-record parsing for the #60/#74 derived-record scripts.

Both ``analyze_boundary.py`` (issue #60's boundary bracket) and
``analyze_transition_band.py`` (issue #74's transition-band characterization)
read the same full-81-point-grid ``records/*.md`` "rung" records, produced by
``sim/run_corners.py`` per ``sim/README.md``. Each rung record's own
``Claim`` line is the only place the rung's falling-slew rate is recorded
(``testbench/`` is overwritten between rungs), so this module is the single
place that grammar is parsed, rather than two independently-maintained
copies.

Exports ``CLAIM_RE``, ``ROW_RE``, ``TIMESTAMP_RE``, ``DERIVED_SUFFIX_RE``,
``is_source_record()``, ``Rung``, ``parse_record()``, ``rungs_of()`` and --
the reductions both derived records start from (#720) -- ``CornerBracket``,
``corner_brackets()``, ``band_extent()`` and ``derived_from_lines()``.
Nothing here runs a simulation or makes a measurement of its own; it only
reduces the ``pass/fail`` column and Claim text already written into each
source record.

``DERIVED_SUFFIX_RE`` / ``is_source_record()`` are the one shared place that
knows which ``records/*.md`` filename stems are themselves derived records
(``analyze_boundary.py``'s ``-boundary``, ``analyze_transition_band.py``'s
``-transition-band`` and ``sim/postlayout_delta.py``'s ``-postlayout-delta``
and its numeric revisions)
rather than a raw ladder "rung" record ``parse_record`` can actually parse.
Both scripts glob the same ``records/`` directory and must skip every
derived-record kind, not just their own, or they crash trying to parse a
sibling script's output as an 81-point grid (#122; the delta companion, #791).

``Rung.provenance`` / ``rungs_of()`` are the same idea applied to the OTHER
way this ladder can be silently mixed (#188). Since #86/#87 a rung can be run
against either the schematic export or the extracted post-layout netlist, and
both mint an ordinary rung record in this same ``records/`` directory. A
ladder is only a ladder if every rung sits on the same DUT: mixing them puts
two different circuits on one slew axis, and once a rung has been run at the
same slew at both levels it also puts two contradictory verdicts at one x
value. So every caller selects ONE provenance rather than globbing blindly,
and the derived records say which one they are.

``rungs_of()`` / ``corner_brackets()`` / ``band_extent()`` /
``derived_from_lines()`` are the ladder-level half of that same idea (#720).
Until #720 each derived-record script sorted the rungs by slew, checked that
every rung carried the same corner set, reduced each corner to its PASS/FAIL
bracket, measured the non-monotonic band and rendered the ``**Derived
from**`` citation block for itself -- two hand-kept copies of each, and the
non-monotonic predicate in particular is one a copy can silently change.
``rungs_of()`` now hands the ladder back in slew order and already checked,
and the rest are functions of that ladder, so both records reduce it
identically or not at all.

``parse_record()`` reads every rate the Claim line spells, not the first it
can find (#727). The Claim is free prose, and the natural way to word a
supersession names the superseded rung's rate as well as the record's own;
a positional read took the first and returned a plausible-looking wrong
slew, where #723's unreadable Claim at least crashed. A Claim that spells
more than one rate is now refused; the same rate repeated is not.

``USE_RECORD_FLAG`` / ``add_use_record_argument()`` / ``use_record_lines()``
are the CLI face of the one decision ``rungs_of()`` refuses to make itself
(#723). A rung and its re-run sit at the same slew, and a ladder carries one
rung per slew; which record the ladder carries there is an operator's
per-run choice (the #723 ruling, option a), made through a repeatable
``--use-record <record-id>`` on both scripts and handed to
``rungs_of(chosen=...)``. Nothing is inferred from any record's ``Supersedes``
field, and the flag is defined here once so the refusal that points at it
names a flag the scripts really take.
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

DERIVED_SUFFIX_RE = re.compile(r"-(?:boundary|transition-band|postlayout-delta(?:-v[0-9]+)?)\Z")


def is_source_record(path: Path) -> bool:
    """True if ``path`` is a raw ladder rung record, not a derived one.

    Only a true trailing-stem match excludes a record -- a rung record whose
    id merely *contains* "boundary", "transition-band" or "postlayout-delta"
    mid-string (not as its own filename suffix) is still a source record and
    must be parsed.
    """
    if DERIVED_SUFFIX_RE.search(path.stem):
        return False
    # The matched reset-pulse bench uses this same dip and records directory.
    # Its verdict also grades the subsequent hold, outside the rung criterion.
    provenance = "- **Netlist provenance**: schematic (`sim/por-brownout-slew/testbench-hold/"
    if path.is_file():
        with path.open() as record:
            return not any(line.startswith(provenance) for line in record)
    return True


#: One occurrence of the rung's rate on a Claim line, in each of the three
#: shapes the committed records spell it -- all anchored on the word "rung",
#: so a rate mentioned in passing does not read as the rung's own; the label
#: may be followed by the rate restated in brackets. Scanned for EVERY
#: occurrence (#727): the lazy ``.*?`` prefix each alternative used to carry
#: stopped at the first, so a Claim naming two rates parsed to that one. The
#: last alternative looks ahead to its "rung" instead of consuming it, so a
#: label starting at that same word is still read.
CLAIM_RE = re.compile(
    r"rung '?(?P<label>[a-z]-slew-(?P<label_mvus>[0-9.]+)mvus)'?"
    r"(?: \((?P<restated_mvus>[0-9.]+) mV/us\))?"
    r"|rung (?P<bare_mvus>[0-9.]+) mV/us"
    r"|(?P<before_mvus>[0-9.]+) mV/us(?= rung)"
)
ROW_RE = re.compile(
    r"^\s*\|\s*`([a-z0-9_.\-]+)`\s*\|.*\|\s*(PASS|FAIL[^|]*)\s*\|\s*$"
)
TIMESTAMP_RE = re.compile(r"^# Record (\d{8}-\d{6}-[0-9a-f]+)\s*$")
#: ``- **Netlist provenance**: schematic (`...`)`` / ``... extracted (`...`)``
#: -- the field sim/README.md requires every record to carry.
PROVENANCE_RE = re.compile(r"^- \*\*Netlist provenance\*\*:\s*(\w+)")

#: the two values sim/README.md defines for that field.
PROVENANCES = ("schematic", "extracted")

#: The repeatable flag both derived-record scripts expose for
#: ``rungs_of(chosen=...)``: one rung record id per contested slew (#723).
#: Defined here, next to the refusal that points at it, so the flag a
#: refusal names is the one the scripts really take.
USE_RECORD_FLAG = "--use-record"


@dataclass
class Rung:
    record_id: str
    label: str
    slew_mvus: float
    status: dict[str, bool]  # corner-id -> PASS(True)/FAIL(False)
    provenance: str = "schematic"


def parse_record(path: Path) -> Rung:
    text = path.read_text()
    record_id = None
    for line in text.splitlines():
        m = TIMESTAMP_RE.match(line)
        if m:
            record_id = m.group(1)
            break
    if record_id is None:
        record_id = path.stem

    claim_line = next(
        (line for line in text.splitlines() if line.startswith("- **Claim**")),
        "",
    )
    labels: list[str] = []
    # each distinct rate -> how the Claim first spells it, in line order
    spelled: dict[float, str] = {}
    for m in CLAIM_RE.finditer(claim_line):
        if m.group("label"):
            labels.append(m.group("label"))
        for group in "label_mvus", "restated_mvus", "bare_mvus", "before_mvus":
            rate = m.group(group)
            if rate is not None:
                spelled.setdefault(float(rate), rate)
    if not spelled:
        raise ValueError(f"{path}: could not parse rung/slew from Claim line: {claim_line!r}")
    if len(spelled) > 1:
        raise ValueError(
            f"{path}: Claim line names conflicting slew rates "
            f"{', '.join(f'{t} mV/us' for t in spelled.values())} -- it may name "
            f"only the rung's own: {claim_line!r}"
        )
    if len(set(labels)) > 1:
        raise ValueError(
            f"{path}: Claim line names conflicting rung labels "
            f"{', '.join(sorted(set(labels)))}: {claim_line!r}"
        )
    slew_mvus, slew_text = next(iter(spelled.items()))
    label = labels[0] if labels else f"rung-{slew_text}mvus"

    status: dict[str, bool] = {}
    for line in text.splitlines():
        rm = ROW_RE.match(line)
        if not rm:
            continue
        corner_id, verdict = rm.group(1), rm.group(2)
        status[corner_id] = verdict == "PASS"

    if len(status) != 81:
        raise ValueError(f"{path}: expected 81 corner rows, got {len(status)}")

    pm = next(
        (m for m in (PROVENANCE_RE.match(line) for line in text.splitlines()) if m),
        None,
    )
    if pm is None or pm.group(1) not in PROVENANCES:
        raise ValueError(
            f"{path}: no parsable **Netlist provenance** field "
            f"({'/'.join(PROVENANCES)} expected)"
        )

    return Rung(
        record_id=record_id,
        label=label,
        slew_mvus=slew_mvus,
        status=status,
        provenance=pm.group(1),
    )


def add_use_record_argument(parser: argparse.ArgumentParser) -> None:
    """Give ``parser`` the repeatable ``--use-record RECORD-ID`` flag.

    The one definition of the flag (#723), so both derived-record scripts
    expose the same surface and neither carries selection logic of its own:
    each hands ``args.use_record`` straight to ``rungs_of(chosen=...)``.
    """
    parser.add_argument(
        USE_RECORD_FLAG,
        action="append",
        default=[],
        metavar="RECORD-ID",
        help="where more than one rung record of the ladder's provenance "
        "sits at the same slew, carry RECORD-ID there and drop the others at "
        "that slew; repeat once per contested slew. An operator's per-run "
        "choice (#723): nothing is read from any record's Supersedes field. "
        "For an extracted boundary, the named records also select the "
        "extraction and only contests within it need choices. "
        "A record of the other provenance is ignored, so the same values can "
        "be passed for both ladders.",
    )


def rungs_of(
    records_dir: Path, provenance: str, chosen: Iterable[str] = (), *,
    dut_sha_of: Callable[[Rung], str] | None = None,
) -> list[Rung]:
    """The ``provenance`` ladder under ``records_dir``, in increasing-slew
    order.

    The one place the ladder is assembled, so neither derived-record script
    can accidentally mix a schematic rung with an extracted one (#188) -- see
    this module's docstring for why that would not be a ladder -- nor land a
    superseded rung and its re-run on one slew.

    Returned slowest-first, the order both derived records print rungs in
    (#720: each used to sort for itself). Every rung must carry the same
    corner set, too: a ladder whose rungs were swept on different grids has
    no per-corner bracket to reduce to, so that is refused here rather than
    in each caller.

    ``chosen`` settles the one thing this function refuses to decide itself
    (#723): a slew at which the provenance has more than one rung record, a
    rung and its re-run. Where a contested slew has exactly one id from
    ``chosen`` among its records, that record is carried and the others at
    that slew are dropped; nothing is read from any record's ``Supersedes``
    field. Uncontested slews are untouched, an id of the other provenance is
    ignored (so one ``chosen`` list serves both ladders), and with ``chosen``
    empty the ladder -- and every refusal -- is exactly what it was without
    it. Refused, each naming ``--use-record``: an id that is no rung record;
    two ids at one slew; an id at a slew with no contest (an ignored flag
    value is a silent mistake); and a contested slew no id settles.

    When ``dut_sha_of`` is supplied for an extracted boundary, select the
    DUT named by ``chosen`` before resolving contests within that DUT. An
    uncontested rung can also be named to identify the extraction.
    """
    if provenance not in PROVENANCES:
        raise ValueError(f"unknown provenance {provenance!r}; expected one of {PROVENANCES}")
    rungs = [
        parse_record(p) for p in sorted(records_dir.glob("*.md")) if is_source_record(p)
    ]
    selected = [r for r in rungs if r.provenance == provenance]
    if not selected:
        raise SystemExit(
            f"no {provenance} rung records found under {records_dir} "
            f"(saw {len(rungs)} rung record(s) at "
            f"{sorted({r.provenance for r in rungs})})"
        )
    chosen = list(dict.fromkeys(chosen))
    source_ids = {r.record_id for r in rungs}
    unknown = [c for c in chosen if c not in source_ids]
    if unknown:
        raise SystemExit(
            f"{USE_RECORD_FLAG} {unknown[0]}: no rung record with that id "
            "-- a record id is the `Record <id>` first line of a rung "
            "record, not of a derived one"
        )
    if dut_sha_of is not None:
        selected = _select_extraction(selected, chosen, dut_sha_of)

    by_slew: dict[float, list[str]] = {}
    for r in selected:
        by_slew.setdefault(r.slew_mvus, []).append(r.record_id)
    contested = {slew: ids for slew, ids in by_slew.items() if len(ids) > 1}
    keep = _chosen_for_ladder(
        selected, contested, chosen, allow_uncontested=dut_sha_of is not None,
    )
    unresolved = {
        slew: ids for slew, ids in contested.items() if not keep & set(ids)
    }
    if unresolved:
        raise SystemExit(
            f"{provenance} ladder has more than one rung at the same slew: "
            f"{unresolved} -- a re-run of an existing rung supersedes it, so "
            "decide which record the ladder should carry before deriving from "
            f"it, and name it with {USE_RECORD_FLAG} <record-id> (once per "
            "contested slew)"
        )
    selected = [
        r for r in selected if r.record_id in keep or r.slew_mvus not in contested
    ]
    selected.sort(key=lambda r: r.slew_mvus)
    corner_ids = sorted(selected[0].status)
    for r in selected[1:]:
        if sorted(r.status) != corner_ids:
            raise ValueError(f"{r.record_id}: corner set does not match {selected[0].record_id}")
    return selected


def _select_extraction(
    rungs: list[Rung], chosen: list[str], dut_sha_of: Callable[[Rung], str],
) -> list[Rung]:
    """Keep all measured rungs sharing the DUT of the chosen records."""
    by_dut: dict[str, list[Rung]] = {}
    for rung in rungs:
        by_dut.setdefault(dut_sha_of(rung), []).append(rung)
    selected = {
        sha for sha, group in by_dut.items() if any(r.record_id in chosen for r in group)
    } or set(by_dut)
    if len(selected) != 1:
        details = "; ".join(
            f"{sha}: {', '.join(r.record_id for r in by_dut[sha])}" for sha in sorted(selected)
        )
        raise SystemExit(f"choose --use-record values from one extracted DUT ({details})")
    return by_dut[selected.pop()]


def _chosen_for_ladder(
    selected: list[Rung],
    contested: dict[float, list[str]],
    chosen: list[str], *,
    allow_uncontested: bool,
) -> set[str]:
    """The ``chosen`` ids that settle a contest on this ladder (#723).

    Every way an id can fail to be a choice is refused rather than quietly
    ignored, since an ignored flag value is a silent mistake. The one thing
    left out without a word is an id of the other provenance: it is not this
    ladder's to carry, and passing one flag value list for both ladders is
    the point. With DUT selection, an uncontested rung is also a valid
    choice of extraction.
    """
    slew_of = {r.record_id: r.slew_mvus for r in selected}
    here = [c for c in chosen if c in slew_of]
    at_slew: dict[float, list[str]] = {}
    for c in here:
        at_slew.setdefault(slew_of[c], []).append(c)
    twice = {slew: ids for slew, ids in at_slew.items() if len(ids) > 1}
    if twice:
        raise SystemExit(
            f"{USE_RECORD_FLAG} names more than one record at the same slew: "
            f"{twice} -- a ladder carries one rung per slew; keep only the "
            "record it should carry"
        )
    provenance = selected[0].provenance
    stray = [c for c in here if slew_of[c] not in contested]
    if stray and not allow_uncontested:
        c = stray[0]
        raise SystemExit(
            f"{USE_RECORD_FLAG} {c}: that is the only {provenance} rung at "
            f"{slew_of[c]:g} mV/us, so there is nothing to choose -- drop "
            "the flag value"
        )
    return set(here)


class CornerBracket(NamedTuple):
    """One corner's verdicts across the tested ladder, reduced to a bracket.

    ``max_pass`` is the fastest (highest mV/us) TESTED rung the corner
    PASSED at and ``min_fail`` the slowest TESTED rung it FAILED at -- each
    ``None`` when it never did the one. ``non_monotonic`` is true when some
    FAIL rung is slower than some PASS rung, i.e. the verdict is not a
    single PASS->FAIL step as slew rises (#74): a pattern observed near the
    boundary and reported rather than smoothed over. A tuple, so a caller
    can keep unpacking it positionally the way the boundary table always has.
    """

    corner_id: str
    max_pass: float | None
    min_fail: float | None
    non_monotonic: bool


def corner_brackets(rungs: list[Rung]) -> list[CornerBracket]:
    """``rungs`` (as ``rungs_of()`` returns them) reduced per corner, in
    corner-id order (#720).

    The reduction both derived records open with: #60's boundary table
    prints the two rungs, #74's ladder map prints the full P/F sequence and
    names the corners this marks non-monotonic. One definition, so the
    predicate cannot drift between the record that ratifies a bound and the
    one that characterizes the band above it.
    """
    brackets = []
    for cid in sorted(rungs[0].status):
        passes = [r.slew_mvus for r in rungs if r.status[cid]]
        fails = [r.slew_mvus for r in rungs if not r.status[cid]]
        brackets.append(
            CornerBracket(
                corner_id=cid,
                max_pass=max(passes) if passes else None,
                min_fail=min(fails) if fails else None,
                non_monotonic=bool(fails and passes)
                and any(f < max(passes) for f in fails),
            )
        )
    return brackets


def band_extent(brackets: list[CornerBracket]) -> tuple[float | None, float | None]:
    """The tested-slew span of the non-monotonic band, or ``(None, None)``.

    ``band_lo`` is the lowest tested slew at which any non-monotonic corner
    fails and ``band_hi`` the highest at which any of them still passes.
    Taken over the non-monotonic corners only: a clean corner that fails
    below the band or passes above it says nothing about where the verdict
    stops being a function of slew alone. Every non-monotonic corner passes
    at a rung above one it fails at, so ``band_hi`` is above ``band_lo``
    whenever there is a band.
    """
    nm = [b for b in brackets if b.non_monotonic]
    if not nm:
        return None, None
    return min(b.min_fail for b in nm), max(b.max_pass for b in nm)


def derived_from_lines(rungs: list[Rung], script_name: str) -> list[str]:
    """The ``**Derived from**`` bullet and one source line per rung, in the
    order given.

    The citation block both derived records open with (sim/README.md's
    derived-record convention: cites its sources, makes no measurement of
    its own). ``script_name`` is the script doing the deriving, so a reader
    knows which one to re-run; every other word and number is read off the
    rungs.
    """
    return [
        "- **Derived from** (no new simulation; recombines each source "
        f"record's own `pass/fail` column -- see `{script_name}`):"
    ] + [
        f"  - `{r.record_id}` -- rung `{r.label}`, {r.slew_mvus:.6g} mV/us -- "
        f"{sum(r.status.values())}/81 PASS"
        for r in rungs
    ]


def use_record_lines(rungs: list[Rung], chosen: Iterable[str]) -> list[str]:
    """The ``**Rung selection**`` bullet, or nothing when ``chosen`` carried
    no rung of this ladder (#723).

    ``Derived from`` names the script to re-run; this names the
    ``--use-record`` value the re-run needs, since without it the script
    refuses on the same records. Only the records ``chosen`` actually
    carried -- those present in ``rungs`` -- are named, so an id of the other
    provenance leaves no trace in this ladder's record, and a ladder derived
    without the flag renders exactly as it did before the flag existed.
    """
    carried = [r for r in rungs if r.record_id in set(chosen)]
    if not carried:
        return []
    return [
        (
            "- **Rung selection**: where more than one rung record of this "
            "ladder's provenance sits at the same slew, the ladder carries the "
            "record named below and not the others at that slew -- an "
            "operator's per-run choice through "
            f"`{USE_RECORD_FLAG}` on the deriving script (#723), with nothing "
            "read from any record's `Supersedes` field:"
        )
    ] + [
        f"  - `{r.record_id}` -- rung `{r.label}`, {r.slew_mvus:.6g} mV/us"
        for r in carried
    ]
