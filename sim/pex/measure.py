#!/usr/bin/env python3
"""`klt pex --measure-command` driver for temp_por_top or one of its cells.

    klt pex layout/cells/temp_por_top.gds --deck gf180mcu --pdk gf180mcuD \\
        --pins VDD,VSS,PTAT,CTAT,RESETn --rename-declared-pins \\
        --reference-netlist design/netlist/temp_por_top.spice \\
        --measure-command 'python3 sim/pex/measure.py --stage-root DIR slug...'

`--cell NAME` points the same driver at a cell-level DUT (`temp_core`,
`por_output_chain`): the DUT subcircuit, its pin order and the LVS request come
from that cell, and nothing else changes. The default is `temp_por_top`.

`--print-pins` prints `--cell`'s schematic pin order as the `--pins` value
above, comma-separated, and exits before any measurement setup:

    python3 sim/pex/measure.py --cell temp_por_top --print-pins

`sim/pex/run_pex.sh` takes `klt pex --pins` from here, so the extraction and
the extracted leg's header (patch 1 below) read one port list: the schematic's.

`klt pex` runs this twice (schematic leg, extracted leg), appending the
netlist under measurement as the last argument. For each slug it swaps that
netlist in as `dut.spice` of the staged `klt sim` requests
(`sim/pex/build_requests.py`) and submits them with `klt sim`, honouring
`$KLT_SIM_BACKEND` (set by `klt pex --backend`). It never runs ngspice itself.
The measurement document it prints is the `klt sim` responses' corners,
corner ids prefixed with the slug.

A retry can reuse completed requests after an interruption or fleet refusal:
with `PEX_REPORT_CACHE` naming a directory (`run_pex.sh` sets one under its
scratch), each validated report is keyed on the staged files, the resolved
PDK model library and its dependencies, the backend and the client version.
A cache hit rechecks the report. Fleet hits print the original job IDs.
Local hits also bind the ngspice binary and the staged netlist closure.
For local runs the driver pins the harness-selected PDK in the working copy
of the request, including when the cache is disabled.

THE EXTRACTED LEG IS PATCHED -- these are the whole of the edits, and they are
needed because klt's gf180mcu deck extracts devices that the PDK models do not
accept as written:

1. The `.SUBCKT <cell>` header lists the same pins in the schematic's
   order (the stimulus instantiates the DUT positionally).
2. Each extracted `Q... bjt` card (the deck has one generic bipolar class and
   cannot name the PDK device) becomes `XQ... c b e <model>`, the model the
   schematic uses (`pnp_10p00x10p00` today), after checking `AE` is the emitter
   area that model's name states (`lvs_reference.emitter_area_um2`; `AE=100P`
   for 10 um x 10 um).
3. The Nwell / bipolar-base nets that `klt pex` reports under
   `body_bias.unbiased_nets` (and the bipolar base nets) have no DC path in
   the extraction. Each gets a 0 V source to the net the schematic puts that
   well on -- `layout/postlayout.py:body_ties()`, derived from the golden
   reference -- with the layout net found through a `klt lvs` net
   correspondence. A well the compare has merged into its target has no net
   of its own to tie: the merge says the drawn taps tie it (every well of the
   committed GDS since #532), so it is reported and skipped. The tie list is
   printed to stderr.

`klt pex` still reports `body_bias.status` for the *unpatched* extraction; the
ties here are what make the comparison simulable, not a claim that the drawn
layout biases those wells.

The SPICE and LVS primitives this needs are `layout/`'s, not copies of them:
the `.subckt` port list (`lvs_reference.subckt_ports`), the key every join
against a `klt lvs` correspondence goes through on both sides
(`postlayout.correspondence_key`), and the substrate net and emitter area
(`lvs_reference`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "layout"))
sys.path.insert(0, str(REPO / "sim"))

NO_VALUE = frozenset({"measurement", "derived_input_unavailable"})

import lvs_reference  # noqa: E402  (layout/lvs_reference.py)
import postlayout  # noqa: E402  (layout/postlayout.py)
from harness import klt_batch  # noqa: E402
from harness.pdk import Pdk, PdkNotFound, find_pdk  # noqa: E402


def die(msg: str) -> "NoReturn":  # noqa: F821
    print(f"measure.py: {msg}", file=sys.stderr)
    raise SystemExit(2)


def warn(msg: str) -> None:
    """Report a cache miss the operator should see although the run succeeds.

    `klt pex` captures this process's stderr and drops it unless the command
    fails, so `run_pex.sh` names a FIFO in `PEX_WARNINGS` that it copies to its
    own stderr. Unless that is a FIFO with a reader, the message goes to stderr.
    Each leg submits every request, so the leg is named when `klt pex` gives one.
    """
    side = os.environ.get("KLT_PEX_SIDE")
    if side:
        msg = f"{side} leg: {msg}"
    fifo = os.environ.get("PEX_WARNINGS")
    if fifo:
        try:
            # O_NONBLOCK: fail instead of hanging if the launcher is gone.
            with open(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK), "w") as out:
                if stat.S_ISFIFO(os.fstat(out.fileno()).st_mode):
                    print(msg, file=out)
                    return
        except OSError:
            pass
    print(msg, file=sys.stderr)


def logical_cards(text: str) -> list[list[str]]:
    """Physical lines grouped so a `+` continuation stays with its card."""
    groups: list[list[str]] = []
    for line in text.splitlines():
        if line.startswith("+") and groups:
            groups[-1].append(line)
        else:
            groups.append([line])
    return groups


def schematic_pins(cell: str) -> list[str]:
    """Pin order of `.subckt <cell>` in the schematic (the stimulus is positional)."""
    text = (REPO / "design" / "netlist" / f"{cell}.spice").read_text()
    try:
        ports = lvs_reference.subckt_ports(text, cell)
    except lvs_reference.ReferenceError as exc:
        die(f"no `.subckt {cell}` in design/netlist/{cell}.spice ({exc})")
    if not ports:
        die(f"`.subckt {cell}` in design/netlist/{cell}.spice has no ports")
    return ports


def lvs_correspondence(klt: str, cell: str) -> dict[str, str]:
    """reference net, as `postlayout.correspondence_key` spells it -> layout
    net, from `klt lvs` on the cell."""
    req = REPO / "layout" / "cells" / f"{cell}.lvs.json"
    proc = subprocess.run([klt, "lvs", str(req), "--format", "json"],
                          capture_output=True, text=True)
    try:
        doc = json.loads(proc.stdout)
    except json.JSONDecodeError:
        die(f"klt lvs gave no JSON: {proc.stderr[-400:]}")
    if doc.get("status") != "match":
        die(f"klt lvs status {doc.get('status')!r}, expected match")
    return {postlayout.correspondence_key(e["reference"]): e["layout"]
            for e in doc["net_correspondence"]}


def patch_extracted(text: str, klt: str, cell: str) -> tuple[str, list[str]]:
    sch_pins = schematic_pins(cell)
    ties = {k: v for k, v in postlayout.body_ties(cell).items()
            if k != lvs_reference.SUBSTRATE_NET}
    expected_model = postlayout.bipolar_model(cell)
    expected_ae = (None if expected_model is None
                   else f"{lvs_reference.emitter_area_um2(expected_model):.10g}P")
    ref_to_layout = lvs_correspondence(klt, cell)

    def layout_net(ref_name: str) -> str:
        key = postlayout.correspondence_key(ref_name)
        if key in ("VDD", "VSS"):
            return key
        if key not in ref_to_layout:
            die(f"no layout net corresponds to {ref_name} ({key})")
        return ref_to_layout[key]

    out: list[str] = []
    seen_header = False
    bjt_count = 0
    bjt_bases: list[str] = []
    tie_lines: list[str] = []
    report: list[str] = []
    for card in logical_cards(text):
        head = card[0]
        if re.match(rf"^\.subckt\s+{re.escape(cell)}\b", head, re.I):
            pins = " ".join(c.lstrip("+").strip() for c in card).split()[2:]
            if sorted(p.upper() for p in pins) != sorted(p.upper() for p in sch_pins):
                die(f"extracted pin set {pins} != schematic {sch_pins}")
            card = [f".SUBCKT {cell} " + " ".join(sch_pins)]
            seen_header = True
        elif re.match(r"^q", head, re.I):
            joined = " ".join(c.lstrip("+").strip() for c in card)
            if expected_model is None:
                die(f"bipolar card extracted but the schematic has none: {joined[:160]}")
            m = re.match(r"^(Q\S*)\s+(\S+)\s+(\S+)\s+(\S+)\s+bjt\s+(.*)$", joined, re.I)
            if not m or not re.search(rf"\bAE={expected_ae}\b", m.group(5), re.I):
                die(f"unexpected bipolar card (need `bjt` with AE={expected_ae}): "
                    f"{joined[:160]}")
            name, c, b, e, _rest = m.groups()
            bjt_bases.append(b)
            card = [f"X{name} {c} {b} {e} {expected_model} m=1"]
            bjt_count += 1
        elif re.match(r"^\.ends\b", head, re.I) and seen_header and not tie_lines:
            for key, target in sorted(ties.items()):
                if postlayout.correspondence_key(key) not in ref_to_layout:
                    # No layout net of its own: the compare (required `match`
                    # above) merged this well into its target net, so the drawn
                    # taps tie it and no source is needed -- whichever net that
                    # is (xtemp.NW2 sits on xtemp.NT, not a rail). The target
                    # must itself be a net the layout has.
                    if (postlayout.correspondence_key(target) not in ("VDD", "VSS")
                            and postlayout.correspondence_key(target) not in ref_to_layout):
                        die(f"{key} has no layout net and target {target} is not a layout net")
                    report.append(f"{key}: no net of its own in the layout (merged into {target})")
                    continue
                well = layout_net(key)
                tgt = layout_net(target)
                tie_lines.append(f"Vtie_{len(tie_lines)} {well} {tgt} 0")
                report.append(f"{key}: {well} -> {target} ({tgt})")
            out.extend(tie_lines)
        out.extend(card)
    if not seen_header:
        die(f"no `.SUBCKT {cell}` in the extracted netlist")
    if expected_model and bjt_count == 0:
        die("no bipolar cards found in the extracted netlist")
    tied = {line.split()[1] for line in tie_lines}
    for b in bjt_bases:
        if b not in tied and not re.match(r"^VSS(__t\d+)?$", b):
            die(f"bipolar base {b} is neither a tied well nor on the VSS net")
    if bjt_count:
        report.append(f"{bjt_count} bipolar cards -> {expected_model}")
    return "\n".join(out) + "\n", report


def harness_errors(corner: dict) -> list[dict]:
    """Error diagnostics that are not a measurement yielding no value.

    A `.meas` that never crosses (`measurement`) and a derived row left
    ungraded because such a measurement is its input
    (`derived_input_unavailable`) are results of the deck under test, which
    klt pex compares across the two legs; every other error is the harness.
    """
    return [d for d in corner.get("diagnostics") or []
            if d.get("severity") == "error" and d.get("code") not in NO_VALUE]


def submit(cmd: list[str], backend: str | None, name: str) -> dict:
    """Run one staged `klt sim` request and return its report."""
    # the spot quota is shared with CI: on a capacity refusal wait and
    # retry (bounded; never fall back to a local grid)
    deadline = time.monotonic() + float(os.environ.get("PEX_WAIT_FOR_CAPACITY", "3600"))
    delay = 30.0
    while True:
        proc = subprocess.run(cmd, capture_output=True, text=True)
        out_text = proc.stdout + proc.stderr
        if backend == "batch" and ("batch_no_capacity" in out_text
                                   or "batch_concurrency_cap" in out_text):
            if time.monotonic() + delay < deadline:
                print(f"{name}: fleet at capacity; retrying in {delay:.0f}s", file=sys.stderr)
                time.sleep(delay)
                delay = min(delay * 2, 300.0)
                continue
        break
    try:
        doc = json.loads(proc.stdout)
    except json.JSONDecodeError:
        die(f"klt sim on {name} gave no JSON (rc={proc.returncode}): {proc.stderr[-600:]}")
    if "error" in doc and "corners" not in doc:
        die(f"klt sim on {name}: {json.dumps(doc['error'])[:600]}")
    if backend == "batch" and not (doc.get("environment") or {}).get("remote"):
        die(f"{name}: report carries no environment.remote -- not executed on the fleet")
    return doc


def report_cache() -> Path | None:
    """Directory keeping this host's earlier attempts' reports
    (`PEX_REPORT_CACHE`), or None to submit every request."""
    d = os.environ.get("PEX_REPORT_CACHE")
    return Path(d) if d else None


def client_version(klt: str) -> str:
    proc = subprocess.run([klt, "--version"], capture_output=True, text=True)
    return (proc.stdout.strip() or proc.stderr.strip() or "unknown").removeprefix("klt ").splitlines()[0]


def model_library_digest(entry: Path) -> str | None:
    """Fingerprint the installed library and every file its sections can load."""
    digest = hashlib.sha256()
    seen: set[Path] = set()
    try:
        root = entry.parent.resolve(strict=True)
        pending = [root / entry.name]
        while pending:
            reference = pending.pop()
            path = reference.resolve(strict=True)
            if path.parent != reference.parent.resolve(strict=True):
                raise ValueError(f"library file redirects to another directory: {reference}")
            if path in seen:
                continue
            name = path.relative_to(root)
            data = path.read_bytes()
            seen.add(path)
            digest.update(str(name).encode() + b"\0" + hashlib.sha256(data).digest())
            for card in logical_cards(data.decode()):
                line = card[0].strip()
                directive = line.split(maxsplit=1)[0].lower() if line else ""
                if directive not in (".include", ".inc", ".lib"):
                    continue
                if len(card) != 1 or "\\" in line:
                    raise ValueError(f"unsupported library directive in {path}: {line}")
                fields = shlex.split(line)
                if directive == ".lib" and len(fields) == 2 and re.fullmatch(r"[\w.-]+", fields[1]):
                    continue  # Section declaration. External .lib cards also name a file.
                want = 3 if directive == ".lib" else 2
                if len(fields) != want:
                    raise ValueError(f"unsupported library directive in {path}: {line}")
                target = fields[1]
                if not target or any(char in target for char in "$~"):
                    raise ValueError(f"unresolved library path in {path}: {line}")
                pending.append(path.parent / target)
    except (OSError, RuntimeError, ValueError) as exc:
        warn(f"{entry}: skipping report cache: {exc}")
        return None
    return digest.hexdigest()


def report_key(work: Path, backend: str, version: str, model_digest: str) -> str:
    """Bind the staged files to the runner configuration and the local model bytes."""
    h = hashlib.sha256()
    staged = sorted(p for p in work.rglob("*") if p.is_file()
                    and p.name != "report.json" and "klt" not in p.relative_to(work).parts)
    for f in staged:
        h.update(str(f.relative_to(work)).encode())
        h.update(b"\0")
        h.update(f.read_bytes())
        h.update(b"\0")
    h.update(f"{backend}|{version}|{model_digest}".encode())
    return h.hexdigest()


def bind_request_pdk(req: dict, work: Path) -> Pdk | None:
    """Resolve the staged PDK and pin that install for local execution."""
    backend = req.get("backend")
    models = req.get("models")
    if backend not in ("local", "batch") or not models:
        return None
    if backend == "local" and models.keys() != {"pdk", "lib"}:
        # A custom model declaration (e.g. an explicit pdk_root) belongs to
        # klt. Only bind and cache the model selection emitted by build_requests.
        return None
    try:
        pdk = find_pdk(models["pdk"])
    except PdkNotFound as exc:
        die(str(exc))
    if pdk.variant != models["pdk"] or pdk.path / models["lib"] != pdk.model_lib:
        die(f"{work.name}: staged models {models} differ from {pdk.model_lib}")
    if backend == "local":
        # klt does not consult GF180_PDK_PATH. Embed the selected root in the
        # request passed to klt and hashed for lookup, even on a cache hit.
        models["pdk_root"] = str(pdk.path.parent.resolve())
    return pdk


def local_engine_digest(req: dict, work: Path) -> str | None:
    """Hash the same executable klt resolves for this staged request."""
    options = req.get("options") or {}
    if not isinstance(options, dict):
        return None
    selected = options.get("ngspice_binary")
    if selected in (None, ""):
        selected = os.environ.get("KLT_NGSPICE_BINARY") or "ngspice"
    if not isinstance(selected, str):
        return None
    if os.path.dirname(selected):
        # klt anchors explicit paths at the directory of request.json.
        selected = str(work.absolute() / os.path.expanduser(os.path.expandvars(selected)))
    try:
        binary = shutil.which(selected)
        if binary is not None:
            data = Path(binary).read_bytes()
            # A launcher script's digest cannot identify the build it runs.
            if not data.startswith(b"#!"):
                return hashlib.sha256(data).hexdigest()
    except (OSError, ValueError):
        pass
    return None


def local_report_matches(doc: dict, work: Path, version: str, engine_digest: str,
                         model_lib: Path) -> bool:
    """Require the named engine, model and both staged SPICE inputs.

    A netlist outside the checkout (the default scratch) is recorded as
    ``{"path": null, "scope": "external"}``, so the closure is compared by
    digest alone: the body then its one include, the DUT, in `klt sim`'s
    resolution order. A report this cannot verify is not a match.
    """
    try:
        env = doc.get("environment") or {}
        closure = [item["sha256"] for item in env["netlist_closure"]]
        expected = [hashlib.sha256((work / name).read_bytes()).hexdigest()
                    for name in ("body.spice", "dut.spice")]
        return (doc.get("provenance", {}).get("klt_version") == version
                and env.get("backend", {}).get("resolved") == "local" and not env.get("remote")
                and env.get("engine") == "ngspice"
                and env.get("engine_build", {}).get("binary_sha256") == engine_digest
                and env.get("models_lib_sha256") == hashlib.sha256(model_lib.read_bytes()).hexdigest()
                and closure == expected)
    except (OSError, AttributeError, KeyError, TypeError):
        return False


def version_matches(doc: dict, version: str, *, warn_for: str | None = None) -> bool:
    """Require exact versions on every job. Warn only for a fresh, validated report."""
    remote = (doc.get("environment") or {}).get("remote") or {}
    if remote.get("runner_compatibility", "match") != "match":
        return False
    for job in klt_batch._remote_jobs(remote):
        client = job.get("client_klt_version")
        runner = job.get("runner_klt_version")
        if client != version or runner != version:
            if warn_for is not None:
                warn(f"{warn_for}: not caching fleet report (client klt {client!r}, "
                     f"runner klt {runner!r}, expected {version!r} for both)")
            return False
        if job.get("runner_compatibility") != "match":
            return False
    return True


def expected_corner_ids(req: dict) -> set[str]:
    """Staging puts the supply in body.spice, so klt uses the novdd label."""
    axes = req["corners"]
    temperatures = [str(int(t)) if float(t).is_integer() else str(t)
                    for t in axes["temperature_c"]]
    return {f"{process['name']}/novdd/{temp}C"
            for process in axes["process"] for temp in temperatures}


def expected_measurements(req: dict) -> set[str]:
    names = {m["name"] for m in req.get("measurements", [])}
    for step in req.get("analysis_steps", []):
        names.update(f"{step['name']}.{m['name']}" for m in step.get("measurements", []))
    return names


def measurement_rows(doc: dict, slug: str, request: str, req: dict,
                     cfg: klt_batch.BatchConfig | None) -> list[dict]:
    """Validate a whole report before any of its rows or its cache entry are accepted."""
    if cfg is not None:
        klt_batch._fleet_gate(doc, cfg)
    corners = doc.get("corners")
    expected_ids = expected_corner_ids(req)
    want = len(expected_ids)
    if not isinstance(corners, list) or doc.get("corner_count") != want or len(corners) != want:
        actual = len(corners) if isinstance(corners, list) else None
        raise ValueError(f"{request}: expected {want} corners, report has "
                         f"{doc.get('corner_count')}/{actual} -- an axis was dropped")
    seen = set()
    expected_names = expected_measurements(req)
    rows = []
    for c in corners:
        corner_id = c["corner_id"]
        if corner_id not in expected_ids:
            raise ValueError(f"{slug}/{request}: unexpected corner {corner_id!r}")
        if corner_id in seen:
            raise ValueError(f"{slug}/{request}: duplicate corner {corner_id!r}")
        seen.add(corner_id)
        errs = harness_errors(c)
        if errs:
            raise ValueError(f"{slug}/{request} {corner_id}: {errs[0].get('code')}: "
                             f"{str(errs[0].get('message'))[:400]}")
        measurements = c.get("measurements")
        if not isinstance(measurements, list) or not measurements:
            raise ValueError(f"{slug}/{request} {corner_id}: missing measurements")
        names = {m["name"] for m in measurements}
        if names != expected_names:
            raise ValueError(f"{slug}/{request} {corner_id}: "
                             f"missing measurements {sorted(expected_names - names)}, "
                             f"unexpected measurements {sorted(names - expected_names)}")
        if len(names) != len(measurements):
            raise ValueError(f"{slug}/{request} {corner_id}: duplicate measurement names")
        validated = []
        for m in measurements:
            value = m.get("value")
            status = m.get("status")
            where = f"{slug}/{request} {corner_id} {m['name']}"
            # Mirror klt 0.8.0's PEX measurement-document row contract:
            # JSON numbers must be finite, null represents no crossing, and
            # a missing status is inferred by the downstream parser.
            try:
                if value is not None and klt_batch._finite(value) is None:
                    raise ValueError(f"{where}: value must be a finite number or null")
            except OverflowError as exc:
                raise ValueError(f"{where}: value must be a finite number or null") from exc
            if status not in (None, "pass", "fail", "error"):
                raise ValueError(f"{where}: invalid measurement status {status!r}")
            validated.append({"name": m["name"], "value": value, "status": status})
        rows.append({
            "corner_id": f"{slug}/{request.split('_')[1]}/{corner_id}",
            "measurements": validated,
        })
    return rows


def cached_result(path: Path, slug: str, request: str, req: dict,
                  cfg: klt_batch.BatchConfig | None, matches) -> tuple[dict, list[dict]] | None:
    try:
        doc = json.loads(path.read_text())
        if matches(doc):
            return doc, measurement_rows(doc, slug, request, req, cfg)
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError, AttributeError, KeyError, klt_batch.BatchResultError) as exc:
        warn(f"{slug}/{request}: ignoring unusable cached report: {exc}")
    return None


def save_report(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        staged.write_text(json.dumps(doc))
        staged.replace(path)


def run_leg(slug_dir: Path, work: Path, dut_text: str, backend: str | None, klt: str) -> list[dict]:
    cache = report_cache()
    version = client_version(klt) if cache is not None else ""
    requests = sorted(p for p in (slug_dir / "req").iterdir() if p.is_dir())

    def measure_request(req_dir: Path) -> list[dict]:
        w = work / req_dir.name
        if w.exists():
            shutil.rmtree(w)
        shutil.copytree(req_dir, w, ignore=shutil.ignore_patterns("klt"))
        (w / "dut.spice").write_text(dut_text)
        req = json.loads((w / "request.json").read_text())
        if backend:
            req["backend"] = backend
        pdk = bind_request_pdk(req, w)
        (w / "request.json").write_text(json.dumps(req, indent=2) + "\n")
        cmd = [klt, "sim", str(w / "request.json"), "-o", str(w / "klt"), "--format", "json"]
        request_backend = req.get("backend")
        if request_backend:
            cmd += ["--backend", request_backend]
        if request_backend == "batch":
            # let the client wait out a fleet capacity refusal (#467); the
            # bounded retry below still covers a wait that expires refused
            cmd += ["--wait-for-capacity", "600"]
        cfg = None
        if pdk and request_backend == "batch":
            cfg = klt_batch.BatchConfig(pdk=pdk, stage_root=w)
        cache_path = None
        hit = None
        if cache is not None and pdk is not None and version != "unknown":
            digest = model_library_digest(pdk.model_lib)
            engine = local_engine_digest(req, w) if request_backend == "local" else None
            if digest is not None and (cfg is not None or engine is not None):
                def matches(doc, *, warn_for=None):
                    if cfg is not None:
                        return version_matches(doc, version, warn_for=warn_for)
                    return local_report_matches(doc, w, version, engine, pdk.model_lib)

                # Older local entries could bind another install's dependencies,
                # even if their staged request already contained a root.
                model_key = digest if cfg else f"pinned-pdk:{digest}|{engine}"
                key = report_key(w, request_backend, version, model_key)
                cache_path = cache / f"{key}.json"
                hit = cached_result(cache_path, slug_dir.name, w.name, req, cfg, matches)
        if hit is not None:
            doc, rows = hit
            if cfg is None:
                print(f"{w.name}: reusing the local report of an earlier attempt", file=sys.stderr)
            else:
                jobs = klt_batch._remote_jobs(doc["environment"]["remote"])
                ids = ", ".join(job["job_id"] for job in jobs)
                print(f"{w.name}: reusing the fleet report of an earlier attempt (jobs {ids})",
                      file=sys.stderr)
        else:
            doc = submit(cmd, request_backend, w.name)
        (w / "report.json").write_text(json.dumps(doc, indent=1) + "\n")
        if hit is None:
            try:
                rows = measurement_rows(doc, slug_dir.name, w.name, req, cfg)
            except (ValueError, KeyError, TypeError, AttributeError, klt_batch.BatchResultError) as exc:
                die(str(exc))
            if (cache_path is not None and matches(doc, warn_for=f"{slug_dir.name}/{w.name}")
                    and model_library_digest(pdk.model_lib) == digest
                    and (cfg is not None or local_engine_digest(req, w) == engine)):
                save_report(cache_path, doc)
        return rows

    # Only an explicit local backend may run requests concurrently. Each has
    # its own work directory, and map preserves the staged order of the rows.
    workers = 1
    if backend == "local":
        try:
            workers = int(os.environ.get("PEX_LOCAL_WORKERS", "1"))
        except ValueError:
            die("PEX_LOCAL_WORKERS must be a positive integer")
        if workers < 1:
            die("PEX_LOCAL_WORKERS must be a positive integer")
    if workers == 1:
        return [row for req in requests for row in measure_request(req)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [row for rows in pool.map(measure_request, requests) for row in rows]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage-root", type=Path)
    ap.add_argument("--cell", default="temp_por_top", help="DUT subcircuit under measurement")
    ap.add_argument("--print-pins", action="store_true",
                    help="print --cell's schematic pin order as the `klt pex --pins` value "
                         "(comma-separated) and exit")
    ap.add_argument("--klt", default=os.environ.get("KLT", "klt"),
                    help="klt used for `klt sim` (match the runner's exact version for batch caching)")
    ap.add_argument("--lvs-klt", help="klt used for `klt lvs` (default: --klt)")
    # The last positional is the netlist klt appends to the measure command.
    ap.add_argument("positionals", nargs="*", metavar="slug ... netlist")
    # Intermixed parsing accepts options between positionals, but its two
    # passes can lose `--`. Keep everything following the terminator literal.
    argv = sys.argv[1:]
    terminator = argv.index("--") if "--" in argv else len(argv)
    a = ap.parse_intermixed_args(argv[:terminator])
    positionals = a.positionals + argv[terminator + 1:]
    if a.print_pins:
        print(",".join(schematic_pins(a.cell)))
        return 0
    if a.stage_root is None:
        ap.error("the following arguments are required: --stage-root")
    if len(positionals) < 2:
        ap.error("at least one slug and the netlist are required")
    *slugs, netlist = positionals

    side = os.environ.get("KLT_PEX_SIDE")
    art = Path(os.environ.get("KLT_PEX_ARTIFACTS_DIR", "."))
    backend = os.environ.get("KLT_SIM_BACKEND") or None
    text = Path(netlist).read_text()
    if side == "extracted":
        text, report = patch_extracted(text, a.lvs_klt or a.klt, a.cell)
        (art / "extracted-patched.spice").write_text(text)
        print("extracted-leg patches:\n  " + "\n  ".join(report), file=sys.stderr)
    elif side != "schematic":
        die(f"KLT_PEX_SIDE={side!r}")

    corners: list[dict] = []
    for slug in slugs:
        corners += run_leg(a.stage_root.resolve() / slug, art / slug, text, backend, a.klt)
    json.dump({"corners": corners}, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
