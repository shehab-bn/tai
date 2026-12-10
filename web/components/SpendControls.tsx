"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";

type Limit = { id: number; label: string; monthly: number | null; daily: number | null; used: number; warning: boolean };
type Status = { paused: boolean; orgs: Limit[] };

export default function SpendControls() {
  const [status, setStatus] = useState<Status>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const path = "/admin/spend";
  async function refresh() { setStatus(await call<Status>(path)); }
  useEffect(() => { void refresh().catch(() => setError("Could not load spending controls.")); }, []);

  async function update(suffix: string, json: unknown) {
    setBusy(true);
    setError("");
    try {
      await call(path + suffix, { method: "PUT", json });
      await refresh();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not save spending controls.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="model-settings">
    <h2>Paid-provider spending</h2>
    {error && <p role="alert">{error}</p>}
    {status && <>
      <p role="status">Paid providers are {status.paused ? "paused" : "available"}.</p>
      <button className="btn" disabled={busy} onClick={() => {
        if (status.paused || window.confirm("Pause all paid-provider calls?")) void update("", { paused: !status.paused });
      }}>{status.paused ? "Resume paid providers" : "Pause paid providers"}</button>
      <p>Limits use USD and UTC. Leave a limit blank to remove it.</p>
      {status.orgs.map((org) => <form key={org.id} onSubmit={(event) => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        const amount = (field: string) => fields.get(field) === "" ? null : Math.round(Number(fields.get(field)) * 1000000);
        void update(`/${org.id}`, { monthly: amount("monthly"), daily: amount("daily") });
      }}>
        <fieldset disabled={busy}>
          <legend>{org.label}</legend>
          <p>Recorded or reserved this month: ${(org.used / 1000000).toFixed(4)}.</p>
          {org.warning && <p role="status">Organization spend has reached 80% of its monthly limit.</p>}
          <label>Monthly organization limit <input name="monthly" type="number" min="0" max="1000000" step="0.000001"
            defaultValue={org.monthly === null ? "" : org.monthly / 1000000} /></label>{" "}
          <label>Daily account limit <input name="daily" type="number" min="0" max="1000000" step="0.000001"
            defaultValue={org.daily === null ? "" : org.daily / 1000000} /></label>{" "}
          <button className="btn">Save spending limits</button>
        </fieldset>
      </form>)}
    </>}
  </section>;
}
