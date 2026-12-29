import { useEffect, useState } from "react";
import { getResearchFacts, researchTopic } from "../api";

interface Finding {
  claim: string;
  evidence: string;
  source: string;
  confidence?: number;
  source_url?: string;
  source_title?: string;
}

interface Props {
  projectId: string;
  onFactCreated?: () => void;
  onSelectFact?: (factId: string) => void;
}

export default function ResearchPanel({ projectId, onFactCreated, onSelectFact }: Props) {
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [researchFacts, setResearchFacts] = useState<any[]>([]);

  const loadFacts = async () => {
    if (!projectId) return;
    try {
      const list = await getResearchFacts(projectId);
      setResearchFacts(Array.isArray(list) ? list : []);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadFacts();
  }, [projectId]);

  const handleResearch = async () => {
    if (!query.trim() || loading || !projectId) return;
    setLoading(true);
    setError(null);
    setFindings([]);
    try {
      const res = await researchTopic(projectId, query.trim(), 3);
      setFindings(res.findings || []);
      await loadFacts();
      onFactCreated?.();
    } catch (e: any) {
      setError(e?.message || "Research failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      style={{
        background: "var(--surface-1)",
        border: "1px solid var(--border)",
        borderRadius: 8,
        padding: "0.75rem",
        fontSize: "0.8rem",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
        <strong style={{ fontSize: "0.75rem", textTransform: "uppercase", letterSpacing: ".05em", color: "var(--text-muted)" }}>
          Fact & Web Research
        </strong>
        {researchFacts.length > 0 && (
          <span style={{ fontSize: "0.65rem", color: "var(--success-strong)" }}>
            {researchFacts.length} research facts
          </span>
        )}
      </div>

      <p style={{ margin: "2px 0 8px 0", color: "var(--text-secondary)", fontSize: "0.72rem" }}>
        Discover historical facts, real-world constraints, and citations via Tavily or configured provider.
      </p>

      <div style={{ display: "flex", gap: 6, marginBottom: 8 }}>
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && handleResearch()}
          placeholder="e.g. 16th century Venice navigation"
          disabled={loading}
          data-testid="research-query-input"
          style={{
            flex: 1,
            padding: "4px 8px",
            border: "1px solid var(--border)",
            borderRadius: 6,
            fontSize: "0.75rem",
            background: "var(--surface-0)",
            color: "var(--text)",
          }}
        />
        <button
          onClick={handleResearch}
          disabled={loading || !query.trim()}
          data-testid="research-submit-btn"
          style={{
            padding: "4px 10px",
            borderRadius: 6,
            border: 0,
            background: loading || !query.trim() ? "var(--surface-2)" : "var(--accent)",
            color: loading || !query.trim() ? "var(--text-subtle)" : "var(--surface-1)",
            cursor: loading || !query.trim() ? "not-allowed" : "pointer",
            fontSize: "0.72rem",
            fontWeight: 600,
          }}
        >
          {loading ? "Searching…" : "Research"}
        </button>
      </div>

      {error && (
        <div
          style={{
            padding: 8,
            marginBottom: 8,
            color: "var(--danger-strong)",
            background: "var(--danger-bg)",
            border: "1px solid var(--danger-border)",
            borderRadius: 6,
            fontSize: "0.72rem",
          }}
        >
          {error}
        </div>
      )}

      {findings.length > 0 && (
        <div style={{ marginBottom: 10 }}>
          <div style={{ fontWeight: 600, fontSize: "0.74rem", marginBottom: 4 }}>Recent Findings</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {findings.map((f, i) => (
              <div
                key={i}
                style={{
                  background: "var(--surface-0)",
                  border: "1px solid var(--surface-2)",
                  borderRadius: 6,
                  padding: 8,
                  fontSize: "0.72rem",
                }}
              >
                <div style={{ fontWeight: 600, color: "var(--text)" }}>{f.claim}</div>
                <div style={{ color: "var(--text-secondary)", marginTop: 2, fontStyle: "italic" }}>
                  “{f.evidence}”
                </div>
                <div style={{ marginTop: 4, display: "flex", justifyContent: "space-between", color: "var(--text-subtle)", fontSize: "0.68rem" }}>
                  <span>Source: {f.source_url ? <a href={f.source_url} target="_blank" rel="noreferrer" style={{ color: "var(--accent)" }}>{f.source_title || f.source}</a> : f.source}</span>
                  {f.confidence != null && <span>conf: {Math.round(f.confidence * 100)}%</span>}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {researchFacts.length > 0 && (
        <div>
          <div style={{ fontWeight: 600, fontSize: "0.74rem", marginBottom: 4 }}>Recorded Research Facts</div>
          <div style={{ maxHeight: 120, overflowY: "auto", display: "flex", flexDirection: "column", gap: 4 }}>
            {researchFacts.map((rf) => (
              <div
                key={rf.id}
                onClick={() => onSelectFact?.(rf.id)}
                style={{
                  padding: "4px 6px",
                  background: "var(--surface-0)",
                  border: "1px solid var(--surface-2)",
                  borderRadius: 4,
                  fontSize: "0.7rem",
                  cursor: onSelectFact ? "pointer" : "default",
                  display: "flex",
                  justifyContent: "space-between",
                }}
              >
                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {typeof rf.value === "object" ? rf.value.claim : String(rf.value)}
                </span>
                <span style={{ color: "var(--text-subtle)", marginLeft: 6 }}>{rf.status}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
