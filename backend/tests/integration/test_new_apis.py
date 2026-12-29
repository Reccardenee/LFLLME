"""
Tests for new Phase A APIs: styles, versions, relationships/graph, events
"""

def test_style_crud_and_analyze(client):
    proj = client.post("/projects", json={"name": "StyleAPI"}).json()
    pid = proj["id"]

    # Create
    s = client.post("/styles", json={"project_id": pid, "profile": {"pov": "close third", "avg_sentence_length": 14}, "examples": ["He walked."], "metrics": {"lex": 0.7}}).json()
    assert s["profile"]["pov"] == "close third"
    assert s["project_id"] == pid

    # Duplicate should 409
    assert client.post("/styles", json={"project_id": pid, "profile": {}}).status_code == 409

    # Get
    fetched = client.get(f"/styles/{pid}").json()
    assert fetched["profile"]["avg_sentence_length"] == 14

    # Update
    upd = client.put(f"/styles/{pid}", json={"profile": {"pov": "first person", "avg_sentence_length": 10}}).json()
    assert upd["profile"]["pov"] == "first person"

    # Analyze — no drift (avg ~10.5 vs canonical 10 => within 50%)
    a = client.post(f"/styles/{pid}/analyze", json={"draft": "He walked slowly into the kitchen and saw the letter on the table. She waited silently by the window, watching him hesitate."}).json()
    assert a["drift"] is False
    assert a["canonical_len"] == 10

    # Analyze — drift
    long = " ".join(["word"] * 30) + ". " + " ".join(["word"] * 30) + "."
    a2 = client.post(f"/styles/{pid}/analyze", json={"draft": long}).json()
    assert a2["drift"] is True
    assert a2["drift_severity"] == "low"

    # Delete and 404
    assert client.delete(f"/styles/{pid}").status_code == 204
    assert client.get(f"/styles/{pid}").status_code == 404


def test_version_branching_api(client):
    proj = client.post("/projects", json={"name": "VersionAPI"}).json()
    pid = proj["id"]

    v1 = client.post("/versions", json={"project_id": pid, "branch": "main", "snapshot": {"ch": 1}, "message": "init"}).json()
    assert v1["version_number"] == 1
    assert v1["branch"] == "main"

    v2 = client.post("/versions", json={"project_id": pid, "branch": "main", "snapshot": {"ch": 2}, "parent_version_id": v1["id"]}).json()
    assert v2["version_number"] == 2
    assert v2["parent_version_id"] == v1["id"]

    # Branch A from v1
    ba1 = client.post("/versions", json={"project_id": pid, "branch": "branch-A", "snapshot": {"alt": True}, "parent_version_id": v1["id"]}).json()
    assert ba1["branch"] == "branch-A"
    assert ba1["version_number"] == 1  # first on branch
    ba2 = client.post("/versions", json={"project_id": pid, "branch": "branch-A", "snapshot": {"alt2": True}, "parent_version_id": ba1["id"]}).json()
    assert ba2["version_number"] == 2

    # List
    main_list = client.get(f"/versions?project_id={pid}&branch=main").json()
    assert len(main_list) == 2
    all_list = client.get(f"/versions?project_id={pid}").json()
    assert len(all_list) == 4

    # Head
    head = client.get(f"/versions/branch/{pid}/main/head").json()
    assert head["id"] == v2["id"]
    head_a = client.get(f"/versions/branch/{pid}/branch-A/head").json()
    assert head_a["id"] == ba2["id"]

    # Get single
    assert client.get(f"/versions/{v1['id']}").json()["id"] == v1["id"]
    assert client.get("/versions/nonexistent").status_code == 404

    # Invalid parent
    assert client.post("/versions", json={"project_id": pid, "parent_version_id": "nope"}).status_code == 404


def test_relationship_and_graph_and_temporal(client):
    proj = client.post("/projects", json={"name": "GraphAPI"}).json()
    pid = proj["id"]
    marco = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Marco"}).json()
    maria = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Maria"}).json()
    veyra = client.post("/entities", json={"project_id": pid, "type": "location", "name": "Veyra"}).json()

    # Create temporal relationships LFLLME.txt:402
    r1 = client.post("/relationships", json={"project_id": pid, "source_entity_id": marco["id"], "target_entity_id": maria["id"], "relation": "trusts", "valid_from": "chapter_1", "valid_to": "chapter_12"}).json()
    r2 = client.post("/relationships", json={"project_id": pid, "source_entity_id": marco["id"], "target_entity_id": maria["id"], "relation": "distrusts", "valid_from": "chapter_13"}).json()
    r3 = client.post("/relationships", json={"project_id": pid, "source_entity_id": marco["id"], "target_entity_id": veyra["id"], "relation": "lives_in"}).json()
    assert r1["valid_to"] == "chapter_12"
    assert r2["valid_from"] == "chapter_13"

    # Invalid entities
    assert client.post("/relationships", json={"project_id": pid, "source_entity_id": "nope", "target_entity_id": maria["id"], "relation": "knows"}).status_code == 404

    # List filter
    trusts = client.get(f"/relationships?project_id={pid}&relation=trusts").json()
    assert len(trusts) == 1
    from_marco = client.get(f"/relationships?project_id={pid}&source_entity_id={marco['id']}").json()
    assert len(from_marco) == 3

    # Temporal filter: at chapter_5 should see trusts, not distrusts
    at5 = client.get(f"/relationships?project_id={pid}&at=chapter_5").json()
    assert any(r["relation"] == "trusts" for r in at5)
    assert not any(r["relation"] == "distrusts" for r in at5)
    # at chapter_15 should see distrusts, not trusts
    at15 = client.get(f"/relationships?project_id={pid}&at=chapter_15").json()
    assert any(r["relation"] == "distrusts" for r in at15)
    assert not any(r["relation"] == "trusts" for r in at15)

    # Graph BFS depth 1 from Marco
    graph = client.get(f"/relationships/graph?project_id={pid}&entity_id={marco['id']}&depth=1").json()
    assert len(graph["nodes"]) == 3  # Marco, Maria, Veyra
    assert len(graph["edges"]) == 3

    # Project-wide graph without entity_id (empty-tolerant, no 422)
    wide = client.get(f"/relationships/graph?project_id={pid}&depth=1")
    assert wide.status_code == 200
    wide = wide.json()
    assert len(wide["nodes"]) == 3
    assert len(wide["edges"]) == 3
    assert wide["center"] is None

    # Graph at temporal point
    g_at5 = client.get(f"/relationships/graph?project_id={pid}&entity_id={marco['id']}&depth=1&at=chapter_5").json()
    assert len([e for e in g_at5["edges"] if e["relation"] == "distrusts"]) == 0
    g_at15 = client.get(f"/relationships/graph?project_id={pid}&entity_id={marco['id']}&depth=1&at=chapter_15").json()
    assert len([e for e in g_at15["edges"] if e["relation"] == "trusts"]) == 0

    # Delete
    assert client.delete(f"/relationships/{r3['id']}").status_code == 204
    assert len(client.get(f"/relationships?project_id={pid}").json()) == 2
    assert client.delete("/relationships/nope").status_code == 404


def test_graph_empty_project_returns_empty_not_422(client):
    proj = client.post("/projects", json={"name": "EmptyGraph"}).json()
    resp = client.get(f"/relationships/graph?project_id={proj['id']}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["nodes"] == [] and body["edges"] == []


def test_event_api(client):
    proj = client.post("/projects", json={"name": "EventAPI"}).json()
    pid = proj["id"]
    marco = client.post("/entities", json={"project_id": pid, "type": "character", "name": "Marco"}).json()

    ev = client.post("/events", json={"project_id": pid, "type": "relationship_changed", "timestamp": "day_42", "participants": [marco["id"]], "effects": {"trust": {"before": 0.8, "after": 0.2}}}).json()
    assert ev["timestamp"] == "day_42"
    assert ev["effects"]["trust"]["after"] == 0.2

    ev2 = client.post("/events", json={"project_id": pid, "type": "scene_created", "participants": []}).json()
    assert ev2["type"] == "scene_created"

    all_events = client.get(f"/events?project_id={pid}").json()
    # Phase C: entity creation now also emits ENTITY_CREATED → 3 events total (entity_created + 2 posted)
    assert len(all_events) == 3
    assert any(e["type"] == "entity_created" for e in all_events)

    filtered = client.get(f"/events?project_id={pid}&type=relationship_changed").json()
    assert len(filtered) == 1

    fetched = client.get(f"/events/{ev['id']}").json()
    assert fetched["id"] == ev["id"]
    assert client.get("/events/nope").status_code == 404


def test_typed_event_envelope_and_health_and_async_generation(client):
    # 1. Health check with observable provider mode
    h = client.get("/health").json()
    assert h["status"] == "ok"
    assert "env" in h
    assert "default_provider" in h
    assert "actual_provider" in h

    # 2. Project creation & typed event payload
    proj = client.post("/projects", json={"name": "TypedEventProj"}).json()
    pid = proj["id"]

    ev_typed = client.post("/events", json={
        "project_id": pid,
        "type": "relationship.trust_changed",
        "aggregate_type": "relationship",
        "aggregate_id": "marco:maria",
        "payload": {"after": 0.2, "reason": "betrayal", "evidence": ["span_1"]},
        "effects": {"trust_Maria": 0.2},
    }).json()

    assert ev_typed["aggregate_type"] == "relationship"
    assert ev_typed["aggregate_id"] == "marco:maria"
    assert ev_typed["payload"]["after"] == 0.2
    assert ev_typed["payload"]["reason"] == "betrayal"

    # 3. Async generation POST /generate?sync=false
    async_res = client.post(f"/generate?sync=false", json={
        "project_id": pid,
        "task": "Write chapter scene",
        "context": {},
    })
    assert async_res.status_code == 202
    data = async_res.json()
    assert data["status"] == "queued"
    assert "run_id" in data

