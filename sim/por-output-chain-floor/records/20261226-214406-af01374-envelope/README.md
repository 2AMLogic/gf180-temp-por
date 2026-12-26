# Envelope 20261226-214406-af01374

`klt sim` report for `sim/por-output-chain-floor/` (schematic netlist) over
the 81-point PVT grid, graded against the ratified limit of
`por-reset-valid-floor` in `spec/target-spec.md`: `RESETn` valid-low,
V(`RESETn`) <= min(0.1 x VDD, 0.3 V) into the `por-reset-pulse` load, at
every point of a slow 0 V -> VDD ramp with `POR_RAW` held low. Deterministic
corners only; the row is `[CWC]`, so no Monte Carlo share applies.

Command: `python3 sim/run_corners.py por-output-chain-floor --envelope` (fleet
job `klt-sim-723418d9829e`, runner klt 0.10.0, ngspice 47). The client was klt
`0.10.13.dev246+g4d476428ea37` on open_pdks `f6eeac7d`; the runner read the
same models library (digest match) and the same PDK build (stamp match). One
earlier submit of the same request was refused on the fleet's shared vCPU
budget (`batch_no_capacity`, the 600 s capacity wait exhausted after six
launch attempts) and kept nothing. This job launched on its first attempt and
ran for 22 s. klt warned that the request's conservative serial bound (81
units at a 300 s timeout each) exceeds the fleet's 3600 s whole-job ceiling;
that bound is not a runtime estimate, and no corner took longer than 1.4 s.

All 81 corners pass. No corner errored and none is missing a value. No
corner carries a diagnostic, but the report carries two run-level warnings:

- `batch_ngspice_init_unverified`: the worker reported the requested
  `options.ngspice_init` contents, but its reports do not confirm that
  ngspice applied them.
- `process_leg_check`: the `typical` leg and the `res_ff`, `res_ss`,
  `bjt_ff` and `bjt_ss` legs produced bit-identical values for every finite
  measurement at each supply and temperature. klt notes they may not have
  been applied, unless the legs legitimately coincide. This envelope does not
  establish which, so these four legs add no demonstrated spread to the 81
  points.

**The ratio half is measured only where VDD > 1 mV.** `request.json` masks
every ratio measurement to zero at VDD <= 1 mV, where only the absolute
300 mV bound is checked. That bound does not imply V(`RESETn`) <= 0.1 x VDD
there, so this envelope is no evidence for the ratio half in that interval
(`design/por_output_chain.md` states the same limit).

| Spec row | Check | Limit | Binding corner | Value | Margin |
|----------|-------|-------|----------------|-------|--------|
| `por-reset-valid-floor` | `m_floor_ratio_porlow` | <= 0.1 | `sf`, 125 C, 2.97 V | 0.0055133619219 | 0.0944866380781 |
| `por-reset-valid-floor` | `m_floor_mv_porlow` | <= 300 mV | `ss`, -40 C, 2.97 V | 1.7399634099 mV | 298.2600365901 mV |

The two checks are the two halves of the row's valid-low bound, and they
bind at different corners, as the row says. `m_floor_ratio_porlow` is the
largest V(`RESETn`)/VDD over the ramp, counted where VDD is above 1 mV; its
maximum is 0.551 % at `sf_125c_2.97v`, where the off-state leakage through
the output pull-up is largest relative to the rail. `m_floor_mv_porlow` is
the largest V(`RESETn`) over the same ramp; its maximum is 1.74 mV at
`ss_-40c_2.97v`, the weakest pull-down drive. The minima are
0.0021199523652 at `fs_125c_2.97v` and 0.20697448271 mV at `ff_125c_2.97v`.

The ratio maximum is the same to every printed digit at the three `sf` /
125 C supplies and equals that of `m_floor_ratio_sub100mv`, which counts
only VDD below 100 mV: the ratio binds in the bottom of the ramp, where the
supplies do not differ. klt reports the 2.97 V corner of that tie. The
absolute maximum does depend on the supply (1.7399634099, 1.7386833403 and
1.7377523417 mV at `ss`, -40 C and 2.97, 3.30, 3.63 V), so `ss_-40c_2.97v`
binds it alone.

The deck's four other limited measurements pass as well and carry no row
tag. Two are DR-004's requirement that the below-floor pull-down is not
gated by `POR_RAW`: with `POR_RAW` driven to the rail, checked below 1.5 V,
`m_floor_ratio_porhigh` (<= 0.1) reads 0.0055133815151 at `sf_125c_2.97v`
and `m_floor_mv_porhigh` (<= 300 mV) 1.7399620549 mV at `ss_-40c_2.97v`,
within 2e-8 and 1.4e-6 mV of the `POR_RAW`-low readings at the same
corners. `m_floor_ratio_sub100mv` (<= 0.1) reads 0.0055133619219 at
`sf_125c_2.97v`. `m_iq_ramp_top_na` (<= 400 nA, a self-imposed ceiling, not
a spec row) reads at most 31.6276 at `ff_125c_3.63v` and at least 24.963 at
`ss_-40c_2.97v`. `m_vdd_top` is reported without a limit; it is the rail the
ramp reached, 2.97 V to 3.63 V.

## Agreement with `records/20260802-205904-bdc077d.md`

The same netlist and testbench: the testbench fragment this run includes
(`7c85cf2922a2…`) is the one the record lists, and the manifest the record
hashed (`c212a63fdde2…`) differs from the one this run read only in the two
check descriptions that now lead with the row reference, which is what makes
klt grade the two checks against the row. The stimulus, the limits, the
options and the analysis are unchanged. The record was run locally (ngspice
46, open_pdks `c6d73a35`). Compared corner by corner over all 81 points:

| Measurement | Largest difference | Points differing at the record's printed precision |
|-------------|--------------------|----------------------------------------------------|
| `floor_ratio_porlow` | 6.8e-7 | 7 of 81 |
| `floor_mv_porlow` | 5.45e-4 mV | 64 of 81 |
| `floor_ratio_porhigh` | 6.8e-7 | 6 of 81 |
| `floor_mv_porhigh` | 5.38e-4 mV | 63 of 81 |
| `floor_ratio_sub100mv` | 4.55e-9 | 0 of 81 |
| `iq_ramp_top_na` | 6e-5 nA | 10 of 81 |
| `vdd_top` | 0 | 0 of 81 |

Neither binding corner moved. The record's ratio maximum, 0.00551336 at
`sf_125c_2.97v`, is reproduced to 1.9e-9, and its absolute maximum, 1.74 mV
at `ss_-40c_2.97v`, to 3.7e-5 mV, which is the record's own rounding. The
two figures the spec row quotes, 0.551 % and 1.74 mV, are unchanged, and so
are both minima, to 2.4e-9 and 4.8e-7 mV. The grid spreads agree as well:
131.128 % against the record's 131.127 % on the ratio, 161.358 % on the
absolute floor and 23.814 % against 23.8139 % on the ramp current.

The largest relative difference on any limited measurement is 3.8e-4
(`floor_mv_porlow` at `tt_-40c_3.30v`). These readings are 0.2 mV to
1.74 mV, so that is a difference below one microvolt on a node that leakage
sets, against a margin of at least 298 mV. The largest difference on a
ratio is 6.8e-7, against a margin of at least 0.0945. The reading restricted
to the bottom of the ramp, `floor_ratio_sub100mv`, reproduces to 2e-6
relative at every corner. The fleet's ngspice build and PDK build differ
from the ones that produced the record.

## Scope

The envelope is the corner share of one cell: `por_output_chain` alone, on
a schematic netlist, under a quasi-static ramp from 0 V with a 500 nA
`IBIAS` that comes up with the rail between 1.5 V and 2.0 V. At every corner
it shows V(`RESETn`) <= 300 mV over the whole ramp and V(`RESETn`) <=
0.1 x VDD where VDD > 1 mV, with `POR_RAW` low; with `POR_RAW` driven to the
rail, it shows the same below VDD = 1.5 V. It does
not measure re-assertion after a brownout dip from live operation, which
the spec row re-attributes to `por-brownout` (DR-011). Post-layout
verification of the row is item 7's (`signoff/README.md`).
