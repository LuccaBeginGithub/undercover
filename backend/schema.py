"""Shared SQLite and Postgres table definitions."""

from sqlalchemy import (
    BigInteger,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    Table,
    Text,
    text,
)

metadata = MetaData()
timestamp = text("CAST(CURRENT_TIMESTAMP AS TEXT)")
claims = Table(
    "claims",
    metadata,
    Column("id", Text, primary_key=True),
    Column("evidence", Text, nullable=False),
    Column("status", Text, nullable=False, server_default="waiting"),
)
settings = Table(
    "settings",
    metadata,
    Column("key", Text, primary_key=True),
    Column("value", Text),
)
decisions = Table(
    "decisions",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.id"), primary_key=True),
    Column("outcome", Text, nullable=False),
    Column("cents", BigInteger, nullable=False),
    Column("reason", Text, nullable=False),
    Column("section", Text, nullable=False),
)
payments = Table(
    "payments",
    metadata,
    Column("claim_id", Text, ForeignKey("decisions.claim_id"), primary_key=True),
    Column("cents", BigInteger, nullable=False),
    Column("handler_id", Text),
    Column("paid_at", Text, server_default=timestamp),
)
signoffs = Table(
    "signoffs",
    metadata,
    Column("claim_id", Text, ForeignKey("decisions.claim_id"), primary_key=True),
    Column("handler_id", Text, nullable=False),
    Column("signed_off_at", Text, nullable=False, server_default=timestamp),
)
decision_references = Table(
    "decision_references",
    metadata,
    Column("claim_id", Text, ForeignKey("decisions.claim_id"), primary_key=True),
    Column("manual_version", Text, nullable=False),
    Column("manual_sections", Text, nullable=False),
    Column("calculation", Text, nullable=False),
    Column("decided_by", Text, nullable=False),
    Column("decided_at", Text, server_default=timestamp),
)
reviews = Table(
    "reviews",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.id"), primary_key=True),
    Column("thread_id", Text, unique=True, nullable=False),
)
model_calls = Table(
    "model_calls",
    metadata,
    Column("thread_id", Text, primary_key=True),
    Column("calls", Integer, nullable=False),
)
review_failures = Table(
    "review_failures",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.id"), primary_key=True),
    Column("failures", Integer, nullable=False),
)
queue_review = Table(
    "queue_review",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("status", Text, nullable=False),
    Column("total", Integer, nullable=False),
    Column("attempted", Integer, nullable=False),
    Column("needs_retry", Integer, nullable=False),
)
queue_runs = Table(
    "queue_runs",
    metadata,
    Column(
        "id",
        Integer,
        ForeignKey("queue_review.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("run_id", Text, unique=True, nullable=False),
    Column("summary", Text),
)
queue_items = Table(
    "queue_items",
    metadata,
    Column(
        "run_id",
        Text,
        ForeignKey("queue_runs.run_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("claim_id", Text, ForeignKey("claims.id"), primary_key=True),
    Column("position", Integer),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("state", Text, nullable=False, server_default="todo"),
)
activity = Table(
    "activity",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.id")),
    Column("message", Text, nullable=False),
    Column("recorded_at", Text, server_default=timestamp),
)
