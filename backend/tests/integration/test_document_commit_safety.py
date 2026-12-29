import pytest

from app.models.generation_run import GenerationRun


@pytest.fixture
def scene_run(client):
    project = client.post("/projects", json={"name": "Revision test"}).json()
    scene = client.post("/documents", json={
        "project_id": project["id"], "type": "scene", "title": "Scene", "content": "Original",
    }).json()
    run = client.post("/generate", json={
        "project_id": project["id"], "task": "Write about the lantern", "context": {"document_id": scene["id"]},
    }).json()
    assert run["draft"] and not run["proposed_events"]
    return scene, run


def test_stale_prose_only_commit_preserves_newer_edit(client, scene_run):
    scene, run = scene_run
    document = f"/documents/{scene['id']}"
    assert client.patch(document, json={"content": "Newer human prose"}).status_code == 200
    commit = f"/generation_runs/{run['run_id']}/commit"
    response = client.post(commit)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] in {"STALE_GENERATION", "STALE_DOCUMENT"}
    assert client.get(document).json()["content"] == "Newer human prose"
    assert client.post(commit + "?force=true").status_code == 200
    assert client.get(document).json()["content"] == run["draft"]


def test_flagged_run_requires_explicit_review_override(client, db_session, scene_run):
    scene, result = scene_run
    run = db_session.get(GenerationRun, result["run_id"])
    run.accepted = False
    run.draft_status = "revision_required"
    db_session.commit()
    commit = f"/generation_runs/{run.id}/commit"
    response = client.post(commit + "?force=true")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "REVISION_REQUIRED"
    assert client.get(f"/documents/{scene['id']}").json()["content"] == "Original"
    assert client.post(commit, json={"allow_flagged": True}).status_code == 200


def test_document_autosave_checks_expected_revision(client, scene_run):
    scene, _ = scene_run
    document = f"/documents/{scene['id']}"
    saved = client.patch(document, json={"content": "Newer edit", "expected_head_revision_id": None})
    assert saved.status_code == 200
    assert saved.json()["head_revision_id"]
    stale = client.patch(document, json={"content": "Earlier edit", "expected_head_revision_id": None})
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "STALE_DOCUMENT"
    assert client.get(document).json()["content"] == "Newer edit"
