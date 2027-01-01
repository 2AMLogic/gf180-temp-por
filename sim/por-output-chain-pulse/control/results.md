# Timer pulse width at the high-bias corner

FF / −40 °C / 2.97 V, 5 pF. The nominal arm draws 0.5 µA. The stress
arm draws three times that current in the production pulse bench.
For the 4.7× probe, a dependent source adds 1.7 times the measured
nominal current at the stress arm’s bias input. Both arms use the
production release waveform and its 1 V rising crossing.

- ngspice: `ngspice-47 : Circuit level simulation program`
- PDK: `gf180mcuD@f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`
- git: 4661d245cda1cb3ab81a067cb2f6843b7e91060f (clean apart from this experiment's own outputs)

| Netlist | Measured stress bias (µA) | Bias ratio | Nominal pulse (ms) | Stress pulse (ms) |
|---|---:|---:|---:|---:|
| schematic | 1.500 | 3.0× | 3.18278 | 1.19241 |
| schematic | 2.350 | 4.7× | 3.18278 | 0.79719 |
| extracted | 1.500 | 3.0× | 3.32575 | 1.24566 |
| extracted | 2.350 | 4.7× | 3.32576 | 0.83271 |
