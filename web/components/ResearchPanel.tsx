"use client";

import { useEffect, useState } from "react";
import { call, type AgentEvent } from "@/lib/api";
import { latestResearch } from "@/lib/research";
import WebSourceChips from "./WebSourceChips";

export default function ResearchPanel({ sid, events }: { sid: string; events: AgentEvent[] }) {
  const [available, setAvailable] = useState<boolean>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const status = latestResearch(events);
  const base = `/sessions/${encodeURIComponent(sid)}/research`;
  useEffect(() => {
    call<{ available: boolean }>("/research/status").then(({ available }) => setAvailable(available))
      .catch((failure) => setError(failure.message));
  }, []);

  async function invoke(path: string, json?: object) {
    setBusy(true);
    setError("");
    try {
      await call(path, { method: "POST", json });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Research request failed.");
    } finally {
      setBusy(false);
    }
  }

  return <section aria-label="Research">
    {available === false && <p role="status">Research is unavailable while web egress verification is pending.</p>}
    {available && (!status.run || status.finished) && <form onSubmit={(event) => {
      event.preventDefault();
      void invoke(base, { topic: new FormData(event.currentTarget).get("topic") });
    }}>
      <label>Research topic <input name="topic" maxLength={256} required /></label>{" "}
      <button className="btn" disabled={busy}>Start research</button>
    </form>}
    {status.run && <>
      <ul aria-label="Research steps">{status.steps.map((step, index) =>
        <li key={index}>{step.label} · {step.searches} searches · {step.pages} pages</li>)}</ul>
      {status.finished ? <p role="status">Research {status.finished}.</p> :
        <button className="btn" type="button" disabled={busy}
          onClick={() => void invoke(`${base}/${encodeURIComponent(status.run)}/cancel`)}>Cancel research</button>}
      {status.report && <>
        <a className="btn" download href={`/api/sessions/${encodeURIComponent(sid)}/artifacts/${encodeURIComponent(
          status.report.artifact,
        )}/${status.report.version}?download=true`}>Download report</a>
        <WebSourceChips steps={[{ type: "web_sources", operation: "fetch_page", urls: status.report.urls }]} />
      </>}
    </>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
