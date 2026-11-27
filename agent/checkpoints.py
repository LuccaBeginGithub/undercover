"""Open the synchronous checkpoint store selected for this run."""

import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.base import BaseStore
from langgraph.store.postgres import PostgresStore
from psycopg import Connection, Cursor
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from undercover_core.database import POSTGRES_CONNECT_ARGS, POSTGRES_SCOPE, sqlite_path
from undercover_core.memory import MEMORY_LOCK


@dataclass(frozen=True)
class Resources:
    saver: Callable[[], BaseCheckpointSaver]
    memory: BaseStore | None = None
    memory_transaction: Callable[[], AbstractContextManager[BaseStore]] | None = None


def transaction_migrations(migrations: list[str]) -> list[str]:
    return [sql.replace("INDEX CONCURRENTLY", "INDEX") for sql in migrations]


@contextmanager
def scoped_cursor(source: Connection[DictRow] | ConnectionPool[Connection[DictRow]]):
    context = (
        source.connection()
        if isinstance(source, ConnectionPool)
        else nullcontext(source)
    )
    with context as conn, conn.transaction(), conn.cursor(binary=True) as cursor:
        conn.execute(POSTGRES_SCOPE)
        yield cursor


class ScopedPostgresSaver(PostgresSaver):
    MIGRATIONS = transaction_migrations(PostgresSaver.MIGRATIONS)

    @contextmanager
    def _cursor(self, *, pipeline: bool = False) -> Iterator[Cursor[DictRow]]:
        with self.lock, scoped_cursor(self.conn) as cursor:
            yield cursor


class ScopedPostgresStore(PostgresStore):
    MIGRATIONS = transaction_migrations(PostgresStore.MIGRATIONS)

    @contextmanager
    def _cursor(self, *, pipeline: bool = False) -> Iterator[Cursor[DictRow]]:
        with scoped_cursor(self.conn) as cursor:
            yield cursor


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
            "prepare_threshold": None,
            "row_factory": dict_row,
            **POSTGRES_CONNECT_ARGS,
        },
    ) as pool:
        with pool.connection() as connection, connection.transaction():
            connection.execute("SELECT pg_advisory_xact_lock(751003)")
            connection.execute("CREATE SCHEMA IF NOT EXISTS undercover")
            ScopedPostgresSaver(connection).setup()

        def create() -> BaseCheckpointSaver:
            return ScopedPostgresSaver(pool)

        if not memory_enabled:
            yield Resources(create)
            return
        memory = ScopedPostgresStore(pool)
        with pool.connection() as connection, connection.transaction():
            connection.execute("SELECT pg_advisory_xact_lock(%s)", (MEMORY_LOCK,))
            ScopedPostgresStore(connection).setup()

        @contextmanager
        def memory_transaction():
            with pool.connection() as connection, connection.transaction():
                connection.execute("SELECT pg_advisory_xact_lock(%s)", (MEMORY_LOCK,))
                yield ScopedPostgresStore(connection)

        yield Resources(create, memory, memory_transaction)


@contextmanager
def saver_factory() -> Iterator[Callable[[], BaseCheckpointSaver]]:
    with resources() as selected:
        yield selected.saver


@contextmanager
def open_saver() -> Iterator[BaseCheckpointSaver]:
    with saver_factory() as create:
        yield create()
