"""
Evaluation metrics LFLLME.txt:1060
- Continuity accuracy: % facts maintained correctly
- Character consistency: % decisions compatible with character model
- Style consistency: similarity to canonical profile
- Retrieval recall: % needed info retrieved
- Context efficiency: tokens needed vs total project size
- Revision rate: % generations needing correction
- Human acceptance: % accepted (simulated via validators)
"""
from dataclasses import dataclass
import statistics


@dataclass
class BenchmarkResult:
    continuity_accuracy: float  # 0-1
    character_consistency: float
    style_consistency: float
    retrieval_recall: float
    context_efficiency: float
    revision_rate: float
    acceptance_rate: float
    # Phase 13 hard gates — catastrophic failure metrics (0-1, lower is better for violation rates)
    locked_fact_violation_rate: float = 0.0
    timeline_violation_rate: float = 0.0
    premature_reveal_rate: float = 0.0
    state_corruption_rate: float = 0.0
    provenance_coverage: float = 1.0  # 0-1, higher is better
    branch_divergence_correctness: float = 1.0

    def overall(self) -> float:
        return statistics.mean([
            self.continuity_accuracy,
            self.character_consistency,
            self.style_consistency,
            self.retrieval_recall,
            self.context_efficiency,
            1 - self.revision_rate,  # lower revision is better
            self.acceptance_rate,
        ])

    def production_pass(self) -> bool:
        """Hard gates — if any catastrophic metric fails, production quality = FAIL."""
        if self.locked_fact_violation_rate > 0:
            return False
        if self.timeline_violation_rate > 0:
            return False
        if self.premature_reveal_rate > 0:
            return False
        if self.state_corruption_rate > 0:
            return False
        if self.provenance_coverage < 0.8:
            return False
        return True

    def to_dict(self) -> dict:
        d = {
            "continuity_accuracy": round(self.continuity_accuracy, 3),
            "character_consistency": round(self.character_consistency, 3),
            "style_consistency": round(self.style_consistency, 3),
            "retrieval_recall": round(self.retrieval_recall, 3),
            "context_efficiency": round(self.context_efficiency, 3),
            "revision_rate": round(self.revision_rate, 3),
            "acceptance_rate": round(self.acceptance_rate, 3),
            "overall": round(self.overall(), 3),
            # hard gates
            "locked_fact_violation_rate": round(self.locked_fact_violation_rate, 3),
            "timeline_violation_rate": round(self.timeline_violation_rate, 3),
            "premature_reveal_rate": round(self.premature_reveal_rate, 3),
            "state_corruption_rate": round(self.state_corruption_rate, 3),
            "provenance_coverage": round(self.provenance_coverage, 3),
            "branch_divergence_correctness": round(self.branch_divergence_correctness, 3),
            "production_pass": self.production_pass(),
        }
        # Gate failures override overall display
        if not self.production_pass():
            d["overall_gated"] = 0.0
        return d


def compute_continuity(violations: list, total_facts: int) -> float:
    if total_facts == 0:
        return 1.0
    high = sum(1 for v in violations if getattr(v, "severity", "") == "high")
    # Each high violation is a continuity failure
    return max(0.0, 1.0 - high / max(1, total_facts))


def compute_retrieval_recall(retrieved_ids: set[str], needed_ids: set[str]) -> float:
    if not needed_ids:
        return 1.0
    return len(retrieved_ids & needed_ids) / len(needed_ids)


def compute_context_efficiency(context_tokens: int, project_tokens: int) -> float:
    if project_tokens == 0:
        return 1.0
    # Higher is better: using small context to cover large project
    # Efficiency = 1 - (context / project), but clamped
    ratio = context_tokens / project_tokens
    return max(0.0, min(1.0, 1.0 - ratio + 0.2))  # bonus for using <80%


def compute_acceptance(accepted: int, total: int) -> float:
    if total == 0:
        return 1.0
    return accepted / total


# Phase 13 catastrophic helpers
def compute_locked_violation_rate(violations: list, checks: int) -> float:
    if checks == 0:
        return 0.0
    locked = sum(1 for v in violations if getattr(v, "type", "") in ("canonical_contradiction", "premature_reveal") and getattr(v, "severity", "") == "high")
    return min(1.0, locked / max(1, checks))


def compute_provenance_coverage(facts: list) -> float:
    if not facts:
        return 1.0
    covered = sum(1 for f in facts if getattr(f, "provenance", None) and (getattr(f.provenance, "get", lambda x, d=None: None)("source") if isinstance(f.provenance, dict) else False))
    # For dict provenance, check source key
    if isinstance(facts[0], dict):
        covered = sum(1 for f in facts if f.get("provenance", {}).get("source"))
    else:
        # object mode
        try:
            covered = sum(1 for f in facts if isinstance(getattr(f, "provenance", {}), dict) and getattr(f, "provenance", {}).get("source"))
        except Exception:
            covered = 0
    return covered / len(facts) if facts else 1.0
