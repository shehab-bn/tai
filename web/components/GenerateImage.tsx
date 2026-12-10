"use client";

import { useEffect, useRef, useState } from "react";
import { call } from "@/lib/api";

export default function GenerateImage({ sid, session, disabled }: { sid: string | null; session: () => Promise<string>; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const active = useRef<AbortController>(null);
  const prior = useRef(sid);
  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => {
    if (prior.current !== null && prior.current !== sid) {
      active.current?.abort();
      setBusy(false);
      setError("");
      setOpen(false);
    }
    prior.current = sid;
  }, [sid]);

  return <section aria-label="Generate an image">
    <button className="btn" type="button" aria-expanded={open} disabled={disabled}
      onClick={() => setOpen(!open)}>Generate image</button>
    {open && <form onSubmit={async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const prompt = String(new FormData(form).get("prompt"));
      const run = new AbortController();
      active.current = run;
      setBusy(true);
      setError("");
      try {
        const sid = await session();
        await call(`/sessions/${encodeURIComponent(sid)}/generated-image`,
          { method: "POST", json: { prompt }, signal: run.signal });
        if (!run.signal.aborted) { form.reset(); setOpen(false); }
      } catch (failure) {
        if (!run.signal.aborted) setError(failure instanceof Error ? failure.message : "Image generation failed.");
      } finally {
        if (!run.signal.aborted) setBusy(false);
      }
    }}>
      <label>Image prompt<br /><textarea rows={3} name="prompt" maxLength={2000} required /></label>
      <p className="small muted">Your prompt goes to the configured image provider.</p>
      <button className="btn" disabled={busy || disabled}>{busy ? "Generating…" : "Generate"}</button>
    </form>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
