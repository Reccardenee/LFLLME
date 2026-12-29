from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.workspace import Workspace
from app.models.membership import Membership
from app.models.user import User
from app.core.auth.deps import get_current_user_optional
from app.config import settings

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class WorkspaceCreate(BaseModel):
    name: str


@router.post("")
def create_workspace(payload: WorkspaceCreate, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import get_current_user_optional
    user = get_current_user_optional(request, db)
    if not user:
        if settings.env == "production":
            raise HTTPException(status_code=401, detail="Not authenticated")
        # Allow anonymous in dev for backwards compat — create without owner
        ws = Workspace(name=payload.name)
        db.add(ws)
        db.commit()
        db.refresh(ws)
        return {"id": ws.id, "name": ws.name, "owner_id": None}
    ws = Workspace(name=payload.name, owner_id=user.id)
    db.add(ws)
    db.commit()
    db.refresh(ws)
    mem = Membership(workspace_id=ws.id, user_id=user.id, role="owner")
    db.add(mem)
    db.commit()
    return {"id": ws.id, "name": ws.name, "owner_id": ws.owner_id}


@router.get("")
def list_workspaces(request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import get_current_user_optional
    user = get_current_user_optional(request, db)
    if not user:
        if settings.env == "production":
            raise HTTPException(status_code=401, detail="Not authenticated")
        return db.query(Workspace).all()
    memberships = db.query(Membership).filter(Membership.user_id == user.id).all()
    ws_ids = [m.workspace_id for m in memberships]
    if not ws_ids:
        return []
    return db.query(Workspace).filter(Workspace.id.in_(ws_ids)).all()


@router.get("/{workspace_id}")
def get_workspace(workspace_id: str, request: Request, db: Session = Depends(get_db)):
    ws = db.get(Workspace, workspace_id)
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    # Check membership if authenticated
    from app.core.auth.deps import get_current_user_optional, require_workspace_membership
    user = get_current_user_optional(request, db)
    if user:
        require_workspace_membership(workspace_id, user, db, min_role="viewer")
    elif settings.env == "production":
        raise HTTPException(status_code=401, detail="Not authenticated")
    return ws


class MembershipCreate(BaseModel):
    email: str
    role: str = "editor"


@router.post("/{workspace_id}/members")
def add_member(workspace_id: str, payload: MembershipCreate, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import get_current_user_optional, require_workspace_membership
    user = get_current_user_optional(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    require_workspace_membership(workspace_id, user, db, min_role="owner")
    target = db.query(User).filter(User.email == payload.email).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.role not in ("owner", "editor", "reviewer", "viewer"):
        raise HTTPException(status_code=422, detail="Invalid role")
    existing = db.query(Membership).filter(Membership.workspace_id == workspace_id, Membership.user_id == target.id).first()
    if existing:
        existing.role = payload.role
        db.commit()
        return {"status": "updated", "role": payload.role}
    mem = Membership(workspace_id=workspace_id, user_id=target.id, role=payload.role)
    db.add(mem)
    db.commit()
    return {"status": "added", "role": payload.role}
