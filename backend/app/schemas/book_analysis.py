from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field


class BookAnalysisCreate(BaseModel):
    document_id: str
    max_chunks: int = Field(default=24, ge=1, le=100)


class BookAnalysisOut(BaseModel):
    id: str
    project_id: str
    document_id: str
    status: str
    source_title: str | None = None
    model: str | None = None
    provider: str | None = None
    source_hash: str | None = None
    summary: str | None = None
    proposals: dict[str, Any] = {}
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class BookAnalysisApprove(BaseModel):
    entity_indexes: list[int] = []
    fact_indexes: list[int] = []
    relationship_indexes: list[int] = []
    event_indexes: list[int] = []
    approve_style: bool = False
    approve_knowledge_boundaries: bool = False
