from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional


class EntityCreate(BaseModel):
    model_config = ConfigDict(extra="allow")
    project_id: str
    type: str
    name: str
    profile: dict = {}


class EntityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    id: str
    project_id: str
    type: str
    name: str
    profile: dict
    created_at: datetime
    updated_at: datetime
