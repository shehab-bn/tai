"use client";

import { useEffect, useState } from "react";
import { call, type Plan } from "@/lib/api";

export default function PaidMediaPlan({ plan, update }: { plan: Plan; update: (plan: Plan) => void }) {
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [estimatedCost, setEstimatedCost] = useState(0);
  const [error, setError] = useState("");
  useEffect(() => {
    call<{ estimated_micros: number }[]>("/admin/image-costs")
      .then((rows) => setEstimatedCost(rows.reduce((sum, row) => sum + row.estimated_micros, 0)))
      .catch((failure) => setError(failure.message));
    call<{ operation: string; count: number }[]>("/admin/media-usage").then((rows) => {
      const totals: Record<string, number> = {};
      for (const row of rows) totals[row.operation] = (totals[row.operation] ?? 0) + row.count;
      setCounts(totals);
    }).catch((failure) => setError(failure.message));
  }, []);
  return <fieldset>
    <legend>Media and analysis</legend>
    <p><label><input type="checkbox" checked={plan.data_analysis}
      onChange={(event) => update({ ...plan, data_analysis: event.target.checked })} /> Staff data analysis</label></p>
    <p><label>Analysis runs per day (UTC) <input type="number" required min={1} max={100}
      value={plan.analysis_runs_per_day}
      onChange={(event) => update({ ...plan, analysis_runs_per_day: Number(event.target.value) })} /></label></p>
    <p><label>Seconds per analysis run <input type="number" required min={1} max={120}
      value={plan.analysis_seconds}
      onChange={(event) => update({ ...plan, analysis_seconds: Number(event.target.value) })} /></label></p>
    <p><label><input type="checkbox" checked={plan.speech_to_text}
      onChange={(event) => update({ ...plan, speech_to_text: event.target.checked })} /> Dictation</label></p>
    <p><label>Transcriptions per day (UTC) <input type="number" required min={1} max={1000}
      value={plan.transcriptions_per_day}
      onChange={(event) => update({ ...plan, transcriptions_per_day: Number(event.target.value) })} /></label></p>
    <p><label><input type="checkbox" checked={plan.text_to_speech}
      onChange={(event) => update({ ...plan, text_to_speech: event.target.checked })} /> Read aloud</label></p>
    <p><label>Spoken answers per day (UTC) <input type="number" required min={1} max={1000}
      value={plan.spoken_answers_per_day}
      onChange={(event) => update({ ...plan, spoken_answers_per_day: Number(event.target.value) })} /></label></p>
    <p>Answers read aloud today: {counts.speak ?? 0}</p>
    <p>Transcriptions today: {counts.transcribe ?? 0}</p>
    <p><label><input type="checkbox" checked={plan.image_generation}
      onChange={(event) => update({ ...plan, image_generation: event.target.checked })} /> Generate images</label></p>
    <p><label>Image requests per day (UTC) <input type="number" required min={1} max={100}
      value={plan.generated_images_per_day}
      onChange={(event) => update({ ...plan, generated_images_per_day: Number(event.target.value) })} /></label></p>
    <p><label>Estimated USD per generated image <input type="number" required min={0} max={10} step={0.000001}
      value={plan.image_cost_micros / 1000000}
      onChange={(event) => update({ ...plan, image_cost_micros: Math.round(Number(event.target.value) * 1000000) })} /></label></p>
    <p>Image requests today: {counts.image ?? 0} · Configured estimate: ${(estimatedCost / 1000000).toFixed(4)}</p>
    {error && <p role="alert">{error}</p>}
  </fieldset>;
}
