#!/usr/bin/env python3
"""The landed ``compare_dwell.py``, unchanged, reading a packed run.

The comparator of PR #809 is imported from its archived ``tools/`` directory
and run exactly as it stands. Its one layout-dependent call,
``collect_evidence``, is replaced by :mod:`packed_evidence`, which reads the
nine-decks-to-a-job layout the shipped entry point writes since #824 through
the harness's own replay. Every bar, table, derived quantity and gate is the
landed one; nothing here re-implements a comparison.

Arguments are ``compare_dwell.py``'s own:

    python3 compare_packed.py --repo <git repo> --ref <commit> --record-ref <commit> \\
        --run-dir <disposable checkout> --label <smoke|full> --events <events.jsonl> \\
        --run-start <ISO timestamp> --out <dir>
"""

from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
LANDED = HERE.parents[1] / "batch-20261221-074305-11167b1" / "tools"
for entry in (LANDED, HERE):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import compare_dwell  # noqa: E402
import packed_evidence  # noqa: E402

compare_dwell.collect_evidence = packed_evidence.collect_evidence

if __name__ == "__main__":
    raise SystemExit(compare_dwell.main())
