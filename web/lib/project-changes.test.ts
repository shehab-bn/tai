import assert from "node:assert/strict";
import { test } from "node:test";
import type { AgentEvent } from "./api";
import { projectChanges, undoChanges } from "./project-changes";

test("the Changes tab shows applied diffs, newest first, and tracks undo", () => {
  const proposal = (id: string, diff: string): AgentEvent => ({
    type: "approval_needed", id, session: "chat", tool: "code_apply_edit",
    args: { diff }, risk: "change", reason: "Review",
  });
  assert.deepEqual(projectChanges([
    proposal("one", "-before\n+after"), { type: "project_edit_applied", change: "one", path: "a" },
    proposal("declined", "ignored"),
    proposal("two", "-old\n+new"), { type: "project_edit_applied", change: "two", path: "b" },
    { type: "project_edit_undone", change: "one", path: "a" },
  ]), [
    { id: "two", path: "b", diff: "-old\n+new", undone: false },
    { id: "one", path: "a", diff: "-before\n+after", undone: true },
  ]);
});

test("bulk undo stops at a conflict and reports completed changes", async () => {
  const restored: string[] = [];
  const result = await undoChanges(["newest", "stale", "oldest"], async (id) => {
    if (id !== "newest") throw new Error("The file changed.");
    restored.push(id);
  });
  assert.deepEqual(restored, ["newest"]);
  assert.equal(result, "Restored 1 before stopping. The file changed.");
});
