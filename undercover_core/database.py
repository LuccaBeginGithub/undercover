"""Connection settings shared by the app and checkpoint worker."""

import os
from pathlib import Path

POSTGRES_CONNECT_ARGS = {
    "connect_timeout": 10,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
}
POSTGRES_SCOPE = """
SELECT set_config('search_path', 'undercover', true),
       set_config('TimeZone', 'UTC', true),
       set_config('statement_timeout', '90000', true)
"""


def sqlite_path() -> str:
    default = Path(__file__).resolve().parents[1] / "undercover.sqlite3"
    return os.environ.get("UNDERCOVER_DB", str(default))
