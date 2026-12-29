"""
Tests for advanced agents: long-horizon outline, research, multi-doc links
"""

def test_outline_generate_and_persist(client):
    proj = client.post("/projects", json={"name": "OutlineTest"}).json()
    pid = proj["id"]
    # Create one existing chapter to test existing count
    client.post("/documents", json={"project_id": pid, "type": "chapter", "position": 0, "title": "Chapter 1"}).json()

    # Generate outline without persist (dry run)
    r = client.post(f"/projects/{pid}/outline", json={"target_chapters": 5, "premise": "A quest for truth", "open_threads": ["Who killed Elena?"], "persist": False}).json()
    assert r["existing_chapters"] == 1
    assert r["target_chapters"] == 5
    assert r["generated"] == 4  # 5-1
    assert len(r["plans"]) == 4
    assert r["persisted"] is False
    assert r["created_ids"] == []
    # Check plan structure
    assert "title" in r["plans"][0]
    assert "scenes" in r["plans"][0]
    assert len(r["plans"][0]["scenes"]) == 3

    # Now persist
    r2 = client.post(f"/projects/{pid}/outline", json={"target_chapters": 6, "open_threads": ["Thread A", "Thread B"], "persist": True}).json()
    assert r2["persisted"] is True
    assert len(r2["created_ids"]) == 5 * 4  # 5 chapters * (1 ch + 3 scenes) = 20? Actually target 6, existing 1 => 5 new *4 =20
    # Verify via GET outline
    outline = client.get(f"/projects/{pid}/outline").json()
    assert outline["total_chapters"] == 6
    assert len(outline["chapters"]) == 6
    # First chapter should be original, second should be generated
    assert outline["chapters"][0]["chapter"]["title"] == "Chapter 1"
    assert outline["chapters"][1]["chapter"]["title"].startswith("Chapter 2")


def test_outline_with_premise_llm(client):
    proj = client.post("/projects", json={"name": "OutlineLLM"}).json()
    pid = proj["id"]
    r = client.post(f"/projects/{pid}/outline", json={"target_chapters": 3, "premise": "Mystery in Veyra", "persist": False}).json()
    assert r["generated"] == 3
    # All titles should contain premise keyword or default
    assert all("Chapter" in p["title"] for p in r["plans"])


def test_outline_404(client):
    assert client.post("/projects/nope/outline", json={"target_chapters": 5}).status_code == 404
    assert client.get("/projects/nope/outline").status_code == 404


def test_research_creates_proposed_facts(client, monkeypatch):
    monkeypatch.setattr("app.config.settings.research_provider", "mock", raising=False)
    proj = client.post("/projects", json={"name": "ResearchTest"}).json()
    pid = proj["id"]
    r = client.post("/research", json={"project_id": pid, "query": "Elena motive", "top_k": 2}).json()
    assert r["query"] == "Elena motive"
    assert r["count"] == 2
    assert len(r["findings"]) == 2
    assert len(r["facts_created"]) == 2

    # Facts should be proposed
    facts = client.get(f"/facts?project_id={pid}&status=proposed").json()
    assert len(facts) >= 2
    assert any("research" in f["key"] for f in facts)
    assert all(f["source"] == "research_agent" for f in facts if "research" in f["key"])

    # List research facts
    rf = client.get(f"/research?project_id={pid}").json()
    assert len(rf) == 2
    assert rf[0]["provenance"]["research_query"] == "Elena motive"

    # Also creates memories for retrieval
    search = client.post("/memories/search", json={"project_id": pid, "query": "Elena motive"}).json()
    assert any("Research:" in c["chunk"]["content"] for c in search)


def test_research_default_top_k(client, monkeypatch):
    monkeypatch.setattr("app.config.settings.research_provider", "mock", raising=False)
    proj = client.post("/projects", json={"name": "ResearchDefault"}).json()
    r = client.post("/research", json={"project_id": proj["id"], "query": "test"}).json()
    assert r["count"] == 3  # default top_k=3


def test_document_links_multi_doc(client):
    # Two projects with docs
    p1 = client.post("/projects", json={"name": "LinkP1"}).json()
    p2 = client.post("/projects", json={"name": "LinkP2"}).json()
    d1 = client.post("/documents", json={"project_id": p1["id"], "type": "chapter", "position": 0, "title": "Ch1 P1"}).json()
    d2 = client.post("/documents", json={"project_id": p2["id"], "type": "chapter", "position": 0, "title": "Ch1 P2"}).json()

    # Create link P1->P2
    link = client.post("/links", json={
        "source_project_id": p1["id"], "source_document_id": d1["id"],
        "target_project_id": p2["id"], "target_document_id": d2["id"],
        "relation": "continues"
    }).json()
    assert link["relation"] == "continues"
    assert link["source_document_id"] == d1["id"]

    # List by project
    by_p1 = client.get(f"/links?project_id={p1['id']}").json()
    assert len(by_p1) == 1
    by_p2 = client.get(f"/links?project_id={p2['id']}").json()
    assert len(by_p2) == 1  # link appears for both sides via OR
    by_doc = client.get(f"/links?document_id={d1['id']}").json()
    assert len(by_doc) == 1

    # Get single
    fetched = client.get(f"/links/{link['id']}").json()
    assert fetched["id"] == link["id"]

    # Delete
    assert client.delete(f"/links/{link['id']}").status_code == 204
    assert client.get(f"/links?project_id={p1['id']}").json() == []
    assert client.get(f"/links/nonexistent").status_code == 404


def test_document_links_validation(client):
    p1 = client.post("/projects", json={"name": "LinkVal"}).json()
    p2 = client.post("/projects", json={"name": "LinkVal2"}).json()
    d1 = client.post("/documents", json={"project_id": p1["id"], "type": "chapter", "position": 0, "title": "Ch"}).json()
    # Try to link with mismatched project/doc
    # doc belongs to p1 but we claim source_project is p2 => 422
    d2 = client.post("/documents", json={"project_id": p2["id"], "type": "chapter", "position": 0, "title": "Ch2"}).json()
    r = client.post("/links", json={
        "source_project_id": p2["id"], "source_document_id": d1["id"],
        "target_project_id": p2["id"], "target_document_id": d2["id"]
    })
    assert r.status_code == 422
    assert "does not belong" in r.json()["detail"]

    # Nonexistent doc => 404
    assert client.post("/links", json={
        "source_project_id": p1["id"], "source_document_id": "nope",
        "target_project_id": p2["id"], "target_document_id": d2["id"]
    }).status_code == 404
