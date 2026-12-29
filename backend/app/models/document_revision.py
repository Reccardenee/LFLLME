import uuid
import hashlib
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, JSON, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base, utc_now


def gen_id() -> str:
    return str(uuid.uuid4())


def content_hash(text: str | None) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()[:12]


class DocumentRevision(Base):
    """
    Per-document content versioning (P0-D).
    Document.content becomes pointer to head_revision_id for compat,
    but immutable history is in revisions. Generation never silently
    overwrites Document — it creates DraftArtifact (GenerationRun.draft)
    then proposes DocumentRevision on commit.
    """

    __tablename__ = "document_revisions"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_id)
    document_id: Mapped[str] = mapped_column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_revision_id: Mapped[str | None] = mapped_column(String, ForeignKey("document_revisions.id"), nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str] = mapped_column(String, nullable=False)
    author: Mapped[str] = mapped_column(String, default="user")  # user, llm, system
    generation_run_id: Mapped[str | None] = mapped_column(String, ForeignKey("generation_runs.id", ondelete="SET NULL"), nullable=True)
    revision_metadata: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    document = relationship("Document", back_populates="revisions", foreign_keys=[document_id])
    generation_run = relationship("GenerationRun")
