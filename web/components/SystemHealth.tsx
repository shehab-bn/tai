"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";

type Health = { disk_free_bytes: number; sandbox_configured: boolean;
  providers: { name: string; enabled: boolean; circuit_open: boolean }[] };
type Latency = { profile: string; turns: number; first_ms_p50: number | null;
  first_ms_p95: number | null; total_ms_p50: number | null; total_ms_p95: number | null };

export default function SystemHealth() {
  const [health, setHealth] = useState<Health>();
  const [latency, setLatency] = useState<Latency[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    void Promise.all([call<Health>("/admin/system-health"), call<Latency[]>("/admin/turn-latency")])
      .then(([status, timings]) => { setHealth(status); setLatency(timings); })
      .catch(() => setError("System health is unavailable."));
  }, []);
  const measure = (value: number | null) => value === null ? "Unavailable" : `${value} ms`;
  return <section className="model-settings">
    <h2>System health</h2>
    {error && <p role="alert">{error}</p>}
    {!health && !error && <p role="status">Loading system health…</p>}
    {health && <>
      <p>{(health.disk_free_bytes / 1024 ** 3).toFixed(1)} GiB available · Sandbox {health.sandbox_configured ? "configured" : "off"}</p>
      <ul>{health.providers.map((provider) => <li key={provider.name}>{provider.name} ·
        {" "}{provider.enabled ? (provider.circuit_open ? "Circuit open" : "Enabled") : "Disabled"}</li>)}</ul>
      <h3>Opted-in chat latency, past 24 hours</h3>
      {!latency.length ? <p>No latency samples.</p> : <table>
        <thead><tr><th>Route</th><th>Turns</th><th>First p50</th><th>First p95</th><th>Total p50</th><th>Total p95</th></tr></thead>
        <tbody>{latency.map((row) => <tr key={row.profile}><td>{row.profile}</td><td>{row.turns}</td>
          <td>{measure(row.first_ms_p50)}</td><td>{measure(row.first_ms_p95)}</td>
          <td>{measure(row.total_ms_p50)}</td><td>{measure(row.total_ms_p95)}</td></tr>)}</tbody>
      </table>}
    </>}
  </section>;
}
