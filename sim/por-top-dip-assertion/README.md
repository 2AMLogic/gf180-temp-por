# RESETn assertion on a falling supply

This bench measures the **first** POR_RAW and RESETn falling crossings through half of the instantaneous supply, after the released state is established. Each deck applies one dip from steady supply to 1.00 V, holds for 50 µs, then recovers at the same slew. Separate runs preserve the slower-edge measurements if a fast-edge crossing is missing. The load is 5 pF with zero DC load. [DR-039](../../spec/decision-records/DR-039-reset-only-comparator-enable.md)

## Input-matched control

The control replays the GF180 waveform from the [published comparison](../../ratification/market-key/comps/por-top-dips.md). Both exports start at RESETn = 3.30 V. The marker on each falling-edge plot is the first pad half-rail crossing. The right panels show the regenerated pulse through release. The vertical axis is the signal voltage. The annotated crossing voltage is VDD.

![Measured supply, bias validity, comparator and reset pin on the baseline and candidate](control/matched.png)

Reproduce from the repository root with ngspice and gf180mcuD. Matplotlib is needed only for the optional figure.

```sh
mkdir -p sim/.work/dr013
git show 1f91a7b539a4d275aa5aa3ae8a7f0e7a059aa0d1:design/netlist/por_top.spice > sim/.work/dr013/before.spice
python3 sim/por-top-dip-assertion/control/matched.py sim/.work/dr013/before.spice design/netlist/por_top.spice --plot sim/.work/dr013/matched.png
```

| Control provenance | Value |
|---|---|
| ngspice | 47 |
| gf180mcuD open_pdks | `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` |
| Model library SHA-256 | `f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24` |
| Baseline top netlist SHA-256 | `2810dc04bb17ac55f87d5d64bffd6858e6b12c42869c9118b50435ac3b7b5b2f` |
| Candidate top netlist SHA-256 | `f966573078b40a56e0d893306e6aa78fd5320a3bed838c0026c44b2ca825be7c` |

## The 0.3 ms edge

The 0.3 ms edge falls at 6.57 to 8.77 mV/µs, outside the 2.30 mV/µs envelope, so these readings are diagnostics. **On this edge the DR-039 pad never crosses half rail at 20 coordinates where the DR-038 schematic asserted POR_RAW on the recovery edge.** One of the 20 is replayed below: DR-038 holds the pad low for 10.93 ms there, and DR-039 gives no reset pulse.

Two single-point replays compare the schematics. Times are from the start of the dip, which falls for 300 µs and sits at 1.00 V until 350 µs.

| TT / 27 °C / 3.63 V | DR-038 | DR-039 |
|---|---|---|
| VREF before the dip / at valley end | 1.199 / 0.378 V | 1.199 / 0.378 V |
| BIAS_OK below half rail during the dip | no | no |
| First BIAS_OK crossing | 470.2 µs at 2.054 V, recovery | 470.3 µs at 2.054 V, recovery |
| First POR_RAW crossing | 470.5 µs at 2.056 V, recovery | 554.5 µs at 2.793 V, recovery |
| POR_RAW low for | 54.7 µs | 36.1 µs |
| First RESETn crossing | 559.4 µs at 2.835 V, recovery | 558.8 µs at 2.830 V, recovery |
| RESETn low for | 10.11 ms | 10.11 ms |

| TT / −40 °C / 3.30 V | DR-038 | DR-039 |
|---|---|---|
| VREF before the dip / at valley end | 1.198 / 0.560 V | 1.198 / 0.560 V |
| BIAS_OK below half rail during the dip | no | no |
| First BIAS_OK crossing | 510.5 µs at 2.231 V, recovery | 510.5 µs at 2.231 V, recovery |
| First POR_RAW crossing | 510.8 µs at 2.233 V, recovery | none |
| POR_RAW low for | 89.2 µs | n/a |
| First RESETn crossing | 614.4 µs at 3.027 V, recovery | none |
| RESETn low for | 10.93 ms | no reset pulse |

At both points the reference has collapsed by the valley while BIAS_OK still reads high, and neither schematic asserts during the dip. BIAS_OK first falls on the recovery edge. DR-038 passes that fall to POR_RAW. DR-039 ignores BIAS_OK while the pad is released. At the warm point the pad asserts at the same instant either way. At the cold point only DR-038 resets.

The `vdd_at_praw_b1_v` check in `por-top-brownout-spurious` compares the rail at the first POR_RAW crossing with 2.73 V, whichever edge the crossing is on. The two fleet records split as follows over the 81 coordinates. A crossing by 350 µs counts as in the dip.

| DR-038 check | DR-038 crossing | DR-039 check | DR-039 crossing | Coordinates |
|---|---|---|---|---:|
| fail | dip | fail | recovery | 2 |
| fail | dip | pass | dip | 20 |
| fail | dip | pass | recovery | 22 |
| fail | recovery | unmeasured | no crossing | 1 |
| pass | dip | fail | recovery | 1 |
| pass | dip | pass | recovery | 2 |
| pass | recovery | fail | recovery | 8 |
| pass | recovery | pass | recovery | 1 |
| pass | recovery | unmeasured | no crossing | 19 |
| unmeasured | no crossing | unmeasured | no crossing | 5 |

Of the 31 DR-038 passes, 28 are recovery-edge crossings. The nine passes DR-039 loses are the 8 + 1 rows graded fail on DR-039. On DR-039 the pad record has no crossing at 25 coordinates. DR-038 asserted POR_RAW at 20 of them: 18 at −40 °C, plus `ss_27c_3.30v` and `ss_27c_3.63v`. The DR-038 pad is measured only at the cold point above.

```sh
python3 sim/por-top-dip-assertion/control/fast_edge.py sim/.work/dr013/before.spice design/netlist/por_top.spice --corner tt --temp -40 --supply 3.30
python3 sim/por-top-dip-assertion/control/crossing_edge.py
```

## Deterministic PVT grids

The grid decks start the dip at 20 ms after the initial 1 ms power ramp. Each checks the released pad and comparator at onset. The report gives times in µs from dip onset and the actual falling slew in mV/µs, measured 100 µs into the linear edge.

| Manifest directory | Falling edge | Slew at 2.97 / 3.30 / 3.63 V (mV/µs) | In-envelope coordinates out of 81 |
|---|---:|---|---:|
| `testbench` | rail-dependent | 2.30 / 2.30 / 2.30 | 81 |
| `testbench-b1` | 0.3 ms | 6.57 / 7.67 / 8.77 | 0 |
| `testbench-b3` | 1 ms | 1.97 / 2.30 / 2.63 | 54 |
| `testbench-b6` | 3 ms | 0.657 / 0.767 / 0.877 | 81 |

A complete set of four grids contains 216 qualifying and 108 diagnostic observations. Grade each qualifying point on its completed row. Require a measured first pad crossing at VDD ≤2.63 V by the end of the valley, an actual below-half-rail sample before recovery, and a hold ≥1 ms from the final joint BIAS_OK/POR_RAW qualification to the first 1 V release. A missing crossing, partial/error row or unmatched runner models leaves the point unqualified. The same comparisons on a faster edge (`in_envelope=0`) describe its observed behavior. For example, at SS / −40 °C / 3.63 V on b3, the first pad crossing came 328 µs after the valley ended, at 1.862 V.

Submit each bench with its default full grid. For example, `python3 sim/run_corners.py por-top-dip-assertion/testbench-b3 --backend batch -j 1 --batch-launch-timeout 1800`. The historical three-edge comparator bench also runs as `por-top-brownout-spurious`. For regression comparisons use each original check at each original coordinate. The baseline IDs below are from the landed three-pin schematic.

| Reset-only bench | Baseline record |
|---|---|
| Threshold and hysteresis | [por-top-vth](../por-top-vth/records/20261231-042601-8f229ee.md) |
| Four ramps | [por-top-ramp-rate](../por-top-ramp-rate/records/20261231-112146-6a5e7f9.md) |
| Startup hold and asserted Iq | [por-top-release](../por-top-release/records/20261231-112146-6a5e7f9.md) |
| Qualifying brownout and recovery | [por-top-brownout-slew](../por-top-brownout-slew/records/20261231-112146-6a5e7f9.md) |
| Fast-edge diagnostic | [por-top-brownout](../por-top-brownout/records/20261231-124224-2b7ab6c.md) |
| Three historical edges | [por-top-brownout-spurious](../por-top-brownout-spurious/records/20261231-124245-2b7ab6c.md) |
| 300 ns glitch | [por-top-glitch](../por-top-glitch/records/20261231-043723-179120c.md) |
| Bias current sharing | [por-top-ibias-sharing](../por-top-ibias-sharing/records/20261231-053254-6387f91.md) |
