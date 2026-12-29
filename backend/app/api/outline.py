from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from app.db.deps import get_db
from app.models.project import Project
from app.models.document import Document
from app.core.agents.long_horizon import LongHorizonPlanner
from app.api.generate import _make_gateway

router = APIRouter(prefix="/projects", tags=["outline"])


class OutlineRequest(BaseModel):
    target_chapters: int
    premise: Optional[str] = None
    open_threads: list[str] = []
    constraints: list[str] = []
    persist: bool = False  # if true, create Document entries


@router.post("/{project_id}/outline")
async def generate_outline(project_id: str, payload: OutlineRequest, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import require_project_access
    proj = require_project_access(project_id, request, db)

    # Count existing chapters
    existing = db.query(Document).filter(Document.project_id == project_id, Document.type == "chapter").count()

    planner = LongHorizonPlanner(gateway=_make_gateway())
    # Always use the configured planner path. In explicit mock mode it returns
    # deterministic fixtures; real mode must come from the LLM.
    plans = await planner.plan_outline_llm(
        proj.name,
        existing,
        payload.target_chapters,
        payload.premise or "",
        payload.open_threads,
        payload.constraints,
    )

    created_ids: list[str] = []
    if payload.persist:
        for plan in plans:
            # Create chapter doc
            ch = Document(project_id=project_id, type="chapter", position=plan.index, title=plan.title, content=plan.goal, doc_metadata={"open_threads": plan.open_threads, "constraints": plan.constraints})
            db.add(ch)
            db.flush()
            created_ids.append(ch.id)
            # Create scenes
            for sc in plan.scenes:
                scene = Document(project_id=project_id, parent_id=ch.id, type="scene", position=sc["index"], title=f"Scene {sc['index']}", content=sc["goal"], doc_metadata=sc)
                db.add(scene)
                db.flush()
                created_ids.append(scene.id)
        db.commit()

    return {
        "project_id": project_id,
        "existing_chapters": existing,
        "target_chapters": payload.target_chapters,
        "generated": len(plans),
        "plans": [
            {
                "index": p.index,
                "title": p.title,
                "goal": p.goal,
                "scenes": p.scenes,
                "open_threads": p.open_threads,
                "required_facts": p.required_facts,
            }
            for p in plans
        ],
        "persisted": payload.persist,
        "created_ids": created_ids if payload.persist else [],
    }


@router.get("/{project_id}/outline")
def get_outline(project_id: str, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import require_project_access
    require_project_access(project_id, request, db)
    chapters = db.query(Document).filter(Document.project_id == project_id, Document.type == "chapter").order_by(Document.position).all()
    result = []
    for ch in chapters:
        scenes = db.query(Document).filter(Document.parent_id == ch.id).order_by(Document.position).all()
        result.append({
            "chapter": {"id": ch.id, "title": ch.title, "position": ch.position},
            "scenes": [{"id": s.id, "title": s.title, "position": s.position} for s in scenes],
        })
    return {"project_id": project_id, "chapters": result, "total_chapters": len(chapters)}
