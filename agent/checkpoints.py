"""Open the synchronous checkpoint store selected for this run."""

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from undercover_core.database import POSTGRES_CONNECT_ARGS, sqlite_path


@contextmanager
def saver_factory() -> Iterator[Callable[[], BaseCheckpointSaver]]:
    url = os.getenv("DATABASE_URL")
    if not url:
        with SqliteSaver.from_conn_string(sqlite_path()) as saver:
            saver.setup()
            yield lambda: saver
        return
    with ConnectionPool[Connection[DictRow]](
        conninfo=url,
        min_size=1,
        max_size=4,
        open=False,
        timeout=120,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            **POSTGRES_CONNECT_ARGS,
        },
    ) as pool:
        with pool.connection() as connection, connection.transaction():
            connection.execute("SELECT pg_advisory_xact_lock(751003)")
            connection.execute("CREATE SCHEMA IF NOT EXISTS undercover")
        saver = PostgresSaver(pool)
        saver.setup()
        yield lambda: PostgresSaver(pool)


@contextmanager
def open_saver() -> Iterator[BaseCheckpointSaver]:
    with saver_factory() as create:
        yield create()
