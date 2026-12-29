from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.document_revision import DocumentRevision


def target_document_id(request: dict) -> str | None:
    context = request.get("context")
    context = context if isinstance(context, dict) else {}
    return context.get("document_id") or context.get("documentId") or request.get("document_id")


def advance_document_head(db: Session, document: Document, revision: DocumentRevision) -> bool:
    """Write a revision only if its parent is still the document head."""
    db.add(revision)
    db.flush()
    changed = db.query(Document).filter(
        Document.id == document.id,
        Document.head_revision_id == revision.parent_revision_id,
    ).update(
        {Document.head_revision_id: revision.id, Document.content: revision.content},
        synchronize_session=False,
    )
    return changed == 1
