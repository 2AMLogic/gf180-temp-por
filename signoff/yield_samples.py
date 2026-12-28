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
import math
import re
import statistics
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SIM_DIR = REPO_ROOT / "sim"
OUT_DIR = REPO_ROOT / "signoff" / "evidence" / "yield"

sys.path.insert(0, str(SIM_DIR))

from harness import cliutil, evidence_store, montecarlo, runner, testbench  # noqa: E402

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
    "temp-accuracy-mc": {
        "experiment": "temp-accuracy-mc-defect", "record_id": "20261227-201633-19f87ee",
        # This control predates DR-031. Keep auditing the exact committed
        # deck for its record until #453 supplies a current campaign.
        "archived_deck_commit": "f757119f3a3a2b1d523781629c4b93e169fd2688",
        "defect": "NB leak to VSS (Rdef xdut.nb 0 {rdef})",
    },
    "por-threshold-mc": {
        "experiment": "por-threshold-mc-defect", "record_id": "20261227-201827-19f87ee",
        "defect": "SNS leak and hysteresis shunt to VSS (Rdef xdut.sns 0 {rdef}, Rhysdef xdut.snsb 0 {rhys})",
    },
}

_FLEET_JOB_RE = re.compile(r"`(klt-sim-[0-9a-f]+)`")


def by_measurement(
    loaded: dict[str, list[montecarlo.LoadedSample]], names: Iterable[str]
) -> dict[str, list[float]]:
    """Values for each measurement@binding-point, in sample index order."""
    return {
        f"{name}@{label}": [s.measurements[name] for s in samples if name in s.measurements]
        for label, samples in loaded.items()
        for name in names
    }


def _limits(check: dict) -> dict:
    return {"min": check["min"], "max": check["max"], "target_yield": TARGET_YIELD}


def _rng_text(record_id: str) -> str:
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


def control_path(experiment: str, repo_root: Path = REPO_ROOT) -> Path:
    """The committed sample set of ``experiment``'s negative control."""
    return repo_root / OUT_DIR.relative_to(REPO_ROOT) / f"{CONTROLS[experiment]['experiment']}.samples.json"


def _record_field(text: str, pattern: str, field: str) -> str:
    matches = re.findall(pattern, text, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError(f"expected one {field} in the campaign record")
    return matches[0]


def _record_grid(tb: testbench.Testbench, record: str) -> tuple[int, int, list[montecarlo.McPoint]]:
    # run_mc.py allows --n and --seed-base to override the defaults in tb.json.
    n = int(_record_field(record, r"N=(\d+) independent samples per binding point", "draw count"))
    seed = int(_record_field(record, r"`\.option seed=<(-?\d+) \+ binding_index\*100000 \+ sample>`", "seed base"))
    if n <= 0:
        raise ValueError(f"{tb.experiment}: record has no draws per binding point")
    return n, seed, montecarlo.build_mc_grid(montecarlo.load_binding_points(tb), n, seed, enforce_min=False)


def _result_rows(record: str) -> dict[str, list[str]]:
    """Index the harness's Result table by measurement and binding point."""
    result = {}
    for line in record.splitlines():
        if line.lstrip().startswith("| `"):
            label, name, *cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            key = f"{name.strip('`')}@{label.strip('`')}"
            if key in result:
                raise ValueError(f"{key}: duplicate result in the campaign record")
            result[key] = cells
    return result


@dataclass
class ControlRun:
    tb: testbench.Testbench
    provenance: dict
    logs: dict[str, dict]
    returned: Counter[str]
    result_rows: dict[str, list[str]]


def _read_control_run(experiment: str, repo_root: Path) -> ControlRun:
    cfg = CONTROLS[experiment]
    slug, record_id = cfg["experiment"], cfg["record_id"]
    record = Path("sim") / slug / "records" / f"{record_id}.md"
    record_bytes = (repo_root / record).read_bytes()
    text = record_bytes.decode("utf-8")
    manifest = evidence_store.manifest_relpath(slug, record_id)
    if f"`{manifest.as_posix()}`" not in text:
        raise ValueError(f"{record} does not cite {manifest}")

    tb = testbench.load(repo_root / "sim" / slug)
    netlist_digest = tb.netlist_sha256
    if "archived_deck_commit" in cfg:
        # An archival control may be reproduced for audit, but it must
        # never supply a current yield citation.
        signoff = json.loads((repo_root / "signoff/block-manifest.json").read_text())
        for section in ("spec_rows", "evidence"):
            for key in signoff[section]:
                try:
                    item = int(key.partition(".")[0])
                except ValueError:
                    continue
                if item == 6 and key != "6":
                    raise ValueError(f"{experiment}: item 6 must use the canonical manifest key")
        rows = set(CAMPAIGNS[experiment]["rows"].values())
        gaps = {
            entry["id"] for entry in signoff["spec_rows"]["6"] if entry.get("gap")
        }
        citations = signoff["evidence"].get("6", [])
        archived_report = (repo_root / "signoff/evidence/yield" / f"{experiment}.yield.json").resolve()
        if not rows <= gaps or any(
            not isinstance(entry, dict) or
            rows.intersection(entry.get("rows", [])) or
            (repo_root / entry.get("file", "")).resolve() == archived_report
            for entry in citations
        ):
            raise ValueError(f"{experiment}: archived control requires declared yield gaps")
        relative = tb.netlist.relative_to(repo_root.resolve()).as_posix()
        try:
            archived = subprocess.check_output(
                ["git", "show", f"{cfg['archived_deck_commit']}:{relative}"],
                cwd=repo_root, stderr=subprocess.PIPE,
            )
        except subprocess.CalledProcessError as exc:
            raise ValueError(f"{slug}: archived control deck unavailable") from exc
        netlist_digest = hashlib.sha256(archived).hexdigest()

    for field, digest in (("Testbench netlist", netlist_digest), ("Manifest", tb.manifest_sha256)):
        if _record_field(text, rf"^- {field} sha256: `([0-9a-f]{{64}})`$", field) != digest:
            raise ValueError(f"{tb.directory}: {field} sha256 differs from {record}")

    nominal = testbench.load(repo_root / "sim" / experiment)
    campaign = CAMPAIGNS[experiment]
    nominal_record = (nominal.experiment_dir / "records" / f"{campaign['record_id']}.md").read_text()
    points = tb.mc["binding_points"]
    if points != nominal.mc["binding_points"]:
        raise ValueError(f"{slug}: binding points differ from {experiment}")
    if any(tb.checks[name] != nominal.checks[name] for name in campaign["rows"]):
        raise ValueError(f"{slug}: row limits differ from {experiment}")
    n, seed, grid = _record_grid(tb, text)
    _, _, nominal_grid = _record_grid(nominal, nominal_record)
    if {p.seed for p in nominal_grid}.intersection(p.seed for p in grid):
        raise ValueError(f"{slug}: seed range overlaps {experiment}'s")

    manifest_digest, logs = evidence_store.corner_log_manifest(repo_root, slug, record_id)
    labels = {f"{p.corner_id}.log": p.label for p in grid}
    unexpected = logs.keys() - labels.keys()
    if unexpected:
        raise ValueError(f"{slug}: manifest log {min(unexpected)} is outside the recorded grid (N={n})")
    returned = Counter(labels[filename] for filename in logs)
    jobs = list(dict.fromkeys(_FLEET_JOB_RE.findall(text)))
    if not jobs:
        raise ValueError(f"{record}: no fleet jobs")
    pdk_pattern = r"^- PDK: .*? @ open_pdks `([0-9a-f]+)`"
    nominal_pdk = _record_field(nominal_record, pdk_pattern, "nominal open_pdks revision")
    control_pdk = _record_field(text, pdk_pattern, "control open_pdks revision")
    description = (
        f"{cfg['defect'].format(**tb.params)}. The nominal record used open_pdks {nominal_pdk[:8]}. "
        f"The control submitting host reported open_pdks {control_pdk[:8]}."
    )
    if "runner_hash_unavailable" in text:
        description += " The fleet runner's model-library hash was unavailable."

    provenance = {
        "role": "negative_control",
        "for": experiment,
        "experiment": slug,
        "defects": dict(tb.params),
        "description": description,
        "record_id": record_id,
        "record": record.as_posix(),
        "record_sha256": hashlib.sha256(record_bytes).hexdigest(),
        "manifest": manifest.as_posix(),
        "manifest_sha256": manifest_digest,
        "fleet_jobs": jobs,
        "seed": seed,
        "rng": _rng_text(record_id),
        "draws_per_population": n,
        "common_random_numbers": False,
        "corner_matrix": [f"{bp['label']}: {_corner(bp)}" for bp in points],
    }
    return ControlRun(tb, provenance, logs, returned, _result_rows(text))


def _check_recorded_samples(key: str, values: list[float], limits: dict, cells: list[str]) -> None:
    """Compare at the precision mc_report writes, including its small-N row."""
    if not all(type(v) in (int, float) and math.isfinite(v) for v in values):
        raise ValueError(f"{key}: non-finite or non-numeric sample")
    n = len(values)
    if n < 2:
        summary = [str(n), "no data", "", "", "", ""]
    else:
        mean, sigma = statistics.fmean(values), statistics.stdev(values)
        inside = sum(limits["min"] <= v <= limits["max"] for v in values)
        summary = [
            str(n), cliutil.fmt(mean), cliutil.fmt(sigma),
            cliutil.fmt(mean - 3 * sigma), cliutil.fmt(mean + 3 * sigma),
            f"{inside / n * 100:.2f}%",
        ]
    # n, mean, σ, mean−3σ, mean+3σ, limits, empirical yield, verdict.
    if len(cells) != 8 or summary != cells[:5] + [cells[6]]:
        raise ValueError(f"{key}: sample statistics differ from the campaign record")


def _control_measurements(run: ControlRun, values: dict[str, list[float]]) -> list[dict]:
    rows = CAMPAIGNS[run.provenance["for"]]["rows"]
    n = run.provenance["draws_per_population"]
    measurements = []
    for bp in run.tb.mc["binding_points"]:
        label = bp["label"]
        returned = run.returned[label]
        for name, row in rows.items():
            key = f"{name}@{label}"
            if key not in values or key not in run.result_rows:
                raise ValueError(f"{key}: missing measurement in control samples or record")
            samples = values[key]
            if len(samples) > returned:
                raise ValueError(f"{key}: more measured draws than manifest logs")
            limits = _limits(run.tb.checks[name])
            _check_recorded_samples(key, samples, limits, run.result_rows[key])
            measurements.append({
                "name": key,
                "spec_row": row,
                "samples": samples,
                "errored": n - returned,
                "failed_unmeasurable": returned - len(samples),
                "limits": limits,
                "source_corners": [_corner(bp)],
            })
    return measurements


def build_control_set(experiment: str, *, corners_dir: Path | None = None,
                      repo_root: Path = REPO_ROOT) -> dict:
    """Extract measurements only from verified manifest objects for this run."""
    run = _read_control_run(experiment, repo_root)
    prov = run.provenance
    if corners_dir is None:
        corners_dir = run.tb.experiment_dir / "corners"
    logs = evidence_store.verified_log_bytes(
        repo_root, prov["experiment"], prov["record_id"], run.logs, corners_dir / prov["record_id"],
    )
    points = ((Path(name).stem, runner.parse_measurements(data.decode("utf-8"))) for name, data in logs)
    # The live runner excludes an incomplete draw from every row before deriving
    # additional measurements. Its verified log still counts in run.returned.
    measured_points = (
        (stem, values) for stem, values in points if not runner.missing_measurements(run.tb, values)
    )
    loaded = montecarlo.group_samples(run.tb, measured_points)
    values = by_measurement(loaded, CAMPAIGNS[experiment]["rows"])
    return {"provenance": prov, "measurements": _control_measurements(run, values)}


def load_control_set(experiment: str, *, repo_root: Path = REPO_ROOT) -> dict:
    """Verify the committed control against the append-only record, offline."""
    path = control_path(experiment, repo_root)
    doc = json.loads(path.read_text())
    run = _read_control_run(experiment, repo_root)
    for key, value in run.provenance.items():
        if doc["provenance"].get(key) != value:
            raise ValueError(f"{path.name}: {key} differs from the recorded campaign")
    values = {m["name"]: m["samples"] for m in doc["measurements"]}
    if doc["measurements"] != _control_measurements(run, values):
        raise ValueError(f"{path.name}: measurement rows or draw counts differ from the recorded campaign")
    return doc


def _negative_control(control: dict, measurement: dict, experiment: str) -> dict:
    """The `negative_control` block of one nominal measurement: the control's
    own samples and counts for the same binding point, with the defect text."""
    prov = control["provenance"]
    entry = {k: measurement[k] for k in ("samples", "errored", "failed_unmeasurable")}
    entry["description"] = (
        f"Known-bad variant of {experiment} (sim/{prov['experiment']}/, record {prov['record_id']}, "
        f"seed_base {prov['seed']}). {prov['description']}"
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
            measurements.append(
                {
                    "name": key,
                    "spec_row": row,
                    "samples": samples[key],
                    "limits": _limits(check),
                    "source_corners": [_corner(bp)],
                    "negative_control": _negative_control(control_set, control[key], experiment),
                }
            )
    return {
        "provenance": {
            "seed": mc["seed_base"],
            "rng": _rng_text(cfg["record_id"]),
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
    if args.control:
        build, path_for = build_control_set, control_path
        what = "python3 signoff/yield_samples.py --control"
    else:
        build, path_for = build_sample_set, out_path
        what = "python3 signoff/yield_samples.py"
    try:
        documents = [(path_for(exp), render(build(exp))) for exp in CAMPAIGNS]
    except (OSError, ValueError, evidence_store.EvidenceStoreError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    return max(_write_or_check(path, text, args.check, what) for path, text in documents)


if __name__ == "__main__":
    sys.exit(main())
