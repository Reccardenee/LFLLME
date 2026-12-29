"""
Tests for C Benchmark API: /benchmark/run + /benchmark/stress
"""

def test_benchmark_health(client):
    r = client.get("/benchmark/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_benchmark_run_small(client):
    r = client.post("/benchmark/run", json={"sizes": ["small"], "generations_per_size": 3})
    assert r.status_code == 200
    data = r.json()
    assert "results" in data
    assert "small" in data["results"]
    small = data["results"]["small"]
    for k in ["continuity_accuracy", "character_consistency", "style_consistency", "retrieval_recall", "context_efficiency", "revision_rate", "acceptance_rate", "overall"]:
        assert k in small
        assert 0 <= small[k] <= 1
    assert 0 <= small["overall"] <= 1


def test_benchmark_run_multiple_sizes(client):
    r = client.post("/benchmark/run", json={"sizes": ["small", "medium"], "generations_per_size": 2})
    assert r.status_code == 200
    data = r.json()
    assert "small" in data["results"]
    assert "medium" in data["results"]
    assert "_aggregate" in data["results"]
    assert "overall_avg" in data["results"]["_aggregate"]


def test_benchmark_results_persist(client):
    # Run then get
    client.post("/benchmark/run", json={"sizes": ["small"], "generations_per_size": 2})
    r = client.get("/benchmark/results")
    assert r.status_code == 200
    assert "results" in r.json()
    assert "small" in r.json()["results"]


def test_benchmark_run_invalid_size_ignored(client):
    r = client.post("/benchmark/run", json={"sizes": ["invalid", "small"], "generations_per_size": 1})
    assert r.status_code == 200
    # invalid should be ignored, small should still be there
    assert "small" in r.json()["results"]
    assert "invalid" not in r.json()["results"]


def test_stress_retrieval_on_real_project(client):
    # Create project with memories
    proj = client.post("/projects", json={"name": "StressReal"}).json()
    pid = proj["id"]
    client.post("/memories", json={"project_id": pid, "content": "Marco discovered letter chapter 3"})
    client.post("/memories", json={"project_id": pid, "content": "Filler about weather"})
    r = client.post("/benchmark/stress/retrieval", json={"project_id": pid, "query": "Marco letter", "top_k": 2})
    assert r.status_code == 200
    data = r.json()
    assert data["project_id"] == pid
    assert data["total_chunks"] == 2
    assert "latency_ms" in data
    assert len(data["results"]) <= 2


def test_stress_retrieval_no_data(client):
    proj = client.post("/projects", json={"name": "EmptyStress"}).json()
    # No memories added — create empty project
    # Need to test with no memories: should return error or 0
    # Our endpoint tries to find any project with memories if pid is None, but with pid provided and 0 chunks, it will return 0
    r = client.post("/benchmark/stress/retrieval", json={"project_id": proj["id"], "query": "anything"})
    assert r.status_code == 200
    data = r.json()
    assert data["total_chunks"] == 0
    assert data["returned"] == 0


def test_stress_retrieval_auto_pick_project(client):
    # Create project with memories, then call without project_id (auto pick)
    proj = client.post("/projects", json={"name": "AutoPick"}).json()
    client.post("/memories", json={"project_id": proj["id"], "content": "Auto pick test content"})
    r = client.post("/benchmark/stress/retrieval", json={"query": "Auto"})
    assert r.status_code == 200
    # Should auto-pick a project (maybe the one we just created or earlier)
    assert "project_id" in r.json()
