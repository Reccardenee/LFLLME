from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.event import Event
from app.schemas.event import EventCreate, EventOut
from app.core.transition import StateTransitionService
from app.core.auth.deps import require_project_access

router = APIRouter(prefix="/events", tags=["events"])


@router.post("", response_model=EventOut, status_code=201)
def create_event(payload: EventCreate, request: Request, db: Session = Depends(get_db)):
    require_project_access(payload.project_id, request, db)
    ev = Event(**payload.model_dump())
    db.add(ev)
    db.flush()
    # Project event effects to state (facts) — event store is authoritative
    if ev.effects:
        StateTransitionService(db).apply_event(ev)
        # apply_event commits, so refresh after
        db.refresh(ev)
    else:
        db.commit()
        db.refresh(ev)
    return ev


@router.get("", response_model=list[EventOut])
def list_events(project_id: str, request: Request, type: str | None = None, db: Session = Depends(get_db)):
    require_project_access(project_id, request, db)
    q = db.query(Event).filter(Event.project_id == project_id).order_by(Event.created_at)
    if type:
        q = q.filter(Event.type == type)
    return q.all()


@router.get("/{event_id}", response_model=EventOut)
def get_event(event_id: str, request: Request, db: Session = Depends(get_db)):
    ev = db.get(Event, event_id)
    if not ev:
        raise HTTPException(status_code=404, detail="Event not found")
    require_project_access(ev.project_id, request, db)
    return ev
