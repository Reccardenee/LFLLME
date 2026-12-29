import pytest
from app.models.project import Project
from app.models.document import Document
from app.models.document_revision import DocumentRevision, content_hash
from app.models.event import Event


def test_document_revisions_and_revert(client, db_session):
    proj = Project(name="Revisions Test")
    db_session.add(proj)
    db_session.commit()

    # Create document
    create_resp = client.post(
        "/documents",
        json={"project_id": proj.id, "type": "scene", "title": "Scene 1", "content": "Original content v1"},
    )
    assert create_resp.status_code == 201
    doc_id = create_resp.json()["id"]

    # Update document to create revision 1
    upd1 = client.patch(f"/documents/{doc_id}", json={"content": "Edited content v2"})
    assert upd1.status_code == 200

    # Update document to create revision 2
    upd2 = client.patch(f"/documents/{doc_id}", json={"content": "Edited content v3"})
    assert upd2.status_code == 200

    # List revisions
    revs_resp = client.get(f"/documents/{doc_id}/revisions")
    assert revs_resp.status_code == 200
    revs = revs_resp.json()
    assert len(revs) == 2  # Two edits created two DocumentRevisions
    assert revs[0]["content"] == "Edited content v3"
    assert revs[1]["content"] == "Edited content v2"
    assert revs[0]["is_head"] is True

    # Revert to revision 1 (content v2)
    target_rev_id = revs[1]["id"]
    rev_resp = client.post(f"/documents/{doc_id}/revisions/{target_rev_id}/revert")
    assert rev_resp.status_code == 200
    assert rev_resp.json()["content"] == "Edited content v2"

    # Verify event was recorded
    ev = db_session.query(Event).filter(Event.project_id == proj.id, Event.type == "document.reverted").first()
    assert ev is not None
    assert ev.payload["reverted_from"] == target_rev_id


def test_settings_api(client):
    # GET /settings
    res = client.get("/settings")
    assert res.status_code == 200
    data = res.json()
    assert "llm_default_provider" in data
    assert "research_provider" in data

    # PATCH /settings
    patch_res = client.patch(
        "/settings",
        json={"llm_default_provider": "mock", "research_provider": "mock"},
    )
    assert patch_res.status_code == 200
    updated = patch_res.json()
    assert updated["llm_default_provider"] == "mock"
    assert updated["research_provider"] == "mock"

    # POST /settings/test
    test_res = client.post("/settings/test", json={"provider": "mock"})
    assert test_res.status_code == 200
    test_data = test_res.json()
    assert test_data["ok"] is True
    assert test_data["provider"] == "mock"
