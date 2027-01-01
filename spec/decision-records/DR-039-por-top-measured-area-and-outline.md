# DR-039: `por_top`'s measured area, outline and pin sides

- **Status**: proposed
- **Date**: 2027-01-01
- **Decided by**: Loom Builder, on
  [#836](https://github.com/2AMLogic/gf180-temp-por/issues/836) (part of
  [#834](https://github.com/2AMLogic/gf180-temp-por/issues/834))

## Context

[DR-038](DR-038-reset-only-top-cell.md) added the reset-only cell `por_top`
as a schematic. It now has a layout, so its area can be measured. The
[integrator's preference](https://github.com/2AMLogic/gf180-temp-por/issues/836#issuecomment-8016866170)
is a column 336 × 1041 µm with `RESETn` on one long edge and the supplies on
the other. It is a preference, not a limit.

## Decision

1. **Add a row, [`area-por-top`](../target-spec.md#area-por-top), beside
   `area`**, recording the measured footprint by the
   [DR-022](DR-022-area-post-layout-measurement.md) convention (`bbox_um` of
   the top cell in `layout/reports/por_top/stats.json`):
   **332.0 × 912.5 µm = 302 950 µm² (0.30295 mm²)**. No area budget is set for
   this variant. The `area` row is unchanged.
2. **Outline.** The cell is inside the preferred column: 4.0 µm narrower and
   128.5 µm shorter than 336 × 1041 µm. The reset alone occupies
   86.6 % of that column (302 950 / 349 776 µm²). This is a large allocation
   for one function. The fit establishes placement feasibility only.
3. **Pin sides.** `RESETn` is a Metal2 pad on the **west** long edge, near the
   north end. The `VDD` and `VSS` Metal2 rails on the **east** long edge are
   each 900 µm long, leaving 6.25 µm at each end of the outline.

Differences from the preference:

- `IBIAS` is not a pad. The preference lists it with the supplies because the
  five-pad block has it as a shared net; DR-038 keeps it internal.
- `VSS` is the outermost rail. `VDD` runs inside it, 6 µm in from the edge of
  the guard ring, so a connection to `VDD` from the east crosses the `VSS`
  rail on Metal3 or above.
- Which long edge faces the digital logic is not stated by the preference.
  Mirroring the instance swaps the two.
- No LEF abstract is delivered. It is a separate request.

## Alternatives considered

- **Keep `temp_por_top`'s wide orientation** (912.5 µm wide): same area, but
  it does not fit the column and puts the pins on the short ends.
- **Stack the three cells in one column without turning them:** the widest
  cell is 445.5 µm, so it cannot be 336 µm wide.
- **Turn and stack the three cells separately:** it needs new routing for each
  cell's pin orientation. Turning the finished row as one piece gets inside
  the column with the routing style `temp_por_top` already uses.

## Consequences

The outline is set by `bias_core`'s 286.2 µm height plus the routing band and
guard ring, with 4 µm to spare against 336 µm. A change that makes `bias_core`
more than a few microns taller leaves the preferred column. The five-pad
block and its GDS are unchanged.

The [extracted reset checks](../../design/por_top.md#post-layout-results)
show lost passes for glitch recovery and for comparator assertion during
the 300 µs fall. At the affected brownout corners, `POR_RAW` asserted after
the fall or had no recorded crossing. [Early assertions](DR-013-por-brownout-spurious-assert.md)
above 2.73 V during the fall decreased on all three edges.

The `pinout-por-top` row cites both glitch grids. The ramp-rate, brownout-slew
and brownout-spurious runs need clean-tree confirmation before they can
support a bound. All electrical targets remain unchanged.
