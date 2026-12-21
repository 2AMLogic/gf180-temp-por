### Part A — crossing time at the stress bias (µs), local record vs batch (`smoke`)

| point | schematic local | schematic batch | Δ rel | postlayout local | postlayout batch | Δ rel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `ff_125c_3.63v` | 10.25 | 10.25 | +0.000% | 6.14 | — | — |
| `ss_-40c_2.97v` | 22.42 | 22.42 | +0.000% | 20.77 | — | — |

### Part A — crossing time at the nominal bias (µs)

| point | schematic local | schematic batch | Δ rel | postlayout local | postlayout batch | Δ rel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `ff_125c_3.63v` | 2.01 | 2.01 | +0.000% | 1.28 | — | — |
| `ss_-40c_2.97v` | 4.41 | 4.41 | +0.000% | 4.17 | — | — |

### Part B — finite-width ladder at the stress bias (`trips` = `PGDG` reaches 1.0 V inside the dip)

| netlist | point | Part A crossing local / batch (µs) | 10 µs | 15 µs | 20 µs | 25 µs | 30 µs | 35 µs | 40 µs | 50 µs |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `schematic` | `ss_-40c_2.97v` | 22.42 / 22.42 | 2.97 V / 2.97 V | 2.97 V / 2.97 V | 2.90 V / 2.90 V | **trips** (0.03 V) / **trips** (0.03 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) |
| `schematic` | `ff_125c_3.63v` | 10.25 / 10.25 | 2.06 V / 2.06 V | **trips** (0.07 V) / **trips** (0.07 V) | **trips** (0.03 V) / **trips** (0.03 V) | **trips** (0.02 V) / **trips** (0.02 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.01 V) / **trips** (0.01 V) | **trips** (0.00 V) / **trips** (0.00 V) | **trips** (0.00 V) / **trips** (0.00 V) |

