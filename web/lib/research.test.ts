import assert from "node:assert/strict";
import { test } from "node:test";
import { latestResearch, type ResearchEvent } from "./research";

test("research replay displays only steps and citation links for the current run", () => {
  const events: ResearchEvent[] = [
    { type: "research_started", run: "previous" },
    { type: "research_started", run: "active" },
    { type: "research_finished", run: "previous", status: "cancelled" },
    { type: "research_progress", run: "active", label: "Reading", searches: 1, pages: 2 },
    { type: "research_report", run: "active", artifact: "fixture", version: 1, urls: ["https://example.com"] },
    { type: "research_finished", run: "active", status: "completed" },
  ];
  const state = latestResearch(events);
  assert.equal(state.run, "active");
  assert.equal(state.finished, "completed");
  assert.equal(state.steps[0].pages, 2);
  assert.deepEqual(state.report?.urls, ["https://example.com"]);
});
