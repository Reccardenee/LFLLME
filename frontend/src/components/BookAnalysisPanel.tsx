import { useEffect, useState } from "react";
import { analyzeBook, approveBookAnalysis, getBookAnalyses, getDocuments } from "../api";

type Props = { projectId: string; refreshKey?: number; onApproved?: () => void };

type Analysis = {
  id: string; document_id: string; source_title?: string; status: string; provider?: string; model?: string; summary?: string;
  proposals: { entities?: any[]; facts?: any[]; relationships?: any[]; events?: any[]; style?: Record<string, any>; knowledge_boundaries?: any[] };
  error?: string;
};

export default function BookAnalysisPanel({ projectId, refreshKey = 0, onApproved }: Props) {
  const [docs, setDocs] = useState<any[]>([]);
  const [analyses, setAnalyses] = useState<Analysis[]>([]);
  const [documentId, setDocumentId] = useState("");
  const [selected, setSelected] = useState<Analysis | null>(null);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [lastMaxChunks, setLastMaxChunks] = useState(6);
  const [checks, setChecks] = useState({ entities: [] as number[], facts: [] as number[], relationships: [] as number[], events: [] as number[], style: true, knowledge: true });

  useEffect(() => {
    Promise.all([getDocuments(projectId), getBookAnalyses(projectId)]).then(([d, a]) => {
      setDocs(Array.isArray(d) ? d : []); setAnalyses(Array.isArray(a) ? a : []);
      const chapters = (Array.isArray(d) ? d : []).filter((x: any) => x.type === "chapter" || x.type === "scene");
      if (!documentId && chapters.length) setDocumentId(chapters[0].id);
      const ready = (Array.isArray(a) ? a : []).find((x: Analysis) => x.status === "ready_for_review");
      if (ready) selectAnalysis(ready);
    }).catch((e) => setMessage(e.message));
  }, [projectId, refreshKey]);

  const selectAnalysis = (a: Analysis) => {
    setSelected(a);
    setChecks({
      entities: (a.proposals.entities || []).map((_, i) => i), facts: (a.proposals.facts || []).map((_, i) => i),
      relationships: (a.proposals.relationships || []).map((_, i) => i), events: (a.proposals.events || []).map((_, i) => i),
      style: !!Object.keys(a.proposals.style || {}).length, knowledge: (a.proposals.knowledge_boundaries || []).length > 0,
    });
  };

  const runAnalysis = async (maxChunks = 6) => {
    if (!documentId || loading) return;
    setLoading(true); setMessage(null); setLastMaxChunks(maxChunks);
    try {
      const queued = await analyzeBook(projectId, documentId, maxChunks);
      setAnalyses(prev => [queued, ...prev.filter(x => x.id !== queued.id)]);
      setMessage("Analysis queued. Reading the source with the configured LLM…");
      for (let i = 0; i < 600; i += 1) {
        await new Promise(r => setTimeout(r, 1000));
        const list = await getBookAnalyses(projectId);
        const latest = (Array.isArray(list) ? list : []).find((x: Analysis) => x.id === queued.id);
        if (!latest) continue;
        setAnalyses(Array.isArray(list) ? list : []);
        if (latest.status === "ready_for_review") {
          selectAnalysis(latest);
          setMessage("Analysis complete. Review the proposals below before applying them.");
          break;
        }
        if (latest.status === "failed") {
          throw new Error(latest.error || "Book analysis failed");
        }
      }
    } catch (e: any) { setMessage(e.message); }
    finally { setLoading(false); }
  };

  const approve = async () => {
    if (!selected || loading || selected.status !== "ready_for_review") return;
    setLoading(true); setMessage(null);
    try {
      const result = await approveBookAnalysis(projectId, selected.id, {
        entity_indexes: checks.entities, fact_indexes: checks.facts, relationship_indexes: checks.relationships, event_indexes: checks.events,
        approve_style: checks.style, approve_knowledge_boundaries: checks.knowledge,
      });
      setMessage(`Applied: ${JSON.stringify(result.created)}`); setSelected(null); setAnalyses(prev => prev.map(x => x.id === selected.id ? { ...x, status: "approved" } : x)); onApproved?.();
    } catch (e: any) { setMessage(e.message); }
    finally { setLoading(false); }
  };

  const toggle = (group: keyof typeof checks, index: number) => {
    const current = checks[group] as number[];
    (setChecks as any)({ ...checks, [group]: current.includes(index) ? current.filter(i => i !== index) : [...current, index].sort((a,b)=>a-b) });
  };

  const section = (title: string, items: any[] | undefined, group: "entities" | "facts" | "relationships" | "events", render: (x:any)=>string) => !items?.length ? null : (
    <div style={{ marginTop: 10 }}><strong>{title} ({items.length})</strong>{items.map((item, i) => <label key={i} style={{display:"block", marginTop:5, fontSize:".74rem"}}><input type="checkbox" checked={(checks[group] as number[]).includes(i)} onChange={() => toggle(group, i)} /> {render(item)}{item.evidence && <div style={{marginLeft:20,color:"var(--text-muted)",fontStyle:"italic"}}>“{item.evidence}”</div>}</label>)}</div>
  );

  const candidates = docs.filter(d => ["chapter", "scene"].includes(d.type));
  return <div style={{ background:"var(--surface-1)", border:"1px solid var(--border)", borderRadius:8, padding:".75rem", fontSize:".8rem", marginTop:10 }}>
    <strong>Analyze Book / Build Project</strong>
    <p style={{margin:"4px 0", color:"var(--text-secondary)", fontSize:".72rem"}}>Uses the configured real LLM. It never promotes findings to canon without your approval.</p>
    <select value={documentId} onChange={e=>setDocumentId(e.target.value)} style={{width:"100%",padding:5,marginTop:6}}>
      <option value="">Select imported chapter/source</option>{candidates.map(d=><option key={d.id} value={d.id}>{d.type}: {d.title || d.id.slice(0,8)}</option>)}
    </select>
    <button onClick={() => void runAnalysis(6)} disabled={!documentId || loading} style={{marginTop:7,padding:"5px 9px",border:"1px solid var(--border-strong)",borderRadius:6,background:loading?"var(--surface-2)":"var(--accent)",color:loading?"var(--text-secondary)":"var(--surface-1)"}}>{loading?"Analyzing…":"Analyze source"}</button>
    {analyses.filter(a=>a.status!=="approved").length>0 && <div style={{marginTop:8}}><strong>Analyses</strong>{analyses.filter(a=>a.status!=="approved").slice(0,4).map(a=><button key={a.id} onClick={()=>selectAnalysis(a)} style={{display:"block",width:"100%",textAlign:"left",marginTop:4,padding:5,border:"1px solid var(--border)",background:selected?.id===a.id?"var(--surface-2)":"var(--surface-1)",borderRadius:5}}>{a.source_title || "Analysis"} — {a.status}{a.status==="failed" && a.error ? `: ${a.error.slice(0,120)}` : ""}</button>)}</div>}
    {selected && <div style={{marginTop:10,borderTop:"1px solid var(--border)",paddingTop:8}}>
      <div style={{fontWeight:700}}>Review proposals</div>
      {selected.status === "failed"
        ? <div style={{color:"var(--danger-strong)",fontSize:".74rem",marginTop:3}}>{selected.error || "Analysis failed."}
            <button onClick={() => void runAnalysis(lastMaxChunks)} disabled={loading} style={{marginLeft:6,padding:"3px 8px",border:"1px solid var(--danger-border)",background:"var(--surface-1)",borderRadius:5,cursor:"pointer",fontSize:".72rem"}}>Retry</button>
            {/too large for one analysis/i.test(selected.error || "") && <div style={{marginTop:4,color:"var(--text-secondary)"}}>Tip: select a single chapter/scene above instead of the whole book.</div>}
          </div>
        : <div style={{color:"var(--text-secondary)",fontSize:".72rem",marginTop:3}}>{selected.summary || "No summary returned."}</div>}
      {section("Entities", selected.proposals.entities, "entities", x=>`${x.name} (${x.type}) — ${x.description || ""}`)}
      {section("Facts", selected.proposals.facts, "facts", x=>`${x.entity_name}.${x.key} = ${String(x.value)}`)}
      {section("Relationships", selected.proposals.relationships, "relationships", x=>`${x.source_name} —${x.relation}→ ${x.target_name}`)}
      {section("Timeline", selected.proposals.events, "events", x=>`${x.timestamp || "unspecified"}: ${x.label || x.description}`)}
      {Object.keys(selected.proposals.style || {}).length>0 && <label style={{display:"block",marginTop:10}}><input type="checkbox" checked={checks.style} onChange={e=>setChecks({...checks,style:e.target.checked})}/> Apply style profile</label>}
      {(selected.proposals.knowledge_boundaries || []).length>0 && <label style={{display:"block",marginTop:5}}><input type="checkbox" checked={checks.knowledge} onChange={e=>setChecks({...checks,knowledge:e.target.checked})}/> Save character knowledge boundaries</label>}
      <button onClick={approve} disabled={loading || selected.status !== "ready_for_review"} style={{marginTop:10,padding:"6px 10px",background:loading || selected.status !== "ready_for_review"?"var(--text-subtle)":"var(--success-strong)",color:"var(--surface-1)",border:0,borderRadius:6}}>{loading?"Applying…":"Apply selected proposals"}</button>
    </div>}
    {message && <div style={{marginTop:7,fontSize:".7rem",color:message.toLowerCase().includes("failed")||message.toLowerCase().includes("error")?"var(--danger)":"var(--success-strong)"}}>{message}</div>}
  </div>;
}
