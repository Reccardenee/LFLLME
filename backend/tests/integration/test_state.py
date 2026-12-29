"""
Tests for B1 Event sourcing: state + replay LFLLME.txt:1218
"""

def test_project_state_aggregates_all(client):
    proj = client.post("/projects", json={"name": "StateTest"}).json()
    pid = proj["id"]

    # Create docs, entities, facts, relationships, events, style, version
    doc = client.post("/documents", json={"project_id": pid, "type": "chapter", "position": 0, "title": "Ch1"}).json()
    ent = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Marco"}).json()
    fact = client.post("/facts", json={"project_id": pid, "entity_id": ent["id"], "type": "fact", "key": "age", "value": 34, "status": "canonical"}).json()
    # Relationship needs target
    maria = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Maria"}).json()
    rel = client.post("/relationships", json={"project_id": pid, "source_entity_id": ent["id"], "target_entity_id": maria["id"], "relation": "trusts"}).json()
    ev = client.post("/events", json={"project_id": pid, "type": "relationship_changed", "timestamp": "chapter_5", "participants": [ent["id"]], "effects": {"trust": {"before": 0.8, "after": 0.2}}}).json()
    client.post("/styles", json={"project_id": pid, "profile": {"pov": "third"}}).json()
    client.post("/versions", json={"project_id": pid, "branch": "main", "snapshot": {"ch": 1}}).json()

    state = client.get(f"/projects/{pid}/state").json()
    assert state["project"]["id"] == pid
    assert state["stats"]["documents"] == 1
    assert state["stats"]["entities"] == 2
    # Phase 1: events now project to facts — trust event creates fact "trust" in addition to age fact
    assert state["stats"]["facts"] == 2
    assert state["stats"]["relationships"] == 1
    # Phase 1: fact creations also emit events (fact_created audit) — so events >=1 (trust event + audit)
    assert state["stats"]["events"] >= 1
    assert state["stats"]["versions"] == 1
    assert state["style"]["profile"]["pov"] == "third"
    assert len(state["documents"]) == 1
    assert len(state["entities"]) == 2


def test_state_404(client):
    assert client.get("/projects/nope/state").status_code == 404
    assert client.post("/projects/nope/replay", json={}).status_code == 404


def test_replay_up_to_count(client):
    proj = client.post("/projects", json={"name": "ReplayCount"}).json()
    pid = proj["id"]
    e1 = client.post("/events", json={"project_id": pid, "type": "fact_added", "timestamp": "chapter_1", "effects": {"a": 1}}).json()
    e2 = client.post("/events", json={"project_id": pid, "type": "fact_added", "timestamp": "chapter_5", "effects": {"b": 2}}).json()
    e3 = client.post("/events", json={"project_id": pid, "type": "fact_added", "timestamp": "chapter_10", "effects": {"c": 3}}).json()

    # Up to 2 events
    r = client.post(f"/projects/{pid}/replay", json={"up_to": 2}).json()
    assert r["replayed"] == 2
    assert len(r["events"]) == 2
    assert r["snapshot"]["facts"]["a"] == 1
    assert r["snapshot"]["facts"]["b"] == 2
    assert "c" not in r["snapshot"]["facts"]

    # Up to all
    r_all = client.post(f"/projects/{pid}/replay", json={}).json()
    assert r_all["replayed"] == 3
    assert "c" in r_all["snapshot"]["facts"]

    # Up to by event_id
    r_id = client.post(f"/projects/{pid}/replay", json={"up_to": e2["id"]}).json()
    assert r_id["replayed"] == 2
    assert r_id["events"][-1]["id"] == e2["id"]


def test_replay_up_to_timestamp(client):
    proj = client.post("/projects", json={"name": "ReplayTS"}).json()
    pid = proj["id"]
    client.post("/events", json={"project_id": pid, "type": "x", "timestamp": "chapter_1", "effects": {"v": 1}}).json()
    client.post("/events", json={"project_id": pid, "type": "x", "timestamp": "chapter_5", "effects": {"v": 2}}).json()
    client.post("/events", json={"project_id": pid, "type": "x", "timestamp": "chapter_12", "effects": {"v": 3}}).json()
    client.post("/events", json={"project_id": pid, "type": "x", "timestamp": "chapter_20", "effects": {"v": 4}}).json()

    # At chapter_10 should include first two, not later
    r = client.post(f"/projects/{pid}/replay", json={"up_to": "chapter_10"}).json()
    assert r["replayed"] == 2
    assert r["snapshot"]["facts"]["v"] == 2

    # At chapter_20 should include all
    r_all = client.post(f"/projects/{pid}/replay", json={"up_to": "chapter_20"}).json()
    assert r_all["replayed"] == 4
    assert r_all["snapshot"]["facts"]["v"] == 4


def test_replay_folds_effects_with_before_after(client):
    proj = client.post("/projects", json={"name": "Fold"}).json()
    pid = proj["id"]
    # Trust transition LFLLME.txt:850
    client.post("/events", json={"project_id": pid, "type": "relationship_changed", "timestamp": "day_42", "effects": {"trust_Maria": {"before": 0.8, "after": 0.2}}}).json()
    client.post("/events", json={"project_id": pid, "type": "relationship_changed", "timestamp": "day_45", "effects": {"trust_Maria": {"before": 0.2, "after": 0.5}}}).json()

    r = client.post(f"/projects/{pid}/replay", json={}).json()
    assert r["snapshot"]["facts"]["trust_Maria"] == 0.5
    assert r["replayed"] == 2
