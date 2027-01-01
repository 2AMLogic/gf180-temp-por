# Record 20270101-042553-e3ffd9f-postlayout-delta

- **Record ID**: `20270101-042553-e3ffd9f-postlayout-delta`
- **Claim**: none of its own. This is a **derived** record in the sense `sim/README.md` defines: it reduces two existing records' raw per-corner logs, runs no simulation, and substantiates no spec row by itself. It is the schematic-vs-extracted delta summary `sim/README.md` asks a post-layout extracted re-run to carry against the schematic-level record it supersedes. The claims stay with the source records: `20261231-112146-6a5e7f9` (schematic) and `20270101-042553-e3ffd9f` (extracted).
- **Netlist provenance**: derived — no netlist of its own. Compares `20261231-112146-6a5e7f9` (schematic, `design/netlist/...`) against `20270101-042553-e3ffd9f` (extracted, `layout/postlayout/por_top.spice`). Each source record states its own provenance and, for the extracted one, the caveat `layout/postlayout/AUDIT.md` puts on it.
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
| `chatter_100kvs_us` | ok -> ok | — |
| `chatter_10vs_us` | ok -> ok | — |
| `chatter_1mvs_us` | ok -> ok | — |
| `chatter_1vs_us` | ok -> ok | — |
| `held_excess_100kvs_v` | ok -> ok | — |
| `held_excess_10vs_v` | ok -> ok | — |
| `held_excess_1mvs_v` | ok -> ok | — |
| `held_excess_1vs_v` | ok -> ok | — |
| `held_max_100kvs_mv` | ok -> ok | — |
| `held_max_10vs_mv` | ok -> ok | — |
| `held_max_1mvs_mv` | ok -> ok | — |
| `held_max_1vs_mv` | ok -> ok | — |
| `hold_100kvs_ms` | ok -> ok | — |
| `hold_10vs_ms` | ok -> ok | — |
| `hold_1mvs_ms` | ok -> ok | — |
| `hold_1vs_ms` | ok -> ok | — |
| `resetn_at_1v_100kvs_mv` | ok -> ok | — |
| `resetn_at_1v_10vs_mv` | ok -> ok | — |
| `resetn_at_1v_1mvs_mv` | ok -> ok | — |
| `resetn_at_1v_1vs_mv` | ok -> ok | — |
| `resetn_at_2v_100kvs_mv` | ok -> ok | — |
| `resetn_at_2v_10vs_mv` | ok -> ok | — |
| `resetn_at_2v_1mvs_mv` | ok -> ok | — |
| `resetn_at_2v_1vs_mv` | ok -> ok | — |
| `t_release_100kvs_ms` | ok -> ok | — |
| `t_release_10vs_ms` | ok -> ok | — |
| `t_release_1mvs_ms` | ok -> ok | — |
| `t_release_1vs_ms` | ok -> ok | — |
| `vddrel_100kvs_v` | ok -> ok | — |
| `vddrel_10vs_v` | ok -> ok | — |
| `vddrel_1mvs_v` | ok -> ok | — |
| `vddrel_1vs_v` | ok -> ok | — |

- **Regressions (`ok -> MISS`): 0** — none. Every check the schematic-level record passed, the extracted one passes too.
- Misses the schematic record already carried (`MISS -> MISS`): 0.
- Improvements (`MISS -> ok`): 0.

## 3. Per-measurement delta

| measurement | schematic min…max | extracted min…max | worst per-corner Δ | at |
|---|---|---|---|---|
| `biasok_at_rel_1mvs_v` | 2.96998…3.63 | 2.96998…3.63 | -1e-06 (-3.03e-05 %) | `fs_125c_3.30v` |
| `chatter_100kvs_us` | 0…0 | 0…0 | +0 | `tt_27c_3.63v` |
| `chatter_10vs_us` | 0…0 | 0…0 | +0 | `tt_27c_3.63v` |
| `chatter_1mvs_us` | 0…0 | 0…0 | +0 | `tt_27c_3.63v` |
| `chatter_1vs_us` | 0…0 | 0…0 | +0 | `tt_27c_3.63v` |
| `edge_step_100kvs_ns` | 15.6948…49.5543 | 8.40189…108.742 | +59.1874 (+119 %) | `res_ss_-40c_3.63v` |
| `edge_step_10vs_ns` | 12.5107…24.3093 | 23.5849…47.1372 | +24.827 (+124 %) | `fs_-40c_2.97v` |
| `edge_step_1mvs_ns` | 16.046…50.4647 | 12.887…108.734 | +58.2688 (+115 %) | `res_ss_-40c_3.63v` |
| `edge_step_1vs_ns` | 12.1762…21.7472 | 22.5795…42.1039 | +22.132 (+120 %) | `fs_-40c_3.63v` |
| `held_excess_100kvs_v` | -0…4.167769e-18 | -0…5.863506e-18 | +5.86351e-18 | `bjt_ff_125c_3.63v` |
| `held_excess_10vs_v` | -0…1.600677e-18 | -0…7.035160e-18 | +7.03516e-18 | `res_ff_125c_3.63v` |
| `held_excess_1mvs_v` | -0…1.059692e-17 | -0…4.605401e-18 | -8.3921e-18 (-100 %) | `res_ff_125c_3.63v` |
| `held_excess_1vs_v` | -0…5.139275e-18 | -0…1.435923e-17 | +1.01174e-17 (+239 %) | `res_ss_125c_3.63v` |
| `held_max_100kvs_mv` | 1.91035…9.18902 | 6.82212…27.3074 | +21.3025 (+387 %) | `ff_-40c_3.63v` |
| `held_max_10vs_mv` | 1.53733…5.8288 | 3.99784…11.2304 | +7.7759 (+271 %) | `ff_-40c_3.63v` |
| `held_max_1mvs_mv` | 2.04502…9.18711 | 6.51951…26.7488 | +20.5543 (+360 %) | `ff_-40c_3.63v` |
| `held_max_1vs_mv` | 1.35096…22.9546 | 3.7492…23.6934 | +6.59557 (+206 %) | `ff_27c_3.63v` |
| `hold_100kvs_ms` | 4.70463…16.1851 | 4.89224…16.7646 | +0.720166 (+5.52 %) | `ss_-40c_2.97v` |
| `hold_10vs_ms` | 4.1573…11.7776 | 4.319…12.1811 | +0.4035 (+3.43 %) | `ss_-40c_3.63v` |
| `hold_1mvs_ms` | 4.70854…16.1121 | 4.90836…16.7587 | +0.838913 (+5.74 %) | `ss_-40c_3.30v` |
| `hold_1vs_ms` | 4.099…11.17 | 4.26…11.543 | +0.373 (+3.34 %) | `ss_-40c_3.63v` |
| `resetn_at_1v_100kvs_mv` | 0.00209087…0.00569634 | 0.00380509…0.00932031 | +0.00399137 (+74.9 %) | `ss_-40c_3.63v` |
| `resetn_at_1v_10vs_mv` | 8.575817e-07…4.819709e-06 | 1.987572e-06…7.618977e-06 | +3.77738e-06 (+98.3 %) | `ff_125c_3.63v` |
| `resetn_at_1v_1mvs_mv` | 0.0216356…2.26842 | 0.0435118…2.31089 | +2.25168 (+3.8e+03 %) | `ss_27c_3.63v` |
| `resetn_at_1v_1vs_mv` | 6.634708e-07…4.316500e-06 | 1.600955e-06…7.134544e-06 | +3.58267e-06 (+101 %) | `ff_125c_3.63v` |
| `resetn_at_2v_100kvs_mv` | 7.608359e-04…0.00168276 | 0.0027425…0.00380505 | +0.00218056 (+160 %) | `ff_125c_3.63v` |
| `resetn_at_2v_10vs_mv` | 5.286142e-07…2.004860e-06 | 2.574218e-06…6.699573e-06 | +4.69471e-06 (+234 %) | `ff_125c_3.63v` |
| `resetn_at_2v_1mvs_mv` | 0.00760832…0.0168353 | 0.0274208…0.0380684 | +0.0217915 (+160 %) | `ff_125c_3.63v` |
| `resetn_at_2v_1vs_mv` | 4.583870e-07…1.882471e-06 | 2.312756e-06…6.381363e-06 | +4.49889e-06 (+239 %) | `ff_125c_3.63v` |
| `switch_rail_100kvs_v` | 2.97…3.63 | 2.97…3.63 | +0 (+0 %) | `tt_27c_3.63v` |
| `switch_rail_10vs_v` | 2.62611…2.71358 | 2.62431…2.71632 | -0.003654 (-0.139 %) | `ff_125c_3.63v` |
| `switch_rail_1mvs_v` | 2.97…3.63 | 2.97…3.63 | +0 (+0 %) | `tt_27c_3.63v` |
| `switch_rail_1vs_v` | 2.57249…2.61842 | 2.56875…2.61516 | -0.005169 (-0.198 %) | `res_ff_125c_3.63v` |
| `t_release_100kvs_ms` | 4.74027…16.3751 | 4.92811…23.8889 | +9.17452 (+62.4 %) | `res_ss_-40c_3.63v` |
| `t_release_10vs_ms` | 262.612…271.358 | 262.432…271.633 | -0.3642 (-0.137 %) | `res_ff_125c_2.97v` |
| `t_release_1mvs_ms` | 4.74772…27.3926 | 4.95828…22.5361 | -11.8897 (-50.5 %) | `sf_-40c_2.97v` |
| `t_release_1vs_ms` | 2572.49…2618.42 | 2568.75…2615.16 | -5.169 (-0.198 %) | `res_ff_125c_3.63v` |
| `vddrel_100kvs_v` | 2.97…3.63 | 2.97…3.63 | +0 (+0 %) | `tt_27c_3.63v` |
| `vddrel_10vs_v` | 2.62612…2.71358 | 2.62432…2.71633 | -0.003642 (-0.137 %) | `res_ff_125c_2.97v` |
| `vddrel_1mvs_v` | 2.97…3.63 | 2.97…3.63 | +0 (+0 %) | `tt_27c_3.63v` |
| `vddrel_1vs_v` | 2.57249…2.61842 | 2.56875…2.61516 | -0.005169 (-0.198 %) | `res_ff_125c_3.63v` |
| `vref_at_rel_1mvs_v` | 1.18759…1.21024 | 1.18587…1.20852 | -0.002325 (-0.193 %) | `res_ff_125c_2.97v` |

- **Links**:
  - Schematic-level source record: `sim/por-top-ramp-rate/records/20261231-112146-6a5e7f9.md` (raw logs `manifests/artifacts/por-top-ramp-rate-20261231-112146-6a5e7f9.manifest.json`, fetched from the artifact store it names)
  - Extracted source record: `sim/por-top-ramp-rate/records/20270101-042553-e3ffd9f.md` (raw logs `manifests/artifacts/por-top-ramp-rate-20270101-042553-e3ffd9f.manifest.json`, fetched from the artifact store it names)
  - Extracted netlist: `layout/postlayout/por_top.spice`
  - Testbench manifest (the checks re-evaluated above): `sim/por-top-ramp-rate/testbench/tb.json`
- **Timestamp / author**: 2027-01-01T05:10:32+00:00, agent-builder
- **Supersedes**: (none — a derived record supersedes nothing; it cites the two records it reduces)

---

Written by `sim/postlayout_delta.py`. Reproduce with:

```bash
python3 sim/postlayout_delta.py por-top-ramp-rate 20270101-042553-e3ffd9f --against 20261231-112146-6a5e7f9 --write
```

Append-only: never edit or delete this file — re-deriving it against a
different pair of records mints a new derived record (see `sim/README.md`).
