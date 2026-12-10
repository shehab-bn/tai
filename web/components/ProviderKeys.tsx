"use client";

import { useEffect, useState, type FormEvent } from "react";
import { call } from "@/lib/api";

type ProviderKey = {
  id: string; label: string; enabled: boolean; hint: string | null;
  requests: number; cost: number; last_used: number | null; last_error: number | null;
};

export default function ProviderKeys({ provider }: { provider: string }) {
  const [keys, setKeys] = useState<ProviderKey[]>();
  const [selected, setSelected] = useState<ProviderKey>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [model, setModel] = useState("");
  const path = `/admin/providers/${encodeURIComponent(provider)}/keys`;
  useEffect(() => {
    let active = true;
    call<ProviderKey[]>(path).then((items) => {
      if (active) setKeys(items);
    }).catch(() => { if (active) setError("Could not load provider keys."); });
    return () => { active = false; };
  }, [path]);

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not update provider credentials.");
    } finally {
      setBusy(false);
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    void perform(async () => {
      const updated = await call<ProviderKey[]>(selected ? `${path}/${selected.id}` : path, {
        method: selected ? "PUT" : "POST",
        json: { label: fields.get("label"), api_key: fields.get("api_key") || undefined,
          enabled: fields.get("enabled") === "on" },
      });
      setKeys(updated);
      setSelected(undefined);
      form.reset();
      setMessage("Credential saved.");
    });
  }

  return <section>
    <h3>Provider key pool</h3>
    <p>Adding a key switches this provider to the pool. Keep at least one enabled key.</p>
    <form key={selected?.id ?? "new"} onSubmit={save}>
      <fieldset disabled={busy}>
        <legend>{selected ? "Edit or rotate credential" : "Add credential"}</legend>
        <label>Label <input name="label" required maxLength={48} defaultValue={selected?.label} /></label>{" "}
        <label>API key <input name="api_key" type="password" autoComplete="new-password"
          required={!selected} maxLength={4096} /></label>{" "}
        <label><input type="checkbox" name="enabled" defaultChecked={selected?.enabled ?? true} /> Enabled</label>{" "}
        <button type="submit" className="btn">Save credential</button>{" "}
        {selected && <button type="button" className="btn" onClick={() => setSelected(undefined)}>Cancel</button>}
      </fieldset>
    </form>
    {Boolean(keys?.length) && <p><label>Test model <input value={model} maxLength={150} onChange={(e) => setModel(e.target.value)} /></label></p>}
    <ul>{keys?.map((item) => <li key={item.id}>
      {item.label} {item.hint && `••••${item.hint}`} · {item.enabled ? "Enabled" : "Disabled"} ·
      {" "}{item.requests} requests this month · {item.cost.toLocaleString(undefined, { style: "currency", currency: "USD" })}
      {item.last_used !== null && <span> · Last used {new Date(item.last_used * 1000).toLocaleString()}</span>}
      {item.last_error !== null && <span> · Last error {new Date(item.last_error * 1000).toLocaleString()}</span>}{" "}
      <button type="button" className="btn" disabled={busy} onClick={() => setSelected(item)}>Edit {item.label}</button>{" "}
      <button type="button" className="btn" disabled={busy || !item.enabled || !model.trim()} onClick={() => {
        void perform(async () => {
          await call(`${path}/${item.id}/test`, { method: "POST", json: { model: model.trim() } });
          setMessage(`Connection test passed for ${item.label}.`);
        });
      }}>Test {item.label}</button>{" "}
      <button type="button" className="btn" disabled={busy} onClick={() => {
        if (!window.confirm(`Delete ${item.label}?`)) return;
        void perform(async () => {
          setKeys(await call<ProviderKey[]>(`${path}/${item.id}`, { method: "DELETE" }));
          setSelected(undefined);
          setMessage("Credential deleted.");
        });
      }}>Delete {item.label}</button>
    </li>)}</ul>
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
