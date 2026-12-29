"""
Tests for import API (E packaging)
"""

def test_import_creates_hierarchy(client):
    proj = client.post("/projects", json={"name": "ImportTest"}).json()
    pid = proj["id"]
    # Existing doc to ensure overwrite=False keeps it
    existing = client.post("/documents", json={"project_id": pid, "type": "chapter", "position": 0, "title": "Existing"}).json()

    payload = {
        "documents": [
            {"id": "old_ch1", "type": "chapter", "position": 1, "title": "Imported Ch1", "content": "Content"},
            {"id": "old_sc1", "type": "scene", "position": 0, "title": "Imported Scene", "content": "Scene content", "parent_id": "old_ch1"},
        ],
        "entities": [{"type": "character", "name": "ImportedChar", "profile": {}}],
        "facts": [{"type": "fact", "key": "imported_key", "value": "imported_val", "status": "canonical"}],
    }
    r = client.post(f"/projects/{pid}/import", json=payload).json()
    assert r["created"]["documents"] == 2
    assert r["created"]["entities"] == 1
    assert r["created"]["facts"] == 1

    # Verify hierarchy preserved (scene parent should be new ch id, not old)
    docs = client.get(f"/documents?project_id={pid}").json()
    assert len(docs) == 3  # existing + 2 imported
    imported_ch = next(d for d in docs if d["title"] == "Imported Ch1")
    imported_sc = next(d for d in docs if d["title"] == "Imported Scene")
    assert imported_sc["parent_id"] == imported_ch["id"]

    # Verify entity and fact
    ents = client.get(f"/entities?project_id={pid}").json()
    assert any(e["name"] == "ImportedChar" for e in ents)
    facts = client.get(f"/facts?project_id={pid}").json()
    assert any(f["key"] == "imported_key" for f in facts)


def test_import_overwrite_clears_existing(client):
    proj = client.post("/projects", json={"name": "ImportOverwrite"}).json()
    pid = proj["id"]
    client.post("/documents", json={"project_id": pid, "type": "chapter", "position": 0, "title": "ToBeDeleted"}).json()
    client.post("/entities", json={"project_id": pid, "type": "character", "name": "ToBeDeleted"}).json()

    payload = {
        "documents": [{"type": "chapter", "position": 0, "title": "New Ch"}],
        "entities": [],
        "facts": [],
        "overwrite": True,
    }
    r = client.post(f"/projects/{pid}/import", json=payload).json()
    assert r["overwrite"] is True
    assert r["created"]["documents"] == 1
    docs = client.get(f"/documents?project_id={pid}").json()
    assert len(docs) == 1
    assert docs[0]["title"] == "New Ch"
    ents = client.get(f"/entities?project_id={pid}").json()
    assert len(ents) == 0


def test_import_empty_payload(client):
    proj = client.post("/projects", json={"name": "ImportEmpty"}).json()
    r = client.post(f"/projects/{proj['id']}/import", json={"documents": [], "entities": [], "facts": []}).json()
    assert r["created"] == {"documents": 0, "entities": 0, "facts": 0}


def test_import_404(client):
    assert client.post("/projects/nope/import", json={"documents": []}).status_code == 404


def test_import_export_roundtrip(client):
    # Create project, export, import into new project
    p1 = client.post("/projects", json={"name": "Roundtrip"}).json()
    ch = client.post("/documents", json={"project_id": p1["id"], "type": "chapter", "position": 0, "title": "Ch", "content": "Content"}).json()
    ent = client.post("/entities", json={"project_id": p1["id"], "type": "character", "name": "Hero"}).json()
    client.post("/facts", json={"project_id": p1["id"], "entity_id": ent["id"], "type": "fact", "key": "age", "value": 30, "status": "canonical"}).json()

    exported = client.get(f"/projects/{p1['id']}/export?format=json").json()
    p2 = client.post("/projects", json={"name": "Roundtrip2"}).json()
    r = client.post(f"/projects/{p2['id']}/import", json={"documents": exported["documents"], "entities": exported["entities"], "facts": exported["facts"]}).json()
    assert r["created"]["documents"] == 1
    assert r["created"]["entities"] == 1
    assert r["created"]["facts"] == 1

    # Verify second project has same structure
    docs2 = client.get(f"/documents?project_id={p2['id']}").json()
    assert len(docs2) == 1
    assert docs2[0]["title"] == "Ch"


def test_import_file_txt_creates_book_structure(client):
    project = client.post("/projects", json={"name": "File Import"}).json()
    pid = project["id"]
    content = b"# My Book\n\nChapter 1\n\nMarco entered the room.\n\nChapter 2\n\nMaria followed him."
    files = {"file": ("book.txt", content, "text/plain")}
    resp = client.post(f"/projects/{pid}/import-file?sync=true", files=files)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["format"] == "txt"
    docs = client.get(f"/documents?project_id={pid}").json()
    assert any(d["type"] == "chapter" for d in docs)
    assert any(d["type"] == "scene" for d in docs)
    assert any(d["type"] == "paragraph" for d in docs)


def test_document_update_persists_revision_and_content(client):
    project = client.post("/projects", json={"name": "Editor Save"}).json()
    pid = project["id"]
    doc = client.post("/documents", json={"project_id": pid, "type": "scene", "title": "Scene 1", "content": "old"}).json()
    resp = client.patch(f"/documents/{doc['id']}", json={"content": "new paragraph"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["content"] == "new paragraph"
    fetched = client.get(f"/documents/{doc['id']}").json()
    assert fetched["content"] == "new paragraph"
    assert fetched["head_revision_id"]
