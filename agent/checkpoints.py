"""Open the synchronous checkpoint store selected for this run."""

import os
from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from backend.store import sqlite_path


@contextmanager
def open_saver() -> Iterator[BaseCheckpointSaver]:
    url = os.getenv("DATABASE_URL")
    if not url:
        with SqliteSaver.from_conn_string(sqlite_path()) as saver:
            yield saver
        return
    with ConnectionPool[Connection[DictRow]](
        conninfo=url,
        min_size=1,
        max_size=4,
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": "-c search_path=undercover -c timezone=UTC",
        },
    ) as pool:
        with pool.connection() as connection, connection.transaction():
            connection.execute("SELECT pg_advisory_xact_lock(751003)")
            connection.execute("CREATE SCHEMA IF NOT EXISTS undercover")
        saver = PostgresSaver(pool)
        saver.setup()
        yield saver
