"use client";

import { useEffect, useState } from "react";
import { shares } from "@/lib/chat-shares";

export default function ShareSettings() {
  const [items, setItems] = useState<Awaited<ReturnType<typeof shares.list>>>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    shares.list().then(setItems).catch((failure) => setError(failure.message));
  }, []);

  return <div className="page"><div className="page-inner">
    <h2>Shared chats</h2>
    {!items.length && <p>No active links.</p>}
    <ul>{items.map((item) => <li key={item.id}>
      {item.title} · {item.expires ? new Date(item.expires * 1000).toLocaleDateString() : "Until revoked"}{" "}
      <button className="btn" type="button" disabled={busy} onClick={async () => {
        setBusy(true);
        setError("");
        try {
          await shares.revoke(item.id);
          setItems((current) => current.filter((link) => link.id !== item.id));
        } catch (failure) {
          setError(failure instanceof Error ? failure.message : "Could not revoke share.");
        } finally {
          setBusy(false);
        }
      }}>Revoke link</button>
    </li>)}</ul>
    {error && <p role="alert">{error}</p>}
  </div></div>;
}
