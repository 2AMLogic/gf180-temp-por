"""Process / voltage / temperature corner definitions for gf180mcu.

The gf180mcu ngspice model library (``sm141064.ngspice``) does not ship a
single "ss" switch that skews every device. Each device family carries its
own ``.lib`` section:

    MOS      typical | ff | ss | fs | sf
    BJT      bjt_typical | bjt_ff | bjt_ss
    diode    diode_typical | diode_ff | diode_ss
    resistor res_typical | res_ff | res_ss
    MOS cap  moscap_typical | moscap_ff | moscap_ss
    MIM cap  mimcap_typical | mimcap_ff | mimcap_ss

A *named corner* here is therefore a bundle of sections. Section ordering
follows the PDK's own xschem testbenches (MOS first, then passives), and
``design.ngspice`` is always included ahead of them because it defines the
global switch params (``sw_stat_global``, ``mc_skew``, ...) the sections
reference.

For this block the resistor and BJT skews matter at least as much as the MOS
skew, so ``--corner-set full`` adds passive-only corners on top of the five
MOS corners -- and ``full`` is this repo's *default* corner set, unlike the
upstream gf180-bandgap harness this is ported from, which defaults to ``mos``.
Both circuits here ride on passives: the temperature sensor's PTAT/CTAT core
is a vertical-PNP VBE/dVBE pair scaled by a resistor ratio, and the POR
threshold is a resistor-divided VDD tap compared against a reference. A
MOS-only sweep would silently under-cover the devices that actually set
accuracy. See ``spec/decision-records/DR-006-sim-harness-port.md``.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

# Default PVT axes. CLAUDE.md mandates these on every recorded result.
DEFAULT_TEMPERATURES_C: tuple[float, ...] = (-40.0, 27.0, 125.0)
DEFAULT_SUPPLY_TOLERANCE: float = 0.10  # +/-10 %
DEFAULT_NOMINAL_SUPPLY_V: float = 3.3   # gf180mcu 3.3 V flavor


def _bundle(mos: str, bjt: str, diode: str, res: str, moscap: str, mimcap: str) -> tuple[str, ...]:
    return (mos, res, bjt, diode, moscap, mimcap)


@dataclass(frozen=True)
class Corner:
    """A named process corner: an ordered list of model ``.lib`` sections."""

    name: str
    sections: tuple[str, ...]
    description: str = ""


def _all(skew: str, description: str) -> Corner:
    """Global corner: every device family skewed the same direction."""
    suffix = {"ff": "ff", "ss": "ss"}[skew]
    return Corner(
        name=skew,
        sections=_bundle(
            mos=suffix,
            bjt=f"bjt_{suffix}",
            diode=f"diode_{suffix}",
            res=f"res_{suffix}",
            moscap=f"moscap_{suffix}",
            mimcap=f"mimcap_{suffix}",
        ),
        description=description,
    )


_TYPICAL = _bundle(
    mos="typical",
    bjt="bjt_typical",
    diode="diode_typical",
    res="res_typical",
    moscap="moscap_typical",
    mimcap="mimcap_typical",
)


def _mos_only(name: str, mos_section: str, description: str) -> Corner:
    """MOS skewed, passives at typical."""
    sections = (mos_section,) + _TYPICAL[1:]
    return Corner(name=name, sections=sections, description=description)


def _passive_only(name: str, family_index: int, section: str, description: str) -> Corner:
    sections = list(_TYPICAL)
    sections[family_index] = section
    return Corner(name=name, sections=tuple(sections), description=description)


CORNERS: dict[str, Corner] = {
    "tt": Corner("tt", _TYPICAL, "all device families typical"),
    "ff": _all("ff", "all device families fast"),
    "ss": _all("ss", "all device families slow"),
    "fs": _mos_only("fs", "fs", "fast NMOS / slow PMOS, passives typical"),
    "sf": _mos_only("sf", "sf", "slow NMOS / fast PMOS, passives typical"),
    # Passive-dominated corners: this block's temperature accuracy and POR
    # threshold ride on the resistor sheet rho and the BJT Is/beta far more
    # than on the MOS skew.
    "res_ff": _passive_only("res_ff", 1, "res_ff", "resistors fast (low rho), rest typical"),
    "res_ss": _passive_only("res_ss", 1, "res_ss", "resistors slow (high rho), rest typical"),
    "bjt_ff": _passive_only("bjt_ff", 2, "bjt_ff", "BJTs fast, rest typical"),
    "bjt_ss": _passive_only("bjt_ss", 2, "bjt_ss", "BJTs slow, rest typical"),
}

CORNER_SETS: dict[str, tuple[str, ...]] = {
    # Minimum bar for a quick smoke run.
    "tt": ("tt",),
    # The five classic MOS corners.
    "mos": ("tt", "ff", "ss", "fs", "sf"),
    # Everything: MOS corners plus resistor / BJT skews.
    "full": ("tt", "ff", "ss", "fs", "sf", "res_ff", "res_ss", "bjt_ff", "bjt_ss"),
}

#: Divergence from upstream gf180-bandgap (which defaults to ``mos``): every
#: claim in this repo -- temperature accuracy, POR threshold, hysteresis --
#: rides on resistors and BJTs, so the passive corners are not optional here.
#: Recorded in ``spec/decision-records/DR-006-sim-harness-port.md``.
DEFAULT_CORNER_SET = "full"


def resolve_corners(names: list[str] | tuple[str, ...] | None) -> list[Corner]:
    """Turn a list of corner *or* corner-set names into Corner objects."""
    if not names:
        names = [DEFAULT_CORNER_SET]
    resolved: list[Corner] = []
    seen: set[str] = set()
    for name in names:
        expanded = CORNER_SETS.get(name, (name,))
        for corner_name in expanded:
            if corner_name in seen:
                continue
            if corner_name not in CORNERS:
                raise KeyError(
                    f"unknown corner {corner_name!r}; "
                    f"known corners: {', '.join(sorted(CORNERS))}; "
                    f"known sets: {', '.join(sorted(CORNER_SETS))}"
                )
            seen.add(corner_name)
            resolved.append(CORNERS[corner_name])
    return resolved


def supply_points(
    nominal_v: float = DEFAULT_NOMINAL_SUPPLY_V,
    tolerance: float = DEFAULT_SUPPLY_TOLERANCE,
) -> list[float]:
    """Nominal supply and its +/- tolerance rails, low to high."""
    if tolerance <= 0:
        return [round(nominal_v, 6)]
    return [
        round(nominal_v * (1.0 - tolerance), 6),
        round(nominal_v, 6),
        round(nominal_v * (1.0 + tolerance), 6),
    ]


@dataclass(frozen=True)
class PvtPoint:
    """One point in the PVT grid -- exactly one ngspice invocation."""

    corner: Corner
    temp_c: float
    vdd: float
    index: int = field(default=0, compare=False)

    @property
    def corner_id(self) -> str:
        """The ``<process>_<temp>c_<supply>v`` id from ``sim/README.md``.

        This is the ratified corner naming for evidence records: the raw log
        for this point is ``corners/<record-id>/<corner-id>.log`` (e.g.
        ``ss_-40c_2.97v.log``, ``tt_27c_3.30v.log``).
        """
        return f"{self.corner.name}_{self.temp_c:g}c_{self.vdd:.2f}v"

    def as_dict(self) -> dict:
        return {
            "corner": self.corner.name,
            "corner_sections": list(self.corner.sections),
            "temp_c": self.temp_c,
            "vdd": self.vdd,
            "corner_id": self.corner_id,
        }


#: The inverse of :attr:`PvtPoint.corner_id`. The harness owns the forward
#: direction of the ratified ``<process>_<temp>c_<supply>v`` naming, so it
#: owns taking it back apart too -- analysis scripts should not each
#: hand-roll their own reverse-parser for the same format.
_CORNER_ID_RE = re.compile(
    r"^(?P<process>[a-z_]+)_(?P<temp>-?\d+(?:\.\d+)?)c_(?P<supply>\d+\.\d+)v$"
)


def parse_corner_id(corner_id: str) -> tuple[str, float, str] | None:
    """Split a ratified corner id back into ``(process, temp_c, supply)``.

    The inverse of :attr:`PvtPoint.corner_id`: analysis scripts that read a
    record's ``corners/<record-id>/<corner-id>.log`` names back off disk
    recover the PVT coordinates of each point from the id alone.

    Returns ``None`` -- rather than raising -- for anything that is not a
    corner id in the ratified naming, so callers can skip foreign or
    differently-shaped names with a plain ``if``.

    The supply comes back as the *string* it was written as (``"3.30"``, not
    ``3.3``): it is used as a grouping key and printed into published
    tables, and the two-decimal form is what the id itself carries.
    """
    match = _CORNER_ID_RE.match(corner_id)
    if match is None:
        return None
    return (
        match.group("process"),
        float(match.group("temp")),
        match.group("supply"),
    )


def build_grid(
    corners: list[Corner],
    temperatures: list[float] | tuple[float, ...],
    supplies: list[float],
) -> list[PvtPoint]:
    """Full factorial P x V x T grid, in a stable, reproducible order."""
    points = [
        PvtPoint(corner=corner, temp_c=float(temp), vdd=float(vdd), index=i)
        for i, (corner, temp, vdd) in enumerate(
            itertools.product(corners, temperatures, supplies)
        )
    ]
    return points


# klt reports the process bundle and deck parameters in both the id and
# structured fields. Decode the numeric values before comparing so 3.3 and
# 3.30 denote one coordinate, without rounding off-grid values onto a rail.
_KLT_CORNER = re.compile(
    r"([a-z_+]+)/novdd/(-?\d+(?:\.\d+)?)C/params:temp_c=(-?\d+(?:\.\d+)?),vdd_val=(\d+(?:\.\d+)?)"
)


def index_envelope_corners(report: dict, grid: list[PvtPoint]) -> dict[str, dict]:
    """Require exactly one klt result per expected PVT point, keyed by harness id."""
    expected = {("+".join(p.corner.sections), p.temp_c, p.vdd): p.corner_id for p in grid}
    indexed = {}
    for corner in report["corners"]:
        key = corner["corner_id"]
        match = _KLT_CORNER.fullmatch(key)
        if match is None:
            raise ValueError(f"unexpected corner: {key}")
        process, temp, deck_temp, vdd = match.groups()
        temperature = float(temp)
        coordinate = (process, temperature, float(vdd))
        cid = expected.get(coordinate)
        if cid is None:
            raise ValueError(f"unexpected corner: {key}")
        params = corner["params"]
        reported = (corner["process"], corner["temperature_c"], params["vdd_val"])
        if coordinate != reported or not (float(deck_temp) == temperature == params["temp_c"]):
            raise ValueError(f"{cid}: reported PVT coordinates disagree with corner_id {key}")
        if cid in indexed:
            raise ValueError(f"duplicate corner: {cid}")
        indexed[cid] = corner
    missing = set(expected.values()) - indexed.keys()
    if missing:
        raise ValueError(f"incomplete PVT grid, missing corners: {', '.join(sorted(missing))}")
    if report["corner_count"] != len(indexed):
        raise ValueError("corner_count disagrees with the measured PVT grid")
    return indexed
