# Envelope 20261226-082618-8dd4e76

`klt sim` report for `sim/por-output-chain-pulse/` (schematic netlist) over
the 81-point PVT grid, graded against the ratified limit of `por-reset-pulse`
in `spec/target-spec.md`. Deterministic corners only; the row is `[CWC]`, so
no Monte Carlo share applies.

Command: `python3 sim/run_corners.py por-output-chain-pulse --envelope` (fleet
job `klt-sim-fdfb0eb83012`, runner klt 0.10.0, ngspice 47).

All 81 corners pass.

| Spec row | Limit | Binding corner | Value | Margin |
|----------|-------|----------------|-------|--------|
| `por-reset-pulse` | >= 1 ms | `ff`, -40 C, 2.97 V | 4.217201 ms | 3.217201 ms |

`tpulse_1x_ms` is the row's own measurement: RESETn asserted for at least
1 ms after the release condition, read on the deassertion edge into the 5 pF,
no-DC-load measurement load at the DR-005 nominal 0.5 µA IBIAS. The minimum
binds at `ff_-40c_2.97v`, the corner DR-009 measured (not the generic
fast-timer corner), and the maximum is 7.755052 ms at `ss_125c_3.63v`. The
row ratifies no maximum; the run's own max column is the figure the row asks
to record.

The deck's six other limited measurements pass as well and carry no row tag:
the 3x-IBIAS stress arm of the same pulse (`tpulse_3x_ms` >= 1 ms, minimum
1.579847 ms at the same corner), the cell's asserted and released draw
(<= 400 nA each, a self-imposed ceiling, not a spec row), the no-early-release
probe and the two released-high levels.

## Agreement with `records/20260802-205904-bdc077d.md`

The same netlist and testbench, run locally (ngspice 46, open_pdks
`c6d73a35`). Over the 54 corners whose ids the two runs spell alike, every
measurement agrees to within 4.3e-6 relative -- the sixth significant figure
-- and `tpulse_1x_ms` reproduces the record's 4.2172 ms minimum at
`ff_-40c_2.97v`, the figure the spec quotes. The fleet's ngspice build and
PDK build differ from the ones that produced the record.
