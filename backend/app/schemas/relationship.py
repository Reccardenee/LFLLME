from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional


class RelationshipCreate(BaseModel):
    model_config = ConfigDict(extra="allow")
    project_id: str
    source_entity_id: str
    target_entity_id: str
    relation: str
    strength: float = 1.0
    valid_from: Optional[str] = None
    valid_to: Optional[str] = None
    rel_metadata: dict = {}


class RelationshipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    id: str
    project_id: str
    source_entity_id: str
    target_entity_id: str
    relation: str
    strength: float
    valid_from: Optional[str] = None
    valid_to: Optional[str] = None
    rel_metadata: dict = {}
    created_at: datetime
