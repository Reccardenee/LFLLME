from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional


class StyleCreate(BaseModel):
    model_config = ConfigDict(extra="allow")
    project_id: str
    profile: dict = {}
    examples: list = []
    metrics: dict = {}


class StyleUpdate(BaseModel):
    model_config = ConfigDict(extra="allow")
    profile: Optional[dict] = None
    examples: Optional[list] = None
    metrics: Optional[dict] = None


class StyleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    project_id: str
    profile: dict = {}
    examples: list = []
    metrics: dict = {}
    updated_at: datetime
