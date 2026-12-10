import assert from "node:assert/strict";
import { test } from "node:test";
import { admit, grant, publicOrigin } from "./policy.mjs";

test("a single site grant rejects local destinations and action substitution", () => {
  const url = "https://example.test/page";
  let allowed = grant(7, url, 1000);
  const approved = { tab: 7, url, now: 1100, confirmed: true };
  for (const bad of ["http://example.test", "https://localhost", "https://127.0.0.1",
    "https://0x7f000001", "https://[::ffff:127.0.0.1]", "https://printer.home.arpa", "https://10.0.0.1"]) {
    assert.equal(publicOrigin(bad), null);
  }
  for (const type of ["type", "password", "payment", "send", "purchase", "click", "navigate", "download", "delete"]) {
    assert.throws(() => admit(allowed, { type, y: 1 }, approved));
  }
  const scroll = { type: "scroll", y: 400 };
  for (const changed of [{ confirmed: false }, { tab: 8 }, { url: "https://another.test/" }, { now: 999999 }]) {
    assert.throws(() => admit(allowed, scroll, { ...approved, ...changed }));
  }
  assert.throws(() => admit(null, scroll, approved));
  for (let index = 0; index < 8; index++) allowed = admit(allowed, scroll, approved);
  assert.throws(() => admit(allowed, scroll, approved));
});

test("Stop invalidates a queued action before it reaches Chrome scripting", async () => {
  let receiver, query, release;
  const invoked = [];
  const tab = { id: 7, url: "https://example.test/" };
  const listen = { addListener() {} };
  const original = globalThis.setTimeout;
  globalThis.setTimeout = (_callback, _ms) => 0;
  globalThis.chrome = {
    runtime: { id: "fixture", getURL: () => "chrome-extension://fixture/",
      onMessage: { addListener(callback) { receiver = callback; } } },
    tabs: { onRemoved: listen, onUpdated: listen, query: () => query() },
    commands: { onCommand: listen },
    action: { setBadgeText: async () => {} },
    scripting: { executeScript: async (call) => { invoked.push(call); } },
  };
  try {
    await import("./worker.mjs");
    const send = (message) => new Promise((resolve) =>
      receiver(message, { id: "fixture", url: "chrome-extension://fixture/popup.html" }, resolve));
    query = async () => [tab];
    assert.deepEqual(await send({ type: "grant" }), { ok: true });
    query = () => new Promise((resolve) => { release = resolve; });
    const pending = send({ type: "scroll", y: 400, confirmed: true });
    await Promise.resolve();
    await Promise.resolve();
    assert.ok(release);
    assert.deepEqual(await send({ type: "stop" }), { ok: true });
    release([tab]);
    assert.deepEqual(await pending, { ok: false, detail: "Control was stopped." });
    assert.ok(invoked.every((call) => typeof call.args[0] === "boolean"));
  } finally {
    globalThis.setTimeout = original;
    delete globalThis.chrome;
  }
});
