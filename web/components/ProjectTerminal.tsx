"use client";

import { useState } from "react";
import { call, type AgentEvent } from "@/lib/api";
import { terminalRun } from "@/lib/project-terminal";

export default function ProjectTerminal({ sid, events, busy }: { sid: string; events: AgentEvent[]; busy: boolean }) {
  const [stopping, setStopping] = useState("");
  const [failure, setFailure] = useState<{ run: string; text: string }>();
  const check = terminalRun(events);
  if (!check) return null;
  const path = `/sessions/${encodeURIComponent(sid)}/project-checks/${encodeURIComponent(check.run)}/stop`;
  return <section aria-label="Project check terminal">
    <div className="row">
      <strong>Project check</strong>
      <p role="status">{check.status === "running" && !busy ? "Interrupted" : check.status}</p>
      {busy && check.status === "running" && <button className="btn" type="button" disabled={stopping === check.run}
        onClick={async () => {
          setStopping(check.run);
          setFailure(undefined);
          try {
            await call(path, { method: "POST" });
          } catch (error) {
            setStopping("");
            setFailure({ run: check.run, text: error instanceof Error ? error.message : "Could not stop check." });
          }
        }}>{stopping === check.run ? "Stopping…" : "Stop"}</button>}
    </div>
    <pre className="project-terminal" tabIndex={0} aria-label="Project check output">{check.output}</pre>
    {failure?.run === check.run && <p role="alert">{failure.text}</p>}
  </section>;
}
