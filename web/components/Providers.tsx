"use client";

import { useEffect, useState, type FormEvent } from "react";
import { api, type Provider } from "@/lib/api";
import ProviderKeys from "./ProviderKeys";

const kinds = {
  openai: "OpenAI", anthropic: "Anthropic", gemini: "Gemini", openrouter: "OpenRouter",
  compatible: "OpenAI-compatible", ollama: "Ollama", vllm: "vLLM",
};
const empty: Provider = {
  name: "", kind: "openai", base_url: "", key_hint: null, enabled: true,
  input_cost: 0, output_cost: 0, max_concurrent: 4, health_model: null,
};

export default function Providers() {
  const [items, setItems] = useState<Provider[]>([]);
  const [entry, setEntry] = useState(empty);
  const [editing, setEditing] = useState(false);
  const [model, setModel] = useState("");
  const [key, setKey] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const customEndpoint = ["compatible", "ollama", "vllm"].includes(entry.kind);

  useEffect(() => {
    api.providers().then(setItems).catch((error) => setMessage(error.message));
  }, []);

  function edit(provider: Provider) {
    setEntry(provider);
    setEditing(provider !== empty);
    setKey("");
    setModel("");
    setMessage("");
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const { name, key_hint: _hint, ...fields } = entry;
      const saved = await api.saveProvider(name, {
        ...fields, base_url: customEndpoint ? fields.base_url : "", api_key: key || undefined,
      });
      setItems((list) => [...list.filter((item) => item.name !== name), saved]);
      edit(saved);
      setMessage("Provider saved.");
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function probe() {
    setBusy(true);
    try {
      const result = await api.testProvider(entry.name, model.trim());
      setMessage(`Answered by ${result.model}.`);
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="model-settings">
    <h2>Providers</h2>
    <button className="btn" type="button" onClick={() => edit(empty)} disabled={busy}>Add provider</button>
    <ul>
      {items.map((item) => <li key={item.name}>
        <button className="btn" type="button" disabled={busy} onClick={() => edit(item)}>{item.name}</button>
        {" "}{item.enabled ? "Enabled" : "Disabled"}
      </li>)}
    </ul>
    <form onSubmit={save} autoComplete="off">
      <fieldset disabled={busy}>
        <legend>{editing ? "Edit provider" : "New provider"}</legend>
        <p><label>Provider ID <input required maxLength={64} pattern="[a-z0-9][a-z0-9_\-]*" readOnly={editing}
          value={entry.name} onChange={(e) => setEntry({ ...entry, name: e.target.value })} /></label></p>
        <p><label>Type <select value={entry.kind} onChange={(e) => setEntry({ ...entry, kind: e.target.value })}>
          {Object.entries(kinds).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label></p>
        <p><label>Health probe model <input maxLength={150} value={entry.health_model ?? ""}
          onChange={(e) => setEntry({ ...entry, health_model: e.target.value || null })} /></label></p>
        {customEndpoint && <p><label>Base URL <input required type="url" value={entry.base_url}
          onChange={(e) => setEntry({ ...entry, base_url: e.target.value })} /></label></p>}
        <p><label>API key <input type="password" autoComplete="new-password" value={key}
          placeholder={entry.key_hint ? `••••${entry.key_hint}` : undefined}
          onChange={(e) => setKey(e.target.value)} /></label></p>
        <p><label>Input cost per million tokens <input type="number" min="0" step="any" required
          value={entry.input_cost} onChange={(e) => setEntry({ ...entry, input_cost: Number(e.target.value) })} /></label></p>
        <p><label>Output cost per million tokens <input type="number" min="0" step="any" required
          value={entry.output_cost} onChange={(e) => setEntry({ ...entry, output_cost: Number(e.target.value) })} /></label></p>
        <p><label>Max concurrent requests <input type="number" min="1" max="100" required
          value={entry.max_concurrent} onChange={(e) => setEntry({ ...entry, max_concurrent: Number(e.target.value) })} /></label></p>
        <p><label><input type="checkbox" checked={entry.enabled}
          onChange={(e) => setEntry({ ...entry, enabled: e.target.checked })} /> Enabled</label></p>
        <button className="btn">Save provider</button>
      </fieldset>
    </form>
    {editing && <p><label>Test model <input value={model} onChange={(e) => setModel(e.target.value)} /></label>
      <button className="btn" type="button" disabled={busy || !model.trim()} onClick={probe}>Test saved provider</button></p>}
    {editing && !["ollama", "vllm"].includes(entry.kind) && <ProviderKeys key={entry.name} provider={entry.name} />}
    <p role="status">{message}</p>
  </section>;
}
