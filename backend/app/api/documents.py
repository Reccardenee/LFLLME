import logging
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.document import Document
from app.schemas.document import DocumentCreate, DocumentOut
from pydantic import BaseModel
from app.config import settings
from app.core.document_edits import advance_document_head

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])

STALE_DOCUMENT = {
    "code": "STALE_DOCUMENT",
    "message": "A newer scene revision exists. Review the current revision before saving.",
}


@router.post("", response_model=DocumentOut, status_code=201)
def create_document(payload: DocumentCreate, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import require_project_access, get_current_user_optional, require_workspace_membership
    proj = require_project_access(payload.project_id, request, db)
    user = get_current_user_optional(request, db)
    if proj.workspace_id and user:
        require_workspace_membership(proj.workspace_id, user, db, min_role="editor")
    elif proj.workspace_id and settings.env == "production":
        raise HTTPException(status_code=401, detail="Not authenticated")
    doc = Document(**payload.model_dump())
    db.add(doc)
    db.flush()
    # Every document mutation is event-backed; failures must abort the transaction.
    from app.models.event import Event, EventType

    ev = Event(
        project_id=doc.project_id,
        type=EventType.DOCUMENT_CREATED,
        effects={"document_id": doc.id, "title": doc.title, "type": doc.type},
        participants=[],
        source_document_id=doc.id,
        event_metadata={"document_type": doc.type, "parent_id": doc.parent_id},
    )
    db.add(ev)
    db.commit()
    db.refresh(doc)
    return doc


@router.get("", response_model=list[DocumentOut])
def list_documents(project_id: str, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import require_project_access
    require_project_access(project_id, request, db)
    return db.query(Document).filter(Document.project_id == project_id).order_by(Document.position).all()


class DocumentUpdate(BaseModel):
    content: str | None = None
    title: str | None = None
    position: int | None = None
    expected_head_revision_id: str | None = None


@router.patch("/{document_id}", response_model=DocumentOut)
def update_document(document_id: str, payload: DocumentUpdate, request: Request, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    try:
        from app.models.project import Project
        from app.core.auth.deps import get_current_user_optional, require_workspace_membership
        proj = db.get(Project, doc.project_id)
        if proj and proj.workspace_id:
            user = get_current_user_optional(request, db)
            if not user:
                if settings.env == "production":
                    raise HTTPException(status_code=401, detail="Not authenticated")
            else:
                require_workspace_membership(proj.workspace_id, user, db, min_role="editor")
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Document auth check failed for %s: %s", document_id, exc, exc_info=True)

    if "expected_head_revision_id" in payload.model_fields_set and payload.expected_head_revision_id != doc.head_revision_id:
        raise HTTPException(status_code=409, detail=STALE_DOCUMENT)

    if payload.content is not None and payload.content != doc.content:
        from app.models.document_revision import DocumentRevision, content_hash
        from app.models.event import Event
        rev = DocumentRevision(document_id=doc.id, project_id=doc.project_id, parent_revision_id=doc.head_revision_id,
                               content=payload.content or "", content_hash=content_hash(payload.content or ""), author="user",
                               revision_metadata={"source": "editor"})
        if not advance_document_head(db, doc, rev):
            db.rollback()
            raise HTTPException(status_code=409, detail=STALE_DOCUMENT)
        db.add(Event(project_id=doc.project_id, type="document.edited", aggregate_type="document", aggregate_id=doc.id,
                     payload={"revision_id": rev.id, "content_hash": rev.content_hash},
                     effects={"document_content": {"after": (payload.content or "")[:200]}}, participants=[],
                     source_document_id=doc.id, event_metadata={"source": "editor", "revision_id": rev.id}))
    if payload.title is not None:
        doc.title = payload.title
    if payload.position is not None:
        doc.position = payload.position
    db.commit()
    db.refresh(doc)
    return doc


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, request: Request, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    from app.core.auth.deps import require_project_access
    require_project_access(doc.project_id, request, db)
    return doc


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: str, request: Request, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    # Auth: require workspace editor if project has workspace
    try:
        from app.models.project import Project
        from app.core.auth.deps import get_current_user_optional, require_workspace_membership

        proj = db.get(Project, doc.project_id)
        if proj and proj.workspace_id:
            user = get_current_user_optional(request, db)
            if not user:
                if settings.env == "production":
                    raise HTTPException(status_code=401, detail="Not authenticated")
            else:
                require_workspace_membership(proj.workspace_id, user, db, min_role="editor")
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("Document delete auth check failed for %s: %s", document_id, e, exc_info=True)
    # Cascade delete: children via ORM delete-orphan + DB CASCADE for revisions/links/memories
    # Count children for logging
    children = db.query(Document).filter(Document.parent_id == document_id).count()
    db.delete(doc)
    # Emit event for audit. It is part of the same transaction.
    from app.models.event import Event

    ev = Event(
        project_id=doc.project_id,
        type="document.deleted",
        aggregate_type="document",
        aggregate_id=doc.id,
        payload={"title": doc.title, "type": doc.type},
        effects={"document_id": None},
        participants=[],
        source_document_id=doc.id,
        event_metadata={"deleted_type": doc.type, "children_count": children},
    )
    db.add(ev)
    db.commit()
    return None


@router.get("/{document_id}/revisions")
def list_document_revisions(document_id: str, request: Request, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    from app.core.auth.deps import require_project_access
    require_project_access(doc.project_id, request, db)
    from app.models.document_revision import DocumentRevision
    revs = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.document_id == document_id)
        .order_by(DocumentRevision.created_at.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "document_id": r.document_id,
            "project_id": r.project_id,
            "parent_revision_id": r.parent_revision_id,
            "content": r.content,
            "content_hash": r.content_hash,
            "author": r.author,
            "generation_run_id": r.generation_run_id,
            "revision_metadata": r.revision_metadata,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "is_head": r.id == doc.head_revision_id,
        }
        for r in revs
    ]


@router.post("/{document_id}/revisions/{revision_id}/revert", response_model=DocumentOut)
def revert_document_revision(document_id: str, revision_id: str, request: Request, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    from app.core.auth.deps import require_project_access
    require_project_access(doc.project_id, request, db)
    from app.models.document_revision import DocumentRevision, content_hash
    from app.models.event import Event
    target_rev = db.get(DocumentRevision, revision_id)
    if not target_rev or target_rev.document_id != document_id:
        raise HTTPException(status_code=404, detail="Revision not found for this document")

    # Create new revision pointing to restored content
    new_rev = DocumentRevision(
        document_id=doc.id,
        project_id=doc.project_id,
        parent_revision_id=doc.head_revision_id,
        content=target_rev.content,
        content_hash=content_hash(target_rev.content or ""),
        author="user",
        revision_metadata={"source": "revert", "reverted_from_revision_id": revision_id},
    )
    if not advance_document_head(db, doc, new_rev):
        db.rollback()
        raise HTTPException(status_code=409, detail=STALE_DOCUMENT)

    db.add(
        Event(
            project_id=doc.project_id,
            type="document.reverted",
            aggregate_type="document",
            aggregate_id=doc.id,
            payload={"revision_id": new_rev.id, "reverted_from": revision_id},
            effects={"document_content": {"after": (target_rev.content or "")[:200]}},
            participants=[],
            source_document_id=doc.id,
            event_metadata={"source": "revert", "reverted_revision_id": revision_id},
        )
    )
    db.commit()
    db.refresh(doc)
    return doc

