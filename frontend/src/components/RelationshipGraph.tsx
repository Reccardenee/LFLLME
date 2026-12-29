import { useEffect, useMemo, useState } from "react";
import { getEntities, getRelationshipGraph } from "../api";

interface Node { id: string; name: string; type: string }
interface Edge { source: string; target: string; relation: string; strength?: number; valid_from?: string; valid_to?: string }
const CHAPTER_MARKERS = ["all", "chapter_1", "chapter_5", "chapter_12", "chapter_18", "chapter_30"];

export default function RelationshipGraph({ projectId }: { projectId: string }) {
  const [nodes, setNodes] = useState<Node[]>([]);
  const [edges, setEdges] = useState<Edge[]>([]);
  const [temporalAt, setTemporalAt] = useState("all");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "empty" | "error">("loading");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setState("loading"); setError(null); setSelectedNodeId(null);
    // Empty projects have no entities — skip /graph entirely (backend also
    // returns {nodes: [], edges: []} when entity_id is omitted).
    getEntities(projectId)
      .then((ents) => {
        if (cancelled) return null;
        if (!Array.isArray(ents) || ents.length === 0) {
          setNodes([]); setEdges([]); setState("empty"); return null;
        }
        return getRelationshipGraph(projectId, undefined, 2, temporalAt === "all" ? undefined : temporalAt);
      })
      .then((data) => {
        if (cancelled || !data) return;
        const nextNodes = Array.isArray(data?.nodes) ? data.nodes : [];
        const nextEdges = Array.isArray(data?.edges) ? data.edges : [];
        setNodes(nextNodes); setEdges(nextEdges); setState(nextNodes.length ? "ready" : "empty");
      })
      .catch((e: any) => {
        if (cancelled) return;
        // Unknown entity / no data yet is an empty graph, not an error screen.
        if (/404/.test(e?.message || "")) { setNodes([]); setEdges([]); setState("empty"); return; }
        setNodes([]); setEdges([]); setState("error"); setError(e?.message || "Could not load relationships.");
      });
    return () => { cancelled = true; };
  }, [projectId, temporalAt]);

  const positions = useMemo(() => {
    const width = 260, height = 200, radius = Math.min(65, Math.max(35, nodes.length * 13)), cx = width / 2, cy = height / 2;
    return Object.fromEntries(nodes.map((n, i) => { const a = (i / Math.max(nodes.length, 1)) * Math.PI * 2 - Math.PI / 2; return [n.id, { x: cx + radius * Math.cos(a), y: cy + radius * Math.sin(a) }]; }));
  }, [nodes]);

  const relationColor = (relation: string) => /distrust|enemy|betray/i.test(relation) ? "var(--danger)" : /trust|allied|friend/i.test(relation) ? "var(--success)" : "var(--info)";

  return <div style={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, padding: "0.75rem" }}>
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}><h4 style={{ margin: 0, fontSize: "0.75rem", textTransform: "uppercase", letterSpacing: ".05em", color: "var(--text-muted)" }}>Relationship Graph</h4>{state === "ready" && <span style={{ fontSize: ".65rem", color: "var(--success-strong)" }}>{nodes.length} entities</span>}</div>
    <div style={{ display: "flex", gap: 4, overflowX: "auto", marginBottom: 6 }}>{CHAPTER_MARKERS.map((m) => <button key={m} onClick={() => setTemporalAt(m)} style={{ padding: "2px 6px", borderRadius: 4, border: "1px solid var(--border)", background: temporalAt === m ? "var(--accent)" : "var(--surface-0)", color: temporalAt === m ? "var(--surface-1)" : "var(--text-secondary)", fontSize: ".65rem", whiteSpace: "nowrap" }}>{m === "all" ? "All" : m.replace("_", " ")}</button>)}</div>
    {state === "loading" && <div style={{ padding: 20, textAlign: "center", color: "var(--text-muted)", fontSize: ".8rem" }}>Loading graph…</div>}
    {state === "error" && <div style={{ padding: 10, color: "var(--danger-strong)", background: "var(--surface-1)", border: "1px solid var(--danger-border)", borderRadius: 6, fontSize: ".78rem" }}>{error}</div>}
    {state === "empty" && <div style={{ padding: 20, textAlign: "center", color: "var(--text-muted)", fontSize: ".8rem" }}>No relationships are recorded for this project at this point in time.</div>}
    {state === "ready" && <>
      <div style={{ display: "flex", justifyContent: "center", background: "var(--surface-0)", borderRadius: 6, border: "1px solid var(--surface-2)" }}>
        <svg width={260} height={200} role="img" aria-label="Project relationship graph">
          {edges.map((e, i) => { const s = positions[e.source], t = positions[e.target]; if (!s || !t) return null; const c = relationColor(e.relation), selected = selectedNodeId === e.source || selectedNodeId === e.target; return <g key={i}><line x1={s.x} y1={s.y} x2={t.x} y2={t.y} stroke={c} strokeWidth={selected ? 2.5 : 1.5} opacity={selectedNodeId && !selected ? .3 : .85}/><text x={(s.x+t.x)/2} y={(s.y+t.y)/2-4} fontSize="7" textAnchor="middle" fill={c}>{e.relation.slice(0,12)}</text></g>; })}
          {nodes.map((n) => { const p = positions[n.id], selected = selectedNodeId === n.id; return <g key={n.id} onClick={() => setSelectedNodeId(selected ? null : n.id)} style={{ cursor: "pointer" }}><circle cx={p.x} cy={p.y} r={selected ? 16 : 13} fill={n.type === "location" ? "var(--warning-bg)" : "var(--info-bg-2)"} stroke={selected ? "var(--accent)" : "var(--info-strong)"}/><text x={p.x} y={p.y+3} fontSize="8" textAnchor="middle" fontWeight="600">{n.name.slice(0,4)}</text><text x={p.x} y={p.y+22} fontSize="7" textAnchor="middle" fill="var(--text-muted)">{n.name.slice(0,20)}</text></g>; })}
        </svg>
      </div>
      {selectedNodeId && (() => {
        const sel = nodes.find(n => n.id === selectedNodeId);
        if (!sel) return null;
        const connectedEdges = edges.filter(e => e.source === selectedNodeId || e.target === selectedNodeId);
        return (
          <div style={{ marginTop: 8, padding: "8px 10px", background: "var(--surface-0)", borderRadius: 6, border: "1px solid var(--border)", fontSize: ".75rem" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
              <div>
                Selected: <strong>{sel.name}</strong>{" "}
                <span style={{ fontSize: ".65rem", padding: "1px 6px", borderRadius: 4, background: sel.type === "location" ? "var(--warning-bg)" : "var(--info-bg-2)", color: "var(--text)" }}>
                  {sel.type}
                </span>
              </div>
              <button onClick={() => setSelectedNodeId(null)} style={{ border: "none", background: "transparent", cursor: "pointer", fontSize: ".8rem", color: "var(--text-muted)" }}>✕</button>
            </div>
            {connectedEdges.length === 0 ? (
              <div style={{ color: "var(--text-muted)", fontSize: ".7rem" }}>No active relationships at this chapter point.</div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                {connectedEdges.map((e, idx) => {
                  const isSource = e.source === selectedNodeId;
                  const otherId = isSource ? e.target : e.source;
                  const otherName = nodes.find(n => n.id === otherId)?.name || otherId;
                  const validInfo = e.valid_from ? `(from ${e.valid_from}${e.valid_to ? ` to ${e.valid_to}` : ""})` : e.valid_to ? `(until ${e.valid_to})` : "";
                  return (
                    <div key={idx} style={{ display: "flex", alignItems: "center", gap: 4, fontSize: ".7rem" }}>
                      <span style={{ color: relationColor(e.relation), fontWeight: 600 }}>
                        {isSource ? `→ ${e.relation}` : `← ${e.relation} by`}
                      </span>
                      <span><strong>{otherName}</strong></span>
                      {validInfo && <span style={{ color: "var(--text-subtle)", fontSize: ".65rem" }}>{validInfo}</span>}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        );
      })()}
    </>}
  </div>;
}
