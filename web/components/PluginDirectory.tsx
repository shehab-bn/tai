"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";

type Plugin = { id: string; label: string; description: string; enabled: boolean };

export default function PluginDirectory({ admin }: { admin: boolean }) {
  const [items, setItems] = useState<Plugin[]>([]);
  const [error, setError] = useState("");
  const path = "/settings/plugins";
  async function load() { setItems(await call<Plugin[]>(path)); }
  useEffect(() => { void load().catch(() => {}); }, []);
  if (!items.length) return null;
  return <section className="model-settings">
    <h2>Approved plugin bundles</h2>
    <p>Bundles reference reviewed skills and connectors. They cannot grant tools or permissions.</p>
    <ul>{items.map((item) => <li key={item.id}>
      <strong>{item.label}</strong> · {item.description}{" "}
      {admin && <button className="btn" type="button" onClick={async () => {
        setError("");
        try {
          await call(`${path}/${item.id}`, { method: "PUT", json: { enabled: !item.enabled } });
          await load();
        } catch (failure) {
          setError(failure instanceof Error ? failure.message : "Could not change plugin status.");
        }
      }}>{item.enabled ? "Disable" : "Enable"}</button>}
    </li>)}</ul>
    {error && <p role="alert">{error}</p>}
  </section>;
}
