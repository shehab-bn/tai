"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";

type Style = { tone: string; version: string; enabled: boolean };

export default function AnswerTone() {
  const [style, setStyle] = useState<Style>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const path = "/settings/answer-style";
  useEffect(() => { void call<Style>(path).then(setStyle).catch(() => {}); }, []);
  if (!style?.enabled) return null;
  return <section className="model-settings">
    <h2>Answer style</h2>
    <form onSubmit={async (event) => {
      event.preventDefault(); setBusy(true); setMessage("");
      try {
        const result = await call<Style>(path, { method: "PUT", json: { tone: style.tone } });
        setStyle({ ...result, enabled: true }); setMessage("Organization tone saved.");
      } catch { setMessage("Could not save answer style."); }
      finally { setBusy(false); }
    }}>
      <label>Tone <select value={style.tone} onChange={(event) => setStyle({ ...style, tone: event.target.value })}>
        <option value="default">Default</option><option value="formal">Formal</option>
        <option value="warm">Warm</option><option value="concise">Concise</option>
      </select></label>{" "}
      <button type="submit" className="btn" disabled={busy}>Save tone</button>
      <p className="muted small">{style.version}</p>
      <p role="status">{message}</p>
    </form>
  </section>;
}
