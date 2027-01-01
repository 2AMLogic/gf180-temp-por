# DR-039 — Reset pulse qualification for the smaller timer capacitor

- **Status**: proposed
- **Date**: 2027-01-01
- **Proposed by**: Loom Doctor on [#942](https://github.com/2AMLogic/gf180-temp-por/issues/942)

## Context

The four timer plates in `por_output_chain` change from 28 × 28 µm to
21 × 28 µm. At FF / −40 °C / 2.97 V the reset-only assembly recovers to
2.8 V in 5.1947 ms after the deep 300 ns dip. The previous timer took
6.8829 ms. Reducing the charge needed to release reset also shortens
the pulse after a genuine brownout.
[Paired recovery and brownout control](../../sim/por-top-glitch/control/cdg942/results.md)

## Decision

Retain the ratified minimum of **1 ms from the release decision to the
deassertion edge** and the provisional 5 pF measurement load. The nominal
0.5 µA and triple-bias 1.5 µA cell tests still exercise the requirement.
A change in plate area changes the measured duration and must trigger
requalification against that floor.
[Reset pulse row](../target-spec.md#por-reset-pulse) ·
[Binding-corner decision](DR-009-por-reset-pulse-binding-corner.md)

The 4.2172 ms cell minimum and 4.74–16.28 ms assembly range in the spec
identify measurements of the four 28 × 28 µm plates. Keep them as the history
of the cited runs. For the 21 × 28 µm timer, the 81-corner fleet pulse envelope
measures minima of **3.182776 ms at nominal bias** and **1.192410 ms at triple
bias**, both at FF / −40 °C / 2.97 V. The standalone cell starts its clock at
the stepped release input. On the assembled path, use the final joint
`BIAS_OK` and `POR_RAW` decision after startup or a rated-slew brownout.
The fast-edge brownout diagnostic times from reset reassertion and measures
a different interval.
[Fleet pulse envelope](../../sim/por-output-chain-pulse/records/20270101-033711-9d69c2c-envelope/report.json) ·
[Cell pulse bench](../../sim/por-output-chain-pulse/testbench/tb.json) ·
[Assembly recovery bench](../../sim/por-brownout-slew/testbench-hold/tb.json)

## Bias margin

At the DR-009 binding corner the smaller timer produces a **1.19241 ms**
schematic pulse at triple bias and **1.24566 ms** on the extracted cell.
Increasing the stress arm to 2.35 µA (4.7× nominal) gives **0.79719 ms**
and **0.83271 ms**, respectively. The former 4.7× estimate therefore
overstates the high-side tolerance of this design. Use the measured 3×
stress point when discussing the resized timer. The crossing between those
two currents remains uncharacterized.
[Bias probe, replay decks and raw logs](../../sim/por-output-chain-pulse/control/results.md)

## Consequences

The fleet pulse envelope covers all 81 corners at nominal and triple
bias. Assembly qualification also requires startup and rated-slew recovery
hold checks on both tops. The 1 µs-edge brownout bench checks regenerated
pulses and chatter at the previously passing points. The
binding-corner probe explains the loss of high-bias margin. Grid-wide
signoff comes from the refreshed records and envelopes.
