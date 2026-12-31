# DR-038 — Retain the unmet full-macro area grade

**Proposed for operator ratification, 2026-12-31.** Issue #938.

## Decision requested

Keep the wave-1 allocation at **50,000 µm²** and grade the landed
`temp_por_top` at **575,086.25 µm², unmet**. Accept the three full-macro
trials as evidence for the next internal layout or circuit redesign. The
smallest trial measured **360,607.50 µm²**, 310,607.50 µm² over budget.
The production layout and its signoff inputs stay at the landed revision.
Changing the allocation requires a separate operator decision.
[Area specification](../target-spec.md#area) ·
[Trial measurements, checks and reproduction](../../layout/studies/full-macro-area/README.md)

## Basis

At the shipped resistor sizes, the union of the marked Poly2 bodies in
the full GDS is 50,526.34 µm². It agrees with the independent schematic
W × L sum. Removing every clearance would still leave the resistors
alone over budget. Refolding the temperature ladder saved 66,815 µm²
of footprint while retaining these dimensions.

Narrowing the three divider resistors and then all seven high-sheet
resistors to the 1 µm HRES.2 minimum reduced their combined marked
body to 10,464.585 µm². The smallest assembly's sensor and POR instance
boxes still total 226,552 µm². Achieving the allocation requires
changes inside both domains. These measurements bound the tested
geometries.
[DR-022 measurement convention](DR-022-area-post-layout-measurement.md) ·
[DR-033 floorplan clearances](DR-033-compact-floorplan-and-lease-whitespace.md)

On the assembled temperature bench, the smallest trial also lost
deterministic accuracy on the fixed code-32 strap. The landed assembly
was within ±1.5 °C at 108/108 corners. The trial met that limit at
89/108 and reached +2.0582 °C. Both assemblies passed all 81 POR
threshold corners. Both met the <3.0 µA POR quiescent-current limit at
81/81 standard PVT points, peaking at 2.373200 µA on the baseline and
2.319862 µA on the smallest trial. The post-layout temperature bench
still carries the withdrawn 1.0 µA check, which fails at the same 75 of
108 corners on both.
[DR-037 fixed-strap criterion](DR-037-temp-trim-row-graded-on-shipped-strap.md) ·
[DR-018 current limit](DR-018-por-iq-recost.md)

## Signoff consequence

These experimental GDS streams serve the area comparison. The landed
GDS retains its own measurement and its hash-specific outstanding PEX
rerun under #861. A future production layout needs fresh GDS-bound
electrical, PEX and signoff evidence.
