import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, JSON, Float
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base, utc_now


def gen_id() -> str:
    return str(uuid.uuid4())


class Relationship(Base):
    """
    Knowledge Graph edges LFLLME.txt:380 + Temporal Graph LFLLME.txt:402
    """
    __tablename__ = "relationships"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_id)
    project_id: Mapped[str] = mapped_column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    source_entity_id: Mapped[str] = mapped_column(String, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False, index=True)
    target_entity_id: Mapped[str] = mapped_column(String, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False, index=True)
    relation: Mapped[str] = mapped_column(String, nullable=False)  # son_of, distrusts, lives_in, etc.
    strength: Mapped[float] = mapped_column(Float, default=1.0)
    valid_from: Mapped[str | None] = mapped_column(String, nullable=True)  # chapter_1
    valid_to: Mapped[str | None] = mapped_column(String, nullable=True)  # chapter_12 or None for present
    rel_metadata: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
