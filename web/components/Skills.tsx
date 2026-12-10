"use client";

import { useEffect, useState } from "react";
import { call } from "@/lib/api";

type Skill = { name: string; description: string; digest: string; approved: boolean };
const path = "/settings/skills";

export default function Skills({ admin }: { admin: boolean }) {
  const [skills, setSkills] = useState<Skill[]>();
  const [detail, setDetail] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [previous, setPrevious] = useState("");
  async function load() { setSkills(await call<Skill[]>(path)); }
  useEffect(() => { void load().catch(() => {}); }, []);
  if (!skills) return null;

  async function perform(action: () => Promise<void>) {
    setBusy(true); setError("");
    try { await action(); }
    catch (err) { setError(err instanceof Error ? err.message : "Skill operation failed."); }
    finally { setBusy(false); }
  }

  return <section className="model-settings">
    <h2>Skills</h2>
    {admin && <form onSubmit={(event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const file = new FormData(form).get("skill");
      if (!(file instanceof File)) return;
      setDetail("");
      void perform(async () => { await call(path, { method: "POST", body: file }); form.reset(); await load(); });
    }}>
      <label>Skill ZIP with SKILL.md <input name="skill" type="file" accept=".zip" required /></label>{" "}
      <button type="submit" className="btn" disabled={busy}>Import for review</button>
    </form>}
    {error && <p role="alert">{error}</p>}
    {admin && skills.length > 1 && <p><label>Previous version for comparison <select value={previous}
      onChange={(event) => setPrevious(event.target.value)}>
      <option value="">Select version</option>
      {skills.map((skill) => <option key={skill.digest} value={skill.digest}>
        {skill.name} · {skill.digest.slice(0, 12)}
      </option>)}
    </select></label></p>}
    <ul>{skills.map((skill) => <li key={skill.digest}>
      <strong>{skill.name}</strong> · {skill.description} · {skill.digest.slice(0, 12)}
      {skill.approved ? " · Approved" : " · Awaiting review"}{" "}
      {admin && previous && previous !== skill.digest && <button type="button" className="btn" disabled={busy} onClick={() => {
        void perform(async () => { setDetail((await call<{ diff: string }>(path + "/compare",
          { method: "POST", json: { name: skill.name, digest: skill.digest, previous } })).diff); });
      }}>Compare instructions</button>}{" "}
      {(skill.approved || admin) && <button type="button" className="btn" disabled={busy} onClick={() => {
        void perform(async () => { setDetail((await call<{ instructions: string }>(path + (admin ? "/inspect" : "/load"),
          { method: "POST", json: { name: skill.name, digest: skill.digest } })).instructions); });
      }}>{admin ? "Review instructions" : "View instructions"}</button>}{" "}
      {admin && <button type="button" className="btn" disabled={busy} onClick={() => {
        if (!skill.approved && !window.confirm(`Approve this exact version of ${skill.name}?`)) return;
        void perform(async () => { await call(path + "/approval", { method: "PUT",
          json: { name: skill.name, digest: skill.digest, approved: !skill.approved } }); await load(); });
      }}>{skill.approved ? "Withdraw approval" : "Approve version"}</button>}
    </li>)}</ul>
    {detail && <pre>{detail}</pre>}
  </section>;
}
