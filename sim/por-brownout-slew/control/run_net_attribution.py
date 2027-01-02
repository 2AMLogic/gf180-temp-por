#!/usr/bin/env python3
"""Which extracted nets carry the post-layout falling-slew shift? (#214)

    python3 sim/por-brownout-slew/control/run_net_attribution.py
    python3 sim/por-brownout-slew/control/run_net_attribution.py --report-only

On a shared dispatch worker, never locally (the 60 decks below are a grid):

    python3 sim/por-brownout-slew/control/run_net_attribution.py \
        --backend batch --klt-pin <the fleet runner's klt version> \
        --previous <commit holding the rows being replaced>

WHAT THIS ADDS

[DR-019](../../../spec/decision-records/DR-019-brownout-falling-slew-postlayout-recost.md)
re-cost `spec/target-spec.md#por-brownout` clause (c)'s `dVDD/dt|fall,max`
from 3.40 mV/us to 2.30 mV/us because the extracted netlist's own transition
edge sits between 2.45 and 2.50 mV/us where the schematic export's sits
between 3.44 and 3.46 -- a 28 % shift. `run_postlayout_margin.py`'s
`postlayout_margin_results.md` establishes the MECHANISM (DR-011's starved
loop: at 3.40 mV/us the extraction takes min `V_sg` on `bias_core`'s PMOS
mirror bank from -116.1 mV to -297.5 mV at 3.63 V, and `por_output_chain`'s
deglitch ramp never starts at all, peak `NDG`/VDD 0.706 -> 0.000).

What neither record says is WHICH NETS' parasitics carry it. DR-019's own
Consequences section says so explicitly: `PG`'s extracted 68.1 fF is ~5 % of
`design/bias_core.md`'s ~1.25 pF estimate for that node and cannot explain a
28 % shift alone, and the extraction loads 136 of 159 nets (SigmaC 5880.2 fF).

The measured arms test which changes to interconnect recover margin in
this corner family. Untested combinations and physical routes remain open.

METHOD -- one variable: which nets' interconnect parasitics exist

`layout/postlayout.py` models each net's drawn interconnect as one resistive
**star**: the net's own name is the hub, each device terminal on it is a
`<net>__t<k>` node, the net's single lumped series resistance is split across
the `R<net>_t<k>` arms joining them, its lumped capacitance sits on the hub
(`C<net> <net> VSS`), and vertical-overlap coupling to another net is a direct
`Ccc__<a>__<b>` between the two. Making one net ideal is therefore two moves,
and it has to be both:

  1. **collapse** every `<net>__t<k>` terminal node onto the hub, by renaming
     it on the device card that uses it -- this is what removes the net's
     series resistance, and it is a pure renaming, so the device still sits on
     the net; and
  2. **comment out** the cards that only existed to carry the load now gone:
     the net's arms, its lumped C, and every coupling capacitor it is on.

Doing only (2) would be the wrong manipulation and the easy mistake: an arm is
the ONLY connection between a device terminal and the rest of its net, so
commenting it out *opens* that terminal instead of ideal-ising the net. The
resulting deck still parses and still simulates -- it just answers a different
question than the one this file claims to answer. That is why the counts are
asserted rather than assumed (see `short_nets`): every terminal node of a named
net must have exactly one arm to its hub and must appear on exactly one other
card, or no variant is generated at all.

Nothing else in the netlist moves -- same devices, same dimensions, same
topology, same card ordering, same line count -- so a variant's difference from
the `ext` arm is attributable to the named nets and to nothing else. `diff`
between a generated netlist under `netlists/` and its source shows exactly the
commented cards plus the renamed device terminals, and nothing more.

The previous model (`layout/postlayout.py` before #314, `klt` before 0.6.0) put
each net's whole interconnect on ONE *dangling* R-C leg -- `R<net> <net>
<net>__par` plus `C<net> <net>__par VSS`, with the stub node on those two cards
and nowhere else -- so step (1) did not exist and "this net were ideal" was
just: comment both cards out. Section 7 compares those historical rows with
the star-model run using the same discriminator for each.

#214's suggested spelling of "shorted out" was to keep a net's cards and set
R -> a negligible non-zero value with C -> 0 F, non-zero to avoid a singular
matrix. That was tried first, at 1 uOhm, and rejected on measured evidence:
it makes things WORSE, not better, because the stub node then hangs off a
1e6 S conductance with no capacitance to ground at all. ngspice reports
`Warning: singular matrix: check node xdut.xbias__nbg` six times per deck,
dynamic-gmin / true-gmin / source stepping all fail, and the `loop` deck at
3.63 V / 3.40 mV/us had not finished after 20 minutes where the untouched
`ext` deck takes 8 s. Collapsing the terminals keeps that property under the
star model: the branch is removed rather than made tiny, there is no
near-singular conductance anywhere, and -- unlike commenting the arms out --
no node is left hanging on a single card either.

The cards belonging to a named net are located with `sim/postlayout_delta.py`'s
own `parasitic_cards()` parser, NOT with a second regex written here: the
extraction renumbers its cards whenever the layout is regenerated, so a net has
to be found by name, and there must be exactly one parser in the repo that
knows how to do it -- which is also what makes a future model change fail here
automatically rather than through a comment someone has to notice.

Variants (see VARIANTS below for the exact net lists):

  * `sch`   the schematic export -- the upper anchor. Re-run here rather than
            quoted, so both anchors come from this host, ngspice build and
            PDK install.
  * `ext`   the extracted netlist, untouched -- the lower anchor.
  * `pg` / `nbg` / `nz` / `ibias`
            one `bias_core` loop net each, the four the issue names.
  * `loop`  all four of those together.
  * `bias`  every net `bias_core` owns, plus the two top-level nets it drives
            (`IBIAS`, `VREF`).
  * `por`   every net `por_output_chain` owns -- the deglitch ramp that
            `postlayout_margin_results.md` shows never starting.
  * `all`   every parasitic-carrying net in the extraction. This is the
            method control for removing all modeled interconnect together.

Each variant runs the binding family (`ss` / -40 C, all three supplies -- the
supply axis is kept for the reason #74 keeps it: the three points do not
agree with each other) at two rungs:

  * 2.50 mV/us -- the extracted netlist's own transition edge, the lowest
    rung #188 recorded a failure at (80/81), just above DR-019's ratified
    2.30 mV/us, and
  * 3.40 mV/us -- the pre-DR-019 bound, where the extracted arm fails all
    three supplies and the schematic arm passes all three.

Every deck is built by `run_band_mechanism.deck()` with the netlist as its
one parameter, exactly as `run_postlayout_margin.py` (#188) does, so no
variant can drift away from the measurement list the other two controls
share.

WHAT IT CANNOT DECIDE

DR-019's bound is ratified on the corner-grid records under `../records/` and
is not touched by this control either way: a one-corner-family sweep is not
evidence about the grid, so -- exactly as its two sibling controls do -- this
script does NOT go through sim/run_corners.py and does NOT mint a record
under `../records/`. The tested arms show how each idealisation affects the margin.

Nor does it locate a boundary. Two rungs BRACKET one; locating where the
extracted transition edge would sit after a re-route needs a corner-grid
ladder, which is filed as #232 rather than done here.

Outputs, all regenerated on every run (a control is not a record):

    netlists/na-<variant>.spice          the exact DUT netlist as run
    decks/na-<variant>-<slew>mvus-<vdd>v.spice   the exact deck as run
    logs/na-<variant>-<slew>mvus-<vdd>v.log      raw ngspice output, verbatim
    logs/klt-na-<variant>-...            on the batch backend only: the `klt sim`
                                         request and report that carried each
                                         deck, and the `.raw.sha256` binding
                                         the log's bytes to that report
    net_attribution_results.md           the attribution tables

The `na-` prefix keeps these variants out of `run_band_mechanism.py`'s
`a-`/`b-` and `run_postlayout_margin.py`'s `pl-` namespaces, so none of the
three scripts can overwrite another's decks or logs.

WHERE THE DECKS RUN, AND WHAT A RE-RUN HAS TO SAY (#321)

`--backend batch` submits every deck through `klt sim --backend batch`
(`runner.run_decks`, #331) and never falls back to a local ngspice; the
harness passes `--wait-for-capacity 600` itself. The results file's section 8
is read off the evidence that path leaves beside each log, so `--report-only`
reproduces it and nobody has to remember or re-derive how a given set of rows
was produced.

A re-run replaces the previous rows, and since the previous rows may have been
measured against another netlist and another parasitic model, replacing them
silently would lose the one thing a refresh exists to show: whether the
per-net ranking moved. `--previous REV` reads the earlier run's own
`logs/na-*.log` out of git at REV (the logs on disk are being overwritten, so
git is the only place they still exist), runs them through the same `Rows` as
this run's, and writes section 7: a side-by-side per arm; the verdict -- moved
or not, decided on each arm's reading and on the best single net, never on
the order of arms that are indistinguishable; the pass counts, reported apart
from the verdict because a count that moves for the `ext` anchor and for every
arm tracking it is the boundary itself moving; and what it all says about
DR-019's open question. The `sch` anchor, the same netlist with no
interconnect in both runs, is the yardstick: its own drift between the two
runs is what the engine, PDK build and host amount to, and a difference
smaller than that is not evidence of the netlist.

Stdlib only, no virtualenv required.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import math
import re
import statistics
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

CONTROL_DIR = Path(__file__).resolve().parent
REPO_ROOT = CONTROL_DIR.parents[2]

sys.path.insert(0, str(REPO_ROOT / "sim"))

from harness import cliutil, klt_batch, runner  # noqa: E402

# The extracted-netlist parser, imported rather than re-derived:
# `parasitic_cards` knows `layout/postlayout.py`'s own emission format, and a
# second copy of that knowledge here is exactly the drift this control cannot
# afford (the cards are renumbered on every layout regeneration, so the net
# name is the only stable handle).
from postlayout_delta import (  # noqa: E402
    TERMINAL_RE,
    parasitic_cards,
    parasitics_by_net,
)

# run_band_mechanism.py lives beside this file rather than on sys.path as a
# package, so it is loaded by path -- the same way run_postlayout_margin.py
# loads it. Reuse rather than copy is the whole point: its deck() carries the
# measurement list every arm must share, and its internal() resolves the
# sub-cell node paths for the flat extraction.
_spec = importlib.util.spec_from_file_location(
    "run_band_mechanism", CONTROL_DIR / "run_band_mechanism.py"
)
band = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(band)

SCHEMATIC = REPO_ROOT / "design" / "netlist" / "temp_por_top.spice"
EXTRACTED = REPO_ROOT / "layout" / "postlayout" / "temp_por_top.spice"
NETLIST_DIR = CONTROL_DIR / "netlists"


def log_dir() -> Path:
    """Where the decks' raw logs, and on the batch backend their ``klt sim``
    evidence, sit. A function of ``CONTROL_DIR`` rather than a constant so a
    test can point the control at a directory of its own."""
    return CONTROL_DIR / "logs"


def results_md() -> Path:
    """The results file ``write_results`` regenerates."""
    return CONTROL_DIR / "net_attribution_results.md"

#: How a removed card is spelled in the generated netlist. Commented out
#: rather than deleted, so the generated netlist stays line-for-line
#: comparable with its source and a reader can see the value that was
#: removed. See the module docstring for why the branch is removed outright
#: instead of being given a negligible R and a zero C. A collapsed terminal
#: node is NOT spelled this way -- its device card is edited in place, and
#: the arm card that used to join it to the hub carries this prefix instead.
SHORT_PREFIX = "* SHORTED OUT by run_net_attribution.py: "

#: The two rungs. 3.40 is the pre-DR-019 bound the extracted arm fails at all
#: three supplies (`postlayout_margin_results.md`); 2.50 is the extracted
#: netlist's own transition edge, the lowest rung #188 recorded a failure at
#: (80/81 on the grid; 2.97 V only at this family).
SLEWS_MVUS = [2.50, 3.40]
BOUNDARY_SLEW_MVUS = 3.40

#: DR-019's ratified bound, quoted for orientation only -- nothing here
#: re-derives or changes it.
DR019_BOUND_MVUS = 2.30

#: Classification thresholds for the per-variant reading in section 5, in
#: fractions of the sch-vs-ext gap in min `V_sg` at BOUNDARY_SLEW_MVUS (the
#: one state variable that is defined for every run, including the ones where
#: `RESETn` never reaches valid-low and the margin is therefore undefined).
DOMINANT_FRACTION = 0.50
PARTIAL_FRACTION = 0.10


@dataclass(frozen=True)
class Variant:
    """One arm: a DUT netlist, optionally with named nets' parasitics shorted."""

    key: str
    base: Path
    #: Schematic net names whose R/C pair is shorted. Empty => the netlist is
    #: used exactly as it sits on disk (the two anchors).
    nets: tuple[str, ...] = ()
    #: How the net list was chosen, for the generated inventory table.
    note: str = ""

    @property
    def netlist(self) -> Path:
        if not self.nets:
            return self.base
        return NETLIST_DIR / f"na-{self.key}.spice"


def cell_nets(parasitics: dict[str, dict[str, float]], prefix: str) -> tuple[str, ...]:
    """Every parasitic-carrying net the flat extraction names for one cell.

    `layout/postlayout.py` renames a sub-cell's internal nets `<inst>__<NET>`
    when it flattens the assembly, so a cell's own nets are exactly the ones
    carrying its instance prefix. The top-level nets a cell DRIVES do not
    carry the prefix and are named explicitly by the caller.
    """
    return tuple(sorted(n for n in parasitics if n.startswith(prefix)))


def build_variants(parasitics: dict[str, dict[str, float]]) -> list[Variant]:
    """The arm list, with the group memberships resolved against the netlist
    actually on disk rather than hard-coded -- so a re-extraction that adds or
    drops a net changes the groups instead of silently mis-labelling them."""
    present = [n for n in ("IBIAS", "VREF") if n in parasitics]
    bias = cell_nets(parasitics, "xbias__") + tuple(present)
    por = cell_nets(parasitics, "xpor__")
    everything = tuple(sorted(parasitics))
    return [
        Variant("sch", SCHEMATIC, (), "the schematic export — upper anchor"),
        Variant("ext", EXTRACTED, (), "the extraction, untouched — lower anchor"),
        Variant("pg", EXTRACTED, ("xbias__PG",),
                "`bias_core`'s PMOS mirror gate — the node DR-011 measures "
                "the starved-loop collapse on"),
        Variant("nbg", EXTRACTED, ("xbias__NBG",),
                "`bias_core`'s NMOS mirror gate"),
        Variant("nz", EXTRACTED, ("xbias__NZ",),
                "`bias_core`'s compensation node (`XCC`/`XRZ`)"),
        Variant("ibias", EXTRACTED, ("IBIAS",),
                "the top-level bias current the other three cells run on"),
        Variant("loop", EXTRACTED,
                ("xbias__PG", "xbias__NBG", "xbias__NZ", "IBIAS"),
                "all four of the above together"),
        Variant("bias", EXTRACTED, bias,
                "every net `bias_core` owns (`xbias__*`), plus the top-level "
                "nets it drives"),
        Variant("por", EXTRACTED, por,
                "every net `por_output_chain` owns (`xpor__*`) — the deglitch "
                "ramp that never starts"),
        Variant("all", EXTRACTED, everything,
                "every parasitic-carrying net — the method control"),
    ]


class NetShort(NamedTuple):
    """What making one named net's interconnect ideal actually removed."""

    #: ``R<net>_t<k>`` star arms commented out == terminal nodes collapsed
    #: onto the hub. The two are the same number by construction, and
    #: :func:`short_nets` refuses if the netlist disagrees.
    arms: int
    #: ``<net>__t<k>`` nodes renamed to ``<net>`` on their device cards.
    terminals: int
    #: the net's own lumped ``C<net> <net> <ground>`` card.
    capacitors: int
    #: ``Ccc__<a>__<b>`` coupling capacitors this net is one end of.
    couplings: int

    @property
    def cards(self) -> int:
        """Cards commented out. A renamed terminal is not a removed card."""
        return self.arms + self.capacitors + self.couplings


def _star_terminal(card_line: str, hub: str) -> str:
    """The ``<hub>__t<k>`` node of one star-arm card."""
    for token in card_line.split()[1:3]:
        match = TERMINAL_RE.match(token)
        if match and match.group("net") == hub:
            return token
    raise SystemExit(
        f"{card_line.strip()!r}: attributed to net {hub!r} but neither node is "
        f"a {hub}__t<k> terminal of it -- layout/postlayout.py's parasitic "
        "model has changed shape and this manipulation has not been re-derived "
        "against it (see this module's METHOD section)."
    )


def short_nets(
    netlist: Path, nets: tuple[str, ...], *, parts: str = "rc"
) -> tuple[str, dict[str, NetShort]]:
    """``netlist``'s text with each named net's interconnect made ideal.

    Two moves per named net, per this module's METHOD section: its
    ``<net>__t<k>`` terminal nodes are **collapsed** onto the hub (renamed on
    the device cards that use them, which is what removes the net's series
    resistance without disconnecting anything), and the cards that carried the
    load now gone -- its star arms, its lumped C and every coupling capacitor
    it is on -- are **commented out**. Returns the text and a per-net
    :class:`NetShort` of what was removed.

    ``parts`` selects which half of the star model's load goes (``run_rung_
    shift_attribution.py`` (#777) uses the split to say whether a shift rides
    on a net's resistance or on its capacitance): ``"rc"``, the default, is
    both moves as described; ``"r"`` collapses the terminals and comments out
    only the arms, leaving every capacitor in place; ``"c"`` comments out only
    the capacitors and leaves every arm and terminal node as drawn. A part
    that removes nothing is not in the returned mapping at all.

    Every other line -- devices on other nets, the subcircuit header, comments,
    and the cards of every net NOT named -- is passed through byte-for-byte,
    which is what makes a variant a one-variable manipulation rather than a
    re-extraction. The line count never changes.

    Card attribution is `sim/postlayout_delta.py`'s `parasitic_cards()`, not a
    second regex, so a card this removes as net N's is exactly a card
    `parasitics_by_net()` attributes to net N.

    **Refuses, generating nothing**, when the netlist's own text disagrees with
    that model for a named net: a terminal node with no arm to its hub, an arm
    whose terminal does not belong to the net it was attributed to, or a
    terminal node that is not on exactly one other card. Each of those would
    make the collapse delete or re-route something other than interconnect, and
    a variant that is wrong in that way still simulates -- it just answers a
    different question (issue #316; #314 added the first version of this
    refusal when the model changed under the previous manipulation).
    """
    if parts not in ("rc", "r", "c"):
        raise SystemExit(f"short_nets: parts must be 'rc', 'r' or 'c', got {parts!r}")
    wanted = set(nets)
    counts = {net: {"arms": 0, "capacitors": 0, "couplings": 0} for net in nets}
    collapse: dict[str, str] = {}   # <net>__t<k> -> <net>
    drop: set[str] = set()          # raw lines to comment out

    for card in parasitic_cards(netlist):
        owners = [net for net in card.nets if net in wanted]
        if not owners:
            continue
        if card.kind == "resistance":
            if "r" not in parts:
                continue
            drop.add(card.line)
            hub = card.nets[0]
            collapse[_star_terminal(card.line, hub)] = hub
            counts[hub]["arms"] += 1
        else:
            if "c" not in parts:
                continue
            drop.add(card.line)
            if card.kind == "capacitance":
                counts[owners[0]]["capacitors"] += 1
            else:
                for net in owners:
                    counts[net]["couplings"] += 1

    source = netlist.read_text()
    if "r" in parts:
        _assert_star_is_complete(netlist, source, wanted, collapse, drop)

    pattern = (
        re.compile(
            r"(?<![\w.])(" + "|".join(re.escape(t) for t in sorted(collapse)) + r")(?![\w.])"
        )
        if collapse
        else None
    )
    out: list[str] = []
    for raw in source.splitlines():
        if raw in drop:
            out.append(SHORT_PREFIX + raw)
        elif pattern is not None:
            out.append(pattern.sub(lambda m: collapse[m.group(1)], raw))
        else:
            out.append(raw)

    shorted = {
        net: NetShort(
            arms=c["arms"],
            terminals=c["arms"],
            capacitors=c["capacitors"],
            couplings=c["couplings"],
        )
        for net, c in counts.items()
    }
    return "\n".join(out) + "\n", shorted


def _assert_star_is_complete(
    netlist: Path,
    source: str,
    wanted: set[str],
    collapse: dict[str, str],
    drop: set[str],
) -> None:
    """Check the collapse against what ``source`` actually contains.

    Read straight off the netlist's text rather than off `parasitic_cards()`'s
    answer, so the two readings have to agree: the parser says which cards are
    net N's, the text says which nodes of net N the devices are actually on,
    and a model change that moved one without the other is caught here instead
    of silently producing a variant nobody can interpret.
    """
    seen: dict[str, int] = {}
    for raw in source.splitlines():
        line = raw.strip()
        if not line or line.startswith(("*", ".")) or raw in drop:
            continue
        for token in line.split()[1:]:
            match = TERMINAL_RE.match(token)
            if match and match.group("net") in wanted:
                seen[token] = seen.get(token, 0) + 1

    orphans = sorted(set(seen) - set(collapse))
    if orphans:
        raise SystemExit(
            f"{netlist}: {', '.join(orphans[:6])}"
            + (f" (+{len(orphans) - 6} more)" if len(orphans) > 6 else "")
            + " -- terminal node(s) of a named net with no R<net>_t<k> arm to "
            "the hub. Collapsing them would delete whatever element does join "
            "them to their net, so no variant is generated: layout/"
            "postlayout.py's parasitic model has changed shape and this "
            "manipulation has to be re-derived against it (see this module's "
            "METHOD section)."
        )
    stranded = sorted(t for t in collapse if seen.get(t, 0) != 1)
    if stranded:
        raise SystemExit(
            f"{netlist}: {', '.join(stranded[:6])}"
            + (f" (+{len(stranded) - 6} more)" if len(stranded) > 6 else "")
            + " -- terminal node(s) that are not on exactly one device card "
            f"({', '.join(f'{t}x{seen.get(t, 0)}' for t in stranded[:6])}). "
            "The star model puts one device terminal on each, so this netlist "
            "is not the model this manipulation is derived against and no "
            "variant is generated."
        )


def write_variant_netlist(variant: Variant) -> dict[str, NetShort]:
    """Generate ``variant``'s DUT netlist on disk. Raises if a named net has
    no cards to short -- a silently-missed net would show up in the results
    as "shorting it changed nothing", which is the opposite conclusion."""
    text, shorted = short_nets(variant.base, variant.nets)
    empty = sorted(net for net, short in shorted.items() if short.cards == 0)
    if empty:
        raise SystemExit(
            f"{variant.key}: no parasitic cards found for "
            f"{', '.join(empty)} in {variant.base.relative_to(REPO_ROOT)} -- "
            "the net names are stale (a re-extraction renames or drops nets); "
            "re-derive them from parasitics_by_net() before trusting any row "
            "of this control."
        )
    header = [
        f"* {variant.base.name} -- {len(variant.nets)} net(s) shorted out:",
        "*   " + ", ".join(variant.nets[:12])
        + (f", ... ({len(variant.nets)} total)" if len(variant.nets) > 12 else ""),
        f"* Their {sum(s.cards for s in shorted.values())} interconnect card(s) "
        f"are commented out below and their {sum(s.terminals for s in shorted.values())} "
        "`<net>__t<k>` terminal node(s) are collapsed onto their own hub on the "
        "device cards, so those nets carry no interconnect load at all and no "
        "device terminal is opened; every other line is byte-for-byte the "
        "source netlist's.",
        "* GENERATED by sim/por-brownout-slew/control/run_net_attribution.py "
        "-- do not edit.",
        f"* source sha256 {runner.sha256_file(variant.base)[:16]}...",
        "*",
    ]
    NETLIST_DIR.mkdir(exist_ok=True)
    variant.netlist.write_text("\n".join(header) + "\n" + text)
    return shorted


def variant_name(key: str, vdd: float, slew_mvus: float) -> str:
    return f"na-{key}-{slew_mvus:g}mvus-{vdd:.2f}v"


def deck_points(variants: list[Variant]) -> dict[str, tuple[Variant, float, float]]:
    return {
        variant_name(v.key, vdd, slew): (v, vdd, slew)
        for v in variants for slew in SLEWS_MVUS for vdd in band.SUPPLIES_V
    }


def require_measurements(name: str, row: dict[str, float] | None, source: str) -> None:
    """Continuous probes must exist even when a threshold is never crossed."""
    if row is None:
        raise SystemExit(f"{source}: missing log for {name}")
    for key in ("rst_r_min", "vsg_min"):
        if not math.isfinite(row.get(key, math.nan)):
            raise SystemExit(f"{source}: {name} lacks a finite {key} measurement")


def comparison_revision() -> str | None:
    """Recover the full revision written by both versions of section 7."""
    if results_md().is_file():
        section = results_md().read_text().partition("\n## 7 — ")[2]
        if section:
            revision = re.search(r"`logs/na-\*\.log` read out of git at `([0-9a-f]{40})`", section)
            if not revision:
                raise SystemExit("Cannot identify the existing comparison baseline; supply --previous REV")
            return revision[1]
    return None


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report-only", action="store_true",
                        help="re-derive results.md from the logs already on disk")
    parser.add_argument(
        "--previous", metavar="REV", default=None,
        help="git revision holding the earlier run's logs/na-*.log (and the "
        "results file beside them) to compare the per-net ranking against; "
        "plain --report-only reuses the revision in the existing comparison")
    klt_batch.add_backend_argument(parser)
    args = parser.parse_args(argv)
    if not args.report_only:
        return run_campaign(args, {})
    if not any(log_dir().glob("na-*.log")):
        print("no na-* logs to report from -- run without --report-only first", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        return run_campaign(args, replay_anchors(Path(tmp)))


def run_campaign(args, anchors: dict[Path, Path]) -> int:
    manifest = cliutil.load_manifest(band.MANIFEST)
    rst_bound = band.bound_for(manifest, band.RESETN_RATIO_KEY)
    previous = previous_facts = None
    revision = args.previous or (comparison_revision() if args.report_only else None)
    parasitics = parasitics_by_net(anchors.get(EXTRACTED, EXTRACTED))
    variants = build_variants(parasitics)
    points = deck_points(variants)
    if revision:
        earlier, previous_ref, previous_reports = previous_from_git(revision)
        for name in points:
            require_measurements(name, earlier.get(name), f"--previous {previous_ref}")
        previous = Rows(earlier, rst_bound)

    local_inputs = None
    if not args.report_only:
        toolchain = cliutil.locate_backend_toolchain(args.backend, args.klt, need_ngspice=False)
        if toolchain is None:
            return cliutil.EXIT_ENVIRONMENT
        backend, pdk, _ = toolchain
        batch = None
        if backend == klt_batch.BACKEND_BATCH:
            batch = klt_batch.BatchConfig(pdk=pdk, stage_root=CONTROL_DIR / "batch", klt=args.klt)
        if previous is None and results_md().exists():
            print("note: replacing previous rows without a comparison; use --previous REV",
                  file=sys.stderr)
        for variant in variants:
            if variant.nets:
                write_variant_netlist(variant)
        print(f"generated {sum(1 for v in variants if v.nets)} variant "
              f"netlist(s) in {NETLIST_DIR.relative_to(REPO_ROOT)}")

        if backend == klt_batch.BACKEND_LOCAL:
            # Local ngspice leaves no runner-side input hashes. Pin the files
            # before running and verify them before publishing the receipt.
            paths = {band.FRAGMENT} | {v.netlist for v in variants}
            local_inputs = {path: runner.sha256_file(path) for path in paths}
        jobs = [(name, band.deck(pdk, manifest["options"], vdd, slew, None, v.netlist))
                for name, (v, vdd, slew) in points.items()]
        print(
            f"running {len(jobs)} decks ({len(variants)} arms x "
            f"{len(SLEWS_MVUS)} rungs x {len(band.SUPPLIES_V)} supplies) at "
            f"{band.CORNER} / {band.TEMP_C:g} C ..."
        )
        runner.run_decks(jobs, CONTROL_DIR, 8, backend=backend, batch=batch)

    results, evidence = read_run(points, local_inputs=local_inputs, anchors=anchors)
    missing = probe_gaps(variants, results)
    if missing:
        print(f"  WARNING: {len(missing)} deck(s) lost an internal probe: "
              f"{', '.join(missing[:5])}")

    if revision:
        previous_facts = previous_run_facts(previous_ref, previous_reports, anchors=anchors)
    write_results(evidence, manifest, variants, parasitics, results,
                  previous=previous, previous_facts=previous_facts, anchors=anchors)
    print(f"wrote {results_md()}")
    return 0


#: The measurements that come from a probe BELOW the cell boundary, which is
#: where `internal()`'s node-path resolution can silently fail: ngspice reports
#: "vector ... is not available", the derived `let` fails, and the row reads as
#: "the deglitch never started" rather than as "this arm never looked".
INTERNAL_PROBE_KEYS = ("vsg_pre", "vsg_min", "pgdg_r_min", "ndg_r_max")


def probe_gaps(variants: list[Variant], res: dict[str, dict[str, float]]) -> list[str]:
    """Deck names that ran but came back short an internal-probe measurement."""
    gaps: list[str] = []
    for variant in variants:
        for slew in SLEWS_MVUS:
            for vdd in band.SUPPLIES_V:
                name = variant_name(variant.key, vdd, slew)
                got = res.get(name)
                if got is None:
                    continue
                if any(key not in got for key in INTERNAL_PROBE_KEYS):
                    gaps.append(name)
    return gaps


# --------------------------------------------------------------------------
# one run's rows, and everything read off them
# --------------------------------------------------------------------------


class Rows:
    """One run's per-deck measurements with every quantity derived from them.

    The tables of the current run (sections 2-5) and the comparison with a
    previous one (section 7) both read a run through this class, so
    *recovered*, the pass counts and the reading have exactly one definition:
    a comparison that re-derived them its own way could disagree with the
    table printed beside it. ``res`` is ``{deck name: {measurement: value}}``
    as ``runner.parse_bare_measurements`` returns it; a measurement missing
    from a deck is missing from its mapping and reads as ``None``.
    """

    def __init__(self, res: dict[str, dict[str, float]], rst_bound: float):
        self.res = res
        self.rst_bound = rst_bound

    def g(self, name: str, key: str) -> float | None:
        return self.res.get(name, {}).get(key)

    def margin_us(self, key: str, vdd: float, slew: float) -> float | None:
        return band.margin_to_close_us(
            vdd, slew, self.g(variant_name(key, vdd, slew), "t_rst")
        )

    def verdict(self, key: str, vdd: float, slew: float) -> str:
        return band.resetn_verdict(
            self.g(variant_name(key, vdd, slew), "rst_r_min"), self.rst_bound
        )

    def passes(self, key: str, slew: float) -> int:
        return sum(self.verdict(key, vdd, slew) == "PASS" for vdd in band.SUPPLIES_V)

    def recovered(self, key: str, vdd: float) -> float | None:
        """Fraction of the sch-vs-ext gap in min `V_sg` this arm gives back.

        `V_sg` rather than the margin because it is defined for every run:
        where `RESETn` never reaches valid-low the margin has no value at all,
        which is precisely the rows an attribution most needs to grade.
        """
        slew = BOUNDARY_SLEW_MVUS
        here = self.g(variant_name(key, vdd, slew), "vsg_min")
        lo = self.g(variant_name("ext", vdd, slew), "vsg_min")
        hi = self.g(variant_name("sch", vdd, slew), "vsg_min")
        if here is None or lo is None or hi is None or hi == lo:
            return None
        return (here - lo) / (hi - lo)

    def classify(self, key: str) -> tuple[str, float | None]:
        fractions = [f for f in (self.recovered(key, v) for v in band.SUPPLIES_V)
                     if f is not None]
        worst = min(fractions) if fractions else None
        if self.passes(key, BOUNDARY_SLEW_MVUS) == len(band.SUPPLIES_V):
            return "**restores the bound**", worst
        if worst is None:
            return "—", None
        if worst >= DOMINANT_FRACTION:
            return "dominant, not sufficient alone", worst
        if worst >= PARTIAL_FRACTION:
            return "contributes", worst
        return "not the carrier", worst

    def best_single(self, singles) -> str | None:
        """The one-net arm that gives back the most, by worst recovered."""
        return max(
            singles,
            key=lambda k: (lambda f: -2.0 if f is None else f)(self.classify(k)[1]),
            default=None,
        )

    def edge_converts(self, key: str, edge_slew: float) -> bool:
        """``True`` when ``ext`` fails ``edge_slew`` at some supply and this
        arm passes every supply there."""
        return (
            self.passes("ext", edge_slew) < len(band.SUPPLIES_V)
            and self.passes(key, edge_slew) == len(band.SUPPLIES_V)
        )


def _fraction(f: float | None) -> str:
    return "—" if f is None else f"{f:+.2f}"


def single_arms(variants: list[Variant]) -> list[str]:
    return [v.key for v in variants if len(v.nets) == 1]


def _by_reading(r: Rows, arms: list[str]) -> dict[str, list[str]]:
    """Arms grouped by reading; inside a group, most recovered first."""
    groups: dict[str, list[tuple[float, str]]] = {}
    for key in arms:
        worst = r.classify(key)[1]
        groups.setdefault(r.classify(key)[0], []).append((-2.0 if worst is None else worst, key))
    return {reading: [k for _, k in sorted(v, reverse=True)]
            for reading, v in groups.items()}


def _pass_cells(r: Rows, key: str, rungs: tuple[float, ...]) -> str:
    """``<passes>/<supplies>`` per rung, in the table's compact form."""
    return ", ".join(f"{r.passes(key, s)}/{len(band.SUPPLIES_V)}" for s in rungs)


def _us(margin: float | None) -> str:
    """A margin as the tables spell it; ``RESETn`` that never reached valid-low."""
    return "no valid-low" if margin is None else f"{margin:+.1f} µs"


def _pass_phrase(r: Rows, key: str, rungs: tuple[float, ...]) -> str:
    """The same counts spelled out, for a sentence."""
    return ", ".join(
        f"{r.passes(key, s)}/{len(band.SUPPLIES_V)} at {s:g} mV/µs" for s in rungs
    )


def layout_conclusion(variants: list[Variant], rows: Rows) -> str:
    restored = [v.key for v in variants if v.nets
                and rows.passes(v.key, BOUNDARY_SLEW_MVUS) == len(band.SUPPLIES_V)]
    if restored:
        return "Tested arms restoring the bound at every supply: " + ", ".join(
            f"`{key}`" for key in restored) + "."
    return ("None of the tested manipulations restores the bound at every supply. "
            "Other subsets and physical re-routes remain untested.")


def _margin_changes(variants: list[Variant], rows: Rows, previous: Rows) -> list[str]:
    """Every measured margin that changed between the runs, verdict or not.

    Only a point whose ``RESETn`` crossing both runs measured has a numeric
    difference. One that crossed in a single run is listed without a Δ, and
    one that crossed in neither is counted, never differenced. *Changed* is
    judged at the 0.1 µs the tables print.
    """
    table: list[str] = []
    measured = changed = absent = 0
    largest: tuple[float, str] | None = None
    for variant in variants:
        for slew in SLEWS_MVUS:
            for vdd in band.SUPPLIES_V:
                was = previous.margin_us(variant.key, vdd, slew)
                now = rows.margin_us(variant.key, vdd, slew)
                if was is None and now is None:
                    absent += 1
                    continue
                delta = "—"
                if was is not None and now is not None:
                    measured += 1
                    moved = round(now - was, 1)
                    if moved == 0:
                        continue
                    changed += 1
                    delta = f"{moved:+.1f} µs"
                    if largest is None or abs(moved) > abs(largest[0]):
                        largest = moved, (
                            f"`{variant.key}` at {slew:g} mV/µs and {vdd:g} V, "
                            f"{_us(was)} to {_us(now)}"
                        )
                table.append(
                    f"| `{variant.key}` | {slew:g} | {vdd:g} V | {_us(was)} | "
                    f"{_us(now)} | {delta} |"
                )
    one_sided = len(table) - changed
    text = (
        f"**Margin changes.** {measured} of {measured + one_sided + absent} points "
        "have a measured margin to window close in both runs; "
        f"{changed} of them changed at the 0.1 µs printed here"
        + (f", the largest being {largest[1]}. " if largest else ". ")
        + (f"{one_sided} reached valid-low in only one run and have no Δ. "
           if one_sided else "")
        + f"{absent} never reached valid-low in either run and have no margin to compare."
    )
    if not table:
        return [text, ""]
    return [
        text, "",
        "| arm | slew (mV/µs) | VDD | margin, previous | margin, this run | Δ |",
        "|---|---:|---:|---:|---:|---:|",
        *table, "",
    ]


def write_comparison(
    lines: list[str],
    variants: list[Variant],
    rows: Rows,
    previous: Rows,
    facts: dict,
) -> None:
    """Section 7: the per-net ranking of ``previous`` against ``rows``.

    States, from the two runs' measurements and nothing else, whether the
    ranking moved, whether the boundary itself moved, and what that says
    about DR-019's open question -- whether the lost envelope is addressable
    in layout or intrinsic to the starved loop -- and gives the yardstick that
    separates a move from cross-build noise: ``sch`` carries no interconnect,
    so when it is the same netlist in both runs its own drift between them is
    what is not the netlist.
    """
    edge = min(SLEWS_MVUS)
    rungs = (BOUNDARY_SLEW_MVUS, edge)
    n = len(band.SUPPLIES_V)
    arms = [v.key for v in variants if v.nets]

    lines.append("## 7 — did the ranking move? The previous rows against these")
    lines.append("")
    lines.append(facts["intro"])
    lines.append("")
    lines.extend(facts["inputs"])
    lines.append("")
    lines.append(
        "*Ranking* here is what shortening each arm's nets gave back, in the "
        f"terms section 5 uses: its **reading** at {BOUNDARY_SLEW_MVUS:g} mV/µs "
        "and the **best single net**. The supply points each arm passes are "
        "tabulated beside the reading but ranked separately: a count that "
        "changes for the `ext` anchor and for every arm that tracks it is the "
        "boundary itself moving, not a different net carrying the shift. The "
        "order by worst recovered inside one reading is reported too, but two "
        "arms in the same reading are not ranked against each other: among "
        "arms that all read *not the carrier* the fractions are noise about "
        "zero, and a swap there is not a move in the attribution."
    )
    lines.append("")
    lines.append(
        "| arm | reading, previous | reading, this run | passing at "
        f"{BOUNDARY_SLEW_MVUS:g} / {edge:g} mV/µs, previous | passing, this run "
        "| worst recovered, previous | worst recovered, this run | Δ |"
    )
    lines.append("|---|---|---|---:|---:|---:|---:|---:|")
    was_order, now_order = _by_reading(previous, arms), _by_reading(rows, arms)
    for variant in variants:
        key = variant.key
        anchor = not variant.nets
        was = "anchor" if anchor else previous.classify(key)[0]
        now = "anchor" if anchor else rows.classify(key)[0]
        was_passes, now_passes = _pass_cells(previous, key, rungs), _pass_cells(rows, key, rungs)
        was_worst = None if anchor else previous.classify(key)[1]
        now_worst = None if anchor else rows.classify(key)[1]
        delta = (
            "—" if was_worst is None or now_worst is None
            else f"{now_worst - was_worst:+.2f}"
        )
        lines.append(
            f"| `{key}` | {was} | {now} | {was_passes} | {now_passes} | "
            f"{_fraction(was_worst)} | {_fraction(now_worst)} | {delta} |"
        )
    lines.append("")

    singles = single_arms(variants)
    was_best, now_best = previous.best_single(singles), rows.best_single(singles)
    converts = [[k for k in arms if r.edge_converts(k, edge)] for r in (previous, rows)]

    # ---- what moved -------------------------------------------------------
    # The attribution is the reading of each arm and the best single net. Pass
    # counts are reported apart from it, because a count that changes for the
    # `ext` anchor and for every arm that tracks it is the boundary itself
    # moving, not a different net carrying the shift.
    moved = [
        f"`{key}` reads *{rows.classify(key)[0]}* where it read *{previous.classify(key)[0]}*"
        for key in arms if rows.classify(key)[0] != previous.classify(key)[0]
    ]
    if was_best != now_best:
        moved.append(f"the best single net is `{now_best}` where it was `{was_best}`")
    pass_moves = [
        (key, _pass_phrase(previous, key, rungs), _pass_phrase(rows, key, rungs))
        for key in (v.key for v in variants)
        if _pass_cells(previous, key, rungs) != _pass_cells(rows, key, rungs)
    ]
    reordered = [
        f"*{reading}* went from " + ", ".join(f"`{k}`" for k in was_order[reading]) + " to "
        + ", ".join(f"`{k}`" for k in now_order[reading])
        for reading in sorted(set(was_order) & set(now_order))
        if was_order[reading] != now_order[reading]
    ]

    # ---- the yardstick: sch carries no interconnect in either run ---------
    drift_us, drift_point, drift_mv = 0.0, "", 0.0
    for slew in SLEWS_MVUS:
        for vdd in band.SUPPLIES_V:
            was, now = previous.margin_us("sch", vdd, slew), rows.margin_us("sch", vdd, slew)
            if was is not None and now is not None and abs(now - was) > drift_us:
                drift_us, drift_point = abs(now - was), f"{slew:g} mV/µs, {vdd:g} V"
    for vdd in band.SUPPLIES_V:
        was = previous.g(variant_name("sch", vdd, BOUNDARY_SLEW_MVUS), "vsg_min")
        now = rows.g(variant_name("sch", vdd, BOUNDARY_SLEW_MVUS), "vsg_min")
        if was is not None and now is not None:
            drift_mv = max(drift_mv, abs(now - was) * 1e3)
    lines.append(
        "**The `sch` anchor is the yardstick for everything that is not the "
        "netlist.** It carries no interconnect"
        + (", and it is the same file in both runs," if facts["sch_same"] else ",")
        + " so its own drift between the two runs -- at most "
        + (
            f"{drift_us:.1f} µs of margin (largest at {drift_point})"
            if drift_point else "0.0 µs of margin"
        )
        + f" and {drift_mv:.1f} mV of min `V_sg` at {BOUNDARY_SLEW_MVUS:g} mV/µs -- "
        "is what the engine, PDK build and host the decks ran on amount to "
        "here. A difference between the two runs smaller than that is not "
        "evidence of the netlist."
    )
    lines.append("")
    lines.extend(_margin_changes(variants, rows, previous))

    # ---- the boundary itself ---------------------------------------------
    boundary = ""
    flipped = []
    for vdd in band.SUPPLIES_V:
        was, now = previous.verdict("ext", vdd, edge), rows.verdict("ext", vdd, edge)
        if was != now:
            flipped.append(
                f"{vdd:g} V went from {_us(previous.margin_us('ext', vdd, edge))} "
                f"({was}) to {_us(rows.margin_us('ext', vdd, edge))} ({now})"
            )
    if flipped:
        boundary = (
            " What moved is the boundary itself: on this netlist `ext` "
            + (
                f"passes {rows.passes('ext', edge)}/{n} at {edge:g} mV/µs where it "
                f"passed {previous.passes('ext', edge)}/{n} -- its margin at "
                + "; ".join(flipped)
                + f". At {edge:g} mV/µs this extraction "
                + ("passes all supplies" if rows.passes("ext", edge) == n
                   else f"fails at {n - rows.passes('ext', edge)} of {n} supplies")
                + " in this corner family"
            )
            + ". "
            + "Where this netlist's transition edge sits now is a corner-grid "
            "ladder's question (`../records/`), not a control's."
        )
    others = [(k, w, n_) for k, w, n_ in pass_moves if k != "ext"]
    if others and not flipped:
        boundary = " Pass counts moved without the anchor moving: " + "; ".join(
            f"`{k}` passes {n_} where it passed {w}" for k, w, n_ in others
        ) + "."

    # ---- the verdict ------------------------------------------------------
    all_now = rows.passes("all", BOUNDARY_SLEW_MVUS)
    all_was = previous.passes("all", BOUNDARY_SLEW_MVUS)
    head = (
        "**The per-net attribution ranking "
        + ("moved.** " if moved else "did not move.** ")
        + (
            "What moved: " + "; ".join(moved) + "."
            if moved
            else "Every arm keeps its reading at "
            f"{BOUNDARY_SLEW_MVUS:g} mV/µs, and the best single net is "
            f"`{now_best}` in both runs."
        )
    )
    if reordered:
        head += (
            " Inside a reading the order by worst recovered changed ("
            + "; ".join(reordered)
            + "); that is not counted as a move."
        )
    head += boundary
    head += (
        " The method control `all` passes "
        f"{all_now}/{n} at {BOUNDARY_SLEW_MVUS:g} mV/µs in this run against "
        f"`sch`'s {rows.passes('sch', BOUNDARY_SLEW_MVUS)}/{n} "
        f"({all_was}/{n} in the previous run)."
    )
    head += " " + layout_conclusion(variants, rows)
    head += f" DR-019's {DR019_BOUND_MVUS:g} mV/µs is untouched by this control."
    lines.append(head)
    lines.append("")
    lines.append(
        f"At {edge:g} mV/µs, the arms that convert every point `ext` fails are "
        + (", ".join(f"`{k}`" for k in converts[1]) or "none")
        + " in this run and "
        + (", ".join(f"`{k}`" for k in converts[0]) or "none")
        + " in the previous one"
        + (
            " (none now: `ext` fails nothing there to convert)."
            if rows.passes("ext", edge) == n
            else "."
        )
    )


# --------------------------------------------------------------------------
# what a netlist says about itself
# --------------------------------------------------------------------------

_DRAWN_MARKER = "* --- drawn devices ---"
_IDEAL_MARKER = "* --- schematic-ideal, not drawn ---"
#: An instance card: ``X<n>`` for a drawn device, ``XIDEAL<n>`` (``_k`` per
#: unit) for one ``layout/postlayout.py`` spliced in from the schematic.
_DEVICE_RE = re.compile(r"^([MX](?:IDEAL)?\d+(?:_\d+)?)\s")
#: ``R<net>_t<k> <net>__t<k> <net> <ohms>``: one arm of the per-net star.
_STAR_ARM_RE = re.compile(r"^R\S*_t\d+\s+\S+__t\d+\s+\S+\s", re.MULTILINE)
#: ``R<net> <net> <net>__par <ohms>``: the earlier model's one dangling leg.
_LEG_RE = re.compile(r"^R\S+\s+\S+\s+\S+__par\s", re.MULTILINE)
_GDS_RE = re.compile(r"GDS sha256 ([0-9a-f]+)")
#: ``klt <version>, deck <name>`` -- at the head of its own header line in
#: current netlists, after the sigma parenthetical in older ones.
_KLT_RE = re.compile(r"\bklt (\S+), deck")
_NETS_RE = re.compile(r"interconnect R/C on (\d+/\d+) nets")


def netlist_inventory_note(text: str) -> str:
    """Drawn and ideal device counts of ``layout/postlayout.py``'s netlist
    ``text``, read off its cards: the drawn ones sit after the netlist's own
    ``drawn devices`` marker, the ideal ones after its ``schematic-ideal``
    marker. Derived rather than restated, because both changed at #314
    (``XCC`` was drawn, DR-028) while this line still said 238 and 1."""
    drawn = ideal = 0
    models: list[str] = []
    section = None
    for raw in text.splitlines():
        if raw == _IDEAL_MARKER:
            section = "ideal"
            continue
        if raw == _DRAWN_MARKER:
            section = "drawn"
            continue
        match = _DEVICE_RE.match(raw)
        if not match:
            continue
        if section == "drawn":
            drawn += 1
        elif section == "ideal":
            ideal += 1
            models.append(match.group(1))
    if not drawn:
        raise SystemExit(
            "netlist_inventory_note: no device card found after "
            f"{_DRAWN_MARKER!r} -- layout/postlayout.py's netlist layout has "
            "changed and this reading has to be re-derived against it."
        )
    devices = f"{drawn} drawn device{'s' if drawn != 1 else ''}"
    if not ideal:
        return f"{devices}, 0 ideal (every golden device is drawn)"
    return (
        f"{devices}, {ideal} ideal ({', '.join(models)}, not drawn in this "
        "layout and spliced in from the schematic)"
    )


def netlist_facts(text: str) -> dict:
    """What a post-layout netlist says about itself, read off its own text:
    the GDS it was extracted from, the `klt` that extracted it, its parasitic
    coverage, and which of ``layout/postlayout.py``'s interconnect models its
    resistance cards use (counted by shape, because the netlist being
    classified is usually one that only exists in git history)."""
    gds, klt, nets = _GDS_RE.search(text), _KLT_RE.search(text), _NETS_RE.search(text)
    star, legs = len(_STAR_ARM_RE.findall(text)), len(_LEG_RE.findall(text))
    if star and not legs:
        model = "star"
        shape = f"one star per net ({star} `R<net>_t<k>` arms), each device terminal on its own arm"
    elif legs and not star:
        model = "dangling leg"
        shape = (
            f"one dangling R-C leg per net ({legs} `R<net> <net> <net>__par` legs), "
            "every device terminal on the net itself"
        )
    elif star and legs:
        model = "mixed"
        shape = f"mixed ({star} star arms and {legs} dangling legs)"
    else:
        model = "none"
        shape = "no interconnect resistance cards"
    return {
        "gds": gds.group(1) if gds else None,
        "klt": klt.group(1) if klt else None,
        "nets": nets.group(1) if nets else None,
        "model": model,
        "shape": shape,
    }


def netlist_provenance(facts: dict) -> str:
    """The ``gds`` / ``klt`` / ``nets`` of :func:`netlist_facts` as one phrase."""
    parts = []
    parts.append(f"GDS `{facts['gds']}…`" if facts["gds"] else "GDS not stated in its header")
    if facts["klt"]:
        parts.append(f"extracted by klt {facts['klt']}")
    if facts["nets"]:
        parts.append(f"interconnect on {facts['nets']} nets")
    return ", ".join(parts)


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, check=False)


def _blob_at(commit: str, path: Path) -> bytes | None:
    proc = _git("show", f"{commit}:{path.relative_to(REPO_ROOT).as_posix()}")
    return proc.stdout if proc.returncode == 0 else None


def _in_history(path: Path, sha_prefix: str) -> bytes | None:
    """The version of ``path`` whose sha256 starts with ``sha_prefix``, among
    every version this branch's history holds."""
    rel = path.relative_to(REPO_ROOT).as_posix()
    commits = _git("log", "--format=%H", "--", rel).stdout.decode().split()
    seen: set[str] = set()
    for commit in commits:
        blob = _git("rev-parse", "--verify", "-q", f"{commit}:{rel}").stdout.decode().strip()
        if not blob or blob in seen:
            continue
        seen.add(blob)
        data = _git("cat-file", "blob", blob).stdout
        if hashlib.sha256(data).hexdigest().startswith(sha_prefix):
            return data
    return None


def previous_from_git(ref: str) -> tuple[dict[str, dict[str, float]], str, int]:
    """An earlier run's ``logs/na-*.log`` as git ``ref`` holds them.

    ``git archive`` of this control's ``logs/`` at ``ref``, unpacked in
    memory, so the superseded rows stay comparable after a re-run has
    overwritten them on disk without a second copy of the old logs in the
    tree. Returns ``({name: measurements}, <ref resolved to its commit>, how
    many ``klt-na-*.report.json`` were retained beside them)``. Refuses a
    ``ref`` that holds no ``na-*`` log.
    """
    resolved = _git("rev-parse", "--verify", f"{ref}^{{commit}}")
    if resolved.returncode != 0:
        raise SystemExit(
            f"--previous {ref!r}: not a commit in this repository "
            f"({resolved.stderr.decode().strip() or resolved.returncode})"
        )
    commit = resolved.stdout.decode().strip()
    logs = log_dir().relative_to(REPO_ROOT).as_posix()
    archive = _git("archive", commit, logs)
    if archive.returncode != 0:
        raise SystemExit(
            f"--previous {ref!r}: git archive of {logs}/ failed: "
            f"{archive.stderr.decode().strip()}"
        )
    previous: dict[str, dict[str, float]] = {}
    reports = 0
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            name = Path(member.name).name
            if name.startswith("klt-na-") and name.endswith(".report.json"):
                reports += 1
            if name.startswith("na-") and name.endswith(".log"):
                stream = tar.extractfile(member)
                assert stream is not None
                previous[Path(name).stem] = runner.parse_bare_measurements(
                    stream.read().decode()
                )
    if not previous:
        raise SystemExit(
            f"--previous {ref!r}: {logs}/ holds no na-*.log at that commit, so "
            "there is no earlier run of this control there to compare against."
        )
    return previous, commit, reports


#: The anchor bullet an earlier results file carries (the line
#: ``write_results`` below still writes): a 12-hex prefix inside ``sha256 `…` ``.
_SCH_SHA_RE = re.compile(r"`sch` = `design/netlist/temp_por_top.spice` \(sha256 `([0-9a-f]+)")
_EXT_SHA_RE = re.compile(r"`ext` = `layout/postlayout/temp_por_top.spice` \(sha256 `([0-9a-f]+)")
_PDK_RE = re.compile(r"^- PDK: `[^`]+` @ `([^`]+)`", re.MULTILINE)


def client_netlist_hashes(report: dict) -> dict[str, str]:
    return {item["path"]: item["sha256"] for item in report["environment"]["netlist_closure"]}


def replay_anchor_digest(key: str, path: Path, pattern: re.Pattern, saved: str) -> str | None:
    """Prefer the full hash from a retained fleet report over the printed prefix."""
    rel = path.relative_to(REPO_ROOT).as_posix()
    for name in deck_points([Variant(key, path)]):
        _, report, _, binding = runner._deck_evidence_paths(log_dir(), name)
        if not (report.is_file() and binding.is_file()):
            continue
        try:
            digest = client_netlist_hashes(json.loads(report.read_bytes()))[rel]
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError("invalid input digest")
        except (KeyError, TypeError, ValueError) as exc:
            raise SystemExit(f"{report.name}: invalid retained fleet closure for {rel}") from exc
        return digest
    match = pattern.search(saved)
    return match.group(1) if match else None


def replay_anchors(scratch: Path) -> dict[Path, Path]:
    """Find the netlist bytes used by the saved decks under their original paths.

    A committed redraw can supersede either anchor. Use its measured version
    for the inventory, closure checks and comparisons. A printed prefix only
    locates a candidate. read_run validates the full fleet or replay hashes.
    """
    saved = results_md().read_text() if results_md().is_file() else ""
    anchors = {}
    for key, path, pattern in (("ext", EXTRACTED, _EXT_SHA_RE), ("sch", SCHEMATIC, _SCH_SHA_RE)):
        digest = replay_anchor_digest(key, path, pattern, saved)
        live = path.read_bytes()
        if not digest or hashlib.sha256(live).hexdigest().startswith(digest):
            continue
        # Keep checking local edits against the original closures and receipt.
        if _blob_at("HEAD", path) != live:
            continue
        recorded = _in_history(path, digest)
        if recorded is None:
            raise SystemExit(f"{path}: measured netlist {digest} is missing from Git history")
        source = scratch / f"{key}.spice"
        source.write_bytes(recorded)
        anchors[path] = source
    return anchors


def previous_run_facts(commit: str, reports: int, *, anchors=None) -> dict:
    """What the run at git ``commit`` measured and where, read from what it
    left there.

    Its own results file names the two anchor netlists and the PDK by hash
    (that run's script wrote those lines), and the ``ext`` netlist it names is
    looked up in history so its model and provenance are read off its own
    cards and header -- the rows are being compared with a netlist that is no
    longer the one on disk, and what differed between the two has to be
    stated from the two files, not remembered.
    """
    results = _blob_at(commit, results_md())
    text = results.decode() if results is not None else ""
    sch = _SCH_SHA_RE.search(text)
    ext = _EXT_SHA_RE.search(text)
    pdk = _PDK_RE.search(text)
    sch_sha = sch.group(1) if sch else None
    ext_sha = ext.group(1) if ext else None
    anchors = anchors or {}
    extracted = anchors.get(EXTRACTED, EXTRACTED)
    sch_now = runner.sha256_file(anchors.get(SCHEMATIC, SCHEMATIC))
    ext_now = runner.sha256_file(extracted)
    sch_same = bool(sch_sha) and sch_now.startswith(sch_sha)
    ext_same = bool(ext_sha) and ext_now.startswith(ext_sha)

    earlier = _in_history(EXTRACTED, ext_sha) if ext_sha else None
    if earlier is not None:
        was = netlist_facts(earlier.decode())
        ext_cell = f"`{ext_sha}…` -- {netlist_provenance(was)}; {was['shape']}"
    else:
        was = None
        ext_cell = (
            "not found in history by that hash"
            if ext_sha else "not named by that run's results file"
        )
    now = netlist_facts(extracted.read_text())
    where = (
        "no fleet reports retained"
        if reports == 0
        else f"{reports} fleet report(s) retained"
    )
    inputs = [
        "| | previous run | this run |",
        "|---|---|---|",
        "| `sch` netlist | "
        + (
            f"`{sch_sha}…`, the same file as now"
            if sch_same
            else (f"`{sch_sha}…`" if sch_sha else "not named by that run's results file")
        )
        + f" | `{sch_now[:12]}…` |",
        f"| `ext` netlist | {ext_cell} | "
        f"`{ext_now[:12]}…` -- {netlist_provenance(now)}; {now['shape']} |",
        "| PDK build | "
        + (f"`{pdk.group(1)}`, as that run's results file records" if pdk else "not recorded")
        + " | see section 8 |",
        f"| where the decks ran | {where} | see section 8 |",
    ]
    if ext_same:
        what = "the same `ext` netlist as now"
    elif was is None:
        what = "a different `ext` netlist"
    else:
        differed = [
            label for label, a, b in (
                ("GDS", was["gds"], now["gds"]), ("extracting `klt`", was["klt"], now["klt"]),
                ("parasitic model", was["model"], now["model"]),
            ) if a != b
        ]
        what = "a different `ext` netlist (different " + ", ".join(differed) + ")"
    intro = (
        "The rows above replace this control's previous run, which measured "
        + what
        + ". "
        + (
            "So any difference between the two is the engine, PDK build and "
            "host the decks ran on, not the netlist."
            if ext_same
            else "So this is not a cosmetic refresh: the per-net ranking may "
            "have moved with the netlist, and the star model can express "
            "in-path resistance between a net's own device terminals, a term "
            "the dangling-leg model had no way to represent."
            if "parasitic model" in what
            else "So this is not a cosmetic refresh: the per-net ranking may "
            "have moved with the netlist."
        )
        + " Both columns below are computed by this script from raw logs "
        "through the same `Rows` as the tables above -- the previous run's "
        f"`logs/na-*.log` read out of git at `{commit}`, this run's from disk; "
        "nothing here is transcribed."
    )
    return {
        "commit": commit,
        "model_was": was["model"] if was else None,
        "model_now": now["model"],
        "intro": intro,
        "inputs": inputs,
        "sch_same": sch_same,
    }


# --------------------------------------------------------------------------
# how the decks were executed
# --------------------------------------------------------------------------


class DeckSettings(NamedTuple):
    pdk: str
    version: str
    harness: str
    options: tuple[str, ...]


def deck_settings(text: str, name: str, variant: Variant, vdd: float, slew: float) -> DeckSettings:
    """Settings used to label the measurements and calculate their margins."""
    header = re.search(r"^\* pdk=(\S+)@(\S+) +harness=(\S+)$", text, re.M)
    if not header:
        raise SystemExit(f"{name}: saved deck lacks PDK/harness provenance")
    deck_dir = CONTROL_DIR / "decks"
    paths = runner.deck_includes(deck_dir, band.FRAGMENT, variant.netlist)
    if not set(paths).issubset(text.splitlines()):
        raise SystemExit(f"{name}: saved deck names different stimulus or DUT inputs")
    sections = re.findall(r'^\.lib "[^"]+" (\S+)$', text, re.M)
    if (tuple(sections) != band.corners_mod.CORNERS[band.CORNER].sections
            or re.findall(r"^\.temp (.+)$", text, re.M) != [repr(band.TEMP_C)]):
        raise SystemExit(f"{name}: saved process or temperature differs from report settings")
    params = dict(re.findall(r"^\.param (\w+)=(\S+)$", text, re.M))
    expected = {"vdd_val": repr(vdd), "vdd_nom": repr(vdd), "temp_c": repr(band.TEMP_C),
                "t_dip": f"{band.T_DIP_S:.10g}", "t_dwell": f"{band.T_DWELL_S:.10g}",
                "dip_v": repr(band.DIP_V), "t_edge": f"{band.edge_s(vdd, slew):.10g}"}
    for param, value in expected.items():
        if params.get(param) != value:
            raise SystemExit(f"{name}: saved deck {param} differs from report setting {value}")
    return DeckSettings(*header.groups(), tuple(re.findall(r"^\.options (.+)$", text, re.M)))


def check_fleet_inputs(name, report, settings, inputs):
    env = report["environment"]
    client = client_netlist_hashes(report)
    worker = {item["sha256"] for item in env["remote"]["runner_netlist_closure"]}
    for path, digest in inputs.items():
        if client.get(path.relative_to(REPO_ROOT).as_posix()) != digest or digest not in worker:
            raise SystemExit(f"{name}: {path.name} differs from the recorded netlist closure")
    deck = report["netlist"]
    if deck["path"] is not None:
        matches_deck = Path(deck["path"]).parent.name == name
    else:
        # klt omits the Git-ignored body's path. The two hashes check only
        # internal consistency, and run_decks binds the report and log to a
        # job ID. The corner's staging directory identifies the grid point.
        top = env["netlist_closure"][0]
        if (deck.get("scope") != "external" or top.get("scope") != "external"
                or top.get("path") is not None
                or report["provenance"]["input"]["content_hash"] != "sha256:" + top["sha256"]):
            raise SystemExit(f"{name}: fleet report does not identify its deck")
        corner, = report["corners"]
        matches_deck = Path(corner["artifacts"]["deck"]).match(f"batch/{name}/klt/*/corner.cir")
    if not matches_deck:
        raise SystemExit(f"{name}: fleet report names a different deck")
    pdk = report["provenance"]["pdk"]
    if (pdk["name"], pdk["version"].removeprefix("open_pdks ")) != (settings.pdk, settings.version):
        raise SystemExit(f"{name}: saved deck and reported PDK differ")


def read_run(points, *, local_inputs=None, anchors=None):
    """Bind the inventory and saved deck settings to this grid's logs.

    A digest in a completed report also permits replay of local runs, and
    identifies the same measured inputs if some fleet metadata is lost.
    Missing metadata never establishes which backend executed a deck.
    """
    out = {
        "reports": 0, "local": 0, "requests": 0,
        "jobs": set(), "client": set(), "runner": set(), "compat": set(),
        "engine": set(), "engine_sha": set(), "pdk": set(), "models_lib": set(),
        "models_cmp": set(), "backend": set(), "instances": set(), "ami": set(),
        "units": set(), "unit_timeout": set(), "statuses": Counter(),
        "error_codes": Counter(), "missing": Counter(), "error_decks": [],
        "runtime_s": [], "submitted": [], "terminal": [],
    }
    variants = list(dict.fromkeys(v for v, _, _ in points.values()))
    anchors = anchors or {}
    input_hashes = {
        v.netlist: runner.sha256_file(anchors.get(v.netlist, v.netlist)) for v in variants
    }
    input_hashes[band.FRAGMENT] = runner.sha256_file(band.FRAGMENT)
    files = {}
    results = {}
    for name, (variant, vdd, slew) in points.items():
        request, report_path, refusal, binding = runner._deck_evidence_paths(log_dir(), name)
        if refusal.exists():
            raise SystemExit(f"{name}: retained refusal, no accepted result")
        log_path = log_dir() / f"{name}.log"
        if not log_path.is_file():
            raise SystemExit(f"current run: missing log for {name}")
        raw = log_path.read_bytes()
        log_digest = hashlib.sha256(raw).hexdigest()
        log = raw.decode()
        results[name] = runner.parse_bare_measurements(log)
        require_measurements(name, results[name], "current run")
        deck_path = CONTROL_DIR / "decks" / f"{name}.spice"
        deck_data = deck_path.read_bytes()
        deck = deck_data.decode()
        settings = deck_settings(deck, name, variant, vdd, slew)
        if out.setdefault("deck_settings", settings) != settings:
            raise SystemExit(f"{name}: inconsistent PDK, harness or solver options across decks")

        files[log_path.relative_to(REPO_ROOT).as_posix()] = log_digest
        files[deck_path.relative_to(REPO_ROOT).as_posix()] = hashlib.sha256(deck_data).hexdigest()
        inputs = {path: input_hashes[path] for path in (variant.netlist, band.FRAGMENT)}
        out["requests"] += request.is_file()
        if report_path.is_file() and binding.is_file():
            data = report_path.read_bytes()
            try:
                report = json.loads(data)
                expected = [hashlib.sha256(data).hexdigest(), log_digest,
                            report["environment"]["remote"]["job_id"]]
                if binding.read_text().split() != expected:
                    raise SystemExit(f"{name}: report, log and job binding mismatch")
                check_fleet_inputs(name, report, settings, inputs)
                add_fleet_report(out, name, report)
            except (ValueError, KeyError, TypeError) as exc:
                raise SystemExit(f"{name}: invalid retained fleet report: {exc}") from exc
        elif f"Circuit: {deck.splitlines()[0].lower()}" in log.splitlines():
            # Local ngspice echoes the original deck title. klt sim
            # substitutes its own title when it builds a corner deck.
            out["local"] += 1

    if local_inputs is not None and input_hashes != local_inputs:
        raise SystemExit("DUT or stimulus changed during the local run")
    files.update({path.relative_to(REPO_ROOT).as_posix(): digest
                  for path, digest in input_hashes.items()})
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    out["receipt"] = f"- Replay SHA-256 (decks, logs, DUTs and stimulus): `{digest}`"
    if out["reports"] < len(points) and local_inputs is None:
        saved = results_md().read_text().splitlines() if results_md().is_file() else []
        if out["receipt"] not in saved:
            raise SystemExit(f"Execution provenance incomplete: {out['reports']}/{len(points)} "
                             "bound reports and no matching replay digest for the remaining inputs")
    for variant in variants:
        if variant.nets:
            # A variant and its report can both belong to an older extraction.
            # The inventory describes the extracted anchor of this grid.
            source = input_hashes[variant.base][:16]
            if f"* source sha256 {source}..." not in variant.netlist.read_text().splitlines():
                raise SystemExit(f"{variant.key}: variant was generated from a different extraction")
    return results, out


def add_fleet_report(out, name, report):
    environment = report["environment"]
    remote = environment["remote"]
    corner, = report["corners"]
    out["reports"] += 1
    out["error_codes"].update({d["code"] for d in corner.get("diagnostics", [])
                               if d.get("severity") == "error"})
    if corner["status"] == "error":
        out["error_decks"].append(name)
        out["missing"].update(m["name"] for m in corner["measurements"] if m.get("value") is None)
    for key, value in (
        ("jobs", remote.get("job_id")), ("client", remote.get("client_klt_version")),
        ("runner", remote.get("runner_klt_version")),
        ("compat", remote.get("runner_compatibility")),
        ("models_lib", remote.get("runner_models_lib_sha256")),
        ("instances", remote.get("instance_type")), ("ami", remote.get("ami_id")),
        ("units", (remote.get("job_ceiling") or {}).get("unit_count")),
        ("unit_timeout", (remote.get("job_ceiling") or {}).get("per_unit_timeout_s")),
    ):
        if value is not None:
            out[key].add(str(value))
    out["models_cmp"].add(str((remote.get("models_lib_comparison") or {}).get("status")))
    out["models_cmp"].discard("None")
    if environment.get("engine_version") is not None:
        out["engine"].add(f"{environment.get('engine')}-{environment['engine_version']}")
    build = environment.get("engine_build") or {}
    if build.get("binary_sha256"):
        out["engine_sha"].add(build["binary_sha256"])
    out["pdk"].add(report["provenance"]["pdk"]["version"])
    backend = environment.get("backend") or {}
    out["backend"].add(backend.get("resolved") or "unknown")
    status = str(corner.get("status"))
    out["statuses"][status] += 1
    if isinstance(corner.get("runtime_s"), (int, float)):
        out["runtime_s"].append(float(corner["runtime_s"]))
    for key, field in (("submitted", "client_submitted_at"),
                       ("terminal", "client_status_terminal_at")):
        if remote.get(field):
            out[key].append(str(remote[field])[:19].rstrip(".") + "Z")


def _one(values: set, default: str = "—") -> str:
    """Each value in its own backticks, sorted; ``default`` when there are none."""
    return ", ".join(f"`{v}`" for v in sorted(values)) if values else default


def _plain(values: set) -> str:
    """Numbers, which read worse inside code spans."""
    return ", ".join(sorted(values)) or "—"


def _short(values: set) -> str:
    """Hashes as 12-hex prefixes, the length the anchor bullets use."""
    return ", ".join(f"`{v[:12]}…`" for v in sorted(values)) or "—"


def write_execution(lines, s, rows, points) -> None:
    """Section 8 uses only jobs whose reports match the raw logs."""
    n = len(points)
    lines.extend(["## 8 — how this run was executed", "", s["receipt"]])
    batch = s["reports"]
    if batch == n and s["backend"] == {"batch"}:
        path = "batch"
    elif s["local"] == n:
        path = "local"
    elif (batch and s["local"]) or len(s["backend"] - {"unknown"}) > 1:
        path = "mixed"
    else:
        path = "unknown"
    lines.append(f"- **Execution path**: `{path}`. {batch}/{n} logs are bound to "
                 "`klt sim` reports by report hash, log hash and job ID.")
    if s["local"]:
        lines.append(f"  {s['local']} logs identify the local deck by its circuit title.")

    if not batch:
        return
    lines.append(
        "- **Client / runner klt**: "
        f"{_one(s['client'])} / {_one(s['runner'])}; `runner_compatibility` is "
        f"{_one(s['compat'])} on every report (the harness refuses any other)."
    )
    lines.append(
        "- **Engine and PDK on the fleet**: "
        f"{_one(s['engine'])} (binary sha256 {_short(s['engine_sha'])}); "
        f"{_one(s['pdk'])}; model-library sha256 {_short(s['models_lib'])}, "
        f"`models_lib_comparison`: {_one(s['models_cmp'])}."
    )
    statuses = ", ".join(f"{v} {k}" for k, v in sorted(s["statuses"].items()))
    codes = ", ".join(
        f"`{code}` on {count}" for code, count in sorted(s["error_codes"].items())
    )
    runtimes = s["runtime_s"]
    timing = (
        f"engine runtime per deck {statistics.median(runtimes):.1f} s median, "
        f"{max(runtimes):.1f} s max"
        if runtimes else "engine runtimes not reported"
    )
    lines.append(
        f"- **Jobs**: {len(s['jobs'])} fleet jobs ({_plain(s['units'])} deck each "
        f"under a {_plain(s['unit_timeout'])} s per-deck timeout), on "
        f"{_one(s['instances'])}, AMI {_one(s['ami'])}. "
        f"klt corner status: {statuses}; error-severity diagnostics: {codes or 'none'}."
    )
    errors = s["error_decks"]
    if errors:
        absent = ", ".join(f"`{k}` on {count}" for k, count in sorted(s["missing"].items()))
        lines.append(f"- **Absent measurements on error-status corners**: {absent or 'none'}.")
        failures = 0
        late = []
        for name in errors:
            variant, vdd, slew = points[name]
            if rows.verdict(variant.key, vdd, slew) == "**FAIL**":
                failures += 1
            margin = rows.margin_us(variant.key, vdd, slew)
            if margin is not None and margin < 0:
                late.append(name)
        lines.append(f"- **Electrical verdict**: {failures} of {len(errors)} "
                     "error-status corners fail the in-window `rst_r_min` discriminator. "
                     f"Measured RESETn crossings after window close: "
                     + (", ".join(f"`{name}`" for name in late) or "none") + ".")
    lines.append(
        "- **Timing**: first request submitted "
        f"{min(s['submitted']) if s['submitted'] else '—'}, last job terminal "
        f"{max(s['terminal']) if s['terminal'] else '—'}; {timing}."
    )
    lines.append(f"- **Retained fleet evidence**: {batch} bound reports and "
                 f"{s['requests']} saved requests for {n} decks.")
    lines.append(
        "- **Fleet job ids**: " + ", ".join(f"`{j}`" for j in sorted(s["jobs"]))
    )


def write_results(
    evidence,
    manifest,
    variants: list[Variant],
    parasitics: dict[str, dict[str, float]],
    res: dict[str, dict[str, float]],
    *,
    previous: "Rows | None" = None,
    previous_facts: dict | None = None,
    anchors: dict[Path, Path] | None = None,
) -> None:
    """Write ``net_attribution_results.md`` from this run's ``res``.

    Sections 1-6 are this run alone. With ``previous`` (the same control's
    earlier ``logs/na-*.log``, see :func:`previous_from_git`) section 7 states
    whether the per-net ranking moved between the two; section 8 is always
    written and says how this run's decks were executed, read from the
    ``klt sim`` evidence beside the logs when there is any.
    """
    rst_bound = band.bound_for(manifest, band.RESETN_RATIO_KEY)
    total_c = sum(v["c_f"] for v in parasitics.values()) or 1.0

    rows = Rows(res, rst_bound)

    lines: list[str] = []
    lines.append(
        "# Which extracted nets carry the post-layout falling-slew shift — results"
    )
    lines.append("")
    lines.append(
        "**Generated by `run_net_attribution.py`. Do not edit — re-run it.** "
        "Every number below is read out of `logs/na-*.log` by that script; "
        "nothing here is transcribed by hand."
    )
    lines.append("")
    lines.append(
        "[DR-019](../../../spec/decision-records/"
        "DR-019-brownout-falling-slew-postlayout-recost.md) re-cost "
        "`spec/target-spec.md#por-brownout` clause (c)'s `dVDD/dt|fall,max` "
        f"from {BOUNDARY_SLEW_MVUS:g} mV/µs to {DR019_BOUND_MVUS:g} mV/µs on "
        "the extracted netlist's measured transition edge, and left open "
        "which nets' parasitics carry the shift. This control answers that "
        "one question by making named nets' interconnect ideal, one group at "
        "a time, and re-running the binding family at the two rungs that "
        "bracket the disagreement. **It does not, and cannot, change DR-019's "
        "ratified bound** — that is settled on the corner-grid records under "
        "`../records/`. The rows show how the tested arms change the margin."
    )
    lines.append("")
    lines.append(
        f"- PVT points: `{band.CORNER}` / {band.TEMP_C:g} °C / "
        + ", ".join(f"{v:g} V" for v in band.SUPPLIES_V)
        + " (one corner family — a control is not corner evidence, see "
        "`sim/README.md`; the corner-grid evidence for the post-layout "
        "transition edge is the rung records under `../records/`)"
    )
    lines.append("- Rungs: " + ", ".join(f"{s:g} mV/µs" for s in SLEWS_MVUS))
    anchors = anchors or {}
    schematic = anchors.get(SCHEMATIC, SCHEMATIC)
    extracted = anchors.get(EXTRACTED, EXTRACTED)
    settings = evidence["deck_settings"]
    lines.append(f"- PDK: `{settings.pdk}` @ `{settings.version}`")
    lines.append(f"- Harness version: `{settings.harness}`")
    lines.append(
        "- Solver options (from the saved decks): "
        f"`{'`, `'.join(settings.options)}`"
    )
    lines.append(
        "- Anchor netlists: `sch` = `design/netlist/temp_por_top.spice` "
        f"(sha256 `{runner.sha256_file(schematic)[:12]}…`); `ext` = "
        "`layout/postlayout/temp_por_top.spice` "
        f"(sha256 `{runner.sha256_file(extracted)[:12]}…`), which carries "
        "`layout/postlayout/AUDIT.md`'s `temp_por_top` caveats — "
        + netlist_inventory_note(extracted.read_text())
        + f", {len(parasitics)} nets carrying parasitics."
    )
    lines.append(
        f"- `PASS`/`FAIL` is `{band.RESETN_RATIO_KEY} ≤ {rst_bound:g}`, the grid's "
        "own checked discriminator, recomputed from this control's own trace "
        "over the same window `../testbench/tb.json` uses."
    )
    lines.append("")

    # ---- 1. what was shorted -------------------------------------------
    lines.append("## 1 — what each arm made ideal")
    lines.append("")
    lines.append(
        "`layout/postlayout.py` models a net's whole drawn interconnect as one "
        "resistive **star**: the net's own name is the hub, each device "
        "terminal on it is a `<net>__t<k>` node, its lumped series resistance "
        "is split across the `R<net>_t<k>` arms joining them, its lumped "
        "capacitance sits on the hub, and vertical-overlap coupling to another "
        "net is a direct `Ccc__<a>__<b>`. Each arm below makes the named nets "
        "ideal by collapsing their terminal nodes onto their own hub (a "
        "rename on the device card, which removes the series resistance "
        "without opening any terminal) and commenting out the cards that "
        "carried the load now gone — the net's arms, its lumped C and every "
        "coupling capacitor it is on. Nothing else changes: the generated "
        "netlists under `netlists/` diff against their source in exactly those "
        "lines and no others, so those nets carry no interconnect load and "
        "every other net keeps the extraction's."
    )
    lines.append("")
    lines.append(
        "| arm | nets made ideal | ΣC removed (fF) | ΣR removed (Ω) | "
        "share of cell ΣC | what it is |"
    )
    lines.append("|---|---:|---:|---:|---:|---|")
    for variant in variants:
        if not variant.nets:
            lines.append(
                f"| `{variant.key}` | — | — | — | — | {variant.note} |"
            )
            continue
        c = sum(parasitics[n]["c_f"] for n in variant.nets)
        r = sum(parasitics[n]["r_ohm"] for n in variant.nets)
        shown = (
            ", ".join(f"`{n}`" for n in variant.nets)
            if len(variant.nets) <= 4
            else f"{len(variant.nets)} nets"
        )
        lines.append(
            f"| `{variant.key}` | {shown} | {c * 1e15:.1f} | {r:.0f} | "
            f"{c / total_c * 100:.1f} % | {variant.note} |"
        )
    lines.append("")
    lines.append(
        f"Cell total for reference: {total_c * 1e15:.1f} fF of interconnect "
        f"capacitance over {len(parasitics)} nets. The ΣC column is each arm's "
        "nets' own lumped capacitance to ground; the coupling capacitors those "
        "nets are one end of ("
        f"{sum(v['c_coupling_f'] for v in parasitics.values()) * 1e15:.1f} fF "
        "over the whole cell, counted on both of their nets) are removed with "
        "them but are not in that column."
    )
    lines.append("")

    # ---- 2. the verdict ------------------------------------------------
    lines.append("## 2 — does the boundary come back?")
    lines.append("")
    lines.append(
        "Supply points passing out of "
        f"{len(band.SUPPLIES_V)}, per arm per rung. The question the whole "
        f"control exists to answer is the {BOUNDARY_SLEW_MVUS:g} mV/µs column: "
        "`sch` passes all three there and `ext` fails all three, so an arm "
        "that passes all three has given the pre-DR-019 bound back, and an arm "
        "that still fails all three has not."
    )
    lines.append("")
    lines.append(
        "| arm | "
        + " | ".join(f"{s:g} mV/µs" for s in SLEWS_MVUS)
        + " | worst min `V_sg` at "
        f"{BOUNDARY_SLEW_MVUS:g} mV/µs (mV) | reading at "
        f"{BOUNDARY_SLEW_MVUS:g} mV/µs |"
    )
    lines.append("|---|" + "---:|" * (len(SLEWS_MVUS) + 1) + "---|")
    for variant in variants:
        cells = [f"{rows.passes(variant.key, s)}/{len(band.SUPPLIES_V)}"
                 for s in SLEWS_MVUS]
        vsgs = [rows.g(variant_name(variant.key, v, BOUNDARY_SLEW_MVUS), "vsg_min")
                for v in band.SUPPLIES_V]
        vsgs = [v for v in vsgs if v is not None]
        worst_vsg = f"{min(vsgs) * 1e3:+.1f}" if vsgs else "—"
        reading = (
            "the upper anchor" if variant.key == "sch"
            else "the lower anchor" if variant.key == "ext"
            else rows.classify(variant.key)[0]
        )
        lines.append(
            f"| `{variant.key}` | " + " | ".join(cells)
            + f" | {worst_vsg} | {reading} |"
        )
    lines.append("")

    # ---- 3. the margin, per point --------------------------------------
    lines.append("## 3 — margin at each point")
    lines.append("")
    lines.append(
        "All times are µs after the dip starts. *window closes* is "
        "`edge + 50 µs dwell`, the end of the window "
        f"`../testbench/tb.json` measures `{band.RESETN_RATIO_KEY}` over, so a "
        "positive margin is a PASS at that point and a negative one — or a "
        "`RESETn` that never reaches valid-low — is the FAIL the grid records."
    )
    lines.append("")
    lines.append(
        "| rung (mV/µs) | supply | arm | window closes | `POR_RAW` asserts | "
        "`PGDG` falls | `RESETn` valid-low | margin | Δ vs `ext` | verdict |"
    )
    lines.append("|---:|---:|---|---:|---:|---:|---:|---:|---:|---|")

    for slew in SLEWS_MVUS:
        for vdd in band.SUPPLIES_V:
            base = rows.margin_us("ext", vdd, slew)
            for variant in variants:
                name = variant_name(variant.key, vdd, slew)
                m = rows.margin_us(variant.key, vdd, slew)
                delta = (
                    "—"
                    if (m is None or base is None or variant.key == "ext")
                    else f"{m - base:+.1f}"
                )
                lines.append(
                    f"| {slew:g} | {vdd:.2f} V | `{variant.key}` | "
                    f"{band.window_close_us(vdd, slew):.1f} | "
                    f"{band.fmt_us(band.us_after_dip(rows.g(name, 't_praw')))} | "
                    f"{band.fmt_us(band.us_after_dip(rows.g(name, 't_pgdg')))} | "
                    f"{band.fmt_us(band.us_after_dip(rows.g(name, 't_rst')))} | "
                    + ("—" if m is None else f"{m:+.1f}")
                    + f" | {delta} | {rows.verdict(variant.key, vdd, slew)} |"
                )
    lines.append("")

    # ---- 4. the state behind it ----------------------------------------
    lines.append(f"## 4 — the state behind it, at {BOUNDARY_SLEW_MVUS:g} mV/µs")
    lines.append("")
    lines.append(
        "`V_sg` (= VDD − `PG`) is the overdrive on `bias_core`'s PMOS mirror "
        "bank — the state variable [DR-011]"
        "(../../../spec/decision-records/DR-011-brownout-falling-slew-limit.md) "
        "measures the starved-loop collapse on, where a NEGATIVE value means "
        "the bank is driven fully off and every bias below it is dead. "
        "*recovered* is the fraction of the `sch`−`ext` gap in that number the "
        "arm gives back: 1.00 would be the schematic's own collapse, 0.00 the "
        "extraction's. It is computed on `V_sg` rather than on the margin "
        "because `V_sg` is defined for every run, including the ones where "
        "`RESETn` never reaches valid-low and the margin has no value at all. "
        "`ndg_r_max` is how far `por_output_chain`'s deglitch ramp got inside "
        "the window (≈0.6–0.7 is the level the PASS rows cross; 0.000 means it "
        "never moved)."
    )
    lines.append("")
    lines.append(
        "| arm | "
        + " | ".join(f"min `V_sg` (mV), {v:g} V" for v in band.SUPPLIES_V)
        + " | "
        + " | ".join(f"recovered, {v:g} V" for v in band.SUPPLIES_V)
        + " | "
        + " | ".join(f"peak `NDG`/VDD, {v:g} V" for v in band.SUPPLIES_V)
        + " |"
    )
    lines.append("|---" * (1 + 3 * len(band.SUPPLIES_V)) + "|")
    for variant in variants:
        cells: list[str] = []
        for vdd in band.SUPPLIES_V:
            v = rows.g(variant_name(variant.key, vdd, BOUNDARY_SLEW_MVUS), "vsg_min")
            cells.append("—" if v is None else f"{v * 1e3:+.1f}")
        for vdd in band.SUPPLIES_V:
            f = rows.recovered(variant.key, vdd)
            cells.append("—" if f is None else f"{f:+.2f}")
        for vdd in band.SUPPLIES_V:
            v = rows.g(variant_name(variant.key, vdd, BOUNDARY_SLEW_MVUS), "ndg_r_max")
            cells.append("—" if v is None else f"{v:.3f}")
        lines.append(f"| `{variant.key}` | " + " | ".join(cells) + " |")
    lines.append("")

    # ---- 5. the reading ------------------------------------------------
    lines.append("## 5 — the reading, arm by arm")
    lines.append("")
    lines.append(
        "Each row states what shorting that arm's nets did to the "
        f"{BOUNDARY_SLEW_MVUS:g} mV/µs boundary, classified from the two "
        "columns above and nothing else:"
    )
    lines.append("")
    lines.append(
        f"- **restores the bound** — passes all {len(band.SUPPLIES_V)} supply "
        f"points at {BOUNDARY_SLEW_MVUS:g} mV/µs. The loss is dominated by "
        "these nets and is a layout problem."
    )
    lines.append(
        f"- **dominant, not sufficient alone** — still fails, but gives back "
        f"≥ {DOMINANT_FRACTION:.0%} of the `V_sg` gap at every supply."
    )
    lines.append(
        f"- **contributes** — gives back ≥ {PARTIAL_FRACTION:.0%} of the gap "
        "at every supply, but not the bulk of it."
    )
    lines.append(
        f"- **not the carrier** — gives back < {PARTIAL_FRACTION:.0%} of the "
        "gap at one or more supplies. Removing this net's parasitics entirely "
        "does not move the boundary; the loss is elsewhere, or spread."
    )
    lines.append("")
    lines.append("| arm | nets | worst recovered | verdict at "
                 f"{BOUNDARY_SLEW_MVUS:g} mV/µs | reading |")
    lines.append("|---|---:|---:|---:|---|")
    for variant in variants:
        if not variant.nets:
            continue
        reading, worst = rows.classify(variant.key)
        lines.append(
            f"| `{variant.key}` | {len(variant.nets)} | "
            + ("—" if worst is None else f"{worst:+.2f}")
            + f" | {rows.passes(variant.key, BOUNDARY_SLEW_MVUS)}/"
            f"{len(band.SUPPLIES_V)} | {reading} |"
        )
    lines.append("")
    lines.append(
        "*worst recovered* is over the supply axis, because the binding point "
        "is the one that fails hardest, not the average: an arm that gives the "
        "collapse back at 2.97 V and nothing at 3.63 V has not moved the "
        "boundary, and the per-supply columns in section 4 are where that "
        "asymmetry is visible."
    )
    lines.append("")
    lines.append(
        f"The `all` arm makes all {len(parasitics)} parasitic-carrying nets ideal "
        "together. Its result measures that particular combination. The reset "
        "margin can change in either direction as more nets are made ideal."
    )
    lines.append("")

    best = rows.best_single(single_arms(variants))
    all_pass = rows.passes("all", BOUNDARY_SLEW_MVUS)
    lines.append(
        "**Bottom line, from the two tables above.** The method control `all` "
        f"passes {all_pass}/{len(band.SUPPLIES_V)} at "
        f"{BOUNDARY_SLEW_MVUS:g} mV/µs against `sch`'s "
        f"{rows.passes('sch', BOUNDARY_SLEW_MVUS)}/{len(band.SUPPLIES_V)}"
        + ". " + layout_conclusion(variants, rows)
        + (
            ""
            if best is None
            else (
                f" The best single net is `{best}` at "
                + (
                    "—"
                    if rows.classify(best)[1] is None
                    else f"{rows.classify(best)[1]:+.2f}"
                )
                + " worst-supply recovery."
            )
        )
        + " Note that at this rung the block is inside the non-monotonic "
        "PASS/FAIL band `results.md` (#74) documents, so a partial pass count "
        "is a knife-edge, not a graded improvement — which is exactly why the "
        "`V_sg` column, and not the pass count, is what the classification "
        "above is computed from."
    )
    lines.append("")

    # ---- 5b. the other rung --------------------------------------------
    edge_slew = min(SLEWS_MVUS)
    failing = [
        vdd
        for vdd in band.SUPPLIES_V
        if rows.verdict("ext", vdd, edge_slew) != "PASS"
    ]
    lines.append(f"### The {edge_slew:g} mV/µs rung — a different question")
    lines.append("")
    # The rung's meaning depends on what `ext` does on THIS netlist: it was
    # the extraction's own transition edge for the rows that put DR-019's
    # bound where it is, and the prose has to follow the measurement rather
    # than repeat that.
    lines.append(
        f"{BOUNDARY_SLEW_MVUS:g} mV/µs asks whether the PRE-DR-019 bound is "
        f"recoverable. {edge_slew:g} mV/µs asks something else and more "
        "immediately useful: it is the extracted netlist's own transition edge "
        "— the lowest rung #188 recorded a failure at — so it is the rung that "
        f"put DR-019's bound at {DR019_BOUND_MVUS:g} mV/µs rather than higher. "
        "An arm that converts its failure is a lever on the ratified number "
        "even if it does nothing at "
        f"{BOUNDARY_SLEW_MVUS:g} mV/µs."
        if failing
        else
        f"{BOUNDARY_SLEW_MVUS:g} mV/µs asks whether the PRE-DR-019 bound is "
        f"recoverable. {edge_slew:g} mV/µs is the rung that put DR-019's bound "
        f"at {DR019_BOUND_MVUS:g} mV/µs: on the netlist those rows were "
        "measured against it was the extracted netlist's own transition edge "
        "— the lowest rung #188 recorded a failure at. On this netlist `ext` "
        "passes every supply of this family at this rung, so no arm has a "
        "failure here to convert; the table is kept so the rows can be "
        "compared with the ones that did."
    )
    lines.append(
        " Δ margin is against `ext` at the same point; only the supplies "
        "where `ext` does not already pass can move."
    )
    lines.append("")
    lines.append(
        "| arm | "
        + " | ".join(f"margin at {v:g} V (µs)" for v in band.SUPPLIES_V)
        + f" | passing | changes the {edge_slew:g} mV/µs edge? |"
    )
    lines.append("|---|" + "---:|" * (len(band.SUPPLIES_V) + 1) + "---|")
    for variant in variants:
        cells = []
        for vdd in band.SUPPLIES_V:
            m = rows.margin_us(variant.key, vdd, edge_slew)
            base = rows.margin_us("ext", vdd, edge_slew)
            cell = "—" if m is None else f"{m:+.1f}"
            if m is not None and base is not None and variant.key != "ext":
                cell += f" ({m - base:+.1f})"
            cells.append(cell)
        n_pass = rows.passes(variant.key, edge_slew)
        if variant.key in ("sch", "ext"):
            note = "anchor"
        elif not failing:
            note = "—"
        elif rows.edge_converts(variant.key, edge_slew):
            note = "**yes — converts every point `ext` fails**"
        else:
            note = "no"
        lines.append(
            f"| `{variant.key}` | " + " | ".join(cells)
            + f" | {n_pass}/{len(band.SUPPLIES_V)} | {note} |"
        )
    lines.append("")
    if failing:
        lines.append(
            "`ext` fails "
            + ", ".join(f"{v:g} V" for v in failing)
            + f" at {edge_slew:g} mV/µs; `sch` passes every point. An arm "
            "marked **yes** above removes the parasitics that carry that "
            "failure — which is a layout lever on where the extracted "
            "transition edge sits, and therefore on how much of the "
            f"{DR019_BOUND_MVUS:g} mV/µs bound is recoverable. Where the edge "
            "would land after such a re-route is not answered here: two rungs "
            "bracket a boundary, they do not locate it, and locating it is a "
            "corner-grid ladder's job (`../records/`), not a control's. That "
            "is filed as "
            "[#232](https://github.com/2AMLogic/gf180-temp-por/issues/232), "
            "which proposes re-laddering against this control's own "
            "`netlists/na-por.spice` first, before any layout is touched."
        )
        lines.append("")
    else:
        lines.append(
            f"`ext` passes all {len(band.SUPPLIES_V)} supplies at "
            f"{edge_slew:g} mV/µs on this netlist, so this rung no longer "
            "brackets a failure and says nothing about where the extracted "
            "transition edge sits now. Two rungs bracket a boundary, they do "
            "not locate it: locating it is a corner-grid ladder's job "
            "(`../records/`), not a control's. A control is not corner "
            "evidence, so DR-019's "
            f"{DR019_BOUND_MVUS:g} mV/µs is untouched by this row either way."
        )
        lines.append("")

    # ---- 6. probe integrity --------------------------------------------
    lines.append("## 6 — probe integrity")
    lines.append("")
    lines.append(
        "`run_band_mechanism.internal()` resolves the sub-cell node paths for "
        "either netlist flavour, and its docstring names the failure this "
        "section exists to rule out: if a probe below the cell boundary does "
        "not resolve, ngspice reports *vector … is not available*, the derived "
        "`let` fails, and the row reads as \"the deglitch never started\" "
        "rather than as \"this arm never looked\". Every generated netlist is "
        "a flat extraction with the same net names as its source, so the paths "
        "should resolve identically — this table is the check, not the claim."
    )
    lines.append("")
    lines.append(
        "| arm | decks with all of "
        + ", ".join(f"`{k}`" for k in INTERNAL_PROBE_KEYS)
        + " |"
    )
    lines.append("|---|---:|")
    for variant in variants:
        total = len(SLEWS_MVUS) * len(band.SUPPLIES_V)
        good = sum(
            1
            for slew in SLEWS_MVUS
            for vdd in band.SUPPLIES_V
            if all(
                key in res.get(variant_name(variant.key, vdd, slew), {})
                for key in INTERNAL_PROBE_KEYS
            )
        )
        flag = "" if good == total else " **← probe lost**"
        lines.append(f"| `{variant.key}` | {good}/{total}{flag} |")
    lines.append("")

    # ---- 7. against the previous rows -----------------------------------
    if previous is not None:
        write_comparison(lines, variants, rows, previous, previous_facts)
        lines.append("")

    # ---- 8. how the decks were executed ---------------------------------
    write_execution(lines, evidence, rows, deck_points(variants))
    lines.append("")

    destination = results_md()
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        staged = Path(tmp) / destination.name
        staged.write_text("\n".join(lines) + "\n")
        staged.replace(destination)


if __name__ == "__main__":
    raise SystemExit(main())
