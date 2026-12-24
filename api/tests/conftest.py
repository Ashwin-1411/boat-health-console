"""Test setup.

Test 6 needs the real simulator model. In the repo it lives next to api/,
so add that folder to the import path. Run the tests with the whole repo
available (see the README), not from inside the api image alone.
"""

import sys
from pathlib import Path

SIMULATOR_DIR = Path(__file__).resolve().parents[2] / "simulator"
if SIMULATOR_DIR.is_dir():
    sys.path.append(str(SIMULATOR_DIR))
