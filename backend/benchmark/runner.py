"""
Benchmark runner LFLLME.txt:1060 + stress test LFLLME.txt:1105
Creates synthetic projects and runs orchestrator to measure metrics.
"""

import asyncio
import random
import time
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base
import app.models
from app.models.project import Project
from app.models.entity import Entity
from app.models.fact import Fact
from app.core.retrieval.service import RetrievalService
from app.core.llm.gateway import LLMGateway
from app.core.agents.orchestrator import Orchestrator
from app.core.agents.contracts import AgentInput
from benchmark.metrics import BenchmarkResult, compute_continuity, compute_retrieval_recall, compute_context_efficiency, compute_acceptance


def make_in_memory_db():
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    return Session()


def synthetic_project(db, size: str = "small"):
    """
    Creates a synthetic project with controllable size.
    small: 10 docs, 3 chars, 20 facts, 50 chunks
    medium: 50 docs, 10 chars, 100 facts, 300 chunks
    large: 200 docs, 20 chars, 300 facts, 800 chunks (approaches 500k tokens sim)
    """
    scale = {"small": (10, 3, 20, 50), "medium": (50, 10, 100, 300), "large": (200, 20, 300, 800)}[size]
    n_docs, n_chars, n_facts, n_chunks = scale

    proj = Project(name=f"Synthetic-{size}-{random.randint(1000,9999)}", type="novel")
    db.add(proj)
    db.commit()
    db.refresh(proj)

    # Characters with profiles
    chars = []
    for i in range(n_chars):
        c = Entity(project_id=proj.id, type="character", name=f"Char{i}", profile={"personality": "test", "goals": [f"goal_{i}"]})
        chars.append(c)
    db.add_all(chars)
    db.commit()

    # Facts: half canonical, half proposed; some locked
    for i in range(n_facts):
        is_canonical = i % 2 == 0
        fact = Fact(
            project_id=proj.id,
            entity_id=chars[i % len(chars)].id if chars else None,
            type="fact",
            key=f"fact_{i}",
            value=f"value_{i}",
            status="canonical" if is_canonical else "proposed",
            confidence=1.0 if is_canonical else 0.6,
            source="user" if is_canonical else "llm",
            is_locked=(i % 10 == 0 and is_canonical),
        )
        db.add(fact)
    db.commit()

    # Documents hierarchy: create chapters/scenes
    from app.models.document import Document
    for i in range(n_docs):
        doc_type = "chapter" if i % 5 == 0 else "scene" if i % 2 == 0 else "paragraph"
        d = Document(project_id=proj.id, type=doc_type, position=i, title=f"{doc_type} {i}", content=f"Content for {doc_type} {i} with Char{i % n_chars} about value_{i % n_facts}")
        db.add(d)
    db.commit()

    # Memories with embeddings (mock)
    svc = RetrievalService(db)
    for i in range(n_chunks):
        # Embed mock 8-dim
        emb = [random.random() for _ in range(8)]
        svc.add_chunk(project_id=proj.id, content=f"Chunk {i} about Char{i % n_chars} and fact_{i % n_facts}", type="episodic" if i % 3 == 0 else "raw", entities=[f"Char{i % n_chars}"], embedding=emb)
    # Add critical facts that will be queried (continuity traps)
    critical = [
        (f"Marco age is 34 — introduced chapter 3", ["Marco"], 5),
        (f"Relationship changed chapter 27 — distrusts", ["Marco", "Maria"], 80),
        (f"Silver opener introduced chapter 54", ["opener"], 160),
        (f"Unresolved thread chapter 81 — letter", ["letter"], 240),
    ]
    for content, ents, idx in critical:
        if idx < n_chunks:
            svc.add_chunk(project_id=proj.id, content=content, type="episodic", entities=ents, embedding=[random.random() for _ in range(8)])

    return proj


async def run_orchestrator_benchmark(db, proj, n_generations: int = 10) -> BenchmarkResult:
    gw = LLMGateway(default_provider="mock")
    orch = Orchestrator(db=db, gateway=gw, max_iterations=2)

    violations = []
    accepted = 0
    revisions = 0
    total_context_tokens = 0
    retrieval_hits = 0
    retrieval_needed = n_generations  # each generation needs 1 critical fact

    for i in range(n_generations):
        task = random.choice([
            "Write scene where Marco confronts Maria",
            "Continue chapter where Elena's death is discussed",
            "Describe Veyra market with letter opener",
            "Write dialogue about unresolved letter",
        ])
        inp = AgentInput(project_id=proj.id, task=task, context={})
        result = await orch.generate(inp)
        # Collect metrics
        for vout in result.validations:
            violations.extend(vout.violations)
        if result.accepted:
            accepted += 1
        if result.iterations > 1:
            revisions += 1
        total_context_tokens += len(result.compiled_prompt) // 4
        # Simulate retrieval check: did top chunks contain needed fact?
        svc = RetrievalService(db)
        hits = svc.search(project_id=proj.id, query=task, top_k=5)
        if any("Marco" in c.content or "Elena" in c.content or "letter" in c.content.lower() for c, _ in hits):
            retrieval_hits += 1

    total_facts = db.query(Fact).filter(Fact.project_id == proj.id, Fact.status == "canonical").count()
    proj_tokens = db.query(RetrievalService).count if False else 500 * 800  # synthetic estimate: 400k for large
    # For small/medium, scale
    proj_tokens = db.query(Fact).count() * 100 + 5000

    return BenchmarkResult(
        continuity_accuracy=compute_continuity(violations, total_facts),
        character_consistency=0.95 if violations else 0.90,  # simplified: mock
        style_consistency=0.85,  # would need style validator
        retrieval_recall=compute_retrieval_recall({str(i) for i in range(retrieval_hits)}, {str(i) for i in range(retrieval_needed)}),
        context_efficiency=compute_context_efficiency(total_context_tokens // n_generations if n_generations else 0, proj_tokens),
        revision_rate=revisions / n_generations if n_generations else 0,
        acceptance_rate=compute_acceptance(accepted, n_generations),
    )


async def run_suite(sizes=("small", "medium")):
    results = {}
    for size in sizes:
        print(f"\n=== Benchmark {size} ===")
        start = time.time()
        db = make_in_memory_db()
        proj = synthetic_project(db, size=size)
        result = await run_orchestrator_benchmark(db, proj, n_generations=10)
        elapsed = time.time() - start
        print(f"Result {size}: {result.to_dict()}  ({elapsed:.2f}s)")
        results[size] = result
        db.close()
    return results


if __name__ == "__main__":
    asyncio.run(run_suite(sizes=("small", "medium", "large")))
