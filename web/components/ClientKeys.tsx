"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";

type Key = { id: string; label: string; hint: string };
type KeyStatus = { enabled: boolean; keys: Key[] };

export default function ClientKeys() {
  const [status, setStatus] = useState<KeyStatus>();
  const [secret, setSecret] = useState("");
  const [message, setMessage] = useState("");
  const path = "/settings/client-api";
  async function load() { setStatus(await call<KeyStatus>(path)); }
  useEffect(() => { void load().catch(() => {}); }, []);
  if (!status || !status.enabled && !status.keys.length) return null;
  return <section className="model-settings">
    <h2>Client API keys</h2>
    <p>Keys provide chat-only access within your plan and spending limits.</p>
    {status.enabled && <form onSubmit={async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const label = new FormData(form).get("label");
      setSecret(""); setMessage("");
      try {
        const result = await call<{ secret: string }>(path, { method: "POST", json: { label } });
        setSecret(result.secret);
        form.reset();
        await load();
      } catch (failure) {
        setMessage(failure instanceof Error ? failure.message : "Could not create key.");
      }
    }}>
      <label>Key label <input name="label" required maxLength={48} /></label>{" "}
      <button type="submit" className="btn">Create key</button>
    </form>}
    {secret && <p>Save your new key now. <code>{secret}</code>{" "}
      <button type="button" className="btn" onClick={() => setSecret("")}>Hide key</button></p>}
    {status.keys.map((key) => <p key={key.id}>{key.label} · ••••{key.hint}{" "}
      <button type="button" className="btn" onClick={async () => {
        if (!window.confirm(`Revoke ${key.label}?`)) return;
        try { await call(`${path}/${key.id}`, { method: "DELETE" }); await load(); }
        catch { setMessage("Could not revoke key."); }
      }}>Revoke</button>
    </p>)}
    <p role="status">{message}</p>
  </section>;
}
