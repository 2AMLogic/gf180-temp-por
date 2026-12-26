# Envelope 20261226-070002-6a24478

`klt sim` report for `sim/por-ramp-rate/` (schematic netlist) over the 81-point
PVT grid, graded against the ratified limits of `por-ramp-rate` in
`spec/target-spec.md`. Deterministic corners only; the Monte Carlo share of
this row is not modelled here (the row is `[CWC]`).

Command: `python3 sim/run_corners.py por-ramp-rate --envelope` (fleet job
`klt-sim-d4274e336f5b`, runner klt 0.10.0, client klt 0.10.13.dev46, ngspice 47).

All 81 corners pass.

| Spec row | Measurement | Limit | Binding corner | Value | Margin |
|----------|-------------|-------|----------------|-------|--------|
| `por-ramp-rate` | `vddrel_1vs_v` | 2.47 to 3.7 V | `bjt_ff`, 125 C, 3.3 V | 2.572292 V | 0.102292 V |
| `por-ramp-rate` | `vddrel_1mvs_v` | 2.47 to 3.7 V | `tt`, -40 C, 3.63 V | 3.63 V | 0.07 V |
| `por-ramp-rate` | `resetn_at_1v_1vs_mv` | max 300 mV | `sf`, 125 C, 2.97 V | 4.34e-06 mV | 299.999996 mV |

The row is one claim over four ramp rates (1 V/s, 10 V/s, 0.1 V/µs and 1
V/µs), each with its own release, chatter and low-rail checks. Three
measurements carry the `spec_row` tag -- the two rate endpoints' "no early
release" reading (`vddrel_*_v` >= VPOR↑,min = 2.47 V) and the 1 V/s
"RESETn low from 0 V" probe -- because those are the measurements the
request's manifest leads with the row reference. The other seventeen limited
measurements (the two inner rates, the four `chatter_*_us` <= 1 ns
"released once and only once" checks, the remaining `resetn_at_*` low-rail
probes and the `t_release_*` liveness guards) are graded on the same
corners against the same deck and pass as well; `chatter_*` is 0.0 µs at
every corner and rate.

## Agreement with `records/20260802-205904-bdc077d.md`

The same netlist and testbench, run locally (ngspice 46, open_pdks
`c6d73a35`). The envelope reproduces the figures the spec quotes from that
record: `vddrel_*` >= 2.572 V at every point (envelope minimum 2.572292 V,
`bjt_ff_125c_3.30v` at 1 V/s), `chatter_* = 0` everywhere, and
`t_release_*` present at every point. Over the 54 corners whose ids the two
runs spell alike, the release instants differ by at most 0.16 % relative
and the release-rail readings by at most 0.06 %; `vddrel_1mvs_v` and all
`chatter_*` agree exactly. The fleet's ngspice build and PDK build differ
from the ones that produced the record.

## Status of the row

The envelope covers the row's own criterion at both endpoints and one
decade inside each, as the row's "Measured" text describes it. The row's
`pending #1` status is carried by the separate, architecture-level
starved-loop window question named in the same text; a passing envelope
does not settle it.
