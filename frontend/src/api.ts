// Phase 5: respect VITE_API_URL and docker /api proxy (was hardcoded localhost:8000)
const runtimeWindow = typeof window !== "undefined" ? (window as unknown as { lfllme?: unknown; location: Location }) : null;
export const BASE = ((import.meta as unknown as { env?: Record<string, string> }).env?.VITE_API_URL
  || (runtimeWindow?.lfllme ? "http://localhost:8000" : runtimeWindow && runtimeWindow.location.hostname !== "localhost" && runtimeWindow.location.hostname !== "127.0.0.1" ? "/api" : "http://localhost:8000")) as string;
export const API_BASE = BASE;

export interface GenerationProposal {
  event_type?: string;
  type?: string;
  entity?: string;
  entity_id?: string;
  entity_name?: string;
  key?: string;
  after?: unknown;
  reason?: string;
  evidence?: unknown;
}

export interface GenerationViolation {
  type: string;
  severity: string;
  message: string;
  evidence?: string;
}

export interface GenerationRun {
  id: string;
  project_id: string;
  request: { task?: string; document_id?: string; context?: { document_id?: string | null; documentId?: string } };
  draft?: string | null;
  proposed_events?: GenerationProposal[];
  warnings?: string[];
  accepted: boolean;
  status: string;
  state_status: string;
  draft_status: string;
  model_version?: string | null;
  started_at: string;
}

export class ApiError extends Error {
  constructor(message: string, readonly code?: string) {
    super(message);
  }
}

async function responseError(response: Response, fallback: string): Promise<ApiError> {
  const body = await response.json().catch(() => null);
  const detail = body?.detail;
  if (typeof detail === "string") return new ApiError(detail);
  const message = detail?.message ?? detail?.errors?.join?.(" ") ?? `${fallback} (${response.status})`;
  return new ApiError(message, detail?.code);
}

async function apiFetch(input: RequestInfo | URL, init: RequestInit = {}) {
  return fetch(input, { credentials: "include", ...init });
}

export async function getProjects() {
  const r = await apiFetch(`${BASE}/projects`);
  if (!r.ok) throw new Error(`getProjects ${r.status}`);
  return r.json();
}

export async function createProject(name: string, type = "novel") {
  const r = await apiFetch(`${BASE}/projects`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, type, settings: {} }),
  });
  if (!r.ok) throw new Error(`createProject ${r.status}`);
  return r.json();
}

export async function deleteProject(projectId: string) {
  const response = await apiFetch(`${BASE}/projects/${encodeURIComponent(projectId)}`, { method: "DELETE" });
  if (!response.ok) throw await responseError(response, "Could not delete the project");
}

export async function updateDocument(documentId: string, payload: { content?: string; title?: string; position?: number; expected_head_revision_id?: string | null }) {
  const r = await apiFetch(`${BASE}/documents/${encodeURIComponent(documentId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw await responseError(r, "Could not save this scene");
  return r.json();
}

export async function importFile(projectId: string, file: File) {
  const form = new FormData();
  form.append("file", file);
  const r = await apiFetch(`${BASE}/projects/${encodeURIComponent(projectId)}/import-file`, {
    method: "POST",
    credentials: "include",
    body: form,
  });
  if (!r.ok) {
    const body = await r.text();
    throw new Error(`importFile ${r.status}: ${body}`);
  }
  return r.json();
}

export async function getDocument(documentId: string) {
  const r = await apiFetch(`${BASE}/documents/${encodeURIComponent(documentId)}`);
  if (!r.ok) {
    const body = await r.text();
    throw new Error(`getDocument ${r.status}: ${body}`);
  }
  return r.json();
}

export async function getDocuments(projectId: string) {
  const r = await apiFetch(`${BASE}/documents?project_id=${encodeURIComponent(projectId)}`);
  if (!r.ok) throw new Error(`getDocuments ${r.status}`);
  return r.json();
}

export async function getEntities(projectId: string) {
  const r = await apiFetch(`${BASE}/entities?project_id=${encodeURIComponent(projectId)}`);
  if (!r.ok) throw new Error(`getEntities ${r.status}`);
  return r.json();
}

export async function getFacts(projectId: string, status?: string) {
  const url = status
    ? `${BASE}/facts?project_id=${encodeURIComponent(projectId)}&status=${encodeURIComponent(status)}`
    : `${BASE}/facts?project_id=${encodeURIComponent(projectId)}`;
  const r = await apiFetch(url);
  if (!r.ok) throw new Error(`getFacts ${r.status}`);
  return r.json();
}

export async function getFact(factId: string) {
  const r = await apiFetch(`${BASE}/facts/${encodeURIComponent(factId)}`);
  if (!r.ok) throw new Error(`getFact ${r.status}`);
  return r.json();
}

export async function getStyle(projectId: string) {
  const r = await apiFetch(`${BASE}/styles/${encodeURIComponent(projectId)}`);
  if (!r.ok) throw new Error(`getStyle ${r.status}`);
  return r.json();
}

export async function getRelationships(projectId: string, params: Record<string, string> = {}) {
  const qs = new URLSearchParams({ project_id: projectId, ...params }).toString();
  const r = await apiFetch(`${BASE}/relationships?${qs}`);
  if (!r.ok) throw new Error(`getRelationships ${r.status}`);
  return r.json();
}

export async function getEvents(projectId: string) {
  const r = await apiFetch(`${BASE}/events?project_id=${encodeURIComponent(projectId)}`);
  if (!r.ok) throw new Error(`getEvents ${r.status}`);
  return r.json();
}

export async function searchMemories(projectId: string, query: string, topK = 5, filters: Record<string, unknown> = {}) {
  const r = await apiFetch(`${BASE}/memories/search`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project_id: projectId, query, top_k: topK, filters }),
  });
  if (!r.ok) throw new Error(`searchMemories ${r.status}`);
  return r.json();
}

export async function generateScene(projectId: string, task: string, context: Record<string, unknown> = {}) {
  // Prefer Electron IPC if available, else direct fetch
  if ((window as unknown as { lfllme?: { generateScene: (p: unknown) => Promise<unknown> } }).lfllme) {
    return (window as unknown as { lfllme: { generateScene: (p: unknown) => Promise<unknown> } }).lfllme.generateScene({ project_id: projectId, task, context });
  }
  const r = await apiFetch(`${BASE}/generate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project_id: projectId, task, context }),
  });
  if (!r.ok) throw new Error(`generateScene ${r.status}`);
  return r.json();
}

export async function generateSceneAsync(projectId: string, task: string, context: Record<string, unknown> = {}) {
  // Async path: 202 {run_id} immediately, then poll getGenerationRun.
  // Avoids proxy/connection timeouts on long orchestrator runs (free-tier LLM).
  const key = (typeof crypto !== "undefined" && "randomUUID" in crypto) ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
  const r = await apiFetch(`${BASE}/generate?sync=false`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": key },
    body: JSON.stringify({ project_id: projectId, task, context }),
  });
  if (!r.ok) { const body = await r.text(); throw new Error(`generateSceneAsync ${r.status}: ${body}`); }
  return r.json() as Promise<{ run_id: string; status: string }>;
}

export async function healthCheck() {
  const r = await apiFetch(`${BASE}/health`);
  if (!r.ok) throw new Error(`health ${r.status}`);
  return r.json();
}

export async function getRelationshipGraph(projectId: string, entityId?: string, depth = 2, at?: string) {
  const params = new URLSearchParams({ project_id: projectId, depth: String(depth) });
  if (entityId) params.set("entity_id", entityId);
  if (at) params.set("at", at);
  const r = await apiFetch(`${BASE}/relationships/graph?${params.toString()}`);
  if (!r.ok) throw new Error(`getRelationshipGraph ${r.status}`);
  return r.json();
}

export async function getGenerationRuns(projectId: string): Promise<GenerationRun[]> {
  const r = await apiFetch(`${BASE}/generation_runs?project_id=${encodeURIComponent(projectId)}`);
  if (!r.ok) throw await responseError(r, "Could not load generation history");
  return r.json();
}

export async function getGenerationRun(runId: string): Promise<GenerationRun> {
  const r = await apiFetch(`${BASE}/generation_runs/${encodeURIComponent(runId)}`);
  if (!r.ok) throw new Error(`getGenerationRun ${r.status}`);
  return r.json();
}

export async function getGenerationRunSteps(runId: string): Promise<Array<{ agent: string; output?: { violations?: GenerationViolation[] } }>> {
  const r = await apiFetch(`${BASE}/generation_runs/${encodeURIComponent(runId)}/steps`);
  if (!r.ok) throw new Error(`getGenerationRunSteps ${r.status}`);
  return r.json();
}

export async function commitGenerationRun(
  runId: string,
  options: { force: boolean; selectedEventIndexes: number[]; applyDraft: boolean; allowFlagged: boolean },
): Promise<GenerationRun> {
  const { force, selectedEventIndexes, applyDraft, allowFlagged } = options;
  const qs = force ? "?force=true" : "";
  const r = await apiFetch(`${BASE}/generation_runs/${encodeURIComponent(runId)}/commit${qs}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ selected_event_indexes: selectedEventIndexes, apply_draft: applyDraft, allow_flagged: allowFlagged }),
  });
  if (!r.ok) throw await responseError(r, "Could not apply the draft");
  return r.json();
}

export async function getGenerationRunTrace(runId: string) {
  const r = await apiFetch(`${BASE}/generation_runs/${encodeURIComponent(runId)}/trace`);
  if (!r.ok) throw new Error(`getGenerationRunTrace ${r.status}`);
  return r.json();
}

export async function diffVersions(projectId: string, oursId: string, theirsId: string, baseId?: string) {
  const r = await apiFetch(`${BASE}/versions/diff`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project_id: projectId, base_id: baseId, ours_id: oursId, theirs_id: theirsId }),
  });
  if (!r.ok) throw new Error(`diffVersions ${r.status}`);
  return r.json();
}

export async function mergeVersions(projectId: string, oursId: string, theirsId: string, resolved?: Record<string, unknown>, baseId?: string, branch = "main", message?: string) {
  const r = await apiFetch(`${BASE}/versions/merge`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project_id: projectId, base_id: baseId, ours_id: oursId, theirs_id: theirsId, resolved, branch, message }),
  });
  if (!r.ok) {
    const body = await r.text();
    throw new Error(`mergeVersions ${r.status}: ${body}`);
  }
  return r.json();
}

export async function register(email: string, password: string, workspaceName?: string) {
  const r = await apiFetch(`${BASE}/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password, workspace_name: workspaceName }),
    credentials: "include",
  });
  if (!r.ok) throw new Error(`register ${r.status}`);
  return r.json();
}

export async function login(email: string, password: string) {
  const r = await apiFetch(`${BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
    credentials: "include",
  });
  if (!r.ok) throw new Error(`login ${r.status}`);
  return r.json();
}

export async function getWorkspaces() {
  const r = await apiFetch(`${BASE}/workspaces`, { credentials: "include" });
  if (!r.ok) throw new Error(`getWorkspaces ${r.status}`);
  return r.json();
}



export async function analyzeBook(projectId: string, documentId: string, maxChunks = 6) {
  const r = await apiFetch(`${BASE}/projects/${encodeURIComponent(projectId)}/book-analysis`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ document_id: documentId, max_chunks: maxChunks }),
  });
  if (!r.ok) { const body = await r.text(); throw new Error(`analyzeBook ${r.status}: ${body}`); }
  return r.json();
}

export async function getBookAnalyses(projectId: string) {
  const r = await apiFetch(`${BASE}/projects/${encodeURIComponent(projectId)}/book-analysis`);
  if (!r.ok) throw new Error(`getBookAnalyses ${r.status}`);
  return r.json();
}

export async function approveBookAnalysis(projectId: string, analysisId: string, payload: { entity_indexes?: number[]; fact_indexes?: number[]; relationship_indexes?: number[]; event_indexes?: number[]; approve_style?: boolean; approve_knowledge_boundaries?: boolean }) {
  const r = await apiFetch(`${BASE}/projects/${encodeURIComponent(projectId)}/book-analysis/${encodeURIComponent(analysisId)}/approve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) { const body = await r.text(); throw new Error(`approveBookAnalysis ${r.status}: ${body}`); }
  return r.json();
}

export async function getSettings() {
  const r = await apiFetch(`${BASE}/settings`);
  if (!r.ok) throw new Error(`getSettings ${r.status}`);
  return r.json();
}

export async function updateSettings(payload: Record<string, unknown>) {
  const r = await apiFetch(`${BASE}/settings`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) {
    const body = await r.text();
    throw new Error(`updateSettings ${r.status}: ${body}`);
  }
  return r.json();
}

export async function testProvider(provider: string, apiKey?: string, baseUrl?: string, model?: string, contextLimit?: number) {
  const r = await apiFetch(`${BASE}/settings/test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider, api_key: apiKey, base_url: baseUrl, model, context_limit: contextLimit }),
  });
  if (!r.ok) throw new Error(`testProvider ${r.status}`);
  return r.json();
}

export async function getDocumentRevisions(documentId: string) {
  const r = await apiFetch(`${BASE}/documents/${encodeURIComponent(documentId)}/revisions`);
  if (!r.ok) throw new Error(`getDocumentRevisions ${r.status}`);
  return r.json();
}

export async function revertDocumentRevision(documentId: string, revisionId: string) {
  const r = await apiFetch(`${BASE}/documents/${encodeURIComponent(documentId)}/revisions/${encodeURIComponent(revisionId)}/revert`, {
    method: "POST",
  });
  if (!r.ok) {
    const body = await r.text();
    throw new Error(`revertDocumentRevision ${r.status}: ${body}`);
  }
  return r.json();
}

export async function createDocument(payload: { project_id: string; type: string; title: string; parent_id?: string | null; position?: number; content?: string }) {
  const r = await apiFetch(`${BASE}/documents`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(`createDocument ${r.status}`);
  return r.json();
}

export async function createEntity(payload: { project_id: string; name: string; type: string; profile?: Record<string, unknown> }) {
  const r = await apiFetch(`${BASE}/entities`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(`createEntity ${r.status}`);
  return r.json();
}

export async function createFact(payload: { project_id: string; key?: string; value: unknown; type?: string; status?: string; is_locked?: boolean; entity_id?: string | null }) {
  const r = await apiFetch(`${BASE}/facts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(`createFact ${r.status}`);
  return r.json();
}

export async function lockFact(factId: string) {
  const r = await apiFetch(`${BASE}/facts/${encodeURIComponent(factId)}/lock`, {
    method: "POST",
  });
  if (!r.ok) throw new Error(`lockFact ${r.status}`);
  return r.json();
}

export async function unlockFact(factId: string) {
  const r = await apiFetch(`${BASE}/facts/${encodeURIComponent(factId)}/unlock`, {
    method: "POST",
  });
  if (!r.ok) throw new Error(`unlockFact ${r.status}`);
  return r.json();
}

export async function generateOutline(projectId: string, payload: { target_chapters: number; premise?: string; open_threads?: string[]; constraints?: string[]; persist?: boolean }) {
  const r = await apiFetch(`${BASE}/projects/${encodeURIComponent(projectId)}/outline`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) {
    const body = await r.text();
    throw new Error(`generateOutline ${r.status}: ${body}`);
  }
  return r.json();
}

export async function researchTopic(projectId: string, query: string, topK = 3) {
  const r = await apiFetch(`${BASE}/research`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project_id: projectId, query, top_k: topK }),
  });
  if (!r.ok) {
    const body = await r.text();
    throw new Error(`researchTopic ${r.status}: ${body}`);
  }
  return r.json();
}

export async function getResearchFacts(projectId: string) {
  const r = await apiFetch(`${BASE}/research?project_id=${encodeURIComponent(projectId)}`);
  if (!r.ok) throw new Error(`getResearchFacts ${r.status}`);
  return r.json();
}

