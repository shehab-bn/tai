import assert from "node:assert/strict";
import { test } from "node:test";
import { terminalRun } from "./project-terminal";

test("terminal replay drops older output and bounds the current run", () => {
  const run = terminalRun([
    { type: "project_check_started", run: "old" },
    { type: "project_check_started", run: "new" },
    { type: "project_check_terminal", run: "old", text: "stale" },
    { type: "project_check_terminal", run: "new", text: "x".repeat(17000) },
    { type: "project_check_finished", run: "new", status: "stopped" },
  ]);
  assert.equal(run?.output, "x".repeat(16384));
  assert.equal(run?.status, "stopped");
});
