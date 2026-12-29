import logging
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.entity import Entity
from app.schemas.entity import EntityCreate, EntityOut
from app.core.auth.deps import require_project_access

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/entities", tags=["entities"])


@router.post("", response_model=EntityOut, status_code=201)
def create_entity(payload: EntityCreate, request: Request, db: Session = Depends(get_db)):
    require_project_access(payload.project_id, request, db)
    ent = Entity(**payload.model_dump())
    db.add(ent)
    db.flush()
    # Phase C: dual-write — entity creation is an Event
    try:
        from app.models.event import Event, EventType

        ev = Event(
            project_id=ent.project_id,
            type=EventType.ENTITY_CREATED,
            effects={"entity_id": ent.id, "name": ent.name},
            participants=[ent.id],
            event_metadata={"entity_type": ent.type},
        )
        db.add(ev)
    except Exception as e:
        logger.warning("Failed to create ENTITY_CREATED event for entity %s: %s", ent.id, e, exc_info=True)
    db.commit()
    db.refresh(ent)
    return ent


@router.get("", response_model=list[EntityOut])
def list_entities(project_id: str, request: Request, db: Session = Depends(get_db)):
    require_project_access(project_id, request, db)
    return db.query(Entity).filter(Entity.project_id == project_id).all()


@router.get("/{entity_id}", response_model=EntityOut)
def get_entity(entity_id: str, request: Request, db: Session = Depends(get_db)):
    ent = db.get(Entity, entity_id)
    if not ent:
        raise HTTPException(status_code=404, detail="Entity not found")
    require_project_access(ent.project_id, request, db)
    return ent
