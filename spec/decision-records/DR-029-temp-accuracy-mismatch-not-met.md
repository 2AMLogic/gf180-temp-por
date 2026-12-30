# DR-029: Record both temperature-accuracy rows as measured-not-met rather than relaxing them

- **Status**: proposed
- **Date**: 2026-08-02
- **Decided by**: Loom Builder agent, issue #15 (Monte Carlo mismatch analysis)

## Context

`spec/target-spec.md` §2 (amendment A5, ratified by DR-008) defines **[3σ]**
as *process plus local mismatch, Monte Carlo, N ≥ 500, evaluated at the row's
binding corner*, and marks all five **[3σ]** rows `conditional #15` — "it can
be ratified now as a *target*, but it cannot be called evidenced, and #15's
Monte-Carlo mismatch data may force a re-cost of the number (a spec revision
through a new decision record, not a silent relaxation)."

Issue #15 has now run that Monte Carlo. Three of the five rows close; two do
not.

**The three POR rows close** —
[`por-vth-rise`](../target-spec.md#por-vth-rise),
[`por-vth-fall`](../target-spec.md#por-vth-fall) and
[`por-hysteresis`](../target-spec.md#por-hysteresis) meet their ratified
windows at 3σ at every one of their five named binding points
(`sim/por-threshold-mc/`). They need no decision record: measured evidence
simply resolves their `conditional #15` tag, exactly as #13's and #14's
deterministic evidence resolved the **[CWC]** rows.

**The two temperature-accuracy rows do not.** Measured at the four binding
points those rows name (−40 °C and +125 °C at 2.97 V and 3.63 V), N = 500
local-mismatch samples each, process held at the row's own deterministic
corner — `sim/temp-accuracy-mc/records/20260802-082345-989ce7a.md`:

| Row | Ratified | Mean ± 3σ | Empirical yield | 3σ half-width / limit |
|---|---|---|---|---|
| [`temp-accuracy-untrimmed`](../target-spec.md#temp-accuracy-untrimmed) | ±3 °C **[3σ]** | −19.23 … +19.63 °C (worst point, `tt`/125 °C/2.97 V) | 33.4–40.4 % | **6.5×** |
| [`temp-accuracy-trimmed`](../target-spec.md#temp-accuracy-trimmed) | ±1.5 °C **[3σ]** (stretch) | −7.08 … +7.70 °C (per-die gain model, same point) | 37.2–65.8 % | **4.9×** |

The original ratios above use the half-width alone. Including the mean, the
limiting endpoints are 19.634/3 = 6.54× and 7.69666/1.5 = 5.13×. The second
row assumes a separate 25 °C gain for every die. At the wave-1 code-32
strap, the same PTAT readings yield 16.2–18.8 % inside ±1.5 °C and a
limiting endpoint of +19.63 °C (13.09×). [Item 6 yield report](../../signoff/evidence/yield/temp-accuracy-mc.yield.json)

The measured amplifier offset reaches **3.07 mV at 3σ**. For the ±3 °C
untrimmed target this is 6.7× the ≈0.46 mV available if offset alone used
all the headroom after systematic error. The ±1.5 °C stretch is evaluated
from the code-32 PTAT errors above. [Design comparison](../../design/temp_core.md#against-the-targets)

The attribution record
`sim/temp-accuracy-mc/records/20260802-082345-989ce7a-breakdown.md` splits the
untrimmed σ into the three physical terms exactly (the topology makes the
split algebraic, not fitted; the root-sum-square of the three lands within
2.1–5.0 % of the directly-measured σ):

| Term | Devices | σ | σ-contribution to the untrimmed error | 3σ against ±3 °C |
|---|---|---|---|---|
| Amplifier input offset `V_os` | `XMI1`/`XMI2` pair, `XML1`/`XML2` load mirror | 0.93–1.02 mV | 5.18–5.71 °C | **518–571 %** |
| Gain `A = R2/R1` × mirror ratio | `XR1` vs the `XR2*` ladder, `XMP1`/`XMP2`/`XMP3` | 0.54–1.05 % | 2.16–2.44 °C | **216–244 %** |
| PNP pair Δ`V_BE` | `XQ1` vs the 8× `XQ8A..H` array | 0.18–0.20 mV | 1.00–1.11 °C | **100–111 %** |

Three consequences of that table matter for the decision:

1. **Every one of the three terms busts ±3 °C on its own** at its worst
   binding point. Fixing the amplifier alone does not close the untrimmed row.
2. In the per-die gain model, the breakdown fits `terr_trim_c` (curvature
   plus the signed half-step) against `V_os = V(NA) − V(NB)` at each
   binding point, using 500 draws. At 2.97 V and 3.63 V respectively, the
   slopes are **−1.32 and −1.34 °C/mV at −40 °C**, and **+2.02 and
   +1.94 °C/mV at +125 °C**. The earlier +1.21 °C/mV cold estimate used
   an offset added to Δ`V_BE`. Its magnitude is close to the cold fits,
   but its sign is opposite. In the bench polarity the voltage across
   `R1` is `ΔV_BE − V_os`, giving first-order slopes of −1.21 °C/mV
   cold and +1.87 °C/mV hot for a constant offset after ideal 25 °C
   calibration. [MC breakdown](../../sim/temp-accuracy-mc/records/20260802-082345-989ce7a-breakdown.md)
3. **Zero-offset spread is an estimate.** At +125 °C/3.63 V the
   regression leaves a residual σ of 1.1121 °C and the signed half-step
   has σ = 0.4824 °C. Their root-sum-square gives ≈1.21 °C (≈3.6 °C at
   3σ) if removing offset and drift preserves the residual and the two
   terms have zero covariance. The model chooses the step sign from the
   curvature. Establishing the actual zero-offset spread needs a paired
   calculation or a new measurement.

## Decision

**Neither target is relaxed. Both rows are recorded as measured-and-not-met,
and the remedy is a design revision, not a spec revision.**

Concretely, in `spec/target-spec.md`:

- [`temp-accuracy-untrimmed`](../target-spec.md#temp-accuracy-untrimmed) keeps
  **±3 °C [3σ]**; its Status becomes **`pending #1`** ("measured; not met,
  re-design decision pending") in place of `conditional #15`, and its
  Conditions column publishes the measured mismatch-inclusive spread beside
  the systematic-only figure #13 already published.
- [`temp-accuracy-trimmed`](../target-spec.md#temp-accuracy-trimmed) keeps
  **±1.5 °C [3σ]** as a stretch, with the same Status change and the same
  published measurement.
- The three POR rows' `conditional #15` tags resolve to `ratifiable` on
  `sim/por-threshold-mc/`'s evidence.
- §8's Open TBD register entry "All **[3σ]** rows — Monte-Carlo mismatch
  evidence" is closed by #15 and replaced by the narrower, still-open item
  this record creates: the temp_core re-design.

This is the same shape the already-owned
[`por-iq`](../target-spec.md#por-iq) overrun follows — measured, published as
a miss, target untouched, re-cost routed through #1 — and it is what CLAUDE.md
requires ("agents do not relax the ratified spec to make results pass").

The re-design itself is **not** decided here (see Alternatives): this record
decides that the numbers stand and that the evidence needed to choose between
the remedies is now on file, and it hands the choice to #1 with the measured
sensitivities attached.

## Alternatives considered

- **Widen the limits to the observed errors.** Rejected. The code-32
  endpoint reaches +19.63 °C for both windows. The +7.70 °C endpoint
  assumes selectable per-die gain. CLAUDE.md forbids relaxing a
  ratified spec to make results pass, and a ±19 °C temperature sensor is not
  the product this block exists to be — §2's whole purpose was to stop the
  ±3 °C figure quietly changing meaning by 2×; widening it to the observed +19.63 °C endpoint is
  the same failure with a bigger number.
- **Re-define [3σ] to exclude local mismatch.** Rejected for the same reason,
  more directly: amendment A5 exists precisely to prevent this reading, and
  `sim/devchar/SUMMARY.md` warned in advance that mismatch "should not be
  assumed small just because the corner-only spread looks tractable".
- **Quote the trimmed row against a two-point or per-part calibration.**
  Rejected: DR-005 ratified a single 25 °C gain trim and DR-003 de-scoped
  programmability for wave 1. A per-part multi-point calibration is a
  different product with a different test cost, and adopting it silently to
  rescue a number would be exactly the relaxation this record refuses.
- **Choose the fix here and now (grow the pair / chop / re-ratio the trim).**
  Rejected as out of this record's and this issue's scope. #15 is chartered
  to *measure*; each candidate remedy changes area, Iq and the floorplan, so
  it lands in #16/#17's territory and needs its own record. What #15 can and
  does contribute is the sizing information that choice needs:
  - **Grow the input pair and load mirror.** σ(`V_os`) falls as 1/√(WL), so
    getting 3σ from 3.07 mV to ≈0.46 mV is a **6.7× σ reduction ⇒ ≈45× device
    area** on `XMI1`/`XMI2`/`XML1`/`XML2`. Not viable against
    [`area`](../target-spec.md#area) on its own.
  - **Chop or auto-zero the amplifier.** DR-005 rejected chopping for wave 1
    on Iq and complexity grounds and said explicitly to revisit it "if exactly
    this evidence appears". It has. It addresses the dominant untrimmed
    term. Finding (3) leaves the resulting trimmed spread to verify.
  - **Fix the gain term regardless.** At 216–244 % of the untrimmed budget the
    `XMP1`/`XMP2`/`XMP3` mirror + `XR1`/`XR2*` ratio needs its own attention
    (longer mirror devices and/or degeneration; common-centroid resistor
    layout is #17's job) whichever amplifier remedy is chosen.
  - **Re-balance the trim ladder.** The ladder spans about 47 °C at 25 °C.
    Trading range for a finer step would reduce the cold and hot
    half-step allowances in a selectable-trim model.

## Consequences

- **Wave-1 `temp_core` as netlisted does not meet its accuracy rows.** That is
  now a published, evidenced fact rather than an open risk. Anything
  downstream that assumed ±3 °C — datasheet copy, the `accuracy-window` row's
  framing, integrator-facing material — has to say "target, not met on
  schematic MC" until a revision lands.
- **#16/#17/#18 inherit a design change, not just a number.** #17's floorplan
  was to be driven by #15's mismatch breakdown; it now also has to accommodate
  whatever the amplifier remedy turns out to be. #18's post-layout re-run will
  re-measure a circuit that is expected to change first, so sequencing it
  behind the revision avoids characterising a netlist nobody intends to tape
  out.
- **The three POR rows are unblocked and fully evidenced**, so the POR half of
  the block is not held hostage to the temperature half's re-design.
- **The measurement infrastructure is reusable.** `sim/run_mc.py` +
  `sim/temp-accuracy-mc/` re-run against a revised netlist unchanged, and
  `analyze_breakdown.py` re-derives the same attribution, so the next
  iteration is a re-run rather than a re-build. The offset sensitivities
  guide sizing. The acceptance criteria are the two temperature-error
  windows at the binding points with the revision's actual trim setting.
- **Bad consequence, stated plainly**: this record leaves the block's headline
  specification unmet at the end of an issue whose charter was to measure it.
  It buys nothing except an honest number and the sensitivities to fix it, and
  it defers the actual fix. The alternative — a passing table — would have
  been worth less than nothing.
