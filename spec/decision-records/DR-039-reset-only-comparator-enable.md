# DR-039. Keep the reset-only comparator enabled after release

**Proposed** on 2026-12-31 for [#941](https://github.com/2AMLogic/gf180-temp-por/issues/941). Full-grid qualification is pending.

## Measured cause

On the landed DR-038 schematic, the 3.30 → 1.00 V dip reproduced the published first RESETn falling crossing at 3.10076 V. The falling crossings of BIAS_OK, POR_RAW and RESETn use half the instantaneous supply. Times are relative to the start of the falling edge. The stimulus uses TT, 25 °C, a 1 ms startup, a 400 ms dip onset, 1 ms edges, a 50 µs valley and 5 pF with zero DC load. [Matched control and reproduction](../../sim/por-top-dip-assertion/README.md)

| Measurement | DR-038 | With comparator enable |
|---|---:|---:|
| RESETn before the dip / after recovery | 3.30 / 3.30 V | 3.30 / 3.30 V |
| Rail at BIAS_OK falling crossing | 3.14462 V | 3.14272 V |
| Rail at first POR_RAW falling crossing | 3.14439 V | 2.25231 V |
| Time to first POR_RAW falling crossing | ≈68 µs | ≈456 µs |
| Rail at first RESETn falling crossing | 3.10076 V | 2.24008 V |
| Time to first RESETn falling crossing | ≈87 µs | ≈461 µs |
| SNS − VREF at POR_RAW assertion | +417.49 mV | −10.02 mV |
| Time from final joint qualification to first 1 V pad release | 9.260 ms | 9.259 ms |

On the original circuit, the bias settle detector's NBTOP − NA moved from +2.713 mV before the dip to −4.420 mV at POR_RAW assertion. The falling BIAS_OK disabled the comparator and clamped its decision node while SNS was still 417 mV **above** VREF. The output chain then propagated that low to the pad. On the candidate, BIAS_OK still fell near 3.14 V, but POR_RAW stayed released until SNS had fallen below VREF. This explains the three-pad instance of the early assertion documented in DR-013 and revisited in DR-025.

## Circuit decision

Drive the comparator's enable with `BIAS_OK OR RESETn` on the reset-only top. A static CMOS NOR and inverter implement the function. With reset asserted, BIAS_OK qualifies the comparator during startup and recovery. When reset is released, pad feedback keeps the comparator sensing the rail. A falling POR_RAW still passes through the existing deglitch and output stages. Once the pad goes low, the next release again requires bias qualification. The feedback gates add load to the pad and valid flag. The matched control includes those loads along with the specified 5 pF. [Schematic](../../design/por_monitor_enable.sch)

This revises the hierarchy proposed in DR-038. The three shared analog cells and the generated five-pad netlist are byte-identical to the baseline. The dynamic pad ceiling remains 2.63 V and the recovery hold remains ≥1 ms. The quasi-static falling-threshold, hysteresis and quiescent-current limits apply separately. [Design note](../../design/por_top.md)

## Qualification status

The local controls include the maximum guaranteed slew at all three TT supplies, cold SS and hot FF, plus the slower 3 ms edge. At SS / −40 °C / 3.63 V the maximum-slew deep dip asserted at 1.99224 V. On a separate shallow 2.219 V dip that spent exactly 30 µs below 2.22 V, that corner reached valid low 26.6 µs after entering the window, leaving about 3.4 µs. On the faster 2.63 mV/µs diagnostic at the same corner, the pad first crossed on recovery and missed the dip. [Bench conditions and limits](../../sim/por-top-dip-assertion/README.md)

Eight existing benches were rerun locally at TT / 27 °C / 3.30 V, FS / 27 °C / 2.97 V and SS / −40 °C / 3.63 V. No previously passing check failed at those coordinates. The prior 20 passing 5.5 ms post-glitch readings also retained their passes. The separate 0.20 V glitch minimum, fast-edge brownout and low delivered bias-current misses persisted in sampled corners. The batch records, their artifact manifests and the per-check comparison across 81 PVT points remain outstanding.
