# Fleet receipts for the `temp_por_top` PEX grid

Receipts for the 78 `klt sim` requests (39 per leg) behind [`pex.json`](pex.json).
Every row is read from the `report.json` that `sim/pex/measure.py` stored for
that staged request during the driver run that produced `pex.json`. Start
times come from each job's `status.json` in the fleet job store.

**Measured revision.** `1f91a7b539a4d275aa5aa3ae8a7f0e7a059aa0d1` (`main`),
`layout/cells/temp_por_top.gds` SHA-256 `029d3c25486b9c50f76b83d09d67cb12d212376e4f182a416fbd78fd87af76b2`. The report's
`provenance.input.content_hash` and the item 7 manifest pin both carry that
digest with the `sha256:` prefix. Reference netlist `design/netlist/temp_por_top.spice`
SHA-256 `ae7021b9e44f38c5b0d14cfc73e0e2eaec23ae2f0498bfcbe09849b40f67526e`; extraction netlist SHA-256 `c7ea664d3d58d8bc8401936ea24f8b7240392f9b39c712b5843f6a28b51dadf5`
(239 devices, 136 nets). The previous report, taken before the PNP redraw, had
extraction netlist `ede9094f…`.

**Tools.** Extractor klt `0.8.0`, KLayout `0.30.14`,
gf180mcuD `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (--pdk-root flag), deck
`gf180mcu` (metal_top=9K, mim_cap=cap_mim_2f0_m4m5_noshield, poly_res=3k, deck hash `sha256:0eb6df1bafc5106ec50bd58479dbd7cda36bb685f1ef18cd3a2244a6e7e48666`). Simulation client klt 0.10.0 for every request. Runner klt 0.10.0 on 32 jobs (image ami-001472b34c8e75632) and 0.10.9 on 46 (image ami-00f5f0a43cd344b55): the fleet image changed on 2026-12-29. `runner_compatibility` is `match` on every job, the runner model library SHA-256 is `f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24` on every job, and the worker PDK is open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7 (`pdk_stamp_comparison` match). ngspice-47 on c6i.4xlarge, c7i.4xlarge, m6i.4xlarge spot.

**Result.** All 39 schematic and 39 extracted requests have a job, covering 351 of 351 corners on each leg. Delta rows: 13887 pass, 0 fail, 72 error (13959 total). The previous report (GDS `7e5ca12d…`) had 13,887 / 0 / 72: no row changed status, and the 72 errored rows are the same rows, all `por-brownout` at the same 8 corners, with a schematic error and an extracted pass. The schematic value is identical in every row. The extracted value differs in 7,510 rows, because the PNP redraw changed the extraction. The moves are small: at most 1 µV on `vpor_rise_v` and `vpor_fall_v`, 0.001 mV on `v_hys_mv` and 0.0016 °C on `terr_untrim_c`. One `t_reassert_us` row moved by more (`fs`, 2.97 V, −40 °C): 62.70 µs before and 52.33 µs now, against 61.09 µs on the schematic. Fleet state per job: done (75), failed (3); runner exit codes 0, 4 (4 = a corner reported a no-value `.meas`, the known `por-brownout` rows); job wall time 17–171 s once launched.

**Where the jobs come from.** 75 of the 78 jobs were not launched for this
commit. They were launched on 2026-12-29 (47) and 2026-12-30 (28) by earlier
runs of this driver, among them issue #861's grid on GDS `685d1341…` (the PNP
redraw before it was combined with the #864 resistor redraw), which was
never collected into a report. They are used here because they simulated
exactly what this commit would submit. A fleet job consists of
three uploaded files, the request, the testbench body and the DUT netlist; the
GDS is not one of them. `klt pex 0.8.0` extracts main's GDS `029d3c25…` to the
same netlist as `685d1341…` (`c7ea664d…`, byte-identical), so the patched
extracted DUT is the same file (SHA-256 `61d2829db05371f58c8744cbd7d69ee3ef8d36fff732478afc083fb37c526447`).
The schematic DUT has not changed, and `build_requests.py` regenerates
`pex-requests/` byte-identical to the committed files.

How each job was matched and checked:

1. A read-only scan of the fleet job store compared every job's uploaded
   `netlist.cir`, `dut.spice` and `request.json` with the staged files. The
   netlist and DUT match byte for byte. The request matches in every field
   except the three the client rewrites on upload (`netlist`, `backend`,
   `options.waveforms`), and the three jobs launched for this commit differ
   from the staged request in the same three fields and no other.
2. For each request the newest matching job was collected with
   `klt sim --attach`, which launches nothing, re-stages the request and
   refuses a runner netlist digest that differs from it. In every report the
   worker's own digests (`environment.remote.runner_netlist_closure`,
   `netlist_closure_verified_by: worker`) equal the SHA-256 of the staged body
   and of that leg's DUT.
3. Three extracted requests had no completed job (`por-ramp-rate` at `T125C`).
   They were launched on 2027-01-01 from the measured commit with
   `klt sim --submit-only --wait-for-capacity 600`: `klt-sim-56d46fda0945`,
   `klt-sim-c1cca3d586f6` and `klt-sim-bc4f29cd9828`.

`bash sim/pex/run_pex.sh` then ran unchanged at the measured commit. A scratch
`uvx` shim, first on `PATH`, added `--attach <job id>` to the driver's
`klt sim` call for each request and dropped `--wait-for-capacity`, which
`--attach` refuses. The driver applied the checks it applies to a job it
launches itself: fleet identity, `runner_compatibility`, the model-library
digest, the corner set and the measurement names. Its report cache could not
serve these reports, because a cache hit needs runner and client klt to be
equal and 46 jobs ran on runner 0.10.9 with the 0.10.0 client. No request
was run on local ngspice, and no threshold, bench or request was changed.

Not in the table: `klt-sim-28b14bb599ff`, a one-request probe of the fleet
runner version on 2027-01-01 (runner klt 0.10.9). An attempt the same day to
launch all 78 requests afresh was stopped after 30 minutes without an
admission, the fleet being at capacity. None of those uploads started an
instance.

## Receipt table

| Leg | Bench | Request | Job ID (corners) | Started (UTC) | Runner / client | State (exit) |
|---|---|---|---|---|---|---|
| schematic | `por-vth` | `T-40C_V2.97` | `klt-sim-e72953529424` (9) | 2026-12-30 14:08 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T-40C_V3.30` | `klt-sim-87448462a272` (9) | 2026-12-30 13:50 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T-40C_V3.63` | `klt-sim-fd186d5e0814` (9) | 2026-12-29 12:11 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T27C_V2.97` | `klt-sim-332a1a81d2fd` (9) | 2026-12-30 15:20 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T27C_V3.30` | `klt-sim-aa8379937b89` (9) | 2026-12-29 12:40 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T27C_V3.63` | `klt-sim-393237d6000b` (9) | 2026-12-29 12:41 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T125C_V2.97` | `klt-sim-4d19c582fa4f` (9) | 2026-12-29 12:51 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T125C_V3.30` | `klt-sim-ed6c6d7be776` (9) | 2026-12-29 12:09 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T125C_V3.63` | `klt-sim-89582cf960d2` (9) | 2026-12-30 15:20 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T-40C_V2.97` | `klt-sim-e487160a3400` (9) | 2026-12-30 13:45 | 0.10.9 / 0.10.0 | failed (4) |
| schematic | `por-brownout` | `T-40C_V3.30` | `klt-sim-a45c9b4e0c3b` (9) | 2026-12-30 13:50 | 0.10.9 / 0.10.0 | failed (4) |
| schematic | `por-brownout` | `T-40C_V3.63` | `klt-sim-982920acecab` (9) | 2026-12-29 12:59 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T27C_V2.97` | `klt-sim-416f33588e7a` (9) | 2026-12-29 13:08 | 0.10.0 / 0.10.0 | failed (4) |
| schematic | `por-brownout` | `T27C_V3.30` | `klt-sim-16501d30b7bf` (9) | 2026-12-29 09:42 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T27C_V3.63` | `klt-sim-ef34a1b04115` (9) | 2026-12-29 09:27 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T125C_V2.97` | `klt-sim-0841600bb081` (9) | 2026-12-29 09:32 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T125C_V3.30` | `klt-sim-a5981cfcefd6` (9) | 2026-12-30 15:22 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T125C_V3.63` | `klt-sim-be7d91be0922` (9) | 2026-12-29 10:01 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T-40C_V2.97` | `klt-sim-d688ff49767d` (9) | 2026-12-30 13:45 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T-40C_V3.30` | `klt-sim-40668b2e23fb` (9) | 2026-12-30 13:51 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T-40C_V3.63` | `klt-sim-f70c0d33da44` (9) | 2026-12-29 09:45 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T27C_V2.97` | `klt-sim-75fd3a40a3b2` (9) | 2026-12-29 10:07 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T27C_V3.30` | `klt-sim-97e32f801323` (9) | 2026-12-29 13:14 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T27C_V3.63` | `klt-sim-71c6b822c47c` (9) | 2026-12-30 07:30 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T125C_V2.97` | `klt-sim-57e484fed1c2` (9) | 2026-12-30 15:20 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T125C_V3.30` | `klt-sim-0ca5038f7095` (9) | 2026-12-29 13:08 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T125C_V3.63` | `klt-sim-6e13acb42580` (9) | 2026-12-29 13:05 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T-40C_V2.97` | `klt-sim-8efa153fd6f8` (9) | 2026-12-30 14:00 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T-40C_V3.30` | `klt-sim-8ab05ea821a9` (9) | 2026-12-30 13:50 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T-40C_V3.63` | `klt-sim-f2770aaaf8b7` (9) | 2026-12-30 07:29 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T25C_V2.97` | `klt-sim-233fe1d64ed0` (9) | 2026-12-30 07:29 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T25C_V3.30` | `klt-sim-13612a869bb6` (9) | 2026-12-30 07:29 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T25C_V3.63` | `klt-sim-aaa5559ec705` (9) | 2026-12-30 07:30 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T27C_V2.97` | `klt-sim-944feb076601` (9) | 2026-12-30 05:25 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T27C_V3.30` | `klt-sim-f43ea554ba30` (9) | 2026-12-30 05:20 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T27C_V3.63` | `klt-sim-6bffe1163ab7` (9) | 2026-12-30 04:40 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T125C_V2.97` | `klt-sim-dce3c8568f8a` (9) | 2026-12-29 13:59 | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T125C_V3.30` | `klt-sim-fe076cffe42f` (9) | 2026-12-30 15:22 | 0.10.9 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T125C_V3.63` | `klt-sim-dc027e497dea` (9) | 2026-12-30 07:29 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T-40C_V2.97` | `klt-sim-ec463f330c59` (9) | 2026-12-30 05:39 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T-40C_V3.30` | `klt-sim-380db1b88064` (9) | 2026-12-30 05:40 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T-40C_V3.63` | `klt-sim-7fbb0fedb4c8` (9) | 2026-12-30 05:34 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T27C_V2.97` | `klt-sim-52d083d12679` (9) | 2026-12-29 18:42 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T27C_V3.30` | `klt-sim-35b472884ce3` (9) | 2026-12-29 18:43 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T27C_V3.63` | `klt-sim-86c7318ebbf7` (9) | 2026-12-29 18:35 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T125C_V2.97` | `klt-sim-e631c03f8f0d` (9) | 2026-12-29 16:10 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T125C_V3.30` | `klt-sim-4580f02752f3` (9) | 2026-12-29 16:10 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T125C_V3.63` | `klt-sim-763aac5d0cdf` (9) | 2026-12-30 05:34 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T-40C_V2.97` | `klt-sim-48bbc4bd51f5` (9) | 2026-12-29 19:47 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T-40C_V3.30` | `klt-sim-61fd80308002` (9) | 2026-12-29 15:23 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T-40C_V3.63` | `klt-sim-ed9b634cea2c` (9) | 2026-12-29 14:51 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T27C_V2.97` | `klt-sim-49e933f8b9de` (9) | 2026-12-29 15:25 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T27C_V3.30` | `klt-sim-2c437f74d304` (9) | 2026-12-29 15:15 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T27C_V3.63` | `klt-sim-148ed2c09e12` (9) | 2026-12-29 15:42 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T125C_V2.97` | `klt-sim-978c2c3fae43` (9) | 2026-12-30 07:39 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T125C_V3.30` | `klt-sim-69958095b3b8` (9) | 2026-12-29 14:44 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T125C_V3.63` | `klt-sim-75cb44ce5ee2` (9) | 2026-12-30 07:39 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T-40C_V2.97` | `klt-sim-c95dbebf018d` (9) | 2026-12-29 19:03 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T-40C_V3.30` | `klt-sim-bf78bfd5a42d` (9) | 2026-12-29 19:48 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T-40C_V3.63` | `klt-sim-e9b1d21a853f` (9) | 2026-12-29 15:48 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T27C_V2.97` | `klt-sim-952b5aeec124` (9) | 2026-12-29 19:17 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T27C_V3.30` | `klt-sim-7a7e2ec298da` (9) | 2026-12-29 12:52 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T27C_V3.63` | `klt-sim-63e78b58aaca` (9) | 2026-12-29 12:54 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T125C_V2.97` | `klt-sim-56d46fda0945` (9) | 2027-01-01 05:17 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T125C_V3.30` | `klt-sim-c1cca3d586f6` (9) | 2027-01-01 05:25 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T125C_V3.63` | `klt-sim-bc4f29cd9828` (9) | 2027-01-01 05:17 | 0.10.9 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T-40C_V2.97` | `klt-sim-51f04449ec20` (9) | 2026-12-29 12:53 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T-40C_V3.30` | `klt-sim-c30c39e42fc3` (9) | 2026-12-29 12:56 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T-40C_V3.63` | `klt-sim-c3044949e11e` (9) | 2026-12-29 12:21 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T25C_V2.97` | `klt-sim-4ef792b09586` (9) | 2026-12-29 12:54 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T25C_V3.30` | `klt-sim-5c9761d97033` (9) | 2026-12-29 12:01 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T25C_V3.63` | `klt-sim-f5a7b5296c5a` (9) | 2026-12-29 12:01 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T27C_V2.97` | `klt-sim-3a0934ef3135` (9) | 2026-12-29 11:56 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T27C_V3.30` | `klt-sim-5a31f918048c` (9) | 2026-12-29 12:01 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T27C_V3.63` | `klt-sim-df6d3e82e446` (9) | 2026-12-29 12:22 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T125C_V2.97` | `klt-sim-b95fef0d6919` (9) | 2026-12-29 12:22 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T125C_V3.30` | `klt-sim-5c5f885f9f6e` (9) | 2026-12-29 12:20 | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T125C_V3.63` | `klt-sim-617f96342bb8` (9) | 2026-12-29 12:23 | 0.10.0 / 0.10.0 | done (0) |

**Same for every job listed:** client klt 0.10.0, `runner_compatibility` match, runner model library SHA-256 `f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24`.
