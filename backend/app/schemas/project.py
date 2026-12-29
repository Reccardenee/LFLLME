from pydantic import BaseModel, ConfigDict
from datetime import datetime


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: str
    type: str = "novel"
    settings: dict = {}
    workspace_id: str | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    id: str
    name: str
    type: str
    workspace_id: str | None = None
    settings: dict
    created_at: datetime
    updated_at: datetime
