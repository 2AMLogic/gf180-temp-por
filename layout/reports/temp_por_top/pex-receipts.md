# Fleet receipts for the `temp_por_top` PEX grid

Receipts for the 78 `klt sim` requests (39 per leg) behind [`pex.json`](pex.json),
written from the per-request reports the driver itself retained. Unlike the
previous table, nothing here was recovered after the fact: every row is read
from the `report.json` that `sim/pex/measure.py` stored for that staged request
on the builder host, and each report's job IDs were re-checked against the
validated cache entry the driver reused.

**Measured revision.** `6db68834c0833366db37898edf86f013bfb5d5ad` (PR #864's branch `feature/issue-851`),
`layout/cells/temp_por_top.gds` SHA-256 `7e5ca12d1d5c3bc32c6b70a2e1dd4a3852bbe00f6c2079aa2ec316e5ffe5b04a`. The report's
`provenance.input.content_hash` and the item 7 manifest pin both carry that
digest with the `sha256:` prefix. Reference netlist `design/netlist/temp_por_top.spice`
SHA-256 `ae7021b9e44f38c5b0d14cfc73e0e2eaec23ae2f0498bfcbe09849b40f67526e`; extraction netlist SHA-256 `ede9094f4fc4f9a1999d4258952939cc26e892e07114463b3aa30954670abbba` (unchanged from the
previous report: the resistor redraw moves geometry, not devices or nets).

**Tools.** Extractor klt `0.8.0`, KLayout `0.30.14`,
gf180mcuD `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (--pdk-root flag), deck
`gf180mcu` (metal_top=9K, mim_cap=cap_mim_2f0_m4m5_noshield, poly_res=3k, deck hash `sha256:0eb6df1bafc5106ec50bd58479dbd7cda36bb685f1ef18cd3a2244a6e7e48666`). Simulation runner klt 0.10.0, client klt 0.10.0, `runner_compatibility` match, runner model library SHA-256 `f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24`, worker PDK open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7 (`pdk_stamp_comparison` match), ngspice-47 on m6i.4xlarge spot, image ami-001472b34c8e75632.

**Result.** All 39 schematic and 39 extracted requests have a job, covering 351 of 351 corners on each leg. Delta rows: 13887 pass, 0 fail, 72 error (13959 total; previous report 13,887 / 0 / 72, every row value-identical). Fleet state per job: done (75), failed (3); runner exit codes 0, 4 (4 = a corner reported a no-value `.meas`, the known `por-brownout` rows); job wall time 16–181 s once launched.

**How the jobs were submitted.** The fleet's Spot pool was saturated by other
tenants during this run (every submission waited on `BATCH_MAX_VCPU`), so the
78 requests went out through the client's own fleet paths rather than one
blocking `klt sim` at a time: `klt sim --batch-set` and `klt sim --submit-only`
uploaded and launched them, and each finished job was collected with `klt sim
--attach <job_id>`, which re-stages the request and refuses a runner netlist
digest that differs from it. Every collected report then passed the driver's
own checks (`measure.version_matches`, `measure.measurement_rows` with the
harness fleet gate, and the model-library digest recheck) before it was stored
under the driver's `PEX_REPORT_CACHE` key, and `bash sim/pex/run_pex.sh` was run
as documented: it found all 78 as cache hits (`reusing the fleet report of an
earlier attempt (jobs …)` on stderr for each) and built `pex.json` from them.
No request was run on local ngspice, and no threshold, bench or request was
changed: `build_requests.py` regenerated `pex-requests/` byte-identical to the
committed files.

## Receipt table

| Leg | Bench | Request | Job ID (corners) | Runner / client | State (exit) |
|---|---|---|---|---|---|
| schematic | `por-vth` | `T-40C_V2.97` | `klt-sim-1966a44a3d4a` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T-40C_V3.30` | `klt-sim-7d4d49810d26` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T-40C_V3.63` | `klt-sim-bd0089d6ad2e` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T27C_V2.97` | `klt-sim-618c08d5d720` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T27C_V3.30` | `klt-sim-502a34da14da` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T27C_V3.63` | `klt-sim-4a64c12f2da4` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T125C_V2.97` | `klt-sim-110d713dfcdb` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T125C_V3.30` | `klt-sim-3f627fdc171f` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-vth` | `T125C_V3.63` | `klt-sim-5d127d2f49ab` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T-40C_V2.97` | `klt-sim-0ea6301135c6` (9) | 0.10.0 / 0.10.0 | failed (4) |
| schematic | `por-brownout` | `T-40C_V3.30` | `klt-sim-1923b2069da6` (9) | 0.10.0 / 0.10.0 | failed (4) |
| schematic | `por-brownout` | `T-40C_V3.63` | `klt-sim-3a045e4e2f3b` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T27C_V2.97` | `klt-sim-a8e958b46ce8` (9) | 0.10.0 / 0.10.0 | failed (4) |
| schematic | `por-brownout` | `T27C_V3.30` | `klt-sim-604d3ec06dcb` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T27C_V3.63` | `klt-sim-99b94bd5d329` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T125C_V2.97` | `klt-sim-265e39493191` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T125C_V3.30` | `klt-sim-8113418b754c` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-brownout` | `T125C_V3.63` | `klt-sim-daf2cc43ff24` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T-40C_V2.97` | `klt-sim-fe4419781cb4` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T-40C_V3.30` | `klt-sim-e1104cbce6e1` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T-40C_V3.63` | `klt-sim-1e64ba56a668` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T27C_V2.97` | `klt-sim-26d8ee2131bb` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T27C_V3.30` | `klt-sim-3cc85535cb2f` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T27C_V3.63` | `klt-sim-c0f9b627fa22` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T125C_V2.97` | `klt-sim-f886fa2e69b2` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T125C_V3.30` | `klt-sim-0d7e29a2f48e` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `por-ramp-rate` | `T125C_V3.63` | `klt-sim-934acea41b40` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T-40C_V2.97` | `klt-sim-d66f78aeab6b` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T-40C_V3.30` | `klt-sim-15f05c5f9602` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T-40C_V3.63` | `klt-sim-1819bae6801e` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T25C_V2.97` | `klt-sim-52e43ffa2086` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T25C_V3.30` | `klt-sim-ca8afedb0293` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T25C_V3.63` | `klt-sim-e148d9fe68ee` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T27C_V2.97` | `klt-sim-7c6d194de1ab` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T27C_V3.30` | `klt-sim-57a77c3b36f4` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T27C_V3.63` | `klt-sim-24be906d4dc8` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T125C_V2.97` | `klt-sim-e2db3a2cd985` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T125C_V3.30` | `klt-sim-6a32f5dad1a8` (9) | 0.10.0 / 0.10.0 | done (0) |
| schematic | `temp-accuracy-vt` | `T125C_V3.63` | `klt-sim-51844455d90d` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T-40C_V2.97` | `klt-sim-bf8de2b68435` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T-40C_V3.30` | `klt-sim-2a4dc5ca64dc` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T-40C_V3.63` | `klt-sim-0b34814dc46f` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T27C_V2.97` | `klt-sim-a9ddfdaa2385` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T27C_V3.30` | `klt-sim-be33ac08f880` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T27C_V3.63` | `klt-sim-f9fd3e056088` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T125C_V2.97` | `klt-sim-edfc9881f252` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T125C_V3.30` | `klt-sim-f21c5969f920` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-vth` | `T125C_V3.63` | `klt-sim-524d30dbf75e` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T-40C_V2.97` | `klt-sim-4c55141e4b7c` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T-40C_V3.30` | `klt-sim-3853559fd90c` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T-40C_V3.63` | `klt-sim-03ffeed8d927` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T27C_V2.97` | `klt-sim-e5cef4f6c07e` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T27C_V3.30` | `klt-sim-b72783221a29` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T27C_V3.63` | `klt-sim-fd56f0f796d4` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T125C_V2.97` | `klt-sim-8c8ca15da609` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T125C_V3.30` | `klt-sim-79ec119ea084` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-brownout` | `T125C_V3.63` | `klt-sim-580d37400864` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T-40C_V2.97` | `klt-sim-9beb9fb59d0d` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T-40C_V3.30` | `klt-sim-1e236313ff8f` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T-40C_V3.63` | `klt-sim-c7291d4d8922` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T27C_V2.97` | `klt-sim-30429080051c` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T27C_V3.30` | `klt-sim-5a5ae0a87f11` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T27C_V3.63` | `klt-sim-f8996ab97cd0` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T125C_V2.97` | `klt-sim-76835e0f3e7b` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T125C_V3.30` | `klt-sim-e0dc21e4b4ee` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `por-ramp-rate` | `T125C_V3.63` | `klt-sim-1e9ef78d13e1` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T-40C_V2.97` | `klt-sim-2b266dd26680` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T-40C_V3.30` | `klt-sim-4b98c13a0e11` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T-40C_V3.63` | `klt-sim-339345e08648` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T25C_V2.97` | `klt-sim-f8d22f9181ee` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T25C_V3.30` | `klt-sim-39d7fa4844f6` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T25C_V3.63` | `klt-sim-fd3cc41555a2` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T27C_V2.97` | `klt-sim-dc402973d583` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T27C_V3.30` | `klt-sim-2d02817835ca` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T27C_V3.63` | `klt-sim-c3254dcee77a` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T125C_V2.97` | `klt-sim-bf048e27378f` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T125C_V3.30` | `klt-sim-5ae3a0ecfaf4` (9) | 0.10.0 / 0.10.0 | done (0) |
| extracted | `temp-accuracy-vt` | `T125C_V3.63` | `klt-sim-9e78f23b2af6` (9) | 0.10.0 / 0.10.0 | done (0) |

**Same for every job listed:** runner klt 0.10.0, client klt 0.10.0, `runner_compatibility` match, runner model library SHA-256 `f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24`.

