# Full-macro area trials

The smallest of three trials of `temp_por_top` occupies **360,607.50 µm²**.
It saves 37.3% of the landed footprint and still needs 7.21 times the
50,000 µm² wave-1 allocation. The request for ratification is in
[DR-038](../../../spec/decision-records/DR-038-full-macro-area-trials.md).

## Footprint

All four streams contain the temperature sensor, the three always-on POR
cells, their rails, routing, perimeter ring and domain moat. Each has five
labelled pins and no pad cells. These are measurements of the assembled
bounding box under [DR-022](../../../spec/decision-records/DR-022-area-post-layout-measurement.md).
Margin is 50,000 minus the measured area. The pinned `klt economy` verdict
is `fail` for every row.

| Trial | Width × height (µm) | Area (µm²) | Margin (µm²) | Top GDS SHA-256 |
| --- | ---: | ---: | ---: | --- |
| Landed baseline | 954.5 × 602.5 | 575,086.25 | −525,086.25 | `029d3c25486b9c50f76b83d09d67cb12d212376e4f182a416fbd78fd87af76b2` |
| Sensor fold | 954.5 × 532.5 | 508,271.25 | −458,271.25 | `1244d1e8f874d77a794c359bfade8190df1d514f12996ff424d4a9d287123ba2` |
| Divider | 843.5 × 465.0 | 392,227.50 | −342,227.50 | `3600c5dfe732269c19cf25824ef88e274de62ab5dec01a6a43952bf584aa9258` |
| High-sheet | 775.5 × 465.0 | 360,607.50 | −310,607.50 | `c4c6fc1f53434b9443542bba8437157058d00af13735b68d1b6609fcba4ede95` |

The patches are cumulative. Each rail and perimeter move keeps the DR-033
clearance checks enabled.

- **Sensor fold.** Shorten the sensor bank's maximum series leg from 120 to
  68 µm and lower the field origin from 62 to 40 µm east of the MOS rows.
  The MiM plate stays at its original location. More series legs make the
  cell wider, but they fit in the existing band beside the sensor. The top
  rail and perimeter move down 70 µm.
- **Divider.** Halve both drawn dimensions of the three POR divider
  resistors and refold the bias bank at a 200 µm ceiling. Lift the shorter POR
  cells towards the moat, place the output chain below the comparator and
  move the trunks, seam ties and right boundary to follow. The bias bank
  uses more width in exchange for height.
- **High-sheet.** Also halve both dimensions of the four bias resistors,
  with a 182 µm leg ceiling. The second POR column can move west by 68 µm.
  Use the standalone high-sheet masks in both assembled cells. Move the
  settle-tap head to clear its neighbouring risers and draw each inter-leg
  poly turn a full 1 µm wide. Common drawn L/W preserves the nominal square
  count. Series heads, model end corrections and interconnect R/C can still
  change circuit behavior.

Disjoint contributors from `layout/area_breakdown.py`, rounded to the
nearest µm². The instance rows include spacing inside each cell.

| Contributor (µm²) | Baseline | Sensor fold | Divider | High-sheet |
| --- | ---: | ---: | ---: | ---: |
| Temperature — `temp_core` | 121,310 | 92,275 | 92,275 | 92,275 |
| POR — `bias_core` | 125,098 | 125,098 | 96,844 | 80,939 |
| POR — `por_comparator` | 73,819 | 73,819 | 29,313 | 29,313 |
| POR — `por_output_chain` | 24,025 | 24,025 | 24,025 | 24,025 |
| Rails | 6,594 | 6,594 | 5,817 | 5,341 |
| Perimeter and seam | 15,347 | 14,717 | 12,944 | 12,230 |
| Top routing | 3,257 | 3,195 | 2,853 | 2,717 |
| Floorplan whitespace | 205,636 | 168,547 | 128,156 | 113,767 |

## Physical limits

The shipped schematic alone calls for **50,526.340 µm² of resistor body**.
Intersecting Poly2 (30/0), SAB (49/0) and RES_MK (110/5) in the assembled
GDS gives exactly the same figure as summing W × L over its resistor
cards. Distinct bodies occupy disjoint regions of the same Poly2 layer.
This proves that preserving their shipped dimensions precludes a 50,000 µm²
macro even with free routing and zero spacing.

| Marked resistor body (µm²) | Baseline | Sensor fold | Divider | High-sheet |
| --- | ---: | ---: | ---: | ---: |
| Temperature ladder and other sensor resistors | 8,668.000 | 8,668.000 | 8,668.000 | 8,668.000 |
| POR bias bank | 10,975.000 | 10,975.000 | 10,975.000 | 2,743.750 |
| POR sense divider | 30,883.340 | 30,883.340 | 7,720.835 | 7,720.835 |
| **Total** | **50,526.340** | **50,526.340** | **27,363.835** | **19,132.585** |

At fixed drawn L/W the 1 µm high-sheet legs reach the foundry width floor
(`gf180mcuD/libs.tech/klayout/tech/drc/rule_decks/hres.rb`, HRES.2).
Three iterations of the high-sheet layout illustrate the limits at that
width. Each measured 775.5 × 465.0 µm, or 360,607.50 µm², with a margin
of −310,607.50 µm² under the same footprint command.

| Rejected geometry | Observed failure | Top GDS SHA-256 |
| --- | --- | --- |
| Settle-tap offset of 1.25 µm | One curated `metal1.space.1` marker at a 0.07 µm head-to-riser gap | `8bd604d54e6cde3e1352c30210e75f21145c08dd0720377a1291bdd990aa1a69` |
| Move the head to 0.65 µm and retain the original turn | The overlap into the legs left 0.9 µm of poly across the gap. The native deck found 16 HRES.2 markers. | `e1b32e648afd41769cb71e7d323a77b957edc452321c32ec7113571984147f0e` |
| Widen the turn by 0.1 µm towards the body | The native deck found 32 SB.12 markers at the inside corners. | `01bc19d1b167924c4beaaa5c202a46c9de14f7682eac2af49644a2d4a2492155` |

Extending the turn away from the body passed both native rules and kept
the tap clear. The 2 µm sensor legs share a 3 µm pitch. Their 0.3 µm
Pplus enclosure on each side already leaves exactly the 0.4 µm PP.2 space.
Shortening the legs further also leaves the five-row PNP array in the same
band. In `build_cells.py`, `_Q_GRID`, `_Q_PITCH` and
`PNP_COLLECTOR_OUTER_UM` give four 14 µm pitches plus a 13.28 µm
unit envelope, spanning 69.28 µm.
The array reaches y = 107.640 µm, only 0.975 µm below the sensor's top
edge. Even a zero-height resistor bank would save less than 1 µm in
sensor height with that array in place.

The four high-sheet instance boxes still occupy **226,552 µm²** before
any top-level clearance. The sensor box and the bias box each exceed
the whole allocation. Further reducing only the divider or closing
assembly gaps cannot make these cells fit. These bounds apply to the
specified geometries. A different device sizing or internal arrangement
requires its own layout and measurements.

## Layout and electrical checks

The curated deck found zero violations in all four assemblies. All GDS
vertices passed the 0.005 µm grid check. The extracted top matched the
golden reference in each trial. The topology, device-parameter and
passive-parameter corruptions each produced an LVS mismatch (exit 3).
The same three `device.geometry_not_compared` findings apply to all four
LVS comparisons.

| Top-cell check | Baseline | Sensor fold | Divider | High-sheet |
| --- | ---: | ---: | ---: | ---: |
| Matched devices / nets / pins | 239 / 136 / 5 | 265 / 162 / 5 | 277 / 174 / 5 | 261 / 158 / 5 |
| Native DRC markers / rule categories with findings | 2,229 / 18 | 2,229 / 18 | 246 / 15 | 134 / 12 |

The 134 remaining high-sheet markers match the baseline count in each
category. There are 110 CO.6a, two CO.7, eight MIMTM.10, six MT.1 and
eight die-level density findings. The native M2.2b control changed from
zero on each unmodified stream to one on its planted shape. See the
[baseline native triage](../../native-drc-triage.md).

Both endpoints use ngspice 47 on GDS-derived netlists. The assembled
extracts include first-order interconnect R/C on 136/136 baseline nets
and 158/158 high-sheet nets. The exporter restores nine schematic
body or plate connections in each assembly, as described in its
`layout/postlayout/AUDIT.md`. Both standalone POR comparator runs passed
all 81 corners. Both sensor runs passed all 216 corners. The refold
consumed 1.75 °C of the worst absolute error margin against the sensor
designer bench's ±3 °C check.

| Standalone measurement (min … max) | Baseline | High-sheet |
| --- | ---: | ---: |
| Comparator rising threshold (V) | 2.59433 … 2.60091 | 2.59328 … 2.59866 |
| Comparator falling threshold (V) | 2.44211 … 2.44627 | 2.44399 … 2.44839 |
| Comparator hysteresis (mV) | 150.663 … 155.514 | 147.932 … 151.854 |
| Sensor untrimmed systematic error (°C) | −0.365 … +0.326 | +0.978 … +2.120 |
| Sensor enabled current (µA) | 8.087 … 16.085 | 8.098 … 16.127 |

On the assembled `por-vth` bench, both endpoints passed all 81
process, temperature and supply combinations at the existing thresholds.

| Assembled measurement (min … max) | Baseline | High-sheet |
| --- | ---: | ---: |
| Rising threshold (V) | 2.58161 … 2.62948 | 2.57902 … 2.62708 |
| Falling threshold (V) | 2.39783 … 2.44318 | 2.39717 … 2.44256 |
| Hysteresis (mV) | 169.028 … 215.707 | 167.196 … 213.265 |

The assembled `temp-accuracy-vt` bench exercised nine process corners
at −40, 25, 27 and 125 °C and 2.97, 3.30 and 3.63 V. Both endpoints
completed all 108 simulations. The [DR-037](../../../spec/decision-records/DR-037-temp-trim-row-graded-on-shipped-strap.md)
code-32 reduction found a **new deterministic temperature regression**.
The high-sheet assembly missed the ±1.5 °C limit at 19 corners. Its
largest error was +2.0582 °C at `res_ff_125c_3.63v`. The shipped
assembly passed that check at all 108 corners.

| Assembled temperature and current | Baseline | High-sheet |
| --- | ---: | ---: |
| Code-32 signed error (°C) | −0.5071 … −0.1036 | +0.8087 … +2.0582 |
| Within the ±3 °C untrimmed window | 108/108 | 108/108 |
| Within the ±1.5 °C code-32 window | 108/108 | 89/108 |
| Supply groups within 0.33 °C peak-to-peak | 36/36 | 36/36 |
| POR quiescent current (µA) | 0.655 … 2.373 | 0.640 … 2.320 |
| [`por-iq`](../../../spec/target-spec.md#por-iq) <3.0 µA, standard PVT points | 81/81 | 81/81 |

The `por-iq` row is graded by `sim/por-iq/analyze_por_iq.py` against the
<3.0 µA limit of
[DR-018](../../../spec/decision-records/DR-018-por-iq-recost.md). Peak
current on those 81 points was 2.373200 µA on the baseline and
2.319862 µA on the high-sheet trial. The post-layout temperature bench
itself returns `FAIL` for both assemblies because its manifest still
carries the withdrawn 1.0 µA check. That legacy check fails at the same
75 of 108 corners and is not the specification grade. All other direct
checks in that bench passed. The code-32 result above is a separate reduction
of the same raw PTAT readings. Both accuracy rows also retain the
[existing mismatch failure](../../../spec/decision-records/DR-029-temp-accuracy-mismatch-not-met.md).
These sweeps measure deterministic corner behavior.

The intermediate divider layout mixes 1 and 2 µm widths of the same
high-sheet model. Physical extraction and LVS succeed. The top-level
SPICE exporter rejects this combination because it restores one width
per extracted resistor class.

## Reproduce

The source revision for every row is
`86a0badfe6c9bb8ab310084ce3fb00ded60ec237`. Use xschem 3.4.7, the
gf180mcuD PDK at open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`,
KLayout 0.30.12 and the [pinned klt 0.8.0 deck](../../toolchain.json).
Set `PDK_ROOT` to the parent of `gf180mcuD` if it is outside the default
PDK library. Run from the repository root. Each trial needs a new output
directory. Allow roughly 1.1 GB for the four extracted source trees.

```sh
uv venv .venv-area
uv pip install --python .venv-area/bin/python klayout-tools==0.8.0 klayout==0.30.12
. .venv-area/bin/activate
study=layout/studies/full-macro-area
out="$PWD/.snapshots/full-macro-area"
mkdir -p "$out"
bash "$study/evaluate.sh" baseline    "$out/baseline"
bash "$study/evaluate.sh" sensor-fold "$out/sensor-fold"
bash "$study/evaluate.sh" divider     "$out/divider"
bash "$study/evaluate.sh" high-sheet  "$out/high-sheet"
```

Each invocation extracts the measured revision into the named directory.
For a candidate it applies the input patches, exports the schematics,
builds the GDS and reference, refreshes the parasitic extracts and runs
the full layout checks. The disjoint area partition is in
`layout/reports/area-breakdown.md` in that directory. The underlying
footprint commands, from any trial directory, are

```sh
gds=layout/cells/temp_por_top.gds
sha256sum "$gds"
klt stats "$gds" --format json
klt economy "$gds" --top temp_por_top --budget-um2 50000 --format json
```

To reproduce the native results, run `python3 layout/native_drc.py` in
each trial directory. For the two endpoint electrical comparisons, run
the following from each of `"$out/baseline"` and `"$out/high-sheet"`
with ngspice 47 on PATH. The corner harness prints per-point values and
the check summary. The high-sheet trial has no production PEX run.

```sh
python3 layout/postlayout.py
benches="por-comparator-designer-check temp-core-designer-check por-vth temp-accuracy-vt"
python3 sim/build_tb.py $benches
for bench in $benches; do
    python3 sim/run_corners.py "sim/$bench/testbench-postlayout" --backend local --no-write -j 4
done
```

To apply the shipped-strap criterion and the POR current limit, expose
the temporary raw logs to the existing DR-037 and `por-iq` graders. In a fresh trial tree with one run of the
assembled temperature bench, execute

```sh
for run in sim/.work/temp-accuracy-vt/*; do
    id=$(basename "$run")
    ln -s "$PWD/$run" "sim/temp-accuracy-vt/corners/$id"
    python3 sim/temp-accuracy-vt/analyze_derived.py "$id"
    python3 sim/por-iq/analyze_por_iq.py "$id"
done
```
