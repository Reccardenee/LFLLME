import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, JSON, Text, Float
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base, utc_now


def gen_id() -> str:
    return str(uuid.uuid4())


class MemoryChunk(Base):
    """
    Memory chunks for vector retrieval LFLLME.txt:354
    Hierarchical memory LFLLME.txt:310
    Types: raw, episodic, semantic, entity, procedural, working LFLLME.txt:271
    """
    __tablename__ = "memory_chunks"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_id)
    project_id: Mapped[str] = mapped_column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id: Mapped[str | None] = mapped_column(String, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True)
    # Hierarchical denormalization for fast filtering
    chapter_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    scene_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    type: Mapped[str] = mapped_column(String, nullable=False, default="raw")  # raw, episodic, semantic, entity, procedural, working
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # For sqlite tests, store embedding as JSON; for postgres with pgvector, could use Vector type
    embedding: Mapped[list | None] = mapped_column(JSON, nullable=True)
    chunk_metadata: Mapped[dict] = mapped_column(JSON, default=dict)  # entities, topics, timestamp, POV, etc.
    entities: Mapped[list] = mapped_column(JSON, default=list)
    topics: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
