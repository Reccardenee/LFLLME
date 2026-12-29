"""Branch merge 3-way event-diff tests."""

def test_branch_diff_and_merge_no_conflict(client):
    proj = client.post("/projects", json={"name": "BranchMergeNoConflict"}).json()
    pid = proj["id"]
    # Create base version
    base = client.post("/versions", json={"project_id": pid, "branch": "main", "snapshot": {"trust_Maria": 0.8}, "message": "base"}).json()
    # Ours adds Fact A
    ours = client.post("/versions", json={"project_id": pid, "branch": "main", "parent_version_id": base["id"], "snapshot": {"trust_Maria": 0.8, "fact_A": "A"}, "message": "ours"}).json()
    # Theirs adds Fact B (different key) -> no conflict
    theirs = client.post("/versions", json={"project_id": pid, "branch": "branch-A", "parent_version_id": base["id"], "snapshot": {"trust_Maria": 0.8, "fact_B": "B"}, "message": "theirs"}).json()

    diff = client.post("/versions/diff", json={"project_id": pid, "base_id": base["id"], "ours_id": ours["id"], "theirs_id": theirs["id"]}).json()
    assert diff["has_conflicts"] is False
    assert diff["conflicts"] == []
    assert "fact_A" in diff["auto_merge"] or "fact_B" in diff["auto_merge"]

    # Merge should succeed without resolved
    merged = client.post("/versions/merge", json={"project_id": pid, "ours_id": ours["id"], "theirs_id": theirs["id"], "base_id": base["id"], "branch": "main", "message": "merge no conflict"}).json()
    assert merged["branch"] == "main"
    assert merged["snapshot"]["fact_A"] == "A"
    assert merged["snapshot"]["fact_B"] == "B"


def test_branch_diff_conflict_and_resolved_merge(client):
    proj = client.post("/projects", json={"name": "BranchConflict"}).json()
    pid = proj["id"]
    base = client.post("/versions", json={"project_id": pid, "branch": "main", "snapshot": {"trust_Maria": 0.8}, "message": "base"}).json()
    ours = client.post("/versions", json={"project_id": pid, "branch": "main", "parent_version_id": base["id"], "snapshot": {"trust_Maria": 0.2}, "message": "dark-ending"}).json()
    theirs = client.post("/versions", json={"project_id": pid, "branch": "branch-B", "parent_version_id": base["id"], "snapshot": {"trust_Maria": 0.9}, "message": "romantic"}).json()

    diff = client.post("/versions/diff", json={"project_id": pid, "base_id": base["id"], "ours_id": ours["id"], "theirs_id": theirs["id"]}).json()
    assert diff["has_conflicts"] is True
    assert any(c["field"] == "trust_Maria" for c in diff["conflicts"])
    c = next(c for c in diff["conflicts"] if c["field"] == "trust_Maria")
    assert c["base"] == 0.8
    assert c["ours"] == 0.2
    assert c["theirs"] == 0.9

    # Without resolved -> 409
    r = client.post("/versions/merge", json={"project_id": pid, "ours_id": ours["id"], "theirs_id": theirs["id"], "base_id": base["id"]})
    assert r.status_code == 409
    assert "conflicts" in r.json()["detail"]

    # With resolved (choose ours)
    merged = client.post("/versions/merge", json={"project_id": pid, "ours_id": ours["id"], "theirs_id": theirs["id"], "base_id": base["id"], "branch": "main", "resolved": {"trust_Maria": 0.2}, "message": "merge choose ours"}).json()
    assert merged["snapshot"]["trust_Maria"] == 0.2


def test_branch_find_base_automatically(client):
    proj = client.post("/projects", json={"name": "BranchAutoBase"}).json()
    pid = proj["id"]
    base = client.post("/versions", json={"project_id": pid, "branch": "main", "snapshot": {"a": 1}, "message": "base"}).json()
    ours = client.post("/versions", json={"project_id": pid, "branch": "main", "parent_version_id": base["id"], "snapshot": {"a": 2}, "message": "ours"}).json()
    theirs = client.post("/versions", json={"project_id": pid, "branch": "branch-A", "parent_version_id": base["id"], "snapshot": {"a": 3}, "message": "theirs"}).json()
    # Diff without base_id should find common ancestor automatically
    diff = client.post("/versions/diff", json={"project_id": pid, "ours_id": ours["id"], "theirs_id": theirs["id"]}).json()
    assert diff["base_id"] == base["id"]
