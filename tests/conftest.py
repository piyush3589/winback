import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DB_PATH = Path(tempfile.gettempdir()) / "winback_pytest.db"
os.environ["WINBACK_LLM_PROVIDER"] = "mock"
os.environ["WINBACK_DATABASE_URL"] = "postgresql+psycopg2://invalid:invalid@127.0.0.1:1/none"
os.environ["WINBACK_REDIS_URL"] = "redis://127.0.0.1:1/0"
os.environ["WINBACK_SQLITE_PATH"] = str(DB_PATH)

import pytest  # noqa: E402

from winback.store import get_store, reset_store  # noqa: E402


@pytest.fixture
def store():
    reset_store()
    DB_PATH.unlink(missing_ok=True)
    return get_store()
