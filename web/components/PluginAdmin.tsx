"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";

type Usage = { id: string; label: string; enabled_orgs: number };

export default function PluginAdmin() {
  const [items, setItems] = useState<Usage[]>([]);
  async function load() { setItems(await call<Usage[]>("/admin/plugins")); }
  useEffect(() => { void load().catch(() => {}); }, []);
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  return <section className="model-settings">
    <h2>Publish plugin metadata</h2>
    <p>Reference reviewed connector IDs and pinned skill versions. Upload no credentials or executable definitions.</p>
    <form onSubmit={async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const raw = new FormData(form).get("manifest");
      if (typeof raw !== "string") return;
      setPending(true);
      setMessage("");
      try {
        const result = await call<{ id: string }>("/admin/plugins", { method: "POST", json: JSON.parse(raw) });
        form.reset(); setMessage(`Published bundle ${result.id}.`); await load();
      } catch (failure) {
        setMessage(failure instanceof Error ? failure.message : "Could not publish plugin metadata.");
      } finally { setPending(false); }
    }}>
      <label>Bundle JSON <textarea name="manifest" rows={8} required maxLength={6500} /></label>{" "}
      <button type="submit" className="btn" disabled={pending}>Publish</button>
    </form>
    <ul>{items.map((item) => <li key={item.id}>{item.label} · {item.enabled_orgs} enabled organizations</li>)}</ul>
    <p role="status">{message}</p>
  </section>;
}
