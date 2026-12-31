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

| Excursion | DUT | Pre (V) | Nadir (V) | VDD at assertion (V) | Post min (V) | Sample (V) | Final (V) |
|---|---|---:|---:|---:|---:|---:|---:|
| brownout | por_top | 3.3 | 1 | 3.10076 | 7.60937e-10 | 7.75084e-10 | 3.3 |
| brownout | TPS3839K33 | 3.3 | 1 | 2.91557 | 3.3e-07 | 3.3e-07 | 3.3 |
| glitch | por_top | 2.97 | 0.2 | — | -4.50275e-08 | 5.36683e-10 | 2.97 |
| glitch | TPS3839K33 | 2.97 | 0.2 | — | 2.97 | 2.97 | 2.97 |

The post-return minimum covers 100 ns to 5.4997 ms after the rail returns.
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

## Reproduction

Use ngspice 47, gf180mcuD at open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`,
and TI's unmodified `TPS3839K33_TRANS.lib` (model Final 1.00, SHA-256
`b000c3256d3c1aa266e8a4068ce6b65f15b9186f63466a7fbd2f09f0bbe54018`).
The script enables PSpice compatibility for the vendor library. [TI model package SBVM235A](https://www.ti.com/lit/zip/SBVM235)

```sh
python3 ratification/market-key/comps/compare_por_dips.py /path/to/TPS3839K33_TRANS.lib
```
