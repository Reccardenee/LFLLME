import { test, expect } from "@playwright/test";

/**
 * Backend-integrated E2E — hits real FastAPI on :8000 (started by webServer).
 * Covers the full lifecycle: Project -> Facts (locking 409) -> Memories -> Generate
 * Mirrors backend/tests/integration/test_api.py::test_full_project_lifecycle
 */

const API = "http://localhost:8000";

async function api(request: any, method: string, path: string, body?: unknown) {
  const res = await request.fetch(`${API}${path}`, {
    method,
    headers: { "Content-Type": "application/json" },
    data: body ? JSON.stringify(body) : undefined,
  });
  return res;
}

test.describe("Backend-integrated", () => {
  test("full project lifecycle via API", async ({ request, page }) => {
    // 1. Create project
    let res = await api(request, "POST", "/projects", { name: "Playwright Novel", type: "novel", settings: {} });
    expect(res.ok()).toBeTruthy();
    const proj = await res.json();
    const pid: string = proj.id;
    expect(pid).toBeTruthy();
    const versions = await api(request, "GET", `/versions?project_id=${pid}`);
    expect(versions.ok()).toBeTruthy();
    expect(await versions.json()).toEqual([]);

    // 2. Characters
    res = await api(request, "POST", "/entities", { project_id: pid, type: "character", name: "Marco", profile: { personality: "determinato" } });
    expect(res.ok()).toBeTruthy();
    const marco = await res.json();

    res = await api(request, "POST", "/entities", { project_id: pid, type: "character", name: "Maria" });
    expect(res.ok()).toBeTruthy();

    // 3. Canon facts
    res = await api(request, "POST", "/facts", { project_id: pid, entity_id: marco.id, type: "fact", key: "age", value: 34, status: "canonical", source: "user" });
    expect(res.ok()).toBeTruthy();
    const ageFact = await res.json();
    expect(ageFact.value).toBe(34);

    // 4. Lock + enforce 409 LFLLME.txt:921
    res = await api(request, "POST", `/facts/${ageFact.id}/lock`);
    expect(res.ok()).toBeTruthy();
    const locked = await res.json();
    expect(locked.is_locked).toBe(true);

    res = await api(request, "PATCH", `/facts/${ageFact.id}`, { value: 27 });
    expect(res.status()).toBe(409);
    const err = await res.json();
    expect(err.detail).toContain("CANON CONSTRAINT VIOLATION");

    // Unlock and edit should succeed
    res = await api(request, "POST", `/facts/${ageFact.id}/unlock`);
    expect(res.ok()).toBeTruthy();
    res = await api(request, "PATCH", `/facts/${ageFact.id}`, { value: 35 });
    expect(res.ok()).toBeTruthy();
    expect((await res.json()).value).toBe(35);

    // 5. Documents hierarchy
    res = await api(request, "POST", "/documents", { project_id: pid, type: "chapter", position: 0, title: "Chapter 1" });
    expect(res.ok()).toBeTruthy();
    const ch1 = await res.json();

    res = await api(request, "POST", "/documents", { project_id: pid, parent_id: ch1.id, type: "scene", position: 0, title: "Scene 1", content: "Marco trovo la lettera." });
    expect(res.ok()).toBeTruthy();
    const sc1 = await res.json();

    // 6. Memory + search
    res = await api(request, "POST", "/memories", { project_id: pid, document_id: sc1.id, chapter_id: ch1.id, scene_id: sc1.id, type: "episodic", content: "Marco discovered the letter", entities: ["Marco"] });
    expect(res.ok()).toBeTruthy();

    res = await api(request, "POST", "/memories/search", { project_id: pid, query: "Marco letter", top_k: 2 });
    expect(res.ok()).toBeTruthy();
    const search = await res.json();
    expect(search.length).toBeGreaterThan(0);
    expect(search[0].chunk.content).toContain("Marco discovered");

    // 7. Generate (mock LLM, should accept)
    res = await api(request, "POST", "/generate", { project_id: pid, task: "Write scene where Marco confronts Maria", context: { characters: ["Marco", "Maria"], location: "kitchen" } });
    expect(res.ok()).toBeTruthy();
    const gen = await res.json();
    expect(gen.draft).toContain("MOCK");
    expect(gen.accepted).toBe(true);
    expect(gen.scene_plan.location).toBe("kitchen");
    expect(gen.execution_log.length).toBeGreaterThan(0);

    // 8. Verify frontend still loads and shows the project context (smoke after API work)
    await page.goto("/");
    await expect(page.getByText("LFLLME", { exact: true })).toBeVisible();
  });

  test("generation with a canonical fact returns validation results", async ({ request }) => {
    // Create project with canonical age 34, then force a contradicting generate via direct orchestrator test path.
    // Here we use the API generate with mock — it won't contradict by default, so we test the validator directly via memories+facts isolation.
    let res = await api(request, "POST", "/projects", { name: "Contradiction Novel" });
    const pid = (await res.json()).id;

    res = await api(request, "POST", "/entities", { project_id: pid, type: "character", name: "Marco" });
    const marco = await res.json();

    // Canonical fact
    await api(request, "POST", "/facts", { project_id: pid, entity_id: marco.id, type: "fact", key: "age", value: 34, status: "canonical" });

    // Facts list should contain canonical
    res = await api(request, "GET", `/facts?project_id=${pid}&status=canonical`);
    // GET /facts expects query param project_id — via fetch we need to pass as URL
    // Our helper already does fetch, but GET with query: use request.get directly
    res = await request.get(`${API}/facts?project_id=${pid}&status=canonical`);
    expect(res.ok()).toBeTruthy();
    const facts = await res.json();
    expect(facts.some((f: any) => f.key === "age" && f.value === 34)).toBe(true);

    // Generate should still succeed with mock (no contradiction in mock draft)
    res = await api(request, "POST", "/generate", { project_id: pid, task: "Write about Marco", context: {} });
    expect(res.ok()).toBeTruthy();
    const gen = await res.json();
    expect(Array.isArray(gen.validations)).toBe(true);
  });

  test("filtered retrieval respects project isolation", async ({ request }) => {
    // Two projects, same query — should not leak
    let res = await api(request, "POST", "/projects", { name: "Proj A" });
    const pidA = (await res.json()).id;
    res = await api(request, "POST", "/projects", { name: "Proj B" });
    const pidB = (await res.json()).id;

    await api(request, "POST", "/memories", { project_id: pidA, content: "Secret A about Veyra" });
    await api(request, "POST", "/memories", { project_id: pidB, content: "Secret B about Veyra" });

    res = await api(request, "POST", "/memories/search", { project_id: pidA, query: "Veyra" });
    const aResults = await res.json();
    expect(aResults.every((r: any) => r.chunk.content.includes("Secret A"))).toBe(true);

    res = await api(request, "POST", "/memories/search", { project_id: pidB, query: "Veyra" });
    const bResults = await res.json();
    expect(bResults.every((r: any) => r.chunk.content.includes("Secret B"))).toBe(true);
  });
});
