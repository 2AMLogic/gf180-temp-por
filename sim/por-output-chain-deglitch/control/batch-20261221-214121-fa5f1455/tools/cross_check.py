#!/usr/bin/env python3
"""The landed ``cross_check_runs.py``, unchanged, reading two packed runs.

The cross-run check of PR #809 is imported from its archived ``tools/``
directory and run as it stands, with its one layout-dependent call,
``collect_evidence``, replaced by :mod:`packed_evidence`. Arguments are
``cross_check_runs.py``'s own:

    python3 cross_check.py --a <smoke run-dir> --b <full run-dir> \\
        --events-a <smoke.jsonl> --events-b <full.jsonl> --out <csv>
"""

from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
LANDED = HERE.parents[1] / "batch-20261221-074305-11167b1" / "tools"
for entry in (LANDED, HERE):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import cross_check_runs  # noqa: E402
import packed_evidence  # noqa: E402

cross_check_runs.collect_evidence = packed_evidence.collect_evidence

if __name__ == "__main__":
    raise SystemExit(cross_check_runs.main())
