"""Isolated copy of the net-attribution control's measured inputs (#913).

The control's committed evidence names, by digest, the extraction it was
measured on. `layout/postlayout/temp_por_top.spice` can be regenerated after
that, so tests that replay the evidence read a saved copy of the measured
netlist, placed where the saved decks and reports expect it. The script's own
closure check is untouched and still runs against these copies.
"""

import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
MEASURED_EXTRACTION = (
    Path(__file__).resolve().parent / "fixtures"
    / "net-attribution-measured-temp_por_top.spice"
)
MEASURED_SHA256 = "289152546834414f364c03c59f05e7f2e9e5750b8db8b9398c11b279b550d09c"


def isolate(case, rna) -> None:
    """Point the loaded control ``rna`` at a scratch tree for ``case``."""
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    root = Path(tmp.name)
    paths = [rna.SCHEMATIC, rna.band.FRAGMENT, rna.results_md(),
             *rna.NETLIST_DIR.glob("na-*.spice"),
             *(rna.CONTROL_DIR / "decks").glob("na-*.spice"),
             *rna.log_dir().glob("na-*.log"), *rna.log_dir().glob("klt-na-*")]
    copies = [(src, src.relative_to(REPO_ROOT)) for src in paths]
    copies.append((MEASURED_EXTRACTION, rna.EXTRACTED.relative_to(REPO_ROOT)))
    for src, relative in copies:
        dst = root / relative
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)

    # Git history is immutable input. Only working files need copies.
    def git(*args):
        return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True)

    patches = [mock.patch.object(rna, "_git", git),
               mock.patch.object(rna.band, "FRAGMENT",
                                 root / rna.band.FRAGMENT.relative_to(REPO_ROOT))]
    patches += [mock.patch.object(rna, key, root / getattr(rna, key).relative_to(REPO_ROOT))
                for key in ("CONTROL_DIR", "SCHEMATIC", "EXTRACTED", "NETLIST_DIR")]
    patches.append(mock.patch.object(rna, "REPO_ROOT", root))
    for patch in patches:
        patch.start()
        case.addCleanup(patch.stop)
