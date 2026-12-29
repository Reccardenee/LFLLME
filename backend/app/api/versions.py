from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.db.deps import get_db
from app.models.version import ProjectVersion
from app.models.event import Event
from app.schemas.version import VersionCreate, VersionOut
from app.core.auth.deps import require_project_access
from pydantic import BaseModel

router = APIRouter(prefix="/versions", tags=["versions"])


@router.post("", response_model=VersionOut, status_code=201)
def create_version(payload: VersionCreate, request: Request, db: Session = Depends(get_db)):
    require_project_access(payload.project_id, request, db)
    # Validate parent exists if provided
    if payload.parent_version_id:
        parent = db.get(ProjectVersion, payload.parent_version_id)
        if not parent:
            raise HTTPException(status_code=404, detail="Parent version not found")
        if parent.project_id != payload.project_id:
            raise HTTPException(status_code=422, detail="Parent version belongs to different project")

    # Auto-increment version_number per project+branch
    max_n = db.query(func.max(ProjectVersion.version_number)).filter(
        ProjectVersion.project_id == payload.project_id,
        ProjectVersion.branch == payload.branch,
    ).scalar()
    next_n = (max_n or 0) + 1

    # Auto-set event_cursor if not provided (snapshot+cursor as merge base)
    event_cursor = payload.event_cursor
    if event_cursor is None:
        try:
            event_cursor = db.query(Event).filter(Event.project_id == payload.project_id).count()
        except Exception:
            event_cursor = None
    version = ProjectVersion(
        project_id=payload.project_id,
        branch=payload.branch,
        parent_version_id=payload.parent_version_id,
        snapshot=payload.snapshot,
        event_cursor=event_cursor,
        message=payload.message,
        version_number=next_n,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return version


@router.get("", response_model=list[VersionOut])
def list_versions(project_id: str, request: Request, branch: str | None = None, db: Session = Depends(get_db)):
    require_project_access(project_id, request, db)
    q = db.query(ProjectVersion).filter(ProjectVersion.project_id == project_id)
    if branch:
        q = q.filter(ProjectVersion.branch == branch)
    return q.order_by(ProjectVersion.version_number).all()


@router.get("/{version_id}", response_model=VersionOut)
def get_version(version_id: str, request: Request, db: Session = Depends(get_db)):
    v = db.get(ProjectVersion, version_id)
    if not v:
        raise HTTPException(status_code=404, detail="Version not found")
    require_project_access(v.project_id, request, db)
    return v


@router.get("/branch/{project_id}/{branch}/head", response_model=VersionOut)
def get_branch_head(project_id: str, branch: str, request: Request, db: Session = Depends(get_db)):
    require_project_access(project_id, request, db)
    v = (
        db.query(ProjectVersion)
        .filter(ProjectVersion.project_id == project_id, ProjectVersion.branch == branch)
        .order_by(ProjectVersion.version_number.desc())
        .first()
    )
    if not v:
        raise HTTPException(status_code=404, detail="Branch not found")
    return v


def _get_version_chain(db: Session, version_id: str):
    chain = []
    cur = db.get(ProjectVersion, version_id)
    while cur:
        chain.append(cur)
        if cur.parent_version_id:
            cur = db.get(ProjectVersion, cur.parent_version_id)
        else:
            break
    return chain


def _find_merge_base(db: Session, ours_id: str, theirs_id: str):
    ours_chain = {v.id for v in _get_version_chain(db, ours_id)}
    for v in _get_version_chain(db, theirs_id):
        if v.id in ours_chain:
            return v
    return None


def _snapshot_diff(base: dict, ours: dict, theirs: dict):
    """Event-diff 3-way: compare snapshots + event semantics, return conflicts and auto_merge."""
    # Flatten snapshots to key->value for comparison (supports nested dicts)
    def flatten(d, prefix=""):
        out = {}
        if isinstance(d, dict):
            for k, v in d.items():
                key = f"{prefix}.{k}" if prefix else str(k)
                if isinstance(v, dict) and not any(isinstance(x, (dict, list)) for x in v.values()):
                    # leaf dict, treat as value
                    out[key] = v
                elif isinstance(v, dict):
                    out.update(flatten(v, key))
                else:
                    out[key] = v
        return out
    b = flatten(base or {})
    o = flatten(ours or {})
    t = flatten(theirs or {})
    all_keys = set(b.keys()) | set(o.keys()) | set(t.keys())
    conflicts = []
    auto_merge = {}
    for k in all_keys:
        bv = b.get(k)
        ov = o.get(k)
        tv = t.get(k)
        # If ours and theirs both changed from base but differently -> conflict
        if ov != bv and tv != bv and ov != tv:
            conflicts.append({"field": k, "base": bv, "ours": ov, "theirs": tv})
        elif ov != bv:
            auto_merge[k] = ov
        elif tv != bv:
            auto_merge[k] = tv
        else:
            if ov is not None:
                auto_merge[k] = ov
            elif tv is not None:
                auto_merge[k] = tv
            elif bv is not None:
                auto_merge[k] = bv
    return conflicts, auto_merge


class DiffRequest(BaseModel):
    project_id: str
    base_id: str | None = None
    ours_id: str
    theirs_id: str


class MergeRequest(BaseModel):
    project_id: str
    base_id: str | None = None
    ours_id: str
    theirs_id: str
    resolved: dict | None = None  # key -> chosen value for conflicts
    message: str | None = None
    branch: str = "main"


@router.post("/diff", response_model=dict)
def diff_versions(payload: DiffRequest, request: Request, db: Session = Depends(get_db)):
    require_project_access(payload.project_id, request, db)
    # Resolve versions
    ours = db.get(ProjectVersion, payload.ours_id)
    theirs = db.get(ProjectVersion, payload.theirs_id)
    if not ours or not theirs:
        raise HTTPException(status_code=404, detail="Version not found")
    if ours.project_id != payload.project_id or theirs.project_id != payload.project_id:
        raise HTTPException(status_code=422, detail="Versions belong to different project")
    base = None
    if payload.base_id:
        base = db.get(ProjectVersion, payload.base_id)
        if not base:
            raise HTTPException(status_code=404, detail="Base version not found")
    else:
        base = _find_merge_base(db, payload.ours_id, payload.theirs_id)
        if not base:
            # No common ancestor, use empty base
            base = ProjectVersion(snapshot={}, event_cursor=0)
    conflicts, auto_merge = _snapshot_diff(base.snapshot if base else {}, ours.snapshot, theirs.snapshot)
    return {
        "project_id": payload.project_id,
        "base_id": base.id if hasattr(base, "id") else None,
        "ours_id": ours.id,
        "theirs_id": theirs.id,
        "conflicts": conflicts,
        "auto_merge": auto_merge,
        "has_conflicts": len(conflicts) > 0,
    }


@router.post("/merge", response_model=VersionOut, status_code=201)
def merge_versions(payload: MergeRequest, request: Request, db: Session = Depends(get_db)):
    require_project_access(payload.project_id, request, db)
    ours = db.get(ProjectVersion, payload.ours_id)
    theirs = db.get(ProjectVersion, payload.theirs_id)
    if not ours or not theirs:
        raise HTTPException(status_code=404, detail="Version not found")
    if ours.project_id != payload.project_id or theirs.project_id != payload.project_id:
        raise HTTPException(status_code=422, detail="Versions belong to different project")
    base = None
    if payload.base_id:
        base = db.get(ProjectVersion, payload.base_id)
    else:
        base = _find_merge_base(db, payload.ours_id, payload.theirs_id)
    base_snapshot = base.snapshot if base else {}
    conflicts, auto_merge = _snapshot_diff(base_snapshot, ours.snapshot, theirs.snapshot)
    if conflicts and not payload.resolved:
        raise HTTPException(status_code=409, detail={"code": "MERGE_CONFLICT", "conflicts": conflicts, "message": "Resolve conflicts via resolved map"})
    # Apply resolved
    merged = dict(auto_merge)
    if payload.resolved:
        for k, v in payload.resolved.items():
            merged[k] = v
    # Validate resolved covers all conflicts
    if conflicts:
        for c in conflicts:
            if c["field"] not in (payload.resolved or {}):
                raise HTTPException(status_code=422, detail=f"Unresolved conflict for field {c['field']}")
    # Create merge commit (atomic)
    max_n = db.query(func.max(ProjectVersion.version_number)).filter(
        ProjectVersion.project_id == payload.project_id,
        ProjectVersion.branch == payload.branch,
    ).scalar()
    next_n = (max_n or 0) + 1
    try:
        event_cursor = db.query(Event).filter(Event.project_id == payload.project_id).count()
    except Exception:
        event_cursor = None
    # Use theirs as parent for lineage, but record base in message
    parent_id = theirs.id
    msg = payload.message or f"Merge {ours.branch} into {payload.branch}"
    version = ProjectVersion(
        project_id=payload.project_id,
        branch=payload.branch,
        parent_version_id=parent_id,
        snapshot=merged,
        event_cursor=event_cursor,
        message=msg,
        version_number=next_n,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return version
