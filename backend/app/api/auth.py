from fastapi import APIRouter, Depends, HTTPException, Response, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.deps import get_db
from app.models.user import User
from app.models.workspace import Workspace
from app.models.membership import Membership
from app.core.auth.service import hash_password, verify_password, create_access_token, decode_token
from app.config import settings

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    email: str
    password: str
    workspace_name: str | None = None


class LoginRequest(BaseModel):
    email: str
    password: str


def _set_cookie(response: Response, token: str):
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.jwt_expire_minutes * 60,
        path="/",
    )


@router.post("/register")
def register(payload: RegisterRequest, response: Response, db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing:
        raise HTTPException(status_code=409, detail="Email already registered")
    user = User(email=payload.email, hashed_password=hash_password(payload.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    # Create personal workspace
    ws_name = payload.workspace_name or f"{payload.email.split('@')[0]}'s workspace"
    ws = Workspace(name=ws_name, owner_id=user.id)
    db.add(ws)
    db.commit()
    db.refresh(ws)
    # Owner membership
    mem = Membership(workspace_id=ws.id, user_id=user.id, role="owner")
    db.add(mem)
    db.commit()
    token = create_access_token(user.id, user.email)
    _set_cookie(response, token)
    return {"id": user.id, "email": user.email, "workspace_id": ws.id, "token": token}


@router.post("/login")
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_access_token(user.id, user.email)
    _set_cookie(response, token)
    return {"id": user.id, "email": user.email, "token": token}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(key="access_token", path="/")
    return {"status": "logged out"}


@router.get("/me")
def me(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get("access_token") or request.headers.get("Authorization", "").replace("Bearer ", "")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = decode_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user = db.get(User, payload["sub"])
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    # Workspaces
    memberships = db.query(Membership).filter(Membership.user_id == user.id).all()
    workspaces = []
    for m in memberships:
        ws = db.get(Workspace, m.workspace_id)
        if ws:
            workspaces.append({"id": ws.id, "name": ws.name, "role": m.role})
    return {"id": user.id, "email": user.email, "workspaces": workspaces}
