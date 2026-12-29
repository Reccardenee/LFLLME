"""
State transitions LFLLME.txt:850
Applies event effects to canonical state (facts, relationships).
Every event that changes trust/knowledge etc. should update the Fact store.
"""

import logging
from sqlalchemy.orm import Session
from app.models.fact import Fact
from app.models.event import Event

logger = logging.getLogger(__name__)


class StateTransitionService:
    def __init__(self, db: Session):
        self.db = db

    def apply_event(self, event: Event, commit: bool = True) -> list[Fact]:
        """
        Apply event.effects to facts.
        Effects format: {"trust_Maria": {"before": 0.8, "after": 0.2}} or {"key": value} or {"key": {"after": value}}
        Returns list of updated/created facts.
        When commit=False the caller owns the transaction (flush only, no commit).
        """
        updated: list[Fact] = []
        if not event.effects:
            return updated

        for key, effect in event.effects.items():
            # Normalize effect value
            if isinstance(effect, dict) and "after" in effect:
                new_val = effect["after"]
            elif isinstance(effect, dict) and "value" in effect:
                new_val = effect["value"]
            else:
                new_val = effect

            # Try to find existing fact by key and project
            # Key may be like "trust_Maria" or "age" etc.
            # We search for fact with matching key and project_id
            existing = (
                self.db.query(Fact)
                .filter(Fact.project_id == event.project_id, Fact.key == key)
                .first()
            )
            if existing:
                if existing.is_locked and existing.value != new_val:
                    logger.warning(
                        "Cannot apply event %s to locked fact %s (%s); locked facts are immutable",
                        getattr(event, "id", None),
                        existing.id,
                        key,
                    )
                    continue
                # Update existing canonical fact
                existing.value = new_val
                existing.version += 1
                # Keep provenance
                existing.provenance = {**(existing.provenance or {}), "last_event": event.id, "updated_via": "transition"}
                updated.append(existing)
            else:
                # Create new fact as canonical (event-sourced facts are trustworthy)
                # Try to infer entity_id from participants or key
                entity_id = None
                if event.participants:
                    # Heuristic: first participant as entity
                    entity_id = event.participants[0] if isinstance(event.participants[0], str) and len(event.participants[0]) > 10 else None
                new_fact = Fact(
                    project_id=event.project_id,
                    entity_id=entity_id,
                    type="state",
                    key=key,
                    value=new_val,
                    status="canonical",
                    confidence=1.0,
                    source=f"event:{event.id}",
                    provenance={"event_id": event.id, "event_type": event.type, "timestamp": event.timestamp},
                )
                self.db.add(new_fact)
                updated.append(new_fact)

        if commit:
            self.db.commit()
            for f in updated:
                self.db.refresh(f)
        else:
            self.db.flush()
        return updated

    def apply_events(self, events: list[Event], commit: bool = True) -> list[Fact]:
        all_updated: list[Fact] = []
        for ev in events:
            all_updated.extend(self.apply_event(ev, commit=commit))
        if not commit:
            self.db.flush()
        return all_updated

    def replay_project(self, project_id: str, up_to: str | int | None = None, reset: bool = False) -> list[Fact]:
        """
        Replay all events for a project up to a point, applying transitions.
        Returns final facts state.
        When reset=True, clears existing projected facts for the project first
        to ensure clean, drift-free reconstruction from the event stream.
        """
        if reset:
            self.db.query(Fact).filter(Fact.project_id == project_id).delete()
            self.db.flush()

        q = self.db.query(Event).filter(Event.project_id == project_id).order_by(Event.created_at)
        events = q.all()
        if up_to is not None:
            if isinstance(up_to, int):
                events = events[:up_to]
            elif isinstance(up_to, str):
                # Find by id or timestamp
                idx = next((i for i, e in enumerate(events) if e.id == up_to), None)
                if idx is not None:
                    events = events[: idx + 1]
                else:
                    # Filter by timestamp
                    def parse(ts: str | None) -> int:
                        if not ts:
                            return 0
                        try:
                            return int("".join(filter(str.isdigit, ts)) or 0)
                        except:
                            return 0
                    up_n = parse(up_to)
                    events = [e for e in events if parse(e.timestamp) <= up_n]

        return self.apply_events(events)
