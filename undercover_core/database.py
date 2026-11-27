"""Connection settings shared by the app and checkpoint worker."""

import os
from pathlib import Path

POSTGRES_CONNECT_ARGS = {
    "options": "-c search_path=undercover -c timezone=UTC -c statement_timeout=90000",
    "connect_timeout": 10,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
}


def sqlite_path() -> str:
    default = Path(__file__).resolve().parents[1] / "undercover.sqlite3"
    return os.environ.get("UNDERCOVER_DB", str(default))
