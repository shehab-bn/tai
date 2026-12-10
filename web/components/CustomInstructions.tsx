"use client";

import { useEffect, useState } from "react";
import { api, type Instructions } from "@/lib/api";

const empty = { enabled: false, about: "", style: "" };

export default function CustomInstructions() {
  const [form, setForm] = useState<Instructions>();
  const [allowed, setAllowed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api.instructions().then(({ allowed, ...fields }) => {
      setAllowed(allowed);
      setForm(fields);
    }).catch((failure) => setError(failure instanceof Error ? failure.message : "Could not load custom instructions."));
  }, []);

  async function save(fields: Instructions) {
    setBusy(true);
    setStatus("");
    setError("");
    try {
      setForm(await api.saveInstructions(fields));
      setStatus("Settings saved.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not save settings.");
    } finally {
      setBusy(false);
    }
  }

  return <div className="page"><div className="page-inner">
    <h1>Custom instructions</h1>
    {!form && !error && <p role="status">Loading custom instructions…</p>}
    {form && <form onSubmit={(event) => { event.preventDefault(); void save(form); }}>
      {allowed ? <p>Chats that use your custom instructions keep tools disabled.</p>
        : <p>Custom instructions are unavailable on your plan.</p>}
      <fieldset disabled={!allowed || busy}>
        <legend>Response preferences</legend>
        <p><label><input type="checkbox" checked={form.enabled}
          onChange={(event) => setForm({ ...form, enabled: event.target.checked })} /> Use custom instructions</label></p>
        <p><label>About me<br /><textarea rows={4} maxLength={1500} value={form.about}
          onChange={(event) => setForm({ ...form, about: event.target.value })} /></label></p>
        <p><label>How should TosAI answer?<br /><textarea rows={4} maxLength={1500} value={form.style}
          onChange={(event) => setForm({ ...form, style: event.target.value })} /></label></p>
        <button className="btn" type="submit">Save</button>
      </fieldset>
      <button className="btn" type="button" disabled={busy} onClick={() => void save(empty)}>Clear custom instructions</button>
    </form>}
    {status && <p role="status">{status}</p>}
    {error && <p role="alert">{error}</p>}
  </div></div>;
}
