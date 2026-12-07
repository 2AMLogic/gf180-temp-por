# Work Log Archive — 2026-10

Sections moved byte-for-byte from [WORK_LOG.md](../WORK_LOG.md) by `loom-daemon work-docs archive`.

### 2026-10-07

- **PR #329**: docs: align README with current extraction and ERC evidence

### 2026-10-03

- **PR #327**: sim: finish consolidating control-script ngspice invocations onto run_deck_raw
- **Issue #326** (closed): Finish consolidating control-script ngspice invocations onto runner.run_deck_raw

### 2026-10-02

- **PR #325**: Restate post-layout por_output_chain claims from full-grid re-runs on the star extraction
- **PR #323**: Re-measure the XMBD/IBIAS watch item under the star parasitic model; name the two grid gaps it leaves
- **PR #320**: fix: re-derive the net-shorting manipulation for the star parasitic model
- **PR #318**: layout: declare ties[] in temp_por_top's erc supply spec (T1 item 11)
- **PR #317**: layout: regenerate postlayout evidence against the pinned klt 0.6.0 (star parasitic model, bare capacitor cards, assembly body-tie join)
- **Issue #322** (closed): Post-layout por_output_chain grid claims are still published from the retired extraction; a 9-point probe shows the one-shot moved ~2 %
- **Issue #319** (closed): Re-run the two post-layout claims the #314 parasitic-model change left resting on a retired model
- **Issue #316** (closed): sim/ parasitic readers and design/*.md still assume the retired `<net>__par` stub model, so they silently misread the star-model post-layout netlists
- **Issue #314** (closed): layout/postlayout.py's own evidence predates klt 0.6.0: parser gaps block --extract regeneration, MiM law pin now stale
- **Issue #311** (closed): Bump layout/toolchain.json's klt pin to >=0.6.0 and regenerate all evidence (needed for T1 item 11 ties[], #310)
- **Issue #310** (closed): T1 item 11: declare ties[] in the klt erc supply spec so erc.missing_tie is actually computed (bronze grant paused on this)

### 2026-10-01

- **PR #315**: layout: re-transcribe lvs_reference.py for klt 0.6.0's gf180mcu deck
- **Issue #313** (closed): Curator applied issue-lifecycle labels (loom:curating/loom:curated) to PR #306
- **Issue #312** (closed): klt 0.6.0's gf180mcu deck obsoletes layout/lvs_reference.py's deck-imposed rewrites and MiM capacitance law (blocks the #311 pin bump)

