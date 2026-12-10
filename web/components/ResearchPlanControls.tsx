"use client";

import { useEffect, useState } from "react";
import { call, type Plan } from "@/lib/api";
import type { ResearchPlan } from "@/lib/research";

const limits: [Exclude<keyof ResearchPlan, "deep_research">, string, number, number][] = [
  ["research_runs_per_day", "Research runs per day (UTC)", 1, 20],
  ["research_searches", "Searches per run", 1, 5],
  ["research_pages", "Pages per run", 1, 12],
  ["research_seconds", "Seconds per run", 1, 120],
  ["research_tokens", "Report token budget per run", 256, 8192],
];

export default function ResearchPlanControls({ plan, update }: { plan: Plan; update: (plan: Plan) => void }) {
  const [runs, setRuns] = useState<number>();
  const [error, setError] = useState("");
  useEffect(() => {
    call<{ runs: number }[]>("/admin/research-usage").then((rows) =>
      setRuns(rows.reduce((sum, item) => sum + item.runs, 0))).catch((failure) => setError(failure.message));
  }, []);
  return <fieldset>
    <legend>Research</legend>
    <p><label><input type="checkbox" checked={plan.deep_research}
      onChange={(event) => update({ ...plan, deep_research: event.target.checked })} /> Deep research</label></p>
    {limits.map(([key, label, min, max]) => <p key={key}><label>{label} <input type="number"
      required min={min} max={max} value={plan[key]}
      onChange={(event) => update({ ...plan, [key]: Number(event.target.value) })} /></label></p>)}
    {runs !== undefined && <p>Runs today: {runs}</p>}
    {error && <p role="alert">{error}</p>}
  </fieldset>;
}
