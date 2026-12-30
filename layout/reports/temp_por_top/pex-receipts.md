# Measurement receipts for the `temp_por_top` PEX grid

## Local run on the combined #849 and #851 layout

The [request reports](pex-local-reports.tar.gz) cover **23 of 78 requests**
(207 schematic and 0 extracted corner results) on the grid for GDS
`36477f74e52d1e6c6d50cf421ea1ba248cad3a24f205abf08391a5f6a59aec9a`.
Each archive member is one complete nine-corner `klt sim` JSON report.
The four-bench signoff report still cites the preceding layout.

| Bench | Schematic requests | Extracted requests | Required per leg |
|---|---:|---:|---:|
| `por-vth` | 9 | 0 | 9 |
| `por-brownout` | 9 | 0 | 9 |
| `por-ramp-rate` | 0 | 0 | 9 |
| `temp-accuracy-vt` | 5 | 0 | 12 |

`klt pex 0.8.0` produced extraction netlist `42126ce1…`.
The patched simulation netlist hashes to `2c9e29f8…` and the schematic
reference to `ae7021b9…`. The simulation used `klt 0.10.0`, ngspice 47
(binary SHA-256 `8b94cdad…`) and GF180MCU D model library `f6f4a96e…`.
Archive SHA-256 is `bc2b3cf75fa1baef7b7e832de4b901972327f5791dca5580f0c297c353e8e23a`. The driver stored the JSON reports with the
deck and log paths from the measuring worker.

<details>
<summary>Per-request cache keys</summary>

| Leg | Bench | Request | Cache key |
|---|---|---|---|
| schematic | `por-brownout` | `T-40C_V2.97` | `26fa078554fa8053da63f696ffe994a1f1f035568d9f12e6c64246ca1bab0eb0` |
| schematic | `por-brownout` | `T-40C_V3.30` | `96b61106291084708bee658609c41cc9a60dec4eb044cf901db1c0a30c51a612` |
| schematic | `por-brownout` | `T-40C_V3.63` | `95e8e39ec78fe541e2124e12486afd4e5372912498d1a27d2e33dac047bf9f04` |
| schematic | `por-brownout` | `T125C_V2.97` | `0c6f3f34bce4940d1c4ef7e759fd468fb1944f22cb2f7310a65274419453fb2a` |
| schematic | `por-brownout` | `T125C_V3.30` | `1fecd396a183f20df57a1ccd7323441283f39a13bd3c2c2e23419db0b63bd5ae` |
| schematic | `por-brownout` | `T125C_V3.63` | `5a8eeb907352b28e4467a77bb2eaae8de3283a573414d7d389dcd5213f29d1ca` |
| schematic | `por-brownout` | `T27C_V2.97` | `2d46740a47f249856d7b604fab281ce64c05d5fe7c266ea0d6b59bb7fd8ac278` |
| schematic | `por-brownout` | `T27C_V3.30` | `44933650917a4d24339f2a92529146a15e3e6877976ad1efd45ef5266f27b988` |
| schematic | `por-brownout` | `T27C_V3.63` | `e32a7d0a038121d37067de0c3304461cd77dc4eb19caacab373142915364ee3a` |
| schematic | `por-vth` | `T-40C_V2.97` | `c7900c02c2c103a31478684c6b23090c427ebb7d2a63e27969da1ee7a7a422f8` |
| schematic | `por-vth` | `T-40C_V3.30` | `44257e41be9e33ae233f1d010d54d9df0a7a359d9ba27aec0e1c940d14f9e1fe` |
| schematic | `por-vth` | `T-40C_V3.63` | `4cd17dd97f4cee136dbbaa079f28aa4e6a17819080c5a7ef836c80ee8b3e456c` |
| schematic | `por-vth` | `T125C_V2.97` | `dc915aac05c446939fb3a2370510cd4c5991ebf5e0fcd06269652818b314f578` |
| schematic | `por-vth` | `T125C_V3.30` | `35679dafafc9fea83f5d2d10b4c47f6277cd3ca8d45d808148e4919310700238` |
| schematic | `por-vth` | `T125C_V3.63` | `949137dc1f7dd09dd23ae2ef14ccf66d12fc3114523fa0fd35f4933e470f1d95` |
| schematic | `por-vth` | `T27C_V2.97` | `f2239a1644f6fd89754feb6410c418dcc56f4556edb4dfcda49a47fee4233c7c` |
| schematic | `por-vth` | `T27C_V3.30` | `ed163603d6e4029665fab913791bc37607cbc6a093b6cc25bf081fea67ca0dd0` |
| schematic | `por-vth` | `T27C_V3.63` | `ec28e7ffe6e1f8e64b7dbe6d9ad077d56be8a67c50934a9de628e624ac9f54f7` |
| schematic | `temp-accuracy-vt` | `T-40C_V3.30` | `a5559c83d3aa1dc0525a78c347fac1880dc3dbd71527a9d29ddd3221c530f37a` |
| schematic | `temp-accuracy-vt` | `T125C_V2.97` | `74d4e1d996c6f01e3852b0e8cb30a7058e45682dbf734bf735fb84b589d81b3f` |
| schematic | `temp-accuracy-vt` | `T125C_V3.30` | `014bc780aeeede1229b79b09120fc19efe99c1a68b60eba86d59221cbe310951` |
| schematic | `temp-accuracy-vt` | `T125C_V3.63` | `31ff3dd1a3dd784f692a6bde52f4f46fa1f4eceaaa63869d7bf05206df512324` |
| schematic | `temp-accuracy-vt` | `T25C_V3.30` | `cd9424f262a107661b7112861a2e2d1c5e54638e7662ff001759428706e4b7e3` |

</details>

To resume on a machine with these tools and models, run the following from
the repository root. Set `KLT_NGSPICE_BINARY` to the executable itself.
The path shown is for the packaged ngspice 47 installation. Each cached
report is revalidated against the staged request, engine, models and both
SPICE inputs. A changed input causes the driver to simulate that request.

```bash
source <(python3 sim/run_corners.py --print-env)
mkdir -p sim/.work
export PEX_SCRATCH="$(mktemp -d "$PWD/sim/.work/pex-871.XXXXXX")"
export UV_TOOL_DIR="$PEX_SCRATCH/uv-tools" PEX_REPORT_CACHE="$PEX_SCRATCH/report-cache"
tar -xzf layout/reports/temp_por_top/pex-local-reports.tar.gz -C "$PEX_SCRATCH"
export KLT_NGSPICE_BINARY=/opt/eda/ngspice-47/ngspice/bin/ngspice
export SPICE_LIB_DIR=/opt/eda/ngspice-47/ngspice/share/ngspice
PEX_BACKEND=local PEX_LOCAL_WORKERS=4 bash sim/pex/run_pex.sh
```

### Unfinished ramp-rate requests

The [native klt checkpoints](pex-ramp-checkpoints.tar.gz) retain additional
ramp-rate corners. The extracted requests at 125 °C / 3.63 V and 27 °C /
3.30 V each reached 8 of 9. The schematic request at −40 °C / 2.97 V
reached 7 of 9. These partial requests are outside the table above.

To finish one, stage its original local request, body and corresponding DUT
with the tool and model builds above. Copy the matching `checkpoint.json`
into its klt output directory and run `klt sim request.json --backend local
--hosts 9 --resume -o klt --format json` from the request directory.
klt checks the request fingerprint before reusing completed corners.

## Fleet run on the earlier #864 layout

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
