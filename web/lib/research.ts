export type ResearchEvent =
  | { type: "research_started"; run: string }
  | { type: "research_progress"; run: string; label: string; searches: number; pages: number }
  | { type: "research_report"; run: string; artifact: string; version: number; urls: string[] }
  | { type: "research_finished"; run: string; status: string };

export type ResearchPlan = {
  deep_research: boolean; research_runs_per_day: number; research_searches: number;
  research_pages: number; research_seconds: number; research_tokens: number;
};

export function latestResearch(events: { type: string }[]) {
  let run = "";
  const steps: Extract<ResearchEvent, { type: "research_progress" }>[] = [];
  let report: Extract<ResearchEvent, { type: "research_report" }> | undefined;
  let finished: string | undefined;
  for (const event of events) {
    const item = event as ResearchEvent;
    if (item.type === "research_started") {
      run = item.run;
      steps.length = 0;
      report = undefined;
      finished = undefined;
    } else if (item.run === run) {
      if (item.type === "research_progress") steps.push(item);
      if (item.type === "research_report") report = item;
      if (item.type === "research_finished") finished = item.status;
    }
  }
  return { run, steps, report, finished };
}
