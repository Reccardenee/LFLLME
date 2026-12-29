from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional


class LinkCreate(BaseModel):
    model_config = ConfigDict(extra="allow")
    source_project_id: str
    source_document_id: str
    target_project_id: str
    target_document_id: str
    relation: str = "references"
    link_metadata: dict = {}


class LinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    id: str
    source_project_id: str
    source_document_id: str
    target_project_id: str
    target_document_id: str
    relation: str
    link_metadata: dict
    created_at: datetime
