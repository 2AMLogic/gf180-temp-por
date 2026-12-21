"""Read a dwell run's fleet reports using the same gates as the submitting harness."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

NAME_RE = re.compile(r"^d_(?P<variant>[a-z]+)__(?P<bias>[a-z]+)__(?P<point>[a-z]+(?:_[a-z]+)*_[-0-9]+c_[0-9.]+v)(?:__(?P<width>\d+(?:\.\d+)?)us)?$")


def check_retained_fleet(batch):
    """Check the whole run before any resume worker can submit or overwrite a job."""
    from harness import klt_batch

    for path in sorted(batch.stage_root.glob("*/report.json")):
        report = json.loads(path.read_text())
        try:
            klt_batch._fleet_gate(report, batch)
        except klt_batch.BatchRunFatal as exc:
            batch.halted = f"retained {path.parent.name}: {exc}"
            raise
        except klt_batch.BatchResultError:
            continue  # An ordinary rejected report can still be retried.


@dataclass
class DeckEvidence:
    report: dict | None = None
    request_dir: str = ""
    corner: dict | None = None

    @property
    def raw_log(self) -> Path | None:
        return Path(self.corner["artifacts"]["log"]) if self.corner is not None else None


def read_events(paths):
    events = defaultdict(list)
    for path in paths:
        for line in path.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                events[row["deck"]].append(row)
    return events


def collect_evidence(ctrl: Path, events=None) -> dict[str, DeckEvidence]:
    """Replay each staged job's collector once, with scratch destinations.

    The per-deck report copies identify packed membership. Only the matching
    corner of a successful outcome supplies a raw log. With an event ledger,
    the same deck and job must also have an acceptance or reuse event. The checkout's logs/
    can contain the committed baseline even when the collector rejected a job.
    """
    from harness import klt_batch
    from harness.pdk import find_pdk

    batch = klt_batch.BatchConfig(pdk=find_pdk(), stage_root=ctrl / "batch")
    check_retained_fleet(batch)
    stages = {}
    members = defaultdict(list)
    # A refused request can leave just an event, with no per-deck report.
    decks = {name: DeckEvidence() for name in (events or {}) if NAME_RE.fullmatch(name)}
    for directory in sorted(batch.stage_root.glob("d_*")):
        path = directory / "report.json"
        report = json.loads(path.read_text()) if path.is_file() else None
        job = (report or {}).get("environment", {}).get("remote", {}).get("job_id")
        if job and (directory / "body.spice").is_file():
            if job in stages:
                raise ValueError(f"multiple staged requests claim fleet job {job}")
            stages[job] = (directory.name, report)
        if NAME_RE.fullmatch(directory.name):
            decks[directory.name] = DeckEvidence(report)
            if job:
                members[job].append(directory.name)

    with TemporaryDirectory() as tmp:
        for job, (request_dir, report) in stages.items():
            units = []
            for name in members[job]:
                deck = ctrl / "decks" / f"{name}.spice"
                if decks[name].report != report or not deck.is_file():
                    continue
                decks[name].request_dir = request_dir
                units.append(klt_batch.translate_deck(
                    deck.read_text(), key=name, log_path=Path(tmp) / f"{name}.log",
                    pdk=batch.pdk, deck_dir=deck.parent, extra_init=klt_batch.compat_init_lines()))
            if not units:
                continue
            try:
                outcomes = klt_batch._collect_group(units, report, True, batch)
            except klt_batch.BatchRunFatal:
                raise
            except klt_batch.BatchResultError:
                continue  # The report did not validate against the staged group.
            for out in outcomes:
                if not out.ok:
                    continue
                if events is not None and not any(
                    row["event"] in ("accepted", "reuse") and row.get("job") == job
                    for row in events.get(out.unit.key, ())
                ):
                    continue

                (corner,) = klt_batch._match(report["corners"], out.unit)
                decks[out.unit.key].corner = corner
    return decks
