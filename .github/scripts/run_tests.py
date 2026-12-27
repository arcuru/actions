# /// script
# requires-python = ">=3.12"
# dependencies = ["pyyaml>=6,<7"]
# ///
"""Run the offline regression suites with one locked Python environment."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]
SUITES = {
    ".github/scripts": ("test_release.py",),
    "tests": ("test_setup_nix.py", "test_update_reports.py", "test_verify_pins.py"),
}


if __name__ == "__main__":
    suites = unittest.TestSuite()
    for directory, required_files in SUITES.items():
        for filename in required_files:
            if not (ROOT / directory / filename).is_file():
                raise SystemExit(f"Missing regression module: {directory}/{filename}")
        suite = unittest.TestLoader().discover(str(ROOT / directory))
        if not suite.countTestCases():
            raise SystemExit(f"No tests discovered in {directory}")
        suites.addTests(suite)
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suites).wasSuccessful())
