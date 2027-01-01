# Work Log

Merged PRs and closed issues from the initial 30-day snapshot (2026-09-07 onward).

## Archives

- [2026-10](work_log/WORK_LOG_2026-10.md)
- [2026-09](work_log/WORK_LOG_2026-09.md)

## Entries

### 2026-12-31

- **Issue #861 (closed)**: Re-run temp_por_top PEX grid
- **PR #912**: Draw every vertical PNP as one PDK cell
- **Issue #856 (closed)**: Draw the vertical PNPs like the PDK device (BJT.2)
- **PR #862**: Use PDK well and ring geometry for each active PNP

### 2026-12-30

- **Issue #884 (closed)**: Render Monte Carlo deck paths once for local and fleet runs
- **PR #932**: Render Monte Carlo deck paths directly for local and fleet runs
- **Issue #906 (closed)**: Run layout test discovery once per CI matrix entry
- **PR #929**: Run layout test discovery once per CI matrix entry
- **Issue #900 (closed)**: Reuse the harness launcher for signoff's pinned klt
- **PR #930**: Reuse the harness launcher for signoff's pinned klt
- **Issue #892 (closed)**: Remove the sim/devchar/run_devchar.sh wrapper and read NGSPICE in run_devchar.py
- **PR #931**: fix: honor NGSPICE in the device characterization runner
- **Issue #915 (closed)**: Write each PEX request and deck once after validation
- **PR #921**: Write each PEX request and deck once after validation
- **Issue #916 (closed)**: Use one spec-row anchor parser for signoff and simulation requests
- **PR #923**: Reuse the harness spec-row parser in signoff inventories
- **Issue #924 (closed)**: klt_batch._member_report rejects member reports when outdir is reached through a symlink
- **PR #926**: Accept batch member reports under symlinked output directories
- **Issue #914 (closed)**: Remove the retired worktree:return npm script
- **PR #925**: Remove the retired worktree:return npm script
- **Issue #917 (closed)**: Share the offline verifier for committed yield sample sets
- **PR #920**: Share the offline verifier for committed yield sample sets
- **Issue #919 (closed)**: Remove the unused FAMILIES and _LEGACY_C_CARD definitions from run_rung_shift_attribution.py
- **PR #922**: sim: remove unused FAMILIES and _LEGACY_C_CARD from rung-shift attribution
- **PR #871**: layout: correct high-sheet resistor geometry in the standalone bias and comparator cells
- **PR #908**: signoff: classify temp-trim-strategy as a design definition (DR-036)
- **Issue #879** (closed): T1 item 5: temp-trim-strategy has no pass/fail limit for a klt sim envelope to grade

### 2026-12-29

- **PR #864**: layout: draw temp_core's ppolyf_u ladder to the PRES overlap and marker rules
- **PR #911**: signoff: grade temp-accuracy-trimmed on the shipped code-32 strap (DR-037)
- **Issue #851** (closed): Draw temp_core's ppolyf_u resistors to the PRES overlap and marker rules
- **Issue #910** (closed): temp-accuracy-trimmed: corner model assumes a trim code and step bound the ladder sweep does not establish
- **PR #893**: pex: measure temp_por_top on #864's resistor redraw (sha256:7e5ca12d)
- **Issue #869** (closed): Obtain the batch PEX measurements for PR #864’s resistor redraw
- **Issue #416** (closed): POR threshold rows: N=500 cannot demonstrate the 99.73 % [3σ] yield; need a larger campaign

### 2026-12-28

- **PR #907**: signoff: POR threshold rows at N=1400 -- sample size sufficient (#416)
- **PR #891**: Bump Repo Skills 0.29.29 -> 0.31.2
- **PR #675**: fix: derive POR batch thresholds from one transient step
- **PR #903**: Regenerate the dwell sweep against the star extraction; correct the post-layout deglitch manifest and re-mint its record (#324)
- **PR #905**: Share the Monte Carlo summary calculation with the signoff verifier
- **PR #902**: Re-run the net-attribution control on the batch fleet against the star model
- **Issue #324** (closed): Regenerate the deglitch dwell sweep against the star extraction: the post-layout slowest crossing moved from 20.77 to 22.34 µs
- **Issue #901** (closed): Share the Monte Carlo summary calculation with the signoff verifier
- **Issue #321** (closed): run_net_attribution.py's 60-deck grid has no off-host execution path, so the post-#314 re-run cannot be taken from a dispatch worker

### 2026-12-27

- **PR #894**: signoff: sampled negative controls for the Monte Carlo yield campaigns (T1 item 6)
- **PR #898**: sim harness: read the current klt client's deck-list reports without a pin (#895)
- **PR #899**: sim: write the ngspice startup file once per local sweep (#896)
- **Issue #417** (closed): Item 6: sampled negative control for the Monte Carlo yield campaigns
- **Issue #895** (closed): sim harness: the deck-list batch collector cannot read klt 0.10.14 reports; run_mc.py needs --klt-pin 0.10.0 on the fleet runner's build
- **Issue #896** (closed): Write the ngspice startup file once per local sweep
- **Issue #685** (closed): Run the 15-sample POR threshold probe for PR #675 on a batch submit host

### 2026-12-26

- **PR #890**: T1 item 5: capture the por-output-chain-floor PVT envelope
- **PR #889**: T1 item 5: tag the por-brownout rung and cite its klt sim envelope (#878)
- **PR #883**: T1 item 5: cite four klt sim envelopes and a model-run for twelve rows; declare three gaps (#389)
- **PR #888**: sim: remove the superseded dwell run drivers and their tests (#848)
- **PR #885**: refactor(test): share the committed LVS reference check across all cells
- **PR #887**: fix(pex): group staged units through group_units so repeated corners fail before staging (#877)
- **PR #886**: signoff: reuse the grader version probe during --regen
- **PR #876**: sim: derive the PEX launcher's pin order from the reference schematic (#872)
- **Issue #880** (closed): T1 item 5: capture the por-output-chain-floor PVT envelope
- **Issue #878** (closed): T1 item 5: cite a klt sim envelope for por-brownout from the 2.30 mV/us rung once its control binding allows the row tag
- **Issue #383** (closed): T1 item 5 (corner verification): cite klt sim envelopes per ratified spec row for the 81-point PVT matrix
- **Issue #389** (closed): T1 item 5 phase 3: envelopes for the remaining measured rows, cite them and regrade
- **Issue #848** (closed): Remove the superseded grid_driver.py and resume_driver.py dwell drivers and their tests
- **Issue #882** (closed): Share the committed LVS reference assertion across all six test cases
- **Issue #877** (closed): Use group_units for PEX staging so repeated corners fail before request files are written
- **Issue #874** (closed): Reuse the grader version probe during signoff regeneration
- **Issue #872** (closed): Derive PEX launcher pin order from the reference schematic
- **Issue #808** (closed): Recover the original temp_por_top PEX batch receipts for PR #807

### 2026-12-25

- **PR #863**: layout: remove the untied-cell fallback from lvs_reference.py (#839)
- **PR #860**: signoff: refuse --regen unless the grader is the pinned one
- **PR #832**: fix(signoff): list four doc members by path, not digest
- **PR #847**: refactor(sim): remove unused corner batch-set mode and run_single
- **PR #858**: layout: run the PDK's native DRC deck on temp_por_top and account for the unmodeled rules
- **PR #807**: fix(pex): re-run the PEX grid on the committed GDS and guard the pin
- **PR #857**: T1 item 5 phase 2: limit-graded klt sim envelope over the 81-point grid, piloted on por-vth
- **Issue #839** (closed): Remove the untied-cell fallback from layout/lvs_reference.py: every cell has been on its exception list since #532
- **Issue #831** (closed): Remove the off-pin write path from signoff/check.py --regen: all four off-pin tier reports it wrote were re-rendered
- **Issue #818** (closed): Remove the whole-file README and ci.yml digests from the T1 item 9 and 10 inventories: 39 of 62 inventory commits only re-hash prose
- **Issue #842** (closed): Remove batch-set mode for corner requests from klt_batch.run_units: only run_mc.py uses batch sets, and it submits decks
- **Issue #845** (closed): Run the PDK's native DRC deck on temp_por_top and account for the 97 unmodeled rules
- **Issue #551** (closed): Re-run temp_por_top PEX grid: pex.json still cites the pre-#518 GDS revision
- **Issue #388** (closed): T1 item 5 phase 2: klt sim envelope with per-row limits over the 81-point grid, piloted on por-vth

### 2026-12-23

- **PR #843**: docs: trace the early POR_RAW trip to BIAS_OK gating
- **PR #840**: docs: record refusal of the 2.80 V supply monitor in DR-034
- **Issue #841** (closed): Identify why POR_RAW trips above 2.73 V on intermediate falling supply ramps
- **Issue #837** (closed): Decide whether this block takes a 2.80 V supply monitor: spec rows or a recorded refusal

### 2026-12-22

- **PR #805**: Bump Repo Skills 0.29.20 -> 0.29.29
- **PR #828**: fix(sim): add the - git: provenance line to the dwell sweep report
- **Issue #508** (closed): run_dwell_sweep.py's dwell_results.md carries no `- git:` provenance line (the fleet-scale fourth of the deglitch control set)
- **Issue #331** (closed): sim/harness/runner.py: batch (klt sim) execution path so control grids can run off dispatch workers (mechanism question from #321)

### 2026-12-21

- **PR #826**: test(sim): record the packed dwell sweep run on the batch fleet
- **PR #822**: fix: make append-only CI check cover artifact manifests
- **Issue #336** (closed): Run the packed shipped dwell sweep on the batch fleet and record the comparison
- **Issue #816** (closed): Enforce the append-only rule for artifact manifests in CI
- **PR #824**: feat(sim): pack the dwell sweep into bounded jobs, replay per deck
- **PR #823**: docs: document --no-write characterization for broker-less reviewers
- **PR #821**: fix: correct the README LVS net count and police the root README
- **PR #819**: fix(ci): fetch full git history in pdk-checks for selftest reference clones
- **PR #814**: docs: refresh the roadmap to 2026-12-21
- **PR #813**: sim(por-output-chain-deglitch): record the shipped dwell smoke and the full command's capacity refusal
- **PR #811**: feat(sim): pack batch control decks into shared klt sim requests
- **PR #809**: sim(por-output-chain-deglitch): record the dwell sweep's batch-fleet run against the local record
- **Issue #815** (closed): Pack the shipped dwell sweep into bounded fleet jobs and retain evidence for each deck
- **Issue #817** (closed): Give Chipalooza reviewers a working characterization command without broker access
- **Issue #820** (closed): Correct the stale temp_por_top LVS net count in the root README
- **Issue #810** (closed): sim(harness): the batch path of runner.run_decks submits one fleet job per deck; pack decks through klt_batch.run_units

### 2026-12-20

- **PR #803**: fix(layout): restore the brownout slew rung on the extracted netlist
- **PR #802**: sim(por-brownout-slew): attribute the 2.30 mV/us rung shift and re-take the extracted ladder
- **Issue #777** (closed): por-brownout-slew: restore 81/81 at 2.30 mV/µs on DRC-clean post-layout extraction

### 2026-12-16

- **PR #800**: Bump Repo Skills 0.27.4 -> 0.29.20

### 2026-12-14

- **PR #798**: evidence(sim): re-run eight post-layout grids on the compacted netlist
- **PR #762**: layout: compact temp_por_top to 0.575 mm2, lease the whitespace, and record the footprint by contributor
- **Issue #794** (closed): Re-run the post-layout grids on the compacted extraction: committed records name pre-compaction testbench netlists
- **Issue #755** (closed): Compact the layout toward the 0.05 mm2 area budget (measured 1.06 mm2, 21x over)

### 2026-12-11

- **PR #796**: ci: install base klayout-tools without the yield extra
- **Issue #633** (closed): Drop the unused native yield dependency from headless CI

### 2026-12-08

- **PR #793**: evidence(sim): refresh the twelve post-#733 post-layout records and derive their delta companions
- **Issue #791** (closed): Refresh post-layout sim records against the post-#733 bias_core and top-cell extraction

### 2026-12-07

- **PR #790**: refactor(sim): remove the uncalled klt_batch.stage_deck_requests
- **PR #788**: docs: drop hand-copied make-target and experiment counts from README and proposal
- **PR #787**: ci: drop the stale self-check inventory header from ci.yml
- **PR #764**: fix(layout): tie bias_core's two Nwells within 20 um and drop the ceiling
- **Issue #786** (closed): Drop hand-copied make-target and experiment counts from README.md and the Chipalooza proposal; cite the commands that print them
- **Issue #785** (closed): Remove the uncalled klt_batch.stage_deck_requests (deck-list dry-run staging nothing exposes)
- **Issue #784** (closed): ci.yml: drop stale self-check inventory header (duplicates per-step comments)
- **Issue #733** (closed): bias_core: Nwell source/drain points exceed the 20 um tap distance (DF.13_LV, per-point form)
- **Issue #673** (closed): Cite the archived brownout interpretation instead of reprinting its measurements
- **PR #783**: fix(sim): cite the archived brownout mechanism assessment

### 2026-12-05

- **PR #780**: evidence(sim): re-run the two post-layout Monte Carlo campaigns and derive the record companions on the klt 0.8.0 extraction
- **PR #779**: fix(sim): run two-solve decks with meas cards on the batch backend as stepped requests
- **PR #778**: fix(sim): make por-brownout-slew expressible on the batch backend; re-run its 2.30 mV/µs post-layout rung on the committed netlist
- **PR #775**: fix(sim): return [] from run_batch_decks for an empty point list
- **Issue #774** (closed): sim: run_batch_decks raises ValueError on an empty point list under --batch-set
- **Issue #768** (closed): Batch backend cannot express .meas cards in a two-solve deck: temp-core-loop-stability cannot run on the fleet
- **Issue #766** (closed): Batch backend cannot express a conditional in a .control block: por-brownout-slew cannot run on the fleet
- **Issue #761** (closed): Post-layout records and deglitch control experiments predate the committed klt 0.8.0 extraction
- **PR #773**: fix(sim): cite a stored record's manifest in derived records
- **PR #772**: perf(sim): send Monte Carlo samples to the fleet as one deck-list request per binding point
- **PR #771**: fix(sim): run meas-derived testbenches on the batch backend; re-run 17 post-layout benches on the klt 0.8.0 extraction
- **PR #770**: fix: read a stored record's logs through its artifact manifest
- **PR #763**: chore: move the layout klt pin to 0.8.0 and regenerate its evidence
- **PR #760**: fix(signoff): disclose the measured DF.13_LV tap-distance failure
- **PR #759**: fix(layout): make the well-tie guard catch a well mis-tied to VDD
- **PR #758**: docs: re-stamp the 1.059 mm² footprint as 1.06026 mm² in three docs
- **PR #757**: docs: name the topology warning in the bias_okb_inv LVS row
- **PR #615**: layout: draw the missing substrate and well taps DF.13/DF.14 need
- **Issue #769** (closed): Derived records cite corners/<record-id>/ for a source record whose logs live in the artifact store
- **Issue #767** (closed): run_mc.py on the batch backend submits one fleet job per sample (4,500 jobs for the two recorded campaigns)
- **Issue #765** (closed): Derived-record tools still read corners/<record-id>/*.log; every record minted since DR-030 keeps its logs in the artifact store
- **Issue #736** (closed): Three live documents still state the superseded 1.059 mm2 footprint after #532 re-stamped the spec area row to 1.06026 mm2
- **Issue #735** (closed): signoff item 3 grades temp_por_top.gds as DRC clean without disclosing the DF.13_LV failure the repo now measures in it
- **Issue #650** (closed): layout/README.md: por_comparator_bias_okb_inv's LVS row says "0 mismatches" but its lvs.json carries one topology warning
- **Issue #616** (closed): _WELL_TIE_NETS's build-time guard cannot catch a well mis-tied to VDD
- **Issue #532** (closed): temp_core and por_comparator_bias_okb_inv have no substrate or well tap within 20 um of their MOS rows (DF.13_LV / DF.14_LV)
- **Issue #400** (closed): Bump klayout-tools pin 0.6.0, 0.7.0 → 0.8.0

### 2026-12-04

- **PR #754**: docs(sim): drop the byte-for-byte submit equivalence from the emit-request guide
- **Issue #753** (closed): Remove the byte-for-byte equivalence claim from the batch request guide
- **PR #751**: Bump Repo Skills 0.27.3 -> 0.27.4

### 2026-12-02

- **PR #746**: Bump Repo Skills 0.26.1 -> 0.27.3
- **PR #745**: fix(sim): derive the extracted-netlist caveat from layout/postlayout/audit.json
- **Issue #709** (closed): Derive post-layout netlist provenance caveats from layout/postlayout/audit.json instead of 21 hand-copied tb.json notes

### 2026-12-01

- **PR #742**: test(sim): re-run deglitch-asymmetry probe on the corrected NDG shunt
- **Issue #719** (closed): Re-run run_deglitch_asym_probe.py against the corrected NDG shunt: decks, results.md and design/por_output_chain.md still publish 38.58 fF
- **PR #740**: feat(sim): add --use-record to settle a contested rung in the brownout-slew derived records
- **PR #738**: refactor(sim): read MC sample logs back through one montecarlo.load_samples
- **Issue #734** (closed): Consolidate Monte Carlo sample-log loading and derive-hook dispatch onto harness.montecarlo
- **Issue #723** (closed): parse_record() cannot read the #251 re-run rung records, so the derived-record scripts crash on the live records/ directory

### 2026-11-30

- **PR #737**: fix(sim): refuse a rung-record Claim that spells more than one slew rate
- **PR #726**: fix(sim): parse the '<n> mV/us rung' Claim spelling in rung records
- **PR #732**: test(sim): drop PENDING_MIGRATION so the cliutil guard covers run_dwell_sweep.py
- **Issue #727** (closed): Rung-record Claim grammar reads the slew positionally: a second rate on the Claim line would parse silently wrong
- **Issue #706** (closed): Delete the PENDING_MIGRATION exemption for run_dwell_sweep.py from the cliutil guard
- **Issue #731** (closed): Installed .loom/roles/ lacks judge-docs-only-fast-path.md, so Guide's marked docs-only PRs always get a full review
- **PR #729**: refactor: carry StagedRequest through klt --batch-set submission
- **PR #724**: refactor(sim): consolidate the derived-record scripts' ladder and control-formatting helpers
- **PR #722**: feat(sim): run the wrdata trace controls on the klt batch backend
- **PR #700**: refactor: share the batch-aware toolchain preamble across the four --backend entry points
- **PR #697**: fix: validate artifact manifests before append-only installation
- **PR #560**: fix: correct drifted LVS prose counts and police them against committed reports
- **Issue #728** (closed): Reuse StagedRequest throughout batch-set submission
- **Issue #721** (closed): sim harness: trace-based controls (run_deck_trace + wrdata) have no batch backend; klt_batch.translate_deck rejects wrdata
- **Issue #720** (closed): Consolidate remaining por-brownout-slew derived-record and control helpers onto run_band_mechanism and _rung_record
- **Issue #714** (closed): Guide document-maintenance tick reported WORK_PLAN.md absent when it exists, leaving the plan-body snapshot stale
- **Issue #699** (closed): Consolidate duplicated batch toolchain resolution into sim/harness/cliutil.py
- **Issue #696** (closed): Consolidate duplicate DR-030 artifact-manifest validation onto sim/harness/evidence_store.py
- **Issue #510** (closed): LVS net and pin counts quoted in prose drifted from the committed lvs.json reports
- **PR #718**: fix(sim): read the deglitch asymmetry probe's ablation shunts from the extracted netlist
- **Issue #716** (closed): Derive run_deglitch_asym_probe.py's ablation shunt capacitances from layout/postlayout/por_output_chain.spice via postlayout_delta
- **PR #715**: docs(layout): repoint the erc spec commentary references at the NOTES sidecar
- **Issue #711** (closed): layout/README.md still points readers at the erc spec's removed inline _comment block

### 2026-11-29

- **PR #712**: docs(layout): drop superseded klt toolchain notes and fix the erc Reproducing recipe
- **Issue #703** (closed): Remove superseded klt-build toolchain notes from layout/README.md and fix its stale Reproducing recipe
- **PR #710**: docs: drop Magic and Netgen from the layout prerequisites
- **Issue #708** (closed): Drop Magic and Netgen from the layout installation prerequisites

### 2026-11-28

- **PR #705**: refactor: replace inline cliutil/runner duplicates in control scripts
- **Issue #704** (closed): Consolidate remaining control-script manifest loads, job defaults, and directory setup onto cliutil and runner

### 2026-11-26

- **PR #693**: refactor: share the MiM escape-island descent across top-plate routes
- **Issue #691** (closed): Share the MiM top-plate escape island between both routing functions
- **PR #689**: refactor: share VSS substrate tap geometry across three cells
- **Issue #688** (closed): Draw the VSS substrate tap once for the three guard-ring cells
- **PR #681**: refactor(layout): share the PMOS-row Nwell and VDD tie drawing across cells
- **Issue #678** (closed): Share the PMOS row Nwell and VDD tie drawing code across three layout cells
- **PR #684**: sim: share the por-brownout-slew controls' dip-window helpers
- **Issue #682** (closed): Consolidate duplicated dip-window, margin, and verdict helpers across por-brownout-slew controls
- **PR #683**: fix(sim): derive the ok_bo_dip decay summary from its own samples
- **Issue #679** (closed): Remove hardcoded conclusions from the BIAS_OK decay report
- **PR #680**: docs: correct output-chain negative-control counts and LVS warning paragraph
- **Issue #677** (closed): Correct the output-chain negative-control counts and MiM warning explanation in layout/README.md
- **PR #674**: docs: describe empty device classes in two POR LVS results
- **Issue #672** (closed): Correct the LVS topology warning descriptions for por_comparator and por_output_chain

### 2026-11-24

- **PR #670**: refactor: collect POR control waveforms through one fresh-trace runner helper
- **Issue #669** (closed): Consolidate waveform collection so failed POR controls cannot reuse stale traces

### 2026-11-23

- **PR #666**: refactor: write POR edge-check results to its own file
- **Issue #470** (closed): Give run_por_edge_check.py its own results file: remove the §7 splice into net_attribution_results.md
- **PR #664**: refactor(sim): consolidate trace interpolation and crossing helpers into runner
- **Issue #663** (closed): Consolidate duplicated trace-interpolation and crossing helpers into sim/harness/runner.py
- **PR #659**: fix: drop key=value tokens from assembly X cards in instance_renames()
- **Issue #657** (closed): assembly_renames() tokenizes assembly X cards verbatim, unlike instance_lines() and subckt_ports()
- **PR #660**: fix: reject two legacy card shapes in the post-layout netlist reader
- **Issue #474** (closed): Remove tolerated pre-pin card shapes from layout/postlayout.py's extracted-netlist reader
- **PR #656**: fix: strip key=value defaults from .subckt ports in lvs_reference
- **Issue #655** (closed): subckt_ports() counts key=value tokens as ports while instance_lines() strips them
- **PR #654**: refactor: route design/netlist.py's instance_lines() through lvs_reference subckt_body
- **Issue #652** (closed): Reuse lvs_reference.subckt_body in design/netlist.py's instance_lines()
- **PR #649**: ci: re-run layout/tests after the klt grader install so klayout-gated tests execute
- **Issue #645** (closed): ci: the klayout-gated layout unit tests silently skip, so 20 of 235 never run anywhere
- **PR #653**: sim: extract shared temp_trim_terms helper, dedupe 25 C trim model
- **Issue #648** (closed): Consolidate the duplicated 25 C gain-trim model onto harness.montecarlo

### 2026-11-22

- **PR #647**: fix(pex): read .subckt pins and LVS nets through layout's shared helpers
- **Issue #643** (closed): Reuse layout's shared SPICE and LVS helpers in sim/pex/measure.py
- **PR #642**: docs: sync LVS mismatch prose with the committed reports
- **Issue #640** (closed): LVS evidence prose: mismatch_count claims drift unpoliced in signoff item 4 and the proof-cell row
- **PR #641**: gitignore: ignore .loom/account-ranking.* daemon runtime state
- **Issue #639** (closed): gitignore gap: .loom/account-ranking.codex runtime artifact trips check-main-clean.sh
- **PR #638**: docs: sync drifted LVS evidence prose with committed reports
- **Issue #637** (closed): LVS evidence prose: engine version and warning counts drift unpoliced beside the counts #510 fixed

### 2026-11-19

- **PR #632**: refactor: consolidate the MC log-stem inverse into montecarlo.parse_sample_id
- **Issue #630** (closed): Consolidate the MC log-stem inverse parser into the harness (two hand-rolled copies)
- **PR #628**: refactor: read the sense divider's resistor cards through the shared golden reader
- **Issue #627** (closed): Remove the comparator divider’s duplicate SPICE resistor parser

### 2026-11-18

- **PR #623**: build: run signoff/check.py in make check to catch evidence rot locally
- **Issue #611** (closed): make check does not run signoff/check.py, so evidence rot is only ever caught in CI
- **PR #621**: fix: keep refusal reason in --batch-set submit failures
- **Issue #620** (closed): sim harness: klt --batch-set refusals still head-truncate stderr, hiding klt's reason
- **PR #601**: fix(sim): resolve the PDK install klt reads; fail unmeasured smoke runs loudly
- **Issue #555** (closed): sim/selftest.sh PVT smoke fails on PDK-equipped hosts: grid spread checks read n/a

### 2026-11-17

- **Issue #617** (closed): DRC-clean claim is graded at the unreleased 0.6.0 deck; the released 0.8.0 deck reports 16753 violations on temp_por_top bytes (OFFGRID/SB/GR families it never evaluated)
- **PR #613**: docs: name ciel first in sim/harness README prerequisites
- **Issue #612** (closed): sim/harness/README.md still recommends volare as the install route after DR-032 made ciel primary
- **PR #610**: ci: pin the gf180mcu PDK to open_pdks f6eeac7d via ciel (DR-032)
- **Issue #602** (closed): Decide which open_pdks revision is authoritative for sim/ evidence (README/CI pin c6d73a35 vs the fleet's f6eeac7d)
- **PR #608**: layout: draw _r_segment()'s widened SAB from SAB_OVERHANG_UM, not a duplicate
- **PR #606**: fix: catch TypeError from wrong-shape toolchain.json in signoff readers
- **PR #605**: fix: derive the prose-count item total from tier-report.json instead of a hand-typed constant
- **PR #604**: feat: guard every committed GDS vertex against the manufacturing grid
- **PR #585**: fix: single-source the missing-klt install hint from signoff/toolchain.json
- **PR #552**: fix(layout): clear sab.space.1 in temp_core's resistor bank (SAB overhang 0.4 -> 0.25 um)
- **PR #599**: fix(sim): name the por-vth card-identity pair instead of globbing control/
- **PR #598**: harness: compose the MC deck tail through deck_control_block
- **PR #596**: refactor(sim): move the control-script deck tail into runner helpers
- **PR #595**: refactor: fold por_comparator and _top_guard_ring onto _draw_guard_ring
- **PR #592**: ci: gate the postlayout and GDS-staleness checks in the headless checks job
- **Issue #607** (closed): layout: _r_segment() duplicates SAB_OVERHANG_UM/SAB_SPACE_MIN_UM instead of reusing them
- **Issue #603** (closed): Catch TypeError from wrong-shape toolchain.json in signoff/check.py readers
- **Issue #582** (closed): signoff/check.py's 'klt is not on PATH' hint hardcodes the pin that toolchain.json already carries in klt.install
- **Issue #565** (closed): Remove hand-typed T1_ITEM_COUNT from signoff/check.py: read it from tier-report.json
- **Issue #553** (closed): Guard the manufacturing-grid invariant end-to-end: assert every committed GDS vertex is on-grid
- **Issue #518** (closed): temp_core resistor tile: neighbouring SAB markers 0.2 um apart where SB.2 requires 0.42 um
- **Issue #597** (closed): sim/harness/montecarlo.py still spells the deck control block inline, and the #587 guard cannot see it
- **Issue #587** (closed): Consolidate the duplicated deck tail in sim/*/control scripts into runner helpers
- **Issue #573** (closed): ci: the GDS staleness chain is gated only at its last link — neither postlayout.py --check nor build_cells.py --check runs in CI
- **Issue #569** (closed): Remove the inline guard-ring copy in por_comparator: reuse _draw_guard_ring
- **Issue #550** (closed): test_por_vth_control_fragment_sync asserts card-identity over a directory glob, which sim/README.md:291 permits to be false

### 2026-11-16

- **PR #593**: Harden SAB geometry: SB.2 budget assert, MFG_GRID_UM snap, marker-containment test
- **PR #591**: docs: name the extraction generation behind run_glitch_width_sweep.py's 2.54 V figure
- **PR #589**: fix(signoff): move test_check __main__ guard to end of file
- **PR #588**: docs(signoff): attribute `blocking_item` to `klt signoff --fleet`, not tier-report.json
- **Issue #568** (closed): SAB-overhang invariant from #517 is thinner than its own comments claim: no SB.2 assert in _resistor_string(), a duplicated grid literal, and no unit test
- **Issue #563** (closed): run_glitch_width_sweep.py's docstring cites a pre-star record figure without naming the generation
- **Issue #527** (closed): signoff/tests/test_check.py: ProseCountTest sits after the __main__ guard, so direct execution reports OK on 39 of 57 tests
- **Issue #528** (closed): signoff/README.md cites a tier-report.json 'blocking_item' field that does not exist, next to a hand-written 'first unmet item is now 5'
- **PR #586**: test: discover control scripts by glob in the argv-contract guard
- **PR #584**: signoff: re-stamp tier-report build provenance with pinned klt 0.9.1
- **PR #583**: refactor: draw the por_comparator Metal2 divider trunk via _cap_wire
- **PR #580**: feat: let signoff/check.py grade with a selectable or pinned klt
- **Issue #546** (closed): Control-script argv contract is pinned by hand-maintained lists, so script #21 is uncovered by construction
- **Issue #581** (closed): signoff/tier-report.json's committed build.* provenance is an unreleased dev build, not the toolchain.json pin
- **Issue #558** (closed): A third straight-Metal2-wire site still re-derives _cap_wire inline: the divider trunk in build_cells.py
- **Issue #543** (closed): signoff: the grader-pin warning reads as a blocker, so drift-only failures get deferred to CI
- **PR #578**: refactor: single-source declared-net set for reference-netlist guards
- **Issue #538** (closed): lvs_reference: the declared-net-set derivation is now spelled out twice, and the guard's message omits bjt_well
- **PR #536**: Consolidate the two CLIs' byte-identical argparse flags into cliutil
- **PR #575**: docs: correct GoldenNetlistTests docstring to the measured drift behavior
- **PR #562**: layout: add interior Nwell tap stripes to temp_core's PNP array
- **Issue #521** (closed): Move run_mc.py's four byte-identical argparse flags into cliutil, and stop hardcoding the timeout default
- **Issue #570** (closed): Correct GoldenNetlistTests' docstring: the pre-refactor CELL drift was caught, just by the wrong assertions
- **Issue #519** (closed): temp_core PNP array: centre emitter 30 um from the Nwell tap ring where DF.13_LV allows 20 um
- **PR #561**: fix: run the deglitch controls on the star extraction — CDG regex, citations, design-doc reconciliation
- **PR #571**: test: require the emitted - git: literal in the provenance wiring detector
- **PR #564**: refactor(layout-tests): one golden-netlist accessor and one MiM-cap mixin instead of per-class copies
- **Issue #533** (closed): Regenerate the three deglitch control files against the star extraction: one script is broken, two files' numbers (and one verdict) moved
- **Issue #537** (closed): test_control_git_provenance.py checks that git_describe is wired, not that a `- git:` line reaches the provenance block
- **Issue #500** (closed): Dedupe the golden-netlist read and the MiM-cap test block in layout/tests/test_lvs_reference.py
- **PR #535**: layout: grow resistor SAB markers past Poly2 so SB.10 has no coincident edge
- **PR #559**: docs: correct the via comments' false "no deck rule" claim to the deck's real via rules
- **PR #567**: docs: refresh roadmap Now section to the 2026-11-16 anchor
- **PR #566**: refactor(layout): draw all Via1 landing pads through _cap_via/_cap_pad
- **PR #554**: refactor: drop four dead arguments from control deck composers and job tuples
- **PR #498**: feat(signoff): forbid hand-written T1 verdict counts in prose
- **PR #556**: feat(layout): draw the missing Nplus/Pplus implants on every COMP site
- **PR #539**: refactor(sim): drop dead report.py imports from mc_report and correct its reuse docstring
- **PR #541**: refactor(layout): delegate _m2_h/_m2_v to _cap_wire, the one fixed-width-wire primitive
- **Issue #517** (closed): Poly resistors draw SAB coincident with Poly2: zero extension where SB.10 requires 0.22 um
- **Issue #531** (closed): Via3/Via4 are drawn at VIA_SIDE_UM, a constant whose own comment cites only DRM V1.1/V2.1
- **Issue #548** (closed): docs/ROADMAP.md: refresh the Now section — item 3 is already complete, and the sub-cell count disagrees with itself
- **Issue #505** (closed): Three independent implementations of one Via1-with-landing-pads primitive in layout/build_cells.py
- **Issue #495** (closed): README and signoff/README.md say 9 of 11 T1 items met; the committed tier report says 8
- **Issue #502** (closed): Remove four dead arguments threaded into control-script deck composers and job tuples
- **Issue #491** (closed): README's T1 verdict count drifts from signoff/tier-report.json, and the docs-PR path cannot carry the fix
- **Issue #516** (closed): MOS source/drain and guard-ring COMP are drawn with no Nplus/Pplus implant (DF.12, all six cells)
- **Issue #525** (closed): Remove three dead report.py imports from sim/harness/mc_report.py, and the docstring claim they fossilise
- **Issue #506** (closed): _m2_h/_m2_v re-derive _cap_wire's straight-wire branches — the wire counterpart to #505's via drift

### 2026-11-15

- **PR #544**: control scripts: drop arguments their workers never read
- **Issue #522** (closed): Remove the dead name and log_dir/deck_dir arguments three control scripts thread into their workers
- **PR #549**: test(sim): assert por-vth control fragments stay card-identical; drop two dead .params
- **PR #547**: test: assert temp_core's drawn track nets equal its manifest ports
- **PR #542**: layout: snap generator coordinates to the 0.005 um manufacturing grid (31,928 *.ongrid.1 violations)
- **PR #540**: fix(sim): reject unrecognized argv in every control entry point before its sweep
- **PR #534**: feat(sim): record the commit behind deglitch control results via a - git: provenance line
- **PR #524**: refactor: derive the DRM via square once in _via_square
- **PR #504**: feat: build klt sim requests with per-row spec limits, without submitting
- **PR #494**: docs: roadmap as of 2026-11-13
- **PR #529**: refactor(lvs_reference): one declared-net guard, now covering cap plates too
- **PR #526**: refactor(layout): inline cell_failed() and drop three dead branches in run_checks.sh
- **PR #520**: docs: classify every DRC rule the committed cells violate under klt 0.8.0
- **PR #501**: refactor(sim): give three duplicated control helpers one definition per directory
- **Issue #515** (closed): Snap generator-derived coordinates to the 0.005 um manufacturing grid (31,928 *.ongrid.1 violations)
- **Issue #512** (closed): Control scripts ignore unrecognized argv and run the full local sweep (overwriting committed evidence)
- **Issue #511** (closed): Remove _TopRoutes.via1/via2's inline via-square arithmetic: the only via drawer that bypasses CellBuilder.via
- **Issue #509** (closed): Remove ramp_rate_probe.spice's two dead .params, and assert the por-vth control fragments' cards agree
- **Issue #507** (closed): run_deglitch_asym_probe.py's results.md carries no `- git:` provenance line, unlike its five peers
- **Issue #499** (closed): Assert temp_core's drawn track list equals its manifest ports — the one leaf cell missing the sibling guard
- **Issue #496** (closed): sim harness: build a klt sim request with per-row spec limits for one experiment (dry-run half of #388)
- **Issue #523** (closed): Collapse four leftovers in layout/run_checks.sh from the cell-freeze removal and --regen-all
- **Issue #514** (closed): Collapse lvs_reference.py's three copies of the undeclared-net guard into one helper — and give the MiM cap builder the call site #269 never wrote
- **Issue #497** (closed): Classify the DRC violations the committed cells show under klt 0.8.0 and later (unblocks #400)
- **Issue #493** (closed): Three control-script helpers are duplicated within one experiment directory; consolidate per the _rung_record.py precedent

### 2026-11-14

- **PR #503**: refactor: delete five unread constants from four control scripts and selftest.sh
- **Issue #492** (closed): Remove four unread constants the #487 sweep missed (one is a stale copy of DR-019's bound)

### 2026-11-13

- **PR #489**: refactor(sim): drop selftest.sh --quick, whose single point always fails the grid checks
- **PR #488**: refactor(sim): drop five unread constants from three sim control scripts
- **Issue #485** (closed): Remove sim/selftest.sh --quick: the single-point mode always fails the harness's own min_spread_pct checks
- **Issue #487** (closed): Remove five unread constants from three sim control scripts (the decks hardcode the same literals)
- **PR #484**: refactor(sim): drop the unreachable commit-the-bytes write path from the harness
- **PR #483**: docs: describe the drawn divider in the SNS/SNSB track comment
- **Issue #481** (closed): Remove the unreachable pre-DR-030 commit-the-bytes write path from the sim harness (stage=False, reserve=True)
- **Issue #480** (closed): Stale comment in layout/build_cells.py still calls the sense divider undrawn
- **PR #479**: refactor: drop unused RESERVED layer, add_cell and RESISTOR_MODEL
- **PR #478**: test(layout): drop the retired #97 drift fallback from the temp_por_top assembly check
- **Issue #477** (closed): Remove retired reservation-layer and sibling-top-cell leftovers from layout/build_cells.py (RESERVED, add_cell) and dead RESISTOR_MODEL
- **Issue #465** (closed): Remove the retired #97 drift fallback from TempPorTopAssemblyTest.test_reference_matches_the_committed_file
- **PR #473**: feat(sim): refuse a batch result whose runner read a different PDK build
- **PR #472**: fix(sim): pass --wait-for-capacity on the single-request batch submit path
- **PR #471**: fix(pex): refuse a swept supply axis under either klt request key
- **PR #466**: fix(sim): sweep the lifted vdd_val on klt's parameter axis, not its supply axis
- **PR #463**: refactor(sim): add runner.run_decks and call it from the seven control-script pools
- **PR #461**: docs: name the ratification keys as the Publication rule's one exception
- **Issue #475** (closed): Batch backend: the inlined design.ngspice is not covered by the runner-PDK gate or the evidence record
- **Issue #469** (closed): sim/pex/build_requests.py: the 'unexpected supply axis' guard still reads corners.supply_v, which the harness no longer emits
- **Issue #468** (closed): sim evidence: batch results record the submitting host's PDK, not the build the fleet runner actually simulated
- **Issue #467** (closed): sim harness: the single-request batch path never passes --wait-for-capacity, so a full fleet fails the run outright
- **Issue #464** (closed): sim harness batch backend: klt refuses the lifted vdd_val supply axis, and requests do not pin the PDK root the harness resolved
- **Issue #462** (closed): Dedupe the seven copies of the control scripts' thread-pool run_deck loop into runner.run_decks
- **Issue #435** (closed): Scrub or remove ratification/market-key before public visibility flip
- **PR #454**: docs(spec): DR-031 chopped temp_core amplifier, gain-term fix, trim re-balance
- **Issue #451** (closed): temp_core: decision record superseding DR-005's no-chopping rejection (#415 step 1/3)

### 2026-11-12

- **PR #449**: Bump Repo Skills 0.25.10 -> 0.26.1

### 2026-11-10

- **PR #445**: refactor(sim): route Monte Carlo samples through run_point via compose=
- **Issue #443** (closed): Remove run_mc_point: near-verbatim duplicate of runner.run_point

### 2026-11-07

- **PR #441**: sim: submit Monte Carlo samples via one klt --batch-set; run multi-solve decks
- **Issue #440** (closed): sim: submit Monte Carlo samples via klt --batch-set and let the two-solve temp deck run on the batch backend
- **PR #436**: Bump Repo Skills 0.25.1 -> 0.25.10

### 2026-11-06

- **PR #432**: refactor(sim): share one local grid loop, drop single-call batch wrappers
- **PR #430**: ci(sim): fail PRs that edit, delete or move existing sim evidence
- **Issue #431** (closed): Simplify sim harness: share the local grid loop and drop the one-line batch wrappers
- **Issue #353** (closed): CI: mechanically enforce the append-only rule for sim/ evidence records
- **PR #428**: refactor(sim): share one record renderer and writer between PVT and Monte Carlo
- **PR #426**: refactor(sim): share one batch-grid runner between PVT and Monte Carlo
- **Issue #427** (closed): Dedupe render_record/render_mc_record and write_record/write_mc_record in sim harness
- **Issue #424** (closed): Dedupe run_mc_grid_batch onto run_grid_batch (~85-line copy)
- **PR #423**: feat(sim): define seeded known-bad variants of the two yield campaigns
- **PR #421**: feat(sim): add klt sim batch backend to run_mc.py
- **PR #419**: layout: remove one-point postlayout smoke script, re-point citations to grid records
- **PR #418**: feat(signoff): klt yield reports for the [3σ] rows (T1 item 6)
- **Issue #420** (closed): sim/run_mc.py: add a klt sim batch backend for large Monte Carlo campaigns
- **Issue #409** (closed): Remove layout/postlayout_smoke.py and SMOKE.md: superseded by full-PVT post-layout re-runs
- **Issue #384** (closed): T1 item 6 (Monte Carlo): klt yield reports for temp-accuracy-mc and por-threshold-mc
- **PR #413**: refactor(layout): remove the unused cell-freeze mechanism
- **Issue #411** (closed): Remove the unused cell-freeze mechanism (FROZEN_CELLS is empty; its tests skip)

### 2026-11-01

- **PR #408**: Bump Repo Skills 0.24.7 -> 0.25.1

