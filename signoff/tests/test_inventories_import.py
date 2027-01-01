"""`inventories` must import on its own, without a caller preparing `sys.path`."""

import subprocess
import sys
import unittest
from pathlib import Path

SIGNOFF_DIR = Path(__file__).resolve().parent.parent


class StandaloneImportTest(unittest.TestCase):
    def test_imports_with_only_signoff_on_the_path(self):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import inventories"
        proc = subprocess.run(
            [sys.executable, "-I", "-c", code, str(SIGNOFF_DIR)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
