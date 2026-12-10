"use client";

import { useEffect, useState } from "react";
import { api, type ClientHostKey, type ClientServer } from "@/lib/api";

export default function ClientServers({ canManage }: { canManage: boolean }) {
  const [servers, setServers] = useState<ClientServer[]>([]);
  const [hostKey, setHostKey] = useState<{ id: string; key: ClientHostKey }>();
  const [restart, setRestart] = useState<{ id: string; units: string }>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.clientServers().then(setServers).catch((error) => setError(error.message));
  }, []);

  async function change(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="model-settings">
    <h1>Servers</h1>
    {error && <p role="alert">{error}</p>}
    <ul>{servers.map((server) => <li key={server.id}>
      {server.name} ({server.username}@{server.host}:{server.port})
      <p>Server ID <code>{server.id}</code></p>
      {canManage && <>
        <button className="btn" disabled={busy} onClick={() => change(async () => {
          setHostKey(undefined);
          const key = await api.discoverClientHostKey(server.id);
          setHostKey({ id: server.id, key });
        })}>Discover host key</button>
        {hostKey?.id === server.id && <div>
          <p>{hostKey.key.confirmed ? "Confirmed fingerprint" : "Discovered fingerprint"} <code>{hostKey.key.fingerprint}</code></p>
          {!hostKey.key.confirmed && <>
            <p>Run this from your server console to list its host keys. Confirm only if the SHA256 fingerprint matches any listed key. Some servers list only RSA or DSA keys.</p>
            <pre><code>{"for key in /etc/ssh/ssh_host_*_key.pub; do ssh-keygen -lf \"$key\"; done"}</code></pre>
            <button className="btn" disabled={busy} onClick={() => change(async () => {
              setHostKey(undefined);
              const key = await api.confirmClientHostKey(server.id, hostKey.key.fingerprint);
              setHostKey({ id: server.id, key });
            })}>Confirm matching fingerprint</button>
          </>}
        </div>}
        <button className="btn" disabled={busy} onClick={() => change(async () => {
          const { services } = await api.clientRestartServices(server.id);
          setRestart({ id: server.id, units: services.join("\n") });
        })}>Edit restart allowlist</button>
        {restart?.id === server.id && <form onSubmit={(event) => {
          event.preventDefault();
          void change(async () => {
            await api.setClientRestartServices(server.id, restart.units.split(/\r?\n/).map((unit) => unit.trim()).filter(Boolean));
            setRestart(undefined);
          });
        }}>
          <label>Services eligible for approved restart (one .service unit per line)
            <textarea disabled={busy} value={restart.units} onChange={(event) =>
              setRestart({ id: server.id, units: event.target.value })} />
          </label>
          <button className="btn" disabled={busy}>Save restart allowlist</button>
          <button className="btn" type="button" disabled={busy} onClick={() => setRestart(undefined)}>Cancel</button>
        </form>}
        <button className="btn" disabled={busy} onClick={() => {
          if (!window.confirm(`Remove ${server.name} and delete the organization's SSH key? Remaining servers will need a new key.`)) return;
          void change(async () => {
            await api.removeClientServer(server.id);
            setServers((items) => items.filter(({ id }) => id !== server.id));
            if (restart?.id === server.id) setRestart(undefined);
            if (hostKey?.id === server.id) setHostKey(undefined);
          });
        }}>Remove {server.name}</button>
      </>}
    </li>)}</ul>
    {canManage && <form onSubmit={(event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const fields = new FormData(form);
      void change(async () => {
        const saved = await api.addClientServer({
          name: String(fields.get("name")), host: String(fields.get("host")),
          port: Number(fields.get("port")), username: String(fields.get("username")),
          authorized: fields.has("authorized"),
        });
        setServers((items) => [...items, saved]);
        form.reset();
      });
    }}>
      <fieldset disabled={busy}>
        <legend>Add server</legend>
        <p><label>Name <input name="name" required maxLength={80} /></label></p>
        <p><label>Public IPv4 address <input name="host" required /></label></p>
        <p><label>SSH port <input name="port" type="number" min={1} max={65535} defaultValue={22} required /></label></p>
        <p><label>SSH username <input name="username" required maxLength={32} /></label></p>
        <p><label><input name="authorized" type="checkbox" required /> I own this server or am authorized to manage it.</label></p>
        <button className="btn">Add server</button>
      </fieldset>
    </form>}
  </section>;
}
