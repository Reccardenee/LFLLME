#!/usr/bin/env python3
"""Real-project smoke test using docs/otranto.txt.

Requires the backend to be running and a real provider configured:
  LLM_DEFAULT_PROVIDER=openrouter + OPENROUTER_API_KEY
or
  LLM_DEFAULT_PROVIDER=ollama

This script never prints API keys. By default it imports/indexes Otranto and
checks retrieval. Pass --generate to exercise a real LLM generation request.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import requests


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--file", default="docs/otranto.txt")
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--timeout-minutes", type=int, default=15)
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    source = Path(args.file)
    if not source.exists():
        raise SystemExit(f"Source file not found: {source}")

    health = requests.get(f"{base}/health", timeout=10)
    health.raise_for_status()
    h = health.json()
    print(f"provider={h.get('actual_provider')} configured={h.get('provider_configured')} semantic_embeddings={h.get('semantic_embeddings')}")
    if not h.get("provider_configured"):
        raise SystemExit("Configured LLM provider is not ready. Check environment variables.")

    project = requests.post(
        f"{base}/projects",
        json={"name": "Otranto E2E", "type": "novel", "settings": {}},
        timeout=20,
    )
    project.raise_for_status()
    project_id = project.json()["id"]
    print(f"project={project_id}")

    content = source.read_text(encoding="utf-8")
    queued = requests.post(
        f"{base}/projects/{project_id}/import-book",
        params={"sync": "false"},
        json={
            "content": content,
            "title": "The Castle of Otranto",
            "format": "txt",
            "create_chunks": True,
        },
        headers={"Idempotency-Key": f"otranto-{int(time.time())}"},
        timeout=20,
    )
    queued.raise_for_status()
    run_id = queued.json()["run_id"]
    print(f"import_run={run_id}")

    deadline = time.time() + args.timeout_minutes * 60
    while time.time() < deadline:
        run = requests.get(f"{base}/generation_runs/{run_id}", timeout=15)
        run.raise_for_status()
        data = run.json()
        status = data.get("status")
        print(f"  import status={status} progress={data.get('token_usage')}")
        if status in {"validated", "failed", "rejected", "committed"}:
            break
        time.sleep(2)

    if status != "validated":
        raise SystemExit(f"Import did not complete successfully: {data.get('warnings') or data.get('error')}")

    docs = requests.get(f"{base}/documents", params={"project_id": project_id}, timeout=20)
    docs.raise_for_status()
    documents = docs.json()
    paragraphs = [d for d in documents if d.get("type") == "paragraph"]
    print(f"documents={len(documents)} paragraphs={len(paragraphs)}")

    search = requests.post(
        f"{base}/memories/search",
        json={"project_id": project_id, "query": "Manfred Conrad helmet", "top_k": 5},
        timeout=30,
    )
    search.raise_for_status()
    results = search.json()
    if not results:
        raise SystemExit("Retrieval returned no results.")
    print("retrieval:")
    for item in results[:3]:
        chunk = item.get("chunk", {})
        print(f"  score={item.get('score')} {chunk.get('content', '')[:120]}")

    if args.generate:
        generation = requests.post(
            f"{base}/generate",
            params={"sync": "true"},
            json={
                "project_id": project_id,
                "task": "Write a short scene consistent with the imported source, focusing on Manfred after Conrad's death.",
                "context": {},
                "max_iterations": 1,
            },
            timeout=args.timeout_minutes * 60,
        )
        generation.raise_for_status()
        body = generation.json()
        print(f"generation provider={body.get('execution_log', [{}])[-1].get('actual_provider')} accepted={body.get('accepted')}")
        if not body.get("draft"):
            raise SystemExit("Real generation returned no draft.")

    print("Otranto E2E PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
