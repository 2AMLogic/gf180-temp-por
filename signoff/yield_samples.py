#!/usr/bin/env python3
"""Re-express the committed Monte Carlo campaigns as `klt yield` sample sets.

    python3 signoff/yield_samples.py                 # write signoff/evidence/yield/*.samples.json
    python3 signoff/yield_samples.py --check         # fail if the committed sample sets are stale
    python3 signoff/yield_samples.py --control       # write <experiment>-defect.samples.json from the
                                                     # control records' raw logs (fleet worker)
    python3 signoff/yield_samples.py --control --check

T1 item 6 asks for a `klt yield` report per statistical row. The N=500
per-binding-point Monte Carlo campaigns already exist as raw ngspice logs
(`sim/<experiment>/corners/<record-id>/`, one file per binding point x
sample), so nothing is re-simulated here: this reads those logs through the
harness's own parser, re-applies the harness's own derive hook for the trimmed
temperature error, and writes one sample-set document per campaign in the
shape `klt yield` consumes (`{"measurements": [{name, samples, limits}]}`).

Limits come from each campaign's own `tb.json` `checks` block -- the ratified
row limits -- and are never edited here. `target_yield` is the coverage a
`[3sigma]` claim (spec/target-spec.md section 2) stands for: a Gaussian
distribution whose mean +/- 3 sigma lies inside the limits has 99.73 % of its
mass inside them. A campaign that cannot hold that grades `unmet`; that is the
honest answer, not something to relax.

Negative control (#417). A yield statistic that has never been shown to
notice a bad design is an assumption, so every measurement also carries the
samples of a seeded, known-bad variant of its own campaign (`negative_control`
in the sample set; `klt yield` grades it `detected` / `not_detected`). The
variants are the `sim/<experiment>-defect/` experiments: the nominal
testbench plus declared defect cards, run at the same binding points with an
independent seed base. Their raw logs are DR-030 evidence (artifact store), so
they are read once, on a fleet worker, by `--control`, which commits
`<experiment>-defect.samples.json` beside the sample sets. The default mode
attaches that committed document and reads nothing that needs the broker, so
`--check` runs in CI.

Pure stdlib; needs no ngspice, PDK or klt. `klt yield` itself is run
separately (see signoff/README.md, row 6).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Iterable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SIM_DIR = REPO_ROOT / "sim"
OUT_DIR = REPO_ROOT / "signoff" / "evidence" / "yield"

sys.path.insert(0, str(SIM_DIR))

from harness import montecarlo, testbench  # noqa: E402

#: A `[3sigma]` claim: mean +/- 3 sigma inside the limits is 99.73 % of a
#: Gaussian (erf(3/sqrt 2) = 0.99730). spec/target-spec.md section 2.
TARGET_YIELD = 0.9973

#: Schematic-level records only: the post-layout re-runs are item 7's evidence.
CAMPAIGNS = {
    "temp-accuracy-mc": {
        "record_id": "20260802-082345-989ce7a",
        # measurement in the logs / derived by the harness -> spec row id
        "rows": {
            "terr_untrim_c": "temp-accuracy-untrimmed",
            "terr_trim_c": "temp-accuracy-trimmed",
        },
    },
    "por-threshold-mc": {
        "record_id": "20260802-083749-3b9b414",
        "rows": {
            "vpor_rise_v": "por-vth-rise",
            "vpor_fall_v": "por-vth-fall",
            "v_hys_mv": "por-hysteresis",
        },
    },
}

#: experiment -> the negative control attached to each of its measurements:
#: the known-bad sibling under sim/ and the record of its sampled campaign.
CONTROLS = {
    "temp-accuracy-mc": {"experiment": "temp-accuracy-mc-defect", "record_id": "20261227-201633-19f87ee"},
    "por-threshold-mc": {"experiment": "por-threshold-mc-defect", "record_id": "20261227-201827-19f87ee"},
}

#: How many seeds a binding point's samples span (`montecarlo.build_mc_grid`).
SEED_STRIDE = 100_000

_FLEET_JOB_RE = re.compile(r"`(klt-sim-[0-9a-f]+)`")


def by_measurement(
    loaded: dict[str, list[montecarlo.LoadedSample]], names: Iterable[str]
) -> dict[str, dict[str, list[float]]]:
    """binding label -> measurement -> values, ordered by sample index."""
    return {
        label: {
            name: [s.measurements[name] for s in samples if name in s.measurements]
            for name in names
        }
        for label, samples in loaded.items()
    }


def _limits(check: dict) -> dict:
    return {"min": check["min"], "max": check["max"], "target_yield": TARGET_YIELD}


def _rng_text(seed_base: int, record_id: str) -> str:
    return (
        "ngspice `.option seed=<seed_base + binding_index*100000 + "
        "sample>` per sample, local mismatch only "
        "(sw_stat_mismatch=1, sw_stat_global=0), process held at "
        f"each binding point's own corner; record {record_id}"
    )


def _corner(bp) -> str:
    return f"{bp['corner']}/{bp['temp_c']:g}C/{bp['vdd']:.2f}V"


# ---------------------------------------------------------------------------
# negative control: the committed hand-off from the known-bad campaigns
# ---------------------------------------------------------------------------


def control_path(experiment: str) -> Path:
    """The committed sample set of ``experiment``'s negative control."""
    return OUT_DIR / f"{CONTROLS[experiment]['experiment']}.samples.json"


def build_control_set(experiment: str, *, corners_dir: Path | None = None,
                      repo_root: Path = REPO_ROOT) -> dict:
    """Sample set of ``experiment``'s known-bad variant, from its raw logs.

    Read exactly as the nominal is (:func:`montecarlo.load_samples`: the
    harness's parser, the manifest's own derive hook, binding-point labels
    from the manifest), with one addition the nominal never needed: a sample
    the campaign did not bring back is counted, not dropped. ``errored`` is
    the number of the binding point's N samples that left no log at all; a
    log that lacks a measurement makes ``failed_unmeasurable`` for that
    measurement. Both ride into the nominal sample set, where `klt yield`
    counts the former as excluded and the latter as failures.
    """
    control_experiment = CONTROLS[experiment]["experiment"]
    record_id = CONTROLS[experiment]["record_id"]
    tb = testbench.load(SIM_DIR / control_experiment)
    mc = tb.mc
    n = int(mc["n"])
    rows = CAMPAIGNS[experiment]["rows"]
    nominal = testbench.load(SIM_DIR / experiment)
    if [bp["label"] for bp in mc["binding_points"]] != [bp["label"] for bp in nominal.mc["binding_points"]]:
        raise ValueError(f"{control_experiment}: binding points differ from {experiment}")
    if {name: tb.checks[name] for name in rows} != {name: nominal.checks[name] for name in rows}:
        raise ValueError(f"{control_experiment}: row limits differ from {experiment}")
    nominal_seed = int(nominal.mc["seed_base"])
    span = len(mc["binding_points"]) * SEED_STRIDE + n
    if abs(int(mc["seed_base"]) - nominal_seed) < span:
        raise ValueError(f"{control_experiment}: seed range overlaps {experiment}'s")

    loaded = montecarlo.load_samples(tb, record_id, corners_dir=corners_dir)
    samples = by_measurement(loaded, rows)

    measurements = []
    for bp in mc["binding_points"]:
        label = bp["label"]
        present = {s.sample for s in loaded[label]}
        if not present <= set(range(n)):
            raise ValueError(f"{control_experiment}: a {label} log names a sample index >= N={n}")
        errored = n - len(present)
        for name, row in rows.items():
            measurements.append(
                {
                    "name": f"{name}@{label}",
                    "spec_row": row,
                    "samples": samples[label][name],
                    "errored": errored,
                    "failed_unmeasurable": len(loaded[label]) - len(samples[label][name]),
                    "limits": _limits(tb.checks[name]),
                    "source_corners": [_corner(bp)],
                }
            )

    record = f"sim/{control_experiment}/records/{record_id}.md"
    record_bytes = (repo_root / record).read_bytes()
    record_text = record_bytes.decode("utf-8", errors="replace")
    manifest = f"manifests/artifacts/{control_experiment}-{record_id}.manifest.json"
    return {
        "provenance": {
            "role": "negative_control",
            "for": experiment,
            "experiment": control_experiment,
            "defects": dict(tb.params),
            "description": tb.description,
            "record_id": record_id,
            "record": record,
            "record_sha256": hashlib.sha256(record_bytes).hexdigest(),
            "manifest": manifest,
            "manifest_sha256": hashlib.sha256((repo_root / manifest).read_bytes()).hexdigest(),
            "fleet_jobs": list(dict.fromkeys(_FLEET_JOB_RE.findall(record_text))),
            "seed": mc["seed_base"],
            "rng": _rng_text(mc["seed_base"], record_id),
            "draws_per_population": n,
            "common_random_numbers": False,
            "corner_matrix": [f"{bp['label']}: {_corner(bp)}" for bp in mc["binding_points"]],
        },
        "measurements": measurements,
    }


def load_control_set(experiment: str, *, repo_root: Path = REPO_ROOT) -> dict:
    """The committed control sample set, checked against the record it cites.

    What a plain clone can verify without the broker: the document is the
    control ``CONTROLS`` names, the record and the artifact manifest it was
    built from are still the committed bytes, the fleet jobs it lists are the
    record's own, and every measurement accounts for all N draws of its
    binding point.
    """
    path = control_path(experiment)
    doc = json.loads(path.read_text())
    prov = doc["provenance"]
    cfg = CONTROLS[experiment]
    if prov.get("role") != "negative_control" or prov.get("for") != experiment:
        raise ValueError(f"{path.name} is not a negative control for {experiment}")
    if (prov.get("experiment"), prov.get("record_id")) != (cfg["experiment"], cfg["record_id"]):
        raise ValueError(f"{path.name} describes {prov.get('experiment')!r} record "
                         f"{prov.get('record_id')!r}, not {cfg['experiment']} record {cfg['record_id']}")
    for key in ("record", "manifest"):
        source = repo_root / prov[key]
        if hashlib.sha256(source.read_bytes()).hexdigest() != prov[f"{key}_sha256"]:
            raise ValueError(f"{prov[key]} differs from the bytes {path.name} was built from")
    record_text = (repo_root / prov["record"]).read_text()
    jobs = list(dict.fromkeys(_FLEET_JOB_RE.findall(record_text)))
    if not jobs or prov["fleet_jobs"] != jobs:
        raise ValueError(f"{path.name}: fleet jobs differ from {prov['record']}")
    n = int(prov["draws_per_population"])
    for m in doc["measurements"]:
        if len(m["samples"]) + m["errored"] + m["failed_unmeasurable"] != n:
            raise ValueError(f"{m['name']}: samples + errored + failed_unmeasurable != N={n}")
    return doc


def _negative_control(control: dict, measurement: dict, experiment: str) -> dict:
    """The `negative_control` block of one nominal measurement: the control's
    own samples and counts for the same binding point, with the defect text."""
    prov = control["provenance"]
    entry = {k: measurement[k] for k in ("samples", "errored", "failed_unmeasurable")}
    entry["description"] = (
        f"known-bad variant of {experiment}: sim/{prov['experiment']}/ ({prov['description']}); "
        f"record {prov['record_id']}, seed_base {prov['seed']}, defects {prov['defects']}"
    )
    return entry


# ---------------------------------------------------------------------------
# nominal sample sets
# ---------------------------------------------------------------------------


def build_sample_set(experiment: str) -> dict:
    cfg = CAMPAIGNS[experiment]
    tb = testbench.load(SIM_DIR / experiment)
    mc = tb.mc
    samples = by_measurement(montecarlo.load_samples(tb, cfg["record_id"]), cfg["rows"])
    control_set = load_control_set(experiment)
    control = {m["name"]: m for m in control_set["measurements"]}
    measurements = []
    for bp in mc["binding_points"]:
        for name, row in cfg["rows"].items():
            check = tb.checks[name]
            key = f"{name}@{bp['label']}"
            if control[key]["limits"] != _limits(check) or control[key]["spec_row"] != row:
                raise ValueError(f"{key}: the control's limits or spec row differ from the nominal's")
            measurements.append(
                {
                    "name": key,
                    "spec_row": row,
                    "samples": samples[bp["label"]][name],
                    "limits": _limits(check),
                    "source_corners": [_corner(bp)],
                    "negative_control": _negative_control(control_set, control[key], experiment),
                }
            )
    return {
        "provenance": {
            "seed": mc["seed_base"],
            "rng": _rng_text(mc["seed_base"], cfg["record_id"]),
            "draws_per_population": mc["n"],
            "common_random_numbers": False,
            "corner_matrix": [f"{bp['label']}: {_corner(bp)}" for bp in mc["binding_points"]],
        },
        "measurements": measurements,
    }


def render(doc: dict) -> str:
    return json.dumps(doc, indent=1) + "\n"


def out_path(experiment: str) -> Path:
    return OUT_DIR / f"{experiment}.samples.json"


def _write_or_check(path: Path, text: str, check: bool, what: str) -> int:
    rel = path.relative_to(REPO_ROOT)
    if not check:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        print(f"wrote {rel}")
        return 0
    if not path.is_file() or path.read_text() != text:
        print(f"FAIL {rel} is stale; re-run {what}")
        return 1
    print(f"ok   {rel}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="fail if committed sample sets differ")
    parser.add_argument("--control", action="store_true",
                        help="build the <experiment>-defect.samples.json documents from the control "
                             "records' raw logs (needs the artifact store) instead of the sample sets")
    args = parser.parse_args(argv)
    rc = 0
    for experiment in CAMPAIGNS:
        if args.control:
            path, text = control_path(experiment), render(build_control_set(experiment))
            what = "python3 signoff/yield_samples.py --control"
        else:
            path, text = out_path(experiment), render(build_sample_set(experiment))
            what = "signoff/yield_samples.py"
        rc |= _write_or_check(path, text, args.check, what)
    return rc


if __name__ == "__main__":
    sys.exit(main())
