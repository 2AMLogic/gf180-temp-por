# Record 20270101-040928-e3ffd9f-postlayout-delta

- **Record ID**: `20270101-040928-e3ffd9f-postlayout-delta`
- **Claim**: none of its own. This is a **derived** record in the sense `sim/README.md` defines: it reduces two existing records' raw per-corner logs, runs no simulation, and substantiates no spec row by itself. It is the schematic-vs-extracted delta summary `sim/README.md` asks a post-layout extracted re-run to carry against the schematic-level record it supersedes. The claims stay with the source records: `20261231-112146-6a5e7f9` (schematic) and `20270101-040928-e3ffd9f` (extracted).
- **Netlist provenance**: derived — no netlist of its own. Compares `20261231-112146-6a5e7f9` (schematic, `design/netlist/...`) against `20270101-040928-e3ffd9f` (extracted, `layout/postlayout/por_top.spice`). Each source record states its own provenance and, for the extracted one, the caveat `layout/postlayout/AUDIT.md` puts on it.
- **Corner matrix run**: none run here. 81 corner-ids are present in both records and are the ones compared below.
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

Each checked measurement's `tb.json` limits evaluated against both records'
points, by the harness's own `report.evaluate_checks`:

| measurement | transition | worst extracted violation |
|---|---|---|
| `bias_ok_ratio_min_in_dip` | ok -> ok | — |
| `hold_recovery_ms` | ok -> ok | — |
| `resetn_pre_dip_v` | ok -> ok | — |
| `resetn_ratio_min_in_dip` | ok -> ok | — |
| `resetn_ratio_min_overall` | ok -> ok | — |
| `vdd_dip_v` | ok -> ok | — |

- **Regressions (`ok -> MISS`): 0** — none. Every check the schematic-level record passed, the extracted one passes too.
- Misses the schematic record already carried (`MISS -> MISS`): 0.
- Improvements (`MISS -> ok`): 0.

## 3. Per-measurement delta

| measurement | schematic min…max | extracted min…max | worst per-corner Δ | at |
|---|---|---|---|---|
| `bias_ok_ratio_min_in_dip` | -2.769980e-05…-3.730897e-08 | -6.792411e-06…-5.182861e-08 | +2.15143e-05 (-99.6 %) | `tt_125c_3.30v` |
| `hold_recovery_ms` | 4.69902…16.1412 | 4.88745…16.6654 | +0.52424 (+3.25 %) | `ss_-40c_3.63v` |
| `por_raw_ratio_min_in_dip` | -0.00578104…-3.946574e-04 | -3.639223e-04…-3.285513e-06 | +0.00545911 (-94.4 %) | `sf_27c_2.97v` |
| `resetn_floor_in_dip_mv` | 6.419033e-07…4.260883e-06 | 1.558193e-06…7.079938e-06 | +3.56025e-06 (+101 %) | `ff_125c_2.97v` |
| `resetn_pre_dip_v` | 2.96999…3.63 | 2.96999…3.63 | -1e-06 (-2.75e-05 %) | `ff_125c_3.63v` |
| `resetn_ratio_min_in_dip` | -8.866576e-07…-4.946932e-07 | -1.085932e-06…-4.622732e-07 | -4.61576e-07 (+88.8 %) | `res_ff_125c_3.63v` |
| `resetn_ratio_min_overall` | -8.866576e-07…-4.946932e-07 | -1.085932e-06…-4.622732e-07 | -4.61576e-07 (+88.8 %) | `res_ff_125c_3.63v` |
| `vdd_dip_v` | 1…1 | 1…1 | +0 (+0 %) | `tt_27c_3.63v` |

- **Links**:
  - Schematic-level source record: `sim/por-top-brownout-slew/records/20261231-112146-6a5e7f9.md` (raw logs `manifests/artifacts/por-top-brownout-slew-20261231-112146-6a5e7f9.manifest.json`, fetched from the artifact store it names)
  - Extracted source record: `sim/por-top-brownout-slew/records/20270101-040928-e3ffd9f.md` (raw logs `manifests/artifacts/por-top-brownout-slew-20270101-040928-e3ffd9f.manifest.json`, fetched from the artifact store it names)
  - Extracted netlist: `layout/postlayout/por_top.spice`
  - Testbench manifest (the checks re-evaluated above): `sim/por-top-brownout-slew/testbench/tb.json`
- **Timestamp / author**: 2027-01-01T04:39:26+00:00, agent-builder
- **Supersedes**: (none — a derived record supersedes nothing; it cites the two records it reduces)

---

Written by `sim/postlayout_delta.py`. Reproduce with:

```bash
python3 sim/postlayout_delta.py por-top-brownout-slew 20270101-040928-e3ffd9f --against 20261231-112146-6a5e7f9 --write
```

Append-only: never edit or delete this file — re-deriving it against a
different pair of records mints a new derived record (see `sim/README.md`).
