"""
Projection service — Phase 1: events are authoritative, facts are projections.

Every state change appends an immutable Event, then the projector
applies its effects to current-state tables (facts via StateTransitionService).
This gives replay, audit, branch, diff, undo.
"""

from sqlalchemy.orm import Session

from app.models.event import Event
from app.core.transition import StateTransitionService


class ProjectionService:
    def __init__(self, db: Session):
        self.db = db
        self.transition = StateTransitionService(db)

    def append_event_and_project(
        self,
        project_id: str,
        type: str,
        effects: dict | None = None,
        participants: list | None = None,
        timestamp: str | None = None,
        source_document_id: str | None = None,
        event_metadata: dict | None = None,
        commit: bool = True,
    ) -> Event:
        """
        Append an immutable Event and project its effects to state.
        Returns the created Event (already flushed, with id).
        When commit=False the caller owns the transaction.
        """
        ev = Event(
            project_id=project_id,
            type=type,
            effects=effects or {},
            participants=participants or [],
            timestamp=timestamp,
            source_document_id=source_document_id,
            event_metadata=event_metadata or {},
        )
        self.db.add(ev)
        self.db.flush()  # assign id before projection
        # Project: only value/status effects are applied via transition;
        # lock/status changes are handled by caller after.
        # We still call transition for value effects; it commits if commit=True.
        if ev.effects:
            self.transition.apply_event(ev, commit=commit)
            if commit:
                # transition committed; event is already persisted
                self.db.refresh(ev)
        else:
            if commit:
                self.db.commit()
                self.db.refresh(ev)
        return ev

    def project_existing(self, event: Event, commit: bool = True):
        """Project an already-persisted Event (e.g., from POST /events)."""
        self.transition.apply_event(event, commit=commit)


def append_event_and_project(
    db: Session,
    project_id: str,
    type: str,
    effects: dict | None = None,
    participants: list | None = None,
    timestamp: str | None = None,
    source_document_id: str | None = None,
    event_metadata: dict | None = None,
    commit: bool = True,
) -> Event:
    svc = ProjectionService(db)
    return svc.append_event_and_project(
        project_id=project_id,
        type=type,
        effects=effects,
        participants=participants,
        timestamp=timestamp,
        source_document_id=source_document_id,
        event_metadata=event_metadata,
        commit=commit,
    )
