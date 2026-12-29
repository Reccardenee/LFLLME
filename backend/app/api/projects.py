import logging
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.project import Project
from app.schemas.project import ProjectCreate, ProjectOut
from app.config import settings

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(payload: ProjectCreate, request: Request, db: Session = Depends(get_db)):
    # Auth: if user present, enforce workspace membership; else allow legacy
    workspace_id = payload.workspace_id
    if workspace_id:
        from app.core.auth.deps import get_current_user_optional, require_workspace_membership
        user = get_current_user_optional(request, db)
        if not user:
            if settings.env == "production":
                raise HTTPException(status_code=401, detail="Not authenticated")
        else:
            require_workspace_membership(workspace_id, user, db, min_role="editor")
    else:
        if settings.env == "production":
            from app.core.auth.deps import get_current_user_optional
            if not get_current_user_optional(request, db):
                raise HTTPException(status_code=401, detail="Not authenticated")
        # If user has a workspace, auto-assign to first workspace (local-first convenience)
        try:
            from app.core.auth.deps import get_current_user_optional
            from app.models.membership import Membership
            user = get_current_user_optional(request, db)
            if user:
                mem = db.query(Membership).filter(Membership.user_id == user.id).first()
                if mem:
                    workspace_id = mem.workspace_id
        except Exception as exc:
            logging.getLogger(__name__).warning("Could not auto-assign project workspace: %s", exc, exc_info=True)
    proj = Project(name=payload.name, type=payload.type, settings=payload.settings, workspace_id=workspace_id)
    db.add(proj)
    db.commit()
    db.refresh(proj)
    return proj


@router.get("", response_model=list[ProjectOut])
def list_projects(request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import get_current_user_optional
    from app.models.membership import Membership
    user = get_current_user_optional(request, db)
    if user:
        # Return only projects in user's workspaces
        mems = db.query(Membership).filter(Membership.user_id == user.id).all()
        ws_ids = [m.workspace_id for m in mems]
        if not ws_ids:
            return []
        # Include legacy projects without workspace for backwards compat in dev
        q = db.query(Project).filter((Project.workspace_id.in_(ws_ids)) | (Project.workspace_id.is_(None)))
        return q.all()
    # Anonymous: in dev allow all, in production require auth (but keep backwards compat for tests)
    if settings.env == "production":
        raise HTTPException(status_code=401, detail="Not authenticated")
    return db.query(Project).all()


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import require_project_access
    proj = require_project_access(project_id, request, db)
    return proj


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: str, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import get_current_user_optional, require_workspace_membership
    proj = db.get(Project, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    # Owner only per decision 4
    if proj.workspace_id:
        user = get_current_user_optional(request, db)
        if not user:
            raise HTTPException(status_code=401, detail="Not authenticated")
        require_workspace_membership(proj.workspace_id, user, db, min_role="owner")
    else:
        # Legacy project without workspace: in production require auth, in dev allow (backwards compat for tests)
        if settings.env == "production":
            user = get_current_user_optional(request, db)
            if not user:
                raise HTTPException(status_code=401, detail="Not authenticated")
    # Hard cascade: ORM will cascade documents/entities/facts via project.py:23, DB CASCADE for rest
    db.delete(proj)
    # Audit event before commit (project will be gone, so create event with same id)
    try:
        from app.models.event import Event

        ev = Event(
            project_id=project_id,
            type="project.deleted",
            aggregate_type="project",
            aggregate_id=project_id,
            payload={"name": proj.name},
            effects={"project_id": None},
            participants=[],
            event_metadata={"deleted_name": proj.name},
        )
        db.add(ev)
    except Exception:
        pass
    db.commit()
    return None
