"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

export default function SavedMemory() {
  const [state, setState] = useState<Awaited<ReturnType<typeof api.memory>>>();
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.memory().then(setState).catch((failure) => setError(failure instanceof Error ? failure.message : "Could not load saved memory."));
  }, []);

  async function update(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      setState(await api.memory());
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not update memory.");
    } finally {
      setBusy(false);
    }
  }

  return <div className="page"><div className="page-inner">
    <h2>Saved memory</h2>
    {!state && !error && <p role="status">Loading saved memory…</p>}
    {state && <p>
      <a className="btn" href="/api/settings/memory/export" download>Export memory as JSON</a>{" "}
      <button className="btn" type="button" disabled={busy} onClick={() => setConfirm(true)}>Forget everything</button>
    </p>}
    {confirm && <div role="group" aria-label="Confirm forgetting memories">
      <p>Delete your saved memories and pending proposals? Existing chat messages stay in your history.</p>
      <button className="btn" type="button" disabled={busy}
        onClick={() => void update(async () => { await api.forgetMemory(); setConfirm(false); })}>Delete all memories</button>{" "}
      <button className="btn" type="button" disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
    </div>}
    {state?.allowed && state.items.length === 0 && <p>No saved memories yet.</p>}
    {state && !state.allowed && <p>Memory is unavailable on your plan.</p>}
    {state?.items.map((item) => <form key={item.id} onSubmit={(event) => {
      event.preventDefault();
      const text = String(new FormData(event.currentTarget).get("text"));
      void update(() => api.editMemory(item.id, text));
    }}>
      <label>Saved memory<br /><textarea name="text" defaultValue={item.text} required maxLength={500} /></label>
      <p>
        <button className="btn" disabled={busy || !state.allowed}>Save changes</button>
        <button className="btn" type="button" disabled={busy}
          onClick={() => void update(() => api.deleteMemory(item.id))}>Delete memory</button>
      </p>
    </form>)}
    {error && <p role="alert">{error}</p>}
  </div></div>;
}
