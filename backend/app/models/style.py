from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base, utc_now


class StyleProfile(Base):
    """
    Style model LFLLME.txt:509 + drift detection LFLLME.txt:534
    """
    __tablename__ = "style_profiles"

    project_id: Mapped[str] = mapped_column(String, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    profile: Mapped[dict] = mapped_column(JSON, default=dict)  # Voice, POV, Tense, Syntax, etc. LFLLME.txt:512
    examples: Mapped[list] = mapped_column(JSON, default=list)  # canonical passages
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)  # sentence length, lexical diversity, etc.
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)
