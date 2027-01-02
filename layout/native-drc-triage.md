# The PDK's native DRC deck on `temp_por_top`

Triage for [#845](https://github.com/2AMLogic/gf180-temp-por/issues/845).
The native deck reports 2119 markers across 17 rules. Seven rules show real
layout defects, eight check die-level density and two are deck artifacts.
The curated deck reports the same GDS clean.

The first run (#845) reported 2548 markers across 23 rules. The resistor
redraw (#851) cleared 300 markers across four `PRES` rules. The PNP redraw
(#856) cleared all 19 `BJT.2` markers. The Metal1 extension (#852) cleared all
110 `CO.6a` markers. Every other rule count matches #845.

## What was run

| | |
|---|---|
| Layout | `layout/cells/temp_por_top.gds`, sha256 `91f1e968e490434b78189ecace62f3a486c05105adf7b562ecc9c602b73165c9` |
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
| `HRES.4` | 4 | `bias_core` (87.78, 64.30)-(92.78, 79.05) | RESISTOR (62/0) ends flush with the poly; rule 0.4 um past it | #849 |
| `HRES.9` | 48 | `bias_core` (87.53, 68.17)-(87.78, 77.18) | SAB overhang 0.25 um, rule 0.28 um | #849 |
| `HRES.10` | 24 | `bias_core` (87.78, 68.30)-(89.78, 77.05) | Pplus covers the whole high-sheet body; rule allows only a 0.1 um overlap of SAB at the heads | #849 |
| `HRES.12b` | 15 of 673 | `por_comparator`, large body at top-cell (531, -223)-(683, -69.1) | 15795 um2 mark is 6 um from the next; rule 20 um. The other 658 markers are a deck artifact (below) | #850 |
| `CO.7` | 2 | `por_comparator_bias_okb_inv` (0.36, 0.34)-(0.50, 0.66) | COMP contact 0.14 um from gate poly, rule 0.15 um | #853 |
| `MIMTM.10` | 8 | `bias_core` (277.92, 77.57)-(278.18, 77.83) | Via3 lands on the MiM bottom plate under FuseTop | #854 |
| `MT.1` | 6 | `bias_core` (278.19, 64.55)-(278.66, 64.80) | Metal5 (top metal) neck 0.354 um, rule 0.44 um | #855 |

### Resolved

| Rule | Markers in the #845 run | Cell and location | Reason | Fix |
|---|---|---|---|---|
| `PRES.5` | 50 | `temp_core` (305.80, 61.80)-(308.20, 123.94) | Pplus overlap 0.2 um, rule 0.3 um | #851 |
| `PRES.6` | 100 | `temp_core` (305.75, 62.67)-(306.00, 123.06) | SAB overlap 0.25 um, rule 0.28 um | #851 |
| `PRES.7` | 100 | `temp_core` (306.78, 62.61)-(307.22, 62.80) | SAB 0.19 um from the head contact, rule 0.22 um | #851 |
| `PRES.9a` | 50 | `temp_core` (305.70, 63.00)-(308.30, 122.74) | SAB is 0.2 um longer than RES_MK at each end; the two must coincide | #851 |
| `CO.6a` | 110 | `temp_core` (0.14, 33.25)-(0.36, 33.29) | 0.32 um Metal1 line end overlaps its contact by 0.04 um, rule 0.06 um | #852 |

The four `PRES` rules flagged the same 50 `ppolyf_u` bodies. The generator now
draws each with Pplus 0.3 um beyond the Poly2, SAB 0.28 um beyond it in width,
SAB ending with RES_MK (0.39 um to the head contact), and the extracted `L`/`W`
unchanged: `layout/reports/temp_core/extracted.spice` did not move. `PRES.9b`
stays in the deck-artifact table.

The generator now draws 0.07 um of Metal1 past each `CO.6a` contact, which
`layout/tests/test_metal1_end_overlap.py` checks on the generated cell.

The original run also had 19 `BJT.2` markers across the two PNP arrays.
Each active mark now encloses its own substrate p+ collector ring. The
native deck reports zero bipolar markers on the merged layout.
[DR-035](../spec/decision-records/DR-035-pnp-one-pdk-cell-per-device.md)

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
  `LRES.*`, `CO.7`, `MIMTM.10` and `BJT.*` are examples, and they hold most of
  the defects above. Newer `klt` builds list many more ids as unmodeled. The
  curated deck still runs only `BJT.3` (`bjt.separation.comp.1`): it was
  clean on the emitter-only marks that failed the native `BJT.2`, and is
  clean on the PDK-cell marks too.
- **High-sheet heads with no Pplus.** None of the 14 contacts on the 7
  high-sheet bodies has Pplus (`HRES.7` asks 0.2 um overlap). Neither deck
  reports it: the native deck selects a high-sheet resistor by its Pplus, so
  the three `por_comparator` bodies skip `HRES.1`-`HRES.10` entirely. Included
  in #849; tool gap filed as
  [klayout-tools#11185](https://github.com/2AMLogic/klayout-tools/issues/11185).
- A declared category says the rule ran, not that it found anything to measure.

## Proposal for T1 item 3

This change does not move the item 3 citation; `klt signoff` still grades the
curated report. Real defects were found, so the proposal is:

1. Keep the citation, and read `met` as "the curated deck passes", as
   `signoff/README.md` now says beside it.
2. After #849-#856 are resolved, rerun `make native-drc` and decide whether
   item 3 should cite the native report, with the density rules waived.

#849 comes first: it can change the value of four bias resistors, so
simulation evidence that depends on them may not describe the drawn devices.
Rerun the target after the `temp_core` redraw (#458).
