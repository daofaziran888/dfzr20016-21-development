"""Shared pytest fixtures: isolate each test in a temporary sqlite database."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def isolated_store():
    with tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False) as tf:
        db_path = tf.name
    os.environ["WORKBENCH_DB"] = db_path
    for mod in [k for k in list(sys.modules) if k.startswith("app")]:
        del sys.modules[mod]
    yield
    try:
        os.unlink(db_path)
    except OSError:
        pass
    triage = os.path.join(os.path.dirname(db_path), "triage.sqlite3")
    try:
        os.unlink(triage)
    except OSError:
        pass
