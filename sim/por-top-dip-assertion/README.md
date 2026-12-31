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
