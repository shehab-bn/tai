import assert from "node:assert/strict";
import { test } from "node:test";
import { sharedImage, sharedToken } from "./chat-shares";

test("share tokens are read from the fragment and must be base64url", () => {
  const token = "a".repeat(43);
  assert.equal(sharedToken(`#${token}`), token);
  assert.equal(sharedToken(`?token=${token}`), undefined);
});

test("public previews only use opted-in raster images", () => {
  const file = { name: "picture.png", mime: "image/png", inline: true, download: false, base64: "AA==" };
  assert.equal(sharedImage(file), "data:image/png;base64,AA==");
  assert.equal(sharedImage({ ...file, mime: "image/svg+xml" }), undefined);
  assert.equal(sharedImage({ ...file, inline: false }), undefined);
  assert.equal(sharedImage({ ...file, base64: "https://example.invalid" }), undefined);
});
