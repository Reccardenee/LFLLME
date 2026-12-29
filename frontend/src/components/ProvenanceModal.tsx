import { useEffect, useState } from "react";
import { getFact } from "../api";

export default function ProvenanceModal({ factId, onClose }: { factId: string | null; onClose: () => void }) {
  const [fact, setFact] = useState<any | null>(null); const [loading, setLoading] = useState(false); const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (!factId) return; let cancelled=false; setLoading(true); setError(null); setFact(null); getFact(factId).then(v=>{if(!cancelled)setFact(v)}).catch(e=>{if(!cancelled)setError(e?.message?.includes("404") ? "Fact not found." : (e?.message||"Could not load fact."))}).finally(()=>{if(!cancelled)setLoading(false)}); return ()=>{cancelled=true}; }, [factId]);
  if (!factId) return null;
  return <div data-testid="provenance-modal" onClick={onClose} style={{position:"fixed",inset:0,background:"rgba(0,0,0,.3)",display:"flex",alignItems:"center",justifyContent:"center",zIndex:10000,padding:16}}>
    <div onClick={e=>e.stopPropagation()} style={{background:"var(--surface-1)",borderRadius:12,padding:16,width:520,maxWidth:"100%",boxShadow:"0 10px 30px rgba(0,0,0,.2)"}}>
      <div style={{display:"flex",justifyContent:"space-between",alignItems:"center",marginBottom:10}}><strong>Fact Provenance</strong><button onClick={onClose} data-testid="provenance-close" style={{border:"1px solid var(--border)",background:"var(--surface-1)",borderRadius:6,padding:"4px 8px",cursor:"pointer"}}>Close</button></div>
      {loading && <div style={{fontSize:".85rem",color:"var(--text-muted)"}}>Loading…</div>}
      {error && <div style={{fontSize:".85rem",color:"var(--danger-strong)",background:"var(--danger-bg)",border:"1px solid var(--danger-border)",padding:8,borderRadius:6}}>{error}</div>}
      {fact && <div style={{fontSize:".85rem",display:"flex",flexDirection:"column",gap:8}}><div><strong>Fact: {fact.key ?? fact.id}</strong> = {String(fact.value)}</div><div>Source: {fact.source ?? "—"} · Confidence: {fact.confidence ?? "—"} · {fact.is_locked ? "locked" : fact.status ?? "editable"}</div><pre style={{margin:0,whiteSpace:"pre-wrap",background:"var(--surface-0)",border:"1px solid var(--surface-2)",borderRadius:6,padding:8,fontSize:".72rem"}}>{JSON.stringify(fact.provenance ?? {}, null, 2)}</pre></div>}
    </div>
  </div>;
}
