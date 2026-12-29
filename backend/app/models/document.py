import uuid
from datetime import datetime
from sqlalchemy import String, Integer, Text, DateTime, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base, utc_now


def gen_id() -> str:
    return str(uuid.uuid4())


class Document(Base):
    """
    Hierarchical document node: Project -> Outline -> Act -> Chapter -> Scene -> Paragraph
    LFLLME.txt:310 and 1170
    """
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_id)
    project_id: Mapped[str] = mapped_column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_id: Mapped[str | None] = mapped_column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=True, index=True)
    type: Mapped[str] = mapped_column(String, nullable=False)  # outline, act, chapter, scene, paragraph
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str | None] = mapped_column(String, nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    doc_metadata: Mapped[dict] = mapped_column(JSON, default=dict)
    # Per-document revision pointer (P0-D) — use_alter breaks cycle
    head_revision_id: Mapped[str | None] = mapped_column(String, ForeignKey("document_revisions.id", use_alter=True, name="fk_document_head_revision"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)

    project = relationship("Project", back_populates="documents")
    parent = relationship("Document", remote_side=[id], back_populates="children")
    children = relationship("Document", back_populates="parent", cascade="all, delete-orphan")
    revisions = relationship("DocumentRevision", back_populates="document", cascade="all, delete-orphan", foreign_keys="DocumentRevision.document_id")
    head_revision = relationship("DocumentRevision", foreign_keys=[head_revision_id], post_update=True)
