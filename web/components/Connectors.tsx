"use client";

import { useEffect, useState } from "react";
import { api, call, type Usage } from "@/lib/api";

type Connector = {
  name: string; label: string; url: string; organizations: number[];
  tools: { name: string; risk: "read" | "write" }[];
};
const base = "/admin/connectors";

export default function Connectors() {
  const [items, setItems] = useState<Connector[]>([]);
  const [orgs, setOrgs] = useState<Usage["orgs"]>([]);
  const [count, setCount] = useState(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    Promise.all([call<Connector[]>(base), api.usage(), call<{ calls: number }[]>("/admin/connector-usage")])
      .then(([list, usage, counts]) => {
        setItems(list);
        setOrgs(usage.orgs);
        setCount(counts.reduce((total, item) => total + item.calls, 0));
      }).catch((failure) => setError(failure.message));
  }, []);

  async function change(action: () => Promise<void>) {
    setError("");
    setBusy(true);
    try {
      await action();
      setItems(await call<Connector[]>(base));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Connector update failed.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="model-settings">
    <h2>Approved connectors</h2>
    <p>Live connector access is unavailable. Catalog changes do not open network access.</p>
    <p>Calls today (UTC): {count}</p>
    <form onSubmit={(event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const input = new FormData(form);
      const name = String(input.get("name"));
      void change(async () => {
        await call(`${base}/${encodeURIComponent(name)}`, { method: "PUT", json: {
          url: input.get("url"), label: input.get("label"),
          tools: JSON.parse(String(input.get("tools"))),
        } });
        form.reset();
      });
    }}>
      <p><label>Connector ID <input name="name" required maxLength={24} pattern="[a-z0-9][a-z0-9_\-]*" /></label></p>
      <p><label>Label <input name="label" required maxLength={80} /></label></p>
      <p><label>HTTPS endpoint <input name="url" type="url" required maxLength={400} /></label></p>
      <p><label>Allowed tools as JSON, each with name, risk and input_schema<br />
        <textarea name="tools" required maxLength={65536} /></label></p>
      <button className="btn" disabled={busy}>Save connector</button>
    </form>
    {items.map((connector) => <section key={connector.name}>
      <h3>{connector.label}</h3>
      <p>{connector.name} · {connector.url}</p>
      <ul>{connector.tools.map((tool) => <li key={tool.name}>{tool.name} · {tool.risk}</li>)}</ul>
      <fieldset disabled={busy}>
        <legend>Organizations</legend>
        {orgs.map((org) => <label key={org.id}><input type="checkbox" checked={connector.organizations.includes(org.id)}
          onChange={(event) => {
            const enabled = event.target.checked;
            void change(async () => {
              await call(`${base}/${encodeURIComponent(connector.name)}/orgs/${org.id}`,
                { method: "PUT", json: { enabled } });
            });
          }} /> {org.name} </label>)}
      </fieldset>
      <form onSubmit={(event) => {
        event.preventDefault();
        const form = event.currentTarget;
        const input = new FormData(form);
        void change(async () => {
          await call(`${base}/${encodeURIComponent(connector.name)}/orgs/${input.get("org")}`, {
            method: "PUT", json: { enabled: true, secret: input.get("secret") },
          });
          form.reset();
        });
      }}>
        <label>Organization <select name="org" required defaultValue="">
          <option value="" disabled>Select an organization</option>
          {orgs.map((org) => <option key={org.id} value={org.id}>{org.name}</option>)}
        </select></label>
        <label>Organization bearer credential <input name="secret" type="password" autoComplete="off"
          required minLength={8} maxLength={512} /></label>
        <button className="btn" disabled={busy}>Save credential and grant access</button>
      </form>
    </section>)}
    {error && <p role="alert">{error}</p>}
  </section>;
}
