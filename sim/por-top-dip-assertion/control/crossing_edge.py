"""Say on which edge each recorded 0.3 ms-edge POR_RAW crossing fell.

Reads three committed fleet records and runs no simulation. The first two
are sim/por-top-brownout-spurious on the DR-038 schematic and on the DR-039
candidate. Their `vdd_at_praw_b1_v` check compares the rail at the first
POR_RAW crossing with 2.73 V, wherever that crossing falls. The third is
the candidate's pad reading on the same edge.

The dip falls for 300 us and sits at 1.00 V until 350 us.
"""

import re
import sys
from collections import Counter
from pathlib import Path

SIM = Path(__file__).resolve().parents[2]
BASELINE = SIM / "por-top-brownout-spurious/records/20261231-124245-2b7ab6c.md"
CANDIDATE = SIM / "por-top-brownout-spurious/records/20270101-134910-d2afcbb.md"
CANDIDATE_PAD = SIM / "por-top-dip-assertion/records/20270101-044115-d2afcbb.md"
VALLEY_END_US = 350.0
LIMIT_V = 2.73
ROW = re.compile(r"\s*\| `([a-z_]+_-?\d+c_[\d.]+v)` \|(.*)")


def read(path):
    """corner-id -> {column: float or None} from a record's result table."""
    header, rows = None, {}
    for line in path.read_text().splitlines():
        if header is None and "| corner-id |" in line:
            header = [cell.strip() for cell in line.split("|")[2:]]
        match = ROW.match(line)
        if match:
            cells = [cell.strip() for cell in match.group(2).split("|")]
            rows[match.group(1)] = dict(zip(header, map(number, cells)))
    return rows


def number(cell):
    try:
        return float(cell)
    except ValueError:
        return None


def edge(t_us):
    if t_us is None:
        return "no crossing"
    return "dip" if t_us <= VALLEY_END_US else "recovery"


def grade(rail_v):
    if rail_v is None:
        return "unmeasured"
    return "pass" if rail_v <= LIMIT_V else "fail"


def classify():
    baseline, candidate, pad = read(BASELINE), read(CANDIDATE), read(CANDIDATE_PAD)
    if not (len(baseline) == len(candidate) == len(pad) == 81):
        raise ValueError("Each record must carry 81 coordinates")
    table, lost_reset = Counter(), []
    for corner, before in baseline.items():
        after = candidate[corner]
        key = (grade(before["vdd_at_praw_b1_v"]), edge(before["t_praw_b1_us"]),
               grade(after["vdd_at_praw_b1_v"]), edge(after["t_praw_b1_us"]))
        table[key] += 1
        if pad[corner]["t_resetn_us"] is None and before["t_praw_b1_us"] is not None:
            lost_reset.append(corner)
    return table, lost_reset


def main():
    table, lost_reset = classify()
    print("| DR-038 check | DR-038 crossing | DR-039 check | DR-039 crossing | Coordinates |")
    print("|---|---|---|---|---:|")
    for key, count in sorted(table.items()):
        print("| " + " | ".join(key) + f" | {count} |")
    print(f"\nNo pad crossing on DR-039 where DR-038 asserted POR_RAW ({len(lost_reset)}):")
    print(", ".join(f"`{corner}`" for corner in lost_reset))
    return 0


if __name__ == "__main__":
    sys.exit(main())
