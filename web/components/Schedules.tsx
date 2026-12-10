"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";

type Schedule = {
  id: string; prompt: string; profile: string; hours: number; email_notice: number;
  paused: number; next_at: number; outcome: string | null; latest_chat: string | null;
};
type State = { allowed: boolean; routes: string[]; schedules: Schedule[] };
const base = "/settings/schedules";

export default function Schedules({ onOpen }: { onOpen: (chat: string) => void }) {
  const [state, setState] = useState<State>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    call<State>(base).then(setState).catch((failure) => setError(failure.message));
  }, []);

  async function change(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
      setState(await call<State>(base));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Schedule operation failed.");
    } finally {
      setBusy(false);
    }
  }

  return <div className="page"><div className="page-inner">
    <h2>Scheduled tasks</h2>
    {state && !state.allowed && <p>Scheduled tasks are unavailable on your plan.</p>}
    {state?.allowed && <form onSubmit={(event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const fields = new FormData(form);
      void change(async () => {
        await call(base, { method: "POST", json: {
          prompt: String(fields.get("prompt")), profile: String(fields.get("profile")),
          hours: Number(fields.get("hours")), email_notice: fields.has("email"),
        } });
        form.reset();
      });
    }}>
      <p><label>Prompt<br /><textarea name="prompt" rows={4} maxLength={4000} required /></label></p>
      <p><label>Model route <select name="profile" required>
        {state.routes.map((item) => <option key={item} value={item}>{item.replace(/^route:/, "")}</option>)}
      </select></label></p>
      <p><label>Repeat every <select name="hours" defaultValue="24">
        <option value="1">Hour</option><option value="24">Day</option><option value="168">Week</option>
      </select></label></p>
      <p><label><input type="checkbox" name="email" /> Email a notice if the platform enables scheduled email</label></p>
      <button className="btn" disabled={busy}>Create schedule</button>
    </form>}
    {!state?.schedules.length && <p>No scheduled tasks.</p>}
    {state?.schedules.map((item) => <section key={item.id}>
      <p>{item.prompt}</p>
      <p>{item.paused ? "Paused" : `Next run ${new Date(item.next_at * 1000).toLocaleString()}`}</p>
      {item.outcome && <p role="status">{item.outcome}</p>}
      {item.latest_chat && <button className="btn" type="button" onClick={() => onOpen(item.latest_chat!)}>
        Open latest chat
      </button>}{" "}
      <button className="btn" type="button" disabled={busy || (!!item.paused && !state.allowed)}
        onClick={() => void change(async () => {
          await call(`${base}/${encodeURIComponent(item.id)}`, { method: "PATCH", json: { paused: !item.paused } });
        })}>{item.paused ? "Resume" : "Pause"}</button>{" "}
      <button className="btn" type="button" disabled={busy} onClick={() => void change(async () => {
        await call(`${base}/${encodeURIComponent(item.id)}`, { method: "DELETE" });
      })}>Delete schedule</button>
    </section>)}
    {error && <p role="alert">{error}</p>}
  </div></div>;
}
