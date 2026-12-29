from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional


class MemoryCreate(BaseModel):
    model_config = ConfigDict(extra="allow")
    project_id: str
    document_id: Optional[str] = None
    chapter_id: Optional[str] = None
    scene_id: Optional[str] = None
    type: str = "raw"
    content: str
    embedding: Optional[list] = None
    chunk_metadata: dict = {}
    entities: list = []
    topics: list = []


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    id: str
    project_id: str
    document_id: Optional[str] = None
    chapter_id: Optional[str] = None
    scene_id: Optional[str] = None
    type: str
    content: str
    embedding: Optional[list] = None
    chunk_metadata: dict = {}
    entities: list = []
    topics: list = []
    created_at: datetime


class RetrievalQuery(BaseModel):
    model_config = ConfigDict(extra="allow")
    project_id: str
    query: str
    query_embedding: Optional[list] = None
    top_k: int = 5
    filters: dict = {}  # character, chapter_id, scene_type, etc.
