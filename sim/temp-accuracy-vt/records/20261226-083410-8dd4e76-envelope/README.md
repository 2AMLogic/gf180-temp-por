# Envelope 20261226-083410-8dd4e76

`klt sim` report for `sim/temp-accuracy-vt/` (schematic netlist) over the
9 × 3 × 4 = 108-point grid (the 81 mandated points plus the 25 °C
trim-reference plane). It supplies the item 5 measurements for
`temp-vt-transfer`, `temp-accuracy-untrimmed`,
`temp-iq`, `por-iq` and `iq-total` in `spec/target-spec.md`. Deterministic
corners only; the Monte Carlo share of the `[3σ]` accuracy row is not covered
here.

Command: `python3 sim/run_corners.py temp-accuracy-vt --envelope` (fleet job
`klt-sim-3828f9139054`, runner klt 0.10.0, ngspice 47).

All 108 corners pass.

| Spec row | Measurement | Limit | Binding corner | Value | Margin |
|----------|-------------|-------|----------------|-------|--------|
| `temp-vt-transfer` | `vptat_v` | 0.9 to 2.1 V | `ff`, -40 C, 2.97 V | 1.003291 V | 0.103291 V |
| `temp-vt-transfer` | `vctat_v` | 0.4 to 0.85 V | `bjt_ff`, 125 C, 2.97 V | 0.4605074 V | 0.0605074 V |
| `temp-vt-transfer` | `vout_margin_v` | >= 0 V | `bjt_ff`, 125 C, 2.97 V | 0.2605074 V | 0.2605074 V |
| `temp-accuracy-untrimmed` | `terr_untrim_c` | -3 to 3 C | `ff`, 25 C, 2.97 V | -0.3347169 C | 2.6652831 C |
| per-point supply shift from nominal | `terr_supply_c` | -0.33 to 0.33 C | `res_ss`, 125 C, 2.97 V | -0.0893512 C | 0.2406488 C |
| `temp-iq` | `temp_iq_ua` | <= 20 uA | `ff`, 125 C, 3.63 V | 15.903167 uA | 4.096833 uA |
| `por-iq` | `iq_por_ua` | <= 3.0 uA | `ff`, 125 C, 3.63 V | 2.384693 uA | 0.615307 uA |
| `iq-total` | `iq_total_ua` | <= 21 uA | `ff`, 125 C, 3.63 V | 18.28786 uA | 2.71214 uA |

The envelope reproduces the figures the spec quotes from
`records/20260801-121458-660d016.md`, the same deck run locally: `PTAT`
1.003291–1.715992 V and `CTAT` 0.4605074–0.7823324 V, worst headroom margin
+260.5074 mV at `bjt_ff_125c_2.97v`, untrimmed error −0.3347…+0.0990 °C
(binding `ff_25c_2.97v`), per-point rail-extreme shift −0.0894…+0.0339 °C,
`por-iq` 0.6566694–2.384693 µA, `iq-total` 6.456521–18.28786 µA and `temp-iq`
5.7998516–15.903167 µA, the three currents binding at `ff_125c_3.63v` as the
rows predict. The only check that record failed, `iq_por_ua` against the
pre-DR-018 1.0 µA ceiling, is graded here against the spec table's current
3.0 µA target.

Three untagged liveness and sanity checks (both `RESETn` released-high
readings and `t_release_ms` within 1–25 ms) pass as well.

The PTAT readings also supply two item 5 model runs under
`signoff/evidence/model-run/`. The trim model uses each group's 25 °C
reference. The supply-sensitivity model uses the peak-to-peak shift over
all three rails at each process and temperature. Its maximum is 0.1216104 °C
at `res_ss`, 125 °C, against the 0.33 °C full-window limit. The original
`terr_supply_c` tag above measures only the shift from nominal.

## Agreement with `records/20260801-121458-660d016.md`

The same netlist and testbench, run locally (ngspice 46, open_pdks
`c6d73a35`). The per-corner `vptat_v` readings agree to the precision the
envelope carries: the 25 °C gain-trim model applied to this report and to
that record's committed raw logs gives the same 81 trimmed errors to the last
digit (−0.3464…+0.8466 °C). The fleet's ngspice build and PDK build differ
from the ones that produced the record.
