"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";

type Status = { enabled: boolean; devices: { id: string; label: string; expires: number }[] };
const path = "/settings/companion";

export default function CompanionDevices() {
  const [status, setStatus] = useState<Status>();
  const [code, setCode] = useState("");
  const [message, setMessage] = useState("");
  async function load() { setStatus(await call<Status>(path)); }
  useEffect(() => { void load().catch(() => {}); }, []);
  if (!status || !status.enabled && !status.devices.length) return null;
  return <section className="model-settings">
    <h2>Desktop companion devices</h2>
    {status.enabled && <form onSubmit={async (event) => {
      event.preventDefault();
      setCode(""); setMessage("");
      const form = event.currentTarget;
      try {
        const response = await call<{ code: string }>(path + "/pairs", {
          method: "POST", json: { label: new FormData(form).get("label") },
        });
        setCode(response.code);
        form.reset();
      } catch (failure) {
        setMessage(failure instanceof Error ? failure.message : "Pairing code unavailable.");
      }
    }}>
      <label>Device label <input name="label" required maxLength={48} /></label>{" "}
      <button className="btn" type="submit">Generate a pairing code</button>
    </form>}
    {code && <p>One-time code, expires in five minutes <code>{code}</code>{" "}
      <button className="btn" type="button" onClick={() => setCode("")}>Hide code</button></p>}
    {status.devices.map((device) => <p key={device.id}>{device.label}{" "}
      <button className="btn" type="button" onClick={async () => {
        try { await call(`${path}/${device.id}`, { method: "DELETE" }); await load(); }
        catch { setMessage("Could not revoke the device."); }
      }}>Revoke</button>
    </p>)}
    {message && <p role="status">{message}</p>}
  </section>;
}
