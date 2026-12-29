from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.style import StyleProfile
from app.schemas.style import StyleCreate, StyleUpdate, StyleOut
from app.core.auth.deps import require_project_access

router = APIRouter(prefix="/styles", tags=["styles"])


@router.post("", response_model=StyleOut, status_code=201)
def create_style(payload: StyleCreate, request: Request, db: Session = Depends(get_db)):
    require_project_access(payload.project_id, request, db)
    existing = db.get(StyleProfile, payload.project_id)
    if existing:
        raise HTTPException(status_code=409, detail="Style profile already exists for project; use PUT")
    style = StyleProfile(project_id=payload.project_id, profile=payload.profile, examples=payload.examples, metrics=payload.metrics)
    db.add(style)
    db.commit()
    db.refresh(style)
    return style


@router.get("/{project_id}", response_model=StyleOut)
def get_style(project_id: str, request: Request, db: Session = Depends(get_db)):
    require_project_access(project_id, request, db)
    style = db.get(StyleProfile, project_id)
    if not style:
        raise HTTPException(status_code=404, detail="Style profile not found")
    return style


@router.put("/{project_id}", response_model=StyleOut)
def update_style(project_id: str, payload: StyleUpdate, request: Request, db: Session = Depends(get_db)):
    require_project_access(project_id, request, db)
    style = db.get(StyleProfile, project_id)
    if not style:
        raise HTTPException(status_code=404, detail="Style profile not found")
    if payload.profile is not None:
        style.profile = payload.profile
    if payload.examples is not None:
        style.examples = payload.examples
    if payload.metrics is not None:
        style.metrics = payload.metrics
    db.commit()
    db.refresh(style)
    return style


@router.delete("/{project_id}", status_code=204)
def delete_style(project_id: str, request: Request, db: Session = Depends(get_db)):
    require_project_access(project_id, request, db)
    style = db.get(StyleProfile, project_id)
    if not style:
        raise HTTPException(status_code=404, detail="Style profile not found")
    db.delete(style)
    db.commit()
    return None


@router.post("/{project_id}/analyze", response_model=dict)
def analyze_style(project_id: str, payload: dict, request: Request, db: Session = Depends(get_db)):
    require_project_access(project_id, request, db)
    """
    Analyze draft against canonical style profile — returns drift metrics.
    Body: {draft: str}
    Uses deterministic StyleValidator metrics.
    """
    style = db.get(StyleProfile, project_id)
    if not style:
        raise HTTPException(status_code=404, detail="Style profile not found")
    draft = payload.get("draft", "")
    # Simple metrics reuse from validator
    sentences = [s.strip() for s in draft.split(".") if s.strip()]
    avg_len = sum(len(s.split()) for s in sentences) / len(sentences) if sentences else 0
    canonical_len = style.profile.get("avg_sentence_length", 14.0)
    drift = abs(avg_len - canonical_len) > canonical_len * 0.5 if canonical_len else False
    return {
        "project_id": project_id,
        "avg_sentence_length": avg_len,
        "canonical_len": canonical_len,
        "drift": drift,
        "drift_severity": "low" if drift else "none",
        "metrics": style.metrics,
    }
