"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "@/lib/api";

export default function ReadAloud({ sid, index }: { sid: string; index: number }) {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const active = useRef<AbortController>(null);
  const media = useRef("");
  useEffect(() => () => {
    active.current?.abort();
    if (media.current) URL.revokeObjectURL(media.current);
  }, []);

  return <div>
    {url ? <audio key={url} src={url} controls autoPlay aria-label="Spoken answer" /> :
      <button className="btn" type="button" title="Send this answer to the configured speech provider"
        disabled={busy} onClick={async () => {
          const job = new AbortController();
          active.current = job;
          setBusy(true);
          setError("");
          try {
            const response = await request(`/sessions/${encodeURIComponent(sid)}/read-aloud`,
              { method: "POST", json: { index }, signal: job.signal });
            const audio = await response.blob();
            if (job.signal.aborted) return;
            media.current = URL.createObjectURL(audio);
            setUrl(media.current);
          } catch (failure) {
            if (!job.signal.aborted) setError(failure instanceof Error ? failure.message : "Speech failed.");
          } finally {
            if (!job.signal.aborted) setBusy(false);
          }
        }}>{busy ? "Preparing audio…" : "Read aloud"}</button>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
