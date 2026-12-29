import { useEffect, useState } from "react";
import { API_BASE, diffVersions, mergeVersions } from "../api";

const API = API_BASE;

interface Version {
  id: string;
  branch: string;
  version_number: number;
  message: string | null;
  snapshot: Record<string, unknown>;
  event_cursor: number | null;
}

export default function BranchPanel({ projectId }: { projectId: string }) {
  const [versions, setVersions] = useState<Version[]>([]);
  const [branch, setBranch] = useState("main");
  const [live, setLive] = useState(false);
  const [ours, setOurs] = useState("");
  const [theirs, setTheirs] = useState("");
  const [diff, setDiff] = useState<{ conflicts: { field: string; base: unknown; ours: unknown; theirs: unknown }[]; auto_merge: Record<string, unknown>; has_conflicts: boolean } | null>(null);
  const [mergeMsg, setMergeMsg] = useState<string | null>(null);
  const [snapshotMessage, setSnapshotMessage] = useState("");

  const load = async (br = branch) => {
    try {
      const r = await fetch(`${API}/versions?project_id=${encodeURIComponent(projectId)}${br ? `&branch=${encodeURIComponent(br)}` : ""}`, { credentials: "include" });
      if (!r.ok) throw new Error(String(r.status));
      const data = await r.json();
      setVersions(Array.isArray(data) ? data : []);
      setLive(true);
    } catch {
      setLive(false);
    }
  };

  useEffect(() => {
    load(branch);
  }, [projectId, branch]);

  // Load all versions for diff selectors (all branches)
  const [allVersions, setAllVersions] = useState<Version[]>([]);
  useEffect(() => {
    (async () => {
      try {
        const r = await fetch(`${API}/versions?project_id=${encodeURIComponent(projectId)}`, { credentials: "include" });
        if (r.ok) setAllVersions(await r.json());
      } catch {}
    })();
  }, [projectId, versions]);

  const branches = Array.from(new Set(["main", "branch-A", ...versions.map((v) => v.branch), branch])).filter(Boolean).sort();
  const allBranches = branches;

  const createSnapshot = async () => {
    try {
      const stateRes = await fetch(`${API}/projects/${encodeURIComponent(projectId)}/state`, { credentials: "include" });
      if (!stateRes.ok) throw new Error(`state ${stateRes.status}`);
      const state = await stateRes.json();
      const latest = versions.filter(v => v.branch === branch).sort((a,b)=>b.version_number-a.version_number)[0];
      const r = await fetch(`${API}/versions`, { method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ project_id: projectId, branch, parent_version_id: latest?.id ?? null, snapshot: state, message: snapshotMessage || `Snapshot ${branch}` }) });
      if (!r.ok) throw new Error(`${r.status}: ${await r.text()}`);
      setSnapshotMessage("");
      await load(branch);
      setAllVersions(await (await fetch(`${API}/versions?project_id=${encodeURIComponent(projectId)}`, { credentials: "include" })).json());
    } catch (e: unknown) { setMergeMsg(`Snapshot failed: ${(e as Error).message}`); }
  };

  const handleDiff = async () => {
    if (!ours || !theirs) return;
    try {
      const res = await diffVersions(projectId, ours, theirs);
      setDiff(res);
      setMergeMsg(null);
    } catch (e: unknown) {
      setDiff(null);
      setMergeMsg(`Diff failed: ${(e as Error).message}`);
    }
  };

  const handleMerge = async () => {
    if (!ours || !theirs) return;
    const resolved: Record<string, unknown> = {};
    // For conflicts, pick ours by default (user can edit via prompt - simple: choose ours)
    if (diff?.conflicts) {
      for (const c of diff.conflicts) {
        // default to ours; in real UI would let user pick per field
        resolved[c.field] = c.ours;
      }
    }
    try {
      const res = await mergeVersions(projectId, ours, theirs, diff?.has_conflicts ? resolved : undefined, undefined, "main", `Merge ${ours.slice(0, 6)} into main`);
      setMergeMsg(`Merged as v${res.version_number} on ${res.branch} (${res.id.slice(0, 6)})`);
      load(branch);
    } catch (e: unknown) {
      setMergeMsg(`Merge failed: ${(e as Error).message}`);
    }
  };

  return (
    <div style={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, padding: "0.75rem", fontSize: "0.8rem" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 8 }}>
        <strong>Versions & Branches</strong>
        <span style={{ fontSize: "0.65rem", color: live ? "var(--success-strong)" : "var(--danger-strong)" }}>{live ? "live" : "unavailable"}</span>
      </div>

      <div style={{ display: "flex", gap: 6, marginBottom: 8, flexWrap: "wrap" }}>
        <input value={snapshotMessage} onChange={e=>setSnapshotMessage(e.target.value)} placeholder="Snapshot message" style={{ flex: 1, minWidth: 110, padding: "4px 6px", border: "1px solid var(--border)", borderRadius: 6, fontSize: ".72rem" }} />
        <button onClick={()=>void createSnapshot()} disabled={!live} style={{ padding: "4px 8px", border: "1px solid var(--border)", background: "var(--surface-1)", borderRadius: 6, fontSize: ".7rem" }}>Create snapshot</button>
        {allBranches.map((b) => (
          <button
            key={b}
            onClick={() => setBranch(b)}
            data-testid={`branch-${b}`}
            style={{
              padding: "4px 8px",
              borderRadius: 999,
              border: "1px solid var(--border)",
              background: branch === b ? "var(--accent)" : "var(--surface-1)",
              color: branch === b ? "var(--surface-1)" : "var(--text)",
              cursor: "pointer",
              fontSize: "0.75rem",
            }}
          >
            {b}
          </button>
        ))}
      </div>

      {versions.length === 0 ? (
        <div style={{ fontSize: "0.75rem", color: "var(--text-subtle)" }}>
          No versions yet. Create a snapshot from the project history workflow.
        </div>
      ) : (
        <div style={{ maxHeight: 160, overflowY: "auto", border: "1px solid var(--surface-2)", borderRadius: 6, padding: 6, background: "var(--surface-0)" }}>
          {versions.map((v) => (
            <div key={v.id} style={{ display: "flex", justifyContent: "space-between", padding: "4px 0", borderBottom: "1px solid var(--surface-1)", fontSize: "0.75rem" }}>
              <span>
                <strong>v{v.version_number}</strong> {v.branch} — {v.message ?? "snapshot"} {v.event_cursor != null ? `cursor:${v.event_cursor}` : ""}
              </span>
              <span style={{ color: "var(--text-subtle)", fontSize: "0.7rem" }}>{v.id.slice(0, 6)}</span>
            </div>
          ))}
        </div>
      )}

      {/* Diff / Merge */}
      <div style={{ marginTop: 10, borderTop: "1px solid var(--border)", paddingTop: 8 }}>
        <div style={{ fontWeight: 600, marginBottom: 4, fontSize: "0.75rem" }}>Diff & Merge (event-diff 3-way)</div>
        <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginBottom: 6 }}>
          <select value={ours} onChange={(e) => setOurs(e.target.value)} style={{ flex: 1, minWidth: 80, fontSize: "0.7rem", padding: "4px" }}>
            <option value="">Ours (v…)</option>
            {allVersions.map((v) => (
              <option key={v.id} value={v.id}>
                v{v.version_number} {v.branch} {v.id.slice(0, 6)}
              </option>
            ))}
          </select>
          <select value={theirs} onChange={(e) => setTheirs(e.target.value)} style={{ flex: 1, minWidth: 80, fontSize: "0.7rem", padding: "4px" }}>
            <option value="">Theirs (v…)</option>
            {allVersions.map((v) => (
              <option key={v.id} value={v.id}>
                v{v.version_number} {v.branch} {v.id.slice(0, 6)}
              </option>
            ))}
          </select>
        </div>
        <div style={{ display: "flex", gap: 6, marginBottom: 6 }}>
          <button onClick={handleDiff} disabled={!ours || !theirs} style={{ padding: "4px 8px", fontSize: "0.7rem", borderRadius: 6, border: "1px solid var(--border)", cursor: !ours || !theirs ? "not-allowed" : "pointer", background: "var(--surface-1)" }}>
            Diff
          </button>
          <button onClick={handleMerge} disabled={!ours || !theirs} style={{ padding: "4px 8px", fontSize: "0.7rem", borderRadius: 6, border: "none", background: "var(--accent)", color: "var(--surface-1)", cursor: !ours || !theirs ? "not-allowed" : "pointer" }}>
            Merge 
          </button>
        </div>
        {diff && (
          <div style={{ fontSize: "0.7rem", background: "var(--surface-0)", border: "1px solid var(--surface-2)", borderRadius: 6, padding: 6, maxHeight: 100, overflowY: "auto" }}>
            {diff.has_conflicts ? (
              <>
                <div style={{ color: "var(--danger)", fontWeight: 600 }}>Conflicts: {diff.conflicts.length}</div>
                {diff.conflicts.map((c, i) => (
                  <div key={i} style={{ marginTop: 4 }}>
                    <code>{c.field}</code>: base:{String(c.base)} → ours:{String(c.ours)} vs theirs:{String(c.theirs)}
                  </div>
                ))}
                <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>Auto-merged keys: {Object.keys(diff.auto_merge).length}</div>
              </>
            ) : (
              <div style={{ color: "var(--success)" }}>No conflicts — auto-merge {Object.keys(diff.auto_merge).length} keys</div>
            )}
          </div>
        )}
        {mergeMsg && <div style={{ fontSize: "0.7rem", color: mergeMsg.includes("failed") ? "var(--danger)" : "var(--success)", marginTop: 4 }}>{mergeMsg}</div>}
      </div>

    </div>
  );
}
