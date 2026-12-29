from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional


class DocumentCreate(BaseModel):
    model_config = ConfigDict(extra="allow")
    project_id: str
    parent_id: Optional[str] = None
    type: str  # outline, act, chapter, scene, paragraph
    position: int = 0
    title: Optional[str] = None
    content: Optional[str] = None
    doc_metadata: dict = {}


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    id: str
    project_id: str
    parent_id: Optional[str] = None
    type: str
    position: int
    title: Optional[str] = None
    content: Optional[str] = None
    doc_metadata: dict = {}
    head_revision_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime
