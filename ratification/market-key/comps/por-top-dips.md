# Reset-pin response to matched dips

The GF180 three-pin schematic and TI's TPS3839K33 transient model received
the same supply waveform, temperature, 5 pF reset load and zero DC load
within each pair. A 1 ms power-up ramp followed by a hold until 400 ms
lets both outputs release. The reported assertion voltage is the supply
at the first falling crossing of RESETn through half the instantaneous rail.

| Excursion | Falling edge | Valley and dwell | Rising edge | Temperature | GF180 corner |
|---|---|---|---|---:|---|
| Brownout | 3.30 to 1.00 V in 1 ms (2.30 mV/µs) | 1.00 V for 50 µs | 1 ms | 25 °C | TT |
| Deep glitch | 2.97 to 0.20 V in 100 ns (27.7 V/µs) | 0.20 V for 100 ns | 100 ns | −40 °C | FF |
| 20 µs and 45 µs | 3.30 to 2.344 V in 100 ns | 2.344 V for 20 or 45 µs | 100 ns | 25 °C | TT |

| Excursion | DUT | Pre (V) | Nadir (V) | VDD at assertion (V) | Min RESETn − VDD/2 (V) | Post min (V) | Sample (V) | Final (V) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| brownout | por_top | 3.3 | 1 | 3.10076 | -1.65 | 7.60937e-10 | 7.75084e-10 | 3.3 |
| brownout | TPS3839K33 | 3.3 | 1 | 2.91557 | -1.65 | 3.3e-07 | 3.3e-07 | 3.3 |
| glitch | por_top | 2.97 | 0.2 | — | -1.48501 | -4.50275e-08 | 5.36683e-10 | 2.97 |
| glitch | TPS3839K33 | 2.97 | 0.2 | — | 0.0988157 | 2.97 | 2.97 | 2.97 |
| 20 µs | por_top | 3.3 | 2.344 | — | 1.03658 | 3.23998 | 3.3 | 3.3 |
| 20 µs | TPS3839K33 | 3.3 | 2.344 | — | 1.1717 | 3.3 | 3.3 | 3.3 |
| 45 µs | por_top | 3.3 | 2.344 | — | 1.03645 | 3.15893 | 3.3 | 3.3 |
| 45 µs | TPS3839K33 | 3.3 | 2.344 | — | -1.65 | 3.3e-07 | 3.3e-07 | 3.3 |

The minimum RESETn − VDD/2 covers the start of the falling edge through
5.4997 ms after rail recovery. A negative value means the pad crossed
below half its instantaneous supply. The post-return minimum covers
100 ns to 5.4997 ms after the rail returns.
The sample is at the end of that window. Both devices reached the rail
by the final sample at 675 ms.

The cold slow-edge probe in the EE review measures GF180's internal
`POR_RAW` at −40 °C. TI's cold slow-edge transient stopped before recovery
in ngspice, so the matched slow-edge pair uses 25 °C and the observable
reset pin on both devices.

On the falling brownout edge, the GF180 pad asserted at 3.101 V, above
its 2.63 V upper falling-threshold target. The K33 model asserted at
2.916 V with its nominal 2.93 V threshold. On the deep glitch, the K33
model had recovered by the first post-return observation. The GF180 pad
was still low at 5.4997 ms. Its earlier five-pin control recovered to
2.8 V in 3.94 ms under the same 300 ns excursion. [Paired GF180 recovery control](../../../sim/por-top-glitch/control/results.md)

The commercial results are behavioral-model predictions. TI specifies
operation from 0.9 V, and its typical overdrive curve does not characterize
a 0.2 V valley. The onsemi CAT809 curve likewise does not characterize
that excursion. The simulations give an equal-waveform comparison for
the operator's disposition of DR-013, DR-014 and DR-017. Silicon behavior
at this depth and catalog competitiveness remain open. [TI TPS3839, §7.3 and Fig. 11](https://www.ti.com/lit/ds/symlink/tps3839.pdf) · [onsemi CAT809, Fig. 7](https://www.onsemi.com/pdf/datasheet/cat803-d.pdf)

### Dips inside the published overdrive curve

The 2.344 V valley is 20% below the K33's typical 2.93 V falling threshold.
At 25 °C, TI's Figure 11 puts the typical reset boundary at about 32 µs at
that overdrive. Including the two portions of the 100 ns edges below
2.93 V, the waveforms spend 20.12 and 45.12 µs below the threshold. The
K33 model rides through the shorter pulse and asserts on the longer one,
consistent with that curve. The GF180 TT schematic rides through both.
Its minimum RESETn − VDD/2 exceeds 1.03 V in each case. The common
2.344 V valley is above the 2.22 V floor of GF180's qualifying-brownout
condition. These two durations measure different reset behavior under
the same applied rail. [TI TPS3839, §7.5 and Fig. 11](https://www.ti.com/lit/ds/symlink/tps3839.pdf)

Separately, the three-pad GF180 control used DR-017's 300 ns waveform
at TT / 27 °C / 3.30 V and SS / 125 °C / 2.97 V. Both corners regenerated
reset at 0.50 V and rode through 0.65 V. Those depths fall below the TI
device's specified operating range. [Three-pad depth control](../../../sim/por-top-glitch/control/depth_results.md)

## Reproduction

Use ngspice 47, gf180mcuD at open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`,
and TI's unmodified `TPS3839K33_TRANS.lib` (model Final 1.00, SHA-256
`b000c3256d3c1aa266e8a4068ce6b65f15b9186f63466a7fbd2f09f0bbe54018`).
The script enables PSpice compatibility for the vendor library. [TI model package SBVM235A](https://www.ti.com/lit/zip/SBVM235)

```sh
python3 ratification/market-key/comps/compare_por_dips.py /path/to/TPS3839K33_TRANS.lib
```
