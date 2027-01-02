# Fleet receipts for the `temp_por_top` PEX grid

Receipts for the 78 `klt sim` requests (39 per leg) behind [`pex.json`](pex.json).
Every row is read from the `report.json` that `sim/pex/measure.py` stored for
that staged request during the driver run that produced `pex.json`. Start
times come from each job's `status.json` in the fleet job store.

**Measured revision.** `8fc8c678a4da1ad786825ead0d04a5f8959473a6` (`feature/issue-852`, PR #865, which
contains `main` at `08538a1b`),
`layout/cells/temp_por_top.gds` SHA-256 `91f1e968e490434b78189ecace62f3a486c05105adf7b562ecc9c602b73165c9`. The report's
`provenance.input.content_hash` and the item 7 manifest pin both carry that
digest with the `sha256:` prefix. Reference netlist `design/netlist/temp_por_top.spice`
SHA-256 `ae7021b9e44f38c5b0d14cfc73e0e2eaec23ae2f0498bfcbe09849b40f67526e`; extraction netlist SHA-256 `b4a882c57d383ae1a64d854ddc41cfea83c89a9e270fd4ccfc6473286caec4e5`
(239 devices, 136 nets). The previous report, taken on `main` before the #852
Metal1 extension (GDS `029d3c25…`), had extraction netlist `c7ea664d…`.

**Tools.** Extractor klt `0.8.0`, KLayout `0.30.14`,
gf180mcuD `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (--pdk-root flag), deck
`gf180mcu` (metal_top=9K, mim_cap=cap_mim_2f0_m4m5_noshield, poly_res=3k, deck hash `sha256:0eb6df1bafc5106ec50bd58479dbd7cda36bb685f1ef18cd3a2244a6e7e48666`). Simulation client klt 0.10.9 for every request. Runner klt 0.10.9 on 17 jobs (image ami-00f5f0a43cd344b55) and 0.10.15 on 61 (image ami-04c35181d1241a5fa): the fleet image changed on 2027-01-01 between 19:50 and 20:11 UTC, while the grid was being launched. `runner_compatibility` is `match` on every job, the runner model library SHA-256 is `f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24` on every job, and the worker PDK is open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7 (`pdk_stamp_comparison` match). ngspice-47 on c6i.4xlarge, c7i.4xlarge, m6i.4xlarge spot.

**Result.** All 39 schematic and 39 extracted requests have a job, covering 351 of 351 corners on each leg. Delta rows: 13887 pass, 0 fail, 72 error (13959 total). The previous report (`main`, GDS `029d3c25…`) had 13,887 / 0 / 72: no row changed status, and the 72 errored rows are the same rows, all `por-brownout` at the same 8 corners, with a schematic error and an extracted pass. The schematic value is identical in every row. The extracted value differs in 4,805 rows, because the Metal1 extension changed the extraction. The moves are small: at most 1 µV on `vpor_rise_v` and `vpor_fall_v`, 0.001 mV on `v_hys_mv` and 0.00024 °C on `terr_untrim_c`. One `t_reassert_us` row moved by more (`fs`, 2.97 V, −40 °C): 52.33 µs before and 62.71 µs now, against 61.09 µs on the schematic. The next largest moves are on the release times of `por-ramp-rate`: at most 0.22 ms on a 2587 ms `t_release_1vs_ms` and 0.21 ms on a 267 ms `t_release_10vs_ms`. Fleet state per job: done (75), failed (3); runner exit codes 0, 4 (4 = a corner reported a no-value `.meas`, the known `por-brownout` rows); job wall time 17–155 s once launched.

**Where the jobs come from.** All 78 jobs were launched for this layout, between
2027-01-01 18:39 and 2027-01-02 03:04 UTC, by four builder passes of issue
#881 on two hosts: 43 on 2027-01-01 before 21:00 UTC, 23 between 22:53 and
01:01 UTC, and the last 12 on 2027-01-02 from 02:45 UTC. The first passes
ran at the merge commit `f8b73145` and the later ones at `8fc8c678`. The two
commits do not differ in `layout/cells/`, `design/netlist/`, `sim/pex/`, the
four bench directories or `pex-requests/`, so they stage the same files. Each
request was submitted with `klt sim --submit-only --wait-for-capacity 600`.
The fleet refused many submissions for capacity (`batch_no_capacity`) during
the first three passes; issue #881 lists them. A refused upload never started
an instance and is not a job. The last 12 were each admitted on the first
attempt, after 5 to 11 minutes.

How each job was matched and checked:

1. A read-only comparison of each job's uploaded `netlist.cir`, `dut.spice`
   and `request.json` in the fleet job store with the files staged at the
   measured commit. The netlist and DUT match byte for byte on all 78. The
   request matches in every field except the three the client rewrites on
   upload (`netlist`, `backend`, `options.waveforms`). The schematic DUT is
   the reference netlist above; the extracted DUT is the patched extraction
   (SHA-256 `0aeed5007be4c1c0f15c221f9ff4e62cd0049c5dd7def647419754dd1c7b257b`).
2. Each job was collected with `klt sim --attach`, which launches nothing,
   re-stages the request and refuses a runner netlist digest that differs
   from it. In every report the worker's own digests
   (`environment.remote.runner_netlist_closure`,
   `netlist_closure_verified_by: worker`) equal the SHA-256 of the staged body
   and of that leg's DUT. As a control, attaching an extracted-leg job to the
   schematic staging of the same request was refused
   (`batch_netlist_digest_mismatch`).
3. `sim/pex/build_requests.py` regenerates `pex-requests/` byte-identical to
   the committed files.

`bash sim/pex/run_pex.sh` then ran unchanged at the measured commit. A scratch
`uvx` shim, first on `PATH`, added `--attach <job id>` to the driver's
`klt sim` call for each request and dropped `--wait-for-capacity`, which
`--attach` refuses. The shim cannot submit: a request with no job in its
ledger is refused. The driver applied the checks it applies to a job it
launches itself: fleet identity, `runner_compatibility`, the model-library
digest, the corner set and the measurement names. Its report cache was empty
on this host and served no request. No request was run on local ngspice, and
no threshold, bench or request was changed.

Not in the table: `klt-sim-1e67aefc41d7`, launched on 2027-01-01 for extracted
`por-vth` `T-40C_V3.63` with the unpatched extraction as its DUT. It failed in
ngspice and is void; that request is `klt-sim-583b2032e36d` below, whose
uploaded DUT is the patched one. Two uploads whose client gave up on the
launch never started an instance (`klt-sim-905f96c8448d` and
`klt-sim-c113c792f095`, still `pending` on 2027-01-02 03:10 UTC); their
requests are `klt-sim-8005c38e1ec8` and `klt-sim-9154dde07182` below.

## Receipt table

| Leg | Bench | Request | Job ID (corners) | Started (UTC) | Runner / client | State (exit) |
|---|---|---|---|---|---|---|
| schematic | `por-vth` | `T-40C_V2.97` | `klt-sim-9b481aafbcf9` (9) | 2027-01-01 18:39 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `por-vth` | `T-40C_V3.30` | `klt-sim-d88d7a5cbc89` (9) | 2027-01-01 22:58 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-vth` | `T-40C_V3.63` | `klt-sim-93a1cd8b964e` (9) | 2027-01-01 18:49 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `por-vth` | `T27C_V2.97` | `klt-sim-f5fa4c092b12` (9) | 2027-01-01 18:52 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `por-vth` | `T27C_V3.30` | `klt-sim-894b242a0a50` (9) | 2027-01-01 18:45 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `por-vth` | `T27C_V3.63` | `klt-sim-ce54e2b77eeb` (9) | 2027-01-01 23:05 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-vth` | `T125C_V2.97` | `klt-sim-7ffa18e73f59` (9) | 2027-01-02 01:01 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-vth` | `T125C_V3.30` | `klt-sim-3f0edb666672` (9) | 2027-01-01 22:52 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-vth` | `T125C_V3.63` | `klt-sim-82c00607c2f7` (9) | 2027-01-02 01:01 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-brownout` | `T-40C_V2.97` | `klt-sim-96ded5ac5c12` (9) | 2027-01-01 19:05 | 0.10.9 / 0.10.9 | failed (4) |
| schematic | `por-brownout` | `T-40C_V3.30` | `klt-sim-8005c38e1ec8` (9) | 2027-01-02 01:01 | 0.10.15 / 0.10.9 | failed (4) |
| schematic | `por-brownout` | `T-40C_V3.63` | `klt-sim-9154dde07182` (9) | 2027-01-02 01:01 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-brownout` | `T27C_V2.97` | `klt-sim-5d4bb8e3f39c` (9) | 2027-01-01 19:12 | 0.10.9 / 0.10.9 | failed (4) |
| schematic | `por-brownout` | `T27C_V3.30` | `klt-sim-ba5f9f6a3c96` (9) | 2027-01-01 19:12 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `por-brownout` | `T27C_V3.63` | `klt-sim-149e846b9508` (9) | 2027-01-02 02:45 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-brownout` | `T125C_V2.97` | `klt-sim-4d1a8d104a79` (9) | 2027-01-02 02:49 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-brownout` | `T125C_V3.30` | `klt-sim-dfef0621931b` (9) | 2027-01-01 19:03 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `por-brownout` | `T125C_V3.63` | `klt-sim-6c13ad076203` (9) | 2027-01-02 02:49 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-ramp-rate` | `T-40C_V2.97` | `klt-sim-db4b528a1ab7` (9) | 2027-01-01 19:12 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `por-ramp-rate` | `T-40C_V3.30` | `klt-sim-f7f0abdf09f4` (9) | 2027-01-02 02:49 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-ramp-rate` | `T-40C_V3.63` | `klt-sim-e9d004bf2263` (9) | 2027-01-02 02:53 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-ramp-rate` | `T27C_V2.97` | `klt-sim-3d1ed333245c` (9) | 2027-01-02 02:56 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-ramp-rate` | `T27C_V3.30` | `klt-sim-cf9b125cce8c` (9) | 2027-01-01 23:45 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-ramp-rate` | `T27C_V3.63` | `klt-sim-f7ca2bf4dbfa` (9) | 2027-01-01 23:45 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-ramp-rate` | `T125C_V2.97` | `klt-sim-a21b9c9961d9` (9) | 2027-01-01 23:40 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `por-ramp-rate` | `T125C_V3.30` | `klt-sim-a8c26e16c40b` (9) | 2027-01-01 19:14 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `por-ramp-rate` | `T125C_V3.63` | `klt-sim-d4f4464ac5c4` (9) | 2027-01-02 02:56 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T-40C_V2.97` | `klt-sim-1204df0f14c3` (9) | 2027-01-02 02:56 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T-40C_V3.30` | `klt-sim-8c18ce6233cb` (9) | 2027-01-01 19:31 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T-40C_V3.63` | `klt-sim-3b86f0a4740f` (9) | 2027-01-01 19:31 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T25C_V2.97` | `klt-sim-a98f25286d06` (9) | 2027-01-02 02:59 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T25C_V3.30` | `klt-sim-a0632be900ee` (9) | 2027-01-02 00:04 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T25C_V3.63` | `klt-sim-8b9f4a7e8b6b` (9) | 2027-01-01 19:50 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T27C_V2.97` | `klt-sim-4ee6c6c3a8e1` (9) | 2027-01-01 19:50 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T27C_V3.30` | `klt-sim-75376ad533df` (9) | 2027-01-01 19:50 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T27C_V3.63` | `klt-sim-2df9f0128c26` (9) | 2027-01-01 23:59 | 0.10.15 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T125C_V2.97` | `klt-sim-bf4f704ba526` (9) | 2027-01-01 19:31 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T125C_V3.30` | `klt-sim-d97454ba66b6` (9) | 2027-01-01 19:37 | 0.10.9 / 0.10.9 | done (0) |
| schematic | `temp-accuracy-vt` | `T125C_V3.63` | `klt-sim-7bf8d7fece84` (9) | 2027-01-02 00:00 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-vth` | `T-40C_V2.97` | `klt-sim-4c5f4d889d78` (9) | 2027-01-02 03:01 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-vth` | `T-40C_V3.30` | `klt-sim-79f379b1798e` (9) | 2027-01-02 00:12 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-vth` | `T-40C_V3.63` | `klt-sim-583b2032e36d` (9) | 2027-01-02 03:04 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-vth` | `T27C_V2.97` | `klt-sim-249dbdf81984` (9) | 2027-01-02 00:24 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-vth` | `T27C_V3.30` | `klt-sim-d01a7042ba18` (9) | 2027-01-02 00:24 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-vth` | `T27C_V3.63` | `klt-sim-cd6a9a28887a` (9) | 2027-01-02 00:36 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-vth` | `T125C_V2.97` | `klt-sim-90a5dac48796` (9) | 2027-01-02 00:17 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-vth` | `T125C_V3.30` | `klt-sim-4227db789e56` (9) | 2027-01-01 20:11 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-vth` | `T125C_V3.63` | `klt-sim-320e2ee96de4` (9) | 2027-01-02 03:03 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-brownout` | `T-40C_V2.97` | `klt-sim-3860d9b22b7f` (9) | 2027-01-01 20:21 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-brownout` | `T-40C_V3.30` | `klt-sim-3f7272e6a420` (9) | 2027-01-01 20:21 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-brownout` | `T-40C_V3.63` | `klt-sim-4a055bbe9b8a` (9) | 2027-01-02 00:36 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-brownout` | `T27C_V2.97` | `klt-sim-c6eb6b6a9118` (9) | 2027-01-01 20:25 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-brownout` | `T27C_V3.30` | `klt-sim-6838216f9f34` (9) | 2027-01-01 20:27 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-brownout` | `T27C_V3.63` | `klt-sim-24ccd833d7af` (9) | 2027-01-02 00:36 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-brownout` | `T125C_V2.97` | `klt-sim-0c76342185ce` (9) | 2027-01-02 00:36 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-brownout` | `T125C_V3.30` | `klt-sim-854e8de4b1ea` (9) | 2027-01-01 20:31 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-brownout` | `T125C_V3.63` | `klt-sim-2f62478a5531` (9) | 2027-01-01 20:27 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-ramp-rate` | `T-40C_V2.97` | `klt-sim-46db25d6e631` (9) | 2027-01-02 00:48 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-ramp-rate` | `T-40C_V3.30` | `klt-sim-e9cf35c67484` (9) | 2027-01-01 20:31 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-ramp-rate` | `T-40C_V3.63` | `klt-sim-e1861c737422` (9) | 2027-01-01 20:33 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-ramp-rate` | `T27C_V2.97` | `klt-sim-e1dd07095045` (9) | 2027-01-01 20:36 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-ramp-rate` | `T27C_V3.30` | `klt-sim-e31620de20bc` (9) | 2027-01-01 20:36 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-ramp-rate` | `T27C_V3.63` | `klt-sim-0ec7662be6b2` (9) | 2027-01-01 20:48 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-ramp-rate` | `T125C_V2.97` | `klt-sim-ff65ce995d25` (9) | 2027-01-01 20:35 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-ramp-rate` | `T125C_V3.30` | `klt-sim-5d018e41a24e` (9) | 2027-01-01 20:43 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `por-ramp-rate` | `T125C_V3.63` | `klt-sim-17e35cd26a64` (9) | 2027-01-01 20:39 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T-40C_V2.97` | `klt-sim-462740a93132` (9) | 2027-01-01 20:43 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T-40C_V3.30` | `klt-sim-c9b701df37dd` (9) | 2027-01-01 20:43 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T-40C_V3.63` | `klt-sim-4703b96f00d0` (9) | 2027-01-02 00:43 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T25C_V2.97` | `klt-sim-5e9d820e989f` (9) | 2027-01-01 20:53 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T25C_V3.30` | `klt-sim-8444ea7f2904` (9) | 2027-01-01 20:53 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T25C_V3.63` | `klt-sim-795528f033e1` (9) | 2027-01-01 20:55 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T27C_V2.97` | `klt-sim-83e0e2b7ead8` (9) | 2027-01-01 20:55 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T27C_V3.30` | `klt-sim-b411414a09b1` (9) | 2027-01-01 20:52 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T27C_V3.63` | `klt-sim-8f795598107f` (9) | 2027-01-01 20:54 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T125C_V2.97` | `klt-sim-ec1648dcd799` (9) | 2027-01-01 20:44 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T125C_V3.30` | `klt-sim-31dd49f00847` (9) | 2027-01-01 20:45 | 0.10.15 / 0.10.9 | done (0) |
| extracted | `temp-accuracy-vt` | `T125C_V3.63` | `klt-sim-c8528bf4b731` (9) | 2027-01-01 20:49 | 0.10.15 / 0.10.9 | done (0) |

**Same for every job listed:** client klt 0.10.9, `runner_compatibility` match, runner model library SHA-256 `f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24`.
