import { useEffect, useRef, useState, type FormEvent } from "react";
import Editor, { type EditorHandle } from "./components/Editor";
import Outline from "./components/Outline";
import Inspector from "./components/Inspector";
import GenerationModal, { type GenerationResultData } from "./components/GenerationModal";
import SettingsModal from "./components/SettingsModal";
import Dialog from "./components/Dialog";
import {
  API_BASE, createProject, deleteProject, generateSceneAsync, getDocument, getDocuments,
  getGenerationRun, getGenerationRuns, getGenerationRunSteps, getProjects, healthCheck,
  type GenerationRun,
} from "./api";

type Project = { id: string; name: string };
type Panel = "outline" | "inspector";
type ProjectStatus = "loading" | "ready" | "error";
type Health = { provider_configured?: boolean; default_provider?: string; actual_provider?: string };
const running = new Set(["queued", "planning", "retrieving", "compiling", "writing", "validating", "revising"]);

function sceneText(content: string): string {
  if (!/<\/?(?:p|h[1-6]|ul|ol|li|strong|em|br)\b/i.test(content)) return content;
  const html = new DOMParser().parseFromString(content.replace(/<br\s*\/?>|<\/(?:p|h[1-6]|li)>/gi, "$&\n"), "text/html");
  return html.body.textContent?.trim() ?? "";
}

export default function App() {
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    const saved = localStorage.getItem("lfllme-theme");
    if (saved === "light" || saved === "dark") return saved;
    return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  });
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectStatus, setProjectStatus] = useState<ProjectStatus>("loading");
  const [projectId, setProjectId] = useState("");
  const activeProject = useRef("");
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [editorRefresh, setEditorRefresh] = useState(0);
  const editor = useRef<EditorHandle>(null);

  const [health, setHealth] = useState<Health | null | undefined>(undefined);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [outlineOpen, setOutlineOpen] = useState(true);
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [focus, setFocus] = useState(false);
  const [drawer, setDrawer] = useState<Panel | null>(null);
  const [compact, setCompact] = useState(() => window.matchMedia?.("(max-width: 1050px)").matches ?? false);

  const [dialog, setDialog] = useState<"create" | "delete" | "history" | null>(null);
  const [projectName, setProjectName] = useState("");
  const [deleteTyped, setDeleteTyped] = useState("");
  const [projectBusy, setProjectBusy] = useState(false);
  const [projectError, setProjectError] = useState("");
  const [notice, setNotice] = useState("");

  const [directive, setDirective] = useState("");
  const [genOpen, setGenOpen] = useState(false);
  const [genLoading, setGenLoading] = useState(false);
  const [genStatus, setGenStatus] = useState("queued");
  const [genError, setGenError] = useState<string | null>(null);
  const [genResult, setGenResult] = useState<GenerationResultData | null>(null);
  const [reviewProject, setReviewProject] = useState("");
  const reviewRequest = useRef(0);
  const [insertDraft, setInsertDraft] = useState<{ documentId: string; text: string } | null>(null);
  const [runs, setRuns] = useState<GenerationRun[] | null>(null);
  const [historyError, setHistoryError] = useState("");
  const historyRequest = useRef(0);

  const currentProject = projects.find(p => p.id === projectId);

  function chooseProject(id: string) {
    if (activeProject.current === id) return;
    activeProject.current = id;
    setProjectId(id);
    setSelectedDocId(null);
    setInsertDraft(null);
    setDrawer(null);
    localStorage.setItem("lfllme-project", id);
  }

  async function refreshProjects() {
    setProjectStatus("loading");
    try {
      const list: Project[] = await getProjects();
      setProjects(list);
      const preferred = activeProject.current || localStorage.getItem("lfllme-project");
      chooseProject(list.find(p => p.id === preferred)?.id ?? list[0]?.id ?? "");
      setProjectStatus("ready");
    } catch {
      setProjectStatus("error");
    }
  }

  function refreshHealth() {
    void healthCheck().then(setHealth, () => setHealth(null));
  }

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("lfllme-theme", theme);
  }, [theme]);

  useEffect(() => {
    void refreshProjects();
    refreshHealth();
    const timer = window.setInterval(refreshHealth, 30_000);
    const media = window.matchMedia?.("(max-width: 1050px)");
    const viewportChanged = () => { setCompact(media?.matches ?? false); setDrawer(null); };
    media?.addEventListener("change", viewportChanged);
    return () => {
      clearInterval(timer);
      media?.removeEventListener("change", viewportChanged);
      reviewRequest.current++;
      historyRequest.current++;
    };
  }, []);

  useEffect(() => {
    if (!drawer) return;
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setDrawer(null); };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [drawer]);

  function togglePanel(panel: Panel) {
    if (compact) {
      setDrawer(previous => previous === panel ? null : panel);
    } else {
      if (focus) setFocus(false);
      if (panel === "outline") setOutlineOpen(open => focus || !open);
      else setInspectorOpen(open => focus || !open);
    }
  }

  function openProjectDialog(action: "create" | "delete") {
    setProjectError("");
    setProjectName("");
    setDeleteTyped("");
    setDialog(action);
  }

  async function submitProject(event: FormEvent) {
    event.preventDefault();
    if (projectBusy) return;
    setProjectError("");
    setProjectBusy(true);
    try {
      if (dialog === "create" && projectName.trim()) {
        const created: Project = await createProject(projectName.trim());
        setProjects(previous => [...previous, created]);
        chooseProject(created.id);
      } else if (dialog === "delete" && deleteTyped === "DELETE" && projectId) {
        await deleteProject(projectId);
        setProjects(previous => previous.filter(project => project.id !== projectId));
        chooseProject(projects.find(project => project.id !== projectId)?.id ?? "");
      }
      setDialog(null);
    } catch (error) {
      setProjectError(error instanceof Error ? error.message : "The project could not be updated.");
    } finally {
      setProjectBusy(false);
    }
  }

  async function loadHistory(id: string) {
    const request = ++historyRequest.current;
    setDialog("history");
    setRuns(null);
    setHistoryError("");
    try {
      const history = await getGenerationRuns(id);
      if (request === historyRequest.current) setRuns(history.filter(run => typeof run.request?.task === "string"));
    } catch (error) {
      if (request === historyRequest.current) setHistoryError(error instanceof Error ? error.message : "Could not load history.");
    }
  }

  async function showRun(id: string, operation: number) {
    const deadline = Date.now() + 10 * 60 * 1000;
    let run = await getGenerationRun(id);
    while (running.has(run.status) && operation === reviewRequest.current) {
      if (Date.now() >= deadline) throw new Error("The run is taking longer than expected. Reopen it from Generation history.");
      setGenStatus(run.status);
      await new Promise(resolve => setTimeout(resolve, 1500));
      if (operation !== reviewRequest.current) return;
      run = await getGenerationRun(id);
    }
    if (operation !== reviewRequest.current) return;
    if (run.status === "failed") throw new Error(run.warnings?.[0] ?? "The writing engine could not finish this draft.");

    const context = run.request.context;
    const targetId = context?.document_id ?? context?.documentId ?? run.request.document_id;
    const [targetDocument, steps] = await Promise.all([
      targetId ? getDocument(targetId).catch(() => null) : null,
      getGenerationRunSteps(run.id).catch(() => null),
    ]);
    if (operation !== reviewRequest.current) return;
    const lastValidation = steps?.slice().reverse().find(step => step.agent === "Validators")?.output?.violations;
    setGenResult({
      run_id: run.id, draft: run.draft, status: run.status, draft_status: run.draft_status,
      accepted: run.accepted, model: run.model_version, proposed_events: run.proposed_events,
      warnings: [...(run.warnings ?? []), ...(steps ? [] : ["Validation details could not be loaded."])],
      violations: lastValidation,
      target: targetDocument && targetId ? {
        id: targetId, title: targetDocument.title || "Untitled scene",
        currentText: sceneText(String(targetDocument.content ?? "")),
      } : undefined,
    });
  }

  function startReview(id: string) {
    const operation = ++reviewRequest.current;
    setReviewProject(id);
    setGenResult(null);
    setGenError(null);
    setGenStatus("queued");
    setGenOpen(true);
    setGenLoading(true);
    setDialog(null);
    return operation;
  }

  async function handleGenerate(event: FormEvent) {
    event.preventDefault();
    if (!selectedDocId || genLoading) return;
    const id = projectId;
    const target = selectedDocId;
    const operation = startReview(id);
    try {
      if (!await editor.current?.flush()) throw new Error("Wait for the scene to load and resolve any save errors before generating.");
      const queued = await generateSceneAsync(id, directive.trim() || "Write next scene", { document_id: target });
      await showRun(queued.run_id, operation);
    } catch (error) {
      if (operation === reviewRequest.current) setGenError(error instanceof Error ? error.message : "Could not generate the draft.");
    } finally {
      if (operation === reviewRequest.current) setGenLoading(false);
    }
  }

  async function openRun(run: GenerationRun) {
    const operation = startReview(run.project_id);
    try {
      await showRun(run.id, operation);
    } catch (error) {
      if (operation === reviewRequest.current) setGenError(error instanceof Error ? error.message : "Could not reopen the draft.");
    } finally {
      if (operation === reviewRequest.current) setGenLoading(false);
    }
  }

  async function handleImportComplete() {
    const id = projectId;
    setRefreshKey(key => key + 1);
    try {
      const docs: Array<{ id: string; type: string }> = await getDocuments(id);
      const scene = [...docs].reverse().find(doc => doc.type === "scene" || doc.type === "chapter");
      if (scene && activeProject.current === id) setSelectedDocId(scene.id);
    } catch {
      // The outline shows document loading errors and its own retry control.
    }
  }

  const outlineVisible = compact ? drawer === "outline" : outlineOpen && !focus;
  const inspectorVisible = compact ? drawer === "inspector" : inspectorOpen && !focus;

  return (
    <div className="workspace-root">
      <header className="workspace-header">
        <strong className="app-brand">LFLLME</strong>
        <div className="project-controls">
          <select aria-label="Project" data-testid="project-select" value={projectId} onChange={event => chooseProject(event.target.value)}>
            <option value="" disabled>{projectStatus === "loading" ? "Loading projects…" : "Select project"}</option>
            {projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
          </select>
          <button className="control" disabled={projectStatus !== "ready"} onClick={() => openProjectDialog("create")}>+ New Project</button>
        </div>
        <div className="app-tools">
          <span className="engine-status" data-offline={health === null}>
            {health === undefined ? "Connecting…" : health === null ? "Backend offline" : health.provider_configured === false ? "Model setup needed" : health.actual_provider || health.default_provider || "Online"}
          </span>
          <button type="button" className="control" data-testid="settings-btn" onClick={() => setSettingsOpen(true)}>Settings</button>
          <button type="button" className="control" data-testid="theme-toggle"
            aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
            onClick={() => setTheme(current => current === "dark" ? "light" : "dark")}>
            {theme === "dark" ? "Light" : "Dark"}
          </button>
        </div>
      </header>

      {projectStatus === "error" && (
        <div className={projectId ? "notice notice-error" : "empty-workspace"} role="alert">
          <p>Could not reach the project list.</p>
          <button className="control" onClick={() => { void refreshProjects(); refreshHealth(); }}>Retry connection</button>
        </div>
      )}
      {!projectId && projectStatus === "loading" && <div className="empty-workspace" role="status">Loading projects…</div>}
      {!projectId && projectStatus === "ready" && (
        <main className="empty-workspace">
          <h1>No project yet</h1>
          <p>Create a project to write a scene or import an existing manuscript.</p>
          <button className="control primary" onClick={() => openProjectDialog("create")}>+ Create First Project</button>
        </main>
      )}

      {projectId && (
        <>
          <nav className="workspace-toolbar" aria-label="Workspace controls">
            <button className="control" aria-expanded={outlineVisible} aria-controls="writing-outline" onClick={() => togglePanel("outline")}>{outlineVisible ? "Hide outline" : "Outline"}</button>
            <button className="control" aria-expanded={inspectorVisible} aria-controls="project-inspector" onClick={() => togglePanel("inspector")}>{inspectorVisible ? "Hide inspector" : "Inspector"}</button>
            {!compact && <button className="control" aria-pressed={focus} onClick={() => setFocus(!focus)}>Focus mode</button>}
            <button className="control" onClick={() => void loadHistory(projectId)}>Generation history</button>
            {reviewProject === projectId && !genOpen && (genLoading || genResult || genError) && (
              <button className="control" onClick={() => setGenOpen(true)}>{genLoading ? "Generation progress" : "Review draft"}</button>
            )}
            <details className="project-menu">
              <summary className="control">Project actions</summary>
              <div>
                <a className="control" data-testid="export-md" href={`${API_BASE}/projects/${encodeURIComponent(projectId)}/export?format=md`}>Export MD</a>
                <a className="control" data-testid="export-json" href={`${API_BASE}/projects/${encodeURIComponent(projectId)}/export?format=json`}>Export JSON</a>
                <button className="control danger" data-testid="delete-project-btn" onClick={() => openProjectDialog("delete")}>Delete project</button>
              </div>
            </details>
          </nav>
          {notice && <div className="notice" role="status">{notice} <button className="control" onClick={() => setNotice("")}>Dismiss</button></div>}
          <div className="writing-workspace">
            {compact && drawer && <button type="button" aria-label="Close side panel" className="drawer-backdrop" onClick={() => setDrawer(null)} />}
            <aside id="writing-outline" className="workspace-panel workspace-outline" hidden={!outlineVisible}>
              <Outline projectId={projectId} onSelect={id => { setSelectedDocId(id || null); if (compact) setDrawer(null); }} selectedId={selectedDocId} importKey={refreshKey} />
            </aside>
            <main className="manuscript">
              <form className="scene-compose" onSubmit={handleGenerate}>
                <label htmlFor="scene-directive">Scene directive</label>
                <div>
                  <input id="scene-directive" data-testid="scene-directive-input" value={directive}
                    onChange={event => setDirective(event.target.value)}
                    placeholder={selectedDocId ? "What should happen in this scene?" : "Select a scene to start"} disabled={!selectedDocId} />
                  <button className="control primary" data-testid="write-scene-btn" disabled={!selectedDocId || genLoading}>
                    {genLoading ? "Writing…" : "Write next scene"}
                  </button>
                </div>
              </form>
              <div className="manuscript-paper">
                <Editor ref={editor} projectId={projectId} documentId={selectedDocId} refreshKey={editorRefresh}
                  insertText={insertDraft?.documentId === selectedDocId ? insertDraft.text : null}
                  onInsertHandled={() => setInsertDraft(null)} />
              </div>
            </main>
            <aside id="project-inspector" className="workspace-panel workspace-inspector" aria-label="Project inspector" hidden={!inspectorVisible}>
              <Inspector projectId={projectId} importKey={refreshKey} onImportComplete={handleImportComplete} />
            </aside>
          </div>
        </>
      )}

      <GenerationModal
        isOpen={genOpen} onClose={() => setGenOpen(false)} result={genResult} loading={genLoading} step={genStatus} error={genError}
        onInsertDraft={genResult?.target?.id === selectedDocId ? (text, documentId) => {
          setInsertDraft({ documentId, text });
          setGenOpen(false);
        } : undefined}
        beforeCommit={async () => await editor.current?.flush() ?? true}
        onCommitted={documentId => {
          if (documentId === selectedDocId) setEditorRefresh(key => key + 1);
          setRefreshKey(key => key + 1);
          setGenResult(result => result && { ...result, status: "committed" });
          setGenOpen(false);
          setNotice(documentId ? "Scene draft applied." : "Selected canon changes applied.");
        }}
      />
      <SettingsModal isOpen={settingsOpen} onClose={() => setSettingsOpen(false)} onUpdated={refreshHealth} />

      {dialog === "history" && (
        <Dialog title="Generation history" onClose={() => setDialog(null)}>
          {historyError ? <p role="alert">{historyError} <button className="control" onClick={() => void loadHistory(projectId)}>Retry</button></p>
            : !runs ? <p role="status">Loading runs…</p>
            : runs.length === 0 ? <p>Drafts will appear here after you request a scene.</p>
            : <ul className="history-list">{runs.map(run => (
              <li key={run.id}><button className="history-run" onClick={() => void openRun(run)}>
                <span><strong>{run.request.task}</strong><small>{new Date(run.started_at).toLocaleString()}</small></span>
                <span className="status-chip">{run.draft_status === "revision_required" && run.status === "validated" ? "Review required" : run.status === "validated" ? "Ready" : run.status}</span>
              </button></li>
            ))}</ul>}
        </Dialog>
      )}

      {(dialog === "create" || dialog === "delete") && (
        <Dialog title={dialog === "create" ? "New project" : "Delete project"} onClose={() => setDialog(null)}>
          <form onSubmit={submitProject} className="project-form">
            {dialog === "create" ? (
              <label>Project name<input autoFocus required value={projectName} onChange={event => setProjectName(event.target.value)} /></label>
            ) : (
              <>
                <p>Delete {currentProject?.name} and its documents, canon, and history?</p>
                <label>Type DELETE to confirm<input data-testid="confirm-input-project" value={deleteTyped} onChange={event => setDeleteTyped(event.target.value)} /></label>
              </>
            )}
            {projectError && <p role="alert" className="notice notice-error">{projectError}</p>}
            <button className={dialog === "delete" ? "control danger" : "control primary"}
              data-testid={dialog === "delete" ? "confirm-delete-project" : undefined}
              disabled={projectBusy || (dialog === "create" ? !projectName.trim() : deleteTyped !== "DELETE")}>
              {dialog === "create" ? "Create project" : "Delete project"}
            </button>
          </form>
        </Dialog>
      )}
    </div>
  );
}
