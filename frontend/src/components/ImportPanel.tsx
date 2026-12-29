import { useState, useEffect } from "react";
import { API_BASE, importFile } from "../api";

const API = API_BASE;

export default function ImportPanel({ projectId, onImported }: { projectId: string; onImported?: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [runId, setRunId] = useState<string | null>(null);
  const [progress, setProgress] = useState<{ done: number; total: number; percent: number; step: string } | null>(null);
  const [polling, setPolling] = useState(false);

  // Polling for async import-book (bar/cerchietto)
  useEffect(() => {
    if (!runId || !polling) return;
    let cancelled = false;
    const id = setInterval(async () => {
      try {
        const r = await fetch(`${API}/generation_runs/${encodeURIComponent(runId)}`, { credentials: "include" });
        if (!r.ok) return;
        const j = await r.json();
        const done = j.token_usage?.embedded ?? 0;
        const total = j.request?.total_paragraphs ?? j.request?.total ?? j.token_usage?.total ?? 0;
        const percent = total ? Math.round((done / total) * 100) : 0;
        if (!cancelled) setProgress({ done, total, percent, step: j.status });
        if (["validated", "failed", "committed", "rejected"].includes(j.status)) {
          setPolling(false);
          setLoading(false);
          if (j.status === "validated") {
            setStatus(`Import complete: ${done}/${total} passages indexed. Source structure and searchable chunks are ready.`);
            onImported?.();
            // Trigger full data refresh on next tick
            setTimeout(() => onImported?.(), 100);
          } else if (j.status === "failed") {
            setStatus(`Import failed: ${j.warnings?.[0] ?? j.status}`);
          }
        }
      } catch {}
    }, 1000);
    return () => { cancelled = true; clearInterval(id); };
  }, [runId, polling]);

  const handleImport = async () => {
    if (!file) {
      setStatus("Select a file first (.json, .txt, .md, .docx, .pdf, .epub, .html, .csv)");
      return;
    }
    setLoading(true);
    setStatus(null);
    setProgress(null);
    setRunId(null);
    try {
      const ext = file.name.split(".").pop()?.toLowerCase();
      if (["txt", "md", "docx", "pdf", "epub", "html", "htm", "csv"].includes(ext || "")) {
        // Book import: backend parses the original binary/text file and queues the indexing pass.
        const data = await importFile(projectId, file);
        if (data.run_id && data.status === "queued") {
          // Async path
          setRunId(data.run_id);
          setPolling(true);
          setStatus(`Import queued: ${data.total ?? "?"} passages — parsing and indexing the source…`);
          setProgress({ done: 0, total: data.total ?? 0, percent: 0, step: "queued" });
          return;
        }
        setStatus(`Imported book: ${data.created_docs ?? "?"} passages, ${data.created_chunks ?? "?"} indexed chunks.`);
        onImported?.();
        setLoading(false);
        return;
      }
      const text = await file.text();
      const json = JSON.parse(text);
      // Support both raw export format and wrapped
      const payload = json.documents ? json : json;
      const r = await fetch(`${API}/projects/${encodeURIComponent(projectId)}/import`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          documents: payload.documents ?? [],
          entities: payload.entities ?? [],
          facts: payload.facts ?? [],
          overwrite: false,
        }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}: ${await r.text()}`);
      const data = await r.json();
      setStatus(`Imported: ${data.created.documents} docs, ${data.created.entities} entities, ${data.created.facts} facts`);
      onImported?.();
    } catch (e: any) {
      setStatus(`Error: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, padding: "0.75rem", fontSize: "0.8rem" }}>
      <strong>Import</strong> <span style={{ fontSize: "0.65rem", background: "var(--warning-bg)", padding: "1px 6px", borderRadius: 999 }}>Project JSON / TXT / MD / DOCX / PDF / EPUB / HTML / CSV</span>
      <div style={{ marginTop: 8, display: "flex", gap: 6, alignItems: "center" }}>
        <input
          type="file"
          accept=".json,.txt,.md,.docx,.pdf,.epub,.html,.htm,.csv"
          data-testid="import-file"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          style={{ fontSize: "0.75rem" }}
        />
        <button onClick={handleImport} disabled={loading} data-testid="import-btn" style={{ padding: "4px 8px", border: "1px solid var(--border)", borderRadius: 6, background: loading ? "var(--surface-2)" : "var(--surface-1)", cursor: "pointer", fontSize: "0.75rem" }}>
          {loading ? "Importing…" : "Import"}
        </button>
      </div>
      {polling && progress && (
        <div style={{ marginTop: 8 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
            {progress.step === "embedding" ? (
              <div style={{ flex: 1, height: 6, background: "var(--border)", borderRadius: 999, overflow: "hidden" }}>
                <div style={{ width: `${progress.percent}%`, height: "100%", background: "var(--success)", transition: "width 0.5s", borderRadius: 999 }} />
              </div>
            ) : (
              <span style={{ display: "inline-block", width: 14, height: 14, border: "2px solid var(--border)", borderTopColor: "var(--accent)", borderRadius: "50%", animation: "spin 0.8s linear infinite" }} />
            )}
            <span style={{ fontSize: "0.7rem", color: "var(--text-secondary)" }}>{progress.step === "embedding" ? `${progress.done}/${progress.total} • ${progress.percent}%` : progress.step}</span>
          </div>
          <div style={{ fontSize: "0.65rem", color: "var(--text-subtle)" }}>Imported structure and searchable chunks are visible immediately; canon is never invented during import.</div>
        </div>
      )}
      {status && <div data-testid="import-status" style={{ marginTop: 6, fontSize: "0.7rem", color: status.startsWith("Error") ? "var(--danger)" : "var(--success)" }}>{status}</div>}
      <div style={{ fontSize: "0.7rem", color: "var(--text-subtle)", marginTop: 4 }}>JSON → project transfer; TXT/MD/DOCX/PDF/EPUB/HTML/CSV → source ingestion (structure + searchable chunks).</div>
      <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
    </div>
  );
}
