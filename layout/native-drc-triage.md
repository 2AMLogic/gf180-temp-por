# The PDK's native DRC deck on `temp_por_top`

Triage for [#845](https://github.com/2AMLogic/gf180-temp-por/issues/845).
**The native deck does not pass this block.** 16 rules fire with 2172 markers:
6 show real layout defects, 8 are die-level density rules and 2 are deck
artifacts. `klt drc`'s curated deck reports the same bytes `clean`.

The first run (#845) had 23 rules and 2548 markers. The combined layout
below clears four `PRES` rules (#851) and three `HRES` rules (#849).
See "Resolved" for the fixes.

## What was run

| | |
|---|---|
| Layout | `layout/cells/temp_por_top.gds`, sha256 `36477f74e52d1e6c6d50cf421ea1ba248cad3a24f205abf08391a5f6a59aec9a` (the #845 run was on `fec5706fc156dca75c7e2f661519eb0d0192b0d868458f9c1be02433d101e7c9`) |
| Deck | `gf180mcuD/libs.tech/klayout/tech/drc/gf180mcu.drc`, open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (DR-032) |
| Engine | KLayout application 0.30.12, driven by `klt` 0.8.0 (`--engine klayout`) |
| Deck options | `variant=gf180mcuD decks=all threads=2` (deck defaults otherwise: `run_mode=deep`, 5LM, 11K top metal, MiM option B) |
| Rule categories | 771 declared, 771 asserted (`--expect-rule-categories`) |
| Command | `make native-drc` |
| Report | [`reports/temp_por_top/drc-native.json`](reports/temp_por_top/drc-native.json) |

**The expected count** is 763 + 8. The deck declares 763 categories on a
layout with no shapes; the script re-runs that baseline each time. `density.rb`
declares its category only when the rule fires, and the block's coverage,
measured with `klayout.db`, puts it under eight floors: `DCF.1b`, `PL.8`,
`M1.4`-`M5.4` and `MT.3`. A partly loaded deck fails the count.

**Provenance notes.** `klt` 0.8.0's deck tree hash covers 6 files, not the
`rule_decks/` directory, so `native_run.deck_tree` in the report hashes all 47
sources. Host paths are rewritten to `$PDK_ROOT`, so `klt drc --check` cannot
be pointed at this report; rerun the target instead.

**Negative control.**
[`drc-native-negative-control.json`](reports/temp_por_top/drc-native-negative-control.json):
a copy of the block with one Metal2 line planted 0.29 um from a wide plate.
The native deck reports one `M2.2b` (none on the unmodified block). The curated
deck, which lists `M2.2b` as unmodeled, reports the same file `clean`.

## Classification

Locations are one representative marker, in um, **local to the named cell**
(`temp_por_top_` prefix omitted).

### Real defects

| Rule | Markers | Cell and location | Reason | Follow-up |
|---|---|---|---|---|
| `HRES.12b` | 15 of 673 | `por_comparator`, large body at top-cell (531, -223)-(683, -69.1) | 15795 um2 mark is 6 um from the next; rule 20 um. The other 658 markers are a deck artifact (below) | #850 |
| `CO.6a` | 110 | `temp_core` (0.14, 33.25)-(0.36, 33.29) | 0.32 um Metal1 line end overlaps its contact by 0.04 um, rule 0.06 um | #852 |
| `CO.7` | 2 | `por_comparator_bias_okb_inv` (0.36, 0.34)-(0.50, 0.66) | COMP contact 0.14 um from gate poly, rule 0.15 um | #853 |
| `MIMTM.10` | 8 | `bias_core` (277.92, 77.57)-(278.18, 77.83) | Via3 lands on the MiM bottom plate under FuseTop | #854 |
| `MT.1` | 6 | `bias_core` (278.19, 64.55)-(278.66, 64.80) | Metal5 (top metal) neck 0.354 um, rule 0.44 um | #855 |
| `BJT.2` | 19 | `bias_core` (274.1, 11.5)-(287.1, 24.5) | DRC_BJT boxes hold no p+ collector diffusion; the PDK device has a ring under one box | #856 |

### Resolved

| Rule | Markers in the #845 run | Cell and location | Reason | Fix |
|---|---|---|---|---|
| `PRES.5` | 50 | `temp_core` (305.80, 61.80)-(308.20, 123.94) | Pplus overlap 0.2 um, rule 0.3 um | #851 |
| `PRES.6` | 100 | `temp_core` (305.75, 62.67)-(306.00, 123.06) | SAB overlap 0.25 um, rule 0.28 um | #851 |
| `PRES.7` | 100 | `temp_core` (306.78, 62.61)-(307.22, 62.80) | SAB 0.19 um from the head contact, rule 0.22 um | #851 |
| `PRES.9a` | 50 | `temp_core` (305.70, 63.00)-(308.30, 122.74) | SAB is 0.2 um longer than RES_MK at each end; the two must coincide | #851 |

All four were the same 50 `ppolyf_u` bodies. The generator now draws each with
Pplus 0.3 um beyond the Poly2, SAB 0.28 um beyond it in width, SAB ending with
RES_MK (0.39 um to the head contact), and the extracted `L`/`W` unchanged:
`layout/reports/temp_core/extracted.spice` did not move. `PRES.9b` stays in the
deck-artifact table.

[#849](https://github.com/2AMLogic/gf180-temp-por/issues/849) redrew seven
high-sheet `ppolyf_u_3k` resistors. Pplus covers their heads and overlaps the
SAB by 0.1 µm. SAB extends 0.28 µm past the Poly2, RES_MK ends at the Pplus
edge, and the RESISTOR marker encloses each Poly2 island. These changes
clear 76 markers across `HRES.4` (4), `HRES.9` (48), and `HRES.10` (24).
The native deck reports zero markers under `HRES.1` through `HRES.10` and
`HRES.12a`, including on the three comparator resistors now selected by
their Pplus heads. The extracted resistor values remain the same.

### Density rules that apply to a whole die

Each is one marker over the block extent, top cell (-44.25, -394.25)-(910.25,
208.25). They are coverage floors on the finished die, met by fill at chip
assembly, which is out of scope for a block.

| Rule | Markers | Block coverage | Floor |
|---|---|---|---|
| `DCF.1b` | 1 | COMP 5.4 % | 25 % |
| `PL.8` | 1 | Poly2 10.5 % | 14 % |
| `M1.4` | 1 | Metal1 6.2 % | 30 % |
| `M2.4` | 1 | Metal2 1.7 % | 30 % |
| `M3.4` | 1 | Metal3 0.4 % | 30 % |
| `M4.4` | 1 | Metal4 0.7 % | 30 % |
| `M5.4` | 1 | Metal5 0.4 % | 30 % |
| `MT.3` | 1 | Metal5 (top metal) 0.4 % | 30 % |

### Deck artifacts

| Rule | Markers | Cell and location | Reason |
|---|---|---|---|
| `PRES.9b` | 673 | `por_comparator` (83.0, -3.5)-(84.0, 148.4) | Applies to every RES_MK, not only p+ resistors. The body here is high-sheet |
| `LRES.9b` | 673 | same | As above, for n+ resistors. There is no n+ poly resistor in the block |

`HRES.12b`, `PRES.9b` and `LRES.9b` are the same three lines of code on the
unfiltered `res_mk` layer, hence three counts of 673. The check is
`separation` from the large mark's edges to **all** RES_MK edges, its own
included, so 658 of the pairs are one serpentine leg against the next. The
other 15 are against a different body and are the finding in #850.

## What neither list covers

[`native-drc-coverage.md`](native-drc-coverage.md) accounts for the 97
unmodeled and 32 skipped rules: of those, only `MSLOT.6` is checked by neither
deck. Those lists are not the whole gap:

- **Rules the curated 0.8.0 deck neither runs nor lists.** `HRES.*`, `PRES.*`,
  `LRES.*`, `CO.7`, `MIMTM.10` and `BJT.2` are examples, and they hold most of
  the defects above. Newer `klt` builds list many more ids as unmodeled.
- **High-sheet resistor selection.** Before #849, the comparator heads had
  no Pplus, so the native deck skipped their `HRES.1` through `HRES.10`
  checks. The redraw encloses all 14 head contacts in at least 0.2 µm of
  Pplus and selects all seven resistors for the native checks.
  [klayout-tools#11185](https://github.com/2AMLogic/klayout-tools/issues/11185)
  tracks the curated deck coverage gap.
- A declared category says the rule ran, not that it found anything to measure.

## Proposal for T1 item 3

This change does not move the item 3 citation; `klt signoff` still grades the
curated report. Real defects were found, so the proposal is:

1. Keep the citation, and read `met` as "the curated deck passes", as
   `signoff/README.md` now says beside it.
2. After #849-#856 are resolved, rerun `make native-drc` and decide whether
   item 3 should cite the native report, with the density rules waived.

The #849 and #851 redraws preserve each extracted resistor body's
dimensions. They change the parasitic extraction, so electrical evidence
for the combined layout requires the corresponding simulation runs.
