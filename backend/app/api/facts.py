import logging
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.fact import Fact
from app.schemas.fact import FactCreate, FactUpdate, FactOut
from app.core.auth.deps import require_project_access

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/facts", tags=["facts"])


@router.post("", response_model=FactOut, status_code=201)
def create_fact(payload: FactCreate, request: Request, db: Session = Depends(get_db)):
    require_project_access(payload.project_id, request, db)
    # Validate type
    if payload.type not in {"fact", "state", "belief", "unknown", "event", "rule", "constraint", "inference"}:
        raise HTTPException(status_code=422, detail=f"Invalid fact type: {payload.type}")
    fact = Fact(**payload.model_dump())
    db.add(fact)
    db.flush()
    # Audit: every fact creation is an event (Phase 1 — event store authoritative)
    try:
        from app.models.event import Event, EventType

        effects = {}
        if fact.key:
            effects[fact.key] = fact.value
        # Include status provenance for audit
        ev = Event(
            project_id=fact.project_id,
            type=EventType.FACT_CREATED,
            effects=effects,
            participants=[fact.entity_id] if fact.entity_id else [],
            event_metadata={"fact_id": fact.id, "fact_type": fact.type, "key": fact.key},
        )
        db.add(ev)
    except Exception as e:
        logger.warning("Failed to create FACT_CREATED event for fact %s: %s", fact.id, e, exc_info=True)
    db.commit()
    db.refresh(fact)
    return fact


@router.get("", response_model=list[FactOut])
def list_facts(project_id: str, request: Request, status: str | None = None, db: Session = Depends(get_db)):
    require_project_access(project_id, request, db)
    q = db.query(Fact).filter(Fact.project_id == project_id)
    if status:
        q = q.filter(Fact.status == status)
    return q.all()


@router.get("/{fact_id}", response_model=FactOut)
def get_fact(fact_id: str, request: Request, db: Session = Depends(get_db)):
    fact = db.get(Fact, fact_id)
    if not fact:
        raise HTTPException(status_code=404, detail="Fact not found")
    require_project_access(fact.project_id, request, db)
    return fact


@router.patch("/{fact_id}", response_model=FactOut)
def update_fact(fact_id: str, payload: FactUpdate, request: Request, db: Session = Depends(get_db)):
    fact = db.get(Fact, fact_id)
    if not fact:
        raise HTTPException(status_code=404, detail="Fact not found")
    require_project_access(fact.project_id, request, db)
    # Canon locking check LFLLME.txt:921
    if fact.is_locked and payload.value is not None and payload.value != fact.value:
        raise HTTPException(status_code=409, detail="CANON CONSTRAINT VIOLATION: fact is locked")
    update_data = payload.model_dump(exclude_unset=True)
    prev_value = fact.value
    prev_status = fact.status
    for k, v in update_data.items():
        setattr(fact, k, v)
    if "value" in update_data or "status" in update_data:
        fact.version += 1
    db.flush()
    # Audit: record as USER_CHANGED_FACT event (Phase 1 — UI edit becomes event)
    try:
        from app.models.event import Event, EventType

        effects = {}
        if "value" in update_data and fact.key:
            effects[fact.key] = {"before": prev_value, "after": update_data["value"]}
        if effects or "status" in update_data or "is_locked" in update_data:
            ev = Event(
                project_id=fact.project_id,
                type=EventType.USER_CHANGED_FACT,
                effects=effects,
                participants=[fact.entity_id] if fact.entity_id else [],
                event_metadata={
                    "fact_id": fact.id,
                    "key": fact.key,
                    "prev_value": prev_value,
                    "prev_status": prev_status,
                    "updated_fields": list(update_data.keys()),
                },
            )
            db.add(ev)
    except Exception as e:
        logger.warning("Failed to create USER_CHANGED_FACT event for fact %s: %s", fact.id, e, exc_info=True)
    db.commit()
    db.refresh(fact)
    return fact


@router.post("/{fact_id}/lock", response_model=FactOut)
def lock_fact(fact_id: str, request: Request, db: Session = Depends(get_db)):
    fact = db.get(Fact, fact_id)
    if not fact:
        raise HTTPException(status_code=404, detail="Fact not found")
    require_project_access(fact.project_id, request, db)
    fact.is_locked = True
    fact.status = "canonical"
    db.flush()
    try:
        from app.models.event import Event, EventType

        ev = Event(
            project_id=fact.project_id,
            type=EventType.USER_LOCKED_FACT,
            effects={fact.key: fact.value} if fact.key else {},
            participants=[fact.entity_id] if fact.entity_id else [],
            event_metadata={"fact_id": fact.id, "key": fact.key},
        )
        db.add(ev)
    except Exception as e:
        logger.warning("Failed to create USER_LOCKED_FACT event for fact %s: %s", fact.id, e, exc_info=True)
    db.commit()
    db.refresh(fact)
    return fact


@router.post("/{fact_id}/unlock", response_model=FactOut)
def unlock_fact(fact_id: str, request: Request, db: Session = Depends(get_db)):
    fact = db.get(Fact, fact_id)
    if not fact:
        raise HTTPException(status_code=404, detail="Fact not found")
    require_project_access(fact.project_id, request, db)
    fact.is_locked = False
    db.flush()
    try:
        from app.models.event import Event, EventType

        ev = Event(
            project_id=fact.project_id,
            type=EventType.FACT_UNLOCKED,
            participants=[fact.entity_id] if fact.entity_id else [],
            event_metadata={"fact_id": fact.id, "key": fact.key},
        )
        db.add(ev)
    except Exception as e:
        logger.warning("Failed to create FACT_UNLOCKED event for fact %s: %s", fact.id, e, exc_info=True)
    db.commit()
    db.refresh(fact)
    return fact
