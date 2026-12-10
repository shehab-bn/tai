import assert from "node:assert/strict";
import { test } from "node:test";
import { api } from "./api";

test("host-key discovery and confirmation are separate guarded writes", async () => {
  const fingerprint = "SHA256:verified-fingerprint";
  const calls: [string, RequestInit | undefined][] = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (url, init) => {
    calls.push([String(url), init]);
    return Response.json({ fingerprint, confirmed: calls.length === 2 });
  }) as typeof fetch;
  try {
    assert.deepEqual(await api.discoverClientHostKey("server-id"), { fingerprint, confirmed: false });
    assert.equal(calls.length, 1);
    assert.deepEqual(await api.confirmClientHostKey("server-id", fingerprint), { fingerprint, confirmed: true });
    assert.deepEqual(calls.map(([url]) => url), [
      "/api/client/servers/server-id/host-key/discover",
      "/api/client/servers/server-id/host-key/confirm",
    ]);
    for (const [, request] of calls) {
      assert.equal(request?.method, "POST");
      assert.equal(new Headers(request?.headers).get("X-TosAI"), "1");
    }
    assert.equal(calls[0][1]?.body, undefined);
    assert.equal(calls[1][1]?.body, JSON.stringify({ fingerprint }));
  } finally {
    globalThis.fetch = originalFetch;
  }
});
