# Envelope 20261225-132634-9a4235b

`klt sim` report for `sim/por-vth/` (schematic netlist) over the 81-point PVT
grid, graded against the ratified limits of `por-vth-rise`, `por-vth-fall` and
`por-hysteresis` in `spec/target-spec.md`. Deterministic corners only; the
Monte Carlo share of these rows is not covered here.

Command: `python3 sim/run_corners.py por-vth --envelope` (fleet job
`klt-sim-adddd899694c`, runner klt 0.10.0, ngspice 47).

All 81 corners pass.

| Spec row | Limit | Binding corner | Value | Margin |
|----------|-------|----------------|-------|--------|
| `por-vth-rise` | 2.47 to 2.73 V | `bjt_ss`, 27 C, 2.97 V | 2.630008 V | 0.099992 V |
| `por-vth-fall` | 2.22 to 2.63 V | `bjt_ss`, 125 C, 2.97 V | 2.450916 V | 0.179084 V |
| `por-hysteresis` | 100 to 250 mV | `ss`, -40 C, 3.30 V | 206.847 mV | 43.153 mV |

The thresholds barely move with supply, so the supply named for a binding
corner is one of a near tie.

## Agreement with `records/20260811-125410-c8a41a4.md`

The same netlist, run locally. Compared corner by corner over all 81 points:

| Measurement | Largest difference | Points differing at 6 significant figures |
|-------------|--------------------|-------------------------------------------|
| `vpor_rise_v` | 5e-6 V (rounding) | 0 |
| `vpor_fall_v` | 5e-6 V (rounding) | 0 |
| `v_hys_mv` | 0.001 mV | 13 (last digit) |
| `v_hys_guard_mv` | 0.003 mV | 20 |
| `v_hys_rate_guard_delta_mv` | 0.003 mV | 27 |

The other measurements agree to within 0.001 in their own unit. The fleet's
ngspice build differs from the one that produced the record.
