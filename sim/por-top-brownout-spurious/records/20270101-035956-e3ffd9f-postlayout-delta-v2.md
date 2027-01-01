# Record 20270101-035956-e3ffd9f-postlayout-delta-v2

- **Record ID**: `20270101-035956-e3ffd9f-postlayout-delta-v2`
- **Claim**: none of its own. This derived record runs no simulation and makes no independent spec claim.
- **Netlist provenance**: derived from `20261231-124245-2b7ab6c` (schematic) and `20270101-035956-e3ffd9f` (extracted, subject to `layout/postlayout/AUDIT.md`).
- **Provisional**. This delta is not citable as a clean-tree result. Use it for qualitative findings only. The dirty working tree stamp applies to `20270101-035956-e3ffd9f`.
- **Corner matrix run**: none run here. The comparison covers 81 expected coordinates. Section 3 counts usable readings and pairs for each measurement.
- **Statistical convention**: N/A (a difference of two deterministic corner-matrix records, not a distribution claim).

## 1. Parasitic loading on the high-impedance nodes

`layout/postlayout.py` models each net's drawn interconnect as one
resistive star -- the net is the hub, each device terminal on it a
`<net>__t<k>` node, the net's lumped series R split across the arms
joining them and its lumped C on the hub -- so the loading a node sees is
its own row here. `coupling C` is capacitance charged between this net and
a *different* net rather than to ground, and is counted on both of them.
Read out of the extracted netlist, not measured:

Ten most heavily loaded nets in the same netlist, for scale:

| net | ΣC (fF) | coupling C (fF) | ΣR (Ω) |
|---|---|---|---|
| `VSS` | 1229.58 | 8.964 | 486.6 |
| `VDD` | 416.04 | 0.662 | 624.4 |
| `IBIAS` | 168.35 | 0.091 | 10796.5 |
| `VREF` | 134.51 | 0.069 | 9295.0 |
| `BIAS_OK` | 108.51 | 0.089 | 6229.2 |
| `xpor__TIM` | 98.26 | 7.555 | 4033.0 |
| `xbias__NA` | 87.83 | 0.012 | 8062.2 |
| `xbias__N2` | 85.16 | 0.012 | 8081.6 |
| `POR_RAW` | 79.96 | 0.069 | 5346.8 |
| `xbias__PB` | 79.41 | 0.000 | 5455.5 |

Cell total: 4338.4 fF of interconnect capacitance over 71 nets.

## 2. Verdict transitions

The harness applies the testbench limits to each side independently.
A verified violation is a `MISS` even with gaps. An `ok` requires a reading
at every expected coordinate. Transitions describe whole checks.

| measurement | transition | worst extracted violation | corners missing the limit on both sides |
|---|---|---|---:|
| `vdd_at_praw_b1_v` | MISS -> MISS | `vdd_at_praw_b1_v` max=2.73, got 3.22577 at `res_ff_125c_3.63v` (19 point(s)) | 18 |
| `vdd_at_praw_b3_v` | MISS -> MISS | `vdd_at_praw_b3_v` max=2.73, got 3.25992 at `sf_-40c_3.63v` (50 point(s)) | 46 |
| `vdd_at_praw_b6_v` | MISS -> MISS | `vdd_at_praw_b6_v` max=2.73, got 3.24852 at `ss_-40c_3.63v` (10 point(s)) | 6 |

**Incomplete coverage** for `vdd_at_praw_b1_v`, `vdd_at_praw_b3_v`, `vdd_at_praw_b6_v`.

- **Regressions (`ok -> MISS`): 0**.
- Misses the schematic record already carried (`MISS -> MISS`): 3 — `vdd_at_praw_b1_v`, `vdd_at_praw_b3_v`, `vdd_at_praw_b6_v`.
- Improvements (`MISS -> ok`): 0.

## 3. Per-measurement delta

Each range includes every verified reading on that side, including finite
outputs of verified partial solves. Unverified rows contribute nothing.
Differences use only coordinates with verified readings on both sides.
The inputs are the published per-corner tables at their recorded precision.

| measurement | schematic min…max | extracted min…max | schematic / extracted / paired | worst per-corner Δ | at |
|---|---|---|---|---|---|
| `t_praw_b1_us` | 20.83…627.06 | 46.11…626.42 | 76 / 42 / 42 | +559.12 (+1.05e+03 %) | `res_ss_27c_2.97v` |
| `t_praw_b3_us` | 56.41…313.36 | 140.72…425.54 | 76 / 81 / 76 | +287.66 (+254 %) | `res_ff_125c_3.30v` |
| `t_praw_b6_us` | 216.95…1456.47 | 435.15…1468.43 | 76 / 81 / 76 | +823.74 (+222 %) | `res_ss_27c_3.63v` |
| `vdd_at_praw_b1_v` | 1.87941…3.44737 | 2.17748…3.22577 | 76 / 42 / 42 | -1.04354 (-30.9 %) | `res_ss_125c_3.63v` |
| `vdd_at_praw_b3_v` | 2.35269…3.48164 | 2.32125…3.25992 | 76 / 81 / 76 | -0.661618 (-21.8 %) | `res_ff_125c_3.30v` |
| `vdd_at_praw_b6_v` | 2.35317…3.43981 | 2.34267…3.24852 | 76 / 81 / 76 | -0.722136 (-21.9 %) | `res_ss_27c_3.63v` |
| `vref_at_praw_b1_v` | 0.369146…1.20125 | 0.362997…1.38613 | 76 / 42 / 42 | +0.706602 (+110 %) | `res_ss_27c_2.97v` |
| `vref_at_praw_b3_v` | 1.06748…1.16222 | 0.983946…1.16253 | 76 / 81 / 76 | -0.011744 (-1.03 %) | `fs_125c_2.97v` |
| `vref_at_praw_b6_v` | 1.15587…1.19373 | 1.14392…1.19128 | 76 / 81 / 76 | -0.008667 (-0.744 %) | `ss_27c_3.30v` |

- **Links**:
  - Schematic-level source record: [`sim/por-top-brownout-spurious/records/20261231-124245-2b7ab6c.md`](20261231-124245-2b7ab6c.md) (rounded per-corner table). 76 complete, 0 verified partial, 5 unverified.
  - Extracted source record: [`sim/por-top-brownout-spurious/records/20270101-035956-e3ffd9f.md`](20270101-035956-e3ffd9f.md) (round-trip per-corner table). 42 complete, 39 verified partial, 0 unverified.
  - Extracted netlist: `layout/postlayout/por_top.spice`
  - Testbench manifest (the checks re-evaluated above): `sim/por-top-brownout-spurious/testbench-postlayout/tb.json`
- **Timestamp / author**: 2027-01-01T05:52:46+00:00, agent-doctor
- **Supersedes**: [`20270101-035956-e3ffd9f-postlayout-delta`](20270101-035956-e3ffd9f-postlayout-delta.md) (derived delta only)

---

Written by `sim/postlayout_delta.py`. Reproduce with:

```bash
python3 sim/postlayout_delta.py por-top-brownout-spurious 20270101-035956-e3ffd9f --against 20261231-124245-2b7ab6c --from-records --revision 2
```

This command exits 1 for a regression or 2 for incomplete coverage.
For an append-only correction, increment `--revision` and add `--write`.
