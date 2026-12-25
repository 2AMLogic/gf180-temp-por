# Fleet receipts for the `temp_por_top` PEX grid

Receipts for the 78 `klt sim` requests (39 per leg) behind [`pex.json`](pex.json).
The original per-request reports, under `$PEX_SCRATCH` on the builder host, are
gone. This table was recovered on 2026-12-24 from the batch job store, without
re-running anything, and is transcribed from
[the recovery comment on PR #807](https://github.com/2AMLogic/gf180-temp-por/pull/807#issuecomment-8035290512).
The store deletes these job objects 30 days after writing them (about
2027-01-20), after which this file cannot be re-checked against it.

**Result.** All 39 schematic and 39 extracted requests have a job, covering 351 of 351 corners on each leg.

**How each job was matched.** Its `request.json` equals the committed staged request apart from the local file, backend and option fields, and every measured value it returned equals the value in [`pex.json`](pex.json) at commit `2a355bb3` for that leg and supply. Jobs were taken from 2026-12-21 03:00 to 07:40 UTC.

**Same for every job listed:** runner klt `0.10.0`, client klt `0.10.0`, runner model library SHA-256 `f6f4a96e18fc5ad11270ad3451aaecc7ac37fc81eb61e15b0d7d94c7bc594a24`. The client's own `runner_compatibility` verdict was in the lost reports, so it is unreported here.

**Requests with more than one job** are listed with all of them. Where two jobs cover the same corners their results are identical, so the store cannot show which one the report used. Five more jobs with the same request shape have no report in the store and are left out.

## Receipt table

| Leg | Bench | Request | Job ID (corners) |
|---|---|---|---|
| schematic | `por-brownout` | `T-40C_V2.97` | `klt-sim-e7c0eedab677` (9), `klt-sim-c605f088e60d` (9), `klt-sim-71951d21754b` (9) |
| schematic | `por-brownout` | `T-40C_V3.30` | `klt-sim-62453dd0674e` (9) |
| schematic | `por-brownout` | `T-40C_V3.63` | `klt-sim-366680d11c95` (9) |
| schematic | `por-brownout` | `T125C_V2.97` | `klt-sim-ea03479d0e70` (9) |
| schematic | `por-brownout` | `T125C_V3.30` | `klt-sim-bd6c0ad149c0` (9) |
| schematic | `por-brownout` | `T125C_V3.63` | `klt-sim-5d4e72dbb41c` (9) |
| schematic | `por-brownout` | `T27C_V2.97` | `klt-sim-b4dd7ac8fab5` (9) |
| schematic | `por-brownout` | `T27C_V3.30` | `klt-sim-efde0a4e38ab` (9) |
| schematic | `por-brownout` | `T27C_V3.63` | `klt-sim-3bcd0810d1d6` (9) |
| schematic | `por-ramp-rate` | `T-40C_V2.97` | `klt-sim-649c336e86af` (9) |
| schematic | `por-ramp-rate` | `T-40C_V3.30` | `klt-sim-476d42ff3507` (9) |
| schematic | `por-ramp-rate` | `T-40C_V3.63` | `klt-sim-87544602447a` (9) |
| schematic | `por-ramp-rate` | `T125C_V2.97` | `klt-sim-8bfcbda9970d` (9) |
| schematic | `por-ramp-rate` | `T125C_V3.30` | `klt-sim-056d020184ec` (9) |
| schematic | `por-ramp-rate` | `T125C_V3.63` | `klt-sim-d49a81f8a8e3` (9) |
| schematic | `por-ramp-rate` | `T27C_V2.97` | `klt-sim-db594bb14b13` (9) |
| schematic | `por-ramp-rate` | `T27C_V3.30` | `klt-sim-54a23969ee3b` (9) |
| schematic | `por-ramp-rate` | `T27C_V3.63` | `klt-sim-277f5225dd25` (9) |
| schematic | `por-vth` | `T-40C_V2.97` | `klt-sim-fc9a45d4875a` (9) |
| schematic | `por-vth` | `T-40C_V3.30` | `klt-sim-3afbffb8877d` (9) |
| schematic | `por-vth` | `T-40C_V3.63` | `klt-sim-0e1dffff2fd7` (9) |
| schematic | `por-vth` | `T125C_V2.97` | `klt-sim-ebf3d9bd8538` (9) |
| schematic | `por-vth` | `T125C_V3.30` | `klt-sim-044cc0456fad` (9) |
| schematic | `por-vth` | `T125C_V3.63` | `klt-sim-e414a45f24da` (9) |
| schematic | `por-vth` | `T27C_V2.97` | `klt-sim-2fe92ac06843` (9) |
| schematic | `por-vth` | `T27C_V3.30` | `klt-sim-6b9d6b3e3cba` (9) |
| schematic | `por-vth` | `T27C_V3.63` | `klt-sim-398668920b88` (9) |
| schematic | `temp-accuracy-vt` | `T-40C_V2.97` | `klt-sim-6fce60c96288` (9) |
| schematic | `temp-accuracy-vt` | `T-40C_V3.30` | `klt-sim-965797b32f8d` (9) |
| schematic | `temp-accuracy-vt` | `T-40C_V3.63` | `klt-sim-6264dde492c2` (9) |
| schematic | `temp-accuracy-vt` | `T125C_V2.97` | `klt-sim-e58c2342bc03` (9) |
| schematic | `temp-accuracy-vt` | `T125C_V3.30` | `klt-sim-cf2d05328ba4` (9) |
| schematic | `temp-accuracy-vt` | `T125C_V3.63` | `klt-sim-e8523d9e4eb9` (9) |
| schematic | `temp-accuracy-vt` | `T25C_V2.97` | `klt-sim-8421b518ebb1` (9) |
| schematic | `temp-accuracy-vt` | `T25C_V3.30` | `klt-sim-6c870d60db29` (9) |
| schematic | `temp-accuracy-vt` | `T25C_V3.63` | `klt-sim-d649fc9eed20` (9) |
| schematic | `temp-accuracy-vt` | `T27C_V2.97` | `klt-sim-0d8cb5e16b94` (9) |
| schematic | `temp-accuracy-vt` | `T27C_V3.30` | `klt-sim-923083c38340` (9) |
| schematic | `temp-accuracy-vt` | `T27C_V3.63` | `klt-sim-cdbf430474e6` (9) |
| extracted | `por-brownout` | `T-40C_V2.97` | `klt-sim-aecc42f04d49` (9) |
| extracted | `por-brownout` | `T-40C_V3.30` | `klt-sim-c2bb445f5c41` (9) |
| extracted | `por-brownout` | `T-40C_V3.63` | `klt-sim-7995db8a6e7f` (9) |
| extracted | `por-brownout` | `T125C_V2.97` | `klt-sim-f368435843f7` (9) |
| extracted | `por-brownout` | `T125C_V3.30` | `klt-sim-ab9dba27db98` (9) |
| extracted | `por-brownout` | `T125C_V3.63` | `klt-sim-8eeb97fb4a1b` (9) |
| extracted | `por-brownout` | `T27C_V2.97` | `klt-sim-38bd5ef05604` (9) |
| extracted | `por-brownout` | `T27C_V3.30` | `klt-sim-baa737a83883` (9) |
| extracted | `por-brownout` | `T27C_V3.63` | `klt-sim-eaf6a2090596` (9) |
| extracted | `por-ramp-rate` | `T-40C_V2.97` | `klt-sim-8965d72b218b` (9) |
| extracted | `por-ramp-rate` | `T-40C_V3.30` | `klt-sim-5bb1d3243297` (9) |
| extracted | `por-ramp-rate` | `T-40C_V3.63` | `klt-sim-cf1029809e07` (9) |
| extracted | `por-ramp-rate` | `T125C_V2.97` | `klt-sim-59debb80508f` (9) |
| extracted | `por-ramp-rate` | `T125C_V3.30` | `klt-sim-55a5c22a6acb` (9) |
| extracted | `por-ramp-rate` | `T125C_V3.63` | `klt-sim-8ebe4af95673` (9), `klt-sim-c1338e6a4a72` (9) |
| extracted | `por-ramp-rate` | `T27C_V2.97` | `klt-sim-13648023b4bd` (9) |
| extracted | `por-ramp-rate` | `T27C_V3.30` | `klt-sim-4e3af66c1af8` (9) |
| extracted | `por-ramp-rate` | `T27C_V3.63` | `klt-sim-edefebe3be59` (9) |
| extracted | `por-vth` | `T-40C_V2.97` | `klt-sim-3ca4a3e2ec9f` (9) |
| extracted | `por-vth` | `T-40C_V3.30` | `klt-sim-643e1f8efd0c` (9) |
| extracted | `por-vth` | `T-40C_V3.63` | `klt-sim-48ac1fad5a78` (9) |
| extracted | `por-vth` | `T125C_V2.97` | `klt-sim-166f93b02f69` (9) |
| extracted | `por-vth` | `T125C_V3.30` | `klt-sim-af041a3df31e` (9) |
| extracted | `por-vth` | `T125C_V3.63` | `klt-sim-0fb39bbdc0c3` (9) |
| extracted | `por-vth` | `T27C_V2.97` | `klt-sim-63dddeeef23b` (9) |
| extracted | `por-vth` | `T27C_V3.30` | `klt-sim-d4d5f691cce0` (9) |
| extracted | `por-vth` | `T27C_V3.63` | `klt-sim-5b30252f4595` (9) |
| extracted | `temp-accuracy-vt` | `T-40C_V2.97` | `klt-sim-2eba45bdd589` (9) |
| extracted | `temp-accuracy-vt` | `T-40C_V3.30` | `klt-sim-1a4f309ff67e` (9) |
| extracted | `temp-accuracy-vt` | `T-40C_V3.63` | `klt-sim-4956e8451339` (9) |
| extracted | `temp-accuracy-vt` | `T125C_V2.97` | `klt-sim-31c5ef12740f` (9) |
| extracted | `temp-accuracy-vt` | `T125C_V3.30` | `klt-sim-2041bd1097be` (9) |
| extracted | `temp-accuracy-vt` | `T125C_V3.63` | `klt-sim-184fdf247661` (9) |
| extracted | `temp-accuracy-vt` | `T25C_V2.97` | `klt-sim-10776540cd13` (9) |
| extracted | `temp-accuracy-vt` | `T25C_V3.30` | `klt-sim-99f8d648687e` (9) |
| extracted | `temp-accuracy-vt` | `T25C_V3.63` | `klt-sim-e8caedb9e6a3` (9) |
| extracted | `temp-accuracy-vt` | `T27C_V2.97` | `klt-sim-79d3265406b0` (9) |
| extracted | `temp-accuracy-vt` | `T27C_V3.30` | `klt-sim-852a3b224bb9` (9) |
| extracted | `temp-accuracy-vt` | `T27C_V3.63` | `klt-sim-3e15e6028f8f` (9) |
