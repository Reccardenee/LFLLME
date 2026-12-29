import { useMemo, useState } from "react";
import { diffWordsWithSpace } from "diff";
import { ApiError, commitGenerationRun, type GenerationProposal, type GenerationViolation } from "../api";
import Dialog from "./Dialog";

export interface GenerationResultData {
  run_id: string;
  draft?: string | null;
  accepted?: boolean;
  status?: string;
  draft_status?: string;
  proposed_events?: GenerationProposal[];
  warnings?: string[];
  violations?: GenerationViolation[];
  target?: { id: string; title: string; currentText?: string };
  model?: string | null;
}

interface Props {
  isOpen: boolean;
  onClose: () => void;
  result: GenerationResultData | null;
  loading: boolean;
  step: string;
  error?: string | null;
  onInsertDraft?: (draft: string, documentId: string) => void;
  beforeCommit?: (documentId: string | undefined) => Promise<boolean>;
  onCommitted?: (documentId: string | undefined) => void;
}

export default function GenerationModal(props: Props) {
  if (!props.isOpen) return null;
  return <GenerationReview key={props.result?.run_id ?? "pending"} {...props} />;
}

function GenerationReview({ result, loading, step, error, onClose, onInsertDraft, beforeCommit, onCommitted }: Props) {
  const [selected, setSelected] = useState<number[]>([]);
  const [committing, setCommitting] = useState(false);
  const [reviewedFlags, setReviewedFlags] = useState(false);
  const [message, setMessage] = useState("");
  const [staleAction, setStaleAction] = useState<"scene" | "canon" | null>(null);
  const [showDiff, setShowDiff] = useState(true);
  const draft = result?.draft;
  const target = result?.target;
  const current = target?.currentText;
  const events = result?.proposed_events ?? [];
  const flagged = result?.draft_status === "revision_required" || result?.accepted === false;
  const committed = result?.status === "committed";
  const actionable = Boolean(result && !committed && (result.status === "validated" || !result.status) && !loading);
  const flaggedDisabled = flagged && !reviewedFlags;

  const changes = useMemo(() => (
    showDiff && current && draft
      ? diffWordsWithSpace(current, draft, { timeout: 150, maxEditLength: 12_000 })
      : undefined
  ), [current, draft, showDiff]);

  async function commit(action: "scene" | "canon", force = false) {
    if (!result || committing || flaggedDisabled) return;
    setCommitting(true);
    setMessage("");
    setStaleAction(null);
    const applyDraft = action === "scene";
    try {
      if (beforeCommit && !await beforeCommit(applyDraft ? target?.id : undefined)) {
        setMessage("The scene has unsaved changes. Resolve its save error before applying the draft.");
        return;
      }
      await commitGenerationRun(result.run_id, {
        force, selectedEventIndexes: selected, applyDraft, allowFlagged: reviewedFlags,
      });
      onCommitted?.(applyDraft ? target?.id : undefined);
      if (!onCommitted) onClose();
    } catch (failure) {
      if (failure instanceof ApiError && ["STALE_GENERATION", "STALE_DOCUMENT"].includes(failure.code || "")) {
        setStaleAction(action);
        setMessage("The project changed after this draft was generated. Review the current scene or regenerate before applying.");
      } else {
        setMessage(failure instanceof Error ? failure.message : "Could not apply the draft.");
      }
    } finally {
      setCommitting(false);
    }
  }

  return (
    <Dialog title="Draft review" onClose={onClose} wide>
      {loading && <p role="status">{step === "queued" ? "Waiting for the writing engine…" : "The writing engine is working…"}</p>}
      {error && <p role="alert" className="notice notice-error">{error}</p>}
      {result && !loading && (
        <>
          <div className="review-summary">
            <div>
              <strong>{target?.title ?? "Untargeted draft"}</strong>
              {result.model && <small>{result.model}</small>}
            </div>
            <span className={flagged ? "status-chip warning" : "status-chip"}>
              {committed ? "Applied" : flagged ? "Review required" : result.accepted ? "Validated" : result.status}
            </span>
          </div>
          {draft && (
            <section className="review-section">
              <div className="review-section-head">
                <h3>{showDiff && current ? "Changes to scene text" : "Proposed text"}</h3>
                {current && <button className="control" onClick={() => setShowDiff(!showDiff)}>{showDiff ? "Show draft only" : "Compare with scene"}</button>}
              </div>
              {changes ? (
                <div className="draft-text" aria-label="Scene text changes">
                  {changes.map((part, index) => part.added
                    ? <ins key={index}>{part.value}</ins>
                    : part.removed ? <del key={index}>{part.value}</del> : <span key={index}>{part.value}</span>)}
                </div>
              ) : (
                <>
                  {showDiff && current && <details><summary>Current scene</summary><div className="draft-text">{current}</div></details>}
                  <div className="draft-text">{draft}</div>
                </>
              )}
            </section>
          )}
          {!!result.violations?.length && (
            <section className="review-section">
              <h3>Continuity and style checks</h3>
              <ul className="review-list">
                {result.violations.map((violation, index) => (
                  <li key={index}><strong>{violation.severity.toUpperCase()}</strong> {violation.message}</li>
                ))}
              </ul>
            </section>
          )}
          {!!result.warnings?.length && (
            <ul className="review-list">{result.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>
          )}
          {events.length > 0 && (
            <fieldset className="review-section canon-checklist" disabled={!actionable || committing}>
              <legend>Proposed canon changes</legend>
              {events.map((event, index) => (
                <label key={index}>
                  <input
                    type="checkbox"
                    checked={selected.includes(index)}
                    onChange={e => setSelected(e.target.checked ? [...selected, index] : selected.filter(item => item !== index))}
                  />
                  <span>
                    <strong>{event.key ?? event.entity_name ?? event.entity ?? event.entity_id ?? event.event_type ?? event.type}</strong>
                    <span> → {typeof event.after === "string" ? event.after : JSON.stringify(event.after)}</span>
                    {event.reason && <small>{event.reason}</small>}
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          {actionable && flagged && (
            <label className="review-override">
              <input type="checkbox" checked={reviewedFlags} onChange={e => setReviewedFlags(e.target.checked)} />
              I reviewed the flags and want to apply this draft.
            </label>
          )}
          {message && <p role="alert" className="notice notice-error">{message}</p>}
          {actionable && (
            <div className="dialog-actions">
              {target && draft && onInsertDraft && (
                <button className="control" disabled={committing || flaggedDisabled} onClick={() => onInsertDraft(draft, target.id)}>
                  Insert text at cursor
                </button>
              )}
              {selected.length > 0 && (
                <button className="control" disabled={committing || flaggedDisabled} onClick={() => void commit("canon")}>
                  Apply selected canon only
                </button>
              )}
              {target && draft && (
                <button className="control primary" disabled={committing || flaggedDisabled} onClick={() => void commit("scene")}>
                  {committing ? "Applying…" : selected.length ? "Replace scene and apply selected canon" : "Replace scene"}
                </button>
              )}
              {staleAction && (
                <button className="control danger" disabled={committing || flaggedDisabled} onClick={() => void commit(staleAction, true)}>
                  {staleAction === "scene" ? "Replace despite newer changes" : "Apply selected canon despite newer changes"}
                </button>
              )}
            </div>
          )}
          <details className="run-details"><summary>Run details</summary><small>{result.run_id}</small></details>
        </>
      )}
    </Dialog>
  );
}
