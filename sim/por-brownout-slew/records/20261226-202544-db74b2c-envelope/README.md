# Envelope 20261226-202544-db74b2c

`klt sim` report for `sim/por-brownout-slew/` (schematic netlist) over the
81-point PVT grid, graded against the ratified limit of `por-brownout` in
`spec/target-spec.md`: clause (c)'s 2.30 mV/µs rung, the 1.0 V / 50 µs dip.
Deterministic corners only; the row is `[CWC]`, so no Monte Carlo share
applies.

Command: `python3 sim/run_corners.py por-brownout-slew --envelope` (fleet job
`klt-sim-7203b59ef08a`, runner klt 0.10.0, ngspice 47). The client was klt
`0.10.13.dev232+ge26fc8916324` on open_pdks `f6eeac7d`; the runner read the
same models library (digest match) and the same PDK build (stamp match). Two
earlier submits of the same request were refused on the fleet's shared vCPU
budget (`batch_no_capacity`, the 600 s capacity wait exhausted) and kept
nothing; this job waited 171 s over three launch attempts and ran for 35 s.

All 81 corners pass.

| Spec row | Limit | Binding corner | Value | Margin |
|----------|-------|----------------|-------|--------|
| `por-brownout` | `resetn_ratio_min_in_dip` <= 0.1 | `fs`, -40 C, 3.63 V | -3.630624e-07 | 0.10000036 |

`m_resetn_ratio_min_in_dip` is the row's own measurement: the minimum of
`RESETn`/VDD over the dip window, which must reach the spec's valid-low ratio
bound (<= 0.1 x VDD, `por-reset-valid-floor`) inside the dip at the ratified
falling slew. The maximum binds at `fs_-40c_3.63v`; the minimum is
-7.922784e-07 at `ss_-40c_2.97v`, the corner the row names for re-assertion.
Every reading is within 8e-7 of zero, five orders of magnitude under the
bound: `RESETn` reached valid-low at least once during the dip at every corner.
A window minimum does not show that it stayed there. The window runs from
20 ms, where the rail begins to fall (`RESETn` is released at 19.9 ms), to
the end of the dwell.

The deck's four other limited measurements pass as well and carry no row
tag: `m_resetn_pre_dip_v` (>= 2.8 V, minimum 2.96999 V at `ff_125c_2.97v`),
`m_vdd_dip_v` (<= 1.05 V, 1.0 V), `m_bias_ok_ratio_min_in_dip` (<= 0.5,
maximum -2.979482e-07 at `ff_27c_3.63v`) and `m_resetn_ratio_min_overall`
(<= 0.15, maximum -3.630624e-07 at `fs_-40c_3.63v`). `m_por_raw_ratio_min_in_dip`
and `m_resetn_floor_in_dip_mv` are reported without limits. klt recorded one
informational diagnostic, `dc_homotopy_recovery`, at 15 corners. No corner
errored and none is missing a value.

## Agreement with `records/20260811-211339-551a860.md`

The same netlist and testbench, run locally (ngspice 46, open_pdks
`c6d73a35`). Compared corner by corner over all 81 points:

| Measurement | Largest difference | Points differing at 6 significant figures |
|-------------|--------------------|-------------------------------------------|
| `resetn_pre_dip_v` | 4e-6 V (rounding) | 0 |
| `vdd_dip_v` | 0 | 0 |
| `bias_ok_ratio_min_in_dip` | 1.42e-5 | 81 |
| `resetn_ratio_min_in_dip` | 7.87e-8 | 81 |
| `por_raw_ratio_min_in_dip` | 4.49e-4 | 81 |
| `resetn_ratio_min_overall` | 7.87e-8 | 81 |
| `resetn_floor_in_dip_mv` | 1.24e-8 mV | 37 |

The record's binding corner for the tagged check, `fs_-40c_3.63v` at
-3.619282e-07, is reproduced to 1.1e-9, and its minimum at `ss_-40c_2.97v`
(-7.717227e-07) to 2.1e-8. The ratio readings are of order 1e-7 to 1e-3, so the last column counts
digits of noise. The largest difference on any limited measurement is 1.42e-5
(`bias_ok_ratio_min_in_dip`), against a margin of at least 0.05; the 4.49e-4
in the table is on `por_raw_ratio_min_in_dip`, which has no limit. The fleet's
ngspice build and PDK build differ from the ones that produced the record.

## Scope

The envelope measures qualifying-dip re-assertion: `RESETn` reaches valid-low
inside a dip that meets all three clauses of the row. It does not measure the
voltage `POR_RAW` asserts at, which is where the sub-boundary findings sit.
`sim/por-brownout-spurious/` (DR-013) records `POR_RAW` asserting above
`VPOR-uparrow,max` at 74 of 81 corners for a 2.30 mV/µs dip, and
`sim/por-glitch/` (DR-014) the 0/81 answer to a 300 ns VDD-level glitch. Both
stand as recorded and neither is relaxed here. Post-layout verification of
this row is item 7's (`signoff/README.md`).
