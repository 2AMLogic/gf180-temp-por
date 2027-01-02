# Replay of two reported `por-top-vth-mc` draws

`batch via klt sim (klt 0.10.19.dev147+ge529ab2cdb5c); ngspice runs on the fleet`, backend `batch`, gf180mcuD at open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`.
Deck revision: `sim/por-top-vth-mc/testbench/tb_por_top_vth.spice` sha256
`e9c4ed2d4492a3d3d8ae730cb7b1a57150f659463b0ea43d4568909843d76db0`, composed by `sim/harness/montecarlo.py` with the
options and analyses of `testbench/tb.json`. Seed base 20261231
(seed = base + binding_index × 100000 + sample). The decks as run are in `decks/`.

`campaign` is the campaign's deck for the draw with probes added after its
readings. `tight` is the same die with `reltol=1e-6` and a
2 µs maximum timestep. Class is `analyze_draws.py`'s.

## `vth-rise-max` sample 1, seed 20261232

Corner `ss`, -40 °C, 3.63 V.

| Reading | campaign | tight |
|---|---|---|
| Class | missing crossing | missing crossing |
| `vpor_rise_v` (V) | n/a | n/a |
| `vpor_fall_v` (V) | n/a | n/a |
| `v_hys_mv` (mV) | n/a | n/a |
| `POR_RAW` maximum after 1.5 ms (V) | 2.412060e-08 | 1.035850e-08 |
| `BIAS_OK` at 8.0 ms (V) | 1.793880e-09 | 1.793860e-09 |
| `BIAS_OK` at 10.9 ms (V) | 1.793880e-09 | 1.793850e-09 |
| `BIAS_OK` at 14.5 ms, on the down-ramp (V) | 4.714380e-10 | 4.715400e-10 |
| `NBTOP − NA` at 10.9 ms (mV) | 1.962 | 1.962 |
| `NBTOP − NA` at 14.5 ms (mV) | 0.866 | 0.866 |
| `NOKO` at 10.9 ms (V) | 0.0430758 | 0.0430758 |
| `NOKX` at 10.9 ms (V) | 3.62999 | 3.62999 |
| `VREF` at 10.9 ms (V) | 1.17733 | 1.17733 |
| `SNS` (divider tap) at 10.9 ms (V) | 1.6754 | 1.6754 |
| `BIAS_OK` through 1.0 V, rises | 0.9064 ms at 1.8129 V | 0.9064 ms at 1.8128 V |
| `BIAS_OK` through 1.0 V, falls | 1.1833 ms at 2.0444 V | 1.1833 ms at 2.0445 V |
| `POR_RAW` through 1.5 V, rises | none | none |
| `POR_RAW` through 1.5 V, falls | none | none |
| `POR_RAW` fall 1 after `BIAS_OK` fall 1 (µs) | n/a | n/a |
| `POR_RAW` rise 2 after `BIAS_OK` rise 2 (µs) | n/a | n/a |

**circuit**: `BIAS_OK` is low through the whole hold while `VREF` is up and the divider tap is above it, so the comparator is held off by the flag.

## `vth-fall-max` sample 0, seed 20561231

Corner `bjt_ss`, 125 °C, 2.97 V.

| Reading | campaign | tight |
|---|---|---|
| Class | chatter | chatter |
| `vpor_rise_v` (V) | 2.6207 | 2.6207 |
| `vpor_fall_v` (V) | 2.94523 | 2.94521 |
| `v_hys_mv` (mV) | -324.523 | -324.504 |
| `POR_RAW` maximum after 1.5 ms (V) | 2.98329 | 2.98415 |
| `BIAS_OK` at 8.0 ms (V) | 2.97 | 2.97 |
| `BIAS_OK` at 10.9 ms (V) | 2.97 | 2.97 |
| `BIAS_OK` at 14.5 ms, on the down-ramp (V) | -1.197440e-09 | -4.982920e-10 |
| `NBTOP − NA` at 10.9 ms (mV) | 2.661 | 2.661 |
| `NBTOP − NA` at 14.5 ms (mV) | 2.08 | 2.08 |
| `NOKO` at 10.9 ms (V) | 0.612859 | 0.61286 |
| `NOKX` at 10.9 ms (V) | 0.00469876 | 0.00469875 |
| `VREF` at 10.9 ms (V) | 1.2097 | 1.2097 |
| `SNS` (divider tap) at 10.9 ms (V) | 1.45103 | 1.45103 |
| `BIAS_OK` through 1.0 V, rises | 0.5108 ms at 1.0215 V; 15.0591 ms at 2.0000 V | 0.5108 ms at 1.0216 V; 15.0591 ms at 2.0000 V |
| `BIAS_OK` through 1.0 V, falls | 11.1022 ms at 2.9452 V | 11.1023 ms at 2.9452 V |
| `POR_RAW` through 1.5 V, rises | 3.5596 ms at 2.6207 V; 15.0591 ms at 2.0000 V; 22.0495 ms at 2.6122 V | 3.5596 ms at 2.6207 V; 15.0591 ms at 2.0000 V; 22.0495 ms at 2.6122 V |
| `POR_RAW` through 1.5 V, falls | 11.1022 ms at 2.9452 V; 15.0593 ms at 2.0000 V; 31.2679 ms at 2.4525 V | 11.1022 ms at 2.9452 V; 15.0593 ms at 2.0000 V; 31.2680 ms at 2.4525 V |
| `POR_RAW` fall 1 after `BIAS_OK` fall 1 (µs) | +0.00 | -0.10 |
| `POR_RAW` rise 2 after `BIAS_OK` rise 2 (µs) | +0.00 | +0.00 |

**circuit**: the first `POR_RAW` fall and the early second rise each lie within 50 µs of a `BIAS_OK` edge in the same direction, so the flag gates the comparator off and on; the readings are real edges but not a threshold pair.

## Classification

| Draw | Seed | Class in the campaign | Cause |
|---|---:|---|---|
| `vth-rise-max` sample 1 | 20261232 | missing crossing | circuit |
| `vth-fall-max` sample 0 | 20561231 | chatter | circuit |
