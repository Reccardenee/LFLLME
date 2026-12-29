import uuid
from datetime import datetime
from sqlalchemy import String, Float, DateTime, ForeignKey, JSON, Boolean
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base, utc_now


def gen_id() -> str:
    return str(uuid.uuid4())


# Canonical fact types LFLLME.txt:201
FACT_TYPES = {"fact", "state", "belief", "unknown", "event", "rule", "constraint", "inference"}
STATUSES = {"canonical", "proposed", "uncertain", "rejected", "deprecated"}


class Fact(Base):
    """
    Canonical facts with provenance LFLLME.txt:159 + 232
    Every generated fact is a proposal until validated LFLLME.txt:1599
    """
    __tablename__ = "facts"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_id)
    project_id: Mapped[str] = mapped_column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    entity_id: Mapped[str | None] = mapped_column(String, ForeignKey("entities.id", ondelete="SET NULL"), nullable=True, index=True)
    type: Mapped[str] = mapped_column(String, nullable=False)  # fact, state, belief, etc.
    key: Mapped[str | None] = mapped_column(String, nullable=True)  # e.g., "age", "trusts", "location"
    value: Mapped[dict | str | int | float | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String, default="proposed")  # canonical, proposed, uncertain, etc.
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    source: Mapped[str] = mapped_column(String, default="user")  # user, llm, extraction, etc.
    # Provenance LFLLME.txt:232
    provenance: Mapped[dict] = mapped_column(JSON, default=dict)  # {document_id, chapter_id, scene_id, paragraph, extraction_model, human_confirmed}
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False)  # LFLLME.txt:921
    version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)

    project = relationship("Project", back_populates="facts")
    entity = relationship("Entity")
