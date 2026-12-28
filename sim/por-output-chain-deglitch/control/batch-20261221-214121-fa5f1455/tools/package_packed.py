#!/usr/bin/env python3
"""The landed ``package_evidence.py``, staging a packed run and publishing it.

The packager of PR #809 is imported from its archived ``tools/`` directory
and both of its verbs run as they stand. ``stage`` reads the run through
:mod:`packed_evidence` instead of the one-deck-per-directory collector, and
keeps this record's own tools under ``tools/``; ``publish`` -- the DR-030
manifest built by ``klt artifact put``, validated by the harness's
``evidence_store.validate_manifest`` and installed under
``manifests/artifacts/`` -- is untouched.

Arguments are ``package_evidence.py``'s own:

    python3 package_packed.py stage   --worktree <wt> --id <id> --out-root <scratch> \\
        --run <label>=<run-dir>:<events.jsonl>:<comparison out dir>:<started-file> [...]
    python3 package_packed.py publish --worktree <wt> --id <id> --out-root <scratch> --commit <sha>
"""

from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
LANDED = HERE.parents[1] / "batch-20261221-074305-11167b1" / "tools"
for entry in (LANDED, HERE):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import package_evidence  # noqa: E402
import packed_evidence  # noqa: E402

TOOLS = (
    "packed_evidence.py", "compare_packed.py", "package_packed.py", "cross_check.py",
    "render_readme.py", "pipeline.sh", "collect.sh", "verify_manifest.sh", "publish.sh",
    "run_smoke.sh", "run_full.sh", "fleet_obs.sh",
)

package_evidence.collect_evidence = packed_evidence.collect_evidence
package_evidence.TOOLS = (*TOOLS, "README.template.md")

if __name__ == "__main__":
    raise SystemExit(package_evidence.main())
