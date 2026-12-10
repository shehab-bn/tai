import assert from "node:assert/strict";
import { test } from "node:test";
import { wav } from "./voice";

test("dictation encodes only mono PCM with the exact RIFF and data lengths", () => {
  const encoded = wav([new Float32Array([0, 1, -1])], 16000);
  const read = new DataView(encoded.buffer);
  assert.equal(new TextDecoder().decode(encoded.slice(0, 4)), "RIFF");
  assert.equal(read.getUint32(4, true), encoded.length - 8);
  assert.equal(read.getUint16(22, true), 1);
  assert.equal(read.getUint32(24, true), 16000);
  assert.equal(read.getUint32(40, true), 6);
  assert.equal(read.getInt16(46, true), 32767);
  assert.equal(read.getInt16(48, true), -32768);
});

test("only settled answers have stable playback indices including after replay", async () => {
  const { groupEvents } = await import("./chat-events");
  const groups = groupEvents([
    { type: "user", text: "Hello" },
    { type: "assistant_delta", text: "Par", model: "fixture" },
    { type: "assistant", text: "Settled", model: "fixture" },
    { type: "assistant_delta", text: "Still streaming", model: "fixture" },
  ], true);
  const turn = groups[1];
  assert.equal(turn.kind, "bot");
  assert.deepEqual(turn.texts, ["Settled", "Still streaming"]);
  assert.deepEqual(turn.answerIndices, { 0: 2 });
});
