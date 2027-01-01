# Shallow supply dip on `por_top`

`ngspice-47 : Circuit level simulation program`, gf180mcuD at open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`.
The schematic drives 5 pF on RESETn. Both edges have magnitude 2.30 mV/µs.
The delay is the first falling crossing of min(0.1 × VDD, 0.3 V) on
RESETn relative to the falling 2.22 V crossing on VDD. Negative values
mean reset asserted early. Excess is RESETn minus that limit.

| Corner | Pre-dip RESETn (V) | Valley (V) | Time below 2.22 V (µs) | VDD at valid low (V) | Delay (µs) | Peak excess below 2.22 V (V) | Final RESETn (V) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `tt_27c_3.30v` | 3.3 | 2.219 | 30 | 3.09344 | -379.80 | -0.2219 | 3.3 |
| `res_ss_125c_2.97v` | 2.97 | 2.219 | 30 | 2.79793 | -251.30 | -0.2219 | 2.97 |
