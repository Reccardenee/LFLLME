from dataclasses import dataclass, field
from typing import Literal


@dataclass
class AgentInput:
    project_id: str
    task: str
    context: dict = field(default_factory=dict)


@dataclass
class ValidationViolation:
    type: str  # canonical_contradiction, character_inconsistency, style_drift, etc.
    severity: Literal["low", "medium", "high"] = "medium"
    message: str = ""
    evidence: str = ""
    confidence: float = 0.0


@dataclass
class AgentOutput:
    success: bool
    content: str = ""
    violations: list[ValidationViolation] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    confidence: float = 1.0
