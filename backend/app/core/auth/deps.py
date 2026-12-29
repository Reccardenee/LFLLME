from fastapi import Request, Depends, HTTPException
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.user import User
from app.models.workspace import Workspace
from app.models.membership import Membership
from app.models.project import Project
from app.core.auth.service import decode_token
from app.config import settings


def get_current_user_optional(request: Request, db: Session = Depends(get_db)) -> User | None:
    token = request.cookies.get("access_token") or request.headers.get("Authorization", "").replace("Bearer ", "")
    if not token:
        # Also check X-LFLLME-Key for future API key support (not enforced yet)
        api_key = request.headers.get("X-LFLLME-Key")
        if api_key:
            # Placeholder: API keys not yet implemented, treat as unauthenticated
            return None
        return None
    payload = decode_token(token)
    if not payload:
        return None
    user = db.get(User, payload.get("sub"))
    return user


def get_current_user_required(request: Request, db: Session = Depends(get_db)) -> User:
    # In production, require auth; in development/test, allow anonymous if no token
    user = get_current_user_optional(request, db)
    if user is None:
        if settings.env == "production":
            raise HTTPException(status_code=401, detail="Not authenticated")
        # In development/test, allow anonymous (project_id is still tenant)
        # But we raise 401 if Authorization was attempted and failed
        token = request.cookies.get("access_token") or request.headers.get("Authorization", "")
        if token:
            raise HTTPException(status_code=401, detail="Invalid token")
        raise HTTPException(status_code=401, detail="Not authenticated — login required in production")
    return user


def require_workspace_membership(workspace_id: str, user: User, db: Session, min_role: str = "viewer"):
    role_order = {"viewer": 0, "reviewer": 1, "editor": 2, "owner": 3}
    mem = db.query(Membership).filter(Membership.workspace_id == workspace_id, Membership.user_id == user.id).first()
    if not mem:
        raise HTTPException(status_code=403, detail="No workspace membership")
    if role_order.get(mem.role, 0) < role_order.get(min_role, 0):
        raise HTTPException(status_code=403, detail=f"Requires {min_role} role")
    return mem


def require_project_access(project_id: str, request: Request, db: Session = Depends(get_db), user: User | None = Depends(get_current_user_optional)):
    proj = db.get(Project, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    # If project has no workspace (legacy), allow if no user (backwards compat for tests)
    if not proj.workspace_id:
        if user is None and settings.env != "production":
            return proj
        if user is None:
            raise HTTPException(status_code=401, detail="Project requires authentication")
        # Legacy project without workspace — allow any authenticated user (migration path)
        return proj
    # Check workspace membership
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    require_workspace_membership(proj.workspace_id, user, db, min_role="viewer")
    return proj
