"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, type ModelRoute, type Provider, type RouteStep } from "@/lib/api";

const empty: ModelRoute = { name: "", label: "", enabled: true, steps: [] };

export default function ModelRoutes() {
  const [items, setItems] = useState<ModelRoute[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [entry, setEntry] = useState(empty);
  const [editing, setEditing] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const draggedStep = useRef<number | null>(null);

  useEffect(() => {
    api.modelRoutes().then(setItems).catch((error) => setMessage(error.message));
    api.providers().then(setProviders).catch((error) => setMessage(error.message));
  }, []);

  function edit(route: ModelRoute) {
    setEntry(route);
    setEditing(route !== empty);
    setMessage("");
  }

  function changeStep(index: number, patch: Partial<RouteStep>) {
    setEntry({ ...entry, steps: entry.steps.map((step, i) => i === index ? { ...step, ...patch } : step) });
  }

  function move(from: number, to: number) {
    const steps = [...entry.steps];
    const [step] = steps.splice(from, 1);
    steps.splice(to, 0, step);
    setEntry({ ...entry, steps });
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const { name, ...fields } = entry;
      const saved = await api.saveModelRoute(name, fields);
      setItems((list) => [...list.filter((item) => item.name !== name), saved]);
      edit(saved);
      setMessage("Model route saved.");
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function probe() {
    setBusy(true);
    try {
      const result = await api.dryRunRoute(entry.name);
      setMessage(`Answered by ${result.model}.`);
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="model-settings">
    <h2>Model routes</h2>
    <button className="btn" type="button" disabled={busy} onClick={() => edit(empty)}>Add route</button>
    <ul>
      {items.map((item) => <li key={item.name}>
        <button className="btn" type="button" disabled={busy} onClick={() => edit(item)}>{item.label}</button>
        {" "}{item.enabled ? "Enabled" : "Disabled"}
      </li>)}
    </ul>
    <form onSubmit={save}>
      <fieldset disabled={busy}>
        <legend>{editing ? "Edit route" : "New route"}</legend>
        <p><label>Route ID <input required maxLength={64} pattern="[a-z0-9][a-z0-9_\-]*" readOnly={editing}
          value={entry.name} onChange={(e) => setEntry({ ...entry, name: e.target.value })} /></label></p>
        <p><label>Chat label <input required maxLength={80} value={entry.label}
          onChange={(e) => setEntry({ ...entry, label: e.target.value })} /></label></p>
        <p><label><input type="checkbox" checked={entry.enabled}
          onChange={(e) => setEntry({ ...entry, enabled: e.target.checked })} /> Enabled</label></p>
        <ol>
          {entry.steps.map((step, index) => <li key={index}
            onDragOver={(event) => { if (draggedStep.current !== null) event.preventDefault(); }}
            onDrop={(event) => {
              event.preventDefault();
              const from = draggedStep.current;
              draggedStep.current = null;
              if (!busy && from !== null && from !== index) move(from, index);
            }}>
            <button className="btn" type="button" draggable={!busy} aria-label={`Drag step ${index + 1} to reorder`}
              onDragStart={(event) => {
                draggedStep.current = index;
                event.dataTransfer.effectAllowed = "move";
                event.dataTransfer.setData("text/plain", String(index));
              }}
              onDragEnd={() => { draggedStep.current = null; }}>Drag to reorder</button>
            <p><label>Provider <select value={step.provider} onChange={(e) => changeStep(index, { provider: e.target.value })}>
              {providers.map((provider) => <option key={provider.name} value={provider.name}>{provider.name}</option>)}
            </select></label></p>
            <p><label>Model <input required maxLength={150} value={step.model}
              onChange={(e) => changeStep(index, { model: e.target.value })} /></label></p>
            <p><label>Timeout (seconds) <input required type="number" min="1" max="300" value={step.timeout}
              onChange={(e) => changeStep(index, { timeout: Number(e.target.value) })} /></label></p>
            <p><label>Context limit (tokens) <input required type="number" min="1024" max="10000000"
              value={step.context_tokens ?? 128000} onChange={(e) => changeStep(index, { context_tokens: Number(e.target.value) })} /></label></p>
            <p><label><input type="checkbox" checked={step.vision ?? false}
              onChange={(e) => changeStep(index, { vision: e.target.checked })} /> Accepts images</label></p>
            <p><label>Maximum images <input type="number" min={0} max={5}
              value={step.max_images ?? 0} onChange={(e) => changeStep(index, { max_images: Number(e.target.value) })} /></label></p>
            <p><label><input type="checkbox" checked={step.pdf_native ?? false}
              onChange={(e) => changeStep(index, { pdf_native: e.target.checked })} /> Supports native PDFs</label></p>
            <p><label>Retries <input required type="number" min="0" max="3" value={step.retries}
              onChange={(e) => changeStep(index, { retries: Number(e.target.value) })} /></label></p>
            <p><label><input type="checkbox" checked={step.tools}
              onChange={(e) => changeStep(index, { tools: e.target.checked })} /> Allow tool calls</label></p>
            <button className="btn" type="button" disabled={index === 0} onClick={() => move(index, index - 1)}>Move up</button>
            <button className="btn" type="button" disabled={index === entry.steps.length - 1} onClick={() => move(index, index + 1)}>Move down</button>
            <button className="btn" type="button" onClick={() => setEntry({ ...entry, steps: entry.steps.filter((_, i) => i !== index) })}>Remove step</button>
          </li>)}
        </ol>
        <button className="btn" type="button" disabled={!providers.length || entry.steps.length >= 12} onClick={() => setEntry({
          ...entry, steps: [...entry.steps, { provider: providers[0].name, model: "", timeout: 60, retries: 0, tools: false, context_tokens: 128000 }],
        })}>Add step</button>{" "}
        <button className="btn" disabled={!entry.steps.length}>Save route</button>
      </fieldset>
    </form>
    {editing && <p><button className="btn" type="button" disabled={busy} onClick={probe}>Dry run saved route</button></p>}
    <p role="status">{message}</p>
  </section>;
}
