from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.link import DocumentLink
from app.models.document import Document
from app.models.project import Project
from app.schemas.link import LinkCreate, LinkOut
from app.core.auth.deps import require_project_access

router = APIRouter(prefix="/links", tags=["links"])


@router.post("", response_model=LinkOut, status_code=201)
def create_link(payload: LinkCreate, request: Request, db: Session = Depends(get_db)):
    # Auth check on source project
    require_project_access(payload.source_project_id, request, db)
    # Validate projects and docs exist
    for pid, did, label in [
        (payload.source_project_id, payload.source_document_id, "source"),
        (payload.target_project_id, payload.target_document_id, "target"),
    ]:
        proj = db.get(Project, pid)
        if not proj:
            raise HTTPException(status_code=404, detail=f"{label} project not found")
        doc = db.get(Document, did)
        if not doc:
            raise HTTPException(status_code=404, detail=f"{label} document not found")
        if doc.project_id != pid:
            raise HTTPException(status_code=422, detail=f"{label} document does not belong to project")

    link = DocumentLink(**payload.model_dump())
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


@router.get("", response_model=list[LinkOut])
def list_links(request: Request, project_id: str | None = None, document_id: str | None = None, db: Session = Depends(get_db)):
    if project_id:
        require_project_access(project_id, request, db)
    q = db.query(DocumentLink)
    if project_id:
        q = q.filter((DocumentLink.source_project_id == project_id) | (DocumentLink.target_project_id == project_id))
    if document_id:
        q = q.filter((DocumentLink.source_document_id == document_id) | (DocumentLink.target_document_id == document_id))
    return q.all()


@router.get("/{link_id}", response_model=LinkOut)
def get_link(link_id: str, request: Request, db: Session = Depends(get_db)):
    link = db.get(DocumentLink, link_id)
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    require_project_access(link.source_project_id, request, db)
    return link


@router.delete("/{link_id}", status_code=204)
def delete_link(link_id: str, request: Request, db: Session = Depends(get_db)):
    link = db.get(DocumentLink, link_id)
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    require_project_access(link.source_project_id, request, db)
    db.delete(link)
    db.commit()
    return None
