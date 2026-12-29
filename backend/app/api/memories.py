from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.schemas.memory import MemoryCreate, MemoryOut, RetrievalQuery
from app.core.retrieval.service import RetrievalService
from app.core.auth.deps import require_project_access

router = APIRouter(prefix="/memories", tags=["memories"])


@router.post("", response_model=MemoryOut, status_code=201)
def create_memory(payload: MemoryCreate, request: Request, db: Session = Depends(get_db)):
    require_project_access(payload.project_id, request, db)
    svc = RetrievalService(db)
    chunk = svc.add_chunk(
        project_id=payload.project_id,
        content=payload.content,
        type=payload.type,
        document_id=payload.document_id,
        chapter_id=payload.chapter_id,
        scene_id=payload.scene_id,
        embedding=payload.embedding,
        entities=payload.entities,
        topics=payload.topics,
        chunk_metadata=payload.chunk_metadata,
    )
    return chunk


@router.post("/search")
def search_memories(payload: RetrievalQuery, request: Request, db: Session = Depends(get_db)):
    require_project_access(payload.project_id, request, db)
    svc = RetrievalService(db)
    results = svc.search(
        project_id=payload.project_id,
        query=payload.query,
        query_embedding=payload.query_embedding,
        top_k=payload.top_k,
        filters=payload.filters,
    )
    return [
        {"chunk": MemoryOut.model_validate(chunk), "score": score}
        for chunk, score in results
    ]
