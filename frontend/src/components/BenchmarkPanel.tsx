import { useState } from "react";
import { API_BASE } from "../api";

const API = API_BASE;

export default function BenchmarkPanel() {
  const [results, setResults] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (size: string = "small") => {
    setLoading(true);
    setError(null);
    try {
      const r = await fetch(`${API}/benchmark/run`, {
        credentials: "include",
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sizes: [size], generations_per_size: 5 }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const data = await r.json();
      setResults(data.results);
    } catch (e: any) {
      setError(String(e.message ?? e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, padding: "0.75rem", fontSize: "0.8rem" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 8 }}>
        <strong>Benchmark</strong>
        <span style={{ fontSize: "0.65rem", background: "var(--purple-bg)", padding: "1px 6px", borderRadius: 999 }}>LFLLME.txt:1060</span>
      </div>

      <div style={{ display: "flex", gap: 6, marginBottom: 8 }}>
        <button onClick={() => run("small")} disabled={loading} data-testid="bench-small" style={btnStyle()}>Run small</button>
        <button onClick={() => run("medium")} disabled={loading} data-testid="bench-medium" style={btnStyle()}>Run medium</button>
        {loading && <span style={{ fontSize: "0.75rem", color: "var(--text-subtle)" }}>Running…</span>}
      </div>

      {error && <div style={{ color: "var(--danger)", fontSize: "0.75rem", marginBottom: 6 }}>Error: {error}</div>}

      {results && Object.entries(results).filter(([k]) => !k.startsWith("_")).map(([size, metrics]: any) => (
        <div key={size} style={{ marginBottom: 8, padding: 6, background: "var(--surface-0)", borderRadius: 6, border: "1px solid var(--surface-2)" }}>
          <div style={{ fontWeight: 600, marginBottom: 4 }}>{size} — overall {metrics.overall}</div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 4, fontSize: "0.75rem" }}>
            <div>Continuity: {(metrics.continuity_accuracy * 100).toFixed(0)}%</div>
            <div>Character: {(metrics.character_consistency * 100).toFixed(0)}%</div>
            <div>Style: {(metrics.style_consistency * 100).toFixed(0)}%</div>
            <div>Recall: {(metrics.retrieval_recall * 100).toFixed(0)}%</div>
            <div>Efficiency: {(metrics.context_efficiency * 100).toFixed(0)}%</div>
            <div>Accept: {(metrics.acceptance_rate * 100).toFixed(0)}%</div>
          </div>
          <div style={{ marginTop: 4, height: 4, background: "var(--border)", borderRadius: 2, overflow: "hidden" }}>
            <div style={{ width: `${metrics.overall * 100}%`, height: "100%", background: metrics.overall > 0.8 ? "var(--success)" : metrics.overall > 0.6 ? "var(--warning)" : "var(--danger)" }} />
          </div>
        </div>
      ))}

      {!results && !loading && <div style={{ fontSize: "0.7rem", color: "var(--text-subtle)" }}>Run a synthetic benchmark (isolated in-memory, no project DB mutation). See `backend/benchmark/runner.py`.</div>}
    </div>
  );
}

function btnStyle(): React.CSSProperties {
  return { padding: "4px 8px", border: "1px solid var(--border)", borderRadius: 6, background: "var(--surface-1)", cursor: "pointer", fontSize: "0.75rem" } as any;
}
