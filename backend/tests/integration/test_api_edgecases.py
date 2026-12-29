"""
Edge cases & error handling — ensures API fails clearly (not 500) for invalid inputs.
"""

def test_create_project_missing_name_422(client):
    resp = client.post("/projects", json={"type": "novel"})
    assert resp.status_code == 422


def test_get_nonexistent_project_404(client):
    resp = client.get("/projects/does-not-exist")
    assert resp.status_code == 404


def test_list_documents_for_nonexistent_project_returns_404(client):
    # Project-scoped resources must fail closed rather than exposing an ambiguous empty result.
    resp = client.get("/documents?project_id=unknown_pid")
    assert resp.status_code == 404


def test_get_nonexistent_document_404(client):
    assert client.get("/documents/nope").status_code == 404


def test_create_fact_invalid_type_422(client):
    proj = client.post("/projects", json={"name": "Edge"}).json()
    resp = client.post("/facts", json={"project_id": proj["id"], "type": "not_a_type", "value": "x"})
    assert resp.status_code == 422


def test_lock_nonexistent_fact_404(client):
    assert client.post("/facts/nope/lock").status_code == 404


def test_patch_nonexistent_fact_404(client):
    assert client.patch("/facts/nope", json={"value": 1}).status_code == 404


def test_search_empty_project_returns_empty(client):
    proj = client.post("/projects", json={"name": "Empty Search"}).json()
    resp = client.post("/memories/search", json={"project_id": proj["id"], "query": "anything", "top_k": 5})
    assert resp.status_code == 200
    assert resp.json() == []


def test_generate_with_empty_task_400_or_mock(client):
    proj = client.post("/projects", json={"name": "Gen Edge"}).json()
    # Empty task should be handled by planner (returns not success but orchestrator still produces draft)
    resp = client.post("/generate", json={"project_id": proj["id"], "task": "", "context": {}})
    # Our planner returns success=False for empty task, but orchestrator still runs Writer — should 200
    assert resp.status_code == 200
    data = resp.json()
    assert "draft" in data
    assert "execution_log" in data


def test_fact_version_increments_on_update(client):
    proj = client.post("/projects", json={"name": "Version bumps"}).json()
    fact = client.post("/facts", json={"project_id": proj["id"], "type": "fact", "key": "k", "value": 1, "status": "canonical"}).json()
    assert fact["version"] == 1
    # Update value — version should bump
    updated = client.patch(f"/facts/{fact['id']}", json={"value": 2}).json()
    assert updated["version"] == 2
    updated2 = client.patch(f"/facts/{fact['id']}", json={"status": "deprecated"}).json()
    assert updated2["version"] == 3


def test_document_position_ordering_preserved_via_api(client):
    proj = client.post("/projects", json={"name": "Ordering"}).json()
    pid = proj["id"]
    ch = client.post("/documents", json={"project_id": pid, "type": "chapter", "position": 0, "title": "Ch"}).json()
    s2 = client.post("/documents", json={"project_id": pid, "parent_id": ch["id"], "type": "scene", "position": 2, "title": "C"}).json()
    s0 = client.post("/documents", json={"project_id": pid, "parent_id": ch["id"], "type": "scene", "position": 0, "title": "A"}).json()
    s1 = client.post("/documents", json={"project_id": pid, "parent_id": ch["id"], "type": "scene", "position": 1, "title": "B"}).json()
    docs = client.get(f"/documents?project_id={pid}").json()
    # Filter to children of ch
    children = [d for d in docs if d["parent_id"] == ch["id"]]
    # API list is ordered by position
    titles = [d["title"] for d in children]
    assert titles == ["A", "B", "C"]


def test_context_compiler_handles_very_long_constraints(client):
    # Via generate with huge constraints — should not 500, should truncate
    proj = client.post("/projects", json={"name": "Long constraints"}).json()
    huge = "constraint " * 5000  # ~45k chars
    resp = client.post("/generate", json={"project_id": proj["id"], "task": "Write", "context": {"constraints": huge}})
    assert resp.status_code == 200
    assert resp.json()["accepted"] is True  # validator not triggered by long constraints
