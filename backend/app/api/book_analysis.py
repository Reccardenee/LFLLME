from __future__ import annotations

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, BackgroundTasks
from sqlalchemy.orm import Session

from app.db.deps import get_db
from app.models.book_analysis import BookAnalysis
from app.models.document import Document
from app.models.entity import Entity
from app.models.fact import Fact
from app.models.relationship import Relationship
from app.models.event import Event, EventType
from app.models.style import StyleProfile
from app.schemas.book_analysis import BookAnalysisCreate, BookAnalysisOut, BookAnalysisApprove
from app.api.generate import _make_gateway
from app.core.book_analysis import analyze_document

router = APIRouter(prefix="/projects", tags=["book-analysis"])


async def _run_book_analysis(analysis_id: str, project_id: str, max_chunks: int = 24):
    from app.db.session import get_engine, get_session_factory
    engine = get_engine()
    SessionLocal = get_session_factory(engine)
    db = SessionLocal()
    try:
        analysis = db.get(BookAnalysis, analysis_id)
        document = db.get(Document, analysis.document_id) if analysis else None
        if not analysis or not document:
            return
        result = await analyze_document(db=db, gateway=_make_gateway(), analysis=analysis, document=document, max_chunks=max_chunks)
        analysis.summary = result.summary
        analysis.proposals = result.proposals
        analysis.model = result.model
        analysis.provider = result.provider
        analysis.status = "ready_for_review"
        analysis.completed_at = datetime.now(timezone.utc)
        db.commit()
    except Exception as exc:
        analysis = db.get(BookAnalysis, analysis_id)
        if analysis:
            analysis.status = "failed"
            raw = str(exc)
            # Translate provider noise into actionable guidance.
            if "429" in raw or "Too Many Requests" in raw:
                analysis.error = (
                    "Rate limited by the LLM provider (429) after patient retries. "
                    "Wait a minute, then press Retry — or analyze one chapter at a time."
                )
            elif "too large for one analysis" in raw:
                analysis.error = raw
            else:
                analysis.error = raw
            analysis.completed_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()


@router.post("/{project_id}/book-analysis", response_model=BookAnalysisOut, status_code=202)
async def create_book_analysis(project_id: str, payload: BookAnalysisCreate, request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    from app.core.auth.deps import require_project_access
    require_project_access(project_id, request, db)
    doc = db.get(Document, payload.document_id)
    if not doc or doc.project_id != project_id:
        raise HTTPException(status_code=404, detail="Source document not found in project")
    analysis = BookAnalysis(project_id=project_id, document_id=doc.id, source_title=doc.title, status="queued")
    db.add(analysis)
    db.commit()
    db.refresh(analysis)
    background_tasks.add_task(_run_book_analysis, analysis.id, project_id, payload.max_chunks)
    return analysis


@router.get("/{project_id}/book-analysis", response_model=list[BookAnalysisOut])
def list_book_analyses(project_id: str, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import require_project_access
    require_project_access(project_id, request, db)
    return db.query(BookAnalysis).filter(BookAnalysis.project_id == project_id).order_by(BookAnalysis.created_at.desc()).all()


@router.get("/{project_id}/book-analysis/{analysis_id}", response_model=BookAnalysisOut)
def get_book_analysis(project_id: str, analysis_id: str, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import require_project_access
    require_project_access(project_id, request, db)
    analysis = db.get(BookAnalysis, analysis_id)
    if not analysis or analysis.project_id != project_id:
        raise HTTPException(status_code=404, detail="Book analysis not found")
    return analysis


@router.post("/{project_id}/book-analysis/{analysis_id}/approve")
def approve_book_analysis(project_id: str, analysis_id: str, payload: BookAnalysisApprove, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import require_project_access, get_current_user_optional, require_workspace_membership
    proj = require_project_access(project_id, request, db)
    user = get_current_user_optional(request, db)
    if proj.workspace_id:
        if not user:
            raise HTTPException(status_code=401, detail="Not authenticated")
        require_workspace_membership(proj.workspace_id, user, db, min_role="editor")
    analysis = db.get(BookAnalysis, analysis_id)
    if not analysis or analysis.project_id != project_id:
        raise HTTPException(status_code=404, detail="Book analysis not found")
    if analysis.status != "ready_for_review":
        raise HTTPException(status_code=409, detail=f"Analysis is {analysis.status}, not ready_for_review")

    p = analysis.proposals or {}
    created = {"entities": 0, "facts": 0, "relationships": 0, "events": 0, "style": 0}
    entity_by_name = {e.name.casefold(): e for e in db.query(Entity).filter(Entity.project_id == project_id).all()}
    source_document_id = analysis.document_id

    def pick(items, indexes, section: str):
        if any(not isinstance(i, int) or i < 0 or i >= len(items) for i in indexes):
            raise HTTPException(status_code=422, detail=f"{section}_indexes contains an invalid index")
        return [items[i] for i in indexes]

    errors: list[str] = []
    try:
        for item in pick(p.get("entities", []), payload.entity_indexes, "entity"):
            name = str(item.get("name", "")).strip()
            if not name or name.casefold() in entity_by_name:
                continue
            e = Entity(project_id=project_id, type=item.get("type", "concept"), name=name,
                       profile={"description": item.get("description", ""), "source_analysis_id": analysis.id})
            db.add(e); db.flush(); entity_by_name[name.casefold()] = e; created["entities"] += 1
            # NOTE: effects kept empty on purpose — StateTransitionService.apply_event
            # projects effects into canonical Facts, but approved book-analysis rows are
            # human-reviewed drafts (Entity/Relationship rows + proposed Facts), not
            # auto-canonical state. The Event preserves the typed envelope + provenance
            # so replay/audit still see the approval without fabricating canonical Facts.
            db.add(Event(project_id=project_id, type=EventType.ENTITY_CREATED, aggregate_type="entity", aggregate_id=e.id,
                         payload={"after": {"name": name, "type": e.type, "profile": e.profile},
                                  "reason": "book_analysis approve", "evidence": item.get("evidence")}, effects={},
                         participants=[], source_document_id=source_document_id, event_metadata={"analysis_id": analysis.id,
                         "evidence": item.get("evidence"), "confidence": item.get("confidence"),
                         "authoritative_before": None}))

        for item in pick(p.get("facts", []), payload.fact_indexes, "fact"):
            ename = str(item.get("entity_name", "")).strip().casefold()
            entity = entity_by_name.get(ename)
            if not entity:
                continue
            key = str(item.get("key", "")).strip() or None
            value = item.get("value")
            if not key:
                continue
            existing = db.query(Fact).filter(Fact.project_id == project_id, Fact.entity_id == entity.id, Fact.key == key).first()
            if existing:
                if existing.is_locked:
                    errors.append(f"Locked fact {key} cannot be changed")
                    continue
                continue
            f = Fact(project_id=project_id, entity_id=entity.id, type=item.get("type", "fact"), key=key, value=value,
                     status="proposed", confidence=float(item.get("confidence", 0.5)), source="book_analysis",
                     provenance={"analysis_id": analysis.id, "document_id": source_document_id, "evidence": item.get("evidence")})
            db.add(f); db.flush(); created["facts"] += 1
            db.add(Event(project_id=project_id, type=EventType.FACT_CREATED, aggregate_type="fact", aggregate_id=f.id,
                         payload={"after": {"key": key, "value": value, "status": "proposed"},
                                  "reason": "book_analysis approve", "evidence": item.get("evidence")}, effects={}, participants=[],
                         source_document_id=source_document_id, event_metadata={"analysis_id": analysis.id,
                         "evidence": item.get("evidence"), "confidence": item.get("confidence"),
                         "authoritative_before": None}))

        for item in pick(p.get("relationships", []), payload.relationship_indexes, "relationship"):
            src = entity_by_name.get(str(item.get("source_name", "")).strip().casefold())
            dst = entity_by_name.get(str(item.get("target_name", "")).strip().casefold())
            if not src or not dst:
                continue
            rel = Relationship(project_id=project_id, source_entity_id=src.id, target_entity_id=dst.id,
                               relation=str(item.get("relation", "related_to")), strength=float(item.get("strength", 0.5)),
                               valid_from=item.get("valid_from") or None, valid_to=item.get("valid_to") or None,
                               rel_metadata={"analysis_id": analysis.id, "evidence": item.get("evidence"), "confidence": item.get("confidence")})
            db.add(rel); db.flush(); created["relationships"] += 1
            db.add(Event(project_id=project_id, type=EventType.RELATIONSHIP_CHANGED, aggregate_type="relationship", aggregate_id=rel.id,
                         payload={"after": {"relation": rel.relation, "strength": rel.strength, "valid_from": rel.valid_from, "valid_to": rel.valid_to},
                                  "reason": "book_analysis approve", "evidence": item.get("evidence")}, effects={},
                         participants=[src.id, dst.id], source_document_id=source_document_id,
                         event_metadata={"analysis_id": analysis.id, "evidence": item.get("evidence"), "confidence": item.get("confidence"),
                         "authoritative_before": None}))

        for item in pick(p.get("events", []), payload.event_indexes, "event"):
            db.add(Event(project_id=project_id, type=EventType.SCENE_CREATED, aggregate_type="scene", aggregate_id=project_id,
                         timestamp=item.get("timestamp") or None, payload={"after": {"label": item.get("label"), "description": item.get("description")},
                         "reason": "book_analysis approve", "evidence": item.get("evidence")},
                         effects={}, participants=[entity_by_name[n.casefold()].id for n in item.get("participants", []) if n.casefold() in entity_by_name],
                         source_document_id=source_document_id, event_metadata={"analysis_id": analysis.id,
                         "evidence": item.get("evidence"), "confidence": item.get("confidence"),
                         "authoritative_before": None}))
            created["events"] += 1

        if errors:
            db.rollback()
            raise HTTPException(status_code=422, detail={"errors": errors, "analysis_id": analysis.id})

        if payload.approve_style and p.get("style"):
            style = db.query(StyleProfile).filter(StyleProfile.project_id == project_id).first()
            data = p["style"]
            profile = {**(style.profile if style else {}), **data}
            if style:
                style.profile = profile
                style.metrics = {**(style.metrics or {}), "source": "book_analysis", "analysis_id": analysis.id}
            else:
                db.add(StyleProfile(project_id=project_id, profile=profile, examples=[], metrics={"source": "book_analysis", "analysis_id": analysis.id}))
            created["style"] = 1
            db.add(Event(project_id=project_id, type=EventType.GENERATED_PROPOSAL_ACCEPTED, aggregate_type="style", aggregate_id=project_id,
                         payload={"after": profile, "reason": "book_analysis approve style"}, effects={}, participants=[],
                         source_document_id=source_document_id, event_metadata={"analysis_id": analysis.id}))

        # Store the analyzed knowledge boundaries in project settings; they are proposals, not canon.
        if payload.approve_knowledge_boundaries and p.get("knowledge_boundaries"):
            proj.settings = {**(proj.settings or {}), "knowledge_boundaries": p["knowledge_boundaries"], "knowledge_boundaries_source": analysis.id}
            db.add(Event(project_id=project_id, type=EventType.GENERATED_PROPOSAL_ACCEPTED, aggregate_type="project", aggregate_id=project_id,
                         payload={"after": {"knowledge_boundaries": p["knowledge_boundaries"]}, "reason": "book_analysis approve knowledge boundaries"},
                         effects={}, participants=[], source_document_id=source_document_id,
                         event_metadata={"analysis_id": analysis.id}))

        analysis.status = "approved"
        db.commit()
    except HTTPException:
        try:
            db.rollback()
        except Exception:
            pass
        raise
    except Exception:
        db.rollback()
        raise
    return {"analysis_id": analysis.id, "status": analysis.status, "created": created}
