import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base, utc_now


def gen_id() -> str:
    return str(uuid.uuid4())


class EventType:
    """Authoritative event types — every state change is an Event (Phase 1)."""

    FACT_CREATED = "fact_created"
    FACT_UPDATED = "fact_updated"
    FACT_LOCKED = "fact_locked"
    FACT_UNLOCKED = "fact_unlocked"
    ENTITY_CREATED = "entity_created"
    ENTITY_RENAMED = "entity_renamed"
    RELATIONSHIP_CHANGED = "relationship_changed"
    DOCUMENT_CREATED = "document_created"
    DOCUMENT_EDITED = "document_edited"
    TRUST_CHANGED = "trust_changed"
    USER_CHANGED_FACT = "user_changed_fact"
    USER_LOCKED_FACT = "user_locked_fact"
    USER_REJECTED_FACT = "user_rejected_fact"
    SCENE_CREATED = "scene_created"
    GENERATED_PROPOSAL_ACCEPTED = "generated_proposal_accepted"

    ALL = {
        FACT_CREATED, FACT_UPDATED, FACT_LOCKED, FACT_UNLOCKED,
        ENTITY_CREATED, ENTITY_RENAMED, RELATIONSHIP_CHANGED, DOCUMENT_CREATED, DOCUMENT_EDITED,
        TRUST_CHANGED, USER_CHANGED_FACT, USER_LOCKED_FACT, USER_REJECTED_FACT,
        SCENE_CREATED, GENERATED_PROPOSAL_ACCEPTED,
    }


class Event(Base):
    """
    Timeline events + plot state LFLLME.txt:566, LFLLME.txt:1195
    State transitions LFLLME.txt:850

    Immutable event store — every meaningful state change appends an Event.
    Facts/relationships are projections of the event stream (Phase 1).
    """
    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_id)
    project_id: Mapped[str] = mapped_column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    type: Mapped[str] = mapped_column(String, nullable=False)  # see EventType, e.g. relationship.trust_changed
    timestamp: Mapped[str | None] = mapped_column(String, nullable=True)  # day_42, chapter_18, etc. LFLLME.txt:407
    participants: Mapped[list] = mapped_column(JSON, default=list)
    # Typed envelope (P0-A): every event has typed payload; effects retained 2 releases for compat
    aggregate_type: Mapped[str | None] = mapped_column(String, nullable=True)  # relationship, document, entity, fact, style
    aggregate_id: Mapped[str | None] = mapped_column(String, nullable=True)  # e.g. marco:maria, doc id
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # typed: {after: 0.2, reason, evidence} etc.
    effects: Mapped[dict] = mapped_column(JSON, default=dict)  # DEPRECATED compat — mirrors payload.after for old readers
    source_document_id: Mapped[str | None] = mapped_column(String, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    event_metadata: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    project = relationship("Project")
