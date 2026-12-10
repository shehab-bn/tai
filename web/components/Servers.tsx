"use client";

import { useEffect, useMemo, useState } from "react";
import { api, type Server } from "@/lib/api";

export default function Servers({ onAsk }: { onAsk: (q: string) => void }) {
  const [servers, setServers] = useState<Server[]>([]);
  const [q, setQ] = useState("");
  const [cmd, setCmd] = useState("");
  const [verdict, setVerdict] = useState<{ risk: string; reason: string } | null>(null);

  useEffect(() => {
    api.servers().then(setServers);
  }, []);

  const shown = useMemo(() => {
    const s = q.toLowerCase();
    return servers.filter((x) => !s || `${x.id} ${x.host} ${x.name} ${x.role}`.toLowerCase().includes(s));
  }, [servers, q]);

  async function check(e: React.FormEvent) {
    e.preventDefault();
    if (cmd.trim()) setVerdict(await api.check(cmd));
  }

  return (
    <div className="page">
      <div className="page-inner">
      <h1>Servers</h1>
      <p className="muted">From the server registry. TosAI can only connect to these hosts.</p>

      <form className="policy" onSubmit={check}>
        <input value={cmd} onChange={(e) => setCmd(e.target.value)} placeholder="Check a command against the policy, e.g. systemctl restart nginx" />
        <button className="btn primary">Check</button>
        {verdict && (
          <span>
            <span className={`pill risk-${verdict.risk}`}>{verdict.risk}</span> <span className="muted small">{verdict.reason}</span>
          </span>
        )}
      </form>

      <input className="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Filter ${servers.length} servers`} />
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>Host</th>
            <th>Role</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {shown.map((s) => (
            <tr key={s.id}>
              <td>
                <code>{s.id}</code>
              </td>
              <td className="mono">
                {s.host}
                {s.port !== 22 && <span className="muted">:{s.port}</span>}
              </td>
              <td className="role-cell" title={s.role}>
                {s.role}
              </td>
              <td>
                <button className="btn small" onClick={() => onAsk(`Run a health check on ${s.id}: load, memory, disk and failed services.`)}>
                  Health check
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </div>
  );
}
