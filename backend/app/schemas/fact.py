from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional, Any


class FactCreate(BaseModel):
    model_config = ConfigDict(extra="allow")
    project_id: str
    entity_id: Optional[str] = None
    type: str = "fact"  # fact, state, belief, unknown, event, rule, constraint, inference
    key: Optional[str] = None
    value: Optional[Any] = None
    status: str = "proposed"
    confidence: float = 1.0
    source: str = "user"
    provenance: dict = {}
    is_locked: bool = False


class FactUpdate(BaseModel):
    model_config = ConfigDict(extra="allow")
    value: Optional[Any] = None
    status: Optional[str] = None
    confidence: Optional[float] = None
    provenance: Optional[dict] = None
    is_locked: Optional[bool] = None


class FactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    id: str
    project_id: str
    entity_id: Optional[str] = None
    type: str
    key: Optional[str] = None
    value: Optional[Any] = None
    status: str
    confidence: float
    source: str
    provenance: dict
    is_locked: bool
    version: int
    created_at: datetime
    updated_at: datetime
