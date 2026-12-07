"""Make repository-level packages importable from tests.

The benchmark suites live under ``benchmarks/`` and are executed both as
``python -m benchmarks.<suite>.evaluate`` (which puts the repository root on
``sys.path``) and imported from tests. Pytest does not add the repository root
by default, so do it here once instead of duplicating path handling per test.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
