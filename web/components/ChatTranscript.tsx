import { useState } from "react";
import { call, type AgentEvent } from "@/lib/api";
import { groupEvents } from "@/lib/chat-events";
import { SentAttachments } from "./ChatAttachments";
import ChatMarkdown from "./ChatMarkdown";
import ChatSteps from "./ChatSteps";
import ReadAloud from "./ReadAloud";
import WebSourceChips from "./WebSourceChips";

export default function ChatTranscript({ events, sid, options, readAloud, feedback }: {
  events: AgentEvent[]; sid: string | null; options: { id: string; label: string }[]; readAloud?: boolean; feedback?: boolean;
}) {
  const [votes, setVotes] = useState<Record<number, "up" | "down">>({});
  const [error, setError] = useState("");
  async function vote(index: number, value: "up" | "down") {
    await call(`/sessions/${encodeURIComponent(sid!)}/feedback`, { method: "PUT", json: { event: index, vote: value } });
    setVotes((current) => ({ ...current, [index]: value }));
  }
  return <>
    {error && <p role="alert">{error}</p>}
    {groupEvents(events, readAloud || feedback).map((g, i) =>
      g.kind === "analysis" ? sid && <section key={i} aria-label="Analysis results">
        <p>Analysis results</p>
        <SentAttachments sid={sid} ids={g.attachmentIds} analysis />
      </section> : g.kind === "image" ? sid && <section key={i} aria-label="Generated image">
        <p>Generated image</p>
        <SentAttachments sid={sid} ids={g.attachmentIds} />
      </section> : g.kind === "model" ? (
        <p key={i} className="muted small">Switched to {options.find((p) => p.id === g.profile)?.label ?? g.profile}</p>
      ) : g.kind === "user" ? (
        <div key={i} className="user-msg">
          {g.text}
          {sid && g.attachmentIds?.length ? <SentAttachments
            key={`${sid}:${g.attachmentIds.join(",")}`} sid={sid} ids={g.attachmentIds} /> : null}
        </div>
      ) : (
        <div key={i} className="bot-turn">
          {g.trail?.length ? <details open={g.trail.some((step) => step.state === "running")}>
            <summary>{[...g.trail].reverse().find((step) => step.state === "running")?.label ?? `${g.trail.length} steps`}</summary>
            <ul>{g.trail.map((step) => <li key={step.step}>
              {step.label} · {step.state}{step.state !== "running" ? ` · ${(step.elapsed_ms / 1000).toFixed(1)}s` : ""}
            </li>)}</ul>
          </details> : null}
          {g.steps.length > 0 && <ChatSteps steps={g.steps} />}
          {g.checkNotice && <p role="alert" className="error">{g.checkNotice}</p>}
          {g.checkOutput && <pre aria-label="Project check output">{g.checkOutput}</pre>}
          {g.texts.map((t, j) => (
            <div key={j} className="md serif-body">
              <ChatMarkdown webDerived={g.webDerived}>{t}</ChatMarkdown>
              {feedback && sid && g.answerIndices?.[j] !== undefined && (["up", "down"] as const).map((direction) => {
                const index = g.answerIndices![j];
                return <button type="button" key={direction} className="btn" aria-pressed={votes[index] === direction}
                  onClick={() => { setError(""); void vote(index, direction).catch(() => setError("Could not save feedback.")); }}
                >{direction === "up" ? "Helpful" : "Not helpful"}</button>;
              })}
              {readAloud && sid && g.answerIndices?.[j] !== undefined &&
                <ReadAloud key={g.answerIndices[j]} sid={sid} index={g.answerIndices[j]} />}
            </div>
          ))}
          {g.displayModel && <p className="muted small">Answered by {g.displayModel}</p>}
          <WebSourceChips steps={g.webSources ?? []} />
          {g.resumed && <p role="status">Reply resumed after a provider interruption.</p>}
          {g.error && <div className="turn-error">{g.error}</div>}
        </div>
      ),
    )}
  </>;
}
