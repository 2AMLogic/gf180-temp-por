# `temp_core` — PTAT / CTAT temperature-sensing core

Sizing rationale, error budget and Iq budget for `design/temp_core.sch`
(issue #9). Topology per
[DR-005](../spec/decision-records/DR-005-temp-por-architecture-survey.md);
device choices per [`sim/devchar/SUMMARY.md`](../sim/devchar/SUMMARY.md)
(issue #4, PR #22); targets per
[`spec/target-spec.md`](../spec/target-spec.md) (DRAFT, ratification is #1's
operator gate — this document does not ratify anything).

**This document is where two `[TBD-#9]` rows of `spec/target-spec.md` get
their values**, per that file's §8 Open TBD register:

| Spec row | What #9 owed it | Value |
| --- | --- | --- |
| [`temp-vt-transfer`](../spec/target-spec.md#temp-vt-transfer) | nominal slope + output range, design intent | `PTAT` = +4.3088 mV/K through the origin, 1.004–1.717 V; `CTAT` = −1.86 mV/°C, 0.461–0.782 V. Headroom bound holds with +260 mV worst-case margin. |
| [`temp-trim-strategy`](../spec/target-spec.md#temp-trim-strategy) | trim *mechanism* | 6-bit binary-weighted short-out ladder on `R2`, metal-strapped in wave 1, fuse/OTP-ready. |

Both rows are filled in `spec/target-spec.md` itself as well; the register
entries are struck through there rather than deleted, so the audit trail from
"unset, owned by #9" to "filled" stays visible.

Every number in this file that is not a device dimension is taken from a
recorded evidence run, not estimated:

| Evidence | What it substantiates |
| --- | --- |
| [`sim/temp-core-designer-check/`](../sim/temp-core-designer-check/) — record `20260801-073732-8b7e57f` | PTAT/CTAT transfer, output headroom, supply sensitivity, systematic temperature error, Iq, disabled-state draw and the DR-010 high-impedance invariant, pad-load cost, trim range/LSB — 216-point PVT grid (9 corners × 8 temperatures × 3 supplies) |
| [`sim/temp-core-startup/`](../sim/temp-core-startup/) — record `20260801-073944-8b7e57f` | cold start from 0 V with EN gated by POR, pre-POR quiescent draw and the same invariant through the cold start, brownout restart — 81-point PVT grid (9 corners × 3 temperatures × 3 supplies) |
| [`sim/temp-por-top-release/`](../sim/temp-por-top-release/) — record `20260802-205904-bdc077d` (re-run on the post-#56 assembly; `20260801-074334-8b7e57f` measured it before `XMRLK`) | this cell inside the **full four-cell assembly**: that `RESETn` releases and thereby enables it, and that its disabled state no longer prevents that — 81-point PVT grid |
| [`sim/temp-accuracy-vt/`](../sim/temp-accuracy-vt/) — record `20260801-121458-660d016` (issue #13) | the **published, measured** numbers for `spec/target-spec.md`'s `temp-vt-transfer`, `temp-accuracy-untrimmed`, `temp-accuracy-trimmed` (derived), `temp-supply-sensitivity` and `temp-iq` rows, taken on the real four-cell assembly (`bias_core`-driven `IBIAS`, `RESETn`-gated enable) now that #41/DR-010 makes that path live — supersedes this cell's own idealised-500 nA-source numbers below as the ratified evidence, though those numbers land in the same neighbourhood (see each section) — 108-point PVT grid (9 corners × 4 temperatures incl. a 25 °C trim reference × 3 supplies) |

> **All four of those experiments have since been re-run against the
> post-layout extracted netlist (#83), and no check regressed.** Everything in
> this document up to
> ["Post-layout re-run (issue #83)"](#post-layout-re-run-issue-83) is
> schematic-level evidence and stays as it is; that section is the separate,
> appended answer to "does the drawn layout still do it?", with the four new
> record-ids, the parasitic loading on this cell's high-impedance nodes, and
> the exceptions [`layout/postlayout/AUDIT.md`](../layout/postlayout/AUDIT.md)
> puts on an `extracted` claim.

Both `temp_core` records were **re-run under
[DR-010](../spec/decision-records/DR-010-shared-ibias-disabled-consumer-contract.md)**
and supersede the `20260731-*` pair, which was taken before the `IBIAS`
disabled-state clamp was deleted (`sim/` is append-only, so those records are
still on disk and still describe the netlist they were run against). Every
enabled-state number below is unchanged; what moved is confined to the
disabled branch and to startup timing, and is called out where it appears.

Both are **deterministic corner** records with `sw_stat_mismatch=0`.
Issue #15 measured local mismatch separately.

> **#15 has now run it, and the budget does not close.**
> [`sim/temp-accuracy-mc/`](../sim/temp-accuracy-mc/) — record
> `20260802-082345-989ce7a`, N = 500 local-mismatch samples at each of the
> four binding points, `sw_stat_mismatch=1` — measures
> **σ(`V_os`) = 0.93–1.02 mV**. At the wave-1 code-32 strap, the worst
> mean ± 3σ interval is **−19.23…+19.63 °C**. It exceeds both the
> ±3 °C target and the ±1.5 °C stretch. The per-device attribution is
> [`…-breakdown.md`](../sim/temp-accuracy-mc/records/20260802-082345-989ce7a-breakdown.md);
> the spec consequence — targets kept, rows recorded as measured misses, fix
> routed to a design revision — is
> [DR-029](../spec/decision-records/DR-029-temp-accuracy-mismatch-not-met.md).

## Topology

```
                       PG (mirror gate)
        VDD ──┬────────┬────────┬────────────── VDD
             MP1      MP2      MP3            8u/4u pfet, 2.5 uA each
              │        │        │
            MPC1     MPC2     MPC3            8u/1u cascode, gate PCAS
              │        │        │
             NA       NB      PTAT ──────────► PTAT pad
              │        │        │
              │       R1        R2 = R2FIX + 6-bit trim ladder
              │        │        │
              │       NC       VSS
              │        │
             Q1      Q8A..Q8H                 pnp_10p00x10p00, 1x : 8x
              │        │
             VSS      VSS

        NA, NB ──► error amplifier ──► PG      forces V(NA) = V(NB)
        NA ── RISO ──► CTAT pad
```

The error amplifier forces `V(NA) = V(NB)`, so the voltage across `R1` is
exactly the emitter-area-ratio ΔVBE and the branch current is

```
I = ΔVBE / R1 = (kT/q)·ln(8) / R1                          (PTAT)
```

`MP3`/`MPC3` is a matched third leg that drops that same current on `R2`:

```
V(PTAT) = (R2/R1)·(kT/q)·ln(8)                             (PTAT, by construction)
V(CTAT) = VEB(Q1)                                          (CTAT, ~ -1.86 mV/C)
```

Two properties fall out of writing it this way, and both are load-bearing
for the error budget:

- **`V(PTAT)` depends on `R2/R1`, not on R.** The absolute value and the
  temperature coefficient of the poly resistor cancel in a same-flavour
  ratio. `sim/devchar/SUMMARY.md` establishes this at the model level (the
  body-resistor temperature factor is a multiplicative function of flavour
  only, independent of `r_length`/`r_width`); the `res_ff`/`res_ss` corners
  confirm it in the record — they move `R2` by ±21 % (412–625 kΩ) and move
  the PTAT transfer constant by 0.03 %.
- **The core is deliberately *not* compensated.** DR-005 chose a
  bandgap-style core left uncompensated on purpose; the PTAT term is
  published raw rather than summed with the CTAT term into a flat
  reference. Both terms are brought out as pads (DR-002).

## Device sizing and why

### Vertical PNP pair — `pnp_10p00x10p00`, 8:1, 2.5 µA/branch

Unit cell and ratio come straight from `sim/devchar/SUMMARY.md`
("Recommendation: sensing core"): `pnp_10p00x10p00` in an **8:1 emitter-area
pair**, built as **eight unit-cell instances wired in parallel**
(`XQ8A..XQ8H`), not one instance with `par=8`. That is not a stylistic
choice — SUMMARY.md's "PDK/model finding worth flagging" records that the
gf180mcu vertical-PNP `par=` parameter scales only the mismatch term inside
the model and *not* `Is`, so `par=8` would have produced a 1:1 ratio wearing
an 8:1 label. Eight parallel instances is also what the layout will
physically be (#17's common-centroid array).

`pnp_10p00x10p00` additionally has the highest Early voltage of the four
characterised geometries (206 V), which minimises how much the cascoded
current-source loading moves the single-device CTAT leg.

**Deviation from the issue's stated bias point, stated explicitly.** Issue
#9's acceptance criteria ask for "near 10 µA/branch", quoting SUMMARY.md's
sensing-core recommendation. This cell uses **2.5 µA/branch**. The reason is
arithmetic, not preference:

- Two core branches at 10 µA are **20 µA on their own**, which equals the
  entire `<20 µA` block Iq target before the mirror's third leg, the
  amplifier or the bias network are counted. The 10 µA row and the 20 µA row
  cannot both be satisfied.
- SUMMARY.md's own sentence recommends 10 µA as "well inside the 1–5 µA/branch
  estimate in DR-005", which 10 µA is not — the recommendation is internally
  inconsistent, and DR-005's 1–5 µA/branch is the figure that was actually
  derived against the Iq row. 2.5 µA/branch sits in the middle of it.
- 10 µA was the *characterisation* bias point (a mid-decade point chosen so
  the sweep had a decade of margin either side), and SUMMARY.md's own
  decade-spacing check (59.75 and 60.93 mV/decade against the ideal 59.54)
  shows the device is well-behaved across 1–100 µA. Nothing in the
  recommendation depends on 10 µA specifically.
- The property the recommendation actually rests on — that the 8:1 ΔVBE
  tracks `(kT/q)·ln(8)` — **holds at 2.5 µA and is measured here**:
  53.879 mV against 53.785 mV of theory at 27 °C, a **0.17 % error**, i.e.
  slightly *better* than the 0.33 % SUMMARY.md measured at 10 µA.

Everything else in the sensing-core recommendation (unit cell, 8:1 over 4:1,
parallel instances) is followed exactly.

### PTAT gain resistors — `ppolyf_u`

`R1` and the whole `R2` ladder are `ppolyf_u`, per SUMMARY.md
("Recommendation: TC cancellation, sensing core, and POR divider"): the
lowest |TC| of the eight flavours measured (−74.8 ppm/°C), poly-on-field-oxide
with no substrate junction, and a practical ~360 Ω/□ for a moderate-value
ratio. Same flavour on both sides of the ratio is what makes the TC cancel.

| Device | `r_width` × `r_length` | ≈ value (typ, 27 °C) | Role |
| --- | --- | --- | --- |
| `XR1` | 2 µm × 119.47 µm | 21.6 kΩ | ΔVBE → branch current: 53.88 mV / 21.6 kΩ = 2.5 µA |
| `XR2F` | 2 µm × 2652.60 µm | 479 kΩ | fixed part of the gain resistor |
| `XR2T5..XR2T0` | 2 µm × 229.71 … 6.85 µm | 41.5 … 1.24 kΩ | binary trim ladder (see below) |
| `XRISO` | 2 µm × 333.15 µm | ≈60 kΩ | isolates the CTAT pad from the loop node `NA` |

`R2/R1 = 24` at the nominal trim code, giving
`V(PTAT) = 24 × 53.88 mV = 1.293 V` at 27 °C — measured 1.29334 V.

`XRISO` exists so that pad capacitance and any probe leakage land on a
60 kΩ series resistance instead of directly on `NA`, which is inside the
amplifier's feedback loop. The DC drop is proportional to pad load current.
The readout check below includes the specified minimum 1 GΩ load.

### Error amplifier

PMOS input pair with an NMOS mirror load, then an NMOS common-source second
stage, Miller-compensated with a nulling resistor.

| Device | Size | Role |
| --- | --- | --- |
| `XMT` | pfet 20 µm/4 µm | tail, gate on `PB` → 1 µA |
| `XMI1`, `XMI2` | pfet 32 µm/4 µm | input pair, gates on `NA`, `NB` |
| `XML1`, `XML2` | nfet 8 µm/8 µm | mirror load |
| `XMS2N` | nfet 8 µm/8 µm | second stage |
| `XMS2P` | pfet 10 µm/4 µm | second-stage load, 0.5 µA |
| `XCC` + `XRZ` | 14 µm × 14 µm MIM + 175 kΩ `ppolyf_u` | Miller compensation, nulling zero |

A PMOS input pair is required, not preferred: the inputs sit at a VBE, which
falls to **0.46 V at 125 °C** (measured), far below an NMOS pair's usable
common-mode floor on a 2.97 V rail.

`XMS2N` is deliberately a current-density copy of `XML1` (both nfet
8 µm/8 µm, both carrying the same 0.5 µA when balanced), so stage 1's output
node sits at exactly the diode node's own VGS and the *systematic* input
offset is structurally near zero rather than being a residual. Measured
across all 216 PVT points: **|V(NA) − V(NB)| ≤ 5.1 µV**. This matters
disproportionately — see the error budget: 1 mV of input offset is 5.6 °C.

### Cascoded PMOS mirror

`XMP1/2/3` (pfet 8 µm/4 µm) with `XMPC1/2/3` (pfet 8 µm/1 µm) cascodes on
`PCAS`. `XMP1` and `XMP2` see identical VGS *and* identical VDS (the loop
forces `V(NA) = V(NB)`), so the 1:1 ratio that defines ΔVBE is exact by
construction. Leg 3's drain swings ~1 V lower than legs 1 and 2 across
temperature; the cascode is what keeps it on ratio anyway. Measured worst-case
headroom `VDD − V(M3D)` is **265 mV at `ff_-40c_2.97v`** — the cascode stack
stays in saturation at the worst (cold, low-rail, fast) corner.

## Trim: single 25 °C gain trim

DR-005 settled the *stance* (one trim node on the PTAT gain path, one-point
trim at 25 °C, no POR trim node in wave 1) and explicitly deferred the
*mechanism* to this issue.

**Mechanism chosen: a 6-bit binary-weighted short-out ladder on `R2`,
strapped by metal in wave 1.** `R2` is `XR2F` in series with six
binary-weighted segments `XR2T5..XR2T0`; each segment is shunted by an NMOS
switch (`XSW5..XSW0`, 32 µm/0.5 µm) whose gate is strapped to `VDD` (segment
shorted → lower gain) or `VSS` (segment in circuit → higher gain).

Why this mechanism:

- **No pad, no pin.** The ratified pinout (DR-002/DR-003, `design/README.md`)
  has no trim/config/programming pins, and this respects that: the trim is an
  internal metal-1 strap option, not a programming interface.
- **It is the drop-in hook-up point for a fuse/OTP bit cell later.** The six
  gates are the entire trim interface. Replacing the metal straps with a
  fuse/OTP array is a change to what drives six gates, not a change to the
  PTAT path — so wave 1 does not have to pay for OTP, and wave 2 does not
  have to redesign the core.
- **It trims gain, not offset.** `R2/R1` is precisely the quantity the
  one-point trim needs to move (see error budget).

Measured, across the full 216-point grid:

| Property | Design intent | Measured |
| --- | --- | --- |
| Nominal `R2` (code `100000b`) | 24 × `R1` | 412–625 kΩ over corners, 516 kΩ typ |
| Code 32→33 step | 0.25 % of `R2` | 0.2287–0.2423 % |
| Full range | ±7.9 % about the nominal code | 15.608–15.695 % total (±7.80 … ±7.85 %) |

At 25 °C the 32→33 step corresponds to about **0.71 °C** and the
code 0→63 span to about **47 °C** of indicated temperature. The sweep
characterises these transitions. The selectable-trim model below assumes
a step size for the rest of the ladder.

The switches are sized 32 µm/0.5 µm so that their `Ron` is small against the
smallest segment they short (1.24 kΩ); the measured LSB coming in at 0.229 %
rather than the drawn 0.25 % is exactly that `Ron` in series, and it is a
*measured* property of the ladder rather than an unmodelled one.

**Wave 1 fixes code 32 (`100000b`) on every die.** `XSW5`'s gate straps
to `VDD`, `XSW4..XSW0`'s to `VSS`.

**klayout-tools friction check**: DR-005 flagged trim-cell layout support as
a possible friction-protocol item. This mechanism does not need any special
tool support — it is a resistor ladder plus six NMOS switches plus a metal
strap option, all ordinary cells. No issue is filed against
`2AMLogic/klayout-tools` for it. Re-evaluate when #17 lays out the ladder as
a matched array, and when/if wave 2 replaces the straps with a fuse/OTP
bit-cell array.

## Enable: gated by POR

`EN` is active-high and is **driven directly from `RESETn`** at the top
level. `design/netlist/temp_por_top.spice` already wires it that way (from
#8):

```
xtemp VDD VSS IBIAS RESETn PTAT CTAT temp_core
```

`RESETn` is active-low (DR-004), so `RESETn` high = reset released = sensor
enabled. This is DR-005 startup-ordering step 6: the sensor is enabled only
*after* POR releases and is never required to be valid before POR, which
keeps it entirely out of the startup chicken-and-egg problem — only POR
itself needs a path that works before anything is biased.

Nothing in this cell is on POR's critical path. `IBIAS` is consumed but its
absolute accuracy is not: it sets only the amplifier tail and cascode bias.
The PTAT current is `ΔVBE/R1` and is independent of it.

### Disabled state (`EN` low, pre-POR)

`ENB` (the local inverse of `EN`) clamps every high-impedance **internal**
node so the cell is genuinely off rather than merely unbiased: `NBG`
(`XMDNB`), the startup node `ND` (`XMDND`), the amplifier tail `NT`
(`XMDNT`), stage 1's output `N2` (`XMDN2`), and both output pads (`XMENPT`,
`XMENCT`). `XMENPG` pulls the mirror gate `PG` to `VDD`.

**The `IBIAS` pin is deliberately *not* among them
([DR-010](../spec/decision-records/DR-010-shared-ibias-disabled-consumer-contract.md)).**
It used to be: an `ENB`-gated `XMDIB` (1 µm/1 µm) shorted the pin to `VSS`.
But `IBIAS` is a net shared with `por_comparator` and `por_output_chain`, and
`EN` **is** `RESETn` — so that clamp held the shared node at `VSS` for the
entire pre-POR window, starved `por_comparator`'s tail mirror, and made
`RESETn` unreleasable, which in turn kept this cell disabled and the clamp
engaged. A closed bias-vs-POR lockup, measured at all 81 PVT points by
`sim/bias-core-ibias-sharing/`. DR-010 deletes the clamp and rules that a
**disabled consumer of a shared bias node presents high impedance to it**.
`XMPASS` (off) and `XMDNB` (`NBG` → `VSS`) already turn the local mirror off,
so no additional device is needed: the pin is high-Z, and the node's operating
point is set by `por_output_chain`'s always-on diode-connected `XMBD`.

`XMDIB` existed to give a *forced* current somewhere to go when a single-cell
testbench drives the pin from an ideal source with `EN` low — a testbench
condition, never a system one. Since DR-010 those testbenches terminate the
forced reference themselves (`xmshd` / `xmsh`, a diode-connected `nfet_03v3`
4 µm/4 µm standing in for the rest of the shared net).

`XMDNT`/`XMDN2` were **added because the startup record caught their
absence**. Without them, `NT` and `N2` float when the tail is off; at the
`fs` corner (fast NMOS → low Vt) `N2` drifted above `XMS2N`'s threshold and
opened a `VDD → XMENPG → PG → XMS2N → VSS` path drawing **1.17 µA at
−40 °C while the cell was supposed to be off**. With the clamps, measured
across the full grid:

| Measurement | Result |
| --- | --- |
| Cell's own draw from its `VDD` pin, `EN` low | ≤ **0.69 nA** |
| `PTAT`, `CTAT` pad voltage, `EN` low | ≤ **53 nV** (held at `VSS`, not floating) |
| Current the disabled cell takes **out of the shared `IBIAS` node** | ≤ **0.152 nA** (`ibias_dis_na`) |
| Shared `IBIAS` node with this cell disabled on it | **0.499–0.873 V** (`vibias_dis_v`) — a diode drop, not `VSS` |
| Draw seen at the rail including the `IBIAS` reference | 0.500 µA |

The last three rows are the DR-010 contract as numbers. The first two are the
high-impedance invariant: the disabled cell takes 0.03 % of the 0.5 µA `IBIAS`
convention and does not drag the node down, so the whole reference stays
available to `por_comparator` and `por_output_chain` in exactly the state POR
has to work in. Both are checked at every corner
(`sim/temp-core-designer-check/`, bound 25 nA / 0.3 V), so a future edit that
re-introduces a clamp fails a corner run rather than passing review.

The last row is not this cell's current: `bias_core` sources 0.5 µA into the
`IBIAS` net whether or not `temp_core` is enabled, and the single-cell
testbenches meter it on the same rail, so the reference lands in the supply
reading. It is recorded here so #11/#14 budget it against the block Iq rather
than rediscovering it. **Note the change of destination since DR-010**: that
current is no longer thrown into a clamp here — in the assembled block it
reaches the POR consumers that need it. It is still spent (it is `por-iq`'s
single largest line item, `design/bias_core.md` "Iq apportionment"), but it is
now spent *on the POR decision* rather than wasted. Gating it off at the source
is not the remedy: see DR-010's "Alternatives considered".

## Startup

A ΔVBE loop has a degenerate zero-current solution as well as its intended
one. This cell's first revision detected "loop is dead" the obvious way — a
large NMOS with its gate on `NA`, the 1x PNP's VEB — and the designer-check
op grid **caught it sitting in the dead state** at `fs_-40c_2.97v`,
`res_ff_-15c_3.63v` and `res_ss_-40c_2.97v`: `V(NA) = 0.484 V` against
`V(NB) = 0.661 V`, amplifier railed, mirror off, `V(PTAT) = 24 mV`.

The root cause is not a sizing miss, it is that **no fixed voltage threshold
on `NA` can separate the two states across the rated range**: `NA` is a VBE,
a *dead* core's VBE at −40 °C (≈0.48 V) is *higher* than a *live* core's VBE
at 125 °C (≈0.46 V). An absolute-level detector cannot work here at all.

The detector is therefore **current-referenced**:

| Device | Size | Role |
| --- | --- | --- |
| `XMSU4` | pfet 1 µm/4 µm, gate `PG` | 1:8 replica of a mirror leg → ~0.31 µA alive, ~0 dead |
| `XMSU5` | nfet 2 µm/2 µm, diode | turns the replica current into a gate voltage `NR` |
| `XMSU2` | nfet 2 µm/2 µm, gate `NR` | mirrors it, pulling `ND` down |
| `XMSU1` | pfet 1 µm/8 µm, gate `PB` | ~25 nA `IBIAS`-referenced pull-up on `ND` |
| `XMSU3` | nfet 4 µm/1 µm, gate `ND` | the kick: pulls `PG` down |

Alive, `XMSU2` beats `XMSU1` by more than 10×, `ND` collapses, and the kick
contributes nothing to the operating point (measured `V(ND)` = 2.95–4.38 mV
across the whole grid). Dead, `XMSU4` delivers nothing, `ND` rises to `VDD`,
`XMSU3` pulls `PG` down and the loop starts. The comparison is *loop current
vs. IBIAS current* — both track over PVT, which is why the detector survives
corners an absolute-level detector cannot. It trips at roughly 8 % of nominal
loop current, so it also recovers from the partial-current state the old
detector got stuck in (~50 nA), not only from a true zero.

Cost: one 0.31 µA replica leg (see Iq budget).

`sim/temp-core-startup/` is the evidence that this actually works. Over 81
PVT points, each simulating VDD ramping from 0 V, POR releasing `EN`, then a
full rail collapse and restart:

| Measurement | Result |
| --- | --- |
| Time from `EN` release to `PTAT` crossing 0.5 V | 2.91 – 7.06 µs |
| `PTAT` after brownout restart vs. after cold start | **−0.58 … 0 ppm** (bound ±100 ppm) |
| `CTAT` after brownout restart vs. after cold start | **0 ppm** at every point |

Restart agreement to well under 1 ppm at every corner is the strong form of the
claim: if the loop could latch into its degenerate state, a rail collapse is
where it would do it.

> **These two rows moved under DR-010** (they read 2.24–4.81 µs and 0 ppm
> before). Not a design change — a **modelling** change, and a more honest one.
> Deleting the `IBIAS` clamp means this cell no longer defines the shared node,
> so the testbench now terminates the forced reference in `xmsh`, a stand-in
> for the rest of the shared net. The reference is therefore *shared* with that
> stand-in instead of being handed to the DUT whole, which is what the
> assembled block actually does — `por_comparator` and `por_output_chain` are
> real consumers of the same 0.5 µA. Less bias current into this cell's local
> mirror means a slower kick, hence the longer start times. The old numbers
> flattered the cell by giving it a reference no system would give it.

## V(T) transfer and output range

Filling [`temp-vt-transfer`](../spec/target-spec.md#temp-vt-transfer). Both
pads are judged at their pin voltage through this characteristic (DR-002), so
an unstated slope makes the accuracy row unverifiable — which is why the spec
marks the row load-bearing.

| | `PTAT` | `CTAT` |
| --- | --- | --- |
| Characteristic | `V = K₀·T`, **K₀ = 4.308842 mV/K** (absolute temperature, line through the origin — *not* an offset-and-slope fit) | `V = VEB(Q1)`, **−1.86 mV/°C**, 0.6533 V at 27 °C |
| Value at −40 / 27 / 125 °C (tt, 3.3 V) | 1.0043 / 1.2933 / 1.7166 V | 0.7758 / 0.6533 / 0.4691 V |
| Range over the full 216-point grid | **1.0036 – 1.7174 V** | **0.4605 – 0.7823 V** |
| Source impedance | `R2` ≈ 516 kΩ | `XRISO` ≈ 60 kΩ |

`PTAT` passing through the origin is a property of the topology, not a fit:
`V(PTAT) = (R2/R1)·(k/q)·ln(8)·T` has no additive term. It is what makes the
one-point gain trim sufficient in principle — a single multiplicative
correction is the only degree of freedom a line through the origin has.

The spec's headroom bound (`0.2 V ≤ V(out) ≤ VDD − 0.2 V` at every corner) is
checked **per point** in the record as a single worst-of-four margin. Worst
case over the grid: **+260 mV** (`vout_margin_v`), at the hot end where
`V(PTAT)` is highest against a 2.97 V rail.

**Confirmed on the real assembled path (#13, `sim/temp-accuracy-vt/`,
`bias_core`-driven `IBIAS` rather than this idealised 500 nA source):** K₂₅ =
4.304–4.30756 mV/K, CTAT slope −1.88424…−1.82384 mV/°C, output range
1.00329–1.71599 V / 0.460507–0.782332 V, worst headroom margin **+260.507 mV**
at the *same* binding corner (`bjt_ff_125c_2.97v`). The idealised-source
numbers above are not an approximation the real block departs from — they
hold to within measurement precision.

## Error budget

The published transfer is `K₀ = 4.308842 mV/K`, so 1 mV at the PTAT pad
corresponds to 0.232 °C. The bench defines amplifier offset as
`V_os = V(NA) − V(NB)`. The voltage across `R1` is `ΔVBE − V_os`,
with `ΔVBE ≈ c·T` and `c ≈ 179.5 µV/K`. At fixed gain, a +1 mV input
offset therefore produces about −5.57 °C of indicated error.

If the gain could be set for each die to null the error at 25 °C, a
temperature-independent offset would leave a first-order residual of
`(V_os/c)·(T − T25)/T25`, where `T25 = 298.15 K`. In the bench polarity,
the sensitivity would be −1.21 °C/mV at −40 °C and +1.87 °C/mV at +125 °C.
The earlier +1.21 °C/mV cold estimate used an offset added to ΔVBE.

### Terms affecting the gain or the indicated temperature at 25 °C

| Term | Schematic result | Notes |
| --- | --- | --- |
| Resistor-ratio tolerance | `K(25 °C)` spans 4.30624–4.31086 mV/K across all 9 process corners × 3 supplies = **0.107 %** → **±0.16 °C** | same-flavour ratio; `res_ff`/`res_ss` move `R2` by ±21 % and move `K` by 0.03 % |
| Amplifier systematic offset | \|V(NA) − V(NB)\| ≤ **5.1 µV** → **±0.03 °C** | `XMS2N` as a current-density copy of `XML1` |
| Mirror-ratio error | inside the above | `XMP1`/`XMP2` see equal VGS *and* equal VDS |
| Supply sensitivity | **−0.054 … +0.014 °C** over the whole ±10 % window, worst point of the grid, against the ≤0.33 °C bound of [`temp-supply-sensitivity`](../spec/target-spec.md#temp-supply-sensitivity) → **16 % of that budget** | cascoded mirror; measured per-point against an identical DUT held at `vdd_nom`, not inferred across points |
| **Random mismatch** | **Measured by #15**. σ(`V_os`) 0.93–1.02 mV, σ(gain `R2/R1`×mirror) 0.54–1.05 %, σ(Δ`V_BE`) 0.18–0.20 mV | PNP `Is` mismatch, input-pair and mirror Vt mismatch. A selectable per-die gain can cancel the temperature-independent gain error, including the PTAT-proportional Δ`V_BE` mismatch. [MC breakdown](../sim/temp-accuracy-mc/records/20260802-082345-989ce7a-breakdown.md) |

### Selectable-trim corner model

Giving each (process corner, supply) group its own 25 °C gain leaves a
curvature error of `(K(T)/K(25 °C) − 1)·T`, ranging from −0.094 to +0.256 °C
in the schematic designer check. The model assumes a 0.2423 % step and
adds `0.002423·T/2` with the sign of the curvature, using the reading's
absolute temperature. These two points share the same 25 °C reference.
[Schematic sweep](../sim/temp-core-designer-check/records/20260731-230435-80f0981.md)

| Schematic corner | Curvature (°C) | Half-step magnitude (°C) | Modeled error (°C) |
| --- | ---: | ---: | ---: |
| `bjt_ff_-40c_3.30v` | -0.094 | 0.282 | -0.376 |
| `bjt_ff_125c_3.30v` | +0.256 | 0.482 | +0.738 |

Wave 1 has one mask-selected gain and performs no per-die rounding.
Item 5 grades the assembled path at the shipped setting using the published transfer. [DR-037](../spec/decision-records/DR-037-temp-trim-row-graded-on-shipped-strap.md)

### Against the targets

Both wave-1 accuracy rows use the same code-32 PTAT reading,
`V(PTAT)/K₀ − T`. The schematic Monte Carlo used 500 nA ideal bias and
500 local-mismatch draws at each combination of −40/+125 °C and 2.97/3.63 V
at `tt`. The worst mean ± 3σ interval occurs at +125 °C and 2.97 V.
[Monte Carlo record](../sim/temp-accuracy-mc/records/20260802-082345-989ce7a.md) · [Yield report](../signoff/evidence/yield/temp-accuracy-mc.yield.json)

| Spec row | Target | Wave-1 mean ± 3σ at worst point | Empirical yield across binding points | Limiting endpoint / limit |
| --- | --- | --- | --- | --- |
| [`temp-accuracy-untrimmed`](../spec/target-spec.md#temp-accuracy-untrimmed) | ±3 °C **[3σ]** | −19.23…+19.63 °C | 33.4–40.4 % | **6.54×, unmet** |
| [`temp-accuracy-trimmed`](../spec/target-spec.md#temp-accuracy-trimmed) | ±1.5 °C **[3σ]** (stretch) | −19.23…+19.63 °C | 16.2–18.8 % | **13.09×, unmet** |

With a separate 25 °C gain for each draw and a signed half-step, the
per-die calibration model gives −7.08…+7.70 °C at the same point.
Its curvature fit attributes 1.05–1.75 °C of σ to offset at the binding
temperature and leaves a residual σ of 0.68–1.11 °C after accounting for
offset drift. [MC breakdown](../sim/temp-accuracy-mc/records/20260802-082345-989ce7a-breakdown.md)

For the shipped strap, offset, resistor and mirror gain, and PNP mismatch
all contribute to the measured error. The stretch has no separate
amplifier-offset allocation.

Per-device attribution of the untrimmed σ
([`…-breakdown.md`](../sim/temp-accuracy-mc/records/20260802-082345-989ce7a-breakdown.md);
the three terms come out of the measurements algebraically, and their
root-sum-square lands within 2.1–5.0 % of the directly-measured σ):

| Term | Devices | σ | σ-share of the untrimmed error | 3σ vs ±3 °C |
| --- | --- | --- | --- | --- |
| Amplifier offset `V_os` | `XMI1`/`XMI2`, `XML1`/`XML2` | 0.93–1.02 mV | 5.18–5.71 °C | **518–571 %** |
| Gain `A = R2/R1` × mirror | `XR1`/`XR2*`, `XMP1`/`XMP2`/`XMP3` | 0.54–1.05 % | 2.16–2.44 °C | **216–244 %** |
| PNP pair Δ`V_BE` | `XQ1` vs `XQ8A..H` | 0.18–0.20 mV | 1.00–1.11 °C | **100–111 %** |

For the **±3 °C untrimmed target**, the designer-check systematic error
ranges from −0.230 °C at `ff_-40c_2.97v` to +0.422 °C at `ss_125c_3.30v`.
Allocating all remaining headroom to offset alone gives
`(3 − 0.422) / 5.57 ≈ 0.46 mV` at 3σ. The measured offset reaches 3.07 mV
at 3σ. The gain term alone consumes 216–244 % of
the untrimmed window. [DR-029](../spec/decision-records/DR-029-temp-accuracy-mismatch-not-met.md)

On the assembled path with `bias_core` driving `IBIAS`, the code-32 error
ranges from **−0.335 to +0.099 °C** over all 108 schematic corners. The
worst corner consumes 11 % of the ±3 °C target and 22 % of the ±1.5 °C
stretch. The historical per-group trim estimate was −0.346…+0.847 °C.
[Fixed-strap corner evidence](../signoff/evidence/model-run/temp-accuracy-trimmed.model-run.json)

DR-029 considers four changes in light of the mismatch measurements.

- **(a) grow the pair/mirror.** σ(`V_os`) falls as 1/√(WL); 3.07 mV → 0.46 mV
  is a 6.7× σ reduction, i.e. **≈45× the area** of `XMI1`/`XMI2`/`XML1`/`XML2`.
  Not viable against [`area`](../spec/target-spec.md#area) alone.
- **(b) re-balance the trim ladder.** Finer steps would reduce the
  modeled rounding error if the gain were selectable on each die.
- **(c) chop or auto-zero.** DR-005's "revisit if exactly this evidence
  appears" condition is met. Removing the dominant untrimmed term still
  leaves the gain term (216–244 % of the untrimmed window). In the per-die
  trim model, the ≈3.6 °C zero-offset estimate assumes the fitted residual
  persists and has zero covariance with the signed half-step. Their separate
  standard deviations leave the actual zero-offset spread undetermined.
  [DR-029, finding 3](../spec/decision-records/DR-029-temp-accuracy-mismatch-not-met.md#context)
- **(d) new, and not on the original list: fix the gain term.** The
  `XMP1`/`XMP2`/`XMP3` mirror's V_th mismatch — not the `R2/R1` ratio, whose
  same-flavour poly matches far better than 1 % at these areas — is the likely
  bulk of σ(`A`), and its temperature dependence is the most plausible source
  of the trimmed row's unexplained residue. Longer/degenerated mirror devices
  and a common-centroid `XR1`/`XR2*` layout (#17) are needed **whichever**
  amplifier remedy is chosen.

### Output loading — stated, not hidden

This cell has **no output buffer**. DR-005 puts the buffer in a separate
`temp_buffer` cell, and it is not in the ratified `temp_por_top` hierarchy
(`design/README.md`) for wave 1. `PTAT`'s source impedance is `R2` ≈ 516 kΩ
and `CTAT`'s includes `XRISO` ≈ 60 kΩ.

Measured cost of that: a **10 MΩ** pad load pulls `PTAT` down by
**4.48–8.18 %**, i.e. by up to **19 °C**. So the pad specification is
**`Rload ≥ 1 GΩ`** (which the 1 TΩ measurement load bounds), and any consumer
that cannot meet it needs the `temp_buffer` cell. This is recorded as a
measurement rather than an argument so that #13's testbench suite and any
future ADC pairing (the DR-002 digital stretch) start from a number.

## Iq budget

Measured over the full 216-point grid, running, **including** the 0.5 µA
`IBIAS` reference the testbench pushes into the pin:

| | Value | At |
| --- | --- | --- |
| Minimum | **8.14 µA** | `ss_-40c_2.97v` |
| Typical | 10.70 µA | `tt_27c_3.30v` |
| **Maximum** | **16.27 µA** | `ff_125c_3.63v` |

Where it goes at tt/27 °C/3.3 V:

| Branch | Current |
| --- | --- |
| Three mirror legs (`XMP1/2/3`) at ΔVBE/R1 | 7.50 µA |
| Amplifier tail (`XMT`) | 1.00 µA |
| Amplifier second stage (`XMS2P`) | 0.50 µA |
| `IBIAS` reference into the pin (`bias_core`'s, not this cell's) | 0.50 µA |
| `PB` mirror leg (`XMBN1`/`XMBP`) | 0.50 µA |
| `PCAS` cascode-bias leg (`XMBN2`/`XMCB`) | 0.50 µA |
| Startup replica (`XMSU4`) | 0.31 µA |
| Startup pull-up (`XMSU1`) | 0.03 µA |
| **Total (predicted / measured)** | **10.84 / 10.70 µA** |

### Against the target ([`temp-iq`](../spec/target-spec.md#temp-iq))

- **`<20 µA` target: met**, with 19 % margin at the worst corner
  (`ff_125c_3.63v`, 16.27 µA — which is exactly the FF/+125 °C/3.63 V binding
  corner the spec row names). DR-005 estimated 5–15 µA for a plain core; the
  measured 8.1–16.3 µA lands on that estimate, slightly wide at the hot fast
  corner.
- The number above is **conservative against the row as written**.
  `spec/target-spec.md` §5 defines `temp-iq` as the *incremental* current
  above `por-iq`, and charges shared-bias-core branches that must be live
  before POR releases to `por-iq` instead. The 0.5 µA `IBIAS` reference is one
  of those, and it is counted here anyway. Charged the way §5 defines it,
  `temp-iq` would be **15.77 µA** at the binding corner. This record does not
  claim the smaller number, because how much of the shared core is live
  pre-POR is #11's to establish, not this cell's.
  **#13 confirms the estimate on the real assembled path**: incremental
  `temp-iq`, measured the way §5 actually defines it (post-release minus the
  reset-asserted draw, `sim/temp-accuracy-vt/`), is **15.90 µA** at
  `ff_125c_3.63v` — 1 % from this bottom-up estimate — and **5.80…15.90 µA**
  over the full grid. That is the *published* number `spec/target-spec.md`
  now cites for `temp-iq`.
- **`<5 µA` stretch: not met, and not reachable by tuning this design.** The
  floor is structural: three mirror legs at 2.5 µA is 7.5 µA before the
  amplifier draws anything. Reaching 5 µA total needs branch currents near
  0.8 µA, which means `R1` ≈ 67 kΩ and `R2` ≈ 1.6 MΩ (about 5× the poly
  area of the present ladder) *and* a subthreshold-biased amplifier, i.e. the
  "dedicated low-power amplifier redesign" DR-005 named. DR-005 explicitly
  flags the stretch as "an optimization target for #9, not resolved here";
  this record resolves it as **a follow-up, with the specific blockers
  named** rather than leaving it open-ended.

  Note the interaction with the error budget: cutting the branch current 3×
  raises both `R1` and `R2` 3×. A lower-current design would need a new
  noise and mismatch analysis against the accuracy targets. The measured
  offset and gain contributions already exceed the untrimmed window.

## Reproducing the evidence

```bash
python3 design/netlist.py --check        # netlists match the schematics
python3 sim/build_tb.py --check          # testbench fragments match the netlists
python3 sim/run_corners.py temp-core-designer-check
python3 sim/run_corners.py temp-core-startup
python3 sim/run_corners.py temp-por-top-release   # this cell in the assembly
python3 sim/run_corners.py temp-accuracy-vt       # #13's published measured evidence
python3 sim/temp-accuracy-vt/analyze_derived.py <record-id> --write   # temp-accuracy-trimmed
```

Both the `temp-por-top-release` and `temp-accuracy-vt` runs exit non-zero **by
design**: the assembled block carries [`por-iq`](../spec/target-spec.md#por-iq)
(needed as the incremental `temp-iq` subtrahend) and that row misses its own
target, an overrun `design/bias_core.md` owns and DR-010 does not address.
Every check this cell's own rows own passes.

The first two commands are the chain that ties an evidence record back to
`design/temp_core.sch`: `netlist.py --check` proves the exported netlist
reproduces from the schematic byte-for-byte, and `build_tb.py --check` proves
the simulated fragment is that netlist plus a committed stimulus file, not a
hand-inlined copy that has since drifted.

## DR-031 revision: chopped amplifier, gain mirror, trim re-balance

Schematic-level record of the revision [DR-031](../spec/decision-records/DR-031-temp-core-chopped-amplifier-and-gain-fix.md) chose after DR-029 measured the amplifier offset and gain terms over budget (2026-12-20). The committed physical revision predates DR-031. The layout checks reproduce that revision from the pinned [pre-DR-031 schematic export](../layout/netlist/pre-dr031/temp_core.spice), and the post-layout section further down describes the same physical revision. The DR-031 PVT measurements below are schematic-level evidence. The redraw is tracked in #458.

### Initial DR-031 circuit measured on December 20

| Block | Before | After |
| --- | --- | --- |
| Error amplifier inputs | `NA`/`NB` straight to the `XMI1`/`XMI2` gates | input commutator `XCI1`–`XCI4` (nfet 2 µm/0.5 µm) between `NA`/`NB` and `GA`/`GB` |
| Amplifier output | pair drains straight to the `XML1`/`XML2` mirror inputs | output commutator `XCO1`–`XCO4` (nfet 2 µm/0.5 µm) between `D1`/`D2` and `N1`/`N2` |
| Clock | none | current-starved three-stage ring (`XRSP0`–`2`, `XRSPM0`–`2`, `XRSNM0`–`2`, `XRSNS0`–`2`, `XRCK0`–`2` 5 µm × 5 µm MIM), tapered starved buffers `XB1`–`XB3`, cross-coupled NOR drivers `XG1`/`XG2` giving the non-overlapping phases `P1`/`P2` |
| Clock bias | — | `PB`-mirrored legs local to the cell (1:8 against `XMT`'s tail leg), no new tap on `IBIAS`; cut off by the `EN`-gated devices (`XMENPB`, `XMDNOB`, `XMDP1`/`XMDP2`, `XMDR1`/`XMDR2`) |
| Commutation hold | — | tail capacitor `XNTC` 16 µm × 16 µm MIM on `NT` |
| PTAT post-filter | stray only | `XCF` 150 µm × 150 µm MIM (≈45 pF) across `R2`: `R2`·`XCF` ≈ 23 µs |
| Gain mirror | `XMP1`/`XMP2`/`XMP3` pfet 8 µm/4 µm | pfet 16 µm/8 µm (4× the area, W/L unchanged); `XMPC1`–`3` cascodes unchanged |
| `R1` | 21.6 kΩ, 2 µm wide | 21.6 kΩ, 4 µm wide |
| `R2` ladder | 2 µm wide, LSB 0.25 %, range 15.7 % | 4 µm wide, shorted segments halved against `XR2F`: LSB 0.12 %, range 7.86 %, nominal `R2` and `K0` unchanged |

No pin or port was added. The loop is now clocked, so the two `op`-based benches became transient time averages with an `EN` step (`sim/temp-core-designer-check/`, `sim/temp-core-startup/`), and the loop-gain fork holds the chopper in a static phase for its `.ac` sweep.

### Measured against DR-031, before the filter and startup correction

The December 20 schematic runs measure the original single 45 pF filter. The designer and startup records failed their checks. Phase-1 loop stability passed. Each record pins the deck and `tb.json` at its run commit. To recover both inputs, use `git show <commit>:sim/<experiment>/testbench/<file>` and compare the SHA-256 digests with the record.

| Historical schematic record | Run commit | Recorded deck SHA-256 prefix | Revised deck SHA-256 prefix |
| --- | --- | --- | --- |
| [Designer check (216 points)](../sim/temp-core-designer-check/records/20261220-051908-5631386.md) | `5631386e` | `dedfbc45d534` | `855f7a781890` |
| [Startup (81 points)](../sim/temp-core-startup/records/20261220-041718-0f5260a.md) | `0f5260a6` | `e8532c652d55` | `9c6cad95af2f` |
| [Phase-1 loop stability (81 points)](../sim/temp-core-loop-stability/records/20261220-041718-0f5260a.md) | `0f5260a6` | `2693a6043817` | `94a368586033` |

The December 5 post-layout delta reports identify the unchopped schematic runs for the [designer check](../sim/temp-core-designer-check/records/20260801-073732-8b7e57f.md), [startup](../sim/temp-core-startup/records/20260801-073944-8b7e57f.md) and [loop stability](../sim/temp-core-loop-stability/records/20260819-182610-a4eebe7.md). The first two historical records flag a dirty working tree at `8b7e57f`. Each comparison matches process, temperature and supply across all nine process settings, including `res_ff`, `res_ss`, `bjt_ff` and `bjt_ss`.

| Quantity | Pre-DR-031 schematic | Initial DR-031 schematic | Interpretation |
| --- | --- | --- | --- |
| Cell Iq, TT/27 °C/3.30 V | 11.0044 µA | 11.6838 µA | +0.6794 µA against the nominal +0.4–0.6 µA estimate |
| Cell Iq, FF/125 °C/3.63 V | 16.2662 µA | 17.2020 µA | +0.9358 µA against the ≤1.2 µA guard band |
| `iq_ua`, 216 points | 8.145–16.266 µA | 8.651–17.202 µA | Worst-case headroom to 20 µA fell from 18.7% to 14.0% |
| Disabled state, both benches | Own draw ≤0.689 nA, shared-pin draw ≤0.153 nA | Own draw ≤0.839 nA, shared-pin draw ≤0.153 nA | DR-010 holds at the cell |
| Chop frequency | — | 103.97–153.40 kHz | DR-031 estimate ≈100 kHz |
| PTAT ripple | — | 0.420–2.069 mV peak-to-peak | Above 1 mV at 106/216 designer points and 10/81 startup points |
| Signed systematic offset, `V(NA) − V(NB)` | −5.06…+4.26 µV | −11.7…+39.8 µV | 3σ mismatch limit of 50 µV remains for #453 |
| Trim LSB and total range | 0.229–0.242%, 15.61–15.70% | 0.111–0.122%, 7.77–7.85% | Six bits, approximately half the original LSB and range |
| Untrimmed systematic error | −0.230…+0.422 °C | −0.387…+0.296 °C | Within ±3 °C at all 216 points |
| Supply sensitivity, cell bench | −0.054…+0.014 °C | −0.236…+0.144 °C | Worst absolute excursion is 71% of the ±0.33 °C bound |
| Loop phase margin, gain margin and crossover | 34.17–47.09°, 4.43–7.50 dB, 0.720–1.640 MHz | Phase 1: 19.55–34.13°, 3.17–6.12 dB, 0.485–0.993 MHz | Phase margin fell 11.69–15.30° pointwise across the 81 matched corners |
| Start time, EN to 0.5 V PTAT | 2.91–7.06 µs | 11.99–30.33 µs | Within 500 µs |
| PTAT restart error | −0.58…0 ppm | −3.10…+2.33 ppm | Within ±100 ppm |
| 10 MΩ on both pads, PTAT error | −8.18…−4.48% | −67.79…−66.50% at SS/−40 °C, −8.17…−4.48% elsewhere | All three SS/−40 °C supplies missed the −12% floor |

The AC bench holds P1 high and P2 low. At the 81 points shared with the running designer bench, phase-1 crossover divided by chop frequency is 3.56–8.53 (5.79 nominal). The table gives the phase-1 linearization only. Running-clock stability remains an open measurement.

### Single-filter diagnostics

The residue is a charge kick per commutation, not the offset square wave: each `P1`/`P2` edge feeds charge through the output-switch overlap capacitance into `N1`/`N2`, the second stage rings at about 1 MHz for 1–2 µs, and the mirror copies that current into `XCF`. Local single-point probes (debug runs, not records) at `ff_-40c_3.63v` scale it exactly as 1/`C`: `XCF` 45 → 90 → 125 pF gives 1.94 → 1.11 → 0.76 mV.

With the single-pole implementation, enlarging the pad capacitor also lengthens settling. Cold-start settling scales with the same capacitance, at ≈0.5 µs/pF (`tt`) to ≈0.7 µs/pF (`ss`), and the original designer-check measurement ran from 300 to 400 µs with an `EN` step at 20 µs: it is settled only up to about 50 pF at `ss`. At 90 pF the `tt_27c` point is still 0.2 % low at 325 µs; at 125 pF the `ss` points are 0.5–0.6 mV adrift across a 600–700 µs window. Meeting ≤1 mV at the fast corners needs `XCF` ≥125 pF **and** a settling window of about 1 ms (three times the bench time), or a change that shortens the start or shrinks the kick. Kick-side levers were tried in the same probes and none helped: halving either commutator's width (≤3 %), a 0.29 pF capacitor on `N2` (52 % worse), and 1.8–2.8× the Miller capacitance (≤10 %).

The 10 MΩ load on `CTAT` draws about 78 nA through `XRISO` at 0.78 V. This current comes out of the single-PNP leg at `NA`. During startup the mirror current can fall below the pad current, so the load pulls `NA` down as the amplifier tries to recover. The resulting limit cycle at SS/−40 °C motivated the startup detector change.

### Revised filter and startup detector

The revised output uses two RC poles. The mirror feeds the top of the trim ladder at `PSENSE`, where `XCF1` (95 × 95 µm, about 18 pF) shunts the switching current. A 2 × 900 µm poly resistor `XRPF` then feeds the pad and `XCF` (116 × 116 µm, about 27 pF). Together the MIM plates occupy 22,481 µm², compared with 22,500 µm² for the single filter. The series resistor adds to the loaded output impedance. `XMENPT` still discharges the pad on disable. The designer check measures 500–600 µs to let both nodes settle.

The startup detector compares the mirror replica current against the bias-referenced pull-up on `ND`. With the original 2/2 µm `XMSU2`, the detector releases `PG` before the loaded amplifier can sustain the mirror current. `N2` stays too low to turn on `XMS2N`. The second-stage pull-up `XMS2P` charges `PG`, cutting off the PMOS mirror. As the replica current falls, `XMSU1` charges `ND` and `XMSU3` pulls `PG` down again. Reducing `XMSU2` to 0.6/2 µm raises the replica current needed to release the kick. The repeated kicks during startup give `N2` time to recover and the amplifier takes over.

The [loaded startup regression](../sim/tests/test_temp_core_loaded_startup.py) isolates the detector and pad load at **SS/−40 °C/2.97 V**, using ngspice 47 and open_pdks `f6eeac7d`. It keeps the two-pole filter fixed, changes the detector width only in scratch decks and uses 1 TΩ on the unloaded pad. The extrema below cover 80–120 µs after the start of the transient, with `EN` asserted at 20 µs.

| `XMSU2` width | 10 MΩ load | Peak `ND` | `N2` range | `PG` range |
| --- | --- | ---: | ---: | ---: |
| 2 µm | CTAT only | 993 mV | 0.015–0.464 V | 1.739–2.276 V |
| 2 µm | PTAT only | 7.3 mV | 0.844–0.884 V | 1.792–1.801 V |
| 0.6 µm | Both pads | 26.7 mV | 0.846–0.886 V | 1.795–1.805 V |

With both pads loaded, restoring just the 2 µm detector produces 34 rising crossings of 2 V on `PG` in that window. In the 500–600 µs measurement window the loaded PTAT average is 0.317 V with that detector and 0.906 V with the revised one. The latter gives the −9.84% error below. These single-corner controls establish the failure mechanism at 2.97 V. The full designer grid must still check the other supplies and corners.

Single-point ngspice diagnostics produced the following results using the committed bench analyses and limits.

| Bench and corner | Initial DR-031 | Revised | Limit |
| --- | ---: | ---: | ---: |
| Designer PTAT ripple, FF/−40 °C/3.63 V | 2.069 mV | 0.459 mV | ≤1 mV peak-to-peak |
| Startup PTAT ripple, FF/−40 °C/3.63 V | 1.691 mV | 0.346 mV | ≤1 mV peak-to-peak |
| Designer 10 MΩ pad-load error, SS/−40 °C/2.97 V | −67.79% | −9.84% | −12% to 0% |

The deterministic assembly V(T) bench averages both PTAT/CTAT pairs over 28–30 ms, so the supply comparison covers many cycles of each copy's independent clock. The Monte Carlo benches `temp-accuracy-mc` and `temp-accuracy-mc-defect` still require a clock-aware measurement for #453.

At TT/27 °C/3.30 V, the full 30 ms assembly transient measured reset-asserted supply current of 1.181581 µA on the parent schematic (`ed6f00b8`) and 1.181639 µA on the revised schematic (`20e01f20`), a change of +0.058 nA. Both readings average the assembly rail current from 1.5 to 1.9 ms in ngspice 47. Both exceed the former 1.0 µA bench check and are below the current strict 3.0 µA ceiling adopted by DR-018 (already reflected in main's schematic bench). On the revised circuit, RESETn released at 10.068 ms and the PTAT pad measured 0.170 mV peak-to-peak over 27–29 ms.

The FF/125 °C/3.63 V current guard-band diagnostic was repeated on December 28
against both the unchopped main schematic (`2870a5bd`) and the revised circuit,
using ngspice 47 and the same open_pdks `f6eeac7d` models. Enabled cell current
was 16.2662 µA before and 17.1980 µA after, an increase of 0.9318 µA against
the ≤1.2 µA guard band and the cell's strict <20 µA ceiling. PTAT ripple was
0.558 mV peak-to-peak on the revised circuit, 10 MΩ load error was −5.651%,
and disabled IBIAS draw was 0.152164 nA on both circuits. These were
`--no-write` single-point diagnostics; the two temperature-spread checks
failed on each run because the other temperatures were absent.

The December 20 records above document the single-filter revision. The measurements below use the subsequent four-switch load mirror.

### Load-mirror commutation

The first DR-031 circuit left `XML1`/`XML2` in the same orientation in both phases, so their mismatch stayed a DC error. Four more switches, `XCL1`–`XCL4` (nfet 2 µm/0.5 µm), now swap the two mirror drains (`ML1D`/`ML2D`) between `N1` and `N2` on `P1`/`P2`. Both mirror gates stay on `N1`, so each device is the diode in one phase and the output in the other, and its threshold error changes sign between phases.

`sim/tests/test_temp_core_chop_sensitivity.py` perturbs `delvto` by 0.6 mV on one device (`XMI2`, then `XML2`) at TT/27 °C/3.30 V and requires the averaged `V(NA) − V(NB)` to move by less than 50 µV and mean PTAT by less than 1.5 mV. It is a deterministic sensitivity check; yield belongs to #453.

The designer bench now measures the delivered `P1`/`P2` phases (rail-to-rail swing, duty, and the lower of the two for overlap). The same test holds the phases static inside `temp_core` and requires the swing checks to fail. `chop_khz` still times the ring output.

### Phase-1 bias and current after load-mirror commutation

The [December 30 phase-1 record](../sim/temp-core-loop-stability/records/20261230-193416-0655c9b.md) and its [artifact manifest](../manifests/artifacts/temp-core-loop-stability-20261230-193416-0655c9b.manifest.json) cover the four-switch circuit. The bench obtained margins at 80 of 81 corners. At those 80 coordinates, phase margin was 18.63–33.39°, down 12.43–16.33° from the [August 19 unchopped schematic](../sim/temp-core-loop-stability/records/20260819-182610-a4eebe7.md). Gain margin fell 0.92–1.85 dB. All 81 baseline rows passed. The August deck SHA-256 starts with `2b29e635e963` and matches the base schematic bench.

At FS/27 °C/3.30 V the December bench settled at 3.20781 V PTAT and 1.761 mV on `PG`. The two ends of the 0 V injection source agreed even in saturation. With −152.40 dB loop gain at 1 Hz the sweep could not measure the phase crossing. The [revised bench](../sim/temp-core-loop-stability/README.md) seeds `PG` in the active mirror region and checks both PTAT bias and low-frequency loop gain. On this corner it settles at 1.29332 V PTAT and 2.13633 V on `PG`, with 104.06 dB gain, 0.7113 MHz unity-gain crossover, 28.205° phase margin and 4.853 dB gain margin. The running-clock designer bench averages 1.29269 V PTAT at the same point. The unchopped schematic recorded 43.163° and 6.471 dB there.

Paired single-point diagnostics used ngspice 47 and open_pdks `f6eeac7d` on the unchopped base (`356a2e7c`) and four-switch schematic (`7a71934e`). Enabled current and disabled IBIAS come from the designer bench. For the assembled block, a 2 ms transient retained the top-release bench's rail ramp and 1.5–1.9 ms current measurement. RESETn was below 2 nV at 1.9 ms in all four assembly runs.

| Quantity | TT/27 °C/3.30 V, base → revised | Change | FF/125 °C/3.63 V, base → revised | Change |
| --- | ---: | ---: | ---: | ---: |
| Enabled cell current | 11.00440 → 11.68744 µA | +0.68304 µA | 16.26617 → 17.21019 µA | +0.94402 µA |
| Disabled IBIAS draw | 0.001425 → 0.001425 nA | <0.000001 nA | 0.152164 → 0.152164 nA | <0.000001 nA |
| Reset-asserted assembly current | 1.181581 → 1.181639 µA | +0.058 nA | 2.384693 → 2.384845 µA | +0.152 nA |

The nominal increase exceeds the +0.4–0.6 µA estimate. The hot FF increase meets the ≤1.2 µA guard band. At both points the cell draws <20 µA, disabled IBIAS stays below 25 nA, and the reset-asserted assembly draws <3 µA. The revised designer bench measured 0.300 mV and 0.560 mV peak-to-peak PTAT ripple respectively. Each single-temperature designer run leaves the PTAT and CTAT temperature-spread checks untested.

### CTAT commutation filter and asynchronous readout

The input switches inject charge into `NA`, the single-PNP emitter node
that drives `CTAT`. On revision `140e601b`, the 50 × 50 µm MiM capacitor `XCCF` adds about 5 pF
from the pad to `VSS`. Together with the 20 kΩ isolation resistor
`XRISO` it forms a roughly 0.1 µs low-pass filter. The resistor isolates
the feedback node from the capacitor and `XMENCT` still discharges the
pad when the sensor is disabled. The filter adds 2,500 µm² of nominal
plate area to the schematic sizing for the physical redraw (#458).

At SS/−40 °C/2.97 V, the revised designer bench measured −40.62 to
−40.21 °C on its unloaded CTAT pad, with a mean of −40.40 °C. The
unfiltered bench reported −42.62 to −36.22 °C at this corner.
At FF/125 °C/3.63 V, a single-cell ngspice 47 transient with a 500 nA
bias, a 1 pF pad load and a 5 ns maximum timestep measured 126.05–128.32 °C
before adding the filter and 126.40–127.16 °C with it. The settled mean
was 126.56 °C in both cases. At that corner the revised designer bench
measured 126.17–127.28 °C on its unloaded pad. Both benches now decode
the settled mean and extrema with the published CTAT transfer and check
the deterministic endpoints against ±3 °C. A voltage minimum gives a
temperature maximum because the slope is negative. These checks also
expose the existing process spread in the published nominal transfer.
For example, the [unchopped designer record](../sim/temp-core-designer-check/records/20260819-172959-fd167d8.md)
gave 0.460423 V at BJT_FF/125 °C/3.63 V, which decodes to 130.70 °C.

A local diagnostic with the generated phase-1 fork completed all 81
points. Phase margin was 26.01–38.70° and gain margin was 4.50–7.70 dB.
Against the August 19 unchopped schematic record, phase margin fell
6.92–10.60° and the gain-margin change ranged from −0.26 to +0.24 dB.
Against the 80 measured points in the December 30 unfiltered record,
phase margin improved 5.13–7.43° and gain margin improved 1.14–1.78 dB.
The fork is generated from the exported schematic and checked by
`python3 sim/build_tb.py --check`.

Single-point ngspice 47 diagnostics against the unchopped schematic
(`356a2e7c`) used the designer bench for cell current and disabled
IBIAS. The reset-asserted current uses the assembly rail ramp over
1.5–1.9 ms.

| Current | TT/27 °C/3.30 V, unchopped → filtered | FF/125 °C/3.63 V, unchopped → filtered |
| --- | ---: | ---: |
| Enabled cell | 11.0044 → 11.6828 µA (+0.6784 µA) | 16.2662 → 17.2063 µA (+0.9401 µA) |
| Disabled IBIAS | 0.001425 → 0.001425 nA | 0.152164 → 0.152164 nA |
| Reset-asserted assembly | 1.181581 → 1.181639 µA (+0.058 nA) | 2.384693 → 2.384845 µA (+0.152 nA) |

### CTAT filter at the slow-resistor corner

At RES_SS/60 °C/3.63 V, the unchopped export (`356a2e7c`) reads
62.82 °C with the designer bench's 500 nA bias. With the 5 pF filter
(`140e601b`), the mean remains inside the ±3 °C limit, but a 5 ns
maximum-step transient reaches 63.51 °C during the 500–600 µs readout.

The current schematic uses a 100 × 100 µm MiM pad capacitor (about
20 pF) and a 2 × 333.15 µm poly isolation resistor (about 60 kΩ).
The nominal isolation RC time constant is 1.2 µs. The added resistance
limits the capacitor's load on the feedback node. The Miller capacitor
is 14 × 14 µm to compensate the loop with this load. Relative to the
5 pF revision the two MiM plates add 7,552 µm² of nominal plate area.
The drawn footprint awaits #458.

At the same coordinate, load and 5 ns maximum step, the revised pad
reads 62.80–62.94 °C. With both pad loads set to the specified 1 GΩ
minimum, the range is 62.83–62.97 °C. These single-cell diagnostics
use ngspice 47 and gf180mcuD open_pdks `f6eeac7d`.

The phase-1 local sweep measured all 81 points with 32.90–46.88° phase
margin and 5.49–8.30 dB gain margin. At matched coordinates the change
from the August 19 unchopped record is −1.70 to +1.29° and +0.48 to
+2.27 dB. Relative to the 80 measured points in the December 30 record,
the improvements are 11.35–17.30° and 2.02–3.33 dB. The previously
missing FS/27 °C/3.30 V point measured 1.29332 V PTAT, 41.67° phase
margin and 7.43 dB gain margin.

In the full designer deck at RES_SS/60 °C/3.63 V the settled CTAT mean
was 62.84 °C and the endpoints were 62.78 and 62.94 °C. At
SS/−40 °C/2.97 V the designer's 10 MΩ PTAT load error was −9.83%
(floor −12%). At this cold corner the startup bench crossed 0.5 V
after 66.143 µs. A replay of the unchopped schematic export (`356a2e7c`)
with the current startup stimulus and the same PDK gave 7.046 µs
(ngspice 47, a single-point diagnostic, not a record). Both pass the
500 µs bound.
The settled PTAT ripple was 0.045 mV. The PTAT restart error was 0 ppm
and the CTAT restart error was −0.128 ppm (limits ±100 ppm).

The paired current diagnostics below use the same bias, load, rail ramp,
and measurement windows on both exports. The cell measurements use the
designer bench at 500–600 µs. The assembly uses the real shared bias and
the top-release ramp. Reset-asserted current is averaged at 1.5–1.9 ms.
For these shortened runs the released windows are 12.0–12.2 ms at TT
and 8.0–8.2 ms at FF. The committed top-release bench uses 28–30 ms
for released current and subtracts its own asserted current for `temp-iq`.

| Quantity | TT/27 °C/3.30 V, unchopped → revised | FF/125 °C/3.63 V, unchopped → revised |
|---|---:|---:|
| Standalone enabled cell | 11.00440 → 11.69565 µA (+0.69125 µA) | 16.26617 → 17.21415 µA (+0.94798 µA) |
| Disabled IBIAS draw | 0.0014246 → 0.0014250 nA | 0.1521644 → 0.1521644 nA |
| Reset-asserted assembly | 1.181581 → 1.181639 µA (+0.058 nA) | 2.384693 → 2.384845 µA (+0.152 nA) |
| Released assembly | 10.41959 → 10.79395 µA (+0.37436 µA) | 18.28786 → 19.27813 µA (+0.99027 µA) |
| Assembled `temp-iq` | 9.23801 → 9.61231 µA (+0.37430 µA) | 15.90317 → 16.89329 µA (+0.99012 µA) |

Both exports released reset at 10.068 ms at TT and 6.384 ms at FF.
The FF incremental increase fits the DR-031 guard band of 1.2 µA.
The nominal assembled increase is below the estimated 0.4–0.6 µA.

[Startup](../sim/temp-core-startup/records/20261231-025915-9450770.md)
(81 points) and [phase-1 loop
stability](../sim/temp-core-loop-stability/records/20261231-025924-9450770.md)
(81 points) are recorded for this schematic: 162 of 459 points. The
designer (216 points) and top-release (81) records are outstanding, as are
their matched-corner and current comparisons.

The top-release bench also requires both commutator phases to swing at
least 90% of VDD after release. A stopped ring still regulates and passes
the ripple ceiling, so without this check the assembled run cannot tell
that the offset is no longer being chopped.

## Out of scope here, on purpose

- **Mismatch / Monte Carlo** — issue #15 owns the schematic mismatch
  measurements summarised in [Against the targets](#against-the-targets).
- **Assembled-path corner coverage** — issue #13 measured the assembled
  path in `sim/temp-accuracy-vt/`. DR-037 uses its 108 fixed-strap PTAT
  readings for the systematic share of the ±1.5 °C stretch.
- **Chopping** — DR-005 rejected it for wave 1 (Iq, clock, ripple). Not an
  oversight; see the error budget for the specific evidence that would
  reopen it. DR-029 produced that evidence and DR-031 reopened it: the cell
  is chopped since the "DR-031 revision" section above.
- **Output buffer** — DR-005's separate `temp_buffer` cell, not in the
  wave-1 hierarchy. The pad load spec above is the consequence.
- **Layout matching** — issue #17. The 8:1 PNP array and the `R2/R1` ratio
  both want common-centroid/interdigitated treatment; nothing in this
  schematic prevents it, and the 8 discrete unit cells exist partly so that
  it is possible. **The post-layout section below does not close this**: an
  extracted netlist carries interconnect R/C and drawn device dimensions, not
  gradient, stress or orientation effects, so "extraction changes nothing" is
  a statement about loading, not about matching.

## Post-layout re-run (issue #83)

Everything above is against the schematic export
(`design/netlist/temp_core.spice`, and `temp_por_top.spice` for the assembled
path). Issue #83 re-ran all four temp-sensing-domain testbenches against the
real klt-extracted netlists — `layout/postlayout/temp_core.spice` and
`layout/postlayout/temp_por_top.spice`, produced by #82/PR #180's
direct-extraction flow — using the sibling `testbench-postlayout/` mechanism
#86 established (a `POSTLAYOUT_FRAGMENTS` entry in `sim/build_tb.py` plus a
hand-authored manifest beside the existing `testbench/`). None of the
schematic-level records above is touched, and none of the numbers above is
restated or corrected: this section is the separate question #18 asks, *does
the drawn layout still do it?*

**What the extracted netlist is, and is not.** `temp_core` comes out as
**115 drawn devices at their drawn dimensions** (27 `nfet_03v3`, 28
`pfet_03v3`, 9 `pnp_10p00x10p00`, 50 `ppolyf_u`, 1 `cap_mim_2f0_m3m4_noshield`)
with first-order interconnect R/C on 69 of 71 nets (**ΣC = 1652.9 fF**), net
names restored through `klt lvs`'s 71/71 verified correspondence;
`temp_por_top` the same for all four cells (239 devices, ΣC = 7165.8 fF).
Those are the committed figures as of #316 (2026-10-02); they read 69/73 nets
/ ΣC 1552.3 fF and 5900.6 fF when this section was written, before #264 routed
the MiM plates and #314 regenerated the extraction against the `klt` pinned in
`layout/toolchain.json`. The records above are append-only and unedited; they
remain accurate for the netlists they name. Per
[`layout/postlayout/AUDIT.md`](../layout/postlayout/AUDIT.md), one thing is
*not* the layout's:

- Four body/well/plate nets (`NW1`→`VDD`, `NW2`→`NT`, `NWQ`→`VSS`,
  `vsubs`→`VSS`; 9 in the assembly) are tied where the **schematic** puts
  them, because the extraction deck's connectivity stack does not reach an
  Nwell, a substrate ring or a bipolar base well — they extract isolated and
  would otherwise float.

That is a shorter list than #83's original re-run worked with: `XCC`, the
12 × 12 µm MiM compensation cap on `PG`/`NZ`, was reserved floor area in
`temp_core`'s layout at that point and the netlist spliced it back in at its
schematic value so the deck was simulatable at all — so anything in that
original re-run that turned on the amplifier's compensation was a schematic
claim, not a post-layout one.

> **Update, 2026-08-19 (#259, #270).** `XCC` is now drawn and routed onto
> `PG`/`NZ` ([DR-028](../spec/decision-records/DR-028-temp-core-xcc-draw-it.md)):
> `temp_core` extracts 115/115 devices and `AUDIT.md` reports no ideal device
> anywhere. All four records below have been **re-run** against that netlist
> (#270) — the table now cites the re-run records, taken against a clean
> working tree so they carry no dirty-tree citation caveat either. The
> pre-#259 records they supersede stay on disk, still correctly stamped with
> the ideal-splice caveat that was accurate when they were taken:
> [`sim/temp-core-designer-check/…/20260811-075055-b06af8e.md`](../sim/temp-core-designer-check/records/20260811-075055-b06af8e.md),
> [`sim/temp-core-startup/…/20260811-074657-7c1c116.md`](../sim/temp-core-startup/records/20260811-074657-7c1c116.md),
> [`sim/temp-accuracy-vt/…/20260811-084152-68c0017.md`](../sim/temp-accuracy-vt/records/20260811-084152-68c0017.md),
> [`sim/temp-accuracy-mc/…/20260811-090721-3ec259f.md`](../sim/temp-accuracy-mc/records/20260811-090721-3ec259f.md).

Everything else — MOS, vertical PNP and poly resistor bodies alike — is a real
extraction of drawn geometry. `temp_core` needs none of the device-model
substitutions AUDIT.md records for the cells that use `ppolyf_u_1k` or MiM
caps; the assembly inherits 27 resistor and 8 MiM name-only substitutions from
its other three cells, on drawn geometry that is the schematic's either way.

### The four records

| Evidence (`Netlist provenance: extracted`) | Result | vs. schematic baseline |
| --- | --- | --- |
| [`sim/temp-core-designer-check/…/20260819-172959-fd167d8.md`](../sim/temp-core-designer-check/records/20260819-172959-fd167d8.md) | **PASS**, 216/216 points | unchanged — no check regressed |
| [`sim/temp-core-startup/…/20260819-170120-47d2f2a.md`](../sim/temp-core-startup/records/20260819-170120-47d2f2a.md) | **PASS**, 81/81 points | unchanged — no check regressed |
| [`sim/temp-accuracy-vt/…/20260819-173345-2a37d6c.md`](../sim/temp-accuracy-vt/records/20260819-173345-2a37d6c.md) (+ `-derived`) | FAIL on [`por-iq`](../spec/target-spec.md#por-iq) only, 108/108 points | unchanged — that row already failed at schematic level ([Iq apportionment is `design/bias_core.md`'s](../design/bias_core.md), #14's row, carried here only as the `temp-iq` subtrahend) |
| [`sim/temp-accuracy-mc/…/20260819-171829-b403a17.md`](../sim/temp-accuracy-mc/records/20260819-171829-b403a17.md) (+ `-breakdown`) | FAIL | unchanged — the same [DR-029](../spec/decision-records/DR-029-temp-accuracy-mismatch-not-met.md) mismatch miss, on the same eight (binding point, measurement) pairs |

Each of these four records is #270's re-run of the corresponding row in
#83's original table (above), against the netlist with `XCC` drawn, and
supersedes both that pre-#259 extracted record and (transitively) the
schematic-level record underneath it. The three corner-sweep records are each
paired with a `<record-id>-postlayout-delta` derived record — re-derived by
#270 against the *same* schematic baseline #83 used, so the comparison is a
direct extracted-vs-schematic delta rather than an extracted-vs-extracted one
— `sim/postlayout_delta.py` joins the two grids on corner-id and re-evaluates
the experiment's own `tb.json` checks against both.

### **Zero regressions.**

Across all four experiments, **no check that passed on a schematic-level
record fails on the extracted one.** The single `MISS` in the set
(`iq_por_ua`) is classified `MISS -> MISS`: the schematic-level record already
carried it, so it is not a post-layout finding, and it is not re-opened here.
Nothing in `spec/target-spec.md` moved, and nothing needed to.

### Parasitic loading on the high-impedance nodes

#18's acceptance criteria ask for this explicitly rather than folded into a
pass/fail. Read out of the extracted netlist; the full table is in each delta
record.

`layout/postlayout.py` models each net's drawn interconnect as one resistive
**star** (`layout/postlayout/AUDIT.md` → "The parasitic model"): the net's own
name is the hub, each device terminal on it is a `<net>__t<k>` node, the net's
single lumped series resistance is split across the `R<net>_t<k>` arms joining
them, its lumped capacitance sits on the hub, and vertical-overlap coupling to
another net is a direct `Ccc__<a>__<b>`. So the loading a node sees is still
its own row below — ΣR is the sum of that net's arms, which is the one lumped
series resistance `klt` reports for it — with the difference that the
resistance now sits *between* the net's own device terminals rather than on a
dangling stub.

**The figures below are re-derived from `layout/postlayout/temp_core.spice` as
committed** (#316), which is the netlist #314 regenerated against the `klt`
pinned in `layout/toolchain.json` — not the one the records above were taken
against. They moved by a few percent in the regeneration; those records are
append-only evidence and are unedited.

| Node | Why it matters | ΣC | ΣR | arms |
| --- | --- | --- | --- | ---: |
| `PTAT` | the output pad, `R2` ≈ 516 kΩ source impedance, no buffer | 42.5 fF | 971 Ω | 4 |
| `CTAT` | the output pad, `XRISO` ≈ 20 kΩ | 35.4 fF | 517 Ω | 2 |
| `NA` / `NB` | the amplifier inputs — `V(NA) = V(NB)` *is* the measurement | 77.3 / 47.2 fF | 2173 / 2068 Ω | 6 / 5 |
| `NC` | `R1`'s bottom node into the 8× PNP array — not high-impedance itself, listed because the PTAT term is the voltage `V(NB) − V(NC)` across `R1` | 106.3 fF | 125 Ω | 9 |
| `PG` | the mirror gate = the amplifier's output node (and one `XCC` plate) | 68.1 fF | 5110 Ω | 12 |
| `NZ` | the other `XCC` plate | 34.6 fF | 119 Ω | 2 |
| `PB` / `PCAS` | bias gate nodes, capacitively loaded only | 47.1 / 53.7 fF | 3536 / 4549 Ω | 6 / 9 |
| `ND` / `NR` | the startup kick pair | 34.8 / 35.4 fF | 1513 / 1695 Ω | 4 / 4 |
| `IBIAS` | the DR-010 shared node | 20.3 fF | 323 Ω | 2 |

Cell total 1652.9 fF over 69 of 71 nets, plus 1.1 fF of net-to-net coupling.
In the assembled `temp_por_top` the shared `IBIAS` net grows to **241.6 fF /
11.0 kΩ** because it spans all four cells, `RESETn` carries 204.3 fF /
6.0 kΩ, and the assembly totals 7165.8 fF over 136 of 143 nets.

**None of that is enough to move a spec row, and the reason is structural**:
every quantity these four experiments measure is a DC operating point or a
microsecond-to-millisecond transient. The worst case here is `PTAT` — 42.5 fF
against a 516 kΩ source impedance, a **22 ns** pole — two orders of magnitude
below the 3–5 µs sensor start and six below the 1–17 ms reset release.

### What the parasitics did do

| Quantity | Schematic | Extracted | Δ |
| --- | --- | --- | --- |
| Systematic untrimmed error (cell) | −0.230 … +0.422 °C | −0.065 … +0.554 °C | **+0.19 °C**; 14 % → 18 % of ±3 °C |
| Systematic untrimmed error (assembly, #13's published row) | −0.335 … +0.099 °C | −0.156 … +0.248 °C | **+0.19 °C**; 11 % → 8 % of ±3 °C |
| Per-group 25 °C gain model with signed half-step | −0.346 … +0.847 °C | −0.325 … +0.798 °C | −0.05 °C at the hot endpoint |
| Amplifier systematic offset `V(NA)−V(NB)` | −5.06 … +4.26 µV | −5.80 … +4.67 µV | +0.74 µV; still ~17× inside the ±100 µV check |
| Supply sensitivity, per point | −0.089 … +0.034 °C | −0.093 … +0.037 °C | +4.5 %; 28 % of the ±0.33 °C bound |
| Worst output headroom margin | +260.507 mV | +260.422 mV | −0.085 mV |
| `temp-iq`, incremental | 5.80 … 15.90 µA | 5.79 … 15.87 µA | −0.24 % |
| **`RESETn` release time** | 5.61 … 16.95 ms | 5.73 … 17.29 ms | **+1.99 %** |
| 10 MΩ pad-load gain error | −8.18 … −4.48 % | −8.20 … −4.49 % | +0.4 % |
| DR-010 disabled draw from `IBIAS` | 0.00126 … 0.152 nA | 0.00126 … 0.153 nA | +0.25 %, against a 25 nA bound |

Two rows are worth reading twice:

- **The +0.19 °C shift in the untrimmed systematic error is a real, and
  benign, consequence of the drawn resistors.** It is a *gain* shift —
  `K(25 °C)` moves by +0.07 % — and it appears identically on the cell and on
  the assembly, which is what an `R2/R1` ratio effect should do. It is
  therefore in the class a per-group gain adjustment can remove, which
  explains the smaller hot endpoint in the model. The wave-1 mask retains
  the same gain code across dice, so both wave-1 accuracy rows carry the
  assembly's fixed-strap shift (DR-037).
- **The +1.99 % reset release time is the one place the drawn interconnect
  genuinely bites.** It is the same +2.0 % the first one-point nominal
  run measured on this assembly (`tt_27c_3.30v`: 10.068 ms → 10.2704 ms, +2.01 %,
  from the [`20260802-205904-bdc077d`](../sim/temp-por-top-release/records/20260802-205904-bdc077d.md)
  and [`20260819-173152-e58ed1a`](../sim/temp-por-top-release/records/20260819-173152-e58ed1a.md)
  grid records), now confirmed across the whole PVT grid, and it stays inside the 1–25 ms liveness bound with room to
  spare. It belongs to `por_output_chain`'s timing capacitors, not to this
  cell.

### What this does **not** establish

- **Loop stability.** As of #270's re-run (table above), all four records are
  taken against a netlist where `XCC` is drawn and routed onto `PG`/`NZ`
  rather than spliced in ideal (#259, DR-028) — `layout/postlayout/AUDIT.md`
  reports no ideal device in `temp_core`. That establishes the **closed-loop
  transient behaviour** these testbenches actually exercise — cold-start
  settling (`start_us`), freedom from a degenerate non-converging state, and
  the settled DC operating point — through the real drawn compensation cap
  rather than a schematic-value splice, and every one of those measurements
  is unchanged from both the schematic baseline and the pre-#259 extracted
  predecessor to within their per-corner delta tables (the paired
  `<record-id>-postlayout-delta` records above show **zero regressions**
  across all four experiments).

  **#274 has since closed the remaining gap**:
  [`sim/temp-core-loop-stability/`](../sim/temp-core-loop-stability/) —
  record `20260819-182610-a4eebe7` — is this repo's first small-signal `.ac`
  testbench, breaking the loop at `PG` exactly as the "Error amplifier"
  section above describes it: the amplifier's own output stays on `PG`
  (`XMS2N`/`XMS2P` drains, the `XCC`/`XRZ` compensation network), and only
  the two mirror-gate connections that actually close the loop — `XMP1` and
  `XMP2`'s gates, back through `NA`/`NB` — move to a new node the testbench
  injects an AC test signal onto (`XMP3`'s gate, the dead-end `PTAT`-readout
  leg, is left on `PG`, since it does not feed back into the amplifier's own
  inputs). Across the full 81-point PVT grid:

  | Measurement | Min | Max |
  | --- | --- | --- |
  | Unity-gain crossover | 0.720 MHz (`res_ff_125c_2.97v`) | 1.640 MHz (`res_ss_-40c_3.63v`) |
  | Phase margin | **34.2°** (`ff_-40c_2.97v`) | **47.1°** (`ss_27c_3.63v`) |
  | Gain margin | **4.43 dB** (`res_ss_-40c_3.63v`) | **7.50 dB** (`res_ff_125c_2.97v`) |

  The injection source kept `V(PG)` and the feedback node equal at all 81
  points (`checks.dc_bias_delta_mv`). The pad voltages give an independent
  nominal bias check. The DC `V(PTAT)`/`V(CTAT)` values at `tt`/27 °C/3.3 V — 1.29334 V
  / 0.65335 V — match `sim/temp-core-designer-check/`'s own clean-tree
  schematic-level record (`20260731-230435-80f0981`: 1.293341 V / 0.653347 V)
  to better than 1 ppm. This is a **schematic-level** record
  (`design/netlist/temp_core.spice`, which already carries #259/DR-028's real
  drawn `XCC` dimensions).

  **#298 has since re-run this same testbench against the extracted netlist**
  ([`layout/postlayout/temp_core.spice`](../layout/postlayout/temp_core.spice)),
  following the identical break-point construction translated to the
  extracted instance names: `XMP1`/`XMP2` are each fingered into two parallel
  unit devices by the layout (`X36`+`X47`, drain `M1D`; `X38`+`X45`, drain
  `M2D`), both move to the new `PG_FB` port, and `XMP3`'s split (`X40`+`X43`,
  drain `M3D`) is left on `PG`, exactly as above. `PG`'s own extracted
  interconnect (`RPG`/`CPG`, 5100.6 Ω / 61.7 fF — the amplifier's own output
  metal) stays on the `PG` side of the break. Record
  [`20260910-020408-c0e4d87`](../sim/temp-core-loop-stability/records/20260910-020408-c0e4d87.md)
  (`Supersedes: 20260819-182610-a4eebe7`) is 81/81 PASS, `dc_bias_delta_mv` = 0
  at every point exactly as the schematic record was, and measures:

  | Measurement | Min | Max |
  | --- | --- | --- |
  | Unity-gain crossover | 0.657 MHz (`res_ff_125c_2.97v`) | 1.442 MHz (`res_ss_-40c_3.63v`) |
  | Phase margin | **26.2°** (`ff_-40c_3.30v`) | **37.9°** (`ss_27c_3.63v`) |
  | Gain margin | **4.73 dB** (`ff_-40c_3.63v`) | **7.30 dB** (`res_ff_125c_2.97v`) |

  The paired
  [`20260910-020408-c0e4d87-postlayout-delta`](../sim/temp-core-loop-stability/records/20260910-020408-c0e4d87-postlayout-delta.md)
  record (generated by `sim/postlayout_delta.py`, not hand-written) shows
  **zero regressions**: both checked measurements (`dc_bias_delta_mv`,
  `phase_margin_deg`) stay `ok -> ok`. The extracted parasitics do measurably
  cost margin — the worst-case phase margin drops from the schematic's 34.2°
  to 26.2° (a corner-matched −9.3° at `ss_-40c_3.63v`, the delta record's
  worst-case row), and the crossover frequency and `fpx0` both fall ~12–15 %
  at their worst corners — consistent with the extra ~62 fF / 5.1 kΩ `RPG`/
  `CPG` now loading the compensation node that the schematic-level record
  measured without. Gain margin actually improves slightly at its own
  worst corner (the extra pole moves where the loop phase crosses zero, not
  just how fast it gets there). None of this trips a ratified bound — see
  below — but it is the number a reviewer asking "how much margin does the
  extracted netlist actually leave" should cite from now on, not the
  schematic-level one.

  **No target bound is ratified against these numbers.** Per #274's own
  scoping question, promoting a specific phase/gain-margin requirement to
  `spec/target-spec.md` is left as a separate, deliberate decision (its own
  decision record) for whenever one is actually needed — nothing in either
  this record, the extracted re-run above, or the transient records
  elsewhere in this document shows evidence of an actual instability
  problem; the worst-case 26.2° extracted margin is measured at the
  fast-process, coldest, lowest-supply corner, which is also the corner every
  other `temp_core` record already treats as its hardest case, not a
  surprise this record newly discovered.
- **Mismatch as a layout property.** The post-layout Monte Carlo record
  re-measures the local-mismatch distribution and finds it unchanged —
  σ(`V_os`) 0.922–0.996 mV against 0.930–1.025 mV schematic, untrimmed 3σ
  −19.12…+20.44 °C against −19.23…+19.63 °C. That is the expected result
  (local mismatch is a property of the PDK's statistical device models, which
  apply to the same drawn devices either way, and interconnect loading is not
  a mismatch term) and it is worth having recorded rather than assumed:
  **DR-029's conclusion survives extraction intact.** What it does *not* cover
  is layout-*dependent* matching — common-centroid placement of the 8:1 PNP
  array and the `R2`/`R1` ladder, gradient, stress and orientation effects.
  Those are #17's, and no netlist-level extraction can see them.
- **Anything resting on a body-tie assumption**, per the four ties listed
  above.

### Reproducing the post-layout evidence

```bash
python3 layout/postlayout.py --check      # the extracted netlists are current
python3 sim/build_tb.py --check           # the fragments are those netlists + stimulus
python3 sim/run_corners.py sim/temp-core-designer-check/testbench-postlayout
python3 sim/run_corners.py sim/temp-core-startup/testbench-postlayout
python3 sim/run_corners.py sim/temp-accuracy-vt/testbench-postlayout
python3 sim/run_mc.py     sim/temp-accuracy-mc/testbench-postlayout
python3 sim/temp-accuracy-vt/analyze_derived.py <record-id> --write
python3 sim/temp-accuracy-mc/analyze_breakdown.py <record-id> --write
python3 sim/postlayout_delta.py <slug> <extracted-id> --against <schematic-id> \
    --high-z PTAT,CTAT,NA,NB,NC,PG,NZ,PB,PCAS,ND,NR,NT,IBIAS --write
```

The post-layout runs take a *testbench directory*, not the bare slug: a bare
slug resolves to the schematic `testbench/` sibling, which is the point of
keeping both. `postlayout_delta.py` exits non-zero if any check regressed from
the schematic-level record to the extracted one, so a regression cannot be
scrolled past; on this cell it exits 0.
