from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional, Any


class GenerationRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    id: str
    project_id: str
    branch: str
    request: dict
    input_state_version: Optional[str] = None
    state_hash: Optional[str] = None
    model: Optional[str] = None
    model_version: Optional[str] = None
    prompt_hash: Optional[str] = None
    retrieval_snapshot: list = []
    compiler_version: Optional[str] = None
    validator_version: Optional[str] = None
    status: str
    draft_status: str
    state_status: str
    accepted: bool
    iteration_count: int
    token_usage: dict = {}
    proposed_events: list = []
    facts_used: list = []
    entities_used: list = []
    evidence: list = []
    warnings: list = []
    draft: Optional[str] = None
    started_at: datetime
    completed_at: Optional[datetime] = None


class GenerationRunStepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")
    id: str
    run_id: str
    step: int
    agent: str
    input_hash: Optional[str] = None
    output: dict = {}
    duration_ms: Optional[int] = None
    tokens: dict = {}
    status: str = "ok"
