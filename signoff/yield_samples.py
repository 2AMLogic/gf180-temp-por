#!/usr/bin/env python3
"""Re-express the committed Monte Carlo campaigns as `klt yield` sample sets.

    python3 signoff/yield_samples.py                 # write signoff/evidence/yield/*.samples.json
    python3 signoff/yield_samples.py --check         # fail if the committed sample sets are stale
    python3 signoff/yield_samples.py --control       # write <experiment>-defect.samples.json from the
                                                      # control records' raw logs (fleet worker)
    python3 signoff/yield_samples.py --control --check

T1 item 6 asks for a `klt yield` report per statistical row. Each campaign
exists as an append-only record (``sim/<experiment>/records/<record-id>.md``)
with raw ngspice logs, one per binding point x sample, so nothing is
re-simulated here: this reads those logs through the harness's own parser,
uses the recorded fixed-code PTAT error for both temperature limits,
and writes one sample-set document per campaign in the shape `klt yield`
consumes (`{"measurements": [{"name", samples, limits}]}`).

Where a record keeps its logs decides how its document is built and checked.
A record minted before DR-030 keeps them in git under ``corners/<record-id>/``:
they are read in place, and `--check` re-derives the document from them byte
for byte. A record minted under DR-030 keeps them in the artifact store and
cites a manifest (``manifests/artifacts/<experiment>-<record-id>.manifest.json``):
the document is built from manifest-verified bytes on a fleet worker (a run's
own staging tree serves, so the producing host fetches nothing), and `--check`
verifies the source measurements against the record -- n, mean, sigma,
three-sigma bounds and empirical yield at the original limits and printed
precision, draw counts against the manifest's log list, and provenance
against the record. The additional code-32 row reuses those verified draws
with the stretch limits. CI needs no broker. The document
must also be, byte for byte, what the builder writes for those samples. Each POR draw
must also satisfy hysteresis = rise - fall, which ties its three samples to one
index. The seed and
the draw count are read from the record, never from ``tb.json``: ``run_mc.py``
takes ``--n`` and ``--seed-base`` overrides, and the record is what ran.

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
from collections.abc import Callable, Iterable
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
        # Predates DR-031, like its control below: audited against the exact
        # committed deck it ran, and barred from citation until #453.
        "archived_deck_commit": "f757119f3a3a2b1d523781629c4b93e169fd2688",
        # Direct measurements. The wave-1 strap also faces the tighter trim limit.
        "rows": {
            "terr_untrim_c": "temp-accuracy-untrimmed",
        },
    },
    "por-threshold-mc": {
        "record_id": "20261228-190838-71e6e28",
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
_PDK_RE = r"^- PDK: .*? @ open_pdks `([0-9a-f]+)`"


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
# reading a recorded campaign
# ---------------------------------------------------------------------------


def control_path(experiment: str, repo_root: Path = REPO_ROOT) -> Path:
    """The committed sample set of ``experiment``'s negative control."""
    return _yield_dir(repo_root) / f"{CONTROLS[experiment]['experiment']}.samples.json"


def sample_path(experiment: str, repo_root: Path = REPO_ROOT) -> Path:
    """The committed sample set of ``experiment``'s nominal campaign."""
    return _yield_dir(repo_root) / f"{experiment}.samples.json"


def _yield_dir(repo_root: Path) -> Path:
    return repo_root / OUT_DIR.relative_to(REPO_ROOT)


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
class CampaignRun:
    """One recorded campaign, read back from its append-only record: the
    testbench it ran, the provenance its record states, the corner logs its
    artifact manifest lists (``None`` for a record whose logs are committed
    under ``corners/<record-id>/``), how many logs came back per binding
    point, and the record's Result table."""

    tb: testbench.Testbench
    provenance: dict
    logs: dict[str, dict] | None
    returned: Counter[str]
    result_rows: dict[str, list[str]]

    @property
    def stored(self) -> bool:
        return self.logs is not None


def _stored(repo_root: Path, slug: str, record_id: str) -> bool:
    """Whether ``record_id``'s raw logs live in the artifact store.

    Decided by the record alone: a record minted under DR-030 cites its
    manifest and keeps nothing under ``corners/``, a record from before it
    cites none and commits its logs there. A cited manifest is then required,
    so a checkout missing it fails rather than reading whatever logs sit
    locally. A local copy of a stored record's logs (a run's own staging tree,
    a fetched cache) is only ever a verified stand-in for the manifest's
    objects.
    """
    record = repo_root / "sim" / slug / "records" / f"{record_id}.md"
    return f"`{evidence_store.manifest_relpath(slug, record_id).as_posix()}`" in record.read_text()


def _netlist_digest(tb, slug: str, record_id: str, repo_root: Path) -> str:
    """The deck digest ``record_id`` must cite: the live deck, or an archived one.

    A record marked with ``archived_deck_commit`` may be reproduced for audit,
    but it must never supply a current yield citation.
    """
    experiment, cfg = next(
        ((name, cfg)
         for table in (CAMPAIGNS, CONTROLS)
         for name, cfg in table.items()
         if cfg.get("experiment", name) == slug and cfg["record_id"] == record_id),
        (slug, {}),
    )
    if "archived_deck_commit" not in cfg:
        return tb.netlist_sha256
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
    gaps = {entry["id"] for entry in signoff["spec_rows"]["6"] if entry.get("gap")}
    citations = signoff["evidence"].get("6", [])
    archived_report = (repo_root / "signoff/evidence/yield" / f"{experiment}.yield.json").resolve()
    if not rows <= gaps or any(
        not isinstance(entry, dict) or
        rows.intersection(entry.get("rows", [])) or
        (repo_root / entry.get("file", "")).resolve() == archived_report
        for entry in citations
    ):
        raise ValueError(f"{experiment}: archived record requires declared yield gaps")
    relative = tb.netlist.relative_to(repo_root.resolve()).as_posix()
    try:
        archived = subprocess.check_output(
            ["git", "show", f"{cfg['archived_deck_commit']}:{relative}"],
            cwd=repo_root, stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"{slug}: archived deck unavailable") from exc
    return hashlib.sha256(archived).hexdigest()


def _read_campaign(slug: str, record_id: str, repo_root: Path) -> CampaignRun:
    """Read ``sim/<slug>/records/<record_id>.md`` as the campaign it records.

    The record is the authority on what ran: its testbench and manifest
    digests must match the testbench on disk, and its N and seed base -- not
    ``tb.json``'s defaults -- place every log the run should have produced. A
    record whose logs are in the artifact store (DR-030) also names its
    manifest; its listed corner logs must each be one the recorded grid
    accounts for, and its fleet jobs are part of the provenance.
    """
    record = Path("sim") / slug / "records" / f"{record_id}.md"
    record_bytes = (repo_root / record).read_bytes()
    text = record_bytes.decode("utf-8")
    tb = testbench.load(repo_root / "sim" / slug)
    netlist_digest = _netlist_digest(tb, slug, record_id, repo_root)

    for field, digest in (("Testbench netlist", netlist_digest), ("Manifest", tb.manifest_sha256)):
        if _record_field(text, rf"^- {field} sha256: `([0-9a-f]{{64}})`$", field) != digest:
            raise ValueError(f"{tb.directory}: {field} sha256 differs from {record}")

    n, seed, grid = _record_grid(tb, text)
    provenance = {
        "seed": seed,
        "rng": _rng_text(record_id),
        "draws_per_population": n,
        "common_random_numbers": False,
        "corner_matrix": [f"{bp['label']}: {_corner(bp)}" for bp in tb.mc["binding_points"]],
    }
    logs = None
    returned: Counter[str] = Counter()
    if _stored(repo_root, slug, record_id):
        manifest = evidence_store.manifest_relpath(slug, record_id)
        manifest_digest, logs = evidence_store.corner_log_manifest(repo_root, slug, record_id)
        labels = {f"{p.corner_id}.log": p.label for p in grid}
        unexpected = logs.keys() - labels.keys()
        if unexpected:
            raise ValueError(f"{slug}: manifest log {min(unexpected)} is outside the recorded grid (N={n})")
        returned = Counter(labels[filename] for filename in logs)
        jobs = list(dict.fromkeys(_FLEET_JOB_RE.findall(text)))
        if not jobs:
            raise ValueError(f"{record}: no fleet jobs")
        provenance.update(
            role="nominal",
            record_id=record_id,
            record=record.as_posix(),
            record_sha256=hashlib.sha256(record_bytes).hexdigest(),
            manifest=manifest.as_posix(),
            manifest_sha256=manifest_digest,
            fleet_jobs=jobs,
        )
    return CampaignRun(tb, provenance, logs, returned, _result_rows(text))


def _verified_samples(run: CampaignRun, repo_root: Path, *, corners_dir: Path | None = None) -> dict[str, list[montecarlo.LoadedSample]]:
    """Extract measurements only from verified manifest objects for this run."""
    slug, record_id = run.tb.experiment, run.provenance["record_id"]
    if corners_dir is None:
        corners_dir = run.tb.experiment_dir / "corners"
    logs = evidence_store.verified_log_bytes(
        repo_root, slug, record_id, run.logs, corners_dir / record_id,
    )
    points = ((Path(name).stem, runner.parse_measurements(data.decode("utf-8"))) for name, data in logs)
    # The live runner excludes an incomplete draw from every row before deriving
    # additional measurements. Its verified log still counts in run.returned.
    measured_points = (
        (stem, values) for stem, values in points if not runner.missing_measurements(run.tb, values)
    )
    return montecarlo.group_samples(run.tb, measured_points)


def _check_recorded_samples(key: str, values: list[float], limits: dict, cells: list[str]) -> None:
    """Compare at the precision mc_report writes, including its small-N row."""
    if not all(type(v) in (int, float) and math.isfinite(v) for v in values):
        raise ValueError(f"{key}: non-finite or non-numeric sample")
    stats = montecarlo.summarize_values(values, limits["min"], limits["max"])
    if stats["n"] < 2:
        summary = [str(stats["n"]), "no data", "", "", "", ""]
    else:
        summary = [
            str(stats["n"]), cliutil.fmt(stats["mean"]), cliutil.fmt(stats["stdev"]),
            cliutil.fmt(stats["sigma3_lo"]), cliutil.fmt(stats["sigma3_hi"]),
            f"{stats['empirical_yield'] * 100:.2f}%",
        ]
    # n, mean, σ, mean−3σ, mean+3σ, limits, empirical yield, verdict.
    if len(cells) != 8 or summary != cells[:5] + [cells[6]]:
        raise ValueError(f"{key}: sample statistics differ from the campaign record")


#: Hysteresis is logged beside the two thresholds it is the difference of; this
#: covers the rounding of all three at the logs' printed precision (mV).
_HYSTERESIS_TOL_MV = 2e-3


def _check_pairing(run: CampaignRun, experiment: str, values: dict[str, list[float]]) -> None:
    """Hold each POR draw to ``v_hys_mv == (rise - fall) * 1000``.

    Per-row statistics survive a reordering of samples, so they cannot show
    that the three values at one index come from the same transient.
    """
    if experiment != "por-threshold-mc":
        return
    for bp in run.tb.mc["binding_points"]:
        label = bp["label"]
        draws = zip(*(values[f"{name}@{label}"] for name in ("vpor_rise_v", "vpor_fall_v", "v_hys_mv")))
        for index, (rise, fall, hys) in enumerate(draws):
            if abs((rise - fall) * 1e3 - hys) > _HYSTERESIS_TOL_MV:
                raise ValueError(f"{label}: draw {index} is not one transient (hysteresis != rise - fall)")


def _draw_counts(run: CampaignRun, key: str, label: str, samples: list[float], limits: dict) -> dict:
    """The recorded draw accounting of one measurement of a stored campaign.

    Only a draw absent from the manifest is ``errored``; a log that came back
    without every measurement is ``failed_unmeasurable`` for each row it
    would have fed, and the samples must reproduce the record's own row.
    """
    _check_recorded_samples(key, samples, limits, run.result_rows[key])
    returned = run.returned[label]
    if len(samples) > returned:
        raise ValueError(f"{key}: more measured draws than manifest logs")
    return {
        "errored": run.provenance["draws_per_population"] - returned,
        "failed_unmeasurable": returned - len(samples),
    }


def _check_provenance(committed: dict, expected: dict, what: str) -> None:
    for key, value in expected.items():
        if committed.get(key) != value:
            raise ValueError(f"{what}: {key} differs from the recorded campaign")
    if set(committed) != set(expected):
        raise ValueError(f"{what}: provenance fields differ from the recorded campaign")


def _check_document(
    what: str, text: str, doc: dict, run: CampaignRun, experiment: str,
    build_measurements: Callable[[dict[str, list[float]]], list[dict]],
) -> dict:
    """Verify a committed set against its recorded campaign, offline.

    ``build_measurements`` rebuilds the expected rows from the committed
    samples. The set is held to the exact text the builder writes for it,
    because value equality lets through what ``klt yield`` rejects: an extra
    top-level key (``corners`` makes it read a simulation report) or a float
    where it requires an integer (``1400.0 == 1400``).
    """
    _check_provenance(doc["provenance"], run.provenance, what)
    values = {m["name"]: m["samples"] for m in doc["measurements"]}
    measurements = build_measurements(values)
    if doc["measurements"] != measurements:
        raise ValueError(f"{what}: measurement rows or draw counts differ from the recorded campaign")
    _check_pairing(run, experiment, values)
    if text != render({"provenance": run.provenance, "measurements": measurements}):
        raise ValueError(f"{what}: not the document the builder writes for the recorded campaign")
    return doc


# ---------------------------------------------------------------------------
# negative control: the committed hand-off from the known-bad campaigns
# ---------------------------------------------------------------------------


def _read_control_run(experiment: str, repo_root: Path) -> CampaignRun:
    cfg = CONTROLS[experiment]
    slug, record_id = cfg["experiment"], cfg["record_id"]
    run = _read_campaign(slug, record_id, repo_root)
    if not run.stored:
        raise ValueError(f"sim/{slug}/records/{record_id}.md: a control's raw logs must be stored with a manifest")
    record = (repo_root / run.provenance["record"]).read_text()

    nominal = testbench.load(repo_root / "sim" / experiment)
    campaign = CAMPAIGNS[experiment]
    nominal_record = (nominal.experiment_dir / "records" / f"{campaign['record_id']}.md").read_text()
    points = run.tb.mc["binding_points"]
    if points != nominal.mc["binding_points"]:
        raise ValueError(f"{slug}: binding points differ from {experiment}")
    limit_checks = set(campaign["rows"])
    if experiment == "temp-accuracy-mc":
        limit_checks.add("terr_trim_c")
    if any(run.tb.checks[name] != nominal.checks[name] for name in limit_checks):
        raise ValueError(f"{slug}: row limits differ from {experiment}")
    _, _, nominal_grid = _record_grid(nominal, nominal_record)
    if {p.seed for p in nominal_grid}.intersection(p.seed for p in _record_grid(run.tb, record)[2]):
        raise ValueError(f"{slug}: seed range overlaps {experiment}'s")

    nominal_pdk = _record_field(nominal_record, _PDK_RE, "nominal open_pdks revision")
    control_pdk = _record_field(record, _PDK_RE, "control open_pdks revision")
    # A matching host revision says nothing about the models a fleet runner
    # read, so a nominal run that could not identify them is described as such.
    nominal_unidentified = "runner_hash_unavailable" in nominal_record
    nominal_said = "submitting host reported" if nominal_unidentified else "record used"
    description = (
        f"{cfg['defect'].format(**run.tb.params)}. The nominal {nominal_said} open_pdks {nominal_pdk[:8]}. "
        f"The control submitting host reported open_pdks {control_pdk[:8]}."
    )
    if "runner_hash_unavailable" in record:
        runs = " for the nominal or control runs" if nominal_unidentified else ""
        description += f" The fleet runner's model-library hash was unavailable{runs}."

    # The control's own identity first, then its record and run, then what it
    # shares with the nominal: the order the committed hand-off has always had.
    # A control is not the nominal campaign the record reader took it for.
    read = run.provenance
    run.provenance = {
        "role": "negative_control",
        "for": experiment,
        "experiment": slug,
        "defects": dict(run.tb.params),
        "description": description,
        **{k: read[k] for k in ("record_id", "record", "record_sha256", "manifest", "manifest_sha256", "fleet_jobs")},
        **{k: read[k] for k in ("seed", "rng", "draws_per_population", "common_random_numbers", "corner_matrix")},
    }
    return run


def _campaign_measurements(run: CampaignRun, values: dict[str, list[float]], experiment: str) -> list[dict]:
    """Use the same recorded measurements and spec limits for both campaigns."""
    measurements = []
    for bp in run.tb.mc["binding_points"]:
        label = bp["label"]
        for name, row in CAMPAIGNS[experiment]["rows"].items():
            key = f"{name}@{label}"
            if key not in values or key not in run.result_rows:
                raise ValueError(f"{key}: missing measurement in samples or record")
            limits = _limits(run.tb.checks[name])
            measurement = {"name": key, "spec_row": row, "samples": values[key]}
            if run.stored:
                measurement.update(_draw_counts(run, key, label, values[key], limits))
            measurement.update(limits=limits, source_corners=[_corner(bp)])
            measurements.append(measurement)
            if name == "terr_untrim_c":
                # The archived DUT straps code 32. Its PTAT / K0 - T reading
                # serves both limits. terr_trim_c supplies only the stretch
                # limits: its per-die gain and signed half-step are model terms.
                measurements.append({
                    **measurement,
                    "name": f"terr_code32_c@{label}",
                    "spec_row": "temp-accuracy-trimmed",
                    # Read from the model check, which is no longer graded here,
                    # because it is what records the stretch limit.
                    "limits": _limits(run.tb.checks["terr_trim_c"]),
                })
    return measurements


def build_control_set(experiment: str, *, corners_dir: Path | None = None,
                      repo_root: Path = REPO_ROOT) -> dict:
    """Extract measurements only from verified manifest objects for this run."""
    run = _read_control_run(experiment, repo_root)
    loaded = _verified_samples(run, repo_root, corners_dir=corners_dir)
    values = by_measurement(loaded, CAMPAIGNS[experiment]["rows"])
    return {"provenance": run.provenance, "measurements": _campaign_measurements(run, values, experiment)}


def load_control_set(experiment: str, *, repo_root: Path = REPO_ROOT) -> dict:
    """Verify the committed control against the append-only record, offline."""
    path = control_path(experiment, repo_root)
    text = _read_exact(path)
    doc = json.loads(text)
    run = _read_control_run(experiment, repo_root)
    return _check_document(
        path.name, text, doc, run, experiment,
        lambda values: _campaign_measurements(run, values, experiment),
    )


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


def _nominal_measurements(run: CampaignRun, values: dict[str, list[float]], control_set: dict, experiment: str) -> list[dict]:
    control = {m["name"]: m for m in control_set["measurements"]}
    measurements = _campaign_measurements(run, values, experiment)
    for measurement in measurements:
        measurement["negative_control"] = _negative_control(control_set, control[measurement["name"]], experiment)
    return measurements


def build_sample_set(experiment: str) -> dict:
    run = _read_campaign(experiment, CAMPAIGNS[experiment]["record_id"], REPO_ROOT)
    rows = CAMPAIGNS[experiment]["rows"]
    if run.stored:
        loaded = _verified_samples(run, REPO_ROOT)
    else:
        loaded = montecarlo.load_samples(run.tb, CAMPAIGNS[experiment]["record_id"])
    values = by_measurement(loaded, rows)
    control_set = load_control_set(experiment)
    return {
        "provenance": run.provenance,
        "measurements": _nominal_measurements(run, values, control_set, experiment),
    }


def load_sample_set(experiment: str, *, repo_root: Path = REPO_ROOT) -> dict:
    """Verify a stored campaign's committed sample set against its record, offline.

    The committed samples stand in for raw logs that live in the artifact
    store, so each row must reproduce the record's own Result row at the
    record's printed precision and account for every draw the manifest
    lists, and the provenance must be what the record states.
    """
    path = sample_path(experiment, repo_root)
    text = _read_exact(path)
    doc = json.loads(text)
    run = _read_campaign(experiment, CAMPAIGNS[experiment]["record_id"], repo_root)
    if not run.stored:
        raise ValueError(f"{path.name}: {experiment}'s record keeps its logs in git; re-derive the set from them")
    return _check_document(
        path.name, text, doc, run, experiment,
        lambda values: _nominal_measurements(
            run, values, load_control_set(experiment, repo_root=repo_root), experiment),
    )


def render(doc: dict) -> str:
    return json.dumps(doc, indent=1) + "\n"


def _read_exact(path: Path) -> str:
    """The file's text with its line endings as stored: ``read_text`` turns
    CRLF into LF, which would hide that from an exact-text comparison."""
    return path.read_bytes().decode("utf-8")


def _write_or_check(path: Path, text: str, check: bool, what: str) -> int:
    rel = path.relative_to(REPO_ROOT)
    if not check:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        print(f"wrote {rel}")
        return 0
    if not path.is_file() or _read_exact(path) != text:
        print(f"FAIL {rel} is stale; re-run {what}")
        return 1
    print(f"ok   {rel}")
    return 0


def check_sample_set(experiment: str) -> int:
    """Offline: a stored record's set is verified against its record; one
    whose logs are committed is re-derived from them byte for byte."""
    path = sample_path(experiment)
    if _stored(REPO_ROOT, experiment, CAMPAIGNS[experiment]["record_id"]):
        load_sample_set(experiment, repo_root=REPO_ROOT)
        print(f"ok   {path.relative_to(REPO_ROOT)}")
        return 0
    return _write_or_check(path, render(build_sample_set(experiment)), True, "python3 signoff/yield_samples.py")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="fail if committed sample sets differ")
    parser.add_argument("--control", action="store_true",
                        help="build the <experiment>-defect.samples.json documents from the control "
                             "records' raw logs (needs the artifact store) instead of the sample sets")
    args = parser.parse_args(argv)
    try:
        if args.control:
            documents = [(control_path(exp), render(build_control_set(exp))) for exp in CAMPAIGNS]
            return max(_write_or_check(path, text, args.check, "python3 signoff/yield_samples.py --control")
                       for path, text in documents)
        if args.check:
            return max(check_sample_set(exp) for exp in CAMPAIGNS)
        documents = [(sample_path(exp), render(build_sample_set(exp))) for exp in CAMPAIGNS]
        return max(_write_or_check(path, text, False, "python3 signoff/yield_samples.py") for path, text in documents)
    except (OSError, ValueError, KeyError, evidence_store.EvidenceStoreError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
