import { useEditor, EditorContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Placeholder from "@tiptap/extension-placeholder";
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { getDocument, updateDocument, getDocumentRevisions, revertDocumentRevision } from "../api";

interface Revision {
  id: string;
  created_at: string;
  content_hash?: string;
  is_head?: boolean;
  metadata?: Record<string, unknown>;
}

type SaveStatus = "saved" | "saving" | "dirty" | "error";
type PendingSave = {
  revision: string | null;
  title: string;
  draft?: string;
  saving?: Promise<boolean>;
  error?: string;
};

interface EditorProps {
  projectId: string;
  documentId: string | null;
  onSaved?: () => void;
  insertText?: string | null;
  onInsertHandled?: () => void;
  refreshKey?: number;
}

export interface EditorHandle {
  flush: () => Promise<boolean>;
}

export default forwardRef<EditorHandle, EditorProps>(function Editor(
  { projectId, documentId, onSaved, insertText, onInsertHandled, refreshKey = 0 },
  ref,
) {
  const [saveState, setSaveState] = useState<SaveStatus>("saved");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [retryLoad, setRetryLoad] = useState(0);
  const [title, setTitle] = useState("");
  const [loadedId, setLoadedId] = useState<string | null>(null);
  const [failedIds, setFailedIds] = useState<string[]>([]);
  const saves = useRef(new Map<string, PendingSave>());
  const activeDocument = useRef<string | null>(null);
  const saveCallback = useRef(onSaved);
  saveCallback.current = onSaved;
  const editor = useEditor({
    extensions: [StarterKit, Placeholder.configure({ placeholder: "Start writing…" })],
    content: "",
    editable: false,
  });

  // Revision history state
  const [showRevisions, setShowRevisions] = useState(false);
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [revsLoading, setRevsLoading] = useState(false);
  const [revertingId, setRevertingId] = useState<string | null>(null);

  const flushSave = useCallback((id: string): Promise<boolean> => {
    const entry = saves.current.get(id);
    if (!entry || entry.draft === undefined) return Promise.resolve(true);
    if (entry.saving) return entry.saving;

    entry.saving = (async () => {
      try {
        while (entry.draft !== undefined) {
          const content = entry.draft;
          if (activeDocument.current === id) setSaveState("saving");
          const saved = await updateDocument(id, { content, expected_head_revision_id: entry.revision });
          entry.revision = saved.head_revision_id ?? null;
          if (entry.draft === content) entry.draft = undefined;
        }
        entry.error = undefined;
        setFailedIds(ids => ids.filter(failedId => failedId !== id));
        if (activeDocument.current === id) setSaveState("saved");
        saveCallback.current?.();
        return true;
      } catch (error) {
        entry.error = error instanceof Error ? error.message : "Could not save this scene.";
        setFailedIds(ids => ids.includes(id) ? ids : [...ids, id]);
        if (activeDocument.current === id) setSaveState("error");
        return false;
      } finally {
        entry.saving = undefined;
      }
    })();
    return entry.saving;
  }, []);

  useImperativeHandle(ref, () => ({
    async flush() {
      if (documentId && loadedId !== documentId) return false;
      return documentId ? flushSave(documentId) : true;
    },
  }), [documentId, flushSave, loadedId]);

  useEffect(() => {
    const pending = (event: BeforeUnloadEvent) => {
      if (![...saves.current.values()].some(entry => entry.draft !== undefined)) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", pending);
    return () => window.removeEventListener("beforeunload", pending);
  }, []);

  useEffect(() => {
    if (!editor) return;
    let cancelled = false;
    activeDocument.current = documentId;
    setLoadedId(null);
    setTitle("");
    setLoadError(null);
    setSaveState("saved");
    setShowRevisions(false);
    editor.setEditable(false, false);
    editor.commands.clearContent(false);
    if (!documentId) return;

    async function load(id: string) {
      try {
        await saves.current.get(id)?.saving;
        if (cancelled) return;
        const doc = await getDocument(id);
        if (cancelled) return;
        const pending = saves.current.get(id);
        const entry: PendingSave = pending?.draft === undefined
          ? { revision: doc.head_revision_id ?? null, title: doc.title || "Untitled scene" } : pending;
        saves.current.set(id, entry);
        editor!.commands.setContent(entry.draft ?? contentHtml(String(doc.content ?? "")), false);
        setTitle(doc.title || "Untitled scene");
        setSaveState(entry.error ? "error" : entry.draft === undefined ? "saved" : "dirty");
        setLoadedId(id);
        editor!.setEditable(true, false);
      } catch (error) {
        if (!cancelled) setLoadError(error instanceof Error ? error.message : "Could not load document.");
      }
    }

    void load(documentId);
    return () => { cancelled = true; };
  }, [editor, documentId, projectId, refreshKey, retryLoad]);

  useEffect(() => {
    if (!editor || !documentId || loadedId !== documentId) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const onUpdate = () => {
      const entry = saves.current.get(documentId);
      if (!entry) return;
      entry.draft = editor.getHTML();
      setSaveState("dirty");
      clearTimeout(timer);
      timer = setTimeout(() => { void flushSave(documentId); }, 700);
    };
    editor.on("update", onUpdate);
    return () => {
      editor.off("update", onUpdate);
      clearTimeout(timer);
      void flushSave(documentId);
    };
  }, [editor, documentId, loadedId, flushSave]);

  useEffect(() => {
    if (!editor || !documentId || loadedId !== documentId || insertText == null) return;
    const paragraphs = insertText.split(/\n+/).filter(Boolean).map(text => ({
      type: "paragraph",
      content: [{ type: "text", text }],
    }));
    editor.chain().focus().insertContent(paragraphs).run();
    onInsertHandled?.();
  }, [editor, documentId, loadedId, insertText, onInsertHandled]);

  const loadRevisions = async () => {
    if (!documentId) return;
    setRevsLoading(true);
    try {
      const list = await getDocumentRevisions(documentId);
      setRevisions(Array.isArray(list) ? list : []);
    } catch {
      setRevisions([]);
    } finally {
      setRevsLoading(false);
    }
  };

  const toggleRevisions = () => {
    const next = !showRevisions;
    setShowRevisions(next);
    if (next && documentId) loadRevisions();
  };

  const handleRevert = async (revisionId: string) => {
    if (!documentId) return;
    setRevertingId(revisionId);
    try {
      if (!await flushSave(documentId)) return;
      const result = await revertDocumentRevision(documentId, revisionId);
      if (activeDocument.current !== documentId) return;
      saves.current.set(documentId, { revision: result.head_revision_id ?? null, title });
      editor?.commands.setContent(contentHtml(String(result.content ?? "")), false);
      setSaveState("saved");
      onSaved?.();
      await loadRevisions();
    } catch (e: any) {
      alert(`Revert failed: ${e?.message || "Unknown error"}`);
    } finally {
      setRevertingId(null);
    }
  };

  if(!editor) return null;
  return <div style={{padding:"1rem"}}>
    {documentId && <div className="scene-heading">
      {title && <h2 className="scene-title">{title}</h2>}
      <span className="scene-save-status" role="status">{saveState === "saved" ? (loadedId ? "Saved" : loadError ? "Load failed" : "Loading…") : saveState === "saving" ? "Saving…" : saveState === "dirty" ? "Unsaved changes" : "Save failed"}</span>
    </div>}
    <div className="editor-toolbar">{[["H1",()=>editor.chain().focus().toggleHeading({level:1}).run(),editor.isActive("heading",{level:1})],["H2",()=>editor.chain().focus().toggleHeading({level:2}).run(),editor.isActive("heading",{level:2})],["B",()=>editor.chain().focus().toggleBold().run(),editor.isActive("bold")],["I",()=>editor.chain().focus().toggleItalic().run(),editor.isActive("italic")],["• List",()=>editor.chain().focus().toggleBulletList().run(),editor.isActive("bulletList")]].map(([label,fn,active])=><button key={String(label)} disabled={!loadedId} onClick={fn as () => boolean} style={btnStyle(Boolean(active))}>{label as string}</button>)}</div>
    {loadError && <div role="alert">{loadError} <button onClick={() => setRetryLoad(key => key + 1)}>Retry loading</button></div>}
    {failedIds.length > 0 && (
      <div role="alert" className="save-error">
        Some changes could not be saved and are held in this window.{" "}
        <button onClick={() => void Promise.all(failedIds.map(flushSave))}>Retry saves</button>
        {failedIds.map(id => {
          const entry = saves.current.get(id);
          if (!entry?.draft) return null;
          const recovered = new DOMParser().parseFromString(entry.draft.replace(/<\/(?:p|h[1-6]|li)>|<br\s*\/?>/gi, "$&\n"), "text/html").body.textContent;
          return <details key={id}><summary>Recover text from {entry.title}</summary>
            <p>{entry.error}</p>
            <textarea readOnly aria-label={`Unsaved text from ${entry.title}`} value={recovered ?? ""} />
          </details>;
        })}
      </div>
    )}
    <EditorContent editor={editor}/>
    {!documentId && <div style={{padding:"2rem 1rem",textAlign:"center",color:"var(--text-muted)",fontSize:".85rem"}}>Select a chapter or scene from the outline to start writing.</div>}

    {/* Revision History Panel */}
    {showRevisions && documentId && (
      <div style={{ marginTop: 8, border: "1px solid var(--border)", borderRadius: 6, background: "var(--surface-0)", maxHeight: 200, overflowY: "auto" }}>
        <div style={{ padding: "6px 8px", borderBottom: "1px solid var(--border)", fontWeight: 600, fontSize: ".75rem", color: "var(--text-muted)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span>Revisions ({revisions.length})</span>
          <button onClick={loadRevisions} disabled={revsLoading} style={{ border: "none", background: "none", cursor: "pointer", fontSize: ".7rem", color: "var(--accent)" }}>{revsLoading ? "Loading…" : "↻ Refresh"}</button>
        </div>
        {revisions.length === 0 && !revsLoading && <div style={{ padding: 8, fontSize: ".78rem", color: "var(--text-muted)" }}>No revisions yet.</div>}
        {revisions.map((rev) => (
          <div key={rev.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "4px 8px", borderBottom: "1px solid var(--surface-2)", fontSize: ".75rem" }}>
            <div>
              <span style={{ color: "var(--text)" }}>{new Date(rev.created_at).toLocaleString()}</span>
              {rev.is_head && <span style={{ marginLeft: 6, fontSize: ".65rem", background: "var(--accent)", color: "var(--surface-1)", padding: "1px 4px", borderRadius: 3 }}>HEAD</span>}
              {rev.content_hash && <span style={{ marginLeft: 6, color: "var(--text-subtle)", fontSize: ".65rem" }}>{rev.content_hash.slice(0, 8)}</span>}
            </div>
            {!rev.is_head && (
              <button
                onClick={() => handleRevert(rev.id)}
                disabled={revertingId === rev.id}
                style={{ padding: "2px 6px", fontSize: ".68rem", border: "1px solid var(--border)", borderRadius: 3, background: "var(--surface-1)", cursor: "pointer", color: "var(--accent)" }}
              >
                {revertingId === rev.id ? "Reverting…" : "Revert"}
              </button>
            )}
          </div>
        ))}
      </div>
    )}

    <div style={{marginTop:"1rem",fontSize:".78rem",color:"var(--text-muted)",borderTop:"1px dashed var(--border)",paddingTop:8,display:"flex",justifyContent:"space-between",alignItems:"center"}}>
      <span>Words: {editor.getText().split(/\s+/).filter(Boolean).length}</span>
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        {documentId && (
          <button
            onClick={toggleRevisions}
            style={{ border: "1px solid var(--border)", borderRadius: 4, background: showRevisions ? "var(--accent)" : "var(--surface-1)", color: showRevisions ? "var(--surface-1)" : "var(--text-muted)", cursor: "pointer", padding: "2px 6px", fontSize: ".72rem" }}
          >
            {showRevisions ? "Hide History" : "History"}
          </button>
        )}
      </div>
    </div>
  </div>;
});
function contentHtml(text: string) {
  return looksLikeHtml(text) ? text : text ? `<p>${escapeHtml(text).replace(/\n/g, "<br>")}</p>` : "";
}
function looksLikeHtml(value:string){return /<\/?(p|h[1-6]|ul|ol|li|strong|em|br)\b/i.test(value);}
function escapeHtml(value:string){return value.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");}
function btnStyle(active:boolean):React.CSSProperties{return {padding:"4px 8px",border:"1px solid var(--border)",borderRadius:6,background:active?"var(--accent)":"var(--surface-1)",color:active?"var(--surface-1)":"var(--text)",cursor:"pointer",fontSize:".82rem"};}
