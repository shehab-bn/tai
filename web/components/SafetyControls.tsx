"use client";

import { useEffect, useState } from "react";
import CompanionStop from "./CompanionStop";
import { call } from "@/lib/api";

type Org = { id: number; name: string; suspended: boolean };

export default function SafetyControls() {
  const [items, setItems] = useState<Org[]>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const path = "/admin/content-safety/orgs";
  useEffect(() => { void call<Org[]>(path).then(setItems).catch(() => setMessage("Could not load organizations.")); }, []);
  return <section className="model-settings">
    <h2>Content safety</h2>
    <p>Suspending an organization signs out its users and blocks new requests.</p>
    <ul>{items?.map((org) => <li key={org.id}>
      {org.name} · {org.suspended ? "Suspended" : "Active"}{" "}
      <button className="btn" type="button" disabled={busy} onClick={async () => {
        if (!org.suspended && !window.confirm(`Suspend ${org.name}?`)) return;
        setBusy(true); setMessage("");
        try {
          const result = await call<{ suspended: boolean }>(`${path}/${org.id}`, {
            method: "PUT", json: { suspended: !org.suspended },
          });
          setItems((current) => current?.map((item) => item.id === org.id ? { ...item, ...result } : item));
        } catch { setMessage("Could not update organization access."); }
        finally { setBusy(false); }
      }}>{org.suspended ? "Restore" : "Suspend"}</button>
    </li>)}</ul>
    <p role="status">{message}</p>
  </section>;
}
