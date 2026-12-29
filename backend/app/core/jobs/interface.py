"""
Job abstraction — Phase A (P0) BackgroundTasks v1, arq+Redis v2.

Worker logic is independent from FastAPI so swapping BackgroundTasks → arq
is infrastructure only. POST /generate → GenerationJob(status=pending) → worker → GenerationRun.
"""

from typing import Protocol, Callable
import asyncio

_jobs: dict[str, Callable] = {}


class GenerationJob(Protocol):
    async def run(self, run_id: str) -> None: ...


def register(name: str, fn: Callable):
    _jobs[name] = fn


def get_job(name: str):
    return _jobs.get(name)


async def enqueue(run_id: str, coro):
    """
    v1: schedule as asyncio task (works with BackgroundTasks or direct).
    Caller may await or fire-and-forget via FastAPI BackgroundTasks.
    """
    # Use asyncio create_task for immediate background execution
    # FastAPI BackgroundTasks will call this via `background_tasks.add_task(enqueue, ...)`
    await coro


def enqueue_sync(run_id: str, coro):
    """Sync wrapper for FastAPI BackgroundTasks (which supports async)."""
    return coro
