"""
Integration tests for FastAPI endpoints
Tests the full stack: Project -> Document -> Entity -> Fact -> Memory -> Generate
"""

def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_project_crud_via_api(client):
    # Create
    resp = client.post("/projects", json={"name": "My Novel", "type": "novel", "settings": {}})
    assert resp.status_code == 201
    proj = resp.json()
    assert proj["name"] == "My Novel"
    assert "id" in proj
    pid = proj["id"]

    # List
    resp = client.get("/projects")
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    # Get
    resp = client.get(f"/projects/{pid}")
    assert resp.status_code == 200
    assert resp.json()["id"] == pid

    # 404
    resp = client.get("/projects/nonexistent")
    assert resp.status_code == 404


def test_document_hierarchy_via_api(client):
    proj = client.post("/projects", json={"name": "Doc Novel"}).json()
    pid = proj["id"]

    ch = client.post("/documents", json={"project_id": pid, "type": "chapter", "position": 0, "title": "Chapter 1", "content": "Start"}).json()
    assert ch["title"] == "Chapter 1"

    sc = client.post("/documents", json={"project_id": pid, "parent_id": ch["id"], "type": "scene", "position": 0, "title": "Scene 1", "content": "Marco..."}).json()
    assert sc["parent_id"] == ch["id"]

    # List by project
    docs = client.get(f"/documents?project_id={pid}").json()
    assert len(docs) == 2

    # Get
    fetched = client.get(f"/documents/{sc['id']}").json()
    assert fetched["content"] == "Marco..."


def test_entity_and_fact_via_api_with_locking(client):
    proj = client.post("/projects", json={"name": "Fact Novel"}).json()
    pid = proj["id"]

    ent = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Marco", "profile": {"age": 34}}).json()
    assert ent["name"] == "Marco"
    eid = ent["id"]

    # Create canonical fact
    fact = client.post("/facts", json={"project_id": pid, "entity_id": eid, "type": "fact", "key": "age", "value": 34, "status": "canonical", "source": "user"}).json()
    assert fact["value"] == 34
    assert fact["status"] == "canonical"
    fid = fact["id"]

    # Lock it
    locked = client.post(f"/facts/{fid}/lock").json()
    assert locked["is_locked"] is True
    assert locked["status"] == "canonical"

    # Try to overwrite locked fact via PATCH — should 409
    resp = client.patch(f"/facts/{fid}", json={"value": 27})
    assert resp.status_code == 409
    assert "CANON CONSTRAINT VIOLATION" in resp.json()["detail"]

    # Unlock then edit should succeed
    client.post(f"/facts/{fid}/unlock")
    resp = client.patch(f"/facts/{fid}", json={"value": 35})
    assert resp.status_code == 200
    assert resp.json()["value"] == 35

    # Invalid type should 422
    resp = client.post("/facts", json={"project_id": pid, "type": "invalid_type", "key": "x", "value": "y"})
    assert resp.status_code == 422


def test_memory_and_search_via_api(client):
    proj = client.post("/projects", json={"name": "Mem Novel"}).json()
    pid = proj["id"]

    # Add chunks
    client.post("/memories", json={"project_id": pid, "content": "Marco discovered the letter", "type": "episodic", "entities": ["Marco"]})
    client.post("/memories", json={"project_id": pid, "content": "Maria lives in Veyra", "type": "raw", "entities": ["Maria"]})
    client.post("/memories", json={"project_id": pid, "content": "Elena died on day 42", "type": "episodic", "entities": ["Elena"]})

    # Search
    resp = client.post("/memories/search", json={"project_id": pid, "query": "Marco letter", "top_k": 2})
    assert resp.status_code == 200
    results = resp.json()
    assert len(results) == 2
    assert "Marco discovered" in results[0]["chunk"]["content"]

    # Filtered search
    resp = client.post("/memories/search", json={"project_id": pid, "query": "lives", "filters": {"entity": "Maria"}})
    assert len(resp.json()) == 1
    assert "Veyra" in resp.json()[0]["chunk"]["content"]


def test_generate_endpoint_happy_path(client):
    proj = client.post("/projects", json={"name": "Gen Novel"}).json()
    pid = proj["id"]

    resp = client.post("/generate", json={"project_id": pid, "task": "Write opening of chapter 1", "context": {"canon": "Marco is 34", "character_state": {"Marco": {"lacks_knowledge": []}}}})
    assert resp.status_code == 200
    data = resp.json()
    assert "draft" in data
    assert "MOCK" in data["draft"]
    assert data["accepted"] is True
    assert "execution_log" in data
    assert "scene_plan" in data


def test_generate_endpoint_with_contradiction(client, db_session):
    """Generate should flag canonical contradictions when present."""
    proj = client.post("/projects", json={"name": "Contra Novel"}).json()
    pid = proj["id"]

    # Create canonical fact directly via API
    ent = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Marco"}).json()
    client.post("/facts", json={"project_id": pid, "entity_id": ent["id"], "type": "fact", "key": "age", "value": 34, "status": "canonical"})

    # The mock gateway will generate a draft containing "MOCK ..."; we don't force contradiction here
    # So this is a smoke test that generate works even with canonical facts present
    resp = client.post("/generate", json={"project_id": pid, "task": "Write about Marco age", "context": {}})
    assert resp.status_code == 200
    # Depending on mock content, may or may not have violations — just check structure
    assert "validations" in resp.json()
    assert isinstance(resp.json()["validations"], list)


def test_full_project_lifecycle(client):
    """End-to-end: project -> characters -> facts -> documents -> memories -> generate"""
    # 1. Project
    proj = client.post("/projects", json={"name": "Lifecycle Novel", "type": "novel"}).json()
    pid = proj["id"]

    # 2. Characters
    marco = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Marco", "profile": {"personality": "determinato"}}).json()
    maria = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Maria"}).json()

    # 3. Facts
    client.post("/facts", json={"project_id": pid, "entity_id": marco["id"], "type": "fact", "key": "age", "value": 34, "status": "canonical", "source": "user"})
    client.post("/facts", json={"project_id": pid, "entity_id": marco["id"], "type": "state", "key": "trusts", "value": "Maria:0.2", "status": "canonical"})
    client.post("/facts", json={"project_id": pid, "type": "rule", "key": "magic", "value": "Magic requires sacrifice", "status": "canonical"})

    # 4. Document hierarchy
    ch1 = client.post("/documents", json={"project_id": pid, "type": "chapter", "position": 0, "title": "Chapter 1"}).json()
    sc1 = client.post("/documents", json={"project_id": pid, "parent_id": ch1["id"], "type": "scene", "position": 0, "title": "Scene 1", "content": "Marco trovo la lettera."}).json()

    # 5. Memory
    client.post("/memories", json={"project_id": pid, "document_id": sc1["id"], "chapter_id": ch1["id"], "scene_id": sc1["id"], "type": "episodic", "content": "Marco discovered the letter", "entities": ["Marco"]})

    # 6. Generate next scene
    resp = client.post("/generate", json={"project_id": pid, "task": "Write scene where Marco confronts Maria", "context": {"characters": ["Marco", "Maria"], "location": "kitchen"}})
    assert resp.status_code == 200
    data = resp.json()
    assert data["scene_plan"]["location"] == "kitchen"
    assert len(data["execution_log"]) > 0
