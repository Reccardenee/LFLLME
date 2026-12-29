import { useEffect, useMemo, useState } from "react";
import { API_BASE, getDocuments } from "../api";

interface Props {
  projectId: string;
  selectedId: string | null;
  onSelect: (id: string) => void;
  importKey?: number;
}

type Doc = { id: string; title: string | null; type: string; parent_id: string | null; position: number };
type TreeDoc = Doc & { children: TreeDoc[] };

type Status = "loading" | "ready" | "empty" | "error";

function buildTree(docs: Doc[]): TreeDoc[] {
  // Structural outline only: per-paragraph index docs stay in the retrieval
  // layer (MemoryChunk.document_id) and would flood the tree with literal
  // "paragraph" nodes (title is null on import).
  const structural = docs.filter((d) => d.type !== "paragraph");
  const nodes = new Map(structural.map((d) => [d.id, { ...d, children: [] as TreeDoc[] }]));
  const roots: TreeDoc[] = [];
  for (const node of nodes.values()) {
    if (node.parent_id && nodes.has(node.parent_id)) nodes.get(node.parent_id)!.children.push(node);
    else roots.push(node);
  }
  const sort = (items: TreeDoc[]) => { items.sort((a, b) => a.position - b.position); items.forEach((n) => sort(n.children)); };
  sort(roots);
  return roots;
}

export default function Outline({ onSelect, selectedId, projectId, importKey = 0 }: Props) {
  const [tree, setTree] = useState<TreeDoc[]>([]);
  const [status, setStatus] = useState<Status>("loading");
  const [error, setError] = useState<string | null>(null);
  const [confirmDoc, setConfirmDoc] = useState<{ id: string; title: string; type: string; childrenCount: number } | null>(null);
  const [typed, setTyped] = useState("");
  const [passageCount, setPassageCount] = useState(0);

  const load = async () => {
    if (!projectId) { setTree([]); setPassageCount(0); setStatus("empty"); return; }
    setStatus("loading"); setError(null);
    try {
      const docs: Doc[] = await getDocuments(projectId);
      const all = Array.isArray(docs) ? docs : [];
      const next = buildTree(all);
      setTree(next);
      setPassageCount(all.filter((d) => d.type === "paragraph").length);
      setStatus(next.length ? "ready" : "empty");
    } catch (e: any) {
      setTree([]); setPassageCount(0); setStatus("error"); setError(e?.message || "Could not load documents.");
    }
  };

  useEffect(() => { void load(); }, [projectId, importKey]);

  const flatCount = useMemo(() => {
    const walk = (xs: TreeDoc[]): number => xs.reduce((n, x) => n + 1 + walk(x.children), 0);
    return walk(tree);
  }, [tree]);

  const createChapter = async () => {
    try {
      const r = await fetch(`${API_BASE}/documents`, {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: projectId, type: "chapter", title: `Chapter ${tree.length + 1}`, position: tree.length }),
      });
      if (!r.ok) throw new Error(`Create chapter failed (${r.status})`);
      const created = await r.json();
      await load();
      onSelect(created.id);
    } catch (e: any) { setStatus("error"); setError(e?.message || "Could not create chapter."); }
  };

  const createScene = async (chapterId: string, sceneCount: number) => {
    try {
      const r = await fetch(`${API_BASE}/documents`, {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: projectId, type: "scene", parent_id: chapterId, title: `Scene ${sceneCount + 1}`, position: sceneCount }),
      });
      if (!r.ok) throw new Error(`Create scene failed (${r.status})`);
      const created = await r.json();
      await load();
      onSelect(created.id);
    } catch (e: any) { setStatus("error"); setError(e?.message || "Could not create scene."); }
  };

  const [aiModalOpen, setAiModalOpen] = useState(false);
  const [aiPremise, setAiPremise] = useState("");
  const [aiChapters, setAiChapters] = useState(3);
  const [aiGenerating, setAiGenerating] = useState(false);

  const handleGenerateOutline = async () => {
    if (aiGenerating || !projectId) return;
    setAiGenerating(true);
    try {
      const r = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/outline`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target_chapters: aiChapters, premise: aiPremise, persist: true }),
      });
      if (!r.ok) {
        const txt = await r.text();
        throw new Error(`Outline failed (${r.status}): ${txt}`);
      }
      setAiModalOpen(false);
      setAiPremise("");
      await load();
    } catch (e: any) {
      setError(e?.message || "AI outline generation failed.");
    } finally {
      setAiGenerating(false);
    }
  };

  const confirmDelete = async () => {
    if (!confirmDoc) return;
    if (confirmDoc.childrenCount > 0 && typed !== "DELETE") return;
    try {
      const r = await fetch(`${API_BASE}/documents/${encodeURIComponent(confirmDoc.id)}`, { method: "DELETE", credentials: "include" });
      if (!r.ok) throw new Error(`${r.status}: ${await r.text()}`);
      const deletedId = confirmDoc.id;
      setConfirmDoc(null); setTyped(""); await load(); if (selectedId === deletedId) onSelect("");
    } catch (e: any) { setError(e?.message || "Delete failed."); }
  };

  const renderNode = (node: TreeDoc, depth = 0) => (
    <div key={node.id}>
      <div style={{ display: "flex", alignItems: "center", gap: 4, padding: depth ? "4px 6px 4px 22px" : "6px 6px", borderRadius: 6, background: selectedId === node.id ? "var(--border)" : "transparent" }}>
        <button onClick={() => onSelect(node.id)} data-testid={`outline-${node.id}`} title={`Open ${node.title ?? node.type}`} style={{ flex: 1, textAlign: "left", border: 0, background: "transparent", cursor: "pointer", padding: 0, fontWeight: depth ? 400 : 600, fontSize: depth ? "0.82rem" : "0.88rem", color: "var(--text)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {node.title ?? node.type}
        </button>
        {node.type === "chapter" && (
          <button
            onClick={(e) => { e.stopPropagation(); void createScene(node.id, node.children.length); }}
            title="Add Scene under this chapter"
            style={{ border: "1px solid var(--border)", background: "var(--surface-0)", borderRadius: 4, padding: "2px 5px", fontSize: "0.68rem", cursor: "pointer", color: "var(--text-secondary)" }}
          >
            + Scene
          </button>
        )}
        <button onClick={() => { setConfirmDoc({ id: node.id, title: node.title ?? node.type, type: node.type, childrenCount: node.children.length }); setTyped(""); }} data-testid={`delete-${node.id}`} title={`Delete ${node.type}`} style={{ border: 0, background: "transparent", cursor: "pointer", color: "var(--text-subtle)" }}>✕</button>
      </div>
      {node.children.map((child) => renderNode(child, depth + 1))}
    </div>
  );

  return (
    <div style={{ padding: "0.75rem" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
        <div style={{ fontSize: "0.75rem", fontWeight: 700, letterSpacing: "0.05em", textTransform: "uppercase", color: "var(--text-muted)" }}>Outline</div>
        <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
          <button
            onClick={() => setAiModalOpen(true)}
            title="Generate multi-chapter outline with Long-Horizon Planner"
            style={{ border: "1px solid var(--border)", background: "var(--surface-0)", borderRadius: 4, padding: "2px 6px", fontSize: "0.68rem", cursor: "pointer", color: "var(--accent)" }}
          >
            ✦ AI Outline
          </button>
          {status === "ready" && (
            <span style={{ fontSize: "0.65rem", color: "var(--success-strong)" }}>
              {flatCount} sections{passageCount > 0 ? ` • ${passageCount} passages indexed` : ""}
            </span>
          )}
        </div>
      </div>

      {status === "loading" && <div style={{ color: "var(--text-muted)", fontSize: "0.8rem" }}>Loading documents…</div>}
      {status === "error" && (
        <div style={{ padding: 10, border: "1px solid var(--danger-border)", borderRadius: 8, background: "var(--surface-1)", color: "var(--danger-strong)", fontSize: "0.8rem" }}>
          <div>{error || "Could not load documents."}</div>
          <button onClick={() => void load()} style={{ marginTop: 8, padding: "4px 8px", border: "1px solid var(--danger-border)", background: "var(--surface-1)", borderRadius: 6, cursor: "pointer" }}>Retry</button>
        </div>
      )}
      {status === "empty" && (
        <div style={{ textAlign: "center", padding: "1rem 0.5rem", border: "1px dashed var(--border)", borderRadius: 8 }}>
          <div style={{ fontSize: "0.82rem", color: "var(--text-secondary)", marginBottom: 8 }}>No documents yet.</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <button onClick={() => void createChapter()} style={{ padding: "7px 12px", borderRadius: 6, border: 0, background: "var(--accent)", color: "var(--surface-1)", cursor: "pointer", fontSize: "0.8rem" }}>+ Create Chapter</button>
            <button onClick={() => setAiModalOpen(true)} style={{ padding: "6px 12px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--surface-0)", cursor: "pointer", fontSize: "0.75rem" }}>✦ Plan AI Outline</button>
          </div>
        </div>
      )}
      {status === "ready" && (
        <>
          {tree.map((n) => renderNode(n))}
          <div style={{ display: "flex", gap: 6, marginTop: 10 }}>
            <button onClick={() => void createChapter()} style={{ flex: 1, padding: 6, border: "1px dashed var(--border-strong)", borderRadius: 6, background: "var(--surface-1)", cursor: "pointer", fontSize: "0.78rem" }}>+ Chapter</button>
            <button onClick={() => setAiModalOpen(true)} style={{ padding: "6px 10px", border: "1px solid var(--border)", borderRadius: 6, background: "var(--surface-0)", cursor: "pointer", fontSize: "0.75rem", color: "var(--accent)" }}>✦ AI Plan</button>
          </div>
        </>
      )}

      {aiModalOpen && (
        <div style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,.45)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 10000, padding: 16 }}>
          <div style={{ background: "var(--surface-1)", borderRadius: 10, padding: 16, width: 420, maxWidth: "100%" }}>
            <h3 style={{ margin: "0 0 8px 0", fontSize: "1rem" }}>Generate Project Outline</h3>
            <p style={{ color: "var(--text-secondary)", fontSize: "0.8rem", margin: "0 0 10px 0" }}>
              Uses the long-horizon planner to generate chapter and scene structure with narrative goals and plot arcs.
            </p>
            <div style={{ marginBottom: 10 }}>
              <label style={{ display: "block", fontSize: "0.75rem", marginBottom: 4, color: "var(--text-muted)" }}>Target Chapters:</label>
              <input type="number" min={1} max={12} value={aiChapters} onChange={(e) => setAiChapters(Number(e.target.value) || 1)} style={{ width: "100%", boxSizing: "border-box", padding: 6, border: "1px solid var(--border)", borderRadius: 6, fontSize: "0.8rem" }} />
            </div>
            <div style={{ marginBottom: 12 }}>
              <label style={{ display: "block", fontSize: "0.75rem", marginBottom: 4, color: "var(--text-muted)" }}>Premise / Story Pitch:</label>
              <textarea value={aiPremise} onChange={(e) => setAiPremise(e.target.value)} rows={3} placeholder="e.g. A disgraced inquisitor must investigate a murder in the floating city of Veyra before the tide rises." style={{ width: "100%", boxSizing: "border-box", padding: 6, border: "1px solid var(--border)", borderRadius: 6, fontSize: "0.8rem", resize: "vertical" }} />
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button onClick={() => setAiModalOpen(false)} disabled={aiGenerating} style={{ padding: "6px 12px", border: "1px solid var(--border)", background: "var(--surface-1)", borderRadius: 6 }}>Cancel</button>
              <button onClick={handleGenerateOutline} disabled={aiGenerating} style={{ padding: "6px 14px", border: 0, background: "var(--accent)", color: "var(--surface-1)", borderRadius: 6, fontWeight: 600 }}>
                {aiGenerating ? "Planning Outline…" : "Generate Outline"}
              </button>
            </div>
          </div>
        </div>
      )}

      {confirmDoc && (
        <div style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,.45)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 10000, padding: 16 }}>
          <div style={{ background: "var(--surface-1)", borderRadius: 10, padding: 16, width: 380, maxWidth: "100%" }}>
            <h3 style={{ margin: 0 }}>Delete {confirmDoc.type}?</h3>
            <p style={{ color: "var(--text-secondary)", fontSize: "0.85rem" }}>This permanently removes “{confirmDoc.title}” and its descendants.</p>
            {confirmDoc.childrenCount > 0 && <><div style={{ color: "var(--danger-strong)", fontSize: "0.78rem", marginBottom: 6 }}>This document has {confirmDoc.childrenCount} child document(s). Type DELETE to confirm.</div><input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="DELETE" style={{ width: "100%", boxSizing: "border-box", padding: 7, border: "1px solid var(--border)", borderRadius: 6 }} /></>}
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 12 }}>
              <button onClick={() => { setConfirmDoc(null); setTyped(""); }} style={{ padding: "6px 10px", border: "1px solid var(--border)", background: "var(--surface-1)", borderRadius: 6 }}>Cancel</button>
              <button onClick={() => void confirmDelete()} disabled={confirmDoc.childrenCount > 0 && typed !== "DELETE"} style={{ padding: "6px 10px", border: 0, background: confirmDoc.childrenCount > 0 && typed !== "DELETE" ? "var(--border)" : "var(--danger)", color: "var(--surface-1)", borderRadius: 6 }}>Delete</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
