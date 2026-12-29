"""
Tests for E Export API: JSON and Markdown
"""

def test_export_json(client):
    proj = client.post("/projects", json={"name": "ExportJSON"}).json()
    pid = proj["id"]
    # Create docs hierarchy
    ch = client.post("/documents", json={"project_id": pid, "type": "chapter", "position": 0, "title": "Chapter 1", "content": "Intro content"}).json()
    sc = client.post("/documents", json={"project_id": pid, "parent_id": ch["id"], "type": "scene", "position": 0, "title": "Scene 1", "content": "Marco found letter"}).json()
    ent = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Marco"}).json()
    fact = client.post("/facts", json={"project_id": pid, "entity_id": ent["id"], "type": "fact", "key": "age", "value": 34, "status": "canonical", "is_locked": True}).json()

    r = client.get(f"/projects/{pid}/export?format=json")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    data = r.json()
    assert data["project"]["name"] == "ExportJSON"
    assert len(data["documents"]) == 2
    assert len(data["entities"]) == 1
    assert len(data["facts"]) == 1
    assert data["facts"][0]["value"] == 34
    assert data["facts"][0]["is_locked"] is True
    # Header check
    assert "attachment" in r.headers["content-disposition"]


def test_export_markdown(client):
    proj = client.post("/projects", json={"name": "ExportMD"}).json()
    pid = proj["id"]
    ch = client.post("/documents", json={"project_id": pid, "type": "chapter", "position": 0, "title": "Chapter 1 — The Letter", "content": "Marco entered kitchen."}).json()
    client.post("/documents", json={"project_id": pid, "parent_id": ch["id"], "type": "scene", "position": 0, "title": "Scene 1", "content": "He found letter."}).json()
    ent = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Marco"}).json()
    client.post("/facts", json={"project_id": pid, "entity_id": ent["id"], "type": "fact", "key": "age", "value": 34, "status": "canonical", "is_locked": True}).json()
    client.post("/facts", json={"project_id": pid, "type": "rule", "key": "magic", "value": "Magic requires sacrifice", "status": "canonical"}).json()

    r = client.get(f"/projects/{pid}/export?format=md")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/markdown")
    text = r.text
    assert "# ExportMD" in text
    assert "Chapter 1 — The Letter" in text
    assert "Marco entered kitchen." in text
    assert "Marco" in text
    assert "age: 34" in text or "age: 34" in text.lower() or "34" in text
    assert "🔒" in text
    # Also test markdown alias
    r2 = client.get(f"/projects/{pid}/export?format=markdown")
    assert r2.status_code == 200
    assert r2.text == text


def test_export_404(client):
    assert client.get("/projects/nonexistent/export?format=json").status_code == 404


def test_export_invalid_format_422(client):
    proj = client.post("/projects", json={"name": "BadFormat"}).json()
    assert client.get(f"/projects/{proj['id']}/export?format=pdf").status_code == 422


def test_export_empty_project(client):
    proj = client.post("/projects", json={"name": "EmptyExport"}).json()
    pid = proj["id"]
    r_json = client.get(f"/projects/{pid}/export?format=json").json()
    assert r_json["documents"] == []
    assert r_json["entities"] == []
    assert r_json["facts"] == []

    r_md = client.get(f"/projects/{pid}/export?format=md")
    assert r_md.status_code == 200
    assert "# EmptyExport" in r_md.text
