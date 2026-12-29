from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Optional, Any, Union


class TrustChangedPayload(BaseModel):
    model_config = ConfigDict(extra="allow")
    after: Any
    reason: Optional[str] = None
    evidence: list[str] = Field(default_factory=list)


class DocumentEditedPayload(BaseModel):
    model_config = ConfigDict(extra="allow")
    revision_id: Optional[str] = None
    content_hash: Optional[str] = None
    content: Optional[str] = None


class EntityRenamedPayload(BaseModel):
    model_config = ConfigDict(extra="allow")
    before: Optional[str] = None
    after: str
    reason: Optional[str] = None


class FactCreatedPayload(BaseModel):
    model_config = ConfigDict(extra="allow")
    key: str
    value: Any
    entity_id: Optional[str] = None
    source: Optional[str] = None


class FactUpdatedPayload(BaseModel):
    model_config = ConfigDict(extra="allow")
    key: str
    after: Any
    before: Optional[Any] = None
    reason: Optional[str] = None


class FactLockedPayload(BaseModel):
    model_config = ConfigDict(extra="allow")
    key: str
    is_locked: bool = True


class StyleUpdatedPayload(BaseModel):
    model_config = ConfigDict(extra="allow")
    profile: Optional[dict] = None
    metrics: Optional[dict] = None


EventPayload = Union[
    TrustChangedPayload,
    DocumentEditedPayload,
    EntityRenamedPayload,
    FactCreatedPayload,
    FactUpdatedPayload,
    FactLockedPayload,
    StyleUpdatedPayload,
    dict,
]


class EventCreate(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    project_id: str
    type: str
    timestamp: Optional[str] = None
    participants: list = Field(default_factory=list)
    # Typed envelope (P0-A) — 6 families fully typed, rest generic payload
    aggregate_type: Optional[str] = None  # relationship, document, entity, fact, style
    aggregate_id: Optional[str] = None
    payload: Optional[EventPayload] = None  # typed payload family or dict
    effects: dict = Field(default_factory=dict)  # DEPRECATED compat (2 releases)
    source_document_id: Optional[str] = None
    event_metadata: dict = Field(default_factory=dict)


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    id: str
    project_id: str
    type: str
    timestamp: Optional[str] = None
    participants: list = Field(default_factory=list)
    aggregate_type: Optional[str] = None
    aggregate_id: Optional[str] = None
    payload: Optional[Union[dict, Any]] = None
    effects: dict = Field(default_factory=dict)
    source_document_id: Optional[str] = None
    event_metadata: dict = Field(default_factory=dict)
    created_at: datetime
