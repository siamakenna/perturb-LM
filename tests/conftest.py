from __future__ import annotations

import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))



def pytest_configure(config):
    # Windows does not expose POSIX ownership/mode checks for the system temp root.
    # Use an isolated path beneath the explicitly allowed private workspace.
    if sys.platform == "win32" and config.option.basetemp is None:
        private = Path.home() / "perturblm-private"
        if private.resolve() != private.absolute():
            raise ValueError("Choose an unlinked private workspace for pytest temporary files")
        private.mkdir(exist_ok=True)
        config.option.basetemp = str(private / f"pytest-{uuid.uuid4().hex}")
