# `por_top`: post-layout comparison

Output of `python3 sim/por_top_postlayout_compare.py` (#836); the summary is in
[`por_top`](por_top.md#post-layout-results). "Lost" counts points that pass on
the schematic and miss on the extracted netlist. "Existing miss" counts points
that miss on both. "No reading" counts verified points without the measurement,
on each side.

The three extracted records ending `-e3ffd9f` (ramp rate, slew and spurious)
carry the harness's stamp "taken against a dirty working tree ... not citable
as a clean-tree result". They were re-submitted while records from the first
submissions were still uncommitted. The testbenches, extracted netlist and
layout they ran are unchanged between commit `e3ffd9ff` and the commit that
adds this file. No clean-tree re-run has been made.

| Bench | Schematic record | Extracted record | open_pdks | Unverified, schematic | Unverified, extracted |
|---|---|---|---|---:|---:|
| `por-top-vth` | `20261231-042601-8f229ee` | `20270101-032942-e6314ac` | `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` | 0 | 0 |
| `por-top-ramp-rate` | `20261231-112146-6a5e7f9` | `20270101-042553-e3ffd9f` | `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` | 0 | 0 |
| `por-top-brownout-slew` | `20261231-112146-6a5e7f9` | `20270101-040928-e3ffd9f` | `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` | 0 | 0 |
| `por-top-release` | `20261231-112146-6a5e7f9` | `20270101-032942-e6314ac` | `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` | 0 | 0 |
| `por-top-brownout` | `20261231-124224-2b7ab6c` | `20270101-032942-e6314ac` | `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` | 1 | 0 |
| `por-top-brownout-spurious` | `20261231-124245-2b7ab6c` | `20270101-035956-e3ffd9f` | `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` | 5 | 0 |
| `por-top-glitch` | `20261231-043723-179120c` | `20270101-032942-e6314ac` | `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` | 0 | 0 |

| Bench | Check | Limit | Schematic | Extracted | Lost | Existing miss | Gained | Not comparable | No reading (sch./ext.) |
|---|---|---|---|---|---:|---:|---:|---:|---:|
| `por-top-vth` | `vpor_rise_v` | 2.47 to 2.73 V | 81/81: 2.58384 to 2.63001 | 81/81: 2.58159 to 2.62947 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-vth` | `vpor_fall_v` | 2.22 to 2.63 V | 81/81: 2.40723 to 2.45257 | 81/81: 2.40124 to 2.44622 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-vth` | `v_hys_mv` | 100 to 250 mV | 81/81: 163.294 to 204.589 | 81/81: 166.548 to 211.43 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-vth` | `rise_chatter_guard_ms` | ≥ 16 ms | 81/81: 21.746 to 27.5671 | 81/81: 21.7215 to 27.548 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-vth` | `fall_chatter_guard_ms` | ≥ 16 ms | 81/81: 31.1961 to 47.8843 | 81/81: 31.2391 to 47.9266 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-vth` | `v_hys_rate_guard_delta_mv` | -70 to 70 mV | 81/81: 12.053 to 30.366 | 81/81: 13.537 to 33.366 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-vth` | `vpor_rise_guard_v` | 2.47 to 2.73 V | 81/81: 2.57545 to 2.62126 | 81/81: 2.57249 to 2.61895 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-vth` | `vpor_fall_guard_v` | 2.22 to 2.63 V | 81/81: 2.41778 to 2.46122 | 81/81: 2.41265 to 2.45601 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-vth` | `vref_settle_early_v` | 1 to 1.35 V | 81/81: 1.18759 to 1.21024 | 81/81: 1.18587 to 1.20852 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-vth` | `vref_settle_late_v` | 1 to 1.35 V | 81/81: 1.18759 to 1.21024 | 81/81: 1.18587 to 1.20852 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-vth` | `vref_settle_drift_mv` | -2 to 2 mV | 81/81: -0.001 to 0.002 | 81/81: 0 to 0.002 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-vth` | `por_raw_hi_droop_mv` | ≤ 50 mV | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `vddrel_1vs_v` | 2.47 to 3.7 V | 81/81: 2.57249 to 2.61842 | 81/81: 2.56875 to 2.61516 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `vddrel_10vs_v` | 2.47 to 3.7 V | 81/81: 2.62612 to 2.71358 | 81/81: 2.62432 to 2.71633 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `vddrel_100kvs_v` | 2.47 to 3.7 V | 81/81: 2.97 to 3.63 | 81/81: 2.97 to 3.63 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `vddrel_1mvs_v` | 2.47 to 3.7 V | 81/81: 2.97 to 3.63 | 81/81: 2.97 to 3.63 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `chatter_1vs_us` | -0.001 to 0.001 µs | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `chatter_10vs_us` | -0.001 to 0.001 µs | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `chatter_100kvs_us` | -0.001 to 0.001 µs | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `chatter_1mvs_us` | -0.001 to 0.001 µs | 81/81: 0 to 0 | 81/81: 0 to 0 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `resetn_at_1v_1vs_mv` | ≤ 300 mV | 81/81: 6.63471e-07 to 4.3165e-06 | 81/81: 1.60096e-06 to 7.13454e-06 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `resetn_at_2v_1vs_mv` | ≤ 300 mV | 81/81: 4.58387e-07 to 1.88247e-06 | 81/81: 2.31276e-06 to 6.38136e-06 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `resetn_at_1v_10vs_mv` | ≤ 300 mV | 81/81: 8.57582e-07 to 4.81971e-06 | 81/81: 1.98757e-06 to 7.61898e-06 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `resetn_at_2v_10vs_mv` | ≤ 300 mV | 81/81: 5.28614e-07 to 2.00486e-06 | 81/81: 2.57422e-06 to 6.69957e-06 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `resetn_at_1v_100kvs_mv` | ≤ 300 mV | 81/81: 0.00209087 to 0.00569634 | 81/81: 0.00380509 to 0.00932031 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `resetn_at_2v_100kvs_mv` | ≤ 300 mV | 81/81: 0.000760836 to 0.00168276 | 81/81: 0.0027425 to 0.00380505 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `resetn_at_1v_1mvs_mv` | ≤ 300 mV | 81/81: 0.0216356 to 2.26842 | 81/81: 0.0435118 to 2.31089 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `resetn_at_2v_1mvs_mv` | ≤ 300 mV | 81/81: 0.00760832 to 0.0168353 | 81/81: 0.0274208 to 0.0380684 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `t_release_1vs_ms` | 1 to 3600 ms | 81/81: 2572.49 to 2618.42 | 81/81: 2568.75 to 2615.16 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `t_release_10vs_ms` | 1 to 3600 ms | 81/81: 262.612 to 271.358 | 81/81: 262.432 to 271.633 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `t_release_100kvs_ms` | 1 to 3600 ms | 81/81: 4.74027 to 16.3751 | 81/81: 4.92811 to 23.8889 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `t_release_1mvs_ms` | 1 to 3600 ms | 81/81: 4.74772 to 27.3926 | 81/81: 4.95828 to 22.5361 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `hold_1vs_ms` | ≥ 1 ms | 81/81: 4.099 to 11.17 | 81/81: 4.26 to 11.543 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `hold_10vs_ms` | ≥ 1 ms | 81/81: 4.1573 to 11.7776 | 81/81: 4.319 to 12.1811 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `hold_100kvs_ms` | ≥ 1 ms | 81/81: 4.70463 to 16.1851 | 81/81: 4.89224 to 16.7646 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `hold_1mvs_ms` | ≥ 1 ms | 81/81: 4.70854 to 16.1121 | 81/81: 4.90836 to 16.7587 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `held_max_1vs_mv` | ≤ 300 mV | 81/81: 1.35096 to 22.9546 | 81/81: 3.7492 to 23.6934 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `held_excess_1vs_v` | ≤ 1e-08 V | 81/81: -0 to 5.13928e-18 | 81/81: -0 to 1.43592e-17 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `held_max_10vs_mv` | ≤ 300 mV | 81/81: 1.53733 to 5.8288 | 81/81: 3.99784 to 11.2304 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `held_excess_10vs_v` | ≤ 1e-08 V | 81/81: -0 to 1.60068e-18 | 81/81: -0 to 7.03516e-18 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `held_max_100kvs_mv` | ≤ 300 mV | 81/81: 1.91035 to 9.18902 | 81/81: 6.82212 to 27.3074 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `held_excess_100kvs_v` | ≤ 1e-08 V | 81/81: -0 to 4.16777e-18 | 81/81: -0 to 5.86351e-18 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `held_max_1mvs_mv` | ≤ 300 mV | 81/81: 2.04502 to 9.18711 | 81/81: 6.51951 to 26.7488 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-ramp-rate` | `held_excess_1mvs_v` | ≤ 1e-08 V | 81/81: -0 to 1.05969e-17 | 81/81: -0 to 4.6054e-18 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-brownout-slew` | `resetn_pre_dip_v` | ≥ 2.8 V | 81/81: 2.96999 to 3.63 | 81/81: 2.96999 to 3.63 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-brownout-slew` | `vdd_dip_v` | ≤ 1.05 V | 81/81: 1 to 1 | 81/81: 1 to 1 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-brownout-slew` | `bias_ok_ratio_min_in_dip` | ≤ 0.5 | 81/81: -2.76998e-05 to -3.7309e-08 | 81/81: -6.79241e-06 to -5.18286e-08 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-brownout-slew` | `resetn_ratio_min_in_dip` | ≤ 0.1 | 81/81: -8.86658e-07 to -4.94693e-07 | 81/81: -1.08593e-06 to -4.62273e-07 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-brownout-slew` | `resetn_ratio_min_overall` | ≤ 0.15 | 81/81: -8.86658e-07 to -4.94693e-07 | 81/81: -1.08593e-06 to -4.62273e-07 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-brownout-slew` | `hold_recovery_ms` | ≥ 1 ms | 81/81: 4.69902 to 16.1412 | 81/81: 4.88745 to 16.6654 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-release` | `vibias_asserted_v` | ≥ 0.3 V | 81/81: 0.506975 to 0.820909 | 81/81: 0.506621 to 0.8208 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-release` | `resetn_asserted_mv` | ≤ 300 mV | 81/81: 5.01365e-07 to 1.97992e-06 | 81/81: 2.30031e-06 to 9.44345e-06 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-release` | `t_release_ms` | 1 to 29 ms | 81/81: 5.614 to 16.9584 | 81/81: 5.80248 to 17.4842 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-release` | `resetn_released_v` | ≥ 2.8 V | 81/81: 2.96999 to 3.63 | 81/81: 2.96999 to 3.63 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-release` | `vref_asserted_v` | 1.14 to 1.26 V | 81/81: 1.18759 to 1.21024 | 81/81: 1.18587 to 1.20852 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-release` | `iq_por_ua` | < 3 µA | 81/81: 0.656638 to 2.38402 | 81/81: 0.655265 to 2.37439 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-release` | `hold_startup_ms` | ≥ 1 ms | 81/81: 4.69951 to 16.1468 | 81/81: 4.88772 to 16.67 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-brownout` | `resetn_pre_dip_v` | ≥ 2.8 V | 80/81: 2.96999 to 3.63 (1 unverified) | 81/81: 2.96999 to 3.63 | 0 | 0 | 0 | 1 | 0/0 |
| `por-top-brownout` | `vdd_dip_v` | ≤ 1.05 V | 80/81: 1 to 1 (1 unverified) | 81/81: 1 to 1 | 0 | 0 | 0 | 1 | 0/0 |
| `por-top-brownout` | `t_reassert_us` | 0 to 50 µs | 0/81: 52.01 to 61.09 (1 unverified) | 0/81: 51.58 to 52.01 | 0 | 80 | 0 | 1 | 0/0 |
| `por-top-brownout` | `t_pulse_regen_ms` | ≥ 1 ms | 80/81: 4.74187 to 16.2848 (1 unverified) | 81/81: 4.91387 to 17.1858 | 0 | 0 | 0 | 1 | 0/0 |
| `por-top-brownout` | `resetn_floor_in_dip_mv` | ≤ 100 mV | 0/81: 999.96 to 1000 (1 unverified) | 0/81: 999.96 to 1000 | 0 | 80 | 0 | 1 | 0/0 |
| `por-top-brownout` | `release_chatter_us` | -0.01 to 0.01 µs | 80/81: 0 to 0 (1 unverified) | 81/81: 0 to 0 | 0 | 0 | 0 | 1 | 0/0 |
| `por-top-brownout` | `resetn_final_v` | ≥ 2.8 V | 80/81: 2.96999 to 3.63 (1 unverified) | 81/81: 2.96999 to 3.63 | 0 | 0 | 0 | 1 | 0/0 |
| `por-top-brownout-spurious` | `vdd_at_praw_b1_v` | ≤ 2.73 V | 3/81: 2.62067 to 3.44737; 29 no crossing during fall, 0 unmeasured (5 unverified) | 12/81: 2.55055 to 3.22577; 12 no crossing during fall, 39 unmeasured | 3 | 61 | 12 | 5 | 0/39 |
| `por-top-brownout-spurious` | `vdd_at_praw_b3_v` | ≤ 2.73 V | 2/81: 2.35269 to 3.48164; 0 no crossing during fall, 0 unmeasured (5 unverified) | 31/81: 2.32125 to 3.25992; 0 no crossing during fall, 0 unmeasured | 0 | 46 | 28 | 5 | 0/0 |
| `por-top-brownout-spurious` | `vdd_at_praw_b6_v` | ≤ 2.73 V | 61/81: 2.35317 to 3.43981; 0 no crossing during fall, 0 unmeasured (5 unverified) | 71/81: 2.34267 to 3.24852; 0 no crossing during fall, 0 unmeasured | 0 | 6 | 9 | 5 | 0/0 |
| `por-top-brownout-spurious` | `vdd_at_praw_b1_v` | ≤ 2.63 V | 1/81: 2.62067 to 3.44737; 29 no crossing during fall, 0 unmeasured (5 unverified) | 10/81: 2.55055 to 3.22577; 12 no crossing during fall, 39 unmeasured | 1 | 65 | 10 | 5 | 0/39 |
| `por-top-brownout-spurious` | `vdd_at_praw_b3_v` | ≤ 2.63 V | 2/81: 2.35269 to 3.48164; 0 no crossing during fall, 0 unmeasured (5 unverified) | 27/81: 2.32125 to 3.25992; 0 no crossing during fall, 0 unmeasured | 0 | 49 | 25 | 5 | 0/0 |
| `por-top-brownout-spurious` | `vdd_at_praw_b6_v` | ≤ 2.63 V | 61/81: 2.35317 to 3.43981; 0 no crossing during fall, 0 unmeasured (5 unverified) | 71/81: 2.34267 to 3.24852; 0 no crossing during fall, 0 unmeasured | 0 | 6 | 9 | 5 | 0/0 |
| `por-top-glitch` | `resetn_pre_glitch_v` | ≥ 2.8 V | 81/81: 2.96999 to 3.63 | 81/81: 2.96999 to 3.63 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-glitch` | `vdd_glitch_v` | ≤ 1 V | 81/81: 0.2 to 0.2 | 81/81: 0.2 to 0.2 | 0 | 0 | 0 | 0 | 0/0 |
| `por-top-glitch` | `resetn_min_after_glitch_v` | ≥ 2.5 V | 0/81: -5.33528e-06 to 1.57726e-09 | 0/81: -7.28912e-06 to 4.68889e-09 | 0 | 81 | 0 | 0 | 0/0 |
| `por-top-glitch` | `resetn_post_glitch_v` | ≥ 2.8 V | 20/81: 5.46017e-10 to 3.3 | 9/81: -6.1601e-10 to 3.29999 | 11 | 61 | 0 | 0 | 0/0 |

**Not comparable** — `por-top-brownout` `resetn_pre_dip_v`, limit ≥ 2.8 V, 1 point(s). Schematic → extracted:

`ss_-40c_2.97v` unverified → 2.97

**Not comparable** — `por-top-brownout` `vdd_dip_v`, limit ≤ 1.05 V, 1 point(s). Schematic → extracted:

`ss_-40c_2.97v` unverified → 1

**Existing miss** — `por-top-brownout` `t_reassert_us`, limit 0 to 50 µs, 80 point(s). Schematic → extracted:

`bjt_ff_-40c_2.97v` 56.17 → 51.9; `bjt_ff_-40c_3.30v` 53.99 → 51.81; `bjt_ff_-40c_3.63v` 53.44 → 51.74; `bjt_ff_125c_2.97v` 53.85 → 51.8; `bjt_ff_125c_3.30v` 53.22 → 51.72; `bjt_ff_125c_3.63v` 52.92 → 51.66; `bjt_ff_27c_2.97v` 54.87 → 51.87; `bjt_ff_27c_3.30v` 53.58 → 51.78; `bjt_ff_27c_3.63v` 53.16 → 51.72; `bjt_ss_-40c_2.97v` 56.18 → 51.9; `bjt_ss_-40c_3.30v` 53.91 → 51.81; `bjt_ss_-40c_3.63v` 53.26 → 51.74; `bjt_ss_125c_2.97v` 53.81 → 51.8; `bjt_ss_125c_3.30v` 53.18 → 51.72; `bjt_ss_125c_3.63v` 52.86 → 51.66; `bjt_ss_27c_2.97v` 54.9 → 51.87; `bjt_ss_27c_3.30v` 53.53 → 51.78; `bjt_ss_27c_3.63v` 53.06 → 51.72; `ff_-40c_2.97v` 53.24 → 51.85; `ff_-40c_3.30v` 52.72 → 51.76; `ff_-40c_3.63v` 52.55 → 51.7; `ff_125c_2.97v` 52.96 → 51.72; `ff_125c_3.30v` 52.67 → 51.65; `ff_125c_3.63v` 52.01 → 51.6; `ff_27c_2.97v` 53.24 → 51.81; `ff_27c_3.30v` 52.79 → 51.73; `ff_27c_3.63v` 52.59 → 51.67; `fs_-40c_2.97v` 55.31 → 52.01; `fs_-40c_3.30v` 53.47 → 51.9; `fs_-40c_3.63v` 52.95 → 51.82; `fs_125c_2.97v` 53.6 → 51.9; `fs_125c_3.30v` 53.01 → 51.81; `fs_125c_3.63v` 52.72 → 51.73; `fs_27c_2.97v` 54.37 → 51.98; `fs_27c_3.30v` 53.29 → 51.87; `fs_27c_3.63v` 52.85 → 51.79; `res_ff_-40c_2.97v` 55.39 → 51.89; `res_ff_-40c_3.30v` 53.49 → 51.8; `res_ff_-40c_3.63v` 52.96 → 51.73; `res_ff_125c_2.97v` 53.65 → 51.79; `res_ff_125c_3.30v` 53.06 → 51.71; `res_ff_125c_3.63v` 52.77 → 51.65; `res_ff_27c_2.97v` 54.57 → 51.86; `res_ff_27c_3.30v` 53.32 → 51.77; `res_ff_27c_3.63v` 52.91 → 51.71; `res_ss_-40c_2.97v` 56.96 → 51.91; `res_ss_-40c_3.30v` 54.43 → 51.82; `res_ss_-40c_3.63v` 53.76 → 51.75; `res_ss_125c_2.97v` 54.01 → 51.81; `res_ss_125c_3.30v` 53.34 → 51.73; `res_ss_125c_3.63v` 53.01 → 51.67; `res_ss_27c_2.97v` 55.21 → 51.88; `res_ss_27c_3.30v` 53.79 → 51.79; `res_ss_27c_3.63v` 53.32 → 51.72; `sf_-40c_2.97v` 56.29 → 51.8; `sf_-40c_3.30v` 54.4 → 51.72; `sf_-40c_3.63v` 53.66 → 51.67; `sf_125c_2.97v` 54.22 → 51.7; `sf_125c_3.30v` 53.49 → 51.63; `sf_125c_3.63v` 53.15 → 51.58; `sf_27c_2.97v` 55.56 → 51.76; `sf_27c_3.30v` 54.12 → 51.69; `sf_27c_3.63v` 53.54 → 51.64; `ss_-40c_3.30v` 57.66 → 51.86; `ss_-40c_3.63v` 55.1 → 51.78; `ss_125c_2.97v` 55.88 → 51.86; `ss_125c_3.30v` 54.17 → 51.77; `ss_125c_3.63v` 53.53 → 51.7; `ss_27c_2.97v` 61.09 → 51.92; `ss_27c_3.30v` 55.5 → 51.83; `ss_27c_3.63v` 54.16 → 51.76; `tt_-40c_2.97v` 56.18 → 51.9; `tt_-40c_3.30v` 53.93 → 51.81; `tt_-40c_3.63v` 53.34 → 51.74; `tt_125c_2.97v` 53.83 → 51.8; `tt_125c_3.30v` 53.2 → 51.72; `tt_125c_3.63v` 52.88 → 51.66; `tt_27c_2.97v` 54.88 → 51.87; `tt_27c_3.30v` 53.54 → 51.78; `tt_27c_3.63v` 53.1 → 51.72

**Not comparable** — `por-top-brownout` `t_reassert_us`, limit 0 to 50 µs, 1 point(s). Schematic → extracted:

`ss_-40c_2.97v` unverified → 51.96

**Not comparable** — `por-top-brownout` `t_pulse_regen_ms`, limit ≥ 1 ms, 1 point(s). Schematic → extracted:

`ss_-40c_2.97v` unverified → 13.5596

**Existing miss** — `por-top-brownout` `resetn_floor_in_dip_mv`, limit ≤ 100 mV, 80 point(s). Schematic → extracted:

`bjt_ff_-40c_2.97v` 1000 → 1000; `bjt_ff_-40c_3.30v` 1000 → 1000; `bjt_ff_-40c_3.63v` 1000 → 1000; `bjt_ff_125c_2.97v` 999.994 → 999.994; `bjt_ff_125c_3.30v` 999.994 → 999.994; `bjt_ff_125c_3.63v` 999.994 → 999.994; `bjt_ff_27c_2.97v` 1000 → 1000; `bjt_ff_27c_3.30v` 1000 → 1000; `bjt_ff_27c_3.63v` 1000 → 1000; `bjt_ss_-40c_2.97v` 1000 → 1000; `bjt_ss_-40c_3.30v` 1000 → 1000; `bjt_ss_-40c_3.63v` 1000 → 1000; `bjt_ss_125c_2.97v` 999.994 → 999.994; `bjt_ss_125c_3.30v` 999.994 → 999.994; `bjt_ss_125c_3.63v` 999.994 → 999.994; `bjt_ss_27c_2.97v` 1000 → 1000; `bjt_ss_27c_3.30v` 1000 → 1000; `bjt_ss_27c_3.63v` 1000 → 1000; `ff_-40c_2.97v` 1000 → 1000; `ff_-40c_3.30v` 1000 → 1000; `ff_-40c_3.63v` 1000 → 1000; `ff_125c_2.97v` 999.967 → 999.967; `ff_125c_3.30v` 999.967 → 999.967; `ff_125c_3.63v` 999.967 → 999.967; `ff_27c_2.97v` 1000 → 1000; `ff_27c_3.30v` 1000 → 1000; `ff_27c_3.63v` 1000 → 1000; `fs_-40c_2.97v` 1000 → 1000; `fs_-40c_3.30v` 1000 → 1000; `fs_-40c_3.63v` 1000 → 1000; `fs_125c_2.97v` 999.96 → 999.96; `fs_125c_3.30v` 999.96 → 999.96; `fs_125c_3.63v` 999.96 → 999.96; `fs_27c_2.97v` 1000 → 1000; `fs_27c_3.30v` 1000 → 1000; `fs_27c_3.63v` 1000 → 1000; `res_ff_-40c_2.97v` 1000 → 1000; `res_ff_-40c_3.30v` 1000 → 1000; `res_ff_-40c_3.63v` 1000 → 1000; `res_ff_125c_2.97v` 999.994 → 999.994; `res_ff_125c_3.30v` 999.994 → 999.994; `res_ff_125c_3.63v` 999.994 → 999.994; `res_ff_27c_2.97v` 1000 → 1000; `res_ff_27c_3.30v` 1000 → 1000; `res_ff_27c_3.63v` 1000 → 1000; `res_ss_-40c_2.97v` 1000 → 1000; `res_ss_-40c_3.30v` 1000 → 1000; `res_ss_-40c_3.63v` 1000 → 1000; `res_ss_125c_2.97v` 999.994 → 999.994; `res_ss_125c_3.30v` 999.994 → 999.994; `res_ss_125c_3.63v` 999.994 → 999.994; `res_ss_27c_2.97v` 1000 → 1000; `res_ss_27c_3.30v` 1000 → 1000; `res_ss_27c_3.63v` 1000 → 1000; `sf_-40c_2.97v` 1000 → 1000; `sf_-40c_3.30v` 1000 → 1000; `sf_-40c_3.63v` 1000 → 1000; `sf_125c_2.97v` 999.999 → 999.999; `sf_125c_3.30v` 999.999 → 999.999; `sf_125c_3.63v` 999.999 → 999.999; `sf_27c_2.97v` 1000 → 1000; `sf_27c_3.30v` 1000 → 1000; `sf_27c_3.63v` 1000 → 1000; `ss_-40c_3.30v` 1000 → 1000; `ss_-40c_3.63v` 1000 → 1000; `ss_125c_2.97v` 999.999 → 999.999; `ss_125c_3.30v` 999.999 → 999.999; `ss_125c_3.63v` 999.999 → 999.999; `ss_27c_2.97v` 1000 → 1000; `ss_27c_3.30v` 1000 → 1000; `ss_27c_3.63v` 1000 → 1000; `tt_-40c_2.97v` 1000 → 1000; `tt_-40c_3.30v` 1000 → 1000; `tt_-40c_3.63v` 1000 → 1000; `tt_125c_2.97v` 999.994 → 999.994; `tt_125c_3.30v` 999.994 → 999.994; `tt_125c_3.63v` 999.994 → 999.994; `tt_27c_2.97v` 1000 → 1000; `tt_27c_3.30v` 1000 → 1000; `tt_27c_3.63v` 1000 → 1000

**Not comparable** — `por-top-brownout` `resetn_floor_in_dip_mv`, limit ≤ 100 mV, 1 point(s). Schematic → extracted:

`ss_-40c_2.97v` unverified → 1000

**Not comparable** — `por-top-brownout` `release_chatter_us`, limit -0.01 to 0.01 µs, 1 point(s). Schematic → extracted:

`ss_-40c_2.97v` unverified → 0

**Not comparable** — `por-top-brownout` `resetn_final_v`, limit ≥ 2.8 V, 1 point(s). Schematic → extracted:

`ss_-40c_2.97v` unverified → 2.97

**Lost pass** — `por-top-brownout-spurious` `vdd_at_praw_b1_v`, limit ≤ 2.73 V, 3 point(s). Schematic → extracted:

`fs_27c_2.97v` 2.72598 → 2.20685 (crossing after the falling edge); `res_ff_-40c_2.97v` 2.67353 → not measured; `res_ss_27c_2.97v` 2.62067 → 2.72255 (crossing after the falling edge)

**Existing miss** — `por-top-brownout-spurious` `vdd_at_praw_b1_v`, limit ≤ 2.73 V, 61 point(s). Schematic → extracted:

`bjt_ff_-40c_2.97v` 2.17517 (crossing after the falling edge) → not measured; `bjt_ff_-40c_3.30v` 2.22012 (crossing after the falling edge) → not measured; `bjt_ff_-40c_3.63v` 2.11523 (crossing after the falling edge) → not measured; `bjt_ff_125c_3.30v` 3.11345 → 2.90286; `bjt_ff_125c_3.63v` 3.41891 → 3.17667; `bjt_ff_27c_2.97v` 2.73699 → 2.32018 (crossing after the falling edge); `bjt_ff_27c_3.30v` 2.9953 → not measured; `bjt_ff_27c_3.63v` 2.04848 (crossing after the falling edge) → not measured; `bjt_ss_-40c_2.97v` 2.19548 (crossing after the falling edge) → not measured; `bjt_ss_-40c_3.30v` 2.23795 (crossing after the falling edge) → not measured; `bjt_ss_-40c_3.63v` 2.11348 (crossing after the falling edge) → not measured; `bjt_ss_125c_3.30v` 3.11191 → 2.8988; `bjt_ss_125c_3.63v` 3.41624 → 3.17226; `bjt_ss_27c_2.97v` 2.73547 → 2.3314 (crossing after the falling edge); `bjt_ss_27c_3.30v` 2.99093 → not measured; `bjt_ss_27c_3.63v` 2.0651 (crossing after the falling edge) → not measured; `ff_-40c_2.97v` 2.73313 → 2.34265 (crossing after the falling edge); `ff_-40c_3.30v` 2.97007 → not measured; `ff_-40c_3.63v` 2.08577 (crossing after the falling edge) → not measured; `ff_125c_3.30v` 3.13072 → 2.90711; `ff_125c_3.63v` 3.44737 → 3.2154; `ff_27c_3.30v` 3.09236 → 2.84195; `ff_27c_3.63v` 3.39634 → 3.0961; `fs_-40c_2.97v` 2.01661 (crossing after the falling edge) → not measured; `fs_-40c_3.30v` 2.06951 (crossing after the falling edge) → not measured; `fs_-40c_3.63v` 1.96204 (crossing after the falling edge) → not measured; `fs_125c_3.30v` 3.09997 → 2.8707; `fs_125c_3.63v` 3.40618 → 3.14286; `fs_27c_3.30v` 2.98229 → not measured; `fs_27c_3.63v` 1.87941 (crossing after the falling edge) → not measured; `res_ff_-40c_3.30v` 2.21784 (crossing after the falling edge) → not measured; `res_ff_-40c_3.63v` 2.2671 (crossing after the falling edge) → not measured; `res_ff_125c_3.30v` 3.13123 → 2.92364; `res_ff_125c_3.63v` 3.44499 → 3.22577; `res_ff_27c_3.30v` 3.08204 → 2.80488; `res_ff_27c_3.63v` 3.37734 → 2.49035 (crossing after the falling edge); `res_ss_-40c_2.97v` 2.81936 (crossing after the falling edge) → not measured; `res_ss_125c_3.30v` 3.0873 → 2.82458; `res_ss_125c_3.63v` 3.3804 → 2.33686 (crossing after the falling edge); `res_ss_27c_3.30v` 2.67568 (crossing after the falling edge) → not measured; `res_ss_27c_3.63v` 2.05522 (crossing after the falling edge) → not measured; `sf_-40c_2.97v` 2.33272 (crossing after the falling edge) → not measured; `sf_-40c_3.30v` 2.38784 (crossing after the falling edge) → not measured; `sf_-40c_3.63v` 2.2851 (crossing after the falling edge) → not measured; `sf_125c_3.30v` 3.12748 → 2.93637; `sf_125c_3.63v` 3.43362 → 3.21223; `sf_27c_2.97v` 2.74871 → 2.17748 (crossing after the falling edge); `sf_27c_3.30v` 3.00948 → 2.40934 (crossing after the falling edge); `sf_27c_3.63v` 2.21681 (crossing after the falling edge) → not measured; `ss_125c_3.63v` 3.3464 → 2.45633 (crossing after the falling edge); `ss_27c_2.97v` 2.71205 (crossing after the falling edge) → 2.81518 (crossing after the falling edge); `ss_27c_3.30v` 2.2101 (crossing after the falling edge) → not measured; `ss_27c_3.63v` 2.22672 (crossing after the falling edge) → not measured; `tt_-40c_2.97v` 2.18595 (crossing after the falling edge) → not measured; `tt_-40c_3.30v` 2.23114 (crossing after the falling edge) → not measured; `tt_-40c_3.63v` 2.11613 (crossing after the falling edge) → not measured; `tt_125c_3.30v` 3.11228 → 2.90102; `tt_125c_3.63v` 3.41763 → 3.17479; `tt_27c_2.97v` 2.73602 → 2.32591 (crossing after the falling edge); `tt_27c_3.30v` 2.99335 → not measured; `tt_27c_3.63v` 2.05686 (crossing after the falling edge) → not measured

**Miss on the schematic only** — `por-top-brownout-spurious` `vdd_at_praw_b1_v`, limit ≤ 2.73 V, 12 point(s). Schematic → extracted:

`bjt_ff_125c_2.97v` 2.80528 → 2.61442; `bjt_ss_125c_2.97v` 2.80373 → 2.61015; `ff_125c_2.97v` 2.81276 → 2.5949; `ff_27c_2.97v` 2.78491 → 2.55549; `fs_125c_2.97v` 2.7923 → 2.58143; `res_ff_125c_2.97v` 2.81622 → 2.61694; `res_ff_27c_2.97v` 2.78262 → 2.56145; `res_ss_125c_2.97v` 2.78721 → 2.58173; `sf_125c_2.97v` 2.81899 → 2.649; `ss_125c_2.97v` 2.77629 → 2.55055; `ss_125c_3.30v` 3.06737 → 2.6611; `tt_125c_2.97v` 2.80472 → 2.61269

**Not comparable** — `por-top-brownout-spurious` `vdd_at_praw_b1_v`, limit ≤ 2.73 V, 5 point(s). Schematic → extracted:

`res_ss_-40c_3.30v` unverified → not measured; `res_ss_-40c_3.63v` unverified → not measured; `ss_-40c_2.97v` unverified → not measured; `ss_-40c_3.30v` unverified → not measured; `ss_-40c_3.63v` unverified → not measured

**Existing miss** — `por-top-brownout-spurious` `vdd_at_praw_b3_v`, limit ≤ 2.73 V, 46 point(s). Schematic → extracted:

`bjt_ff_-40c_3.30v` 3.15122 → 2.93477; `bjt_ff_-40c_3.63v` 3.47297 → 3.25424; `bjt_ff_125c_3.30v` 3.11459 → 2.7823; `bjt_ff_125c_3.63v` 3.4486 → 3.14139; `bjt_ff_27c_3.30v` 3.13925 → 2.88883; `bjt_ff_27c_3.63v` 3.4638 → 3.21237; `bjt_ss_-40c_3.30v` 3.15077 → 2.93412; `bjt_ss_-40c_3.63v` 3.47318 → 3.25378; `bjt_ss_125c_3.30v` 3.11264 → 2.77619; `bjt_ss_125c_3.63v` 3.44653 → 3.13585; `bjt_ss_27c_3.30v` 3.13801 → 2.88605; `bjt_ss_27c_3.63v` 3.46263 → 3.20975; `ff_-40c_3.30v` 3.13834 → 2.86548; `ff_-40c_3.63v` 3.4669 → 3.19842; `ff_27c_3.63v` 3.42854 → 3.07941; `fs_-40c_3.30v` 3.152 → 2.93479; `fs_-40c_3.63v` 3.47522 → 3.25677; `fs_125c_3.30v` 3.10546 → 2.76497; `fs_125c_3.63v` 3.43854 → 3.11848; `fs_27c_3.30v` 3.12907 → 2.85884; `fs_27c_3.63v` 3.45559 → 3.1855; `res_ff_-40c_3.30v` 3.15515 → 2.91994; `res_ff_-40c_3.63v` 3.48164 → 3.24749; `res_ff_125c_3.63v` 3.40263 → 2.92631; `res_ff_27c_3.30v` 3.12656 → 2.82538; `res_ff_27c_3.63v` 3.45596 → 3.16556; `res_ss_125c_3.30v` 3.13524 → 2.86963; `res_ss_125c_3.63v` 3.46245 → 3.20278; `res_ss_27c_3.30v` 3.14033 → 2.90945; `res_ss_27c_3.63v` 3.4618 → 3.22572; `sf_-40c_3.30v` 3.15276 → 2.94588; `sf_-40c_3.63v` 3.4736 → 3.25992; `sf_125c_3.30v` 3.13159 → 2.82373; `sf_125c_3.63v` 3.46479 → 3.18229; `sf_27c_3.30v` 3.15192 → 2.92315; `sf_27c_3.63v` 3.47527 → 3.24499; `ss_125c_3.30v` 3.1509 → 2.92129; `ss_125c_3.63v` 3.47543 → 3.24662; `ss_27c_3.30v` 3.14873 → 2.94109; `ss_27c_3.63v` 3.46834 → 3.25326; `tt_-40c_3.30v` 3.15112 → 2.93452; `tt_-40c_3.63v` 3.47361 → 3.25406; `tt_125c_3.30v` 3.11404 → 2.77976; `tt_125c_3.63v` 3.44776 → 3.13916; `tt_27c_3.30v` 3.13858 → 2.88772; `tt_27c_3.63v` 3.46313 → 3.21132

**Miss on the schematic only** — `por-top-brownout-spurious` `vdd_at_praw_b3_v`, limit ≤ 2.73 V, 28 point(s). Schematic → extracted:

`bjt_ff_-40c_2.97v` 2.82799 → 2.6137; `bjt_ff_125c_2.97v` 2.76924 → 2.37403; `bjt_ff_27c_2.97v` 2.81273 → 2.55854; `bjt_ss_-40c_2.97v` 2.82767 → 2.61281; `bjt_ss_125c_2.97v` 2.76687 → 2.36705; `bjt_ss_27c_2.97v` 2.81169 → 2.55555; `ff_-40c_2.97v` 2.80788 → 2.52646; `ff_125c_3.30v` 2.96473 → 2.32125; `ff_125c_3.63v` 3.36087 → 2.72827; `ff_27c_2.97v` 2.74918 → 2.32651; `ff_27c_3.30v` 3.09393 → 2.71954; `fs_-40c_2.97v` 2.82777 → 2.61002; `fs_125c_2.97v` 2.76382 → 2.37555; `fs_27c_2.97v` 2.80117 → 2.52626; `res_ff_-40c_2.97v` 2.8279 → 2.58922; `res_ff_125c_3.30v` 3.03941 → 2.37779; `res_ff_27c_2.97v` 2.79216 → 2.46536; `res_ss_-40c_2.97v` 2.82227 → 2.61684; `res_ss_125c_2.97v` 2.80357 → 2.52051; `res_ss_27c_2.97v` 2.81791 → 2.58948; `sf_-40c_2.97v` 2.832 → 2.63066; `sf_125c_2.97v` 2.78637 → 2.41085; `sf_27c_2.97v` 2.82674 → 2.59444; `ss_125c_2.97v` 2.8237 → 2.58668; `ss_27c_2.97v` 2.82868 → 2.62636; `tt_-40c_2.97v` 2.82785 → 2.61334; `tt_125c_2.97v` 2.76832 → 2.37123; `tt_27c_2.97v` 2.81231 → 2.55735

**Not comparable** — `por-top-brownout-spurious` `vdd_at_praw_b3_v`, limit ≤ 2.73 V, 5 point(s). Schematic → extracted:

`res_ss_-40c_3.30v` unverified → 2.93014; `res_ss_-40c_3.63v` unverified → 3.2401; `ss_-40c_2.97v` unverified → 2.63729; `ss_-40c_3.30v` unverified → 2.94226; `ss_-40c_3.63v` unverified → 3.23741

**Existing miss** — `por-top-brownout-spurious` `vdd_at_praw_b6_v`, limit ≤ 2.73 V, 6 point(s). Schematic → extracted:

`bjt_ff_-40c_3.63v` 3.43696 → 3.05013; `bjt_ss_-40c_3.63v` 3.43668 → 3.04892; `fs_-40c_3.63v` 3.43981 → 3.06256; `sf_-40c_3.63v` 3.43561 → 3.04468; `ss_27c_3.63v` 3.41137 → 2.97676; `tt_-40c_3.63v` 3.43693 → 3.04969

**Miss on the schematic only** — `por-top-brownout-spurious` `vdd_at_praw_b6_v`, limit ≤ 2.73 V, 9 point(s). Schematic → extracted:

`bjt_ff_-40c_3.30v` 3.07455 → 2.58089; `bjt_ss_-40c_3.30v` 3.07403 → 2.579; `fs_-40c_3.30v` 3.08072 → 2.6078; `res_ff_-40c_3.63v` 2.93165 → 2.38591; `res_ss_-40c_2.97v` 2.77616 → 2.3968; `res_ss_27c_3.63v` 3.30481 → 2.58267; `sf_-40c_3.30v` 3.07075 → 2.55971; `ss_27c_3.30v` 3.02777 → 2.41561; `tt_-40c_3.30v` 3.07436 → 2.58023

**Not comparable** — `por-top-brownout-spurious` `vdd_at_praw_b6_v`, limit ≤ 2.73 V, 5 point(s). Schematic → extracted:

`res_ss_-40c_3.30v` unverified → 2.80739; `res_ss_-40c_3.63v` unverified → 3.17423; `ss_-40c_2.97v` unverified → 2.53485; `ss_-40c_3.30v` unverified → 2.90043; `ss_-40c_3.63v` unverified → 3.24852

**Lost pass** — `por-top-brownout-spurious` `vdd_at_praw_b1_v`, limit ≤ 2.63 V, 1 point(s). Schematic → extracted:

`res_ss_27c_2.97v` 2.62067 → 2.72255 (crossing after the falling edge)

**Existing miss** — `por-top-brownout-spurious` `vdd_at_praw_b1_v`, limit ≤ 2.63 V, 65 point(s). Schematic → extracted:

`bjt_ff_-40c_2.97v` 2.17517 (crossing after the falling edge) → not measured; `bjt_ff_-40c_3.30v` 2.22012 (crossing after the falling edge) → not measured; `bjt_ff_-40c_3.63v` 2.11523 (crossing after the falling edge) → not measured; `bjt_ff_125c_3.30v` 3.11345 → 2.90286; `bjt_ff_125c_3.63v` 3.41891 → 3.17667; `bjt_ff_27c_2.97v` 2.73699 → 2.32018 (crossing after the falling edge); `bjt_ff_27c_3.30v` 2.9953 → not measured; `bjt_ff_27c_3.63v` 2.04848 (crossing after the falling edge) → not measured; `bjt_ss_-40c_2.97v` 2.19548 (crossing after the falling edge) → not measured; `bjt_ss_-40c_3.30v` 2.23795 (crossing after the falling edge) → not measured; `bjt_ss_-40c_3.63v` 2.11348 (crossing after the falling edge) → not measured; `bjt_ss_125c_3.30v` 3.11191 → 2.8988; `bjt_ss_125c_3.63v` 3.41624 → 3.17226; `bjt_ss_27c_2.97v` 2.73547 → 2.3314 (crossing after the falling edge); `bjt_ss_27c_3.30v` 2.99093 → not measured; `bjt_ss_27c_3.63v` 2.0651 (crossing after the falling edge) → not measured; `ff_-40c_2.97v` 2.73313 → 2.34265 (crossing after the falling edge); `ff_-40c_3.30v` 2.97007 → not measured; `ff_-40c_3.63v` 2.08577 (crossing after the falling edge) → not measured; `ff_125c_3.30v` 3.13072 → 2.90711; `ff_125c_3.63v` 3.44737 → 3.2154; `ff_27c_3.30v` 3.09236 → 2.84195; `ff_27c_3.63v` 3.39634 → 3.0961; `fs_-40c_2.97v` 2.01661 (crossing after the falling edge) → not measured; `fs_-40c_3.30v` 2.06951 (crossing after the falling edge) → not measured; `fs_-40c_3.63v` 1.96204 (crossing after the falling edge) → not measured; `fs_125c_3.30v` 3.09997 → 2.8707; `fs_125c_3.63v` 3.40618 → 3.14286; `fs_27c_2.97v` 2.72598 → 2.20685 (crossing after the falling edge); `fs_27c_3.30v` 2.98229 → not measured; `fs_27c_3.63v` 1.87941 (crossing after the falling edge) → not measured; `res_ff_-40c_2.97v` 2.67353 → not measured; `res_ff_-40c_3.30v` 2.21784 (crossing after the falling edge) → not measured; `res_ff_-40c_3.63v` 2.2671 (crossing after the falling edge) → not measured; `res_ff_125c_3.30v` 3.13123 → 2.92364; `res_ff_125c_3.63v` 3.44499 → 3.22577; `res_ff_27c_3.30v` 3.08204 → 2.80488; `res_ff_27c_3.63v` 3.37734 → 2.49035 (crossing after the falling edge); `res_ss_-40c_2.97v` 2.81936 (crossing after the falling edge) → not measured; `res_ss_125c_3.30v` 3.0873 → 2.82458; `res_ss_125c_3.63v` 3.3804 → 2.33686 (crossing after the falling edge); `res_ss_27c_3.30v` 2.67568 (crossing after the falling edge) → not measured; `res_ss_27c_3.63v` 2.05522 (crossing after the falling edge) → not measured; `sf_-40c_2.97v` 2.33272 (crossing after the falling edge) → not measured; `sf_-40c_3.30v` 2.38784 (crossing after the falling edge) → not measured; `sf_-40c_3.63v` 2.2851 (crossing after the falling edge) → not measured; `sf_125c_2.97v` 2.81899 → 2.649; `sf_125c_3.30v` 3.12748 → 2.93637; `sf_125c_3.63v` 3.43362 → 3.21223; `sf_27c_2.97v` 2.74871 → 2.17748 (crossing after the falling edge); `sf_27c_3.30v` 3.00948 → 2.40934 (crossing after the falling edge); `sf_27c_3.63v` 2.21681 (crossing after the falling edge) → not measured; `ss_125c_3.30v` 3.06737 → 2.6611; `ss_125c_3.63v` 3.3464 → 2.45633 (crossing after the falling edge); `ss_27c_2.97v` 2.71205 (crossing after the falling edge) → 2.81518 (crossing after the falling edge); `ss_27c_3.30v` 2.2101 (crossing after the falling edge) → not measured; `ss_27c_3.63v` 2.22672 (crossing after the falling edge) → not measured; `tt_-40c_2.97v` 2.18595 (crossing after the falling edge) → not measured; `tt_-40c_3.30v` 2.23114 (crossing after the falling edge) → not measured; `tt_-40c_3.63v` 2.11613 (crossing after the falling edge) → not measured; `tt_125c_3.30v` 3.11228 → 2.90102; `tt_125c_3.63v` 3.41763 → 3.17479; `tt_27c_2.97v` 2.73602 → 2.32591 (crossing after the falling edge); `tt_27c_3.30v` 2.99335 → not measured; `tt_27c_3.63v` 2.05686 (crossing after the falling edge) → not measured

**Miss on the schematic only** — `por-top-brownout-spurious` `vdd_at_praw_b1_v`, limit ≤ 2.63 V, 10 point(s). Schematic → extracted:

`bjt_ff_125c_2.97v` 2.80528 → 2.61442; `bjt_ss_125c_2.97v` 2.80373 → 2.61015; `ff_125c_2.97v` 2.81276 → 2.5949; `ff_27c_2.97v` 2.78491 → 2.55549; `fs_125c_2.97v` 2.7923 → 2.58143; `res_ff_125c_2.97v` 2.81622 → 2.61694; `res_ff_27c_2.97v` 2.78262 → 2.56145; `res_ss_125c_2.97v` 2.78721 → 2.58173; `ss_125c_2.97v` 2.77629 → 2.55055; `tt_125c_2.97v` 2.80472 → 2.61269

**Not comparable** — `por-top-brownout-spurious` `vdd_at_praw_b1_v`, limit ≤ 2.63 V, 5 point(s). Schematic → extracted:

`res_ss_-40c_3.30v` unverified → not measured; `res_ss_-40c_3.63v` unverified → not measured; `ss_-40c_2.97v` unverified → not measured; `ss_-40c_3.30v` unverified → not measured; `ss_-40c_3.63v` unverified → not measured

**Existing miss** — `por-top-brownout-spurious` `vdd_at_praw_b3_v`, limit ≤ 2.63 V, 49 point(s). Schematic → extracted:

`bjt_ff_-40c_3.30v` 3.15122 → 2.93477; `bjt_ff_-40c_3.63v` 3.47297 → 3.25424; `bjt_ff_125c_3.30v` 3.11459 → 2.7823; `bjt_ff_125c_3.63v` 3.4486 → 3.14139; `bjt_ff_27c_3.30v` 3.13925 → 2.88883; `bjt_ff_27c_3.63v` 3.4638 → 3.21237; `bjt_ss_-40c_3.30v` 3.15077 → 2.93412; `bjt_ss_-40c_3.63v` 3.47318 → 3.25378; `bjt_ss_125c_3.30v` 3.11264 → 2.77619; `bjt_ss_125c_3.63v` 3.44653 → 3.13585; `bjt_ss_27c_3.30v` 3.13801 → 2.88605; `bjt_ss_27c_3.63v` 3.46263 → 3.20975; `ff_-40c_3.30v` 3.13834 → 2.86548; `ff_-40c_3.63v` 3.4669 → 3.19842; `ff_125c_3.63v` 3.36087 → 2.72827; `ff_27c_3.30v` 3.09393 → 2.71954; `ff_27c_3.63v` 3.42854 → 3.07941; `fs_-40c_3.30v` 3.152 → 2.93479; `fs_-40c_3.63v` 3.47522 → 3.25677; `fs_125c_3.30v` 3.10546 → 2.76497; `fs_125c_3.63v` 3.43854 → 3.11848; `fs_27c_3.30v` 3.12907 → 2.85884; `fs_27c_3.63v` 3.45559 → 3.1855; `res_ff_-40c_3.30v` 3.15515 → 2.91994; `res_ff_-40c_3.63v` 3.48164 → 3.24749; `res_ff_125c_3.63v` 3.40263 → 2.92631; `res_ff_27c_3.30v` 3.12656 → 2.82538; `res_ff_27c_3.63v` 3.45596 → 3.16556; `res_ss_125c_3.30v` 3.13524 → 2.86963; `res_ss_125c_3.63v` 3.46245 → 3.20278; `res_ss_27c_3.30v` 3.14033 → 2.90945; `res_ss_27c_3.63v` 3.4618 → 3.22572; `sf_-40c_2.97v` 2.832 → 2.63066; `sf_-40c_3.30v` 3.15276 → 2.94588; `sf_-40c_3.63v` 3.4736 → 3.25992; `sf_125c_3.30v` 3.13159 → 2.82373; `sf_125c_3.63v` 3.46479 → 3.18229; `sf_27c_3.30v` 3.15192 → 2.92315; `sf_27c_3.63v` 3.47527 → 3.24499; `ss_125c_3.30v` 3.1509 → 2.92129; `ss_125c_3.63v` 3.47543 → 3.24662; `ss_27c_3.30v` 3.14873 → 2.94109; `ss_27c_3.63v` 3.46834 → 3.25326; `tt_-40c_3.30v` 3.15112 → 2.93452; `tt_-40c_3.63v` 3.47361 → 3.25406; `tt_125c_3.30v` 3.11404 → 2.77976; `tt_125c_3.63v` 3.44776 → 3.13916; `tt_27c_3.30v` 3.13858 → 2.88772; `tt_27c_3.63v` 3.46313 → 3.21132

**Miss on the schematic only** — `por-top-brownout-spurious` `vdd_at_praw_b3_v`, limit ≤ 2.63 V, 25 point(s). Schematic → extracted:

`bjt_ff_-40c_2.97v` 2.82799 → 2.6137; `bjt_ff_125c_2.97v` 2.76924 → 2.37403; `bjt_ff_27c_2.97v` 2.81273 → 2.55854; `bjt_ss_-40c_2.97v` 2.82767 → 2.61281; `bjt_ss_125c_2.97v` 2.76687 → 2.36705; `bjt_ss_27c_2.97v` 2.81169 → 2.55555; `ff_-40c_2.97v` 2.80788 → 2.52646; `ff_125c_3.30v` 2.96473 → 2.32125; `ff_27c_2.97v` 2.74918 → 2.32651; `fs_-40c_2.97v` 2.82777 → 2.61002; `fs_125c_2.97v` 2.76382 → 2.37555; `fs_27c_2.97v` 2.80117 → 2.52626; `res_ff_-40c_2.97v` 2.8279 → 2.58922; `res_ff_125c_3.30v` 3.03941 → 2.37779; `res_ff_27c_2.97v` 2.79216 → 2.46536; `res_ss_-40c_2.97v` 2.82227 → 2.61684; `res_ss_125c_2.97v` 2.80357 → 2.52051; `res_ss_27c_2.97v` 2.81791 → 2.58948; `sf_125c_2.97v` 2.78637 → 2.41085; `sf_27c_2.97v` 2.82674 → 2.59444; `ss_125c_2.97v` 2.8237 → 2.58668; `ss_27c_2.97v` 2.82868 → 2.62636; `tt_-40c_2.97v` 2.82785 → 2.61334; `tt_125c_2.97v` 2.76832 → 2.37123; `tt_27c_2.97v` 2.81231 → 2.55735

**Not comparable** — `por-top-brownout-spurious` `vdd_at_praw_b3_v`, limit ≤ 2.63 V, 5 point(s). Schematic → extracted:

`res_ss_-40c_3.30v` unverified → 2.93014; `res_ss_-40c_3.63v` unverified → 3.2401; `ss_-40c_2.97v` unverified → 2.63729; `ss_-40c_3.30v` unverified → 2.94226; `ss_-40c_3.63v` unverified → 3.23741

**Existing miss** — `por-top-brownout-spurious` `vdd_at_praw_b6_v`, limit ≤ 2.63 V, 6 point(s). Schematic → extracted:

`bjt_ff_-40c_3.63v` 3.43696 → 3.05013; `bjt_ss_-40c_3.63v` 3.43668 → 3.04892; `fs_-40c_3.63v` 3.43981 → 3.06256; `sf_-40c_3.63v` 3.43561 → 3.04468; `ss_27c_3.63v` 3.41137 → 2.97676; `tt_-40c_3.63v` 3.43693 → 3.04969

**Miss on the schematic only** — `por-top-brownout-spurious` `vdd_at_praw_b6_v`, limit ≤ 2.63 V, 9 point(s). Schematic → extracted:

`bjt_ff_-40c_3.30v` 3.07455 → 2.58089; `bjt_ss_-40c_3.30v` 3.07403 → 2.579; `fs_-40c_3.30v` 3.08072 → 2.6078; `res_ff_-40c_3.63v` 2.93165 → 2.38591; `res_ss_-40c_2.97v` 2.77616 → 2.3968; `res_ss_27c_3.63v` 3.30481 → 2.58267; `sf_-40c_3.30v` 3.07075 → 2.55971; `ss_27c_3.30v` 3.02777 → 2.41561; `tt_-40c_3.30v` 3.07436 → 2.58023

**Not comparable** — `por-top-brownout-spurious` `vdd_at_praw_b6_v`, limit ≤ 2.63 V, 5 point(s). Schematic → extracted:

`res_ss_-40c_3.30v` unverified → 2.80739; `res_ss_-40c_3.63v` unverified → 3.17423; `ss_-40c_2.97v` unverified → 2.53485; `ss_-40c_3.30v` unverified → 2.90043; `ss_-40c_3.63v` unverified → 3.24852

**Existing miss** — `por-top-glitch` `resetn_min_after_glitch_v`, limit ≥ 2.5 V, 81 point(s). Schematic → extracted:

`bjt_ff_-40c_2.97v` -3.93587e-06 → -5.43088e-06; `bjt_ff_-40c_3.30v` 6.16864e-10 → 3.68151e-09; `bjt_ff_-40c_3.63v` -1.36284e-08 → 4.12909e-09; `bjt_ff_125c_2.97v` -1.43712e-06 → 4.25394e-09; `bjt_ff_125c_3.30v` 9.59397e-10 → -2.56434e-08; `bjt_ff_125c_3.63v` 1.07918e-09 → -1.2197e-08; `bjt_ff_27c_2.97v` -3.59675e-06 → -3.83594e-06; `bjt_ff_27c_3.30v` 7.62209e-10 → 3.85751e-09; `bjt_ff_27c_3.63v` 8.44141e-10 → -2.61117e-07; `bjt_ss_-40c_2.97v` -3.99135e-06 → -5.50176e-06; `bjt_ss_-40c_3.30v` 6.14689e-10 → 3.62503e-09; `bjt_ss_-40c_3.63v` -2.02816e-08 → 4.14239e-09; `bjt_ss_125c_2.97v` -1.4345e-06 → 4.24207e-09; `bjt_ss_125c_3.30v` 1.0017e-09 → -2.5987e-08; `bjt_ss_125c_3.63v` 1.18816e-09 → -1.2246e-08; `bjt_ss_27c_2.97v` -3.60777e-06 → -3.8457e-06; `bjt_ss_27c_3.30v` 7.5633e-10 → 3.61214e-09; `bjt_ss_27c_3.63v` 8.44081e-10 → -2.6123e-07; `ff_-40c_2.97v` 4.71418e-10 → 3.24888e-09; `ff_-40c_3.30v` -7.78507e-08 → -2.43098e-07; `ff_-40c_3.63v` -1.17299e-07 → -2.6599e-07; `ff_125c_2.97v` -8.71377e-07 → -3.221e-07; `ff_125c_3.30v` -7.04233e-07 → -2.72098e-07; `ff_125c_3.63v` -5.63015e-07 → -2.32957e-07; `ff_27c_2.97v` -1.32661e-06 → -1.49078e-10; `ff_27c_3.30v` 7.04115e-10 → -2.37588e-07; `ff_27c_3.63v` -2.32231e-07 → -2.5679e-07; `fs_-40c_2.97v` -4.01135e-06 → -5.47346e-06; `fs_-40c_3.30v` 5.86684e-10 → -8.24177e-10; `fs_-40c_3.63v` 6.42971e-10 → 4.00327e-09; `fs_125c_2.97v` -2.1397e-06 → 3.92494e-09; `fs_125c_3.30v` -1.29445e-06 → 4.28006e-09; `fs_125c_3.63v` -9.2395e-07 → 4.68889e-09; `fs_27c_2.97v` -4.66069e-06 → -5.31488e-06; `fs_27c_3.30v` -2.40387e-06 → 4.94603e-10; `fs_27c_3.63v` 7.97808e-10 → 4.14838e-09; `res_ff_-40c_2.97v` -5.33528e-06 → -7.28912e-06; `res_ff_-40c_3.30v` -3.38596e-06 → 3.55504e-09; `res_ff_-40c_3.63v` 6.82732e-10 → 4.12427e-09; `res_ff_125c_2.97v` -2.00657e-06 → -8.6873e-07; `res_ff_125c_3.30v` -1.33765e-06 → -3.68977e-08; `res_ff_125c_3.63v` 1.15095e-09 → -2.06701e-08; `res_ff_27c_2.97v` -4.94302e-06 → 3.48507e-09; `res_ff_27c_3.30v` -2.17529e-06 → 3.83685e-09; `res_ff_27c_3.63v` 7.65467e-10 → -2.61134e-07; `res_ss_-40c_2.97v` 5.71118e-10 → -6.6775e-10; `res_ss_-40c_3.30v` 6.17963e-10 → 3.60792e-09; `res_ss_-40c_3.63v` -1.44156e-07 → 4.11654e-09; `res_ss_125c_2.97v` 9.22187e-10 → 4.23799e-09; `res_ss_125c_3.30v` 1.01693e-09 → -2.26727e-07; `res_ss_125c_3.63v` 1.16829e-09 → -7.71499e-09; `res_ss_27c_2.97v` 7.26427e-10 → 3.33387e-09; `res_ss_27c_3.30v` 6.92241e-10 → 3.82075e-09; `res_ss_27c_3.63v` -3.64869e-08 → -2.61014e-07; `sf_-40c_2.97v` -3.55026e-06 → 3.35353e-09; `sf_-40c_3.30v` -1.09691e-07 → -2.41599e-07; `sf_-40c_3.63v` -5.47514e-08 → -2.65175e-07; `sf_125c_2.97v` 1.54794e-09 → -1.98644e-08; `sf_125c_3.30v` 1.57726e-09 → -2.2177e-07; `sf_125c_3.63v` -4.85949e-08 → -2.46957e-07; `sf_27c_2.97v` 7.74828e-10 → 3.51579e-09; `sf_27c_3.30v` -1.07719e-07 → -2.36548e-07; `sf_27c_3.63v` -6.47135e-08 → -4.12751e-07; `ss_-40c_2.97v` 6.21364e-10 → -3.41026e-10; `ss_-40c_3.30v` 6.59803e-10 → -2.0384e-10; `ss_-40c_3.63v` 7.04416e-10 → 4.03565e-09; `ss_125c_2.97v` 1.0827e-09 → 4.01817e-09; `ss_125c_3.30v` 9.84423e-10 → -1.16101e-08; `ss_125c_3.63v` 1.06722e-09 → -2.4961e-07; `ss_27c_2.97v` 7.93491e-10 → 3.06329e-09; `ss_27c_3.30v` 8.30434e-10 → 2.84153e-09; `ss_27c_3.63v` 8.93836e-10 → 4.23465e-09; `tt_-40c_2.97v` -4.10313e-06 → -5.19035e-06; `tt_-40c_3.30v` 6.15965e-10 → 3.62162e-09; `tt_-40c_3.63v` -1.62816e-08 → 4.16359e-09; `tt_125c_2.97v` -1.43539e-06 → 4.19693e-09; `tt_125c_3.30v` 9.73566e-10 → -2.57883e-08; `tt_125c_3.63v` 1.10944e-09 → -1.22211e-08; `tt_27c_2.97v` -3.6066e-06 → -3.78798e-06; `tt_27c_3.30v` 7.55734e-10 → 3.87598e-09; `tt_27c_3.63v` 8.47155e-10 → -2.61187e-07

**Lost pass** — `por-top-glitch` `resetn_post_glitch_v`, limit ≥ 2.8 V, 11 point(s). Schematic → extracted:

`bjt_ff_-40c_2.97v` 2.97 → 1.68314e-09; `bjt_ff_125c_2.97v` 2.97 → 4.28277e-09; `bjt_ss_-40c_2.97v` 2.97 → 1.72113e-09; `bjt_ss_125c_2.97v` 2.97 → 4.34079e-09; `fs_125c_2.97v` 2.96999 → 3.97804e-09; `fs_125c_3.30v` 3.29999 → 4.29044e-09; `res_ff_-40c_3.30v` 3.3 → 3.75202e-09; `res_ff_27c_2.97v` 2.97 → 3.48889e-09; `res_ff_27c_3.30v` 3.3 → 3.87391e-09; `tt_-40c_2.97v` 2.97 → 1.69199e-09; `tt_125c_2.97v` 2.97 → 4.38975e-09

**Existing miss** — `por-top-glitch` `resetn_post_glitch_v`, limit ≥ 2.8 V, 61 point(s). Schematic → extracted:

`bjt_ff_-40c_3.30v` 6.18847e-10 → 3.72469e-09; `bjt_ff_-40c_3.63v` 6.82394e-10 → 4.21056e-09; `bjt_ff_125c_3.30v` 1.05426e-09 → 4.68852e-09; `bjt_ff_125c_3.63v` 1.26968e-09 → 5.17217e-09; `bjt_ff_27c_3.30v` 7.7991e-10 → 3.88263e-09; `bjt_ff_27c_3.63v` 8.52858e-10 → 4.31309e-09; `bjt_ss_-40c_3.30v` 6.15134e-10 → 3.74923e-09; `bjt_ss_-40c_3.63v` 6.81739e-10 → 4.16558e-09; `bjt_ss_125c_3.30v` 1.10952e-09 → 4.67987e-09; `bjt_ss_125c_3.63v` 1.1904e-09 → 5.16128e-09; `bjt_ss_27c_3.30v` 7.8149e-10 → 3.80039e-09; `bjt_ss_27c_3.63v` 8.47818e-10 → 4.35907e-09; `ff_-40c_2.97v` 5.46017e-10 → 3.35284e-09; `ff_-40c_3.30v` 6.002e-10 → 3.72742e-09; `ff_-40c_3.63v` 6.63261e-10 → 4.29043e-09; `ff_125c_3.63v` 1.59081e-09 → 8.16276e-09; `ff_27c_2.97v` 6.02819e-10 → 3.49156e-09; `ff_27c_3.30v` 7.06286e-10 → 3.89038e-09; `ff_27c_3.63v` 8.28558e-10 → 4.44527e-09; `fs_-40c_3.30v` 5.89142e-10 → 3.41384e-09; `fs_-40c_3.63v` 6.4469e-10 → 4.22636e-09; `fs_125c_3.63v` 1.08025e-09 → 4.90393e-09; `fs_27c_3.30v` 7.37558e-10 → 3.87079e-09; `fs_27c_3.63v` 8.01261e-10 → 4.24438e-09; `res_ff_-40c_3.63v` 6.82861e-10 → 4.1928e-09; `res_ff_125c_3.30v` 1.02995e-09 → 4.69026e-09; `res_ff_125c_3.63v` 1.23263e-09 → 5.18608e-09; `res_ff_27c_3.63v` 9.24871e-10 → 4.42363e-09; `res_ss_-40c_2.97v` 5.74413e-10 → -6.1601e-10; `res_ss_-40c_3.30v` 6.23398e-10 → 3.8102e-09; `res_ss_-40c_3.63v` 6.82173e-10 → 4.12883e-09; `res_ss_125c_2.97v` 1.20642e-09 → 4.26691e-09; `res_ss_125c_3.30v` 1.16367e-09 → 4.69834e-09; `res_ss_125c_3.63v` 1.18807e-09 → 5.16918e-09; `res_ss_27c_2.97v` 7.29944e-10 → 3.57822e-09; `res_ss_27c_3.30v` 7.44318e-10 → 3.89665e-09; `res_ss_27c_3.63v` 8.53789e-10 → 4.36436e-09; `sf_-40c_2.97v` 6.07971e-10 → 3.36444e-09; `sf_-40c_3.30v` 6.57599e-10 → 3.80239e-09; `sf_-40c_3.63v` 7.24739e-10 → 4.27298e-09; `sf_125c_2.97v` 1.54816e-09 → 5.87405e-09; `sf_125c_3.30v` 1.58343e-09 → 6.26224e-09; `sf_125c_3.63v` 1.64689e-09 → 6.78011e-09; `sf_27c_2.97v` 7.79102e-10 → 3.54357e-09; `sf_27c_3.30v` 8.30009e-10 → 3.98731e-09; `sf_27c_3.63v` 9.02521e-10 → 4.47215e-09; `ss_-40c_2.97v` 6.23794e-10 → 6.67243e-09; `ss_-40c_3.30v` 6.59888e-10 → 3.80291e-10; `ss_-40c_3.63v` 7.07571e-10 → 4.15808e-09; `ss_125c_2.97v` 1.09413e-09 → 4.14778e-09; `ss_125c_3.30v` 1.04768e-09 → 4.4828e-09; `ss_125c_3.63v` 1.10666e-09 → 4.89579e-09; `ss_27c_2.97v` 7.94502e-10 → 3.24373e-09; `ss_27c_3.30v` 8.33668e-10 → 3.99523e-09; `ss_27c_3.63v` 8.96916e-10 → 4.29238e-09; `tt_-40c_3.30v` 6.17076e-10 → 3.75856e-09; `tt_-40c_3.63v` 6.7565e-10 → 4.17665e-09; `tt_125c_3.30v` 1.1087e-09 → 4.68387e-09; `tt_125c_3.63v` 1.18993e-09 → 5.17186e-09; `tt_27c_3.30v` 7.7324e-10 → 3.87757e-09; `tt_27c_3.63v` 8.49697e-10 → 4.41139e-09
