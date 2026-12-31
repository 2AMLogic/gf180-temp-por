# Three-pad response at the DR-017 valley depths

`ngspice-47 : Circuit level simulation program`, gf180mcuD at open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`.

The assembled schematic drives 5 pF. Each excursion has 100 ns falling and
rising edges and a 100 ns dwell. DR-017 classifies a regenerated reset by
RESETn falling below 1.65 V from 100 µs after rail recovery through 30 ms.

| Corner | Pre-dip RESETn (V) | Measured valley (V) | Minimum RESETn in window (V) | Regenerated reset |
|---|---:|---:|---:|---|
| `tt_27c_3.30v` | 3.3 | 0.5 | -1.58655e-06 | yes |
| `tt_27c_3.30v` | 3.3 | 0.65 | 3.3 | no |
| `ss_125c_2.97v` | 2.97 | 0.5 | -4.41636e-06 | yes |
| `ss_125c_2.97v` | 2.97 | 0.65 | 2.97 | no |
