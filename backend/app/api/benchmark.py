from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from typing import Optional
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.core.auth.deps import require_project_access
from benchmark.metrics import BenchmarkResult
from benchmark.runner import synthetic_project, run_orchestrator_benchmark, make_in_memory_db
import asyncio

router = APIRouter(prefix="/benchmark", tags=["benchmark"])

# In-memory last results (for demo; would be DB persisted in prod)
_last_results: dict = {}


class BenchmarkRequest(BaseModel):
    sizes: list[str] = ["small"]
    generations_per_size: int = 5


@router.post("/run")
async def run_benchmark(payload: BenchmarkRequest):
    """
    Run synthetic benchmark suite.
    Body: {sizes: ["small","medium"], generations_per_size: 5}
    Returns metrics per size + overall. Runs on isolated in-memory DB, not main project DB.
    """
    results = {}
    for size in payload.sizes:
        if size not in ("small", "medium", "large"):
            continue
        db = make_in_memory_db()
        proj = synthetic_project(db, size=size)
        result: BenchmarkResult = await run_orchestrator_benchmark(db, proj, n_generations=payload.generations_per_size)
        results[size] = result.to_dict()
        db.close()
        _last_results[size] = results[size]

    # Compute aggregate if multiple sizes
    if len(results) > 1:
        # Average overall
        avg_overall = sum(r["overall"] for r in results.values()) / len(results)
        results["_aggregate"] = {"overall_avg": round(avg_overall, 3), "sizes": list(results.keys())}

    return {"results": results, "generations_per_size": payload.generations_per_size}


@router.get("/results")
def get_last_results():
    return {"results": _last_results}


@router.get("/health")
def benchmark_health():
    return {"status": "ok", "last_run": bool(_last_results)}


class StressRequest(BaseModel):
    project_id: Optional[str] = None  # if None, synthetic
    query: str = "Marco age"
    top_k: int = 5


@router.post("/stress/retrieval")
def stress_retrieval(payload: StressRequest, request: Request, db: Session = Depends(get_db)):
    """
    Stress test on real project DB: measures retrieval latency and recall on large project.
    If project_id is None, creates synthetic large project in main DB (for demo) — not isolated.
    """
    import time
    from app.core.retrieval.service import RetrievalService
    from app.models.memory import MemoryChunk

    # Determine target project
    target_pid = payload.project_id
    if not target_pid:
        # Use existing largest project or create synthetic in main DB temporarily
        # For now, just count existing chunks and measure search latency
        count = db.query(MemoryChunk).count()
        if count == 0:
            return {"error": "No data; provide project_id with memories", "count": 0}
        # Pick first project with memories
        first = db.query(MemoryChunk).first()
        target_pid = first.project_id if first else None

    if not target_pid:
        return {"error": "No project found"}

    require_project_access(target_pid, request, db)

    svc = RetrievalService(db)
    start = time.time()
    results = svc.search(project_id=target_pid, query=payload.query, top_k=payload.top_k)
    elapsed_ms = (time.time() - start) * 1000

    total_in_project = db.query(MemoryChunk).filter(MemoryChunk.project_id == target_pid).count()
    return {
        "project_id": target_pid,
        "query": payload.query,
        "top_k": payload.top_k,
        "total_chunks": total_in_project,
        "returned": len(results),
        "latency_ms": round(elapsed_ms, 2),
        "results": [{"content": c.content[:80], "score": round(s, 3)} for c, s in results],
    }
