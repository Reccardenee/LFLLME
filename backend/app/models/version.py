import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, JSON, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base, utc_now


def gen_id() -> str:
    return str(uuid.uuid4())


class ProjectVersion(Base):
    """
    Versioning LFLLME.txt:871 + branching LFLLME.txt:886
    Snapshot-based for MVP, event-sourced later.
    """
    __tablename__ = "project_versions"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_id)
    project_id: Mapped[str] = mapped_column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_version_id: Mapped[str | None] = mapped_column(String, ForeignKey("project_versions.id"), nullable=True)
    branch: Mapped[str] = mapped_column(String, default="main")
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)  # serialized project state at this version
    event_cursor: Mapped[int | None] = mapped_column(Integer, nullable=True)  # event count at snapshot
    message: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
