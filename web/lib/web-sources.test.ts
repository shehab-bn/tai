import assert from "node:assert/strict";
import { test } from "node:test";
import { externalSources } from "../components/WebSourceChips";
import { groupEvents } from "./chat-events";

test("web source events replay under the original answer", () => {
  const step = { type: "web_sources", operation: "fetch_page", urls: ["https://example.com/"] } as const;
  const event = { ...step, urls: [...step.urls] };
  assert.deepEqual(groupEvents([
    { type: "user", text: "Read this" }, event, { type: "assistant", text: "Answer", model: "fake" },
    { type: "user", text: "Thanks" }, { type: "assistant", text: "You're welcome", model: "fake" },
  ]), [
    { kind: "user", text: "Read this" },
    { kind: "bot", steps: [], texts: ["Answer"], webSources: [event], webDerived: true },
    { kind: "user", text: "Thanks" },
    { kind: "bot", steps: [], texts: ["You're welcome"], webDerived: true },
  ]);
});

test("source chips accept only credential-free HTTPS links", () => {
  const good = "https://example.com/source";
  assert.deepEqual(externalSources([good, good, "javascript:alert(1)", "http://example.com/",
    "https://user:secret@example.com/"]).map((url) => url.href), [good]);
});

test("source chips omit local names and address literals", () => {
  const good = "https://example.com/source";
  assert.deepEqual(externalSources([
    "https://localhost./", "https://foo.localhost/", "https://nas.local/", "https://intranet/",
    "https://router.home.arpa/", "https://0x7f000001/", "https://10.0.0.1/",
    "https://169.254.169.254/", "https://[::ffff:127.0.0.1]/", good,
  ]).map((url) => url.href), [good]);
});
