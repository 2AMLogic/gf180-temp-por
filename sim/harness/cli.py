"""Command line front end: ``python3 sim/run_corners.py <testbench> [...]``."""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from . import cliutil, corners as corners_mod, klt_batch, report, runner, testbench as tb_mod
from .pdk import PdkNotFound, find_pdk
from .runner import NgspiceMissing

REPO_ROOT = Path(__file__).resolve().parents[2]
SIM_DIR = REPO_ROOT / "sim"
WORK_DIR = SIM_DIR / ".work"

EXIT_OK = cliutil.EXIT_OK
EXIT_CHECK_FAILED = cliutil.EXIT_CHECK_FAILED
EXIT_ENVIRONMENT = cliutil.EXIT_ENVIRONMENT


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_corners.py",
        description="Run a testbench across the gf180mcu PVT corner grid.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python3 sim/run_corners.py smoke-bias\n"
            "  python3 sim/run_corners.py por-vth --emit-request /tmp/por-vth-req\n"
            "  python3 sim/run_corners.py smoke-bias --corners tt --temps 27 \\\n"
            "      --subset-reason 'debugging convergence, not evidence'\n"
            "  python3 sim/run_corners.py smoke-bias --corner-set mos -j 4 --no-write\n"
            "  python3 sim/run_corners.py --list\n"
            "  python3 sim/run_corners.py --check-env\n"
        ),
    )
    parser.add_argument(
        "testbench",
        nargs="?",
        metavar="EXPERIMENT",
        help="experiment slug under sim/ (i.e. sim/<slug>/testbench/tb.json)",
    )
    parser.add_argument("--list", action="store_true", help="list testbenches and corners")
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="report ngspice / PDK availability and exit",
    )
    parser.add_argument(
        "--print-env",
        action="store_true",
        help="print shell exports for the resolved PDK (used by sim/env.sh)",
    )
    parser.add_argument(
        "--corners",
        nargs="+",
        metavar="NAME",
        help="explicit corner or corner-set names (overrides the manifest)",
    )
    parser.add_argument(
        "--corner-set",
        choices=sorted(corners_mod.CORNER_SETS),
        help="shorthand for --corners <set>",
    )
    parser.add_argument(
        "--temps",
        nargs="+",
        type=float,
        metavar="C",
        help="temperatures in degrees C (overrides the manifest)",
    )
    parser.add_argument(
        "--supply",
        type=float,
        metavar="V",
        help="nominal supply in volts (overrides the manifest)",
    )
    parser.add_argument(
        "--supply-tol",
        type=float,
        metavar="FRAC",
        help="supply tolerance as a fraction, e.g. 0.10 (0 disables the V axis)",
    )
    cliutil.add_common_run_args(parser, "jobs")
    parser.add_argument(
        "--timeout",
        type=int,
        default=runner.DEFAULT_TIMEOUT_S,
        help="per-point ngspice timeout in seconds",
    )
    parser.add_argument(
        "--batch-launch-timeout", type=klt_batch.launch_timeout_seconds, metavar="SECONDS",
        help="time allowed for one fleet launch, up to 86400 seconds (default: klt's own limit)",
    )
    parser.add_argument(
        "--claim",
        default="",
        help="spec line this run substantiates, e.g. 'spec/temp-por.md#temp-accuracy' "
        "(overrides the manifest's 'claim')",
    )
    parser.add_argument(
        "--supersedes",
        default="",
        metavar="RECORD_ID",
        help="prior record-id this record corrects or replaces",
    )
    parser.add_argument(
        "--statistical-convention",
        default="",
        metavar="TEXT",
        help="N samples / sigma level, for distribution (Monte Carlo) claims",
    )
    parser.add_argument(
        "--subset-reason",
        default="",
        metavar="TEXT",
        help="why this run is not the full mandated PVT matrix; required before "
        "a subset run may be recorded as evidence",
    )
    cliutil.add_common_run_args(parser, "no_write")
    parser.add_argument(
        "--emit-request",
        metavar="DIR",
        help="build this experiment's `klt sim` request(s) for the corner grid "
        "into DIR and exit WITHOUT submitting anything: no ngspice, no klt, no "
        "fleet, no evidence record. Each request carries the ratified per-"
        "measurement limits (and spec-row ids) from the manifest's 'checks', so "
        "the fleet grades every corner instead of returning ungraded numbers. "
        "Validate what it wrote with `klt sim <request> --dry-run`. The request "
        "shape is always the batch backend's, whatever --backend says",
    )
    parser.add_argument(
        "--envelope",
        action="store_true",
        help="run the full PVT grid as ONE `klt sim` request on the batch fleet "
        "and keep the limit-graded report under sim/<experiment>/records/"
        "<record-id>-envelope/. With --emit-request DIR, only build that request "
        "into DIR (the dry run)",
    )
    klt_batch.add_backend_argument(parser)
    cliutil.add_common_run_args(parser, "quiet", "version")
    return parser


def cmd_list() -> int:
    print("Experiments (sim/<slug>/testbench/tb.json):")
    for directory in tb_mod.discover(SIM_DIR):
        try:
            tb = tb_mod.load(directory)
            print(f"  {directory.name:<20} {tb.description or tb.name}")
        except Exception as exc:  # noqa: BLE001 - surface bad manifests, keep listing
            print(f"  {directory.name:<20} !! {exc}")
    print("\nCorner sets:")
    for name, members in sorted(corners_mod.CORNER_SETS.items()):
        print(f"  {name:<20} {', '.join(members)}")
    print("\nCorners:")
    for name, corner in corners_mod.CORNERS.items():
        print(f"  {name:<20} {corner.description}")
        print(f"  {'':<20} sections: {' '.join(corner.sections)}")
    return EXIT_OK


def cmd_check_env() -> int:
    status = EXIT_OK
    ngspice_ok = False
    try:
        version = runner.ngspice_version()
        print(f"ngspice : OK   {version}")
        ngspice_ok = True
    except NgspiceMissing as exc:
        print(f"ngspice : MISSING\n{exc}")
        status = EXIT_ENVIRONMENT
    try:
        pdk = find_pdk()
        print(f"PDK     : OK   {pdk.path} (open_pdks {pdk.version}, via {pdk.source})")
        print(f"  models: {pdk.model_lib}")
        print(f"  xschem: {pdk.xschem_dir}")
    except PdkNotFound as exc:
        print(f"PDK     : MISSING\n{exc}")
        status = EXIT_ENVIRONMENT
    if ngspice_ok:
        # #216: a locally-built ngspice can link libgomp and spin up an
        # OpenMP team sized to the host's core count for device-model
        # loading -- nested under this harness's own process-level `-j`
        # parallelism, that measured 22x slower on an 8-core host and can
        # silently exceed --timeout on every point of a grid. run_point()
        # forces single-threaded ngspice via a per-run .spiceinit; report
        # whether that override actually takes effect on this host.
        try:
            threads = runner.probe_num_threads()
            if threads == 1:
                print(f"threads : OK   ngspice resolves num_threads={threads} "
                      "(forced single-threaded by sim/harness's per-run .spiceinit, #216)")
            else:
                print(f"threads : WARN ngspice resolves num_threads={threads}, expected 1 -- "
                      "the #216 .spiceinit override did not take effect on this host; "
                      "expect severe per-point slowdowns / timeouts under -j > 1")
                status = EXIT_ENVIRONMENT
        except Exception as exc:  # noqa: BLE001 - report, don't crash --check-env
            print(f"threads : WARN could not determine ngspice's effective thread count: {exc}")
    return status


def cmd_print_env() -> int:
    """Emit shell exports so xschem/ngspice see the same PDK the harness picked."""
    try:
        pdk = find_pdk()
    except PdkNotFound as exc:
        print(f"# gf180mcu PDK not found\n# {exc.args[0].splitlines()[0]}", file=sys.stderr)
        return EXIT_ENVIRONMENT
    library_path = ":".join(
        str(p)
        for p in [REPO_ROOT / "design"]
        + [d / tb_mod.TESTBENCH_DIRNAME for d in tb_mod.discover(SIM_DIR)]
    )
    print(f'export PDK_ROOT="{pdk.path.parent}"')
    print(f'export PDK="{pdk.variant}"')
    print(f'export GF180_PDK_PATH="{pdk.path}"')
    print(f'export GF180_MODELS="{pdk.ngspice_dir}"')
    print(f'export XSCHEM_USER_LIBRARY_PATH="{library_path}"')
    return EXIT_OK


_fmt = cliutil.fmt


class Grid(NamedTuple):
    """The PVT grid one invocation asks for."""

    corners: list
    temperatures: list[float]
    nominal_v: float
    tolerance: float
    supplies: list[float]
    points: list


def resolve_grid(tb: tb_mod.Testbench, args: argparse.Namespace) -> Grid:
    """The manifest's PVT grid with this invocation's overrides applied.

    One home for the ``--corners``/``--corner-set``/``--temps``/``--supply``/
    ``--supply-tol`` precedence, so a run and an ``--emit-request`` of the
    same arguments cover exactly the same points.
    """
    corner_names = args.corners or ([args.corner_set] if args.corner_set else list(tb.corners))
    corner_list = corners_mod.resolve_corners(corner_names)
    temperatures = args.temps if args.temps is not None else list(tb.temperatures_c)
    nominal = args.supply if args.supply is not None else tb.nominal_supply_v
    tolerance = args.supply_tol if args.supply_tol is not None else tb.supply_tolerance
    supplies = corners_mod.supply_points(nominal, tolerance)
    return Grid(
        corners=corner_list,
        temperatures=temperatures,
        nominal_v=nominal,
        tolerance=tolerance,
        supplies=supplies,
        points=corners_mod.build_grid(corner_list, temperatures, supplies),
    )


def _print_experiment(tb: tb_mod.Testbench, pdk) -> None:
    """The two "what is being simulated" header lines, shared by a run and an
    ``--emit-request`` (which interleave different fields after them)."""
    print(f"experiment: {tb.experiment}"
          + (f"  ({tb.description})" if tb.description else ""))
    print(f"pdk       : {pdk.variant} @ {pdk.version}  ({pdk.path})")


def _print_axes(grid: Grid, points_suffix: str = "") -> None:
    """The PVT-axis header lines, shared by a run and an ``--emit-request``."""
    print(f"corners   : {', '.join(c.name for c in grid.corners)}")
    print(f"temps (C) : {', '.join(_fmt(t) for t in grid.temperatures)}")
    print(f"supply (V): {', '.join(_fmt(v) for v in grid.supplies)} "
          f"(nominal {_fmt(grid.nominal_v)} +/-{grid.tolerance * 100:g}%)")
    print(f"points    : {len(grid.points)}{points_suffix}")


def cmd_emit_request(args: argparse.Namespace) -> int:
    """``--emit-request DIR``: build the experiment's ``klt sim`` requests and
    write them out, submitting nothing (#496).

    Writes no evidence record -- a request is not a result -- so it does not
    provision one, and the PVT-subset refusal that guards a *recorded* run
    does not apply here; a subset is reported instead.
    """
    tb = tb_mod.load(cliutil.resolve_tb_path(args.testbench, SIM_DIR))
    outdir = Path(args.emit_request).expanduser().resolve()
    requests_dir = outdir / "requests"
    if requests_dir.exists() and any(requests_dir.iterdir()):
        print(
            f"error: {requests_dir} already holds staged requests.\n"
            "Refusing to mix a new request set with an old one -- a leftover request "
            "from a wider\ngrid is indistinguishable from part of this one once both "
            "are in the directory.\nRemove it, or emit into a fresh directory.",
            file=sys.stderr,
        )
        return EXIT_ENVIRONMENT

    try:
        pdk = find_pdk()
    except PdkNotFound as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ENVIRONMENT

    grid = resolve_grid(tb, args)
    try:
        specs = runner.batch_measurement_specs(tb)
    except klt_batch.BatchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ENVIRONMENT

    if not args.quiet:
        _print_experiment(tb, pdk)
        _print_axes(grid)
        rows = sorted({s.spec_row for s in specs if s.spec_row})
        print(f"graded    : {len(specs)} measurement(s) carry ratified limits"
              + (f"; {len(rows)} spec row(s): {', '.join(rows)}" if rows
                 else "; no measurement maps to a spec row"))
        conformance = report.matrix_conformance(tb, grid.points)
        if not conformance["full"]:
            print("subset    : NOT the full mandated PVT matrix -- "
                  + "; ".join(conformance["missing"]))
        print()

    cfg = klt_batch.BatchConfig(pdk=pdk, stage_root=requests_dir,
                                launch_timeout_s=args.batch_launch_timeout)
    try:
        staged = runner.stage_batch_grid(
            tb, pdk, grid.points, outdir / "decks", cfg, timeout_s=args.timeout,
        )
    except klt_batch.BatchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ENVIRONMENT

    total = sum(s.unit_count for s in staged)
    print(f"requests  : {len(staged)} file(s), {total} unit(s) total "
          f"(of {len(grid.points)} grid points)")
    for s in staged:
        print(f"  {s.path}  ({s.unit_count} units, {_fmt(s.temperature_c)} C)")
    print(f"decks     : {outdir / 'decks'}  (the local-equivalent deck per point)")
    print()
    print("Nothing was submitted and no evidence was recorded. Validate each "
          "request without a fleet:")
    for s in staged:
        print(f"  klt sim {s.path} --dry-run --format json")
    return EXIT_OK


def cmd_envelope(args: argparse.Namespace) -> int:
    """``--envelope``: one limit-graded ``klt sim`` report for the whole grid,
    committed as evidence (#388). With ``--emit-request DIR``, stage only."""
    tb = tb_mod.load(cliutil.resolve_tb_path(args.testbench, SIM_DIR))
    dry = args.emit_request is not None

    def refuse(msg: str) -> int:
        print(f"error: {msg}", file=sys.stderr)
        return EXIT_ENVIRONMENT

    if not dry and args.backend == klt_batch.BACKEND_LOCAL:
        return refuse("--envelope runs on the batch fleet only")
    if not dry and args.no_write:
        return refuse("--envelope writes evidence; use --emit-request DIR for a dry run")
    try:
        pdk = find_pdk()
    except PdkNotFound as exc:
        return refuse(str(exc))
    overrides = (args.corners, args.corner_set, args.temps, args.supply, args.supply_tol)
    points = (tb.required_grid() if all(value is None for value in overrides)
              else resolve_grid(tb, args).points)
    conformance = report.matrix_conformance(tb, points, exact=True)
    if not dry and not conformance["full"]:
        return refuse("an envelope needs the full PVT matrix -- "
                      + "; ".join(conformance["missing"]))

    if dry:
        root = Path(args.emit_request).expanduser().resolve() / "requests"
        name = "envelope"
    else:
        root = tb.directory.parent / report.RECORDS_DIR
        name = report.allocate_record_id(REPO_ROOT, root) + "-envelope"
    stage = root / name
    if stage.exists():
        return refuse(f"{stage} already exists; evidence is append-only")

    cfg = klt_batch.BatchConfig(pdk=pdk, stage_root=root, klt=args.klt,
                                launch_timeout_s=args.batch_launch_timeout)
    with tempfile.TemporaryDirectory(prefix="envelope-") as work:
        kept = False
        try:
            staged = runner.stage_batch_envelope(
                tb, pdk, points, Path(work) / "decks", cfg, name, timeout_s=args.timeout)
            print(f"request   : {staged.path}  ({staged.unit_count} units)")
            if dry:
                kept = True
                print("Nothing was submitted and no evidence was recorded.")
                return EXIT_OK
            result = klt_batch.submit_envelope(staged, cfg, Path(work) / "klt")
            kept = True
        except klt_batch.BatchError as exc:
            return refuse(str(exc))
        finally:
            # A request without its report is not evidence.
            if not kept:
                shutil.rmtree(stage, ignore_errors=True)

    print(f"report    : {staged.report_path}")
    rows = {s.name: s.spec_row for s in staged.units[0].specs if s.spec_row}
    for m in result.get("measurements", []):
        if m.get("name") in rows:
            worst = m.get("worst_case") or {}
            print(f"  {rows[m['name']]:<20} {m.get('status')}  binding {worst.get('corner_id')}  "
                  f"value {worst.get('value')}  margin {worst.get('margin')}")
    failed = [c.get("corner_id") for c in result["corners"] if c.get("status") != "pass"]
    if failed:
        print(f"FAIL      : {len(failed)} of {staged.unit_count} corners miss a limit "
              "(a finding against the spec; the report is kept)")
        return EXIT_CHECK_FAILED
    return EXIT_OK


def run(args: argparse.Namespace) -> int:
    tb_path = cliutil.resolve_tb_path(args.testbench, SIM_DIR)
    tb = tb_mod.load(tb_path)

    toolchain = cliutil.locate_backend_toolchain(args.backend, args.klt, error_prefix="error: ")
    if toolchain is None:
        return EXIT_ENVIRONMENT
    backend, pdk, ngspice = toolchain
    if args.batch_launch_timeout is not None and backend != klt_batch.BACKEND_BATCH:
        print("error: --batch-launch-timeout requires the batch backend", file=sys.stderr)
        return EXIT_ENVIRONMENT

    grid = resolve_grid(tb, args)
    points = grid.points

    # sim/README.md: an evidence record must cover the full mandated PVT
    # matrix unless it states why a subset was used. Refuse to record a thin
    # run without that justification rather than quietly banking weak evidence.
    conformance = report.matrix_conformance(tb, points)
    if not args.no_write and not conformance["full"] and not args.subset_reason:
        print(
            "error: this run is a subset of the PVT matrix CLAUDE.md mandates:\n  - "
            + "\n  - ".join(conformance["missing"])
            + "\nRecord it with --subset-reason '<why>', or re-run the full matrix,"
            "\nor use --no-write if this is just a debugging run.",
            file=sys.stderr,
        )
        return EXIT_ENVIRONMENT

    experiment_dir = tb.experiment_dir
    records_dir = experiment_dir / report.RECORDS_DIR

    jobs = args.jobs or cliutil.default_jobs()
    # Sample git state *before* the run, so the record names the tree the
    # simulation actually ran against rather than whatever the run itself
    # left behind. (cliutil.provision_record samples git first internally,
    # preserving that ordering.)
    record_id, workdir, log_dir, git, started = cliutil.provision_record(
        REPO_ROOT, WORK_DIR, records_dir, tb.experiment, args.no_write,
    )

    if not args.quiet:
        _print_experiment(tb, pdk)
        print(f"backend   : {backend}")
        print(f"ngspice   : {ngspice}")
        _print_axes(grid, f"  (jobs={jobs})")
        print(f"record id : {record_id}")
        print()

    completed = 0

    def progress(result):
        nonlocal completed
        completed += 1
        if args.quiet:
            return
        flag = {"ok": "ok  ", "failed": "FAIL", "error": "ERR "}[result.status]
        detail = ""
        if result.status == "ok":
            detail = "  ".join(
                f"{name}={_fmt(result.measurements[name])}" for name in tb.measure
                if name in result.measurements
            )
        else:
            detail = result.message
        print(f"[{completed:>3}/{len(points)}] {flag} {result.point.corner_id:<26} {detail}")

    batch_cfg = (
        klt_batch.BatchConfig(pdk=pdk, stage_root=workdir / "batch", evidence_dir=log_dir,
                              klt=args.klt, launch_timeout_s=args.batch_launch_timeout)
        if backend == klt_batch.BACKEND_BATCH else None
    )
    wall_start = time.monotonic()
    try:
        results = runner.run_grid(
            tb,
            pdk,
            points,
            workdir,
            jobs=jobs,
            timeout_s=args.timeout,
            on_result=progress,
            log_dir=log_dir,
            # local mode keeps the exact pre-batch call signature
            **({"backend": backend, "batch": batch_cfg} if batch_cfg else {}),
        )
    except (NgspiceMissing, klt_batch.BatchError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ENVIRONMENT
    wall = time.monotonic() - wall_start

    record = report.build_record(
        tb=tb,
        pdk=pdk,
        points=points,
        results=results,
        ngspice=ngspice,
        repo_root=REPO_ROOT,
        record_id=record_id,
        started_utc=started.isoformat(timespec="seconds"),
        wall_seconds=wall,
        claim=args.claim,
        supersedes=args.supersedes,
        statistical_convention=args.statistical_convention,
        subset_reason=args.subset_reason,
        git=git,
        # On batch the models came from the fleet runner's image, not this
        # host's install: record what the runner read (#468).
        batch=klt_batch.batch_provenance(batch_cfg) if batch_cfg else None,
    )

    print()
    print(f"summary ({record['grid']['points_ok']}/{len(points)} points ok, {wall:.1f}s):")
    header = f"  {'measurement':<16}{'min':>16}{'max':>16}{'mean':>16}{'spread %':>12}"
    print(header)
    for name, stats in record["summary"].items():
        if not stats.get("n"):
            print(f"  {name:<16}{'no data':>16}")
            continue
        print(
            f"  {name:<16}{_fmt(stats['min']):>16}{_fmt(stats['max']):>16}"
            f"{_fmt(stats['mean']):>16}{_fmt(stats['spread_pct']):>12}"
        )

    for failure in record["checks"]["failures"]:
        print(
            f"  CHECK FAIL {failure['measurement']} {failure['kind']}={_fmt(failure['limit'])} "
            f"got {_fmt(failure['value'])} at {failure['at']}"
        )

    # Any point that did not come back ``ok`` is reported here, not just the
    # total wipeout (#555). A partial loss is the more dangerous shape: the
    # surviving points still yield statistics, computed over a truncated PVT
    # axis (e.g. one temperature group of three) and printed as if they were
    # the grid's -- so a spread can read like a circuit property when it is an
    # artifact of the points that never ran. Name the dead-point count, the
    # distinct causes, and (separately) any measurement with no samples at all.
    dead = [r for r in results if r.status != "ok"]
    if dead:
        no_data = sorted(name for name, stats in record["summary"].items()
                         if not stats.get("n"))
        causes: dict[tuple[str, str], int] = {}
        for r in dead:
            key = (r.status, r.message or "(no message)")
            causes[key] = causes.get(key, 0) + 1
        print(
            f"\n  {len(dead)}/{len(points)} point(s) did not produce a result; "
            "the statistics above cover the surviving points only"
        )
        if no_data:
            print(f"  no measurement for {', '.join(no_data)}")
        for (status, message), count in sorted(
                causes.items(), key=lambda item: (-item[1], item[0])):
            print(f"    {count:>3} x [{status}] {message[:600]}")

    # sim/README.md: sim/ is append-only evidence. A run where *every* point
    # died is not evidence of the circuit -- it's an environment problem (an
    # undersized --timeout, a broken PDK, ...) that happened to hit every
    # point the same way, and the runner already refuses to write the
    # analogous environmental case above (an unjustified PVT subset). Refuse
    # here too, before writing anything -- including the netlist snapshot, so
    # a total-failure run can never end up superseding a passing record.
    if not args.no_write and report.total_failure(results):
        print(
            "\nerror: every point in this run failed to produce a measurement "
            f"({len(points)}/{len(points)} points, 0 ok) -- refusing to record it "
            "as evidence.\nThis looks like an environment problem (e.g. --timeout "
            "too short for this deck's own transient span), not simulation "
            "evidence.\nRe-run with a larger --timeout, or use --no-write if this "
            "is just a debugging run.",
            file=sys.stderr,
        )
        if log_dir is not None and log_dir.exists():
            shutil.rmtree(log_dir)
        return EXIT_ENVIRONMENT

    return cliutil.finish_run(
        tb, record, experiment_dir, record_id, workdir, log_dir, args.no_write, report.write_record,
        repo_root=REPO_ROOT,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list:
        return cmd_list()
    if args.check_env:
        return cmd_check_env()
    if args.print_env:
        return cmd_print_env()
    if not args.testbench:
        parser.print_help()
        return EXIT_ENVIRONMENT
    if args.envelope:
        return cliutil.run_and_report(cmd_envelope, args)
    if args.emit_request is not None:
        return cliutil.run_and_report(cmd_emit_request, args)
    return cliutil.run_and_report(run, args)
