import assert from "node:assert/strict";
import { test } from "node:test";
import { groupEvents } from "./chat-events";
import type { AgentEvent } from "./api";

test("streaming text is replaced by the final reply without duplication", () => {
  const events: AgentEvent[] = [
    { type: "user", text: "Hello" },
    { type: "assistant_delta", text: "Hi", model: "test" },
    { type: "assistant_delta", text: " there", model: "test" },
  ];
  assert.deepEqual(groupEvents(events)[1], { kind: "bot", steps: [], texts: ["Hi there"] });

  events.push({ type: "assistant", text: "Hi there!", model: "test" });
  events.push({ type: "assistant_delta", text: "Next", model: "test" });
  assert.deepEqual(groupEvents(events)[1], { kind: "bot", steps: [], texts: ["Hi there!", "Next"] });
});

test("resumed replies keep the assembled text and the status marker", () => {
  assert.deepEqual(groupEvents([
    { type: "assistant_delta", model: "first", text: "One." },
    { type: "assistant_resumed" },
    { type: "assistant_delta", model: "backup", text: " Two." },
    { type: "assistant", model: "backup", text: "One. Two." },
  ]), [{ kind: "bot", steps: [], texts: ["One. Two."], resumed: true }]);
});

test("a model switch appears between replies and the next prompt", () => {
  const groups = groupEvents([
    { type: "user", text: "first" },
    { type: "assistant", text: "answer", model: "local" },
    { type: "model_switched", profile: "route:code" },
    { type: "user", text: "second" },
  ]);
  assert.deepEqual(groups.map((group) => group.kind), ["user", "bot", "model", "user"]);
  assert.deepEqual(groups[2], { kind: "model", profile: "route:code" });
});


test("project check output accumulates as plain output in the turn", () => {
  assert.deepEqual(groupEvents([
    { type: "project_check_output", text: "first\n" },
    { type: "project_check_output", text: "second" },
  ]), [{ kind: "bot", steps: [], texts: [], checkOutput: "first\nsecond" }]);
});

test("sandbox setup guidance stays visible separately from command output", () => {
  assert.deepEqual(groupEvents([
    { type: "project_check_notice", text: "Sandbox not set up. Run tosai sandbox setup." },
  ]), [{ kind: "bot", steps: [], texts: [], checkNotice: "Sandbox not set up. Run tosai sandbox setup." }]);
});

test("attachment notices remain visible together", () => {
  const [turn] = groupEvents([
    { type: "attachment_notice", text: "An earlier attachment was deleted." },
    { type: "attachment_notice", text: "Some attachments exceeded the memory limit." },
  ]);
  assert.equal(turn.kind === "bot" && turn.checkNotice,
    "An earlier attachment was deleted. Some attachments exceeded the memory limit.");
});

test("generated image references survive replay in their original position", () => {
  const groups = groupEvents([
    { type: "user", text: "First" },
    { type: "image_generated", attachment_ids: ["generated-file"] },
    { type: "user", text: "Second" },
  ]);
  assert.deepEqual(groups[1], { kind: "image", attachmentIds: ["generated-file"] });
});

test("analysis result attachments survive replay without storing a preview in the event", () => {
  const events: AgentEvent[] = [
    { type: "user", text: "Analyze" },
    { type: "analysis_completed", attachment_ids: ["table", "chart"] },
    { type: "assistant", text: "Results attached.", model: "test" },
  ];
  assert.deepEqual(groupEvents(events)[1], { kind: "analysis", attachmentIds: ["table", "chart"] });
});
