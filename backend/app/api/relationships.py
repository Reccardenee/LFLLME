import logging
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.relationship import Relationship
from app.models.entity import Entity
from app.schemas.relationship import RelationshipCreate, RelationshipOut
from app.core.auth.deps import require_project_access

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/relationships", tags=["relationships"])


@router.post("", response_model=RelationshipOut, status_code=201)
def create_relationship(payload: RelationshipCreate, request: Request, db: Session = Depends(get_db)):
    require_project_access(payload.project_id, request, db)
    # Validate entities exist and belong to same project
    src = db.get(Entity, payload.source_entity_id)
    tgt = db.get(Entity, payload.target_entity_id)
    if not src or not tgt:
        raise HTTPException(status_code=404, detail="Source or target entity not found")
    if src.project_id != payload.project_id or tgt.project_id != payload.project_id:
        raise HTTPException(status_code=422, detail="Entities must belong to the same project")

    rel = Relationship(**payload.model_dump())
    db.add(rel)
    db.flush()
    # Phase C: dual-write — relationship creation is an Event
    try:
        from app.models.event import Event, EventType

        ev = Event(
            project_id=rel.project_id,
            type=EventType.RELATIONSHIP_CHANGED,
            effects={rel.relation: {"after": rel.target_entity_id}},
            participants=[rel.source_entity_id, rel.target_entity_id],
            event_metadata={"relationship_id": rel.id, "relation": rel.relation, "valid_from": rel.valid_from, "valid_to": rel.valid_to},
        )
        db.add(ev)
    except Exception as e:
        logger.warning("Failed to create RELATIONSHIP_CHANGED event for rel %s: %s", rel.id, e, exc_info=True)
    db.commit()
    db.refresh(rel)
    return rel


@router.get("", response_model=list[RelationshipOut])
def list_relationships(
    project_id: str,
    request: Request,
    source_entity_id: str | None = None,
    target_entity_id: str | None = None,
    relation: str | None = None,
    at: str | None = Query(None, description="Temporal query: chapter_5, chapter_13, etc. Filters by valid_from/valid_to"),
    db: Session = Depends(get_db),
):
    require_project_access(project_id, request, db)
    q = db.query(Relationship).filter(Relationship.project_id == project_id)
    if source_entity_id:
        q = q.filter(Relationship.source_entity_id == source_entity_id)
    if target_entity_id:
        q = q.filter(Relationship.target_entity_id == target_entity_id)
    if relation:
        q = q.filter(Relationship.relation == relation)

    rels = q.all()

    # Temporal filtering in Python (for sqlite compat) LFLLME.txt:402
    if at:
        def is_valid_at(rel: Relationship, at_val: str) -> bool:
            # Simple chapter number comparison: chapter_12 < chapter_13
            def parse(ch: str | None) -> int | None:
                if not ch:
                    return None
                try:
                    # Handle "chapter_12" or "ch12" etc.
                    num = int("".join(filter(str.isdigit, ch)))
                    return num
                except:
                    return None
            at_n = parse(at_val)
            from_n = parse(rel.valid_from)
            to_n = parse(rel.valid_to)
            if at_n is None:
                return True
            if from_n is not None and at_n < from_n:
                return False
            if to_n is not None and at_n > to_n:
                return False
            return True

        rels = [r for r in rels if is_valid_at(r, at)]

    return rels


def _parse_chapter(ch: str | None) -> int | None:
    if not ch:
        return None
    try:
        return int("".join(filter(str.isdigit, ch)))
    except Exception:
        return None


def _valid_at(valid_from: str | None, valid_to: str | None, at: str | None) -> bool:
    at_n = _parse_chapter(at)
    if at_n is None:
        return True
    from_n = _parse_chapter(valid_from)
    to_n = _parse_chapter(valid_to)
    if from_n is not None and at_n < from_n:
        return False
    if to_n is not None and at_n > to_n:
        return False
    return True


@router.get("/graph", response_model=dict)
def graph_query(
    project_id: str,
    request: Request,
    entity_id: str | None = None,
    depth: int = 1,
    at: str | None = None,
    db: Session = Depends(get_db),
):
    require_project_access(project_id, request, db)
    """
    Graph query: ego BFS from entity_id up to depth, or project-wide when
    entity_id is omitted (empty projects return {nodes: [], edges: []}).
    Returns nodes and edges visible at `at` temporal point.
    """
    # Project-wide fallback (no center): all entities + relationships, temporal-filtered.
    if not entity_id:
        entities = db.query(Entity).filter(Entity.project_id == project_id).all()
        rels = db.query(Relationship).filter(Relationship.project_id == project_id).all()
        if at:
            rels = [r for r in rels if _valid_at(r.valid_from, r.valid_to, at)]
        return {
            "project_id": project_id,
            "center": None,
            "depth": depth,
            "at": at,
            "nodes": [{"id": n.id, "name": n.name, "type": n.type} for n in entities],
            "edges": [{"id": e.id, "source": e.source_entity_id, "target": e.target_entity_id, "relation": e.relation, "valid_from": e.valid_from, "valid_to": e.valid_to} for e in rels],
        }
    # Validate entity
    ent = db.get(Entity, entity_id)
    if not ent:
        raise HTTPException(status_code=404, detail="Entity not found")

    # BFS
    visited = set([entity_id])
    frontier = [entity_id]
    edges: list[Relationship] = []
    nodes = {ent.id: ent}

    for _ in range(depth):
        next_frontier = []
        q = db.query(Relationship).filter(Relationship.project_id == project_id)
        # Get edges where source or target in frontier
        rels = q.filter((Relationship.source_entity_id.in_(frontier)) | (Relationship.target_entity_id.in_(frontier))).all()
        # Temporal filter
        if at:
            def parse(ch: str | None) -> int | None:
                if not ch:
                    return None
                try:
                    return int("".join(filter(str.isdigit, ch)))
                except:
                    return None
            at_n = parse(at)
            filtered = []
            for r in rels:
                from_n = parse(r.valid_from)
                to_n = parse(r.valid_to)
                if from_n is not None and at_n is not None and at_n < from_n:
                    continue
                if to_n is not None and at_n is not None and at_n > to_n:
                    continue
                filtered.append(r)
            rels = filtered

        for r in rels:
            edges.append(r)
            for nid in [r.source_entity_id, r.target_entity_id]:
                if nid not in visited:
                    visited.add(nid)
                    next_frontier.append(nid)

        if next_frontier:
            new_nodes = db.query(Entity).filter(Entity.id.in_(next_frontier)).all()
            for node in new_nodes:
                nodes[node.id] = node

        frontier = next_frontier
        if not frontier:
            break

    # Deduplicate edges by id
    seen = set()
    uniq_edges = []
    for e in edges:
        if e.id not in seen:
            seen.add(e.id)
            uniq_edges.append(e)

    return {
        "project_id": project_id,
        "center": entity_id,
        "depth": depth,
        "at": at,
        "nodes": [{"id": n.id, "name": n.name, "type": n.type} for n in nodes.values()],
        "edges": [{"id": e.id, "source": e.source_entity_id, "target": e.target_entity_id, "relation": e.relation, "valid_from": e.valid_from, "valid_to": e.valid_to} for e in uniq_edges],
    }


@router.delete("/{rel_id}", status_code=204)
def delete_relationship(rel_id: str, request: Request, db: Session = Depends(get_db)):
    rel = db.get(Relationship, rel_id)
    if not rel:
        raise HTTPException(status_code=404, detail="Relationship not found")
    require_project_access(rel.project_id, request, db)
    pid = rel.project_id
    rid = rel.id
    relation = rel.relation
    db.delete(rel)
    db.flush()
    try:
        from app.models.event import Event

        ev = Event(
            project_id=pid,
            type="relationship_deleted",
            effects={relation: None},
            participants=[],
            event_metadata={"relationship_id": rid},
        )
        db.add(ev)
    except Exception as e:
        logger.warning("Failed to create relationship_deleted event for rel %s: %s", rid, e, exc_info=True)
    db.commit()
    return None
