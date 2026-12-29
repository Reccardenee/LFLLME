from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.project import Project
from app.models.document import Document
from app.models.entity import Entity
from app.models.fact import Fact
from app.models.relationship import Relationship
from app.models.event import Event
from app.models.style import StyleProfile
from app.models.version import ProjectVersion
from app.core.auth.deps import require_project_access

router = APIRouter(prefix="/projects", tags=["state"])


@router.get("/{project_id}/state")
def get_project_state(project_id: str, request: Request, db: Session = Depends(get_db)):
    require_project_access(project_id, request, db)
    proj = db.get(Project, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    docs = db.query(Document).filter(Document.project_id == project_id).order_by(Document.position).all()
    ents = db.query(Entity).filter(Entity.project_id == project_id).all()
    facts = db.query(Fact).filter(Fact.project_id == project_id).all()
    rels = db.query(Relationship).filter(Relationship.project_id == project_id).all()
    events = db.query(Event).filter(Event.project_id == project_id).order_by(Event.created_at).all()
    style = db.get(StyleProfile, project_id)
    versions = db.query(ProjectVersion).filter(ProjectVersion.project_id == project_id).order_by(ProjectVersion.version_number).all()

    # Stats for observability
    return {
        "project": {"id": proj.id, "name": proj.name, "type": proj.type, "settings": proj.settings},
        "documents": [{"id": d.id, "type": d.type, "title": d.title, "parent_id": d.parent_id, "position": d.position} for d in docs],
        "entities": [{"id": e.id, "name": e.name, "type": e.type} for e in ents],
        "facts": [{"id": f.id, "type": f.type, "key": f.key, "value": f.value, "status": f.status, "is_locked": f.is_locked} for f in facts],
        "relationships": [{"id": r.id, "relation": r.relation, "source": r.source_entity_id, "target": r.target_entity_id, "valid_from": r.valid_from, "valid_to": r.valid_to} for r in rels],
        "events": [{"id": e.id, "type": e.type, "timestamp": e.timestamp, "participants": e.participants, "effects": e.effects} for e in events],
        "style": {"profile": style.profile, "metrics": style.metrics} if style else None,
        "versions": [{"id": v.id, "branch": v.branch, "version_number": v.version_number, "message": v.message} for v in versions],
        "stats": {
            "documents": len(docs),
            "entities": len(ents),
            "facts": len(facts),
            "relationships": len(rels),
            "events": len(events),
            "versions": len(versions),
        },
    }


@router.post("/{project_id}/replay")
def replay_events(project_id: str, payload: dict, request: Request, db: Session = Depends(get_db)):
    require_project_access(project_id, request, db)
    """
    Replay events up to a point (by timestamp string or event count).
    Body: {up_to: "chapter_15" | event_id | count}
    Returns reconstructed snapshot by folding event effects.
    """
    proj = db.get(Project, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    events = db.query(Event).filter(Event.project_id == project_id).order_by(Event.created_at).all()

    up_to = payload.get("up_to")
    filtered = events
    if up_to is not None:
        # If up_to is int (count) or string (timestamp/event_id)
        if isinstance(up_to, int):
            filtered = events[:up_to]
        elif isinstance(up_to, str):
            # Try to find event with that id or timestamp
            # If it's a timestamp like "chapter_12", filter by timestamp comparison
            # Simple: include events where timestamp <= up_to OR id == up_to
            def parse_ts(ts: str | None) -> int | None:
                if not ts:
                    return None
                try:
                    return int("".join(filter(str.isdigit, ts)) or 0)
                except:
                    return None

            up_n = parse_ts(up_to)
            if any(e.id == up_to for e in events):
                # up_to is an event_id
                idx = next((i for i, e in enumerate(events) if e.id == up_to), None)
                if idx is not None:
                    filtered = events[: idx + 1]
            elif up_n is not None:
                filtered = [e for e in events if (parse_ts(e.timestamp) or 0) <= up_n or e.timestamp is None]
            else:
                filtered = [e for e in events if e.id == up_to or e.timestamp == up_to]

    # Fold effects into snapshot
    snapshot: dict = {"facts": {}, "relationships": [], "entities": {}}
    for ev in filtered:
        # Apply effects: simple key-value fold
        for k, v in (ev.effects or {}).items():
            # Effects may be {"trust_Maria": {"before": 0.8, "after": 0.2}} or simple
            if isinstance(v, dict) and "after" in v:
                snapshot["facts"][k] = v["after"]
            else:
                snapshot["facts"][k] = v
        # Track participants
        for p in ev.participants or []:
            snapshot["entities"][p] = snapshot["entities"].get(p, 0) + 1

    return {
        "project_id": project_id,
        "up_to": up_to,
        "total_events": len(events),
        "replayed": len(filtered),
        "events": [{"id": e.id, "type": e.type, "timestamp": e.timestamp} for e in filtered],
        "snapshot": snapshot,
    }
