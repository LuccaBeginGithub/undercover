"""Open the synchronous checkpoint store selected for this run."""

import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.base import BaseStore
from langgraph.store.postgres import PostgresStore
from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from undercover_core.database import POSTGRES_CONNECT_ARGS, sqlite_path
from undercover_core.memory import MEMORY_LOCK


@dataclass(frozen=True)
class Resources:
    saver: Callable[[], BaseCheckpointSaver]
    memory: BaseStore | None = None
    memory_transaction: Callable[[], AbstractContextManager[BaseStore]] | None = None


@contextmanager
def resources() -> Iterator[Resources]:
    url = os.getenv("DATABASE_URL")
    memory_enabled = os.getenv("UNDERCOVER_CUSTOMER_MEMORY_ENABLED", "").lower() in (
        "1",
        "true",
        "yes",
    )
    if not url:
        if memory_enabled:
            raise RuntimeError("Customer memory requires a PostgreSQL DATABASE_URL.")
        with SqliteSaver.from_conn_string(sqlite_path()) as saver:
            saver.setup()
            yield Resources(lambda: saver)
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
        if not memory_enabled:
            yield Resources(lambda: PostgresSaver(pool))
            return
        memory = PostgresStore(pool)
        with pool.connection() as connection:
            connection.execute("SELECT pg_advisory_lock(%s)", (MEMORY_LOCK,))
            try:
                PostgresStore(connection).setup()
            finally:
                connection.execute("SELECT pg_advisory_unlock(%s)", (MEMORY_LOCK,))

        @contextmanager
        def memory_transaction():
            with pool.connection() as connection, connection.transaction():
                connection.execute("SELECT pg_advisory_xact_lock(%s)", (MEMORY_LOCK,))
                yield PostgresStore(connection)

        yield Resources(lambda: PostgresSaver(pool), memory, memory_transaction)


@contextmanager
def saver_factory() -> Iterator[Callable[[], BaseCheckpointSaver]]:
    with resources() as selected:
        yield selected.saver


@contextmanager
def open_saver() -> Iterator[BaseCheckpointSaver]:
    with saver_factory() as create:
        yield create()
