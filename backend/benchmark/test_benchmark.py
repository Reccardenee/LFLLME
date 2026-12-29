"""
Tests for benchmark harness — ensures metrics compute correctly and runner doesn't crash.
"""

import asyncio
from benchmark.metrics import BenchmarkResult, compute_continuity, compute_retrieval_recall, compute_context_efficiency
from benchmark.runner import make_in_memory_db, synthetic_project, run_orchestrator_benchmark


def test_metrics_compute():
    from app.core.agents.contracts import ValidationViolation

    # Continuity: 2 high violations out of 10 facts => 0.8
    viols = [ValidationViolation(type="x", severity="high"), ValidationViolation(type="y", severity="high"), ValidationViolation(type="z", severity="low")]
    assert abs(compute_continuity(viols, 10) - 0.8) < 1e-9
    assert compute_continuity([], 10) == 1.0
    assert compute_continuity([], 0) == 1.0

    # Retrieval recall
    assert compute_retrieval_recall({"a", "b"}, {"a", "b", "c"}) == 2/3
    assert compute_retrieval_recall(set(), set()) == 1.0

    # Context efficiency: small context vs large project is efficient
    assert compute_context_efficiency(2000, 50000) > 0.8
    assert compute_context_efficiency(40000, 50000) < 0.5

    # BenchmarkResult overall
    br = BenchmarkResult(0.9, 0.9, 0.9, 0.9, 0.9, 0.1, 0.9)
    assert 0.8 < br.overall() < 0.95
    d = br.to_dict()
    assert "overall" in d


def test_synthetic_project_small():
    db = make_in_memory_db()
    proj = synthetic_project(db, size="small")
    assert proj.id is not None
    # Check counts via queries
    from app.models.entity import Entity
    from app.models.fact import Fact
    from app.models.document import Document
    from app.models.memory import MemoryChunk
    assert db.query(Entity).filter(Entity.project_id == proj.id).count() == 3
    assert db.query(Fact).filter(Fact.project_id == proj.id).count() == 20
    assert db.query(Document).filter(Document.project_id == proj.id).count() == 10
    assert db.query(MemoryChunk).filter(MemoryChunk.project_id == proj.id).count() >= 50
    db.close()


def test_orchestrator_benchmark_runs():
    db = make_in_memory_db()
    proj = synthetic_project(db, size="small")
    result = asyncio.run(run_orchestrator_benchmark(db, proj, n_generations=3))
    assert isinstance(result, BenchmarkResult)
    assert 0 <= result.continuity_accuracy <= 1
    assert 0 <= result.acceptance_rate <= 1
    assert 0 <= result.overall() <= 1
    db.close()


def test_benchmark_stress_medium():
    db = make_in_memory_db()
    proj = synthetic_project(db, size="medium")
    result = asyncio.run(run_orchestrator_benchmark(db, proj, n_generations=5))
    # Medium should still have high continuity (mock gateway rarely violates)
    assert result.continuity_accuracy >= 0.8
    assert result.retrieval_recall >= 0.5
    db.close()
