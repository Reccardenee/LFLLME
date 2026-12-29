import { useEffect, useState, type FormEvent } from "react";
import { getSettings, testProvider, updateSettings } from "../api";
import Dialog from "./Dialog";

interface Props {
  isOpen: boolean;
  onClose: () => void;
  onUpdated?: () => void;
}

const roles = [
  ["planner", "Outline planning"],
  ["validator", "Continuity checks"],
  ["writer", "Scene drafting"],
  ["revision", "Scene revision"],
] as const;

export default function SettingsModal({ isOpen, onClose, onUpdated }: Props) {
  const [provider, setProvider] = useState("mock");
  const [openrouterKey, setOpenrouterKey] = useState("");
  const [openrouterUrl, setOpenrouterUrl] = useState("");
  const [ollamaUrl, setOllamaUrl] = useState("");
  const [ollamaModel, setOllamaModel] = useState("");
  const [researchProvider, setResearchProvider] = useState("mock");
  const [tavilyKey, setTavilyKey] = useState("");
  const [qwenUrl, setQwenUrl] = useState("");
  const [qwenModel, setQwenModel] = useState("");
  const [qwenContext, setQwenContext] = useState(8192);
  const [qwenRoles, setQwenRoles] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [message, setMessage] = useState("");
  const [testMessage, setTestMessage] = useState("");
  const [testing, setTesting] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (!isOpen) return;
    let active = true;
    setLoaded(false);
    setLoading(true);
    setMessage("");
    setTestMessage("");
    setOpenrouterKey("");
    setTavilyKey("");
    getSettings().then(settings => {
      if (!active) return;
      setProvider(settings.llm_default_provider);
      setOpenrouterUrl(settings.openrouter_base_url);
      setOllamaUrl(settings.ollama_base_url);
      setOllamaModel(settings.ollama_chat_model ?? "");
      setResearchProvider(settings.research_provider);
      setQwenUrl(settings.koboldcpp_base_url);
      setQwenModel(settings.koboldcpp_model);
      setQwenContext(settings.koboldcpp_context_limit);
      setQwenRoles(settings.koboldcpp_roles ? settings.koboldcpp_roles.split(",") : []);
      setLoaded(true);
    }).catch(() => { if (active) setMessage("Could not load engine settings."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [isOpen, retry]);

  if (!isOpen) return null;

  async function save(event: FormEvent) {
    event.preventDefault();
    setLoading(true);
    setMessage("");
    try {
      await updateSettings({
        llm_default_provider: provider,
        openrouter_base_url: openrouterUrl,
        ollama_base_url: ollamaUrl,
        ollama_chat_model: ollamaModel,
        research_provider: researchProvider,
        koboldcpp_base_url: qwenUrl,
        koboldcpp_model: qwenModel,
        koboldcpp_context_limit: qwenContext,
        koboldcpp_roles: qwenRoles.join(","),
        ...(openrouterKey.trim() && { openrouter_api_key: openrouterKey.trim() }),
        ...(tavilyKey.trim() && { tavily_api_key: tavilyKey.trim() }),
      });
      onUpdated?.();
      onClose();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not save settings.");
    } finally {
      setLoading(false);
    }
  }

  async function checkConnection(local: boolean) {
    setTesting(true);
    setTestMessage("");
    try {
      const result = local
        ? await testProvider("koboldcpp", undefined, qwenUrl, qwenModel, qwenContext)
        : await testProvider(provider, openrouterKey || undefined, provider === "ollama" ? ollamaUrl : openrouterUrl, provider === "ollama" ? ollamaModel : undefined);
      setTestMessage(result.ok ? `${result.model} replied in ${result.latency_ms} ms.` : result.error || "Connection failed.");
    } catch (error) {
      setTestMessage(error instanceof Error ? error.message : "Connection failed.");
    } finally {
      setTesting(false);
    }
  }

  return (
    <Dialog title="Model and research settings" onClose={onClose}>
      {!loaded && loading && <p role="status">Loading settings…</p>}
      {!loaded && message && <p role="alert">{message} <button className="control" onClick={() => setRetry(value => value + 1)}>Retry</button></p>}
      {loaded && (
        <form className="engine-form" onSubmit={save}>
          <fieldset>
            <legend>Default provider</legend>
            <label>Chat and embeddings<select value={provider} onChange={event => setProvider(event.target.value)}>
              <option value="openrouter">OpenRouter</option><option value="ollama">Ollama</option><option value="mock">Mock for testing</option>
            </select></label>
            {provider === "openrouter" && <>
              <label>OpenRouter base URL<input type="url" required value={openrouterUrl} onChange={event => setOpenrouterUrl(event.target.value)} /></label>
              <label>OpenRouter API key<input type="password" value={openrouterKey} onChange={event => setOpenrouterKey(event.target.value)} placeholder="Leave blank to keep stored key" /></label>
            </>}
            {provider === "ollama" && <>
              <label>Ollama base URL<input type="url" required value={ollamaUrl} onChange={event => setOllamaUrl(event.target.value)} /></label>
              <label>Chat model override<input value={ollamaModel} onChange={event => setOllamaModel(event.target.value)} placeholder="Use role defaults" /></label>
            </>}
            <button type="button" className="control" disabled={testing || loading} onClick={() => void checkConnection(false)}>Test default provider</button>
          </fieldset>
          <fieldset>
            <legend>Local Qwen through ChatPG</legend>
            <p>Start ChatPG’s KoboldCpp server. Select the tasks Qwen should handle.</p>
            <label>KoboldCpp address<input type="url" required value={qwenUrl} onChange={event => setQwenUrl(event.target.value)} /></label>
            <label>Local model ID<input required value={qwenModel} onChange={event => setQwenModel(event.target.value)} /></label>
            <label>Server context window in tokens<input type="number" min={4096} max={32768} required value={qwenContext} onChange={event => setQwenContext(Number(event.target.value))} /></label>
            <div className="role-options">
              {roles.map(([id, name]) => (
                <label key={id}><input type="checkbox" checked={qwenRoles.includes(id)}
                  onChange={event => setQwenRoles(event.target.checked ? [...qwenRoles, id] : qwenRoles.filter(role => role !== id))} /> {name}</label>
              ))}
            </div>
            <button type="button" className="control" disabled={testing || loading || !qwenUrl || !qwenModel || qwenContext < 4096 || qwenContext > 32768} onClick={() => void checkConnection(true)}>Test local Qwen</button>
          </fieldset>
          <fieldset>
            <legend>Research</legend>
            <label>Search provider<select value={researchProvider} onChange={event => setResearchProvider(event.target.value)}>
              <option value="mock">Mock for testing</option><option value="tavily">Tavily</option>
            </select></label>
            {researchProvider === "tavily" && <label>Tavily API key<input type="password" value={tavilyKey} onChange={event => setTavilyKey(event.target.value)} placeholder="Leave blank to keep stored key" /></label>}
          </fieldset>
          {(testing || testMessage) && <p role="status">{testing ? "Testing connection…" : testMessage}</p>}
          {message && <p role="alert" className="notice notice-error">{message}</p>}
          <button type="submit" className="control primary" disabled={loading || testing}>{loading ? "Saving…" : "Save settings"}</button>
        </form>
      )}
    </Dialog>
  );
}
