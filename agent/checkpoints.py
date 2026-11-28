"""Open the synchronous checkpoint store selected for this run."""

import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, closing, contextmanager, nullcontext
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
from undercover_core.work_identity import WorkIdentity, current_work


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
    worker = WorkIdentity()

    @contextmanager
    def _cursor(self, *, pipeline: bool = False) -> Iterator[Cursor[DictRow]]:
        with self.lock, scoped_cursor(self.conn) as cursor:
            if pipeline:
                validate_owner(cursor, self.worker, postgres=True)
            yield cursor


class ScopedPostgresStore(PostgresStore):
    MIGRATIONS = transaction_migrations(PostgresStore.MIGRATIONS)

    @contextmanager
    def _cursor(self, *, pipeline: bool = False) -> Iterator[Cursor[DictRow]]:
        with scoped_cursor(self.conn) as cursor:
            yield cursor


class ScopedSqliteSaver(SqliteSaver):
    worker = WorkIdentity()

    @contextmanager
    def cursor(self, transaction: bool = True) -> Iterator[sqlite3.Cursor]:
        if not transaction:
            with super().cursor(transaction=False) as cursor:
                yield cursor
            return
        with self.lock, self.conn, closing(self.conn.cursor()) as cursor:
            cursor.execute("BEGIN IMMEDIATE")
            validate_owner(cursor, self.worker, postgres=False)
            yield cursor


def owned(saver: BaseCheckpointSaver, worker: WorkIdentity) -> BaseCheckpointSaver:
    if isinstance(saver, ScopedPostgresSaver):
        guarded = ScopedPostgresSaver(saver.conn)
        guarded.worker = worker
        return guarded
    if isinstance(saver, SqliteSaver):
        sqlite = ScopedSqliteSaver(saver.conn, serde=saver.serde)
        sqlite.is_setup = saver.is_setup
        sqlite.lock = saver.lock
        sqlite.worker = worker
        return sqlite
    return saver


POSTGRES_EXECUTION = """
SELECT id FROM runtime_executions
WHERE id=%s AND released_at IS NULL AND accepted_at IS NOT NULL
  AND CAST(heartbeat_at AS timestamptz) > CURRENT_TIMESTAMP - INTERVAL '5 minutes'
FOR SHARE
"""
SQLITE_EXECUTION = """
SELECT id FROM runtime_executions
WHERE id=? AND released_at IS NULL AND accepted_at IS NOT NULL
  AND julianday(heartbeat_at) > julianday('now', '-5 minutes')
"""
POSTGRES_CLAIM = """
SELECT work_id FROM claim_leases
WHERE work_id=%s AND execution_id IS NOT DISTINCT FROM %s
  AND (execution_id IS NOT NULL
       OR CAST(heartbeat_at AS timestamptz) > CURRENT_TIMESTAMP - INTERVAL '5 minutes')
  AND NOT EXISTS (
      SELECT 1 FROM claim_work_slices w JOIN swarm_runs r ON r.id=w.run_id
      WHERE w.id=claim_leases.work_id AND r.status<>'running'
  )
FOR SHARE
"""
SQLITE_CLAIM = """
SELECT work_id FROM claim_leases
WHERE work_id=? AND execution_id IS ?
  AND (execution_id IS NOT NULL
       OR julianday(heartbeat_at) > julianday('now', '-5 minutes'))
  AND NOT EXISTS (
      SELECT 1 FROM claim_work_slices w JOIN swarm_runs r ON r.id=w.run_id
      WHERE w.id=claim_leases.work_id AND r.status<>'running'
  )
"""


def validate_owner(
    cursor: Cursor[DictRow] | sqlite3.Cursor, worker: WorkIdentity, *, postgres: bool
) -> None:
    if worker.execution:
        cursor.execute(
            POSTGRES_EXECUTION if postgres else SQLITE_EXECUTION,
            (worker.execution,),
        )
        if cursor.fetchone() is None:
            raise RuntimeError("The execution no longer owns this checkpoint.")
    if worker.claim_work:
        cursor.execute(
            POSTGRES_CLAIM if postgres else SQLITE_CLAIM,
            (worker.claim_work, worker.execution),
        )
        if cursor.fetchone() is None:
            raise RuntimeError("The claim reservation no longer owns this checkpoint.")


@contextmanager
def resources(*, with_memory: bool | None = None) -> Iterator[Resources]:
    url = os.getenv("DATABASE_URL")
    memory_enabled = os.getenv("UNDERCOVER_CUSTOMER_MEMORY_ENABLED", "").lower() in (
        "1",
        "true",
        "yes",
    )
    if with_memory is not None:
        memory_enabled = with_memory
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
                with scoped_cursor(connection) as cursor:
                    validate_owner(cursor, current_work(), postgres=True)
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
