"""Atomic transaction recovery tests for GenerationRun commit."""

import pytest
from unittest.mock import patch


def test_atomic_failure_after_event_before_revision_rolls_back(client, db_session):
    """If DocumentRevision creation fails after Event insertion, entire transaction must roll back (0 events)."""
    # Create project + doc + entities
    proj = client.post("/projects", json={"name": "AtomicFail"}).json()
    pid = proj["id"]
    doc = client.post("/documents", json={"project_id": pid, "type": "scene", "position": 0, "title": "SceneA", "content": "original content"}).json()
    ent = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Marco", "profile": {}}).json()

    # Create a GenerationRun with proposed event + draft tied to doc
    from app.models.generation_run import GenerationRun
    run = GenerationRun(
        project_id=pid,
        request={"task": "write scene", "context": {"document_id": doc["id"]}, "hash": "h1"},
        input_state_version="e0",
        state_hash="h",
        status="validated",
        draft_status="accepted",
        state_status="proposed",
        proposed_events=[{"event_type": "trust_changed", "entity_id": ent["id"], "after": 0.2, "reason": "test"}],
        draft="new draft content that should not persist on failure",
    )
    db_session.add(run)
    db_session.commit()
    db_session.refresh(run)

    from app.models.event import Event
    from app.models.document import Document
    before_events = db_session.query(Event).filter(Event.project_id == pid).count()
    doc_before = db_session.get(Document, doc["id"])
    assert doc_before.content == "original content"
    orig_head = doc_before.head_revision_id

    # Patch DocumentRevision to raise after Event has been flushed
    with patch("app.api.generation_runs.DocumentRevision", side_effect=RuntimeError("revision fail")):
        resp = client.post(f"/generation_runs/{run.id}/commit")
        # Should be 500 with rollback
        assert resp.status_code == 500
        assert "Commit failed" in resp.json()["detail"]

    # Verify 0 new events, no fact change, doc unchanged
    after_events = db_session.query(Event).filter(Event.project_id == pid).count()
    assert after_events == before_events, "atomicity violated: event leaked"

    from app.models.fact import Fact
    # No fact with trust_Marco should exist (since rolled back)
    fact = db_session.query(Fact).filter(Fact.project_id == pid, Fact.key == "trust_Marco").first()
    assert fact is None or fact.value != 0.2

    doc_after = db_session.get(Document, doc["id"])
    assert doc_after.content == "original content"
    assert doc_after.head_revision_id == orig_head

    # Run should be marked failed/rejected
    run_after = db_session.get(GenerationRun, run.id)
    assert run_after.status == "failed"
    assert run_after.state_status == "rejected"


def test_atomic_locked_fact_batch_commits_zero_events(client, db_session):
    """Batch with one locked fact should commit 0 events (all-or-nothing)."""
    proj = client.post("/projects", json={"name": "AtomicBatch"}).json()
    pid = proj["id"]
    marco = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Marco", "profile": {}}).json()
    maria = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Maria", "profile": {}}).json()

    # Create locked trust_Maria
    fact = client.post("/facts", json={"project_id": pid, "type": "fact", "key": "trust_Maria", "value": 0.8, "status": "canonical"}).json()
    client.post(f"/facts/{fact['id']}/lock")

    from app.models.generation_run import GenerationRun
    from app.models.event import Event
    before = db_session.query(Event).filter(Event.project_id == pid).count()

    run = GenerationRun(
        project_id=pid,
        request={"task": "batch", "context": {}, "hash": "batch"},
        input_state_version="e1",
        state_hash="h1",
        status="validated",
        draft_status="accepted",
        state_status="proposed",
        proposed_events=[
            {"event_type": "trust_changed", "entity_id": maria["id"], "after": 0.1},
            {"event_type": "trust_changed", "entity_id": marco["id"], "after": 0.1},
        ],
        draft="batch draft",
    )
    db_session.add(run)
    db_session.commit()
    db_session.refresh(run)

    resp = client.post(f"/generation_runs/{run.id}/commit")
    assert resp.status_code == 422
    after = db_session.query(Event).filter(Event.project_id == pid).count()
    assert after == before


def test_atomic_success_creates_revision_and_event(client, db_session):
    """Happy path: commit creates Event + DocumentRevision atomically."""
    proj = client.post("/projects", json={"name": "AtomicSuccess"}).json()
    pid = proj["id"]
    doc = client.post("/documents", json={"project_id": pid, "type": "scene", "position": 0, "title": "Sc", "content": "orig"}).json()
    ent = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Maria", "profile": {}}).json()

    from app.models.generation_run import GenerationRun
    from app.models.document_revision import DocumentRevision
    from app.models.event import Event
    run = GenerationRun(
        project_id=pid,
        request={"task": "write", "context": {"document_id": doc["id"]}, "hash": "h2"},
        input_state_version="e0",
        state_hash="h",
        status="validated",
        draft_status="accepted",
        state_status="proposed",
        proposed_events=[{"event_type": "trust_changed", "entity_id": ent["id"], "after": 0.5}],
        draft="new content for doc revision",
    )
    db_session.add(run)
    db_session.commit()
    db_session.refresh(run)

    resp = client.post(f"/generation_runs/{run.id}/commit")
    assert resp.status_code == 200
    assert resp.json()["state_status"] == "committed"

    # Verify revision created
    revs = db_session.query(DocumentRevision).filter(DocumentRevision.document_id == doc["id"]).all()
    assert len(revs) == 1
    assert revs[0].content == "new content for doc revision"
    assert revs[0].generation_run_id == run.id

    # Document head updated
    from app.models.document import Document
    doc_after = db_session.get(Document, doc["id"])
    assert doc_after.head_revision_id == revs[0].id
    assert doc_after.content == "new content for doc revision"

    # Event + fact created
    ev = db_session.query(Event).filter(Event.project_id == pid, Event.type == "trust_changed").first()
    assert ev is not None
    assert ev.payload["after"] == 0.5
    assert ev.event_metadata["authoritative_before"] is None  # new fact

    from app.models.fact import Fact
    fact = db_session.query(Fact).filter(Fact.project_id == pid, Fact.key == "trust_Maria").first()
    assert fact is not None
    assert fact.value == 0.5


def test_atomic_idempotency_and_state_version(client, db_session):
    """State version snapshot used for input_state_version must be reproducible."""
    proj = client.post("/projects", json={"name": "StateVer"}).json()
    pid = proj["id"]
    # Create fact and event to get non-empty state
    client.post("/facts", json={"project_id": pid, "type": "fact", "key": "age", "value": 34, "status": "canonical"})
    r = client.post("/generate", json={"project_id": pid, "task": "Write scene", "context": {}, "max_iterations": 1},
                    headers={"Idempotency-Key": "idem-test-123"})
    assert r.status_code == 200
    data = r.json()
    assert "input_state_version" in data and data["input_state_version"].startswith("e")
    assert "prompt_hash" in data
    # Second call same key+same body -> same run_id
    r2 = client.post("/generate", json={"project_id": pid, "task": "Write scene", "context": {}, "max_iterations": 1},
                     headers={"Idempotency-Key": "idem-test-123"})
    assert r2.json()["run_id"] == data["run_id"]


def test_generation_draft_without_events_can_commit_to_document(client):
    project = client.post("/projects", json={"name": "Draft Only"}).json()
    pid = project["id"]
    doc = client.post("/documents", json={"project_id": pid, "type": "scene", "title": "Scene 1", "content": "original"}).json()
    # Use sync generation with a context document target; the deterministic mock may produce no events.
    resp = client.post("/generate", json={"project_id": pid, "task": "Write a paragraph", "context": {"document_id": doc["id"]}})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    if not data.get("proposed_events"):
        run_id = data.get("run_id")
        commit = client.post(f"/generation_runs/{run_id}/commit")
        assert commit.status_code == 200, commit.text
        saved = client.get(f"/documents/{doc['id']}").json()
        assert saved["content"] == data["draft"]
