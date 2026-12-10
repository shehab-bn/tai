"use client";

import { useEffect, useState } from "react";
import { api, Usage as UsageData } from "../lib/api";

const integer = new Intl.NumberFormat();
const dollars = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 6 });

export default function Usage() {
  const [usage, setUsage] = useState<UsageData>();
  const [error, setError] = useState("");
  useEffect(() => {
    api.usage().then(setUsage).catch((error) => setError(error.message));
  }, []);

  const totals = new Map<number, { tokens: number; cost: number }>();
  for (const row of usage?.rows ?? []) {
    const total = totals.get(row.org_id) ?? { tokens: 0, cost: 0 };
    total.tokens += row.input_tokens + row.output_tokens;
    total.cost += row.cost ?? 0;
    totals.set(row.org_id, total);
  }
  const orgs = [...(usage?.orgs ?? [])].sort((a, b) => (totals.get(b.id)?.cost ?? 0) - (totals.get(a.id)?.cost ?? 0));

  return <section className="model-settings">
    <h2>Usage this month (UTC)</h2>
    {error && <p role="alert">{error}</p>}
    {!usage && !error && <p role="status">Loading usage…</p>}
    {usage && <>
      <table>
        <thead><tr><th>Organization</th><th>Tokens</th><th>Budget</th><th>Reported cost</th><th>Budget status</th></tr></thead>
        <tbody>{orgs.map((org) => {
          const total = totals.get(org.id) ?? { tokens: 0, cost: 0 };
          const status = org.budget && total.tokens >= org.budget ? "Budget reached"
            : org.budget && total.tokens >= org.budget * 0.8 ? "Near budget" : "";
          return <tr key={org.id}><td>{org.name}</td><td>{integer.format(total.tokens)}</td>
            <td>{org.budget === null ? "Unassigned" : integer.format(org.budget)}</td>
            <td>{dollars.format(total.cost)}</td><td>{status}</td></tr>;
        })}</tbody>
      </table>
      <h3>Daily usage by route and provider</h3>
      {usage.rows.length === 0 ? <p>No managed model usage this month.</p> : <table>
        <thead><tr><th>Day</th><th>Organization</th><th>Route</th><th>Provider</th><th>Input</th><th>Output</th><th>Reported cost</th></tr></thead>
        <tbody>{usage.rows.map((row) => <tr key={JSON.stringify([row.day, row.org_id, row.route, row.provider])}>
          <td>{row.day}</td><td>{orgs.find((org) => org.id === row.org_id)?.name}</td>
          <td>{row.route}</td><td>{row.provider}</td><td>{integer.format(row.input_tokens)}</td>
          <td>{integer.format(row.output_tokens)}</td><td>{row.cost === null ? "Unavailable" : dollars.format(row.cost)}</td>
        </tr>)}</tbody>
      </table>}
    </>}
  </section>;
}
