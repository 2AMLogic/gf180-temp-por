# Record 20261207-232741-d7e4a8b-postlayout-delta

- **Record ID**: `20261207-232741-d7e4a8b-postlayout-delta`
- **Claim**: none of its own. This is a **derived** record in the sense `sim/README.md` defines: it reduces two existing records' raw per-corner logs, runs no simulation, and substantiates no spec row by itself. It is the schematic-vs-extracted delta summary `sim/README.md` asks a post-layout extracted re-run to carry against the schematic-level record it supersedes. The claims stay with the source records: `20260802-122414-3c3e728` (schematic) and `20261207-232741-d7e4a8b` (extracted).
- **Netlist provenance**: derived — no netlist of its own. Compares `20260802-122414-3c3e728` (schematic, `design/netlist/...`) against `20261207-232741-d7e4a8b` (extracted, `layout/postlayout/temp_por_top.spice`). Each source record states its own provenance and, for the extracted one, the caveat `layout/postlayout/AUDIT.md` puts on it.
- **Corner matrix run**: none run here. 42 corner-ids are present in both records and are the ones compared below; 39 only in `20260802-122414-3c3e728` (`bjt_ff_-40c_2.97v`, `bjt_ff_-40c_3.30v`, `bjt_ff_-40c_3.63v`, `bjt_ff_27c_3.30v`, `bjt_ff_27c_3.63v`, `bjt_ss_-40c_2.97v`, `bjt_ss_-40c_3.30v`, `bjt_ss_-40c_3.63v`, …), 0 only in `20261207-232741-d7e4a8b` ().
- **Statistical convention**: N/A (a difference of two deterministic corner-matrix records, not a distribution claim).

## 1. Parasitic loading on the high-impedance nodes

`layout/postlayout.py` models each net's drawn interconnect as one
resistive star -- the net is the hub, each device terminal on it a
`<net>__t<k>` node, the net's lumped series R split across the arms
joining them and its lumped C on the hub -- so the loading a node sees is
its own row here. `coupling C` is capacitance charged between this net and
a *different* net rather than to ground, and is counted on both of them.
Read out of the extracted netlist, not measured:

| net | ΣC (fF) | coupling C (fF) | ΣR (Ω) | share of cell ΣC |
|---|---|---|---|---|
| `PTAT` | 51.11 | 0.197 | 950.3 | 0.7 % |
| `CTAT` | 44.06 | 0.197 | 525.1 | 0.6 % |
| `xtemp__NA` | 77.26 | 0.316 | 2148.0 | 1.1 % |
| `xtemp__NB` | 47.12 | 0.175 | 1998.6 | 0.6 % |
| `xtemp__NC` | 106.24 | 0.507 | 223.4 | 1.5 % |
| `xtemp__PG` | 68.12 | 0.097 | 4908.5 | 0.9 % |
| `xtemp__NZ` | 34.56 | 0.130 | 107.5 | 0.5 % |
| `xtemp__PB` | 47.12 | 0.058 | 3435.5 | 0.6 % |
| `xtemp__PCAS` | 53.72 | 0.042 | 4368.3 | 0.7 % |
| `xtemp__ND` | 34.73 | 0.075 | 1457.8 | 0.5 % |
| `xtemp__NR` | 35.36 | 0.075 | 1632.2 | 0.5 % |
| `xtemp__NT` | 85.99 | 0.241 | 5287.3 | 1.2 % |
| `IBIAS` | 241.79 | 0.185 | 11260.7 | 3.3 % |
| `RESETn` | 204.21 | 0.369 | 5978.1 | 2.8 % |
| `VREF` | 127.75 | 0.103 | 9273.7 | 1.7 % |
| `BIAS_OK` | 100.99 | 0.101 | 6205.3 | 1.4 % |
| `xbias__NA` | 87.50 | 0.012 | 8062.2 | 1.2 % |
| `xbias__NB` | 76.36 | 0.012 | 7977.5 | 1.0 % |
| `xbias__PG` | 78.40 | 0.291 | 5152.6 | 1.1 % |
| `xbias__PB` | 79.41 | 0.000 | 5455.5 | 1.1 % |
| `xbias__NKG` | 58.03 | 0.000 | 4861.2 | 0.8 % |
| `xbias__N1` | 60.03 | 0.000 | 5116.1 | 0.8 % |
| `xbias__N2` | 85.02 | 0.012 | 8081.2 | 1.2 % |
| `xbias__NBTOP` | 78.57 | 0.012 | 7972.5 | 1.1 % |

Ten most heavily loaded nets in the same netlist, for scale:

| net | ΣC (fF) | coupling C (fF) | ΣR (Ω) |
|---|---|---|---|
| `VSS` | 2215.16 | 8.631 | 3695.3 |
| `VDD` | 779.13 | 2.223 | 12598.2 |
| `IBIAS` | 241.79 | 0.185 | 11260.7 |
| `RESETn` | 204.21 | 0.369 | 5978.1 |
| `VREF` | 127.75 | 0.103 | 9273.7 |
| `xtemp__NC` | 106.24 | 0.507 | 223.4 |
| `BIAS_OK` | 100.99 | 0.101 | 6205.3 |
| `xpor__TIM` | 98.24 | 7.689 | 4033.0 |
| `POR_RAW` | 90.51 | 0.080 | 5373.3 |
| `xbias__NA` | 87.50 | 0.012 | 8062.2 |

Cell total: 7308.6 fF of interconnect capacitance over 136 nets.

## 2. Verdict transitions

Each checked measurement's `tb.json` limits evaluated against both records'
points, by the harness's own `report.evaluate_checks`:

| measurement | transition | worst extracted violation |
|---|---|---|
| `vdd_at_praw_b1_v` | MISS -> MISS | `vdd_at_praw_b1_v` max=2.73, got 3.21202 at `res_ff_125c_3.63v` (20 point(s)) |
| `vdd_at_praw_b3_v` | MISS -> MISS | `vdd_at_praw_b3_v` max=2.73, got 3.22068 at `ss_125c_3.63v` (13 point(s)) |
| `vdd_at_praw_b6_v` | MISS -> ok | — |

- **Regressions (`ok -> MISS`): 0** — none. Every check the schematic-level record passed, the extracted one passes too.
- Misses the schematic record already carried (`MISS -> MISS`): 2 — `vdd_at_praw_b1_v`, `vdd_at_praw_b3_v`.
- Improvements (`MISS -> ok`): 1 — `vdd_at_praw_b6_v`.

## 3. Per-measurement delta

| measurement | schematic min…max | extracted min…max | worst per-corner Δ | at |
|---|---|---|---|---|
| `t_praw_b1_us` | 20.84…627.02 | 47.68…629.01 | +561.11 (+1.06e+03 %) | `res_ss_27c_2.97v` |
| `t_praw_b3_us` | 56.34…315.83 | 155.63…504.04 | +401.73 (+393 %) | `ff_125c_3.63v` |
| `t_praw_b6_us` | 158.79…1461.13 | 830.68…1469.65 | +12.34 (+1.37 %) | `ss_27c_2.97v` |
| `vdd_at_praw_b1_v` | 1.8752…3.44728 | 2.19472…3.21202 | -1.04044 (-30.8 %) | `res_ss_125c_3.63v` |
| `vdd_at_praw_b3_v` | 2.34782…3.48184 | 2.26998…3.22068 | -1.05654 (-31.4 %) | `ff_125c_3.63v` |
| `vdd_at_praw_b6_v` | 2.34908…3.49079 | 2.3416…2.42452 | -0.008103 (-0.341 %) | `ss_27c_2.97v` |
| `vref_at_praw_b1_v` | 0.369319…1.20068 | 0.372762…1.39904 | +0.719825 (+112 %) | `res_ss_27c_2.97v` |
| `vref_at_praw_b3_v` | 1.01744…1.16223 | 1.08539…1.16731 | -0.009555 (-0.847 %) | `fs_27c_2.97v` |
| `vref_at_praw_b6_v` | 1.15097…1.19373 | 1.16148…1.19604 | +0.002325 (+0.196 %) | `ff_125c_2.97v` |

- **Links**:
  - Schematic-level source record: `sim/por-brownout-spurious/records/20260802-122414-3c3e728.md` (raw logs `sim/por-brownout-spurious/corners/20260802-122414-3c3e728/`)
  - Extracted source record: `sim/por-brownout-spurious/records/20261207-232741-d7e4a8b.md` (raw logs `manifests/artifacts/por-brownout-spurious-20261207-232741-d7e4a8b.manifest.json`, fetched from the artifact store it names)
  - Extracted netlist: `layout/postlayout/temp_por_top.spice`
  - Testbench manifest (the checks re-evaluated above): `sim/por-brownout-spurious/testbench/tb.json`
- **Timestamp / author**: 2026-12-07T23:40:00+00:00, agent-builder
- **Supersedes**: (none — a derived record supersedes nothing; it cites the two records it reduces)

---

Written by `sim/postlayout_delta.py`. Reproduce with:

```bash
python3 sim/postlayout_delta.py por-brownout-spurious 20261207-232741-d7e4a8b --against 20260802-122414-3c3e728 --high-z PTAT,CTAT,xtemp__NA,xtemp__NB,xtemp__NC,xtemp__PG,xtemp__NZ,xtemp__PB,xtemp__PCAS,xtemp__ND,xtemp__NR,xtemp__NT,IBIAS,RESETn,VREF,BIAS_OK,xbias__NA,xbias__NB,xbias__PG,xbias__PB,xbias__NKG,xbias__N1,xbias__N2,xbias__NBTOP --write
```

Append-only: never edit or delete this file — re-deriving it against a
different pair of records mints a new derived record (see `sim/README.md`).
