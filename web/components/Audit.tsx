"use client";

import { useEffect, useState, type FormEvent } from "react";
import { api, type AuditRecord } from "@/lib/api";

const SKIP = new Set(["ts", "event", "actor", "prev", "hash"]);

export default function Audit() {
  const [data, setData] = useState<{ chain_ok: boolean; message: string; records: AuditRecord[] } | null>(null);
  const [err, setErr] = useState("");

  const [filters, setFilters] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    let current = true;
    api.audit(300, filters).then((result) => {
      if (current) setData(result);
    }).catch((error) => {
      if (current) setErr(error.message);
    });
    return () => { current = false; };
  }, [filters, refresh]);

  function load(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const query = new URLSearchParams();
    for (const [key, value] of new FormData(event.currentTarget)) {
      const text = String(value).trim();
      if (text) query.set(key, text);
    }
    setData(null);
    setErr("");
    setFilters(query.toString());
    setRefresh((value) => value + 1);
  }

  return (
    <div className="page">
      <div className="page-inner">
      <div className="row between">
        <h1>Audit log</h1>
        {data && <a className="btn" href={`/api/audit?export=true&${filters}`} download>Export JSON</a>}
      </div>
      <form className="row audit-filters" onSubmit={load}>
        <label>User<input name="user" placeholder="Exact actor" /></label>
        <label>Server<input name="server" placeholder="Exact server ID" /></label>
        <label>Risk
          <select name="risk">
            <option value="">Any risk</option>
            <option value="read">Read</option>
            <option value="change">Change</option>
            <option value="destructive">Destructive</option>
            <option value="denied">Denied</option>
          </select>
        </label>
        <label>From (UTC)<input type="date" name="start" /></label>
        <label>Through (UTC)<input type="date" name="end" /></label>
        <button className="btn" type="submit">Apply filters</button>
      </form>
      {err && <p className="error">{err}</p>}
      {data && (
        <>
          <div className={data.chain_ok ? "chain ok" : "chain bad"}>
            {data.chain_ok ? "Hash chain intact" : "Hash chain BROKEN"} — {data.message}
          </div>
          {data.records.length === 0 && <p>No matching audit records.</p>}
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Event</th>
                <th>Actor</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {[...data.records].reverse().map((r, i) => (
                <tr key={i}>
                  <td className="mono small nowrap">{new Date(r.ts * 1000).toLocaleString()}</td>
                  <td>
                    <span className={`pill ev-${r.event}`}>{r.event}</span>
                  </td>
                  <td>{r.actor}</td>
                  <td className="mono small">
                    {Object.entries(r)
                      .filter(([k]) => !SKIP.has(k))
                      .map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`)
                      .join("  ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      </div>
    </div>
  );
}
