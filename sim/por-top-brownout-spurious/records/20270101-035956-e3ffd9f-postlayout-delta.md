# Record 20270101-035956-e3ffd9f-postlayout-delta

- **Record ID**: `20270101-035956-e3ffd9f-postlayout-delta`
- **Claim**: none of its own. This is a **derived** record in the sense `sim/README.md` defines: it reduces two existing records' raw per-corner logs, runs no simulation, and substantiates no spec row by itself. It is the schematic-vs-extracted delta summary `sim/README.md` asks a post-layout extracted re-run to carry against the schematic-level record it supersedes. The claims stay with the source records: `20261231-124245-2b7ab6c` (schematic) and `20270101-035956-e3ffd9f` (extracted).
- **Netlist provenance**: derived — no netlist of its own. Compares `20261231-124245-2b7ab6c` (schematic, `design/netlist/...`) against `20270101-035956-e3ffd9f` (extracted, `layout/postlayout/por_top.spice`). Each source record states its own provenance and, for the extracted one, the caveat `layout/postlayout/AUDIT.md` puts on it.
- **Corner matrix run**: none run here. 42 corner-ids are present in both records and are the ones compared below; 34 only in `20261231-124245-2b7ab6c` (`bjt_ff_-40c_2.97v`, `bjt_ff_-40c_3.30v`, `bjt_ff_-40c_3.63v`, `bjt_ff_27c_3.30v`, `bjt_ff_27c_3.63v`, `bjt_ss_-40c_2.97v`, `bjt_ss_-40c_3.30v`, `bjt_ss_-40c_3.63v`, …), 0 only in `20270101-035956-e3ffd9f` ().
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
| `vdd_at_praw_b1_v` | MISS -> MISS | `vdd_at_praw_b1_v` max=2.73, got 3.22577 at `res_ff_125c_3.63v` (19 point(s)) |
| `vdd_at_praw_b3_v` | MISS -> MISS | `vdd_at_praw_b3_v` max=2.73, got 3.24662 at `ss_125c_3.63v` (19 point(s)) |
| `vdd_at_praw_b6_v` | MISS -> ok | — |

- **Regressions (`ok -> MISS`): 0** — none. Every check the schematic-level record passed, the extracted one passes too.
- Misses the schematic record already carried (`MISS -> MISS`): 2 — `vdd_at_praw_b1_v`, `vdd_at_praw_b3_v`.
- Improvements (`MISS -> ok`): 1 — `vdd_at_praw_b6_v`.

## 3. Per-measurement delta

| measurement | schematic min…max | extracted min…max | worst per-corner Δ | at |
|---|---|---|---|---|
| `t_praw_b1_us` | 20.83…627.06 | 46.11…626.42 | +559.12 (+1.05e+03 %) | `res_ss_27c_2.97v` |
| `t_praw_b3_us` | 56.41…313.36 | 145.77…425.54 | +287.66 (+254 %) | `res_ff_125c_3.30v` |
| `t_praw_b6_us` | 216.95…1456.47 | 838.32…1468.43 | +14.64 (+1.78 %) | `res_ff_125c_2.97v` |
| `vdd_at_praw_b1_v` | 1.87941…3.44737 | 2.17748…3.22577 | -1.04354 (-30.9 %) | `res_ss_125c_3.63v` |
| `vdd_at_praw_b3_v` | 2.35269…3.48164 | 2.32125…3.24662 | -0.661619 (-21.8 %) | `res_ff_125c_3.30v` |
| `vdd_at_praw_b6_v` | 2.35317…3.43981 | 2.34267…2.4195 | -0.010657 (-0.441 %) | `res_ff_125c_3.63v` |
| `vref_at_praw_b1_v` | 0.369146…1.20125 | 0.362997…1.38613 | +0.706602 (+110 %) | `res_ss_27c_2.97v` |
| `vref_at_praw_b3_v` | 1.06748…1.16222 | 1.0835…1.16253 | -0.011748 (-1.03 %) | `fs_125c_2.97v` |
| `vref_at_praw_b6_v` | 1.15587…1.19373 | 1.15861…1.19128 | -0.00247 (-0.208 %) | `res_ff_125c_3.63v` |

- **Links**:
  - Schematic-level source record: `sim/por-top-brownout-spurious/records/20261231-124245-2b7ab6c.md` (raw logs `manifests/artifacts/por-top-brownout-spurious-20261231-043722-179120c.manifest.json`, fetched from the artifact store it names)
  - Extracted source record: `sim/por-top-brownout-spurious/records/20270101-035956-e3ffd9f.md` (raw logs `manifests/artifacts/por-top-brownout-spurious-20270101-035956-e3ffd9f.manifest.json`, fetched from the artifact store it names)
  - Extracted netlist: `layout/postlayout/por_top.spice`
  - Testbench manifest (the checks re-evaluated above): `sim/por-top-brownout-spurious/testbench/tb.json`
- **Timestamp / author**: 2027-01-01T04:38:20+00:00, agent-builder
- **Supersedes**: (none — a derived record supersedes nothing; it cites the two records it reduces)

---

Written by `sim/postlayout_delta.py`. Reproduce with:

```bash
python3 sim/postlayout_delta.py por-top-brownout-spurious 20270101-035956-e3ffd9f --against 20261231-124245-2b7ab6c --write
```

Append-only: never edit or delete this file — re-deriving it against a
different pair of records mints a new derived record (see `sim/README.md`).
