import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { test } from "node:test";

test("PWA caches a public shell and never intercepts chats or API requests", async () => {
  const events = new Map<string, (event: any) => void>();
  const written: { url: string; credentials?: string; redirect?: string }[] = [];
  const context = {
    self: { location: { origin: "https://tosai.test" }, addEventListener: (name: string, handler: (event: any) => void) => events.set(name, handler) },
    URL, Response, Request: class { constructor(public url: string, public options: RequestInit) {} },
    caches: {
      open: async () => ({ add: (request: { url: string; options: RequestInit }) => written.push({ url: request.url, credentials: request.options.credentials, redirect: request.options.redirect }) }),
      match: async () => new Response("Offline"),
    },
    fetch: async () => { throw new Error("Offline"); },
  };
  vm.runInNewContext(readFileSync(new URL("../public/tosai-sw.js", import.meta.url), "utf8"), context);
  let installed: Promise<unknown> | undefined;
  events.get("install")?.({ waitUntil: (promise: Promise<unknown>) => { installed = promise; } });
  await installed;
  assert.deepEqual(written, [{ url: "/tosai-offline.html", credentials: "omit", redirect: "error" }]);
  const request = { method: "GET", mode: "navigate", url: "" };
  const answer: { pending?: Promise<Response> } = {};
  const respondWith = (response: Promise<Response>) => { answer.pending = response; };
  for (const path of ["/api/sessions", "/share", "/?private=yes", "/admin"]) {
    events.get("fetch")?.({ request: { ...request, url: "https://tosai.test" + path }, respondWith });
    assert.equal(answer.pending, undefined);
  }
  events.get("fetch")?.({ request: { ...request, url: "https://tosai.test/" }, respondWith });
  assert.equal(await (await answer.pending)?.text(), "Offline");
});
