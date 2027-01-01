# `por_output_chain` — deglitch, ≥1 ms one-shot, push-pull output

Sizing rationale, Iq budget and corner numbers for
`design/por_output_chain.sch` (issue #12). Topology per
[DR-004](../spec/decision-records/DR-004-reset-polarity-drive.md) and
[DR-005](../spec/decision-records/DR-005-temp-por-architecture-survey.md);
pulse-width policy per
[DR-003](../spec/decision-records/DR-003-por-reset-pulse.md); device choices
per [`sim/devchar/SUMMARY.md`](../sim/devchar/SUMMARY.md) (issue #4, PR #22);
targets per [`spec/target-spec.md`](../spec/target-spec.md), ratified via
DR-008 on #1. **This document does not change any ratified value**; it fills
the two TBDs `target-spec.md` §"owned TBDs" assigns to #12 by *publishing*
measured numbers here, leaving the ratified table itself to a future decision
record.

Every number below that is not a device dimension comes from a recorded
evidence run, not from an estimate:

| Evidence | What it substantiates |
| --- | --- |
| [`sim/por-output-chain-pulse/`](../sim/por-output-chain-pulse/) — record `20260802-205904-bdc077d` (re-run on the post-#56 cell; `20260801-031819-fce635f` measured it before `XMRLK`) | [`por-reset-pulse`](../spec/target-spec.md#por-reset-pulse) ≥1 ms at nominal **and 3× IBIAS**, the deasserted level (push-pull, [`por-drive`](../spec/target-spec.md#por-drive)), no early release, and this cell's own share of [`por-iq`](../spec/target-spec.md#por-iq) in both the asserted and released states |
| [`sim/por-output-chain-deglitch/`](../sim/por-output-chain-deglitch/) — record `20260802-205904-bdc077d` (re-run on the post-#56 cell; `20260801-032128-309621f` measured it before `XMRLK`) | the deglitch **dwell time** ([`por-brownout`](../spec/target-spec.md#por-brownout)'s `[TBD-#12]`) at nominal **and half** IBIAS, capture of a *qualifying* dip at the row's `T_dip,min` (30 µs since [DR-027](../spec/decision-records/DR-027-por-brownout-tdip-recost.md)/#251; 10 µs before it), regeneration of the full pulse after it, and the no-early/no-double-pulse chatter edge case |
| [`sim/por-output-chain-floor/`](../sim/por-output-chain-floor/) — record `20260802-205904-bdc077d` (re-run on the post-#56 cell; `20260801-032940-d59d7c4` measured it before `XMRLK`) | [`por-reset-valid-floor`](../spec/target-spec.md#por-reset-valid-floor) against a slow 0 V → VDD ramp, with `POR_RAW` held low **and** driven to the rail, plus [`por-polarity`](../spec/target-spec.md#por-polarity) (degrades to *asserted* near 0 V) |

All three are **81-point PVT grids** (9 process corners × −40/27/125 °C ×
2.97/3.30/3.63 V), the full matrix CLAUDE.md mandates, and all three are
**deterministic corner** records: `design.ngspice` sets
`sw_stat_mismatch=0`, so everything below bounds the systematic + corner term
only. Mismatch is #15's Monte Carlo job. Ramp-rate envelope, brownout on a
real (non-idealised) bring-up sequence, and top-level interaction with a real
`bias_core`/`por_comparator` are #14's.

## Timer sizing after #942

A 300 ns deep supply dip can completely discharge `TIM` on the reset-only
assembly. Reducing each of the four timer plates from 28 × 28 µm to
21 × 28 µm reduces the charge needed to release reset by one quarter at the
same voltage swing. The 11 × 11 µm deglitch plate sets the qualification
time. The 1/1 µm discharge transistor still pulls the timer fully low on
a qualifying brownout.

At FF / −40 °C / 2.97 V the reset-only assembly reaches 2.8 V in
5.195 ms after rail return, versus 6.883 ms on the merged design. At
SF / 2.97 V the five-pad assembly regenerates a 7.734 ms pulse at −40 °C
and a 6.533 ms pulse at 27 °C. Both release once. The fastest standalone
schematic pulse on the 81-point local grid is 3.183 ms at nominal bias and
1.192 ms at triple bias. The long-dip stress control finds a maximum dwell
of 23.110 µs on the schematic and 19.960 µs after extraction. Both fit the
ratified 30 µs bound with DR-027's 10% margin.
[Recovery and brownout controls](../sim/por-top-glitch/control/cdg942/results.md) ·
[Dwell grid](../sim/por-top-glitch/control/cdg942/dwell_worst.md)

At the binding corner a direct 4.7× bias probe (2.35 µA) gives **0.79719 ms**
on the schematic and **0.83271 ms** on the extracted cell, both below the
1 ms floor. The same decks at 3× give **1.19241 ms** and **1.24566 ms**.
The earlier extrapolation to 4.7× applies only to the 28 × 28 µm plates.
The six item-5 fleet envelopes still require new runs for the resized timer.
[Bias probe](../sim/por-output-chain-pulse/control/results.md) ·
[Pulse qualification decision](../spec/decision-records/DR-039-reset-pulse-after-timer-resize.md)

## What this cell is and is not

- It owns the **time domain**: deglitch dwell, the ≥1 ms one-shot, and the
  final release gate. Per DR-005's ownership split, **hysteresis** — static
  chatter rejection for a slowly-varying rail — lives in `por_comparator`
  (#10) and is *not* substitutable for the dwell sized here. Neither cell
  double-counts the other's mechanism.
- It owns **`RESETn` below the comparator's operating floor**, where
  `POR_RAW` is undefined by construction (DR-004). The startup-assist
  pull-down is therefore *not gated by `POR_RAW`*, and the evidence proves
  that by re-running the whole floor ramp with `POR_RAW` driven **to the
  rail** below the floor.
- It does **not** decide the threshold. `POR_RAW` arrives already hysteretic.

## Interface

Unchanged from the ports-only placeholder committed in PR #29; this issue
replaced the internals only, so `design/por_output_chain.sym` is untouched.

| Pin | Dir | Meaning |
| --- | --- | --- |
| `VDD`, `VSS` | inout | 3.3 V core-flavor supply pair (DR-001) |
| `IBIAS` | in | shared bias-mirror node from `bias_core` (#11). Same convention as `temp_core`/`por_comparator`: `bias_core` **sources** 0.5 µA into this pin; `XMBD` is the local mirror diode. **`XMBD` is load-bearing beyond this cell under [DR-010](../spec/decision-records/DR-010-shared-ibias-disabled-consumer-contract.md)**: it is ungated and always on, which makes it the element that *defines* the shared node's operating point now that no consumer is permitted to clamp that node. Do not gate it without re-reading DR-010 — the contract requires at least one always-on diode-connected input to remain on the net. |
| `POR_RAW` | in | raw hysteretic threshold decision from `por_comparator` (#10), **active high** = "rail is above VPOR↑ and the comparator's decision is authoritative". Low — including *undriven*-low below the comparator floor — is the fail-safe sense. |
| `RESETn` | out | reset pad, **active low**, **push-pull** (DR-004). |

## Topology

```
 IBIAS ─┬─ XMBD                     500 nA local mirror diode
        │
        ├─ XMN1 ─ PDN ─ XMPD        1:50  → 10 nA PMOS reference leg
        └────────  NDL ─ XMND       1:1   → 10 nA NMOS reference leg

 POR_RAW ─┬─ XMDGPI ─┐                    deglitch: 50 nA tails,
          └─ XMDGNI ─┴─ NDG ─ CDG         NDG traverses 242 fF at I/C
                        │
                     XMG1 ─ PGDG ─ XMG2 ─ PGDGB    two restoring inverters

 PGDGB ─ XMTSW ─ TIM ─ CTIM                one-shot: 2.5 nA into 4.70 pF
       ─ XMDIS ─┘                          (XMDIS slams TIM to VSS on PGDG↓)

 TIM ─ XMDAPI ─ ND1 ─ XMDBNI ─ TRIP        trip detector: two nA-limited
                                            current comparators

 (TRIP, PGDG) ─ NAND ─ RSTB ─ XMOP/XMON ─ RESETn
                        ↑
                     XMAST                 startup-assist keeper
```

`RESETn` is released only when **`TRIP` (the timer has expired) AND `PGDG`
(the deglitched rail is good)**. That final gate is in this cell, not in
`por_comparator` — DR-005's ordering step 6.

### Why the release gate is a NAND and not a NOR

Because the below-floor behaviour is decided by which way the gate's *leakage
divider* falls when the bias core is dead and both inputs sit at their
dead-circuit default (low):

- A **NAND** pulls up through two *parallel* PMOS against a *series* NMOS
  stack. Both inputs low ⇒ `RSTB` is pinned to VDD by a divider tens of times
  in the pull-up's favour once the stack's own I_off reduction is counted.
  `RSTB` = VDD turns `XMON` fully on and holds `XMOP` fully off — **that is
  the startup-assist pull-down of DR-004/DR-005**, and it needs no separate
  always-on leg (and therefore no always-on current) at all.
- A **NOR** would land the other way and hand `RESETn` to leakage.

`XMAST` (0.5 µm / 10 µm PMOS, gate on `RESETn`) closes the loop: with
`RESETn` low it latches `RSTB` high independently of `TRIP`/`PGDG`, so the
assist survives even the pathological case where `por_comparator` drives
`POR_RAW` high *below* its own floor. It is ~40× weaker than the NAND's NMOS
stack, so the real release still wins, and it draws nothing in either settled
state (`RESETn` high ⇒ V_gs = 0).

## Device sizing and why

| Device | W / L | Role |
| --- | --- | --- |
| `XMBD` | 4 µm / 4 µm | local mirror diode off `IBIAS` (500 nA) |
| `XMN1` | 0.5 µm / 25 µm | 1:50 against `XMBD` → 10 nA into `PDN` |
| `XMPD`, `XMP2` | 2 µm / 10 µm | 10 nA PMOS reference and its copy into `NDL` |
| `XMND` | 2 µm / 10 µm | 10 nA NMOS reference leg |
| `XMDGPT`, `XMDGNT` | 10 µm / 10 µm | deglitch tails, 5× the 10 nA legs → ~50 nA each |
| `XMDGPI`, `XMDGNI` | 1 µm / 0.5 µm | deglitch input pair (switches, not gain devices) |
| `CDG` | 11 µm × 11 µm MIM | 242 fF — **the dwell-setting capacitor**, see below |
| `XMG1P` / `XMG1N` | 0.5/2 µm, 2/0.5 µm | restoring inverter, skewed **NMOS-strong** |
| `XMG2P` / `XMG2N` | 2/0.5 µm, 0.5/2 µm | restoring inverter, skewed **PMOS-strong** (mirror image) |
| `XMPT` | 0.5 µm / 10 µm | 1:4 against `XMPD` → **2.5 nA** timer charge current |
| `XMTSW` | 2 µm / 1 µm | admits the charge current only while `PGDG` is high |
| `XMDIS` | 1 µm / 1 µm | discharges `TIM` on `PGDG`↓ — deliberately *narrow* |
| `CTIM` | 4 × 21 µm × 28 µm MIM | 4.70 pF — the one-shot capacitor |
| `XMDAPI` | 2 µm / 1 µm | trip stage A input PMOS |
| `XMDANT` | 0.5 µm / 10 µm | 2.5 nA sink for stage A |
| `XMDBNI` | 1 µm / 1 µm | trip stage B input NMOS |
| `XMDBPT` | 0.5 µm / 10 µm | 2.5 nA source for stage B |
| `XMRLK` | 1 µm / 1 µm | **release latch** — holds `ND1` at `VSS` once `RESETn` is high (issue #56) |
| `XMNAP1`, `XMNAP2` | 4 µm / 0.5 µm | release-NAND parallel pull-ups |
| `XMNAN1`, `XMNAN2` | 2 µm / 0.5 µm | release-NAND series pull-down stack |
| `XMAST` | 0.5 µm / 10 µm | startup-assist keeper on `RSTB` |
| `XMOP` | 1 µm / 1 µm | output pull-up |
| `XMON` | 10 µm / 0.5 µm | output pull-down — **20:1 in W/L against `XMOP`** |

Four of these are load-bearing enough to justify their own section — the last
one, `XMRLK`, was added by issue #56 and is written up in
[The release-edge chatter](#the-release-edge-chatter--a-relaxation-loop-through-the-shared-ibias-node-not-a-local-instability).

### The one-shot is a current-starved ramp, and its trip is `VDD − V_sg`

A fixed ≥1 ms pulse inside a sub-µA budget rules out an RC outright: 1 ms
into a 4.7 pF capacitor needs ~210 MΩ, which is not buildable here (and the
resistor's own current would eat the budget). So `XMPT` sources ~2.5 nA into
`CTIM` = 4.70 pF, `XMTSW` admits it only once the *deglitched* power-good is
asserted, and `XMDIS` slams `TIM` back to `VSS` the instant `PGDG` falls —
which is what regenerates the **full** pulse after a brownout, as
[`por-brownout`](../spec/target-spec.md#por-brownout) requires.

`XMDIS` is 1 µm / 1 µm and not wide **on purpose**: at FF / +125 °C a wide
discharge device's own I_off is a sizeable fraction of a 2.5 nA charging
current, and the timer would simply never finish.

The **trip detector is the load-bearing sizing decision in this cell**, and it
is not a starved inverter. A starved inverter has no defined trip point
against a slow ramp: its pull-up stops winning at `TIM ≈ VDD − |V_tp|` and
its pull-down starts winning at `TIM ≈ V_tn`, and those are two *different*
mechanisms with opposite temperature coefficients. The first cut of this cell
did exactly that and measured a trip from 2.55 V at −40 °C down to 0.28 V at
FF / +125 °C — a **9× pulse-width swing**, and **0.57 ms at FF / +125 °C
against a 1 ms floor**. Replacing it with `XMDAPI` alone against the `XMDANT`
sink leaves **one** mechanism: `ND1` falls when the PMOS can no longer supply
2.5 nA, i.e. at `TIM = VDD − V_sg(2.5 nA)`. That trip is rail-referenced with
only a `V_sg(T)` correction, so the pulse spreads ~1.8× over the grid instead
of 9×, and it uses nearly the whole rail of ramp instead of the bottom half
volt.

**Consequence worth stating plainly, because it contradicts a parenthetical
in the ratified table.** `por-reset-pulse` says the ≥1 ms minimum "binds at
the fastest-timer corner: FF / +125 °C / 3.63 V (highest bias current, lowest
capacitance)" — which is right for a *generic* current-starved one-shot with
a fixed trip voltage. Because this trip is `VDD − V_sg` rather than a fixed
voltage, the measured minimum is at **FF / −40 °C / 2.97 V** instead:
low rail shortens the ramp, and cold raises `V_sg` and shortens it further.
The claim does not rest on guessing correctly — the ≥1 ms check is applied at
**all 81 points**, so the recorded minimum is measured, not inferred. This is
a note for #14 and for any later re-ratification of that parenthetical; it is
**not** a spec relaxation, since the ratified requirement (≥1 ms, everywhere)
is met with margin at every point.

### Deglitch dwell — `CDG` is bounded on *both* sides

`NDG` has to traverse `CDG` at I/C before `XMG1` flips, so a `POR_RAW`
excursion shorter than the dwell never reaches `PGDG`. The dwell that matters
for [`por-brownout`](../spec/target-spec.md#por-brownout) is the
`POR_RAW`-**falling** one (`NDG` rising, `XMDGPT` charging `CDG`).

- **Upper bound**: the dwell must stay under `T_dip,min`, or a
  qualifying brownout dip is *rejected* and the row is unsatisfiable. It
  scales as 1/`IBIAS`, so the bound has to hold at the slow end of whatever
  `IBIAS` tolerance #11 lands on.

  > **`T_dip,min` is 30 µs, not 10 µs, since 2026-08-11** ([DR-027](../spec/decision-records/DR-027-por-brownout-tdip-recost.md),
  > operator, #236; pinned by measurement in #251). Everything below this
  > note that compares a dwell against **10 µs** is reasoning from the
  > *outgoing* ceiling and is left as written — it is the record of what was
  > decided when, and the sizing conclusions it reaches were correct against
  > the bound in force at the time. What changed is *not* this cell: #11's
  > `IBIAS` question landed at **0.182× nominal** ([DR-024](../spec/decision-records/DR-024-por-output-chain-real-ibias-delivery.md)),
  > not the idealised 0.5× the 10 µs ceiling was set against, and at that
  > current the dwell is **5.67–23.11 µs** across the grid and both netlist
  > levels (`sim/por-output-chain-deglitch/control/dwell_results.md`, #251,
  > regenerated on the current extraction by #324) —
  > over the old ceiling and under the new one, with +29.8 % margin. Two
  > consequences worth naming rather than leaving implicit: the *ceiling* is
  > no longer the comfortable side of this design's margin by the factor the
  > sections below assume, and the `CDG`-sizing trade-off those sections close
  > out (13 µm × 13 µm was rejected for an **11.68 µs** ceiling against 10 µs)
  > deserves re-examination against 30 µs — which is a design question, not a
  > consequence of the re-cost, and is tracked separately rather than acted on
  > here.
- **Lower bound**: a dwell only marginally longer than the transient it is
  meant to reject does not reject it. This is not theoretical — the first cut
  used `CDG` = 7 µm × 7 µm (98 fF), giving a **1.07 µs** dwell at FF / +125 °C,
  against which a **1 µs** `POR_RAW` glitch propagated straight through to
  `PGDG` (down to 75 mV) and restarted the timer at **30 of the 81** PVT
  points. The full-grid deglitch record is what caught it.

`CDG` = 11 µm × 11 µm (242 fF) sits between them: the **shortest** dwell
anywhere on the grid is 1.86 µs (FF / +125 °C / 2.97 V) and the **longest** is
4.58 µs (SS / −40 °C / 3.63 V) at nominal `IBIAS`, 8.88 µs at *half* nominal.
The two bounds are only about 3× apart once the dwell's own PVT × `IBIAS`
spread is counted, so this capacitor is not free to grow — see
[Hand-off to #11](#hand-off-to-11-the-ibias-envelope-is-the-real-constraint).

**The lower bound is measured, not inferred from the dwell number.** A dwell
of *D* does not mean "glitches shorter than *D* are rejected" — `PGDG` is a
continuous function of how far `NDG` got, and a glitch that takes `NDG` most
of the way to `XMG1`'s trip still drops `PGDG` far enough to fire `XMDIS` and
restart the timer. So the bound is measured by walking the glitch width until
the one-shot's `TIM` loses charge, in
[`sim/por-output-chain-deglitch/control/width_results.md`](../sim/por-output-chain-deglitch/control/width_results.md).
At both fast corners the schematic rejects a `POR_RAW` glitch **cleanly up to
1.75 µs** and is disturbed by 2 µs — **1.75× the 1 µs chatter**
[`sim/por-output-chain-deglitch/testbench/stimulus.spice`](../sim/por-output-chain-deglitch/testbench/stimulus.spice)
applies. That 1 µs is itself an *assumption*: nothing in the ratified table
bounds how narrow a `POR_RAW` excursion this cell must reject, so the floor is
a design-chosen guard, and how much margin it deserves is a question for #14's
assembly-level sweeps (which is where the real chatter width near the
comparator's threshold gets observed), not one this cell can settle alone.

**The width margin is now on the corner grid too, not only in that control**
(#200). A control runs at two corners and is overwritten on its next run;
[`testbench/stimulus.spice`](../sim/por-output-chain-deglitch/testbench/stimulus.spice)
therefore applies a **third** chatter burst at **1.05 µs** — 5 % wider than the
1 µs the older checks use, and inside the 1.0 / 1.25 µs bracket the control
measures the post-layout rejection ceiling in — after the qualifying dip has
restarted the pulse, where it disturbs no pre-existing measurement. Records
[`20260811-110622-d5b0168`](../sim/por-output-chain-deglitch/records/20260811-110622-d5b0168.md)
(schematic) and
[`20260811-110752-d5b0168`](../sim/por-output-chain-deglitch/records/20260811-110752-d5b0168.md)
(extracted), **81/81 PASS** each:

| at 1.05 µs, worst of 81 points | schematic | extracted |
| --- | ---: | ---: |
| `pgdg_min_during_wide_chatter` | 2.932 V | 2.452 V |
| `tim_min_during_wide_chatter_v` (undisturbed ≈ 0.39–0.58 V) | 0.388 V | 0.395 V |
| `tim_loss_wide_pct` — timer charge lost | **none** (−0.092 %, `TIM` only rises) | **none** (−0.090 %) |

Two things that only a grid can say. First, the one-shot loses **no** charge at
any of the 81 points at either level: `tim_loss_wide_pct` is negative
everywhere, meaning `XMDIS` never conducted at all, so 1.05 µs is rejected —
not merely survived — as drawn. Second, the *sensitivity* is what post-layout
extraction changed, not the verdict: going from 1 µs to 1.05 µs costs the
schematic 9 mV of extra `PGDG` droop (2.941 → 2.932 V, +3 %) and the extracted
netlist 84 mV (2.536 → 2.452 V, **+19 %** on a droop that is already 15× the
schematic's). That is the same erosion the
[post-layout section](#root-cause-of-the-deglitch-asymmetry-and-why-cdg-is-not-resized-issue-182)
diagnoses, now visible as a slope on the grid rather than as one number in a
control. `tim_loss_wide_pct` and its 1 µs sibling `tim_loss_1us_pct` carry **no
bound** on purpose: they are the margin, and a bound on them would report only
the flip, never the movement that precedes it.

(The extracted column above is the extraction #314 retired. On the current
klt 0.8.0 extraction, record `20261205-101551-836d27e`, the same 1 µs → 1.05 µs
step costs 54 mV (2.680 → 2.626 V at `ff_125c_2.97v`), `tim_min_during_wide_chatter_v`
bottoms at 0.382 V, and `tim_loss_wide_pct` is still negative at all 81 points
— the verdict is unchanged and the droop is smaller; see
["The pulse-width / dwell-time delta"](#the-pulse-width--dwell-time-delta).)

**The dwell is not simply `CDG · V_trip / I` either**, and the difference is
load-bearing for anything that changes the capacitance on this node. `NDG`'s
ramp does not start from the rail it was sitting on: when `POR_RAW` falls,
`XMDGPI` turns on with its source `NDGP` charged all the way to `VDD` (the
PMOS tail has been pushing 50 nA into an open circuit), and `NDGP`'s stored
charge is dumped into `NDG` before the pair settles back to carrying the tail
current. Decomposing the falling dwell as

```
dwell = (V_trip − V0) / slope
```

with `V0` the ramp's back-extrapolated intercept at the `POR_RAW` edge — see
[`sim/por-output-chain-deglitch/control/results.md`](../sim/por-output-chain-deglitch/control/results.md)
— gives, at FF / +125 °C / 3.63 V: `V0` = **0.101 V**, i.e. `NDG` starts the
dwell ~14 % of the way to a `V_trip` of 0.714 V, not at 0 V. The mirror-image
step happens on the rising edge through `NDGN`. Both steps always kick `NDG`
*toward* the trip, so **whatever capacitance sits on the two tail nodes
subtracts from the dwell**, while capacitance on `NDG` itself adds to it. The
schematic's own tail-node capacitance is only the devices' junctions and is
therefore small; the drawn layout's is not, which is the whole content of
[Root cause of the deglitch asymmetry](#root-cause-of-the-deglitch-asymmetry-and-why-cdg-is-not-resized-issue-182).

`XMG1`/`XMG2` are deliberately ratio-skewed (NMOS-strong, then the mirror
image). The skew is not about speed: it fixes each node's **leakage default**
while the bias core is dead below the comparator floor. `POR_RAW` low → `NDG`
high → `PGDG` low → `PGDGB` high, which grounds the timer node and leaves the
release NAND's PMOS pull-ups on — i.e. the deglitch chain's dead-circuit state
is the same state that asserts reset.

### `XMON` / `XMOP` are 20:1 in W/L because the floor is a *leakage* limit

The pull-up only ever has to move the 5 pF measurement load, so on drive
alone `XMOP` could be anything. But
[`por-reset-valid-floor`](../spec/target-spec.md#por-reset-valid-floor) asks
for `V(RESETn) ≤ 0.1 × VDD` at **every** VDD down to 0 V, and a MOSFET's
on/off ratio collapses towards 1 as VDD → 0 (`I_on/I_off ~ exp(VDD/nV_t)` is
only ~1.3× at VDD = 10 mV). No amount of *biasing* delivers the 10× the row
asks for down there. Only **geometry** does, which is why the output pair is
20:1 in W/L and the release NAND is deliberately PMOS-heavy / NMOS-light.

## Results against the ratified targets

| Row | Requirement | Measured (81-point grid) | Binding point | Verdict |
| --- | --- | --- | --- | --- |
| [`por-reset-pulse`](../spec/target-spec.md#por-reset-pulse) | ≥1 ms, no maximum | **4.217 … 7.755 ms** at nominal `IBIAS`; **1.580 … 2.823 ms** at 3× `IBIAS` | min at **FF / −40 °C / 2.97 V** | **PASS** — 4.2× margin at nominal, 1.58× with a 3× `IBIAS` error |
| [`por-brownout`](../spec/target-spec.md#por-brownout) — the `[TBD-#12]` this row owed, **filled by #251** | deglitch dwell ≤ `T_dip,min` = **30 µs** ([DR-027](../spec/decision-records/DR-027-por-brownout-tdip-recost.md); was 10 µs when this row was first written) | **1.86 … 4.58 µs** at nominal `IBIAS`; **3.61 … 8.88 µs** at the idealised half; **6.14 … 23.11 µs** at the `IBIAS` the assembly really delivers ([DR-024](../spec/decision-records/DR-024-por-output-chain-real-ibias-delivery.md), 0.182× nominal — the arm `T_dip,min` is now cut from) | max at **SS / −40 °C** at every bias (as the row predicts) | **PASS** — the published dwell against the ratified bound is **23.11 µs worst-case**, 1.30× under `T_dip,min`; the 4.58 µs nominal-bias figure is not the binding one |
| [`por-brownout`](../spec/target-spec.md#por-brownout) | a qualifying 10 µs dip re-asserts and regenerates the full pulse | `RESETn` back to a valid low in **1.84 … 4.57 µs** end-to-end; stays asserted for the rest of the run | — | **PASS** |
| [`por-reset-valid-floor`](../spec/target-spec.md#por-reset-valid-floor) | `V(RESETn) ≤ min(0.1 × VDD, 0.3 V)` for all VDD ≥ 0 | max ratio **0.0055 × VDD**; max absolute **1.74 mV** | ratio at **SF / +125 °C**, absolute at **SS / −40 °C** | **PASS** — 18× under the ratio limit, 172× under the absolute one |
| [`por-polarity`](../spec/target-spec.md#por-polarity) | active low, degrades to *asserted* near 0 V | held ≤1.74 mV through the whole 0 V → VDD ramp, with `POR_RAW` low **and** driven to the rail | — | **PASS** |
| [`por-drive`](../spec/target-spec.md#por-drive) | push-pull, both states driven | deasserted level = **full rail** (2.96999 … 3.63 V into 5 pF, i.e. the rail itself at every corner) | — | **PASS** |
| [`por-iq`](../spec/target-spec.md#por-iq) | shared <1 µA | this cell's own draw **24.96 … 31.63 nA** asserted, 19.47 … 25.41 nA released | max at **FF / +125 °C / 3.63 V** | **PASS** — see [Iq budget](#iq-budget) |

### The `RESETn` measurement load — `[TBD-#8/#12]`, now finalized

`por-reset-pulse` carries a provisional measurement load of **5 pF, no DC
load [P]** and names #8 and #12 as its owners. #8 is closed, so this issue
owns it. **The provisional value is adopted as-is**, for two reasons that are
now measured rather than asserted:

- The load does not move the answer that matters. It is charged/discharged by
  a push-pull driver whose pull-down is 20:1; the deassertion edge it is
  measured on takes nanoseconds against a millisecond pulse.
- A **DC** load would, and that is precisely why "no DC load" is the load and
  not an omission. The valid-low floor is a leakage divider (above); any DC
  pull-up on `RESETn` re-costs it directly. An integrator who adds an
  external pull-up is outside the specified interface (`por-drive`: no
  external pull-up in the specified interface).

### The achieved valid-low floor is 1.74 mV, not exactly 0 V

`por-reset-valid-floor` targets 0 V with an acceptance fallback of ≤0.4 V
"if #12 demonstrates 0 V is unreachable, with the achieved floor stated". The
honest statement: **0 V is not reachable in the strict sense** — the output is
a leakage divider, so `V(RESETn)` is strictly positive at any VDD > 0 — but
the *specified* criterion (`≤ min(0.1 × VDD, 0.3 V)`) is met outright, with
18× margin on the ratio, so the ≤0.4 V fallback is not invoked. The achieved
floor, stated as the row requires:

- **Absolute**: `V(RESETn) ≤ 1.74 mV` at every point of a 0 V → VDD ramp, all
  81 corners (worst at SS / −40 °C).
- **Relative**: `V(RESETn)/VDD ≤ 0.0055` for VDD ≥ 1 mV (worst at
  SF / +125 °C). Restricted to VDD < 100 mV — where the on/off ratio has
  essentially vanished and only geometry is holding the output down — the same
  0.0055 bound holds, which is the point of measuring that band separately: a
  whole-ramp maximum can hide a failure that exists only in the bottom decade.
- **Not gated by `POR_RAW`**: re-running the identical ramp with `POR_RAW`
  driven **to the rail** below the comparator floor changes the worst-case
  ratio by <1 part in 10⁵.

Below 1 mV the ratio is not evaluated (it is 0/0 to the solver's noise floor);
the absolute bound still applies there and is what makes the claim meaningful
at VDD → 0.

## The chatter / early-release / double-pulse edge case

`por-brownout` explicitly says dips "shorter than the deglitch dwell are
**not guaranteed** to assert reset — that rejection is DR-005's deliberate
deglitch function". The deglitch record applies three 1 µs `POR_RAW` glitches
**during** assertion and three more **after** release, on every corner:

| Observable | Requirement | Measured |
| --- | --- | --- |
| `PGDG` during sub-dwell chatter | must not move | ≥ 2.941 V (i.e. within ~30 mV of the rail at every corner) |
| `RESETn` during chatter, pulse still running | no **early release** | ≤ 5.20 nV |
| `RESETn` after release, same chatter | no spurious **re-assertion** | ≥ 2.96999 V |
| pulse width measured through the chatter | neither truncated nor **restarted** | 4.217 … 7.754 ms — the same distribution as the un-chattered pulse |

The last row is the real discriminator, and it is why the check is two-sided
rather than a bare `≥1 ms`: a glitch that *did* get through would have reset
the timer at 1.2 ms and pushed the release ~0.9 ms later than the
un-chattered pulse recorded in `sim/por-output-chain-pulse/`. A one-sided
minimum would have called that a pass.

**That result is at the cell level, with `IBIAS` idealised, and the glitch is
on `POR_RAW`.** Issue #56's two findings, below, are a full-assembly result
(`bias_core`-driven `IBIAS`, nothing idealised) with the glitch on `VDD`
itself, or with no glitch at all (a plain rail ramp) — a different attack
surface and a different mechanism from the one this section covers, even
though the vocabulary ("chatter", "deglitch") overlaps. Neither invalidates
the result above; both are additional, distinct findings this cell's cell-
level testbenches could not see.

## Two new findings from #14's assembly-level sweeps (issue #56)

`sim/por-ramp-rate/` (record `20260802-000004-32fbaa0`, 21/81 PASS) and
`sim/por-glitch/` (record `20260801-233813-32fbaa0`, 0/81 PASS) each surfaced
a full-assembly defect this cell's own cell-level records do not — both
root-caused here, with a committed, re-runnable control experiment behind
each claim (`sim/README.md`, "Control experiments").

**They resolve differently, and the difference is the point.** The first is a
real, fixable defect: one device (`XMRLK`) closes it, and the full 81-point ×
4-rate grid re-run backs that — record
[`20260802-205904-bdc077d`](../sim/por-ramp-rate/records/20260802-205904-bdc077d.md),
**81/81 PASS, `chatter_* = 0` at every corner and every rate**. The second
cannot be fixed by sizing anything in this cell at all — its mechanism has no
dependence on the deglitch dwell it was framed against, and its re-run with
`XMRLK` in place is **bit-for-bit the same 0/81**
([`20260802-205904-bdc077d`](../sim/por-glitch/records/20260802-205904-bdc077d.md)),
which is the intended outcome: the latch was not aimed at it. What #56 *did*
settle about `por-glitch` is where the `VDD`-glitch immunity boundary actually
is — see [below](#but-there-is-a-vdd-glitch-immunity-boundary-and-it-is-05065-v).

### The release-edge chatter — a relaxation loop through the shared `IBIAS` node, not a local instability

`por-ramp-rate`'s chatter (`RESETn` toggling more than once at the release
edge, up to 109.6 µs against a ≤1 ns bound, at up to 60 of 81 points per
rate) was hypothesised in #56 to be either `design/bias_core.md`'s
starved-loop mechanism operating at a smaller scale on slow ramps, or a
distinct effect. It is a third thing: **`RESETn`'s own release moves the
shared `IBIAS` node, and this cell's release decision is a function of that
node.** The loop is real positive feedback and it leaves `por_output_chain`
entirely.

`sim/por-ramp-rate/control/run_chatter_probe.py` runs three PVT + rate points
in **four arms**, each one asserted single-line edit away from the committed
`design/netlist/temp_por_top.spice`, tracing the release path *and* the
shared-bias nodes behind it. The arms are what make it a root cause rather
than a correlation:

| Arm | Edit vs. the committed netlist | `RESETn` crossings @ `tt_27c_3.30v` (10 V/s, 1 V/s) | @ `tt_-40c_3.30v` |
| --- | --- | --- | --- |
| `asbuilt` | none (`XMRLK` present) | 1, 1 | 1 |
| `nokeeper` | `XMRLK` deleted — the circuit the record measured | **3 (36.85 µs), 3 (36.32 µs)** | 1 |
| `nokeeper_en_vdd` | `XMRLK` deleted **and** `temp_core.EN` tied to `VDD` | 1, 1 | 1 |
| `nokeeper_en_vss` | `XMRLK` deleted **and** `temp_core.EN` tied to `VSS` | 1, 1 | 1 |

**The mechanism, in the order the trace shows it.** At the top level
(`design/netlist/temp_por_top.spice`) `temp_core`'s `EN` pin **is** `RESETn`
— the sensor is held disabled while reset is asserted, per DR-010. So:

1. `RESETn` releases. `temp_core` enables, and its `XMBD` mirror diode joins
   the shared `IBIAS` node alongside this cell's and `por_comparator`'s. The
   same source current now splits more ways, so the node steps **down**:
   **−34.4 mV** at `tt`/27 °C, **−28.0 mV** at `tt`/−40 °C, measured across a
   window in which `VDD` itself moves only **+3.2 mV**. It is a step in the
   shared bias, not a rail artefact.
2. This cell's own starve references follow it: `NDL` drops **−25.5 mV**
   (27 °C). In weak inversion that is most of a decade — the nA sink
   `XMDANT`, which is what sets `ND1`'s balance point against `XMDAPI`, is
   roughly halved.
3. `ND1` therefore drifts back **up** after the release: **28.3 mV → 569 mV**
   inside 300 µs at `tt`/27 °C. At ~0.55 V `XMDBNI` re-conducts, `TRIP`
   collapses from the rail, the release NAND takes `RSTB` back high and
   `RESETn` **re-asserts**.
4. Which disables `temp_core` again, restores `IBIAS`, restores `NDL`, lets
   `ND1` fall and `TRIP` recover — and the cycle repeats. A relaxation
   oscillator with a period set by the nA/fF constants of `ND1` and `TRIP`,
   which is why the measured windows are tens of microseconds and contain
   2–6 edges.

Everything the record shows follows from that, including the two features
that made it look like something else:

- **Ramp-rate independence.** The 10 V/s and 1 V/s points at the same corner
  chatter with near-identical windows (36.85 vs. 36.32 µs), a decade apart.
  Nothing in the loop above involves `dVDD/dt` — the trigger is a *load step*
  on the shared node, and the period is set by `ND1`'s own nA/fF drift, so
  `design/bias_core.md`'s slew-limited starved-loop window is ruled out (as
  is any comparator-threshold-noise story: `VREF`, `BIAS_OK` and `POR_RAW`
  each cross their threshold exactly once, well before the window opens, in
  every arm).
- **Temperature dependence.** The `IBIAS` step is *smaller* in the cold
  (−28.0 vs. −34.4 mV) **and** `ND1`'s post-release drift stops short:
  peak **425.7 mV** at −40 °C versus **569.0 mV** at 27 °C, against an
  `XMDBNI` conduction point that is *higher* in the cold. The cold corner
  simply never closes the loop. That is the whole −40 °C/27 °C split in the
  record, and it needed no appeal to "exponentially temperature-sensitive
  weak-inversion margin" in the abstract.

**The two `nokeeper_en_*` arms are the proof.** They change exactly one
thing — `temp_core`'s `EN` is tied to a rail instead of to `RESETn`, so the
output can no longer modulate the shared-node load — and the chatter vanishes
at every point. It vanishes in **both** directions, permanently enabled and
permanently disabled, which also rules out "temp_core enabled is just a
harder operating point". If the chatter were an instability inside this
cell's trip detector, neither tie could have touched it.

#### The fix: `XMRLK`, a release latch on `ND1`

The circuit's real defect is that **the release decision was never final**.
`XMAST` latches the *asserted* state (`RESETn` low holds `RSTB` high
independently of `TRIP`/`PGDG`) but there was no counterpart on the released
side, so `TRIP` had to keep winning an nA-scale comparison forever, against a
bias the release itself had just moved. `XMRLK` — one nfet, 1 µm / 1 µm,
`ND1` → `VSS`, gate `RESETn` — closes it symmetrically: once `RESETn` is
high, `ND1` is held at `VSS`, `TRIP` stays at the rail, and the release is
one-way regardless of where the nA balance drifts afterwards.

Three properties make it safe rather than merely effective:

- **It cannot latch prematurely.** `RSTB` = NAND(`TRIP`, `PGDG`), so `PGDG`
  low pins `RSTB` high and `RESETn` low *regardless of `TRIP`* — the latch
  can only arm after the deglitched rail is already good, which is after the
  one-shot has genuinely expired. The below-floor default (`ND1` pinned high,
  `TRIP` pinned low, `RESETn` asserted) is untouched, because `RESETn` low
  means `XMRLK` is off.
- **Re-arming after a brownout is unaffected.** `PGDG` falls → `RSTB` rises →
  `RESETn` falls → `XMRLK` opens, all before `ND1` has to move. `XMDIS`
  discharges `TIM` into an undisturbed trip detector exactly as before.
- **It costs no static current.** In the released state it sinks the same
  `XMDAPI` subthreshold leg `XMDANT` was already sinking (a few hundred pA
  with `TIM` parked at ~`VDD` − 0.58 V); it adds no crowbar path, and in the
  asserted state it is off. Sizing is the same 1 µm / 1 µm as `XMDBNI` — it
  only has to beat that sub-nA leg, three decades of margin.

**Verified, not argued**: `sim/por-ramp-rate/records/` re-runs the full
81-point PVT grid at all four ratified rates with `XMRLK` in place. Full
mechanism evidence:
[`sim/por-ramp-rate/control/results.md`](../sim/por-ramp-rate/control/results.md).
Decision record: [DR-016](../spec/decision-records/DR-016-por-ramp-rate-chatter-release-latch.md),
which supersedes DR-015's "recorded, not fixed — and localised to this cell's
trip detector" framing.

#### What this says beyond `por-ramp-rate`

DR-010 established the shared-`IBIAS` contract as a *static* one: a disabled
consumer must present high impedance so the node is not clamped. This finding
adds a **dynamic** clause that no cell-level testbench could have surfaced —
**enabling or disabling a consumer steps the shared node's operating point by
tens of millivolts, and every nA-biased decision hanging off that node moves
with it.** Any future consumer gated on `RESETn` (or on anything else that a
consumer's own output controls) inherits the same loop. The general defence
is the one taken here: a decision that the shared node can walk back must be
latched, not left as a standing analog comparison.

### Why the deglitch dwell cannot reject a VDD-level glitch

`por-glitch`'s finding (`RESETn` droops during a 300 ns / 0.2 V supply
glitch and, at a subset of corners, is still low 5.5 ms later) was
hypothesised in #56 to be `bias_core` collapsing below its own operating
floor and losing the deglitch filter's bias current — the same theme as
issue #55. `sim/por-glitch/control/run_glitch_probe.py` traces `VDD`,
`POR_RAW`, `PGDG`, `VREF`, `BIAS_OK`, `TIM`, `TRIP` and `RESETn` through the
glitch and the following tens of milliseconds, at two points chosen to
bracket the record's "recovers" / "stuck" split (same process/temperature,
different `VDD`):

| Point | min `PGDG` during the 300 ns glitch | `TIM` immediately after | time from glitch-end to release |
| --- | ---: | ---: | ---: |
| `tt_27c_2.97v` (record: "recovers") | 0.499 V | 0.926 V | 5.076 ms |
| `tt_27c_3.30v` (record: "stuck" at 5.5 ms) | 0.496 V | 0.927 V | 6.106 ms |

That refutes the bias-collapse hypothesis directly: `VREF` and `BIAS_OK`
wobble but never drop out, and `POR_RAW`/`PGDG` are back at the rail within
microseconds of `VDD` recovering — `bias_core` does **not** take an
appreciable time to restart from this glitch, unlike the multi-hundred-µs
restart this document's own [starved-loop window](#the-starved-loop-window)
and its brownout-restart branch measure after a genuine, sustained rail
collapse. The real mechanism is simpler and is entirely inside this cell:

1. `PGDG` is produced by `XMG1`/`XMG2`, two plain ratioed inverters
   referenced to `VDD` itself — **not** to the deglitch dwell capacitor
   `CDG`, which sits only on the `POR_RAW` input side of the chain
   (`NDG`). When `VDD` itself collapses, `PGDG` collapses with it,
   instantaneously, with no RC lag: the table above shows `PGDG` diving to
   ~0.5 V during the 300 ns glitch at every point.
2. `XMDIS`'s gate is `PGDGB` (`PGDG`'s inverted complement), and it is wired
   — deliberately, per [Deglitch dwell](#deglitch-dwell--cdg-is-bounded-on-both-sides)
   above — to **slam `TIM` back to `VSS` the instant `PGDG` falls**, which is
   exactly the mechanism that correctly regenerates a full pulse after a
   genuine brownout. It does not, and structurally cannot, distinguish "`PGDG`
   fell because `POR_RAW` is genuinely bad" from "`PGDG` fell because `VDD`
   itself is what collapsed". Both readings above show `TIM` discharged to
   ~0.93 V immediately after the glitch ends — the one-shot has been fully
   reset, not merely disturbed.
3. `RESETn` then regenerates a complete, freshly-timed reset pulse from that
   discharged `TIM` — one low, then release, **5.08–6.11 ms** later at these
   two points. (Before `XMRLK` landed, that release edge carried the same
   tens-of-µs 3-crossing chatter
   [above](#the-release-edge-chatter--a-relaxation-loop-through-the-shared-ibias-node-not-a-local-instability),
   since it is the same trip detector doing the same thing regardless of what
   charged `TIM`; it is now a single clean crossing, which makes this deck an
   independent confirmation of that fix on a release path `por-ramp-rate`
   never exercises.) The pulse **width scales with `VDD`**
   (`design/por_output_chain.md`'s own "trip is `VDD − V_sg`" finding: a
   higher rail needs a bigger swing on `TIM` before it trips), which is
   exactly why record `20260801-233813-32fbaa0`'s lower-`VDD` corners
   complete inside its fixed 5.5 ms observation window ("recovers") and its
   higher-`VDD` corners do not ("stuck") — one mechanism, one window effect,
   not two different circuit behaviours and not a filter that has lost its
   state.

**Conclusion — this is architecture-level, not a sizing miss.** The deglitch
dwell (`CDG`, 1.86–8.88 µs) bounds how long a `POR_RAW`-only disturbance
takes to reach `PGDG` *while `VDD` itself holds steady* — that is the
mechanism [Deglitch dwell](#deglitch-dwell--cdg-is-bounded-on-both-sides)
above measures and it is correct on its own terms. It provides **no**
protection against a disturbance on `VDD` itself, because `PGDG`'s
`VDD`-referenced inverters have no time constant on that path at all — there
is nothing for a longer or shorter glitch to be compared against. Rejecting a
`VDD`-level glitch by *filtering* would need a genuinely new element (e.g. a
locally-reserved, rail-independent hold on `XMDIS`'s trigger, or an entirely
separate rail-collapse detector) — real new circuit topology, not a resize of
`CDG`; see
[DR-014](../spec/decision-records/DR-014-por-glitch-vdd-level-immunity.md).
Full mechanism evidence:
[`sim/por-glitch/control/results.md`](../sim/por-glitch/control/results.md).

### But there *is* a `VDD`-glitch immunity boundary, and it is 0.5–0.65 V

DR-014's mechanism argument came with a stronger claim than the two points
behind it could carry: that the block is unprotected against a `VDD`
disturbance "of *any* depth or duration". A two-axis sweep
(`sim/por-glitch/control/run_depth_sweep.py`, 56 runs, two PVT points, two
circuit arms) measures it. **The duration half is confirmed exactly; the
depth half is not.**

| 300 ns glitch, rail floor | with `XMRLK` (as drawn) | without `XMRLK` (pre-#56) |
| --- | --- | --- |
| 0.2 V (`por-glitch`'s own choice) … 0.5 V | reset regenerates | reset regenerates |
| **0.65 V** … 1.4 V | **`RESETn` never moves** | reset regenerates |
| 2.0 V … 2.8 V | `RESETn` never moves | `RESETn` never moves |

Both PVT points swept — `tt`/27 °C/3.30 V and `ss`/125 °C/2.97 V — give the
identical boundary in each arm. On the **duration** axis (0.2 V floor held
from 10 ns to 30 µs, spanning and overshooting the whole 1.86–8.88 µs dwell),
every run regenerates a pulse in both arms: three decades of duration, no
dependence, which is the dwell's absence from this path measured rather than
argued.

Two things fall out:

- **`XMRLK` buys more than a volt of rail floor**, as a side effect of making
  the release one-way. Without it, a glitch merely dragging `TIM` below its
  trip point re-asserts reset — a 300 ns dip to 1.4 V does it, a dip that
  never takes the rail near `VPOR↓` and that no spec row asks this block to
  respond to. With it, `TIM` can be disturbed freely; only a rail collapse
  deep enough to deassert `POR_RAW` *and* take `RESETn`'s own supply with it
  gets through.
- **0.2 V is not a representative glitch depth.** It is roughly 3× below the
  measured boundary and below the level at which this cell's push-pull output
  still has a supply to hold high with, so `por-glitch`'s 0/81 measures the
  rail collapsing rather than a deglitch decision. Above the boundary the
  dwell is visibly doing its designed job — at `ss`/125 °C with a 0.65 V
  floor, `POR_RAW` touches −23 mV for 100 ns and `RESETn` never moves.

Whether `por-glitch`'s check should therefore be re-cut at a depth above the
boundary, and whether "must never move" should become "must regenerate
exactly one correctly-shaped pulse", is a spec judgment on a ratified row and
belongs to #1 — recorded, with the number that judgment needs, in
[DR-017](../spec/decision-records/DR-017-por-glitch-representative-depth.md).
The testbench is left exactly as written and its 0/81 stands. Full evidence:
[`sim/por-glitch/control/depth_results.md`](../sim/por-glitch/control/depth_results.md).

## Iq budget

[`por-iq`](../spec/target-spec.md#por-iq) is **<1 µA**, quoted in the
`RESETn`-asserted / sensor-disabled state, and per DR-007's accounting rule 1
it is a **shared** budget across `bias_core` (#11), `por_comparator` (#10) and
this cell — not a per-cell allowance.

This cell's standing draw is the two 10 nA reference legs plus leakage. Every
other branch is a switched tail that conducts only while a node is slewing,
and the trip detector is nA-limited by construction (a CMOS inverter there
would sit in its own high-gain region for hundreds of microseconds against a
0.5 V/ms ramp and burn more than the whole budget on its own).

At the binding corner **FF / +125 °C / 3.63 V**:

| Item | Current | Note |
| --- | ---: | --- |
| `por_output_chain` own draw, `RESETn` asserted | **31.6 nA** | measured `iq_asserted_1x_na`; cross-checked from two other stimuli (`iq_ramp_top_na`, and the deglitch record's own pre-release sample) to the same value |
| `por_output_chain` own draw, `RESETn` released | 25.4 nA | lands in [`iq-total`](../spec/target-spec.md#iq-total), not `por-iq` |
| `por_comparator` own draw (#10, measured) | 292 nA | from `design/por_comparator.md` |
| Idealised `IBIAS` reference (bias_core's branch) | 500 nA | charged **once** to `por-iq` by rule 1; already inside #10's recorded `iq_run_ua` |
| **Running total against `por-iq`** | **~824 nA** | **~176 nA left** for `bias_core`'s own overhead |

Across the whole grid this cell's asserted-state draw is **24.96 … 31.63 nA**
— about **3 %** of the shared budget, and about 6 % of what is left after
#10's share.

**The 500 nA is deliberately not counted twice.** #10's `iq_run_ua` already
charges the full idealised reference to `por-iq` under rule 1; adding this
cell costs its own 31.6 nA and nothing more. What #11 must resolve is
**upstream of both**: `temp_core`, `por_comparator` and `por_output_chain`
each hang their *own* diode-connected NMOS off the shared `IBIAS` node, so a
single 0.5 µA source feeding all three does not deliver 0.5 µA to each — it
splits. That is a `bias_core` topology question (one mirror gate line
distributed to N consumers, versus N independent current outputs), it is
`target-spec.md` §5's already-flagged accounting risk, and this cell does not
pre-absorb it by relaxing anything. What this cell *does* do about it is
quantify its own tolerance to being wrong — see next.

## Hand-off to #11: the `IBIAS` envelope is the real constraint

Every internal current here is a ratio of `IBIAS`, so both time constants
scale as 1/`IBIAS`. `bias_core` has not landed, so rather than assert two
numbers against one idealised 0.5 µA source, each record runs **two identical
DUTs side by side on the same rail** at different `IBIAS`, chosen to stress
the target in the direction that can fail it:

| Record | Stress DUT | Why that direction | Result |
| --- | --- | --- | --- |
| pulse | **3× nominal** (1.5 µA) | more current ⇒ *faster* timer ⇒ shorter pulse ⇒ threatens the ≥1 ms floor | ≥ **1.580 ms** at every point |
| deglitch | **0.5× nominal** (0.25 µA) | less current ⇒ *slower* filter ⇒ longer dwell ⇒ threatens the ≤10 µs ceiling | ≤ **8.88 µs** at every point |

So the cell as drawn is proven over an `IBIAS` envelope of **0.5× … 3×
nominal** across the full PVT grid. That is the number #11 should design
against, and the two ends are not equally comfortable:

- The original 28 × 28 µm timer plates led to an extrapolated limit of
  roughly 4.7× nominal `IBIAS`. For the 21 × 28 µm plates, the binding
  corner clears 1 ms at 3× and misses at 4.7×.
  [High-bias comparison](../sim/por-output-chain-pulse/control/results.md)
- **The ≤10 µs dwell ceiling is the tighter side**: 8.88 µs at 0.5× leaves
  ~11 %, so `IBIAS` must not fall below about **0.44× nominal** at the
  SS / −40 °C corner. If #11 cannot hold that, the fix here is a *smaller*
  `CDG` (which costs glitch-rejection margin at the fast corner, per
  [Deglitch dwell](#deglitch-dwell--cdg-is-bounded-on-both-sides)) — a
  trade-off to make against #11's real numbers, not pre-emptively.

> **#11's real numbers are now in, and the 0.44× floor is not held (issue
> #221, [DR-024](../spec/decision-records/DR-024-por-output-chain-real-ibias-delivery.md)).**
> [`sim/por-output-chain-ibias-sharing/`](../sim/por-output-chain-ibias-sharing/)
> meters this cell's own `IBIAS` pin on the real four-cell shared node and
> measures **0.344×–1.155× nominal `RESETn`-asserted, 0.182×–0.608× nominal
> `RESETn`-released** — 61 of 81 PVT points under the 220 nA floor in the
> released state, worst `ss_-40c_2.97v` at 0.182×, identically at both netlist
> levels. The deglitch row's stress DUT above is therefore **no longer 0.5×**:
> it is re-cut to the measured worst case (91.0251 nA) and the ≤10 µs ceiling
> now **fails** at most corners. The "if #11 cannot hold that, shrink `CDG`"
> escape hatch is not sized for a 2.4× shortfall — DR-024 works the four
> available levers with arithmetic and routes them to
> [#235](https://github.com/2AMLogic/gf180-temp-por/issues/235) and
> [#236](https://github.com/2AMLogic/gf180-temp-por/issues/236). Read the row
> above as the *cell's own tolerance*, not as a claim that the assembly stays
> inside it.

## Below the operating floor

This is the regime DR-004 assigns to this cell, and it is the one place where
"no static current" and "defined output state" have to hold *simultaneously*
with the bias core dead. The chain of dead-circuit defaults:

1. Bias legs dead ⇒ `PDN` ≈ VDD, `NDL` ≈ 0.
2. `POR_RAW` low or undriven ⇒ `NDG` high ⇒ `PGDG` low ⇒ `PGDGB` high, which
   grounds `TIM`.
3. `XMDAPI` has V_sg = VDD (on) against a sink whose gate is at `NDL` ≈ 0
   (off) and which is 40× smaller in W/L ⇒ `ND1` pins **high**.
4. `XMDBNI` then has V_gs = VDD against an off PMOS source 20× smaller ⇒
   `TRIP` pins **low**.
5. `TRIP` low and `PGDG` low ⇒ the release NAND's two parallel PMOS against
   its series NMOS stack pin `RSTB` to **VDD**.
6. `RSTB` = VDD ⇒ `XMON` fully on, `XMOP` fully off ⇒ `RESETn` **asserted**,
   and `XMAST` latches step 5 independently of steps 1–4.

Every one of those steps is a *ratio* of geometries, not a bias condition,
which is what makes it work at 10 mV of rail. None of them carries static
current in the settled state. The floor record measures the end of that chain
directly (1.74 mV worst case, ≤0.0055 × VDD), including the pathological case
where `POR_RAW` is driven high below the comparator floor.

### Confirmed against a *starved* bias, not just a dead one (#55)

The floor record ramps the rail from 0 V, so the whole cell is cold together.
Issue #55 asked the harder version of the question — the cell **released and
warm**, then the rail collapsing to 1.0 V with `IBIAS` cut from under it — as
part of root-causing `sim/por-brownout/`'s 0/81 result.
`sim/por-brownout/control/results.md` § C drives `POR_RAW` low at that rail
and sweeps the current still reaching `IBIAS`:

| `IBIAS` in dip | `RESETn` reaches 0.1 × VDD at | `RESETn` at end of dwell | I sunk at the 100 mV valid-low bound |
| --- | --- | --- | --- |
| 500 nA (1×) | 3.70 µs | 0.000000 V | **+71.1 µA** |
| 250 nA (0.5×) | 4.60 µs | 0.000000 V | **+71.1 µA** |
| 50 nA (0.1×) | 6.40 µs | 0.000000 V | **+71.1 µA** |
| **0 nA** | 7.30 µs | 0.000000 V | **+71.1 µA** |

The sink current is *identical* down to zero bias, and the only thing losing
`IBIAS` costs is ~3.6 µs of turn-on delay. That is the dead-circuit chain
above doing exactly what it was sized to do: once `RSTB` is at VDD, `XMON`'s
gate drive is the rail, not the bias. **This cell is therefore not the
limiter in the `por-brownout` failure** — the decision never reaches it. See
[DR-011](../spec/decision-records/DR-011-brownout-falling-slew-limit.md).

One caveat this control did surface, and it belongs to this cell: the
deglitch dwell is bias-starved in that state too. On the assembly with
`POR_RAW` restored artificially at +19.6 µs into the dip, `RESETn` took until
+52.3 µs to resolve — roughly **33 µs** of deglitch against the
[1.86–8.88 µs](#deglitch-dwell--cdg-is-bounded-on-both-sides) measured at
nominal and half `IBIAS`. Nothing downstream should assume the published
dwell holds while the shared core is collapsed.

## Area — flagged for #17

Not a target this issue owns ([`area`](../spec/target-spec.md#area) is
`[TBD-#17]`), but the number should not be a floorplanning surprise:

- `CTIM` = 4 × 21 µm × 28 µm = **2 352 µm²** of MIM, plus `CDG` at 121 µm² —
  **2 473 µm²**, ~0.0025 mm². The transistors are negligible beside it.
- The driver is the Iq budget again: at 2.5 nA, a 1 ms pulse needs ~2.5 pC,
  and 2 fF/µm² MIM turns that into area directly. Halving `CTIM` means
  halving the charge current to keep the pulse, and 1.25 nA is uncomfortably
  close to `XMDIS`'s own I_off at FF / +125 °C — which is the failure the
  narrow `XMDIS` above exists to avoid.
- MIM sits on metal 3/4, so it may be **stackable over** the resistor-heavy
  `por_comparator` divider rather than costing separate floor area. Whether
  that is allowed is a DRC/layout call for #17, not one to make here.

## Post-layout re-run (issue #86)

The three testbenches above were re-run against
[`layout/postlayout/por_output_chain.spice`](../layout/postlayout/por_output_chain.spice)
(#82/PR #180's direct-extraction flow) instead of `design/por_output_chain.sch`,
full 81-point PVT grid, same stimulus:

| Evidence | Netlist provenance | Supersedes (schematic record) |
| --- | --- | --- |
| [`sim/por-output-chain-pulse/records/20260811-055201-d0ee17d.md`](../sim/por-output-chain-pulse/records/20260811-055201-d0ee17d.md) | extracted | `20260802-205904-bdc077d` |
| [`sim/por-output-chain-deglitch/records/20260811-095259-865cea8.md`](../sim/por-output-chain-deglitch/records/20260811-095259-865cea8.md) | extracted | `20260802-205904-bdc077d` |
| [`sim/por-output-chain-floor/records/20260811-125812-8e43e14.md`](../sim/por-output-chain-floor/records/20260811-125812-8e43e14.md) | extracted | `20260802-205904-bdc077d` |

**All three are 81/81 PASS**, same as the schematic records they supersede —
no spec-row check that passed at the schematic level fails post-layout. The
deglitch and floor rows cite clean-tree re-runs rather than this cell's first
post-layout pass: `20260811-055634-d0ee17d` and `20260811-055424-d0ee17d`
were both minted against uncommitted work and are stamped "not citable as a
clean-tree result" in their own `Netlist provenance` field (`sim/README.md`
§ "Citing a 'taken against a dirty working tree' record").
`20260811-095259-865cea8` (used below, "Root cause of the deglitch
asymmetry") reproduces `…-055634-…`'s numbers exactly on a clean tree;
`20260811-125812-8e43e14` does the same for `…-055424-…`. Neither the pulse
row nor its record needed re-running — it was never stamped.

The **Supersedes** column above names the *schematic* record each row
displaces at the doc level, which for the two re-run rows is one link further
back than the record's own `Supersedes` field: `20260811-095259-865cea8`
supersedes `20260811-094940-4249351`, which supersedes the stamped
`20260811-055634-d0ee17d`, which supersedes `20260802-205904-bdc077d`;
`20260811-125812-8e43e14` reproduces the stamped `20260811-055424-d0ee17d`,
which supersedes the same schematic record. See
[#209](https://github.com/2AMLogic/gf180-temp-por/issues/209).

**Post-layout evidence on the star extraction, klt 0.6.0 (#322).** The table
above was taken on the extraction #314 retired. All three grids were re-run,
full 81-point PVT, against the `layout/postlayout/por_output_chain.spice` that
#322 committed (the per-net star model described below), same stimulus:

| Evidence (klt 0.6.0) | Netlist provenance | Supersedes (pre-#314 record) |
| --- | --- | --- |
| [`sim/por-output-chain-pulse/records/20261002-175842-1b8a4da.md`](../sim/por-output-chain-pulse/records/20261002-175842-1b8a4da.md) | extracted (star) | `20260811-055201-d0ee17d` |
| [`sim/por-output-chain-deglitch/records/20261002-180956-d4369b3.md`](../sim/por-output-chain-deglitch/records/20261002-180956-d4369b3.md) | extracted (star) | `20260811-210344-5ea1df3` |
| [`sim/por-output-chain-floor/records/20261002-181248-add3577.md`](../sim/por-output-chain-floor/records/20261002-181248-add3577.md) | extracted (star) | `20260811-125812-8e43e14` |

**All three are 81/81 PASS, on a clean tree.** The deglitch and floor grids
were first run back-to-back with the pulse grid's outputs still uncommitted,
so `20261002-180124-1b8a4da` and `20261002-180712-1b8a4da` carry the harness's
"taken against a dirty working tree" stamp; the clean-tree records cited above
reproduce their result and spread tables byte-for-byte. The deglitch row
supersedes `20260811-210344-5ea1df3` rather than `…-095259-…` because that is
the newest pre-#314 post-layout deglitch record, the one taken at DR-027's 30 µs
qualifying dip and the real delivered `IBIAS`. What moved, and by how much, is
in ["The pulse-width / dwell-time delta"](#the-pulse-width--dwell-time-delta)
below.

**Current post-layout evidence: the klt 0.8.0 extraction (#761).** #400 moved
the layout's `klt` pin to 0.8.0 and regenerated `layout/postlayout/`. The
drawn devices came out byte-identical; the parasitic network did not — for
this cell 159 cards on 18/18 nets, ΣR 66 805 Ω, ΣC 926.1 fF, of which
8.770 fF is net-to-net coupling, against 131 cards on 18/20 nets, 66 418 Ω,
901.4 fF and 81.195 fF on the 0.6.0 extraction. All three grids were re-run
against it on the batch fleet, full 81-point PVT, same stimulus, each on a
clean tree:

| Evidence (current) | Netlist provenance | Supersedes (klt 0.6.0 record) |
| --- | --- | --- |
| [`sim/por-output-chain-pulse/records/20261205-101551-836d27e.md`](../sim/por-output-chain-pulse/records/20261205-101551-836d27e.md) | extracted | `20261002-175842-1b8a4da` |
| [`sim/por-output-chain-deglitch/records/20261205-101551-836d27e.md`](../sim/por-output-chain-deglitch/records/20261205-101551-836d27e.md) | extracted | `20261002-180956-d4369b3` |
| [`sim/por-output-chain-floor/records/20261205-101551-836d27e.md`](../sim/por-output-chain-floor/records/20261205-101551-836d27e.md) | extracted | `20261002-181248-add3577` |

**All three are 81/81 PASS.** Per
[DR-030](../spec/decision-records/DR-030-evidence-artifact-store.md) these
records' raw logs and netlist snapshots live in the artifact store, named by
the manifests beside them under `manifests/artifacts/`. No verdict moved:
every timing figure came back within 1.5 % of the 0.6.0 extraction, toward
schematic, and the floor did not move at all. The tables in
["The pulse-width / dwell-time delta"](#the-pulse-width--dwell-time-delta)
below carry this extraction as their fourth column.

**Deglitch on the current extraction (#324).** `d865fa6f` (2026-12-20) trimmed
the `NBTOP` and `NDG` loads behind the brownout rung; the extraction now reads
151 cards on 18/18 nets, ΣR 64 904 Ω, ΣC 901.0 fF, of which 8.239 fF is
coupling, and the deglitch grid was re-run against it on the batch fleet from a
clean tree:

| Evidence (current) | Netlist provenance | Supersedes |
| --- | --- | --- |
| [`sim/por-output-chain-deglitch/records/20261228-091433-a5254e0.md`](../sim/por-output-chain-deglitch/records/20261228-091433-a5254e0.md) | extracted | `20261228-065546-844896f` (itself superseding the klt 0.8.0 record `20261205-101551-836d27e`) |

**79/81 PASS.** `dwell_pgdg_stress_us` still resolves at all 81 points and
every corner still trips inside the 30 µs qualifying dip, but the 1 µs
chatter check `pgdg_min_during_chatter` now fails at `ff_125c_2.97v` (2.394 V
against its 2.5 V floor) and `ff_125c_3.30v` (2.495 V), and the 1.05 µs burst
leaves the one-shot's timer node 17 mV above its own floor at
`ff_125c_3.63v` — see ["The pulse-width / dwell-time
delta"](#the-pulse-width--dwell-time-delta) below. The pulse and floor grids
have not been re-run on this extraction; their latest records are the klt
0.8.0 ones in the table above.

### What "extracted" means for this cell specifically

Per [`layout/postlayout/AUDIT.md`](../layout/postlayout/AUDIT.md)'s
`por_output_chain` row: **33 drawn devices, 0 ideal** — every device in this
cell, including the deglitch one-shot's two MiM caps (`XCDG` and the 4×
`XCTIM` instances, 5 total), is drawn and extracted, not schematic-ideal. This
is a **stronger** result than #18's original framing anticipated (which
expected `XCDG`/`XCTIM` to still be schematic-ideal splices with parasitics
added only on the surrounding routing) — see the issue's own "Dependency
re-check" addendum. All 18 nets carry interconnect parasitics, across 159
cards (ΣR 66 805 Ω, ΣC 926.1 fF, of which 8.770 fF is net-to-net coupling);
the well and substrate ties are the two the extraction deck's connectivity
stack does not reach, tied per the schematic per AUDIT.md's "Body, well and
plate ties" table. (Those figures are re-read from the committed `AUDIT.md`
as of #761, 2026-12-05 — the klt 0.8.0 extraction #400 regenerated. On the
0.6.0 star extraction they read 18/20 nets across 131 cards, ΣR 66 418 Ω,
ΣC 901.4 fF with 81.195 fF of coupling, almost all of it the deglitch timing
cap's plate overlap to the ground rail; they read `18/30` nets and ΣC
828.6 fF when this section was written. The untied nets that disappeared in
between were MiM plate/well ties, and ΣC moved each time the extraction was
regenerated against a newer `klt`. The records below are unedited and remain
accurate for the netlist they name.) The 5 MiM caps
are extracted as `cap_mim_2f0_m4m5_noshield` and emitted as the
electrically-identical `cap_mim_2f0_m3m4_noshield` (klayout-tools#315 — same
2.0 fF/µm² device, stack-variant name only, not a splice or a schematic
fallback).

### `XMBD`/`IBIAS` watch item: clean, and re-measured under the star parasitic model

The Watch item this re-run was asked to check: that the extraction's spliced
parasitics do not introduce a spurious series device into the `IBIAS` path,
where `XMBD`'s local mirror diode has none by design.

It has now been answered twice, against two different parasitic models, and
the second answer is the load-bearing one — because the first rested partly on
an argument the model change retired.

**First answer (pre-#314 extraction, record `20260811-055201-d0ee17d`)**

- **Measurement, against the netlist that record ran on**:
  `iq_asserted_1x_na` (this cell's own `IBIAS`-referenced draw) is
  **27.7701 nA post-layout vs. 27.7702 nA schematic** at `tt_27c_3.30v` — a
  4-ppm difference, i.e. unchanged to the precision this harness reports. A
  series impedance in the `IBIAS` path would show up here as a DC
  operating-point shift (the mirror's own gate-source bias would move); it did
  not.
- **Topology, at the time**: that netlist tied `IBIAS`'s parasitic model as a
  **shunt** — one series R into a dangling `IBIAS__par` node carrying the
  net's lumped C, with `XMBD`/`XMN1` both still on the `IBIAS` node itself —
  so no extracted resistance *could* sit between them. That was the same
  construction every net in that extraction got; `IBIAS` was not a special
  case. **This leg no longer holds**: it was a statement about the model, and
  #314 changed the model.

**Second answer (post-#314 star extraction, record `20261002-145833-6dc0f39`, #319)**

#314 regenerated `layout/postlayout/` against the `klt` pinned in
`layout/toolchain.json`, whose parasitic model is a per-net **star**: each
device terminal on a net becomes a `<net>__t<k>` node and the net's lumped
series resistance is split across the arms joining them. In the committed
`layout/postlayout/por_output_chain.spice` that is three arms on `IBIAS`
(ΣR 4398.7 Ω, ΣC 45.3 fF — the same lumped totals as before, redistributed):

```
RIBIAS_t0 IBIAS__t0 IBIAS 2199.33055      XMN1 gate     (no DC current)
RIBIAS_t1 IBIAS__t1 IBIAS 1099.665275     XMBD drain    (carries I_IBIAS)
RIBIAS_t2 IBIAS__t2 IBIAS 1099.665275     XMBD gate     (no DC current)
CIBIAS    IBIAS VSS  4.5280553e-14
```

`X12` (`XMBD`, 4 µm/4 µm) has its drain on `IBIAS__t1` and its gate on
`IBIAS__t2`, so the model **does** put resistance between two terminals the
schematic shorts — exactly the shape this watch item was written to look for.
It is a model artefact rather than a layout finding (a star about a fictitious
hub, not the drawn route), but that is not a reason to leave it unmeasured.

- **What the topology actually costs, before measuring.** Two of the three
  arms land on MOS gates, which carry no DC current, so the drop is not
  across ≈2.2 kΩ: the whole `IBIAS` pin current flows through `RIBIAS_t1`
  alone. The testbench forces 500 nA into the pin (1.5 µA at the 3× DUT), so
  that is **0.550 mV** (1.65 mV at 3×). Both gates still sit at exactly
  `V(IBIAS)` in DC. The consequence is therefore not a gate-bias error at
  all — it is that `XMBD` stops being *exactly* diode-connected: its `Vds`
  sits 0.550 mV below its `Vgs`, and the mirrored current moves only through
  `XMBD`'s own output conductance. That predicts a small effect; it does not
  prove one, so:
- **Measurement, against the current netlist** (`tt` process column,
  3 temperatures × 3 supplies, record `20261002-145833-6dc0f39`):
  `iq_asserted_1x_na` is **+56 to +86 ppm** against record
  `20260811-055201-d0ee17d`'s own `tt_*` rows — 27.7701 → **27.7721 nA** at
  `tt_27c_3.30v` — and `iq_asserted_3x_na` **+126 to +189 ppm**.
  `iq_released_1x_na` moves by the same +58 to +90 ppm. Against the 400 nA
  self-imposed ceiling this cell holds for its share of
  [`#por-iq`](../spec/target-spec.md), a 2 pA shift is nothing.

**Verdict: the watch item is clean, and is now closed on a measurement taken
under the model that *can* express the failure** rather than on an argument
that the failure could not be represented. The star model does put in-path
resistance between a net's own device terminals; on `IBIAS` it lands where no
DC current flows (two gates) plus 1099.67 Ω where 500 nA does, and the
mirror's delivered current is unmoved to within 10⁻⁴.

Two things this does **not** close:

- **The ~2 % one-shot widening the same record shows** — since closed on the
  full grid by #322; see
  ["The pulse-width / dwell-time delta"](#the-pulse-width--dwell-time-delta).
  As #319 left it: `tpulse_1x_ms` and
  `tpulse_3x_ms` are **+1.97 % to +2.01 %** across the nine points against
  `20260811-055201-d0ee17d`'s `tt_*` rows (5.90136 → 6.01875 ms at
  `tt_27c_3.30v`), uniformly and in addition to the ~2 % the pre-#314
  extraction already added over schematic. The one-shot is a current-starved
  ramp and the regenerated extraction carries ΣC 901.4 fF against the
  previous 828.6 fF, plus 81.195 fF of now-real inter-net coupling
  (`layout/postlayout/AUDIT.md`), so a longer ramp is the expected direction
  and it only *adds* margin over the ≥1 ms floor. But the published binding
  minimum (4.31816 ms at `ff_-40c_2.97v`) is off the `tt` column, so the
  numbers in ["The pulse-width / dwell-time delta"](#the-pulse-width--dwell-time-delta)
  below remain `20260811-055201-d0ee17d`'s and remain correct for the netlist
  that record names — they are not yet restated against the star extraction.
- **`v_asserted_1x_mv` is ~4× larger** (0.78 nV → 3.80 nV at `tt_27c_3.30v`).
  Both are solver noise around a hard logic low against a 300 mV limit; the
  ratio is large only because the quantity is ~10⁸ times smaller than the
  check it is measured against.

The first is a grid-scale restatement rather than a watch-item question —
restating it needs the process axis this record does not have, and the deglitch
and floor post-layout records have not been probed against the star extraction
at all. Tracked as
[#322](https://github.com/2AMLogic/gf180-temp-por/issues/322), together with
the two `testbench-postlayout/tb.json` provenance notes that still described the
retired extraction — both now done. The full grid confirms #319's reading
across the process axis: `iq_asserted_1x_na` moves **+0.006 % to +0.009 %** at
all 81 points against `20260811-055201-d0ee17d`
(record `20261002-175842-1b8a4da`), and on the klt 0.8.0 extraction
(record `20261205-101551-836d27e`) `iq_asserted_1x_na` reads 27.7715 nA at
`tt_27c_3.30v`, within 5 ppm of the pre-#314 figure. The second needs nothing: it is two noise
values (on the full grid, 0.5–1.8 nV before, 3.2–8.0 nV now, against 300 mV).

### The pulse-width / dwell-time delta

> **Which extraction these numbers belong to** (2026-10-02, #322). The
> post-layout column below is the three **star-extraction** records listed in
> [Post-layout re-run](#post-layout-re-run-issue-86) —
> `20261002-175842-1b8a4da` (pulse), `20261002-180956-d4369b3` (deglitch) and
> `20261002-181248-add3577` (floor), each a full 81-point grid on a clean tree.
> The pre-#314 column is the records they supersede (`20260811-055201-d0ee17d`,
> `20260811-210344-5ea1df3`, `20260811-125812-8e43e14`), kept beside it so the
> movement is visible; those records stay accurate for the netlist they name.
> The schematic baseline is `20260802-205904-bdc077d` for the pulse and floor
> rows and `20260811-210054-613ccb0` (the 30 µs-dip, real-`IBIAS` deck) for the
> deglitch rows. Before #322 this section published the pre-#314 column alone.
>
> **The current extraction** (2026-12-05, #761). The last column of each table
> below is the klt 0.8.0 extraction — `20261205-101551-836d27e` for all three
> testbenches, full 81-point grids on a clean tree — which supersedes the 0.6.0
> records. The earlier columns stay so both moves are visible.

PR #180's own smoke sim on this cell put the post-layout one-shot at `+2.09 %`
on `t_release_ms` at `tt_27c_3.30v`, which is where `layout/README.md` /
`sim/README.md`'s framing — "a post-layout claim taken on these netlists should
be a timing/edge claim" — comes from. The full grids confirm it and give the
shape across the whole PVT grid instead of one point.

**`por-reset-pulse` (the one-shot width) widens by +2.9 % to +3.7 % over
schematic** on the current extraction. The pre-#314 extraction added +1.9 %
to +2.4 %, the 0.6.0 star extraction +1.8 % to +2.3 % more, and the klt 0.8.0
extraction takes −0.77 % to −0.94 % back — consistent with parasitic C
loading a nA-scale current-starved ramp: ΣC went 828.6 → 901.4 → 926.1 fF,
while the inter-net coupling the 0.8.0 extraction reports fell from 81.195 fF
to 8.770 fF:

| Quantity | Schematic | Pre-#314 extraction | Star extraction (0.6.0) | klt 0.8.0 extraction (current) | Δ vs. 0.6.0 | Δ vs. schematic |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `tpulse_1x_ms` min (`ff_-40c_2.97v`, the binding corner) | 4.2172 | 4.31816 | 4.41377 | **4.37244** | −0.94 % | **+3.68 %** |
| `tpulse_1x_ms` max (`ss_125c_3.63v`) | 7.75505 | 7.90046 | 8.04306 | 7.98088 | −0.77 % | +2.91 % |
| `tpulse_3x_ms` min (`ff_-40c_2.97v`) | 1.57985 | 1.61748 | 1.65314 | **1.63771** | −0.93 % | +3.66 % |
| `tpulse_3x_ms` max (`ss_125c_3.63v`) | 2.82289 | 2.87708 | 2.92883 | 2.90625 | −0.77 % | +2.95 % |
| `tpulse_1x_ms` at `tt_27c_3.30v` (nominal; PR #180's smoke point) | 5.78035 | 5.90136 | 6.01875 | 5.96775 | −0.85 % | +3.24 % |

**The binding corner is re-identified from each grid, not carried over**:
the minimum of all 81 `tpulse_1x_ms` rows in `20261002-175842-1b8a4da` is
`ff_-40c_2.97v`, and so is the minimum of `tpulse_3x_ms` — the same
`FF / −40 °C / 2.97 V` corner
["The one-shot is a current-starved ramp"](#the-one-shot-is-a-current-starved-ramp-and-its-trip-is-vdd--v_sg)
predicts — and the maximum stays at `ss_125c_3.63v`; both hold in
`20261205-101551-836d27e`. #319's `tt`-column probe saw a uniform +1.97 % to
+2.01 %; across the process axis the 0.6.0 shift was **not** uniform — +1.78 %
(`ss_125c_2.97v`) to +2.26 % (`ff_-40c_3.63v`), the largest shifts at the
cold/fast end — and the 0.8.0 shift back is +0.77 % to +0.94 % at every point.
The pulse is still wider than schematic at all 81 points, so the binding
minimum sits *away* from the ≥1 ms floor: **4.37 ms at nominal `IBIAS` and
1.64 ms at 3× `IBIAS`** on the current extraction (4.41 / 1.65 on the 0.6.0
one), both comfortably over 1 ms.

**`por-reset-valid-floor` does not move.** Every one of the 81 points is
within −0.05 % to +0.03 % of the pre-#314 record, and within −0.002 % to
+0.009 % of the 0.6.0 record. Worst-case ratio **0.00594 × VDD** at
`sf_125c_2.97v` (pre-#314 0.00594×, schematic 0.0055×; 17× under the 0.1×
limit), worst-case absolute **1.972 mV** at `ss_-40c_2.97v` (pre-#314
1.972 mV, schematic 1.74 mV; 152× under 300 mV) — the same corners and the
same values on both later extractions. The floor is a DC
leakage-against-pull-down ratio, and nothing the star model adds carries DC
current on that path.

**The deglitch dwell is where the extractions moved things most — and the
0.6.0 star extraction moved them *longer*, on both edges.** The pre-#314
extraction shortened the falling (qualifying-dip) edge and lengthened the
rising one against schematic; the asymmetry is diagnosed in
[Root cause of the deglitch asymmetry](#root-cause-of-the-deglitch-asymmetry-and-why-cdg-is-not-resized-issue-182)
below. On the 0.6.0 extraction every falling-edge dwell is **+7.4 % to
+13.3 %** longer than on the retired one, and every rising-edge dwell **+5.9 %
to +7.1 %** longer — several times the ~2 % the one-shot moved. On the klt
0.8.0 extraction they then came back **−1.51 % to −0.65 %** (falling) and
**−0.77 % to −0.65 %** (rising) — the same direction and size as the one-shot
this time. On the current extraction, which trimmed the `NDG` load the
dwell is set by, every falling-edge dwell shortens again: `dwell_pgdg_stress_us`
by **−17.6 % to −10.2 %** against the 0.8.0 record. At matched corners
(nominal `IBIAS`, `dwell_pgdg_1x_us`):

| Corner | Schematic | Pre-#314 extraction | Star extraction (0.6.0) | klt 0.8.0 (#761) | NDG/NBTOP trim (current) | 0.8.0 Δ vs. 0.6.0 | 0.8.0 Δ vs. schematic | current Δ vs. schematic |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ff_125c_2.97v` | 1.86 | 1.34 | 1.50 | 1.48 | **1.25** | −1.3 % | −20.4 % | −32.8 % |
| `ff_125c_3.63v` | 2.01 | 1.28 | 1.45 | 1.43 | **1.19** | −1.4 % | −28.9 % | −40.8 % |
| `ss_-40c_2.97v` | 4.41 | 4.17 | 4.48 | 4.45 | 3.99 | −0.7 % | +0.9 % | −9.5 % |
| `ss_-40c_3.63v` | 4.58 | 4.06 | 4.39 | 4.35 | 3.88 | −0.9 % | −5.0 % | −15.3 % |

So the asymmetry against schematic **persists** — the falling edge is still
shorter than schematic at 80 of 81 points on the klt 0.8.0 extraction, its
rising edge (`dwell_rise_1x_us`) +15.5 % to +22.7 % longer there (+16.3 % to
+23.6 % on the 0.6.0 one) — and on the current extraction the erosion of the
falling edge is no longer partly reversed but deepened. That
matters on the side of this filter the design treats as tight
(["Deglitch dwell"](#deglitch-dwell--cdg-is-bounded-on-both-sides): "this
capacitor is not free to grow"):

- The grid-wide minimum falling dwell at nominal `IBIAS` is **1.19 µs at
  `ff_125c_3.63v`** (1.43 µs on the 0.8.0 extraction, 1.45 µs on 0.6.0,
  1.28 µs pre-#314, 1.86 µs schematic). Against the **1.07 µs** dwell of the
  documented prior failure (the pre-resize `CDG` = 98 fF cut, which let a 1 µs
  qualifying glitch through at 30/81 points), that is **11 % above** it, where
  the 0.8.0 extraction sat 34 % above, the 0.6.0 one 36 %, the pre-#314 one
  20 % and the schematic 74 %.
- `pgdg_min_during_chatter` — the direct measurement that a 1 µs `POR_RAW`
  glitch does not move the filter output — **falls below its 2.5 V bound on the
  current extraction: 2.394 V at `ff_125c_2.97v` and 2.495 V at
  `ff_125c_3.30v`** (record `20261228-091433-a5254e0`, the record's two
  FAILs). On the 0.8.0 extraction its grid minimum was 2.680 V at the same
  corner, **+7.2 % headroom**, where the 0.6.0 extraction left +7.8 %
  (2.695 V) and the pre-#314 one +1.4 % (2.536 V). At the wider 1.05 µs burst
  (`pgdg_min_during_wide_chatter`) the minimum is 2.275 V (2.626 V on 0.8.0,
  2.643 V on 0.6.0, 2.452 V pre-#314), and `tim_loss_wide_pct` is no longer
  negative everywhere: **+46.7 % at `ff_125c_3.63v`**, where
  `tim_min_during_wide_chatter_v` bottoms at **0.267 V against its 0.25 V
  bound** (0.8.0: never below 0.39 V, worst −0.093 %). The wide burst now
  discharges nearly half of the one-shot's timer node at that one corner
  without restarting it (`tpulse_after_chatter_ms` = 6.68 ms there, inside
  its 1–9 ms bounds) — the movement that precedes the flip this check's
  limit-free companions exist to report.

No check failed at any of the three earlier extractions; the point there was
the direction. On the current extraction the direction has become a failure:
two corners no longer reject a 1 µs `POR_RAW` glitch outright. The falling-edge
margin the #182 section calls "visibly less headroom against a real extracted
layout than the schematic ever measured" is still less than schematic, and on
this extraction less again.

#### `dwell_pgdg_stress_us` against DR-027's 30 µs: the slowest crossing moved, the bound does not

`dwell_pgdg_stress_us` is the qualifying-dip crossing time on the stress DUT
at the real delivered `IBIAS` (91.0251 nA) — the quantity
[DR-027](../spec/decision-records/DR-027-por-brownout-tdip-recost.md) cut
`por-brownout`'s `T_dip,min` = 30 µs from. It is published per corner precisely
so a re-run can show this:

| | Schematic | Pre-#314 extraction | Star extraction (0.6.0) | klt 0.8.0 (#761) | NDG/NBTOP trim (current) |
| --- | ---: | ---: | ---: | ---: | ---: |
| slowest crossing, grid max | 23.12 µs (`ss_-40c_3.63v`)¹ | 20.77 µs (`ss_-40c_2.97v`) | 22.34 µs (`ss_-40c_2.97v`) | 22.16 µs (`ss_-40c_2.97v`) | **19.90 µs (`ss_-40c_2.97v`)** |
| fastest crossing, grid min | 9.58 µs (`ff_125c_2.97v`) | 6.14 µs (`ff_125c_3.63v`) | 6.99 µs (`ff_125c_3.63v`) | 6.89 µs (`ff_125c_3.63v`) | 5.68 µs (`ff_125c_3.63v`) |
| margin of the slowest crossing to the 30 µs bound | +29.8 %¹ | +44.4 % | +34.3 % | +35.4 % | **+50.8 %** |

¹ The deck reports this crossing to 10 ns; DR-027 and
`control/dwell_results.md` quote it as **23.110 µs**, and the +29.8 % is
DR-027's own figure against that value.

**On the 0.6.0 extraction the slowest post-layout crossing moved materially:
+1.57 µs (+7.6 %), from 20.77 µs to 22.34 µs**, at the same corner, and every one of the 81 points
moved by +7.6 % to +13.8 % (+0.80 to +1.63 µs). It is a PASS at all 81 points,
but a PASS is not "unchanged":

- **Against the 23.110 µs the bound was cut from**: the extracted netlist's
  slowest crossing is still below it, but now by **0.77 µs (3.3 %)** where it
  was 2.34 µs. The retired extraction let DR-027 say "the extracted netlist is
  *faster*"; on the 0.6.0 extraction that was still true at the worst corner,
  barely, and the three `ss_-40c` rows (22.34 / 22.06 / 21.71 µs) were its
  three slowest extracted points.
- **The pinned value is unchanged.** DR-027 §5's rule — smallest multiple of
  5 µs at least 1.10× the slowest crossing across *both* netlist levels — is
  still set by the schematic's 23.110 µs (1.10× = 25.42 µs → **30 µs**). On the
  extracted crossing alone it would be 1.10 × 22.34 = 24.57 µs → 25 µs. The
  extracted crossing would have to pass 27.27 µs before it alone pushed the
  rule past 30 µs; it is 4.93 µs short of that.
- **DR-027 §5's never-trips contingency is not triggered.** `dwell_pgdg_stress_us`
  is a `WHEN`-based measure that errors out if `PGDG` never reaches 1.0 V inside
  its window, and it resolved at all 81 points; `pgdg_min_during_halfib_dip_v`,
  the same stress DUT's `PGDG` minimum over the 30 µs dip itself, peaks at
  **0.0317 V** (`sf_-40c_3.63v`) against the 1.0 V trip. Every corner trips
  inside the 30 µs dip, so none sits on an asymptotic floor above trip — a
  stronger statement than the contingency (which DR-027 checked with a 600 µs
  probe dip) needs.

On the klt 0.8.0 extraction the slowest crossing comes back **0.18 µs
(−0.8 %) shorter, at the same corner: 22.16 µs at `ss_-40c_2.97v`**, and every
point moved by −1.43 % to −0.81 % (−0.19 to −0.09 µs). The three `ss_-40c`
rows read 22.16 / 21.87 / 21.52 µs. It is now 0.95 µs (4.1 %) under the
23.110 µs the bound was cut from, where the 0.6.0 extraction left 0.77 µs; the
margin to the bound is +35.4 %; and the pinned value is still **30 µs** — the
extracted crossing alone would give 25 µs and would have to pass 27.27 µs,
5.1 µs from here, to move the rule. The never-trips contingency is still not
triggered: `dwell_pgdg_stress_us` resolved at all 81 points and
`pgdg_min_during_halfib_dip_v` peaks at 0.0309 V (`sf_-40c_3.63v`).

On the current extraction — the 2026-12-20 trim of the `NBTOP` and `NDG` loads
behind the brownout rung — the slowest crossing comes back **2.26 µs
(−10.2 %) shorter, at the same corner: 19.90 µs at `ss_-40c_2.97v`**, and every
point moved by −17.6 % to −10.2 % (−2.26 to −1.21 µs). The three `ss_-40c`
rows read 19.90 / 19.57 / 19.18 µs. It is now 3.21 µs (13.9 %) under the
23.110 µs the bound was cut from; the margin to the bound is +50.8 %; and the
pinned value is still **30 µs** — the extracted crossing alone would give
25 µs (1.10 × 19.90 = 21.89 µs) and would have to pass 27.27 µs, 7.4 µs from
here, to move the rule. The never-trips contingency is still not triggered:
`dwell_pgdg_stress_us` resolved at all 81 points and
`pgdg_min_during_halfib_dip_v` peaks at 0.0241 V (`sf_-40c_3.63v`).

**The control sweep is regenerated on this extraction too**
([#324](https://github.com/2AMLogic/gf180-temp-por/issues/324)). What this
section used to carry as "not re-run" — `control/run_dwell_sweep.py`, the
372-deck open-ended probe sweep the bound was cut from — ran on the batch
fleet against this netlist, and `control/dwell_results.md` is regenerated from
it: the `postlayout` stress column reads 19.90 µs slowest (`ss_-40c_2.97v`)
and 5.67 µs fastest (`ff_125c_3.63v`), the nominal arm 3.99–1.18 µs, against
the retired extraction's 20.77 / 6.14 / 4.17–1.28 µs. The deck and the control
agree as they did on the retired extraction: at the binding point both read
19.90 µs (`dwell_pgdg_stress_us` in record `20261228-091433-a5254e0` against
the control's `postlayout` stress column; the comparison is in the run record
`control/batch-20261228-054449-2c110134/README.md`). The rule still lands on
30 µs from the schematic's 23.110 µs. What the regeneration deliberately does
not touch is DR-027 §3's "the extracted netlist is *faster*, 20.77 µs worst"
and `spec/target-spec.md#por-brownout`'s "6.14–23.11 µs": both are ratified
text that still describes the record they cite, and whether they are
annotated with the current numbers is an operator decision, surfaced on #324.

### Reproducing this section's evidence

```bash
python3 sim/build_tb.py --check                                  # postlayout fragments <-> layout/postlayout/*.spice
python3 sim/run_corners.py sim/por-output-chain-pulse/testbench-postlayout
python3 sim/run_corners.py sim/por-output-chain-deglitch/testbench-postlayout
python3 sim/run_corners.py sim/por-output-chain-floor/testbench-postlayout
```

## Root cause of the deglitch asymmetry, and why `CDG` is not resized (issue #182)

Three control experiments under
[`sim/por-output-chain-deglitch/control/`](../sim/por-output-chain-deglitch/control/)
diagnose the delta the section above measured. They are diagnoses, not
records — the corner-grid evidence stays in `records/` (`sim/README.md`,
"Control experiments").

> **Extraction note** (#322; re-measured in #533 and #761). The post-layout
> numbers in this section are from the controls re-run on the current **klt
> 0.8.0** extraction — the same decks that first diagnosed this asymmetry on
> the extraction #314 retired. Only `run_deglitch_asym_probe.py` was re-run
> for #761; `run_cdg_tradeoff.py` and `run_glitch_width_sweep.py` below still
> carry their 0.6.0 (star) numbers. The diagnosis is unchanged: the
> falling-edge erosion is **partly reversed, not gone** — the grid-minimum
> falling dwell is 1.43 µs (1.45 µs on the 0.6.0 extraction, 1.28 µs on the
> retired one, 1.86 µs schematic) and `pgdg_min_during_chatter`'s grid
> minimum is 2.680 V (2.695 V on the 0.6.0 extraction, 2.536 V on the retired
> one) — see
> ["The pulse-width / dwell-time delta"](#the-pulse-width--dwell-time-delta).

### First, re-verified — and this time on a clean tree

The post-layout grid was re-run against the same extracted netlist:
[`sim/por-output-chain-deglitch/records/20260811-095259-865cea8.md`](../sim/por-output-chain-deglitch/records/20260811-095259-865cea8.md),
**81/81 PASS**, reproducing `20260811-055634-d0ee17d`'s numbers exactly. That
matters beyond confirmation: the #86 record says of itself that it was "taken
against a **dirty working tree** … not citable as a clean-tree result", and
this one is clean, so the post-layout deglitch claim now rests on a record
whose inputs are all committed.

The two numbers to carry forward are **not** the two the erosion was first
reported in:

| what | post-layout | bound | headroom |
| --- | ---: | ---: | ---: |
| `dwell_pgdg_halfib_us`, grid max | 8.03 µs | ≤ 10 µs, ratified `T_dip,min` | **+19.7 %** |
| `pgdg_min_during_chatter`, grid min | 2.53616 V | ≥ 2.5 V | **+1.4 %** |

The ceiling — the *ratified* bound — is comfortable. The one that is 36 mV
from its limit is the chatter check at `ff_125c_2.97v`: the direct measurement
of "a 1 µs `POR_RAW` glitch does not move the filter output". Schematic-level
it read 2.94 V, a 29 mV droop; post-layout it reads 2.54 V, a 434 mV droop.
**That, not the dwell percentages, is the erosion.**

### What actually moved: not the trip point

Decomposing each edge's dwell as `(V_trip − V0) / slope`
([`control/results.md`](../sim/por-output-chain-deglitch/control/results.md),
`ff_125c_3.63v`, nominal `IBIAS`):

| | `V0` (ramp's start) | slope | `V_trip` (`NDG` at `PGDG` = 1.0 V) | journey `V_trip − V0` | dwell |
| --- | ---: | ---: | ---: | ---: | ---: |
| falling, schematic | 0.1012 V | +0.31625 V/µs | 0.7144 V | 0.6132 V | 2.009 µs |
| falling, post-layout | 0.3652 V | +0.25446 V/µs | 0.7201 V | 0.3549 V | 1.425 µs |
| | | −19.5 % | **+0.8 %** | −42.1 % | −29.1 % |
| rising, schematic | 3.2269 V | −0.23840 V/µs | 0.7040 V | 2.5229 V | 10.719 µs |
| rising, post-layout | 2.9554 V | −0.17306 V/µs | 0.7009 V | 2.2545 V | 13.154 µs |
| | | −27.4 % | **−0.4 %** | −10.6 % | **+22.7 %** |

**The `XMG1`/`XMG2` trip-point hypothesis is refuted.** `V_trip` moves by
under 1 % on either edge, and on neither extraction could it have moved by
much: `XMG1`'s trip is a DC ratio between two devices whose `W`/`L` the
extraction reproduces exactly. On the extraction these rows were first
measured against it could not have moved at all — that extraction's parasitic
model was *one series R into one lumped C per net* — a dangling leg, carrying
no DC current, hence DC-invariant by construction (which is also why
`iq_asserted_1x_na` read 27.7701 nA post-layout against 27.7702 nA
schematic). The star model the rows above now transcribe is only *nearly*
DC-invariant ([`layout/README.md`](../layout/README.md)): resistance between a
net's own terminals does move an operating point, by ≤0.3 % on the DC
quantities `layout/README.md` compares — and the re-measured rows bear that
out at the trip point itself (+0.8 % falling, −0.4 % rising). The corner-grid
records are append-only evidence for the netlists they name; these rows are
the control's transcription and move with its re-runs.

What moved is `V0` — the level the ramp actually starts from — in **opposite
directions on the two edges but with the same sign of effect**: on both edges
the step kicks `NDG` *toward* the trip, so both journeys shorten. The falling
journey shortens by 42 % because it is short to begin with (`V_trip` sits at
only 20 % of the rail, the price of `XMG1`'s NMOS-strong skew); the rising
journey covers the other 80 % of the rail, so the *same-size* step shortens it
by only 11 % — less than the 28 % the slope lost. **That is the whole
asymmetry**: one absolute head-start step, one short journey and one long one.
It is not two mechanisms.

### Which parasitic: the tail nodes, not `CDG`'s own

`control/results.md` ablates the extraction's three deglitch-node
capacitances onto the schematic netlist, one group at a time
(`ff_125c_3.63v`, falling dwell):

| variant | `V0` | slope | dwell |
| --- | ---: | ---: | ---: |
| `schematic` | 0.1012 V | +0.31625 V/µs | 2.009 µs |
| `sch+cndg` — only the 53.18 fF on `NDG` | 0.0920 V | +0.25151 V/µs | **2.554 µs** |
| `sch+ctail` — only the 34.12 / 34.26 fF on `NDGP` / `NDGN` | 0.3952 V | +0.32764 V/µs | **1.000 µs** |
| `sch+call` — all three | 0.3333 V | +0.26177 V/µs | 1.494 µs |
| `postlayout` (the real extracted netlist) | 0.3652 V | +0.25446 V/µs | 1.425 µs |

Clean separation: the `NDG` shunt moves the **slope** (−20 %, with `V0` barely
moved at −9 %), and on its own it *lengthens* the dwell by 27 %. The
tail-node shunts move **`V0`** and nothing else (the slope moves +4 %), and on
their own they *halve* it. `sch+call` lands within 5 % of the real extracted
netlist — 1.494 µs against 1.425 µs, on the long side — and within 2 % at
`tt_27c_3.30v` and 1 % at `ss_-40c_2.97v`, so those three capacitances are
essentially the whole story. **The decomposition conclusion survives the
corrected `NDG` shunt, and tightens** (#716, #719): with that shunt read from the extraction rather than
from a hand copy 26.8 % light, `sch+call` moved from 6 % *short* of the
netlist on this control's pre-#716 run to 3 % *long* of it on the 0.6.0
extraction and 5 % on the klt 0.8.0 one. What is left over is what the three
lumped shunts leave out — the extraction's larger drawn junction areas, the
other nets' parasitics and the star model's series arms.

**`NDG`'s own shunt moved again, and this time it decided a ratified rung
(#777).** The table above is the klt 0.8.0 extraction as #761 re-ran it.
Between the August extraction the falling-slew bound was ratified on
(`20260811-211601-431ce50`, 81/81 at 2.30 mV/µs) and every re-run since
(77/81: `20261205-124849-4f1c558`, `20261207-231253-806dad2`,
`20261214-183042-2fb9a79` and #802's four-rung ladder), `NDG`'s lumped
ground capacitance went from 38.7 fF to 53.2 fF, and the deglitch dwell
being `charge / starved tail current`, that is the dwell's own time
constant. The attribution is a one-variable control
([`sim/por-brownout-slew/control/rung_shift_attribution_results.md`](../sim/por-brownout-slew/control/rung_shift_attribution_results.md),
#802). Its part A dates the step to #317, the same GDS re-extracted on the
klt 0.6.0 whose per-net star is the first model to put a net's wire
resistance in its current path: at `ss` / −40 °C / 2.97 V, the binding
corner, `RESETn` reaches valid-low with +209.7 µs of dip window to spare on
the August netlist, 39.7 µs after the window has closed on that one, and
10.5 µs after on the committed netlist the bound fails on today. Its part B
splits the two loads that model added, and for this corner it is the
**capacitance** that carries it: with every arm in the netlist collapsed and
every capacitor kept the margin is 7.7 µs, with every capacitor removed and
every arm kept, 391.6 µs. Removing this node's interconnect alone flips the
corner back (`n-ndg`, +350.4 µs), one of four nets in the block whose does,
and part B4a walks that one capacitance with everything else as extracted —
30, 38.7, 45, 48, 53.2 and 60 fF read +234.6, +181.8, +118.3, +72.4, −10.5
and −85.6 µs — about 6 µs of window per femtofarad at the light end and
14–16 at the heavy end.

What made the node heavier was not the devices; it was the track. This cell
draws one Poly2 track per net the full row width, and used to route `XCDG`'s
bottom plate to an anchor past the row's right edge, so `NDG` carried ~224 µm
of 0.4 µm Poly2 edge to edge to join four risers that span 106 µm. Since #777
`NDG` is drawn only between its own risers and `XCDG`'s escape lands between
the two leftmost of them — `XMDGPI`'s drain and `XMG1P`'s gate, both this
net's own — under a build-time check that no other net's riser crosses there
([`layout/README.md`](../layout/README.md) § "`por_output_chain`"). The node
reads 27.9 fF and 2155 Ω where the superseded layout read 53.2 fF and 4056 Ω,
below the lightest rung of the ladder above, and on the restored extraction
the 2.30 mV/µs rung passes 81/81 again
([`20261220-043415-d865fa6`](../sim/por-brownout-slew/records/20261220-043415-d865fa6.md)),
`ss_-40c_2.97v` included. DR-019's bound stands as ratified.

**The corner's margin is the node's capacitance, and the trade is steep.**
Two things follow for anyone who touches this node. Each femtofarad laid on
`NDG` is bought straight out of the falling-slew envelope at the ladder's own
rate, and the drawn track, not `CDG`, is where the femtofarads went.

### Whether `CDG` has to grow: measured, and no

[`control/cdg_results.md`](../sim/por-output-chain-deglitch/control/cdg_results.md)
walks `XCDG`'s drawn dimensions on the post-layout netlist and measures both
bounds at each size — the ceiling as `dwell_pgdg_halfib_us` at
`ss_-40c_2.97v` (the corner the record's grid maximum lands on), the floor as
the glitch width at which the one-shot's `TIM` starts losing charge:

| `XCDG` | `CDG` | ceiling, half `IBIAS` | vs. the ratified 10 µs | floor, worst of the two fast corners |
| --- | ---: | ---: | --- | --- |
| 11 µm × 11 µm (as drawn) | 242 fF | 8.630 µs | +13.7 % headroom | rejects 1.25 µs |
| 12 µm × 12 µm | 288 fF | 10.380 µs | **−3.8 % — fails** | rejects 1.5 µs |
| 13 µm × 13 µm | 338 fF | 12.300 µs | **−23.0 % — fails** | rejects 2 µs |
| 14 µm × 14 µm | 392 fF | 14.370 µs | **−43.7 % — fails** | rejects ≥2.25 µs |

Restoring the schematic's measured floor (1.75 µs, i.e. 1.75× the 1 µs chatter
the testbench applies) needs 13 µm × 13 µm, which **breaks
[`por-brownout`](../spec/target-spec.md#por-brownout)'s ratified 10 µs
`T_dip,min`** — and CLAUDE.md is explicit that agents do not relax the ratified
spec to make results pass, so that size is not available. The re-measured
table closes the middle exit too: 12 µm × 12 µm — the one size that used to
fit, with 2.3 % to spare on the pre-#314 extraction — now sits at −3.8 %, so
on the 0.6.0 extraction the as-drawn 11 µm is the only size that clears the
ceiling at all (+13.7 %), and its floor is 1.25 µs. (#761 re-ran neither
`run_cdg_tradeoff.py` nor `run_glitch_width_sweep.py`: this table, the floor
and the DR-027 note below are the 0.6.0 extraction's.)

> **Read against 30 µs, this paragraph's arithmetic changes and its conclusion
> is no longer self-evident.** [DR-027](../spec/decision-records/DR-027-por-brownout-tdip-recost.md)
> (#236, pinned by #251) re-cost `T_dip,min` from 10 µs to **30 µs**, under
> which 13 µm × 13 µm's ceiling — 12.30 µs on the 0.6.0 extraction, 11.68 µs
> when it was rejected — fits, as does 14 µm × 14 µm's (14.37 µs on 0.6.0, 13.75 µs
> then). The trade-off this section closes out is therefore **re-opened by the
> re-cost**, and the same measurement that re-opened it also moves the *other*
> side of the ledger: at the `IBIAS` the assembly really delivers the as-drawn
> ceiling is 23.11 µs, not 8.63 µs (8.02 µs on the pre-#314 extraction), so a
> larger `CDG` would spend real margin rather than free headroom. Which size
> wins is a design question this note does not settle and #251 did not act on —
> it is left visible rather than left implied.

**So `CDG` is not resized, and no decision record is filed** — nothing ratified
moved *at the time this section was written*, and the re-measurement leaves
that rejection in place: the floor improves to 1.25× while the as-drawn
ceiling keeps its headroom against the ratified bound (+13.7 % at the corner
it binds on). `por-brownout`'s 10 µs ceiling is met
post-layout with 19.7 % headroom
on the full grid (`20260811-095259-865cea8`; the +13.7 % in the table above is
the same control deck's single-corner re-measurement of that point on the
0.6.0 star extraction)
and stays exactly where [DR-008](../spec/decision-records/DR-008-target-spec-ratification.md)
put it. What changes is this document: the floor is now stated as a measured
glitch-rejection width rather than left implicit, and it is **1.25× post-layout
against 1.75× at the schematic level** (1.00× when this was first measured, on
the pre-#314 extraction).

### What this hands off

Two observations that are worth more than any capacitor in this cell:

- **The `IBIAS` envelope is still the real constraint, and now it has a
  number.** The ceiling check runs at *half* nominal `IBIAS` and reads
  8.63 µs on the 0.6.0 extraction (8.02 µs when first measured); at
  nominal `IBIAS` the same corner reads 4.45 µs on the klt 0.8.0 extraction
  (4.48 µs on the 0.6.0 one, 4.17 µs when first measured). The dwell
  goes as
  1/`IBIAS`, so every 1 % of low-side `IBIAS` tolerance #11 recovers is ~1 % of
  ceiling headroom, and **21.8 % of it pays for the 12 µm × 12 µm resize
  outright** — with the floor margin that buys. (That ledger is the pre-#314
  extraction's: on the 0.6.0 one 12 µm no longer clears the ratified 10 µs
  ceiling at all — table above — so the resize question now lives entirely
  under DR-027's note.) See
  [Hand-off to #11](#hand-off-to-11-the-ibias-envelope-is-the-real-constraint).
- **Shrinking the tail nodes in layout is not free either.** It is tempting to
  read "the tail parasitic did this" as "route `NDGP`/`NDGN` shorter and the
  problem goes away". It does go away — and takes ceiling headroom with it, for
  exactly the same reason: `sch+cndg` (the `NDG` shunt with the tail shunts
  removed) reads 5.364 µs at `ss_-40c_2.97v` against the post-layout netlist's
  4.446 µs on the klt 0.8.0 extraction, which scales to ≈10.3 µs at half `IBIAS`,
  i.e. ~3 % *over* the ceiling — where the 0.6.0 run read 5.355 µs against
  4.483 µs, and the run before it, with the `NDG` shunt hand-copied at
  38.58 fF, 5.101 µs, ≈9.8 µs, ~2 % under it (the pre-#314 post-layout
  netlist itself: 4.167 µs, 8.02 µs there). The two bounds move together whichever node is
  touched. Under the
  `IBIAS` tolerance assumed today there is no capacitance in this cell that
  separates them; a tighter `IBIAS` envelope is what creates the room.

Both are answered by **#199** —
[below](#199-the-two-hand-offs-answered). The verification
half — the measured rejection width belongs on the corner grid, not only in a
control that gets overwritten on the next run — is **done** (#200): the grid
now applies a 1.05 µs burst as well and records the one-shot's charge loss
across it at all 81 points, limit-free, in
[`20260811-110622-d5b0168`](../sim/por-output-chain-deglitch/records/20260811-110622-d5b0168.md)
(schematic) and
[`20260811-110752-d5b0168`](../sim/por-output-chain-deglitch/records/20260811-110752-d5b0168.md)
(extracted). Those two records reproduce every measurement of the records they
supersede **bit-for-bit** — the new burst sits after every pre-existing
measurement window — so the numbers this section quotes are unaffected by the
addition. See
[Deglitch dwell](#deglitch-dwell--cdg-is-bounded-on-both-sides) for what they
measure.

### #199: the two hand-offs, answered

**#11's `IBIAS` envelope — inside the safe window, with margin.**
`design/bias_core.md`'s own designer-check record already carries the number
this cell asked for: `ibias_na`, the current actually delivered out of the
`IBIAS` pin (not just `bias_core`'s total quiescent draw), is a **named
measurement** on the full 81-point PVT grid — deterministic corners only
(`design.ngspice` sets `sw_stat_mismatch=0`; mismatch on the mirror ratio is
#15's job, exactly as `design/bias_core.md` already states of this same
check) — not something #199 had to add. Post-layout
([`sim/bias-core-designer-check/records/20260811-123635-eb0f4ef.md`](../sim/bias-core-designer-check/records/20260811-123635-eb0f4ef.md),
unchanged from the schematic record to 4 significant figures):

| | Measured `IBIAS` | vs. 500 nA nominal | vs. the original 28 × 28 µm design's estimated envelope |
| --- | ---: | ---: | --- |
| minimum | 297.089 nA (`ss_-40c_2.97v`) | **0.594×** | 35.0 % above the 0.44× low-side bound |
| maximum | 1117.85 nA (`ff_125c_3.63v`) | **2.236×** | 52.4 % below the 4.7× high-side bound |

Both PVT-corner ends sit inside the envelope this document derived. The
tighter of the two — the low side, which is also the side that binds this
cell's own deglitch ceiling — lands at the **same corner**
(`ss_-40c_2.97v`) as the ceiling's own grid maximum
([Whether `CDG` has to grow: measured, and no](#whether-cdg-has-to-grow-measured-and-no)
above), so the comparison is corner-matched rather than two different grid
extremes talking past each other. `IBIAS`'s deterministic-corner spread —
0.594×–2.236×, i.e. 2.5:1 — sits comfortably inside the up to 10.7:1
(0.44×–4.7×) this cell can tolerate, with no change asked of #11 beyond what
it has already published. Question 2 is closed: favorable, no ratified value
moves, no resize follows.

> **Correction (issue #221, [DR-024](../spec/decision-records/DR-024-por-output-chain-real-ibias-delivery.md)):
> the paragraph above is wrong about what `ibias_na` measures.**
> `sim/bias-core-designer-check/`'s `ibias_na` is `bias_core`'s output into a
> **single** 2 µm / 2 µm diode load standing in for `por_comparator` alone
> ([`sim/bias-core-designer-check/testbench/stimulus.spice`](../sim/bias-core-designer-check/testbench/stimulus.spice)) —
> it never instantiates `por_output_chain`, so it is not the current this
> cell actually receives once the shared node is loaded by up to three
> consumer diodes at once, per [DR-010](../spec/decision-records/DR-010-shared-ibias-disabled-consumer-contract.md).
> [`sim/por-output-chain-ibias-sharing/`](../sim/por-output-chain-ibias-sharing/)
> (#221) instantiates all four cells and meters every consumer leg
> individually; it measures **0.344×–1.155× nominal `RESETn`-asserted and
> 0.182×–0.608× nominal `RESETn`-released**, both well under the 0.44× floor
> derived above, worst at `ss_-40c_2.97v` released (0.182×) — identically at
> both netlist levels. [Hand-off to #11](#hand-off-to-11-the-ibias-envelope-is-the-real-constraint)'s
> ceiling stress DUT is re-cut to this real number by DR-024, which now
> **fails** 79/81 (schematic,
> [`20260811-150038-58e15a8`](../sim/por-output-chain-deglitch/records/20260811-150038-58e15a8.md))
> / 57/81 (post-layout,
> [`20260811-150342-0c44407`](../sim/por-output-chain-deglitch/records/20260811-150342-0c44407.md))
> points on the deglitch ceiling check — see DR-024 for the full evidence, why
> the two cheapest circuit-level fixes do not close inside `por-iq`'s DR-018
> ceiling, and the two follow-up issues it routes the remaining levers to
> ([#235](https://github.com/2AMLogic/gf180-temp-por/issues/235), re-ratio the
> consumer mirror diodes;
> [#236](https://github.com/2AMLogic/gf180-temp-por/issues/236), the
> operator-only `T_dip,min` spec call). **No ratified row of
> `spec/target-spec.md` moves on this evidence**; the check is left failing
> rather than relaxed, per CLAUDE.md.

**#14's `POR_RAW` chatter width — not measurable from any deck committed so
far, and not something a post-processing pass can extract.** Question 1 asks
for the real-world width of a `POR_RAW` excursion near `por_comparator`'s
threshold on a live bring-up sequence, to compare against the 1.00 µs
post-layout floor above. None of #14's committed assembly-level decks
contain that event:

- [`sim/por-vth/`](../sim/por-vth/) is a **quasi-static** ramp built
  specifically so the bias core is settled at every instant across the
  threshold band; its `rise_chatter_mv` / `fall_chatter_mv` checks demand a
  **single** threshold crossing (±5 µV) and every recorded corner meets it —
  by construction, not by observation.
- [`sim/por-ramp-rate/`](../sim/por-ramp-rate/) checks the same thing at all
  four ratified rates (`chatter_*_us`, a ±1 ns band) and, since
  [DR-016](../spec/decision-records/DR-016-por-ramp-rate-chatter-release-latch.md),
  passes 81/81. Its own control experiment states the reason directly:
  "POR_RAW, PGDG, VREF and BIAS_OK cross the 1.0 V threshold at most once at
  every point and in every arm, including the ones that show RESETn chatter"
  ([`sim/por-ramp-rate/control/results.md`](../sim/por-ramp-rate/control/results.md)) —
  the release-edge chatter this repository found and `XMRLK` fixed is a
  `RESETn`-side relaxation loop through the shared `IBIAS` node
  ([above](#the-release-edge-chatter--a-relaxation-loop-through-the-shared-ibias-node-not-a-local-instability)),
  not a `POR_RAW` excursion at all — `POR_RAW` itself never moves twice.
- [`sim/por-brownout/`](../sim/por-brownout/) applies a 50 µs / 1.0 V
  qualifying dip (5× `T_dip,min`), deliberately deep and unambiguous, not a
  narrow near-threshold toggle, and
  [`sim/por-brownout-spurious/`](../sim/por-brownout-spurious/)
  ([DR-013](../spec/decision-records/DR-013-por-brownout-spurious-assert.md))
  measures only a falling-slew spurious **assert instant**, not an excursion
  **width** — a different, already-tracked mechanism.

In every full-assembly transient recorded in `sim/` to date, `POR_RAW`
crosses its threshold cleanly, exactly once. There is no excursion event in
any existing record to extract a width from — reprocessing cannot produce
the measurement, because the data does not contain it. That is structural,
not a coverage gap: every deck above is a deterministic-corner run driven by
a clean, noiseless ramp or a single programmed dip; nothing in `sim/` today
injects the supply ripple or comparator-side dither that would make
`POR_RAW` chatter near threshold on a real board.
[DR-020](../spec/decision-records/DR-020-por-raw-chatter-width-out-of-reach.md)
records this finding and routes the choice of how to obtain that measurement
(a new noise-injection stimulus model, or reading #15's mismatch sweep once
it lands) to #1, mirroring how
[DR-017](../spec/decision-records/DR-017-por-glitch-representative-depth.md)
routed the equivalent `por-glitch` depth question. No ratified value moves —
`por-brownout`'s 10 µs `T_dip,min` ceiling and this cell's 1.00 µs post-layout
floor both stand exactly as measured above.

**Net effect on the design decision this issue exists to make**: `CDG` stays
at 11 µm × 11 µm, unchanged from
["Whether `CDG` has to grow"](#whether-cdg-has-to-grow-measured-and-no)
above. #11's envelope closes cleanly in this cell's favor; #14's real chatter
width remains an open question at the model-fidelity level, carried forward
by DR-020 rather than by this cell, since nothing sized here can answer it.

A third lever exists and is deliberately **not** taken here: `V_trip` sits at
20 % of the rail because `XMG1` is skewed NMOS-strong, and a trip nearer
mid-rail would make the falling journey ~2.5× longer and the same head-start
step ~18 % of it instead of ~46 %. But that skew is not about speed — it fixes
the deglitch chain's dead-circuit leakage default, which is what
[`por-reset-valid-floor`](../spec/target-spec.md#por-reset-valid-floor) and
[`por-polarity`](../spec/target-spec.md#por-polarity) rest on
([Deglitch dwell](#deglitch-dwell--cdg-is-bounded-on-both-sides)). Re-skewing
it is a re-spin of the cell and its layout, not a tweak.

### Reproducing this section's evidence

```bash
python3 sim/run_corners.py sim/por-output-chain-deglitch/testbench-postlayout -j 1
python3 sim/por-output-chain-deglitch/control/run_deglitch_asym_probe.py   # the decomposition + ablation
python3 sim/por-output-chain-deglitch/control/run_glitch_width_sweep.py    # the measured floor
python3 sim/por-output-chain-deglitch/control/run_cdg_tradeoff.py          # the CDG-resize tradeoff
```

`-j 1` is not a typo. ngspice's worker threads spin-wait, so `N` concurrent
points × `N` threads oversubscribe a busy host superlinearly: the 81-point
grid runs in 154 s at `-j 1` and does not finish at all at `-j 8` on the same
machine, where every point hits the harness's 300 s per-point timeout
(record `20260811-083430-4249351` is that abort, kept because `sim/` is
append-only).

Each script regenerates its own `results.md` / `width_results.md` /
`cdg_results.md`, its `decks/` and its raw `logs/` in place. The traces the
first one writes are git-ignored and regenerable (`sim/README.md`). On a host
with `KLT_SIM_BACKEND=batch` each of these submits to the fleet instead; the
records and the probe outputs cited above were taken that way, with
`--klt-pin 0.9.0` to match the fleet runner.

## Reproducing the evidence

```bash
python3 design/netlist.py --check            # schematic ↔ committed netlist
python3 sim/build_tb.py --check              # netlist ↔ testbench fragments
python3 sim/run_corners.py por-output-chain-pulse
python3 sim/run_corners.py por-output-chain-deglitch
python3 sim/run_corners.py por-output-chain-floor
python3 sim/run_corners.py por-ramp-rate              # assembly, all four rates
python3 sim/run_corners.py por-glitch                # assembly, VDD glitch
python3 sim/por-ramp-rate/control/run_chatter_probe.py   # issue #56, release-edge chatter
python3 sim/por-glitch/control/run_glitch_probe.py       # issue #56, VDD-glitch mechanism
python3 sim/por-glitch/control/run_depth_sweep.py        # issue #56, VDD-glitch depth/duration
bash layout/run_checks.sh por_output_chain               # DRC/LVS incl. XMRLK
```

Each `run_corners.py` invocation mints a **new** record id; `sim/` is
append-only, so none of them overwrites the records cited at the top of this
document. The two `control/` scripts are diagnoses, not records — they
overwrite their own outputs in place on every run, exactly as
`sim/bias-core-startup/control/` does (`sim/README.md`, "Control
experiments").

## Out of scope here, on purpose

| Not here | Where |
| --- | --- |
| The threshold itself, VPOR↑/VPOR↓ and hysteresis | `por_comparator`, #10 |
| The real `IBIAS` source, its tolerance, and how one mirror feeds three consumers | `bias_core`, #11 |
| Ramp-rate envelope, brownout on a real bring-up sequence, observed pulse **maximum** across corners (DR-007 declines to cap it in wave 1) | POR testbench suite, #14 |
| Monte Carlo mismatch on the pulse and dwell distributions | #15 |
| Layout, MIM stacking, measured area | #16, #17 |
| Amending the ratified `target-spec.md` rows this document fills (`por-brownout`'s dwell TBD, the `por-reset-pulse` load, the `por-reset-valid-floor` achieved floor, and the fastest-timer-corner parenthetical) | a decision record via #1 |
