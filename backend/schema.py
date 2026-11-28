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
reference_documents = Table(
    "reference_documents",
    metadata,
    Column("name", Text, primary_key=True),
    Column("version", Text, nullable=False),
    Column("content", Text, nullable=False),
)
decisions = Table(
    "decisions",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.id"), primary_key=True),
    Column("outcome", Text, nullable=False),
    Column("cents", BigInteger, nullable=False),
    Column("reason", Text, nullable=False),
    Column("section", Text, nullable=False),
    Column("approval_limit_cents", BigInteger),
    Column("hold_reason", Text),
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
    Column("calculation_json", Text),
    Column("decided_by", Text, nullable=False),
    Column("decided_at", Text, server_default=timestamp),
)
reviews = Table(
    "reviews",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.id"), primary_key=True),
    Column("thread_id", Text, unique=True, nullable=False),
)
returned_decisions = Table(
    "returned_decisions",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.id"), nullable=False, index=True),
    Column("handler_id", Text, nullable=False),
    Column("handler_name", Text, nullable=False),
    Column("note", Text, nullable=False),
    Column("returned_at", Text, nullable=False),
    Column("decision", Text, nullable=False),
)
payout_calculations = Table(
    "payout_calculations",
    metadata,
    Column("thread_id", Text, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.id"), nullable=False),
    Column("cents", BigInteger, nullable=False),
    Column("lines", Text, nullable=False),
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
activity = Table(
    "activity",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.id")),
    Column("message", Text, nullable=False),
    Column("detail", Text),
    Column("recorded_at", Text, server_default=timestamp),
)

runs = Table(
    "swarm_runs",
    metadata,
    Column("id", Text, primary_key=True),
    Column("dataset", Text, nullable=False),
    Column("tiny", Integer, nullable=False),
    Column("concurrency", Integer, nullable=False),
    Column("model", Text, nullable=False),
    Column("reasoning_effort", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("started_at", Text, nullable=False),
    Column("finished_at", Text),
    Column("stop_reason", Text),
)
runtime_executions = Table(
    "runtime_executions",
    metadata,
    Column("id", Text, primary_key=True),
    Column("target_id", Text, nullable=False, index=True),
    Column("kind", Text, nullable=False),
    Column("operation", Text, nullable=False),
    Column("handler_id", Text, nullable=False),
    Column("started_at", Text, nullable=False),
    Column("accepted_at", Text),
    Column("heartbeat_at", Text),
    Column("released_at", Text),
)
run_claims = Table(
    "swarm_run_claims",
    metadata,
    Column("run_id", Text, ForeignKey("swarm_runs.id"), primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.id"), primary_key=True),
    Column("position", Integer, nullable=False),
    Column("final_status", Text),
    Column("final_outcome", Text),
    Column("final_cents", BigInteger),
)
work_slices = Table(
    "claim_work_slices",
    metadata,
    Column("id", Text, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.id"), nullable=False),
    Column("thread_id", Text, nullable=False),
    Column("run_id", Text, ForeignKey("swarm_runs.id")),
    Column("started_at", Text, nullable=False),
    Column("last_seen_at", Text, nullable=False),
    Column("finished_at", Text),
)
claim_leases = Table(
    "claim_leases",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.id"), primary_key=True),
    Column("work_id", Text, ForeignKey("claim_work_slices.id"), nullable=False),
    Column("heartbeat_at", Text, nullable=False),
    Column("execution_id", Text, ForeignKey("runtime_executions.id")),
)
model_usage = Table(
    "claim_model_usage",
    metadata,
    Column("thread_id", Text, primary_key=True),
    Column("call_number", Integer, primary_key=True),
    Column("work_id", Text, ForeignKey("claim_work_slices.id"), nullable=False),
    Column("input_tokens", Integer),
    Column("output_tokens", Integer),
    Column("total_tokens", Integer),
    Column("cost", Text),
    Column("kind", Text, nullable=False, server_default="claim"),
)
evaluation_sources = Table(
    "evaluation_sources",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("dataset", Text, primary_key=True),
    Column("evidence", Text, nullable=False),
)
answer_keys = Table(
    "evaluation_answer_keys",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("dataset", Text, primary_key=True),
    Column("outcome", Text, nullable=False),
    Column("cents", BigInteger, nullable=False),
    Column("tiny", Integer, nullable=False),
)
evaluation_copies = Table(
    "evaluation_copies",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.id"), primary_key=True),
    Column("source_id", Text, nullable=False),
    Column("run_id", Text, ForeignKey("swarm_runs.id"), nullable=False),
)

config_versions = Table(
    "claim_config_versions",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("value", Text, nullable=False),
)
recipe_versions = Table(
    "improvement_recipe_versions",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("value", Text, nullable=False),
)
run_versions = Table(
    "swarm_run_versions",
    metadata,
    Column("run_id", Text, ForeignKey("swarm_runs.id"), primary_key=True),
    Column("version", Integer, ForeignKey("claim_config_versions.id"), nullable=False),
    Column("round_id", Text),
)
settings_audit = Table(
    "improvement_settings_audit",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("value", Text, nullable=False),
    Column("handler_id", Text, nullable=False),
    Column("changed_at", Text, nullable=False),
)
answer_references = Table(
    "evaluation_answer_references",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("dataset", Text, primary_key=True),
    Column("reason", Text, nullable=False),
    Column("reference", Text, nullable=False),
)
grades = Table(
    "evaluation_grades",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.id"), primary_key=True),
    Column("value", Text, nullable=False),
)
regrades = Table(
    "evaluation_regrades",
    metadata,
    Column("run_id", Text, ForeignKey("swarm_runs.id"), primary_key=True),
    Column("value", Text, nullable=False),
)
improvement_rounds = Table(
    "improvement_rounds",
    metadata,
    Column("id", Text, primary_key=True),
    Column("value", Text, nullable=False),
)

copilot_conversations = Table(
    "copilot_conversations",
    metadata,
    Column("id", Text, primary_key=True),
    Column("handler_id", Text, nullable=False, index=True),
    Column("title", Text),
    Column("created_at", Text, nullable=False),
    Column("updated_at", Text, nullable=False),
)
copilot_turns = Table(
    "copilot_turns",
    metadata,
    Column("id", Text, primary_key=True),
    Column(
        "conversation_id",
        Text,
        ForeignKey("copilot_conversations.id"),
        nullable=False,
        index=True,
    ),
    Column("message", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("generation", Text, nullable=False),
    Column("created_at", Text, nullable=False),
    Column("working_since", Text, nullable=False),
    Column("accepted_at", Text),
    Column("finished_at", Text),
    Column("model", Text, nullable=False),
    Column("calls", Integer, nullable=False, server_default="0"),
    Column("cost", Text, nullable=False, server_default="0"),
    Column("answer", Text),
    Column("error", Text),
    Column("confirmation", Text),
    Column("consent", Text),
    Column("report", Text),
)
copilot_steps = Table(
    "copilot_steps",
    metadata,
    Column("turn_id", Text, ForeignKey("copilot_turns.id"), primary_key=True),
    Column("id", Text, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("main_input", Text, nullable=False),
    Column("inputs", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("result", Text),
    Column("reason", Text),
    Column("started_at", Text, nullable=False),
    Column("finished_at", Text),
)
copilot_actions = Table(
    "copilot_actions",
    metadata,
    Column("turn_id", Text, ForeignKey("copilot_turns.id"), primary_key=True),
    Column("name", Text, primary_key=True),
    Column("result", Text, nullable=False),
)
