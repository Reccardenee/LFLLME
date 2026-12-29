from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional


class VersionCreate(BaseModel):
    model_config = ConfigDict(extra="allow")
    project_id: str
    branch: str = "main"
    parent_version_id: Optional[str] = None
    snapshot: dict = {}
    event_cursor: int | None = None
    message: Optional[str] = None


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    id: str
    project_id: str
    version_number: int
    parent_version_id: Optional[str] = None
    branch: str
    snapshot: dict = {}
    event_cursor: int | None = None
    message: Optional[str] = None
    created_at: datetime
