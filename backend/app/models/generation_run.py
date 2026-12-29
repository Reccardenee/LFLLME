import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, JSON, Float, Integer, Boolean, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base, utc_now


def gen_id() -> str:
    return str(uuid.uuid4())


class GenerationRun(Base):
    """
    Reproducible generation run (Phase A — P0).
    Every POST /generate creates a run with immutable snapshots:
    input_state_version, prompt_hash, retrieval_snapshot, model metadata.
    One run → zero or one committed Event batch (all-or-nothing).
    """

    __tablename__ = "generation_runs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_id)
    project_id: Mapped[str] = mapped_column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    branch: Mapped[str] = mapped_column(String, default="main")
    request: Mapped[dict] = mapped_column(JSON, default=dict)  # {task, context, max_iterations}
    # Idempotency 24h per project (P0-C)
    idempotency_key: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    idempotency_created_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    input_state_version: Mapped[str | None] = mapped_column(String, nullable=True)
    state_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    model: Mapped[str | None] = mapped_column(String, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String, nullable=True)
    prompt_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    prompt_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)  # truncated 50k
    retrieval_snapshot: Mapped[list] = mapped_column(JSON, default=list)
    compiler_version: Mapped[str | None] = mapped_column(String, nullable=True)
    validator_version: Mapped[str | None] = mapped_column(String, nullable=True)
    # overall status + split draft/state for Phase E
    status: Mapped[str] = mapped_column(String, default="queued")  # queued, planning, retrieving, compiling, writing, validating, revising, validated, failed, committed, rejected
    draft_status: Mapped[str] = mapped_column(String, default="generated")  # generated, validated, revision_required, accepted
    state_status: Mapped[str] = mapped_column(String, default="no_changes")  # no_changes, proposed, approved, committed, rejected
    accepted: Mapped[bool] = mapped_column(Boolean, default=False)
    iteration_count: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    token_usage: Mapped[dict] = mapped_column(JSON, default=dict)
    # Phase B: structured proposal stored for commit validation
    proposed_events: Mapped[list] = mapped_column(JSON, default=list)
    facts_used: Mapped[list] = mapped_column(JSON, default=list)
    entities_used: Mapped[list] = mapped_column(JSON, default=list)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    draft: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    steps = relationship("GenerationRunStep", back_populates="run", cascade="all, delete-orphan")


class GenerationRunStep(Base):
    __tablename__ = "generation_run_steps"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_id)
    run_id: Mapped[str] = mapped_column(String, ForeignKey("generation_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    step: Mapped[int] = mapped_column(Integer, nullable=False)
    agent: Mapped[str] = mapped_column(String, nullable=False)  # planner, retriever, compiler, writer, validator, judge
    input_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    output: Mapped[dict] = mapped_column(JSON, default=dict)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String, default="ok")

    run = relationship("GenerationRun", back_populates="steps")
