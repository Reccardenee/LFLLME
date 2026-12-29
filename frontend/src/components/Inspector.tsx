import { useEffect, useState, useCallback } from "react";
import { getEntities, getFacts, getStyle, createEntity, createFact, lockFact, unlockFact } from "../api";
import BenchmarkPanel from "./BenchmarkPanel";
import BranchPanel from "./BranchPanel";
import ProvenanceModal from "./ProvenanceModal";
import ImportPanel from "./ImportPanel";
import RelationshipGraph from "./RelationshipGraph";
import BookAnalysisPanel from "./BookAnalysisPanel";
import ResearchPanel from "./ResearchPanel";

export default function Inspector({ projectId, importKey = 0, onImportComplete }: { projectId: string; importKey?: number; onImportComplete?: () => void }) {
  const [entities, setEntities] = useState<any[]>([]);
  const [facts, setFacts] = useState<any[]>([]);
  const [style, setStyle] = useState<any | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "partial" | "error">("loading");
  const [error, setError] = useState<string | null>(null);
  const [selectedFactId, setSelectedFactId] = useState<string | null>(null);

  // Entity creation form
  const [showAddEntity, setShowAddEntity] = useState(false);
  const [entityName, setEntityName] = useState("");
  const [entityType, setEntityType] = useState("character");
  const [entityRole, setEntityRole] = useState("");
  const [entitySubmitting, setEntitySubmitting] = useState(false);

  // Fact creation form
  const [showAddFact, setShowAddFact] = useState(false);
  const [factKey, setFactKey] = useState("");
  const [factValue, setFactValue] = useState("");
  const [factType, setFactType] = useState("canon");
  const [factEntityId, setFactEntityId] = useState("");
  const [factSubmitting, setFactSubmitting] = useState(false);

  const [lockSubmittingId, setLockSubmittingId] = useState<string | null>(null);

  const loadData = useCallback(() => {
    let cancelled = false;
    setState("loading");
    setError(null);
    Promise.allSettled([getEntities(projectId), getFacts(projectId), getStyle(projectId)]).then((rs) => {
      if (cancelled) return;
      let failures = 0;
      if (rs[0].status === "fulfilled") setEntities(Array.isArray(rs[0].value) ? rs[0].value : []);
      else failures++;
      if (rs[1].status === "fulfilled") setFacts(Array.isArray(rs[1].value) ? rs[1].value : []);
      else failures++;
      if (rs[2].status === "fulfilled") setStyle(rs[2].value);
      else setStyle(null);
      setState(failures === 3 ? "error" : failures ? "partial" : "ready");
      if (failures) setError("Some project data could not be loaded.");
    });
    return () => { cancelled = true; };
  }, [projectId]);

  useEffect(() => {
    return loadData();
  }, [loadData, importKey]);

  const handleCreateEntity = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!entityName.trim() || !projectId) return;
    setEntitySubmitting(true);
    try {
      await createEntity({
        project_id: projectId,
        name: entityName.trim(),
        type: entityType,
        profile: entityRole.trim() ? { role: entityRole.trim() } : undefined,
      });
      setEntityName(""); setEntityRole(""); setShowAddEntity(false);
      const updated = await getEntities(projectId);
      setEntities(Array.isArray(updated) ? updated : []);
    } catch (err: any) {
      alert(`Failed to create entity: ${err?.message || "Unknown error"}`);
    } finally {
      setEntitySubmitting(false);
    }
  };

  const handleCreateFact = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!factKey.trim() || !factValue.trim() || !projectId) return;
    setFactSubmitting(true);
    try {
      await createFact({
        project_id: projectId,
        key: factKey.trim(),
        value: factValue.trim(),
        type: factType,
        entity_id: factEntityId.trim() || null,
      });
      setFactKey(""); setFactValue(""); setShowAddFact(false);
      const updated = await getFacts(projectId);
      setFacts(Array.isArray(updated) ? updated : []);
    } catch (err: any) {
      alert(`Failed to create fact: ${err?.message || "Unknown error"}`);
    } finally {
      setFactSubmitting(false);
    }
  };

  const handleToggleLock = async (fact: any, ev: React.MouseEvent) => {
    ev.stopPropagation();
    if (!fact?.id) return;
    setLockSubmittingId(fact.id);
    try {
      if (fact.is_locked) await unlockFact(fact.id);
      else await lockFact(fact.id);
      const updated = await getFacts(projectId);
      setFacts(Array.isArray(updated) ? updated : []);
    } catch (err: any) {
      alert(`Lock toggle failed: ${err?.message || "Unknown error"}`);
    } finally {
      setLockSubmittingId(null);
    }
  };

  const sectionStyle = { fontSize: "0.8rem", textTransform: "uppercase" as const, letterSpacing: "0.05em", color: "var(--text-muted)", margin: "0 0 .5rem" };
  const headerRow: React.CSSProperties = { display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.5rem" };
  const smallBtn: React.CSSProperties = { fontSize: "0.72rem", padding: "2px 7px", borderRadius: 4, border: "1px solid var(--border)", background: "var(--surface-1)", color: "var(--accent)", cursor: "pointer" };
  const formBox: React.CSSProperties = { background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 6, padding: 8, marginBottom: 8, display: "flex", flexDirection: "column", gap: 6, fontSize: "0.78rem" };
  const inputStyle: React.CSSProperties = { padding: "4px 6px", border: "1px solid var(--border)", borderRadius: 4, fontSize: "0.78rem" };
  const submitBtn: React.CSSProperties = { padding: "4px 8px", background: "var(--accent)", color: "var(--surface-1)", border: "none", borderRadius: 4, cursor: "pointer", fontSize: "0.75rem", fontWeight: 600 };

  if (state === "error") return <div style={{ color: "var(--danger-strong)", background: "var(--surface-1)", border: "1px solid var(--danger-border)", borderRadius: 8, padding: 12, fontSize: ".8rem" }}>{error}</div>;

  return <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
    {state === "loading" && <div style={{ fontSize: ".8rem", color: "var(--text-muted)" }}>Loading project state…</div>}
    {state !== "loading" && <>
      {/* ── Entities ── */}
      <section>
        <div style={headerRow}>
          <h3 style={sectionStyle}>Entities</h3>
          <button type="button" style={smallBtn} onClick={() => setShowAddEntity(!showAddEntity)}>{showAddEntity ? "Cancel" : "+ Entity"}</button>
        </div>
        {showAddEntity && (
          <form onSubmit={handleCreateEntity} style={formBox}>
            <input type="text" placeholder="Entity name (e.g. Elena)" value={entityName} onChange={(e) => setEntityName(e.target.value)} required style={inputStyle} />
            <select value={entityType} onChange={(e) => setEntityType(e.target.value)} style={inputStyle}>
              <option value="character">Character</option>
              <option value="location">Location</option>
              <option value="item">Item / Artifact</option>
              <option value="concept">Concept / Magic</option>
              <option value="organization">Organization</option>
            </select>
            <input type="text" placeholder="Role / Bio summary (optional)" value={entityRole} onChange={(e) => setEntityRole(e.target.value)} style={inputStyle} />
            <button type="submit" disabled={entitySubmitting || !entityName.trim()} style={submitBtn}>{entitySubmitting ? "Adding…" : "Add Entity"}</button>
          </form>
        )}
        {entities.length ? entities.slice(0, 12).map((e) => (
          <div key={e.id} style={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, padding: 8, marginBottom: 6, fontSize: ".82rem" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontWeight: 600 }}>{e.name}</span>
              <span style={{ fontSize: "0.7rem", padding: "1px 5px", background: "var(--surface-2)", borderRadius: 4, color: "var(--text-muted)" }}>{e.type}</span>
            </div>
            {e.profile && <div style={{ marginTop: 3, color: "var(--text-secondary)", fontSize: "0.75rem", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{typeof e.profile === "string" ? e.profile : JSON.stringify(e.profile)}</div>}
          </div>
        )) : <div style={{ color: "var(--text-muted)", fontSize: ".8rem" }}>No entities yet. Import a source or create one.</div>}
      </section>

      {/* ── Canon Facts ── */}
      <section>
        <div style={headerRow}>
          <h3 style={sectionStyle}>Canon Facts</h3>
          <button type="button" style={smallBtn} onClick={() => setShowAddFact(!showAddFact)}>{showAddFact ? "Cancel" : "+ Fact"}</button>
        </div>
        {showAddFact && (
          <form onSubmit={handleCreateFact} style={formBox}>
            <input type="text" placeholder="Key (e.g. age, loyalty, secret)" value={factKey} onChange={(e) => setFactKey(e.target.value)} required style={inputStyle} />
            <input type="text" placeholder="Value (e.g. 34, loyal to Crown)" value={factValue} onChange={(e) => setFactValue(e.target.value)} required style={inputStyle} />
            <div style={{ display: "flex", gap: 4 }}>
              <select value={factType} onChange={(e) => setFactType(e.target.value)} style={{ ...inputStyle, flex: 1 }}>
                <option value="canon">Canon</option><option value="belief">Belief</option><option value="goal">Goal</option><option value="state">State</option><option value="background">Background</option>
              </select>
              {entities.length > 0 && (
                <select value={factEntityId} onChange={(e) => setFactEntityId(e.target.value)} style={{ ...inputStyle, flex: 1 }}>
                  <option value="">(No entity)</option>
                  {entities.map((ent) => <option key={ent.id} value={ent.id}>{ent.name}</option>)}
                </select>
              )}
            </div>
            <button type="submit" disabled={factSubmitting || !factKey.trim() || !factValue.trim()} style={submitBtn}>{factSubmitting ? "Adding…" : "Add Fact"}</button>
          </form>
        )}
        {facts.length ? facts.slice(0, 15).map((f) => (
          <div key={f.id} onClick={() => setSelectedFactId(f.id)} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "5px 0", borderBottom: "1px solid var(--surface-2)", fontSize: ".78rem", cursor: "pointer" }}>
            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1 }} title="Click to view provenance">{f.key}: {String(f.value)}</span>
            <button type="button" title={f.is_locked ? "Click to unlock" : "Click to lock as canonical"} onClick={(ev) => handleToggleLock(f, ev)} disabled={lockSubmittingId === f.id}
              style={{ background: "none", border: "1px solid var(--border)", borderRadius: 3, cursor: "pointer", padding: "1px 5px", fontSize: "0.7rem", color: f.is_locked ? "var(--warning-text, #b45309)" : "var(--text-muted)" }}
            >{f.is_locked ? "Locked" : (f.status || "proposed")}</button>
          </div>
        )) : <div style={{ color: "var(--text-muted)", fontSize: ".8rem" }}>No facts yet.</div>}
      </section>

      {/* ── Style Profile ── */}
      <section><h3 style={sectionStyle}>Style Profile</h3><div style={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, padding: 10, fontSize: ".8rem" }}>{style ? <><div>POV: {style.profile?.pov ?? "—"}</div><div>Tense: {style.profile?.tense ?? "—"}</div><div>Average sentence length: {style.profile?.avg_sentence_length ?? "—"}</div></> : <div style={{ color: "var(--text-muted)" }}>No style profile configured.</div>}</div></section>

      {/* ── Research ── */}
      <ResearchPanel projectId={projectId} onFactCreated={() => { loadData(); }} onSelectFact={setSelectedFactId} />

      <RelationshipGraph projectId={projectId} /><BranchPanel projectId={projectId} /><ImportPanel projectId={projectId} onImported={onImportComplete} /><BenchmarkPanel />
    </>}
    <ProvenanceModal factId={selectedFactId} onClose={() => setSelectedFactId(null)} />
    <BookAnalysisPanel projectId={projectId} refreshKey={importKey} onApproved={onImportComplete} />
  </div>;
}
