"use client";

import { useEffect, useState } from "react";
import { api, call } from "@/lib/api";

type Tier = { id: string; label: string; description: string; route: string; speed: number; chat_only: boolean;
  max_output_tokens: number; max_steps: number; context_budget: number; timeout: number;
  reasoning_effort: string | null; requests_per_day: number };
type Display = { id: string; label: string; enabled: boolean; latest: boolean; fixed_auto_tier: string | null;
  successor: string | null; tiers: Tier[] };
const namedTiers = ["Lite", "Fast", "Standard", "Max", "Ultracode"];
const freshTier = (label = "Standard"): Tier => ({
  id: label.toLowerCase(), label, description: "", route: "", speed: Math.max(1, namedTiers.indexOf(label) + 1),
  chat_only: false, max_output_tokens: 4096, max_steps: 8, context_budget: 128000, timeout: 90,
  reasoning_effort: null, requests_per_day: 0,
});
const empty: Display = { id: "", label: "", enabled: false, latest: false,
  fixed_auto_tier: null, successor: null, tiers: [freshTier()] };
const numbers = [
  ["speed", "Cost and speed tier", 1, 5],
  ["max_output_tokens", "Max output tokens", 128, 65536], ["max_steps", "Max steps", 1, 25],
  ["context_budget", "Context token budget", 2048, 1000000], ["timeout", "Timeout in seconds", 1, 300],
  ["requests_per_day", "Daily quota (0 for unlimited)", 0, 10000],
] as const;

export default function DisplayModels() {
  const [items, setItems] = useState<Display[]>([]);
  const [routes, setRoutes] = useState<{ name: string; label: string }[]>([]);
  const [item, setItem] = useState(empty);
  const [editing, setEditing] = useState(false);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    Promise.all([call<Display[]>("/admin/display-models"), api.modelRoutes()])
      .then(([models, available]) => { setItems(models); setRoutes(available); })
      .catch(() => setMessage("Model catalog is unavailable."));
  }, []);
  function updateTier(index: number, change: Partial<Tier>) {
    setItem({ ...item, tiers: item.tiers.map((tier, at) => at === index ? { ...tier, ...change } : tier) });
  }
  return <section className="model-settings">
    <h2>Model catalog</h2>
    <button className="btn" onClick={() => { setItem(empty); setEditing(false); }}>New display model</button>
    {items.map((model) => <button className="btn" key={model.id} onClick={() => { setItem(model); setEditing(true); }}>{model.label}</button>)}
    <form onSubmit={async (event) => {
      event.preventDefault(); setPending(true); setMessage("");
      try {
        const { id, ...json } = item;
        const saved = await call<Display>(`/admin/display-models/${encodeURIComponent(id)}`, { method: "PUT", json });
        setItems([...items.filter((model) => model.id !== saved.id), saved]);
        setItem(saved); setEditing(true); setMessage("Model saved.");
      } catch (failure) {
        setMessage(failure instanceof Error ? failure.message : "Model could not be saved.");
      } finally { setPending(false); }
    }}>
      <fieldset disabled={pending}>
        <legend>Display model</legend>
        <p><label>ID <input value={item.id} readOnly={editing} required pattern="[a-z0-9][a-z0-9_-]*" maxLength={64}
          onChange={(e) => setItem({ ...item, id: e.target.value })} /></label></p>
        <p><label>Display name <input value={item.label} required maxLength={80}
          onChange={(e) => setItem({ ...item, label: e.target.value })} /></label></p>
        <p><label><input type="checkbox" checked={item.enabled}
          onChange={(e) => setItem({ ...item, enabled: e.target.checked, successor: null })} /> Enabled</label>{" "}
          <label><input type="checkbox" checked={item.latest}
          onChange={(e) => setItem({ ...item, latest: e.target.checked })} /> Latest</label></p>
        <p><label>Auto tier <select value={item.fixed_auto_tier ?? ""}
          onChange={(e) => setItem({ ...item, fixed_auto_tier: e.target.value || null })}>
          <option value="">Automatic</option>
          {item.tiers.map((tier) => <option key={tier.id} value={tier.id}>{tier.label}</option>)}
        </select></label></p>
        {!item.enabled && <p><label>Successor <select value={item.successor ?? ""}
          onChange={(e) => setItem({ ...item, successor: e.target.value || null })}>
          <option value="">None</option>
          {items.filter((model) => model.enabled && model.id !== item.id).map((model) => <option key={model.id} value={model.id}>{model.label}</option>)}
        </select></label></p>}
        {item.tiers.map((tier, index) => <fieldset key={tier.id}>
          <legend>{tier.id}</legend>
          <p><label>Tier label <input value={tier.label} required maxLength={48} onChange={(e) => updateTier(index, { label: e.target.value })} /></label></p>
          <p><label>Description <input value={tier.description} maxLength={120} onChange={(e) => updateTier(index, { description: e.target.value })} /></label></p>
          <p><label>Managed route <select value={tier.route} required onChange={(e) => updateTier(index, { route: e.target.value })}>
            <option value="">Choose a route</option>
            {routes.map((route) => <option key={route.name} value={`route:${route.name}`}>{route.label}</option>)}
          </select></label></p>
          {numbers.map(([name, label, min, max]) => <p key={name}><label>{label} <input type="number" required min={min} max={max}
            value={tier[name]} onChange={(e) => updateTier(index, { [name]: Number(e.target.value) })} /></label></p>)}
          <p><label>Reasoning effort <select value={tier.reasoning_effort ?? ""}
            onChange={(e) => updateTier(index, { reasoning_effort: e.target.value || null })}>
            <option value="">Provider default</option><option value="low">Low</option>
            <option value="medium">Medium</option><option value="high">High</option>
          </select></label></p>
          <p><label><input type="checkbox" checked={tier.chat_only} onChange={(e) => updateTier(index, { chat_only: e.target.checked })} /> Chat only</label></p>
          {item.tiers.length > 1 && <button className="btn" type="button" onClick={() =>
            setItem({ ...item, fixed_auto_tier: item.fixed_auto_tier === tier.id ? null : item.fixed_auto_tier,
              tiers: item.tiers.filter((_, at) => at !== index) })}>Remove tier</button>}
        </fieldset>)}
        {namedTiers.filter((label) => !item.tiers.some((tier) => tier.id === label.toLowerCase())).map((label) =>
          <button type="button" className="btn" key={label} onClick={() => setItem({ ...item, tiers: [...item.tiers, freshTier(label)] })}>Add {label}</button>)}
        <button className="btn" type="submit">Save model</button>
      </fieldset>
    </form>
    <p role="status">{message}</p>
  </section>;
}
