import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base, utc_now


def gen_id() -> str:
    return str(uuid.uuid4())


class Membership(Base):
    __tablename__ = "workspace_memberships"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_id)
    workspace_id: Mapped[str] = mapped_column(String, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String, default="editor")  # owner/editor/reviewer/viewer
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    workspace = relationship("Workspace")
    user = relationship("User")
